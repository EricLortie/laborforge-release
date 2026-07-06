"""
Communication MCP Server

Email, SMS, and phone communications using ecosystem-configured providers.
Enables agents to send notifications, SMS messages, and initiate phone calls.
"""

from modules.mcp_servers.communication.server import CommunicationServer

__all__ = ["CommunicationServer"]
