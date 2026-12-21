"""signup approval

New organisations wait until a platform admin approves them. Every organisation that
already exists is marked approved, so nobody loses access.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-21 11:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0030'
down_revision: str | None = '0029'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'organizations',
        sa.Column('approval_status', sa.String(length=20), server_default='approved', nullable=False),
    )
    op.add_column(
        'organizations', sa.Column('approval_decided_at', sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        op.f('ck_organizations_approval_status_valid'),
        'organizations',
        "approval_status IN ('pending', 'approved', 'declined', 'removed')",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f('ck_organizations_approval_status_valid'), 'organizations', type_='check'
    )
    op.drop_column('organizations', 'approval_decided_at')
    op.drop_column('organizations', 'approval_status')
