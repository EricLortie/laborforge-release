"""add provider_key_pool + provider_key_rotation_events

Revision ID: donatedkeypool01
Revises: aud1tdelete1
Create Date: 2026-06-19

Two new plain tables for the donated LLM key pool
(docs/architecture/DONATED_KEY_POOL.md). Hand-authored deliberately: these are
straightforward CREATE TABLEs (no pgvector / generated columns), which keeps
the migration safe to write from a git worktree. ``down_revision`` is pinned to
the head at authoring time — if another migration lands on main before this
merges, re-point ``down_revision`` to the new head (or add a merge migration).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'donatedkeypool01'
down_revision: Union[str, Sequence[str], None] = 'aud1tdelete1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'provider_key_pool',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('provider', sa.String(length=50), nullable=False),
        sa.Column('secret_namespace', sa.String(length=100), nullable=False),
        sa.Column('secret_identifier', sa.String(length=255), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='untested', nullable=False),
        sa.Column('priority', sa.Integer(), server_default='100', nullable=False),
        sa.Column('balance_usd', sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column('donor_label', sa.String(length=120), nullable=True),
        sa.Column('last_checked_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('last_used_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('ecosystem_id', 'provider', 'secret_identifier', name='uq_provider_key_pool_ref'),
    )
    op.create_index('ix_provider_key_pool_ecosystem_id', 'provider_key_pool', ['ecosystem_id'], unique=False)
    op.create_index('ix_provider_key_pool_provider', 'provider_key_pool', ['provider'], unique=False)
    op.create_index('ix_provider_key_pool_lookup', 'provider_key_pool', ['ecosystem_id', 'provider', 'status'], unique=False)

    op.create_table(
        'provider_key_rotation_events',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('provider', sa.String(length=50), nullable=False),
        sa.Column('from_ref', sa.String(length=255), nullable=True),
        sa.Column('to_ref', sa.String(length=255), nullable=True),
        sa.Column('reason', sa.String(length=40), nullable=False),
        sa.Column('detail', sa.Text(), nullable=True),
        sa.Column('rotated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_provider_key_rotation_events_ecosystem_id', 'provider_key_rotation_events', ['ecosystem_id'], unique=False)
    op.create_index('ix_provider_key_rotation_scope', 'provider_key_rotation_events', ['ecosystem_id', 'provider', 'rotated_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_provider_key_rotation_scope', table_name='provider_key_rotation_events')
    op.drop_index('ix_provider_key_rotation_events_ecosystem_id', table_name='provider_key_rotation_events')
    op.drop_table('provider_key_rotation_events')
    op.drop_index('ix_provider_key_pool_lookup', table_name='provider_key_pool')
    op.drop_index('ix_provider_key_pool_provider', table_name='provider_key_pool')
    op.drop_index('ix_provider_key_pool_ecosystem_id', table_name='provider_key_pool')
    op.drop_table('provider_key_pool')
