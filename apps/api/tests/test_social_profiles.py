"""Social accounts added by username."""

import json

import pytest

from app.modules.integrations.profiles import normalise, profile_url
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


@pytest.mark.parametrize(
    ("platform", "typed", "username", "url"),
    [
        (
            "instagram",
            "@MamaPut.Kitchen",
            "mamaput.kitchen",
            "https://www.instagram.com/mamaput.kitchen",
        ),
        (
            "instagram",
            "https://www.instagram.com/mamaput_ng/?hl=en",
            "mamaput_ng",
            "https://www.instagram.com/mamaput_ng",
        ),
        ("tiktok", "https://www.tiktok.com/@mamaput", "mamaput", "https://www.tiktok.com/@mamaput"),
        ("x", "twitter.com/DearIlias", "dearilias", "https://x.com/dearilias"),
        ("linkedin", "mamaput", "company/mamaput", "https://www.linkedin.com/company/mamaput"),
        (
            "linkedin",
            "https://linkedin.com/in/ilias-a",
            "in/ilias-a",
            "https://www.linkedin.com/in/ilias-a",
        ),
        ("whatsapp", "0814 468 8722", "2348144688722", "https://wa.me/2348144688722"),
        ("whatsapp", "+234 814 468 8722", "2348144688722", "https://wa.me/2348144688722"),
        ("youtube", "@WorkfluxHQ", "workfluxhq", "https://www.youtube.com/@workfluxhq"),
    ],
)
def test_usernames_are_cleaned(platform, typed, username, url):
    assert normalise(platform, typed) == username
    assert profile_url(platform, username) == url


@pytest.mark.parametrize(
    ("platform", "typed"),
    [
        ("x", "this_name_is_far_too_long"),
        ("instagram", "bad name!"),
        ("whatsapp", "12"),
        ("facebook", "abc"),
        ("myspace", "tom"),
        ("instagram", ""),
    ],
)
def test_bad_usernames_are_refused(platform, typed):
    with pytest.raises(ValueError):
        normalise(platform, typed)


def test_add_list_remove(api):
    s = register(api, "boss@mamaput.ng")
    r = api.post(
        "/api/integrations/profiles",
        headers=h(s),
        json={"platform": "instagram", "username": "@MamaPut"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["url"] == "https://www.instagram.com/mamaput"
    dup = api.post(
        "/api/integrations/profiles",
        headers=h(s),
        json={"platform": "instagram", "username": "instagram.com/mamaput"},
    )
    assert dup.status_code == 409
    bad = api.post(
        "/api/integrations/profiles",
        headers=h(s),
        json={"platform": "x", "username": "way_too_long_for_x_names"},
    )
    assert bad.status_code == 422 and "X (Twitter)" in bad.json()["detail"]
    data = api.get("/api/integrations/profiles").json()
    assert [p["username"] for p in data["profiles"]] == ["mamaput"]
    assert {p["code"] for p in data["platforms"]} >= {"instagram", "tiktok", "whatsapp"}
    pid = data["profiles"][0]["id"]
    assert api.delete(f"/api/integrations/profiles/{pid}", headers=h(s)).status_code == 204
    assert api.get("/api/integrations/profiles").json()["profiles"] == []


def test_other_businesses_cannot_see_or_remove(api):
    s = register(api, "boss@mamaput.ng")
    pid = api.post(
        "/api/integrations/profiles",
        headers=h(s),
        json={"platform": "tiktok", "username": "mamaput"},
    ).json()["id"]
    other = register(api, "z@other.ng", org="Other Co")
    assert api.get("/api/integrations/profiles").json()["profiles"] == []
    assert api.delete(f"/api/integrations/profiles/{pid}", headers=h(other)).status_code == 404


def test_ai_team_knows_the_handles(api, db, gemini_setup, network):
    s = register(api, "boss@mamaput.ng")
    api.post(
        "/api/integrations/profiles",
        headers=h(s),
        json={"platform": "instagram", "username": "mamaput"},
    )
    api.post(
        "/api/integrations/profiles",
        headers=h(s),
        json={"platform": "whatsapp", "username": "08144688722"},
    )
    calls = network(gemini_ok(json.dumps({"reply": "Hi", "tasks": []})))
    t = api.post("/api/chat/threads", headers=h(s), json={}).json()["id"]
    api.post(f"/api/chat/threads/{t}/messages", headers=h(s), json={"text": "hello"})
    run_queue(db, org_of(s))
    sent = json.dumps(json.loads(calls[0].content))
    assert "Instagram @mamaput" in sent and "WhatsApp +2348144688722" in sent
