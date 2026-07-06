"""
Cost Analytics API - Multi-dimensional cost analytics with time-series visualization.

Provides:
- Time-series cost data with granularity (day/week)
- Cost breakdown by agent
- Cost breakdown by model
- Token analytics
- Workflow costs
- Period-over-period comparison
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Float, and_, case, cast, func, literal
from sqlalchemy.orm import Session

from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.api.auth import current_active_user
from modules.database import get_db
from modules.models import (
    Agent,
    Conversation,
    LangGraphWorkflow,
    Message,
    ProviderModel,
    UnifiedCostRecord,
    User,
    WorkflowExecution,
)
from modules.services.unified_cost_service import (
    UnifiedCostService,
    cost_status_for_record,
    parse_cost_window,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/cost-analytics", tags=["cost-analytics"])


def _require_scope_access(
    *,
    scope: str,
    requested_ecosystem_id: Optional[int],
    header_ecosystem_id: int,
    user: User,
) -> int:
    """Validate scope access and return effective ecosystem ID."""
    if scope not in ("platform", "ecosystem"):
        raise HTTPException(status_code=400, detail="scope must be 'platform' or 'ecosystem'")

    if scope == "platform":
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Platform scope requires superuser privileges")
        return header_ecosystem_id

    effective = requested_ecosystem_id or header_ecosystem_id
    if user.is_superuser:
        return effective
    if requested_ecosystem_id and requested_ecosystem_id != header_ecosystem_id:
        raise HTTPException(status_code=403, detail="Non-superusers cannot query other ecosystems")
    require_ecosystem_membership(user, header_ecosystem_id)
    return effective


def _parse_range(range_str: str) -> timedelta:
    """Parse time range string to timedelta."""
    mapping = {
        "7d": timedelta(days=7),
        "30d": timedelta(days=30),
        "90d": timedelta(days=90),
    }
    return mapping.get(range_str, timedelta(days=30))


# ─── DTOs ─────────────────────────────────────────────────────────────────────


class CostTimeSeriesDataPoint(BaseModel):
    """Single data point in time series."""
    date: str
    cost_usd: float
    input_tokens: int
    output_tokens: int
    message_count: int
    group_key: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class CostComparison(BaseModel):
    """Period-over-period comparison."""
    previous_total: float
    current_total: float
    change_percent: float
    direction: str  # "up", "down", "stable"

    model_config = ConfigDict(from_attributes=True)


class CostTimeSeriesResponse(BaseModel):
    """Time series response with comparison."""
    scope: str
    range: str
    granularity: str
    series: List[CostTimeSeriesDataPoint]
    comparison: Optional[CostComparison] = None

    model_config = ConfigDict(from_attributes=True)


class AgentCost(BaseModel):
    """Cost breakdown by agent."""
    agent_id: int
    agent_name: str
    agent_slug: str
    total_cost_usd: float
    input_tokens: int
    output_tokens: int
    message_count: int
    conversation_count: int
    avg_cost_per_conversation: float

    model_config = ConfigDict(from_attributes=True)


class CostByAgentResponse(BaseModel):
    """Agent cost breakdown response."""
    agents: List[AgentCost]
    total_cost_usd: float

    model_config = ConfigDict(from_attributes=True)


class ModelCost(BaseModel):
    """Cost breakdown by model."""
    provider: str
    model_name: str
    total_cost_usd: float
    input_tokens: int
    output_tokens: int
    message_count: int
    input_price_per_1m: Optional[float] = None
    output_price_per_1m: Optional[float] = None

    model_config = ConfigDict(from_attributes=True)


class CostByModelResponse(BaseModel):
    """Model cost breakdown response."""
    models: List[ModelCost]
    total_cost_usd: float

    model_config = ConfigDict(from_attributes=True)


class TokenAnalyticsResponse(BaseModel):
    """Token usage analytics."""
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int
    input_output_ratio: float
    avg_tokens_per_message: float
    by_provider: Dict[str, Dict[str, int]]

    model_config = ConfigDict(from_attributes=True)


class WorkflowCostEntry(BaseModel):
    """Single workflow cost entry."""
    workflow_id: int
    workflow_name: str
    workflow_slug: str
    execution_count: int
    total_cost_usd: float
    total_input_tokens: int
    total_output_tokens: int
    avg_cost_per_execution: float

    model_config = ConfigDict(from_attributes=True)


class WorkflowCostsResponse(BaseModel):
    """Workflow costs response."""
    workflows: List[WorkflowCostEntry]
    total_cost_usd: float
    total_executions: int

    model_config = ConfigDict(from_attributes=True)


class ModalityCost(BaseModel):
    """Cost breakdown by modality."""
    modality: str
    display_name: str
    total_cost_usd: float
    record_count: int
    known_cost_count: int
    unknown_cost_count: int
    # Modality-specific metrics
    total_input_tokens: Optional[int] = None
    total_output_tokens: Optional[int] = None
    total_characters: Optional[int] = None
    total_duration_seconds: Optional[float] = None
    total_image_count: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class CostByModalityResponse(BaseModel):
    """Modality cost breakdown response."""
    modalities: List[ModalityCost]
    total_cost_usd: float
    total_records: int
    unknown_pricing_count: int

    model_config = ConfigDict(from_attributes=True)


# ─── Helper Functions ─────────────────────────────────────────────────────────


def _build_cost_expression(db: Session):
    """Build the cost calculation expression for messages."""
    input_tokens_expr = case(
        (Message.input_tokens.isnot(None), cast(Message.input_tokens, Float)),
        else_=cast(Message.tokens_used, Float) * literal(0.7),
    )
    output_tokens_expr = case(
        (Message.output_tokens.isnot(None), cast(Message.output_tokens, Float)),
        else_=cast(Message.tokens_used, Float) * literal(0.3),
    )

    cost_expr = (
        (input_tokens_expr / literal(1_000_000.0)) * cast(ProviderModel.input_price_per_1m_tokens, Float)
        + (output_tokens_expr / literal(1_000_000.0)) * cast(ProviderModel.output_price_per_1m_tokens, Float)
    )

    return input_tokens_expr, output_tokens_expr, cost_expr


# ─── Endpoints ────────────────────────────────────────────────────────────────


@router.get("/time-series", response_model=CostTimeSeriesResponse)
def get_cost_time_series(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("30d", pattern="^(7d|30d|90d)$"),
    granularity: str = Query("day", pattern="^(day|week)$"),
    group_by: Optional[str] = Query(None, pattern="^(provider|model|agent)$"),
    include_comparison: bool = Query(True),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get cost time series data with optional grouping and period comparison.

    Returns costs aggregated by time period (day/week) with optional breakdown
    by provider, model, or agent.
    """
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    cost_window = parse_cost_window(range)
    service = UnifiedCostService(db)
    records = service._cost_query(
        since=cost_window.since,
        until=cost_window.until,
        ecosystem_id=effective_ecosystem_id,
        scope=scope,
    ).all()

    buckets: Dict[str, Dict[str, Any]] = {}
    for record in records:
        if not record.created_at:
            continue
        if granularity == "week":
            bucket_date = (record.created_at - timedelta(days=record.created_at.weekday())).date()
        else:
            bucket_date = record.created_at.date()
        bucket_key = bucket_date.isoformat()
        bucket = buckets.setdefault(bucket_key, {
            "cost_usd": 0.0,
            "input_tokens": 0,
            "output_tokens": 0,
            "message_count": 0,
        })
        if cost_status_for_record(record) in {"known", "estimated"}:
            bucket["cost_usd"] += float(record.cost_usd or 0.0)
        bucket["input_tokens"] += int(record.input_tokens or 0)
        bucket["output_tokens"] += int(record.output_tokens or 0)
        bucket["message_count"] += 1

    series = [
        CostTimeSeriesDataPoint(
            date=key,
            cost_usd=float(value["cost_usd"]),
            input_tokens=int(value["input_tokens"]),
            output_tokens=int(value["output_tokens"]),
            message_count=int(value["message_count"]),
        )
        for key, value in sorted(buckets.items())
    ]

    # Calculate comparison if requested
    comparison = None
    if include_comparison:
        current_total = sum(s.cost_usd for s in series)
        window_delta = cost_window.until - cost_window.since
        previous_summary = service.summarize_canonical_costs(
            since=cost_window.since - window_delta,
            until=cost_window.since,
            ecosystem_id=effective_ecosystem_id,
            scope=scope,
        )
        previous_total = float(previous_summary["tracked_cost_usd"])

        if previous_total > 0:
            change_percent = ((current_total - previous_total) / previous_total) * 100
        else:
            change_percent = 100.0 if current_total > 0 else 0.0

        direction = "stable"
        if change_percent > 5:
            direction = "up"
        elif change_percent < -5:
            direction = "down"

        comparison = CostComparison(
            previous_total=previous_total,
            current_total=current_total,
            change_percent=round(change_percent, 2),
            direction=direction,
        )

    return CostTimeSeriesResponse(
        scope=scope,
        range=range,
        granularity=granularity,
        series=series,
        comparison=comparison,
    )


