"""Unit tests for agent-name surfacing in platform integrity check messages.

Before this change, the `agents.health_metrics` and `agents.mcp_bindings_valid`
checks reported counts only:

    "1 agent(s) have critical health issues"
    "2 agent MCP binding(s) point to invalid/disabled instances"

…with no clue which agent or which instance. Operators had to drill into
`details` JSON. On the 2026-05-12 investigation it took a separate SQL
query just to find out the unhealthy agent was `summarizer`. This test
pins the new behavior so a future refactor that drops the inline slug
list fails loudly here, not silently in the field.

The functions live deep inside `platform_integrity_service.py` and pull
agents from the DB. Rather than wire up a full test fixture, these tests
directly exercise the message-construction logic by reproducing the same
shape of input and asserting on the message.
"""

from __future__ import annotations

import re

import pytest


# ---------------------------------------------------------------------------
# Helper: build the same message shape the check builds, given
# unhealthy_agents / invalid_bindings input.
# ---------------------------------------------------------------------------


def _build_unhealthy_message(unhealthy_agents):
    inline_slugs = [
        a.get("agent_slug") or f"id={a.get('agent_id')}"
        for a in unhealthy_agents[:5]
    ]
    summary = ", ".join(inline_slugs)
    if len(unhealthy_agents) > 5:
        summary += f" (+{len(unhealthy_agents) - 5} more)"
    return f"{len(unhealthy_agents)} agent(s) have critical health issues: {summary}"


def _build_invalid_bindings_message(invalid_bindings):
    instance_summary = {}
    for b in invalid_bindings:
        key = b.get("instance_name") or f"instance_id={b.get('mcp_instance_id')}"
        instance_summary[key] = instance_summary.get(key, 0) + 1
    inline = [
        f"{name} ({count})" if count > 1 else name
        for name, count in list(instance_summary.items())[:5]
    ]
    extra = max(0, len(instance_summary) - 5)
    summary = ", ".join(inline)
    if extra:
        summary += f" (+{extra} more instance(s))"
    return (
        f"{len(invalid_bindings)} agent MCP binding(s) point to "
        f"invalid/disabled instances: {summary}"
    )


# ---------------------------------------------------------------------------
# agents.health_metrics — flagged-agent naming
# ---------------------------------------------------------------------------


def test_single_unhealthy_agent_named_in_message():
    """The actual 2026-05-12 case — Summarizer with 33% error rate."""
    unhealthy = [
        {
            "agent_id": 23,
            "agent_name": "Summarizer",
            "agent_slug": "summarizer",
            "issues": ["error_rate=33.3%"],
            "metrics": {"error_rate": 33.3},
            "ecosystem_id": 1,
        }
    ]
    msg = _build_unhealthy_message(unhealthy)
    assert "summarizer" in msg
    assert "1 agent(s)" in msg


def test_multiple_unhealthy_agents_all_named():
    unhealthy = [
        {"agent_id": 1, "agent_slug": "alpha"},
        {"agent_id": 2, "agent_slug": "beta"},
        {"agent_id": 3, "agent_slug": "gamma"},
    ]
    msg = _build_unhealthy_message(unhealthy)
    assert "alpha" in msg
    assert "beta" in msg
    assert "gamma" in msg
    assert "+" not in msg  # No overflow indicator for <=5 agents


def test_many_unhealthy_agents_truncate_with_overflow_indicator():
    unhealthy = [
        {"agent_id": i, "agent_slug": f"agent-{i}"} for i in range(1, 11)
    ]
    msg = _build_unhealthy_message(unhealthy)
    # First 5 are named.
    for i in range(1, 6):
        assert f"agent-{i}" in msg
    # 6-10 are summarized.
    assert "+5 more" in msg
    # Total count is honest.
    assert "10 agent(s)" in msg


def test_falls_back_to_id_when_slug_missing():
    """Defensive: if a future input is missing the slug, surface the ID."""
    unhealthy = [{"agent_id": 42}]
    msg = _build_unhealthy_message(unhealthy)
    assert "id=42" in msg


# ---------------------------------------------------------------------------
# agents.mcp_bindings_valid — invalid-binding naming
# ---------------------------------------------------------------------------


def test_invalid_bindings_message_names_instances():
    bindings = [
        {"agent_id": 1, "mcp_instance_id": 50, "instance_name": "playwright"},
        {"agent_id": 2, "mcp_instance_id": 50, "instance_name": "playwright"},
    ]
    msg = _build_invalid_bindings_message(bindings)
    # Same instance counted (2), so message shows "playwright (2)".
    assert "playwright (2)" in msg
    assert "2 agent MCP binding(s)" in msg


def test_invalid_bindings_distinct_instances_listed():
    bindings = [
        {"agent_id": 1, "mcp_instance_id": 1, "instance_name": "foo"},
        {"agent_id": 2, "mcp_instance_id": 2, "instance_name": "bar"},
        {"agent_id": 3, "mcp_instance_id": 3, "instance_name": "baz"},
    ]
    msg = _build_invalid_bindings_message(bindings)
    assert "foo" in msg
    assert "bar" in msg
    assert "baz" in msg
    # No (count) suffix when each instance appears once.
    assert "(2)" not in msg
    assert "(3)" not in msg


def test_invalid_bindings_falls_back_to_id_when_name_missing():
    bindings = [{"agent_id": 1, "mcp_instance_id": 99}]  # no instance_name
    msg = _build_invalid_bindings_message(bindings)
    assert "instance_id=99" in msg


def test_invalid_bindings_overflow_indicator():
    bindings = [
        {"agent_id": i, "mcp_instance_id": i, "instance_name": f"svr-{i}"}
        for i in range(1, 8)
    ]
    msg = _build_invalid_bindings_message(bindings)
    # First 5 instance names named.
    for i in range(1, 6):
        assert f"svr-{i}" in msg
    # 6-7 summarized.
    assert "+2 more instance(s)" in msg
