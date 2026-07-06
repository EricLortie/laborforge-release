"""add_tiered_rag_collections_system

Revision ID: dc8404b6e96a
Revises: 0090a880bd30
Create Date: 2026-03-22 12:16:16.667441

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'dc8404b6e96a'
down_revision: Union[str, Sequence[str], None] = '0090a880bd30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # ==========================================================================
    # 1. CREATE NEW TABLES
    # ==========================================================================

    op.create_table('search_tier_configs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('tier_name', sa.String(length=30), nullable=False),
        sa.Column('display_name', sa.String(length=100), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('collection_pattern', sa.String(length=100), nullable=False),
        sa.Column('default_top_k', sa.Integer(), nullable=False, server_default='5'),
        sa.Column('similarity_threshold', sa.Float(), nullable=False, server_default='0.5'),
        sa.Column('include_in_default_search', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('tier_weight', sa.Float(), nullable=False, server_default='1.0'),
        sa.Column('priority', sa.Integer(), nullable=False, server_default='100'),
        sa.Column('requires_authentication', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('requires_ecosystem_membership', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('requires_team_membership', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('requires_ownership', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('cache_ttl_seconds', sa.Integer(), nullable=False, server_default='600'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_search_tier_configs_id'), 'search_tier_configs', ['id'], unique=False)
    op.create_index(op.f('ix_search_tier_configs_tier_name'), 'search_tier_configs', ['tier_name'], unique=True)

    op.create_table('agent_search_preferences',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('agent_id', sa.Integer(), nullable=False),
        sa.Column('preferred_categories', sa.JSON(), nullable=False, server_default='{}'),
        sa.Column('preferred_authors', sa.JSON(), nullable=False, server_default='{}'),
        sa.Column('preferred_collections', sa.JSON(), nullable=False, server_default='{}'),
        sa.Column('avg_preferred_chunk_length', sa.Integer(), nullable=True),
        sa.Column('preferred_content_types', sa.JSON(), nullable=False, server_default='[]'),
        sa.Column('default_tier_weights', sa.JSON(), nullable=True),
        sa.Column('freshness_preference', sa.Float(), nullable=False, server_default='0.2'),
        sa.Column('total_searches', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('total_citations', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_updated_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('agent_id')
    )
    op.create_index(op.f('ix_agent_search_preferences_id'), 'agent_search_preferences', ['id'], unique=False)

    op.create_table('chunk_citations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('chunk_id', sa.Integer(), nullable=False),
        sa.Column('document_id', sa.Integer(), nullable=False),
        sa.Column('conversation_id', sa.Integer(), nullable=False),
        sa.Column('message_id', sa.Integer(), nullable=True),
        sa.Column('agent_id', sa.Integer(), nullable=False),
        sa.Column('usage_type', sa.String(length=20), nullable=False, server_default='referenced'),
        sa.Column('was_helpful', sa.Boolean(), nullable=True),
        sa.Column('relevance_score', sa.Float(), nullable=True),
        sa.Column('cited_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['chunk_id'], ['ecosystem_document_chunks.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['document_id'], ['ecosystem_documents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['message_id'], ['messages.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_chunk_citation_agent_id', 'chunk_citations', ['agent_id'], unique=False)
    op.create_index('ix_chunk_citation_chunk_id', 'chunk_citations', ['chunk_id'], unique=False)
    op.create_index('ix_chunk_citation_conversation_id', 'chunk_citations', ['conversation_id'], unique=False)
    op.create_index(op.f('ix_chunk_citations_id'), 'chunk_citations', ['id'], unique=False)

    op.create_table('content_sharings',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('content_id', sa.Integer(), nullable=False),
        sa.Column('document_id', sa.Integer(), nullable=True),
        sa.Column('shared_with_user_id', sa.Integer(), nullable=True),
        sa.Column('shared_with_agent_id', sa.Integer(), nullable=True),
        sa.Column('shared_with_team_id', sa.Integer(), nullable=True),
        sa.Column('shared_with_ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('permission_level', sa.String(length=20), nullable=False, server_default='read'),
        sa.Column('shared_by_user_id', sa.Integer(), nullable=True),
        sa.Column('shared_by_agent_id', sa.Integer(), nullable=True),
        sa.Column('shared_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('share_message', sa.Text(), nullable=True),
        sa.Column('access_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_accessed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('is_revoked', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('revoked_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('revoked_by_user_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['content_id'], ['content.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['document_id'], ['ecosystem_documents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['revoked_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['shared_by_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['shared_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['shared_with_agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['shared_with_ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['shared_with_team_id'], ['teams.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['shared_with_user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_content_sharing_content_id', 'content_sharings', ['content_id'], unique=False)
    op.create_index('ix_content_sharing_shared_with_agent', 'content_sharings', ['shared_with_agent_id'], unique=False)
    op.create_index('ix_content_sharing_shared_with_user', 'content_sharings', ['shared_with_user_id'], unique=False)
    op.create_index(op.f('ix_content_sharings_id'), 'content_sharings', ['id'], unique=False)

    # ==========================================================================
    # 2. ADD COLUMNS TO EXISTING TABLES (with server_default for NOT NULL)
    # ==========================================================================

    # Content table
    op.add_column('content', sa.Column('search_tier', sa.String(length=20), nullable=False, server_default='ecosystem'))
    op.add_column('content', sa.Column('team_id', sa.Integer(), nullable=True))
    op.add_column('content', sa.Column('is_private', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('content', sa.Column('private_owner_user_id', sa.Integer(), nullable=True))
    op.add_column('content', sa.Column('private_owner_agent_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_content_search_tier'), 'content', ['search_tier'], unique=False)
    op.create_index(op.f('ix_content_team_id'), 'content', ['team_id'], unique=False)
    op.create_foreign_key('fk_content_team_id', 'content', 'teams', ['team_id'], ['id'], ondelete='SET NULL')
    op.create_foreign_key('fk_content_private_owner_user_id', 'content', 'users', ['private_owner_user_id'], ['id'], ondelete='SET NULL')
    op.create_foreign_key('fk_content_private_owner_agent_id', 'content', 'agents', ['private_owner_agent_id'], ['id'], ondelete='SET NULL')

    # Ecosystem documents table
    op.add_column('ecosystem_documents', sa.Column('search_tier', sa.String(length=20), nullable=False, server_default='ecosystem'))
    op.add_column('ecosystem_documents', sa.Column('team_id', sa.Integer(), nullable=True))
    op.add_column('ecosystem_documents', sa.Column('is_private', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('ecosystem_documents', sa.Column('private_owner_type', sa.String(length=10), nullable=True))
    op.add_column('ecosystem_documents', sa.Column('private_owner_id', sa.Integer(), nullable=True))
    op.add_column('ecosystem_documents', sa.Column('citation_count', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('ecosystem_documents', sa.Column('last_cited_at', sa.TIMESTAMP(timezone=True), nullable=True))
    op.create_index(op.f('ix_ecosystem_documents_private_owner_id'), 'ecosystem_documents', ['private_owner_id'], unique=False)
    op.create_index(op.f('ix_ecosystem_documents_search_tier'), 'ecosystem_documents', ['search_tier'], unique=False)
    op.create_index(op.f('ix_ecosystem_documents_team_id'), 'ecosystem_documents', ['team_id'], unique=False)
    op.create_foreign_key('fk_ecosystem_documents_team_id', 'ecosystem_documents', 'teams', ['team_id'], ['id'], ondelete='SET NULL')

    # Ecosystem vector collections table
    op.add_column('ecosystem_vector_collections', sa.Column('search_tier', sa.String(length=20), nullable=False, server_default='ecosystem'))
    op.add_column('ecosystem_vector_collections', sa.Column('team_id', sa.Integer(), nullable=True))
    op.add_column('ecosystem_vector_collections', sa.Column('conversation_id', sa.Integer(), nullable=True))
    op.add_column('ecosystem_vector_collections', sa.Column('is_private', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('ecosystem_vector_collections', sa.Column('private_owner_user_id', sa.Integer(), nullable=True))
    op.add_column('ecosystem_vector_collections', sa.Column('private_owner_agent_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_ecosystem_vector_collections_conversation_id'), 'ecosystem_vector_collections', ['conversation_id'], unique=False)
    op.create_index(op.f('ix_ecosystem_vector_collections_search_tier'), 'ecosystem_vector_collections', ['search_tier'], unique=False)
    op.create_index(op.f('ix_ecosystem_vector_collections_team_id'), 'ecosystem_vector_collections', ['team_id'], unique=False)
    op.create_foreign_key('fk_evc_team_id', 'ecosystem_vector_collections', 'teams', ['team_id'], ['id'])
    op.create_foreign_key('fk_evc_conversation_id', 'ecosystem_vector_collections', 'conversations', ['conversation_id'], ['id'])
    op.create_foreign_key('fk_evc_private_owner_user_id', 'ecosystem_vector_collections', 'users', ['private_owner_user_id'], ['id'])
    op.create_foreign_key('fk_evc_private_owner_agent_id', 'ecosystem_vector_collections', 'agents', ['private_owner_agent_id'], ['id'])

    # ==========================================================================
    # 3. SEED DEFAULT TIER CONFIGURATIONS
    # ==========================================================================
    op.execute("""
        INSERT INTO search_tier_configs (tier_name, display_name, description, collection_pattern, default_top_k, similarity_threshold, include_in_default_search, tier_weight, priority, requires_authentication, requires_ecosystem_membership, requires_team_membership, requires_ownership, cache_ttl_seconds, is_active)
        VALUES
        ('platform', 'Platform', 'Platform-wide documentation searchable by all authenticated agents', 'platform_knowledge', 5, 0.5, true, 0.9, 50, true, false, false, false, 3600, true),
        ('public', 'Public', 'Publicly searchable content including federated access', 'public_content', 5, 0.5, false, 0.7, 60, false, false, false, false, 1800, true),
        ('ecosystem', 'Ecosystem', 'Ecosystem-specific content for members only', 'eco_{ecosystem_id}', 5, 0.5, true, 1.0, 40, true, true, false, false, 600, true),
        ('team', 'Team', 'Team or department-specific content', 'eco_{ecosystem_id}_team_{team_id}', 5, 0.5, false, 1.1, 30, true, true, true, false, 300, true),
        ('agent', 'Agent', 'Agent-specific working memory and drafts', 'eco_{ecosystem_id}_agent_{agent_id}', 5, 0.5, true, 1.3, 20, true, true, false, false, 300, true),
        ('conversation', 'Conversation', 'Conversation-specific uploaded content', 'eco_{ecosystem_id}_conv_{conversation_id}', 5, 0.5, true, 1.5, 10, true, true, false, false, 60, true),
        ('private', 'Private', 'Private content visible only to creator', 'private_{owner_type}_{owner_id}', 3, 0.5, false, 1.5, 5, true, false, false, true, 300, true)
    """)


def downgrade() -> None:
    """Downgrade schema."""
    # Drop foreign keys first
    op.drop_constraint('fk_evc_private_owner_agent_id', 'ecosystem_vector_collections', type_='foreignkey')
    op.drop_constraint('fk_evc_private_owner_user_id', 'ecosystem_vector_collections', type_='foreignkey')
    op.drop_constraint('fk_evc_conversation_id', 'ecosystem_vector_collections', type_='foreignkey')
    op.drop_constraint('fk_evc_team_id', 'ecosystem_vector_collections', type_='foreignkey')
    op.drop_index(op.f('ix_ecosystem_vector_collections_team_id'), table_name='ecosystem_vector_collections')
    op.drop_index(op.f('ix_ecosystem_vector_collections_search_tier'), table_name='ecosystem_vector_collections')
    op.drop_index(op.f('ix_ecosystem_vector_collections_conversation_id'), table_name='ecosystem_vector_collections')
    op.drop_column('ecosystem_vector_collections', 'private_owner_agent_id')
    op.drop_column('ecosystem_vector_collections', 'private_owner_user_id')
    op.drop_column('ecosystem_vector_collections', 'is_private')
    op.drop_column('ecosystem_vector_collections', 'conversation_id')
    op.drop_column('ecosystem_vector_collections', 'team_id')
    op.drop_column('ecosystem_vector_collections', 'search_tier')

    op.drop_constraint('fk_ecosystem_documents_team_id', 'ecosystem_documents', type_='foreignkey')
    op.drop_index(op.f('ix_ecosystem_documents_team_id'), table_name='ecosystem_documents')
    op.drop_index(op.f('ix_ecosystem_documents_search_tier'), table_name='ecosystem_documents')
    op.drop_index(op.f('ix_ecosystem_documents_private_owner_id'), table_name='ecosystem_documents')
    op.drop_column('ecosystem_documents', 'last_cited_at')
    op.drop_column('ecosystem_documents', 'citation_count')
    op.drop_column('ecosystem_documents', 'private_owner_id')
    op.drop_column('ecosystem_documents', 'private_owner_type')
    op.drop_column('ecosystem_documents', 'is_private')
    op.drop_column('ecosystem_documents', 'team_id')
    op.drop_column('ecosystem_documents', 'search_tier')

    op.drop_constraint('fk_content_private_owner_agent_id', 'content', type_='foreignkey')
    op.drop_constraint('fk_content_private_owner_user_id', 'content', type_='foreignkey')
    op.drop_constraint('fk_content_team_id', 'content', type_='foreignkey')
    op.drop_index(op.f('ix_content_team_id'), table_name='content')
    op.drop_index(op.f('ix_content_search_tier'), table_name='content')
    op.drop_column('content', 'private_owner_agent_id')
    op.drop_column('content', 'private_owner_user_id')
    op.drop_column('content', 'is_private')
    op.drop_column('content', 'team_id')
    op.drop_column('content', 'search_tier')

    op.drop_index(op.f('ix_content_sharings_id'), table_name='content_sharings')
    op.drop_index('ix_content_sharing_shared_with_user', table_name='content_sharings')
    op.drop_index('ix_content_sharing_shared_with_agent', table_name='content_sharings')
    op.drop_index('ix_content_sharing_content_id', table_name='content_sharings')
    op.drop_table('content_sharings')

    op.drop_index(op.f('ix_chunk_citations_id'), table_name='chunk_citations')
    op.drop_index('ix_chunk_citation_conversation_id', table_name='chunk_citations')
    op.drop_index('ix_chunk_citation_chunk_id', table_name='chunk_citations')
    op.drop_index('ix_chunk_citation_agent_id', table_name='chunk_citations')
    op.drop_table('chunk_citations')

    op.drop_index(op.f('ix_agent_search_preferences_id'), table_name='agent_search_preferences')
    op.drop_table('agent_search_preferences')

    op.drop_index(op.f('ix_search_tier_configs_tier_name'), table_name='search_tier_configs')
    op.drop_index(op.f('ix_search_tier_configs_id'), table_name='search_tier_configs')
    op.drop_table('search_tier_configs')
