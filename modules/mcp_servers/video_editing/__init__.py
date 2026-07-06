"""
Video Editing MCP Server

Provides AI agents with video editing capabilities through a provider-agnostic interface.
Currently supports DaVinci Resolve via external MCP server.
"""

from modules.mcp_servers.video_editing.server import VideoEditingServer

__all__ = ["VideoEditingServer"]
