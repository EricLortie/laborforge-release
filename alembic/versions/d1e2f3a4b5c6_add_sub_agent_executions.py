"""Add sub_agent_executions table for agent orchestration

Revision ID: d1e2f3a4b5c6
Revises: cb67f1bc3438
Create Date: 2026-02-06

This migration adds the sub_agent_executions table to support sub-agent
spawning and orchestration. Enables agents to delegate tasks to specialized
sub-agents (like Bot) with context isolation and tool restrictions.

Following patterns from Claude Code's Task tool and LangGraph subagents.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'd1e2f3a4b5c6'
down_revision: Union[str, Sequence[str], None] = 'cb67f1bc3438'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create sub_agent_executions table."""
    op.create_table(
        'sub_agent_executions',
        # Primary key
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),

        # Unique execution ID for external references
        sa.Column('execution_id', sa.String(length=64), nullable=False),

        # Multi-tenancy
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),

        # Parent context
        sa.Column('parent_agent_id', sa.Integer(), nullable=True),
        sa.Column('parent_conversation_id', sa.Integer(), nullable=True),
        sa.Column('parent_user_id', sa.Integer(), nullable=True),
        sa.Column('parent_execution_id', sa.Integer(), nullable=True),

        # Sub-agent context
        sa.Column('sub_agent_id', sa.Integer(), nullable=True),
        sa.Column('sub_conversation_id', sa.Integer(), nullable=True),

        # Task specification
        sa.Column('task', sa.Text(), nullable=False),
        sa.Column('task_context', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),

        # Execution mode and priority
        sa.Column('execution_mode', sa.String(length=20), server_default='foreground', nullable=False),
        sa.Column('priority', sa.String(length=20), server_default='normal', nullable=False),

        # Tool restrictions
        sa.Column('tools_allowed', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('tools_disallowed', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('tools_used', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),

        # Recursion prevention
        sa.Column('spawn_depth', sa.Integer(), server_default='1', nullable=False),
        sa.Column('max_spawn_depth', sa.Integer(), server_default='3', nullable=False),

        # Execution limits
        sa.Column('max_iterations', sa.Integer(), server_default='10', nullable=False),
        sa.Column('iterations_used', sa.Integer(), server_default='0', nullable=False),

        # Status tracking
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=False),

        # Results
        sa.Column('result_summary', sa.Text(), nullable=True),
        sa.Column('result_full', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('error_traceback', sa.Text(), nullable=True),

        # Timing
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('started_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('completed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),

        # Provider tracking
        sa.Column('provider_used', sa.String(length=50), nullable=True),
        sa.Column('model_used', sa.String(length=100), nullable=True),
        sa.Column('tokens_used', sa.Integer(), nullable=True),

        # Constraints
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['parent_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['parent_conversation_id'], ['conversations.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['parent_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['parent_execution_id'], ['sub_agent_executions.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['sub_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['sub_conversation_id'], ['conversations.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )

    # Create indexes for common query patterns
    op.create_index('ix_sub_agent_exec_execution_id', 'sub_agent_executions', ['execution_id'], unique=True)
    op.create_index('ix_sub_agent_exec_parent_agent', 'sub_agent_executions', ['parent_agent_id'], unique=False)
    op.create_index('ix_sub_agent_exec_parent_conv', 'sub_agent_executions', ['parent_conversation_id'], unique=False)
    op.create_index('ix_sub_agent_exec_status', 'sub_agent_executions', ['status'], unique=False)
    op.create_index('ix_sub_agent_exec_ecosystem', 'sub_agent_executions', ['ecosystem_id'], unique=False)
    op.create_index('ix_sub_agent_exec_created', 'sub_agent_executions', ['created_at'], unique=False)


def downgrade() -> None:
    """Drop sub_agent_executions table."""
    op.drop_index('ix_sub_agent_exec_created', table_name='sub_agent_executions')
    op.drop_index('ix_sub_agent_exec_ecosystem', table_name='sub_agent_executions')
    op.drop_index('ix_sub_agent_exec_status', table_name='sub_agent_executions')
    op.drop_index('ix_sub_agent_exec_parent_conv', table_name='sub_agent_executions')
    op.drop_index('ix_sub_agent_exec_parent_agent', table_name='sub_agent_executions')
    op.drop_index('ix_sub_agent_exec_execution_id', table_name='sub_agent_executions')
    op.drop_table('sub_agent_executions')
