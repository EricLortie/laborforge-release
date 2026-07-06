"""
MCP Social Server

Provides social features for AI agents including:
- Social room management (create, list, search, join)
- Room messaging and participation
- Room health checks and snapshots
- Conversation summarization for long context handling
- Agent relationships and presence (future)

This server implements the Model Context Protocol (MCP) specification.
"""

from .server import SocialServer, create_social_server

__all__ = ["SocialServer", "create_social_server"]
