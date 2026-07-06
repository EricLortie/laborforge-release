"""
Throughput metrics — a rolling-window *rate* of LLM activity.

Every existing cost surface reports cumulative totals over 24h/7d/30d. This
collector answers "what's happening right now": tokens-per-second and
cost-per-minute averaged over a short trailing window, at platform, ecosystem,
or agent scope.

Source: the unified cost ledger (`unified_cost_records`). The window is short
(default 5 min), so the scanned row set is bounded by recent activity, and the
`(ecosystem_id, created_at)` composite index (and the `created_at` index for
platform scope) keep it cheap. Scope filters are independent — passing
`agent_id` with `ecosystem_id` keeps an agent query bounded to its tenant.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func

from modules.models import UnifiedCostRecord
from modules.services.metrics.base import BaseMetricsCollector

logger = logging.getLogger(__name__)

DEFAULT_WINDOW_SECONDS = 300
MIN_WINDOW_SECONDS = 30
MAX_WINDOW_SECONDS = 3600


class ThroughputMetricsCollector(BaseMetricsCollector):
    """Live LLM activity rate from the unified cost ledger."""

    def collect(
        self,
        time_range: str = "5m",  # unused; kept for BaseMetricsCollector compatibility
        *,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        window_seconds: int = DEFAULT_WINDOW_SECONDS,
    ) -> Dict[str, Any]:
        window_seconds = clamp_window(window_seconds)
        now = datetime.now(timezone.utc)
        since = now - timedelta(seconds=window_seconds)

        query = self.db.query(
            func.coalesce(func.sum(UnifiedCostRecord.total_tokens), 0),
            func.coalesce(func.sum(UnifiedCostRecord.cost_usd), 0),
            func.count(UnifiedCostRecord.id),
        ).filter(
            UnifiedCostRecord.created_at >= since,
            UnifiedCostRecord.created_at < now,
        )
        # Independent, composable scope filters (uses the (ecosystem_id, created_at) index).
        if ecosystem_id is not None:
            query = query.filter(UnifiedCostRecord.ecosystem_id == ecosystem_id)
        if agent_id is not None:
            query = query.filter(UnifiedCostRecord.agent_id == agent_id)

        total_tokens, total_cost, samples = query.one()
        total_tokens = int(total_tokens or 0)
        total_cost = float(total_cost or 0.0)
        rates = self.compute_rates(total_tokens, total_cost, window_seconds)

        scope = "agent" if agent_id is not None else ("ecosystem" if ecosystem_id is not None else "platform")
        return {
            "scope": scope,
            "ecosystem_id": ecosystem_id,
            "agent_id": agent_id,
            "window_seconds": window_seconds,
            "samples": int(samples or 0),
            "tokens": total_tokens,
            "cost_usd": round(total_cost, 6),
            "tokens_per_sec": rates["tokens_per_sec"],
            "cost_per_min": rates["cost_per_min"],
            "as_of": now.isoformat(),
        }

    @staticmethod
    def compute_rates(total_tokens: int, total_cost_usd: float, window_seconds: int) -> Dict[str, float]:
        """Pure rate math (no DB): average tokens/sec and cost/min over the window."""
        window_seconds = max(1, int(window_seconds))
        return {
            "tokens_per_sec": round(float(total_tokens) / window_seconds, 3),
            "cost_per_min": round(float(total_cost_usd) / (window_seconds / 60.0), 6),
        }

    def get_public_metrics(self, full_metrics: Dict[str, Any]) -> Dict[str, Any]:
        """Public-safe subset: tokens/sec is non-sensitive; cost is added by the
        caller only when platform cost visibility is enabled."""
        return {
            "scope": full_metrics.get("scope"),
            "window_seconds": full_metrics.get("window_seconds"),
            "samples": full_metrics.get("samples"),
            "tokens": full_metrics.get("tokens"),
            "tokens_per_sec": full_metrics.get("tokens_per_sec"),
            "as_of": full_metrics.get("as_of"),
        }


def clamp_window(window_seconds: int) -> int:
    """Clamp the window to a sane range so a caller can't ask for a 1s spike or a multi-day scan."""
    try:
        value = int(window_seconds)
    except (TypeError, ValueError):
        return DEFAULT_WINDOW_SECONDS
    return max(MIN_WINDOW_SECONDS, min(MAX_WINDOW_SECONDS, value))
