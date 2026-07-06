"""Add MCP sessions table for 2025-11-25 spec

Revision ID: c67e7ba19c83
Revises: a3424f586563
Create Date: 2026-02-08 01:16:10.836384

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c67e7ba19c83'
down_revision: Union[str, Sequence[str], None] = 'a3424f586563'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # MCP Sessions table for MCP 2025-11-25 Streamable HTTP transport
    op.create_table(
        'mcp_sessions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('session_id', sa.String(64), nullable=False),
        sa.Column('server_instance_id', sa.Integer(), nullable=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('protocol_version', sa.String(20), nullable=False, server_default='2025-11-25'),
        sa.Column('last_event_id', sa.String(64), nullable=True),
        sa.Column('state', postgresql.JSON(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('client_info', postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column('capabilities', postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['server_instance_id'], ['mcp_server_instances.id']),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id']),
        sa.UniqueConstraint('session_id')
    )
    op.create_index('ix_mcp_sessions_session_id', 'mcp_sessions', ['session_id'], unique=True)
    op.create_index('ix_mcp_sessions_expires_at', 'mcp_sessions', ['expires_at'], unique=False)

    # MCP Tasks table for MCP 2025-11-25 Tasks primitive
    op.create_table(
        'mcp_tasks',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('task_id', sa.String(64), nullable=False),
        sa.Column('session_id', sa.String(64), nullable=True),
        sa.Column('tool_name', sa.String(200), nullable=False),
        sa.Column('arguments', postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column('state', sa.String(32), nullable=False, server_default='working'),
        sa.Column('progress', sa.Float(), nullable=True),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('result', postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column('error', postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column('structured_content', postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column('celery_task_id', sa.String(64), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column('completed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['session_id'], ['mcp_sessions.session_id']),
        sa.UniqueConstraint('task_id')
    )
    op.create_index('ix_mcp_tasks_task_id', 'mcp_tasks', ['task_id'], unique=True)
    op.create_index('ix_mcp_tasks_state', 'mcp_tasks', ['state'], unique=False)
    op.create_index('ix_mcp_tasks_celery_task_id', 'mcp_tasks', ['celery_task_id'], unique=False)
    op.create_index('ix_mcp_tasks_expires_at', 'mcp_tasks', ['expires_at'], unique=False)

    # Index additions from previous autogeneration (platform_integrity_reports)
    op.create_index(op.f('ix_platform_integrity_reports_ecosystem_id'), 'platform_integrity_reports', ['ecosystem_id'], unique=False)
    op.create_index(op.f('ix_platform_integrity_reports_scope'), 'platform_integrity_reports', ['scope'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # Drop MCP Tasks table
    op.drop_index('ix_mcp_tasks_expires_at', table_name='mcp_tasks')
    op.drop_index('ix_mcp_tasks_celery_task_id', table_name='mcp_tasks')
    op.drop_index('ix_mcp_tasks_state', table_name='mcp_tasks')
    op.drop_index('ix_mcp_tasks_task_id', table_name='mcp_tasks')
    op.drop_table('mcp_tasks')

    # Drop MCP Sessions table
    op.drop_index('ix_mcp_sessions_expires_at', table_name='mcp_sessions')
    op.drop_index('ix_mcp_sessions_session_id', table_name='mcp_sessions')
    op.drop_table('mcp_sessions')

    # Drop platform_integrity_reports indexes
    op.drop_index(op.f('ix_platform_integrity_reports_scope'), table_name='platform_integrity_reports')
    op.drop_index(op.f('ix_platform_integrity_reports_ecosystem_id'), table_name='platform_integrity_reports')
