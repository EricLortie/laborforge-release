"""
Tests for BaseMetricsCollector

Tests the base collector class and its utility methods.
"""

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

from modules.services.metrics.base import BaseMetricsCollector


class ConcreteCollector(BaseMetricsCollector):
    """Concrete implementation for testing abstract base class."""

    def collect(self, time_range: str = "24h"):
        return {"test": "data", "time_range": time_range}


class TestBaseMetricsCollector:
    """Tests for BaseMetricsCollector base class."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return MagicMock()

    @pytest.fixture
    def collector(self, mock_db):
        """Create a concrete collector instance."""
        return ConcreteCollector(mock_db)

    def test_collector_instantiation(self, collector, mock_db):
        """Collector should instantiate with db session."""
        assert collector.db == mock_db

    def test_collect_returns_dict(self, collector):
        """Collect method should return a dictionary."""
        result = collector.collect()
        assert isinstance(result, dict)
        assert "test" in result

    def test_collect_accepts_time_range(self, collector):
        """Collect method should accept time_range parameter."""
        result = collector.collect(time_range="7d")
        assert result["time_range"] == "7d"

    def test_get_public_metrics_default(self, collector):
        """Default get_public_metrics returns full metrics."""
        full_metrics = {"key1": "value1", "key2": "value2"}
        public_metrics = collector.get_public_metrics(full_metrics)
        assert public_metrics == full_metrics


class TestCutoffCalculation:
    """Tests for _cutoff_for_window method."""

    @pytest.fixture
    def collector(self):
        """Create a collector instance."""
        return ConcreteCollector(MagicMock())

    def test_cutoff_24h(self, collector):
        """24h window should return cutoff 24 hours ago."""
        now = datetime.now(timezone.utc)
        cutoff = collector._cutoff_for_window("24h")

        # Should be approximately 24 hours ago (within a few seconds)
        expected = now - timedelta(days=1)
        assert abs((cutoff - expected).total_seconds()) < 5

    def test_cutoff_1d(self, collector):
        """1d window should be same as 24h."""
        cutoff_24h = collector._cutoff_for_window("24h")
        cutoff_1d = collector._cutoff_for_window("1d")

        # Both should be approximately the same (within a second)
        assert abs((cutoff_24h - cutoff_1d).total_seconds()) < 1

    def test_cutoff_7d(self, collector):
        """7d window should return cutoff 7 days ago."""
        now = datetime.now(timezone.utc)
        cutoff = collector._cutoff_for_window("7d")

        expected = now - timedelta(days=7)
        assert abs((cutoff - expected).total_seconds()) < 5

    def test_cutoff_30d(self, collector):
        """30d window should return cutoff 30 days ago."""
        now = datetime.now(timezone.utc)
        cutoff = collector._cutoff_for_window("30d")

        expected = now - timedelta(days=30)
        assert abs((cutoff - expected).total_seconds()) < 5

    def test_cutoff_90d(self, collector):
        """90d window should return cutoff 90 days ago."""
        now = datetime.now(timezone.utc)
        cutoff = collector._cutoff_for_window("90d")

        expected = now - timedelta(days=90)
        assert abs((cutoff - expected).total_seconds()) < 5

    def test_cutoff_unknown_defaults_to_1d(self, collector):
        """Unknown window should default to 1 day."""
        cutoff_unknown = collector._cutoff_for_window("unknown")
        cutoff_1d = collector._cutoff_for_window("1d")

        # Should be approximately the same
        assert abs((cutoff_unknown - cutoff_1d).total_seconds()) < 1


class TestSafeCount:
    """Tests for _safe_count method."""

    @pytest.fixture
    def collector(self):
        """Create a collector instance."""
        return ConcreteCollector(MagicMock())

    def test_safe_count_returns_value(self, collector):
        """Should return the count from the function."""
        result = collector._safe_count("test", lambda: 42)
        assert result == 42

    def test_safe_count_handles_none(self, collector):
        """Should return 0 when function returns None."""
        result = collector._safe_count("test", lambda: None)
        assert result == 0

    def test_safe_count_handles_exception(self, collector):
        """Should return 0 and log warning on exception."""
        def raise_error():
            raise ValueError("Test error")

        result = collector._safe_count("test", raise_error)
        assert result == 0

    def test_safe_count_calls_rollback_on_error(self, collector):
        """Should call db.rollback() on exception."""
        def raise_error():
            raise ValueError("Test error")

        collector._safe_count("test", raise_error)
        collector.db.rollback.assert_called()


class TestSafeFloat:
    """Tests for _safe_float method."""

    @pytest.fixture
    def collector(self):
        """Create a collector instance."""
        return ConcreteCollector(MagicMock())

    def test_safe_float_returns_value(self, collector):
        """Should return the float from the function."""
        result = collector._safe_float("test", lambda: 3.14)
        assert result == 3.14

    def test_safe_float_handles_none(self, collector):
        """Should return default when function returns None."""
        result = collector._safe_float("test", lambda: None, default=0.0)
        assert result == 0.0

    def test_safe_float_custom_default(self, collector):
        """Should use custom default value."""
        result = collector._safe_float("test", lambda: None, default=99.9)
        assert result == 99.9

    def test_safe_float_handles_exception(self, collector):
        """Should return default on exception."""
        def raise_error():
            raise ValueError("Test error")

        result = collector._safe_float("test", raise_error, default=0.5)
        assert result == 0.5


class TestCalculateRate:
    """Tests for _calculate_rate method."""

    @pytest.fixture
    def collector(self):
        """Create a collector instance."""
        return ConcreteCollector(MagicMock())

    def test_calculate_rate_normal(self, collector):
        """Should calculate correct rate."""
        result = collector._calculate_rate(75, 100)
        assert result == 0.75

    def test_calculate_rate_zero_denominator(self, collector):
        """Should return 0 when denominator is 0."""
        result = collector._calculate_rate(10, 0)
        assert result == 0.0

    def test_calculate_rate_rounds_to_4_decimals(self, collector):
        """Should round to 4 decimal places."""
        result = collector._calculate_rate(1, 3)  # 0.333333...
        assert result == 0.3333

    def test_calculate_rate_full_rate(self, collector):
        """Should return 1.0 for full rate."""
        result = collector._calculate_rate(100, 100)
        assert result == 1.0

    def test_calculate_rate_zero_numerator(self, collector):
        """Should return 0 when numerator is 0."""
        result = collector._calculate_rate(0, 100)
        assert result == 0.0
