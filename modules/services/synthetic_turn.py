"""
Shared synthetic-turn helper.

Runs a single assistant-first turn through the normal ConversationGraphExecutor
without persisting a visible user message. Used by:

- VoiceOpeningService (live voice greetings)
- BugReportOpeningService (public bug-report intake)
- Any future "assistant speaks first" flow that needs a conversation-grounded
  opener

Idempotency is recorded in ``conversation.conversation_metadata[<key>]`` so
retries or double-invocations cannot produce duplicate openings.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Callable, Dict, Optional

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.models import Agent, Conversation, Message, User

logger = logging.getLogger(__name__)


def _get_state(conversation: Conversation, key: str) -> Dict[str, Any]:
    metadata = (
        conversation.conversation_metadata
        if isinstance(conversation.conversation_metadata, dict)
        else {}
    )
    state = metadata.get(key)
    return state if isinstance(state, dict) else {}


def already_completed(conversation: Conversation, idempotency_key: str) -> bool:
    """Return True if the named opening has already been recorded as complete."""
    state = _get_state(conversation, idempotency_key)
    return bool(state.get("completed_at") or state.get("message_id"))


def mark_state(
    db: Session,
    conversation: Conversation,
    *,
    idempotency_key: str,
    message_id: Optional[int],
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """Record completion of a synthetic opening for idempotency."""
    metadata = (
        dict(conversation.conversation_metadata)
        if isinstance(conversation.conversation_metadata, dict)
        else {}
    )
    state = {
        "message_id": message_id,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    if extra:
        state.update(extra)
    metadata[idempotency_key] = state
    conversation.conversation_metadata = metadata
    flag_modified(conversation, "conversation_metadata")
    db.commit()


async def run_synthetic_user_turn(
    *,
    db: Session,
    conversation: Conversation,
    agent: Agent,
    user: Optional[User],
    internal_user_content: str,
    metadata: Optional[Dict[str, Any]] = None,
    idempotency_key: Optional[str] = None,
    chunk_sink: Optional[Callable[[Dict[str, Any]], Any]] = None,
) -> Optional[Message]:
    """
    Execute a single conversation turn with a synthetic (non-persisted) user
    message and return the resulting assistant Message.

    Args:
        db: Active SQLAlchemy session.
        conversation: Conversation to run the turn in (must be committed).
        agent: Target agent (agent_override for the executor).
        user: Optional authenticated user; None for guests.
        internal_user_content: The prompt the assistant should respond to.
            This is passed to ``execute_turn`` but not persisted as a user
            message. Callers should build this from structured metadata,
            not raw user input.
        metadata: Extra metadata to attach to the executor call.
        idempotency_key: If set, short-circuit if already completed and
            record completion on success. If None, caller handles state.
        chunk_sink: Optional async-compatible callable invoked for each
            streamed chunk (used by SSE endpoints).

    Returns:
        The assistant Message that was persisted, or None if the executor
        produced nothing (e.g. provider failure; caller should fall back).
    """
    if idempotency_key and already_completed(conversation, idempotency_key):
        logger.debug(
            "Synthetic turn short-circuit: %s already completed on conversation %s",
            idempotency_key,
            conversation.id,
        )
        return None

    # Local import to avoid import cycles between services and conversations.
    from modules.conversations.graph_executor import ConversationGraphExecutor

    executor = ConversationGraphExecutor(db)
    started_at = datetime.now(timezone.utc)

    effective_metadata: Dict[str, Any] = {
        "synthetic_turn": True,
    }
    if idempotency_key:
        effective_metadata["synthetic_turn_key"] = idempotency_key
    if metadata:
        effective_metadata.update(metadata)

    try:
        async for chunk in executor.execute_turn(
            conversation=conversation,
            user_message=internal_user_content,
            user=user,
            metadata=effective_metadata,
            persist_user_message=False,
            agent_override=agent,
        ):
            if chunk_sink is not None:
                try:
                    result = chunk_sink(chunk)
                    if hasattr(result, "__await__"):
                        await result
                except Exception as sink_err:  # noqa: BLE001
                    logger.warning(
                        "synthetic_turn chunk_sink raised (ignored): %s", sink_err
                    )
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "Synthetic turn execution failed (conversation=%s, key=%s): %s",
            conversation.id,
            idempotency_key,
            e,
        )
        return None

    # Find the assistant message that was just persisted.
    message = (
        db.query(Message)
        .filter(
            Message.conversation_id == conversation.id,
            Message.role == "assistant",
            Message.created_at >= started_at,
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .first()
    )

    if message and idempotency_key:
        mark_state(
            db,
            conversation,
            idempotency_key=idempotency_key,
            message_id=message.id,
        )

    return message


__all__ = [
    "run_synthetic_user_turn",
    "already_completed",
    "mark_state",
]
