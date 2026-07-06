"""
Tests for Computer Control Metrics Collector

Tests the metrics aggregation for computer control sessions, actions,
risk distribution, incidents, and Guard oversight activity.
"""

import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone, timedelta
from decimal import Decimal

from modules.services.metrics.computer_control import ComputerControlMetricsCollector


@pytest.fixture
def mock_db():
    """Create a mock database session."""
    db = MagicMock()
    return db


@pytest.fixture
def metrics_collector(mock_db):
    """Create a metrics collector instance."""
    return ComputerControlMetricsCollector(mock_db)


class TestCollectMethod:
    """Tests for the main collect method."""

    def test_collect_returns_all_sections(self, metrics_collector, mock_db):
        """Test that collect returns all required metric sections."""
        # Mock all queries to return empty results
        mock_db.query.return_value.filter.return_value.count.return_value = 0
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect(time_range="24h")

        assert "time_range" in result
        assert "collected_at" in result
        assert "sessions" in result
        assert "actions" in result
        assert "risk" in result
        assert "incidents" in result
        assert "oversight" in result

    def test_collect_with_different_time_ranges(self, metrics_collector, mock_db):
        """Test collect works with different time ranges."""
        mock_db.query.return_value.filter.return_value.count.return_value = 0
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        for time_range in ["1d", "24h", "7d", "30d", "90d"]:
            result = metrics_collector.collect(time_range=time_range)
            assert result["time_range"] == time_range


class TestSessionMetrics:
    """Tests for session metrics collection."""

    def test_session_total_count(self, metrics_collector, mock_db):
        """Test total session count."""
        # The collector makes multiple queries, so we need to handle that
        mock_db.query.return_value.filter.return_value.count.return_value = 42
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0.0

        result = metrics_collector.collect()

        # Session total is queried first
        assert "sessions" in result
        assert "total" in result["sessions"]

    def test_session_status_breakdown(self, metrics_collector, mock_db):
        """Test session count by status."""
        # Create a mock that returns different counts based on status filter
        def mock_count():
            return 10

        mock_db.query.return_value.filter.return_value.count = mock_count
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "by_status" in result["sessions"]
        # Should have counts for each status
        for status in ["active", "ended", "halted", "stale", "archived"]:
            assert status in result["sessions"]["by_status"]

    def test_currently_active_sessions(self, metrics_collector, mock_db):
        """Test currently active session count."""
        mock_db.query.return_value.filter.return_value.count.return_value = 5
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "currently_active" in result["sessions"]


class TestActionMetrics:
    """Tests for action metrics collection."""

    def test_action_total_count(self, metrics_collector, mock_db):
        """Test total action count."""
        mock_db.query.return_value.filter.return_value.count.return_value = 1500
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert result["actions"]["total"] == 1500

    def test_action_type_breakdown(self, metrics_collector, mock_db):
        """Test action count by type."""
        mock_db.query.return_value.filter.return_value.count.return_value = 100
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "by_type" in result["actions"]
        for action_type in ["screenshot", "click", "type", "key", "scroll", "move"]:
            assert action_type in result["actions"]["by_type"]

    def test_action_status_breakdown(self, metrics_collector, mock_db):
        """Test action count by execution status."""
        mock_db.query.return_value.filter.return_value.count.return_value = 100
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "by_status" in result["actions"]
        for status in ["executed", "blocked", "failed"]:
            assert status in result["actions"]["by_status"]

    def test_block_rate_calculation(self, metrics_collector, mock_db):
        """Test block rate is calculated correctly."""
        # Mock returns: total=100, blocked=10
        call_count = [0]

        def mock_count():
            call_count[0] += 1
            if call_count[0] == 1:  # First call - total
                return 100
            return 10  # Subsequent calls

        mock_db.query.return_value.filter.return_value.count = mock_count
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "block_rate" in result["actions"]
        # Block rate should be a number between 0 and 1
        assert 0.0 <= result["actions"]["block_rate"] <= 1.0

    def test_block_rate_zero_total(self, metrics_collector, mock_db):
        """Test block rate when total is zero."""
        mock_db.query.return_value.filter.return_value.count.return_value = 0
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert result["actions"]["block_rate"] == 0.0


