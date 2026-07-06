"""add_database_provider_system

Revision ID: 62b5cf6345f4
Revises: 688daef425f2
Create Date: 2025-11-01 12:55:25.071962

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '62b5cf6345f4'
down_revision: Union[str, Sequence[str], None] = '688daef425f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema - database provider tables with CORRECT simplified schema."""
    
    # 1. Create data_residency_policies table (no foreign keys)
    op.create_table('data_residency_policies',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('policy_name', sa.String(length=100), nullable=False),
        sa.Column('display_name', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('policy_type', sa.String(length=50), nullable=False),
        sa.Column('default_strategy', sa.String(length=50), nullable=False),
        sa.Column('strategy_config', sa.JSON(), nullable=False),
        sa.Column('is_system_default', sa.Boolean(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('policy_name')
    )
    
    # 2. Create database_providers table (no foreign keys)
    op.create_table('database_providers',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('provider_name', sa.String(length=50), nullable=False),
        sa.Column('display_name', sa.String(length=100), nullable=False),
        sa.Column('provider_type', sa.String(length=50), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('connection_template', sa.JSON(), nullable=False),
        sa.Column('is_system_provider', sa.Boolean(), nullable=False),
        sa.Column('is_default', sa.Boolean(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('supports_migrations', sa.Boolean(), nullable=False),
        sa.Column('supports_transactions', sa.Boolean(), nullable=False),
        sa.Column('supports_json', sa.Boolean(), nullable=False),
        sa.Column('supports_full_text_search', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('provider_name')
    )
    
    # 3. Create ecosystem_data_residency_configs table (SIMPLIFIED schema with FK to policies)
    # Note: FK to ecosystems will be added in a later migration after ecosystems table is confirmed to exist
    op.create_table('ecosystem_data_residency_configs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('data_residency_policy_id', sa.Integer(), nullable=False),
        sa.Column('custom_strategy_config', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['data_residency_policy_id'], ['data_residency_policies.id'], ),
        # FK to ecosystems removed - will be added later when ecosystems table exists
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_ecosystem_data_residency_configs_ecosystem_id'), 'ecosystem_data_residency_configs', ['ecosystem_id'], unique=True)
    
    # 4. Create ecosystem_database_configs table (references database_providers only)
    # FK to ecosystems will be added in a later migration
    op.create_table('ecosystem_database_configs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('database_provider_id', sa.Integer(), nullable=False),
        sa.Column('connection_config', sa.JSON(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['database_provider_id'], ['database_providers.id'], ),
        # FK to ecosystems removed - will be added later when ecosystems table exists
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_ecosystem_database_configs_ecosystem_id'), 'ecosystem_database_configs', ['ecosystem_id'], unique=True)


def downgrade() -> None:
    """Downgrade schema - drop database provider tables."""
    op.drop_index(op.f('ix_ecosystem_database_configs_ecosystem_id'), table_name='ecosystem_database_configs')
    op.drop_table('ecosystem_database_configs')
    op.drop_index(op.f('ix_ecosystem_data_residency_configs_ecosystem_id'), table_name='ecosystem_data_residency_configs')
    op.drop_table('ecosystem_data_residency_configs')
    op.drop_table('database_providers')
    op.drop_table('data_residency_policies')

