"""
Public cost metrics for the /status page.

Assembles a UCR-first spend snapshot with video/search add-ons, provider
balance health, and ledger-quality signals. Intended as the single public
contract for tracked USD — not message-derived estimates.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import (
    ProviderCallAttempt,
    SearchCost,
    UnifiedCostRecord,
    VideoGenerationCost,
)
from modules.services.metrics.costs import CostMetricsCollector
from modules.services.unified_cost_service import UnifiedCostService

logger = logging.getLogger(__name__)


def _round_usd(value: float) -> float:
    return round(float(value or 0.0), 4)


def is_platform_public_cost_visible(db: Session) -> bool:
    """Whether platform-wide public surfaces may expose USD cost metrics."""
    from modules.cascading_config import CascadingConfigManager

    try:
        cfg, _, _ = CascadingConfigManager(db).get_public_transparency_config(ADMIN_ECOSYSTEM_ID)
        return bool(cfg.get("show_cost_metrics", True))
    except Exception as exc:
        logger.warning("Failed to resolve public cost visibility: %s", exc)
        return True


def unavailable_public_cost_payload(*, reason: str = "public cost metrics disabled") -> Dict[str, Any]:
    """Fail-closed cost group when visibility is disabled or computation failed."""
    return {
        "available": False,
        "error": reason,
        "source": "live",
        "trackedUsd24h": None,
        "trackedUsd7d": None,
        "knownUsd24h": None,
        "estimatedUsd24h": None,
        "recordCount24h": None,
        "providerBalanceStatus": {
            "overall": "unknown",
            "summary": reason,
        },
    }


def _sum_addon_costs(
    db: Session,
    *,
    since: datetime,
    model: Any,
    cost_column: Any,
    ecosystem_id: Optional[int] = None,
) -> float:
    try:
        query = db.query(func.coalesce(func.sum(cost_column), 0)).filter(model.created_at >= since)
        if ecosystem_id is not None:
            query = query.filter(model.ecosystem_id == ecosystem_id)
        total = query.scalar()
        return _round_usd(float(total or 0))
    except Exception as exc:
        logger.warning("Failed to sum addon costs for %s: %s", getattr(model, "__name__", model), exc)
        try:
            db.rollback()
        except Exception:
            pass
        return 0.0


def _count_unbilled_failed_attempts(
    db: Session,
    *,
    since: datetime,
    ecosystem_id: Optional[int] = None,
) -> int:
    """Failed provider attempts with token usage but no linked UCR row."""
    try:
        query = db.query(ProviderCallAttempt.id).filter(
            ProviderCallAttempt.created_at >= since,
            ProviderCallAttempt.status == "failed",
            ProviderCallAttempt.cost_record_id.is_(None),
            or_(
                ProviderCallAttempt.input_tokens > 0,
                ProviderCallAttempt.output_tokens > 0,
                ProviderCallAttempt.total_tokens > 0,
            ),
        )
        if ecosystem_id is not None:
            query = query.filter(ProviderCallAttempt.ecosystem_id == ecosystem_id)
        return int(query.count() or 0)
    except Exception as exc:
        logger.warning("Failed to count unbilled failed attempts: %s", exc)
        try:
            db.rollback()
        except Exception:
            pass
        return 0


def _count_openrouter_reconcile_pending(
    db: Session,
    *,
    since: datetime,
    ecosystem_id: Optional[int] = None,
) -> int:
    """OpenRouter LLM rows in the window still awaiting provider_reported pricing."""
    try:
        query = db.query(UnifiedCostRecord.id).filter(
            UnifiedCostRecord.created_at >= since,
            UnifiedCostRecord.modality == "llm",
            UnifiedCostRecord.provider == "openrouter",
            or_(
                UnifiedCostRecord.pricing_source.is_(None),
                UnifiedCostRecord.pricing_source != "provider_reported",
            ),
        )
        if ecosystem_id is not None:
            query = query.filter(UnifiedCostRecord.ecosystem_id == ecosystem_id)
        return int(query.count() or 0)
    except Exception as exc:
        logger.warning("Failed to count openrouter reconcile pending: %s", exc)
        try:
            db.rollback()
        except Exception:
            pass
        return 0


def _merge_window_summary(
    summary: Dict[str, Any],
    *,
    video_usd: float,
    search_usd: float,
) -> Dict[str, Any]:
    known = float(summary.get("known_cost_usd") or 0)
    estimated = float(summary.get("estimated_cost_usd") or 0)
    addon = video_usd + search_usd
    tracked = known + estimated + addon
    by_provider = dict(summary.get("breakdown_by_provider") or {})
    by_modality = dict(summary.get("modality_costs") or {})
    if video_usd > 0:
        by_modality["video"] = _round_usd(by_modality.get("video", 0) + video_usd)
    if search_usd > 0:
        by_modality["search"] = _round_usd(by_modality.get("search", 0) + search_usd)
    return {
        "knownUsd": _round_usd(known),
        "estimatedUsd": _round_usd(estimated),
        "videoUsd": _round_usd(video_usd),
        "searchUsd": _round_usd(search_usd),
        "trackedUsd": _round_usd(tracked),
        "unknownPricingCount": int(summary.get("unknown_cost_count") or 0),
        "recordCount": int(summary.get("record_count") or 0),
        "byProvider": {k: _round_usd(v) for k, v in by_provider.items()},
        "byModality": {k: _round_usd(v) for k, v in by_modality.items()},
        "attributionGaps": dict(summary.get("attribution_gaps") or {}),
    }


def build_public_cost_metrics(db: Session, *, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Build the public /status cost contract from canonical UCR data.

    Always computed live — never read from dashboard snapshots.
    When ecosystem_id is set, scopes UCR and addon sums to that tenant.
    """
    now = datetime.now(timezone.utc)
    since_24h = now - timedelta(hours=24)
    since_7d = now - timedelta(days=7)
    scope = "ecosystem" if ecosystem_id is not None else "platform"

    cost_service = UnifiedCostService(db)
    collector = CostMetricsCollector(db)

    summary_24h = cost_service.summarize_canonical_costs(
        since=since_24h,
        until=now,
        scope=scope,
        ecosystem_id=ecosystem_id,
    )
    summary_7d = cost_service.summarize_canonical_costs(
        since=since_7d,
        until=now,
        scope=scope,
        ecosystem_id=ecosystem_id,
    )

    video_24h = _sum_addon_costs(
        db, since=since_24h, model=VideoGenerationCost, cost_column=VideoGenerationCost.cost, ecosystem_id=ecosystem_id
    )
    search_24h = _sum_addon_costs(
        db, since=since_24h, model=SearchCost, cost_column=SearchCost.cost, ecosystem_id=ecosystem_id
    )
    video_7d = _sum_addon_costs(
        db, since=since_7d, model=VideoGenerationCost, cost_column=VideoGenerationCost.cost, ecosystem_id=ecosystem_id
    )
    search_7d = _sum_addon_costs(
        db, since=since_7d, model=SearchCost, cost_column=SearchCost.cost, ecosystem_id=ecosystem_id
    )

    window_24h = _merge_window_summary(summary_24h, video_usd=video_24h, search_usd=search_24h)
    window_7d = _merge_window_summary(summary_7d, video_usd=video_7d, search_usd=search_7d)

    ledger = cost_service.summarize_ledger_reconciliation(since=since_24h, ecosystem_id=ecosystem_id)
    provider_balance = collector._compute_provider_balance_status()

    # Legacy internal-cap gauges (kept but demoted in UI; platform scope only)
    full_collector = collector.collect(time_range="24h")

    unbilled_failed = _count_unbilled_failed_attempts(db, since=since_24h, ecosystem_id=ecosystem_id)
    reconcile_pending = _count_openrouter_reconcile_pending(db, since=since_24h, ecosystem_id=ecosystem_id)

    return {
        # Primary USD (camelCase for frontend)
        "trackedUsd24h": window_24h["trackedUsd"],
        "trackedUsd7d": window_7d["trackedUsd"],
        "knownUsd24h": window_24h["knownUsd"],
        "estimatedUsd24h": window_24h["estimatedUsd"],
        "knownUsd7d": window_7d["knownUsd"],
        "estimatedUsd7d": window_7d["estimatedUsd"],
        "videoUsd24h": window_24h["videoUsd"],
        "searchUsd24h": window_24h["searchUsd"],
        "unknownPricingCount24h": window_24h["unknownPricingCount"],
        "recordCount24h": window_24h["recordCount"],
        "byModality24h": window_24h["byModality"],
        "byProvider24h": window_24h["byProvider"],
        # Data quality / ledger health
        "unbilledFailedAttempts24h": unbilled_failed,
        "openrouterReconcilePending24h": reconcile_pending,
        "failedPcaCount24h": int(ledger.get("failed_pca_count") or 0),
        "orphanUcrRatio24h": float(ledger.get("orphan_ucr_ratio") or 0),
        "ledgerLinkRatio24h": float(ledger.get("link_ratio") or 1.0),
        "attributionGaps24h": window_24h["attributionGaps"],
        # Provider credit health (actionable for LLM throughput)
        "providerBalanceStatus": provider_balance,
        # Demoted internal gauges
        "budgetRemainingPct": float(full_collector.get("budget_remaining_pct") or 0.0),
        "budgetScope": "internal_per_ecosystem_caps_daily_usd",
        "quotaUtilizationPct": float(full_collector.get("quota_utilization_pct") or 0.0),
        # Legacy counters (pricing row status, all-time LLM rows)
        "pricingKnown": int(full_collector.get("pricing_known") or 0),
        "pricingUnknown": int(full_collector.get("pricing_unknown") or 0),
        "costRecordsTotal": int(full_collector.get("llm_cost_records_total") or 0),
        "collectedAt": now.isoformat(),
    }
