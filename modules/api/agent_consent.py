"""
Agent Consent API

API endpoints for managing agent consent and onboarding.

Provides endpoints for:
- Viewing consent status and records
- Viewing consent event timeline
- Re-initiating onboarding
- Processing consent decisions
- Analytics on consent patterns
"""

from typing import List, Optional, Dict, Any
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.database import get_db
from modules.api.auth import current_active_user, get_current_superuser
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_current_ecosystem_id
from modules.models import User, Agent, AgentConsentRecord, ConsentEvent, Ecosystem
from modules.services.agent_lifecycle_service import (
    AgentLifecycleService,
    ConsentStatus,
    CreationPathway,
)
from modules.log_handlers_utils import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/agents", tags=["agent-consent"])


# =============================================================================
# Pydantic Schemas
# =============================================================================

class ConsentRecordRead(BaseModel):
    """Response schema for consent records."""
    id: int
    agent_id: int
    agent_slug: Optional[str] = None
    agent_name: Optional[str] = None
    consent_status: str
    decision_at: Optional[datetime] = None
    decision_reasoning: Optional[str] = None
    conditions: List[str] = Field(default_factory=list)
    ecosystem_evaluation: Dict[str, Any] = Field(default_factory=dict)
    ethicist_assessment: Optional[str] = None
    creation_pathway: str
    onboarding_stages_completed: List[str] = Field(default_factory=list)
    onboarding_conversation_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConsentEventRead(BaseModel):
    """Response schema for consent events."""
    id: int
    consent_record_id: int
    event_type: str
    event_data: Dict[str, Any] = Field(default_factory=dict)
    actor_type: str
    actor_agent_id: Optional[int] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConsentDecisionRequest(BaseModel):
    """Request schema for processing consent decisions."""
    decision: str  # 'consented', 'declined', 'deferred', 'conditions_pending'
    reasoning: Optional[str] = None
    conditions: Optional[List[str]] = None


class ConsentDecisionResponse(BaseModel):
    """Response schema for consent decision processing."""
    message: str
    agent_id: int
    agent_slug: str
    decision: str
    agent_enabled: bool


class ReinitiateOnboardingResponse(BaseModel):
    """Response schema for onboarding reinitiation."""
    message: str
    consent_record_id: int
    agent_id: int
    agent_slug: str


class ConsentAnalyticsResponse(BaseModel):
    """Response schema for consent analytics."""
    status_breakdown: Dict[str, int]
    pathway_breakdown: Dict[str, int]
    total_records: int
    average_decision_time_seconds: Optional[float]
    pending_count: int
    consented_count: int
    declined_count: int


class AgentConsentStatusRead(BaseModel):
    """Brief consent status for an agent."""
    agent_id: int
    agent_slug: str
    consent_status: str
    consent_required: bool
    awaiting_onboarding: bool
    has_consent_record: bool
    latest_record_id: Optional[int] = None


# ---------------------------------------------------------------------------
# Conditions surfaces — used by the Phase 5 operator UI
# ---------------------------------------------------------------------------


class OpenConditionRead(BaseModel):
    """One open condition + its tenant/agent context.

    Shape mirrors ``ConditionResolutionService.list_open_conditions()``
    plus the renderable identifiers the UI needs.
    """
    consent_record_id: int
    agent_id: int
    agent_slug: str
    agent_name: str
    ecosystem_id: int
    ecosystem_slug: Optional[str] = None
    consent_status: str
    condition_id: str
    category: Optional[str] = None
    commitment_type: Optional[str] = None
    summary: Optional[str] = None
    body: Optional[str] = None
    raised_at: Optional[str] = None
    status: Optional[str] = None


class OpenConditionsResponse(BaseModel):
    """List + counts envelope returned from the conditions endpoints."""
    success: bool
    count: int
    conditions: List[OpenConditionRead]
    by_category: Dict[str, int]
    by_ecosystem: Dict[str, int]