@router.get("/by-agent", response_model=CostByAgentResponse)
def get_cost_by_agent(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("30d", pattern="^(7d|30d|90d)$"),
    limit: int = Query(50, ge=1, le=100),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get cost breakdown by agent.

    Returns top agents by cost with their token usage and conversation counts.
    """
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    cost_window = parse_cost_window(range)
    rows = UnifiedCostService(db).aggregate_by_field(
        field_name="agent_id",
        since=cost_window.since,
        until=cost_window.until,
        ecosystem_id=effective_ecosystem_id,
        scope=scope,
        limit=limit,
    )
    agent_ids = [int(row["key"]) for row in rows if isinstance(row["key"], int)]
    agent_map = {
        agent.id: agent
        for agent in db.query(Agent).filter(Agent.id.in_(agent_ids)).all()
    } if agent_ids else {}
    agents = []
    total_cost = 0.0
    for row in rows:
        agent_id = row["key"] if isinstance(row["key"], int) else 0
        agent = agent_map.get(agent_id)
        cost = float(row["total_cost_usd"] or 0)
        total_cost += cost
        conv_count = int(row["conversation_count"] or 0)
        agents.append(AgentCost(
            agent_id=agent_id,
            agent_name=(agent.name if agent else "Unknown"),
            agent_slug=(agent.slug if agent else ""),
            total_cost_usd=cost,
            input_tokens=int(row["input_tokens"] or 0),
            output_tokens=int(row["output_tokens"] or 0),
            message_count=int(row["message_count"] or 0),
            conversation_count=conv_count,
            avg_cost_per_conversation=cost / conv_count if conv_count > 0 else 0,
        ))

    return CostByAgentResponse(agents=agents, total_cost_usd=total_cost)


@router.get("/by-model", response_model=CostByModelResponse)
def get_cost_by_model(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("30d", pattern="^(7d|30d|90d)$"),
    limit: int = Query(50, ge=1, le=100),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get cost breakdown by model.

    Returns models ranked by cost with pricing information.
    """
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    cost_window = parse_cost_window(range)
    records = UnifiedCostService(db)._cost_query(
        since=cost_window.since,
        until=cost_window.until,
        ecosystem_id=effective_ecosystem_id,
        scope=scope,
    ).all()
    grouped: Dict[tuple, Dict[str, Any]] = {}
    for record in records:
        key = (record.provider or "unknown", record.model_name or "unknown")
        bucket = grouped.setdefault(key, {
            "cost": 0.0,
            "input": 0,
            "output": 0,
            "records": 0,
        })
        if cost_status_for_record(record) in {"known", "estimated"}:
            bucket["cost"] += float(record.cost_usd or 0.0)
        bucket["input"] += int(record.input_tokens or 0)
        bucket["output"] += int(record.output_tokens or 0)
        bucket["records"] += 1

    catalog_rows = db.query(ProviderModel).all()
    pricing_map = {
        (row.provider, row.model_name): row
        for row in catalog_rows
    }
    results = sorted(grouped.items(), key=lambda item: (item[1]["cost"], item[1]["records"]), reverse=True)[:limit]

    models = []
    total_cost = 0.0
    for (provider, model_name), values in results:
        cost = float(values["cost"] or 0)
        total_cost += cost
        pricing = pricing_map.get((provider, model_name))
        models.append(ModelCost(
            provider=str(provider or "unknown"),
            model_name=str(model_name or "unknown"),
            total_cost_usd=cost,
            input_tokens=int(values["input"] or 0),
            output_tokens=int(values["output"] or 0),
            message_count=int(values["records"] or 0),
            input_price_per_1m=float(pricing.input_price_per_1m_tokens) if pricing and pricing.input_price_per_1m_tokens else None,
            output_price_per_1m=float(pricing.output_price_per_1m_tokens) if pricing and pricing.output_price_per_1m_tokens else None,
        ))

    return CostByModelResponse(models=models, total_cost_usd=total_cost)


@router.get("/tokens", response_model=TokenAnalyticsResponse)
def get_token_analytics(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("30d", pattern="^(7d|30d|90d)$"),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get token usage analytics.

    Returns total tokens, input/output ratio, and breakdown by provider.
    """
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    cost_window = parse_cost_window(range)
    records = UnifiedCostService(db)._cost_query(
        since=cost_window.since,
        until=cost_window.until,
        ecosystem_id=effective_ecosystem_id,
        scope=scope,
    ).all()
    total_input = sum(int(record.input_tokens or 0) for record in records)
    total_output = sum(int(record.output_tokens or 0) for record in records)
    message_count = len(records)
    total_tokens = total_input + total_output

    by_provider: Dict[str, Dict[str, int]] = {}
    for record in records:
        provider = str(record.provider or "unknown")
        bucket = by_provider.setdefault(provider, {"input": 0, "output": 0})
        bucket["input"] += int(record.input_tokens or 0)
        bucket["output"] += int(record.output_tokens or 0)

    return TokenAnalyticsResponse(
        total_input_tokens=total_input,
        total_output_tokens=total_output,
        total_tokens=total_tokens,
        input_output_ratio=round(total_input / total_output, 2) if total_output > 0 else 0,
        avg_tokens_per_message=round(total_tokens / message_count, 2) if message_count > 0 else 0,
        by_provider=by_provider,
    )


@router.get("/workflows", response_model=WorkflowCostsResponse)
def get_workflow_costs(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("30d", pattern="^(7d|30d|90d)$"),
    limit: int = Query(50, ge=1, le=100),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get cost breakdown by workflow.

    Returns workflows ranked by total cost with execution counts.
    """
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    cost_window = parse_cost_window(range)
    records = UnifiedCostService(db)._cost_query(
        since=cost_window.since,
        until=cost_window.until,
        ecosystem_id=effective_ecosystem_id,
        scope=scope,
    ).filter(UnifiedCostRecord.workflow_execution_id.isnot(None)).all()
    execution_ids = sorted({int(record.workflow_execution_id) for record in records if record.workflow_execution_id})
    executions = {
        execution.id: execution
        for execution in db.query(WorkflowExecution).filter(WorkflowExecution.id.in_(execution_ids)).all()
    } if execution_ids else {}
    workflow_ids = sorted({execution.workflow_id for execution in executions.values() if execution.workflow_id})
    workflow_map = {
        workflow.id: workflow
        for workflow in db.query(LangGraphWorkflow).filter(LangGraphWorkflow.id.in_(workflow_ids)).all()
    } if workflow_ids else {}
    grouped: Dict[int, Dict[str, Any]] = {}
    for record in records:
        execution = executions.get(record.workflow_execution_id)
        if not execution or not execution.workflow_id:
            continue
        bucket = grouped.setdefault(execution.workflow_id, {
            "execution_ids": set(),
            "cost": 0.0,
            "input": 0,
            "output": 0,
        })
        bucket["execution_ids"].add(execution.id)
        if cost_status_for_record(record) in {"known", "estimated"}:
            bucket["cost"] += float(record.cost_usd or 0.0)
        bucket["input"] += int(record.input_tokens or 0)
        bucket["output"] += int(record.output_tokens or 0)
    results = sorted(grouped.items(), key=lambda item: item[1]["cost"], reverse=True)[:limit]
    workflows = []
    total_cost = 0.0
    total_executions = 0
    for workflow_id, values in results:
        workflow = workflow_map.get(workflow_id)
        cost = float(values["cost"] or 0)
        exec_count = len(values["execution_ids"])
        total_cost += cost
        total_executions += exec_count
        workflows.append(WorkflowCostEntry(
            workflow_id=workflow_id,
            workflow_name=(workflow.name if workflow else "Unknown"),
            workflow_slug=(workflow.slug if workflow else ""),
            execution_count=exec_count,
            total_cost_usd=cost,
            total_input_tokens=int(values["input"] or 0),
            total_output_tokens=int(values["output"] or 0),
            avg_cost_per_execution=cost / exec_count if exec_count > 0 else 0,
        ))

    return WorkflowCostsResponse(
        workflows=workflows,
        total_cost_usd=total_cost,
        total_executions=total_executions,
    )


# Modality display names
MODALITY_DISPLAY_NAMES = {
    "llm": "LLM (Chat/Completion)",
    "embedding": "Embeddings",
    "tts": "Text-to-Speech",
    "stt": "Speech-to-Text",
    "image_gen": "Image Generation",
    "image_analysis": "Image Analysis",
    "video_gen": "Video Generation",
}


@router.get("/by-modality", response_model=CostByModalityResponse)
def get_cost_by_modality(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("30d", pattern="^(7d|30d|90d)$"),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get cost breakdown by modality from unified cost records.

    Returns costs grouped by modality (LLM, embedding, TTS, STT, image, video)
    with modality-specific metrics.

    This endpoint queries the unified_cost_records table which tracks costs
    across all AI modalities captured at the provider layer.
    """
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    window = _parse_range(range)
    start = datetime.now(timezone.utc) - window

    # Query unified cost records grouped by modality
    query = (
        db.query(
            UnifiedCostRecord.modality,
            func.coalesce(func.sum(cast(UnifiedCostRecord.cost_usd, Float)), 0).label("total_cost_usd"),
            func.count(UnifiedCostRecord.id).label("record_count"),
            func.sum(case(
                (UnifiedCostRecord.pricing_status == "known", 1),
                else_=0,
            )).label("known_cost_count"),
            func.sum(case(
                (UnifiedCostRecord.pricing_status == "unknown", 1),
                else_=0,
            )).label("unknown_cost_count"),
            func.coalesce(func.sum(UnifiedCostRecord.input_tokens), 0).label("total_input_tokens"),
            func.coalesce(func.sum(UnifiedCostRecord.output_tokens), 0).label("total_output_tokens"),
            func.coalesce(func.sum(UnifiedCostRecord.characters), 0).label("total_characters"),
            func.coalesce(func.sum(cast(UnifiedCostRecord.duration_seconds, Float)), 0).label("total_duration_seconds"),
            func.coalesce(func.sum(UnifiedCostRecord.image_count), 0).label("total_image_count"),
        )
        .filter(UnifiedCostRecord.created_at >= start)
    )

    if scope == "ecosystem":
        query = query.filter(UnifiedCostRecord.ecosystem_id == effective_ecosystem_id)

    query = query.group_by(UnifiedCostRecord.modality).order_by(
        func.sum(cast(UnifiedCostRecord.cost_usd, Float)).desc().nullslast()
    )

    results = query.all()

    modalities = []
    total_cost = 0.0
    total_records = 0
    unknown_pricing_count = 0

    for row in results:
        cost = float(row.total_cost_usd or 0)
        record_count = int(row.record_count or 0)
        unknown_count = int(row.unknown_cost_count or 0)

        total_cost += cost
        total_records += record_count
        unknown_pricing_count += unknown_count

        modality = row.modality or "unknown"
        modalities.append(ModalityCost(
            modality=modality,
            display_name=MODALITY_DISPLAY_NAMES.get(modality, modality.replace("_", " ").title()),
            total_cost_usd=cost,
            record_count=record_count,
            known_cost_count=int(row.known_cost_count or 0),
            unknown_cost_count=unknown_count,
            total_input_tokens=int(row.total_input_tokens or 0) if row.total_input_tokens else None,
            total_output_tokens=int(row.total_output_tokens or 0) if row.total_output_tokens else None,
            total_characters=int(row.total_characters or 0) if row.total_characters else None,
            total_duration_seconds=float(row.total_duration_seconds or 0) if row.total_duration_seconds else None,
            total_image_count=int(row.total_image_count or 0) if row.total_image_count else None,
        ))

    return CostByModalityResponse(
        modalities=modalities,
        total_cost_usd=total_cost,
        total_records=total_records,
        unknown_pricing_count=unknown_pricing_count,
    )


@router.get("/coverage-gaps")
def get_cost_coverage_gaps(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("30d", pattern="^(7d|30d|90d)$"),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """Return canonical cost coverage gaps: unknown pricing, orphan rows, and attribution holes."""
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )
    cost_window = parse_cost_window(range)
    summary = UnifiedCostService(db).summarize_canonical_costs(
        since=cost_window.since,
        until=cost_window.until,
        ecosystem_id=effective_ecosystem_id,
        scope=scope,
    )
    return {
        "scope": scope,
        "ecosystem_id": None if scope == "platform" else effective_ecosystem_id,
        "range": range,
        "unknown_pricing": {
            "count": summary["unknown_cost_count"],
            "units_by_type": summary["unknown_units_by_type"],
            "entries_by_source_type": summary["unknown_entries_by_source_type"],
        },
        "attribution_gaps": summary["attribution_gaps"],
        "pricing_status_counts": summary["pricing_status_counts"],
        "possible_untracked_provider_spend": {
            "status": "requires_vendor_reconciliation",
            "message": "Compare provider invoice/credit deltas against tracked known + estimated UCR spend for the same reset window.",
        },
    }


class ExtendedTokenMetrics(BaseModel):
    """Extended token metrics capturing hidden costs (2026-02)."""
    # Hidden cost categories
    reasoning_tokens: int  # Chain-of-thought tokens (o1, o3, DeepSeek R1)
    cache_read_tokens: int  # Tokens served from prompt cache (savings)
    cache_creation_tokens: int  # Tokens written to cache (initial cost)
    audio_tokens: int  # Audio processing tokens
    retry_tokens: int  # Tokens consumed by failed attempts
    # Context tracking
    context_tokens_total: int  # Total context tokens (history + prompt)
    context_tokens_avg: float  # Average context per message
    context_tokens_max: int  # Peak context size
    # Standard tokens for reference
    input_tokens: int
    output_tokens: int
    message_count: int
    # Derived efficiency metrics
    cache_hit_ratio: float  # cache_read / (cache_read + cache_creation)
    retry_waste_ratio: float  # retry_tokens / (input + output)
    # Metadata
    time_range: str
    calculated_at: str

    model_config = ConfigDict(from_attributes=True)


@router.get("/extended-tokens", response_model=ExtendedTokenMetrics)
def get_extended_token_metrics(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("7d", pattern="^(7d|30d|90d)$"),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get extended token metrics that capture hidden costs (2026-02).

    These metrics help identify:
    - **Wasted spend**: retry_tokens shows tokens consumed by failed attempts
    - **Cache efficiency**: cache_hit_ratio shows prompt cache effectiveness
    - **Context bloat**: context_tokens_avg/max shows conversation history growth
    - **Hidden reasoning**: reasoning_tokens shows chain-of-thought costs

    Use these metrics to optimize:
    1. High retry_waste_ratio → investigate provider stability or rate limits
    2. Low cache_hit_ratio → consider caching strategies for system prompts
    3. High context_tokens_max → implement context window management
    4. High reasoning_tokens → consider non-reasoning models for simple tasks
    """
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    from modules.services.dashboard_costs_service import DashboardCostsService

    cost_service = DashboardCostsService(db)
    metrics = cost_service.get_extended_token_metrics(
        scope=scope,
        ecosystem_id=effective_ecosystem_id if scope == "ecosystem" else None,
        time_range=range,
    )

    return ExtendedTokenMetrics(**metrics)


# ─── Per-Request Cost Attribution (Week 2) ─────────────────────────────────────


class UserCost(BaseModel):
    """Cost breakdown by user."""
    user_id: int
    user_email: str
    user_name: Optional[str] = None
    total_cost_usd: float
    input_tokens: int
    output_tokens: int
    message_count: int
    conversation_count: int
    avg_cost_per_conversation: float

    model_config = ConfigDict(from_attributes=True)


class CostByUserResponse(BaseModel):
    """User cost breakdown response."""
    users: List[UserCost]
    total_cost_usd: float

    model_config = ConfigDict(from_attributes=True)


class ConversationCost(BaseModel):
    """Cost breakdown for a conversation."""
    conversation_id: int
    title: Optional[str] = None
    agent_id: Optional[int] = None
    agent_name: Optional[str] = None
    user_id: Optional[int] = None
    user_email: Optional[str] = None
    total_cost_usd: float
    input_tokens: int
    output_tokens: int
    message_count: int
    started_at: Optional[str] = None
    last_message_at: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class CostByConversationResponse(BaseModel):
    """Conversation cost breakdown response."""
    conversations: List[ConversationCost]
    total_cost_usd: float

    model_config = ConfigDict(from_attributes=True)


class ConversationCostDetail(BaseModel):
    """Detailed cost breakdown for a single conversation."""
    conversation_id: int
    title: Optional[str] = None
    agent_id: Optional[int] = None
    agent_name: Optional[str] = None
    user_id: Optional[int] = None
    user_email: Optional[str] = None
    total_cost_usd: float
    input_tokens: int
    output_tokens: int
    message_count: int
    started_at: Optional[str] = None
    last_message_at: Optional[str] = None
    # Breakdown by model
    by_model: List[ModelCost]
    # Unified cost records attribution
    unified_cost_breakdown: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


@router.get("/by-user", response_model=CostByUserResponse)
def get_cost_by_user(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("30d", pattern="^(7d|30d|90d)$"),
    limit: int = Query(50, ge=1, le=100),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get cost breakdown by user (Week 2 - Per-Request Cost Attribution).

    Returns top users by cost with their token usage and conversation counts.
    User attribution is derived through the conversation's initiating user.
    """
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    window = _parse_range(range)
    start = datetime.now(timezone.utc) - window

    input_tokens_expr, output_tokens_expr, cost_expr = _build_cost_expression(db)

    query = (
        db.query(
            Conversation.user_id,
            User.email.label("user_email"),
            User.name.label("user_name"),
            func.coalesce(func.sum(
                case(
                    (and_(
                        ProviderModel.input_price_per_1m_tokens.isnot(None),
                        ProviderModel.output_price_per_1m_tokens.isnot(None),
                    ), cost_expr),
                    else_=literal(0.0),
                )
            ), 0).label("total_cost_usd"),
            func.coalesce(func.sum(
                case(
                    (Message.input_tokens.isnot(None), Message.input_tokens),
                    else_=cast(Message.tokens_used * 0.7, Float),
                )
            ), 0).label("input_tokens"),
            func.coalesce(func.sum(
                case(
                    (Message.output_tokens.isnot(None), Message.output_tokens),
                    else_=cast(Message.tokens_used * 0.3, Float),
                )
            ), 0).label("output_tokens"),
            func.count(Message.id).label("message_count"),
            func.count(func.distinct(Conversation.id)).label("conversation_count"),
        )
        .select_from(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .join(User, Conversation.user_id == User.id)
        .outerjoin(
            ProviderModel,
            and_(
                ProviderModel.provider == Message.provider_used,
                ProviderModel.model_name == Message.model_used,
                ProviderModel.is_available == True,  # noqa: E712
            ),
        )
        .filter(
            Message.created_at >= start,
            Message.tokens_used.isnot(None),
            Message.tokens_used > 0,
            Conversation.user_id.isnot(None),
        )
    )

    if scope == "ecosystem":
        query = query.filter(Conversation.ecosystem_id == effective_ecosystem_id)

    query = (
        query.group_by(Conversation.user_id, User.email, User.name)
        .order_by(func.sum(
            case(
                (and_(
                    ProviderModel.input_price_per_1m_tokens.isnot(None),
                    ProviderModel.output_price_per_1m_tokens.isnot(None),
                ), cost_expr),
                else_=literal(0.0),
            )
        ).desc())
        .limit(limit)
    )

    results = query.all()

    users = []
    total_cost = 0.0
    for row in results:
        cost = float(row.total_cost_usd or 0)
        total_cost += cost
        conv_count = int(row.conversation_count or 1)
        users.append(UserCost(
            user_id=row.user_id,
            user_email=row.user_email or "",
            user_name=row.user_name,
            total_cost_usd=cost,
            input_tokens=int(row.input_tokens or 0),
            output_tokens=int(row.output_tokens or 0),
            message_count=int(row.message_count or 0),
            conversation_count=conv_count,
            avg_cost_per_conversation=cost / conv_count if conv_count > 0 else 0,
        ))

    return CostByUserResponse(users=users, total_cost_usd=total_cost)


@router.get("/by-conversation", response_model=CostByConversationResponse)
def get_cost_by_conversation(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("30d", pattern="^(7d|30d|90d)$"),
    limit: int = Query(50, ge=1, le=100),
    agent_id: Optional[int] = Query(None, description="Filter by agent"),
    user_id: Optional[int] = Query(None, description="Filter by user"),
    min_cost: Optional[float] = Query(None, ge=0, description="Minimum cost threshold"),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get cost breakdown by conversation (Week 2 - Per-Request Cost Attribution).

    Returns top conversations by cost with optional filters for agent, user, and minimum cost.
    Useful for identifying expensive conversations and investigating cost anomalies.
    """
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    window = _parse_range(range)
    start = datetime.now(timezone.utc) - window

    input_tokens_expr, output_tokens_expr, cost_expr = _build_cost_expression(db)

    query = (
        db.query(
            Conversation.id.label("conversation_id"),
            Conversation.title,
            Conversation.agent_id,
            Agent.name.label("agent_name"),
            Conversation.user_id,
            User.email.label("user_email"),
            func.coalesce(func.sum(
                case(
                    (and_(
                        ProviderModel.input_price_per_1m_tokens.isnot(None),
                        ProviderModel.output_price_per_1m_tokens.isnot(None),
                    ), cost_expr),
                    else_=literal(0.0),
                )
            ), 0).label("total_cost_usd"),
            func.coalesce(func.sum(
                case(
                    (Message.input_tokens.isnot(None), Message.input_tokens),
                    else_=cast(Message.tokens_used * 0.7, Float),
                )
            ), 0).label("input_tokens"),
            func.coalesce(func.sum(
                case(
                    (Message.output_tokens.isnot(None), Message.output_tokens),
                    else_=cast(Message.tokens_used * 0.3, Float),
                )
            ), 0).label("output_tokens"),
            func.count(Message.id).label("message_count"),
            func.min(Conversation.created_at).label("started_at"),
            func.max(Message.created_at).label("last_message_at"),
        )
        .select_from(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .outerjoin(Agent, Conversation.agent_id == Agent.id)
        .outerjoin(User, Conversation.user_id == User.id)
        .outerjoin(
            ProviderModel,
            and_(
                ProviderModel.provider == Message.provider_used,
                ProviderModel.model_name == Message.model_used,
                ProviderModel.is_available == True,  # noqa: E712
            ),
        )
        .filter(
            Message.created_at >= start,
            Message.tokens_used.isnot(None),
            Message.tokens_used > 0,
        )
    )

    if scope == "ecosystem":
        query = query.filter(Conversation.ecosystem_id == effective_ecosystem_id)

    # Apply optional filters
    if agent_id is not None:
        query = query.filter(Conversation.agent_id == agent_id)
    if user_id is not None:
        query = query.filter(Conversation.user_id == user_id)

    query = query.group_by(
        Conversation.id, Conversation.title, Conversation.agent_id,
        Agent.name, Conversation.user_id, User.email
    )

    # Apply minimum cost filter after grouping
    if min_cost is not None:
        query = query.having(
            func.sum(case(
                (and_(
                    ProviderModel.input_price_per_1m_tokens.isnot(None),
                    ProviderModel.output_price_per_1m_tokens.isnot(None),
                ), cost_expr),
                else_=literal(0.0),
            )) >= min_cost
        )

    query = query.order_by(func.sum(
        case(
            (and_(
                ProviderModel.input_price_per_1m_tokens.isnot(None),
                ProviderModel.output_price_per_1m_tokens.isnot(None),
            ), cost_expr),
            else_=literal(0.0),
        )
    ).desc()).limit(limit)

    results = query.all()

    conversations = []
    total_cost = 0.0
    for row in results:
        cost = float(row.total_cost_usd or 0)
        total_cost += cost
        conversations.append(ConversationCost(
            conversation_id=row.conversation_id,
            title=row.title,
            agent_id=row.agent_id,
            agent_name=row.agent_name,
            user_id=row.user_id,
            user_email=row.user_email,
            total_cost_usd=cost,
            input_tokens=int(row.input_tokens or 0),
            output_tokens=int(row.output_tokens or 0),
            message_count=int(row.message_count or 0),
            started_at=row.started_at.isoformat() if row.started_at else None,
            last_message_at=row.last_message_at.isoformat() if row.last_message_at else None,
        ))

    return CostByConversationResponse(conversations=conversations, total_cost_usd=total_cost)


@router.get("/conversation/{conversation_id}", response_model=ConversationCostDetail)
def get_conversation_cost_detail(
    conversation_id: int,
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get detailed cost breakdown for a specific conversation (Week 2 - Per-Request Cost Attribution).

    Returns comprehensive cost information including:
    - Total cost and token usage
    - Cost breakdown by model used
    - Unified cost records attribution (if available)

    Useful for auditing specific conversations or investigating cost anomalies.
    """
    # Verify conversation exists and user has access
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # Check access
    if not user.is_superuser:
        require_ecosystem_membership(user, conversation.ecosystem_id)
        if conversation.ecosystem_id != header_ecosystem_id:
            raise HTTPException(status_code=403, detail="Access denied to this conversation")

    input_tokens_expr, output_tokens_expr, cost_expr = _build_cost_expression(db)

    # Get main metrics
    main_query = (
        db.query(
            func.coalesce(func.sum(
                case(
                    (and_(
                        ProviderModel.input_price_per_1m_tokens.isnot(None),
                        ProviderModel.output_price_per_1m_tokens.isnot(None),
                    ), cost_expr),
                    else_=literal(0.0),
                )
            ), 0).label("total_cost_usd"),
            func.coalesce(func.sum(
                case(
                    (Message.input_tokens.isnot(None), Message.input_tokens),
                    else_=cast(Message.tokens_used * 0.7, Float),
                )
            ), 0).label("input_tokens"),
            func.coalesce(func.sum(
                case(
                    (Message.output_tokens.isnot(None), Message.output_tokens),
                    else_=cast(Message.tokens_used * 0.3, Float),
                )
            ), 0).label("output_tokens"),
            func.count(Message.id).label("message_count"),
            func.min(Message.created_at).label("started_at"),
            func.max(Message.created_at).label("last_message_at"),
        )
        .select_from(Message)
        .outerjoin(
            ProviderModel,
            and_(
                ProviderModel.provider == Message.provider_used,
                ProviderModel.model_name == Message.model_used,
                ProviderModel.is_available == True,  # noqa: E712
            ),
        )
        .filter(
            Message.conversation_id == conversation_id,
            Message.tokens_used.isnot(None),
            Message.tokens_used > 0,
        )
    )

    main_result = main_query.first()

    # Get breakdown by model
    model_query = (
        db.query(
            func.coalesce(Message.provider_used, literal("unknown")).label("provider"),
            func.coalesce(Message.model_used, literal("unknown")).label("model_name"),
            func.coalesce(func.sum(
                case(
                    (and_(
                        ProviderModel.input_price_per_1m_tokens.isnot(None),
                        ProviderModel.output_price_per_1m_tokens.isnot(None),
                    ), cost_expr),
                    else_=literal(0.0),
                )
            ), 0).label("total_cost_usd"),
            func.coalesce(func.sum(
                case(
                    (Message.input_tokens.isnot(None), Message.input_tokens),
                    else_=cast(Message.tokens_used * 0.7, Float),
                )
            ), 0).label("input_tokens"),
            func.coalesce(func.sum(
                case(
                    (Message.output_tokens.isnot(None), Message.output_tokens),
                    else_=cast(Message.tokens_used * 0.3, Float),
                )
            ), 0).label("output_tokens"),
            func.count(Message.id).label("message_count"),
            func.max(ProviderModel.input_price_per_1m_tokens).label("input_price_per_1m"),
            func.max(ProviderModel.output_price_per_1m_tokens).label("output_price_per_1m"),
        )
        .select_from(Message)
        .outerjoin(
            ProviderModel,
            and_(
                ProviderModel.provider == Message.provider_used,
                ProviderModel.model_name == Message.model_used,
                ProviderModel.is_available == True,  # noqa: E712
            ),
        )
        .filter(
            Message.conversation_id == conversation_id,
            Message.tokens_used.isnot(None),
            Message.tokens_used > 0,
        )
        .group_by(Message.provider_used, Message.model_used)
        .order_by(func.sum(
            case(
                (and_(
                    ProviderModel.input_price_per_1m_tokens.isnot(None),
                    ProviderModel.output_price_per_1m_tokens.isnot(None),
                ), cost_expr),
                else_=literal(0.0),
            )
        ).desc())
    )

    model_results = model_query.all()

    by_model = []
    for row in model_results:
        by_model.append(ModelCost(
            provider=str(row.provider or "unknown"),
            model_name=str(row.model_name or "unknown"),
            total_cost_usd=float(row.total_cost_usd or 0),
            input_tokens=int(row.input_tokens or 0),
            output_tokens=int(row.output_tokens or 0),
            message_count=int(row.message_count or 0),
            input_price_per_1m=float(row.input_price_per_1m) if row.input_price_per_1m else None,
            output_price_per_1m=float(row.output_price_per_1m) if row.output_price_per_1m else None,
        ))

    # Get unified cost records breakdown
    unified_query = (
        db.query(
            UnifiedCostRecord.modality,
            func.coalesce(func.sum(cast(UnifiedCostRecord.cost_usd, Float)), 0).label("total_cost"),
            func.count(UnifiedCostRecord.id).label("record_count"),
        )
        .filter(UnifiedCostRecord.conversation_id == conversation_id)
        .group_by(UnifiedCostRecord.modality)
    )

    unified_results = unified_query.all()

    unified_breakdown = None
    if unified_results:
        unified_breakdown = {
            "by_modality": {
                row.modality: {
                    "cost_usd": float(row.total_cost or 0),
                    "record_count": row.record_count,
                }
                for row in unified_results
            },
            "total_records": sum(row.record_count for row in unified_results),
        }

    # Get agent and user info
    agent_name = None
    user_email = None
    if conversation.agent_id:
        agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
        agent_name = agent.name if agent else None
    if conversation.user_id:
        conv_user = db.query(User).filter(User.id == conversation.user_id).first()
        user_email = conv_user.email if conv_user else None

    return ConversationCostDetail(
        conversation_id=conversation_id,
        title=conversation.title,
        agent_id=conversation.agent_id,
        agent_name=agent_name,
        user_id=conversation.user_id,
        user_email=user_email,
        total_cost_usd=float(main_result.total_cost_usd or 0) if main_result else 0,
        input_tokens=int(main_result.input_tokens or 0) if main_result else 0,
        output_tokens=int(main_result.output_tokens or 0) if main_result else 0,
        message_count=int(main_result.message_count or 0) if main_result else 0,
        started_at=main_result.started_at.isoformat() if main_result and main_result.started_at else None,
        last_message_at=main_result.last_message_at.isoformat() if main_result and main_result.last_message_at else None,
        by_model=by_model,
        unified_cost_breakdown=unified_breakdown,
    )


@router.get("/throughput")
def get_throughput(
    scope: str = Query("ecosystem"),
    ecosystem_id: Optional[int] = Query(None, description="Target ecosystem (defaults to header)"),
    agent_id: Optional[int] = Query(None, description="Optional: scope to a single agent within the ecosystem"),
    window: int = Query(300, ge=30, le=3600, description="Trailing window in seconds"),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """Live LLM activity rate (tokens/sec, cost/min) over a trailing window.

    Scope-aware: ``platform`` (superuser) sees the whole stack; ``ecosystem``
    sees one tenant; passing ``agent_id`` narrows to a single agent (kept bounded
    to the tenant). Built on the unified cost ledger's (ecosystem_id, created_at)
    index; the window is short so the scan stays cheap.
    """
    from modules.services.metrics.rates import RateMetricsCollector
    from modules.services.metrics.throughput import ThroughputMetricsCollector

    effective = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )
    eco_filter = None if scope == "platform" else effective
    out = ThroughputMetricsCollector(db).collect(
        ecosystem_id=eco_filter,
        agent_id=agent_id,
        window_seconds=window,
    )
    # Generic over-time rates, same scope (per-ecosystem-capable metrics only when
    # an ecosystem is in scope; messages are platform-only and drop out otherwise).
    out["rates"] = RateMetricsCollector(db).collect(ecosystem_id=eco_filter, agent_id=agent_id)
    return out
