"""Find new leads with the business's own Monid key (monid.ai)."""

import json

import httpx
import pytest
from sqlalchemy import select

from app.core.crypto import decrypt
from app.core.tenancy import set_tenant_context
from app.modules.integrations import monid
from app.modules.integrations.models import ConnectedAccount
from app.modules.integrations.router import key_context
from tests.test_ai_tasks import ai_test_mode, h, org_of, register  # noqa: F401
from tests.test_content import add_member

KEY = "monid_live_TESTkey0000aaaa1234"
OTHER_KEY = "monid_live_TESTkey1111bbbb9876"


@pytest.fixture(autouse=True)
def monid_net(monkeypatch):
    """Fake Monid: answers in order from `answers`, else 200 {}."""
    sent: list[httpx.Request] = []
    answers: list = []

    def handler(request):
        sent.append(request)
        return answers.pop(0) if answers else httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(monid, "_transport", httpx.MockTransport(handler))
    return {"sent": sent, "answers": answers}


def connect(api, s, key=KEY):
    return api.put("/api/integrations/monid", headers=h(s), json={"api_key": key})


def test_connect_checks_key_with_monid_and_stores_it_encrypted(api, db, monid_net):
    s = register(api, "a@mamaput.ng")
    r = connect(api, s)
    assert r.status_code == 200, r.text
    assert r.json()["provider"] == "monid" and r.json()["target"] == "key ending 1234"
    assert KEY not in r.text
    req = monid_net["sent"][0]
    assert str(req.url) == "https://api.monid.ai/v1/auth/whoami"
    assert req.headers["authorization"] == f"Bearer {KEY}"

    set_tenant_context(db, org_of(s), None)
    acc = db.scalar(select(ConnectedAccount).where(ConnectedAccount.provider == "monid"))
    assert KEY not in (acc.secret_encrypted or "") and KEY not in json.dumps(acc.config)
    assert decrypt(acc.secret_encrypted, key_context(acc.id)) == KEY

    overview = api.get("/api/integrations").json()
    assert overview["accounts"] == []  # not a place to post content
    assert overview["lead_finder"]["target"] == "key ending 1234"
    assert KEY not in json.dumps(overview)


@pytest.mark.parametrize(
    "bad", ["sk_live_abcdefghijklmnop", "monid_live_short", "monid_live_has space!"]
)
def test_wrong_looking_key_is_refused_without_calling_monid(api, monid_net, bad):
    s = register(api, "a@mamaput.ng")
    r = connect(api, s, bad)
    assert r.status_code == 422 and "monid_live_" in r.text
    assert bad not in r.text
    assert monid_net["sent"] == []


def test_key_monid_rejects_is_not_saved(api, db, monid_net):
    s = register(api, "a@mamaput.ng")
    monid_net["answers"].append(httpx.Response(401, json={"error": "UNAUTHORIZED"}))
    r = connect(api, s)
    assert r.status_code == 400 and "did not accept" in r.json()["detail"]
    assert KEY not in r.text
    assert api.get("/api/integrations").json()["lead_finder"] is None


def test_monid_down_gives_plain_message(api, monid_net):
    s = register(api, "a@mamaput.ng")

    def boom(request):
        raise httpx.ConnectError("no route")

    monid._transport = httpx.MockTransport(boom)
    r = connect(api, s)
    assert r.status_code == 400 and "Could not reach Monid" in r.json()["detail"]


def test_new_key_replaces_old_one(api, db):
    s = register(api, "a@mamaput.ng")
    first = connect(api, s).json()
    second = connect(api, s, OTHER_KEY).json()
    assert first["id"] == second["id"] and second["target"] == "key ending 9876"
    set_tenant_context(db, org_of(s), None)
    accs = list(db.scalars(select(ConnectedAccount).where(ConnectedAccount.provider == "monid")))
    assert len(accs) == 1
    assert decrypt(accs[0].secret_encrypted, key_context(accs[0].id)) == OTHER_KEY


