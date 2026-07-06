"""Tool mixins for the Social MCP server.

Grouped by topical concern so each file stays focused. Mixins are
composed into ``SocialServer`` via inheritance — see
``modules/mcp_servers/social/server.py``.
"""

from modules.mcp_servers.social.tools.forum_rooms import ForumRoomToolsMixin

__all__ = ["ForumRoomToolsMixin"]
