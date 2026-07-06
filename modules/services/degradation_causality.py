from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func as sa_func, or_
from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    DegradationEvent,
    DegradationState,
    Ecosystem,
    ProviderCircuitBreaker,
    ProviderHealthMetrics,
)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def degradation_threshold_evidence_line(state: Optional[DegradationState]) -> str:
    """Short, operator-facing line from persisted threshold fields (no extra DB reads)."""
    if state is None:
        return ""
    st = (getattr(state, "status", None) or "").lower()
    if st == "healthy":
        return ""
    tk = getattr(state, "threshold_key", None)
    if not tk:
        return ""
    av = getattr(state, "actual_value", None)
    tv = getattr(state, "threshold_value", None)
    if av is not None and tv is not None:
        return f"Metric {tk}: observed {av} (threshold {tv})."
    if av is not None:
        return f"Metric {tk}: observed {av}."
    return f"Metric {tk}: threshold breached (numeric snapshot not recorded)."


def _trigger_metrics_public_summary(raw: Any, *, max_keys: int = 12) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict) or not raw:
        return None
    out: Dict[str, Any] = {}
    for i, (k, v) in enumerate(raw.items()):
        if i >= max_keys:
            out["_truncated"] = True
            break
        key = str(k)[:64]
        if isinstance(v, (str, int, float, bool)) or v is None:
            out[key] = v
        elif isinstance(v, dict):
            nested: Dict[str, Any] = {}
            for j, (nk, nv) in enumerate(v.items()):
                if j >= 6:
                    nested["_truncated"] = True
                    break
                if isinstance(nv, (str, int, float, bool)) or nv is None:
                    nested[str(nk)[:64]] = nv
            if nested:
                out[key] = nested
    return out or None


def degradation_public_detail(state: Optional[DegradationState]) -> Optional[Dict[str, Any]]:
    """Structured, public-safe snapshot of a non-healthy degradation row."""
    if state is None:
        return None
    st = (getattr(state, "status", None) or "").lower()
    if st == "healthy":
        return None
    tm_summary = _trigger_metrics_public_summary(getattr(state, "trigger_metrics", None) or {})
    detail: Dict[str, Any] = {
        "scope": getattr(state, "scope", None),
        "entity_id": getattr(state, "entity_id", None),
        "status": getattr(state, "status", None),
        "reason": getattr(state, "reason", None),
        "threshold_key": getattr(state, "threshold_key", None),
        "threshold_value": getattr(state, "threshold_value", None),
        "actual_value": getattr(state, "actual_value", None),
        "triggered_by": getattr(state, "triggered_by", None),
        "degraded_at": _iso(getattr(state, "degraded_at", None)),
        "disabled_at": _iso(getattr(state, "disabled_at", None)),
        "updated_at": _iso(getattr(state, "updated_at", None)),
        "recovery_mode": getattr(state, "recovery_mode", None),
        "recovery_attempts": getattr(state, "recovery_attempts", None),
    }
    if tm_summary:
        detail["trigger_metrics_summary"] = tm_summary
    return detail


def degradation_discovery_merged_health_detail(
    ecosystem_state: Any,
    platform_state: Any,
    *,
    plat_sev: int,
    eco_sev: int,
) -> Optional[Dict[str, Any]]:
    """Structured platform + ecosystem rows for discover/public merge (non-healthy only)."""
    hd: Dict[str, Any] = {}
    if platform_state and plat_sev > 0:
        d = degradation_public_detail(platform_state)
        if d:
            hd["platform"] = d
    if ecosystem_state and eco_sev > 0:
        d = degradation_public_detail(ecosystem_state)
        if d:
            hd["ecosystem"] = d
    return hd if hd else None


