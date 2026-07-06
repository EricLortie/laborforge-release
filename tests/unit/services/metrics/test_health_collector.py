"""
Tests for HealthMetricsCollector

Tests the provider health and degradation metrics collection.
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from modules.services.metrics.health import HealthMetricsCollector


class TestHealthMetricsCollectorInstantiation:
    """Tests for HealthMetricsCollector initialization."""

    def test_collector_instantiates(self):
        """Collector should instantiate with db session."""
        mock_db = MagicMock()
        collector = HealthMetricsCollector(mock_db)
        assert collector.db == mock_db


class TestHealthMetricsCollect:
    """Tests for HealthMetricsCollector.collect() method."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = MagicMock()
        db.query.return_value.count.return_value = 0
        db.query.return_value.filter.return_value.count.return_value = 0
        db.query.return_value.scalar.return_value = 0
        db.query.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter.return_value.group_by.return_value.all.return_value = []
        return db

    @pytest.fixture
    def collector(self, mock_db):
        """Create a collector instance."""
        return HealthMetricsCollector(mock_db)

    def test_collect_returns_dict(self, collector):
        """Collect should return a dictionary."""
        result = collector.collect()
        assert isinstance(result, dict)

    def test_collect_has_required_keys(self, collector):
        """Collect should return all required metric keys."""
        result = collector.collect()

        required_keys = [
            "providers_total",
            "providers_healthy",
            "health_windows_total",
            "health_windows_recent",
            "total_calls",
            "successful_calls",
            "failed_calls",
            "rate_limited_calls",
            "auth_error_calls",
            "avg_success_rate",
            "avg_latency_ms",
            "max_latency_ms",
            "p95_latency_ms",
            "circuit_breakers_total",
            "circuit_breakers_closed",
            "circuit_breakers_open",
            "circuit_breakers_half_open",
            "degradation_states_total",
            "degradation_healthy",
            "degradation_degraded",
            "degradation_disabled",
            "degradation_maintenance",
            "degraded_agents",
            "degraded_ecosystems",
            "provider_health",
            "time_range",
            "collected_at",
        ]

        for key in required_keys:
            assert key in result, f"Missing key: {key}"

    def test_collect_returns_zeros_for_empty_db(self, collector):
        """Should return zeros when database is empty."""
        result = collector.collect()

        assert result["providers_total"] == 0
        assert result["circuit_breakers_open"] == 0
        assert result["degraded_agents"] == 0

    def test_collect_includes_time_range(self, collector):
        """Should include the time_range parameter."""
        result = collector.collect(time_range="7d")
        assert result["time_range"] == "7d"


class TestHealthMetricsPublicFilter:
    """Tests for HealthMetricsCollector.get_public_metrics() method."""

    @pytest.fixture
    def collector(self):
        """Create a collector instance."""
        return HealthMetricsCollector(MagicMock())

    def test_get_public_metrics_returns_dict(self, collector):
        """get_public_metrics should return a dictionary."""
        full_metrics = {
            "providers_total": 10,
            "providers_healthy": 8,
            "circuit_breakers_open": 2,
            "avg_success_rate": 0.95,
            "avg_latency_ms": 150.5,
            "degraded_agents": 3,
            "degraded_ecosystems": 1,
            "provider_health": {"openai": {"success_rate": 0.99}},
        }

        result = collector.get_public_metrics(full_metrics)
        assert isinstance(result, dict)

    def test_get_public_metrics_excludes_per_provider_details(self, collector):
        """Public metrics should exclude per-provider breakdowns."""
        full_metrics = {
            "providers_total": 10,
            "providers_healthy": 8,
            "circuit_breakers_open": 2,
            "avg_success_rate": 0.95,
            "avg_latency_ms": 150.5,
            "degraded_agents": 3,
            "degraded_ecosystems": 1,
            "provider_health": {
                "openai": {"success_rate": 0.99, "latency": 100},
                "anthropic": {"success_rate": 0.98, "latency": 120},
            },
        }

        result = collector.get_public_metrics(full_metrics)

        # Should NOT include per-provider details
        assert "provider_health" not in result
        assert "providerHealth" not in result

    def test_get_public_metrics_has_camel_case_keys(self, collector):
        """Public metrics should use camelCase keys for frontend."""
        full_metrics = {
            "providers_total": 10,
            "providers_healthy": 8,
            "circuit_breakers_open": 2,
            "avg_success_rate": 0.95,
            "avg_latency_ms": 150.5,
            "degraded_agents": 3,
            "degraded_ecosystems": 1,
        }

        result = collector.get_public_metrics(full_metrics)

        assert "providersTotal" in result
        assert "providersHealthy" in result
        assert "circuitBreakersOpen" in result
        assert "avgSuccessRate" in result
        assert "avgLatencyMs" in result
        assert "degradedAgents" in result
        assert "degradedEcosystems" in result

    def test_get_public_metrics_maps_values_correctly(self, collector):
        """Values should be mapped correctly."""
        full_metrics = {
            "providers_total": 10,
            "providers_healthy": 8,
            "circuit_breakers_open": 2,
            "avg_success_rate": 0.95,
            "avg_latency_ms": 150.5,
            "degraded_agents": 3,
            "degraded_ecosystems": 1,
        }

        result = collector.get_public_metrics(full_metrics)

        assert result["providersTotal"] == 10
        assert result["providersHealthy"] == 8
        assert result["circuitBreakersOpen"] == 2
        assert result["avgSuccessRate"] == 0.95
        assert result["avgLatencyMs"] == 150.5
        assert result["degradedAgents"] == 3
        assert result["degradedEcosystems"] == 1

    def test_get_public_metrics_handles_missing_keys(self, collector):
        """Should handle missing keys gracefully."""
        result = collector.get_public_metrics({})

        assert result["providersTotal"] == 0
        assert result["providersHealthy"] == 0
        assert result["circuitBreakersOpen"] == 0
        assert result["avgSuccessRate"] == 0.0
