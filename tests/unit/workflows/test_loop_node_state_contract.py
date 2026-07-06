"""Regression tests for LoopNode's workflow-state contract.

LoopNode previously read items from ``state.get("data", {})`` and returned its
outputs under a ``{"data": ...}`` envelope. No ``"data"`` key exists in the
workflow state model or the reducer, so the node (a) never found its items and
(b) had its per-iteration output dropped on merge -- breaking every loop,
including the structured path of the content-creation-workflow
(``author_document_workflow``), whose ``loop_sections`` node iterates
``parsed_outline.sections`` and whose ``check_loop_complete`` edge routes on
``loop_complete``.

The fix aligns LoopNode with the convention every other node uses: read from the
dynamic ``state.state`` dict (with dot-notation support) and return outputs under
``{"state": ...}`` so the reducer merges them where downstream nodes and
conditional edges can read them.
"""

import pytest

from modules.workflows.nodes.base import NodeExecutionError
from modules.workflows.nodes.control_flow import LoopNode
from modules.workflows.state import create_initial_state


# Mirrors workflow_parse_outline output: parsed_outline.sections is a nested list.
SECTIONS = [
    {"index": 0, "title": "Introduction", "description": "Hook", "level": 1},
    {"index": 1, "title": "Body", "description": "Argument", "level": 1},
    {"index": 2, "title": "Conclusion", "description": "Wrap up", "level": 1},
]


def _loop_node():
    # Config mirrors content-creation-workflow.yaml's `loop_sections` node.
    return LoopNode(
        node_id="loop_sections",
        config={
            "items_key": "parsed_outline.sections",
            "max_iterations": 10,
            "current_item_key": "current_section",
            "current_index_key": "section_index",
        },
    )


@pytest.mark.asyncio
async def test_loop_node_reads_nested_items_and_returns_under_state():
    """First entry resolves the dotted items_key and emits the current item."""
    node = _loop_node()
    state = create_initial_state(
        workflow_id=1,
        execution_id=1,
        ecosystem_id=1,
        input_state={"parsed_outline": {"sections": SECTIONS}},
    )

    result = await node.execute(state)

    # Regression: outputs must land under "state" (merged by the reducer),
    # never under the phantom "data" key (silently dropped).
    assert "state" in result
    assert "data" not in result

    assert result["state"]["current_section"] == SECTIONS[0]
    assert result["state"]["section_index"] == 1  # incremented for next iteration
    assert result["state"]["loop_complete"] is False
    assert result["state"]["loop_total"] == len(SECTIONS)


@pytest.mark.asyncio
async def test_loop_node_resumes_from_current_index():
    """A non-zero counter in state.state resumes mid-list (the back-edge case)."""
    node = _loop_node()
    state = create_initial_state(
        workflow_id=1,
        execution_id=1,
        ecosystem_id=1,
        input_state={"parsed_outline": {"sections": SECTIONS}, "section_index": 1},
    )

    result = await node.execute(state)

    assert result["state"]["current_section"] == SECTIONS[1]
    assert result["state"]["section_index"] == 2


@pytest.mark.asyncio
async def test_loop_node_signals_completion_for_conditional_edge():
    """When the index reaches the end, loop_complete=True lands in state.state."""
    node = _loop_node()
    state = create_initial_state(
        workflow_id=1,
        execution_id=1,
        ecosystem_id=1,
        input_state={
            "parsed_outline": {"sections": SECTIONS},
            "section_index": len(SECTIONS),
        },
    )

    result = await node.execute(state)

    assert result["state"]["loop_complete"] is True
    assert result["state"]["loop_count"] == len(SECTIONS)


@pytest.mark.asyncio
async def test_loop_node_full_walk_simulating_back_edge():
    """End-to-end: walk every section by merging each patch back into state.state,
    exactly as the workflow's check_loop_complete -> loop_sections edge does."""
    node = _loop_node()
    state = create_initial_state(
        workflow_id=1,
        execution_id=1,
        ecosystem_id=1,
        input_state={"parsed_outline": {"sections": SECTIONS}},
    )

    seen = []
    for _ in range(len(SECTIONS) + 1):
        patch = (await node.execute(state))["state"]
        if patch.get("loop_complete"):
            assert patch["loop_count"] == len(SECTIONS)
            break
        seen.append(patch["current_section"])
        # Simulate the reducer union-merging the node's "state" patch.
        state.state.update(patch)
    else:  # pragma: no cover - loop should always terminate via loop_complete
        pytest.fail("Loop never signalled completion")

    assert seen == SECTIONS


@pytest.mark.asyncio
async def test_loop_node_missing_items_key_raises():
    node = _loop_node()
    state = create_initial_state(
        workflow_id=1, execution_id=1, ecosystem_id=1, input_state={}
    )

    with pytest.raises(NodeExecutionError):
        await node.execute(state)


@pytest.mark.asyncio
async def test_loop_node_non_list_items_raises():
    node = _loop_node()
    state = create_initial_state(
        workflow_id=1,
        execution_id=1,
        ecosystem_id=1,
        input_state={"parsed_outline": {"sections": "not-a-list"}},
    )

    with pytest.raises(NodeExecutionError):
        await node.execute(state)
