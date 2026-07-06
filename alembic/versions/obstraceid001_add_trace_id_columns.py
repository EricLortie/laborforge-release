"""add trace_id correlation columns to messages and mcp_tool_call_logs

Observability correlation spine. One OpenTelemetry trace_id links a turn's
saved Message, its UnifiedCostRecord (joined via Message.id -> message_id), and
its MCPToolCallLog rows, so a turn can be reconstructed by id rather than by
(conversation_id, timestamp) heuristics. Distinct from messages.federation_trace_id
(a different subsystem). Both columns are nullable + indexed; backfill is not
attempted (historical rows simply have NULL).

Revision ID: obstraceid001
Revises: 93d37242f9b4
Create Date: 2026-06-18

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'obstraceid001'
down_revision: Union[str, Sequence[str], None] = '93d37242f9b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('messages', sa.Column('trace_id', sa.String(length=64), nullable=True))
    op.create_index(op.f('ix_messages_trace_id'), 'messages', ['trace_id'], unique=False)
    op.add_column('mcp_tool_call_logs', sa.Column('trace_id', sa.String(length=64), nullable=True))
    op.create_index(op.f('ix_mcp_tool_call_logs_trace_id'), 'mcp_tool_call_logs', ['trace_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_mcp_tool_call_logs_trace_id'), table_name='mcp_tool_call_logs')
    op.drop_column('mcp_tool_call_logs', 'trace_id')
    op.drop_index(op.f('ix_messages_trace_id'), table_name='messages')
    op.drop_column('messages', 'trace_id')
