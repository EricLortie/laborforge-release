"""Phase 1 (trace spine): AgentEvent.trace_id population.

Verifies the two mechanisms that populate `AgentEvent.trace_id` (which was 0%
populated before this change):
  * the `before_insert` listener stamps the current trace_id from the ContextVar
    (real-time emits) and respects an already-set value;
  * the aggregator normalizers copy `trace_id` from the source row (message /
    tool call), so the Celery batch path — which runs with no active trace
    context — still joins the correlation spine.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

from modules._models_core import _stamp_trace_id_on_agent_event
from modules.log_handlers.tracing import create_trace, get_current_trace_id
from modules.timeline.event_aggregator import (
    normalize_message_events,
    normalize_tool_call_event,
)


# ─── before_insert listener ───────────────────────────────────────────────────


def test_listener_stamps_current_trace_id():
    tid = create_trace()
    assert get_current_trace_id() == tid
    ev = SimpleNamespace(trace_id=None)
    _stamp_trace_id_on_agent_event(None, None, ev)
    assert ev.trace_id == tid


def test_listener_respects_existing_trace_id():
    create_trace()  # a different active trace
    ev = SimpleNamespace(trace_id="preset-trace")
    _stamp_trace_id_on_agent_event(None, None, ev)
    assert ev.trace_id == "preset-trace"


# ─── aggregator copies source trace_id (batch path has no ContextVar) ─────────


def _fake_message(trace_id):
    return SimpleNamespace(
        id=101,
        conversation_id=7,
        sender="agent",
        role="assistant",
        content="hello world",
        tool_calls=[{"name": "rag_search", "status": "completed"}],
        reasoning="thinking...",
        created_at=None,
        tokens_used=10,
        model_used="x",
        response_time_ms=123,
        trace_id=trace_id,
    )


def test_normalize_message_events_copies_trace_id():
    msg = _fake_message("trace-msg-123")
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
        id=7, agent_id=3, ecosystem_id=1
    )
    events = normalize_message_events(msg, db)
    # message_event + tool_event + reasoning_event
    assert len(events) == 3
    assert all(e.trace_id == "trace-msg-123" for e in events)


def test_normalize_message_events_null_trace_stays_null():
    msg = _fake_message(None)
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
        id=7, agent_id=3, ecosystem_id=1
    )
    events = normalize_message_events(msg, db)
    assert events and all(e.trace_id is None for e in events)


def test_normalize_tool_call_event_copies_trace_id():
    tc = SimpleNamespace(
        id=55, ecosystem_id=1, agent_id=3, tool_name="web_search", success=True,
        arguments={}, result="ok", error_message=None, mcp_instance_id=None,
        timestamp=None, duration_ms=12, trace_id="trace-tool-999",
    )
    ev = normalize_tool_call_event(tc, MagicMock())
    assert ev.trace_id == "trace-tool-999"
