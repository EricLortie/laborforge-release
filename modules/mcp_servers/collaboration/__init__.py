"""
Collaboration MCP Server

Internal agent collaboration tools for multi-agent coordination.
Enables agents to discover and coordinate with other agents
within the same ecosystem based on capabilities, roles, and expertise.

Note: This server provides LOCAL discovery via MCP tools.
For cross-instance discovery, see the A2A protocol in modules/protocols/a2a/.
"""

from modules.mcp_servers.collaboration.server import CollaborationServer

__all__ = ["CollaborationServer"]
