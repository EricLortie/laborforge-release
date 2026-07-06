"""add_mcp_resources_and_prompts

Revision ID: b2c4d5e6f7a8
Revises: a1b2c3d4e5f7
Create Date: 2026-01-10 16:00:00.000000

This migration adds support for MCP Resources and Prompts discovery.

New tables:
- mcp_discovered_resources: Resources exposed by MCP servers (data endpoints)
- mcp_discovered_prompts: Prompts exposed by MCP servers (message templates)

These follow the MCP specification for resources and prompts features.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b2c4d5e6f7a8'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    # Create mcp_discovered_resources table
    if 'mcp_discovered_resources' not in tables:
        op.create_table('mcp_discovered_resources',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('server_instance_id', sa.Integer(), nullable=False),
            sa.Column('uri', sa.String(length=500), nullable=False),
            sa.Column('name', sa.String(length=200), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('mime_type', sa.String(length=100), nullable=True),
            sa.Column('size_bytes', sa.Integer(), nullable=True),
            sa.Column('is_template', sa.Boolean(), server_default=sa.text('false'), nullable=False),
            sa.Column('uri_template_params', sa.JSON(), nullable=True),
            sa.Column('cached_content', sa.Text(), nullable=True),
            sa.Column('cache_expires_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('last_fetched', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
            sa.Column('first_discovered', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('last_discovered', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.ForeignKeyConstraint(['server_instance_id'], ['mcp_server_instances.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('server_instance_id', 'uri', name='uq_server_resource')
        )
        op.create_index(op.f('ix_mcp_discovered_resources_uri'), 'mcp_discovered_resources', ['uri'], unique=False)
        tables.add('mcp_discovered_resources')

    # Create mcp_discovered_prompts table
    if 'mcp_discovered_prompts' not in tables:
        op.create_table('mcp_discovered_prompts',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('server_instance_id', sa.Integer(), nullable=False),
            sa.Column('prompt_name', sa.String(length=200), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('arguments', sa.JSON(), nullable=True),
            sa.Column('cached_messages', sa.JSON(), nullable=True),
            sa.Column('enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
            sa.Column('first_discovered', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('last_discovered', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.ForeignKeyConstraint(['server_instance_id'], ['mcp_server_instances.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('server_instance_id', 'prompt_name', name='uq_server_prompt')
        )
        op.create_index(op.f('ix_mcp_discovered_prompts_prompt_name'), 'mcp_discovered_prompts', ['prompt_name'], unique=False)
        tables.add('mcp_discovered_prompts')


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    # Drop mcp_discovered_prompts table
    if 'mcp_discovered_prompts' in tables:
        op.drop_index(op.f('ix_mcp_discovered_prompts_prompt_name'), table_name='mcp_discovered_prompts')
        op.drop_table('mcp_discovered_prompts')

    # Drop mcp_discovered_resources table
    if 'mcp_discovered_resources' in tables:
        op.drop_index(op.f('ix_mcp_discovered_resources_uri'), table_name='mcp_discovered_resources')
        op.drop_table('mcp_discovered_resources')
