"""Phase 2: business profile, brand profile, workspaces, brand builder, brand guide."""

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.tenancy import set_tenant_context
from app.modules.audit.models import AuditEvent
from app.modules.business.models import BrandProfile, BusinessProfile
from app.modules.organizations.models import Workspace

PW = "Business-Pass-Strong-3"


def register(api, email, org="Mama Put Kitchen", kind="business"):
    api.cookies.clear()
    r = api.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": PW,
            "full_name": "Owner Test",
            "organization_name": org,
            "organization_kind": kind,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def h(s):
    return {"X-CSRF-Token": s["csrf_token"]}


def patch(api, s, body, path="/api/business-profile"):
    return api.patch(path, json=body, headers=h(s))


FULL = {
    "business_name": "Mama Put Kitchen",
    "industry": "food_restaurants",
    "description": "Home-style Nigerian food: amala, jollof, swallow and soups.",
    "website": "https://mamaput.ng",
    "headquarters": "Ibadan, Nigeria",
    "operating_markets": ["Ibadan", "Lagos"],
    "products_services": [
        {"name": "Amala and ewedu", "description": "Daily special", "price": "₦3,500"}
    ],
    "target_customers": "Office workers and families who want home-style food",
    "customer_demographics": {
        "age_ranges": ["25_34", "35_44"],
        "genders": ["everyone"],
        "income_levels": ["middle"],
        "notes": "",
    },
    "competitors": [{"name": "Iya Basira", "notes": "Busy at lunch"}],
    "marketing_objectives": ["sales", "brand_awareness"],
    "marketing_channels": ["instagram", "whatsapp"],
    "monthly_budget": "150000.00",
    "budget_currency": "NGN",
}


# --- Saving step by step ---------------------------------------------------------------


def test_new_workspace_starts_empty_without_writing(api, db):
    register(api, "a@mamaput.ng")
    r = api.get("/api/business-profile")
    assert r.status_code == 200
    body = r.json()
    assert body["business_name"] is None and body["products_services"] == []
    assert body["progress_percent"] == 0 and body["ready_to_complete"] is False
    assert db.scalar(select(func.count()).select_from(BusinessProfile)) == 0


def test_wizard_saves_one_step_at_a_time(api, db):
    s = register(api, "a@mamaput.ng")
    r = patch(
        api,
        s,
        {
            "business_name": "Mama Put Kitchen",
            "industry": "food_restaurants",
            "description": "Home-style food",
            "onboarding_step": 1,
        },
    )
    assert r.status_code == 200
    assert r.json()["checklist"][0]["done"] is True
    r = patch(api, s, {"products_services": FULL["products_services"], "onboarding_step": 2})
    body = r.json()
    # Earlier answers are kept when a later step is saved.
    assert body["business_name"] == "Mama Put Kitchen" and body["onboarding_step"] == 2
    assert body["ready_to_complete"] is False

    early = api.post("/api/business-profile/complete", headers=h(s))
    assert early.status_code == 400 and "Who your customers are" in early.json()["detail"]

    patch(api, s, FULL)
    done = api.post("/api/business-profile/complete", headers=h(s))
    assert done.status_code == 200
    assert done.json()["onboarding_completed_at"] is not None
    assert done.json()["progress_percent"] == 100
    assert done.json()["website"] == "https://mamaput.ng/"


def test_changes_are_audited_by_field_name(api, db):
    s = register(api, "a@mamaput.ng")
    patch(api, s, {"business_name": "Mama Put", "industry": "food_restaurants"})
    set_tenant_context(db, uuid.UUID(s["current_organization_id"]), None)
    ev = db.scalar(select(AuditEvent).where(AuditEvent.action == "business_profile.updated"))
    assert ev.details == {"fields": ["business_name", "industry"]}


def test_lists_can_be_cleared(api):
    s = register(api, "a@mamaput.ng")
    patch(api, s, {"competitors": [{"name": "X"}]})
    assert patch(api, s, {"competitors": []}).json()["competitors"] == []


# --- Input checks ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"industry": "space_mining"},
        {"website": "javascript:alert(1)"},
        {"website": "ftp://files.example.org"},
        {"business_name": "Bad\x00name"},
        {"marketing_channels": ["carrier_pigeon"]},
        {"marketing_objectives": ["world_domination"]},
        {"operating_markets": [f"Market {i}" for i in range(31)]},
        {"monthly_budget": "-5"},
        {"budget_currency": "BTC"},
        {"customer_demographics": {"age_ranges": ["0_1"]}},
        {"products_services": [{"name": ""}]},
        {"is_admin": True},
    ],
)
def test_bad_input_is_refused(api, body):
    s = register(api, "a@mamaput.ng")
    assert patch(api, s, body).status_code == 422


