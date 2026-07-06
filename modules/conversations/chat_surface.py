"""Shared defaults for surfaces that drive ``ConversationGraphExecutor.execute_turn``.

``execute_turn`` is the single canonical entry point for every agent
chat turn in the platform (31 unique call sites in HTTP, A2A, MCP,
voice/video, inbound channels, schedulers — see the audit report in the
chat-consolidation plan). But the wrappers AROUND that call diverged
per surface:

  - Authenticated streaming (``api/conversations.py:5002``) sets a
    1200s server stream timeout but doesn't tag ``activity_category``
    or a canonical telemetry surface.
  - Public streaming (``api/public/chat.py:485``) tags
    ``activity_category="interactive_chat"`` (so guest turns aren't
    reclassified as ``autonomous_tasks``) but has no stream timeout.
  - A2A's ``send_message`` and the MCP collaboration path pass
    ``user=None`` and ad-hoc metadata; ``activity_category`` is unset,
    so the classifier picks ``autonomous_tasks`` by default.
  - Internal workflow / scheduler / inbound paths each set their own
    ad-hoc metadata.

This module centralises the small set of defaults that should be the
same across every surface, so the only thing per-call site is the
surface-identifying tag.

Usage::

    from modules.conversations.chat_surface import (
        ChatSurface,
        STREAM_TIMEOUT_S,
        default_turn_metadata,
    )

    metadata = default_turn_metadata(
        ChatSurface.PUBLIC_STREAMED,
        # caller's existing metadata, will be merged below the defaults
        extra={"is_a2a": True, ...},
    )
    async for chunk in executor.execute_turn(
        conversation=conv,
        user_message=msg,
        user=user,
        metadata=metadata,
    ):
        ...

The helper deliberately does NOT replace the wrappers — each surface
still owns its own auth, lifecycle gates, and SSE framing. It only
fills in the small set of fields that every surface needs and
historically diverged on.
"""

from __future__ import annotations

import enum
from typing import Any, Dict, Optional


# ----------------------------------------------------------------------------
# Constants — single source of truth for the per-surface defaults that
# previously diverged.
# ----------------------------------------------------------------------------

# Server-side ceiling on how long a single SSE chat stream can hold the
# connection. The authenticated streaming endpoint set this to 1200s
# but the public streaming endpoint had no equivalent — a long-running
# guest turn could pin a worker indefinitely. Both should use the same
# ceiling.
STREAM_TIMEOUT_S: int = 1200


class ChatSurface(str, enum.Enum):
    """Canonical taxonomy of chat surfaces. Used as the
    ``metadata.telemetry.surface`` tag on every cost / log / event row
    produced by the turn so an operator can pivot by surface in
    reporting.
    """

    # HTTP-driven turns
    AUTH_STREAMED = "auth_streamed"
    AUTH_BUFFERED = "auth_buffered"
    PUBLIC_STREAMED = "public_streamed"

    # Protocol-driven turns
    A2A_SENDMESSAGE = "a2a_sendmessage"
    A2A_SENDMESSAGE_STREAMING = "a2a_sendmessage_streaming"

    # In-platform invokers
    MCP_INVOKE_AGENT = "mcp_invoke_agent"
    INTERNAL_WORKFLOW = "internal_workflow"
    SCHEDULED_AUTONOMY = "scheduled_autonomy"
    INBOUND_EMAIL = "inbound_email"
    INBOUND_SMS = "inbound_sms"
    INBOUND_MESSAGING = "inbound_messaging"
    VOICE_WS = "voice_ws"
    VIDEO_WS = "video_ws"
    SUB_AGENT = "sub_agent"
    MULTI_AGENT = "multi_agent"
    AGENT_MENTION = "agent_mention"
    CURATOR_BACKGROUND = "curator_background"
    SYNTHETIC_TURN = "synthetic_turn"


# Surfaces that represent a human-driven interactive chat — the cost
# classifier should NOT reclassify these as autonomous_tasks even when
# user=None (e.g. guest sessions, voice). Synthetic and background
# surfaces stay as autonomous by default.
_INTERACTIVE_SURFACES: frozenset = frozenset({
    ChatSurface.AUTH_STREAMED,
    ChatSurface.AUTH_BUFFERED,
    ChatSurface.PUBLIC_STREAMED,
    ChatSurface.VOICE_WS,
    ChatSurface.VIDEO_WS,
    ChatSurface.INBOUND_EMAIL,
    ChatSurface.INBOUND_SMS,
    ChatSurface.INBOUND_MESSAGING,
    # A2A is treated as interactive when a remote AGENT is driving the
    # turn in real-time (analogous to a chat call). The blocking and
    # streaming variants are both classified the same way.
    ChatSurface.A2A_SENDMESSAGE,
    ChatSurface.A2A_SENDMESSAGE_STREAMING,
    # MCP invoke_agent and multi-agent orchestrators are agent-to-agent
    # but synchronous and in-band — counted as interactive for cost
    # classification.
    ChatSurface.MCP_INVOKE_AGENT,
    ChatSurface.SUB_AGENT,
    ChatSurface.MULTI_AGENT,
    ChatSurface.AGENT_MENTION,
})


def default_activity_category(surface: ChatSurface) -> str:
    """Return the ``activity_category`` tag a turn should carry by default.

    The cost classifier reads this from the turn metadata. Interactive
    surfaces map to ``interactive_chat``; everything else to
    ``autonomous_tasks``. Callers can override by passing
    ``extra={"activity_category": "..."}`` to :func:`default_turn_metadata`.
    """
    return "interactive_chat" if surface in _INTERACTIVE_SURFACES else "autonomous_tasks"


def default_turn_metadata(
    surface: ChatSurface,
    *,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build the per-turn metadata dict every wrapper should pass.

    The returned dict carries:
      - ``activity_category`` — set from :func:`default_activity_category`
        so the cost classifier doesn't have to guess based on ``user``
        being None.
      - ``telemetry.surface`` — the canonical surface tag so an operator
        can pivot reports / metrics / logs by surface.

    Caller-supplied ``extra`` is merged on top. Caller wins on every
    conflicting key — this helper only fills DEFAULTS. The merged
    result is a fresh dict; callers can safely mutate it further.
    """
    base: Dict[str, Any] = {
        "activity_category": default_activity_category(surface),
        "telemetry": {"surface": surface.value},
    }
    if not extra:
        return base

    merged = dict(base)
    for k, v in extra.items():
        if k == "telemetry" and isinstance(v, dict):
            merged_telemetry = dict(base["telemetry"])
            merged_telemetry.update(v)
            merged["telemetry"] = merged_telemetry
        else:
            merged[k] = v
    return merged
