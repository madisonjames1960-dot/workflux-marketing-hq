"""Acceptance test B: two organisations operate independently without seeing each other's data.

These tests talk to a real PostgreSQL database, so they prove the Row-Level Security
policies themselves, not just the Python code.
"""

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.tenancy import clear_tenant_context, set_tenant_context
from app.modules.audit.models import AuditEvent
from app.modules.organizations.models import Membership, Organization, Role, Workspace
from app.modules.organizations.service import (
    OrganizationError,
    add_member,
    create_organization,
    list_my_organizations,
)


@pytest.fixture
def two_orgs(db, make_user):
    alice = make_user("alice@acme.test", "Alice")
    bola = make_user("bola@lagosbakes.test", "Bola")
    acme = create_organization(db, owner=alice, name="Acme Ltd")
    bakes = create_organization(db, owner=bola, name="Lagos Bakes", kind="agency")
    return {"alice": alice, "bola": bola, "acme": acme, "bakes": bakes}


def count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


def test_app_database_role_cannot_bypass_rls(db):
    row = db.execute(
        text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
    ).one()
    assert row == (False, False)


def test_each_org_sees_only_its_own_rows(db, two_orgs):
    acme, bakes, alice, bola = (two_orgs[k] for k in ("acme", "bakes", "alice", "bola"))

    set_tenant_context(db, acme.id, alice.id)
    assert {w.organization_id for w in db.scalars(select(Workspace))} == {acme.id}
    assert {m.organization_id for m in db.scalars(select(Membership))} == {acme.id}
    assert {e.organization_id for e in db.scalars(select(AuditEvent))} == {acme.id}
    assert [o.id for o in db.scalars(select(Organization))] == [acme.id]

    set_tenant_context(db, bakes.id, bola.id)
    assert {w.organization_id for w in db.scalars(select(Workspace))} == {bakes.id}
    assert [o.id for o in db.scalars(select(Organization))] == [bakes.id]


def test_cannot_read_other_org_row_even_by_exact_id(db, two_orgs):
    set_tenant_context(db, two_orgs["acme"].id, two_orgs["alice"].id)
    assert db.get(Organization, two_orgs["bakes"].id, populate_existing=True) is None
    assert db.scalar(select(Organization).where(Organization.slug == "lagos-bakes")) is None


def test_no_context_means_no_tenant_rows(db, two_orgs):
    clear_tenant_context(db)
    for model in (Organization, Workspace, Membership, AuditEvent):
        assert count(db, model) == 0


def test_cannot_insert_rows_into_another_org(db, two_orgs):
    set_tenant_context(db, two_orgs["acme"].id, two_orgs["alice"].id)
    db.add(Workspace(organization_id=two_orgs["bakes"].id, name="Sneaky", slug="sneaky"))
    with pytest.raises(DBAPIError, match="row-level security"):
        db.flush()
    db.rollback()


def test_cannot_update_or_delete_another_orgs_rows(db, two_orgs):
    set_tenant_context(db, two_orgs["acme"].id, two_orgs["alice"].id)
    result = db.execute(
        update(Organization)
        .where(Organization.id == two_orgs["bakes"].id)
        .values(name="Hacked")
        .execution_options(synchronize_session=False)
    )
    assert result.rowcount == 0
    deleted = db.execute(
        text("DELETE FROM workspaces WHERE organization_id = :o"), {"o": two_orgs["bakes"].id}
    )
    assert deleted.rowcount == 0

    set_tenant_context(db, two_orgs["bakes"].id, two_orgs["bola"].id)
    assert db.scalar(select(Organization.name)) == "Lagos Bakes"
    assert count(db, Workspace) == 1


