"""refactor_collection_system

Revision ID: a2b3c4d5e6f7
Revises: 7b41ff164483
Create Date: 2026-03-08 21:00:00.000000

This migration implements the 2-tier collection system refactoring:
- Removes conversation_id and is_conversation_specific from EcosystemVectorCollection
- Adds conversation_id, user_id, visibility, and source_type to EcosystemDocument
- Chat uploads now go to agent collections with conversation_id in metadata
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a2b3c4d5e6f7'
down_revision: Union[str, Sequence[str], None] = '7b41ff164483'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def column_exists(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table."""
    bind = op.get_bind()
    inspector = inspect(bind)
    columns = [c['name'] for c in inspector.get_columns(table_name)]
    return column_name in columns


def index_exists(table_name: str, index_name: str) -> bool:
    """Check if an index exists on a table."""
    bind = op.get_bind()
    inspector = inspect(bind)
    indexes = [idx['name'] for idx in inspector.get_indexes(table_name)]
    return index_name in indexes


def fk_exists(table_name: str, fk_name: str) -> bool:
    """Check if a foreign key constraint exists on a table."""
    bind = op.get_bind()
    inspector = inspect(bind)
    fks = [fk['name'] for fk in inspector.get_foreign_keys(table_name)]
    return fk_name in fks


def upgrade() -> None:
    """Upgrade schema for 2-tier collection system."""
    # ===========================================================================
    # Step 1: Add new columns to EcosystemDocument for metadata-based filtering
    # ===========================================================================

    # Add conversation_id to track which conversation a document belongs to
    if not column_exists('ecosystem_documents', 'conversation_id'):
        op.add_column('ecosystem_documents', sa.Column(
            'conversation_id',
            sa.Integer(),
            nullable=True
        ))

    # Add user_id to track who uploaded the document
    if not column_exists('ecosystem_documents', 'user_id'):
        op.add_column('ecosystem_documents', sa.Column(
            'user_id',
            sa.Integer(),
            nullable=True
        ))

    # Add visibility column for scoping (ecosystem, agent, conversation)
    if not column_exists('ecosystem_documents', 'visibility'):
        op.add_column('ecosystem_documents', sa.Column(
            'visibility',
            sa.String(length=20),
            nullable=False,
            server_default='ecosystem'
        ))

    # Add source_type column (chat_upload, knowledge_base, seeded)
    if not column_exists('ecosystem_documents', 'source_type'):
        op.add_column('ecosystem_documents', sa.Column(
            'source_type',
            sa.String(length=30),
            nullable=False,
            server_default='knowledge_base'
        ))

    # ===========================================================================
    # Step 2: Create indexes for common query patterns
    # ===========================================================================

    # Index for conversation_id lookups
    if not index_exists('ecosystem_documents', 'ix_ecosystemdocument_conversation_id'):
        op.create_index(
            'ix_ecosystemdocument_conversation_id',
            'ecosystem_documents',
            ['conversation_id'],
            unique=False
        )

    # Index for user_id lookups (cross-conversation search)
    if not index_exists('ecosystem_documents', 'ix_ecosystemdocument_user_id'):
        op.create_index(
            'ix_ecosystemdocument_user_id',
            'ecosystem_documents',
            ['user_id'],
            unique=False
        )

    # Index for visibility filtering
    if not index_exists('ecosystem_documents', 'ix_ecosystemdocument_visibility'):
        op.create_index(
            'ix_ecosystemdocument_visibility',
            'ecosystem_documents',
            ['visibility'],
            unique=False
        )

    # Composite index for common query: conversation + visibility
    if not index_exists('ecosystem_documents', 'ix_ecosystemdocument_conv_visibility'):
        op.create_index(
            'ix_ecosystemdocument_conv_visibility',
            'ecosystem_documents',
            ['conversation_id', 'visibility'],
            unique=False
        )

    # ===========================================================================
    # Step 3: Create foreign key constraints
    # ===========================================================================

    # FK to conversations table with SET NULL on delete
    if not fk_exists('ecosystem_documents', 'fk_ecosystemdocument_conversation_id'):
        op.create_foreign_key(
            'fk_ecosystemdocument_conversation_id',
            'ecosystem_documents',
            'conversations',
            ['conversation_id'],
            ['id'],
            ondelete='SET NULL'
        )

    # FK to users table with SET NULL on delete
    if not fk_exists('ecosystem_documents', 'fk_ecosystemdocument_user_id'):
        op.create_foreign_key(
            'fk_ecosystemdocument_user_id',
            'ecosystem_documents',
            'users',
            ['user_id'],
            ['id'],
            ondelete='SET NULL'
        )

    # ===========================================================================
    # Step 4: Migrate existing conversation-specific collections
    # This updates documents that were in conversation-specific collections
    # to have the conversation_id stored on the document instead
    # ===========================================================================

    # Only run if conversation_id column exists on collections (pre-migration state)
    if column_exists('ecosystem_vector_collections', 'conversation_id'):
        # Update EcosystemDocument records based on their collection's conversation_id
        # This SQL copies conversation_id from the collection to the document
        op.execute("""
            UPDATE ecosystem_documents ed
            SET
                conversation_id = evc.conversation_id,
                visibility = CASE
                    WHEN evc.conversation_id IS NOT NULL THEN 'conversation'
                    WHEN evc.agent_id IS NOT NULL THEN 'agent'
                    ELSE 'ecosystem'
                END,
                source_type = CASE
                    WHEN evc.conversation_id IS NOT NULL THEN 'chat_upload'
                    ELSE 'knowledge_base'
                END
            FROM ecosystem_vector_collections evc
            WHERE ed.collection_id = evc.id
            AND evc.conversation_id IS NOT NULL
        """)

    # ===========================================================================
    # Step 5: Remove conversation_id and is_conversation_specific from collections
    # Note: We do this AFTER migrating data to preserve conversation references
    # ===========================================================================

    # Drop the foreign key constraint first if it exists
    if fk_exists('ecosystem_vector_collections', 'ecosystem_vector_collections_conversation_id_fkey'):
        op.drop_constraint(
            'ecosystem_vector_collections_conversation_id_fkey',
            'ecosystem_vector_collections',
            type_='foreignkey'
        )

    # Drop index if it exists
    if index_exists('ecosystem_vector_collections', 'ix_ecosystem_vector_collections_conversation_id'):
        op.drop_index('ix_ecosystem_vector_collections_conversation_id', table_name='ecosystem_vector_collections')

    # Now drop the columns if they exist
    if column_exists('ecosystem_vector_collections', 'conversation_id'):
        op.drop_column('ecosystem_vector_collections', 'conversation_id')

    if column_exists('ecosystem_vector_collections', 'is_conversation_specific'):
        op.drop_column('ecosystem_vector_collections', 'is_conversation_specific')


