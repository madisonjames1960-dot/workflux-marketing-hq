"""monid lead finder

Lets a workspace connect its own Monid key (connected_accounts.provider 'monid') and marks
leads it found that way (leads.source 'found_by_ai'). Leads get two optional fields, job
title and LinkedIn link (found people have no email or phone, so the link is how duplicates
are spotted). No existing data is changed.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-15 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_SOURCES = (
    "manual", "web_form", "whatsapp", "instagram", "facebook", "referral", "walk_in",
    "phone", "email", "ads", "import", "other",
)
NEW_SOURCES = (*OLD_SOURCES, "found_by_ai")
OLD_PROVIDERS = ("webhook", "facebook_page")
NEW_PROVIDERS = (*OLD_PROVIDERS, "monid")


def _swap(table: str, name: str, column: str, values: tuple[str, ...]) -> None:
    op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
    op.create_check_constraint(name, table, f"{column} IN {values}")


def upgrade() -> None:
    _swap("leads", "source_valid", "source", NEW_SOURCES)
    _swap("connected_accounts", "provider_valid", "provider", NEW_PROVIDERS)
    op.add_column("leads", sa.Column("job_title", sa.String(length=200), nullable=True))
    op.add_column("leads", sa.Column("linkedin_url", sa.String(length=300), nullable=True))
    op.create_index("ix_leads_ws_linkedin", "leads", ["workspace_id", "linkedin_url"])


def downgrade() -> None:
    # Going back would break rows that use the new values, so those are converted first.
    op.execute("UPDATE leads SET source = 'other' WHERE source = 'found_by_ai'")
    op.execute("DELETE FROM connected_accounts WHERE provider = 'monid'")
    op.drop_index("ix_leads_ws_linkedin", table_name="leads")
    op.drop_column("leads", "linkedin_url")
    op.drop_column("leads", "job_title")
    _swap("leads", "source_valid", "source", OLD_SOURCES)
    _swap("connected_accounts", "provider_valid", "provider", OLD_PROVIDERS)
