"""audiences and do-not-contact list

Email & SMS, stage 1. Adds saved audiences (lead filters) and the do-not-contact list, and
records when and how a lead gave marketing consent. Existing leads keep their consent; those
that already agreed through the public form get that as their consent source (others that
already had consent keep it, with no recorded source).

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-15 15:30:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = ("note", "call", "message", "email", "meeting", "stage_change", "form")
NEW_KINDS = (*OLD_KINDS, "consent")

TENANT = ("audiences", "suppressions")
RLS_SQL = "".join(
    f"""
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
CREATE POLICY {t}_tenant ON {t} FOR ALL
  USING (organization_id = app_current_org())
  WITH CHECK (organization_id = app_current_org());
CREATE TRIGGER {t}_workspace_same_org BEFORE INSERT OR UPDATE ON {t}
  FOR EACH ROW EXECUTE FUNCTION app_check_workspace_in_same_org();
"""
    for t in TENANT
)


def upgrade() -> None:
    op.create_table(
        "audiences",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=300), nullable=False),
        sa.Column("filters", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_audiences_organization_id_organizations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name=op.f("fk_audiences_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], name=op.f("fk_audiences_created_by_user_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audiences")),
        sa.UniqueConstraint("workspace_id", "name", name="uq_audiences_ws_name"),
    )
    op.create_index(op.f("ix_audiences_workspace_id"), "audiences", ["workspace_id"])

    op.create_table(
        "suppressions",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("value", sa.String(length=320), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()"), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint("channel IN ('email', 'sms')", name=op.f("ck_suppressions_channel_valid")),
        sa.CheckConstraint(
            "reason IN ('unsubscribed', 'stop_reply', 'complained', 'bounced', 'manual')",
            name=op.f("ck_suppressions_reason_valid"),
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_suppressions_organization_id_organizations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name=op.f("fk_suppressions_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], name=op.f("fk_suppressions_created_by_user_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_suppressions")),
        sa.UniqueConstraint("workspace_id", "channel", "value", name="uq_suppressions_ws_value"),
    )
    op.create_index("ix_suppressions_ws_created", "suppressions", ["workspace_id", "created_at"])

    op.add_column("leads", sa.Column("consent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("leads", sa.Column("consent_source", sa.String(length=20), nullable=True))
    op.create_check_constraint(
        "consent_source_valid",
        "leads",
        "consent_source IS NULL OR consent_source IN ('web_form', 'import', 'manual')",
    )
    # Keep the proof we already have: public-form consent is in the lead's form activity.
    op.execute(
        """
        UPDATE leads l SET consent_source = 'web_form', consent_at = a.created_at
        FROM lead_activities a
        WHERE a.lead_id = l.id AND a.kind = 'form' AND l.marketing_consent
          AND l.source = 'web_form'
        """
    )

    op.drop_constraint(op.f("ck_lead_activities_kind_valid"), "lead_activities", type_="check")
    op.create_check_constraint("kind_valid", "lead_activities", f"kind IN {NEW_KINDS}")

    op.execute(RLS_SQL)


def downgrade() -> None:
    op.execute("UPDATE lead_activities SET kind = 'note' WHERE kind = 'consent'")
    op.drop_constraint(op.f("ck_lead_activities_kind_valid"), "lead_activities", type_="check")
    op.create_check_constraint("kind_valid", "lead_activities", f"kind IN {OLD_KINDS}")
    op.drop_constraint(op.f("ck_leads_consent_source_valid"), "leads", type_="check")
    op.drop_column("leads", "consent_source")
    op.drop_column("leads", "consent_at")
    op.drop_index("ix_suppressions_ws_created", table_name="suppressions")
    op.drop_table("suppressions")
    op.drop_index(op.f("ix_audiences_workspace_id"), table_name="audiences")
    op.drop_table("audiences")
