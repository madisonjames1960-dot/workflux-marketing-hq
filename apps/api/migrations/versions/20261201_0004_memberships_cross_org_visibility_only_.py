"""memberships: cross-org visibility only when no organisation is selected

Before: a user could see their own memberships in every organisation, even while working
inside one. That leaked into tenant queries (team list, last-owner count). Now those rows
are only visible in "organisation picker" mode (no organisation selected).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-01 19:59:25.792054
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0004'
down_revision: str | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    DROP POLICY mem_select ON memberships;
    CREATE POLICY mem_select ON memberships FOR SELECT USING (
      organization_id = app_current_org()
      OR (app_current_org() IS NULL AND user_id = app_current_user()));
    """)


def downgrade() -> None:
    op.execute("""
    DROP POLICY mem_select ON memberships;
    CREATE POLICY mem_select ON memberships FOR SELECT
      USING (organization_id = app_current_org() OR user_id = app_current_user());
    """)
