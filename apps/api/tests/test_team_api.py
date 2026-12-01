"""Team invitations, roles and removal — including the safety rules."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.modules.team.models import Invitation

PW = "Team-Pass-Strong-1"


def register(api: TestClient, email: str, org: str = "Bright Agency", kind: str = "agency"):
    r = api.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": PW,
            "full_name": email.split("@")[0].title() + " Test",
            "organization_name": org,
            "organization_kind": kind,
        },
    )
    assert r.status_code == 201, r.text
    # Owners must confirm their email before inviting people.
    from app.modules.email.service import MEMORY_OUTBOX
    from tests.conftest import confirm_email

    confirm_email(api, MEMORY_OUTBOX, email)
    return r.json()


def login(api: TestClient, email: str) -> dict:
    api.cookies.clear()
    r = api.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return r.json()


def h(session: dict) -> dict[str, str]:
    return {"X-CSRF-Token": session["csrf_token"]}


def invite(api, session, email, role="member"):
    return api.post("/api/invitations", json={"email": email, "role": role}, headers=h(session))


def join_as_new(api, token, name="New Person"):
    api.cookies.clear()
    return api.post(
        "/api/invitations/accept-new", json={"token": token, "full_name": name, "password": PW}
    )


@pytest.fixture
def team(api):
    """Owner 'boss' with an admin and a member who joined through invitations."""
    boss = register(api, "boss@bright.ng")
    admin_token = invite(api, boss, "ada@bright.ng", "admin").json()["invite_token"]
    member_token = invite(api, boss, "kemi@bright.ng", "member").json()["invite_token"]
    assert join_as_new(api, admin_token, "Ada").status_code == 201
    assert join_as_new(api, member_token, "Kemi").status_code == 201
    boss = login(api, "boss@bright.ng")
    members = {m["email"]: m for m in api.get("/api/members").json()}
    return {"boss": boss, "members": members}


# --- Invitations -------------------------------------------------------------------------


def test_invite_new_person_who_joins_with_new_account(api):
    boss = register(api, "boss@bright.ng")
    r = invite(api, boss, "Kemi@Bright.ng", "member")
    assert r.status_code == 201
    token = r.json()["invite_token"]
    assert r.json()["email"] == "kemi@bright.ng"

    api.cookies.clear()
    preview = api.post("/api/invitations/preview", json={"token": token}).json()
    assert preview["organization_name"] == "Bright Agency" and preview["role"] == "member"

    joined = join_as_new(api, token, "Kemi")
    assert joined.status_code == 201
    body = joined.json()
    assert body["user"]["email"] == "kemi@bright.ng"
    assert [(o["name"], o["role"]) for o in body["organizations"]] == [("Bright Agency", "member")]
    assert len(api.get("/api/members").json()) == 2

    # The link cannot be used twice.
    assert join_as_new(api, token).status_code == 404


def test_existing_user_accepts_invitation_and_keeps_own_org(api):
    boss = register(api, "boss@bright.ng")
    register(api, "tunde@tundeshop.ng", org="Tunde Shop", kind="business")
    api.cookies.clear()
    boss = login(api, "boss@bright.ng")
    token = invite(api, boss, "tunde@tundeshop.ng", "viewer").json()["invite_token"]

    tunde = login(api, "tunde@tundeshop.ng")
    r = api.post("/api/invitations/accept", json={"token": token}, headers=h(tunde))
    assert r.status_code == 200
    orgs = sorted((o["name"], o["role"]) for o in r.json()["organizations"])
    assert orgs == [("Bright Agency", "viewer"), ("Tunde Shop", "owner")]
    assert api.get("/api/organizations/current").json()["name"] == "Bright Agency"


def test_invite_only_works_for_the_invited_email(api):
    boss = register(api, "boss@bright.ng")
    token = invite(api, boss, "kemi@bright.ng").json()["invite_token"]
    other = register(api, "intruder@evil.ng", org="Evil Co")
    r = api.post("/api/invitations/accept", json={"token": token}, headers=h(other))
    assert r.status_code == 403
    assert "different email" in r.json()["detail"]


def test_new_account_route_refuses_existing_email(api):
    boss = register(api, "boss@bright.ng")
    register(api, "kemi@bright.ng", org="Kemi Co")
    api.cookies.clear()
    boss = login(api, "boss@bright.ng")
    token = invite(api, boss, "kemi@bright.ng").json()["invite_token"]
    r = join_as_new(api, token)
    assert r.status_code == 409


@pytest.mark.parametrize(
    "bad_token",
    [
        "not-a-real-token-at-all-not-real-0000000",
        "00000000-0000-0000-0000-000000000000.abcdefghijklmnopqrstuvwxyz",
    ],
)
def test_bad_or_guessed_links_are_rejected(api, bad_token):
    r = api.post("/api/invitations/preview", json={"token": bad_token})
    assert r.status_code == 404


def test_tampered_link_pointing_at_other_org_is_rejected(api):
    a = register(api, "a@a-agency.ng", org="Agency A")
    token_a = invite(api, a, "x@x.ng").json()["invite_token"]
    b = register(api, "b@b-agency.ng", org="Agency B")
    org_b = b["current_organization_id"]
    forged = f"{org_b}.{token_a.split('.', 1)[1]}"
    assert api.post("/api/invitations/preview", json={"token": forged}).status_code == 404


def test_expired_and_revoked_invitations_do_not_work(api, db):
    boss = register(api, "boss@bright.ng")
    r1 = invite(api, boss, "late@bright.ng").json()
    r2 = invite(api, boss, "cancel@bright.ng").json()

    for inv in db.scalars(select(Invitation).where(Invitation.email == "late@bright.ng")):
        inv.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.flush()
    listed = {i["email"]: i["expired"] for i in api.get("/api/invitations").json()}
    assert listed == {"late@bright.ng": True, "cancel@bright.ng": False}

    assert api.delete(f"/api/invitations/{r2['id']}", headers=h(boss)).status_code == 204
    assert [i["email"] for i in api.get("/api/invitations").json()] == ["late@bright.ng"]
    assert join_as_new(api, r1["invite_token"]).status_code == 404
    assert join_as_new(api, r2["invite_token"]).status_code == 404


def test_reinviting_replaces_the_old_link(api):
    boss = register(api, "boss@bright.ng")
    old = invite(api, boss, "kemi@bright.ng").json()["invite_token"]
    new = invite(api, boss, "kemi@bright.ng", "admin").json()["invite_token"]
    assert len(api.get("/api/invitations").json()) == 1
    assert join_as_new(api, old).status_code == 404
    assert join_as_new(api, new).json()["organizations"][0]["role"] == "admin"


def test_cannot_invite_existing_member(api, team):
    r = invite(api, team["boss"], "ada@bright.ng")
    assert r.status_code == 409


def test_invitation_token_is_stored_hashed(api, db):
    boss = register(api, "boss@bright.ng")
    token = invite(api, boss, "kemi@bright.ng").json()["invite_token"]
    stored = db.scalar(select(Invitation.token_hash))
    assert token not in stored and len(stored) == 64


def test_other_org_cannot_see_or_revoke_invitations(api):
    a = register(api, "a@a-agency.ng", org="Agency A")
    inv = invite(api, a, "x@x.ng").json()
    b = register(api, "b@b-agency.ng", org="Agency B")
    assert api.get("/api/invitations").json() == []
    assert api.delete(f"/api/invitations/{inv['id']}", headers=h(b)).status_code == 404


# --- Roles and permissions --------------------------------------------------------------


def test_member_and_viewer_cannot_manage_team(api, team):
    kemi = login(api, "kemi@bright.ng")
    assert invite(api, kemi, "x@x.ng").status_code == 403
    assert api.get("/api/invitations").status_code == 403
    ada_id = team["members"]["ada@bright.ng"]["id"]
    r = api.patch(f"/api/members/{ada_id}", json={"role": "viewer"}, headers=h(kemi))
    assert r.status_code == 403
    assert api.delete(f"/api/members/{ada_id}", headers=h(kemi)).status_code == 403
    # But members can see the team list.
    assert len(api.get("/api/members").json()) == 3


def test_admin_can_manage_members_but_not_owners(api, team):
    ada = login(api, "ada@bright.ng")
    kemi_id = team["members"]["kemi@bright.ng"]["id"]
    boss_id = team["members"]["boss@bright.ng"]["id"]

    r = api.patch(f"/api/members/{kemi_id}", json={"role": "viewer"}, headers=h(ada))
    assert r.status_code == 200 and r.json()["role"] == "viewer"

    assert invite(api, ada, "new@bright.ng", "owner").status_code == 403
    r = api.patch(f"/api/members/{kemi_id}", json={"role": "owner"}, headers=h(ada))
    assert r.status_code == 403
    r = api.patch(f"/api/members/{boss_id}", json={"role": "member"}, headers=h(ada))
    assert r.status_code == 403
    assert api.delete(f"/api/members/{boss_id}", headers=h(ada)).status_code == 403


def test_nobody_changes_their_own_role(api, team):
    ada = login(api, "ada@bright.ng")
    ada_id = team["members"]["ada@bright.ng"]["id"]
    r = api.patch(f"/api/members/{ada_id}", json={"role": "owner"}, headers=h(ada))
    assert r.status_code == 403


def test_organisation_always_keeps_an_owner(api, team):
    boss = team["boss"]
    boss_id = team["members"]["boss@bright.ng"]["id"]
    assert api.delete(f"/api/members/{boss_id}", headers=h(boss)).status_code == 409

    # With a second owner, the first one may leave.
    ada_id = team["members"]["ada@bright.ng"]["id"]
    r = api.patch(f"/api/members/{ada_id}", json={"role": "owner"}, headers=h(boss))
    assert r.status_code == 200
    assert api.delete(f"/api/members/{boss_id}", headers=h(boss)).status_code == 204

    ada = login(api, "ada@bright.ng")
    r = api.patch(
        f"/api/members/{team['members']['kemi@bright.ng']['id']}",
        json={"role": "owner"},
        headers=h(ada),
    )
    assert r.status_code == 200


def test_disabled_member_loses_access_and_can_be_restored(api, team):
    boss = team["boss"]
    kemi_id = team["members"]["kemi@bright.ng"]["id"]
    r = api.patch(f"/api/members/{kemi_id}", json={"status": "disabled"}, headers=h(boss))
    assert r.status_code == 200

    login(api, "kemi@bright.ng")
    assert api.get("/api/workspaces").status_code == 403

    boss = login(api, "boss@bright.ng")
    r = api.patch(f"/api/members/{kemi_id}", json={"status": "active"}, headers=h(boss))
    assert r.status_code == 200
    kemi = login(api, "kemi@bright.ng")
    api.post(
        "/api/auth/switch-organization",
        json={"organization_id": boss["current_organization_id"]},
        headers=h(kemi),
    )
    assert api.get("/api/workspaces").status_code == 200


def test_removed_member_loses_access_on_next_request(api, team):
    kemi = login(api, "kemi@bright.ng")
    kemi_cookie = api.cookies.get("wmhq_session")
    assert api.get("/api/workspaces").status_code == 200

    boss = login(api, "boss@bright.ng")
    kemi_id = team["members"]["kemi@bright.ng"]["id"]
    assert api.delete(f"/api/members/{kemi_id}", headers=h(boss)).status_code == 204

    api.cookies.clear()
    api.cookies.set("wmhq_session", kemi_cookie)
    assert api.get("/api/workspaces").status_code == 403
    assert kemi  # still signed in, just no access to this organisation


def test_member_can_leave(api, team):
    kemi = login(api, "kemi@bright.ng")
    kemi_id = team["members"]["kemi@bright.ng"]["id"]
    assert api.delete(f"/api/members/{kemi_id}", headers=h(kemi)).status_code == 204
    assert api.get("/api/workspaces").status_code == 403


def test_other_org_cannot_touch_members(api, team):
    outsider = register(api, "x@other.ng", org="Other Agency")
    kemi_id = team["members"]["kemi@bright.ng"]["id"]
    r = api.patch(f"/api/members/{kemi_id}", json={"role": "viewer"}, headers=h(outsider))
    assert r.status_code == 404
    assert api.delete(f"/api/members/{kemi_id}", headers=h(outsider)).status_code == 404
    assert [m["email"] for m in api.get("/api/members").json()] == ["x@other.ng"]


# --- Regression: a user's memberships in OTHER organisations must not leak in ----------


def test_team_list_shows_only_this_organisations_members(api, team):
    """Ada also owns her own agency; that must not appear in Bright's team list."""
    ada = login(api, "ada@bright.ng")
    r = api.post(
        "/api/organizations", json={"name": "Ada Studio", "kind": "agency"}, headers=h(ada)
    )
    assert r.status_code == 201
    bright_id = team["boss"]["current_organization_id"]
    api.post("/api/auth/switch-organization", json={"organization_id": bright_id}, headers=h(ada))
    emails = sorted(m["email"] for m in api.get("/api/members").json())
    assert emails == ["ada@bright.ng", "boss@bright.ng", "kemi@bright.ng"]


