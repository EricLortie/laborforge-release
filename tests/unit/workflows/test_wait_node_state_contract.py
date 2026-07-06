"""Regression tests for WaitNode's workflow-state contract.

WaitNode read its duration from ``state.get("data", {}).get(<key>)`` and returned
its ``wait_info`` under a ``{"data": ...}`` envelope. No ``"data"`` key exists in
the workflow state model or the reducer (``merge_state_updates`` only merges
state/node_outputs/logs/errors), so the node (a) never found a state-driven
duration -- every ``duration_key`` / ``wait_until_key`` workflow raised
"not found in state" on entry -- and (b) had its ``wait_info`` dropped on the
merge path. This is the same antipattern that broke LoopNode (PR #980).

The fix aligns WaitNode with the convention every other node uses: read from the
dynamic ``state.state`` dict (via ``_working_state``) and return outputs under
``{"state": ...}`` so the reducer merges them where downstream nodes can read
them. Durations of 0 (and past ``wait_until`` timestamps, clamped to 0) keep
these tests instant -- they exercise the contract, not the sleep.
"""

import pytest

from modules.workflows.nodes.base import NodeExecutionError
from modules.workflows.nodes.control_flow import WaitNode
from modules.workflows.state import create_initial_state, merge_state_updates


def _wait_node(config):
    return WaitNode(node_id="wait_for_x", config=config)


def _state(input_state):
    return create_initial_state(
        workflow_id=1,
        execution_id=1,
        ecosystem_id=1,
        input_state=input_state,
    )


@pytest.mark.asyncio
async def test_wait_node_reads_duration_key_from_state_returns_under_state():
    """A state-driven duration_key is resolved from state.state (not "data")."""
    node = _wait_node({"duration_key": "pause_seconds"})
    # Counter lives in the dynamic state dict.
    state = _state({"pause_seconds": 0})

    result = await node.execute(state)

    # Regression: outputs land under "state", never the phantom "data" key.
    assert "state" in result
    assert "data" not in result

    info = result["state"]["wait_info"]
    assert info["requested_duration"] == 0


@pytest.mark.asyncio
async def test_wait_node_reads_wait_until_key_from_state():
    """A past wait_until timestamp resolves from state.state and clamps to 0."""
    node = _wait_node({"wait_until_key": "resume_at"})
    state = _state({"resume_at": "2000-01-01T00:00:00+00:00"})

    result = await node.execute(state)

    assert "data" not in result
    # Past target -> duration clamped to 0 (no real sleep), still reported.
    assert result["state"]["wait_info"]["requested_duration"] == 0


@pytest.mark.asyncio
async def test_wait_node_duration_seconds_from_config_returns_under_state():
    """The config-only path (duration_seconds) also returns under "state"."""
    node = _wait_node({"duration_seconds": 0, "output_key": "nap"})
    state = _state({})

    result = await node.execute(state)

    assert "data" not in result
    assert result["state"]["nap"]["requested_duration"] == 0


@pytest.mark.asyncio
async def test_wait_node_output_merges_into_state_state():
    """End-to-end: the returned "state" patch is merged into state.state by the
    real reducer, so downstream nodes can read wait_info."""
    node = _wait_node({"duration_seconds": 0})
    state = _state({})

    result = await node.execute(state)
    merged = merge_state_updates(state, result)

    assert "wait_info" in merged.state
    assert merged.state["wait_info"]["requested_duration"] == 0


@pytest.mark.asyncio
async def test_wait_node_missing_duration_key_raises():
    """A configured duration_key genuinely absent from state still raises --
    but only because it is absent, not because reads hit the phantom "data"."""
    node = _wait_node({"duration_key": "never_set"})
    state = _state({})

    with pytest.raises(NodeExecutionError):
        await node.execute(state)


@pytest.mark.asyncio
async def test_wait_node_missing_wait_until_key_raises():
    node = _wait_node({"wait_until_key": "never_set"})
    state = _state({})

    with pytest.raises(NodeExecutionError):
        await node.execute(state)
