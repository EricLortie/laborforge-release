"""add_memory_composite_index

Revision ID: 0faaad549622
Revises: 2fb383c61521
Create Date: 2025-11-25 19:51:01.574310

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = '0faaad549622'
down_revision: Union[str, Sequence[str], None] = '2fb383c61521'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Create composite index for agent_memories to optimize similarity searches
    # This index speeds up queries that filter by namespace (ecosystem_id, entity_type, entity_id, memory_category)
    # and order by created_at (for finding recent memories)
    bind = op.get_bind()
    inspector = inspect(bind)
    if "agent_memories" not in set(inspector.get_table_names()):
        return

    existing_indexes = {ix.get("name") for ix in inspector.get_indexes("agent_memories")}
    if "ix_agent_memories_namespace_created" not in existing_indexes:
        op.create_index(
            'ix_agent_memories_namespace_created',
            'agent_memories',
            ['ecosystem_id', 'entity_type', 'entity_id', 'memory_category', 'created_at'],
            unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""
    # Drop composite index
    op.drop_index('ix_agent_memories_namespace_created', table_name='agent_memories')