def test_owner_elsewhere_does_not_count_as_owner_here(api, team):
    """Boss also owns a second org. He is still the LAST owner of Bright, so cannot leave."""
    boss = team["boss"]
    bright_id = boss["current_organization_id"]
    r = api.post("/api/organizations", json={"name": "Boss Two", "kind": "agency"}, headers=h(boss))
    assert r.status_code == 201
    api.post("/api/auth/switch-organization", json={"organization_id": bright_id}, headers=h(boss))
    boss_id = team["members"]["boss@bright.ng"]["id"]
    assert api.delete(f"/api/members/{boss_id}", headers=h(boss)).status_code == 409


def test_cannot_act_on_own_membership_in_another_org_from_here(api, team):
    """Kemi owns 'Kemi Co'. While in Bright, she must not be able to touch that membership."""
    kemi = login(api, "kemi@bright.ng")
    api.post("/api/organizations", json={"name": "Kemi Co"}, headers=h(kemi))
    me = api.get("/api/auth/me").json()
    kemi_co = next(o for o in me["organizations"] if o["name"] == "Kemi Co")["id"]
    api.post("/api/auth/switch-organization", json={"organization_id": kemi_co}, headers=h(kemi))
    own_in_kemi_co = api.get("/api/members").json()[0]["id"]

    bright_id = team["boss"]["current_organization_id"]
    api.post("/api/auth/switch-organization", json={"organization_id": bright_id}, headers=h(kemi))
    assert api.delete(f"/api/members/{own_in_kemi_co}", headers=h(kemi)).status_code == 403
    # Kemi Co still has its owner.
    api.post("/api/auth/switch-organization", json={"organization_id": kemi_co}, headers=h(kemi))
    assert len(api.get("/api/members").json()) == 1


