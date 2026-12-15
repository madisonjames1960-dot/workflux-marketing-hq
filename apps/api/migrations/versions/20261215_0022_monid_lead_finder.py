"""monid lead finder

Lets a workspace connect its own Monid key (connected_accounts.provider 'monid') and marks
leads it found that way (leads.source 'found_by_ai'). Only two check constraints change;
no data is touched.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-15 12:00:00
"""
from collections.abc import Sequence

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


def downgrade() -> None:
    # Going back would break rows that use the new values, so those are converted first.
    op.execute("UPDATE leads SET source = 'other' WHERE source = 'found_by_ai'")
    op.execute("DELETE FROM connected_accounts WHERE provider = 'monid'")
    _swap("leads", "source_valid", "source", OLD_SOURCES)
    _swap("connected_accounts", "provider_valid", "provider", OLD_PROVIDERS)
