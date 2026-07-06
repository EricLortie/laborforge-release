"""Add communication providers and agent bindings

Creates the communication_providers and agent_communication_bindings tables
for agent-to-communication-channel integration (Slack, Discord, Teams, etc.).

Revision ID: g1h2i3j4k5l6
Revises: f7a8b9c0d1e2
Create Date: 2026-01-21 02:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'g1h2i3j4k5l6'
down_revision: Union[str, Sequence[str], None] = 'f7a8b9c0d1e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def table_exists(table_name: str) -> bool:
    """Check if a table exists."""
    conn = op.get_bind()
    result = conn.execute(sa.text("""
        SELECT EXISTS (
            SELECT FROM information_schema.tables
            WHERE table_name = :table_name
        )
    """), {"table_name": table_name})
    return result.scalar()


def upgrade() -> None:
    # Create communication_providers table
    if not table_exists('communication_providers'):
        op.create_table(
            'communication_providers',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('ecosystem_id', sa.Integer(), nullable=False),
            sa.Column('agent_id', sa.Integer(), nullable=True),
            sa.Column('provider_name', sa.String(), nullable=False),
            sa.Column('provider_config', sa.JSON(), nullable=False, server_default='{}'),
            sa.Column('is_default', sa.Boolean(), nullable=False, server_default='false'),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('oauth_status', sa.String(30), nullable=False, server_default='needs_auth'),
            sa.Column('oauth_user_id', sa.Integer(), nullable=True),
            sa.Column('oauth_connected_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('oauth_expires_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('oauth_scopes', postgresql.JSONB(), nullable=True),
            sa.Column('webhook_url', sa.String(), nullable=True),
            sa.Column('webhook_secret', sa.String(), nullable=True),
            sa.Column('event_subscriptions', postgresql.JSONB(), nullable=True),
            sa.Column('rate_limit_config', postgresql.JSONB(), nullable=True),
            sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=True),
            sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['oauth_user_id'], ['users.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id')
        )
        op.create_index('ix_communication_providers_ecosystem_id', 'communication_providers', ['ecosystem_id'])
        op.create_index('ix_communication_providers_agent_id', 'communication_providers', ['agent_id'])

    # Create agent_communication_bindings table
    if not table_exists('agent_communication_bindings'):
        op.create_table(
            'agent_communication_bindings',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('agent_id', sa.Integer(), nullable=False),
            sa.Column('communication_provider_id', sa.Integer(), nullable=False),
            sa.Column('provider_override_id', sa.Integer(), nullable=True),
            sa.Column('channel_id', sa.String(200), nullable=True),
            sa.Column('channel_name', sa.String(200), nullable=True),
            sa.Column('channel_type', sa.String(50), nullable=True),
            sa.Column('workspace_id', sa.String(200), nullable=True),
            # Permissions
            sa.Column('can_post', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('can_reply', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('can_react', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('can_mention', sa.Boolean(), nullable=False, server_default='false'),
            sa.Column('can_upload', sa.Boolean(), nullable=False, server_default='false'),
            sa.Column('can_manage_threads', sa.Boolean(), nullable=False, server_default='false'),
            sa.Column('can_read', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('can_delete', sa.Boolean(), nullable=False, server_default='false'),
            sa.Column('is_primary', sa.Boolean(), nullable=False, server_default='false'),
            sa.Column('binding_config', postgresql.JSONB(), nullable=True),
            sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=True),
            sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['communication_provider_id'], ['communication_providers.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['provider_override_id'], ['communication_providers.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('agent_id', 'communication_provider_id', 'channel_id', name='uq_agent_communication_binding')
        )
        op.create_index('ix_agent_communication_bindings_agent_id', 'agent_communication_bindings', ['agent_id'])
        op.create_index('ix_agent_communication_bindings_communication_provider_id', 'agent_communication_bindings', ['communication_provider_id'])


def downgrade() -> None:
    op.drop_table('agent_communication_bindings')
    op.drop_table('communication_providers')
