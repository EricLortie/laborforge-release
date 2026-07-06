import pytest
from unittest.mock import AsyncMock, patch

from modules.workflows.nodes.approval import ApprovalGateNode
from modules.workflows.state import create_initial_state


@pytest.mark.asyncio
async def test_approval_gate_creates_paused_execution_signal():
    node = ApprovalGateNode(
        node_id="approval_1",
        config={
            "message": "Approve this workflow",
            "approvers": ["role:admin"],
            "output_key": "approval",
        },
    )
    state = create_initial_state(
        workflow_id=1,
        execution_id=2,
        ecosystem_id=1,
        input_state={"topic": "Launch review"},
    )

    with patch.object(node, "_persist_approval_request", AsyncMock()), patch.object(
        node, "_notify_approvers", AsyncMock()
    ):
        result = await node.execute(state)

    assert result["should_stop"] is True
    assert result["pause_execution"] is True
    assert result["pause_reason"] == "Approval request created"
    assert result["state"]["approval"]["status"] == "pending"


@pytest.mark.asyncio
async def test_approval_gate_pending_request_stays_paused_on_resume():
    node = ApprovalGateNode(
        node_id="approval_1",
        config={
            "message": "Approve this workflow",
            "approvers": ["role:admin"],
            "output_key": "approval",
        },
    )
    state = create_initial_state(
        workflow_id=1,
        execution_id=2,
        ecosystem_id=1,
        input_state={"approval": {"request_id": "req-123", "status": "pending"}},
    )

    with patch.object(
        node,
        "_check_approval_status",
        AsyncMock(return_value={"request_id": "req-123", "status": "pending"}),
    ):
        result = await node.execute(state)

    assert result["should_stop"] is True
    assert result["pause_execution"] is True
    assert result["pause_reason"] == "Awaiting approval decision"
