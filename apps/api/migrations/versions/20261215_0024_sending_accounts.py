"""sending accounts

Email & SMS, stage 2. Each business connects its own sending accounts: a primary and an
optional backup per channel (email: SMTP, Resend or any HTTP API; SMS comes in stage 3).
Passwords and keys are stored encrypted.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-15 16:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RLS_SQL = """
ALTER TABLE sending_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE sending_accounts FORCE ROW LEVEL SECURITY;
CREATE POLICY sending_accounts_tenant ON sending_accounts FOR ALL
  USING (organization_id = app_current_org())
  WITH CHECK (organization_id = app_current_org());
CREATE TRIGGER sending_accounts_workspace_same_org BEFORE INSERT OR UPDATE ON sending_accounts
  FOR EACH ROW EXECUTE FUNCTION app_check_workspace_in_same_org();
"""


def upgrade() -> None:
    op.create_table(
        "sending_accounts",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("role", sa.String(length=10), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("secret_encrypted", sa.Text(), nullable=True),
        sa.Column("hourly_limit", sa.Integer(), nullable=False),
        sa.Column("daily_limit", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=300), nullable=True),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("channel IN ('email', 'sms')", name=op.f("ck_sending_accounts_channel_valid")),
        sa.CheckConstraint(
            "provider IN ('smtp', 'resend', 'http_email', 'twilio', 'http_sms')",
            name=op.f("ck_sending_accounts_provider_valid"),
        ),
        sa.CheckConstraint("role IN ('primary', 'backup')", name=op.f("ck_sending_accounts_role_valid")),
        sa.CheckConstraint(
            "status IN ('untested', 'ok', 'error')", name=op.f("ck_sending_accounts_status_valid")
        ),
        sa.CheckConstraint(
            "(channel = 'email' AND provider IN ('smtp', 'resend', 'http_email')) OR "
            "(channel = 'sms' AND provider IN ('twilio', 'http_sms'))",
            name=op.f("ck_sending_accounts_provider_matches_channel"),
        ),
        sa.CheckConstraint(
            "hourly_limit BETWEEN 1 AND 5000", name=op.f("ck_sending_accounts_hourly_limit_range")
        ),
        sa.CheckConstraint(
            "daily_limit BETWEEN 1 AND 50000", name=op.f("ck_sending_accounts_daily_limit_range")
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_sending_accounts_organization_id_organizations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name=op.f("fk_sending_accounts_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], name=op.f("fk_sending_accounts_created_by_user_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sending_accounts")),
        sa.UniqueConstraint("workspace_id", "channel", "role", name="uq_sending_accounts_ws_role"),
    )
    op.execute(RLS_SQL)


def downgrade() -> None:
    op.drop_table("sending_accounts")
