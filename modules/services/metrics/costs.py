"""
Cost Metrics Collector

Collects metrics from UnifiedCostRecord, EcosystemQuota,
and EcosystemBudget tables for cost tracking and budget management.
"""

import logging
from typing import Dict, Any
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.services.metrics.base import BaseMetricsCollector

logger = logging.getLogger(__name__)


class CostMetricsCollector(BaseMetricsCollector):
    """
    Collector for cost, quota, and budget metrics.

    Tracks:
    - LLM costs by provider and modality
    - Quota utilization
    - Budget consumption and remaining
    - Cache efficiency
    """

    def collect(self, time_range: str = "24h") -> Dict[str, Any]:
        """
        Collect cost and budget metrics.

        Args:
            time_range: Time window for temporal metrics

        Returns:
            Dictionary with cost, quota, and budget metrics
        """
        from modules.models import (
            UnifiedCostRecord, EcosystemQuota, EcosystemBudget
        )

        cutoff = self._cutoff_for_window(time_range)

        # Cost records total (all modalities)
        cost_records_total = self._safe_count(
            "cost_records_total",
            lambda: self.db.query(UnifiedCostRecord).count()
        )

        # LLM cost records (filtered by modality)
        llm_cost_records_total = self._safe_count(
            "llm_cost_records_total",
            lambda: self.db.query(UnifiedCostRecord).filter(
                UnifiedCostRecord.modality == "llm"
            ).count()
        )

        # Total computed cost (USD) - use Decimal for precision
        total_llm_cost_usd = self._safe_float(
            "total_llm_cost_usd",
            lambda: float(
                self.db.query(func.sum(UnifiedCostRecord.cost_usd)).filter(
                    UnifiedCostRecord.cost_usd.isnot(None),
                    UnifiedCostRecord.modality == "llm"
                ).scalar() or Decimal("0")
            ),
            default=0.0
        )

        # Recent period cost
        recent_llm_cost_usd = self._safe_float(
            "recent_llm_cost_usd",
            lambda: float(
                self.db.query(func.sum(UnifiedCostRecord.cost_usd)).filter(
                    UnifiedCostRecord.cost_usd.isnot(None),
                    UnifiedCostRecord.modality == "llm",
                    UnifiedCostRecord.created_at >= cutoff
                ).scalar() or Decimal("0")
            ),
            default=0.0
        )

        # Cost by provider (LLM only)
        cost_by_provider: Dict[str, float] = {}
        try:
            provider_costs = self.db.query(
                UnifiedCostRecord.provider,
                func.sum(UnifiedCostRecord.cost_usd).label("total_cost")
            ).filter(
                UnifiedCostRecord.cost_usd.isnot(None),
                UnifiedCostRecord.provider.isnot(None),
                UnifiedCostRecord.modality == "llm"
            ).group_by(UnifiedCostRecord.provider).all()

            for provider, total in provider_costs:
                if provider:
                    cost_by_provider[provider] = round(float(total or 0), 4)
        except Exception as e:
            logger.warning(f"Failed to get cost by provider: {e}")
            self.db.rollback()

        # Pricing status breakdown
        pricing_known = self._safe_count(
            "pricing_known",
            lambda: self.db.query(UnifiedCostRecord).filter(
                UnifiedCostRecord.pricing_status == "known"
            ).count()
        )

        pricing_unknown = self._safe_count(
            "pricing_unknown",
            lambda: self.db.query(UnifiedCostRecord).filter(
                UnifiedCostRecord.pricing_status == "unknown"
            ).count()
        )

        pricing_estimated = self._safe_count(
            "pricing_estimated",
            lambda: self.db.query(UnifiedCostRecord).filter(
                UnifiedCostRecord.pricing_status == "estimated"
            ).count()
        )

        # Unified cost records (multi-modality) - same as total now
        unified_cost_records_total = cost_records_total

        # Cost by modality from unified records
        cost_by_modality: Dict[str, float] = {}
        try:
            modality_costs = self.db.query(
                UnifiedCostRecord.modality,
                func.sum(UnifiedCostRecord.cost_usd).label("total_cost")
            ).filter(
                UnifiedCostRecord.cost_usd.isnot(None)
            ).group_by(UnifiedCostRecord.modality).all()

            for modality, total in modality_costs:
                if modality:
                    cost_by_modality[modality] = round(float(total or 0), 4)
        except Exception as e:
            logger.warning(f"Failed to get cost by modality: {e}")
            self.db.rollback()

        # Token totals (LLM only)
        total_input_tokens = self._safe_count(
            "total_input_tokens",
            lambda: self.db.query(func.sum(UnifiedCostRecord.input_tokens)).filter(
                UnifiedCostRecord.modality == "llm"
            ).scalar() or 0
        )

        total_output_tokens = self._safe_count(
            "total_output_tokens",
            lambda: self.db.query(func.sum(UnifiedCostRecord.output_tokens)).filter(
                UnifiedCostRecord.modality == "llm"
            ).scalar() or 0
        )

        # Quota metrics
        quotas_total = self._safe_count(
            "quotas_total",
            lambda: self.db.query(EcosystemQuota).count()
        )

        # Quota utilization (average percentage used)
        quota_utilization_pct = 0.0
        try:
            # Get quotas with daily cost tracking
            quotas = self.db.query(
                EcosystemQuota.cost_today_total,
                EcosystemQuota.ecosystem_daily_cost_limit
            ).filter(
                EcosystemQuota.ecosystem_daily_cost_limit > 0
            ).all()

            if quotas:
                utilizations = []
                for current, max_val in quotas:
                    if max_val and max_val > 0:
                        utilizations.append((float(current or 0) / float(max_val)) * 100)
                if utilizations:
                    quota_utilization_pct = round(sum(utilizations) / len(utilizations), 1)
        except Exception as e:
            logger.warning(f"Failed to calculate quota utilization: {e}")
            self.db.rollback()

        # Budget metrics
        budgets_total = self._safe_count(
            "budgets_total",
            lambda: self.db.query(EcosystemBudget).count()
        )

        budgets_active = self._safe_count(
            "budgets_active",
            lambda: self.db.query(EcosystemBudget).filter(
                EcosystemBudget.enabled == True  # noqa: E712
            ).count()
        )

        # Budget remaining percentage (average across all active budgets)
        # Uses daily_limit_usd and daily_spent_usd columns
        budget_remaining_pct = 0.0
        try:
            active_budgets = self.db.query(
                EcosystemBudget.daily_limit_usd,
                EcosystemBudget.daily_spent_usd
            ).filter(
                EcosystemBudget.enabled == True,  # noqa: E712
                EcosystemBudget.daily_limit_usd > 0
            ).all()

            if active_budgets:
                remaining_pcts = []
                for limit, spent in active_budgets:
                    limit_f = float(limit or 0)
                    spent_f = float(spent or 0)
                    if limit_f > 0:
                        remaining = max(0, limit_f - spent_f)
                        remaining_pcts.append((remaining / limit_f) * 100)
                if remaining_pcts:
                    budget_remaining_pct = round(sum(remaining_pcts) / len(remaining_pcts), 1)
        except Exception as e:
            logger.warning(f"Failed to calculate budget remaining: {e}")
            self.db.rollback()

        # Cache hit rate (from UnifiedCostRecord cache_read_tokens)
        cache_hit_rate = 0.0
        try:
            # Count records where cache_read_tokens > 0 (cache hit)
            cached_count = self.db.query(UnifiedCostRecord).filter(
                UnifiedCostRecord.cache_read_tokens > 0
            ).count() or 0

            total_unified = self.db.query(UnifiedCostRecord).count() or 0
            if total_unified > 0:
                cache_hit_rate = round((cached_count / total_unified) * 100, 1)
        except Exception as e:
            logger.warning(f"Failed to calculate cache hit rate: {e}")
            self.db.rollback()

        # External provider balance status (June 2026 status-page audit).
        # ``budget_remaining_pct`` reflects INTERNAL per-ecosystem dollar
        # caps (operator-configured ``EcosystemBudget.daily_limit_usd``);
        # it does NOT speak to the actual external provider credit balance.
        # During the audit, the status page showed ``budgetRemainingPct: 99.6``
        # while OpenRouter was sitting at $0 and returning ``Insufficient
        # credits`` 402s, because the platform's daily cap is generous
        # enough that "we spent $30 of $1000/day" is technically 97% remaining.
        # That's a real metric — just not the one a status-page viewer wants.
        # ``provider_balance_status`` reads ``ProviderCircuitBreaker`` to
        # answer "can the platform actually make LLM calls right now?"
        provider_balance_status = self._compute_provider_balance_status()

        return {
            "llm_cost_records_total": llm_cost_records_total,
            "total_llm_cost_usd": round(total_llm_cost_usd, 4),
            "recent_llm_cost_usd": round(recent_llm_cost_usd, 4),
            "cost_by_provider": cost_by_provider,
            "cost_by_modality": cost_by_modality,
            "pricing_known": pricing_known,
            "pricing_unknown": pricing_unknown,
            "pricing_estimated": pricing_estimated,
            "unified_cost_records_total": unified_cost_records_total,
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "quotas_total": quotas_total,
            "quota_utilization_pct": quota_utilization_pct,
            "budgets_total": budgets_total,
            "budgets_active": budgets_active,
            "budget_remaining_pct": budget_remaining_pct,
            "cache_hit_rate": cache_hit_rate,
            "provider_balance_status": provider_balance_status,
            "time_range": time_range,
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }

    def _compute_provider_balance_status(self) -> Dict[str, Any]:
        """Roll up ``ProviderCircuitBreaker`` rows into a single public
        signal for "can we make LLM calls right now?".

        Returns shape::

          {
            "overall": "healthy" | "degraded" | "exhausted" | "unknown",
            "exhaustedProviders": ["openrouter", ...],
            "degradedProviders":  ["anthropic", ...],
            "lastExhaustedAt": "2026-06-07T22:32:08+00:00" | None,
            "summary": "openrouter credits exhausted ..." | "all providers healthy",
            "providers": {
              "openrouter": {
                "state": "open",
                "lastErrorType": "budget",
                "openedAt": "...",
                "lastSuccessAt": "...",
                "modelsAffected": 4
              },
              ...
            }
          }

        "Exhausted" semantics: any platform-scope breaker (``ecosystem_id IS NULL``)
        for that provider is in state ``open`` with ``last_error_type == 'budget'``
        OR ``trip_reason`` mentions "credits"/"insufficient". "Degraded" =
        ``half_open`` for the same provider. Otherwise "healthy".

        We collapse to per-provider granularity (rather than per provider+model)
        because the status page reader wants "is OpenRouter usable?" not "is
        openrouter/qwen3-embedding-8b usable?".
        """
        try:
            from modules.models import ProviderCircuitBreaker
        except ImportError:
            return {"overall": "unknown", "summary": "ProviderCircuitBreaker model unavailable"}

        try:
            rows = self.db.query(
                ProviderCircuitBreaker.provider,
                ProviderCircuitBreaker.state,
                ProviderCircuitBreaker.last_error_type,
                ProviderCircuitBreaker.trip_reason,
                ProviderCircuitBreaker.opened_at,
                ProviderCircuitBreaker.last_success_at,
                ProviderCircuitBreaker.model,
            ).all()
        except Exception as e:
            logger.warning(f"Failed to query ProviderCircuitBreaker: {e}")
            try:
                self.db.rollback()
            except Exception:
                pass
            return {"overall": "unknown", "summary": "breaker query failed"}

        # Per-provider aggregation
        per_provider: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            provider = (row.provider or "").strip()
            if not provider:
                continue
            entry = per_provider.setdefault(
                provider,
                {
                    "state": "closed",
                    "lastErrorType": None,
                    "openedAt": None,
                    "lastSuccessAt": None,
                    "modelsAffected": 0,
                    "tripReason": None,
                },
            )
            row_state = (row.state or "closed").lower()
            row_error = (row.last_error_type or "").lower()
            row_reason = (row.trip_reason or "").lower()

            credit_signal = row_error == "budget" or any(
                marker in row_reason
                for marker in ("credits", "insufficient", "402", "budget")
            )
            # Worst-case escalation: closed < half_open < open
            state_rank = {"closed": 0, "half_open": 1, "open": 2}
            if state_rank.get(row_state, 0) > state_rank.get(entry["state"], 0):
                entry["state"] = row_state
                entry["lastErrorType"] = row.last_error_type
                entry["openedAt"] = row.opened_at.isoformat() if row.opened_at else None
                entry["tripReason"] = (row.trip_reason or "")[:200] if row.trip_reason else None
            if credit_signal:
                # Always prefer a credit-signal error type for the rollup, even
                # if another row has a worse state — credit exhaustion is the
                # USER-RELEVANT explanation.
                if not entry["lastErrorType"] or entry["lastErrorType"] != "budget":
                    entry["lastErrorType"] = row.last_error_type or "budget"
            if row.last_success_at:
                prev = entry.get("lastSuccessAt")
                row_iso = row.last_success_at.isoformat()
                if not prev or row_iso > prev:
                    entry["lastSuccessAt"] = row_iso
            if row_state in ("open", "half_open"):
                entry["modelsAffected"] = entry.get("modelsAffected", 0) + 1

        # Roll up to top-level status
        exhausted: list[str] = []
        degraded: list[str] = []
        last_exhausted_at: str | None = None
        for provider, entry in per_provider.items():
            credit_root = (entry.get("lastErrorType") or "").lower() == "budget" or any(
                marker in (entry.get("tripReason") or "").lower()
                for marker in ("credits", "insufficient", "402")
            )
            if entry["state"] == "open" and credit_root:
                exhausted.append(provider)
                if entry.get("openedAt") and (last_exhausted_at is None or entry["openedAt"] > last_exhausted_at):
                    last_exhausted_at = entry["openedAt"]
            elif entry["state"] in ("open", "half_open"):
                degraded.append(provider)

        if exhausted:
            overall = "exhausted"
            summary = (
                f"{', '.join(sorted(exhausted))} credits exhausted — "
                f"autonomous tasks paused until credits restored"
            )
        elif degraded:
            overall = "degraded"
            summary = (
                f"{', '.join(sorted(degraded))} provider(s) degraded "
                f"(circuit breaker open or recovering)"
            )
        elif per_provider:
            overall = "healthy"
            summary = "all providers healthy"
        else:
            overall = "unknown"
            summary = "no provider activity recorded yet"

        return {
            "overall": overall,
            "exhaustedProviders": sorted(exhausted),
            "degradedProviders": sorted(degraded),
            "lastExhaustedAt": last_exhausted_at,
            "summary": summary,
            "providers": per_provider,
        }

    def get_public_metrics(self, full_metrics: Dict[str, Any]) -> Dict[str, Any]:
        """
        Filter to public-safe cost metrics.

        Omits actual dollar amounts and per-ecosystem breakdowns.
        Shows only aggregate rates and percentages PLUS the external
        provider balance status (the user-relevant "can we make LLM
        calls right now" signal).
        """
        return {
            # Public: rates and percentages only, no dollar amounts
            "cacheHitRate": full_metrics.get("cache_hit_rate", 0.0),
            "quotaUtilizationPct": full_metrics.get("quota_utilization_pct", 0.0),
            "budgetRemainingPct": full_metrics.get("budget_remaining_pct", 0.0),
            # Disambiguation label for the budget gauge above — clarifies
            # that this is INTERNAL action-points / per-ecosystem dollar
            # caps, NOT the external provider balance. See
            # ``providerBalanceStatus`` for the latter.
            "budgetScope": "internal_per_ecosystem_caps_daily_usd",
            # The actually-actionable signal: can the platform make LLM
            # calls right now? Rolled up from ProviderCircuitBreaker.
            # Frontend should surface ``providerBalanceStatus.overall``
            # prominently — "exhausted" means "0 LLM throughput" no
            # matter how healthy the internal budget gauge looks.
            "providerBalanceStatus": full_metrics.get("provider_balance_status") or {
                "overall": "unknown",
                "summary": "provider balance status unavailable",
            },
            # Counts are public-safe
            "costRecordsTotal": full_metrics.get("llm_cost_records_total", 0),
            "pricingKnown": full_metrics.get("pricing_known", 0),
            "pricingUnknown": full_metrics.get("pricing_unknown", 0),
        }
