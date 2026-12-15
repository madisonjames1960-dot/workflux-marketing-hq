"""Stage 6: Website Health Check (domain and SSL expiry, website security, email, exposed
files), reminders before expiry and the monthly report."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.ai.models import AIJob, AIJobQueue
from app.core.tenancy import set_tenant_context
from app.modules.messaging import dnscheck
from app.modules.protection import health, sources
from app.modules.protection.models import WebsiteHealth
from tests.test_ai_tasks import h, org_of, register, run_queue
from tests.test_content import add_member

GOOD_HOME = (
    "<html><head><title>Mama Put</title></head>"
    '<body><img src="https://cdn.mamaput.ng/logo.png">Welcome</body></html>'
)
BAD_HOME = (
    '<html><head><meta name="generator" content="WordPress 5.8.1"></head>'
    '<body><script src="http://cdn.oldsite.ng/app.js"></script>Hi</body></html>'
)
SAFE_HEADERS = {
    "strict-transport-security": "max-age=31536000",
    "content-security-policy": "default-src 'self'; frame-ancestors 'none'",
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "camera=()",
    "server": "nginx",
    "set-cookie": "sid=1; Secure; HttpOnly; SameSite=Lax",
}


@pytest.fixture
def net(monkeypatch):
    """A tiny fake internet with one well-kept site and one neglected site."""
    now = datetime.now(UTC)
    w = {
        "dns": {
            "mamaput.ng": ["93.184.216.34"],
            "oldsite.ng": ["93.184.216.35"],
            "nodate.ng": ["93.184.216.36"],
            "inside.ng": ["10.0.0.7"],
        },
        "expiry": {"mamaput.ng": now + timedelta(days=200), "oldsite.ng": now + timedelta(days=20)},
        "tls": {
            "mamaput.ng": health.TlsInfo(expires=now + timedelta(days=80), issuer="Let's Encrypt"),
            "oldsite.ng": health.TlsInfo(error="The certificate has expired."),
            "nodate.ng": health.TlsInfo(expires=now + timedelta(days=90)),
        },
        "requests": [],
        "txt": {
            "mamaput.ng": ["v=spf1 include:_spf.zoho.com ~all"],
            "zoho._domainkey.mamaput.ng": ["v=DKIM1; p=MIGf"],
            "_dmarc.mamaput.ng": ["v=DMARC1; p=quarantine"],
        },
    }
    monkeypatch.setattr(sources, "_resolve", lambda d: w["dns"].get(d, []))
    monkeypatch.setattr(health, "_tls_probe", lambda d, ip: w["tls"].get(d, health.TlsInfo()))
    monkeypatch.setattr(dnscheck, "_txt", lambda n: w["txt"].get(n, []))
    monkeypatch.setattr(dnscheck, "_mx", lambda n: ["mx.zoho.com"] if n == "mamaput.ng" else [])

    def handler(req: httpx.Request):
        w["requests"].append(str(req.url))
        host, path = req.url.host, req.url.path
        if host == "rdap.org":
            d = path.rsplit("/", 1)[-1]
            ev = [{"eventAction": "registration", "eventDate": "2019-01-01T00:00:00Z"}]
            if d in w["expiry"]:
                ev.append({"eventAction": "expiration", "eventDate": w["expiry"][d].isoformat()})
            return httpx.Response(200, json={"events": ev})
        if req.url.scheme == "http":
            if host in ("mamaput.ng", "nodate.ng"):
                return httpx.Response(301, headers={"location": f"https://{host}/"})
            return httpx.Response(200, text="plain")
        if host in ("mamaput.ng", "nodate.ng"):
            if path == "/":
                return httpx.Response(200, text=GOOD_HOME, headers=SAFE_HEADERS)
            return httpx.Response(404, text="not found")
        if host == "oldsite.ng":
            if path == "/":
                return httpx.Response(
                    200,
                    text=BAD_HOME,
                    headers={
                        "server": "Apache/2.4.29 (Ubuntu)",
                        "x-powered-by": "PHP/7.2.24",
                        "set-cookie": "PHPSESSID=abc; path=/",
                    },
                )
            if path == "/.env":
                return httpx.Response(200, text="APP_KEY=base64:xyz\nDB_PASSWORD=secret\n")
            # Every other address shows the home page (a "catch-all" site): never a finding.
            return httpx.Response(200, text="<html>home</html>")
        raise httpx.ConnectError("refused", request=req)

    monkeypatch.setattr(sources, "_transport", httpx.MockTransport(handler))
    return w


def items(result):
    return {i["key"]: i for i in result.items}


# --- The checks --------------------------------------------------------------------------------


def test_a_well_kept_site(net):
    r = health.check("mamaput.ng")
    got = items(r)
    assert got["domain_expiry"]["status"] == "good" and "200 days" in got["domain_expiry"]["found"]
    assert got["ssl"]["status"] == "good" and "Let's Encrypt" in got["ssl"]["found"]
    for key in (
        "https_redirect",
        "hsts",
        "clickjacking",
        "csp",
        "versions",
        "cookies",
        "mixed_content",
        "exposed_files",
        "email_spf",
        "email_dmarc",
        "email_dkim",
    ):
        assert got[key]["status"] == "good", key
    assert r.score >= 95 and r.domain_expires_at and r.ssl_expires_at


def test_a_neglected_site(net):
    r = health.check("oldsite.ng")
    got = items(r)
    assert got["domain_expiry"]["status"] == "bad" and "20 days" in got["domain_expiry"]["found"]
    assert got["ssl"]["status"] == "bad" and got["ssl"]["found"] == "The certificate has expired."
    assert got["https_redirect"]["status"] == "bad"
    assert got["clickjacking"]["status"] == "warn" and got["hsts"]["status"] == "warn"
    assert (
        "Apache/2.4.29" in got["versions"]["found"]
        and "WordPress 5.8.1" in got["versions"]["found"]
    )
    assert "PHPSESSID (no Secure, HttpOnly, SameSite)" in got["cookies"]["found"]
    assert got["mixed_content"]["status"] == "warn"
    # The .env file really is public; the catch-all pages are NOT reported as .git etc.
    exposed = got["exposed_files"]
    assert exposed["status"] == "bad" and "https://oldsite.ng/.env" in exposed["found"]
    assert ".git" not in exposed["found"] and "phpinfo" not in exposed["found"].lower()
    assert got["email_spf"]["status"] == "bad"
    assert r.score < 40


def test_private_addresses_are_never_contacted(net):
    r = health.check("inside.ng")
    assert items(r)["reachable"]["status"] == "bad"
    assert not any("inside.ng" in u for u in net["requests"] if "rdap" not in u)


def test_unknown_expiry_and_a_typed_date(net):
    got = items(health.check("nodate.ng"))
    assert got["domain_expiry"]["status"] == "unknown"
    typed = datetime.now(UTC) + timedelta(days=45)
    got = items(health.check("nodate.ng", manual_expiry=typed))
    assert (
        got["domain_expiry"]["status"] == "warn"
        and "date you entered" in got["domain_expiry"]["found"]
    )


# --- Through the app ---------------------------------------------------------------------------


def watch(api, s, domains=("mamaput.ng",)):
    r = api.put(
        "/api/brand-protection/settings",
        headers=h(s),
        json={"enabled": True, "domains": list(domains), "keywords": ["mamaput"]},
    )
    assert r.status_code == 200, r.text


def due_now(db):
    for q in db.scalars(select(AIJobQueue)):
        q.run_after = datetime.now(UTC) - timedelta(days=1)
    db.flush()


def only_health_jobs(db):
    """Drop queued brand scans: these tests are about website health."""
    for job in db.scalars(
        select(AIJob).where(AIJob.kind == "brand_scan", AIJob.status == "queued")
    ):
        job.status = "cancelled"
    db.flush()


def test_saving_your_website_starts_weekly_checks(api, db, net):
    s = register(api, "boss@mamaput.ng")
    assert api.post("/api/brand-protection/health/check", headers=h(s)).status_code == 409
    watch(api, s)
    set_tenant_context(db, org_of(s), None)
    queued = db.scalars(select(AIJob).where(AIJob.kind == "website_health")).all()
    assert len(queued) == 1
    watch(api, s)  # saving again does not add a second one
    assert len(db.scalars(select(AIJob).where(AIJob.kind == "website_health")).all()) == 1


def test_check_now_and_results(api, db, net, outbox):
    s = register(api, "boss@mamaput.ng")
    watch(api, s, ("mamaput.ng", "oldsite.ng"))
    only_health_jobs(db)
    r = api.post("/api/brand-protection/health/check", headers=h(s))
    assert r.status_code == 202
    assert api.get("/api/brand-protection/health").json()["checking"] is True
    run_queue(db, org_of(s))
    got = api.get("/api/brand-protection/health").json()
    assert got["checking"] is False and got["next_check_at"]
    res = {x["domain"]: x for x in got["results"]}
    assert res["mamaput.ng"]["score"] >= 95 and res["oldsite.ng"]["score"] < 40
    assert res["oldsite.ng"]["domain_expires_at"]
    # The domain expiring in 20 days triggers one reminder (the certificate is already broken,
    # so there is no expiry date to remind about). A manual check sends no monthly report.
    reminders = [m for m in outbox if m.template == "expiry_reminder"]
    assert (
        len(reminders) == 1
        and "oldsite.ng expires in 19 days" in reminders[0].subject
        or ("oldsite.ng expires in 20 days" in reminders[0].subject)
    )
    assert not [m for m in outbox if m.template == "website_health_report"]


def test_reminders_are_sent_once_per_step(api, db, net, outbox):
    s = register(api, "boss@mamaput.ng")
    watch(api, s, ("oldsite.ng",))
    only_health_jobs(db)
    api.post("/api/brand-protection/health/check", headers=h(s))
    run_queue(db, org_of(s))
    api.post("/api/brand-protection/health/check", headers=h(s))
    run_queue(db, org_of(s))
    assert len([m for m in outbox if m.template == "expiry_reminder"]) == 1
    # Closer to the date: the 7-day reminder goes out.
    net["expiry"]["oldsite.ng"] = datetime.now(UTC) + timedelta(days=5)
    api.post("/api/brand-protection/health/check", headers=h(s))
    run_queue(db, org_of(s))
    assert len([m for m in outbox if m.template == "expiry_reminder"]) == 2


def test_weekly_run_sends_the_monthly_report(api, db, net, outbox):
    s = register(api, "boss@mamaput.ng")
    watch(api, s, ("oldsite.ng",))
    only_health_jobs(db)
    due_now(db)
    run_queue(db, org_of(s))  # the automatic first check
    reports = [m for m in outbox if m.template == "website_health_report"]
    assert len(reports) == 1 and "oldsite.ng" in reports[0].text
    assert "Private files not public" in reports[0].text
    due_now(db)
    run_queue(db, org_of(s))  # next weekly check: no second report within a month
    assert len([m for m in outbox if m.template == "website_health_report"]) == 1


def test_typing_the_expiry_date(api, db, net, outbox):
    s = register(api, "boss@mamaput.ng")
    watch(api, s, ("nodate.ng",))
    only_health_jobs(db)
    api.post("/api/brand-protection/health/check", headers=h(s))
    run_queue(db, org_of(s))
    res = api.get("/api/brand-protection/health").json()["results"][0]
    assert next(i for i in res["items"] if i["key"] == "domain_expiry")["status"] == "unknown"

    soon = (datetime.now(UTC) + timedelta(days=25)).date().isoformat()
    r = api.put(
        "/api/brand-protection/health/expiry",
        headers=h(s),
        json={"domain": "nodate.ng", "expires_on": soon},
    )
    assert r.status_code == 200 and r.json()["manual_domain_expiry"] == soon
    item = next(i for i in r.json()["items"] if i["key"] == "domain_expiry")
    assert item["status"] == "bad" and "date you entered" in item["found"]
    api.post("/api/brand-protection/health/check", headers=h(s))
    run_queue(db, org_of(s))
    assert len([m for m in outbox if m.template == "expiry_reminder"]) == 1

    bad = api.put(
        "/api/brand-protection/health/expiry",
        headers=h(s),
        json={"domain": "other.ng", "expires_on": soon},
    )
    assert bad.status_code == 404
    far = api.put(
        "/api/brand-protection/health/expiry",
        headers=h(s),
        json={"domain": "nodate.ng", "expires_on": "2099-01-01"},
    )
    assert far.status_code == 422


def test_limits_and_permissions(api, db, net):
    owner = register(api, "boss@mamaput.ng")
    watch(api, owner)
    for _ in range(6):
        assert api.post("/api/brand-protection/health/check", headers=h(owner)).status_code == 202
    assert api.post("/api/brand-protection/health/check", headers=h(owner)).status_code == 429
    staff = add_member(api, db, owner, "staff@mamaput.ng")
    assert api.post("/api/brand-protection/health/check", headers=h(staff)).status_code == 403
    assert api.get("/api/brand-protection/health").status_code == 200


def test_other_businesses_cannot_see_results(api, db, net):
    a = register(api, "a@mamaput.ng")
    watch(api, a)
    only_health_jobs(db)
    api.post("/api/brand-protection/health/check", headers=h(a))
    run_queue(db, org_of(a))
    b = register(api, "b@lagosbakes.ng", org="Lagos Bakes")
    assert api.get("/api/brand-protection/health").json() == {
        "domains": [],
        "results": [],
        "checking": False,
        "next_check_at": None,
    }
    set_tenant_context(db, org_of(b), None)
    assert db.scalars(select(WebsiteHealth)).all() == []
