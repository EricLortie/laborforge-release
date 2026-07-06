"""Drift guard: multi-agent nodes must cap the shared ``messages``
channel before publishing a state update.

Why a drift guard rather than an end-to-end node test
-----------------------------------------------------
``OrchestratorNode.execute`` and ``ParticipantAgentNode.execute`` are
each ~150 lines of LLM-calling, DB-writing, agent-discovery logic. The
specific cap is one line of slicing at the tail of message
accumulation. Mocking out the full LLM+DB surface to assert "len(msgs)
<= cap" would be slow and brittle, and not actually testing the cap —
it'd be testing the mocks.

This file's purpose is narrower and faster: assert via source
introspection that both node append-sites use the cap. If a future
edit drops the slice, this fails at the cap site rather than waiting
for someone to observe a 250k-token output_state in prod.

The behavior of the cap itself (correct tail-slicing, no mutation,
edge cases) is unit-tested in ``test_state_size.py``.
"""
from __future__ import annotations

import inspect

import modules.workflows.nodes.multi_agent as multi_agent_module
from modules.workflows.state_size import MAX_WORKFLOW_MESSAGES


def test_multi_agent_module_imports_workflow_message_cap():
    """The cap must be sourced from the shared constant, not duplicated
    as a magic number — that way bumping the platform-wide cap is a
    one-line edit in state_size.py."""
    src = inspect.getsource(multi_agent_module)
    assert "MAX_WORKFLOW_MESSAGES" in src, (
        "modules/workflows/nodes/multi_agent.py must import "
        "MAX_WORKFLOW_MESSAGES from modules.workflows.state_size so the "
        "per-node cap stays in sync with the rest of the workflow stack."
    )


def test_both_message_append_sites_apply_the_cap():
    """Both ``OrchestratorNode`` and ``ParticipantAgentNode`` accumulate
    into ``updated_msgs``. After the cap was added, both sites end the
    list-comprehension with ``[-MAX_WORKFLOW_MESSAGES:]`` (or
    equivalently sliced via the constant). Count the slice usage.

    Two appearances are expected (one per node). Three would mean a
    new accumulation site was added — fine, but bump this assertion to
    document it. Fewer than two = the cap was removed somewhere."""
    src = inspect.getsource(multi_agent_module)
    occurrences = src.count("[-MAX_WORKFLOW_MESSAGES:]")
    assert occurrences >= 2, (
        f"Expected at least 2 ``[-MAX_WORKFLOW_MESSAGES:]`` cap "
        f"occurrences in multi_agent.py (OrchestratorNode + "
        f"ParticipantAgentNode), found {occurrences}. If you added a "
        f"new message-accumulation site, cap it the same way. If you "
        f"removed an old one, update this assertion."
    )


def test_node_cap_is_above_largest_read_window():
    """Nodes read ``messages[-5:]`` and ``messages[-10:]`` for context.
    The cap must be larger than the largest read window so the cap
    never causes a node to lose visible context."""
    src = inspect.getsource(multi_agent_module)
    # Largest read window in the module is messages[-10:] (orchestrator
    # context). MAX_WORKFLOW_MESSAGES must exceed this generously.
    assert MAX_WORKFLOW_MESSAGES >= 10 * 4, (
        f"MAX_WORKFLOW_MESSAGES={MAX_WORKFLOW_MESSAGES} must be at "
        f"least ~4× the largest read window (10) so the cap never "
        f"shortens an in-flight context lookup."
    )
    assert "[-10:]" in src, (
        "Expected ``messages[-10:]`` read window in multi_agent.py. "
        "If the read window was widened, re-check that "
        "MAX_WORKFLOW_MESSAGES is still comfortably above it."
    )
