"""Brand protection: look-alikes, page scoring, the daily scan, cases, alerts and Bayo."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select

from app.ai import jobs
from app.ai.models import AIJob, AIJobQueue
from app.core.tenancy import clear_tenant_context, set_tenant_context
from app.modules.email.service import MEMORY_OUTBOX
from app.modules.protection import analysis, lookalikes, sources
from app.modules.protection.models import BrandThreat
from tests.test_ai_tasks import (  # noqa: F401  (fixtures)
    ai_test_mode,
    gemini_ok,
    gemini_setup,
    h,
    network,
    org_of,
    register,
    run_queue,
)
from tests.test_content import add_member

REAL = """<html><head><title>Mama Put Kitchen | Home-style food</title></head><body>
<h1>Mama Put Kitchen</h1><p>Amala, ewedu, gbegiri and jollof cooked fresh daily in Ibadan.
Order on WhatsApp or visit our shop on Ring Road.</p></body></html>"""
CLONE = """<html><head><title>Mama Put Kitchen | Home-style food</title></head><body>
<img src="https://mamaput.ng/logo.png"><h1>Mama Put Kitchen</h1><p>Amala, ewedu, gbegiri and
jollof cooked fresh daily in Ibadan. Order on WhatsApp or visit our shop on Ring Road.</p>
<form action="/steal"><input name="card_number"><input type="password" name="pw"></form>
<script>alert('never runs')</script></body></html>"""


# --- Pure parts ------------------------------------------------------------------------------


def test_normalise_and_split():
    assert lookalikes.normalise_domain("https://www.MamaPut.ng/menu?x=1") == "mamaput.ng"
    assert lookalikes.split("shop.mamaput.com.ng") == ("mamaput", "com.ng")
    for bad in ("not a domain", "http://10.0.0.1/", "mama put.ng", "x"):
        with pytest.raises(ValueError):
            lookalikes.normalise_domain(bad)


def test_candidates_cover_the_common_tricks():
    c = set(lookalikes.candidates("mamaput.ng"))
    for expected in (
        "mamaput.com",
        "mamaput.com.ng",
        "mamput.ng",
        "mammaput.ng",
        "amaput.ng",
        "rnamaput.ng",
        "mama-put.ng",
        "mamaputlogin.com",
        "mamaput-order.ng",
    ):
        assert expected in c, expected
    assert "mamaput.ng" not in c and len(c) <= lookalikes.MAX_CANDIDATES


def test_page_reading_never_runs_code_and_finds_forms():
    page = analysis.read_page(CLONE)
    assert page.title.startswith("Mama Put Kitchen")
    assert "never runs" not in page.text
    assert page.password_field and page.card_field


def test_scoring_explains_itself():
    real, clone = analysis.read_page(REAL), analysis.read_page(CLONE)
    f = analysis.score(
        kind="lookalike_domain",
        registered=True,
        online=True,
        created=datetime.now(UTC) - timedelta(days=5),
        page=clone,
        original=real,
        own_domains=["mamaput.ng"],
        keywords=["mamaput", "mama put"],
    )
    assert f.risk == "high" and f.score == 100
    assert any("password or card" in r for r in f.reasons)
    parked = analysis.score(
        kind="lookalike_domain",
        registered=True,
        online=False,
        created=None,
        page=None,
        original=real,
        own_domains=["mamaput.ng"],
        keywords=["mamaput"],
    )
    assert parked.risk == "low" and parked.reasons == [
        "Someone registered an address that looks like yours"
    ]


# --- Network parts, with the internet replaced --------------------------------------------


@pytest.fixture
def internet(monkeypatch):
    """A tiny fake internet: which names resolve, and what each address serves."""
    dns_table = {
        "mamaput.ng": ["93.184.216.34"],
        "mamaput.com": ["93.184.216.35"],
        "mamaputlogin.com": ["93.184.216.36"],
        "mamput.ng": ["93.184.216.37"],
        "mamaput-promo.xyz": ["93.184.216.38"],
        "evil-internal.ng": ["10.0.0.9"],
    }
    pages = {"mamaput.ng": REAL, "mamaputlogin.com": CLONE, "mamaput-promo.xyz": REAL}
    certs = [
        {
            "name_value": "mamaput-promo.xyz\n*.mamaput.ng",
            "not_before": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
        },
        {"name_value": "old-mamaput.com", "not_before": "2020-01-01T00:00:00"},
    ]
    state = {"dns": dns_table, "pages": pages, "crt_status": 200}
    monkeypatch.setattr(sources, "_resolve", lambda d: state["dns"].get(d, []))

    def handler(req: httpx.Request):
        host = req.url.host
        if host == "crt.sh":
            return httpx.Response(state["crt_status"], json=certs)
        if host == "rdap.org":
            d = req.url.path.rsplit("/", 1)[-1]
            return httpx.Response(
                200,
                json={
                    "events": [
                        {
                            "eventAction": "registration",
                            "eventDate": (datetime.now(UTC) - timedelta(days=3)).isoformat(),
                        }
                    ],
                    "entities": [
                        {
                            "roles": ["registrar"],
                            "vcardArray": ["vcard", [["fn", {}, "text", "Cheap Names Ltd"]]],
                            "entities": [
                                {
                                    "roles": ["abuse"],
                                    "vcardArray": [
                                        "vcard",
                                        [["email", {}, "text", "abuse@cheapnames.example"]],
                                    ],
                                }
                            ],
                        }
                    ],
                }
                if d != "mamput.ng"
                else {},
            )
        if host in state["pages"] and req.url.scheme == "https":
            return httpx.Response(200, text=state["pages"][host])
        raise httpx.ConnectError("refused", request=req)

    monkeypatch.setattr(sources, "_transport", httpx.MockTransport(handler))
    return state


def test_fetch_refuses_private_networks(internet):
    internet["pages"]["evil-internal.ng"] = "secret admin page"
    assert sources.fetch_page("evil-internal.ng") is None
    assert sources.fetch_page("mamaput.ng").html.startswith("<html>")


def setup_watch(api, s):
    r = api.put(
        "/api/brand-protection/settings",
        headers=h(s),
        json={"domains": ["https://www.mamaput.ng"], "keywords": ["Mama Put"]},
    )
    assert r.status_code == 200, r.text
    return r.json()


def run_scans(db, org):
    # Only brand scans: the weekly Website Health Check has its own tests.
    set_tenant_context(db, org, None)
    scans = list(db.scalars(select(AIJob.id).where(AIJob.kind == "brand_scan")))
    clear_tenant_context(db)
    db.execute(
        AIJobQueue.__table__.update()
        .where(AIJobQueue.job_id.in_(scans))
        .values(run_after=func.now())
    )
    out = []
    claimed = jobs.claim_next(db)
    if claimed:
        out.append(jobs.run_job(db, *claimed))
        db.commit()
    set_tenant_context(db, org, None)
    return out


def test_settings_and_first_scan_is_queued(api, db):
    s = register(api, "a@mamaput.ng")
    out = setup_watch(api, s)
    assert out["domains"] == ["mamaput.ng"] and out["keywords"] == ["mamaput"]
    assert out["scan_queued"] is True
    bad = api.put("/api/brand-protection/settings", headers=h(s), json={"domains": ["nope"]})
    assert bad.status_code == 422


def test_daily_scan_finds_and_scores_fakes(api, db, internet):
    s = register(api, "a@mamaput.ng")
    setup_watch(api, s)
    MEMORY_OUTBOX.clear()
    assert run_scans(db, org_of(s)) == ["succeeded"]
    threats = {t["target"]: t for t in api.get("/api/brand-protection/threats").json()}
    assert set(threats) == {"mamaput.com", "mamaputlogin.com", "mamput.ng", "mamaput-promo.xyz"}
    clone = threats["mamaputlogin.com"]
    assert clone["risk"] == "high" and clone["online"] is True
    assert clone["evidence"]["registrar"] == "Cheap Names Ltd"
    assert clone["evidence"]["abuse_email"] == "abuse@cheapnames.example"
    assert clone["evidence"]["similarity"] >= 0.9
    assert threats["mamaput-promo.xyz"]["kind"] == "certificate"
    assert threats["mamput.ng"]["risk"] == "low"  # registered, nothing live
    # Owners were emailed, without clickable fake addresses.
    mail = [m for m in MEMORY_OUTBOX if m.template == "brand_threat_alert"]
    assert mail and "mamaputlogin[.]com" in mail[0].text
    assert 'href="https://mamaputlogin.com' not in mail[0].html
    # The next daily scan is already waiting.
    clear_tenant_context(db)
    set_tenant_context(db, org_of(s), None)
    queued = db.scalar(
        select(func.count())
        .select_from(AIJob)
        .where(AIJob.kind == "brand_scan", AIJob.status == "queued")
    )
    assert queued == 1
    summary = api.get("/api/brand-protection/settings").json()["last_scan_summary"]
    assert summary["new_threats"] == 4 and summary["alerts"] >= 1


def test_recheck_marks_taken_down(api, db, internet):
    s = register(api, "a@mamaput.ng")
    setup_watch(api, s)
    run_scans(db, org_of(s))
    t = [
        x
        for x in api.get("/api/brand-protection/threats").json()
        if x["target"] == "mamaputlogin.com"
    ][0]
    api.patch(
        f"/api/brand-protection/threats/{t['id']}",
        headers=h(s),
        json={"status": "reported", "note": "Emailed the registrar"},
    )
    del internet["pages"]["mamaputlogin.com"]  # the fake site goes offline
    internet["crt_status"] = 503  # and the certificate search is down today
    run_scans(db, org_of(s))
    got = api.get(f"/api/brand-protection/threats/{t['id']}").json()
    assert got["threat"]["status"] == "taken_down" and got["threat"]["online"] is False
    kinds = [e["kind"] for e in got["events"]]
    assert "went_offline" in kinds and kinds.count("status") == 2
    notes = api.get("/api/brand-protection/settings").json()["last_scan_summary"]["notes"]
    assert any("Certificate search unavailable" in n for n in notes)


def test_dismissed_is_never_flagged_again(api, db, internet):
    s = register(api, "a@mamaput.ng")
    setup_watch(api, s)
    run_scans(db, org_of(s))
    t = [
        x for x in api.get("/api/brand-protection/threats").json() if x["target"] == "mamaput.com"
    ][0]
    api.patch(
        f"/api/brand-protection/threats/{t['id']}",
        headers=h(s),
        json={"status": "dismissed", "note": "That is our old site"},
    )
    assert "mamaput.com" in api.get("/api/brand-protection/settings").json()["allowlist"]
    targets = [x["target"] for x in api.get("/api/brand-protection/threats").json()]
    assert "mamaput.com" not in targets


def test_manual_reports_and_scan_now_limits(api, db, internet):
    s = register(api, "a@mamaput.ng")
    assert api.post("/api/brand-protection/scan", headers=h(s)).status_code == 409
    setup_watch(api, s)
    r = api.post(
        "/api/brand-protection/threats",
        headers=h(s),
        json={
            "kind": "social_profile",
            "target": "instagram.com/mamaput_official_ng",
            "note": "Selling fake vouchers",
        },
    )
    assert r.status_code == 201 and r.json()["risk"] == "medium"
    assert (
        api.post(
            "/api/brand-protection/threats",
            headers=h(s),
            json={"kind": "reported_url", "target": "https://mamaput-deals.com/pay"},
        ).json()["target"]
        == "mamaput-deals.com"
    )
    assert (
        api.post(
            "/api/brand-protection/threats",
            headers=h(s),
            json={"kind": "reported_url", "target": "mamaput-deals.com"},
        ).status_code
        == 409
    )
    assert api.post("/api/brand-protection/scan", headers=h(s)).status_code == 202
    run_scans(db, org_of(s))
    assert api.post("/api/brand-protection/scan", headers=h(s)).status_code == 429


def test_roles_and_isolation(api, db, internet):
    s = register(api, "a@mamaput.ng")
    setup_watch(api, s)
    run_scans(db, org_of(s))
    staff = add_member(api, db, s, "staff@mamaput.ng")
    assert len(api.get("/api/brand-protection/threats").json()) == 4
    assert (
        api.put(
            "/api/brand-protection/settings", headers=h(staff), json={"domains": ["x.ng"]}
        ).status_code
        == 403
    )
    t = api.get("/api/brand-protection/threats").json()[0]
    assert (
        api.patch(
            f"/api/brand-protection/threats/{t['id']}",
            headers=h(staff),
            json={"status": "dismissed"},
        ).status_code
        == 403
    )
    register(api, "spy@rival.ng", org="Rival")
    assert api.get("/api/brand-protection/threats").json() == []
    assert api.get(f"/api/brand-protection/threats/{t['id']}").status_code == 404


def test_bayo_writes_a_takedown_request(api, db, internet, gemini_setup, network):
    s = register(api, "a@mamaput.ng")
    setup_watch(api, s)
    run_scans(db, org_of(s))
    t = [
        x
        for x in api.get("/api/brand-protection/threats").json()
        if x["target"] == "mamaputlogin.com"
    ][0]
    calls = network(
        gemini_ok(
            json.dumps(
                {
                    "subject": "Phishing site copying our business",
                    "body": "Dear Abuse Team ...",
                    "evidence_to_attach": ["Screenshot"],
                }
            )
        )
    )
    r = api.post(
        f"/api/brand-protection/threats/{t['id']}/ask-ai",
        headers=h(s),
        json={"task": "takedown_request"},
    )
    assert r.status_code == 202 and r.json()["employee"] == "digital_supervisor"
    assert run_queue(db, org_of(s)) == ["succeeded"]
    prompt = json.loads(calls[0].content)["contents"][0]["parts"][0]["text"]
    assert "mamaputlogin.com" in prompt and "Cheap Names Ltd" in prompt
    assert "password or card" in prompt
    job = api.get(f"/api/ai/jobs/{r.json()['id']}").json()
    assert job["output"]["subject"].startswith("Phishing")


def test_threat_table_rls(api, db):
    a = register(api, "a@a.ng", org="Alpha")
    b = register(api, "b@b.ng", org="Beta")
    set_tenant_context(db, org_of(b), None)
    assert db.scalar(select(func.count()).select_from(BrandThreat)) == 0
    assert a
