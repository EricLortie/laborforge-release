"""Add semantic tool selection system

Adds:
- description_embedding column to mcp_discovered_tools for vector similarity search
- embedding_model and embedded_at tracking columns
- tool_profiles table for tier/category management
- Vector similarity index for efficient tool search

Revision ID: f7a8b9c0d1e2
Revises: e46dbbfcc007
Create Date: 2026-01-20 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f7a8b9c0d1e2'
down_revision: Union[str, Sequence[str], None] = 'e46dbbfcc007'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def column_exists(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table."""
    conn = op.get_bind()
    result = conn.execute(sa.text("""
        SELECT 1 FROM information_schema.columns
        WHERE table_name = :table_name AND column_name = :column_name
    """), {"table_name": table_name, "column_name": column_name})
    return result.fetchone() is not None


def upgrade() -> None:
    """Upgrade schema."""
    # Ensure pgvector extension exists
    op.execute('CREATE EXTENSION IF NOT EXISTS vector')

    # Add embedding columns to mcp_discovered_tools (idempotent - check if exists first)
    # Using 1536 dimensions for OpenAI text-embedding-3-small compatibility
    # Can also work with 3072 (text-embedding-3-large) by padding or using the first 1536 dims
    if not column_exists('mcp_discovered_tools', 'description_embedding'):
        op.add_column('mcp_discovered_tools',
            sa.Column('description_embedding', postgresql.ARRAY(sa.Float()), nullable=True)
        )
    if not column_exists('mcp_discovered_tools', 'embedding_model'):
        op.add_column('mcp_discovered_tools',
            sa.Column('embedding_model', sa.String(100), nullable=True)
        )
    if not column_exists('mcp_discovered_tools', 'embedded_at'):
        op.add_column('mcp_discovered_tools',
            sa.Column('embedded_at', sa.TIMESTAMP(timezone=True), nullable=True)
        )

    # Create IVFFlat index for vector similarity search
    # Using cosine similarity (vector_cosine_ops) as it's most common for text embeddings
    # lists=100 is reasonable for up to 10K tools (sqrt(n) heuristic)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_mcp_tools_embedding_cosine
        ON mcp_discovered_tools
        USING ivfflat ((description_embedding::vector(1536)) vector_cosine_ops)
        WITH (lists = 100)
    """)

    # Create tool_profiles table for categorization and selection behavior (idempotent)
    conn = op.get_bind()
    table_exists = conn.execute(sa.text("""
        SELECT 1 FROM information_schema.tables
        WHERE table_name = 'tool_profiles'
    """)).fetchone() is not None

    if not table_exists:
        op.create_table('tool_profiles',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('tool_name', sa.String(200), nullable=False),
            sa.Column('server_instance_id', sa.Integer(), nullable=True),
            sa.Column('tier', sa.String(20), server_default='dynamic', nullable=False),
            sa.Column('category', sa.String(100), nullable=True),
            sa.Column('avg_schema_tokens', sa.Integer(), server_default='300', nullable=True),
            sa.Column('call_count', sa.Integer(), server_default='0', nullable=True),
            sa.Column('success_rate', sa.Float(), server_default='1.0', nullable=True),
            sa.Column('trigger_keywords', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('ecosystem_id', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['server_instance_id'], ['mcp_server_instances.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id')
        )

        # Indexes for tool_profiles
        op.create_index('ix_tool_profiles_tier', 'tool_profiles', ['tier'], unique=False)
        op.create_index('ix_tool_profiles_category', 'tool_profiles', ['category'], unique=False)
        op.create_index('ix_tool_profiles_ecosystem', 'tool_profiles', ['ecosystem_id'], unique=False)
        op.create_index('ix_tool_profiles_tool_name', 'tool_profiles', ['tool_name'], unique=False)
        # Composite unique index: one profile per tool per ecosystem
        op.create_index(
            'ix_tool_profiles_unique_tool_eco',
            'tool_profiles',
            ['tool_name', 'ecosystem_id'],
            unique=True,
            postgresql_where='ecosystem_id IS NOT NULL'
        )


def downgrade() -> None:
    """Downgrade schema."""
    # Drop tool_profiles table and indexes
    op.drop_index('ix_tool_profiles_unique_tool_eco', table_name='tool_profiles')
    op.drop_index('ix_tool_profiles_tool_name', table_name='tool_profiles')
    op.drop_index('ix_tool_profiles_ecosystem', table_name='tool_profiles')
    op.drop_index('ix_tool_profiles_category', table_name='tool_profiles')
    op.drop_index('ix_tool_profiles_tier', table_name='tool_profiles')
    op.drop_table('tool_profiles')

    # Drop embedding index and columns from mcp_discovered_tools
    op.execute('DROP INDEX IF EXISTS ix_mcp_tools_embedding_cosine')
    op.drop_column('mcp_discovered_tools', 'embedded_at')
    op.drop_column('mcp_discovered_tools', 'embedding_model')
    op.drop_column('mcp_discovered_tools', 'description_embedding')
