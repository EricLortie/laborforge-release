"""Unit tests for auth-aware MCP health reporting.

Regression coverage for the Liminal masking bug: the instance reported
`healthy` for days because the health check only verified transport
reachability (initialize/list_tools, which the sim serves unauthenticated)
while every `tools/call` returned "Authentication is required."

The fix layers an OPT-IN authenticated probe on top of the reachability check
for `shared_secret_jwt` servers that declare `auth_config.health_probe_tool`.
Servers without it keep reachability-only behavior unchanged.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.mcp.monitoring import MCPMonitoringService, AlertType


def _server(*, auth_type="shared_secret_jwt", probe_tool="identity.GetMyIdentity",
            url="http://liminal-mcp:5000"):
    server = MagicMock()
    server.id = 50
    server.instance_name = "liminal-game-polygone"
    server.connection_config = {"url": url} if url else {}
    definition = MagicMock()
    definition.auth_type = auth_type
    definition.name = "liminal-game"
    auth_config = {}
    if probe_tool:
        auth_config["health_probe_tool"] = probe_tool
    definition.capability_metadata = {"auth_config": auth_config}
    server.definition = definition
    return server


@pytest.mark.asyncio
async def test_verify_skips_non_auth_gated_servers():
    """Reachability-only servers (auth_type none) are never auth-probed."""
    svc = MCPMonitoringService(db=MagicMock())
    ok, detail = await svc._verify_authenticated_access(_server(auth_type="none"), MagicMock())
    assert ok is None and detail is None


@pytest.mark.asyncio
async def test_verify_skips_when_no_probe_tool_declared():
    """A shared_secret_jwt server that doesn't opt in keeps its old behavior."""
    svc = MCPMonitoringService(db=MagicMock())
    ok, detail = await svc._verify_authenticated_access(_server(probe_tool=None), MagicMock())
    assert ok is None and detail is None


@pytest.mark.asyncio
async def test_verify_runs_probe_when_opted_in_and_propagates_failure():
    svc = MCPMonitoringService(db=MagicMock())
    with patch(
        "modules.mcp.monitoring.probe_authenticated_mcp_tool",
        new=AsyncMock(return_value=(False, "rejected (authentication is required)")),
    ) as probe:
        ok, detail = await svc._verify_authenticated_access(_server(), MagicMock())
    assert ok is False
    assert "authentication is required" in detail
    probe.assert_awaited_once()


@pytest.mark.asyncio
async def test_verify_propagates_success():
    svc = MCPMonitoringService(db=MagicMock())
    with patch(
        "modules.mcp.monitoring.probe_authenticated_mcp_tool",
        new=AsyncMock(return_value=(True, None)),
    ):
        ok, detail = await svc._verify_authenticated_access(_server(), MagicMock())
    assert ok is True


def test_raise_auth_alert_appends_degraded_alert_once():
    svc = MCPMonitoringService(db=MagicMock())
    server = _server()
    metrics = MagicMock()
    metrics.server_name = "liminal-game"
    metrics.instance_name = "liminal-game-polygone"
    metrics.active_alerts = []
    metrics.alert_count_24h = 0
    with patch.object(svc, "_notify_alert"):
        svc._raise_auth_alert(server, metrics, "Authentication is required.")
        # Idempotent: a second call while the alert is active does not duplicate.
        svc._raise_auth_alert(server, metrics, "Authentication is required.")
    degraded = [a for a in svc._alerts if a.alert_type == AlertType.SERVER_DEGRADED]
    assert len(degraded) == 1
    assert degraded[0].details["reachable"] is True