def degradation_append_metric_evidence_to_reason(
    base_reason: Optional[str],
    *,
    ecosystem_state: Any,
    platform_state: Any,
    plat_sev: int,
    eco_sev: int,
) -> Optional[str]:
    """Append threshold evidence lines to a human-readable discover reason."""
    parts = [base_reason] if base_reason else []
    if platform_state and plat_sev > 0:
        ev = degradation_threshold_evidence_line(platform_state)
        if ev:
            parts.append(ev)
    if ecosystem_state and eco_sev > 0:
        ev = degradation_threshold_evidence_line(ecosystem_state)
        if ev:
            parts.append(ev)
    return " ".join(parts) if parts else None


def _truncate(value: Optional[str], limit: int = 240) -> Optional[str]:
    if not value:
        return value
    return value if len(value) <= limit else f"{value[: limit - 3]}..."


def _serialize_circuit(circuit: ProviderCircuitBreaker) -> Dict[str, Any]:
    return {
        "provider": circuit.provider,
        "model": circuit.model,
        "ecosystem_id": circuit.ecosystem_id,
        "state": circuit.state,
        "failure_count": circuit.failure_count,
        "consecutive_failures": circuit.consecutive_failures,
        "half_open_successes": circuit.half_open_successes,
        "opened_at": _iso(circuit.opened_at),
        "last_failure_at": _iso(circuit.last_failure_at),
        "last_success_at": _iso(circuit.last_success_at),
        "last_error_type": circuit.last_error_type,
        "last_error_message": _truncate(circuit.last_error_message),
        "trip_reason": _truncate(circuit.trip_reason),
        "recovery_timeout_seconds": circuit.recovery_timeout_seconds,
    }


def _serialize_metric(metric: ProviderHealthMetrics) -> Dict[str, Any]:
    return {
        "provider": metric.provider,
        "model": metric.model,
        "ecosystem_id": metric.ecosystem_id,
        "window_start": _iso(metric.window_start),
        "window_minutes": metric.window_minutes,
        "total_calls": metric.total_calls,
        "successful_calls": metric.successful_calls,
        "failed_calls": metric.failed_calls,
        "success_rate": metric.success_rate(),
        "error_rate": metric.error_rate(),
        "rate_limited_calls": metric.rate_limited_calls,
        "auth_error_calls": metric.auth_error_calls,
        "transient_error_calls": metric.transient_error_calls,
        "budget_error_calls": metric.budget_error_calls,
        "avg_latency_ms": metric.avg_latency_ms,
        "total_cost_cents": metric.total_cost_cents,
    }


