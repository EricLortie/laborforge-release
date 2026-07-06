"""
MCP tool mixin for platform chat read/post.

Lives in the service module rather than under a specific server so both
``platform-debug`` (used by the local coding agent / external integrations)
and ``admin`` (used by internal admin agents) can mix it in without
duplicating tool definitions.

Tools surfaced:

  - ``get_platform_chat_messages``  — read recent messages from a room.
  - ``post_platform_chat_message``  — post a message to a room.
  - ``list_platform_chat_rooms``    — discover rooms + bridge status.

The post tool intentionally does NOT accept an arbitrary ``sender_kind``
or ``sender_id``. Callers identify themselves to the platform via the
MCP context (``self.context``) — the gateway populates ``agent_id``
when an internal or external agent invokes the tool, and this mixin
posts messages with that agent as the sender. There's no impersonation
seam.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from modules.mcp_servers._framework import (
    ANNOTATIONS_READ_ONLY,
    DurationEstimate,
    mcp_tool,
)

logger = logging.getLogger(__name__)


# A small, defensive cap on read pages — even though the publisher caps
# at 200, surface it explicitly here so the tool description matches the
# enforced ceiling.
_READ_MAX_LIMIT = 100


class PlatformChatToolsMixin:
    """Tool methods for reading + posting on the platform chat rooms.

    Mix into any MCP server that should expose these tools. The mixin
    relies on ``self.context`` (populated by the MCP framework with
    ``ecosystem_id`` + ``agent_id``) for caller attribution; if the
    context isn't available, posts are recorded as ``sender_kind=system``
    and the metadata records that the caller was unknown.
    """

    # ------------------------------------------------------------------
    # Helpers (use existing context accessors if the host server has
    # them, else fall back to direct ``context`` lookup).
    # ------------------------------------------------------------------

    def _platform_chat_context_ecosystem_id(self) -> Optional[int]:
        getter = getattr(self, "_context_ecosystem_id", None)
        if callable(getter):
            try:
                return getter()  # type: ignore[no-any-return]
            except Exception:
                pass
        ctx = getattr(self, "context", None) or {}
        try:
            value = ctx.get("ecosystem_id") if isinstance(ctx, dict) else None
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    def _platform_chat_context_agent_id(self) -> Optional[int]:
        getter = getattr(self, "_context_agent_id", None)
        if callable(getter):
            try:
                return getter()  # type: ignore[no-any-return]
            except Exception:
                pass
        ctx = getattr(self, "context", None) or {}
        try:
            value = ctx.get("agent_id") if isinstance(ctx, dict) else None
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @mcp_tool(
        name="list_platform_chat_rooms",
        description=(
            "List the platform-wide chat rooms (public + private) seeded in "
            "the admin ecosystem, with their conversation IDs, slugs, and "
            "current message counts. Returns the routed event types the "
            "platform-chat bridge listens for. Operational health of the "
            "bridge is inferred by callers from the presence of recent "
            "bridge-posted system messages — the bridge runs in the API "
            "and Celery worker processes, NOT in the MCP server process "
            "this tool runs in, so a per-process running flag would be "
            "misleading."
        ),
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _platform_chat_list_rooms(self) -> Dict[str, Any]:
        try:
            from modules.database import SessionLocal
            from modules.services.platform_chat import list_platform_rooms
            from modules.services.platform_chat.bridge import routed_event_types

            db = SessionLocal()
            try:
                rooms = list_platform_rooms(db)
                return {
                    "status": "success",
                    "routed_event_types": routed_event_types(),
                    "rooms": [
                        {
                            "slug": r.slug,
                            "kind": (r.conversation_metadata or {}).get(
                                "platform_chat_kind"
                            ),
                            "conversation_id": r.id,
                            "title": r.title,
                            "access_level": r.access_level,
                            "message_count": r.message_count,
                            "last_activity_at": (
                                r.last_activity_at.isoformat()
                                if r.last_activity_at
                                else None
                            ),
                        }
                        for r in rooms
                    ],
                }
            finally:
                db.close()
        except Exception as exc:
            logger.exception("list_platform_chat_rooms failed: %s", exc)
            return {"status": "error", "error": str(exc)}

    @mcp_tool(
        name="get_platform_chat_messages",
        description=(
            "Read recent messages from a platform chat room. Use room='public' "
            "or room='private' (or the full slug 'platform-public'/"
            "'platform-private'). Returns newest-first, paginated via "
            "before_message_id. Bridge-posted system events include "
            "metadata.event_type so you can filter for specific signals."
        ),
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _platform_chat_get_messages(
        self,
        room: str = "public",
        limit: int = 50,
        before_message_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        try:
            from modules.services.platform_chat import fetch_platform_chat_messages

            limit = max(1, min(int(limit or 50), _READ_MAX_LIMIT))
            payload = fetch_platform_chat_messages(
                room=room,
                limit=limit,
                before_message_id=before_message_id,
            )
            payload["status"] = "success"
            return payload
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        except Exception as exc:
            logger.exception("get_platform_chat_messages failed: %s", exc)
            return {"status": "error", "error": str(exc)}

    @mcp_tool(
        name="post_platform_chat_message",
        description=(
            "Post a message to a platform chat room. Use room='public' for "
            "the platform-wide activity feed, or room='private' for "
            "operator-only signals. The calling agent (resolved from the "
            "MCP context) is recorded as sender; if no agent context is "
            "available, the message posts as a system event. Use this from "
            "Celery tasks, integrity checks, scheduled jobs, or external "
            "agents that need to surface platform-relevant context."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _platform_chat_post_message(
        self,
        room: str,
        content: str,
        event_type: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not content or not content.strip():
            return {"status": "error", "error": "content is required"}
        try:
            from modules.services.platform_chat import apost_platform_chat_message

            agent_id = self._platform_chat_context_agent_id()
            ecosystem_id = self._platform_chat_context_ecosystem_id()
            sender_kind = "agent" if agent_id else "system"

            extra_meta: Dict[str, Any] = {"posted_via": "mcp_tool"}
            if metadata:
                extra_meta.update(metadata)

            envelope = await apost_platform_chat_message(
                room=room,
                content=content,
                sender_kind=sender_kind,
                sender_id=agent_id,
                source_agent_id=agent_id,
                source_ecosystem_id=ecosystem_id,
                event_type=event_type,
                metadata=extra_meta,
            )
            envelope["status"] = "success"
            return envelope
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        except Exception as exc:
            logger.exception("post_platform_chat_message failed: %s", exc)
            return {"status": "error", "error": str(exc)}