def test_org_picker_still_lists_all_my_organisations(api, team):
    ada = login(api, "ada@bright.ng")
    api.post("/api/organizations", json={"name": "Ada Studio", "kind": "agency"}, headers=h(ada))
    names = sorted(o["name"] for o in api.get("/api/auth/me").json()["organizations"])
    assert names == ["Ada Studio", "Bright Agency"]


def test_unconfirmed_email_cannot_invite(api):
    r = api.post(
        "/api/auth/register",
        json={
            "email": "new@fresh.ng",
            "password": PW,
            "full_name": "New Owner",
            "organization_name": "Fresh Co",
        },
    )
    r = invite(api, r.json(), "someone@fresh.ng")
    assert r.status_code == 403 and "Confirm your own email" in r.json()["detail"]


def test_invitation_is_emailed_with_working_link(api, outbox):
    boss = register(api, "boss@bright.ng")
    r = invite(api, boss, "kemi@bright.ng", "admin")
    mail = [m for m in outbox if m.template == "invitation"][-1]
    assert mail.to == "kemi@bright.ng"
    assert "Bright Agency" in mail.subject and "admin" in mail.text
    assert mail.links["invite"].startswith("http://testserver-web/invite?token=")
    from tests.conftest import last_link

    assert last_link(outbox, "kemi@bright.ng", "invite") == r.json()["invite_token"]
    assert join_as_new(api, last_link(outbox, "kemi@bright.ng", "invite")).status_code == 201
