"""
Tool Registry Manager (Legacy Compatibility)

The platform's canonical tool surface is MCP-based. Some legacy endpoints/tests
still expect a `modules.tool_registry_manager.get_tool_registry_manager(db)` API.

This implementation is intentionally minimal: it provides the method surface
needed by older code paths and returns empty results by default.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


class ToolRegistryManager:
    def __init__(self, db_session: Any):
        self.db = db_session

    # --- Read APIs expected by tests/legacy code ---
    def get_tool_definition(self, tool_id: str) -> Optional[Dict[str, Any]]:
        return None

    def get_ecosystem_tool_config(self, ecosystem_id: int, tool_id: str) -> Optional[Dict[str, Any]]:
        return None

    def get_ecosystem_tools(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        return []

    # --- Write APIs expected by legacy admin endpoints ---
    def configure_ecosystem_tool(self, ecosystem_id: int, tool_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "success": False,
            "error": "tool_registry_manager_not_configured",
            "message": "Tool registry manager is not configured in this runtime (MCP is canonical).",
        }


_global_manager: Optional[ToolRegistryManager] = None


def get_tool_registry_manager(db_session: Any) -> ToolRegistryManager:
    global _global_manager
    if _global_manager is None:
        _global_manager = ToolRegistryManager(db_session)
    return _global_manager



