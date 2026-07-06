"""Unit tests for the patient-track engagement tools (human-interaction server).

`open_engagement` / `list_open_engagements` / `resolve_engagement` are the
agent-facing surface of the human-paced Engagement track. These tests pin:
  * the tools are declared with the right names + read-only annotations
    (a write tool mis-annotated read-only would be mis-gated), and
  * the input-validation guards.

The cadence/state behaviour lives in EngagementService (test_engagement_service.py);
full MCP dispatch + persistence is exercised live on container rebuild.
"""

import inspect

import pytest
from unittest.mock import AsyncMock, MagicMock, patch


def _read_only_hint(fn):
    """Best-effort read of the MCP read-only annotation, tolerant of the
    ToolAnnotations representation."""
    ann = getattr(fn, "_mcp_annotations", None)
    if ann is None:
        return None
    data = ann.to_dict() if hasattr(ann, "to_dict") else (getattr(ann, "__dict__", {}) or {})
    for key, value in data.items():
        if "readonly" in key.lower().replace("_", ""):
            return bool(value)
    return None


class TestEngagementToolsDeclared:
    @pytest.fixture
    def server(self):
        from modules.mcp_servers.human_interaction.server import HumanInteractionServer
        return HumanInteractionServer()

    def test_all_three_registered(self, server):
        for name in ("open_engagement", "list_open_engagements", "resolve_engagement"):
            assert name in server._tool_definitions, f"{name} not registered"
            assert server._tool_definitions[name].description

    def test_tools_are_async(self, server):
        for attr in ("_open_engagement", "_list_open_engagements", "_resolve_engagement"):
            assert inspect.iscoroutinefunction(getattr(server, attr))

    def test_list_is_read_only_writes_are_not(self, server):
        # The "what am I waiting on?" surface reads; opening/resolving mutate and
        # must NOT advertise read-only (that would relax the wrong gate).
        assert _read_only_hint(server._list_open_engagements) is True
        assert _read_only_hint(server._open_engagement) is not True
        assert _read_only_hint(server._resolve_engagement) is not True


class TestEngagementToolValidation:
    @pytest.fixture
    def server(self):
        from modules.mcp_servers.human_interaction.server import HumanInteractionServer
        return HumanInteractionServer()

    @pytest.mark.asyncio
    async def test_open_requires_ask_title(self, server):
        # ask_title/ask_summary are still required, and error before any DB touch.
        result = await server._open_engagement(
            ask_title="", ask_summary="s", ecosystem_id=1, agent_id=2,
        )
        assert result["status"] == "error"
        assert "ask_title" in result["error"]

    @pytest.mark.asyncio
    async def test_open_without_target_errors_only_when_unresolvable(self, server):
        # target_user_id is now OPTIONAL: omitting it routes to the ecosystem's
        # recipients (conversation humans / audience / members). When nothing
        # resolves, the agent gets a clear error — not the old "required" guard.
        with patch.object(server, "_get_db_session", return_value=MagicMock()), patch(
            "modules.services.human_interaction_config.is_enabled", return_value=True
        ), patch(
            "modules.services.human_interaction_config.resolve_recipients", return_value=[]
        ):
            result = await server._open_engagement(
                ask_title="t", ask_summary="s", ecosystem_id=1, agent_id=2,
            )
        assert result["status"] == "error"
        assert "human" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_open_requires_tenant_context(self, server):
        result = await server._open_engagement(
            target_user_id=1, ask_title="t", ask_summary="s", ecosystem_id=None, agent_id=2,
        )
        assert result["status"] == "error"
        assert "ecosystem_id" in result["error"]

    @pytest.mark.asyncio
    async def test_list_requires_tenant_context(self, server):
        result = await server._list_open_engagements(ecosystem_id=1, agent_id=None)
        assert result["status"] == "error"
        assert "agent_id" in result["error"]

    @pytest.mark.asyncio
    async def test_resolve_requires_decision(self, server):
        result = await server._resolve_engagement(
            engagement_id=5, decision="", ecosystem_id=1, agent_id=2,
        )
        assert result["status"] == "error"
        assert "decision" in result["error"]


class TestEngagementToolHappyPaths:
    @pytest.fixture
    def server(self):
        from modules.mcp_servers.human_interaction.server import HumanInteractionServer
        return HumanInteractionServer()

    @pytest.mark.asyncio
    async def test_list_returns_open_engagements(self, server):
        fake = [{"engagement_id": 7, "status": "awaiting", "dedupe_key": "x"}]
        with patch.object(server, "_get_db_session", return_value=MagicMock()), patch(
            "modules.services.engagement_service.EngagementService"
        ) as ES:
            ES.return_value.list_open = MagicMock(return_value=fake)
            result = await server._list_open_engagements(ecosystem_id=1, agent_id=2)
        assert result["status"] == "success"
        assert result["count"] == 1
        assert result["engagements"] == fake
        ES.return_value.list_open.assert_called_once_with(agent_id=2)

    @pytest.mark.asyncio
    async def test_resolve_delegates_to_service(self, server):
        with patch.object(server, "_get_db_session", return_value=MagicMock()), patch(
            "modules.services.engagement_service.EngagementService"
        ) as ES:
            ES.return_value.resolve = AsyncMock(
                return_value={"status": "success", "engagement_id": 5, "decision": "approved"}
            )
            result = await server._resolve_engagement(
                engagement_id=5, decision="approved", reason="ok", ecosystem_id=1, agent_id=2,
            )
        assert result["status"] == "success"
        assert result["decision"] == "approved"
        ES.return_value.resolve.assert_awaited_once()
        _, kwargs = ES.return_value.resolve.await_args
        assert kwargs["decision"] == "approved"
        assert kwargs["engagement_id"] == 5
