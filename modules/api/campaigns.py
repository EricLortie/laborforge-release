"""
Campaigns API Router

REST API endpoints for campaign/sprint orchestration.
"""

import logging
from datetime import date
from typing import List, Optional, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Query, status
from pydantic import BaseModel, Field, ConfigDict, field_validator
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import User
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership
from modules.api.dependencies import get_ecosystem_id_from_header
from modules.campaign_providers import (
    get_internal_campaign_client,
    CampaignStatus,
    PhaseStatus,
    CampaignType,
    GateType,
    AgentAssignmentRole,
    ArtifactType,
    TriggerType,
)
from modules.campaign_providers.base import (
    CreateCampaignRequest,
    CreatePhaseRequest,
    CreateArtifactRequest,
    AssignAgentRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/campaigns", tags=["campaigns"])


# =============================================================================
# Pydantic Schemas
# =============================================================================


class CampaignCreate(BaseModel):
    """Request body for creating a campaign."""

    name: str = Field(..., min_length=1, max_length=255, description="Campaign name")
    campaign_type: str = Field(
        default="custom",
        description="Campaign type: marketing, sprint, publishing, research, custom",
    )
    slug: Optional[str] = Field(
        default=None, max_length=100, description="URL-friendly slug (auto-generated if empty)"
    )
    description: Optional[str] = Field(default=None, description="Campaign description")
    start_date: Optional[date] = Field(default=None, description="Start date")
    target_end_date: Optional[date] = Field(default=None, description="Target end date")
    visibility: str = Field(
        default="ecosystem", description="Visibility: private, ecosystem, public"
    )
    lead_agent_id: Optional[int] = Field(
        default=None, description="ID of lead coordinating agent"
    )
    settings: Optional[dict] = Field(default=None, description="Additional settings")

    @field_validator("campaign_type")
    @classmethod
    def validate_campaign_type(cls, v):
        valid_types = ["marketing", "sprint", "publishing", "research", "custom"]
        if v not in valid_types:
            raise ValueError(f"campaign_type must be one of: {valid_types}")
        return v

    @field_validator("visibility")
    @classmethod
    def validate_visibility(cls, v):
        valid = ["private", "ecosystem", "public"]
        if v not in valid:
            raise ValueError(f"visibility must be one of: {valid}")
        return v


class CampaignUpdate(BaseModel):
    """Request body for updating a campaign."""

    name: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = None
    campaign_type: Optional[str] = None
    start_date: Optional[date] = None
    target_end_date: Optional[date] = None
    status: Optional[str] = None
    visibility: Optional[str] = None
    lead_agent_id: Optional[int] = None
    settings: Optional[dict] = None


class CampaignRead(BaseModel):
    """Response schema for a campaign."""

    id: str
    name: str
    slug: str
    description: Optional[str]
    campaign_type: str
    status: str
    start_date: Optional[date]
    target_end_date: Optional[date]
    actual_end_date: Optional[date]
    visibility: str
    lead_agent_id: Optional[int]
    created_by_user_id: Optional[int]
    settings: dict
    provider: str
    external_id: Optional[str]
    created_at: Optional[str]
    updated_at: Optional[str]

    model_config = ConfigDict(from_attributes=True)


class PhaseCreate(BaseModel):
    """Request body for creating a phase."""

    name: str = Field(..., min_length=1, max_length=255, description="Phase name")
    description: Optional[str] = None
    sequence_order: int = Field(..., ge=1, description="Order in campaign (1, 2, 3...)")
    planned_start_date: Optional[date] = None
    planned_end_date: Optional[date] = None
    gate_type: str = Field(
        default="manual",
        description="Gate type: manual, auto_on_complete, approval_required, scheduled",
    )
    gate_config: Optional[dict] = None
    workflow_id: Optional[int] = None
    project_id: Optional[int] = None


class PhaseUpdate(BaseModel):
    """Request body for updating a phase."""

    name: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = None
    planned_start_date: Optional[date] = None
    planned_end_date: Optional[date] = None
    gate_type: Optional[str] = None
    gate_config: Optional[dict] = None
    workflow_id: Optional[int] = None
    project_id: Optional[int] = None


class PhaseRead(BaseModel):
    """Response schema for a phase."""

    id: str
    campaign_id: str
    name: str
    description: Optional[str]
    sequence_order: int
    status: str
    planned_start_date: Optional[date]
    planned_end_date: Optional[date]
    actual_start_date: Optional[date]
    actual_end_date: Optional[date]
    gate_type: str
    gate_config: dict
    workflow_id: Optional[int]
    project_id: Optional[int]
    provider: str
    external_id: Optional[str]
    created_at: Optional[str]
    updated_at: Optional[str]

    model_config = ConfigDict(from_attributes=True)


class PhaseTransition(BaseModel):
    """Request body for transitioning a phase."""

    new_status: str = Field(
        ...,
        description="New status: pending, blocked, in_progress, review, completed, skipped",
    )

    @field_validator("new_status")
    @classmethod
    def validate_status(cls, v):
        valid = ["pending", "blocked", "in_progress", "review", "completed", "skipped"]
        if v not in valid:
            raise ValueError(f"new_status must be one of: {valid}")
        return v


class AgentAssignmentCreate(BaseModel):
    """Request body for assigning an agent."""

    agent_id: int = Field(..., description="Agent ID to assign")
    role: str = Field(
        default="contributor",
        description="Role: lead, contributor, reviewer, observer",
    )
    phase_id: Optional[int] = Field(
        default=None, description="Phase ID (null for campaign-level)"
    )
    can_create_artifacts: bool = True
    can_complete_phase: bool = False
    can_trigger_workflows: bool = True
    checkin_enabled: bool = False
    checkin_interval_hours: int = 24


class AgentAssignmentRead(BaseModel):
    """Response schema for an agent assignment."""

    id: str
    campaign_id: str
    phase_id: Optional[str]
    agent_id: int
    role: str
    can_create_artifacts: bool
    can_complete_phase: bool
    can_trigger_workflows: bool
    checkin_enabled: bool
    checkin_interval_hours: int
    assigned_at: Optional[str]

    model_config = ConfigDict(from_attributes=True)


class ArtifactCreate(BaseModel):
    """Request body for creating an artifact."""

    name: str = Field(..., min_length=1, max_length=255)
    artifact_type: str = Field(
        default="document",
        description="Type: document, code, dataset, media, report, other",
    )
    phase_id: Optional[int] = None
    description: Optional[str] = None
    content_id: Optional[int] = None
    resource_url: Optional[str] = None
    artifact_metadata: Optional[dict] = None


class ArtifactRead(BaseModel):
    """Response schema for an artifact."""

    id: str
    campaign_id: str
    phase_id: Optional[str]
    name: str
    artifact_type: str
    status: str
    description: Optional[str]
    content_id: Optional[int]
    resource_url: Optional[str]
    artifact_metadata: dict
    created_by_user_id: Optional[int]
    created_by_agent_id: Optional[int]
    created_at: Optional[str]
    updated_at: Optional[str]

    model_config = ConfigDict(from_attributes=True)


class ExecutionStart(BaseModel):
    """Request body for starting campaign execution."""

    trigger_type: str = Field(default="manual", description="Trigger: manual, scheduled, event")


class ExecutionRead(BaseModel):
    """Response schema for campaign execution."""

    id: str
    campaign_id: str
    status: str
    current_phase_id: Optional[str]
    trigger_type: str
    triggered_by_user_id: Optional[int]
    triggered_by_agent_id: Optional[int]
    execution_state: dict
    workflow_executions: list
    started_at: Optional[str]
    completed_at: Optional[str]
    error_message: Optional[str]

    model_config = ConfigDict(from_attributes=True)


class HandoffCreate(BaseModel):
    """Request body for creating a handoff."""

    target_phase_id: int = Field(..., description="Target phase ID")
    handoff_data: dict = Field(default_factory=dict, description="Data to transfer")
    handoff_type: str = Field(default="automatic", description="Type: automatic, manual, conditional")
    notes: Optional[str] = None


class ActivityRead(BaseModel):
    """Response schema for activity log entries."""

    id: int
    campaign_id: int
    phase_id: Optional[int]
    activity_type: str
    field_name: Optional[str]
    old_value: Optional[str]
    new_value: Optional[str]
    activity_metadata: dict
    actor_user_id: Optional[int]
    actor_agent_id: Optional[int]
    created_at: str

    model_config = ConfigDict(from_attributes=True)


# =============================================================================
# Campaign CRUD Endpoints
# =============================================================================


@router.get("", response_model=List[CampaignRead])
async def list_campaigns(
    request: Request,
    status_filter: Optional[str] = Query(default=None, description="Filter by status"),
    type_filter: Optional[str] = Query(default=None, description="Filter by type"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """List campaigns in the ecosystem."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    status_enum = CampaignStatus(status_filter) if status_filter else None
    type_enum = CampaignType(type_filter) if type_filter else None

    campaigns = await client.list_campaigns(
        status_filter=status_enum,
        type_filter=type_enum,
        limit=limit,
        offset=offset,
    )

    return [_campaign_to_read(c) for c in campaigns]


@router.post("", response_model=CampaignRead, status_code=status.HTTP_201_CREATED)
async def create_campaign(
    data: CampaignCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Create a new campaign."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    campaign_request = CreateCampaignRequest(
        name=data.name,
        campaign_type=CampaignType(data.campaign_type),
        slug=data.slug,
        description=data.description,
        start_date=data.start_date,
        target_end_date=data.target_end_date,
        visibility=data.visibility,
        lead_agent_id=data.lead_agent_id,
        settings=data.settings or {},
    )

    campaign = await client.create_campaign(campaign_request)
    logger.info(f"Created campaign {campaign.id} in ecosystem {ecosystem_id}")

    return _campaign_to_read(campaign)


@router.get("/{campaign_id}", response_model=CampaignRead)
async def get_campaign(
    campaign_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Get a campaign by ID."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    campaign = await client.get_campaign(str(campaign_id))
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    return _campaign_to_read(campaign)


@router.put("/{campaign_id}", response_model=CampaignRead)
async def update_campaign(
    campaign_id: int,
    data: CampaignUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Update a campaign."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    updates = data.model_dump(exclude_unset=True)
    try:
        campaign = await client.update_campaign(str(campaign_id), updates)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return _campaign_to_read(campaign)


@router.delete("/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_campaign(
    campaign_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Delete a campaign."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    deleted = await client.delete_campaign(str(campaign_id))
    if not deleted:
        raise HTTPException(status_code=404, detail="Campaign not found")

    return None


# =============================================================================
# Phase Endpoints
# =============================================================================


@router.get("/{campaign_id}/phases", response_model=List[PhaseRead])
async def list_phases(
    campaign_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """List phases for a campaign."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    phases = await client.list_phases(str(campaign_id))
    return [_phase_to_read(p) for p in phases]


@router.post(
    "/{campaign_id}/phases", response_model=PhaseRead, status_code=status.HTTP_201_CREATED
)
async def create_phase(
    campaign_id: int,
    data: PhaseCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Create a new phase."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    phase_request = CreatePhaseRequest(
        campaign_id=str(campaign_id),
        name=data.name,
        description=data.description,
        sequence_order=data.sequence_order,
        planned_start_date=data.planned_start_date,
        planned_end_date=data.planned_end_date,
        gate_type=GateType(data.gate_type),
        gate_config=data.gate_config or {},
        workflow_id=data.workflow_id,
        project_id=data.project_id,
    )

    phase = await client.create_phase(phase_request)
    return _phase_to_read(phase)


@router.put("/{campaign_id}/phases/{phase_id}", response_model=PhaseRead)
async def update_phase(
    campaign_id: int,
    phase_id: int,
    data: PhaseUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Update a phase."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    updates = data.model_dump(exclude_unset=True)
    try:
        phase = await client.update_phase(str(phase_id), updates)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return _phase_to_read(phase)


@router.delete(
    "/{campaign_id}/phases/{phase_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_phase(
    campaign_id: int,
    phase_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Delete a phase."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    deleted = await client.delete_phase(str(phase_id))
    if not deleted:
        raise HTTPException(status_code=404, detail="Phase not found")

    return None


@router.post("/{campaign_id}/phases/{phase_id}/transition", response_model=PhaseRead)
async def transition_phase(
    campaign_id: int,
    phase_id: int,
    data: PhaseTransition,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Transition a phase to a new status."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    try:
        phase = await client.transition_phase(
            str(phase_id), PhaseStatus(data.new_status)
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return _phase_to_read(phase)


# =============================================================================
# Agent Assignment Endpoints
# =============================================================================


@router.get("/{campaign_id}/assignments", response_model=List[AgentAssignmentRead])
async def list_assignments(
    campaign_id: int,
    request: Request,
    phase_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """List agent assignments for a campaign."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    assignments = await client.list_assignments(
        str(campaign_id), str(phase_id) if phase_id else None
    )

    return [_assignment_to_read(a) for a in assignments]


@router.post(
    "/{campaign_id}/assignments",
    response_model=AgentAssignmentRead,
    status_code=status.HTTP_201_CREATED,
)
async def assign_agent(
    campaign_id: int,
    data: AgentAssignmentCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Assign an agent to a campaign or phase."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    assign_request = AssignAgentRequest(
        campaign_id=str(campaign_id),
        agent_id=data.agent_id,
        role=AgentAssignmentRole(data.role),
        phase_id=str(data.phase_id) if data.phase_id else None,
        can_create_artifacts=data.can_create_artifacts,
        can_complete_phase=data.can_complete_phase,
        can_trigger_workflows=data.can_trigger_workflows,
        checkin_enabled=data.checkin_enabled,
        checkin_interval_hours=data.checkin_interval_hours,
    )

    assignment = await client.assign_agent(assign_request)
    return _assignment_to_read(assignment)


@router.delete(
    "/{campaign_id}/assignments/{assignment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_assignment(
    campaign_id: int,
    assignment_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Remove an agent assignment."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    removed = await client.remove_assignment(str(assignment_id))
    if not removed:
        raise HTTPException(status_code=404, detail="Assignment not found")

    return None


# =============================================================================
# Artifact Endpoints
# =============================================================================


@router.get("/{campaign_id}/artifacts", response_model=List[ArtifactRead])
async def list_artifacts(
    campaign_id: int,
    request: Request,
    phase_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """List artifacts for a campaign."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    artifacts = await client.list_artifacts(
        str(campaign_id), str(phase_id) if phase_id else None
    )

    return [_artifact_to_read(a) for a in artifacts]


@router.post(
    "/{campaign_id}/artifacts",
    response_model=ArtifactRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_artifact(
    campaign_id: int,
    data: ArtifactCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Create a new artifact."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    artifact_request = CreateArtifactRequest(
        campaign_id=str(campaign_id),
        name=data.name,
        artifact_type=ArtifactType(data.artifact_type),
        phase_id=str(data.phase_id) if data.phase_id else None,
        description=data.description,
        content_id=data.content_id,
        resource_url=data.resource_url,
        artifact_metadata=data.artifact_metadata or {},
    )

    artifact = await client.create_artifact(artifact_request)
    return _artifact_to_read(artifact)


@router.put("/{campaign_id}/artifacts/{artifact_id}", response_model=ArtifactRead)
async def update_artifact(
    campaign_id: int,
    artifact_id: int,
    data: dict,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Update an artifact."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    try:
        artifact = await client.update_artifact(str(artifact_id), data)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return _artifact_to_read(artifact)


# =============================================================================
# Handoff Endpoints
# =============================================================================


@router.post("/{campaign_id}/phases/{phase_id}/handoff")
async def create_handoff(
    campaign_id: int,
    phase_id: int,
    data: HandoffCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Create a handoff from this phase to the target phase."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    from modules.campaign_providers.base import HandoffType

    handoff = await client.create_handoff(
        campaign_id=str(campaign_id),
        source_phase_id=str(phase_id),
        target_phase_id=str(data.target_phase_id),
        handoff_data=data.handoff_data,
        handoff_type=HandoffType(data.handoff_type),
        notes=data.notes,
    )

    return {
        "id": handoff.id,
        "campaign_id": handoff.campaign_id,
        "source_phase_id": handoff.source_phase_id,
        "target_phase_id": handoff.target_phase_id,
        "handoff_type": handoff.handoff_type.value,
        "status": handoff.status,
        "created_at": handoff.created_at.isoformat() if handoff.created_at else None,
    }


# =============================================================================
# Execution Endpoints
# =============================================================================


@router.post("/{campaign_id}/start", response_model=ExecutionRead)
async def start_campaign(
    campaign_id: int,
    request: Request,
    data: Optional[ExecutionStart] = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Start campaign execution."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    trigger = TriggerType(data.trigger_type) if data else TriggerType.MANUAL

    try:
        execution = await client.start_execution(
            campaign_id=str(campaign_id),
            trigger_type=trigger,
            triggered_by_user_id=user.id,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return _execution_to_read(execution)


@router.post("/{campaign_id}/pause", response_model=ExecutionRead)
async def pause_campaign(
    campaign_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Pause campaign execution."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    execution = await client.get_current_execution(str(campaign_id))
    if not execution:
        raise HTTPException(status_code=404, detail="No active execution found")

    try:
        execution = await client.pause_execution(execution.id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return _execution_to_read(execution)


@router.post("/{campaign_id}/resume", response_model=ExecutionRead)
async def resume_campaign(
    campaign_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Resume paused campaign execution."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    execution = await client.get_current_execution(str(campaign_id))
    if not execution:
        raise HTTPException(status_code=404, detail="No active execution found")

    try:
        execution = await client.resume_execution(execution.id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return _execution_to_read(execution)


@router.get("/{campaign_id}/execution", response_model=Optional[ExecutionRead])
async def get_execution(
    campaign_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Get current campaign execution status."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    execution = await client.get_current_execution(str(campaign_id))
    if not execution:
        return None

    return _execution_to_read(execution)


# =============================================================================
# Activity Endpoints
# =============================================================================


@router.get("/{campaign_id}/activities", response_model=List[ActivityRead])
async def list_activities(
    campaign_id: int,
    request: Request,
    phase_id: Optional[int] = Query(default=None),
    activity_type: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Get activity log for a campaign."""
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    client = get_internal_campaign_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=user.id,
    )

    activities = await client.list_activities(
        campaign_id=str(campaign_id),
        phase_id=str(phase_id) if phase_id else None,
        activity_type=activity_type,
        limit=limit,
        offset=offset,
    )

    return activities


# =============================================================================
# Helper Functions
# =============================================================================


def _campaign_to_read(c) -> CampaignRead:
    """Convert CampaignData to CampaignRead."""
    return CampaignRead(
        id=c.id,
        name=c.name,
        slug=c.slug or "",
        description=c.description,
        campaign_type=c.campaign_type.value,
        status=c.status.value,
        start_date=c.start_date,
        target_end_date=c.target_end_date,
        actual_end_date=c.actual_end_date,
        visibility=c.visibility,
        lead_agent_id=c.lead_agent_id,
        created_by_user_id=c.created_by_user_id,
        settings=c.settings or {},
        provider=c.provider,
        external_id=c.external_id,
        created_at=c.created_at.isoformat() if c.created_at else None,
        updated_at=c.updated_at.isoformat() if c.updated_at else None,
    )


def _phase_to_read(p) -> PhaseRead:
    """Convert PhaseData to PhaseRead."""
    return PhaseRead(
        id=p.id,
        campaign_id=p.campaign_id,
        name=p.name,
        description=p.description,
        sequence_order=p.sequence_order,
        status=p.status.value,
        planned_start_date=p.planned_start_date,
        planned_end_date=p.planned_end_date,
        actual_start_date=p.actual_start_date,
        actual_end_date=p.actual_end_date,
        gate_type=p.gate_type.value,
        gate_config=p.gate_config or {},
        workflow_id=p.workflow_id,
        project_id=p.project_id,
        provider=p.provider,
        external_id=p.external_id,
        created_at=p.created_at.isoformat() if p.created_at else None,
        updated_at=p.updated_at.isoformat() if p.updated_at else None,
    )


def _assignment_to_read(a) -> AgentAssignmentRead:
    """Convert AgentAssignmentData to AgentAssignmentRead."""
    return AgentAssignmentRead(
        id=a.id,
        campaign_id=a.campaign_id,
        phase_id=a.phase_id,
        agent_id=a.agent_id,
        role=a.role.value,
        can_create_artifacts=a.can_create_artifacts,
        can_complete_phase=a.can_complete_phase,
        can_trigger_workflows=a.can_trigger_workflows,
        checkin_enabled=a.checkin_enabled,
        checkin_interval_hours=a.checkin_interval_hours,
        assigned_at=a.assigned_at.isoformat() if a.assigned_at else None,
    )


def _artifact_to_read(a) -> ArtifactRead:
    """Convert ArtifactData to ArtifactRead."""
    return ArtifactRead(
        id=a.id,
        campaign_id=a.campaign_id,
        phase_id=a.phase_id,
        name=a.name,
        artifact_type=a.artifact_type.value,
        status=a.status.value,
        description=a.description,
        content_id=a.content_id,
        resource_url=a.resource_url,
        artifact_metadata=a.artifact_metadata or {},
        created_by_user_id=a.created_by_user_id,
        created_by_agent_id=a.created_by_agent_id,
        created_at=a.created_at.isoformat() if a.created_at else None,
        updated_at=a.updated_at.isoformat() if a.updated_at else None,
    )


def _execution_to_read(e) -> ExecutionRead:
    """Convert ExecutionData to ExecutionRead."""
    return ExecutionRead(
        id=e.id,
        campaign_id=e.campaign_id,
        status=e.status.value,
        current_phase_id=e.current_phase_id,
        trigger_type=e.trigger_type.value,
        triggered_by_user_id=e.triggered_by_user_id,
        triggered_by_agent_id=e.triggered_by_agent_id,
        execution_state=e.execution_state or {},
        workflow_executions=e.workflow_executions or [],
        started_at=e.started_at.isoformat() if e.started_at else None,
        completed_at=e.completed_at.isoformat() if e.completed_at else None,
        error_message=e.error_message,
    )
