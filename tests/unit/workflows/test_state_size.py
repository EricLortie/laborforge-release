"""Pin the regression: workflow state must stay bounded across iterations.

Why this file exists
--------------------
``WorkflowExecution.output_state`` is a JSONB column the executor writes
from the LangGraph checkpointer's ``channel_values`` (see
``modules/workflows/executor.py`` lines ~1091 and ~1750). Multi-agent
nodes append to a shared ``messages`` channel each turn. Before the
cap, that array grew linearly with iteration count — observed in
production as workflow rows >250k tokens, the vast majority of which
was conversation history that no consumer actually reads (every node
reads ``messages[-5:]`` or ``messages[-10:]``).

Two layers to pin:

1. ``trim_workflow_messages`` — node-level structural cap. Each node
   publishes a bounded ``messages`` array.
2. ``prune_workflow_state_for_persistence`` — executor-level safety
   net. Even if a node forgets to trim, the persisted row stays
   bounded.

If either layer regresses, downstream effects are silent until the row
overflows JSONB display in the UI or hits a token-limit on a
downstream LLM-summarization call.
"""
from __future__ import annotations

import pytest

from modules.workflows.state_size import (
    LARGE_STATE_BYTES_WARN,
    MAX_WORKFLOW_MESSAGES,
    MAX_PERSISTED_MESSAGES,
    prune_workflow_state_for_persistence,
    trim_workflow_messages,
)


# ---------------------------------------------------------------------
# trim_workflow_messages
# ---------------------------------------------------------------------


def test_trim_is_noop_below_cap():
    state = {"messages": [{"i": i} for i in range(10)], "other": "ok"}
    out = trim_workflow_messages(state, max_messages=50)
    assert out["messages"] == state["messages"]
    assert out["other"] == "ok"


def test_trim_keeps_tail_when_above_cap():
    state = {"messages": [{"i": i} for i in range(200)]}
    out = trim_workflow_messages(state, max_messages=50)
    assert len(out["messages"]) == 50
    # Tail preserved — last item is the newest, which is what every
    # consumer cares about (orchestrator routing, participant context).
    assert out["messages"][-1] == {"i": 199}
    assert out["messages"][0] == {"i": 150}


def test_trim_does_not_mutate_input():
    state = {"messages": [{"i": i} for i in range(200)]}
    original_len = len(state["messages"])
    trim_workflow_messages(state, max_messages=10)
    assert len(state["messages"]) == original_len


def test_trim_handles_missing_messages_key():
    state = {"other": "value"}
    out = trim_workflow_messages(state)
    assert out == {"other": "value"}


def test_trim_handles_non_list_messages():
    state = {"messages": "not-a-list"}
    out = trim_workflow_messages(state)
    assert out["messages"] == "not-a-list"


def test_trim_default_cap_matches_constant():
    state = {"messages": [{"i": i} for i in range(MAX_WORKFLOW_MESSAGES + 5)]}
    out = trim_workflow_messages(state)
    assert len(out["messages"]) == MAX_WORKFLOW_MESSAGES


# ---------------------------------------------------------------------
# prune_workflow_state_for_persistence
# ---------------------------------------------------------------------


def test_prune_passes_through_small_state():
    state = {"messages": [{"role": "user", "content": "hi"}], "step": 1}
    pruned, metrics = prune_workflow_state_for_persistence(state)
    assert pruned == state
    assert metrics["messages_dropped"] == 0
    assert metrics["original_message_count"] == 1
    assert metrics["message_count"] == 1
    assert metrics["warn_large_state"] is False


def test_prune_caps_oversized_messages():
    state = {"messages": [{"role": "assistant", "content": f"turn {i}"} for i in range(500)]}
    pruned, metrics = prune_workflow_state_for_persistence(state)
    assert len(pruned["messages"]) == MAX_PERSISTED_MESSAGES
    assert metrics["original_message_count"] == 500
    assert metrics["message_count"] == MAX_PERSISTED_MESSAGES
    assert metrics["messages_dropped"] == 500 - MAX_PERSISTED_MESSAGES
    # Newest preserved
    assert pruned["messages"][-1]["content"] == "turn 499"


def test_prune_persistence_cap_is_more_permissive_than_node_cap():
    """The safety net intentionally trims at a higher threshold than
    the node-level cap so it doesn't silently mask node-level
    regressions. A correctly-trimmed node output flows through
    untouched."""
    assert MAX_PERSISTED_MESSAGES > MAX_WORKFLOW_MESSAGES, (
        "MAX_PERSISTED_MESSAGES must be > MAX_WORKFLOW_MESSAGES so the "
        "safety net only fires for genuinely-pathological cases, never "
        "for correctly-behaved nodes."
    )


def test_prune_returns_metrics_on_large_state(caplog):
    """A state whose serialized form exceeds the warn threshold logs
    a warning so operators see the trend before it's a complaint."""
    big_content = "x" * (LARGE_STATE_BYTES_WARN // 100)  # ~10KB each
    state = {"messages": [{"role": "assistant", "content": big_content} for _ in range(200)]}
    with caplog.at_level("WARNING"):
        pruned, metrics = prune_workflow_state_for_persistence(state)
    assert metrics["warn_large_state"] is True
    # Bytes-before is meaningfully larger than bytes-after.
    assert metrics["estimated_bytes_after"] < metrics["estimated_bytes_before"]
    # At least one WARNING-level log mentions output_state.
    assert any("output_state" in rec.getMessage() for rec in caplog.records)


def test_prune_handles_non_dict_input():
    """Defensive: the checkpointer's channel_values is typed as dict
    but a coding regression could pass us something else. Don't crash;
    let the caller assign whatever was passed back."""
    pruned, metrics = prune_workflow_state_for_persistence("not-a-dict")  # type: ignore[arg-type]
    assert pruned == "not-a-dict"
    assert metrics["messages_dropped"] == 0


def test_prune_handles_missing_messages():
    """No ``messages`` key → pass-through with no-op metrics."""
    state = {"step": "early", "agents_to_evaluate": ["a", "b"]}
    pruned, metrics = prune_workflow_state_for_persistence(state)
    assert pruned == state
    assert metrics["original_message_count"] is None
    assert metrics["messages_dropped"] == 0
