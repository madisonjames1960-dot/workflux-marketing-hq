"""message deliveries

Email & SMS, stage 5: sending. One row per person per campaign, with what happened to it
(sent, delivered, failed, opened, clicked, unsubscribed). Campaigns get send times and a
plain-language note about why sending is waiting.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-15 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RLS_SQL = """
ALTER TABLE message_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE message_deliveries FORCE ROW LEVEL SECURITY;
CREATE POLICY message_deliveries_tenant ON message_deliveries FOR ALL
  USING (organization_id = app_current_org())
  WITH CHECK (organization_id = app_current_org());
CREATE TRIGGER message_deliveries_workspace_same_org BEFORE INSERT OR UPDATE ON message_deliveries
  FOR EACH ROW EXECUTE FUNCTION app_check_workspace_in_same_org();
"""


def upgrade() -> None:
    for col in ("scheduled_at", "started_at", "finished_at"):
        op.add_column("message_campaigns", sa.Column(col, sa.DateTime(timezone=True), nullable=True))
    op.add_column("message_campaigns", sa.Column("batch_job_id", sa.UUID(), nullable=True))
    op.add_column(
        "message_campaigns",
        sa.Column("send_note", sa.String(length=300), nullable=False, server_default=""),
    )
    op.alter_column("message_campaigns", "send_note", server_default=None)

    op.create_table(
        "message_deliveries",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("campaign_id", sa.UUID(), nullable=False),
        sa.Column("lead_id", sa.UUID(), nullable=True),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("address", sa.String(length=320), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("via", sa.String(length=10), nullable=True),
        sa.Column("provider_message_id", sa.String(length=200), nullable=True),
        sa.Column("error", sa.String(length=300), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("clicked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unsubscribed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()"), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'sent', 'delivered', 'failed', 'skipped')",
            name=op.f("ck_message_deliveries_status_valid"),
        ),
        sa.CheckConstraint(
            "via IS NULL OR via IN ('primary', 'backup')", name=op.f("ck_message_deliveries_via_valid")
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_message_deliveries_organization_id_organizations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name=op.f("fk_message_deliveries_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["campaign_id"], ["message_campaigns.id"], name=op.f("fk_message_deliveries_campaign_id_message_campaigns"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], name=op.f("fk_message_deliveries_lead_id_leads"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_message_deliveries")),
        sa.UniqueConstraint("campaign_id", "address", name="uq_message_deliveries_campaign_address"),
    )
    op.create_index("ix_message_deliveries_campaign_status", "message_deliveries", ["campaign_id", "status"])
    op.create_index(
        "ix_message_deliveries_ws_sent", "message_deliveries", ["workspace_id", "channel", "via", "sent_at"]
    )
    op.execute(RLS_SQL)


def downgrade() -> None:
    op.drop_index("ix_message_deliveries_ws_sent", table_name="message_deliveries")
    op.drop_index("ix_message_deliveries_campaign_status", table_name="message_deliveries")
    op.drop_table("message_deliveries")
    for col in ("send_note", "batch_job_id", "finished_at", "started_at", "scheduled_at"):
        op.drop_column("message_campaigns", col)
