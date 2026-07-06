"""Make memory_extraction_tracking.user_id nullable

Support memory extraction for agent-only conversations (journal, agent-agent, workflows)
where there is no human user but memories should still be extracted.

Revision ID: 8a3f2c7d9e1b
Revises: e8522dc128f7
Create Date: 2026-01-28

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '8a3f2c7d9e1b'
down_revision: Union[str, Sequence[str], None] = 'e8522dc128f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Make user_id nullable to support agent-only conversations."""
    op.alter_column(
        'memory_extraction_tracking',
        'user_id',
        existing_type=sa.Integer(),
        nullable=True
    )


def downgrade() -> None:
    """Revert user_id to non-nullable (will fail if NULL values exist)."""
    op.alter_column(
        'memory_extraction_tracking',
        'user_id',
        existing_type=sa.Integer(),
        nullable=False
    )
