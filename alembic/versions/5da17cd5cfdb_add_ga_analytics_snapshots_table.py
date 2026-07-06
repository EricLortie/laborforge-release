"""add ga_analytics_snapshots table

Revision ID: 5da17cd5cfdb
Revises: 6d89f2edb4d3
Create Date: 2026-06-23 21:16:10.986106

Note: autogenerate also surfaced pre-existing contact_* index drift unrelated to
this change; those ops were stripped so this migration only creates the new
ga_analytics_snapshots table.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '5da17cd5cfdb'
down_revision: Union[str, Sequence[str], None] = '6d89f2edb4d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'ga_analytics_snapshots',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('scope', sa.String(length=20), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('property_id', sa.String(length=64), nullable=True),
        sa.Column('window', sa.String(length=10), nullable=False),
        sa.Column('metrics', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('breakdowns', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('generation_ms', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('idx_ga_snapshot_latest', 'ga_analytics_snapshots', ['scope', 'ecosystem_id', 'window', 'captured_at'], unique=False)
    op.create_index('idx_ga_snapshot_scope_eco_window', 'ga_analytics_snapshots', ['scope', 'ecosystem_id', 'window'], unique=False)
    op.create_index(op.f('ix_ga_analytics_snapshots_captured_at'), 'ga_analytics_snapshots', ['captured_at'], unique=False)
    op.create_index(op.f('ix_ga_analytics_snapshots_ecosystem_id'), 'ga_analytics_snapshots', ['ecosystem_id'], unique=False)
    op.create_index(op.f('ix_ga_analytics_snapshots_scope'), 'ga_analytics_snapshots', ['scope'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_ga_analytics_snapshots_scope'), table_name='ga_analytics_snapshots')
    op.drop_index(op.f('ix_ga_analytics_snapshots_ecosystem_id'), table_name='ga_analytics_snapshots')
    op.drop_index(op.f('ix_ga_analytics_snapshots_captured_at'), table_name='ga_analytics_snapshots')
    op.drop_index('idx_ga_snapshot_scope_eco_window', table_name='ga_analytics_snapshots')
    op.drop_index('idx_ga_snapshot_latest', table_name='ga_analytics_snapshots')
    op.drop_table('ga_analytics_snapshots')
