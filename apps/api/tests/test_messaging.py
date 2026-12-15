"""Email & SMS, stage 1: consent proof, audiences and the do-not-contact list."""

import io
import uuid

import pytest
from sqlalchemy import select

from app.core.tenancy import set_tenant_context
from app.modules.crm.models import Lead
from app.modules.messaging.contacts import normalize_email, normalize_phone
from app.modules.messaging.models import Suppression
from tests.test_ai_tasks import h, org_of, register
from tests.test_content import add_member


def lead(api, s, **kw):
    r = api.post(
        "/api/leads", headers=h(s), json={"name": "Bisi Ade", "phone": "0803 123 4567"} | kw
    )
    assert r.status_code == 201, r.text
    return r.json()


def preview(api, s, **filters):
    r = api.post("/api/messaging/audiences/preview", headers=h(s), json=filters)
    assert r.status_code == 200, r.text
    return r.json()


# --- Address rules ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, want",
    [
        ("0803 123 4567", "+2348031234567"),
        ("08031234567", "+2348031234567"),
        ("+234 803 123 4567", "+2348031234567"),
        ("2348031234567", "+2348031234567"),
        ("8031234567", "+2348031234567"),
        ("00447911123456", "+447911123456"),
        ("+44 7911 123456", "+447911123456"),
        ("(0803) 123-4567", "+2348031234567"),
        ("123", None),
        ("", None),
        ("call me", None),
    ],
)
def test_phone_numbers_are_written_one_way(raw, want):
    assert normalize_phone(raw) == want


def test_emails_are_compared_without_case():
    assert normalize_email("  Bisi@MamaPut.NG ") == "bisi@mamaput.ng"
    assert normalize_email("not-an-email") is None


# --- Consent proof ----------------------------------------------------------------------------


def test_consent_is_recorded_with_when_and_how(api):
    s = register(api, "a@mamaput.ng")
    x = lead(api, s)
    assert x["marketing_consent"] is False and x["consent_at"] is None

    on = api.patch(f"/api/leads/{x['id']}", headers=h(s), json={"marketing_consent": True})
    assert on.json()["consent_source"] == "manual" and on.json()["consent_at"]
    off = api.patch(f"/api/leads/{x['id']}", headers=h(s), json={"marketing_consent": False})
    assert off.json()["consent_source"] is None and off.json()["consent_at"] is None

    acts = api.get(f"/api/leads/{x['id']}").json()["activities"]
    consent = [a for a in acts if a["kind"] == "consent"]
    assert [a["details"]["agreed"] for a in consent] == [False, True]
    # Saving the same value again does not add another record.
    api.patch(f"/api/leads/{x['id']}", headers=h(s), json={"marketing_consent": False})
    acts = api.get(f"/api/leads/{x['id']}").json()["activities"]
    assert len([a for a in acts if a["kind"] == "consent"]) == 2


def test_new_lead_with_consent_is_recorded(api):
    s = register(api, "a@mamaput.ng")
    x = lead(api, s, marketing_consent=True)
    assert x["consent_source"] == "manual"


def test_public_form_consent_is_recorded(api):
    s = register(api, "a@mamaput.ng")
    r = api.put(
        "/api/lead-form",
        headers=h(s),
        json={"title": "Talk to us", "intro": "", "thank_you": "Thanks", "enabled": True},
    )
    token = r.json()["token"]
    api.cookies.clear()
    api.post(
        f"/api/public/forms/{token}",
        json={"name": "Tolu", "email": "tolu@x.ng", "consent": True, "message": "hi"},
    )
    api.post(f"/api/public/forms/{token}", json={"name": "Femi", "email": "femi@x.ng"})
    s = register_again(api, "a@mamaput.ng")
    leads = {x["name"]: x for x in api.get("/api/leads").json()}
    assert leads["Tolu"]["consent_source"] == "web_form"
    assert leads["Femi"]["consent_source"] is None


def register_again(api, email):
    from tests.test_ai_tasks import PW

    r = api.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return r.json()


def test_import_reads_consent_and_tags(api):
    s = register(api, "a@mamaput.ng")
    csv = (
        "name,email,phone,consent,tags\n"
        "Ada,ada@x.ng,,yes,VIP;Lagos\n"
        "Bola,bola@x.ng,,no,Lagos\n"
        "Chi,,0803 000 1111,,\n"
    )
    r = api.post(
        "/api/leads/import",
        headers=h(s),
        files={"file": ("leads.csv", io.BytesIO(csv.encode()), "text/csv")},
    )
    assert r.json()["created"] == 3
    leads = {x["name"]: x for x in api.get("/api/leads").json()}
    assert leads["Ada"]["marketing_consent"] and leads["Ada"]["consent_source"] == "import"
    assert leads["Ada"]["tags"] == ["VIP", "Lagos"]
    assert not leads["Bola"]["marketing_consent"] and leads["Bola"]["tags"] == ["Lagos"]
    assert not leads["Chi"]["marketing_consent"]


