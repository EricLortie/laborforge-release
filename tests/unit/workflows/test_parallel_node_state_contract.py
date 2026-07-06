"""Regression tests for ParallelNode's workflow-state contract.

ParallelNode returned its outputs under a ``{"data": ...}`` envelope. No
``"data"`` key exists in the workflow state model or the reducer
(``merge_state_updates`` only merges state/node_outputs/logs/errors), so on that
path the node's metadata (``parallel_branches``, ``parallel_wait_all`` and the
``output_key`` placeholder) was dropped on merge -- the same antipattern that
broke LoopNode (PR #980). It survived in the live LangGraph path only because of
the deprecated ``data`` fallback in ``WorkflowNode.to_langgraph_node``.

The fix aligns ParallelNode with the convention every other node uses (Loop,
Batch, Conditional, Switch, agents, ai_services): return outputs under
``{"state": ...}`` so the reducer merges them into ``state.state`` where
downstream nodes and conditional edges can read them.
"""

import pytest

from modules.workflows.nodes.base import NodeExecutionError
from modules.workflows.nodes.control_flow import ParallelNode
from modules.workflows.state import create_initial_state


# Mirrors the branch shape ParallelNode reads (``b.get("node_id")``), as
# documented in its own config docstring.
BRANCHES = [
    {"node_id": "search_web", "input_data": {"query": "{{input.question}}"}},
    {"node_id": "search_memory", "input_data": {"query": "{{input.question}}"}},
    {"node_id": "search_rag", "input_data": {"query": "{{input.question}}"}},
]


def _parallel_node(config=None):
    return ParallelNode(
        node_id="fanout",
        config=config if config is not None else {"branches": BRANCHES},
    )


def _fresh_state():
    return create_initial_state(
        workflow_id=1,
        execution_id=1,
        ecosystem_id=1,
        input_state={},
    )


@pytest.mark.asyncio
async def test_parallel_node_returns_outputs_under_state():
    """The parallel metadata must land under "state", never the phantom "data"."""
    node = _parallel_node()

    result = await node.execute(_fresh_state())

    # Regression: outputs must land under "state" (merged by the reducer),
    # never under the phantom "data" key (silently dropped on the merge path).
    assert "state" in result
    assert "data" not in result

    assert result["state"]["parallel_branches"] == [
        "search_web",
        "search_memory",
        "search_rag",
    ]
    assert result["state"]["parallel_wait_all"] is True
    # Default output_key is "parallel_results"; engine populates it later.
    assert result["state"]["parallel_results"] == {}


@pytest.mark.asyncio
async def test_parallel_node_custom_output_key_and_wait_flag_under_state():
    """Custom output_key and wait_for_all=False are honoured under "state"."""
    node = _parallel_node(
        {"branches": BRANCHES, "wait_for_all": False, "output_key": "candidate_pool"}
    )

    result = await node.execute(_fresh_state())

    assert "data" not in result
    assert result["state"]["parallel_wait_all"] is False
    assert result["state"]["candidate_pool"] == {}


@pytest.mark.asyncio
async def test_parallel_node_output_merges_into_state_state():
    """End-to-end: the returned "state" patch is union-mergeable into state.state,
    exactly as the workflow reducer does, so downstream nodes can read it."""
    node = _parallel_node()
    state = _fresh_state()

    patch = (await node.execute(state))["state"]
    # Simulate the reducer union-merging the node's "state" patch.
    state.state.update(patch)

    assert state.state["parallel_branches"] == [
        "search_web",
        "search_memory",
        "search_rag",
    ]
    assert "parallel_results" in state.state


@pytest.mark.asyncio
async def test_parallel_node_requires_at_least_two_branches():
    node = _parallel_node({"branches": [{"node_id": "only_one"}]})

    with pytest.raises(NodeExecutionError):
        await node.execute(_fresh_state())


@pytest.mark.asyncio
async def test_parallel_node_missing_branches_raises():
    node = _parallel_node({})

    with pytest.raises(NodeExecutionError):
        await node.execute(_fresh_state())
