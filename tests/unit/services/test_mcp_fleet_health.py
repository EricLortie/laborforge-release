"""Unit tests for MCP fleet health collection and deploy gate."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from modules.services.degradation_thresholds import (
    PLATFORM_THRESHOLDS,
    evaluate_threshold,
)
from modules.services.mcp_fleet_health import (
    MIN_FLEET_SAMPLE_SIZE,
    MCPFleetHealthSnapshot,
    _is_instance_unhealthy,
    apply_fleet_metrics_to_snapshot,
    collect_mcp_fleet_health,
    is_fleet_evaluation_suppressed,
)


def _instance(instance_id: int, status: str = "healthy", active: bool = True):
    inst = MagicMock()
    inst.id = instance_id
    inst.status = status
    inst.is_active = active
    return inst


class TestFleetEvaluationSuppressed:
    def test_env_flag_suppresses(self, monkeypatch):
        monkeypatch.setenv("MCP_FLEET_EVAL_SUPPRESSED", "1")
        suppressed, reason = is_fleet_evaluation_suppressed()
        assert suppressed is True
        assert reason == "MCP_FLEET_EVAL_SUPPRESSED"

    @patch("modules.seeding_gate.is_seeding_in_progress", return_value=True)
    @patch("modules.seeding_gate.is_in_warmup_period", return_value=False)
    def test_seeding_suppresses(self, _warmup, _seeding, monkeypatch):
        monkeypatch.delenv("MCP_FLEET_EVAL_SUPPRESSED", raising=False)
        suppressed, reason = is_fleet_evaluation_suppressed()
        assert suppressed is True
        assert reason == "seeding_in_progress"


class TestInstanceUnhealthy:
    def test_degradation_id_marks_unhealthy(self):
        inst = _instance(1, status="healthy")
        assert _is_instance_unhealthy(inst, {1}) is True

    def test_error_status_marks_unhealthy(self):
        inst = _instance(2, status="error")
        assert _is_instance_unhealthy(inst, set()) is True

    def test_healthy_status(self):
        inst = _instance(3, status="healthy")
        assert _is_instance_unhealthy(inst, set()) is False


class TestCollectMCPFleetHealth:
    @patch("modules.services.mcp_fleet_health.is_fleet_evaluation_suppressed", return_value=(False, None))
    @patch("modules.services.mcp_fleet_health.count_tools_discovered", return_value=100)
    @patch("modules.services.mcp_fleet_health._active_mcp_degradation_ids")
    def test_mixed_fleet_rates(self, mock_deg_ids, _tools, _suppressed):
        mock_deg_ids.return_value = {2, 3}
        db = MagicMock()
        instances = [
            _instance(1, "healthy"),
            _instance(2, "healthy"),
            _instance(3, "error"),
            _instance(4, "stopped"),
        ]
        db.query.return_value.filter.return_value.all.return_value = instances

        fleet = collect_mcp_fleet_health(db)

        assert fleet.enabled_instances == 4
        assert fleet.unhealthy_instances == 3
        assert fleet.healthy_instances == 1
        assert fleet.unhealthy_rate == 75.0
        assert fleet.mcp_tools_absent == 0.0
        assert fleet.fleet_status == "critical"

    @patch("modules.services.mcp_fleet_health.is_fleet_evaluation_suppressed", return_value=(False, None))
    @patch("modules.services.mcp_fleet_health.count_tools_discovered", return_value=0)
    @patch("modules.services.mcp_fleet_health._active_mcp_degradation_ids", return_value=set())
    def test_tools_absent_trips_absent_metric(self, _deg, _tools, _suppressed):
        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = [
            _instance(i, "healthy") for i in range(MIN_FLEET_SAMPLE_SIZE)
        ]

        fleet = collect_mcp_fleet_health(db)

        assert fleet.mcp_tools_absent == 1.0
        assert fleet.passes_deploy_gate is False
        assert "tools absent" in (fleet.deploy_gate_failure_reason() or "").lower()

    @patch("modules.services.mcp_fleet_health.is_fleet_evaluation_suppressed", return_value=(True, "warmup"))
    def test_suppressed_skips_absent_metric(self, _suppressed):
        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = [
            _instance(i, "error") for i in range(10)
        ]

        fleet = collect_mcp_fleet_health(db)

        assert fleet.evaluation_suppressed is True
        assert fleet.mcp_tools_absent == 0.0
        assert fleet.fleet_status == "ok"


class TestApplyFleetMetrics:
    def test_writes_threshold_metrics(self):
        metrics: dict = {}
        sample_sizes: dict = {}
        fleet = MCPFleetHealthSnapshot(
            enabled_instances=10,
            unhealthy_instances=6,
            unhealthy_rate=60.0,
            tools_discovered=50,
            mcp_tools_absent=0.0,
        )
        apply_fleet_metrics_to_snapshot(metrics, sample_sizes, fleet)
        assert metrics["mcp_fleet_unhealthy_rate"] == 60.0
        assert metrics["mcp_tools_absent"] == 0.0
        assert sample_sizes["mcp_fleet_unhealthy_rate"] == 10


class TestPlatformThresholds:
    def test_fleet_rate_critical_at_50_percent(self):
        threshold = PLATFORM_THRESHOLDS["mcp_fleet_unhealthy_rate"]
        status = evaluate_threshold(threshold, 50.0, sample_size=10)
        assert status is not None
        assert status.value == "disabled"

    def test_fleet_rate_warning_at_25_percent(self):
        threshold = PLATFORM_THRESHOLDS["mcp_fleet_unhealthy_rate"]
        status = evaluate_threshold(threshold, 25.0, sample_size=10)
        assert status is not None
        assert status.value == "degraded"

    def test_single_instance_unhealthy_does_not_hit_platform_critical(self):
        threshold = PLATFORM_THRESHOLDS["mcp_fleet_unhealthy_rate"]
        # 1 of 10 = 10%
        status = evaluate_threshold(threshold, 10.0, sample_size=10)
        assert status is not None
        assert status.value == "healthy"

    def test_tools_absent_threshold(self):
        threshold = PLATFORM_THRESHOLDS["mcp_tools_absent"]
        status = evaluate_threshold(threshold, 1.0, sample_size=10)
        assert status is not None
        assert status.value == "disabled"

    def test_integrity_failures_threshold_removed(self):
        assert "integrity_check_failures" not in PLATFORM_THRESHOLDS
