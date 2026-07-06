"""add conversation_id to bug_reports

Revision ID: 3d22c041d4c1
Revises: s5r7q9m2p0x1
Create Date: 2026-04-20 19:22:11.385143

Scoped to bug_reports.conversation_id only. Autogenerate detected additional
drift on agent_memories indices and eval_datasets FK that is unrelated to
this feature; those are left for a separate follow-up.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3d22c041d4c1'
down_revision: Union[str, Sequence[str], None] = 's5r7q9m2p0x1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'bug_reports',
        sa.Column('conversation_id', sa.Integer(), nullable=True),
    )
    op.create_index(
        op.f('ix_bug_reports_conversation_id'),
        'bug_reports',
        ['conversation_id'],
        unique=False,
    )
    op.create_foreign_key(
        'fk_bug_reports_conversation_id_conversations',
        'bug_reports',
        'conversations',
        ['conversation_id'],
        ['id'],
        ondelete='SET NULL',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        'fk_bug_reports_conversation_id_conversations',
        'bug_reports',
        type_='foreignkey',
    )
    op.drop_index(
        op.f('ix_bug_reports_conversation_id'),
        table_name='bug_reports',
    )
    op.drop_column('bug_reports', 'conversation_id')
