"""remove_legacy_tool_tables

Revision ID: 24f31aa49b40
Revises: d098af774843
Create Date: 2025-12-11 17:36:43.027475

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = '24f31aa49b40'
down_revision: Union[str, Sequence[str], None] = 'd098af774843'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: Remove legacy tool tables as part of MCP-only migration."""
    # Drop legacy tool tables that are no longer needed
    # All tools are now served via MCP servers
    bind = op.get_bind()
    inspector = inspect(bind)
    existing = set(inspector.get_table_names())

    # Drop in dependency-safe order.
    for t in ("tool_usage_analytics", "agent_tool_configs", "ecosystem_tool_configs", "tool_registry"):
        if t in existing:
            op.drop_table(t)


def downgrade() -> None:
    """Downgrade schema."""
    pass