def downgrade() -> None:
    """Downgrade schema - restore conversation-specific collections."""
    # ===========================================================================
    # Step 1: Re-add conversation columns to EcosystemVectorCollection
    # ===========================================================================

    if not column_exists('ecosystem_vector_collections', 'conversation_id'):
        op.add_column('ecosystem_vector_collections', sa.Column(
            'conversation_id',
            sa.Integer(),
            nullable=True
        ))

    if not column_exists('ecosystem_vector_collections', 'is_conversation_specific'):
        op.add_column('ecosystem_vector_collections', sa.Column(
            'is_conversation_specific',
            sa.Boolean(),
            nullable=False,
            server_default='false'
        ))

    # Re-add foreign key
    if not fk_exists('ecosystem_vector_collections', 'ecosystem_vector_collections_conversation_id_fkey'):
        op.create_foreign_key(
            'ecosystem_vector_collections_conversation_id_fkey',
            'ecosystem_vector_collections',
            'conversations',
            ['conversation_id'],
            ['id']
        )

    # ===========================================================================
    # Step 2: Remove indexes from EcosystemDocument
    # ===========================================================================

    if index_exists('ecosystem_documents', 'ix_ecosystemdocument_conv_visibility'):
        op.drop_index('ix_ecosystemdocument_conv_visibility', table_name='ecosystem_documents')

    if index_exists('ecosystem_documents', 'ix_ecosystemdocument_visibility'):
        op.drop_index('ix_ecosystemdocument_visibility', table_name='ecosystem_documents')

    if index_exists('ecosystem_documents', 'ix_ecosystemdocument_user_id'):
        op.drop_index('ix_ecosystemdocument_user_id', table_name='ecosystem_documents')

    if index_exists('ecosystem_documents', 'ix_ecosystemdocument_conversation_id'):
        op.drop_index('ix_ecosystemdocument_conversation_id', table_name='ecosystem_documents')

    # ===========================================================================
    # Step 3: Drop foreign key constraints from EcosystemDocument
    # ===========================================================================

    if fk_exists('ecosystem_documents', 'fk_ecosystemdocument_user_id'):
        op.drop_constraint('fk_ecosystemdocument_user_id', 'ecosystem_documents', type_='foreignkey')

    if fk_exists('ecosystem_documents', 'fk_ecosystemdocument_conversation_id'):
        op.drop_constraint('fk_ecosystemdocument_conversation_id', 'ecosystem_documents', type_='foreignkey')

    # ===========================================================================
    # Step 4: Remove new columns from EcosystemDocument
    # ===========================================================================

    if column_exists('ecosystem_documents', 'source_type'):
        op.drop_column('ecosystem_documents', 'source_type')

    if column_exists('ecosystem_documents', 'visibility'):
        op.drop_column('ecosystem_documents', 'visibility')

    if column_exists('ecosystem_documents', 'user_id'):
        op.drop_column('ecosystem_documents', 'user_id')

    if column_exists('ecosystem_documents', 'conversation_id'):
        op.drop_column('ecosystem_documents', 'conversation_id')
