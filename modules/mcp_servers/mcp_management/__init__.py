"""
MCP Management Server Package

External MCP server discovery, installation, configuration, and monitoring.
Provides tools for agents to discover, request, and manage external MCP servers
with proper multi-tenant credential isolation.
"""

from modules.mcp_servers.mcp_management.server import MCPManagementServer

__all__ = ["MCPManagementServer"]
