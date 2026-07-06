"""
Presentation channels — the deterministic, fail-closed policy gate for the
live agent view's multi-channel fan-out.

A *channel* is an ``output x audience x policy`` tuple: the curated stream one
audience (operator / end-user / public / audit / supervising agent) is allowed
to see. The producer agent *proposes* an edit; **this gate enforces what each
channel may actually contain** — redaction and visibility are decided here,
deterministically and below any generative step, so a buggy or hallucinating
producer can never leak (e.g.) a password screenshot to the public channel.

Design contract:
- **Fail-closed.** An event is suppressed unless its type is explicitly
  allowed for the channel. Unknown audiences get the empty (sees-nothing)
  policy. Malformed input returns None rather than raising.
- **Pure.** No I/O, no DB, no LLM. Trivially unit-testable; this is intentional
  (the security boundary must not depend on a model's judgement).
- Pairs with the RLS-style tenant isolation already used elsewhere — this gate
  is the *content* projection; tenant scoping (ecosystem_id) is enforced
  separately and is never relaxed here.

See docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md (sec. 3.5 / 6).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import Any, Dict, FrozenSet, List, Optional

from modules.conversations import stream_events

logger = logging.getLogger(__name__)

# Audiences a channel can serve.
AUDIENCE_OPERATOR = "operator"
AUDIENCE_END_USER = "end_user"
AUDIENCE_PUBLIC = "public"
AUDIENCE_AUDIT = "audit"
AUDIENCE_AGENT = "agent"

# Surfaces a channel can render to.
SURFACE_CHAT_ARTIFACT = "chat_artifact"
SURFACE_DISCOVER = "discover"
SURFACE_AUDIT_LOG = "audit_log"
SURFACE_AGENT_SUBSCRIBER = "agent_subscriber"

# Fields stripped from tool events when a channel is not allowed internals.
_TOOL_INTERNAL_FIELDS: FrozenSet[str] = frozenset(
    {"tool_input", "tool_output", "error_message", "arguments", "result"}
)
_TOOL_EVENT_TYPES: FrozenSet[str] = frozenset(
    {
        stream_events.TOOL_USAGE,
        stream_events.TOOL_USAGE_DETAILS,
        stream_events.TOOL_EXECUTING,
    }
)


@dataclass(frozen=True)
class ChannelPolicy:
    """What a channel is permitted to receive. Everything defaults to the most
    restrictive value, so an under-specified policy fails closed."""

    allowed_event_types: FrozenSet[str] = frozenset()
    allow_frames: bool = False
    allow_sensitive_frames: bool = False
    allow_tool_internals: bool = False
    allow_reasoning: bool = False
    drop_fields: FrozenSet[str] = frozenset()


@dataclass(frozen=True)
class Channel:
    channel_id: str
    audience: str
    surface: str
    policy: ChannelPolicy = field(default_factory=ChannelPolicy)


# The empty, sees-nothing policy used for unknown audiences (fail-closed).
EMPTY_POLICY = ChannelPolicy()


def apply_channel_policy(event: Dict[str, Any], channel: Channel) -> Optional[Dict[str, Any]]:
    """Project a raw activity event for a channel.

    Returns the (possibly redacted) event the channel may see, or ``None`` if
    the event is fully suppressed for this channel. Never raises.
    """
    try:
        if not isinstance(event, dict):
            return None
        etype = event.get("type")
        policy = channel.policy or EMPTY_POLICY

        # Fail-closed: only explicitly allowed event types pass.
        if not etype or etype not in policy.allowed_event_types:
            return None

        # Pixel gating — frames require allow_frames; sensitive frames require
        # the stronger allow_sensitive_frames (operator-grade).
        if etype == stream_events.VIEWPORT_FRAME:
            if not policy.allow_frames:
                return None
            if event.get("sensitive") and not policy.allow_sensitive_frames:
                return None

        # Reasoning gating.
        if etype == stream_events.REASONING and not policy.allow_reasoning:
            return None

        redacted = dict(event)

        # Tool internals (inputs/outputs) stripped unless allowed.
        if etype in _TOOL_EVENT_TYPES and not policy.allow_tool_internals:
            for f in _TOOL_INTERNAL_FIELDS:
                redacted.pop(f, None)

        # Generic per-channel field drops.
        for f in policy.drop_fields:
            redacted.pop(f, None)

        return redacted
    except Exception as e:  # pragma: no cover - the gate must never raise
        logger.debug("apply_channel_policy failed (suppressing event): %s", e)
        return None


def project_to_channels(
    event: Dict[str, Any], channels: List[Channel]
) -> Dict[str, Dict[str, Any]]:
    """Apply the gate to every channel, returning ``{channel_id: redacted}``
    for the channels that may see the event (suppressed channels omitted)."""
    out: Dict[str, Dict[str, Any]] = {}
    for ch in channels:
        projected = apply_channel_policy(event, ch)
        if projected is not None:
            out[ch.channel_id] = projected
    return out


# ---------------------------------------------------------------------------
# Predefined channel templates (sane, fail-closed defaults)
# ---------------------------------------------------------------------------

_NARRATION_EVENTS = frozenset(
    {
        stream_events.MESSAGE,
        stream_events.AGENT_ACTION,
        stream_events.AGENT_STATE,
        stream_events.INTERACTION_REQUEST,
        stream_events.STREAMING_COMPLETE,
        stream_events.ERROR,
    }
)


def operator_channel(session_id: str, channel_id: Optional[str] = None) -> Channel:
    """Full firehose — everything, including sensitive frames and tool internals."""
    policy = ChannelPolicy(
        allowed_event_types=frozenset(
            _NARRATION_EVENTS
            | _TOOL_EVENT_TYPES
            | {stream_events.VIEWPORT_FRAME, stream_events.REASONING, stream_events.RAW_RESPONSE}
        ),
        allow_frames=True,
        allow_sensitive_frames=True,
        allow_tool_internals=True,
        allow_reasoning=True,
    )
    return Channel(channel_id or f"{session_id}:operator", AUDIENCE_OPERATOR, SURFACE_CHAT_ARTIFACT, policy)


def end_user_channel(session_id: str, channel_id: Optional[str] = None) -> Channel:
    """Narration + non-sensitive frames; no reasoning, no tool internals."""
    policy = ChannelPolicy(
        allowed_event_types=frozenset(_NARRATION_EVENTS | {stream_events.VIEWPORT_FRAME}),
        allow_frames=True,
        allow_sensitive_frames=False,
        allow_tool_internals=False,
        allow_reasoning=False,
    )
    return Channel(channel_id or f"{session_id}:end_user", AUDIENCE_END_USER, SURFACE_CHAT_ARTIFACT, policy)


def public_channel(session_id: str, channel_id: Optional[str] = None) -> Channel:
    """High-level narration only — no pixels, no internals, no reasoning."""
    policy = ChannelPolicy(
        allowed_event_types=frozenset(
            {stream_events.AGENT_ACTION, stream_events.AGENT_STATE, stream_events.MESSAGE}
        ),
        allow_frames=False,
        allow_sensitive_frames=False,
        allow_tool_internals=False,
        allow_reasoning=False,
    )
    return Channel(channel_id or f"{session_id}:public", AUDIENCE_PUBLIC, SURFACE_DISCOVER, policy)


def audit_channel(session_id: str, channel_id: Optional[str] = None) -> Channel:
    """Structured record — tool internals + reasoning kept, but no pixels."""
    policy = ChannelPolicy(
        allowed_event_types=frozenset(
            {
                stream_events.AGENT_ACTION,
                stream_events.AGENT_STATE,
                stream_events.REASONING,
                stream_events.INTERACTION_REQUEST,
                stream_events.ERROR,
                stream_events.STREAMING_COMPLETE,
            }
            | _TOOL_EVENT_TYPES
        ),
        allow_frames=False,
        allow_sensitive_frames=False,
        allow_tool_internals=True,
        allow_reasoning=True,
    )
    return Channel(channel_id or f"{session_id}:audit", AUDIENCE_AUDIT, SURFACE_AUDIT_LOG, policy)


def with_dropped_fields(channel: Channel, fields: FrozenSet[str]) -> Channel:
    """Return a copy of ``channel`` that additionally drops ``fields``."""
    new_policy = replace(channel.policy, drop_fields=frozenset(channel.policy.drop_fields | fields))
    return replace(channel, policy=new_policy)
