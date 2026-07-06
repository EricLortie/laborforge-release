"""Reference ambient-context contributor for the Curator.

Registers a hook at ``HookStage.BEFORE_LLM_CALL`` that surfaces freshly
generated, still-unconsumed Curator artifacts into the agent's system
prompt for the upcoming LLM call. After consumption the source curator
message is stamped with ``message_metadata.consumed_at`` so subsequent
calls don't re-emit the same context.

This is the first non-telemetry caller of the contribution-collecting
hook path. Other ambient agents (supervisor, integrity watch) can follow
the same pattern: open a session, read what's fresh for this
conversation, return a ``ContextContribution``, mark consumed.

Operator-tunable settings (read via cascading_config; no shipped
defaults — unset means uncapped):

- ``curator_ambient_max_messages_per_call`` (int) — max recent
  curator messages to read per LLM call. Unset → no limit (all
  unconsumed messages for the conversation are read; bounded in
  practice by what's been generated since the last call).
- ``curator_ambient_max_chars_per_artifact`` (int) — per-artifact
  body truncation in characters. Unset → no truncation.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from sqlalchemy.orm import attributes as orm_attributes

from modules.conversations.execution_hooks import (
    ContextContribution,
    ExecutionHookContext,
)
from modules.database import safe_session
from modules.models import Message
from modules.utils import safe_str, utcnow

logger = logging.getLogger(__name__)


_CURATOR_RESPONSE_TYPE = "CuratorContext:1.0"


def _coerce_positive_int(value, *, setting_name: str) -> Optional[int]:
    """Return ``value`` if it's a positive int, else ``None`` with a debug log.

    Cascading_config stores raw JSON values; a misconfigured string or
    negative number should fall back to ``None`` (uncapped) rather than
    crashing the contributor.
    """
    if value is None:
        return None
    if isinstance(value, bool):  # bool is a subclass of int — exclude
        return None
    if isinstance(value, int) and value > 0:
        return value
    logger.debug(
        "[CURATOR_AMBIENT] Ignoring non-positive-int value for %s: %r",
        setting_name,
        value,
    )
    return None


def _read_curator_caps(db, ecosystem_id: Optional[int]) -> tuple[Optional[int], Optional[int]]:
    """Read both curator caps from cascading_config; return ``(max_messages, max_chars)``.

    No shipped defaults — both can be ``None`` meaning uncapped.
    """
    if ecosystem_id is None:
        return None, None
    try:
        from modules.cascading_config import CascadingConfigManager

        cfg = CascadingConfigManager(db)
        raw_messages = cfg.get_setting(
            ecosystem_id, "curator_ambient_max_messages_per_call", None
        )
        raw_chars = cfg.get_setting(
            ecosystem_id, "curator_ambient_max_chars_per_artifact", None
        )
        return (
            _coerce_positive_int(raw_messages, setting_name="curator_ambient_max_messages_per_call"),
            _coerce_positive_int(raw_chars, setting_name="curator_ambient_max_chars_per_artifact"),
        )
    except Exception as exc:
        logger.debug(
            "[CURATOR_AMBIENT] Could not read curator caps from cascading_config: %s",
            exc,
        )
        return None, None


def _extract_artifact_text(artifact: dict) -> Optional[str]:
    """Best-effort extraction of a human-readable line from a structured
    curator artifact.

    Curator artifacts come in many shapes (definition, summary, memory,
    content_link, etc.); rather than enumerate every type we walk a small
    list of likely fields inside ``data`` and pick the first non-empty
    string. The artifact's ``title`` is rendered separately by the caller.
    """
    if not isinstance(artifact, dict):
        return None
    data = artifact.get("data") if isinstance(artifact.get("data"), dict) else {}
    # Ordered by usefulness for LLM context, roughly.
    candidate_keys = (
        "definition",
        "summary_preview",
        "content_preview",
        "memory_content",
        "description",
        "summary",
        "content",
        "citation",
        "last_message_preview",
        "action_description",
    )
    for key in candidate_keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    # Fallback: top-level content/description on the structured artifact.
    for key in ("content", "description"):
        value = artifact.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _render_artifact_block(
    artifact: dict, *, max_chars: Optional[int] = None
) -> Optional[str]:
    """Render one artifact as a bullet block.

    ``max_chars`` is the per-artifact body truncation cap (from
    ``curator_ambient_max_chars_per_artifact`` in cascading_config). When
    ``None``, no truncation is applied — the full artifact body is rendered.
    """
    title = safe_str(artifact.get("title")).strip()
    display_type = safe_str(artifact.get("display_type")).strip()
    body = _extract_artifact_text(artifact)
    if not title and not body:
        return None
    if max_chars is not None and body and len(body) > max_chars:
        body = body[: max_chars - 1].rstrip() + "…"
    heading_parts = [p for p in (title, f"({display_type})" if display_type else "") if p]
    heading = " ".join(heading_parts).strip()
    if heading and body:
        return f"- **{heading}** — {body}"
    if heading:
        return f"- **{heading}**"
    return f"- {body}"


def _is_unconsumed(message: Message) -> bool:
    meta = message.message_metadata or {}
    return not bool(isinstance(meta, dict) and meta.get("consumed_at"))


async def curator_context_contributor(
    context: ExecutionHookContext,
) -> Optional[ContextContribution]:
    """Read recent unconsumed curator artifacts for this conversation
    and emit them as ambient context for the upcoming LLM call.

    Caps come from cascading_config (see module docstring). When unset,
    no limits are applied.

    Returns ``None`` when the context lacks a conversation id, when no
    curator messages exist, or when none of the recent ones are still
    unconsumed.
    """
    conversation_id = context.conversation_id
    if conversation_id is None:
        return None

    rendered_blocks: List[str] = []
    consumed_message_ids: List[int] = []
    now_iso = utcnow().isoformat()

    try:
        with safe_session() as db:
            max_messages, max_chars_per_artifact = _read_curator_caps(
                db, context.ecosystem_id
            )

            query = (
                db.query(Message)
                .filter(
                    Message.conversation_id == int(conversation_id),
                    Message.response_type == _CURATOR_RESPONSE_TYPE,
                )
                .order_by(Message.created_at.desc())
            )
            if max_messages is not None:
                query = query.limit(max_messages)
            recent_curator_messages = query.all()

            unconsumed = [m for m in recent_curator_messages if _is_unconsumed(m)]
            if not unconsumed:
                return None

            for message in unconsumed:
                artifacts = message.artifacts if isinstance(message.artifacts, list) else []
                for artifact in artifacts:
                    block = _render_artifact_block(artifact, max_chars=max_chars_per_artifact)
                    if block:
                        rendered_blocks.append(block)

            if not rendered_blocks:
                # Stamp them consumed anyway — empty artifacts would
                # otherwise re-trigger the no-op render every call.
                for message in unconsumed:
                    metadata = dict(message.message_metadata or {})
                    metadata["consumed_at"] = now_iso
                    message.message_metadata = metadata
                    orm_attributes.flag_modified(message, "message_metadata")
                    consumed_message_ids.append(int(message.id))
                db.commit()
                logger.debug(
                    "[CURATOR_AMBIENT] No renderable artifacts; stamped %d curator "
                    "message(s) consumed for conversation %d",
                    len(consumed_message_ids),
                    conversation_id,
                )
                return None

            for message in unconsumed:
                metadata = dict(message.message_metadata or {})
                metadata["consumed_at"] = now_iso
                message.message_metadata = metadata
                orm_attributes.flag_modified(message, "message_metadata")
                consumed_message_ids.append(int(message.id))
            db.commit()
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug(
            "[CURATOR_AMBIENT] Failed to collect curator context for conv=%s: %s",
            conversation_id,
            exc,
        )
        return None

    content = "\n".join(rendered_blocks)
    # Priority intentionally not set: takes the ContextContribution default
    # (a sort-stability tiebreaker, not a relative-ordering claim). When
    # multiple contributors need explicit ordering, the operator configures
    # it — the framework does not ship an invented hierarchy.
    return ContextContribution(
        source="curator",
        content=content,
        metadata={"consumed_message_ids": consumed_message_ids},
    )