def test_test_button_rechecks_key(api, monid_net):
    s = register(api, "a@mamaput.ng")
    acc = connect(api, s).json()
    monid_net["answers"].append(httpx.Response(401))
    r = api.post(f"/api/integrations/{acc['id']}/test", headers=h(s)).json()
    assert r["ok"] is False and "did not accept" in r["message"]
    assert api.get("/api/integrations").json()["lead_finder"]["status"] == "error"
    r = api.post(f"/api/integrations/{acc['id']}/test", headers=h(s)).json()
    assert r["ok"] is True
    assert api.get("/api/integrations").json()["lead_finder"]["status"] == "active"


def test_monid_key_cannot_be_used_to_post_content(api):
    s = register(api, "a@mamaput.ng")
    acc = connect(api, s).json()
    r = api.post(
        "/api/content",
        headers=h(s),
        json={"kind": "other", "title": "x", "publish_account_id": acc["id"]},
    )
    assert r.status_code == 400 and "cannot post" in r.json()["detail"]


def test_member_cannot_connect_and_other_business_cannot_see_it(api, db):
    owner = register(api, "boss@mamaput.ng")
    acc = connect(api, owner).json()
    staff = add_member(api, db, owner, "staff@mamaput.ng")
    assert connect(api, staff).status_code == 403
    other = register(api, "spy@rival.ng", org="Rival")
    assert api.get("/api/integrations").json()["lead_finder"] is None
    assert api.post(f"/api/integrations/{acc['id']}/test", headers=h(other)).status_code == 404
    assert api.delete(f"/api/integrations/{acc['id']}", headers=h(other)).status_code == 404


def test_owner_can_remove_key(api, db):
    s = register(api, "a@mamaput.ng")
    acc = connect(api, s).json()
    assert api.delete(f"/api/integrations/{acc['id']}", headers=h(s)).status_code == 204
    assert api.get("/api/integrations").json()["lead_finder"] is None


# --- Finding and saving people ----------------------------------------------------------

from app.ai.models import AIJob  # noqa: E402
from app.modules.audit.models import AuditEvent  # noqa: E402
from app.modules.crm import linkedin  # noqa: E402
from app.modules.crm.models import Lead, LeadActivity  # noqa: E402
from tests.test_ai_tasks import run_queue  # noqa: E402

ADA = {
    "name": "Ada Obi",
    "title": "Marketing Manager",
    "company": "Chops & Co",
    "location": "Lagos, Nigeria",
    "linkedinUrl": "https://ng.linkedin.com/in/Ada-Obi/?trk=search",
}
TUNDE = {
    "name": "Tunde Bello",
    "title": "Head of Growth",
    "company": "Suya Hub",
    "location": "Lagos",
    "linkedinUrl": None,
}


def run_answer(people, status="COMPLETED", provider_status=200):
    return httpx.Response(
        200,
        json={
            "runId": "run_1",
            "provider": "sft",
            "endpoint": monid.SEARCH_ENDPOINT,
            "status": status,
            "providerResponse": {"httpStatus": provider_status},
            "price": {"type": "free", "amount": {"value": 0, "currency": "USD"}},
            "resultCount": len(people),
            "output": {"people": people},
        },
    )


def ready(api, s, monid_net):
    """Owner with a connected Monid key; the key check's call is cleared."""
    assert connect(api, s).status_code == 200
    monid_net["sent"].clear()


def search(api, s, description="marketing managers at restaurants in Lagos", limit=5):
    return api.post(
        "/api/lead-finder/searches",
        headers=h(s),
        json={"description": description, "limit": limit},
    )


