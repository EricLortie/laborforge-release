from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest


class _QueryChain:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *_args, **_kwargs):
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None


@pytest.mark.asyncio
async def test_resume_conversation_accepts_approval_id_alias(monkeypatch):
    from modules.api import conversations as conversations_api

    fake_conversation = SimpleNamespace(id=12, slug="conv", ecosystem_id=5)
    fake_db = Mock()
    fake_db.query.return_value = _QueryChain([fake_conversation])

    captured = {}

    class _FakeDecisionService:
        def __init__(self, db):
            assert db is fake_db

        async def decide(self, **kwargs):
            captured.update(kwargs)
            return {"status": "resumed", "approval_id": kwargs.get("approval_id")}

    monkeypatch.setattr(
        "modules.api.internal_auth.verify_internal_jwt",
        lambda _token: {"agent_id": 88},
    )
    monkeypatch.setattr(
        "modules.services.runtime_approval_service.ConversationApprovalDecisionService",
        _FakeDecisionService,
    )

    result = await conversations_api.resume_conversation(
        slug="conv",
        action="approve",
        thread_id="thread-123",
        notification_id=None,
        approval_id=77,
        reason="looks good",
        ecosystem_id=5,
        db=fake_db,
        authorization="Bearer agent-token",
    )

    assert result["status"] == "resumed"
    assert captured["approval_id"] == 77
    assert captured["notification_id"] is None
    assert captured["reviewer_agent_id"] == 88


@pytest.mark.asyncio
async def test_review_tool_approval_uses_shared_runtime_service(monkeypatch):
    from modules.mcp_servers.admin.tools.agent_tools import AgentToolsMixin

    fake_db = Mock()

    class _FakeDecisionService:
        def __init__(self, db):
            assert db is fake_db

        async def decide(self, **kwargs):
            assert kwargs["notification_id"] == 123
            assert kwargs["reviewer_agent_id"] == 9
            return {"status": "resumed", "decision": "approved"}

    monkeypatch.setattr("modules.database.SessionLocal", lambda: fake_db)
    monkeypatch.setattr(
        "modules.services.runtime_approval_service.ConversationApprovalDecisionService",
        _FakeDecisionService,
    )

    result = await AgentToolsMixin().review_tool_approval(
        notification_id=123,
        action="approve",
        reason="safe to run",
        agent_id=9,
        ecosystem_id=5,
    )

    assert result["success"] is True
    assert result["result"]["status"] == "resumed"
    fake_db.close.assert_called_once()


@pytest.mark.asyncio
async def test_workflow_runtime_approval_service_resumes_paused_execution(monkeypatch):
    from modules.services.runtime_approval_service import WorkflowRuntimeApprovalService

    request = SimpleNamespace(
        request_id="req-1",
        status="pending",
        decision_by=None,
        decision_at=None,
        decision_reason=None,
        expires_at=None,
        execution_id=22,
        workflow_id=7,
    )
    execution = SimpleNamespace(id=22, status="paused")
    refreshed_execution = SimpleNamespace(id=22, status="completed")

    fake_db = Mock()
    fake_db.query.side_effect = [
        _QueryChain([request]),
        _QueryChain([execution]),
        _QueryChain([refreshed_execution]),
    ]

    class _FakeWorkflowExecutor:
        async def resume_execution(self, _execution, checkpoint_id=None):
            assert checkpoint_id == "cp-1"
            yield {"status": "completed", "completed": True}

    def _build_executor():
        return _FakeWorkflowExecutor()

    monkeypatch.setattr(
        "modules.services.runtime_approval_service.WorkflowExecutor",
        _build_executor,
    )

    service = WorkflowRuntimeApprovalService(fake_db)
    result = await service.decide_request(
        request_id="req-1",
        action="approve",
        reviewer_user_id=44,
        reason="approved",
        checkpoint_id="cp-1",
    )

    assert request.status == "approved"
    assert result["resumed"] is True
    assert result["execution_status"] == "completed"
    assert fake_db.commit.call_count >= 1


@pytest.mark.asyncio
async def test_workflow_runtime_approval_service_records_agent_reviewer(monkeypatch):
    from modules.services.runtime_approval_service import WorkflowRuntimeApprovalService

    request = SimpleNamespace(
        request_id="req-agent",
        status="pending",
        decision_by=None,
        decision_by_agent_id=None,
        decision_at=None,
        decision_reason=None,
        expires_at=None,
        execution_id=None,
        workflow_id=9,
    )

    fake_db = Mock()
    fake_db.query.side_effect = [_QueryChain([request])]

    service = WorkflowRuntimeApprovalService(fake_db)
    result = await service.decide_request(
        request_id="req-agent",
        action="approve",
        reviewer_agent_id=501,
        reason="guard approved",
    )

    assert request.status == "approved"
    assert request.decision_by is None
    assert request.decision_by_agent_id == 501
    assert result["reviewer_agent_id"] == 501


@pytest.mark.asyncio
async def test_workflow_executor_resume_execution_preserves_pause_state(monkeypatch):
    from modules.workflows.executor import WorkflowExecutor

    execution = SimpleNamespace(
        id=11,
        workflow_id=7,
        status="paused",
        retry_count=0,
        completed_at=None,
        error_message=None,
        started_at=datetime.now(timezone.utc),
        duration_ms=None,
        nodes_executed=0,
        current_node=None,
        output_state=None,
        checkpoint_data=None,
    )
    workflow = SimpleNamespace(id=7, reactflow_definition={"nodes": [], "edges": []})

    fake_db = Mock()
    fake_db.get = AsyncMock(side_effect=[execution, workflow])
    fake_db.commit = AsyncMock()

    class _FakeGraph:
        async def astream(self, _input, config=None, stream_mode=None):
            assert stream_mode == "updates"
            assert config["configurable"]["thread_id"] == "workflow-7-execution-11"
            yield {
                "approval_node": {
                    "pause_execution": True,
                    "pause_reason": "Awaiting approval",
                    "should_stop": True,
                    "state": {"approval": {"status": "pending"}},
                }
            }

    class _FakeCompiler:
        def __init__(self, _definition):
            pass

        def compile(self, checkpointer=None):
            assert checkpointer is not None
            return _FakeGraph()

    fake_checkpointer = Mock()
    fake_checkpointer.aget = AsyncMock(return_value={"channel_values": {"approval": {"status": "pending"}}})

    executor = WorkflowExecutor()
    executor.db = fake_db
    setattr(executor, "_owns_session", False)

    monkeypatch.setattr("modules.workflows.executor.WorkflowCompiler", _FakeCompiler)
    monkeypatch.setattr(executor, "_get_checkpointer", AsyncMock(return_value=fake_checkpointer))

    events = []
    async for event in executor.resume_execution(execution):
        events.append(event)

    assert events[-1]["status"] == "paused"
    assert events[-1]["pause_reason"] == "Awaiting approval"
    assert execution.status == "paused"
    assert execution.error_message == "Awaiting approval"
    assert execution.output_state == {"approval": {"status": "pending"}}