def test_user_in_two_orgs_lists_both_but_reads_data_of_one(db, two_orgs):
    acme, bakes, alice, bola = (two_orgs[k] for k in ("acme", "bakes", "alice", "bola"))
    set_tenant_context(db, bakes.id, bola.id)
    add_member(db, organization_id=bakes.id, actor=bola, user=alice, role_key="member")

    names = [o.name for o in list_my_organizations(db, alice.id)]
    assert names == ["Acme Ltd", "Lagos Bakes"]
    # Listing orgs gives no access to their content.
    assert count(db, Workspace) == 0

    set_tenant_context(db, acme.id, alice.id)
    assert {w.organization_id for w in db.scalars(select(Workspace))} == {acme.id}


def test_outsider_lists_no_organizations(db, two_orgs, make_user):
    stranger = make_user("stranger@nowhere.test")
    assert list_my_organizations(db, stranger.id) == []


def test_system_roles_visible_but_not_changeable(db, two_orgs):
    set_tenant_context(db, two_orgs["acme"].id, two_orgs["alice"].id)
    keys = {r.key for r in db.scalars(select(Role).where(Role.organization_id.is_(None)))}
    assert keys == {"owner", "admin", "member", "viewer"}
    result = db.execute(
        update(Role)
        .where(Role.key == "owner")
        .values(name="Hijacked")
        .execution_options(synchronize_session=False)
    )
    assert result.rowcount == 0


def test_membership_cannot_use_another_orgs_custom_role(db, two_orgs, make_user):
    acme, bakes, alice, bola = (two_orgs[k] for k in ("acme", "bakes", "alice", "bola"))
    set_tenant_context(db, bakes.id, bola.id)
    custom = Role(organization_id=bakes.id, key="editor", name="Editor")
    db.add(custom)
    db.flush()
    custom_id = custom.id

    set_tenant_context(db, acme.id, alice.id)
    newbie = make_user("newbie@acme.test")
    db.add(Membership(organization_id=acme.id, user_id=newbie.id, role_id=custom_id))
    with pytest.raises(IntegrityError, match="another organisation"):
        db.flush()
    db.rollback()


def test_audit_log_cannot_be_changed_or_deleted(db, two_orgs):
    set_tenant_context(db, two_orgs["acme"].id, two_orgs["alice"].id)
    event = db.scalars(select(AuditEvent)).one()
    changed = db.execute(
        text("UPDATE audit_events SET action = 'x' WHERE id = :i"), {"i": event.id}
    )
    removed = db.execute(text("DELETE FROM audit_events WHERE id = :i"), {"i": event.id})
    assert (changed.rowcount, removed.rowcount) == (0, 0)
    assert db.scalar(select(AuditEvent.action).where(AuditEvent.id == event.id)) == (
        "organization.created"
    )


def test_audit_log_has_append_only_trigger_as_second_lock(db):
    triggers = db.scalars(
        text("SELECT tgname FROM pg_trigger WHERE tgrelid = 'audit_events'::regclass")
    ).all()
    assert "audit_events_append_only" in triggers


def test_context_survives_commit_and_does_not_leak(migrated_engine, make_user, db):
    """After a commit the context is re-applied; a fresh session starts with none."""
    from sqlalchemy.orm import Session

    alice = make_user("carol@acme.test")
    acme = create_organization(db, owner=alice, name="Carol Co")
    db.commit()  # releases the savepoint; the outer test transaction still rolls back
    assert db.scalar(select(Organization.id)) == acme.id

    with Session(migrated_engine) as other:
        assert other.execute(text("SELECT app_current_org()")).scalar() is None


@pytest.mark.parametrize(
    ("name", "slug", "kind"),
    [("A", None, "business"), ("Good Name", "Bad Slug!", "business"), ("Good", None, "x")],
)
def test_create_organization_validates_input(db, make_user, name, slug, kind):
    owner = make_user("val@x.test")
    with pytest.raises(OrganizationError):
        create_organization(db, owner=owner, name=name, slug=slug, kind=kind)


def test_duplicate_email_rejected_case_insensitive(db, make_user):
    make_user("Same@Example.test")
    with pytest.raises(IntegrityError):
        make_user("same@example.TEST")
    db.rollback()
