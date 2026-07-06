"""Deterministic conversation-title helpers.

Conversations are created with a generic placeholder title
(``"Conversation with {agent.name}"``) that historically never improved — see
the chat-wrapper-gaps roadmap. These pure helpers derive a human-friendly title
from the first user message and decide whether an existing title is still a
system default that is safe to overwrite.

No LLM, no DB, no I/O — just string logic, so the behaviour is cheap,
deterministic, and unit-testable. An LLM-assisted upgrade is tracked as a
separate, config-gated follow-up (roadmap item 1.3) precisely because this layer
must stay free of the "never hardcode model names" / no-LLM-in-smoke concerns.
"""

from __future__ import annotations

import re
from typing import Optional

__all__ = ["derive_conversation_title", "is_default_title"]

# Titles the platform auto-assigns. While the current title matches one of these
# (case-insensitively, by prefix) we may replace it with a derived title. Once a
# real title is set — by auto-titling or by an explicit user rename — it no
# longer matches, so it is never clobbered.
_DEFAULT_TITLE_PREFIXES = (
    "conversation with ",
    "conversation #",
    "chat with agent ",
    "new conversation",
    "copy of ",
    "untitled",
)

# Default cap for a derived title. The Conversation.title column is wider; this
# is a UX cap so titles stay glanceable in lists and headers.
_MAX_TITLE_LEN = 60

_WHITESPACE_RE = re.compile(r"\s+")


def is_default_title(title: Optional[str]) -> bool:
    """Return True when *title* is empty or a platform-assigned placeholder.

    Used to gate auto-titling so we only overwrite titles the system itself
    generated — never an explicit title or a user rename.
    """
    if not title:
        return True
    normalized = title.strip().lower()
    if not normalized:
        return True
    return any(normalized.startswith(prefix) for prefix in _DEFAULT_TITLE_PREFIXES)


def derive_conversation_title(text: Optional[str], max_len: int = _MAX_TITLE_LEN) -> Optional[str]:
    """Derive a short title from the first user message *text*.

    Takes the first non-empty line, collapses internal whitespace, and trims to
    ``max_len`` on a word boundary (appending an ellipsis when truncated).
    Returns ``None`` when *text* has no usable content, so callers can leave the
    existing title untouched.
    """
    if not text:
        return None

    first_line = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            first_line = stripped
            break

    collapsed = _WHITESPACE_RE.sub(" ", first_line).strip()
    if not collapsed:
        return None

    if max_len <= 0 or len(collapsed) <= max_len:
        return collapsed

    # Trim to the last word boundary inside the budget; fall back to a hard cut
    # when the first word alone already exceeds it.
    truncated = collapsed[:max_len].rsplit(" ", 1)[0].strip()
    if not truncated:
        truncated = collapsed[:max_len].strip()
    return f"{truncated}…"