# --- Who can be reached -----------------------------------------------------------------------


def test_reach_counts_only_people_who_may_be_contacted(api):
    s = register(api, "a@mamaput.ng")
    lead(api, s, name="Ada", email="ada@x.ng", marketing_consent=True, tags=["VIP"])
    lead(api, s, name="Bola", email="bola@x.ng", marketing_consent=False)  # no consent
    lead(api, s, name="Chi", phone=None, email="chi@x.ng", marketing_consent=True)
    lead(  # same address as Ada, written differently: one message only
        api, s, name="Ada again", email="ADA@x.ng", phone="0803 999 0000", marketing_consent=True
    )
    lead(
        api,
        s,
        name="Dayo",
        email="dayo@x.ng",
        phone="0805 111 2222",
        marketing_consent=True,
        stage="won",
    )
    api.post(
        "/api/messaging/do-not-contact",
        headers=h(s),
        json={"channel": "email", "values": "Dayo@x.ng"},
    )

    email = preview(api, s)["email"]
    assert email["matched"] == 5
    assert email["no_consent"] == 1 and email["do_not_contact"] == 1 and email["duplicates"] == 1
    assert email["eligible"] == 2
    names = {p["name"] for p in email["sample"]}
    assert len(names) == 2 and "Chi" in names and names & {"Ada", "Ada again"}

    sms = preview(api, s)["sms"]
    # Ada, Ada again and Dayo have phones and consent; Chi has no phone.
    assert sms["eligible"] == 3 and sms["no_address"] == 1

    assert preview(api, s, tags=["VIP"])["email"]["eligible"] == 1
    assert preview(api, s, stages=["won"])["email"]["eligible"] == 0
    assert preview(api, s, stages=["won"])["email"]["do_not_contact"] == 1


def test_leads_found_by_ai_are_left_out_until_they_agree(api, db):
    s = register(api, "a@mamaput.ng")
    x = lead(api, s, name="Found", email="found@x.ng")
    set_tenant_context(db, org_of(s), None)
    db.get(Lead, uuid.UUID(x["id"])).source = "found_by_ai"
    db.flush()
    assert preview(api, s, sources=["found_by_ai"])["email"]["eligible"] == 0
    assert preview(api, s, sources=["found_by_ai"])["email"]["no_consent"] == 1


def test_audiences_save_filters_and_show_reach(api):
    s = register(api, "a@mamaput.ng")
    lead(api, s, name="Ada", email="ada@x.ng", marketing_consent=True, tags=["VIP"])
    r = api.post(
        "/api/messaging/audiences",
        headers=h(s),
        json={"name": "VIP customers", "filters": {"tags": ["VIP", "VIP"]}},
    )
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["filters"]["tags"] == ["VIP"]
    assert a["reach"]["email"]["eligible"] == 1 and a["reach"]["sms"]["eligible"] == 1

    dup = api.post("/api/messaging/audiences", headers=h(s), json={"name": "VIP customers"})
    assert dup.status_code == 409

    listed = api.get("/api/messaging/audiences").json()
    assert listed[0]["reach"] == {"email": {"eligible": 1}, "sms": {"eligible": 1}}

    r = api.patch(
        f"/api/messaging/audiences/{a['id']}",
        headers=h(s),
        json={"filters": {"stages": ["won"]}},
    )
    assert r.json()["reach"]["email"]["eligible"] == 0
    assert api.delete(f"/api/messaging/audiences/{a['id']}", headers=h(s)).status_code == 204
    assert api.get("/api/messaging/audiences").json() == []


@pytest.mark.parametrize(
    "body",
    [
        {"name": ""},
        {"name": "x", "filters": {"stages": ["nope"]}},
        {"name": "x", "filters": {"sources": ["spam"]}},
        {"name": "x", "extra": 1},
    ],
)
def test_bad_audiences_are_refused(api, body):
    s = register(api, "a@mamaput.ng")
    assert api.post("/api/messaging/audiences", headers=h(s), json=body).status_code == 422


