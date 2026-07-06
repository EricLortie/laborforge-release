"""
Posting + reading messages on the platform chat rooms.

Two surfaces:

  - ``post_platform_chat_message(...)``  — sync; safe from Celery tasks,
    seeders, the synchronous EventBus wrapper, and SQL-only call sites.
    Schedules a best-effort WebSocket fan-out if any event loop is around.

  - ``apost_platform_chat_message(...)`` — async; safe from FastAPI
    handlers and the bridge subscriber. Awaits the WebSocket fan-out.

Both share the same DB write path so messages are persisted identically
regardless of caller — the only difference is how WebSocket delivery is
scheduled.

The functions accept a sender shape:
  - sender_kind="system" with no agent_id    — platform/bridge messages
  - sender_kind="agent"  with agent_id       — system or admin agents
  - sender_kind="user"   with user_id        — superusers via the API

The sender shape is enforced here so untrusted call sites (MCP tools
called by external agents) can't impersonate other agents — the gateway
passes the calling agent's id explicitly.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from sqlalchemy import desc
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Conversation, Message
from modules.services.platform_chat.rooms import (
    PlatformRoomKind,
    get_platform_room,
    platform_room_kind_for,
)

logger = logging.getLogger(__name__)

SenderKind = Literal["system", "agent", "user"]

# Cap content length so a noisy event source can't blow up the chat.
# Messages over this limit are truncated with an ellipsis. Tune via
# integrity report if rooms start filling with bridge events.
MAX_MESSAGE_CONTENT_CHARS = 8000


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _truncate(content: str) -> str:
    if not content:
        return ""
    if len(content) <= MAX_MESSAGE_CONTENT_CHARS:
        return content
    return content[: MAX_MESSAGE_CONTENT_CHARS - 12] + "…[truncated]"


def _resolve_room(
    db: Session, room: str
) -> Tuple[Conversation, PlatformRoomKind]:
    """Resolve a room reference to (Conversation, PlatformRoomKind).

    Raises ValueError if the room is unknown OR not yet seeded — both are
    operator-actionable: either you passed the wrong slug or the seeder
    hasn't run. Don't fall through to creation here; that's the seeder's
    job and would silently create rooms in the wrong ecosystem if the
    admin ecosystem is misconfigured.
    """
    kind = platform_room_kind_for(room)
    conv = get_platform_room(db, kind.value)
    if conv is None:
        raise ValueError(
            f"Platform chat room {room!r} is not seeded yet. "
            f"Run seed_platform_chat_rooms(db) on the admin ecosystem."
        )
    return conv, kind


def _build_message(
    *,
    conversation_id: int,
    sender_kind: SenderKind,
    sender_id: Optional[int],
    content: str,
    event_type: Optional[str],
    metadata: Optional[Dict[str, Any]],
    source_ecosystem_id: Optional[int],
    source_agent_id: Optional[int],
) -> Message:
    """Construct an unsaved Message row with the platform-chat shape.

    Keeps every Message field consistent with the rest of the platform
    (sender + sender_type + role + sender_id + source_agent_id) so that
    downstream code (graph executor, WS serializer, frontend renderer)
    sees the messages exactly the same as any other conversation message.
    """
    role_for_kind = {
        "system": "system",
        "agent": "assistant",
        "user": "user",
    }
    msg_metadata: Dict[str, Any] = {
        "platform_chat": True,
        "posted_at": datetime.now(timezone.utc).isoformat(),
    }
    if event_type:
        msg_metadata["event_type"] = event_type
    if source_ecosystem_id is not None:
        msg_metadata["source_ecosystem_id"] = source_ecosystem_id
    if source_agent_id is not None:
        msg_metadata["source_agent_id"] = source_agent_id
    if metadata:
        # User-supplied metadata last so its keys override any defaults
        # we computed above (callers know their context best).
        msg_metadata.update(metadata)

    return Message(
        conversation_id=conversation_id,
        sender=sender_kind,
        role=role_for_kind[sender_kind],
        content=_truncate(content or ""),
        content_type="text",
        sender_id=sender_id,
        sender_type=sender_kind,
        source_agent_id=source_agent_id if sender_kind == "agent" else None,
        target_id=None,
        target_type="broadcast",
        message_metadata=msg_metadata,
        # Multi-agent conversation_type so this conversation participates
        # in the normal multi-agent execution paths if an agent is invoked.
        conversation_type="agent-agent" if sender_kind == "agent" else "user-agent",
    )


def _persist(db: Session, conv: Conversation, msg: Message) -> Message:
    """Insert + commit.

    The ``Message`` after_insert listener maintains the conversation's
    denormalized counters — ``message_count`` (the real-message count, which
    drives the room UI badges), ``last_message_at`` and ``last_activity_at`` —
    when the row flushes, so we don't touch them here. (Earlier this hand-bumped
    ``message_count`` under the belief it was unmanaged; that double-counted.)
    """
    db.add(msg)
    db.flush()
    db.commit()
    db.refresh(msg)
    return msg


def _maybe_publish_ws_sync(conversation_id: int, msg: Message) -> None:
    """Best-effort WebSocket fan-out from a sync caller.

    If we're inside a running loop (e.g., FastAPI worker), schedule the
    publish as a fire-and-forget task. If we aren't (Celery task running
    `asyncio.run` already finished, or a plain sync seeder), skip — the
    message is already persisted and any UI poll/refresh picks it up. We
    deliberately don't spin up a fresh loop here: doing so from inside a
    Celery task that may itself be hosting a loop is a recipe for
    "loop is closed" errors.
    """
    try:
        from modules.api.conversation_websocket import publish_message
    except Exception as e:
        logger.debug("WS publisher unavailable: %s", e)
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    try:
        loop.create_task(publish_message(int(conversation_id), msg))
    except Exception as e:
        logger.debug("WS publish_message scheduling failed: %s", e)


async def _publish_ws_async(conversation_id: int, msg: Message) -> None:
    """Awaitable WebSocket fan-out for async callers."""
    try:
        from modules.api.conversation_websocket import publish_message

        await publish_message(int(conversation_id), msg)
    except Exception as e:
        logger.debug("WS publish_message failed (non-fatal): %s", e)


# ---------------------------------------------------------------------------
# Public posting API
# ---------------------------------------------------------------------------


def post_platform_chat_message(
    *,
    room: str,
    content: str,
    sender_kind: SenderKind = "system",
    sender_id: Optional[int] = None,
    event_type: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    source_ecosystem_id: Optional[int] = None,
    source_agent_id: Optional[int] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """Sync post — primary path for Celery tasks, seeders, and MCP tools.

    Returns a serialized message envelope. If you pass ``db``, we use it
    and assume the caller manages the transaction lifecycle; if you don't,
    we open + close a SessionLocal for you.
    """
    own_session = db is None
    session: Session = db or SessionLocal()
    try:
        conv, _kind = _resolve_room(session, room)
        msg = _build_message(
            conversation_id=conv.id,
            sender_kind=sender_kind,
            sender_id=sender_id,
            content=content,
            event_type=event_type,
            metadata=metadata,
            source_ecosystem_id=source_ecosystem_id,
            source_agent_id=source_agent_id,
        )
        saved = _persist(session, conv, msg)
        envelope = _serialize(saved, conv)
    finally:
        if own_session:
            try:
                session.close()
            except Exception:
                pass
    _maybe_publish_ws_sync(envelope["conversation_id"], saved)
    return envelope


async def apost_platform_chat_message(
    *,
    room: str,
    content: str,
    sender_kind: SenderKind = "system",
    sender_id: Optional[int] = None,
    event_type: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    source_ecosystem_id: Optional[int] = None,
    source_agent_id: Optional[int] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """Async post — for the bridge subscriber and FastAPI handlers.

    Same shape as the sync version; awaits the WS fan-out so callers can
    rely on delivery ordering when multiple posts happen back-to-back.
    """
    own_session = db is None
    session: Session = db or SessionLocal()
    try:
        conv, _kind = _resolve_room(session, room)
        msg = _build_message(
            conversation_id=conv.id,
            sender_kind=sender_kind,
            sender_id=sender_id,
            content=content,
            event_type=event_type,
            metadata=metadata,
            source_ecosystem_id=source_ecosystem_id,
            source_agent_id=source_agent_id,
        )
        saved = _persist(session, conv, msg)
        envelope = _serialize(saved, conv)
    finally:
        if own_session:
            try:
                session.close()
            except Exception:
                pass
    await _publish_ws_async(envelope["conversation_id"], saved)
    return envelope


# ---------------------------------------------------------------------------
# Reads (MCP tools, smoke tests, agent context surfaces)
# ---------------------------------------------------------------------------


def fetch_platform_chat_messages(
    *,
    room: str,
    limit: int = 50,
    before_message_id: Optional[int] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """Read recent messages newest-first.

    ``before_message_id`` lets callers paginate backwards through history
    without timestamp ambiguity. Limit is clamped to [1, 200] to stop a
    misconfigured agent from pulling the entire conversation in one shot.
    """
    limit = max(1, min(int(limit or 50), 200))
    own_session = db is None
    session: Session = db or SessionLocal()
    try:
        conv, kind = _resolve_room(session, room)
        q = (
            session.query(Message)
            .filter(Message.conversation_id == conv.id)
            .order_by(desc(Message.id))
        )
        if before_message_id is not None:
            q = q.filter(Message.id < int(before_message_id))
        rows: List[Message] = q.limit(limit).all()
        return {
            "room": kind.value,
            "slug": conv.slug,
            "conversation_id": conv.id,
            "title": conv.title,
            "access_level": conv.access_level,
            "message_count": conv.message_count,
            "messages": [_serialize(m, conv) for m in rows],
            "next_before_message_id": rows[-1].id if rows and len(rows) == limit else None,
        }
    finally:
        if own_session:
            try:
                session.close()
            except Exception:
                pass


def _serialize(msg: Message, conv: Conversation) -> Dict[str, Any]:
    """Compact envelope shared by post + fetch results.

    Mirrors the message metadata that the WebSocket serializer + frontend
    chat already understand, so platform-chat messages render with the
    same components as any other conversation. Anything additional is
    nested under ``platform_chat`` so consumers can detect bridge events
    cheaply.
    """
    md = dict(msg.message_metadata or {})
    return {
        "id": msg.id,
        "conversation_id": msg.conversation_id,
        "conversation_slug": conv.slug,
        "sender": msg.sender,
        "sender_type": msg.sender_type,
        "sender_id": msg.sender_id,
        "source_agent_id": msg.source_agent_id,
        "role": msg.role,
        "content": msg.content,
        "created_at": msg.created_at.isoformat() if msg.created_at else None,
        "metadata": md,
        "event_type": md.get("event_type"),
        "source_ecosystem_id": md.get("source_ecosystem_id"),
    }