def test_budget_needs_currency(api):
    s = register(api, "a@mamaput.ng")
    r = patch(api, s, {"monthly_budget": "50000"})
    assert r.status_code == 400 and "currency" in r.json()["detail"]
    assert patch(api, s, {"monthly_budget": "50000", "budget_currency": "NGN"}).status_code == 200
    assert patch(api, s, {"monthly_budget": "60000"}).status_code == 200  # currency already set


def test_repeated_codes_are_removed(api):
    s = register(api, "a@mamaput.ng")
    r = patch(api, s, {"marketing_channels": ["instagram", "instagram", "email"]})
    assert r.json()["marketing_channels"] == ["instagram", "email"]


# --- Permissions -----------------------------------------------------------------------


def test_member_can_read_but_not_change(api, db):
    from app.modules.identity.models import User
    from app.modules.organizations.service import add_member

    owner = register(api, "boss@mamaput.ng")
    patch(api, owner, {"business_name": "Mama Put Kitchen"})
    org_id = uuid.UUID(owner["current_organization_id"])
    staff = register(api, "staff@mamaput.ng", org="Staff Own")
    set_tenant_context(db, org_id, None)
    boss = db.scalar(select(User).where(User.email == "boss@mamaput.ng"))
    staff_user = db.scalar(select(User).where(User.email == "staff@mamaput.ng"))
    add_member(db, organization_id=org_id, actor=boss, user=staff_user, role_key="member")
    db.flush()
    api.post(
        "/api/auth/switch-organization", json={"organization_id": str(org_id)}, headers=h(staff)
    )

    assert api.get("/api/business-profile").json()["business_name"] == "Mama Put Kitchen"
    assert patch(api, staff, {"business_name": "Hijacked"}).status_code == 403
    assert patch(api, staff, {"tagline": "x"}, "/api/brand-profile").status_code == 403
    assert api.post("/api/business-profile/complete", headers=h(staff)).status_code == 403


# --- Separation between businesses and workspaces --------------------------------------


def test_two_businesses_never_see_each_others_profile(api):
    a = register(api, "a@a-food.ng", org="A Foods")
    patch(api, a, {"business_name": "A Foods Secret Menu"})
    a_cookie = api.cookies.get("wmhq_session")
    b = register(api, "b@b-food.ng", org="B Foods")
    assert api.get("/api/business-profile").json()["business_name"] is None
    patch(api, b, {"business_name": "B Foods"})
    api.cookies.clear()
    api.cookies.set("wmhq_session", a_cookie)
    assert api.get("/api/business-profile").json()["business_name"] == "A Foods Secret Menu"


def test_database_refuses_profile_in_another_org_or_workspace(api, db):
    a = register(api, "a@a-food.ng", org="A Foods")
    b = register(api, "b@b-food.ng", org="B Foods")
    org_a, org_b = uuid.UUID(a["current_organization_id"]), uuid.UUID(b["current_organization_id"])
    set_tenant_context(db, org_b, None)
    ws_b = db.scalar(select(Workspace.id))

    # Writing a row for organisation B while working in A: refused (B's workspace is not even
    # visible to the guard, and RLS would refuse the row too).
    set_tenant_context(db, org_a, None)
    db.add(BusinessProfile(organization_id=org_b, workspace_id=ws_b))
    with pytest.raises(DBAPIError, match="row-level security|another organisation"):
        db.flush()
    db.rollback()

    # Organisation A's row pointing at B's workspace: refused by the workspace guard.
    set_tenant_context(db, org_a, None)
    db.add(BusinessProfile(organization_id=org_a, workspace_id=ws_b))
    with pytest.raises(IntegrityError, match="another organisation"):
        db.flush()
    db.rollback()


def test_agency_has_a_separate_profile_per_client(api):
    s = register(api, "boss@bright.ng", org="Bright Agency", kind="agency")
    patch(api, s, {"business_name": "Bright Agency itself"})
    client = api.post("/api/workspaces", json={"name": "Amala Ibadan"}, headers=h(s))
    # Agency owner confirms email first? Not needed for workspaces.
    assert client.status_code == 201, client.text
    client_id = client.json()["id"]

    r = api.post(f"/api/workspaces/{client_id}/select", headers=h(s))
    assert (
        r.status_code == 200 and api.get("/api/workspaces/current").json()["name"] == "Amala Ibadan"
    )
    assert api.get("/api/business-profile").json()["business_name"] is None
    patch(api, s, {"business_name": "Amala Ibadan"})
    assert patch(api, s, {"tagline": "Taste of home"}, "/api/brand-profile").status_code == 200

    hq = [w for w in api.get("/api/workspaces").json() if w["is_default"]][0]
    api.post(f"/api/workspaces/{hq['id']}/select", headers=h(s))
    assert api.get("/api/business-profile").json()["business_name"] == "Bright Agency itself"
    assert api.get("/api/brand-profile").json()["tagline"] is None


