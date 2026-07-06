"""add_recovery_evaluation_and_tool_error_tracking

Revision ID: 6a995174fa2d
Revises: 2fa02de9ccb1
Create Date: 2026-03-30 15:21:56.268523

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '6a995174fa2d'
down_revision: Union[str, Sequence[str], None] = '2fa02de9ccb1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Create recovery_evaluations table for tracking why recovery doesn't happen
    op.create_table(
        'recovery_evaluations',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('scope', sa.String(length=20), nullable=False),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('entity_name', sa.String(length=200), nullable=True),
        sa.Column('eligible', sa.Boolean(), nullable=False),
        sa.Column('blocking_reason', sa.String(length=300), nullable=True),
        sa.Column('recovery_mode', sa.String(length=20), nullable=True),
        sa.Column('current_status', sa.String(length=20), nullable=True),
        sa.Column('provider_health', sa.Float(), nullable=True),
        sa.Column('provider_states', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('hysteresis_required_minutes', sa.Float(), nullable=True),
        sa.Column('hysteresis_elapsed_minutes', sa.Float(), nullable=True),
        sa.Column('hysteresis_stable_since', sa.DateTime(), nullable=True),
        sa.Column('threshold_key', sa.String(length=100), nullable=True),
        sa.Column('threshold_current_value', sa.Float(), nullable=True),
        sa.Column('threshold_recovery_value', sa.Float(), nullable=True),
        sa.Column('evaluated_by', sa.String(length=50), nullable=True),
        sa.Column('evaluated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_recovery_eval_scope_entity', 'recovery_evaluations', ['scope', 'entity_id'], unique=False)
    op.create_index('idx_recovery_eval_created', 'recovery_evaluations', ['evaluated_at'], unique=False)

    # Add error_type and retries to mcp_tool_call_logs for enhanced diagnostics
    op.add_column('mcp_tool_call_logs', sa.Column('error_type', sa.String(length=50), nullable=True))
    op.add_column('mcp_tool_call_logs', sa.Column('retries', sa.Integer(), nullable=False, server_default='0'))
    op.create_index('ix_mcp_tool_call_logs_error_type', 'mcp_tool_call_logs', ['error_type'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # Remove error tracking columns from mcp_tool_call_logs
    op.drop_index('ix_mcp_tool_call_logs_error_type', table_name='mcp_tool_call_logs')
    op.drop_column('mcp_tool_call_logs', 'retries')
    op.drop_column('mcp_tool_call_logs', 'error_type')

    # Drop recovery_evaluations table
    op.drop_index('idx_recovery_eval_created', table_name='recovery_evaluations')
    op.drop_index('idx_recovery_eval_scope_entity', table_name='recovery_evaluations')
    op.drop_table('recovery_evaluations')
