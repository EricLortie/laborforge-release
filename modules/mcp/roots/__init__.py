"""
MCP Roots Package

Implements the Roots feature for MCP 2025-11-25 specification.
Exposes filesystem boundaries to MCP servers.

Roots define the filesystem locations that servers can access.
This is a security feature that prevents servers from accessing
arbitrary paths on the system.

Usage:
    from modules.mcp.roots import RootsHandler

    handler = RootsHandler.get_default()

    # Get available roots
    roots = handler.list_roots(ecosystem_id=1)

References:
- https://modelcontextprotocol.io/specification/2025-11-25/client/roots
"""

from modules.mcp.roots.handler import RootsHandler, Root, get_roots_handler

__all__ = [
    "RootsHandler",
    "Root",
    "get_roots_handler",
]
