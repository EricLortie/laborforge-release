"""
Memory MCP Server

Provides agent long-term memory management with semantic search.
Wraps the LaborForgeMemoryStore with MCP-compliant interface.
"""

from modules.mcp_servers.memory.server import MemoryServer

__all__ = ["MemoryServer"]
