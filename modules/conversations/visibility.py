"""Single source of truth: is a `Message` row a real exchange?

A real message represents an actual communication from a participant —
a user prompt, an agent reply, an explicit system notice with content.
Anything else is platform debris (LLM-failure markers from the
failure-intercept path, etc.) that exists in the DB as an audit trail
but does not represent something a person or agent said.

This module is the ONE place that defines that distinction. It is wired
into `modules/models/__init__.py:_register_conversation_counter_events`
so `Conversation.message_count` is the count of REAL messages — every
consumer (listings, card UIs, analytics) gets correct behavior for
free, without per-call filtering.

If you find yourself writing a parallel "is this message debris?" check
elsewhere in the codebase, call into this module instead. Add to it
here, do not duplicate it.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import and_, func, or_

if TYPE_CHECKING:
    from modules.models import Message


def is_real_message(msg: "Message") -> bool:
    """Python-side: does this Message row represent a real exchange?

    Mirror of :func:`real_message_filter`. The two MUST agree.
    """
    metadata = msg.message_metadata if isinstance(msg.message_metadata, dict) else {}
    if metadata.get("failure_intercepted"):
        return False
    content = msg.content
    return isinstance(content, str) and bool(content.strip())


def real_message_filter():
    """SQLAlchemy WHERE clause: messages that are real exchanges.

    Mirror of :func:`is_real_message`. The two MUST agree.

    Use in Message-table queries to do the visibility check server-side
    instead of pulling rows and filtering in Python.

    Note: ``Message.message_metadata`` is a ``JSON`` column (not JSONB),
    so we use Postgres' ``->>`` text-extract operator rather than
    ``astext`` (which is JSONB-only). The COALESCE handles rows where
    the column itself is NULL or the key is missing.
    """
    from modules.models import Message

    failure_flag = func.coalesce(
        Message.message_metadata.op("->>")("failure_intercepted"),
        "false",
    )
    return and_(
        Message.content.isnot(None),
        func.length(func.btrim(Message.content)) > 0,
        failure_flag != "true",
    )


# Title markers minted by the platform's own external-integration / dogfood
# harness (e.g. "[ext-int] Public Dogfood Conversation"). These are REAL,
# share-linked conversations — reachable by direct link so the round-trip test
# can verify them — but they must never clutter the *curated* public directory
# (`/discover/conversations` and the per-ecosystem/agent listings). The marker
# is matched case-insensitively at the start of the (trimmed) title.
INTERNAL_DIRECTORY_TITLE_PREFIXES: tuple[str, ...] = ("[ext-int]",)


def is_internal_directory_title(title: str | None) -> bool:
    """Python-side: is this title an internal integration/dogfood artifact that
    should be hidden from public directory listings?

    Mirror of :func:`exclude_internal_directory_titles`. The two MUST agree.
    """
    if not title:
        return False
    lowered = title.strip().lower()
    return any(lowered.startswith(prefix.lower()) for prefix in INTERNAL_DIRECTORY_TITLE_PREFIXES)


def exclude_internal_directory_titles():
    """SQLAlchemy WHERE clause: keep only conversations whose title is NOT an
    internal integration/dogfood artifact (NULL titles are kept — they are not
    artifacts and render as "Conversation #id").

    Mirror of :func:`is_internal_directory_title`. The two MUST agree. AND this
    into public-directory listing queries so test transcripts stay reachable by
    direct share link but never surface in the curated directory.

    Note: ``[`` is a literal in Postgres ILIKE (not a wildcard), so the
    bracketed marker matches as-is; ``btrim`` mirrors the Python ``.strip()``.
    """
    from modules.models import Conversation

    return and_(
        *(
            or_(
                Conversation.title.is_(None),
                func.btrim(Conversation.title).notilike(f"{prefix}%"),
            )
            for prefix in INTERNAL_DIRECTORY_TITLE_PREFIXES
        )
    )
