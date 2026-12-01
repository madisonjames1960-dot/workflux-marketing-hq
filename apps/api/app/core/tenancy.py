"""Tenant context for Row-Level Security.

Every database transaction tells PostgreSQL which organisation and user it acts for,
using transaction-local settings:

    app.current_org_id   -> rows of this organisation only
    app.current_user_id  -> lets a user see their own memberships across organisations

The settings are transaction-local (`set_config(..., true)`), so they disappear at the end
of each transaction and can never leak to another request through the connection pool.
The `after_begin` listener re-applies them at the start of every new transaction.
"""

import uuid

from sqlalchemy import event, text
from sqlalchemy.orm import Session

ORG_KEY = "tenant_org_id"
USER_KEY = "tenant_user_id"

_SET_SQL = text(
    "SELECT set_config('app.current_org_id', :org, true), "
    "set_config('app.current_user_id', :usr, true)"
)


def _apply(session: Session, connection) -> None:
    org = session.info.get(ORG_KEY)
    usr = session.info.get(USER_KEY)
    connection.execute(_SET_SQL, {"org": str(org) if org else "", "usr": str(usr) if usr else ""})


def set_tenant_context(
    session: Session, org_id: uuid.UUID | None, user_id: uuid.UUID | None = None
) -> None:
    """Act as `user_id` inside organisation `org_id` from now on in this session.

    Pending changes are flushed first, so they are written under the context they were
    made in, never under the next one.
    """
    if session.new or session.dirty or session.deleted:
        session.flush()
    session.info[ORG_KEY] = org_id
    session.info[USER_KEY] = user_id
    _apply(session, session.connection())


def clear_tenant_context(session: Session) -> None:
    set_tenant_context(session, None, None)


@event.listens_for(Session, "after_begin")
def _reapply_on_new_transaction(session: Session, transaction, connection) -> None:
    if ORG_KEY in session.info or USER_KEY in session.info:
        _apply(session, connection)
