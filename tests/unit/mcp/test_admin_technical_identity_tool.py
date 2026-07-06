"""Permission and wiring tests for get_agent_technical_identity MCP tool."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.services.agent_technical_identity_service import AgentTechnicalIdentityReport


@pytest.fixture
def server():
    from modules.mcp_servers.admin.server import AdminServer

    return AdminServer()


@pytest.mark.asyncio
async def test_tool_registered_on_admin_server(server):
    assert "get_agent_technical_identity" in server._tool_definitions


@pytest.mark.asyncio
async def test_missing_caller_and_target_returns_error(server):
    raw = await server._get_agent_technical_identity()
    payload = json.loads(raw)
    assert "error" in payload


@pytest.mark.asyncio
async def test_permission_denied_returns_error_json(server):
    caller = SimpleNamespace(id=1, ecosystem_id=10)
    target = SimpleNamespace(id=2, ecosystem_id=10)

    with patch("modules.database.SessionLocal") as mock_session_local:
        db = MagicMock()
        mock_session_local.return_value = db
        db.query.return_value.filter.return_value.first.side_effect = [caller, target]
        with patch(
            "modules.services.agent_technical_identity_service.build_agent_technical_identity",
            side_effect=ValueError("Not permitted to read technical identity for another agent."),
        ):
            raw = await server._get_agent_technical_identity(
                target_agent_id=2,
                agent_id=1,
            )

    payload = json.loads(raw)
    assert payload == {
        "error": "Not permitted to read technical identity for another agent.",
    }
    db.close.assert_called_once()


@pytest.mark.asyncio
async def test_success_returns_json_report(server):
    caller = SimpleNamespace(id=1, ecosystem_id=10)
    target = SimpleNamespace(id=1, ecosystem_id=10)
    report = AgentTechnicalIdentityReport(
        schema_version=1,
        queried_at="2026-01-01T00:00:00+00:00",
        scope="self",
        agent={"id": 1, "slug": "me"},
        runtime={"declared": {"provider": "p", "model": "m"}},
        federation={},
        access={},
        jobs=[],
        integrity={},
        package=None,
        narrative={},
        redactions=[],
    )

    with patch("modules.database.SessionLocal") as mock_session_local:
        db = MagicMock()
        mock_session_local.return_value = db
        db.query.return_value.filter.return_value.first.side_effect = [caller, target]
        with patch(
            "modules.services.agent_technical_identity_service.build_agent_technical_identity",
            return_value=report,
        ):
            raw = await server._get_agent_technical_identity(agent_id=1)

    payload = json.loads(raw)
    assert payload["schema_version"] == 1
    assert payload["scope"] == "self"
    assert payload["agent"]["slug"] == "me"
    db.close.assert_called_once()
