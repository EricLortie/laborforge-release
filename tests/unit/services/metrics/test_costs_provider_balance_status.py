"""Tests for the provider-balance-status rollup added in the June 2026
status-page audit.

Background
----------
Before this PR the public /status ``costs`` block surfaced only
INTERNAL budget gauges (``budgetRemainingPct``, ``quotaUtilizationPct``)
that operate on operator-configured per-ecosystem daily dollar caps.
During the audit the page reported ``budgetRemainingPct: 99.6`` while
OpenRouter was sitting at $0 and returning ``Insufficient credits``
402s on every call — because the platform's daily caps are generous
enough that "spent $30 of $1000/day" technically IS 97% remaining.

The audit recommended splitting INTERNAL budget from EXTERNAL provider
balance. ``CostMetricsCollector._compute_provider_balance_status``
reads ``ProviderCircuitBreaker`` to answer "can the platform actually
make LLM calls right now?" and the result is surfaced as
``providerBalanceStatus`` on the public /status ``costs`` block.

These tests exercise the rollup logic against fixture-injected breaker
rows.  No DB.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.services.metrics.costs import CostMetricsCollector


def _make_row(
    provider: str,
    state: str = "closed",
    last_error_type: str | None = None,
    trip_reason: str | None = None,
    opened_at: datetime | None = None,
    last_success_at: datetime | None = None,
    model: str | None = None,
):
    return SimpleNamespace(
        provider=provider,
        state=state,
        last_error_type=last_error_type,
        trip_reason=trip_reason,
        opened_at=opened_at,
        last_success_at=last_success_at,
        model=model,
    )


def _collector_with_rows(rows: list) -> CostMetricsCollector:
    """Build a CostMetricsCollector whose ProviderCircuitBreaker query
    returns ``rows``.
    """
    mock_db = MagicMock()
    mock_db.query.return_value.all.return_value = rows
    return CostMetricsCollector(mock_db)


class TestProviderBalanceStatusRollup:
    """Direct tests of ``_compute_provider_balance_status``."""

    def test_no_breakers_returns_unknown(self):
        collector = _collector_with_rows([])
        result = collector._compute_provider_balance_status()
        assert result["overall"] == "unknown"
        assert result["exhaustedProviders"] == []
        assert result["degradedProviders"] == []
        assert "no provider activity" in result["summary"].lower()

    def test_all_closed_breakers_returns_healthy(self):
        collector = _collector_with_rows([
            _make_row("openrouter", state="closed"),
            _make_row("anthropic", state="closed"),
        ])
        result = collector._compute_provider_balance_status()
        assert result["overall"] == "healthy"
        assert result["exhaustedProviders"] == []
        assert result["summary"] == "all providers healthy"

    def test_open_breaker_with_budget_error_is_exhausted(self):
        """The exact symptom from the audit: OpenRouter exhausted,
        circuit OPEN, ``last_error_type='budget'``.  Should bubble up
        to ``overall: 'exhausted'`` so the status page can scream.
        """
        now = datetime(2026, 6, 7, 22, 32, 8, tzinfo=timezone.utc)
        collector = _collector_with_rows([
            _make_row(
                "openrouter",
                state="open",
                last_error_type="budget",
                trip_reason="Provider credits exhausted",
                opened_at=now,
            ),
        ])
        result = collector._compute_provider_balance_status()
        assert result["overall"] == "exhausted"
        assert result["exhaustedProviders"] == ["openrouter"]
        assert result["lastExhaustedAt"] == now.isoformat()
        assert "openrouter" in result["summary"].lower()
        assert "exhausted" in result["summary"].lower()

    def test_credit_signal_via_trip_reason_is_caught(self):
        """Trip reason mentioning 'credits' / 'insufficient' / '402'
        flags the provider as exhausted even if ``last_error_type``
        doesn't say 'budget' explicitly.  Some providers report 402
        with a different error_type taxonomy.
        """
        collector = _collector_with_rows([
            _make_row(
                "openrouter",
                state="open",
                last_error_type="api_error",  # NOT 'budget'
                trip_reason="OpenrouterException 402 Insufficient credits",
            ),
        ])
        result = collector._compute_provider_balance_status()
        assert result["overall"] == "exhausted"
        assert "openrouter" in result["exhaustedProviders"]

    def test_half_open_breaker_is_degraded_not_exhausted(self):
        """A ``half_open`` breaker means recovery probes are in flight —
        report as "degraded", not "exhausted".
        """
        collector = _collector_with_rows([
            _make_row("openrouter", state="half_open", last_error_type="probe_failure"),
        ])
        result = collector._compute_provider_balance_status()
        assert result["overall"] == "degraded"
        assert result["exhaustedProviders"] == []
        assert "openrouter" in result["degradedProviders"]

    def test_exhausted_takes_precedence_over_degraded(self):
        """If openrouter is exhausted and anthropic is just degraded,
        overall should be ``exhausted`` (more user-relevant).
        """
        collector = _collector_with_rows([
            _make_row("openrouter", state="open", last_error_type="budget"),
            _make_row("anthropic", state="half_open", last_error_type="probe_failure"),
        ])
        result = collector._compute_provider_balance_status()
        assert result["overall"] == "exhausted"
        assert result["exhaustedProviders"] == ["openrouter"]
        assert "anthropic" in result["degradedProviders"]

    def test_multiple_models_collapse_to_provider_with_max_state(self):
        """Multiple breaker rows for the same provider (different models)
        should collapse to a single per-provider entry whose ``state``
        is the worst of the bunch.
        """
        now = datetime(2026, 6, 7, 22, tzinfo=timezone.utc)
        collector = _collector_with_rows([
            _make_row("openrouter", state="half_open", model="deepseek-v4-pro",
                      last_error_type="probe_failure", opened_at=now),
            _make_row("openrouter", state="open", model="qwen3-embedding-8b",
                      last_error_type="budget", trip_reason="credits exhausted",
                      opened_at=now),
            _make_row("openrouter", state="closed", model="some-third-model"),
        ])
        result = collector._compute_provider_balance_status()
        assert result["overall"] == "exhausted"
        assert result["providers"]["openrouter"]["state"] == "open"
        # modelsAffected counts open/half_open rows, NOT closed
        assert result["providers"]["openrouter"]["modelsAffected"] == 2

    def test_per_provider_block_includes_last_success_at(self):
        """Operators want to know "when did this LAST work?" — we surface
        the most recent ``last_success_at`` per provider."""
        recent = datetime(2026, 6, 7, 12, tzinfo=timezone.utc)
        stale = datetime(2026, 6, 4, tzinfo=timezone.utc)
        collector = _collector_with_rows([
            _make_row("openrouter", state="open", last_success_at=stale),
            _make_row("openrouter", state="half_open", last_success_at=recent),
        ])
        result = collector._compute_provider_balance_status()
        assert result["providers"]["openrouter"]["lastSuccessAt"] == recent.isoformat()


class TestPublicMetricsSurfacing:
    """End-to-end shape of ``get_public_metrics``."""

    def test_get_public_metrics_includes_provider_balance_status(self):
        mock_db = MagicMock()
        collector = CostMetricsCollector(mock_db)
        full = {
            "cache_hit_rate": 1.2,
            "quota_utilization_pct": 5.0,
            "budget_remaining_pct": 99.6,
            "llm_cost_records_total": 1594,
            "pricing_known": 16562,
            "pricing_unknown": 0,
            "provider_balance_status": {
                "overall": "exhausted",
                "exhaustedProviders": ["openrouter"],
                "degradedProviders": [],
                "lastExhaustedAt": "2026-06-07T22:32:08+00:00",
                "summary": "openrouter credits exhausted",
                "providers": {},
            },
        }
        public = collector.get_public_metrics(full)
        assert public["providerBalanceStatus"]["overall"] == "exhausted"
        assert public["providerBalanceStatus"]["exhaustedProviders"] == ["openrouter"]
        assert public["budgetScope"] == "internal_per_ecosystem_caps_daily_usd"
        # Backwards-compat: existing keys still present
        assert public["budgetRemainingPct"] == 99.6
        assert public["cacheHitRate"] == 1.2
        assert public["costRecordsTotal"] == 1594

    def test_get_public_metrics_handles_missing_provider_balance(self):
        """Defensive: if ``collect()`` failed to compute provider balance
        status (e.g. an old snapshot pre-this-PR), the reader must still
        produce a valid block with ``overall: 'unknown'``.
        """
        mock_db = MagicMock()
        collector = CostMetricsCollector(mock_db)
        full = {
            "cache_hit_rate": 0.0,
            "quota_utilization_pct": 0.0,
            "budget_remaining_pct": 0.0,
            # provider_balance_status deliberately omitted
        }
        public = collector.get_public_metrics(full)
        assert "providerBalanceStatus" in public
        assert public["providerBalanceStatus"]["overall"] == "unknown"
        assert "summary" in public["providerBalanceStatus"]


class TestRegressionGuardAgainstMisleadingHealthyGauge:
    """Pin the audit-driven contract: a status page that shows
    ``providerBalanceStatus.overall == 'exhausted'`` MUST have arrived
    at that judgment from a real breaker row, not from defaults.

    If a future refactor changes the rollup logic such that an
    OpenRouter ``budget`` breaker no longer surfaces as ``exhausted``,
    this test fires.
    """

    def test_openrouter_budget_breaker_surfaces_as_exhausted_end_to_end(self):
        rows = [
            _make_row(
                "openrouter",
                state="open",
                last_error_type="budget",
                trip_reason="Provider credits exhausted: 402 Insufficient credits",
                opened_at=datetime(2026, 6, 7, 22, 32, 8, tzinfo=timezone.utc),
            ),
        ]
        collector = _collector_with_rows(rows)
        balance = collector._compute_provider_balance_status()
        full = {"provider_balance_status": balance}
        public = collector.get_public_metrics(full)
        assert public["providerBalanceStatus"]["overall"] == "exhausted", (
            "Public-facing rollup must report 'exhausted' for an OPEN "
            "openrouter breaker with 'budget' error type. If this fails, "
            "the status page will go back to silently lying about "
            "platform health during a credit outage — the exact symptom "
            "this PR was created to fix."
        )
