"""
Tests for CostMetricsCollector

Tests the cost, quota, and budget metrics collection.
"""

import pytest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock

from modules.services.metrics.costs import CostMetricsCollector


class TestCostMetricsCollectorInstantiation:
    """Tests for CostMetricsCollector initialization."""

    def test_collector_instantiates(self):
        """Collector should instantiate with db session."""
        mock_db = MagicMock()
        collector = CostMetricsCollector(mock_db)
        assert collector.db == mock_db


class TestCostMetricsCollect:
    """Tests for CostMetricsCollector.collect() method."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = MagicMock()
        db.query.return_value.count.return_value = 0
        db.query.return_value.filter.return_value.count.return_value = 0
        db.query.return_value.filter.return_value.scalar.return_value = None
        db.query.return_value.filter.return_value.group_by.return_value.all.return_value = []
        db.query.return_value.filter.return_value.all.return_value = []
        db.query.return_value.group_by.return_value.all.return_value = []
        return db

    @pytest.fixture
    def collector(self, mock_db):
        """Create a collector instance."""
        return CostMetricsCollector(mock_db)

    def test_collect_returns_dict(self, collector):
        """Collect should return a dictionary."""
        result = collector.collect()
        assert isinstance(result, dict)

    def test_collect_has_required_keys(self, collector):
        """Collect should return all required metric keys."""
        result = collector.collect()

        required_keys = [
            "llm_cost_records_total",
            "total_llm_cost_usd",
            "recent_llm_cost_usd",
            "cost_by_provider",
            "cost_by_modality",
            "pricing_known",
            "pricing_unknown",
            "pricing_estimated",
            "unified_cost_records_total",
            "total_input_tokens",
            "total_output_tokens",
            "quotas_total",
            "quota_utilization_pct",
            "budgets_total",
            "budgets_active",
            "budget_remaining_pct",
            "cache_hit_rate",
            "time_range",
            "collected_at",
        ]

        for key in required_keys:
            assert key in result, f"Missing key: {key}"

    def test_collect_returns_zeros_for_empty_db(self, collector):
        """Should return zeros when database is empty."""
        result = collector.collect()

        assert result["llm_cost_records_total"] == 0
        assert result["total_llm_cost_usd"] == 0.0
        assert result["cost_by_provider"] == {}
        assert result["cost_by_modality"] == {}

    def test_collect_includes_time_range(self, collector):
        """Should include the time_range parameter."""
        result = collector.collect(time_range="7d")
        assert result["time_range"] == "7d"


class TestCostMetricsPublicFilter:
    """Tests for CostMetricsCollector.get_public_metrics() method."""

    @pytest.fixture
    def collector(self):
        """Create a collector instance."""
        return CostMetricsCollector(MagicMock())

    def test_get_public_metrics_returns_dict(self, collector):
        """get_public_metrics should return a dictionary."""
        full_metrics = {
            "llm_cost_records_total": 1000,
            "total_llm_cost_usd": 150.50,
            "cost_by_provider": {"openai": 100.0, "anthropic": 50.50},
            "pricing_known": 800,
            "pricing_unknown": 200,
            "quota_utilization_pct": 75.5,
            "budget_remaining_pct": 50.0,
            "cache_hit_rate": 30.5,
        }

        result = collector.get_public_metrics(full_metrics)
        assert isinstance(result, dict)

    def test_get_public_metrics_excludes_dollar_amounts(self, collector):
        """Public metrics should exclude actual dollar amounts."""
        full_metrics = {
            "llm_cost_records_total": 1000,
            "total_llm_cost_usd": 150.50,
            "recent_llm_cost_usd": 25.00,
            "cost_by_provider": {"openai": 100.0, "anthropic": 50.50},
            "cost_by_modality": {"llm": 120.0, "embedding": 30.50},
            "pricing_known": 800,
            "pricing_unknown": 200,
            "quota_utilization_pct": 75.5,
            "budget_remaining_pct": 50.0,
            "cache_hit_rate": 30.5,
        }

        result = collector.get_public_metrics(full_metrics)

        # Should NOT include dollar amounts
        assert "total_llm_cost_usd" not in result
        assert "totalLlmCostUsd" not in result
        assert "cost_by_provider" not in result
        assert "costByProvider" not in result
        assert "cost_by_modality" not in result
        assert "costByModality" not in result

    def test_get_public_metrics_includes_safe_metrics(self, collector):
        """Public metrics should include safe percentages and counts."""
        full_metrics = {
            "llm_cost_records_total": 1000,
            "pricing_known": 800,
            "pricing_unknown": 200,
            "quota_utilization_pct": 75.5,
            "budget_remaining_pct": 50.0,
            "cache_hit_rate": 30.5,
        }

        result = collector.get_public_metrics(full_metrics)

        # Should include safe metrics with camelCase
        assert "cacheHitRate" in result
        assert "quotaUtilizationPct" in result
        assert "budgetRemainingPct" in result
        assert "costRecordsTotal" in result
        assert "pricingKnown" in result
        assert "pricingUnknown" in result

    def test_get_public_metrics_maps_values_correctly(self, collector):
        """Values should be mapped correctly."""
        full_metrics = {
            "llm_cost_records_total": 1000,
            "pricing_known": 800,
            "pricing_unknown": 200,
            "quota_utilization_pct": 75.5,
            "budget_remaining_pct": 50.0,
            "cache_hit_rate": 30.5,
        }

        result = collector.get_public_metrics(full_metrics)

        assert result["cacheHitRate"] == 30.5
        assert result["quotaUtilizationPct"] == 75.5
        assert result["budgetRemainingPct"] == 50.0
        assert result["costRecordsTotal"] == 1000
        assert result["pricingKnown"] == 800
        assert result["pricingUnknown"] == 200

    def test_get_public_metrics_handles_missing_keys(self, collector):
        """Should handle missing keys gracefully."""
        result = collector.get_public_metrics({})

        assert result["cacheHitRate"] == 0.0
        assert result["quotaUtilizationPct"] == 0.0
        assert result["costRecordsTotal"] == 0
