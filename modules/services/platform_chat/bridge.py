"""
MonitoringEventBus → platform chat bridge.

Subscribes once per process to the in-memory event bus and re-publishes
a curated subset as messages on the platform chat rooms. Two routing
tiers:

  - **Public room:** lifecycle + milestone events that are useful to see
    across the platform. Workflow completions, ecosystem onboarding,
    skill/model updates, social activity. Avoid fine-grained chatter
    (AGENT_INVOKED, COST_ACCRUED) — that traffic is for the timeline,
    not the chat.

  - **Private room:** operator-grade signals. Failures, degradations,
    quota breaches, security findings, comms permanent failures.

Both tiers run through a per-event-class rolling rate limiter so a noisy
source can't flood a room. The limiter coalesces bursts: when N events
of the same class arrive within the window, the bridge posts one summary
("3 workflow failures in the last 30s") instead of N separate messages.

The bridge is a singleton per process. ``start_platform_chat_bridge()``
is idempotent — wired into both FastAPI startup and the Celery worker
init signal so events emitted in either process surface to operators.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from modules.monitoring.event_bus import (
    MonitoringEvent,
    MonitoringEventType,
    event_bus,
)

logger = logging.getLogger(__name__)

# Stable subscriber id. Re-subscribing replaces the old slot, so calling
# start_platform_chat_bridge() multiple times is safe.
_SUBSCRIBER_ID = "platform_chat_bridge"

# Event-class rate limit window. If more than _MAX_BURST events of the
# same class fire within _WINDOW_SECONDS, the bridge coalesces them into
# a single summary message and suppresses the rest until the window
# rolls.
_WINDOW_SECONDS = 30.0
_MAX_BURST = 3

# Per-process state
_running: bool = False
_burst_state: Dict[str, "_BurstState"] = {}
_state_lock: Optional[asyncio.Lock] = None


@dataclass
class _BurstState:
    """Rolling window of recent post timestamps for one event class."""

    window_start: float = 0.0
    count: int = 0
    suppressed: int = 0
    suppressed_examples: List[str] = field(default_factory=list)


def _get_state_lock() -> asyncio.Lock:
    """Lazily-bound asyncio.Lock matching the current event loop.

    Mirrors the pattern in MonitoringEventBus._get_async_lock — Celery
    workers can call asyncio.run() per task, so a singleton lock would
    be bound to a dead loop.
    """
    global _state_lock
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError as e:
        raise RuntimeError(
            "platform_chat bridge must be called from a running event loop"
        ) from e
    if _state_lock is None or getattr(_state_lock, "_bound_loop", None) is not loop:
        _state_lock = asyncio.Lock()
        # Tag the lock with its loop so we can detect rebinding cheaply.
        setattr(_state_lock, "_bound_loop", loop)
    return _state_lock


# ---------------------------------------------------------------------------
# Routing — which events go where, and how to render them.
# ---------------------------------------------------------------------------


# A formatter takes (event) and returns (content, extra_metadata). Returning
# None means "don't post" (the formatter decided this specific event isn't
# worth a message — e.g., a heartbeat with no payload).
Formatter = Callable[[MonitoringEvent], Optional[Tuple[str, Dict[str, Any]]]]


def _fmt_workflow_completed(ev: MonitoringEvent) -> Optional[Tuple[str, Dict[str, Any]]]:
    d = ev.data or {}
    # Deterministic, 0-token plumbing workflows (e.g. incident_update comms) run
    # in huge volume when a degradation flaps — they carry no human-facing signal
    # and flooded the Public Square with thousands of "completed" lines. Suppress
    # them; keep completions that actually did LLM work (real deliverables). The
    # full record still lives in workflow execution history for operators.
    if not (d.get("total_input_tokens") or d.get("total_output_tokens")):
        return None
    parts = [f"Workflow {d.get('workflow_id', '?')} completed"]
    if d.get("execution_id"):
        parts.append(f"(execution {d['execution_id']})")
    if ev.ecosystem_id:
        parts.append(f"in ecosystem {ev.ecosystem_id}")
    return " ".join(parts), {"workflow_id": d.get("workflow_id"), "execution_id": d.get("execution_id")}


def _fmt_workflow_failed(ev: MonitoringEvent) -> Tuple[str, Dict[str, Any]]:
    d = ev.data or {}
    msg = d.get("error") or d.get("message") or "no error message"
    head = (
        "Workflow node failed"
        if ev.event_type == MonitoringEventType.WORKFLOW_NODE_FAILED
        else "Workflow failed"
    )
    parts = [
        f"{head}: workflow {d.get('workflow_id', '?')}",
        f"execution {d.get('execution_id', '?')}",
    ]
    if ev.ecosystem_id:
        parts.append(f"ecosystem {ev.ecosystem_id}")
    return " — ".join(parts) + f"\n> {str(msg)[:600]}", {
        "workflow_id": d.get("workflow_id"),
        "execution_id": d.get("execution_id"),
    }


def _fmt_agent_error(ev: MonitoringEvent) -> Tuple[str, Dict[str, Any]]:
    d = ev.data or {}
    msg = d.get("error") or d.get("message") or "agent error"
    return (
        f"Agent error: agent {ev.agent_id} in ecosystem {ev.ecosystem_id}\n"
        f"> {str(msg)[:600]}",
        {},
    )


def _fmt_tool_failed(ev: MonitoringEvent) -> Tuple[str, Dict[str, Any]]:
    d = ev.data or {}
    return (
        f"Tool failed: {d.get('tool_name', '?')} "
        f"(agent {ev.agent_id}, ecosystem {ev.ecosystem_id})\n"
        f"> {str(d.get('error') or d.get('message') or 'no message')[:600]}",
        {"tool_name": d.get("tool_name")},
    )


def _fmt_quota_exceeded(ev: MonitoringEvent) -> Tuple[str, Dict[str, Any]]:
    d = ev.data or {}
    return (
        f"Quota exceeded in ecosystem {ev.ecosystem_id}: "
        f"{d.get('quota_kind') or d.get('resource') or 'unknown'} "
        f"({d.get('current')}/{d.get('limit')})",
        {},
    )


def _fmt_quota_warning(ev: MonitoringEvent) -> Tuple[str, Dict[str, Any]]:
    d = ev.data or {}
    return (
        f"Quota warning in ecosystem {ev.ecosystem_id}: "
        f"{d.get('quota_kind') or d.get('resource') or 'unknown'} "
        f"approaching limit ({d.get('current')}/{d.get('limit')})",
        {},
    )


def _fmt_comms_failure(ev: MonitoringEvent) -> Tuple[str, Dict[str, Any]]:
    d = ev.data or {}
    name = ev.event_type.value.replace("_", " ")
    return (
        f"External comms — {name}: provider={d.get('provider')}, "
        f"channel={d.get('channel')}, ecosystem={ev.ecosystem_id}",
        {"provider": d.get("provider"), "channel": d.get("channel")},
    )


def _fmt_security_event(ev: MonitoringEvent) -> Tuple[str, Dict[str, Any]]:
    d = ev.data or {}
    name = ev.event_type.value.replace("_", " ")
    return (
        f"Security: {name}\n"
        f"> finding={d.get('finding') or d.get('rule') or '?'}, "
        f"severity={d.get('severity', '?')}, ecosystem={ev.ecosystem_id}",
        {"severity": d.get("severity")},
    )


def _fmt_log_error(ev: MonitoringEvent) -> Tuple[str, Dict[str, Any]]:
    d = ev.data or {}
    name = ev.event_type.value.replace("_", " ")
    return (
        f"{name}: {str(d.get('message') or d.get('error') or 'no message')[:600]}\n"
        f"> logger={d.get('logger', '?')}, category={d.get('category', '?')}, "
        f"ecosystem={ev.ecosystem_id}",
        {"logger": d.get("logger"), "category": d.get("category")},
    )


def _fmt_skill_event(ev: MonitoringEvent) -> Tuple[str, Dict[str, Any]]:
    d = ev.data or {}
    name = ev.event_type.value.replace("_", " ")
    return (
        f"Skill {name}: skill_id={d.get('skill_id')}, agent={ev.agent_id}, "
        f"ecosystem={ev.ecosystem_id}",
        {"skill_id": d.get("skill_id")},
    )


def _fmt_model_pricing(ev: MonitoringEvent) -> Tuple[str, Dict[str, Any]]:
    d = ev.data or {}
    return (
        f"Model pricing updated: {d.get('provider')}/{d.get('model_name')}",
        {"provider": d.get("provider"), "model_name": d.get("model_name")},
    )


def _fmt_social_post(ev: MonitoringEvent) -> Tuple[str, Dict[str, Any]]:
    d = ev.data or {}
    return (
        f"Social post created in ecosystem {ev.ecosystem_id} (post {d.get('post_id', '?')})",
        {"post_id": d.get("post_id")},
    )


# Routing table. The TARGET column is which room(s) get the message.
# 'public' / 'private' / 'both'. To extend: add an entry; rate limiter
# handles bursts automatically.
_ROUTES: Dict[MonitoringEventType, Tuple[str, Formatter]] = {
    # ── Public room: high-signal milestones ───────────────────────────
    MonitoringEventType.WORKFLOW_COMPLETED: ("public", _fmt_workflow_completed),
    MonitoringEventType.SOCIAL_POST_CREATED: ("public", _fmt_social_post),
    MonitoringEventType.SKILL_CREATED: ("public", _fmt_skill_event),
    MonitoringEventType.MODEL_PRICING_UPDATED: ("public", _fmt_model_pricing),
    # ── Private room: operator signals ────────────────────────────────
    MonitoringEventType.WORKFLOW_FAILED: ("private", _fmt_workflow_failed),
    MonitoringEventType.WORKFLOW_NODE_FAILED: ("private", _fmt_workflow_failed),
    MonitoringEventType.AGENT_ERROR: ("private", _fmt_agent_error),
    MonitoringEventType.TOOL_FAILED: ("private", _fmt_tool_failed),
    MonitoringEventType.QUOTA_EXCEEDED: ("private", _fmt_quota_exceeded),
    MonitoringEventType.QUOTA_WARNING: ("private", _fmt_quota_warning),
    MonitoringEventType.LOG_ERROR: ("private", _fmt_log_error),
    MonitoringEventType.LOG_CRITICAL: ("private", _fmt_log_error),
    MonitoringEventType.COMMS_PERMANENT_FAILURE: ("private", _fmt_comms_failure),
    MonitoringEventType.COMMS_PROVIDER_DEGRADED: ("private", _fmt_comms_failure),
    MonitoringEventType.COMMS_BUDGET_EXCEEDED: ("private", _fmt_comms_failure),
    MonitoringEventType.COMMS_RATE_ANOMALY: ("private", _fmt_comms_failure),
    MonitoringEventType.SECURITY_FINDING_DETECTED: ("private", _fmt_security_event),
    MonitoringEventType.SECURITY_TOOL_BLOCKED: ("private", _fmt_security_event),
    MonitoringEventType.SKILL_EXECUTION_FAILED: ("private", _fmt_skill_event),
}


# ---------------------------------------------------------------------------
# Bridge subscriber callback
# ---------------------------------------------------------------------------


async def _record_burst(event_class: str, sample_content: str) -> Tuple[bool, Optional[str]]:
    """Decide whether to post this event or coalesce into the running burst.

    Returns (should_post, summary_to_post_now_or_none).
      - (True, None):     normal post
      - (False, None):    suppressed; counts toward the running burst
      - (True, summary):  the burst window expired with N suppressed events,
                          post a summary line describing them
    """
    lock = _get_state_lock()
    async with lock:
        now = time.monotonic()
        st = _burst_state.get(event_class)
        if st is None or (now - st.window_start) > _WINDOW_SECONDS:
            # Window rolled. If the previous window suppressed any events,
            # emit a one-line summary now and start fresh.
            summary: Optional[str] = None
            if st is not None and st.suppressed > 0:
                samples = "; ".join(st.suppressed_examples[:3])
                summary = (
                    f"(coalesced) {st.suppressed} additional "
                    f"{event_class} event(s) in the last {_WINDOW_SECONDS:.0f}s — "
                    f"e.g. {samples}"
                )
            _burst_state[event_class] = _BurstState(
                window_start=now, count=1, suppressed=0, suppressed_examples=[]
            )
            return True, summary

        st.count += 1
        if st.count <= _MAX_BURST:
            return True, None
        st.suppressed += 1
        if len(st.suppressed_examples) < 3 and sample_content:
            # Keep one-line snippets of suppressed events so the summary
            # is informative without being huge.
            snippet = sample_content.splitlines()[0][:120]
            if snippet:
                st.suppressed_examples.append(snippet)
        return False, None


async def _on_event(event: MonitoringEvent) -> None:
    """Subscriber callback: route → format → rate-limit → post.

    Failures are swallowed and logged; this callback must never raise
    because that would unsubscribe us from the event bus.
    """
    try:
        route = _ROUTES.get(event.event_type)
        if route is None:
            return  # Not in our routing table.
        target, formatter = route
        rendered = formatter(event)
        if rendered is None:
            return
        content, extra = rendered
        if not content:
            return

        event_class = event.event_type.value
        should_post, summary = await _record_burst(event_class, content)

        # Lazy import to avoid pulling SQLAlchemy into the event-bus
        # import path (event_bus is imported very early in the API).
        from modules.services.platform_chat.publisher import (
            apost_platform_chat_message,
        )

        rooms_for_target: Tuple[str, ...]
        if target == "both":
            rooms_for_target = ("public", "private")
        elif target in ("public", "private"):
            rooms_for_target = (target,)
        else:
            return

        # 1) Coalesced summary from the previous window, if any.
        if summary:
            for r in rooms_for_target:
                try:
                    await apost_platform_chat_message(
                        room=r,
                        content=summary,
                        sender_kind="system",
                        event_type=f"{event_class}.coalesced",
                        metadata={"coalesced": True, "event_class": event_class},
                        source_ecosystem_id=event.ecosystem_id,
                    )
                except Exception as e:
                    logger.warning(
                        "platform_chat bridge: failed to post coalesced summary to %s: %s",
                        r, e,
                    )

        if not should_post:
            return  # Suppressed; counts will be coalesced when the window rolls.

        # 2) The current event.
        meta = {"event_class": event_class}
        meta.update(extra or {})
        if event.trace_context:
            meta["trace_context"] = event.trace_context
        for r in rooms_for_target:
            try:
                await apost_platform_chat_message(
                    room=r,
                    content=content,
                    sender_kind="system",
                    event_type=event_class,
                    metadata=meta,
                    source_ecosystem_id=event.ecosystem_id,
                    source_agent_id=event.agent_id,
                )
            except Exception as e:
                # Bridge must never crash the event bus subscriber loop.
                # During cold start the `conversations` table can be missing
                # until Alembic completes; demote that to INFO so the loop
                # log doesn't fill with noise for a known-transient cause.
                # See database_health.is_undefined_table_error.
                from modules.database_health import is_undefined_table_error
                if is_undefined_table_error(e):
                    logger.info(
                        "platform_chat bridge: post to %s skipped — schema "
                        "not ready yet (table missing); event dropped.", r,
                    )
                else:
                    logger.warning(
                        "platform_chat bridge: failed to post to %s: %s", r, e
                    )
    except Exception as e:
        logger.exception("platform_chat bridge: unexpected error: %s", e)


# ---------------------------------------------------------------------------
# Public lifecycle API
# ---------------------------------------------------------------------------


async def start_platform_chat_bridge() -> Dict[str, Any]:
    """Subscribe to MonitoringEventBus. Idempotent.

    Calling this when already running is safe: the bus replaces the old
    subscriber slot with the new one. Returns a small status dict useful
    for startup logging.
    """
    global _running
    routed_event_types = sorted(et.value for et in _ROUTES.keys())
    await event_bus.subscribe(
        subscriber_id=_SUBSCRIBER_ID,
        callback=_on_event,
        filters={"event_types": list(_ROUTES.keys())},
    )
    _running = True
    logger.info(
        "platform_chat bridge started — subscribed to %d event types",
        len(routed_event_types),
    )
    return {
        "running": True,
        "subscriber_id": _SUBSCRIBER_ID,
        "routed_event_types": routed_event_types,
        "burst_window_seconds": _WINDOW_SECONDS,
        "burst_max": _MAX_BURST,
    }


async def stop_platform_chat_bridge() -> Dict[str, Any]:
    """Unsubscribe from the event bus. Used in tests + shutdown hooks."""
    global _running
    await event_bus.unsubscribe(_SUBSCRIBER_ID)
    _running = False
    _burst_state.clear()
    logger.info("platform_chat bridge stopped")
    return {"running": False, "subscriber_id": _SUBSCRIBER_ID}


def is_bridge_running() -> bool:
    """In-process bridge state — useful for health endpoints + tests."""
    return _running


def routed_event_types() -> List[str]:
    """List event types currently routed by the bridge."""
    return [et.value for et in _ROUTES.keys()]