def test_search_runs_in_background_and_shows_a_clean_preview(api, db, monid_net):
    s = register(api, "a@mamaput.ng")
    ready(api, s, monid_net)
    weird = {
        "name": "  Kemi\x00  Ade " + "x" * 300,
        "title": 42,
        "company": "Bad Link Ltd",
        "linkedinUrl": "https://linkedin.com.evil.example/in/kemi",
        "email": "should-not-be-kept@example.com",
    }
    monid_net["answers"].append(run_answer([ADA, weird, {"name": ""}, "junk"]))

    r = search(api, s)
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    assert r.json()["status"] == "queued" and r.json()["people"] == []
    assert monid_net["sent"] == []  # nothing is called until the worker runs it

    assert run_queue(db, org_of(s)) == ["succeeded"]
    req = monid_net["sent"][0]
    assert str(req.url) == "https://api.monid.ai/v1/run"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(req.content) == {
        "provider": "sft",
        "endpoint": "/free/people/search-by-description",
        "input": {
            "body": {"description": "marketing managers at restaurants in Lagos", "limit": 5}
        },
    }
    assert req.extensions["timeout"]["read"] >= 120  # the free search takes about a minute

    job = db.get(AIJob, job_id)
    assert (job.employee, job.task_type) == ("crm", "find_new_leads")  # Ngozi's work

    out = api.get(f"/api/lead-finder/searches/{job_id}").json()
    assert out["status"] == "succeeded" and len(out["people"]) == 2
    ada, kemi = out["people"]
    assert ada["linkedin_url"] == "https://www.linkedin.com/in/ada-obi"
    assert ada["title"] == "Marketing Manager" and ada["already_saved"] is False
    assert kemi["name"].startswith("Kemi Ade") and len(kemi["name"]) == 200
    assert kemi["title"] is None and kemi["linkedin_url"] is None
    assert "email" not in kemi and KEY not in json.dumps(out)

    listing = api.get("/api/lead-finder").json()
    assert listing["connected"] is True and listing["searches"][0]["found"] == 2


def test_ticked_people_become_leads_without_marketing_consent(api, db, monid_net):
    s = register(api, "a@mamaput.ng")
    ready(api, s, monid_net)
    known = api.post(
        "/api/leads",
        headers=h(s),
        json={"name": "Ada O.", "linkedin_url": "linkedin.com/in/ada-obi/"},
    )
    assert known.status_code == 201, known.text
    other = {**TUNDE, "name": "Not Picked", "company": "Elsewhere"}
    monid_net["answers"].append(run_answer([ADA, TUNDE, other]))
    job_id = search(api, s).json()["id"]
    run_queue(db, org_of(s))

    preview = api.get(f"/api/lead-finder/searches/{job_id}").json()["people"]
    assert preview[0]["already_saved"] is True and preview[0]["lead_id"] == known.json()["id"]
    assert preview[1]["already_saved"] is False

    r = api.post(f"/api/lead-finder/searches/{job_id}/save", headers=h(s), json={"picks": [0, 1]})
    assert r.status_code == 200, r.text
    assert r.json() == {"created": 1, "skipped": 1}

    lead = db.scalar(select(Lead).where(Lead.name == "Tunde Bello"))
    assert lead.source == "found_by_ai" and lead.stage == "new"
    assert lead.marketing_consent is False
    assert (lead.job_title, lead.company, lead.linkedin_url) == ("Head of Growth", "Suya Hub", None)
    note = db.scalar(select(LeadActivity).where(LeadActivity.lead_id == lead.id))
    assert "Found with Monid" in note.body and "Location: Lagos" in note.body

    # The people who were not ticked are no longer stored.
    after = api.get(f"/api/lead-finder/searches/{job_id}").json()
    assert after["saved"] is True
    assert [p["name"] for p in after["people"]] == ["Ada Obi", "Tunde Bello"]
    assert "Not Picked" not in json.dumps(db.get(AIJob, job_id).output)

    again = api.post(f"/api/lead-finder/searches/{job_id}/save", headers=h(s), json={"picks": [1]})
    assert again.status_code == 409

    audit = db.scalar(select(AuditEvent).where(AuditEvent.action == "lead_finder.saved"))
    assert audit.details == {"created": 1, "skipped": 1}  # counts only, no names


