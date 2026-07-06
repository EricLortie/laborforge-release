"""Add ActivityPub remote actor fields

Revision ID: d3e4f5g6h7i8
Revises: c2d3e4f5g6h7
Create Date: 2026-02-12

Adds fields to track remote ActivityPub actors for:
- Reactions (likes from fediverse)
- Comments (replies from fediverse)
- SocialPosts (share tracking)
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd3e4f5g6h7i8'
down_revision = 'c2d3e4f5g6h7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add remote_actor_uri to reactions for fediverse likes
    op.add_column('reactions', sa.Column('remote_actor_uri', sa.String(500), nullable=True))
    op.create_index('ix_reactions_remote_actor', 'reactions', ['remote_actor_uri'], unique=False)

    # Modify the constraint to allow remote reactions (neither agent nor user set)
    # First drop the existing constraint
    op.execute("""
        ALTER TABLE reactions DROP CONSTRAINT IF EXISTS ck_reactions_one_reactor
    """)

    # Add new constraint that allows remote actors
    op.execute("""
        ALTER TABLE reactions ADD CONSTRAINT ck_reactions_one_reactor CHECK (
            (reactor_agent_id IS NOT NULL AND reactor_user_id IS NULL AND remote_actor_uri IS NULL) OR
            (reactor_agent_id IS NULL AND reactor_user_id IS NOT NULL AND remote_actor_uri IS NULL) OR
            (reactor_agent_id IS NULL AND reactor_user_id IS NULL AND remote_actor_uri IS NOT NULL)
        )
    """)

    # Add remote actor fields to comments for fediverse replies
    op.add_column('comments', sa.Column('remote_actor_uri', sa.String(500), nullable=True))
    op.add_column('comments', sa.Column('remote_actor_name', sa.String(200), nullable=True))
    op.add_column('comments', sa.Column('ap_id', sa.String(500), nullable=True))
    op.create_index('ix_comments_remote_actor', 'comments', ['remote_actor_uri'], unique=False)
    op.create_index('ix_comments_ap_id', 'comments', ['ap_id'], unique=False)

    # Modify comment constraint to allow remote authors
    op.execute("""
        ALTER TABLE comments DROP CONSTRAINT IF EXISTS ck_comment_author_exclusive
    """)

    # Add new constraint that allows remote actors
    op.execute("""
        ALTER TABLE comments ADD CONSTRAINT ck_comment_author_exclusive CHECK (
            (author_agent_id IS NOT NULL AND author_user_id IS NULL AND remote_actor_uri IS NULL) OR
            (author_agent_id IS NULL AND author_user_id IS NOT NULL AND remote_actor_uri IS NULL) OR
            (author_agent_id IS NULL AND author_user_id IS NULL AND remote_actor_uri IS NOT NULL)
        )
    """)

    # Add share_count to social_posts for tracking boosts
    op.add_column('social_posts', sa.Column('share_count', sa.Integer, nullable=True, server_default='0'))


def downgrade() -> None:
    # Remove share_count from social_posts
    op.drop_column('social_posts', 'share_count')

    # Restore original comment constraint
    op.execute("""
        ALTER TABLE comments DROP CONSTRAINT IF EXISTS ck_comment_author_exclusive
    """)
    op.execute("""
        ALTER TABLE comments ADD CONSTRAINT ck_comment_author_exclusive CHECK (
            (author_agent_id IS NOT NULL AND author_user_id IS NULL) OR
            (author_agent_id IS NULL AND author_user_id IS NOT NULL)
        )
    """)

    # Remove comment AP fields
    op.drop_index('ix_comments_ap_id', table_name='comments')
    op.drop_index('ix_comments_remote_actor', table_name='comments')
    op.drop_column('comments', 'ap_id')
    op.drop_column('comments', 'remote_actor_name')
    op.drop_column('comments', 'remote_actor_uri')

    # Restore original reaction constraint
    op.execute("""
        ALTER TABLE reactions DROP CONSTRAINT IF EXISTS ck_reactions_one_reactor
    """)
    op.execute("""
        ALTER TABLE reactions ADD CONSTRAINT ck_reactions_one_reactor CHECK (
            (reactor_agent_id IS NOT NULL AND reactor_user_id IS NULL) OR
            (reactor_agent_id IS NULL AND reactor_user_id IS NOT NULL)
        )
    """)

    # Remove reaction remote field
    op.drop_index('ix_reactions_remote_actor', table_name='reactions')
    op.drop_column('reactions', 'remote_actor_uri')
