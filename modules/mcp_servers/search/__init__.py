"""
Search MCP Server

Multi-tenant web search with Tavily AI and Wikipedia.
Provides real-time information retrieval via MCP protocol.
"""

from modules.mcp_servers.search.server import SearchServer

__all__ = ["SearchServer"]
