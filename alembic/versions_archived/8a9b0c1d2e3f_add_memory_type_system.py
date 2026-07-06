"""Add memory type system

Revision ID: 8a9b0c1d2e3f
Revises: 4f8a9b0c1d2e
Create Date: 2026-01-17 16:00:00.000000

This migration adds support for the extensible memory type system:
- memory_type column to distinguish semantic/episodic/procedural/etc
- tier column for working/recent/archival/dormant tiers
- temporal_context JSONB for episodic memories
- memory_links table for A-MEM style memory linking (Phase 5)
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '8a9b0c1d2e3f'
down_revision: Union[str, Sequence[str], None] = '4f8a9b0c1d2e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _column_exists(table: str, column: str) -> bool:
    """Check if a column exists in a table."""
    conn = op.get_bind()
    result = conn.execute(sa.text("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_name = :table AND column_name = :column
        )
    """), {"table": table, "column": column})
    return result.scalar()


def _index_exists(index_name: str) -> bool:
    """Check if an index exists."""
    conn = op.get_bind()
    result = conn.execute(sa.text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_indexes WHERE indexname = :index_name
        )
    """), {"index_name": index_name})
    return result.scalar()


def _table_exists(table_name: str) -> bool:
    """Check if a table exists."""
    conn = op.get_bind()
    result = conn.execute(sa.text("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.tables WHERE table_name = :table_name
        )
    """), {"table_name": table_name})
    return result.scalar()


def upgrade() -> None:
    # Add memory_type column (distinct from legacy memory_category)
    # memory_type uses the new extensible type system
    if not _column_exists('agent_memories', 'memory_type'):
        op.add_column('agent_memories', sa.Column(
            'memory_type',
            sa.String(50),
            nullable=True,
            server_default='semantic_fact'
        ))

    # Add tier column for memory tiering (working/recent/archival/dormant)
    if not _column_exists('agent_memories', 'tier'):
        op.add_column('agent_memories', sa.Column(
            'tier',
            sa.String(20),
            nullable=True,
            server_default='archival'
        ))

    # Add temporal_context for episodic memories (event dates, participants, etc.)
    if not _column_exists('agent_memories', 'temporal_context'):
        op.add_column('agent_memories', sa.Column(
            'temporal_context',
            postgresql.JSONB,
            nullable=True
        ))

    # Add schema_version for forward compatibility
    if not _column_exists('agent_memories', 'schema_version'):
        op.add_column('agent_memories', sa.Column(
            'schema_version',
            sa.String(10),
            nullable=True,
            server_default='1.0'
        ))

    # Create index on memory_type for efficient filtering
    if not _index_exists('ix_agent_memories_memory_type'):
        op.create_index(
            'ix_agent_memories_memory_type',
            'agent_memories',
            ['memory_type']
        )

    # Create index on tier for efficient tier-based queries
    if not _index_exists('ix_agent_memories_tier'):
        op.create_index(
            'ix_agent_memories_tier',
            'agent_memories',
            ['tier']
        )

    # Create composite index for ecosystem + memory_type queries
    if not _index_exists('ix_agent_memories_ecosystem_type'):
        op.create_index(
            'ix_agent_memories_ecosystem_type',
            'agent_memories',
            ['ecosystem_id', 'memory_type']
        )

    # Create memory_links table for A-MEM style linking (Phase 5)
    # This is created now but won't be used until linking is enabled
    if not _table_exists('memory_links'):
        op.create_table(
            'memory_links',
            sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
            sa.Column('source_memory_id', sa.String(36), nullable=False),
            sa.Column('target_memory_id', sa.String(36), nullable=False),
            sa.Column('link_type', sa.String(50), nullable=False),
            sa.Column('strength', sa.Float, server_default='0.5'),
            sa.Column('bidirectional', sa.Boolean, server_default='false'),
            sa.Column('link_metadata', postgresql.JSONB, nullable=True),
            sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now()),
            sa.Column('updated_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(
                ['source_memory_id'],
                ['agent_memories.memory_id'],
                ondelete='CASCADE'
            ),
            sa.ForeignKeyConstraint(
                ['target_memory_id'],
                ['agent_memories.memory_id'],
                ondelete='CASCADE'
            ),
        )

        # Create indexes on memory_links (only if table was just created)
        op.create_index(
            'ix_memory_links_source',
            'memory_links',
            ['source_memory_id']
        )
        op.create_index(
            'ix_memory_links_target',
            'memory_links',
            ['target_memory_id']
        )
        op.create_index(
            'ix_memory_links_type',
            'memory_links',
            ['link_type']
        )
    else:
        # Table exists but indexes might not
        if not _index_exists('ix_memory_links_source'):
            op.create_index('ix_memory_links_source', 'memory_links', ['source_memory_id'])
        if not _index_exists('ix_memory_links_target'):
            op.create_index('ix_memory_links_target', 'memory_links', ['target_memory_id'])
        if not _index_exists('ix_memory_links_type'):
            op.create_index('ix_memory_links_type', 'memory_links', ['link_type'])

    # Migrate existing memory_category values to memory_type
    # This preserves backward compatibility while enabling new types
    op.execute("""
        UPDATE agent_memories SET memory_type = CASE
            WHEN memory_category = 'preferences' THEN 'semantic_preference'
            WHEN memory_category = 'facts' THEN 'semantic_fact'
            WHEN memory_category = 'context' THEN 'working_context'
            WHEN memory_category = 'goals' THEN 'semantic_fact'
            WHEN memory_category = 'general' THEN 'semantic_fact'
            ELSE 'semantic_fact'
        END
        WHERE memory_type IS NULL OR memory_type = 'semantic_fact'
    """)


def downgrade() -> None:
    # Drop memory_links table
    op.drop_index('ix_memory_links_type', table_name='memory_links')
    op.drop_index('ix_memory_links_target', table_name='memory_links')
    op.drop_index('ix_memory_links_source', table_name='memory_links')
    op.drop_table('memory_links')

    # Drop indexes on agent_memories
    op.drop_index('ix_agent_memories_ecosystem_type', table_name='agent_memories')
    op.drop_index('ix_agent_memories_tier', table_name='agent_memories')
    op.drop_index('ix_agent_memories_memory_type', table_name='agent_memories')

    # Drop columns from agent_memories
    op.drop_column('agent_memories', 'schema_version')
    op.drop_column('agent_memories', 'temporal_context')
    op.drop_column('agent_memories', 'tier')
    op.drop_column('agent_memories', 'memory_type')