def build_threshold_cause_context(
    db: Session,
    *,
    scope: str,
    entity_id: Optional[int],
    entity_name: Optional[str],
    threshold_key: Optional[str],
    actual_value: Optional[float],
    sample_size: int = 0,
) -> Dict[str, Any]:
    context: Dict[str, Any] = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "scope": scope,
        "entity_id": entity_id,
        "entity_name": entity_name,
        "threshold": {
            "key": threshold_key,
            "actual_value": actual_value,
            "sample_size": sample_size,
        },
    }

    if threshold_key != "ecosystem.llm_provider_health" or scope != "ecosystem" or entity_id is None:
        if threshold_key == "ecosystem.cost_velocity_anomaly" and scope == "ecosystem" and entity_id is not None:
            from modules.models import UnifiedCostRecord

            now = datetime.now(timezone.utc)
            recent_start = now - timedelta(hours=1)
            baseline_start = now - timedelta(hours=2)

            recent_cost = db.query(sa_func.sum(UnifiedCostRecord.cost_usd)).filter(
                UnifiedCostRecord.ecosystem_id == entity_id,
                UnifiedCostRecord.created_at >= recent_start,
                UnifiedCostRecord.created_at < now,
                UnifiedCostRecord.cost_usd.isnot(None),
            ).scalar() or 0
            baseline_cost = db.query(sa_func.sum(UnifiedCostRecord.cost_usd)).filter(
                UnifiedCostRecord.ecosystem_id == entity_id,
                UnifiedCostRecord.created_at >= baseline_start,
                UnifiedCostRecord.created_at < recent_start,
                UnifiedCostRecord.cost_usd.isnot(None),
            ).scalar() or 0
            recent_records = db.query(sa_func.count(UnifiedCostRecord.id)).filter(
                UnifiedCostRecord.ecosystem_id == entity_id,
                UnifiedCostRecord.created_at >= recent_start,
                UnifiedCostRecord.created_at < now,
                UnifiedCostRecord.cost_usd.isnot(None),
            ).scalar() or 0
            baseline_records = db.query(sa_func.count(UnifiedCostRecord.id)).filter(
                UnifiedCostRecord.ecosystem_id == entity_id,
                UnifiedCostRecord.created_at >= baseline_start,
                UnifiedCostRecord.created_at < recent_start,
                UnifiedCostRecord.cost_usd.isnot(None),
            ).scalar() or 0

            context["cost_velocity"] = {
                "recent_window": {
                    "start": recent_start.isoformat(),
                    "end": now.isoformat(),
                    "cost_usd": float(recent_cost),
                    "records": recent_records,
                },
                "baseline_window": {
                    "start": baseline_start.isoformat(),
                    "end": recent_start.isoformat(),
                    "cost_usd": float(baseline_cost),
                    "records": baseline_records,
                },
            }
        return context

    provider_rows = db.query(Agent.provider).filter(
        Agent.ecosystem_id == entity_id,
        Agent.provider.isnot(None),
    ).distinct().all()
    raw_names = [row[0] for row in provider_rows if row[0]]
    try:
        from modules.providers.routing_provider import collect_health_check_providers

        provider_names = collect_health_check_providers(db, entity_id, raw_names)
    except Exception:
        provider_names = sorted({name for name in raw_names if name})
    if not provider_names:
        return context

    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

    circuits = db.query(ProviderCircuitBreaker).filter(
        ProviderCircuitBreaker.provider.in_(provider_names),
        ProviderCircuitBreaker.state.in_(["open", "half_open"]),
        or_(
            ProviderCircuitBreaker.ecosystem_id == entity_id,
            ProviderCircuitBreaker.ecosystem_id.is_(None),
        ),
    ).all()
    serialized_circuits = [_serialize_circuit(circuit) for circuit in circuits]
    serialized_circuits.sort(
        key=lambda item: (
            0 if item["state"] == "open" else 1,
            item.get("last_failure_at") or "",
        ),
        reverse=False,
    )

    metric_rows = db.query(ProviderHealthMetrics).filter(
        ProviderHealthMetrics.provider.in_(provider_names),
        ProviderHealthMetrics.window_start >= cutoff,
        or_(
            ProviderHealthMetrics.ecosystem_id == entity_id,
            ProviderHealthMetrics.ecosystem_id.is_(None),
        ),
    ).order_by(ProviderHealthMetrics.window_start.desc()).all()

    latest_metrics_by_scope: Dict[tuple, Dict[str, Any]] = {}
    for metric in metric_rows:
        key = (metric.provider, metric.model, metric.ecosystem_id)
        if key in latest_metrics_by_scope:
            continue
        latest_metrics_by_scope[key] = _serialize_metric(metric)

    context["provider_health"] = {
        "providers_considered": provider_names,
        "active_circuits": serialized_circuits[:10],
        "latest_metrics": list(latest_metrics_by_scope.values())[:10],
        "primary_provider_incident": serialized_circuits[0] if serialized_circuits else None,
    }
    return context