def test_overview_lists_tags_and_counts(api):
    s = register(api, "a@mamaput.ng")
    lead(api, s, name="Ada", email="ada@x.ng", marketing_consent=True, tags=["VIP", "Lagos"])
    lead(api, s, name="Bola", email="bola@x.ng", tags=["lagos"])
    o = api.get("/api/messaging/overview").json()
    assert o["leads"] == 2 and o["with_consent"] == 1
    assert o["tags"] == ["Lagos", "lagos", "VIP"]
    assert o["do_not_contact"] == {"email": 0, "sms": 0}


# --- Do-not-contact list ----------------------------------------------------------------------


def test_add_many_at_once(api):
    s = register(api, "a@mamaput.ng")
    r = api.post(
        "/api/messaging/do-not-contact",
        headers=h(s),
        json={"channel": "sms", "values": "0803 123 4567\n+2348031234567, 0805 555 6666\nhello"},
    )
    assert r.json() == {"added": 2, "already_listed": 1, "invalid": ["hello"]}
    again = api.post(
        "/api/messaging/do-not-contact",
        headers=h(s),
        json={"channel": "sms", "values": "08031234567"},
    )
    assert again.json()["already_listed"] == 1
    listed = api.get("/api/messaging/do-not-contact?channel=sms").json()
    assert listed["total"] == 2
    assert {i["value"] for i in listed["items"]} == {"+2348031234567", "+2348055556666"}
    assert api.get("/api/messaging/do-not-contact?q=555").json()["total"] == 1


def test_lead_page_shows_do_not_contact(api):
    s = register(api, "a@mamaput.ng")
    x = lead(api, s, email="ada@x.ng")
    api.post(
        "/api/messaging/do-not-contact",
        headers=h(s),
        json={"channel": "sms", "values": "+234 803 123 4567"},
    )
    assert api.get(f"/api/leads/{x['id']}").json()["do_not_contact"] == {
        "email": False,
        "sms": True,
    }


def test_peoples_own_opt_outs_cannot_be_removed(api, db):
    s = register(api, "a@mamaput.ng")
    api.post(
        "/api/messaging/do-not-contact",
        headers=h(s),
        json={"channel": "email", "values": "typo@x.ng"},
    )
    set_tenant_context(db, org_of(s), None)
    ws = db.scalar(select(Suppression.workspace_id))
    db.add(
        Suppression(
            organization_id=org_of(s),
            workspace_id=ws,
            channel="email",
            value="left@x.ng",
            reason="unsubscribed",
            note="",
        )
    )
    db.flush()
    items = {i["value"]: i for i in api.get("/api/messaging/do-not-contact").json()["items"]}
    assert items["left@x.ng"]["removable"] is False
    r = api.delete(f"/api/messaging/do-not-contact/{items['left@x.ng']['id']}", headers=h(s))
    assert r.status_code == 409
    r = api.delete(f"/api/messaging/do-not-contact/{items['typo@x.ng']['id']}", headers=h(s))
    assert r.status_code == 204


def test_staff_can_add_but_only_admins_remove(api, db):
    owner = register(api, "boss@mamaput.ng")
    staff = add_member(api, db, owner, "staff@mamaput.ng")
    r = api.post(
        "/api/messaging/do-not-contact",
        headers=h(staff),
        json={"channel": "email", "values": "x@x.ng"},
    )
    assert r.status_code == 201
    item = api.get("/api/messaging/do-not-contact").json()["items"][0]
    assert (
        api.delete(f"/api/messaging/do-not-contact/{item['id']}", headers=h(staff)).status_code
        == 403
    )


def test_viewer_cannot_change_audiences(api, db):
    owner = register(api, "boss@mamaput.ng")
    viewer = add_member(api, db, owner, "look@mamaput.ng", role="viewer")
    r = api.post("/api/messaging/audiences", headers=h(viewer), json={"name": "All"})
    assert r.status_code == 403
    assert api.get("/api/messaging/audiences").status_code == 200


def test_other_businesses_cannot_see_audiences_or_list(api, db):
    a = register(api, "a@mamaput.ng")
    aud = api.post("/api/messaging/audiences", headers=h(a), json={"name": "All"}).json()
    api.post(
        "/api/messaging/do-not-contact",
        headers=h(a),
        json={"channel": "email", "values": "secret@x.ng"},
    )
    register(api, "b@lagosbakes.ng", org="Lagos Bakes")
    assert api.get(f"/api/messaging/audiences/{aud['id']}").status_code == 404
    assert api.get("/api/messaging/audiences").json() == []
    assert api.get("/api/messaging/do-not-contact").json()["total"] == 0
    # And at the database level (Row-Level Security), not only in the code.
    set_tenant_context(
        db, uuid.UUID(api.get("/api/auth/me").json()["current_organization_id"]), None
    )
    assert db.scalars(select(Suppression)).all() == []
