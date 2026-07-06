"""
SSE stream event type constants for conversation streaming.

Single source of truth for the `type` field on every chunk emitted by
ConversationGraphExecutor, ExternalAgentRouter, and related producers.
Mirrored by frontend/src/types/streamEvents.ts.

Background: event producers historically used ad-hoc string literals
(`"message"`, `"content"`, `"token"`, etc.), leading to inconsistencies
across the internal LangGraph path and the external-agent path. These
constants normalize the vocabulary. When adding new event types, add
them here FIRST and keep producers/consumers aligned.
"""
from __future__ import annotations

from typing import Final


# ---------------------------------------------------------------------------
# Content delta events (frontend accumulates into the streaming message)
# ---------------------------------------------------------------------------
# Canonical name for incremental text chunks. The internal graph path has
# always used this; the external-agent path used TOKEN_LEGACY.
MESSAGE: Final[str] = "message"

# Legacy alias for MESSAGE, historically emitted by ExternalAgentRouter.
# Kept as a string literal so the frontend can be taught to drop its
# dual-path handler one release after backend producers stop emitting it.
CONTENT_LEGACY: Final[str] = "content"

# Per-token delta (tool models, some providers). Same content semantics as
# MESSAGE but often emitted without is_delta metadata.
TOKEN: Final[str] = "token"


# ---------------------------------------------------------------------------
# Lifecycle events
# ---------------------------------------------------------------------------
# Emitted once at the end of a successful turn with the persisted message id.
STREAMING_COMPLETE: Final[str] = "streaming_complete"

# Legacy end-of-stream marker. Frontend handles it as a fallback when
# STREAMING_COMPLETE is missing.
END: Final[str] = "end"

# Emitted when a session has been terminated (timeout, max_turns, etc.).
SESSION_ENDED: Final[str] = "session_ended"

# Fatal error during streaming. Terminates the turn.
ERROR: Final[str] = "error"

# Transient inline artifact emitted DURING a turn (not attached to a persisted
# message). The frontend renders it in the pending/"Thinking…" area and clears
# it once real content arrives or the turn ends. First use: the LLM
# queue-status status_brief (see modules/conversations/queue_status.py). Carry
# the artifact under the `artifact` key and set `transient: true`.
ARTIFACT: Final[str] = "artifact"


# ---------------------------------------------------------------------------
# Auxiliary events (metadata, not content)
# ---------------------------------------------------------------------------
REASONING: Final[str] = "reasoning"
RAW_RESPONSE: Final[str] = "raw_response"
DEBUG_CONTEXT: Final[str] = "debug_context"
ROUTING_METADATA: Final[str] = "routing_metadata"


# ---------------------------------------------------------------------------
# Tool lifecycle events
# ---------------------------------------------------------------------------
TOOL_EXECUTING: Final[str] = "tool_executing"
TOOL_USAGE_DETAILS: Final[str] = "tool_usage_details"
TOOL_USAGE: Final[str] = "tool_usage"


# ---------------------------------------------------------------------------
# Multi-agent / external-agent specific events
# ---------------------------------------------------------------------------
EXTERNAL_AGENT_START: Final[str] = "external_agent_start"
USER_MESSAGE_PERSISTED: Final[str] = "user_message_persisted"


# ---------------------------------------------------------------------------
# Security / audit events
# ---------------------------------------------------------------------------
AUDIT_STATUS: Final[str] = "audit_status"


# ---------------------------------------------------------------------------
# Rate-limit / quota events (typed error variants)
# ---------------------------------------------------------------------------
RATE_LIMITED: Final[str] = "rate_limited"
QUOTA_EXHAUSTED: Final[str] = "quota_exhausted"


# ---------------------------------------------------------------------------
# Live agent view events (watchable viewport — see
# docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md)
# ---------------------------------------------------------------------------
# A single still from the agent's viewport (browser/computer). The payload
# carries a frame *reference* (URL/blob id), not inline image bytes, so the
# hot path stays cheap. The frontend renders the latest frame in a
# `live_viewport` artifact; the producer and other channels subscribe via the
# activity bus.
VIEWPORT_FRAME: Final[str] = "viewport_frame"

# A discrete agent action with optional spatial metadata (coords/element) so
# the viewport can overlay a cursor/highlight. Distinct from TOOL_EXECUTING,
# which is tool-call scoped and carries no coordinates.
AGENT_ACTION: Final[str] = "agent_action"

# Coarse agent state for watcher cues (working / blocked / waiting / done).
AGENT_STATE: Final[str] = "agent_state"

# Producer -> human ask, routed per channel (confirm / takeover / choice).
INTERACTION_REQUEST: Final[str] = "interaction_request"


# Aggregate for validation helpers / docs.
ALL_CONTENT_EVENTS: Final[frozenset[str]] = frozenset({MESSAGE, CONTENT_LEGACY, TOKEN})
ALL_LIFECYCLE_EVENTS: Final[frozenset[str]] = frozenset(
    {STREAMING_COMPLETE, END, SESSION_ENDED, ERROR}
)
ALL_LIVE_VIEW_EVENTS: Final[frozenset[str]] = frozenset(
    {VIEWPORT_FRAME, AGENT_ACTION, AGENT_STATE, INTERACTION_REQUEST}
)
