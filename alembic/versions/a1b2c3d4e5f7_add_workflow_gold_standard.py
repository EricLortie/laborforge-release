"""add workflow gold standard - self-healing, approvals, assignments, testing

Revision ID: a1b2c3d4e5f7
Revises: 28c46bd7457f
Create Date: 2026-02-19 22:00:00.000000

Phase 10: Workflow Gold Standard for Agentic Self-Service
- Self-healing configuration (auto-rollback, circuit breaker)
- Direct agent-workflow assignments
- Human-in-loop approval workflow
- Dry-run/test execution history
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f7'
down_revision: Union[str, Sequence[str], None] = '28c46bd7457f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # ==========================================================================
    # Add self-healing fields to langgraph_workflows
    # ==========================================================================
    op.add_column('langgraph_workflows', sa.Column(
        'auto_rollback_enabled', sa.Boolean(), nullable=False, server_default=sa.text('false')
    ))
    op.add_column('langgraph_workflows', sa.Column(
        'auto_rollback_threshold', sa.Numeric(precision=4, scale=2), nullable=False, server_default=sa.text('0.3')
    ))
    op.add_column('langgraph_workflows', sa.Column(
        'auto_rollback_window_minutes', sa.Integer(), nullable=False, server_default=sa.text('60')
    ))
    op.add_column('langgraph_workflows', sa.Column(
        'circuit_breaker_enabled', sa.Boolean(), nullable=False, server_default=sa.text('false')
    ))
    op.add_column('langgraph_workflows', sa.Column(
        'circuit_breaker_max_failures', sa.Integer(), nullable=False, server_default=sa.text('5')
    ))
    op.add_column('langgraph_workflows', sa.Column(
        'circuit_breaker_reset_seconds', sa.Integer(), nullable=False, server_default=sa.text('300')
    ))
    op.add_column('langgraph_workflows', sa.Column(
        'circuit_breaker_state', sa.String(length=20), nullable=False, server_default=sa.text("'closed'")
    ))
    op.add_column('langgraph_workflows', sa.Column(
        'circuit_breaker_last_failure', sa.TIMESTAMP(timezone=True), nullable=True
    ))
    op.add_column('langgraph_workflows', sa.Column(
        'circuit_breaker_failure_count', sa.Integer(), nullable=False, server_default=sa.text('0')
    ))
    op.add_column('langgraph_workflows', sa.Column(
        'requires_approval', sa.Boolean(), nullable=False, server_default=sa.text('false')
    ))
    op.add_column('langgraph_workflows', sa.Column(
        'approval_policy', sa.JSON(), nullable=True
    ))

    # Remove server defaults after population
    op.alter_column('langgraph_workflows', 'auto_rollback_enabled', server_default=None)
    op.alter_column('langgraph_workflows', 'auto_rollback_threshold', server_default=None)
    op.alter_column('langgraph_workflows', 'auto_rollback_window_minutes', server_default=None)
    op.alter_column('langgraph_workflows', 'circuit_breaker_enabled', server_default=None)
    op.alter_column('langgraph_workflows', 'circuit_breaker_max_failures', server_default=None)
    op.alter_column('langgraph_workflows', 'circuit_breaker_reset_seconds', server_default=None)
    op.alter_column('langgraph_workflows', 'circuit_breaker_state', server_default=None)
    op.alter_column('langgraph_workflows', 'circuit_breaker_failure_count', server_default=None)
    op.alter_column('langgraph_workflows', 'requires_approval', server_default=None)

    # ==========================================================================
    # Create agent_workflow_assignments table
    # ==========================================================================
    op.create_table(
        'agent_workflow_assignments',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('agent_id', sa.Integer(), nullable=False),
        sa.Column('workflow_id', sa.Integer(), nullable=False),
        sa.Column('assigned_by_user_id', sa.Integer(), nullable=True),
        sa.Column('assigned_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('can_execute', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('can_modify', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('can_deploy', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('can_delete', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('last_executed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('execution_count', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('assignment_reason', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workflow_id'], ['langgraph_workflows.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['assigned_by_user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('agent_id', 'workflow_id', name='uq_agent_workflow_assignment')
    )
    op.create_index('ix_agent_workflow_agent', 'agent_workflow_assignments', ['agent_id'], unique=False)
    op.create_index('ix_agent_workflow_workflow', 'agent_workflow_assignments', ['workflow_id'], unique=False)

    # ==========================================================================
    # Create workflow_approvals table
    # ==========================================================================
    op.create_table(
        'workflow_approvals',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('workflow_id', sa.Integer(), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('approval_type', sa.String(length=50), nullable=False),
        sa.Column('target_workspace', sa.String(length=50), nullable=True),
        sa.Column('target_version', sa.Integer(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False, server_default=sa.text("'pending'")),
        sa.Column('priority', sa.String(length=20), nullable=False, server_default=sa.text("'normal'")),
        sa.Column('requested_by_user_id', sa.Integer(), nullable=True),
        sa.Column('requested_by_agent_id', sa.Integer(), nullable=True),
        sa.Column('requested_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('request_reason', sa.Text(), nullable=True),
        sa.Column('request_context', sa.JSON(), nullable=True),
        sa.Column('reviewed_by_user_id', sa.Integer(), nullable=True),
        sa.Column('reviewed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('review_decision', sa.String(length=20), nullable=True),
        sa.Column('review_comments', sa.Text(), nullable=True),
        sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('executed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('execution_result', sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(['workflow_id'], ['langgraph_workflows.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['requested_by_user_id'], ['users.id']),
        sa.ForeignKeyConstraint(['requested_by_agent_id'], ['agents.id']),
        sa.ForeignKeyConstraint(['reviewed_by_user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_workflow_approval_workflow', 'workflow_approvals', ['workflow_id'], unique=False)
    op.create_index('ix_workflow_approval_status', 'workflow_approvals', ['status'], unique=False)
    op.create_index('ix_workflow_approval_requested', 'workflow_approvals', ['requested_at'], unique=False)

    # ==========================================================================
    # Create workflow_test_runs table
    # ==========================================================================
    op.create_table(
        'workflow_test_runs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('workflow_id', sa.Integer(), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('test_type', sa.String(length=50), nullable=False),
        sa.Column('input_data', sa.JSON(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('validation_passed', sa.Boolean(), nullable=True),
        sa.Column('structure_valid', sa.Boolean(), nullable=True),
        sa.Column('validation_errors', sa.JSON(), nullable=True),
        sa.Column('warnings', sa.JSON(), nullable=True),
        sa.Column('execution_preview', sa.JSON(), nullable=True),
        sa.Column('estimated_duration_ms', sa.Integer(), nullable=True),
        sa.Column('estimated_cost_usd', sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column('estimated_tokens', sa.Integer(), nullable=True),
        sa.Column('nodes_analyzed', sa.Integer(), nullable=True),
        sa.Column('node_issues', sa.JSON(), nullable=True),
        sa.Column('triggered_by_user_id', sa.Integer(), nullable=True),
        sa.Column('triggered_by_agent_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['workflow_id'], ['langgraph_workflows.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['triggered_by_user_id'], ['users.id']),
        sa.ForeignKeyConstraint(['triggered_by_agent_id'], ['agents.id']),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_workflow_test_workflow', 'workflow_test_runs', ['workflow_id'], unique=False)
    op.create_index('ix_workflow_test_ecosystem', 'workflow_test_runs', ['ecosystem_id'], unique=False)
    op.create_index('ix_workflow_test_created', 'workflow_test_runs', ['created_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # Drop tables
    op.drop_index('ix_workflow_test_created', table_name='workflow_test_runs')
    op.drop_index('ix_workflow_test_ecosystem', table_name='workflow_test_runs')
    op.drop_index('ix_workflow_test_workflow', table_name='workflow_test_runs')
    op.drop_table('workflow_test_runs')

    op.drop_index('ix_workflow_approval_requested', table_name='workflow_approvals')
    op.drop_index('ix_workflow_approval_status', table_name='workflow_approvals')
    op.drop_index('ix_workflow_approval_workflow', table_name='workflow_approvals')
    op.drop_table('workflow_approvals')

    op.drop_index('ix_agent_workflow_workflow', table_name='agent_workflow_assignments')
    op.drop_index('ix_agent_workflow_agent', table_name='agent_workflow_assignments')
    op.drop_table('agent_workflow_assignments')

    # Drop columns from langgraph_workflows
    op.drop_column('langgraph_workflows', 'approval_policy')
    op.drop_column('langgraph_workflows', 'requires_approval')
    op.drop_column('langgraph_workflows', 'circuit_breaker_failure_count')
    op.drop_column('langgraph_workflows', 'circuit_breaker_last_failure')
    op.drop_column('langgraph_workflows', 'circuit_breaker_state')
    op.drop_column('langgraph_workflows', 'circuit_breaker_reset_seconds')
    op.drop_column('langgraph_workflows', 'circuit_breaker_max_failures')
    op.drop_column('langgraph_workflows', 'circuit_breaker_enabled')
    op.drop_column('langgraph_workflows', 'auto_rollback_window_minutes')
    op.drop_column('langgraph_workflows', 'auto_rollback_threshold')
    op.drop_column('langgraph_workflows', 'auto_rollback_enabled')