def get_degradation_timeline(
    db: Session,
    *,
    scope: str,
    entity_id: Optional[int],
    limit: int = 5,
) -> List[Dict[str, Any]]:
    query = db.query(DegradationEvent).filter(
        DegradationEvent.scope == scope,
    )
    if entity_id is None:
        query = query.filter(DegradationEvent.entity_id.is_(None))
    else:
        query = query.filter(DegradationEvent.entity_id == entity_id)

    events = query.order_by(DegradationEvent.created_at.desc()).limit(limit).all()
    timeline = []
    for event in events:
        snapshot = event.metrics_snapshot if isinstance(event.metrics_snapshot, dict) else {}
        timeline.append(
            {
                "event_type": event.event_type,
                "previous_status": event.previous_status,
                "new_status": event.new_status,
                "reason": event.reason,
                "threshold_key": event.threshold_key,
                "actual_value": event.actual_value,
                "triggered_by": event.triggered_by,
                "created_at": _iso(event.created_at),
                "incident_id": snapshot.get("incident_id"),
                "primary_provider_incident": (
                    snapshot.get("provider_health", {}) or {}
                ).get("primary_provider_incident"),
            }
        )
    return timeline


def degradation_tool_extras(
    db: Session,
    state: DegradationState,
    *,
    timeline_limit: int = 0,
) -> Dict[str, Any]:
    """Evidence + structured detail (+ optional timeline) for MCP / health surfaces."""
    out: Dict[str, Any] = {
        "evidence_line": degradation_threshold_evidence_line(state),
        "detail": degradation_public_detail(state),
    }
    if timeline_limit > 0:
        out["recent_events"] = get_degradation_timeline(
            db, scope=state.scope, entity_id=state.entity_id, limit=timeline_limit
        )
    return out


def degradation_entity_display_name(db: Session, state: DegradationState) -> Optional[str]:
    if state.scope == "agent" and state.entity_id:
        agent = db.query(Agent).filter(Agent.id == state.entity_id).first()
        if agent and getattr(agent, "name", None):
            return str(agent.name)
        return f"Agent {state.entity_id}"
    if state.scope == "ecosystem" and state.entity_id:
        eco = db.query(Ecosystem).filter(Ecosystem.id == state.entity_id).first()
        if eco and getattr(eco, "name", None):
            return str(eco.name)
        return f"Ecosystem {state.entity_id}"
    if state.scope == "platform":
        return "LaborForge Platform"
    return None


def degradation_state_mcp_base(state: DegradationState) -> Dict[str, Any]:
    return {
        "id": state.id,
        "scope": state.scope,
        "entity_id": state.entity_id,
        "status": state.status,
        "reason": state.reason,
        "triggered_by": state.triggered_by,
        "threshold_key": state.threshold_key,
        "threshold_value": state.threshold_value,
        "actual_value": state.actual_value,
        "recovery_mode": state.recovery_mode,
        "degraded_at": _iso(state.degraded_at),
        "disabled_at": _iso(state.disabled_at),
        "recovered_at": _iso(state.recovered_at),
        "recovery_attempts": state.recovery_attempts,
    }


def degradation_mcp_status_row(db: Session, state: DegradationState) -> Dict[str, Any]:
    row = degradation_state_mcp_base(state)
    row["entity_name"] = degradation_entity_display_name(db, state)
    row.update(degradation_tool_extras(db, state, timeline_limit=0))
    return row


def degradation_mcp_list_entry(
    db: Session,
    state: DegradationState,
    *,
    timeline_limit: int = 3,
) -> Dict[str, Any]:
    row = {
        "entity_id": state.entity_id,
        "entity_name": degradation_entity_display_name(db, state),
        "status": state.status,
        "reason": state.reason,
        "recovery_mode": state.recovery_mode,
        "threshold_key": state.threshold_key,
        "threshold_value": state.threshold_value,
        "actual_value": state.actual_value,
        "triggered_by": state.triggered_by,
        "degraded_at": _iso(state.degraded_at),
    }
    row.update(degradation_tool_extras(db, state, timeline_limit=timeline_limit))
    return row


