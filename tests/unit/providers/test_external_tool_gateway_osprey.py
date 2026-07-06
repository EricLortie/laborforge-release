from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.models import MCPToolCallLog
from modules.providers.external_agents.tool_gateway import ExternalToolGateway


def _build_access(allowed_mcp_servers=None):
    agent = SimpleNamespace(id=101, ecosystem_id=1, slug="ext-agent")

    access = SimpleNamespace(
        agent_id=agent.id,
        agent=agent,
        interaction_mode="mcp_direct",
        allowed_mcp_servers=allowed_mcp_servers if allowed_mcp_servers is not None else ["*"],
        allowed_tool_categories=["write", "read", "agent", "workflow", "admin"],
        tool_policy=None,
    )

    access.has_capability = lambda capability: capability == "mcp_tools"
    access.has_category_access = lambda category: category in access.allowed_tool_categories
    return access


@pytest.mark.asyncio
async def test_execute_tool_blocks_when_osprey_rejects(monkeypatch):
    gateway = ExternalToolGateway(db=SimpleNamespace())
    access = _build_access()

    gateway._get_tool_info = lambda _agent, _tool, **_kwargs: {  # pylint: disable=protected-access
        "server_id": 3,
        "server_name": "admin",
        "capabilities": ["write"],
    }
    gateway._emit_osprey_tool_event = lambda **_kwargs: None  # pylint: disable=protected-access

    async def _never_execute(**_kwargs):
        raise AssertionError("MCP execution should not run when Osprey rejects")

    gateway._execute_via_mcp = _never_execute  # pylint: disable=protected-access

    class FakeInlineGate:
        def __init__(self, _db):
            self._db = _db

        async def check(self, **_kwargs):
            from modules.integrations.osprey.inline_gate import GateDecision

            return SimpleNamespace(decision=GateDecision.REJECT, reason="blocked by test")

    monkeypatch.setattr("modules.integrations.osprey.inline_gate.InlineGate", FakeInlineGate)
    monkeypatch.setattr(
        "modules.integrations.osprey.tool_risk_registry.classify_tool_for_osprey",
        lambda *_args, **_kwargs: SimpleNamespace(risk_level="high", is_side_effecting=True),
    )
    monkeypatch.setattr(
        "modules.integrations.osprey.tool_risk_registry.to_action_classification",
        lambda _risk: "tool.execute.high",
    )

    result = await gateway.execute_tool(access, "create_agent_task", {"title": "x"}, context={})
    assert result["success"] is False
    assert result["error"]["code"] == "PERMISSION_DENIED"
    assert "Osprey reject" in result["error"]["message"]


@pytest.mark.asyncio
async def test_execute_tool_reuses_idempotent_result_for_side_effecting_tools(monkeypatch):
    gateway = ExternalToolGateway(db=SimpleNamespace())
    access = _build_access()

    gateway._get_tool_info = lambda _agent, _tool, **_kwargs: {  # pylint: disable=protected-access
        "server_id": 3,
        "server_name": "admin",
        "capabilities": ["write"],
    }
    gateway._emit_osprey_tool_event = lambda **_kwargs: None  # pylint: disable=protected-access

    class FakeInlineGate:
        def __init__(self, _db):
            self._db = _db

        async def check(self, **_kwargs):
            from modules.integrations.osprey.inline_gate import GateDecision

            return SimpleNamespace(decision=GateDecision.ALLOW, reason="ok")

    monkeypatch.setattr("modules.integrations.osprey.inline_gate.InlineGate", FakeInlineGate)
    monkeypatch.setattr(
        "modules.integrations.osprey.tool_risk_registry.classify_tool_for_osprey",
        lambda *_args, **_kwargs: SimpleNamespace(risk_level="high", is_side_effecting=True),
    )
    monkeypatch.setattr(
        "modules.integrations.osprey.tool_risk_registry.to_action_classification",
        lambda _risk: "tool.execute.high",
    )

    cache = {}
    def _cached_get(key):
        return cache.get(key)

    def _cached_set(key, value):
        cache[key] = value

    gateway._get_idempotent_result = _cached_get  # pylint: disable=protected-access
    gateway._store_idempotent_result = _cached_set  # pylint: disable=protected-access

    calls = {"count": 0}

    async def _execute_once(**_kwargs):
        calls["count"] += 1
        return {"task_id": 42}

    gateway._execute_via_mcp = _execute_once  # pylint: disable=protected-access

    params = {"title": "same task", "priority": "high"}
    first = await gateway.execute_tool(access, "create_agent_task", params, context={})
    second = await gateway.execute_tool(access, "create_agent_task", params, context={})

    assert first["success"] is True
    assert second["success"] is True
    assert first["result"] == second["result"]
    assert calls["count"] == 1