def test_same_person_without_link_is_matched_by_name_and_company(api, db, monid_net):
    s = register(api, "a@mamaput.ng")
    ready(api, s, monid_net)
    api.post(
        "/api/leads",
        headers=h(s),
        json={"name": "tunde bello", "company": "SUYA HUB", "phone": "08031234567"},
    )
    twin = {**TUNDE, "name": "Sade Bello", "linkedinUrl": "https://www.linkedin.com/in/sade"}
    monid_net["answers"].append(run_answer([TUNDE, twin, dict(twin)]))
    job_id = search(api, s).json()["id"]
    run_queue(db, org_of(s))
    assert api.get(f"/api/lead-finder/searches/{job_id}").json()["people"][0]["already_saved"]

    r = api.post(
        f"/api/lead-finder/searches/{job_id}/save", headers=h(s), json={"picks": [0, 1, 2]}
    )
    assert r.json() == {"created": 1, "skipped": 2}  # one known, one listed twice
    assert db.scalar(select(Lead).where(Lead.name == "Sade Bello")) is not None


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (run_answer([], provider_status=429), "today's free Monid searches"),
        (run_answer([], status="FAILED"), "could not finish"),
        (run_answer([], status="BLOCKED"), "blocked this search"),
        (httpx.Response(429, json={}), "today's free Monid searches"),
        (httpx.Response(200, text="not json"), None),
    ],
)
def test_monid_problems_fail_the_search_with_a_plain_message(api, db, monid_net, answer, message):
    s = register(api, "a@mamaput.ng")
    ready(api, s, monid_net)
    monid_net["answers"].append(answer)
    job_id = search(api, s).json()["id"]
    run_queue(db, org_of(s))
    out = api.get(f"/api/lead-finder/searches/{job_id}").json()
    if message is None:  # an unreadable answer is tried again later
        assert out["status"] == "queued" and "could not read" in out["error"]
    else:
        assert out["status"] == "failed" and message in out["error"]
        assert KEY not in out["error"]


def test_rejected_key_marks_the_connection_and_blocks_new_searches(api, db, monid_net):
    s = register(api, "a@mamaput.ng")
    ready(api, s, monid_net)
    monid_net["answers"].append(httpx.Response(401, json={}))
    job_id = search(api, s).json()["id"]
    run_queue(db, org_of(s))
    assert api.get(f"/api/lead-finder/searches/{job_id}").json()["status"] == "failed"
    assert api.get("/api/lead-finder").json()["key_status"] == "error"
    r = search(api, s)
    assert r.status_code == 400 and "needs checking" in r.json()["detail"]


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(503, json={}),
        # What Monid really sent on 2026-12-15 when its free people search was down.
        httpx.Response(
            502,
            json={
                "status": "COMPLETED",
                "resultCount": 0,
                "billedUnits": 0,
                "output": None,
                "providerResponse": {
                    "httpStatus": 502,
                    "error": {"error": {"code": "unavailable", "message": "Retry later."}},
                },
            },
        ),
    ],
)
def test_monid_outage_is_tried_again_later(api, db, monid_net, answer):
    s = register(api, "a@mamaput.ng")
    ready(api, s, monid_net)
    monid_net["answers"].append(answer)
    job_id = search(api, s).json()["id"]
    assert run_queue(db, org_of(s)) == ["queued"]
    assert "not answering" in api.get(f"/api/lead-finder/searches/{job_id}").json()["error"]


