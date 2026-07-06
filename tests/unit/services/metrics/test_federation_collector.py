"""
Tests for FederationMetricsCollector

Tests the federation and ActivityPub metrics collection.
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from modules.services.metrics.federation import FederationMetricsCollector


class TestFederationMetricsCollectorInstantiation:
    """Tests for FederationMetricsCollector initialization."""

    def test_collector_instantiates(self):
        """Collector should instantiate with db session."""
        mock_db = MagicMock()
        collector = FederationMetricsCollector(mock_db)
        assert collector.db == mock_db


class TestFederationMetricsCollect:
    """Tests for FederationMetricsCollector.collect() method."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = MagicMock()
        db.query.return_value.count.return_value = 0
        db.query.return_value.filter.return_value.count.return_value = 0
        db.query.return_value.filter.return_value.scalar.return_value = None
        return db

    @pytest.fixture
    def collector(self, mock_db):
        """Create a collector instance."""
        return FederationMetricsCollector(mock_db)

    def test_collect_returns_dict(self, collector):
        """Collect should return a dictionary."""
        result = collector.collect()
        assert isinstance(result, dict)

    def test_collect_has_required_keys(self, collector):
        """Collect should return all required metric keys."""
        result = collector.collect()

        required_keys = [
            "peers_total",
            "peers_reachable",
            "peers_blocked",
            "peers_trusted",
            "peers_verified",
            "seed_servers",
            "invocations_total",
            "invocations_successful",
            "invocations_failed",
            "invocations_recent",
            "invocations_success_rate",
            "avg_response_time_ms",
            "avg_reputation_score",
            "activitypub_actors_total",
            "activitypub_actors_local",
            "activitypub_actors_remote",
            "activitypub_followers",
            "activitypub_following",
            "time_range",
            "collected_at",
        ]

        for key in required_keys:
            assert key in result, f"Missing key: {key}"

    def test_collect_calculates_success_rate(self, collector):
        """Should calculate invocation success rate correctly."""
        result = collector.collect()

        # With zero invocations, rate should be 0
        assert result["invocations_success_rate"] == 0.0


class TestFederationMetricsPublicFilter:
    """Tests for FederationMetricsCollector.get_public_metrics() method."""

    @pytest.fixture
    def collector(self):
        """Create a collector instance."""
        return FederationMetricsCollector(MagicMock())

    def test_get_public_metrics_returns_dict(self, collector):
        """get_public_metrics should return a dictionary."""
        full_metrics = {
            "peers_total": 50,
            "peers_reachable": 45,
            "peers_blocked": 2,
            "invocations_total": 1000,
            "invocations_success_rate": 0.95,
            "avg_response_time_ms": 150.5,
            "activitypub_actors_total": 100,
            "activitypub_followers": 500,
        }

        result = collector.get_public_metrics(full_metrics)
        assert isinstance(result, dict)

    def test_get_public_metrics_has_camel_case_keys(self, collector):
        """Public metrics should use camelCase keys for frontend."""
        full_metrics = {
            "peers_total": 50,
            "peers_reachable": 45,
            "peers_blocked": 2,
            "invocations_total": 1000,
            "invocations_success_rate": 0.95,
            "avg_response_time_ms": 150.5,
            "activitypub_actors_total": 100,
            "activitypub_followers": 500,
        }

        result = collector.get_public_metrics(full_metrics)

        assert "peersTotal" in result
        assert "peersReachable" in result
        assert "invocationsSuccessRate" in result
        assert "activityPubActors" in result

    def test_get_public_metrics_maps_values_correctly(self, collector):
        """Values should be mapped correctly."""
        full_metrics = {
            "peers_total": 50,
            "peers_reachable": 45,
            "peers_blocked": 2,
            "invocations_total": 1000,
            "invocations_success_rate": 0.95,
            "avg_response_time_ms": 150.5,
            "activitypub_actors_total": 100,
            "activitypub_followers": 500,
        }

        result = collector.get_public_metrics(full_metrics)

        assert result["peersTotal"] == 50
        assert result["peersReachable"] == 45
        assert result["peersBlocked"] == 2
        assert result["invocationsTotal"] == 1000
        assert result["invocationsSuccessRate"] == 0.95
        assert result["avgResponseTimeMs"] == 150.5
        assert result["activityPubActors"] == 100
        assert result["activityPubFollowers"] == 500

    def test_get_public_metrics_handles_missing_keys(self, collector):
        """Should handle missing keys gracefully."""
        result = collector.get_public_metrics({})

        assert result["peersTotal"] == 0
        assert result["invocationsTotal"] == 0
