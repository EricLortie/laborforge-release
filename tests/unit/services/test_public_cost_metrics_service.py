"""Tests for the public /status cost metrics builder."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from modules.services.public_cost_metrics_service import build_public_cost_metrics


@pytest.fixture
def mock_db():
    db = MagicMock()
    db.query.return_value.filter.return_value.scalar.return_value = 0
    db.query.return_value.filter.return_value.count.return_value = 0
    return db


@patch("modules.services.public_cost_metrics_service.CostMetricsCollector")
@patch("modules.services.public_cost_metrics_service.UnifiedCostService")
def test_build_public_cost_metrics_merges_ucr_and_addons(MockUcs, MockCollector, mock_db):
    service = MockUcs.return_value
    service.summarize_canonical_costs.side_effect = [
        {
            "known_cost_usd": 1.5,
            "estimated_cost_usd": 0.25,
            "unknown_cost_count": 2,
            "record_count": 10,
            "breakdown_by_provider": {"openrouter": 1.5},
            "modality_costs": {"llm": 1.5},
            "attribution_gaps": {"unattributed_records": 1, "orphan_records": 0},
        },
        {
            "known_cost_usd": 5.0,
            "estimated_cost_usd": 1.0,
            "unknown_cost_count": 3,
            "record_count": 40,
            "breakdown_by_provider": {"openrouter": 5.0},
            "modality_costs": {"llm": 5.0},
            "attribution_gaps": {"unattributed_records": 2, "orphan_records": 1},
        },
    ]
    service.summarize_ledger_reconciliation.return_value = {
        "failed_pca_count": 1,
        "orphan_ucr_ratio": 0.05,
        "link_ratio": 0.95,
    }

    collector = MockCollector.return_value
    collector._compute_provider_balance_status.return_value = {
        "overall": "healthy",
        "summary": "all providers healthy",
    }
    collector.collect.return_value = {
        "budget_remaining_pct": 99.0,
        "quota_utilization_pct": 10.0,
        "pricing_known": 100,
        "pricing_unknown": 5,
        "llm_cost_records_total": 200,
    }

    mock_db.query.return_value.filter.return_value.scalar.side_effect = [
        0.5,  # video 24h
        0.1,  # search 24h
        0.5,  # video 7d
        0.1,  # search 7d
    ]

    result = build_public_cost_metrics(mock_db)

    assert result["trackedUsd24h"] == pytest.approx(2.35)  # 1.5+0.25+0.5+0.1
    assert result["trackedUsd7d"] == pytest.approx(6.6)  # 5+1+0.5+0.1
    assert result["knownUsd24h"] == pytest.approx(1.5)
    assert result["estimatedUsd24h"] == pytest.approx(0.25)
    assert result["unknownPricingCount24h"] == 2
    assert result["recordCount24h"] == 10
    assert result["providerBalanceStatus"]["overall"] == "healthy"
    assert result["failedPcaCount24h"] == 1
    assert "collectedAt" in result


@patch("modules.services.public_cost_metrics_service.CostMetricsCollector")
@patch("modules.services.public_cost_metrics_service.UnifiedCostService")
def test_build_public_cost_metrics_includes_addon_modality_buckets(MockUcs, MockCollector, mock_db):
    service = MockUcs.return_value
    service.summarize_canonical_costs.return_value = {
        "known_cost_usd": 0.0,
        "estimated_cost_usd": 0.0,
        "unknown_cost_count": 0,
        "record_count": 0,
        "breakdown_by_provider": {},
        "modality_costs": {},
        "attribution_gaps": {},
    }
    service.summarize_ledger_reconciliation.return_value = {
        "failed_pca_count": 0,
        "orphan_ucr_ratio": 0.0,
        "link_ratio": 1.0,
    }
    MockCollector.return_value._compute_provider_balance_status.return_value = {
        "overall": "unknown",
        "summary": "no provider activity",
    }
    MockCollector.return_value.collect.return_value = {}

    mock_db.query.return_value.filter.return_value.scalar.side_effect = [1.0, 2.0, 0, 0]
    mock_db.query.return_value.filter.return_value.count.return_value = 0

    result = build_public_cost_metrics(mock_db)

    assert result["videoUsd24h"] == 1.0
    assert result["searchUsd24h"] == 2.0
    assert result["byModality24h"]["video"] == 1.0
    assert result["byModality24h"]["search"] == 2.0
    assert result["trackedUsd24h"] == 3.0