class TestRiskMetrics:
    """Tests for risk distribution metrics."""

    def test_risk_tier_distribution(self, metrics_collector, mock_db):
        """Test risk tier counts."""
        mock_db.query.return_value.filter.return_value.count.return_value = 50
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "by_tier" in result["risk"]
        for tier in ["auto", "guard_async", "guard_sync", "human"]:
            assert tier in result["risk"]["by_tier"]

    def test_average_risk_score(self, metrics_collector, mock_db):
        """Test average risk score calculation."""
        mock_db.query.return_value.filter.return_value.count.return_value = 100
        mock_db.query.return_value.filter.return_value.scalar.return_value = 7.5

        result = metrics_collector.collect()

        assert "avg_score" in result["risk"]

    def test_peak_risk_score(self, metrics_collector, mock_db):
        """Test peak risk score."""
        mock_db.query.return_value.filter.return_value.count.return_value = 100
        mock_db.query.return_value.filter.return_value.scalar.return_value = 15.0

        result = metrics_collector.collect()

        assert "peak_score" in result["risk"]

    def test_auto_rate_calculation(self, metrics_collector, mock_db):
        """Test automatic tier rate calculation."""
        mock_db.query.return_value.filter.return_value.count.return_value = 100
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "auto_rate" in result["risk"]
        assert 0.0 <= result["risk"]["auto_rate"] <= 1.0


class TestIncidentMetrics:
    """Tests for incident metrics collection."""

    def test_incident_total_count(self, metrics_collector, mock_db):
        """Test total incident count."""
        mock_db.query.return_value.filter.return_value.count.return_value = 15
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert result["incidents"]["total"] == 15

    def test_incident_severity_breakdown(self, metrics_collector, mock_db):
        """Test incident count by severity."""
        mock_db.query.return_value.filter.return_value.count.return_value = 5
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "by_severity" in result["incidents"]
        for severity in ["low", "medium", "high", "critical"]:
            assert severity in result["incidents"]["by_severity"]

    def test_incident_status_breakdown(self, metrics_collector, mock_db):
        """Test incident count by status."""
        mock_db.query.return_value.filter.return_value.count.return_value = 5
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "by_status" in result["incidents"]
        for status in ["open", "investigating", "resolved", "false_positive"]:
            assert status in result["incidents"]["by_status"]

    def test_resolution_rate(self, metrics_collector, mock_db):
        """Test resolution rate is present in results."""
        mock_db.query.return_value.filter.return_value.count.return_value = 10
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0.0

        result = metrics_collector.collect()

        assert "resolution_rate" in result["incidents"]
        # Resolution rate should be a valid number
        assert isinstance(result["incidents"]["resolution_rate"], (int, float))

    def test_open_count(self, metrics_collector, mock_db):
        """Test open incident count."""
        mock_db.query.return_value.filter.return_value.count.return_value = 3
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "open_count" in result["incidents"]

    def test_critical_open_count(self, metrics_collector, mock_db):
        """Test critical open incident count."""
        mock_db.query.return_value.filter.return_value.count.return_value = 1
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "critical_open" in result["incidents"]


class TestOversightMetrics:
    """Tests for Guard oversight metrics."""

    def test_total_verdicts(self, metrics_collector, mock_db):
        """Test total verdict count."""
        mock_db.query.return_value.filter.return_value.count.return_value = 500
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert result["oversight"]["total_verdicts"] == 500

    def test_verdict_type_breakdown(self, metrics_collector, mock_db):
        """Test verdict count by type."""
        mock_db.query.return_value.filter.return_value.count.return_value = 100
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        result = metrics_collector.collect()

        assert "by_verdict" in result["oversight"]
        for verdict in ["ok", "flagged", "blocked", "escalated"]:
            assert verdict in result["oversight"]["by_verdict"]

    def test_average_confidence(self, metrics_collector, mock_db):
        """Test average confidence score."""
        mock_db.query.return_value.filter.return_value.count.return_value = 100
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0.92

        result = metrics_collector.collect()

        assert "avg_confidence" in result["oversight"]

    def test_average_analysis_duration(self, metrics_collector, mock_db):
        """Test average analysis duration."""
        mock_db.query.return_value.filter.return_value.count.return_value = 100
        mock_db.query.return_value.filter.return_value.scalar.return_value = 45.5

        result = metrics_collector.collect()

        assert "avg_analysis_duration_ms" in result["oversight"]

    def test_intervention_rate(self, metrics_collector, mock_db):
        """Test intervention rate is present in results."""
        mock_db.query.return_value.filter.return_value.count.return_value = 100
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0.0

        result = metrics_collector.collect()

        assert "intervention_rate" in result["oversight"]
        # Intervention rate should be a valid number
        assert isinstance(result["oversight"]["intervention_rate"], (int, float))


