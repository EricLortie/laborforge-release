"""restructure_access_policy_fields

Revision ID: 44d4248af5d8
Revises: 41dae2fdd2e5
Create Date: 2025-12-05 02:15:12.658077

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy import inspect

# revision identifiers, used by Alembic.
revision: str = '44d4248af5d8'
down_revision: Union[str, Sequence[str], None] = '41dae2fdd2e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: Restructure access policy fields for cleaner naming."""
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    def has_column(table: str, col: str) -> bool:
        try:
            return any(c["name"] == col for c in inspector.get_columns(table))
        except Exception:
            return False

    # AGENTS - Add new access policy fields with defaults
    if "agents" in tables:
        if not has_column("agents", "listed"):
            op.add_column('agents', sa.Column('listed', sa.Boolean(), nullable=False, server_default='false'))
        if not has_column("agents", "featured"):
            op.add_column('agents', sa.Column('featured', sa.Boolean(), nullable=False, server_default='false'))
        if not has_column("agents", "access_level"):
            op.add_column('agents', sa.Column('access_level', sa.String(length=20), nullable=False, server_default='inherit'))
        if not has_column("agents", "access_config"):
            op.add_column('agents', sa.Column('access_config', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'))
        if not has_column("agents", "chat_policy"):
            op.add_column('agents', sa.Column('chat_policy', sa.String(length=20), nullable=False, server_default='disabled'))
        if not has_column("agents", "chat_rate_limits"):
            op.add_column('agents', sa.Column('chat_rate_limits', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{"per_hour": 10, "per_day": 100}'))
        if not has_column("agents", "fork_policy"):
            op.add_column('agents', sa.Column('fork_policy', sa.String(length=20), nullable=False, server_default='disabled'))
        if not has_column("agents", "embed_policy"):
            op.add_column('agents', sa.Column('embed_policy', sa.String(length=20), nullable=False, server_default='disabled'))
    
    # AGENTS - Drop old visibility fields
    if "agents" in tables:
        for col in ("chat_enabled", "visibility", "embed_enabled", "interaction_config", "visibility_config", "chat_rate_limit", "fork_enabled"):
            if has_column("agents", col):
                op.drop_column("agents", col)
    
    # CONVERSATIONS - Add new access policy fields
    if "conversations" in tables:
        if not has_column("conversations", "access_level"):
            op.add_column('conversations', sa.Column('access_level', sa.String(length=20), nullable=False, server_default='private'))
        if not has_column("conversations", "access_config"):
            op.add_column('conversations', sa.Column('access_config', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'))
    
    # CONVERSATIONS - Drop old visibility fields
    if "conversations" in tables:
        for col in ("visibility_config", "visibility"):
            if has_column("conversations", col):
                op.drop_column("conversations", col)
    
    # ECOSYSTEMS - Add new access policy fields
    if "ecosystems" in tables:
        if not has_column("ecosystems", "listed"):
            op.add_column('ecosystems', sa.Column('listed', sa.Boolean(), nullable=False, server_default='false'))
        if not has_column("ecosystems", "access_level"):
            op.add_column('ecosystems', sa.Column('access_level', sa.String(length=20), nullable=False, server_default='private'))
        if not has_column("ecosystems", "access_config"):
            op.add_column('ecosystems', sa.Column('access_config', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'))
        if not has_column("ecosystems", "interaction_policy"):
            op.add_column('ecosystems', sa.Column('interaction_policy', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'))
        if not has_column("ecosystems", "rate_limits"):
            op.add_column('ecosystems', sa.Column('rate_limits', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{"views_per_hour": 100, "chats_per_hour": 10}'))
        if not has_column("ecosystems", "fork_policy"):
            op.add_column('ecosystems', sa.Column('fork_policy', sa.String(length=20), nullable=False, server_default='disabled'))
    
    # ECOSYSTEMS - Drop old visibility fields
    if "ecosystems" in tables:
        for col in ("visibility", "interaction_config", "discoverable", "visibility_config", "fork_enabled"):
            if has_column("ecosystems", col):
                op.drop_column("ecosystems", col)


def downgrade() -> None:
    """Downgrade schema."""
    # ### commands auto generated by Alembic - please adjust! ###
    op.add_column('ecosystems', sa.Column('fork_enabled', sa.BOOLEAN(), autoincrement=False, nullable=False))
    op.add_column('ecosystems', sa.Column('visibility_config', postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False))
    op.add_column('ecosystems', sa.Column('discoverable', sa.BOOLEAN(), autoincrement=False, nullable=False))
    op.add_column('ecosystems', sa.Column('interaction_config', postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False))
    op.add_column('ecosystems', sa.Column('visibility', sa.VARCHAR(length=20), autoincrement=False, nullable=False))
    op.drop_column('ecosystems', 'fork_policy')
    op.drop_column('ecosystems', 'rate_limits')
    op.drop_column('ecosystems', 'interaction_policy')
    op.drop_column('ecosystems', 'access_config')
    op.drop_column('ecosystems', 'access_level')
    op.drop_column('ecosystems', 'listed')
    op.add_column('conversations', sa.Column('visibility', sa.VARCHAR(length=20), autoincrement=False, nullable=False))
    op.add_column('conversations', sa.Column('visibility_config', postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False))
    op.drop_column('conversations', 'access_config')
    op.drop_column('conversations', 'access_level')
    op.add_column('agents', sa.Column('fork_enabled', sa.BOOLEAN(), autoincrement=False, nullable=False))
    op.add_column('agents', sa.Column('chat_rate_limit', postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False))
    op.add_column('agents', sa.Column('visibility_config', postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False))
    op.add_column('agents', sa.Column('interaction_config', postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False))
    op.add_column('agents', sa.Column('embed_enabled', sa.BOOLEAN(), autoincrement=False, nullable=False))
    op.add_column('agents', sa.Column('visibility', sa.VARCHAR(length=20), autoincrement=False, nullable=False))
    op.add_column('agents', sa.Column('chat_enabled', sa.BOOLEAN(), autoincrement=False, nullable=False))
    op.drop_column('agents', 'embed_policy')
    op.drop_column('agents', 'fork_policy')
    op.drop_column('agents', 'chat_rate_limits')
    op.drop_column('agents', 'chat_policy')
    op.drop_column('agents', 'access_config')
    op.drop_column('agents', 'access_level')
    op.drop_column('agents', 'featured')
    op.drop_column('agents', 'listed')
    # ### end Alembic commands ###
