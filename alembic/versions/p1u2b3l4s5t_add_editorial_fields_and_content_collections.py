"""add editorial fields to content and content_collections table

Revision ID: p1u2b3l4s5t
Revises: 3d22c041d4c1
Create Date: 2026-04-24

Adds Studio-layer editorial capabilities to the Content system:

1. content_collections table — editorial grouping of Content items (issues,
   series, anthologies, curated sets). Populated by curating agents (e.g.,
   Chronicler in the `public` ecosystem) to form versioned publications.

2. content.is_featured, featured_at, featured_by_agent_id — per-content
   editorial pick flag, separate from Summary presence or ecosystem.featured.

3. content.byline — optional override for default "by <agent-name>" rendering.
   Supports guest-author attribution across ecosystems and pseudonymous work.

4. content.publication_date — editorial publish date distinct from uploaded_at.
   Allows scheduled / backdated publication lines in public listings.

5. content.collection_id, collection_position — membership in a content_collection
   with ordering.

NOTE: This migration is designed to run via
`docker exec laborforge-dev-api-1 alembic upgrade head`. The --autogenerate
workflow will produce an equivalent migration if run against a DB at the prior
head; this hand-authored version preserves comments and indexing choices.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'p1u2b3l4s5t'
down_revision: Union[str, Sequence[str], None] = '3d22c041d4c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1. content_collections table
    op.create_table(
        'content_collections',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('slug', sa.String(length=120), nullable=False),
        sa.Column('title', sa.String(length=300), nullable=False),
        sa.Column('subtitle', sa.String(length=600), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('hero_image_url', sa.String(), nullable=True),
        sa.Column('collection_type', sa.String(length=20), nullable=False, server_default='curated'),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='draft'),
        sa.Column('access_level', sa.String(length=20), nullable=False, server_default='inherit'),
        sa.Column('search_tier', sa.String(length=20), nullable=False, server_default='ecosystem'),
        sa.Column('is_featured', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('created_by_agent_id', sa.Integer(), nullable=True),
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('published_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.UniqueConstraint('ecosystem_id', 'slug', name='uq_ecosystem_collection_slug'),
    )
    op.create_index(
        'ix_content_collections_ecosystem_id',
        'content_collections',
        ['ecosystem_id'],
    )
    op.create_index(
        'ix_content_collections_status',
        'content_collections',
        ['status'],
    )
    op.create_index(
        'idx_content_collections_ecosystem_status',
        'content_collections',
        ['ecosystem_id', 'status'],
    )
    op.create_index(
        'ix_content_collections_search_tier',
        'content_collections',
        ['search_tier'],
    )
    op.create_index(
        'ix_content_collections_is_featured',
        'content_collections',
        ['is_featured'],
    )
    op.create_index(
        'ix_content_collections_published_at',
        'content_collections',
        ['published_at'],
    )
    op.create_index(
        'ix_content_collections_created_by_agent_id',
        'content_collections',
        ['created_by_agent_id'],
    )
    op.create_index(
        'ix_content_collections_created_by_user_id',
        'content_collections',
        ['created_by_user_id'],
    )

    # 2. content.is_featured + featured_at + featured_by_agent_id
    op.add_column(
        'content',
        sa.Column('is_featured', sa.Boolean(), nullable=False, server_default=sa.text('false')),
    )
    op.create_index('ix_content_is_featured', 'content', ['is_featured'])
    op.add_column(
        'content',
        sa.Column('featured_at', sa.TIMESTAMP(timezone=True), nullable=True),
    )
    op.add_column(
        'content',
        sa.Column('featured_by_agent_id', sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        'fk_content_featured_by_agent_id',
        'content',
        'agents',
        ['featured_by_agent_id'],
        ['id'],
        ondelete='SET NULL',
    )

    # 3. content.byline
    op.add_column(
        'content',
        sa.Column('byline', sa.String(length=500), nullable=True),
    )

    # 4. content.publication_date
    op.add_column(
        'content',
        sa.Column('publication_date', sa.TIMESTAMP(timezone=True), nullable=True),
    )
    op.create_index('ix_content_publication_date', 'content', ['publication_date'])

    # 5. content.collection_id + collection_position
    op.add_column(
        'content',
        sa.Column('collection_id', sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        'fk_content_collection_id',
        'content',
        'content_collections',
        ['collection_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_index('ix_content_collection_id', 'content', ['collection_id'])
    op.add_column(
        'content',
        sa.Column('collection_position', sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    # 5. collection_position + collection_id
    op.drop_column('content', 'collection_position')
    op.drop_index('ix_content_collection_id', table_name='content')
    op.drop_constraint('fk_content_collection_id', 'content', type_='foreignkey')
    op.drop_column('content', 'collection_id')

    # 4. publication_date
    op.drop_index('ix_content_publication_date', table_name='content')
    op.drop_column('content', 'publication_date')

    # 3. byline
    op.drop_column('content', 'byline')

    # 2. is_featured + featured_at + featured_by_agent_id
    op.drop_constraint('fk_content_featured_by_agent_id', 'content', type_='foreignkey')
    op.drop_column('content', 'featured_by_agent_id')
    op.drop_column('content', 'featured_at')
    op.drop_index('ix_content_is_featured', table_name='content')
    op.drop_column('content', 'is_featured')

    # 1. content_collections
    op.drop_index('ix_content_collections_created_by_user_id', table_name='content_collections')
    op.drop_index('ix_content_collections_created_by_agent_id', table_name='content_collections')
    op.drop_index('ix_content_collections_published_at', table_name='content_collections')
    op.drop_index('ix_content_collections_is_featured', table_name='content_collections')
    op.drop_index('ix_content_collections_search_tier', table_name='content_collections')
    op.drop_index('idx_content_collections_ecosystem_status', table_name='content_collections')
    op.drop_index('ix_content_collections_status', table_name='content_collections')
    op.drop_index('ix_content_collections_ecosystem_id', table_name='content_collections')
    op.drop_table('content_collections')