def degradation_active_samples_for_platform_health(
    db: Session,
    states: List[DegradationState],
    *,
    timeline_limit: int = 3,
) -> List[Dict[str, Any]]:
    """Non-healthy rows with batched name resolution (used by get_platform_health)."""
    agent_ids = [int(s.entity_id) for s in states if s.scope == "agent" and s.entity_id is not None]
    eco_ids = [int(s.entity_id) for s in states if s.scope == "ecosystem" and s.entity_id is not None]
    name_by_agent: Dict[int, str] = {}
    if agent_ids:
        for row in db.query(Agent.id, Agent.name).filter(Agent.id.in_(agent_ids)).all():
            name_by_agent[int(row[0])] = str(row[1] or "")
    name_by_eco: Dict[int, str] = {}
    if eco_ids:
        for row in db.query(Ecosystem.id, Ecosystem.name).filter(Ecosystem.id.in_(eco_ids)).all():
            name_by_eco[int(row[0])] = str(row[1] or "")

    samples: List[Dict[str, Any]] = []
    for st in states:
        detail = degradation_public_detail(st)
        if not detail:
            continue
        if st.scope == "agent" and st.entity_id is not None:
            en = name_by_agent.get(int(st.entity_id))
        elif st.scope == "ecosystem" and st.entity_id is not None:
            en = name_by_eco.get(int(st.entity_id))
        elif st.scope == "platform":
            en = "LaborForge Platform"
        else:
            en = None
        extras = degradation_tool_extras(db, st, timeline_limit=timeline_limit)
        samples.append({"entity_name": en, **extras})
    return samples


def build_state_cause_context(
    db: Session,
    state: DegradationState,
    *,
    include_timeline: bool = True,
    timeline_limit: int = 5,
) -> Dict[str, Any]:
    trigger_metrics = state.trigger_metrics if isinstance(state.trigger_metrics, dict) else {}
    derived_context = build_threshold_cause_context(
        db,
        scope=state.scope,
        entity_id=state.entity_id,
        entity_name=None,
        threshold_key=state.threshold_key,
        actual_value=state.actual_value,
        sample_size=0,
    )
    synthetic_incident_id = (
        f"legacy:{state.scope}:{state.entity_id if state.entity_id is not None else 'platform'}:"
        f"{_iso(state.created_at) or _iso(state.updated_at) or 'unknown'}"
    )
    cause = {
        "incident_id": trigger_metrics.get("incident_id") or synthetic_incident_id,
        "captured_at": trigger_metrics.get("captured_at") or derived_context.get("captured_at"),
        "last_transition_at": trigger_metrics.get("last_transition_at") or _iso(state.updated_at),
        "threshold": trigger_metrics.get("threshold") or derived_context.get("threshold"),
        "provider_health": trigger_metrics.get("provider_health") or derived_context.get("provider_health"),
    }
    if include_timeline:
        cause["timeline"] = get_degradation_timeline(
            db,
            scope=state.scope,
            entity_id=state.entity_id,
            limit=timeline_limit,
        )
    return cause


def get_related_provider_degradation_states(
    db: Session,
    *,
    provider: str,
    limit: int = 5,
) -> List[Dict[str, Any]]:
    states = db.query(DegradationState).filter(
        DegradationState.status != "healthy",
    ).order_by(DegradationState.updated_at.desc()).all()

    related: List[Dict[str, Any]] = []
    for state in states:
        cause = build_state_cause_context(db, state, include_timeline=False)
        provider_health = cause.get("provider_health") or {}
        providers_considered = set(provider_health.get("providers_considered") or [])
        primary_incident = provider_health.get("primary_provider_incident") or {}
        if provider not in providers_considered and primary_incident.get("provider") != provider:
            continue

        related.append(
            {
                "incident_id": cause.get("incident_id"),
                "scope": state.scope,
                "entity_id": state.entity_id,
                "status": state.status,
                "reason": state.reason,
                "threshold_key": state.threshold_key,
                "updated_at": _iso(state.updated_at),
                "primary_provider_incident": primary_incident or None,
            }
        )
        if len(related) >= limit:
            break

    return related
