"""
Factual conversation medium / visibility lines for agent prompts.

Neutral, machine-oriented facts (access class, share link state, room association).
No theatrical framing — ecosystems add tone in their own instructions.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


def build_conversation_medium_context(conversation: Any) -> str:
    """
    Build a short bullet list describing how this conversation is exposed and typed.

    Args:
        conversation: SQLAlchemy Conversation model instance (or compatible duck type).

    Returns:
        Non-empty string for the prompt, or "" if conversation is None / on error.
    """
    if conversation is None:
        return ""

    try:
        lines: list[str] = []

        ct = getattr(conversation, "conversation_type", None) or "user-agent"
        lines.append(f"- Conversation type: {ct}")

        al = getattr(conversation, "access_level", None) or "private"
        lines.append(f"- Access level: {al}")

        listed = getattr(conversation, "public_directory_listed", False)
        lines.append(f"- Listed in public conversation directory: {bool(listed)}")

        token_hash = getattr(conversation, "share_link_token_hash", None)
        lines.append(f"- Active share link token: {'yes' if token_hash else 'no'}")

        exp = getattr(conversation, "share_link_expires_at", None)
        if exp is not None:
            try:
                lines.append(f"- Share link expires at: {exp.isoformat() if hasattr(exp, 'isoformat') else exp}")
            except Exception:
                lines.append("- Share link expiration: set")

        pwd = getattr(conversation, "share_link_password_hash", None)
        lines.append(f"- Share link password protected: {'yes' if pwd else 'no'}")

        meta = getattr(conversation, "conversation_metadata", None) or {}
        if isinstance(meta, dict):
            from modules.conversations.social_rooms import get_room_slug

            room_slug = get_room_slug(meta)
            if room_slug:
                lines.append(f"- Social room slug: {room_slug}")

        return "\n".join(lines)
    except Exception as e:
        logger.warning("build_conversation_medium_context failed: %s", e)
        return ""