def test_cannot_select_another_orgs_workspace(api, db):
    other = register(api, "x@other.ng", org="Other Org")
    set_tenant_context(db, uuid.UUID(other["current_organization_id"]), None)
    other_ws = db.scalar(select(Workspace.id))
    me = register(api, "me@mine.ng", org="Mine")
    assert api.post(f"/api/workspaces/{other_ws}/select", headers=h(me)).status_code == 404
    assert api.get("/api/workspaces/current").json()["name"] == "Main"


def test_switching_organisation_resets_the_workspace(api):
    s = register(api, "boss@bright.ng", org="Bright Agency", kind="agency")
    c = api.post("/api/workspaces", json={"name": "Client X"}, headers=h(s)).json()
    api.post(f"/api/workspaces/{c['id']}/select", headers=h(s))
    second = api.post("/api/organizations", json={"name": "Second Co"}, headers=h(s)).json()
    api.post("/api/auth/switch-organization", json={"organization_id": second["id"]}, headers=h(s))
    assert api.get("/api/workspaces/current").json()["name"] == "Main"


# --- Brand profile, builder and guide --------------------------------------------------


def test_brand_profile_checks_colours_and_tone(api):
    s = register(api, "a@mamaput.ng")
    bad = [
        {"colours": [{"name": "Red", "hex": "red"}]},
        {"colours": [{"name": "Red", "hex": "#FF000"}]},
        {"tone_traits": ["grumpy"]},
        {"values": ["x" * 81]},
    ]
    for body in bad:
        assert patch(api, s, body, "/api/brand-profile").status_code == 422, body
    ok = patch(
        api,
        s,
        {
            "has_guidelines": False,
            "tagline": "Taste of home",
            "tone_traits": ["warm", "simple"],
            "colours": [{"name": "Pepper red", "hex": "#C2410C", "usage": "Buttons"}],
        },
        "/api/brand-profile",
    )
    assert ok.status_code == 200 and ok.json()["colours"][0]["hex"] == "#C2410C"


def test_brand_builder_suggests_from_industry_and_tone(api):
    s = register(api, "a@mamaput.ng")
    patch(
        api,
        s,
        {
            "business_name": "Mama Put",
            "industry": "food_restaurants",
            "target_customers": "busy office workers",
        },
    )
    patch(api, s, {"tone_traits": ["warm", "simple"]}, "/api/brand-profile")
    sug = api.get("/api/brand-builder/suggestions").json()
    assert sug["colours"][0]["hex"] == "#C2410C"  # food palette
    assert "Thank people often" in sug["tone_do"] and "Write long paragraphs" in sug["tone_dont"]
    assert sug["mission_starter"].startswith("Mama Put helps busy office workers")


def test_brand_guide_lists_what_is_missing_then_is_complete(api):
    s = register(api, "a@mamaput.ng")
    guide = api.get("/api/brand-guide").json()
    assert "Tagline" in guide["missing"] and "Products and services" in guide["missing"]
    patch(api, s, FULL)
    patch(
        api,
        s,
        {
            "tagline": "Taste of home",
            "tone_traits": ["warm"],
            "colours": [{"name": "Red", "hex": "#C2410C"}],
        },
        "/api/brand-profile",
    )
    guide = api.get("/api/brand-guide").json()
    assert guide["missing"] == []
    assert guide["industry_label"] == "Food and restaurants"
    assert guide["channel_labels"] == ["Instagram", "WhatsApp"]
    assert guide["workspace"]["name"] == "Main"


def test_catalog_is_available(api):
    register(api, "a@mamaput.ng")
    c = api.get("/api/onboarding/catalog").json()
    codes = {i["code"] for i in c["industries"]}
    assert {"food_restaurants", "cleaning_home_services", "other"} <= codes
    assert {"code": "NGN", "label": "Naira (₦)"} in c["currencies"]


def test_rows_are_unique_per_workspace(api, db):
    s = register(api, "a@mamaput.ng")
    patch(api, s, {"business_name": "One"})
    patch(api, s, {"business_name": "Two"})
    patch(api, s, {"tagline": "a"}, "/api/brand-profile")
    patch(api, s, {"tagline": "b"}, "/api/brand-profile")
    set_tenant_context(db, uuid.UUID(s["current_organization_id"]), None)
    assert db.scalar(select(func.count()).select_from(BusinessProfile)) == 1
    assert db.scalar(select(func.count()).select_from(BrandProfile)) == 1
