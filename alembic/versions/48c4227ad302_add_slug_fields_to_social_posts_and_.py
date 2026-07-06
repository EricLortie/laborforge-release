"""add_slug_fields_to_social_posts_and_conversations

Revision ID: 48c4227ad302
Revises: f6g7h8i9j0k1
Create Date: 2026-02-15 12:11:52.609610

"""
from typing import Sequence, Union
import secrets

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '48c4227ad302'
down_revision: Union[str, Sequence[str], None] = 'f6g7h8i9j0k1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# URL-safe alphabet (lowercase alphanumeric, no ambiguous chars)
SAFE_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"
SHORT_CODE_SIZE = 12


def generate_short_code(size: int = SHORT_CODE_SIZE) -> str:
    """Generate a cryptographically secure short code."""
    return ''.join(secrets.choice(SAFE_ALPHABET) for _ in range(size))


def upgrade() -> None:
    """Upgrade schema."""
    # ==============================================================
    # 1. CONVERSATIONS: Add slug field with backfill
    # ==============================================================

    # Step 1a: Add column as nullable first
    op.add_column('conversations', sa.Column('slug', sa.String(length=24), nullable=True))

    # Step 1b: Backfill existing conversations with generated slugs
    connection = op.get_bind()
    conversations = connection.execute(
        sa.text("SELECT id FROM conversations WHERE slug IS NULL")
    ).fetchall()

    for (conv_id,) in conversations:
        slug = generate_short_code()
        # Ensure uniqueness - try up to 10 times
        for attempt in range(10):
            existing = connection.execute(
                sa.text("SELECT 1 FROM conversations WHERE slug = :slug"),
                {"slug": slug}
            ).fetchone()
            if not existing:
                break
            slug = generate_short_code()

        connection.execute(
            sa.text("UPDATE conversations SET slug = :slug WHERE id = :id"),
            {"slug": slug, "id": conv_id}
        )

    # Step 1c: Make column NOT NULL and add unique index
    op.alter_column('conversations', 'slug', nullable=False)
    op.create_index(op.f('ix_conversations_slug'), 'conversations', ['slug'], unique=True)

    # ==============================================================
    # 2. SOCIAL_POSTS: Add post_slug field with backfill
    # ==============================================================

    # Step 2a: Add column as nullable first
    op.add_column('social_posts', sa.Column('post_slug', sa.String(length=24), nullable=True))

    # Step 2b: Backfill existing social posts with generated slugs
    posts = connection.execute(
        sa.text("SELECT id, ecosystem_id FROM social_posts WHERE post_slug IS NULL")
    ).fetchall()

    # Track slugs per ecosystem to ensure uniqueness within ecosystem
    ecosystem_slugs: dict = {}

    for (post_id, eco_id) in posts:
        if eco_id not in ecosystem_slugs:
            ecosystem_slugs[eco_id] = set()

        # Generate unique slug within ecosystem
        slug = generate_short_code()
        for attempt in range(10):
            if slug not in ecosystem_slugs[eco_id]:
                # Also check DB for existing slugs in this ecosystem
                existing = connection.execute(
                    sa.text("SELECT 1 FROM social_posts WHERE ecosystem_id = :eco_id AND post_slug = :slug"),
                    {"eco_id": eco_id, "slug": slug}
                ).fetchone()
                if not existing:
                    break
            slug = generate_short_code()

        ecosystem_slugs[eco_id].add(slug)
        connection.execute(
            sa.text("UPDATE social_posts SET post_slug = :slug WHERE id = :id"),
            {"slug": slug, "id": post_id}
        )

    # Step 2c: Make column NOT NULL and add indexes/constraints
    op.alter_column('social_posts', 'post_slug', nullable=False)
    op.create_index(op.f('ix_social_posts_post_slug'), 'social_posts', ['post_slug'], unique=False)
    op.create_unique_constraint('uq_social_posts_ecosystem_slug', 'social_posts', ['ecosystem_id', 'post_slug'])


def downgrade() -> None:
    """Downgrade schema."""
    # Remove social_posts constraints and column
    op.drop_constraint('uq_social_posts_ecosystem_slug', 'social_posts', type_='unique')
    op.drop_index(op.f('ix_social_posts_post_slug'), table_name='social_posts')
    op.drop_column('social_posts', 'post_slug')

    # Remove conversations index and column
    op.drop_index(op.f('ix_conversations_slug'), table_name='conversations')
    op.drop_column('conversations', 'slug')
