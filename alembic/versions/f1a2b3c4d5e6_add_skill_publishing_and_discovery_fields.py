"""add_skill_publishing_and_discovery_fields

Revision ID: f1a2b3c4d5e6
Revises: e144a77b5782
Create Date: 2026-02-07 16:00:00.000000

Adds publishing and discovery control fields to skills table:
- is_published, published_at: Publishing workflow gates
- listed, indexable, featured, verified: Discovery controls
- fork_policy, attribution_required, fork_count: Fork policy fields
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy import text

# revision identifiers, used by Alembic.
revision: str = 'f1a2b3c4d5e6'
down_revision: Union[str, Sequence[str], None] = 'e144a77b5782'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def column_exists(table: str, column: str) -> bool:
    """Check if a column exists in a table (idempotent check)."""
    conn = op.get_bind()
    result = conn.execute(text("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_name = :table AND column_name = :column
        )
    """), {"table": table, "column": column})
    return result.scalar()


def upgrade() -> None:
    """Add publishing and discovery fields to skills table."""

    # Publishing & Discovery Controls
    if not column_exists('skills', 'is_published'):
        op.add_column('skills', sa.Column('is_published', sa.Boolean(), nullable=False, server_default='false'))

    if not column_exists('skills', 'published_at'):
        op.add_column('skills', sa.Column('published_at', sa.TIMESTAMP(timezone=True), nullable=True))

    if not column_exists('skills', 'listed'):
        op.add_column('skills', sa.Column('listed', sa.Boolean(), nullable=False, server_default='true'))

    if not column_exists('skills', 'indexable'):
        op.add_column('skills', sa.Column('indexable', sa.Boolean(), nullable=False, server_default='false'))

    if not column_exists('skills', 'featured'):
        op.add_column('skills', sa.Column('featured', sa.Boolean(), nullable=False, server_default='false'))

    if not column_exists('skills', 'verified'):
        op.add_column('skills', sa.Column('verified', sa.Boolean(), nullable=False, server_default='false'))

    # Fork Policy
    if not column_exists('skills', 'fork_policy'):
        op.add_column('skills', sa.Column('fork_policy', sa.String(length=20), nullable=False, server_default='with_attribution'))

    if not column_exists('skills', 'attribution_required'):
        op.add_column('skills', sa.Column('attribution_required', sa.Boolean(), nullable=False, server_default='true'))

    if not column_exists('skills', 'fork_count'):
        op.add_column('skills', sa.Column('fork_count', sa.Integer(), nullable=False, server_default='0'))


def downgrade() -> None:
    """Remove publishing and discovery fields from skills table."""
    # Note: downgrade removes columns without idempotent checks
    # since if we're downgrading, the columns should exist

    op.drop_column('skills', 'fork_count')
    op.drop_column('skills', 'attribution_required')
    op.drop_column('skills', 'fork_policy')
    op.drop_column('skills', 'verified')
    op.drop_column('skills', 'featured')
    op.drop_column('skills', 'indexable')
    op.drop_column('skills', 'listed')
    op.drop_column('skills', 'published_at')
    op.drop_column('skills', 'is_published')
