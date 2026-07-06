"""Entity Management MCP Server.

Provides MCP tools for:
- Exporting agents and ecosystems
- Bulk operations (mass updates, exports)
- Agent composition
- Template management
"""

from .server import EntityManagementServer

__all__ = ["EntityManagementServer"]
