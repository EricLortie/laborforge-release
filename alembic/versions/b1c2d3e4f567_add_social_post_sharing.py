"""add_social_post_sharing

Revision ID: b1c2d3e4f567
Revises: af95eb35293e
Create Date: 2026-02-12 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b1c2d3e4f567'
down_revision: Union[str, Sequence[str], None] = 'af95eb35293e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add sharing columns to social_posts table."""
    # Internal content sharing
    op.add_column('social_posts', sa.Column(
        'shared_resource_type',
        sa.String(length=50),
        nullable=True,
        comment='Type of shared internal resource: document, conversation, workflow, social_post, agent, ecosystem'
    ))
    op.add_column('social_posts', sa.Column(
        'shared_resource_id',
        sa.Integer(),
        nullable=True,
        comment='ID of the shared internal resource'
    ))
    op.add_column('social_posts', sa.Column(
        'shared_resource_metadata',
        postgresql.JSONB(astext_type=sa.Text()),
        nullable=True,
        server_default='{}',
        comment='Cached metadata for the shared internal resource'
    ))

    # External URL sharing
    op.add_column('social_posts', sa.Column(
        'shared_url',
        sa.String(length=2000),
        nullable=True,
        comment='External URL being shared'
    ))
    op.add_column('social_posts', sa.Column(
        'shared_url_metadata',
        postgresql.JSONB(astext_type=sa.Text()),
        nullable=True,
        server_default='{}',
        comment='Cached OpenGraph metadata for the shared URL'
    ))

    # Create index on shared_resource_type for efficient queries
    op.create_index(
        'ix_social_posts_shared_resource_type',
        'social_posts',
        ['shared_resource_type'],
        unique=False
    )


def downgrade() -> None:
    """Remove sharing columns from social_posts table."""
    op.drop_index('ix_social_posts_shared_resource_type', table_name='social_posts')
    op.drop_column('social_posts', 'shared_url_metadata')
    op.drop_column('social_posts', 'shared_url')
    op.drop_column('social_posts', 'shared_resource_metadata')
    op.drop_column('social_posts', 'shared_resource_id')
    op.drop_column('social_posts', 'shared_resource_type')
