"""Public live-activity metrics — platform throughput (tokens/sec, cost/min)."""
from __future__ import annotations

import logging
import time
from typing import Any, Dict

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.services.metrics.rates import RateMetricsCollector
from modules.services.metrics.throughput import (
    DEFAULT_WINDOW_SECONDS,
    MAX_WINDOW_SECONDS,
    MIN_WINDOW_SECONDS,
    ThroughputMetricsCollector,
)
from modules.services.public_cost_metrics_service import is_platform_public_cost_visible

logger = logging.getLogger(__name__)

router = APIRouter(tags=["public-metrics"])

# Short in-process cache (mirrors the other public endpoints) so a polling client
# — e.g. the desktop shell's Overview — doesn't run the aggregate every few seconds.
_CACHE: Dict[str, Any] = {"ts": 0.0, "window": None, "payload": None}
_TTL_SECONDS = 10.0


@router.get("/metrics/throughput")
def public_throughput(
    window: int = Query(DEFAULT_WINDOW_SECONDS, ge=MIN_WINDOW_SECONDS, le=MAX_WINDOW_SECONDS),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Platform-wide live LLM activity rate over a trailing window.

    Always returns ``tokens_per_sec``; ``cost_per_min`` is included only when
    platform cost visibility is enabled (same gate as the public cost surface).
    """
    now = time.time()
    cached = _CACHE
    if cached["payload"] is not None and cached["window"] == window and (now - cached["ts"]) < _TTL_SECONDS:
        return cached["payload"]

    collector = ThroughputMetricsCollector(db)
    full = collector.collect(window_seconds=window)  # platform scope (no id filters)
    payload = collector.get_public_metrics(full)

    try:
        if is_platform_public_cost_visible(db):
            payload["cost_per_min"] = full["cost_per_min"]
            payload["cost_usd"] = full["cost_usd"]
    except Exception as exc:  # visibility check is best-effort; never fail the metric
        logger.warning("throughput cost-visibility check failed: %s", exc)

    # Generic over-time rates (actions/min, messages/min, conversations/hr, …) —
    # non-sensitive counts, always public. Best-effort: never fail the endpoint.
    try:
        payload["rates"] = RateMetricsCollector(db).collect()  # platform scope
    except Exception as exc:
        logger.warning("rate metrics failed: %s", exc)
        payload["rates"] = {}

    # Health signal — how many things the degradation system has currently paused,
    # so a monitor can show "something is wrong / poorly performing" alongside the
    # activity rate. Counts only (no tenant identities), so it carries no more than
    # the already-public /health "degraded" flag. Best-effort: never fail the
    # endpoint, and never block on it.
    try:
        payload["health"] = _degradation_health(db)
    except Exception as exc:
        logger.warning("degradation health metrics failed: %s", exc)
        payload["health"] = None

    # Errors/warnings/failures over the same trailing window as the activity rate,
    # from the platform's own log stream + call ledgers — counts only, no message
    # bodies or tenant identities. Best-effort: never fail the endpoint.
    try:
        from modules.services.metrics.issues import IssueMetricsCollector

        payload["issues"] = IssueMetricsCollector(db).collect(window_seconds=window)
    except Exception as exc:
        logger.warning("issue metrics failed: %s", exc)
        payload["issues"] = {}

    _CACHE.update(ts=now, window=window, payload=payload)
    return payload


# Short cache for the generation-call feed — the Console polls it every ~2s; this keeps the
# provider_call_attempts read off the hot path while staying live enough for a "now" feed.
_FEED_CACHE: Dict[str, Any] = {"ts": 0.0, "limit": None, "payload": None}
_FEED_TTL_SECONDS = 2.0


@router.get("/metrics/generation-calls")
def public_generation_calls(
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Recent provider calls (newest first) across every modality — text, embedding, audio, video,
    image — for a live "what's generating now" feed. ``active=true`` marks in-flight calls.

    Per-call cost is included only when platform cost visibility is enabled (same gate as
    ``/metrics/throughput``); otherwise ``costUsd`` is null and tokens stand in. Carries no tenant
    identities (no ecosystem/agent), so it's no more revealing than the existing throughput rate.
    """
    now = time.time()
    cached = _FEED_CACHE
    if cached["payload"] is not None and cached["limit"] == limit and (now - cached["ts"]) < _FEED_TTL_SECONDS:
        return cached["payload"]

    from modules.services.generation_feed import recent_generation_calls

    include_cost = False
    try:
        include_cost = is_platform_public_cost_visible(db)
    except Exception as exc:  # visibility check is best-effort; never fail the feed
        logger.warning("generation-calls cost-visibility check failed: %s", exc)

    calls = recent_generation_calls(db, limit=limit, include_cost=include_cost)
    payload: Dict[str, Any] = {"calls": calls, "costVisible": include_cost}
    _FEED_CACHE.update(ts=now, limit=limit, payload=payload)
    return payload


@router.get("/metrics/generation-calls/{call_id}/trace")
def public_generation_call_trace(call_id: int, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Expand one Generation Calls card into its turn: the tool calls and sibling
    provider calls that share its trace_id — the data source for the Console's
    Generation Calls "expand" action.

    A call with no resolvable trace (background/non-conversational calls —
    embeddings, autonomous jobs) has no trace_id and returns an empty
    expansion, not an error: the card still renders, it just has nothing to
    expand.

    Same public-without-login posture as /metrics/generation-calls (see its
    docstring); this is a narrower, unauthenticated slice of what the
    authenticated /api/activity trace expansion returns — see
    generation_feed.trace_related_activity for exactly what's excluded, and
    generation_feed._trace_ids_by_cost_record for why this resolves via
    cost_record_id rather than the call's own (essentially always-NULL)
    message_id.
    """
    from modules.models import Message, ProviderCallAttempt, UnifiedCostRecord
    from modules.services.generation_feed import trace_related_activity

    call = (
        db.query(ProviderCallAttempt.cost_record_id)
        .filter(ProviderCallAttempt.id == call_id)
        .first()
    )
    if not call or not call.cost_record_id:
        return {"traceId": None, "toolCalls": [], "relatedCalls": []}

    message_id = (
        db.query(UnifiedCostRecord.message_id)
        .filter(UnifiedCostRecord.id == call.cost_record_id)
        .scalar()
    )
    trace_id = (
        db.query(Message.trace_id).filter(Message.id == message_id).scalar()
        if message_id else None
    )
    if not trace_id:
        return {"traceId": None, "toolCalls": [], "relatedCalls": []}

    return trace_related_activity(db, trace_id, exclude_call_id=call_id)


def _degradation_health(db: Session) -> Dict[str, Any]:
    """Count active (un-recovered) degradation states by scope.

    A row is "active" while ``recovered_at IS NULL`` and the status is degraded or
    disabled — i.e. the degradation system has paused or disabled the entity and
    not yet healed it. ``degradation_states`` is not RLS-scoped (it's platform
    operational state, written cross-tenant by workers), so the public app role
    reads it without tenant context.
    """
    from sqlalchemy import func

    from modules.models import DegradationState

    rows = (
        db.query(DegradationState.scope, func.count())
        .filter(
            DegradationState.recovered_at.is_(None),
            DegradationState.status.in_(("degraded", "disabled")),
        )
        .group_by(DegradationState.scope)
        .all()
    )
    by_scope = {str(scope): int(count) for scope, count in rows}
    return {
        "degraded_total": sum(by_scope.values()),
        "degraded_ecosystems": by_scope.get("ecosystem", 0),
        "degraded_agents": by_scope.get("agent", 0),
        "degraded_platform": by_scope.get("platform", 0),
    }
