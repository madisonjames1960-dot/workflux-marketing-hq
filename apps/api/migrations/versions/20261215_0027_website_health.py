"""website health

Stage 6: Website Health Check of the business's own domains (domain and SSL expiry, website
security settings, email settings, exposed files), with reminders and a monthly report.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-15 19:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RLS_SQL = """
ALTER TABLE website_health ENABLE ROW LEVEL SECURITY;
ALTER TABLE website_health FORCE ROW LEVEL SECURITY;
CREATE POLICY website_health_tenant ON website_health FOR ALL
  USING (organization_id = app_current_org())
  WITH CHECK (organization_id = app_current_org());
CREATE TRIGGER website_health_workspace_same_org BEFORE INSERT OR UPDATE ON website_health
  FOR EACH ROW EXECUTE FUNCTION app_check_workspace_in_same_org();
"""


def upgrade() -> None:
    op.create_table(
        "website_health",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("domain", sa.String(length=253), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("items", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("domain_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("manual_domain_expiry", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ssl_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("alerts_sent", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("last_report_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_website_health_organization_id_organizations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name=op.f("fk_website_health_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_website_health")),
        sa.UniqueConstraint("workspace_id", "domain", name="uq_website_health_ws_domain"),
    )
    op.execute(RLS_SQL)


def downgrade() -> None:
    op.drop_table("website_health")
