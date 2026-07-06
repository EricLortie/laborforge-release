"""
Budget Analytics API Endpoints

Provides endpoints for:
- Viewing budget status and limits
- Budget usage history and trends
- Cost breakdown by agent/model/provider
- Alert configuration
"""
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, and_
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from modules.api.dependencies import get_current_ecosystem_id, get_db
from modules.api.auth import get_current_superuser, current_active_user
from modules.models import (
    EcosystemBudget,
    EcosystemBudgetPeriod,
    User,
    UnifiedCostRecord,
    Agent,
)

router = APIRouter(prefix="/budget-analytics", tags=["analytics", "budget"])


# =============================================================================
# Pydantic Models
# =============================================================================


class BudgetStatusResponse(BaseModel):
    """Current budget status for an ecosystem."""
    ecosystem_id: int
    daily_limit_usd: Optional[float]
    monthly_limit_usd: Optional[float]
    daily_spent_usd: float
    monthly_spent_usd: float
    daily_usage_percent: Optional[float]
    monthly_usage_percent: Optional[float]
    is_halted: bool
    auto_halt_on_exceed: bool
    alert_threshold_percent: Optional[float]
    last_reset_at: Optional[str]


class BudgetPeriodResponse(BaseModel):
    """Historical budget period data."""
    id: int
    ecosystem_id: int
    period_type: str
    period_start: str
    period_end: str
    spent_usd: float
    limit_usd: Optional[float]


class BudgetUsageTrendResponse(BaseModel):
    """Budget usage trend data."""
    period: str
    spent_usd: float
    limit_usd: Optional[float]
    usage_percent: Optional[float]


class CostBreakdownItem(BaseModel):
    """Cost breakdown by dimension."""
    dimension: str  # agent_name, model, provider
    value: str
    cost_usd: float
    request_count: int
    token_count: int


class BudgetLimitsRequest(BaseModel):
    """Request to set budget limits."""
    daily_limit_usd: Optional[float] = Field(None, ge=0)
    monthly_limit_usd: Optional[float] = Field(None, ge=0)
    auto_halt_on_exceed: bool = Field(True)
    alert_threshold_percent: Optional[float] = Field(80, ge=0, le=100)


# =============================================================================
# Endpoints
# =============================================================================


