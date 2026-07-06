from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Float, and_, case, cast, func, literal, or_
from sqlalchemy.orm import Session

from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.api.auth import current_active_user
from modules.database import get_db
from modules.models import (
    Conversation,
    LangGraphWorkflow,
    Message,
    ProviderModel,
    SearchCost,
    User,
    VideoGenerationCost,
    WorkflowExecution,
)
from modules.services.unified_cost_service import UnifiedCostService, parse_cost_window
from modules.utils import parse_time_range

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/cost-report", tags=["cost-report"])


def _require_scope_access(
    *,
    scope: str,
    requested_ecosystem_id: Optional[int],
    header_ecosystem_id: int,
    user: User,
) -> int:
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


class CostSummaryDTO(BaseModel):
    scope: str
    ecosystem_id: Optional[int] = None
    range: str
    known_cost_usd: float
    estimated_cost_usd: float = 0.0
    tracked_cost_usd: float = 0.0
    unknown_cost_count: int
    record_count: int = 0
    unknown_units_by_type: Dict[str, float]
    breakdown_by_provider: Dict[str, float]
    breakdown_known_by_provider: Dict[str, float] = {}
    breakdown_estimated_by_provider: Dict[str, float] = {}
    unknown_entries_by_source_type: Dict[str, int] = {}
    pricing_status_counts: Dict[str, int] = {}
    modality_counts: Dict[str, int] = {}
    attribution_gaps: Dict[str, int] = {}

    model_config = ConfigDict(from_attributes=True)


class CostLineItemDTO(BaseModel):
    source_type: str
    source_id: str
    timestamp: str
    ecosystem_id: Optional[int] = None
    agent_id: Optional[int] = None
    conversation_id: Optional[int] = None
    provider: Optional[str] = None
    model_name: Optional[str] = None
    cost_usd: Optional[float] = None
    cost_status: str  # known | unknown | estimated
    units: Dict[str, Any] = {}
    description: str
    workflow_execution_id: Optional[int] = None
    message_id: Optional[int] = None
    skill_execution_id: Optional[int] = None
    attribution_missing: bool = False

    model_config = ConfigDict(from_attributes=True)


class CostLineItemsResponseDTO(BaseModel):
    items: List[CostLineItemDTO]
    total: int

    model_config = ConfigDict(from_attributes=True)


@router.get("/summary", response_model=CostSummaryDTO)
def get_cost_report_summary(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("30d", pattern="^(1w|1m|3m|30d)$"),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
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

    return CostSummaryDTO(
        scope=scope,
        ecosystem_id=(None if scope == "platform" else effective_ecosystem_id),
        range=range,
        known_cost_usd=float(summary["known_cost_usd"]),
        estimated_cost_usd=float(summary["estimated_cost_usd"]),
        tracked_cost_usd=float(summary["tracked_cost_usd"]),
        unknown_cost_count=int(summary["unknown_cost_count"]),
        record_count=int(summary["record_count"]),
        unknown_units_by_type=summary["unknown_units_by_type"],
        breakdown_by_provider=summary["breakdown_by_provider"],
        breakdown_known_by_provider=summary["breakdown_known_by_provider"],
        breakdown_estimated_by_provider=summary["breakdown_estimated_by_provider"],
        unknown_entries_by_source_type=summary["unknown_entries_by_source_type"],
        pricing_status_counts=summary["pricing_status_counts"],
        modality_counts=summary["modality_counts"],
        attribution_gaps=summary["attribution_gaps"],
    )


@router.get("/line-items", response_model=CostLineItemsResponseDTO)
def list_cost_line_items(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    range: str = Query("30d", pattern="^(1w|1m|3m|30d)$"),
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    cost_window = parse_cost_window(range)
    raw_items, total = UnifiedCostService(db).list_canonical_line_items(
        since=cost_window.since,
        until=cost_window.until,
        ecosystem_id=effective_ecosystem_id,
        scope=scope,
        limit=limit,
        offset=offset,
    )
    return CostLineItemsResponseDTO(
        items=[CostLineItemDTO(**item) for item in raw_items],
        total=total,
    )


@router.get("/reconciliation")
def get_ledger_reconciliation(
    range: str = Query("1w", pattern="^(1w|1m|3m|30d)$"),
    ecosystem_id: Optional[int] = Query(None),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """Admin: UCR vs provider_call_attempts reconciliation snapshot."""
    if not user.is_superuser:
        from fastapi import HTTPException

        raise HTTPException(status_code=403, detail="Superuser required")
    cost_window = parse_cost_window(range)
    return UnifiedCostService(db).summarize_ledger_reconciliation(
        since=cost_window.since,
        ecosystem_id=ecosystem_id or header_ecosystem_id,
    )









