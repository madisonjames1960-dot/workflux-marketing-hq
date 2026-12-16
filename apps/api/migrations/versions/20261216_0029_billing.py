"""billing

Phase 6: billing with Paystack. One subscription per organisation (14-day free trial, then
Starter, Growth or Business), its payments, and the Paystack plan codes.

Every organisation that already exists gets a fresh 14-day trial from the moment this runs,
so nobody is locked out by the upgrade.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-16 16:42:13
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0029'
down_revision: str | None = '0028'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# organizations has forced Row-Level Security, so the backfill reads it in platform-admin
# mode (transaction-local), the same way the admin area does.
BACKFILL_SQL = """
SELECT set_config('app.platform_admin', 'on', true);
INSERT INTO subscriptions (organization_id, status, interval, currency, trial_ends_at)
SELECT id, 'trialing', 'monthly', 'NGN', now() + interval '14 days' FROM organizations
ON CONFLICT (organization_id) DO NOTHING;
SELECT set_config('app.platform_admin', '', true);
"""

RLS_SQL = """
ALTER TABLE subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE subscriptions FORCE ROW LEVEL SECURITY;
CREATE POLICY subscriptions_tenant ON subscriptions FOR ALL
  USING (organization_id = app_current_org())
  WITH CHECK (organization_id = app_current_org());
-- Platform admins see every organisation's plan and can extend trials or give free access.
CREATE POLICY subscriptions_admin_select ON subscriptions FOR SELECT
  USING (app_is_platform_admin());
CREATE POLICY subscriptions_admin_insert ON subscriptions FOR INSERT
  WITH CHECK (app_is_platform_admin());
CREATE POLICY subscriptions_admin_update ON subscriptions FOR UPDATE
  USING (app_is_platform_admin()) WITH CHECK (app_is_platform_admin());

ALTER TABLE payments ENABLE ROW LEVEL SECURITY;
ALTER TABLE payments FORCE ROW LEVEL SECURITY;
CREATE POLICY payments_tenant ON payments FOR ALL
  USING (organization_id = app_current_org())
  WITH CHECK (organization_id = app_current_org());
CREATE POLICY payments_admin_select ON payments FOR SELECT
  USING (app_is_platform_admin());

-- Shared Paystack plan codes: anyone may read; a signed-in organisation adds one the first
-- time somebody pays for that plan and price.
ALTER TABLE paystack_plans ENABLE ROW LEVEL SECURITY;
ALTER TABLE paystack_plans FORCE ROW LEVEL SECURITY;
CREATE POLICY paystack_plans_read ON paystack_plans FOR SELECT USING (true);
CREATE POLICY paystack_plans_insert ON paystack_plans FOR INSERT
  WITH CHECK (app_current_org() IS NOT NULL OR app_is_platform_admin());
"""


def upgrade() -> None:
    op.create_table('paystack_plans',
    sa.Column('key', sa.String(length=100), nullable=False),
    sa.Column('plan_code', sa.String(length=100), nullable=False),
    sa.Column('amount', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_paystack_plans')),
    sa.UniqueConstraint('key', name=op.f('uq_paystack_plans_key'))
    )
    op.create_table('payments',
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('reference', sa.String(length=100), nullable=False),
    sa.Column('plan', sa.String(length=20), nullable=False),
    sa.Column('interval', sa.String(length=10), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('amount', sa.BigInteger(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('applied', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_by_user_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('pending', 'success', 'failed')", name=op.f('ck_payments_status_valid')),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], name=op.f('fk_payments_created_by_user_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_payments_organization_id_organizations'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_payments')),
    sa.UniqueConstraint('reference', name=op.f('uq_payments_reference'))
    )
    op.create_index('ix_payments_org_created', 'payments', ['organization_id', 'created_at'], unique=False)
    op.create_table('subscriptions',
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('plan', sa.String(length=20), nullable=True),
    sa.Column('interval', sa.String(length=10), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('trial_ends_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('current_period_end', sa.DateTime(timezone=True), nullable=True),
    sa.Column('grace_ends_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cancel_at_period_end', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('free_reason', sa.String(length=300), server_default='', nullable=False),
    sa.Column('provider_customer_code', sa.String(length=100), nullable=True),
    sa.Column('provider_subscription_code', sa.String(length=100), nullable=True),
    sa.Column('provider_email_token', sa.String(length=100), nullable=True),
    sa.Column('provider_plan_code', sa.String(length=100), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("currency IN ('NGN', 'USD')", name=op.f('ck_subscriptions_currency_valid')),
    sa.CheckConstraint("interval IN ('monthly', 'yearly')", name=op.f('ck_subscriptions_interval_valid')),
    sa.CheckConstraint("status IN ('trialing', 'active', 'past_due', 'cancelled', 'free')", name=op.f('ck_subscriptions_status_valid')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_subscriptions_organization_id_organizations'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_subscriptions')),
    sa.UniqueConstraint('organization_id', name=op.f('uq_subscriptions_organization_id'))
    )
    op.create_index(op.f('ix_subscriptions_provider_customer_code'), 'subscriptions', ['provider_customer_code'], unique=False)
    op.create_index(op.f('ix_subscriptions_provider_subscription_code'), 'subscriptions', ['provider_subscription_code'], unique=False)
    op.execute(BACKFILL_SQL)  # before RLS, which would hide every organisation
    op.execute(RLS_SQL)


def downgrade() -> None:
    op.drop_index(op.f('ix_subscriptions_provider_subscription_code'), table_name='subscriptions')
    op.drop_index(op.f('ix_subscriptions_provider_customer_code'), table_name='subscriptions')
    op.drop_table('subscriptions')
    op.drop_index('ix_payments_org_created', table_name='payments')
    op.drop_table('payments')
    op.drop_table('paystack_plans')
