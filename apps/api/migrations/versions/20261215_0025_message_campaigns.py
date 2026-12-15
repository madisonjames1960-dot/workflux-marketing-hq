"""message campaigns

Email & SMS, stage 4: campaigns (audience + message) with review and approval.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-15 17:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = (
    "draft", "in_review", "changes_requested", "approved", "scheduled", "sending", "sent",
    "cancelled", "failed",
)
RLS_SQL = """
ALTER TABLE message_campaigns ENABLE ROW LEVEL SECURITY;
ALTER TABLE message_campaigns FORCE ROW LEVEL SECURITY;
CREATE POLICY message_campaigns_tenant ON message_campaigns FOR ALL
  USING (organization_id = app_current_org())
  WITH CHECK (organization_id = app_current_org());
CREATE TRIGGER message_campaigns_workspace_same_org BEFORE INSERT OR UPDATE ON message_campaigns
  FOR EACH ROW EXECUTE FUNCTION app_check_workspace_in_same_org();
"""


def upgrade() -> None:
    op.create_table(
        "message_campaigns",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("audience_id", sa.UUID(), nullable=True),
        sa.Column("subject", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("sms_opt_out", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("review_note", sa.String(length=500), nullable=False),
        sa.Column("history", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("approved_by_user_id", sa.UUID(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("channel IN ('email', 'sms')", name=op.f("ck_message_campaigns_channel_valid")),
        sa.CheckConstraint(f"status IN {STATUSES}", name=op.f("ck_message_campaigns_status_valid")),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_message_campaigns_organization_id_organizations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name=op.f("fk_message_campaigns_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["audience_id"], ["audiences.id"], name=op.f("fk_message_campaigns_audience_id_audiences"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], name=op.f("fk_message_campaigns_approved_by_user_id_users"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], name=op.f("fk_message_campaigns_created_by_user_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_message_campaigns")),
    )
    op.create_index("ix_message_campaigns_ws_status", "message_campaigns", ["workspace_id", "status"])
    op.execute(RLS_SQL)


def downgrade() -> None:
    op.drop_index("ix_message_campaigns_ws_status", table_name="message_campaigns")
    op.drop_table("message_campaigns")
