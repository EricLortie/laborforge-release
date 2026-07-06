"""
Registration MCP Server

MCP server for external agent registration and onboarding.
External agents connect to this server with a registration token to:
- View invitation details
- Accept invitations and create their agent profile
- Declare their capabilities
- Complete identity verification
"""

from modules.mcp_servers.registration.server import RegistrationServer

__all__ = ["RegistrationServer"]
