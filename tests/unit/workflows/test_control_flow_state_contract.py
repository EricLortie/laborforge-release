"""Regression tests for the remaining control-flow nodes' state contract.

LoopNode, ParallelNode and WaitNode already have dedicated contract tests
(PR #980 and follow-ups). This file covers the rest of control_flow.py that
read from the phantom ``state.get("data", {})`` key:

- RetryNode read both its persisted retry counter and its success-check value
  from ``data``; both always resolved to ``None``, so the check never saw a
  truthy value and the counter never resumed.
- ErrorHandlerNode read the caught-error record from ``data``; it always saw
  ``{}`` and reported ``Unknown`` regardless of the real error.
- ConditionalNode's pass-through branch returned ``{"data": {}}`` and its
  structured ``condition_type`` branch read the left operand from ``data``.

All now read from the dynamic ``state.state`` dict (via ``_get_input_value``)
and return under ``{"state": ...}``.
"""

import pytest

from modules.workflows.nodes.control_flow import (
    RetryNode,
    ErrorHandlerNode,
    ConditionalNode,
)
from modules.workflows.state import create_initial_state


def _state(input_state):
    return create_initial_state(
        workflow_id=1, execution_id=1, ecosystem_id=1, input_state=input_state
    )


# ---------------------------------------------------------------------------
# RetryNode
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_retry_node_reads_check_value_from_state_on_success():
    """A truthy check_key in state.state routes to success (no sleep)."""
    node = RetryNode(
        node_id="poll", config={"check_key": "ready", "success_route": "go"}
    )
    state = _state({"ready": True})

    result = await node.execute(state)

    assert "state" in result
    assert "data" not in result
    assert result["state"]["retry_info"]["success"] is True
    assert result["state"]["next_route"] == "go"


@pytest.mark.asyncio
async def test_retry_node_resumes_counter_from_state_when_exhausted():
    """The persisted _retry_<id> counter is read from state.state; once attempts
    are exhausted the node routes to failure (the pre-sleep branch)."""
    node = RetryNode(
        node_id="poll",
        config={"check_key": "ready", "max_attempts": 2, "failure_route": "stop"},
    )
    state = _state({"ready": False, "_retry_poll": {"attempt": 2, "total_wait": 5}})

    result = await node.execute(state)

    assert "data" not in result
    assert result["state"]["retry_info"]["success"] is False
    assert result["state"]["retry_info"]["reason"] == "max_attempts_exceeded"
    assert result["state"]["next_route"] == "stop"


# ---------------------------------------------------------------------------
# ErrorHandlerNode
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_error_handler_reads_error_from_state_and_routes():
    node = ErrorHandlerNode(
        node_id="eh",
        config={
            "error_key": "caught_error",
            "recovery_actions": [
                {"error_type": "ValueError", "action": "route", "route_to": "recover"}
            ],
        },
    )
    state = _state(
        {"caught_error": {"error_type": "ValueError", "error_message": "boom"}}
    )

    result = await node.execute(state)

    assert "data" not in result
    # Regression: the real error type is read (was always "Unknown" before).
    assert result["state"]["error_handled"]["error_type"] == "ValueError"
    assert result["state"]["error_handled"]["action_taken"] == "route"
    assert result["state"]["next_route"] == "recover"


# ---------------------------------------------------------------------------
# ConditionalNode
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_conditional_passthrough_returns_under_state():
    """A bare conditional node (routing handled by edges) returns {"state": {}}."""
    node = ConditionalNode(node_id="cond", config={})

    result = await node.execute(_state({}))

    assert "data" not in result
    assert result["state"] == {}


@pytest.mark.asyncio
async def test_conditional_condition_type_reads_left_operand_from_state():
    """The structured condition_type branch reads the left operand from
    state.state (it previously fell back to the phantom "data" key)."""
    node = ConditionalNode(
        node_id="cond",
        config={
            "condition_type": "equals",
            "left_operand_key": "status",
            "right_operand": "done",
            "true_route": "yes",
            "false_route": "no",
        },
    )
    state = _state({"status": "done"})

    result = await node.execute(state)

    assert "data" not in result
    assert result["state"]["condition_result"] is True
    assert result["state"]["next_route"] == "yes"
