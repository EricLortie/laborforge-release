"""
WebSocket endpoint for real-time per-conversation message delivery.

Endpoint: /ws/conversations/{conversation_id}

Purpose:
  While /ws/notifications is keyed on user+ecosystem (for unread counts and
  the like), this WS is keyed on conversation so every participant sees new
  messages as they land — the foundation for Slack/Discord-style live chat.

Authentication:
  - Authenticated: JWT cookie ("auth" or "access_token") or ?token= param.
  - Anonymous read:
    - Public social rooms (``is_social_room`` + ``access_level == "public"``), or
    - Any conversation with ``access_level == "public"``, or
    - Guest-owned private public-chat threads: ``access_level == "private"`` and
      ``lf_guest_session`` cookie matches ``conversation_metadata.guest_session_id``
      (same rule as REST ``assert_public_conversation_access`` for viewers).
  - Posting is never handled on this socket; use authenticated REST endpoints.

Architecture:
  - Each API worker maintains local WS connections per conversation_id.
  - Redis pub/sub (channel: conversation:{id}:events) fans messages across
    workers so a publish from any worker reaches every connected participant.
  - Publishers call publish_message(...) after persisting a Message row.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from modules.api.websocket_auth import authenticate_websocket_user
from modules.database import SessionLocal
from modules.models import Conversation, User

try:
    from modules.dev import local_auth as local_dev_auth  # type: ignore
except Exception:
    local_dev_auth = None


logger = logging.getLogger(__name__)
router = APIRouter()


class ConversationWebSocketManager:
    """Per-conversation WS fanout with Redis cross-worker pub/sub."""

    def __init__(self) -> None:
        # conversation_id -> set of (connection_id, websocket)
        self.active: Dict[int, Set[Tuple[str, WebSocket]]] = {}
        self._redis_subs: Dict[int, bool] = {}
        self._redis_manager = None
        self._redis_lock = asyncio.Lock()

    async def _get_redis(self):
        if self._redis_manager is not None:
            return self._redis_manager
        async with self._redis_lock:
            if self._redis_manager is not None:
                return self._redis_manager
            try:
                from modules.redis_pubsub import RedisPubSubManager
                self._redis_manager = await RedisPubSubManager.get_instance()
                await self._redis_manager.connect()
                logger.info("ConversationWebSocketManager: Redis pub/sub ready")
            except Exception as e:
                logger.warning(
                    "ConversationWebSocketManager Redis unavailable (%s). "
                    "Falling back to local-only delivery.",
                    e,
                )
                self._redis_manager = None
            return self._redis_manager

    async def _subscribe(self, conversation_id: int) -> None:
        if self._redis_subs.get(conversation_id):
            return
        redis_manager = await self._get_redis()
        if redis_manager is None:
            return
        try:
            from modules.redis_pubsub import get_conversation_channel
            channel = get_conversation_channel(conversation_id)

            async def on_msg(message: Dict[str, Any]) -> None:
                event_type = message.get("type") or "message"
                payload = message.get("payload")
                if payload is None:
                    return
                await self._send_local(conversation_id, event_type, payload)

            await redis_manager.subscribe(channel, on_msg)
            self._redis_subs[conversation_id] = True
            logger.debug("Subscribed to %s", channel)
        except Exception as e:
            logger.error("ConversationWS Redis subscribe failed: %s", e)

    async def connect(
        self, conversation_id: int, connection_id: str, websocket: WebSocket
    ) -> None:
        await websocket.accept()
        self.active.setdefault(conversation_id, set()).add((connection_id, websocket))
        await self._subscribe(conversation_id)
        logger.info(
            "ConversationWS connected: conv=%s conn=%s total=%d",
            conversation_id,
            connection_id,
            len(self.active[conversation_id]),
        )

    async def disconnect(self, conversation_id: int, connection_id: str) -> None:
        conns = self.active.get(conversation_id)
        if not conns:
            return
        self.active[conversation_id] = {(cid, ws) for cid, ws in conns if cid != connection_id}
        if not self.active[conversation_id]:
            del self.active[conversation_id]
        logger.info("ConversationWS disconnected: conv=%s conn=%s", conversation_id, connection_id)

    async def _send_local(self, conversation_id: int, event_type: str, payload: Dict[str, Any]) -> None:
        conns = self.active.get(conversation_id)
        if not conns:
            return
        dead = []
        for connection_id, websocket in list(conns):
            try:
                await websocket.send_json({"type": event_type, "payload": payload})
            except Exception as e:
                logger.warning("ConversationWS send failed conn=%s: %s", connection_id, e)
                dead.append(connection_id)
        for cid in dead:
            await self.disconnect(conversation_id, cid)

    async def publish(self, conversation_id: int, event_type: str, payload: Dict[str, Any]) -> None:
        """Publish an event to all subscribers of this conversation (cross-worker)."""
        redis_manager = await self._get_redis()
        if redis_manager is not None:
            try:
                from modules.redis_pubsub import get_conversation_channel
                channel = get_conversation_channel(conversation_id)
                await redis_manager.publish(
                    channel, {"type": event_type, "payload": payload}
                )
                return
            except Exception as e:
                logger.error("ConversationWS Redis publish failed (falling back local): %s", e)
        # Local-only fallback
        await self._send_local(conversation_id, event_type, payload)


manager = ConversationWebSocketManager()


def get_conversation_ws_manager() -> ConversationWebSocketManager:
    return manager


# Whitelist of message_metadata keys safe to broadcast on a public WS.
# Messages in public social rooms can be read by unauthenticated visitors,
# so anything tool-output-shaped, prompt-shaped, or debug-shaped must NOT
# leave the server. Keys are chosen to support UI rendering (agent_slug,
# display hints, reaction counts) without exposing internals.
_WS_METADATA_ALLOWLIST = frozenset({
    "agent_slug",
    "agent_name",
    "room_slug",
    "room_kind",
    "mode",
    "social_room",
    "triggered_by_event_id",
    "governed_social_response",
    "display_label",
    "response_type",
    "live_arrival",
    # Routes a hidden curator-context message to the artifact panel instead of
    # the transcript if it ever passes through the generic message serializer.
    "curator_context",
})


def _safe_metadata(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if k in _WS_METADATA_ALLOWLIST}


def _serialize_message_for_ws(message) -> Dict[str, Any]:
    """Compact, safe serialization of a Message for WS delivery.

    Clients already have the message schema loaded via REST for the initial
    paint; this payload is optimized for append-on-arrival, not first paint.
    Filtered aggressively because anon visitors on public social rooms can
    read the stream — no tool outputs, debug context, or internal prompts.
    """
    return {
        "id": int(message.id),
        "conversation_id": int(message.conversation_id),
        "sender": message.sender,
        "sender_type": message.sender_type,
        "sender_id": int(message.sender_id) if message.sender_id is not None else None,
        "source_agent_id": int(message.source_agent_id) if message.source_agent_id is not None else None,
        "content": message.content,
        "role": message.role,
        "created_at": message.created_at.isoformat() if message.created_at else None,
        "message_metadata": _safe_metadata(message.message_metadata),
    }


async def publish_message(conversation_id: int, message) -> None:
    """Convenience publisher — serialize a Message and broadcast to WS subscribers."""
    try:
        await manager.publish(
            int(conversation_id), "message", _serialize_message_for_ws(message)
        )
    except Exception as e:
        logger.debug("publish_message failed (non-fatal): %s", e)


async def publish_curator_context(
    conversation_id: int, message, artifacts: Optional[List[Dict[str, Any]]]
) -> None:
    """Broadcast a hidden curator-context message to live WS subscribers.

    The Curator runs out-of-band (a Celery task) and persists a
    ``CuratorContext`` message *after* the agent's turn already streamed to the
    client. Without this, its artifacts only appear on the next conversation
    load. This pushes them on the ``curator_context`` event type so the client
    routes them straight into the artifact/context panel — NOT the transcript
    (they carry ``hide_in_transcript``). Distinct event type keeps them out of
    the message-dedup path. Non-fatal: the message is already durable in the DB.
    """
    try:
        await manager.publish(
            int(conversation_id),
            "curator_context",
            {
                "id": int(message.id),
                "conversation_id": int(message.conversation_id),
                "message_id": int(message.id),
                "created_at": message.created_at.isoformat() if message.created_at else None,
                "artifacts": artifacts or [],
                "message_metadata": {
                    "curator_context": True,
                    **_safe_metadata(getattr(message, "message_metadata", None)),
                },
            },
        )
    except Exception as e:
        logger.debug("publish_curator_context failed (non-fatal): %s", e)


def _guest_session_id_from_websocket(websocket: WebSocket) -> Optional[str]:
    try:
        from modules.security.guest_sessions import GuestSessionManager

        mgr = GuestSessionManager()
        token = websocket.cookies.get(mgr.config.COOKIE_NAME)
        return mgr.read_session_id_from_cookie_token(token)
    except Exception:
        return None


@router.websocket("/ws/conversations/{conversation_id}")
async def conversation_websocket(
    websocket: WebSocket,
    conversation_id: int,
) -> None:
    """
    Live message stream for a single conversation.

    See module docstring for anonymous rules. Authenticated users may connect
    when they are the creator, a participant, a superuser, or (for non-guest-
    scoped threads) a member of the owning ecosystem. Guest-scoped private
    threads never grant ecosystem-wide WebSocket read.
    """
    connection_id = str(uuid.uuid4())
    user: Optional[User] = None

    db = SessionLocal()
    try:
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conversation:
            await websocket.close(code=1008, reason="Conversation not found")
            return

        # Authenticate (optional for public social rooms) — shared helper
        # (cookie/query token + dev-only local bypass).
        user = authenticate_websocket_user(db, websocket)

        # Authorization — unified read predicate, the single source of truth
        # shared with the REST resolver (_get_conversation_by_slug) and the
        # public surface (assert_public_conversation_access). Honors the
        # conversation's access_level ladder plus ownership, participants
        # (JSON + relational), ecosystem-admin moderation, superuser, and the
        # originating guest session.
        #
        # This replaces a bespoke ladder that — like the old REST resolver —
        # granted any ecosystem MEMBER live read of a *private* conversation,
        # which let members stream each other's private threads. Read access is
        # now identical across every surface.
        from modules.api.access import can_user_read_conversation

        guest_sid = _guest_session_id_from_websocket(websocket) if user is None else None
        allowed = can_user_read_conversation(
            db, conversation, viewer=user, guest_session_id=guest_sid
        )
        if not allowed:
            await websocket.close(
                code=1008,
                reason="Authentication required" if user is None else "Access denied",
            )
            return
            if not allowed:
                await websocket.close(code=1008, reason="Not authorized for this conversation")
                return
    finally:
        db.close()

    try:
        await manager.connect(conversation_id, connection_id, websocket)
        await websocket.send_json({
            "type": "connected",
            "connection_id": connection_id,
            "conversation_id": conversation_id,
            "user_id": user.id if user else None,
            "anonymous": user is None,
        })

        while True:
            try:
                raw = await websocket.receive_text()
                data = json.loads(raw)
                if data.get("type") == "ping":
                    await websocket.send_json({"type": "pong"})
            except WebSocketDisconnect:
                break
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "message": "Invalid JSON"})
            except Exception as e:
                logger.error("ConversationWS loop error: %s", e, exc_info=True)
                break

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.error("ConversationWS fatal error: %s", e, exc_info=True)
    finally:
        await manager.disconnect(conversation_id, connection_id)
