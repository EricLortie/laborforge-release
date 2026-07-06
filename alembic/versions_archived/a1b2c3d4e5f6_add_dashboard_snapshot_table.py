"""add_dashboard_snapshot_table

Revision ID: a1b2c3d4e5f6
Revises: 70503c5dafa2
Create Date: 2025-11-08 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = '70503c5dafa2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    Create dashboard_snapshots table for pre-computed dashboard data.
    
    This table stores complete dashboard snapshots generated every 10-15 minutes
    by a scheduled task, enabling fast dashboard loads (5-10ms vs 500-2000ms).
    """
    # Note: FK to ecosystems.id is omitted because ecosystems table is created by
    # Base.metadata.create_all() AFTER migrations run. The relationship is defined
    # in the model, so SQLAlchemy will handle it correctly at runtime.
    op.create_table('dashboard_snapshots',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('scope', sa.String(length=20), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('snapshot_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('generation_time_ms', sa.Integer(), nullable=True),
        sa.Column('dashboard_data', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    
    # Create indexes for fast lookups
    op.create_index('idx_dashboard_snapshot_scope_ecosystem', 'dashboard_snapshots', ['scope', 'ecosystem_id'])
    op.create_index('idx_dashboard_snapshot_latest', 'dashboard_snapshots', ['scope', 'ecosystem_id', 'snapshot_at'])
    op.create_index(op.f('ix_dashboard_snapshots_scope'), 'dashboard_snapshots', ['scope'])
    op.create_index(op.f('ix_dashboard_snapshots_ecosystem_id'), 'dashboard_snapshots', ['ecosystem_id'])
    op.create_index(op.f('ix_dashboard_snapshots_snapshot_at'), 'dashboard_snapshots', ['snapshot_at'])


def downgrade() -> None:
    """Drop dashboard_snapshots table."""
    op.drop_index(op.f('ix_dashboard_snapshots_snapshot_at'), table_name='dashboard_snapshots')
    op.drop_index(op.f('ix_dashboard_snapshots_ecosystem_id'), table_name='dashboard_snapshots')
    op.drop_index(op.f('ix_dashboard_snapshots_scope'), table_name='dashboard_snapshots')
    op.drop_index('idx_dashboard_snapshot_latest', table_name='dashboard_snapshots')
    op.drop_index('idx_dashboard_snapshot_scope_ecosystem', table_name='dashboard_snapshots')
    op.drop_table('dashboard_snapshots')

