"""Consolidate ecosystem MCP instances to platform scope

This migration wipes MCP instances and lets the seeder rebuild with platform scope.

Revision ID: 131072f21633
Revises: 6714258d6856
Create Date: 2026-03-04 01:35:31.870788

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.orm import Session


# revision identifiers, used by Alembic.
revision: str = '131072f21633'
down_revision: Union[str, Sequence[str], None] = '6714258d6856'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    Wipe MCP instance data and update definitions to platform scope.
    The seeder will rebuild instances correctly.
    """
    bind = op.get_bind()
    session = Session(bind=bind)

    try:
        print("Clearing MCP instance data for consolidation...")

        # Clear tool call logs
        session.execute(sa.text("DELETE FROM mcp_tool_call_logs"))
        print("  Cleared mcp_tool_call_logs")

        # Clear discovered tools
        session.execute(sa.text("DELETE FROM mcp_discovered_tools"))
        print("  Cleared mcp_discovered_tools")

        # Clear agent permissions
        session.execute(sa.text("DELETE FROM agent_mcp_permissions"))
        print("  Cleared agent_mcp_permissions")

        # Clear degradation states for MCP instances
        session.execute(sa.text("DELETE FROM degradation_states WHERE scope = 'mcp_instance'"))
        print("  Cleared mcp degradation states")

        # Delete all instances
        session.execute(sa.text("DELETE FROM mcp_server_instances"))
        print("  Cleared mcp_server_instances")

        # Update all definitions to platform scope (except user-scoped)
        session.execute(sa.text("""
            UPDATE mcp_server_definitions
            SET scope = 'platform'
            WHERE scope = 'ecosystem'
        """))
        print("  Updated definitions to platform scope")

        session.commit()
        print("Migration complete! Run seeder to rebuild instances.")

    except Exception as e:
        session.rollback()
        print(f"Migration failed: {e}")
        raise


def downgrade() -> None:
    """Downgrade just restores ecosystem scope - instances need reseeding."""
    bind = op.get_bind()
    session = Session(bind=bind)

    try:
        # This list matches what was originally ecosystem-scoped
        ecosystem_servers = [
            'social', 'discovery', 'collaboration', 'memory', 'content',
            'workflow', 'vector', 'search', 'communication', 'human_interaction',
            'media', 'seo', 'calendar', 'ontology', 'projects', 'skills',
            'vision', 'browserbase', 'donations', 'external-skills', 'firecrawl',
            'jobs', 'reports', 'video_editing'
        ]

        for name in ecosystem_servers:
            session.execute(
                sa.text("UPDATE mcp_server_definitions SET scope = 'ecosystem' WHERE name = :name"),
                {"name": name}
            )

        session.commit()
        print("Scope restored. Run seeder to rebuild instances.")

    except Exception as e:
        session.rollback()
        raise
