"""add capability_maturity_records

Revision ID: c5247909820e
Revises: h0tk3yb1nds1
Create Date: 2026-06-29 17:05:31.211330

Scoped to the Capability Expression System's maturity table only. Autogenerate also surfaced
some pre-existing ``contacts`` / ``contact_channels`` / ``contact_verifications`` index drift
(models declare indexes the DB lacks); that is unrelated to this change and was intentionally
left out of this migration.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c5247909820e'
down_revision: Union[str, Sequence[str], None] = 'h0tk3yb1nds1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'capability_maturity_records',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('capability_id', sa.String(length=128), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('tier', sa.String(length=32), nullable=False),
        sa.Column('source', sa.String(length=32), server_default='static', nullable=False),
        sa.Column('evidence', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('rationale', sa.Text(), nullable=True),
        sa.Column('last_confirmed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('computed_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_capability_maturity_capability_ecosystem', 'capability_maturity_records', ['capability_id', 'ecosystem_id'], unique=True)
    op.create_index('ix_capability_maturity_capability_platform', 'capability_maturity_records', ['capability_id'], unique=True, postgresql_where=sa.text('ecosystem_id IS NULL'))
    op.create_index('ix_capability_maturity_ecosystem_tier', 'capability_maturity_records', ['ecosystem_id', 'tier'], unique=False)
    op.create_index(op.f('ix_capability_maturity_records_capability_id'), 'capability_maturity_records', ['capability_id'], unique=False)
    op.create_index(op.f('ix_capability_maturity_records_ecosystem_id'), 'capability_maturity_records', ['ecosystem_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_capability_maturity_records_ecosystem_id'), table_name='capability_maturity_records')
    op.drop_index(op.f('ix_capability_maturity_records_capability_id'), table_name='capability_maturity_records')
    op.drop_index('ix_capability_maturity_ecosystem_tier', table_name='capability_maturity_records')
    op.drop_index('ix_capability_maturity_capability_platform', table_name='capability_maturity_records', postgresql_where=sa.text('ecosystem_id IS NULL'))
    op.drop_index('ix_capability_maturity_capability_ecosystem', table_name='capability_maturity_records')
    op.drop_table('capability_maturity_records')
