"""Add session lifecycle management fields to conversations

Revision ID: 2938617d91ec
Revises: 2f306e17d132
Create Date: 2026-02-06 23:45:01.279287

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '2938617d91ec'
down_revision: Union[str, Sequence[str], None] = '2f306e17d132'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Session status - add as nullable first, set default, then make NOT NULL
    op.add_column('conversations', sa.Column('session_status', sa.String(length=20), nullable=True))

    # Set default value for existing rows based on their current status
    op.execute("""
        UPDATE conversations
        SET session_status = CASE
            WHEN status = 'active' THEN 'active'
            WHEN status = 'archived' THEN 'completed'
            WHEN status = 'deleted' THEN 'terminated'
            WHEN status = 'completed' THEN 'completed'
            WHEN status = 'failed' THEN 'terminated'
            ELSE 'active'
        END
    """)

    # Now make it NOT NULL with a server default for future rows
    op.alter_column('conversations', 'session_status',
                    existing_type=sa.String(length=20),
                    nullable=False,
                    server_default='active')

    # Add remaining columns
    op.add_column('conversations', sa.Column('ended_at', sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column('conversations', sa.Column('ended_reason', sa.String(length=50), nullable=True))
    op.add_column('conversations', sa.Column('ended_by_entity_type', sa.String(length=20), nullable=True))
    op.add_column('conversations', sa.Column('ended_by_entity_id', sa.Integer(), nullable=True))
    op.add_column('conversations', sa.Column('end_summary', sa.Text(), nullable=True))
    op.add_column('conversations', sa.Column('handoff_target_type', sa.String(length=20), nullable=True))
    op.add_column('conversations', sa.Column('handoff_target_id', sa.String(), nullable=True))
    op.add_column('conversations', sa.Column('handoff_context', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('conversations', sa.Column('handoff_accepted_at', sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column('conversations', sa.Column('session_config', postgresql.JSONB(astext_type=sa.Text()), nullable=True))

    # Create index
    op.create_index(op.f('ix_conversations_session_status'), 'conversations', ['session_status'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_conversations_session_status'), table_name='conversations')
    op.drop_column('conversations', 'session_config')
    op.drop_column('conversations', 'handoff_accepted_at')
    op.drop_column('conversations', 'handoff_context')
    op.drop_column('conversations', 'handoff_target_id')
    op.drop_column('conversations', 'handoff_target_type')
    op.drop_column('conversations', 'end_summary')
    op.drop_column('conversations', 'ended_by_entity_id')
    op.drop_column('conversations', 'ended_by_entity_type')
    op.drop_column('conversations', 'ended_reason')
    op.drop_column('conversations', 'ended_at')
    op.drop_column('conversations', 'session_status')
