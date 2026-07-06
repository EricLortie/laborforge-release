"""add_memory_ttl_and_verification_fields

Revision ID: 4bb9bde9de8d
Revises: b6d1ae2c45a4
Create Date: 2026-03-31 11:15:19.862758

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4bb9bde9de8d'
down_revision: Union[str, Sequence[str], None] = 'b6d1ae2c45a4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Add nullable columns first
    op.add_column('agent_memories', sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column('agent_memories', sa.Column('requires_verification', sa.Boolean(), nullable=True, server_default='false'))
    op.add_column('agent_memories', sa.Column('verification_prompt', sa.Text(), nullable=True))
    op.add_column('agent_memories', sa.Column('last_verified_at', sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column('agent_memories', sa.Column('first_occurred_at', sa.TIMESTAMP(timezone=True), nullable=True))

    # Add columns with server_default for existing rows
    op.add_column('agent_memories', sa.Column('verification_count', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('agent_memories', sa.Column('occurrence_count', sa.Integer(), nullable=False, server_default='1'))

    # Create indexes
    op.create_index(op.f('ix_agent_memories_expires_at'), 'agent_memories', ['expires_at'], unique=False)
    op.create_index(op.f('ix_agent_memories_requires_verification'), 'agent_memories', ['requires_verification'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_agent_memories_requires_verification'), table_name='agent_memories')
    op.drop_index(op.f('ix_agent_memories_expires_at'), table_name='agent_memories')
    op.drop_column('agent_memories', 'first_occurred_at')
    op.drop_column('agent_memories', 'occurrence_count')
    op.drop_column('agent_memories', 'verification_count')
    op.drop_column('agent_memories', 'last_verified_at')
    op.drop_column('agent_memories', 'verification_prompt')
    op.drop_column('agent_memories', 'requires_verification')
    op.drop_column('agent_memories', 'expires_at')
