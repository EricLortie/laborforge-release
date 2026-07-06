"""add deferral_count to tasks (LF-3)

Tracks consecutive LLM-backbone-down deferrals (deferred_backbone_down) so a
task blocked across many cycles can be escalated to an operator review signal
without ever being marked failed. Reset to 0 when the task next runs.

Revision ID: 6d89f2edb4d3
Revises: b93e88c40202
Create Date: 2026-06-23 19:18:14.202448

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6d89f2edb4d3'
down_revision: Union[str, Sequence[str], None] = 'b93e88c40202'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('tasks', sa.Column('deferral_count', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('tasks', 'deferral_count')