@pytest.mark.asyncio
async def test_execute_tool_collaboration_invoke_failure_is_logged(monkeypatch):
    """invoke_agent non-success must surface as execute_tool failure + MCPToolCallLog success=False."""
    db = MagicMock()
    gateway = ExternalToolGateway(db=db)
    access = _build_access()

    gateway._get_tool_info = lambda _agent, _tool, **_kwargs: {
        "server_id": 7,
        "server_name": "collaboration",
        "capabilities": ["agent"],
    }
    gateway._emit_osprey_tool_event = lambda **_kwargs: None

    class FakeInlineGate:
        def __init__(self, _db):
            self._db = _db

        async def check(self, **_kwargs):
            from modules.integrations.osprey.inline_gate import GateDecision

            return SimpleNamespace(decision=GateDecision.ALLOW, reason="ok")

    monkeypatch.setattr("modules.integrations.osprey.inline_gate.InlineGate", FakeInlineGate)
    monkeypatch.setattr(
        "modules.integrations.osprey.tool_risk_registry.classify_tool_for_osprey",
        lambda *_args, **_kwargs: SimpleNamespace(risk_level="low", is_side_effecting=False),
    )
    monkeypatch.setattr(
        "modules.integrations.osprey.tool_risk_registry.to_action_classification",
        lambda _risk: "tool.execute.low",
    )

    async def _fake_collab(**_kwargs):
        return {
            "payload": {
                "success": False,
                "error": "Invocation timed out after 1 seconds",
                "content": [{"type": "text", "text": "{}"}],
            },
            "__lf_meta__": {"server_id": 7, "action_point_cost": None, "cost_exempt": False},
        }

    gateway._execute_direct_collaboration_tool = _fake_collab  # pylint: disable=protected-access

    result = await gateway.execute_tool(
        access,
        "invoke_agent",
        {"message": "hi", "target_agent_id": 2},
        context={},
    )

    assert result["success"] is False
    assert result["error"]["code"] == "TOOL_NON_SUCCESS"
    assert db.add.call_count >= 1
    logged_rows = [c[0][0] for c in db.add.call_args_list if c[0]]
    mcp_rows = [r for r in logged_rows if isinstance(r, MCPToolCallLog)]
    assert mcp_rows, "expected MCPToolCallLog row"
    assert mcp_rows[-1].success is False
    assert mcp_rows[-1].tool_name == "invoke_agent"


def test_check_tool_permission_denies_when_no_mcp_servers_allowed():
    gateway = ExternalToolGateway(db=SimpleNamespace())
    access = _build_access(allowed_mcp_servers=[])

    allowed, error = gateway.check_tool_permission(
        access=access,
        tool_name="create_agent_task",
        server_name="admin",
        capabilities=["write"],
    )

    assert allowed is False
    assert "No MCP servers are allowed" in error


def test_log_tool_execution_writes_mcp_tool_call_log_when_server_resolved():
    db = MagicMock()
    gateway = ExternalToolGateway(db=db)
    access = SimpleNamespace(
        agent_id=101,
        agent=SimpleNamespace(ecosystem_id=7),
    )

    gateway._log_tool_execution(  # pylint: disable=protected-access
        access=access,
        tool_name="search_content",
        params={"query": "launch"},
        context={"conversation_id": 33},
        success=True,
        duration_ms=45,
        server_id=9,
        result_payload={"matches": 2},
        action_point_cost=3,
        cost_exempt=False,
    )

    added_objects = [call.args[0] for call in db.add.call_args_list]
    mcp_rows = [obj for obj in added_objects if isinstance(obj, MCPToolCallLog)]

    assert len(mcp_rows) == 1
    assert mcp_rows[0].agent_id == 101
    assert mcp_rows[0].ecosystem_id == 7
    assert mcp_rows[0].mcp_instance_id == 9
    assert mcp_rows[0].conversation_id == 33
    assert mcp_rows[0].tool_name == "search_content"
    assert mcp_rows[0].arguments == {"query": "launch"}
    assert mcp_rows[0].result == {"matches": 2}


@pytest.mark.asyncio
async def test_direct_collaboration_filters_reserved_and_unknown_args(monkeypatch):
    gateway = ExternalToolGateway(db=SimpleNamespace())
    agent = SimpleNamespace(id=77, ecosystem_id=5, slug="ext-agent")

    captured = {}

    class FakeCollaborationServer:
        async def _send_message_to_agent(
            self,
            target_agent_id: int,
            message: str,
            ecosystem_id: int,
            agent_id: int,
        ):
            captured["target_agent_id"] = target_agent_id
            captured["message"] = message
            captured["ecosystem_id"] = ecosystem_id
            captured["agent_id"] = agent_id
            return {"ok": True}

        async def _invoke_agent(self, **kwargs):
            return kwargs

    monkeypatch.setattr(
        "modules.mcp_servers.collaboration.server.CollaborationServer",
        FakeCollaborationServer,
    )

    result = await gateway._execute_direct_collaboration_tool(  # pylint: disable=protected-access
        agent=agent,
        server_id=11,
        tool_name="send_message_to_agent",
        params={
            "agent_id": 999,
            "message": "hello",
            "conversation_id": 12345,  # should be dropped
            "ecosystem_id": 88,  # should be ignored and replaced by agent context
        },
        context={},
    )

    assert captured == {
        "target_agent_id": 999,
        "message": "hello",
        "ecosystem_id": 5,
        "agent_id": 77,
    }
    assert result["payload"]["success"] is True
