"""add_task_scheduling_system

Revision ID: e7f8a9b0c1d2
Revises: dc8404b6e96a
Create Date: 2026-03-22 14:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'e7f8a9b0c1d2'
down_revision: Union[str, Sequence[str], None] = 'dc8404b6e96a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # ==========================================================================
    # 1. PLATFORM TASK DEFINITIONS - Registry of configurable platform tasks
    # ==========================================================================
    op.create_table('platform_task_definitions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('task_name', sa.String(length=255), nullable=False, comment='Unique task name'),
        sa.Column('celery_task_path', sa.String(length=500), nullable=False, comment='Full path to Celery task'),
        sa.Column('display_name', sa.String(length=255), nullable=False, comment='Human-readable task name'),
        sa.Column('description', sa.Text(), nullable=True, comment='Task description for admins'),
        sa.Column('category', sa.String(length=50), nullable=False, comment='Task category'),
        sa.Column('default_schedule', sa.String(length=100), nullable=False, comment='Default cron expression'),
        sa.Column('default_queue', sa.String(length=50), server_default='default', nullable=True),
        sa.Column('default_priority', sa.Integer(), server_default='5', nullable=True),
        sa.Column('is_overridable', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('is_disableable', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('is_critical', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('min_interval_seconds', sa.Integer(), nullable=True),
        sa.Column('max_interval_seconds', sa.Integer(), nullable=True),
        sa.Column('requires_agent', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('requires_llm', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('config_schema', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('default_config', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_platform_task_definitions_task_name'), 'platform_task_definitions', ['task_name'], unique=True)
    op.create_index('ix_platform_task_category', 'platform_task_definitions', ['category'], unique=False)

    # ==========================================================================
    # 2. ECOSYSTEM TASK CONFIGS - Per-ecosystem overrides for platform tasks
    # ==========================================================================
    op.create_table('ecosystem_task_configs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('platform_task_id', sa.Integer(), nullable=False),
        sa.Column('enabled', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('schedule_override', sa.String(length=100), nullable=True),
        sa.Column('priority_override', sa.Integer(), nullable=True),
        sa.Column('queue_override', sa.String(length=50), nullable=True),
        sa.Column('config_json', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('updated_by_user_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['platform_task_id'], ['platform_task_definitions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['updated_by_user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('ecosystem_id', 'platform_task_id', name='uq_ecosystem_task_config')
    )
    op.create_index('ix_ecosystem_task_config_ecosystem', 'ecosystem_task_configs', ['ecosystem_id'], unique=False)

    # ==========================================================================
    # 3. ECOSYSTEM TASK POLICIES - Ecosystem-wide task scheduling policies
    # ==========================================================================
    op.create_table('ecosystem_task_policies',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('max_concurrent_tasks', sa.Integer(), server_default='10', nullable=False),
        sa.Column('max_tasks_per_hour', sa.Integer(), server_default='100', nullable=False),
        sa.Column('agent_can_create_tasks', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('agent_max_tasks_per_day', sa.Integer(), server_default='50', nullable=False),
        sa.Column('agent_max_pending_tasks', sa.Integer(), server_default='20', nullable=False),
        sa.Column('require_approval_for_cross_agent', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('allowed_windows', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('blackout_windows', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('ecosystem_id', name='uq_ecosystem_task_policy')
    )
    op.create_index(op.f('ix_ecosystem_task_policies_ecosystem_id'), 'ecosystem_task_policies', ['ecosystem_id'], unique=True)

    # ==========================================================================
    # 4. AGENT SCHEDULED TASKS - Agent-created recurring tasks
    # ==========================================================================
    op.create_table('agent_scheduled_tasks',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('task_uuid', sa.String(length=36), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('created_by_agent_id', sa.Integer(), nullable=False),
        sa.Column('target_agent_id', sa.Integer(), nullable=True),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('instructions', sa.Text(), nullable=True),
        sa.Column('task_type', sa.String(length=50), server_default='reminder', nullable=False),
        sa.Column('priority', sa.String(length=20), server_default='normal', nullable=False),
        sa.Column('schedule', sa.String(length=100), nullable=False, comment='Cron expression'),
        sa.Column('timezone', sa.String(length=50), server_default='UTC', nullable=False),
        sa.Column('next_run', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('last_run', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('max_executions', sa.Integer(), nullable=True),
        sa.Column('execution_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('status', sa.String(length=20), server_default='active', nullable=False),
        sa.Column('requires_approval', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('approval_status', sa.String(length=20), nullable=True),
        sa.Column('approved_by_user_id', sa.Integer(), nullable=True),
        sa.Column('approved_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('input_data', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('tags', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('skill_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['approved_by_user_id'], ['users.id']),
        sa.ForeignKeyConstraint(['created_by_agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['skill_id'], ['skills.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['target_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_agent_scheduled_tasks_task_uuid'), 'agent_scheduled_tasks', ['task_uuid'], unique=True)
    op.create_index('ix_agent_scheduled_task_ecosystem', 'agent_scheduled_tasks', ['ecosystem_id'], unique=False)
    op.create_index('ix_agent_scheduled_task_creator', 'agent_scheduled_tasks', ['created_by_agent_id'], unique=False)
    op.create_index('ix_agent_scheduled_task_target', 'agent_scheduled_tasks', ['target_agent_id'], unique=False)
    op.create_index('ix_agent_scheduled_task_next_run', 'agent_scheduled_tasks', ['next_run'], unique=False)
    op.create_index('ix_agent_scheduled_task_status', 'agent_scheduled_tasks', ['status'], unique=False)

    # ==========================================================================
    # 5. TASK SCHEDULE AUDIT LOGS - Audit trail for configuration changes
    # ==========================================================================
    op.create_table('task_schedule_audit_logs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('entity_type', sa.String(length=50), nullable=False),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('action', sa.String(length=50), nullable=False),
        sa.Column('old_value', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('new_value', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('change_summary', sa.Text(), nullable=True),
        sa.Column('actor_type', sa.String(length=20), nullable=False),
        sa.Column('actor_user_id', sa.Integer(), nullable=True),
        sa.Column('actor_agent_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['actor_agent_id'], ['agents.id']),
        sa.ForeignKeyConstraint(['actor_user_id'], ['users.id']),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_task_audit_ecosystem', 'task_schedule_audit_logs', ['ecosystem_id'], unique=False)
    op.create_index('ix_task_audit_entity', 'task_schedule_audit_logs', ['entity_type', 'entity_id'], unique=False)
    op.create_index('ix_task_audit_created', 'task_schedule_audit_logs', ['created_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # Drop tables in reverse order
    op.drop_index('ix_task_audit_created', table_name='task_schedule_audit_logs')
    op.drop_index('ix_task_audit_entity', table_name='task_schedule_audit_logs')
    op.drop_index('ix_task_audit_ecosystem', table_name='task_schedule_audit_logs')
    op.drop_table('task_schedule_audit_logs')

    op.drop_index('ix_agent_scheduled_task_status', table_name='agent_scheduled_tasks')
    op.drop_index('ix_agent_scheduled_task_next_run', table_name='agent_scheduled_tasks')
    op.drop_index('ix_agent_scheduled_task_target', table_name='agent_scheduled_tasks')
    op.drop_index('ix_agent_scheduled_task_creator', table_name='agent_scheduled_tasks')
    op.drop_index('ix_agent_scheduled_task_ecosystem', table_name='agent_scheduled_tasks')
    op.drop_index(op.f('ix_agent_scheduled_tasks_task_uuid'), table_name='agent_scheduled_tasks')
    op.drop_table('agent_scheduled_tasks')

    op.drop_index(op.f('ix_ecosystem_task_policies_ecosystem_id'), table_name='ecosystem_task_policies')
    op.drop_table('ecosystem_task_policies')

    op.drop_index('ix_ecosystem_task_config_ecosystem', table_name='ecosystem_task_configs')
    op.drop_table('ecosystem_task_configs')

    op.drop_index('ix_platform_task_category', table_name='platform_task_definitions')
    op.drop_index(op.f('ix_platform_task_definitions_task_name'), table_name='platform_task_definitions')
    op.drop_table('platform_task_definitions')
