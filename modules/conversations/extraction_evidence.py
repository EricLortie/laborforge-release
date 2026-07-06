"""Shared evidence filters for memory and ontology extraction."""

from __future__ import annotations

import re
from typing import Iterable, Optional


_BOILERPLATE_PATTERNS = (
    "[ERROR]",
    "Response contract:",
    "Generate your response to this social room conversation.",
    "Available tools",
    "Tool availability",
    "You are a memory extraction system",
    "Extract entities and relationships",
    "must never return empty response",
    "Legacy governed social response task skipped",
)
_DEFAULT_MAX_STRUCTURED_DUMP_CHARS = 8000


def _extraction_config() -> dict:
    try:
        from modules.seeding.seed_contracts import get_active_seed_contract

        return get_active_seed_contract().extraction_config()
    except Exception:
        return {}


def _boilerplate_patterns() -> tuple[str, ...]:
    config = _extraction_config()
    patterns = config.get("boilerplate_patterns")
    if isinstance(patterns, list):
        configured = tuple(str(pattern) for pattern in patterns if str(pattern))
        if configured:
            return configured
    return _BOILERPLATE_PATTERNS


def _max_structured_dump_chars() -> int:
    config = _extraction_config()
    try:
        return int(config.get("max_structured_dump_chars") or _DEFAULT_MAX_STRUCTURED_DUMP_CHARS)
    except Exception:
        return _DEFAULT_MAX_STRUCTURED_DUMP_CHARS


def is_extraction_eligible_message(message: object) -> bool:
    """Return True when a message is real conversational evidence."""
    content = str(getattr(message, "content", "") or "").strip()
    if not content:
        return False

    role = str(getattr(message, "role", "") or "").lower()
    sender_type = str(getattr(message, "sender_type", "") or "").lower()
    sender = str(getattr(message, "sender", "") or "").lower()

    if role == "system" or sender_type == "system" or sender == "system":
        return False
    if content.startswith("[ERROR]"):
        return False
    if any(pattern.lower() in content.lower() for pattern in _boilerplate_patterns()):
        return False
    # Prompt or provider dumps tend to contain machine-readable blocks far larger
    # than normal conversational turns. Keep the threshold conservative.
    if len(content) > _max_structured_dump_chars() and ("{" in content and "}" in content and "tool" in content.lower()):
        return False
    return True


def filter_extraction_messages(messages: Iterable[object]) -> list[object]:
    """Filter a message iterable to source-grounded extraction candidates."""
    return [message for message in messages if is_extraction_eligible_message(message)]


def find_best_source_message_id(memory_text: str, messages: Iterable[object]) -> Optional[int]:
    """Best-effort provenance: attach the source message with highest token overlap."""
    memory_tokens = set(re.findall(r"[a-z0-9]{4,}", (memory_text or "").lower()))
    if not memory_tokens:
        return None

    best_id: Optional[int] = None
    best_score = 0
    for message in messages:
        content = str(getattr(message, "content", "") or "")
        message_tokens = set(re.findall(r"[a-z0-9]{4,}", content.lower()))
        if not message_tokens:
            continue
        score = len(memory_tokens & message_tokens)
        if score > best_score:
            best_score = score
            best_id = getattr(message, "id", None)

    return int(best_id) if best_id is not None and best_score > 0 else None
