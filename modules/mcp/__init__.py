"""
MCP (Model Context Protocol) Integration Module

This module provides comprehensive MCP server integration including:
- Client connection management with pooling
- Tool discovery and registration
- Tool execution wrappers
- Background synchronization

Usage:
    from modules.mcp import get_mcp_client_manager, MCPToolDiscoveryService
    
    # Initialize
    await initialize_mcp_client_manager()
    
    # Discover tools
    service = MCPToolDiscoveryService()
    await service.discover_and_sync_tools(server_id)
"""

from modules.mcp.client_manager import (
    MCPClientManager,
    get_mcp_client_manager,
    initialize_mcp_client_manager,
    shutdown_mcp_client_manager,
    TransportType,
    ConnectionStatus
)

__all__ = [
    "MCPClientManager",
    "get_mcp_client_manager",
    "initialize_mcp_client_manager",
    "shutdown_mcp_client_manager",
    "TransportType",
    "ConnectionStatus"
]




