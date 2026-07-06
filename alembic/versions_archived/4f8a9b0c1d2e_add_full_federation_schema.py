"""Add full federation schema - columns and tables

Revision ID: 4f8a9b0c1d2e
Revises: 3e7cd5998930
Create Date: 2026-01-16 11:30:00.000000

This migration adds all federation-related columns and tables that were
missing from the initial federation migration:
- Additional columns on federated_peers (reputation, stats, permissions)
- Federation columns on conversations, content, messages
- New tables: federation_config, federation_abuse_reports, peer_agent_cache,
  federated_content_access, federated_invocation_traces, a2a_tasks
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '4f8a9b0c1d2e'
down_revision: Union[str, Sequence[str], None] = '3e7cd5998930'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    # =====================================================================
    # 1. Add missing columns to federated_peers
    # =====================================================================

    # Protocol versioning
    op.add_column('federated_peers', sa.Column('protocol_version', sa.String(length=20), server_default='1.0', nullable=True))

    # Trust audit trail
    op.add_column('federated_peers', sa.Column('trust_notes', sa.Text(), nullable=True))
    op.add_column('federated_peers', sa.Column('trust_changed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('federated_peers', sa.Column('trust_changed_by_id', sa.Integer(), nullable=True))

    # Reputation
    op.add_column('federated_peers', sa.Column('reputation_score', sa.Float(), server_default='0.5', nullable=True))
    op.add_column('federated_peers', sa.Column('reputation_updated_at', sa.DateTime(timezone=True), nullable=True))

    # Request tracking
    op.add_column('federated_peers', sa.Column('requests_sent_total', sa.BigInteger(), server_default='0', nullable=True))
    op.add_column('federated_peers', sa.Column('requests_received_total', sa.BigInteger(), server_default='0', nullable=True))
    op.add_column('federated_peers', sa.Column('requests_sent_today', sa.Integer(), server_default='0', nullable=True))
    op.add_column('federated_peers', sa.Column('requests_received_today', sa.Integer(), server_default='0', nullable=True))
    op.add_column('federated_peers', sa.Column('request_counter_reset_at', sa.DateTime(timezone=True), nullable=True))

    # Invocation tracking
    op.add_column('federated_peers', sa.Column('invocations_sent', sa.Integer(), server_default='0', nullable=True))
    op.add_column('federated_peers', sa.Column('invocations_received', sa.Integer(), server_default='0', nullable=True))
    op.add_column('federated_peers', sa.Column('invocations_failed', sa.Integer(), server_default='0', nullable=True))
    op.add_column('federated_peers', sa.Column('last_invocation_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('federated_peers', sa.Column('avg_response_time_ms', sa.Integer(), nullable=True))

    # Seed server role
    op.add_column('federated_peers', sa.Column('is_seed_server', sa.Boolean(), server_default='false', nullable=True))
    op.add_column('federated_peers', sa.Column('seed_server_priority', sa.Integer(), server_default='0', nullable=True))
    op.add_column('federated_peers', sa.Column('last_directory_sync_at', sa.DateTime(timezone=True), nullable=True))

    # Directional permissions
    op.add_column('federated_peers', sa.Column('allow_inbound_invocations', sa.Boolean(), server_default='true', nullable=True))
    op.add_column('federated_peers', sa.Column('allow_outbound_invocations', sa.Boolean(), server_default='true', nullable=True))
    op.add_column('federated_peers', sa.Column('allow_inbound_search', sa.Boolean(), server_default='true', nullable=True))
    op.add_column('federated_peers', sa.Column('allow_outbound_search', sa.Boolean(), server_default='true', nullable=True))
    op.add_column('federated_peers', sa.Column('share_in_directory', sa.Boolean(), server_default='true', nullable=True))

    # Add FK constraint and indexes
    op.create_foreign_key('fk_federated_peers_trust_changed_by', 'federated_peers', 'users', ['trust_changed_by_id'], ['id'], ondelete='SET NULL')
    op.create_index('ix_federated_peers_is_seed_server', 'federated_peers', ['is_seed_server'], unique=False)
    op.create_index('ix_federated_peers_reputation', 'federated_peers', ['reputation_score'], unique=False)

    # =====================================================================
    # 2. Add federation columns to conversations
    # =====================================================================

    op.add_column('conversations', sa.Column('federated_access', sa.String(length=20), server_default='none', nullable=False))
    op.add_column('conversations', sa.Column('remote_participants', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=True))
    op.add_column('conversations', sa.Column('federated_message_count', sa.Integer(), server_default='0', nullable=False))
    op.add_column('conversations', sa.Column('allow_remote_invocation', sa.Boolean(), server_default='false', nullable=False))

    # =====================================================================
    # 3. Add federation columns to content
    # =====================================================================

    op.add_column('content', sa.Column('federated_access', sa.String(length=20), server_default='none', nullable=False))
    op.add_column('content', sa.Column('federated_access_policy', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=True))
    op.add_column('content', sa.Column('federated_access_log_count', sa.Integer(), server_default='0', nullable=False))

    # =====================================================================
    # 4. Add federation columns to messages
    # =====================================================================

    op.add_column('messages', sa.Column('remote_instance_id', sa.String(length=64), nullable=True))
    op.add_column('messages', sa.Column('remote_agent_id', sa.String(length=255), nullable=True))
    op.add_column('messages', sa.Column('federation_trace_id', sa.String(length=64), nullable=True))
    op.create_index('ix_messages_remote_instance', 'messages', ['remote_instance_id'], unique=False)
    op.create_index('ix_messages_federation_trace', 'messages', ['federation_trace_id'], unique=False)

    # =====================================================================
    # 5. Create federation_config table
    # =====================================================================

    op.create_table('federation_config',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=True),
        sa.Column('federation_enabled', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('kill_switch_reason', sa.Text(), nullable=True),
        sa.Column('kill_switch_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('kill_switch_by_id', sa.Integer(), nullable=True),
        sa.Column('maintenance_mode', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('maintenance_message', sa.Text(), nullable=True),
        sa.Column('maintenance_end_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('inbound_settings', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('outbound_settings', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('trust_settings', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('abuse_settings', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('circuit_breaker_settings', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('monitoring_settings', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('seed_server_settings', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['kill_switch_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('is_active')
    )
    op.create_index('ix_federation_config_active', 'federation_config', ['is_active'], unique=False)

    # =====================================================================
    # 6. Create federation_abuse_reports table
    # =====================================================================

    op.create_table('federation_abuse_reports',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('peer_id', sa.Integer(), nullable=True),
        sa.Column('instance_id', sa.String(length=64), nullable=False),
        sa.Column('category', sa.String(length=50), nullable=False),
        sa.Column('severity', sa.String(length=20), server_default='medium', nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('evidence', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=True),
        sa.Column('trace_id', sa.String(length=64), nullable=True),
        sa.Column('content_access_id', sa.Integer(), nullable=True),
        sa.Column('reported_by_user_id', sa.Integer(), nullable=True),
        sa.Column('reported_by_agent_id', sa.Integer(), nullable=True),
        sa.Column('reported_by_system', sa.Boolean(), server_default='false', nullable=True),
        sa.Column('status', sa.String(length=20), server_default='open', nullable=True),
        sa.Column('resolution', sa.String(length=50), nullable=True),
        sa.Column('resolution_notes', sa.Text(), nullable=True),
        sa.Column('resolved_by_id', sa.Integer(), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('action_taken', sa.String(length=50), nullable=True),
        sa.Column('action_details', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['peer_id'], ['federated_peers.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['reported_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['reported_by_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['resolved_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_fed_abuse_peer', 'federation_abuse_reports', ['peer_id'], unique=False)
    op.create_index('ix_fed_abuse_instance', 'federation_abuse_reports', ['instance_id'], unique=False)
    op.create_index('ix_fed_abuse_status', 'federation_abuse_reports', ['status'], unique=False)
    op.create_index('ix_fed_abuse_created', 'federation_abuse_reports', ['created_at'], unique=False)

    # =====================================================================
    # 7. Create peer_agent_cache table
    # =====================================================================

    op.create_table('peer_agent_cache',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('peer_id', sa.Integer(), nullable=False),
        sa.Column('agent_slug', sa.String(length=255), nullable=False),
        sa.Column('agent_name', sa.String(length=255), nullable=False),
        sa.Column('ecosystem_slug', sa.String(length=255), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('tagline', sa.String(length=500), nullable=True),
        sa.Column('provider', sa.String(length=100), nullable=True),
        sa.Column('model', sa.String(length=100), nullable=True),
        sa.Column('capabilities', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('tags', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('invoke_url', sa.String(length=2048), nullable=True),
        sa.Column('info_url', sa.String(length=2048), nullable=True),
        sa.Column('is_public', sa.Boolean(), server_default='true', nullable=True),
        sa.Column('visibility', sa.String(length=50), server_default='public', nullable=True),
        sa.Column('cached_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('raw_adp_data', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(['peer_id'], ['federated_peers.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_peer_agent_cache_peer', 'peer_agent_cache', ['peer_id'], unique=False)
    op.create_index('ix_peer_agent_cache_slug', 'peer_agent_cache', ['agent_slug'], unique=False)
    op.create_index('ix_peer_agent_cache_search', 'peer_agent_cache', ['agent_name', 'agent_slug', 'ecosystem_slug'], unique=False)
    op.create_index('ix_peer_agent_cache_updated', 'peer_agent_cache', ['updated_at'], unique=False)

    # =====================================================================
    # 8. Create federated_content_access table
    # =====================================================================

    op.create_table('federated_content_access',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('content_id', sa.Integer(), nullable=False),
        sa.Column('conversation_id', sa.Integer(), nullable=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('instance_id', sa.String(length=64), nullable=False),
        sa.Column('instance_name', sa.String(length=255), nullable=True),
        sa.Column('peer_id', sa.Integer(), nullable=True),
        sa.Column('agent_id', sa.String(length=255), nullable=True),
        sa.Column('agent_name', sa.String(length=255), nullable=True),
        sa.Column('trust_level', sa.String(length=50), nullable=True),
        sa.Column('operation', sa.String(length=50), nullable=False),
        sa.Column('request_path', sa.String(length=512), nullable=True),
        sa.Column('query_text', sa.Text(), nullable=True),
        sa.Column('trace_id', sa.String(length=64), nullable=True),
        sa.Column('success', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('error_code', sa.String(length=50), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('response_bytes', sa.Integer(), nullable=True),
        sa.Column('response_time_ms', sa.Integer(), nullable=True),
        sa.Column('access_date', sa.Date(), nullable=False),
        sa.Column('daily_access_count', sa.Integer(), server_default='1', nullable=False),
        sa.Column('accessed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('request_ip', sa.String(length=45), nullable=True),
        sa.Column('request_metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(['content_id'], ['content.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['peer_id'], ['federated_peers.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_fed_content_access_content', 'federated_content_access', ['content_id'], unique=False)
    op.create_index('ix_fed_content_access_instance', 'federated_content_access', ['instance_id'], unique=False)
    op.create_index('ix_fed_content_access_time', 'federated_content_access', ['accessed_at'], unique=False)
    op.create_index('ix_fed_content_access_content_instance_date', 'federated_content_access', ['content_id', 'instance_id', 'access_date'], unique=False)

    # Now add the FK from abuse reports to content_access (deferred because content_access didn't exist)
    op.create_foreign_key('fk_abuse_content_access', 'federation_abuse_reports', 'federated_content_access', ['content_access_id'], ['id'], ondelete='SET NULL')

    # =====================================================================
    # 9. Create federated_invocation_traces table
    # =====================================================================

    op.create_table('federated_invocation_traces',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('trace_id', sa.String(length=64), nullable=False),
        sa.Column('origin_instance_id', sa.String(length=64), nullable=False),
        sa.Column('origin_ecosystem_slug', sa.String(length=255), nullable=True),
        sa.Column('origin_agent_slug', sa.String(length=255), nullable=True),
        sa.Column('origin_user_id', sa.Integer(), nullable=True),
        sa.Column('from_instance_id', sa.String(length=64), nullable=True),
        sa.Column('from_agent_slug', sa.String(length=255), nullable=True),
        sa.Column('hop_number', sa.Integer(), server_default='0', nullable=True),
        sa.Column('local_ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('local_agent_id', sa.Integer(), nullable=True),
        sa.Column('local_conversation_id', sa.Integer(), nullable=True),
        sa.Column('to_instance_id', sa.String(length=64), nullable=True),
        sa.Column('to_ecosystem_slug', sa.String(length=255), nullable=True),
        sa.Column('to_agent_slug', sa.String(length=255), nullable=True),
        sa.Column('request_signature', sa.Text(), nullable=True),
        sa.Column('request_message_preview', sa.String(length=500), nullable=True),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('response_time_ms', sa.Integer(), nullable=True),
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('trace_metadata', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=True),
        sa.ForeignKeyConstraint(['local_ecosystem_id'], ['ecosystems.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['local_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['local_conversation_id'], ['conversations.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_federated_invocation_trace_id', 'federated_invocation_traces', ['trace_id'], unique=False)
    op.create_index('ix_federated_invocation_origin', 'federated_invocation_traces', ['origin_instance_id'], unique=False)
    op.create_index('ix_federated_invocation_status', 'federated_invocation_traces', ['status'], unique=False)
    op.create_index('ix_federated_invocation_received', 'federated_invocation_traces', ['received_at'], unique=False)

    # =====================================================================
    # 10. Create a2a_tasks table
    # =====================================================================

    op.create_table('a2a_tasks',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('task_id', sa.String(length=64), nullable=False),
        sa.Column('context_id', sa.String(length=64), nullable=True),
        sa.Column('conversation_id', sa.Integer(), nullable=True),
        sa.Column('agent_id', sa.Integer(), nullable=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('caller_instance_id', sa.String(length=64), nullable=True),
        sa.Column('caller_agent_id', sa.String(length=255), nullable=True),
        sa.Column('caller_ip', sa.String(length=45), nullable=True),
        sa.Column('status', sa.String(length=20), server_default='submitted', nullable=False),
        sa.Column('status_message', sa.Text(), nullable=True),
        sa.Column('skill_id', sa.String(length=255), nullable=True),
        sa.Column('input_modes', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('output_modes', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('message_count', sa.Integer(), server_default='0', nullable=True),
        sa.Column('last_message_id', sa.String(length=64), nullable=True),
        sa.Column('artifacts', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('task_metadata', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=True),
        sa.Column('push_notification_url', sa.String(length=2048), nullable=True),
        sa.Column('push_notification_token', sa.String(length=512), nullable=True),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('task_id')
    )
    op.create_index('ix_a2a_task_id', 'a2a_tasks', ['task_id'], unique=True)
    op.create_index('ix_a2a_task_context', 'a2a_tasks', ['context_id'], unique=False)
    op.create_index('ix_a2a_task_status', 'a2a_tasks', ['status'], unique=False)
    op.create_index('ix_a2a_task_caller', 'a2a_tasks', ['caller_instance_id'], unique=False)
    op.create_index('ix_a2a_task_created', 'a2a_tasks', ['created_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""

    # Drop tables in reverse order (respecting FK dependencies)
    op.drop_index('ix_a2a_task_created', table_name='a2a_tasks')
    op.drop_index('ix_a2a_task_caller', table_name='a2a_tasks')
    op.drop_index('ix_a2a_task_status', table_name='a2a_tasks')
    op.drop_index('ix_a2a_task_context', table_name='a2a_tasks')
    op.drop_index('ix_a2a_task_id', table_name='a2a_tasks')
    op.drop_table('a2a_tasks')

    op.drop_index('ix_federated_invocation_received', table_name='federated_invocation_traces')
    op.drop_index('ix_federated_invocation_status', table_name='federated_invocation_traces')
    op.drop_index('ix_federated_invocation_origin', table_name='federated_invocation_traces')
    op.drop_index('ix_federated_invocation_trace_id', table_name='federated_invocation_traces')
    op.drop_table('federated_invocation_traces')

    op.drop_constraint('fk_abuse_content_access', 'federation_abuse_reports', type_='foreignkey')

    op.drop_index('ix_fed_content_access_content_instance_date', table_name='federated_content_access')
    op.drop_index('ix_fed_content_access_time', table_name='federated_content_access')
    op.drop_index('ix_fed_content_access_instance', table_name='federated_content_access')
    op.drop_index('ix_fed_content_access_content', table_name='federated_content_access')
    op.drop_table('federated_content_access')

    op.drop_index('ix_peer_agent_cache_updated', table_name='peer_agent_cache')
    op.drop_index('ix_peer_agent_cache_search', table_name='peer_agent_cache')
    op.drop_index('ix_peer_agent_cache_slug', table_name='peer_agent_cache')
    op.drop_index('ix_peer_agent_cache_peer', table_name='peer_agent_cache')
    op.drop_table('peer_agent_cache')

    op.drop_index('ix_fed_abuse_created', table_name='federation_abuse_reports')
    op.drop_index('ix_fed_abuse_status', table_name='federation_abuse_reports')
    op.drop_index('ix_fed_abuse_instance', table_name='federation_abuse_reports')
    op.drop_index('ix_fed_abuse_peer', table_name='federation_abuse_reports')
    op.drop_table('federation_abuse_reports')

    op.drop_index('ix_federation_config_active', table_name='federation_config')
    op.drop_table('federation_config')

    # Drop message columns
    op.drop_index('ix_messages_federation_trace', table_name='messages')
    op.drop_index('ix_messages_remote_instance', table_name='messages')
    op.drop_column('messages', 'federation_trace_id')
    op.drop_column('messages', 'remote_agent_id')
    op.drop_column('messages', 'remote_instance_id')

    # Drop content columns
    op.drop_column('content', 'federated_access_log_count')
    op.drop_column('content', 'federated_access_policy')
    op.drop_column('content', 'federated_access')

    # Drop conversation columns
    op.drop_column('conversations', 'allow_remote_invocation')
    op.drop_column('conversations', 'federated_message_count')
    op.drop_column('conversations', 'remote_participants')
    op.drop_column('conversations', 'federated_access')

    # Drop federated_peers columns
    op.drop_index('ix_federated_peers_reputation', table_name='federated_peers')
    op.drop_index('ix_federated_peers_is_seed_server', table_name='federated_peers')
    op.drop_constraint('fk_federated_peers_trust_changed_by', 'federated_peers', type_='foreignkey')
    op.drop_column('federated_peers', 'share_in_directory')
    op.drop_column('federated_peers', 'allow_outbound_search')
    op.drop_column('federated_peers', 'allow_inbound_search')
    op.drop_column('federated_peers', 'allow_outbound_invocations')
    op.drop_column('federated_peers', 'allow_inbound_invocations')
    op.drop_column('federated_peers', 'last_directory_sync_at')
    op.drop_column('federated_peers', 'seed_server_priority')
    op.drop_column('federated_peers', 'is_seed_server')
    op.drop_column('federated_peers', 'avg_response_time_ms')
    op.drop_column('federated_peers', 'last_invocation_at')
    op.drop_column('federated_peers', 'invocations_failed')
    op.drop_column('federated_peers', 'invocations_received')
    op.drop_column('federated_peers', 'invocations_sent')
    op.drop_column('federated_peers', 'request_counter_reset_at')
    op.drop_column('federated_peers', 'requests_received_today')
    op.drop_column('federated_peers', 'requests_sent_today')
    op.drop_column('federated_peers', 'requests_received_total')
    op.drop_column('federated_peers', 'requests_sent_total')
    op.drop_column('federated_peers', 'reputation_updated_at')
    op.drop_column('federated_peers', 'reputation_score')
    op.drop_column('federated_peers', 'trust_changed_by_id')
    op.drop_column('federated_peers', 'trust_changed_at')
    op.drop_column('federated_peers', 'trust_notes')
    op.drop_column('federated_peers', 'protocol_version')
