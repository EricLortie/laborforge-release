"""Shared chat security gates used across chat entrypoints."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from modules.security import (
    SecurityAction,
    get_cached_security_config,
    get_deterministic_checker,
)


@dataclass
class ChatSecurityBlockedError(Exception):
    """Raised when a deterministic security gate blocks a message."""

    message: str


def run_tier0_gate(
    *,
    content: str,
    ecosystem_id: int,
    conversation_id: int,
    user_id: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Run deterministic Tier 0 security checks for chat message content.

    Returns metadata to attach to message context, or None when no issues were found.
    Raises ChatSecurityBlockedError when a message must be blocked.
    """
    security_config = get_cached_security_config(ecosystem_id)
    if not security_config.tier0_enabled:
        return None

    checker = get_deterministic_checker()
    result = checker.check(
        content=content,
        user_id=user_id,
        ecosystem_id=ecosystem_id,
        conversation_id=conversation_id,
    )
    if result.action == SecurityAction.BLOCK:
        raise ChatSecurityBlockedError(
            result.message or "Your message couldn't be processed. Please try rephrasing."
        )

    if result.issues:
        return result.to_dict()
    return None