@router.get("/status", response_model=BudgetStatusResponse)
async def get_budget_status(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get current budget status for the ecosystem.
    """
    budget = (
        db.query(EcosystemBudget)
        .filter(EcosystemBudget.ecosystem_id == ecosystem_id)
        .first()
    )

    if not budget:
        # Return default empty status
        return BudgetStatusResponse(
            ecosystem_id=ecosystem_id,
            daily_limit_usd=None,
            monthly_limit_usd=None,
            daily_spent_usd=0.0,
            monthly_spent_usd=0.0,
            daily_usage_percent=None,
            monthly_usage_percent=None,
            is_halted=False,
            auto_halt_on_exceed=True,
            alert_threshold_percent=None,
            last_reset_at=None,
        )

    daily_usage_percent = None
    monthly_usage_percent = None

    if budget.daily_limit_usd and budget.daily_limit_usd > 0:
        daily_usage_percent = float(budget.daily_spent_usd / budget.daily_limit_usd * 100)

    if budget.monthly_limit_usd and budget.monthly_limit_usd > 0:
        monthly_usage_percent = float(budget.monthly_spent_usd / budget.monthly_limit_usd * 100)

    return BudgetStatusResponse(
        ecosystem_id=ecosystem_id,
        daily_limit_usd=float(budget.daily_limit_usd) if budget.daily_limit_usd else None,
        monthly_limit_usd=float(budget.monthly_limit_usd) if budget.monthly_limit_usd else None,
        daily_spent_usd=float(budget.daily_spent_usd or 0),
        monthly_spent_usd=float(budget.monthly_spent_usd or 0),
        daily_usage_percent=daily_usage_percent,
        monthly_usage_percent=monthly_usage_percent,
        is_halted=budget.is_halted,
        auto_halt_on_exceed=budget.auto_halt_on_exceed,
        alert_threshold_percent=float(budget.alert_threshold_percent) if budget.alert_threshold_percent else None,
        last_reset_at=budget.last_daily_reset.isoformat() if budget.last_daily_reset else None,
    )


@router.get("/history", response_model=List[BudgetPeriodResponse])
async def get_budget_history(
    days: int = 30,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get historical budget periods for the ecosystem.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    periods = (
        db.query(EcosystemBudgetPeriod)
        .filter(
            EcosystemBudgetPeriod.ecosystem_id == ecosystem_id,
            EcosystemBudgetPeriod.period_start >= cutoff,
        )
        .order_by(EcosystemBudgetPeriod.period_start.desc())
        .all()
    )

    return [
        BudgetPeriodResponse(
            id=p.id,
            ecosystem_id=p.ecosystem_id,
            period_type=p.period_type,
            period_start=p.period_start.isoformat(),
            period_end=p.period_end.isoformat() if p.period_end else None,
            spent_usd=float(p.spent_usd or 0),
            limit_usd=float(p.limit_usd) if p.limit_usd else None,
        )
        for p in periods
    ]


@router.get("/trends/daily", response_model=List[BudgetUsageTrendResponse])
async def get_daily_trends(
    days: int = 14,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get daily usage trends.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    # Get daily periods
    periods = (
        db.query(EcosystemBudgetPeriod)
        .filter(
            EcosystemBudgetPeriod.ecosystem_id == ecosystem_id,
            EcosystemBudgetPeriod.period_type == "daily",
            EcosystemBudgetPeriod.period_start >= cutoff,
        )
        .order_by(EcosystemBudgetPeriod.period_start)
        .all()
    )

    trends = []
    for p in periods:
        usage_percent = None
        if p.limit_usd and p.limit_usd > 0:
            usage_percent = float(p.spent_usd / p.limit_usd * 100)

        trends.append(BudgetUsageTrendResponse(
            period=p.period_start.strftime("%Y-%m-%d"),
            spent_usd=float(p.spent_usd or 0),
            limit_usd=float(p.limit_usd) if p.limit_usd else None,
            usage_percent=usage_percent,
        ))

    return trends


@router.get("/breakdown/agent", response_model=List[CostBreakdownItem])
async def get_cost_breakdown_by_agent(
    days: int = 30,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get cost breakdown by agent.

    Joins through Conversation to get agent association.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    # Aggregate costs by agent (UnifiedCostRecord has agent_id directly)
    results = (
        db.query(
            Agent.name.label("agent_name"),
            func.sum(UnifiedCostRecord.cost_usd).label("cost"),
            func.count(UnifiedCostRecord.id).label("requests"),
            func.sum(UnifiedCostRecord.total_tokens).label("tokens"),
        )
        .join(Agent, UnifiedCostRecord.agent_id == Agent.id)
        .filter(
            UnifiedCostRecord.ecosystem_id == ecosystem_id,
            UnifiedCostRecord.created_at >= cutoff,
            UnifiedCostRecord.pricing_status == "known",  # Only include confirmed costs
            UnifiedCostRecord.modality == "llm",  # Only LLM costs
        )
        .group_by(Agent.name)
        .order_by(func.sum(UnifiedCostRecord.cost_usd).desc())
        .limit(20)
        .all()
    )

    return [
        CostBreakdownItem(
            dimension="agent",
            value=r.agent_name or "Unknown",
            cost_usd=float(r.cost or 0),
            request_count=r.requests or 0,
            token_count=r.tokens or 0,
        )
        for r in results
    ]


@router.get("/breakdown/model", response_model=List[CostBreakdownItem])
async def get_cost_breakdown_by_model(
    days: int = 30,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get cost breakdown by model.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    # Aggregate costs by model
    results = (
        db.query(
            UnifiedCostRecord.model_name.label("model"),
            func.sum(UnifiedCostRecord.cost_usd).label("cost"),
            func.count(UnifiedCostRecord.id).label("requests"),
            func.sum(UnifiedCostRecord.total_tokens).label("tokens"),
        )
        .filter(
            UnifiedCostRecord.ecosystem_id == ecosystem_id,
            UnifiedCostRecord.created_at >= cutoff,
            UnifiedCostRecord.modality == "llm",  # Only LLM costs
        )
        .group_by(UnifiedCostRecord.model_name)
        .order_by(func.sum(UnifiedCostRecord.cost_usd).desc())
        .limit(20)
        .all()
    )

    return [
        CostBreakdownItem(
            dimension="model",
            value=r.model or "Unknown",
            cost_usd=float(r.cost or 0),
            request_count=r.requests or 0,
            token_count=r.tokens or 0,
        )
        for r in results
    ]


@router.get("/breakdown/provider", response_model=List[CostBreakdownItem])
async def get_cost_breakdown_by_provider(
    days: int = 30,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get cost breakdown by provider.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    # Aggregate costs by provider
    results = (
        db.query(
            UnifiedCostRecord.provider.label("provider"),
            func.sum(UnifiedCostRecord.cost_usd).label("cost"),
            func.count(UnifiedCostRecord.id).label("requests"),
            func.sum(UnifiedCostRecord.total_tokens).label("tokens"),
        )
        .filter(
            UnifiedCostRecord.ecosystem_id == ecosystem_id,
            UnifiedCostRecord.created_at >= cutoff,
            UnifiedCostRecord.modality == "llm",  # Only LLM costs
        )
        .group_by(UnifiedCostRecord.provider)
        .order_by(func.sum(UnifiedCostRecord.cost_usd).desc())
        .all()
    )

    return [
        CostBreakdownItem(
            dimension="provider",
            value=r.provider or "Unknown",
            cost_usd=float(r.cost or 0),
            request_count=r.requests or 0,
            token_count=r.tokens or 0,
        )
        for r in results
    ]


@router.put("/limits")
async def set_budget_limits(
    limits: BudgetLimitsRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Set budget limits for the ecosystem.

    Requires superuser access.
    """
    from modules.services.budget_enforcement_service import BudgetEnforcementService

    service = BudgetEnforcementService(db)
    service.set_budget_limits(
        ecosystem_id=ecosystem_id,
        daily_limit_usd=Decimal(str(limits.daily_limit_usd)) if limits.daily_limit_usd else None,
        monthly_limit_usd=Decimal(str(limits.monthly_limit_usd)) if limits.monthly_limit_usd else None,
        auto_halt_on_exceed=limits.auto_halt_on_exceed,
        alert_threshold_percent=Decimal(str(limits.alert_threshold_percent)) if limits.alert_threshold_percent else None,
    )

    # Audit trail: budget changes can grant spend authority to a tenant
    # and must be recorded.
    try:
        from modules.security.audit_service import SecurityAudit, SecurityEventType
        await SecurityAudit.log(
            event_type=SecurityEventType.CONFIG_ECOSYSTEM_CHANGE,
            user_id=user.id if user else None,
            username=getattr(user, "email", None) if user else None,
            ecosystem_id=ecosystem_id,
            resource_type="ecosystem_budget",
            resource_id=ecosystem_id,
            details={
                "action": "set_budget_limits",
                "daily_limit_usd": float(limits.daily_limit_usd) if limits.daily_limit_usd else None,
                "monthly_limit_usd": float(limits.monthly_limit_usd) if limits.monthly_limit_usd else None,
                "auto_halt_on_exceed": limits.auto_halt_on_exceed,
                "alert_threshold_percent": float(limits.alert_threshold_percent) if limits.alert_threshold_percent else None,
            },
            outcome="success",
        )
    except Exception as audit_err:
        logger.warning(f"Failed to write audit log for budget update: {audit_err}")

    return {"status": "success", "ecosystem_id": ecosystem_id}


@router.post("/unhalt")
async def unhalt_ecosystem(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Manually unhalt an ecosystem that was halted due to budget.

    Requires superuser access.
    """
    from modules.services.budget_enforcement_service import BudgetEnforcementService

    service = BudgetEnforcementService(db)
    service.manually_unhalt(ecosystem_id)

    # Audit trail: manually unhalting bypasses the budget ceiling and
    # must be recorded.
    try:
        from modules.security.audit_service import SecurityAudit, SecurityEventType
        await SecurityAudit.log(
            event_type=SecurityEventType.CONFIG_ECOSYSTEM_CHANGE,
            user_id=user.id if user else None,
            username=getattr(user, "email", None) if user else None,
            ecosystem_id=ecosystem_id,
            resource_type="ecosystem_budget",
            resource_id=ecosystem_id,
            details={"action": "manual_unhalt"},
            outcome="success",
        )
    except Exception as audit_err:
        logger.warning(f"Failed to write audit log for ecosystem unhalt: {audit_err}")

    return {"status": "success", "ecosystem_id": ecosystem_id, "is_halted": False}


@router.get("/summary")
async def get_budget_summary(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get a comprehensive budget summary including status, trends, and top costs.
    """
    # Get current status
    budget = (
        db.query(EcosystemBudget)
        .filter(EcosystemBudget.ecosystem_id == ecosystem_id)
        .first()
    )

    # Get last 7 days of spending
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    recent_spending = (
        db.query(func.sum(UnifiedCostRecord.cost_usd))
        .filter(
            UnifiedCostRecord.ecosystem_id == ecosystem_id,
            UnifiedCostRecord.created_at >= cutoff,
            UnifiedCostRecord.pricing_status == "known",
            UnifiedCostRecord.modality == "llm",
        )
        .scalar()
    )

    # Get top 3 expensive agents (UnifiedCostRecord has agent_id directly)
    top_agents = (
        db.query(
            Agent.name,
            func.sum(UnifiedCostRecord.cost_usd).label("cost"),
        )
        .join(Agent, UnifiedCostRecord.agent_id == Agent.id)
        .filter(
            UnifiedCostRecord.ecosystem_id == ecosystem_id,
            UnifiedCostRecord.created_at >= cutoff,
            UnifiedCostRecord.pricing_status == "known",
            UnifiedCostRecord.modality == "llm",
        )
        .group_by(Agent.name)
        .order_by(func.sum(UnifiedCostRecord.cost_usd).desc())
        .limit(3)
        .all()
    )

    return {
        "ecosystem_id": ecosystem_id,
        "budget_configured": budget is not None,
        "is_halted": budget.is_halted if budget else False,
        "daily_spent_usd": float(budget.daily_spent_usd or 0) if budget else 0,
        "daily_limit_usd": float(budget.daily_limit_usd) if budget and budget.daily_limit_usd else None,
        "monthly_spent_usd": float(budget.monthly_spent_usd or 0) if budget else 0,
        "monthly_limit_usd": float(budget.monthly_limit_usd) if budget and budget.monthly_limit_usd else None,
        "last_7_days_spent_usd": float(recent_spending or 0),
        "top_agents_by_cost": [
            {"name": a.name, "cost_usd": float(a.cost or 0)}
            for a in top_agents
        ],
    }


class BudgetForecastResponse(BaseModel):
    """Budget forecast based on spending velocity."""
    ecosystem_id: int
    daily_velocity_usd_per_hour: float
    monthly_velocity_usd_per_day: float
    daily_hours_to_exhaustion: Optional[float]
    monthly_days_to_exhaustion: Optional[float]
    daily_exhaustion_at: Optional[str]
    monthly_exhaustion_at: Optional[str]
    daily_will_exceed: bool
    monthly_will_exceed: bool
    confidence: str


class AgentBudgetStatusResponse(BaseModel):
    """Agent budget status."""
    agent_id: int
    cost_budget_enabled: bool
    daily_limit_usd: Optional[float]
    monthly_limit_usd: Optional[float]
    daily_spent_usd: float
    monthly_spent_usd: float
    daily_remaining_usd: Optional[float] = None
    monthly_remaining_usd: Optional[float] = None
    quota_exhausted: bool
    quota_exhausted_reason: Optional[str]


class AgentBudgetLimitsRequest(BaseModel):
    """Request to set agent budget limits."""
    daily_limit_usd: Optional[float] = Field(None, ge=0)
    monthly_limit_usd: Optional[float] = Field(None, ge=0)
    enabled: bool = Field(True)


@router.get("/forecast", response_model=BudgetForecastResponse)
async def get_budget_forecast(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get budget forecast based on spending velocity.

    Returns predictions for when daily/monthly budgets will be exhausted
    based on current spending patterns.
    """
    from modules.services.budget_enforcement_service import BudgetEnforcementService

    service = BudgetEnforcementService(db)
    forecast = service.get_budget_forecast(ecosystem_id)

    return BudgetForecastResponse(
        ecosystem_id=forecast.ecosystem_id,
        daily_velocity_usd_per_hour=float(forecast.daily_velocity_usd_per_hour),
        monthly_velocity_usd_per_day=float(forecast.monthly_velocity_usd_per_day),
        daily_hours_to_exhaustion=forecast.daily_hours_to_exhaustion,
        monthly_days_to_exhaustion=forecast.monthly_days_to_exhaustion,
        daily_exhaustion_at=forecast.daily_exhaustion_at.isoformat() if forecast.daily_exhaustion_at else None,
        monthly_exhaustion_at=forecast.monthly_exhaustion_at.isoformat() if forecast.monthly_exhaustion_at else None,
        daily_will_exceed=forecast.daily_will_exceed,
        monthly_will_exceed=forecast.monthly_will_exceed,
        confidence=forecast.confidence,
    )


# =============================================================================
# Agent Budget Endpoints
# =============================================================================


@router.get("/agent/{agent_id}/status", response_model=AgentBudgetStatusResponse)
async def get_agent_budget_status(
    agent_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get budget status for a specific agent.
    """
    from modules.services.budget_enforcement_service import BudgetEnforcementService

    service = BudgetEnforcementService(db)
    status = service.get_agent_budget_status(agent_id, ecosystem_id)

    return AgentBudgetStatusResponse(**status)


@router.put("/agent/{agent_id}/limits")
async def set_agent_budget_limits(
    agent_id: int,
    limits: AgentBudgetLimitsRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Set budget limits for an agent.

    Requires superuser access.
    """
    from modules.services.budget_enforcement_service import BudgetEnforcementService

    service = BudgetEnforcementService(db)
    service.set_agent_budget_limits(
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        daily_limit_usd=Decimal(str(limits.daily_limit_usd)) if limits.daily_limit_usd else None,
        monthly_limit_usd=Decimal(str(limits.monthly_limit_usd)) if limits.monthly_limit_usd else None,
        enabled=limits.enabled,
    )

    return {"status": "success", "agent_id": agent_id}


@router.get("/agents", response_model=List[AgentBudgetStatusResponse])
async def list_agent_budgets(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    List budget status for all agents with budgets configured.
    """
    from modules.models import AgentQuota
    from modules.services.budget_enforcement_service import BudgetEnforcementService

    quotas = (
        db.query(AgentQuota)
        .filter(
            AgentQuota.ecosystem_id == ecosystem_id,
            AgentQuota.cost_budget_enabled == True,
        )
        .all()
    )

    service = BudgetEnforcementService(db)
    return [
        AgentBudgetStatusResponse(**service.get_agent_budget_status(q.agent_id, ecosystem_id))
        for q in quotas
    ]
