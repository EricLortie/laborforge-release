"""add tasks primitive progress fields to sub_agent_executions

Revision ID: 54e0c4609724
Revises: 7a1e9c0b2d4f
Create Date: 2026-04-16 14:53:49.309519

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '54e0c4609724'
down_revision: Union[str, Sequence[str], None] = '7a1e9c0b2d4f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # NOTE: autogenerate also detected two agent_memories indexes from
    # concurrent in-flight work that hasn't been migrated yet. Those are
    # intentionally omitted here — they belong in the prompt-structure work's
    # own migration.
    op.add_column(
        'sub_agent_executions',
        sa.Column('progress_pct', sa.Float(), nullable=True),
    )
    op.add_column(
        'sub_agent_executions',
        sa.Column('progress_message', sa.Text(), nullable=True),
    )
    op.add_column(
        'sub_agent_executions',
        sa.Column('progress_updated_at', sa.TIMESTAMP(timezone=True), nullable=True),
    )
    # Existing rows need a default — otherwise the NOT NULL add fails.
    op.add_column(
        'sub_agent_executions',
        sa.Column(
            'cancel_requested',
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('sub_agent_executions', 'cancel_requested')
    op.drop_column('sub_agent_executions', 'progress_updated_at')
    op.drop_column('sub_agent_executions', 'progress_message')
    op.drop_column('sub_agent_executions', 'progress_pct')
