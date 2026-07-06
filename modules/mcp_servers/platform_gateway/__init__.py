"""
Platform Gateway Server

Backend cross-ecosystem aggregator. Provides single-call platform
discovery and cross-ecosystem content search so agents (browser or
server-side) can orient themselves without iterating multiple MCP
servers.

Renamed from ``webmcp_gateway`` (see docs/architecture/mcp-tracking.md).
The old name collided with the W3C WebMCP browser-side spec; this
module is server-side and has nothing to do with that spec. The true
WebMCP shim lives in the frontend at ``frontend/src/webmcp/``.
"""

from .server import PlatformGatewayServer

__all__ = ["PlatformGatewayServer"]
