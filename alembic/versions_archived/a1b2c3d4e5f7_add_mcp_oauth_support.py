"""add_mcp_oauth_support

Revision ID: a1b2c3d4e5f7
Revises: 9e3bf66fb505
Create Date: 2026-01-10 15:30:00.000000

This migration adds OAuth support for MCP servers, enabling them to authenticate
with external services like GitHub, Google, Slack, etc.

New tables:
- mcp_oauth_providers: OAuth provider configurations (authorization URLs, scopes, etc.)
- mcp_oauth_states: Temporary state for OAuth authorization flow

Modified tables:
- mcp_server_definitions: Added auth_type, oauth_provider_id, oauth_scopes
- mcp_server_instances: Added oauth_status, oauth_user_id, oauth_connected_at,
                        last_token_refresh, oauth_error
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f7'
down_revision: Union[str, Sequence[str], None] = '9e3bf66fb505'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    # Create mcp_oauth_providers table
    if 'mcp_oauth_providers' not in tables:
        op.create_table('mcp_oauth_providers',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('name', sa.String(length=50), nullable=False),
            sa.Column('display_name', sa.String(length=100), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('icon_url', sa.String(length=500), nullable=True),
            sa.Column('authorization_url', sa.String(length=500), nullable=False),
            sa.Column('token_url', sa.String(length=500), nullable=False),
            sa.Column('revoke_url', sa.String(length=500), nullable=True),
            sa.Column('userinfo_url', sa.String(length=500), nullable=True),
            sa.Column('default_scopes', sa.JSON(), nullable=True),
            sa.Column('extra_auth_params', sa.JSON(), nullable=True),
            sa.Column('supports_pkce', sa.Boolean(), server_default=sa.text('true'), nullable=False),
            sa.Column('supports_refresh', sa.Boolean(), server_default=sa.text('true'), nullable=False),
            sa.Column('token_endpoint_auth_method', sa.String(length=50), server_default='client_secret_post', nullable=False),
            sa.Column('client_id_secret_key', sa.String(length=200), nullable=False),
            sa.Column('client_secret_secret_key', sa.String(length=200), nullable=False),
            sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
            sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_mcp_oauth_providers_name'), 'mcp_oauth_providers', ['name'], unique=True)
        tables.add('mcp_oauth_providers')

    # Create mcp_oauth_states table for OAuth flow state management
    if 'mcp_oauth_states' not in tables:
        op.create_table('mcp_oauth_states',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('state', sa.String(length=64), nullable=False),
            sa.Column('provider_id', sa.Integer(), nullable=False),
            sa.Column('ecosystem_id', sa.Integer(), nullable=False),
            sa.Column('user_id', sa.Integer(), nullable=False),
            sa.Column('mcp_instance_id', sa.Integer(), nullable=True),
            sa.Column('redirect_uri', sa.String(length=500), nullable=False),
            sa.Column('scopes', sa.JSON(), nullable=True),
            sa.Column('code_verifier', sa.String(length=128), nullable=True),
            sa.Column('final_redirect', sa.String(length=500), nullable=True),
            sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['mcp_instance_id'], ['mcp_server_instances.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['provider_id'], ['mcp_oauth_providers.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_mcp_oauth_states_state'), 'mcp_oauth_states', ['state'], unique=True)
        op.create_index(op.f('ix_mcp_oauth_states_expires_at'), 'mcp_oauth_states', ['expires_at'], unique=False)
        tables.add('mcp_oauth_states')

    # Add OAuth columns to mcp_server_definitions
    if 'mcp_server_definitions' in tables:
        definition_cols = {c['name'] for c in inspector.get_columns('mcp_server_definitions')}

        if 'auth_type' not in definition_cols:
            op.add_column('mcp_server_definitions',
                sa.Column('auth_type', sa.String(length=20), server_default='none', nullable=False)
            )

        if 'oauth_provider_id' not in definition_cols:
            op.add_column('mcp_server_definitions',
                sa.Column('oauth_provider_id', sa.Integer(), nullable=True)
            )
            op.create_foreign_key(
                'fk_mcp_server_definitions_oauth_provider',
                'mcp_server_definitions', 'mcp_oauth_providers',
                ['oauth_provider_id'], ['id'],
                ondelete='SET NULL'
            )

        if 'oauth_scopes' not in definition_cols:
            op.add_column('mcp_server_definitions',
                sa.Column('oauth_scopes', sa.JSON(), nullable=True)
            )

    # Add OAuth columns to mcp_server_instances
    if 'mcp_server_instances' in tables:
        instance_cols = {c['name'] for c in inspector.get_columns('mcp_server_instances')}

        if 'oauth_status' not in instance_cols:
            op.add_column('mcp_server_instances',
                sa.Column('oauth_status', sa.String(length=20), server_default='not_required', nullable=False)
            )

        if 'oauth_user_id' not in instance_cols:
            op.add_column('mcp_server_instances',
                sa.Column('oauth_user_id', sa.Integer(), nullable=True)
            )
            op.create_foreign_key(
                'fk_mcp_server_instances_oauth_user',
                'mcp_server_instances', 'users',
                ['oauth_user_id'], ['id'],
                ondelete='SET NULL'
            )

        if 'oauth_connected_at' not in instance_cols:
            op.add_column('mcp_server_instances',
                sa.Column('oauth_connected_at', sa.TIMESTAMP(timezone=True), nullable=True)
            )

        if 'last_token_refresh' not in instance_cols:
            op.add_column('mcp_server_instances',
                sa.Column('last_token_refresh', sa.TIMESTAMP(timezone=True), nullable=True)
            )

        if 'oauth_error' not in instance_cols:
            op.add_column('mcp_server_instances',
                sa.Column('oauth_error', sa.Text(), nullable=True)
            )

        # Create index on oauth_status for efficient querying
        existing_indexes = {ix.get('name') for ix in inspector.get_indexes('mcp_server_instances')}
        if 'ix_mcp_server_instances_oauth_status' not in existing_indexes:
            op.create_index(
                'ix_mcp_server_instances_oauth_status',
                'mcp_server_instances', ['oauth_status'],
                unique=False
            )


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    # Remove OAuth columns from mcp_server_instances
    if 'mcp_server_instances' in tables:
        existing_indexes = {ix.get('name') for ix in inspector.get_indexes('mcp_server_instances')}
        if 'ix_mcp_server_instances_oauth_status' in existing_indexes:
            op.drop_index('ix_mcp_server_instances_oauth_status', table_name='mcp_server_instances')

        instance_cols = {c['name'] for c in inspector.get_columns('mcp_server_instances')}
        if 'oauth_error' in instance_cols:
            op.drop_column('mcp_server_instances', 'oauth_error')
        if 'last_token_refresh' in instance_cols:
            op.drop_column('mcp_server_instances', 'last_token_refresh')
        if 'oauth_connected_at' in instance_cols:
            op.drop_column('mcp_server_instances', 'oauth_connected_at')
        if 'oauth_user_id' in instance_cols:
            op.drop_constraint('fk_mcp_server_instances_oauth_user', 'mcp_server_instances', type_='foreignkey')
            op.drop_column('mcp_server_instances', 'oauth_user_id')
        if 'oauth_status' in instance_cols:
            op.drop_column('mcp_server_instances', 'oauth_status')

    # Remove OAuth columns from mcp_server_definitions
    if 'mcp_server_definitions' in tables:
        definition_cols = {c['name'] for c in inspector.get_columns('mcp_server_definitions')}
        if 'oauth_scopes' in definition_cols:
            op.drop_column('mcp_server_definitions', 'oauth_scopes')
        if 'oauth_provider_id' in definition_cols:
            op.drop_constraint('fk_mcp_server_definitions_oauth_provider', 'mcp_server_definitions', type_='foreignkey')
            op.drop_column('mcp_server_definitions', 'oauth_provider_id')
        if 'auth_type' in definition_cols:
            op.drop_column('mcp_server_definitions', 'auth_type')

    # Drop mcp_oauth_states table
    if 'mcp_oauth_states' in tables:
        op.drop_index(op.f('ix_mcp_oauth_states_expires_at'), table_name='mcp_oauth_states')
        op.drop_index(op.f('ix_mcp_oauth_states_state'), table_name='mcp_oauth_states')
        op.drop_table('mcp_oauth_states')

    # Drop mcp_oauth_providers table
    if 'mcp_oauth_providers' in tables:
        op.drop_index(op.f('ix_mcp_oauth_providers_name'), table_name='mcp_oauth_providers')
        op.drop_table('mcp_oauth_providers')