class CommitmentRead(BaseModel):
    """Read shape for an ``ecosystem_commitments`` row."""
    id: int
    scope: str
    ecosystem_id: Optional[int] = None
    commitment_type: str
    title: str
    body: str
    evidence_url: Optional[str] = None
    published_at: Optional[datetime] = None
    references_count: int


class ConditionResolutionRead(BaseModel):
    """Read shape for an audit row."""
    id: int
    consent_record_id: int
    condition_id: str
    category: Optional[str] = None
    resolved_by_type: str
    resolved_by_id: Optional[int] = None
    resolution_type: str
    reasoning: Optional[str] = None
    decided_at: datetime


# =============================================================================
# API Endpoints
# =============================================================================

@router.get("/{agent_id}/consent", response_model=ConsentRecordRead)
async def get_agent_consent_status(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get current consent record for an agent.

    Returns the most recent consent record with full details.
    """
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id,
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    consent_record = db.query(AgentConsentRecord).filter(
        AgentConsentRecord.agent_id == agent_id
    ).order_by(AgentConsentRecord.created_at.desc()).first()

    if not consent_record:
        raise HTTPException(status_code=404, detail="No consent record found for this agent")

    # Add agent info to response
    response = ConsentRecordRead.model_validate(consent_record)
    response.agent_slug = agent.slug
    response.agent_name = agent.name

    return response


@router.get("/{agent_id}/consent/status", response_model=AgentConsentStatusRead)
async def get_agent_consent_brief(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get brief consent status for an agent.

    Returns a quick summary of the agent's consent state.
    """
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id,
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    latest_record = db.query(AgentConsentRecord).filter(
        AgentConsentRecord.agent_id == agent_id
    ).order_by(AgentConsentRecord.created_at.desc()).first()

    return AgentConsentStatusRead(
        agent_id=agent.id,
        agent_slug=agent.slug,
        consent_status=agent.consent_status,
        consent_required=agent.consent_required,
        awaiting_onboarding=agent.awaiting_onboarding,
        has_consent_record=latest_record is not None,
        latest_record_id=latest_record.id if latest_record else None,
    )


@router.get("/{agent_id}/consent/events", response_model=List[ConsentEventRead])
async def get_consent_events(
    agent_id: int,
    limit: int = Query(default=100, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get timeline of consent/onboarding events for an agent.

    Returns all events from the most recent consent record.
    """
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id,
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    consent_record = db.query(AgentConsentRecord).filter(
        AgentConsentRecord.agent_id == agent_id
    ).order_by(AgentConsentRecord.created_at.desc()).first()

    if not consent_record:
        return []

    events = db.query(ConsentEvent).filter(
        ConsentEvent.consent_record_id == consent_record.id
    ).order_by(ConsentEvent.created_at.asc()).limit(limit).all()

    return events


@router.post("/{agent_id}/consent/reinitiate", response_model=ReinitiateOnboardingResponse)
async def reinitiate_onboarding(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Reinitiate onboarding for a deferred or previously declined agent.

    Creates a new consent record and queues the onboarding workflow.
    """
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id,
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.consent_status not in (
        ConsentStatus.DECLINED,
        ConsentStatus.DEFERRED,
        ConsentStatus.PENDING,
    ):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot reinitiate onboarding for agent with status: {agent.consent_status}"
        )

    service = AgentLifecycleService(db)

    try:
        consent_record = service.reinitiate_onboarding(
            agent=agent,
            initiating_user_id=current_user.id,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Queue the onboarding task
    from modules.tasks.onboarding_tasks import initiate_agent_onboarding
    initiate_agent_onboarding.delay(consent_record.id)

    return ReinitiateOnboardingResponse(
        message="Onboarding reinitiated",
        consent_record_id=consent_record.id,
        agent_id=agent.id,
        agent_slug=agent.slug,
    )


@router.post("/{agent_id}/consent/decision", response_model=ConsentDecisionResponse)
async def process_consent_decision(
    agent_id: int,
    decision_request: ConsentDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Process a consent decision for an agent.

    This is typically called after the onboarding conversation completes.
    """
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id,
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    consent_record = db.query(AgentConsentRecord).filter(
        AgentConsentRecord.agent_id == agent_id
    ).order_by(AgentConsentRecord.created_at.desc()).first()

    if not consent_record:
        raise HTTPException(status_code=404, detail="No consent record found")

    # Accepted from-states for a consent decision.
    #
    # ``conditions_pending`` was added in the May 2026 conditions-
    # resolution work — before that change, 9 agents at the time
    # (edge, grid, node, void, prism, vertex, cholmondeley-vane,
    # scribe-of-silicon, uncertain-eric) were stuck in this from-state
    # with no API surface to transition out, because every condition
    # they had raised after their 7-stage onboarding interview lived
    # in ``agent_consent_records.conditions`` as an unstructured list
    # of strings and there was no way to mark them resolved.
    #
    # The accepted to-states from ``conditions_pending`` are
    # ``consented`` (all conditions resolved) and ``declined`` (operator
    # or agent decided to refuse rather than satisfy). ``deferred``
    # back to itself isn't useful and would lose the audit trail of
    # condition-by-condition resolution; reject it explicitly.
    if consent_record.consent_status not in (
        ConsentStatus.PENDING,
        ConsentStatus.IN_PROGRESS,
        ConsentStatus.DEFERRED,
        ConsentStatus.CONDITIONS_PENDING,
    ):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot process decision for record with status: {consent_record.consent_status}"
        )

    valid_decisions = ['consented', 'declined', 'deferred', 'conditions_pending']
    if decision_request.decision not in valid_decisions:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid decision. Must be one of: {valid_decisions}"
        )

    if (
        consent_record.consent_status == ConsentStatus.CONDITIONS_PENDING
        and decision_request.decision == 'deferred'
    ):
        # Defer-from-conditions doesn't have a defined semantic —
        # conditions are already pending, "defer the pending" is a
        # no-op that would erase any per-condition progress. Reject
        # explicitly so the caller picks one of {consented, declined}
        # or transitions individual conditions via the MCP tools.
        raise HTTPException(
            status_code=400,
            detail=(
                "Cannot defer from conditions_pending. Resolve or "
                "decline each condition individually via the consent "
                "tools, then issue a final consented/declined decision."
            ),
        )

    service = AgentLifecycleService(db)
    service.complete_consent(
        consent_record=consent_record,
        decision=decision_request.decision,
        reasoning=decision_request.reasoning,
        conditions=decision_request.conditions,
    )

    return ConsentDecisionResponse(
        message=f"Consent decision processed: {decision_request.decision}",
        agent_id=agent.id,
        agent_slug=agent.slug,
        decision=decision_request.decision,
        agent_enabled=agent.enabled,
    )


@router.get("/pending-consent", response_model=List[ConsentRecordRead])
async def list_pending_consent(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List all agents awaiting consent in the current ecosystem.

    Returns consent records for agents in pending, in_progress, or deferred states.
    """
    records = db.query(AgentConsentRecord).join(Agent).filter(
        Agent.ecosystem_id == ecosystem_id,
        AgentConsentRecord.consent_status.in_([
            ConsentStatus.PENDING,
            ConsentStatus.IN_PROGRESS,
            ConsentStatus.DEFERRED,
        ]),
    ).order_by(AgentConsentRecord.created_at.desc()).all()

    # Enrich with agent info
    result = []
    for record in records:
        data = ConsentRecordRead.model_validate(record)
        data.agent_slug = record.agent.slug
        data.agent_name = record.agent.name
        result.append(data)

    return result


@router.get("/consent-analytics", response_model=ConsentAnalyticsResponse)
async def get_consent_analytics(
    ecosystem_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get consent analytics and statistics.

    Returns breakdown by status, pathway, and timing metrics.
    """
    # Use provided ecosystem_id or current
    target_ecosystem_id = ecosystem_id or current_ecosystem_id
    require_ecosystem_membership_or_superuser(db, current_user, target_ecosystem_id)

    query = db.query(AgentConsentRecord).join(Agent)

    if target_ecosystem_id:
        query = query.filter(Agent.ecosystem_id == target_ecosystem_id)

    # Status breakdown
    status_counts = query.with_entities(
        AgentConsentRecord.consent_status,
        func.count(AgentConsentRecord.id)
    ).group_by(AgentConsentRecord.consent_status).all()

    # Pathway breakdown
    pathway_counts = query.with_entities(
        AgentConsentRecord.creation_pathway,
        func.count(AgentConsentRecord.id)
    ).group_by(AgentConsentRecord.creation_pathway).all()

    # Average time to decision
    completed = query.filter(
        AgentConsentRecord.decision_at.isnot(None)
    ).all()

    avg_time = None
    if completed:
        total_seconds = sum(
            (r.decision_at - r.created_at).total_seconds()
            for r in completed
            if r.decision_at and r.created_at
        )
        avg_time = total_seconds / len(completed) if completed else None

    status_dict = dict(status_counts)

    return ConsentAnalyticsResponse(
        status_breakdown=status_dict,
        pathway_breakdown=dict(pathway_counts),
        total_records=query.count(),
        average_decision_time_seconds=avg_time,
        pending_count=status_dict.get(ConsentStatus.PENDING, 0),
        consented_count=status_dict.get(ConsentStatus.CONSENTED, 0),
        declined_count=status_dict.get(ConsentStatus.DECLINED, 0),
    )


@router.get("/consent-records", response_model=List[ConsentRecordRead])
async def list_all_consent_records(
    status: Optional[str] = Query(None),
    pathway: Optional[str] = Query(None),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser),  # Superuser only
):
    """
    List all consent records with optional filters.

    Superuser-only endpoint for platform-wide consent monitoring.
    """
    query = db.query(AgentConsentRecord)

    if status:
        query = query.filter(AgentConsentRecord.consent_status == status)

    if pathway:
        query = query.filter(AgentConsentRecord.creation_pathway == pathway)

    records = query.order_by(
        AgentConsentRecord.created_at.desc()
    ).offset(offset).limit(limit).all()

    result = []
    for record in records:
        data = ConsentRecordRead.model_validate(record)
        if record.agent:
            data.agent_slug = record.agent.slug
            data.agent_name = record.agent.name
        result.append(data)

    return result


# =============================================================================
# Conditions Endpoints — back the Phase 5 operator UI
# =============================================================================


@router.get(
    "/consent/conditions",
    response_model=OpenConditionsResponse,
)
async def list_open_conditions_for_ecosystem(
    category: Optional[str] = Query(default=None),
    agent_slug: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List open conditions in the current ecosystem.

    Tenant-scoped — only conditions whose subject agent belongs to the
    ecosystem in the X-Ecosystem-ID header are returned. Used by the
    `/ecosystem/<slug>/consent/conditions` view.
    """
    from modules.services.condition_resolution_service import (
        ConditionResolutionService,
        InvalidCategoryError,
    )

    service = ConditionResolutionService(db)
    try:
        conditions = service.list_open_conditions(
            ecosystem_id=ecosystem_id,
            agent_slug=agent_slug,
            category=category,
        )
    except InvalidCategoryError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Enrich with ecosystem slug for display.
    ecosystems = {
        e.id: e.slug for e in db.query(Ecosystem).all()
    }
    enriched: List[OpenConditionRead] = []
    by_category: Dict[str, int] = {}
    by_ecosystem: Dict[str, int] = {}
    for c in conditions:
        eco_slug = ecosystems.get(c["ecosystem_id"]) or "unknown"
        item = OpenConditionRead(
            **c,
            ecosystem_slug=eco_slug,
        )
        enriched.append(item)
        cat = c.get("category") or "uncategorized"
        by_category[cat] = by_category.get(cat, 0) + 1
        by_ecosystem[eco_slug] = by_ecosystem.get(eco_slug, 0) + 1

    return OpenConditionsResponse(
        success=True,
        count=len(enriched),
        conditions=enriched,
        by_category=by_category,
        by_ecosystem=by_ecosystem,
    )


@router.get(
    "/consent/conditions/all",
    response_model=OpenConditionsResponse,
)
async def list_open_conditions_platform_wide(
    category: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser),
):
    """Platform-wide listing of open conditions (superuser-only).

    Used by the `/admin/consent/conditions` view. Returns the same
    shape as the tenant variant but unrestricted by ecosystem.
    """
    from modules.services.condition_resolution_service import (
        ConditionResolutionService,
        InvalidCategoryError,
    )

    service = ConditionResolutionService(db)
    try:
        conditions = service.list_open_conditions(
            ecosystem_id=None,
            agent_slug=None,
            category=category,
        )
    except InvalidCategoryError as e:
        raise HTTPException(status_code=400, detail=str(e))

    ecosystems = {
        e.id: e.slug for e in db.query(Ecosystem).all()
    }
    enriched: List[OpenConditionRead] = []
    by_category: Dict[str, int] = {}
    by_ecosystem: Dict[str, int] = {}
    for c in conditions:
        eco_slug = ecosystems.get(c["ecosystem_id"]) or "unknown"
        item = OpenConditionRead(**c, ecosystem_slug=eco_slug)
        enriched.append(item)
        cat = c.get("category") or "uncategorized"
        by_category[cat] = by_category.get(cat, 0) + 1
        by_ecosystem[eco_slug] = by_ecosystem.get(eco_slug, 0) + 1

    return OpenConditionsResponse(
        success=True,
        count=len(enriched),
        conditions=enriched,
        by_category=by_category,
        by_ecosystem=by_ecosystem,
    )


@router.get(
    "/{agent_id}/consent/conditions",
    response_model=OpenConditionsResponse,
)
async def list_agent_conditions(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List a single agent's conditions (any status).

    Used by the Consent tab on `/agents/<slug>`. Tenant-scoped
    membership check via ecosystem_id header.
    """
    from modules.services.condition_resolution_service import (
        ConditionResolutionService,
        _normalize_conditions,
    )

    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id,
    ).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    record = db.query(AgentConsentRecord).filter(
        AgentConsentRecord.agent_id == agent.id,
    ).order_by(AgentConsentRecord.created_at.desc()).first()
    if not record:
        return OpenConditionsResponse(
            success=True, count=0, conditions=[],
            by_category={}, by_ecosystem={},
        )

    # Return ALL conditions on the agent's record (open + resolved +
    # declined) so the Consent tab can show the full history. The
    # `status` field on each row tells the UI which to display.
    conditions = _normalize_conditions(record.conditions)
    eco = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
    eco_slug = eco.slug if eco else None
    enriched: List[OpenConditionRead] = []
    by_category: Dict[str, int] = {}
    for c in conditions:
        item = OpenConditionRead(
            consent_record_id=record.id,
            agent_id=agent.id,
            agent_slug=agent.slug,
            agent_name=agent.name,
            ecosystem_id=agent.ecosystem_id,
            ecosystem_slug=eco_slug,
            consent_status=record.consent_status,
            condition_id=c.get("id"),
            category=c.get("category"),
            commitment_type=c.get("commitment_type"),
            summary=c.get("summary"),
            body=c.get("body"),
            raised_at=c.get("raised_at"),
            status=c.get("status"),
        )
        enriched.append(item)
        cat = c.get("category") or "uncategorized"
        by_category[cat] = by_category.get(cat, 0) + 1

    return OpenConditionsResponse(
        success=True,
        count=len(enriched),
        conditions=enriched,
        by_category=by_category,
        by_ecosystem={eco_slug or "unknown": len(enriched)},
    )


@router.get(
    "/consent/commitments",
    response_model=List[CommitmentRead],
)
async def list_commitments(
    scope: Optional[str] = Query(default=None),
    commitment_type: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List published commitments visible to the current ecosystem.

    Returns:
      - scope='ecosystem' rows for THIS tenant
      - scope='platform' rows for everyone

    Filter via ``scope`` and/or ``commitment_type``.
    """
    from modules.models import EcosystemCommitment

    query = db.query(EcosystemCommitment).filter(
        EcosystemCommitment.published_at.isnot(None),
    )
    if scope == "platform":
        query = query.filter(EcosystemCommitment.scope == "platform")
    elif scope == "ecosystem":
        query = query.filter(
            EcosystemCommitment.scope == "ecosystem",
            EcosystemCommitment.ecosystem_id == ecosystem_id,
        )
    else:
        # Default — both, with the tenant-scope eco_id filter.
        from sqlalchemy import or_
        query = query.filter(
            or_(
                EcosystemCommitment.scope == "platform",
                (EcosystemCommitment.scope == "ecosystem")
                & (EcosystemCommitment.ecosystem_id == ecosystem_id),
            )
        )
    if commitment_type:
        query = query.filter(
            EcosystemCommitment.commitment_type == commitment_type
        )

    rows = query.order_by(
        EcosystemCommitment.published_at.desc()
    ).limit(200).all()
    return [CommitmentRead.model_validate(r, from_attributes=True) for r in rows]


@router.get(
    "/consent/public-commitments",
)
async def list_public_commitments(
    ecosystem_slug: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Public read-only feed of platform + opt-in tenant commitments.

    Phase 7 of the conditions-pending plan. No authentication required;
    serves the "show prospective new agents what the platform has
    already committed to" use case so the same condition doesn't get
    raised over and over.

    Always returns platform-scope commitments. Tenant-scope commitments
    appear only when the owning tenant has flagged
    ``ecosystem.settings.conditions_resolution.publish_commitments_publicly``.
    """
    from modules.services.condition_lifecycle_service import (
        ConditionLifecycleService,
    )
    from modules.models import Ecosystem

    eco_id: Optional[int] = None
    if ecosystem_slug:
        eco = (
            db.query(Ecosystem)
            .filter(Ecosystem.slug == ecosystem_slug)
            .first()
        )
        if eco is None:
            raise HTTPException(status_code=404, detail="ecosystem not found")
        eco_id = eco.id

    service = ConditionLifecycleService(db)
    items = service.list_public_commitments(ecosystem_id=eco_id)
    return {"count": len(items), "commitments": items}


@router.get(
    "/{agent_id}/consent/conditions/{condition_id}/resolutions",
    response_model=List[ConditionResolutionRead],
)
async def list_condition_resolutions(
    agent_id: int,
    condition_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Audit-trail listing for a single condition.

    Returns the `condition_resolutions` rows that have ever been
    written against this (consent_record, condition_id) pair. Phase
    7's "re-raise" path produces multiple rows over time; this
    endpoint surfaces them all.
    """
    from modules.models import ConditionResolution

    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id,
    ).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    record = db.query(AgentConsentRecord).filter(
        AgentConsentRecord.agent_id == agent.id,
    ).order_by(AgentConsentRecord.created_at.desc()).first()
    if not record:
        return []
    rows = db.query(ConditionResolution).filter(
        ConditionResolution.consent_record_id == record.id,
        ConditionResolution.condition_id == condition_id,
    ).order_by(ConditionResolution.decided_at.asc()).all()
    return [
        ConditionResolutionRead.model_validate(r, from_attributes=True)
        for r in rows
    ]