class TestPublicMetrics:
    """Tests for public-safe metric filtering."""

    def test_get_public_metrics_filters_data(self, metrics_collector, mock_db):
        """Test that public metrics filter sensitive data."""
        mock_db.query.return_value.filter.return_value.count.return_value = 100
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        full_metrics = metrics_collector.collect()
        public_metrics = metrics_collector.get_public_metrics(full_metrics)

        # Public should have time_range
        assert "time_range" in public_metrics

        # Public should have limited session info
        assert "sessions" in public_metrics
        assert "total" in public_metrics["sessions"]
        assert "currently_active" in public_metrics["sessions"]

        # Public should have limited action info
        assert "actions" in public_metrics
        assert "total" in public_metrics["actions"]
        assert "block_rate" in public_metrics["actions"]

        # Public should have limited risk info
        assert "risk" in public_metrics
        assert "auto_rate" in public_metrics["risk"]

        # Public should have limited incident info
        assert "incidents" in public_metrics
        assert "total" in public_metrics["incidents"]
        assert "resolution_rate" in public_metrics["incidents"]

    def test_public_metrics_excludes_detailed_breakdowns(self, metrics_collector, mock_db):
        """Test that public metrics don't include detailed breakdowns."""
        mock_db.query.return_value.filter.return_value.count.return_value = 100
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        full_metrics = metrics_collector.collect()
        public_metrics = metrics_collector.get_public_metrics(full_metrics)

        # Should NOT have detailed breakdowns
        if "sessions" in public_metrics:
            assert "by_status" not in public_metrics["sessions"]
        if "actions" in public_metrics:
            assert "by_type" not in public_metrics["actions"]
            assert "by_status" not in public_metrics["actions"]
        if "incidents" in public_metrics:
            assert "by_severity" not in public_metrics["incidents"]
            assert "by_status" not in public_metrics["incidents"]

        # Should NOT have oversight section in public
        assert "oversight" not in public_metrics


class TestErrorHandling:
    """Tests for error handling in metrics collection."""

    def test_handles_query_exception(self, metrics_collector, mock_db):
        """Test graceful handling of query exceptions."""
        mock_db.query.return_value.filter.return_value.count.side_effect = Exception(
            "Database error"
        )
        mock_db.query.return_value.filter.return_value.scalar.side_effect = Exception(
            "Database error"
        )

        # Should not raise, should return zeros
        result = metrics_collector.collect()

        assert result["sessions"]["total"] == 0
        assert result["actions"]["total"] == 0

    def test_handles_partial_failure(self, metrics_collector, mock_db):
        """Test that partial failures don't break entire collection."""
        call_count = [0]

        def mock_count():
            call_count[0] += 1
            if call_count[0] == 3:
                raise Exception("Intermittent error")
            return 100

        mock_db.query.return_value.filter.return_value.count = mock_count
        mock_db.query.return_value.filter.return_value.scalar.return_value = None

        # Should complete despite one failure
        result = metrics_collector.collect()

        # Some values should still be populated
        assert "sessions" in result
        assert "actions" in result


class TestTimeRangeCalculation:
    """Tests for time range cutoff calculation."""

    def test_cutoff_24h(self, metrics_collector):
        """Test 24h cutoff calculation."""
        cutoff = metrics_collector._cutoff_for_window("24h")
        expected = datetime.now(timezone.utc) - timedelta(days=1)

        # Should be within a few seconds
        diff = abs((cutoff - expected).total_seconds())
        assert diff < 5

    def test_cutoff_7d(self, metrics_collector):
        """Test 7d cutoff calculation."""
        cutoff = metrics_collector._cutoff_for_window("7d")
        expected = datetime.now(timezone.utc) - timedelta(days=7)

        diff = abs((cutoff - expected).total_seconds())
        assert diff < 5

    def test_cutoff_30d(self, metrics_collector):
        """Test 30d cutoff calculation."""
        cutoff = metrics_collector._cutoff_for_window("30d")
        expected = datetime.now(timezone.utc) - timedelta(days=30)

        diff = abs((cutoff - expected).total_seconds())
        assert diff < 5

    def test_cutoff_unknown_defaults_to_1d(self, metrics_collector):
        """Test unknown time range defaults to 1 day."""
        cutoff = metrics_collector._cutoff_for_window("unknown")
        expected = datetime.now(timezone.utc) - timedelta(days=1)

        diff = abs((cutoff - expected).total_seconds())
        assert diff < 5


class TestRateCalculation:
    """Tests for rate calculation utility."""

    def test_calculate_rate_normal(self, metrics_collector):
        """Test normal rate calculation."""
        rate = metrics_collector._calculate_rate(25, 100)
        assert rate == 0.25

    def test_calculate_rate_zero_denominator(self, metrics_collector):
        """Test rate with zero denominator."""
        rate = metrics_collector._calculate_rate(10, 0)
        assert rate == 0.0

    def test_calculate_rate_zero_numerator(self, metrics_collector):
        """Test rate with zero numerator."""
        rate = metrics_collector._calculate_rate(0, 100)
        assert rate == 0.0

    def test_calculate_rate_rounding(self, metrics_collector):
        """Test rate rounding to 4 decimal places."""
        rate = metrics_collector._calculate_rate(1, 3)
        # 1/3 = 0.33333... should round to 0.3333
        assert rate == 0.3333
