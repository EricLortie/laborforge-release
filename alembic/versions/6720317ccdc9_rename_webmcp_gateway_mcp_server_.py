"""rename webmcp-gateway mcp server definition to platform-gateway

Data-only migration paired with the Phase 6 renaming of the
cross-ecosystem aggregator server. It:

1. Renames MCPServerDefinition.name 'webmcp-gateway' -> 'platform-gateway'
   and updates the display_name.
2. Updates MCPServerInstance.connection_config.url for any instance
   that was pointing at http://mcp-webmcp-gateway:... so it now points
   at http://mcp-platform-gateway:...

The old Docker hostname mcp-webmcp-gateway is kept as a network alias
on the new service for one release cycle, so in-flight clients still
resolve. This migration keeps data and DNS aligned.

Revision ID: 6720317ccdc9
Revises: 54e0c4609724
Create Date: 2026-04-16 15:45:21.455888

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6720317ccdc9'
down_revision: Union[str, Sequence[str], None] = '54e0c4609724'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_HOSTNAME_URL = 'http://mcp-platform-gateway:8080/mcp/'
OLD_HOSTNAME_URL = 'http://mcp-webmcp-gateway:8080/mcp/'


def upgrade() -> None:
    bind = op.get_bind()

    # Rename the definition row. display_name + description are polished
    # to match the new server name.
    bind.execute(
        sa.text(
            "UPDATE mcp_server_definitions "
            "SET name = :new_name, "
            "    display_name = :new_display "
            "WHERE name = :old_name"
        ),
        {
            "new_name": "platform-gateway",
            "new_display": "Platform Gateway Server",
            "old_name": "webmcp-gateway",
        },
    )

    # Swap the hostname in MCPServerInstance.connection_config for the
    # renamed definition. Use jsonb_set to avoid clobbering other config
    # keys (transport, timeout, credentials, etc.).
    bind.execute(
        sa.text("""
            UPDATE mcp_server_instances
            SET connection_config = jsonb_set(
                connection_config::jsonb,
                '{url}',
                to_jsonb(CAST(:new_url AS text)),
                true
            )
            WHERE (connection_config::jsonb ->> 'url') = :old_url
        """),
        {
            "new_url": NEW_HOSTNAME_URL,
            "old_url": OLD_HOSTNAME_URL,
        },
    )


def downgrade() -> None:
    bind = op.get_bind()

    bind.execute(
        sa.text(
            "UPDATE mcp_server_definitions "
            "SET name = :old_name, "
            "    display_name = :old_display "
            "WHERE name = :new_name"
        ),
        {
            "old_name": "webmcp-gateway",
            "old_display": "WebMCP Gateway Server",
            "new_name": "platform-gateway",
        },
    )

    bind.execute(
        sa.text("""
            UPDATE mcp_server_instances
            SET connection_config = jsonb_set(
                connection_config::jsonb,
                '{url}',
                to_jsonb(CAST(:old_url AS text)),
                true
            )
            WHERE (connection_config::jsonb ->> 'url') = :new_url
        """),
        {
            "old_url": OLD_HOSTNAME_URL,
            "new_url": NEW_HOSTNAME_URL,
        },
    )
