"""Phase 8: analytics, channel numbers, AI report, export."""

import json
from datetime import date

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
from tests.test_content import act, add_member, new


def test_overview_counts_real_records(api):
    s = register(api, "a@mamaput.ng")
    item = new(api, s, channel="instagram")
    for a in ("submit", "approve", "publish"):
        act(api, s, item["id"], a)
    new(api, s)  # a draft
    api.post(
        "/api/leads",
        headers=h(s),
        json={"name": "A", "phone": "08031234567", "source": "instagram"},
    )
    b = api.post(
        "/api/leads",
        headers=h(s),
        json={"name": "B", "phone": "08031234568", "value": "5000", "currency": "NGN"},
    ).json()
    c = api.post("/api/leads", headers=h(s), json={"name": "C", "phone": "08031234569"}).json()
    api.patch(f"/api/leads/{b['id']}", headers=h(s), json={"stage": "won"})
    api.patch(f"/api/leads/{c['id']}", headers=h(s), json={"stage": "lost"})

    d = api.get("/api/analytics/overview?days=30").json()
    assert d["content"]["created"] == 2 and d["content"]["published"] == 1
    assert d["content"]["published_by_channel"] == [{"channel": "instagram", "published": 1}]
    assert d["content"]["avg_hours_to_approve"] is not None
    assert d["leads"]["new"] == 3 and d["leads"]["won"] == 1 and d["leads"]["lost"] == 1
    assert d["leads"]["win_rate_percent"] == 50
    assert d["leads"]["won_value"] == {"NGN": "5000.00"}
    assert sum(w["leads"] for w in d["weekly"]) == 3 and len(d["weekly"]) == 13
    assert api.get("/api/analytics/overview?days=12").status_code == 422


def test_empty_workspace_has_no_made_up_numbers(api):
    register(api, "a@mamaput.ng")
    d = api.get("/api/analytics/overview").json()
    assert d["leads"]["win_rate_percent"] is None and d["content"]["avg_hours_to_approve"] is None


def test_channel_numbers(api, db):
    s = register(api, "a@mamaput.ng")
    r = api.put(
        "/api/analytics/channel-metrics",
        headers=h(s),
        json={"channel": "instagram", "month": "2026-11-17", "followers": 1200, "reach": 9800},
    )
    assert r.json()["month"] == "2026-11-01"
    api.put(
        "/api/analytics/channel-metrics",
        headers=h(s),
        json={"channel": "instagram", "month": "2026-11-01", "followers": 1250},
    )
    rows = api.get("/api/analytics/channel-metrics").json()
    assert len(rows) == 1 and rows[0]["followers"] == 1250 and rows[0]["reach"] is None
    future = date.today().replace(day=28).replace(year=date.today().year + 1).isoformat()
    for bad in [
        {"channel": "myspace", "month": "2026-11-01"},
        {"channel": "instagram", "month": future},
        {"channel": "instagram", "month": "2026-11-01", "reach": -5},
    ]:
        assert api.put("/api/analytics/channel-metrics", headers=h(s), json=bad).status_code == 422
    viewer = add_member(api, db, s, "look@mamaput.ng", role="viewer")
    assert (
        api.put(
            "/api/analytics/channel-metrics",
            headers=h(viewer),
            json={"channel": "instagram", "month": "2026-10-01"},
        ).status_code
        == 403
    )
    assert len(api.get("/api/analytics/channel-metrics").json()) == 1


def test_isolation(api):
    s = register(api, "a@mamaput.ng")
    new(api, s)
    api.put(
        "/api/analytics/channel-metrics",
        headers=h(s),
        json={"channel": "instagram", "month": "2026-11-01", "followers": 5},
    )
    register(api, "spy@rival.ng", org="Rival")
    assert api.get("/api/analytics/overview").json()["content"]["created"] == 0
    assert api.get("/api/analytics/channel-metrics").json() == []


def test_export_and_roles(api, db):
    s = register(api, "a@mamaput.ng")
    new(api, s)
    r = api.get("/api/analytics/export.csv?days=90")
    assert r.status_code == 200 and "content,created,1" in r.text
    staff = add_member(api, db, s, "staff@mamaput.ng")
    assert api.get("/api/analytics/export.csv").status_code == 403
    assert staff


def test_ai_report_uses_the_real_numbers(api, db, gemini_setup, network):
    s = register(api, "a@mamaput.ng")
    api.post("/api/leads", headers=h(s), json={"name": "A", "phone": "08031234567"})
    api.put(
        "/api/analytics/channel-metrics",
        headers=h(s),
        json={"channel": "instagram", "month": "2026-11-01", "reach": 4321},
    )
    calls = network(
        gemini_ok(
            json.dumps(
                {
                    "headline": "Leads are coming in.",
                    "insights": ["1 new lead"],
                    "next_actions": [],
                    "missing_data": [],
                }
            )
        )
    )
    r = api.post("/api/analytics/ai-report?days=30", headers=h(s))
    assert r.status_code == 202 and r.json()["employee"] == "analyst"
    assert run_queue(db, org_of(s)) == ["succeeded"]
    prompt = json.loads(calls[0].content)["contents"][0]["parts"][0]["text"]
    assert "Leads: 1 new" in prompt and "reach 4321" in prompt
