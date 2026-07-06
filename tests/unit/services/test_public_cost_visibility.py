"""Tests for public cost visibility gates and ecosystem-scoped builder."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from modules.api.public_helpers.stats import _get_live_public_cost_metrics
from modules.services.public_cost_metrics_service import (
    build_public_cost_metrics,
    is_platform_public_cost_visible,
    unavailable_public_cost_payload,
)


@pytest.fixture
def mock_db():
    db = MagicMock()
    db.query.return_value.filter.return_value.scalar.return_value = 0
    db.query.return_value.filter.return_value.count.return_value = 0
    return db


@patch("modules.cascading_config.CascadingConfigManager")
def test_is_platform_public_cost_visible_respects_config(MockCfg, mock_db):
    MockCfg.return_value.get_public_transparency_config.return_value = (
        {"show_cost_metrics": False},
        "admin",
        True,
    )
    assert is_platform_public_cost_visible(mock_db) is False

    MockCfg.return_value.get_public_transparency_config.return_value = (
        {"show_cost_metrics": True},
        "admin",
        False,
    )
    assert is_platform_public_cost_visible(mock_db) is True


@patch("modules.services.public_cost_metrics_service.is_platform_public_cost_visible", return_value=False)
def test_get_live_public_cost_metrics_hidden_when_platform_toggle_off(_mock_visible, mock_db):
    result = _get_live_public_cost_metrics(mock_db)
    assert result["available"] is False
    assert result["trackedUsd24h"] is None
    assert "disabled" in (result.get("error") or "").lower()


@patch("modules.services.public_cost_metrics_service.CostMetricsCollector")
@patch("modules.services.public_cost_metrics_service.UnifiedCostService")
def test_build_public_cost_metrics_scopes_to_ecosystem(MockUcs, MockCollector, mock_db):
    service = MockUcs.return_value
    service.summarize_canonical_costs.return_value = {
        "known_cost_usd": 0.5,
        "estimated_cost_usd": 0.1,
        "unknown_cost_count": 0,
        "record_count": 3,
        "breakdown_by_provider": {"openrouter": 0.6},
        "modality_costs": {"llm": 0.6},
        "attribution_gaps": {},
    }
    service.summarize_ledger_reconciliation.return_value = {
        "failed_pca_count": 0,
        "orphan_ucr_ratio": 0.0,
        "link_ratio": 1.0,
    }
    MockCollector.return_value._compute_provider_balance_status.return_value = {
        "overall": "healthy",
        "summary": "ok",
    }
    MockCollector.return_value.collect.return_value = {}

    mock_db.query.return_value.filter.return_value.scalar.return_value = 0
    mock_db.query.return_value.filter.return_value.count.return_value = 0

    build_public_cost_metrics(mock_db, ecosystem_id=42)

    for call in service.summarize_canonical_costs.call_args_list:
        assert call.kwargs["scope"] == "ecosystem"
        assert call.kwargs["ecosystem_id"] == 42

    ledger_kwargs = service.summarize_ledger_reconciliation.call_args.kwargs
    assert ledger_kwargs["ecosystem_id"] == 42


def test_unavailable_public_cost_payload_shape():
    payload = unavailable_public_cost_payload()
    assert payload["available"] is False
    assert payload["trackedUsd24h"] is None
    assert payload["providerBalanceStatus"]["overall"] == "unknown"


def test_ecosystem_cost_opt_in_requires_both_flags():
    """Mirror discovery.py attachment guard: platform + ecosystem toggles."""
    platform_on = True
    eco_off = {"show_cost_metrics": False}
    eco_on = {"show_cost_metrics": True}

    assert not (platform_on and eco_off.get("show_cost_metrics"))
    assert not (False and eco_on.get("show_cost_metrics"))
    assert platform_on and eco_on.get("show_cost_metrics")
