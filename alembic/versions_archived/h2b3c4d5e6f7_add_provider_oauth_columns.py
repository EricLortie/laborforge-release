"""Add OAuth columns to calendar_providers and create project_providers table

Revision ID: h2b3c4d5e6f7
Revises: 8a9b0c1d2e3f
Create Date: 2026-01-18

This migration:
1. Adds OAuth status tracking columns to calendar_providers
2. Creates the project_providers table with full OAuth support

These columns enable per-ecosystem and per-agent OAuth connections
for calendar and project management integrations.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'h2b3c4d5e6f7'
down_revision: Union[str, Sequence[str], None] = '8a9b0c1d2e3f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    # Add OAuth columns to calendar_providers if table exists
    if 'calendar_providers' in tables:
        existing_columns = {col['name'] for col in inspector.get_columns('calendar_providers')}

        if 'oauth_status' not in existing_columns:
            op.add_column('calendar_providers',
                sa.Column('oauth_status', sa.String(30), server_default='needs_auth', nullable=False))

        if 'oauth_user_id' not in existing_columns:
            op.add_column('calendar_providers',
                sa.Column('oauth_user_id', sa.Integer(), nullable=True))
            # Add foreign key if users table exists
            if 'users' in tables:
                op.create_foreign_key(
                    'fk_calendar_providers_oauth_user_id',
                    'calendar_providers', 'users',
                    ['oauth_user_id'], ['id'],
                    ondelete='SET NULL'
                )

        if 'oauth_connected_at' not in existing_columns:
            op.add_column('calendar_providers',
                sa.Column('oauth_connected_at', sa.TIMESTAMP(timezone=True), nullable=True))

        if 'oauth_expires_at' not in existing_columns:
            op.add_column('calendar_providers',
                sa.Column('oauth_expires_at', sa.TIMESTAMP(timezone=True), nullable=True))

        if 'oauth_scopes' not in existing_columns:
            op.add_column('calendar_providers',
                sa.Column('oauth_scopes', sa.JSON(), server_default='[]', nullable=False))

        if 'capabilities' not in existing_columns:
            op.add_column('calendar_providers',
                sa.Column('capabilities', sa.JSON(), server_default='{}', nullable=False))

    # Create project_providers table if it doesn't exist
    if 'project_providers' not in tables:
        op.create_table('project_providers',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('ecosystem_id', sa.Integer(), nullable=False),
            sa.Column('agent_id', sa.Integer(), nullable=True),
            sa.Column('provider_name', sa.String(50), nullable=False),
            sa.Column('provider_config', sa.JSON(), nullable=False, server_default='{}'),
            sa.Column('is_default', sa.Boolean(), nullable=False, server_default=sa.text('false')),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
            sa.Column('oauth_status', sa.String(30), nullable=False, server_default='needs_auth'),
            sa.Column('oauth_user_id', sa.Integer(), nullable=True),
            sa.Column('oauth_connected_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('oauth_expires_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('oauth_scopes', sa.JSON(), nullable=False, server_default='[]'),
            sa.Column('capabilities', sa.JSON(), nullable=False, server_default='{}'),
            sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['oauth_user_id'], ['users.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('ecosystem_id', 'provider_name', 'agent_id', name='uq_project_provider_ecosystem_agent')
        )
        op.create_index('ix_project_providers_ecosystem_id', 'project_providers', ['ecosystem_id'], unique=False)
        op.create_index('ix_project_providers_agent_id', 'project_providers', ['agent_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    # Drop project_providers table
    if 'project_providers' in tables:
        op.drop_index('ix_project_providers_agent_id', table_name='project_providers')
        op.drop_index('ix_project_providers_ecosystem_id', table_name='project_providers')
        op.drop_table('project_providers')

    # Remove OAuth columns from calendar_providers
    if 'calendar_providers' in tables:
        existing_columns = {col['name'] for col in inspector.get_columns('calendar_providers')}

        # Drop foreign key first if it exists
        try:
            op.drop_constraint('fk_calendar_providers_oauth_user_id', 'calendar_providers', type_='foreignkey')
        except Exception:
            pass

        for col in ['capabilities', 'oauth_scopes', 'oauth_expires_at', 'oauth_connected_at', 'oauth_user_id', 'oauth_status']:
            if col in existing_columns:
                op.drop_column('calendar_providers', col)
