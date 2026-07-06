"""Tests for scheduled diagnostics MCP probe separation."""

from unittest.mock import MagicMock, patch

from modules.tasks.diagnostics_tasks import scheduled_health_check


@patch("modules.tasks.diagnostics_tasks._trigger_health_alert")
@patch("modules.services.external_mcp_readiness_service.run_external_mcp_readiness_probe")
@patch("modules.services.mcp_fleet_health.collect_mcp_fleet_health")
@patch("modules.services.platform_integrity_service.PlatformIntegrityService")
def test_scheduled_health_check_ignores_external_probe_for_status(
    mock_integrity_cls,
    mock_fleet,
    mock_external_probe,
    _alert,
):
    mock_integrity = MagicMock()
    mock_integrity.run_quick_check.return_value = MagicMock(
        database_ok=True,
        redis_ok=True,
        celery_ok=True,
    )
    mock_integrity_cls.return_value = mock_integrity

    mock_fleet.return_value = MagicMock(fleet_status="ok")

    external = MagicMock()
    external.status = "unhealthy"
    external.checks = []
    external.metrics = {}
    mock_external_probe.return_value = external

    db = MagicMock()
    with patch("modules.database.AdminSessionLocal", return_value=db):
        result = scheduled_health_check()

    assert result["status"] == "healthy"
    assert result["summary"]["checks_total"] == 3
    assert result["summary"]["external_mcp_ready"] is False
