"""Add external_agent_audit_log table

Revision ID: c1d2e3f4g5h6
Revises: e8021eeee57d
Create Date: 2026-02-03

This migration adds the external_agent_audit_log table for tracking
all A2A protocol interactions with external agent providers.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'c1d2e3f4g5h6'
down_revision = 'e8021eeee57d'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'external_agent_audit_log',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('timestamp', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('provider_type', sa.String(length=50), nullable=False),
        sa.Column('provider_name', sa.String(length=100), nullable=False),
        sa.Column('agent_id', sa.String(length=255), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('action', sa.String(length=50), nullable=False),
        sa.Column('a2a_task_id', sa.String(length=64), nullable=True),
        sa.Column('context_id', sa.String(length=64), nullable=True),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('conversation_id', sa.Integer(), nullable=True),
        sa.Column('source_instance_id', sa.String(length=64), nullable=True),
        sa.Column('target_instance_id', sa.String(length=64), nullable=True),
        sa.Column('request_size_bytes', sa.Integer(), nullable=True),
        sa.Column('response_size_bytes', sa.Integer(), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('success', sa.Boolean(), nullable=True),
        sa.Column('error_code', sa.String(length=50), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_external_agent_audit_action', 'external_agent_audit_log', ['action'], unique=False)
    op.create_index('ix_external_agent_audit_ecosystem', 'external_agent_audit_log', ['ecosystem_id'], unique=False)
    op.create_index('ix_external_agent_audit_provider', 'external_agent_audit_log', ['provider_name'], unique=False)
    op.create_index('ix_external_agent_audit_source_instance', 'external_agent_audit_log', ['source_instance_id'], unique=False)
    op.create_index('ix_external_agent_audit_task', 'external_agent_audit_log', ['a2a_task_id'], unique=False)
    op.create_index('ix_external_agent_audit_timestamp', 'external_agent_audit_log', ['timestamp'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_external_agent_audit_timestamp', table_name='external_agent_audit_log')
    op.drop_index('ix_external_agent_audit_task', table_name='external_agent_audit_log')
    op.drop_index('ix_external_agent_audit_source_instance', table_name='external_agent_audit_log')
    op.drop_index('ix_external_agent_audit_provider', table_name='external_agent_audit_log')
    op.drop_index('ix_external_agent_audit_ecosystem', table_name='external_agent_audit_log')
    op.drop_index('ix_external_agent_audit_action', table_name='external_agent_audit_log')
    op.drop_table('external_agent_audit_log')
