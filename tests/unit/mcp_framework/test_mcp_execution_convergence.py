from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest


class _QueryChain:
    def __init__(self, rows):
        self._rows = rows

    def join(self, *_args, **_kwargs):
        return self

    def filter(self, *_args, **_kwargs):
        return self

    def all(self):
        return list(self._rows)


def test_resolve_mcp_server_instance_prefers_ecosystem_scoped_row():
    from modules.mcp.server_resolution import resolve_mcp_server_instance

    db = Mock()
    # The resolver reads more of the ORM row than the row's identity: it keys
    # definitions by ``definition.id`` (server_resolution.py:75) and groups
    # instances by ``instance.definition_id`` (line 86/90). All three instances
    # here share one "admin" definition, so every definition mock carries the
    # same id (1) and every instance points at it via definition_id=1. Without
    # a definition ``scope``/``capability_metadata`` the definition classifies
    # as tenant-runtime (non-shared), which routes through the ecosystem-first
    # ``_server_rank`` — the branch this test is asserting.
    ecosystem_row = (
        SimpleNamespace(id=7, ecosystem_id=42, definition_id=1, instance_name="admin-eco"),
        SimpleNamespace(id=1, name="admin"),
    )
    admin_row = (
        SimpleNamespace(id=8, ecosystem_id=1, definition_id=1, instance_name="admin-system"),
        SimpleNamespace(id=1, name="admin"),
    )
    global_row = (
        SimpleNamespace(id=9, ecosystem_id=None, definition_id=1, instance_name="admin-global"),
        SimpleNamespace(id=1, name="admin"),
    )
    db.query.return_value = _QueryChain([global_row, admin_row, ecosystem_row])

    resolved = resolve_mcp_server_instance(
        db,
        server_name="admin",
        ecosystem_id=42,
    )

    assert resolved.id == 7


@pytest.mark.asyncio
async def test_mcp_tool_call_node_uses_shared_manager(monkeypatch):
    from modules.workflows.nodes.data_sources import MCPToolCallNode
    from modules.workflows.state import WorkflowState

    fake_session = Mock()
    fake_manager = Mock()
    fake_manager.call_tool = AsyncMock(return_value={"success": True, "result": {"status": "ok"}})

    def _resolve(db, *, server_name, ecosystem_id, require_enabled=True):
        assert db is fake_session
        assert server_name == "admin"
        assert ecosystem_id == 42
        assert require_enabled is True
        return SimpleNamespace(id=77)

    monkeypatch.setattr("modules.workflows.nodes.data_sources.SessionLocal", lambda: fake_session)
    monkeypatch.setattr("modules.workflows.nodes.data_sources.resolve_mcp_server_instance", _resolve)
    monkeypatch.setattr("modules.workflows.nodes.data_sources.get_mcp_client_manager", lambda: fake_manager)

    node = MCPToolCallNode(
        node_id="node-1",
        config={
            "mcp_server": "admin",
            "tool_name": "health_check",
            "tool_params": {"scope": "workflow"},
            "output_key": "health",
            "timeout": 5,
        },
    )
    state = WorkflowState(
        ecosystem_id=42,
        state={
            "agent_id": 9,
            "conversation_id": 123,
            "triggered_by_user_id": 88,
        },
    )

    result = await node.execute(state)

    fake_manager.call_tool.assert_awaited_once_with(
        server_id=77,
        tool_name="health_check",
        arguments={"scope": "workflow"},
        ecosystem_id=42,
        agent_id=9,
        user_id=88,
        conversation_id=123,
        user_initiated=False,
    )
    assert result["state"]["health"] == {"status": "ok"}
    assert result["state"]["mcp_metadata"]["server_instance_id"] == 77
    fake_session.close.assert_called_once()


def test_execute_tool_async_resolves_server_before_call(monkeypatch):
    import asyncio

    from modules.mcp.tasks.celery_tasks import _execute_tool_async_impl

    fake_session = Mock()
    fake_task = SimpleNamespace(celery_task_id=None)
    fake_task_manager = Mock()
    fake_task_manager.get_task = AsyncMock(return_value=fake_task)
    fake_persist_task = AsyncMock()
    setattr(fake_task_manager, "_persist_task", fake_persist_task)
    fake_task_manager.complete_task = AsyncMock()
    fake_task_manager.fail_task = AsyncMock()

    fake_client_manager = Mock()
    fake_client_manager.call_tool = AsyncMock(return_value={"success": True, "result": {"ok": True}})

    def _resolve(db, *, server_name, ecosystem_id, require_enabled=True):
        assert db is fake_session
        assert server_name == "workflow"
        assert ecosystem_id == 5
        assert require_enabled is True
        return SimpleNamespace(id=91)

    monkeypatch.setattr("modules.mcp.tasks.celery_tasks.SessionLocal", lambda: fake_session)
    monkeypatch.setattr("modules.mcp.tasks.manager.get_task_manager", lambda: fake_task_manager)
    monkeypatch.setattr("modules.mcp.tasks.celery_tasks.get_mcp_client_manager", lambda: fake_client_manager)
    monkeypatch.setattr("modules.mcp.tasks.celery_tasks.resolve_mcp_server_instance", _resolve)

    result = asyncio.run(
        _execute_tool_async_impl(
            celery_request_id="celery-123",
            task_id="task-1",
            server_name="workflow",
            tool_name="discover_workflows",
            arguments={"limit": 1},
            ecosystem_id=5,
            agent_id=12,
            user_id=44,
            conversation_id=99,
        )
    )

    fake_client_manager.call_tool.assert_awaited_once_with(
        server_id=91,
        tool_name="discover_workflows",
        arguments={"limit": 1},
        ecosystem_id=5,
        agent_id=12,
        user_id=44,
        conversation_id=99,
        user_initiated=False,
    )
    fake_task_manager.complete_task.assert_awaited_once()
    fake_task_manager.fail_task.assert_not_awaited()
    fake_session.close.assert_called_once()
    assert result == {"success": True, "result": {"ok": True}}