def test_search_input_and_access_rules(api, db, monid_net):
    s = register(api, "a@mamaput.ng")
    r = search(api, s)
    assert r.status_code == 400 and "Connect your Monid key" in r.json()["detail"]
    ready(api, s, monid_net)
    assert search(api, s, description="hi").status_code == 422
    assert search(api, s, description="bad\x07text here").status_code == 422
    assert search(api, s, limit=11).status_code == 422
    assert search(api, s, limit=0).status_code == 422

    job_id = search(api, s).json()["id"]
    assert search(api, s).status_code == 409  # one search at a time
    early = api.post(f"/api/lead-finder/searches/{job_id}/save", headers=h(s), json={"picks": [0]})
    assert early.status_code == 409

    monid_net["answers"].append(run_answer([ADA]))
    run_queue(db, org_of(s))
    for picks in ([5], [-1], []):
        r = api.post(
            f"/api/lead-finder/searches/{job_id}/save", headers=h(s), json={"picks": picks}
        )
        assert r.status_code == 422

    staff = add_member(api, db, s, "staff@mamaput.ng")
    assert api.get("/api/lead-finder").status_code == 403
    assert search(api, staff).status_code == 403
    assert api.get(f"/api/lead-finder/searches/{job_id}").status_code == 403

    other = register(api, "b@other.ng", org="Other Biz")
    assert api.get(f"/api/lead-finder/searches/{job_id}").status_code == 404
    r = api.post(f"/api/lead-finder/searches/{job_id}/save", headers=h(other), json={"picks": [0]})
    assert r.status_code == 404


# --- The two new lead fields ------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("https://www.linkedin.com/in/ada-obi", "https://www.linkedin.com/in/ada-obi"),
        ("http://LinkedIn.com/in/Ada-Obi/", "https://www.linkedin.com/in/ada-obi"),
        ("ng.linkedin.com/in/ada-obi?trk=x#top", "https://www.linkedin.com/in/ada-obi"),
    ],
)
def test_linkedin_links_are_stored_in_one_form(raw, clean):
    assert linkedin.normalize(raw) == clean


@pytest.mark.parametrize(
    "bad",
    [
        "https://linkedin.com.evil.example/in/x",
        "https://evillinkedin.com/in/x",
        "javascript:alert(1)",
        "https://user@www.linkedin.com/in/x",
        "https://www.linkedin.com:8443/in/x",
        "https://www.linkedin.com/",
        "https://www.linkedin.com/in/../admin",
    ],
)
def test_links_that_are_not_linkedin_profiles_are_refused(bad):
    with pytest.raises(ValueError):
        linkedin.normalize(bad)


def test_lead_with_only_a_linkedin_link_can_be_added_and_edited(api):
    s = register(api, "a@mamaput.ng")
    r = api.post(
        "/api/leads",
        headers=h(s),
        json={"name": "Ada", "job_title": "CMO", "linkedin_url": "linkedin.com/in/ada"},
    )
    assert r.status_code == 201, r.text
    lead = r.json()
    assert lead["linkedin_url"] == "https://www.linkedin.com/in/ada" and lead["job_title"] == "CMO"
    assert (
        api.patch(f"/api/leads/{lead['id']}", headers=h(s), json={"stage": "contacted"}).status_code
        == 200
    )
    gone = api.patch(f"/api/leads/{lead['id']}", headers=h(s), json={"linkedin_url": None})
    assert gone.status_code == 422
    bad = api.post(
        "/api/leads", headers=h(s), json={"name": "X", "linkedin_url": "https://example.com/in/x"}
    )
    assert bad.status_code == 422
    assert api.post("/api/leads", headers=h(s), json={"name": "Y"}).status_code == 422

    header = api.get("/api/leads/export.csv").text.splitlines()[0]
    assert "job_title" in header and "linkedin_url" in header


def test_ai_task_lists_show_a_summary_not_the_people(api, db, monid_net):
    s = register(api, "a@mamaput.ng")
    ready(api, s, monid_net)
    monid_net["answers"].append(run_answer([ADA]))
    job_id = search(api, s).json()["id"]
    run_queue(db, org_of(s))
    for r in (api.get("/api/ai/jobs?employee=crm"), api.get(f"/api/ai/jobs/{job_id}")):
        text = r.text
        assert r.status_code == 200 and "Ada Obi" not in text and "linkedin" not in text
    job = api.get(f"/api/ai/jobs/{job_id}").json()
    assert job["output"]["people_found"] == 1 and job["task_type"] == "find_new_leads"
