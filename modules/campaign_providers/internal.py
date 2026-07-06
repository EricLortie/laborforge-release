"""
Internal Campaign Provider

PostgreSQL-backed campaign management implementing the BaseCampaignProvider interface.
This is the default provider for campaigns without external integration.
"""

import logging
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone, date
from typing import List, Optional, Dict, Any
from enum import Enum

from slugify import slugify
from sqlalchemy.orm import Session

from modules.campaign_providers.base import (
    BaseCampaignProvider,
    CampaignStatus,
    PhaseStatus,
    CampaignType,
    GateType,
    AgentAssignmentRole,
    ArtifactType,
    ArtifactStatus,
    HandoffType,
    ExecutionStatus,
    TriggerType,
    CampaignData,
    PhaseData,
    AgentAssignmentData,
    ArtifactData,
    HandoffData,
    ExecutionData,
    CreateCampaignRequest,
    CreatePhaseRequest,
    CreateArtifactRequest,
    AssignAgentRequest,
)
from modules.models import (
    Campaign,
    CampaignPhase,
    CampaignAgentAssignment,
    CampaignArtifact,
    CampaignHandoff,
    CampaignExecution,
    CampaignActivity,
)

logger = logging.getLogger(__name__)


class InternalCampaignProvider(BaseCampaignProvider):
    """
    PostgreSQL-backed campaign provider.

    Provides full CRUD operations for campaigns, phases, agent assignments,
    artifacts, handoffs, executions, and activity logging.
    """

    DISPLAY_NAME = "Internal Campaigns"
    DESCRIPTION = "Built-in campaign management backed by PostgreSQL"

    CAPABILITIES = {
        "supports_campaigns": True,
        "supports_phases": True,
        "supports_milestones": False,
        "supports_sprints": True,  # via campaign_type=sprint
        "supports_roadmaps": False,
        "supports_agent_assignments": True,
        "supports_artifacts": True,
        "supports_handoffs": True,
        "supports_workflows": True,
        "supports_executions": True,
        "supports_sync": False,  # Internal only, no external sync
    }

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id
        self.agent_id = agent_id

    @property
    def provider_name(self) -> str:
        return "internal"

    # =========================================================================
    # Campaign CRUD
    # =========================================================================

    async def list_campaigns(
        self,
        status_filter: Optional[CampaignStatus] = None,
        type_filter: Optional[CampaignType] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[CampaignData]:
        """List campaigns with optional filtering."""
        query = self.db.query(Campaign).filter(
            Campaign.ecosystem_id == self.ecosystem_id
        )

        if status_filter:
            query = query.filter(Campaign.status == status_filter.value)

        if type_filter:
            query = query.filter(Campaign.campaign_type == type_filter.value)

        campaigns = (
            query.order_by(Campaign.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

        return [self._campaign_to_data(c) for c in campaigns]

    async def get_campaign(self, campaign_id: str) -> Optional[CampaignData]:
        """Get a single campaign by ID."""
        campaign = self._get_campaign_model(campaign_id)
        if not campaign:
            return None
        return self._campaign_to_data(campaign)

    async def create_campaign(self, request: CreateCampaignRequest) -> CampaignData:
        """Create a new campaign."""
        # Generate slug if not provided
        slug = request.slug or slugify(request.name)

        # Ensure unique slug within ecosystem
        existing = (
            self.db.query(Campaign)
            .filter(
                Campaign.ecosystem_id == self.ecosystem_id,
                Campaign.slug == slug,
            )
            .first()
        )

        if existing:
            # Append number to make unique
            counter = 1
            base_slug = slug
            while existing:
                slug = f"{base_slug}-{counter}"
                existing = (
                    self.db.query(Campaign)
                    .filter(
                        Campaign.ecosystem_id == self.ecosystem_id,
                        Campaign.slug == slug,
                    )
                    .first()
                )
                counter += 1

        campaign = Campaign(
            ecosystem_id=self.ecosystem_id,
            name=request.name,
            slug=slug,
            description=request.description,
            campaign_type=request.campaign_type.value,
            start_date=request.start_date,
            target_end_date=request.target_end_date,
            visibility=request.visibility,
            lead_agent_id=request.lead_agent_id,
            created_by_user_id=self.user_id,
            settings=request.settings or {},
            status="draft",
            sync_status="local_only",
        )

        self.db.add(campaign)
        self.db.commit()
        self.db.refresh(campaign)

        # Log activity
        await self.log_activity(
            campaign_id=str(campaign.id),
            activity_type="campaign_created",
            new_value=campaign.name,
        )

        logger.info(
            f"Created campaign {campaign.id} '{campaign.name}' in ecosystem {self.ecosystem_id}"
        )

        return self._campaign_to_data(campaign)

    async def update_campaign(
        self, campaign_id: str, updates: Dict[str, Any]
    ) -> CampaignData:
        """Update campaign fields."""
        campaign = self._get_campaign_model(campaign_id)
        if not campaign:
            raise ValueError(f"Campaign {campaign_id} not found")

        # Track changes for activity log
        changes = []

        for key, value in updates.items():
            if hasattr(campaign, key):
                old_value = getattr(campaign, key)
                if old_value != value:
                    setattr(campaign, key, value)
                    changes.append((key, str(old_value), str(value)))

        self.db.commit()
        self.db.refresh(campaign)

        # Log activities
        for field_name, old_value, new_value in changes:
            await self.log_activity(
                campaign_id=campaign_id,
                activity_type="field_updated",
                field_name=field_name,
                old_value=old_value,
                new_value=new_value,
            )

        return self._campaign_to_data(campaign)

    async def delete_campaign(self, campaign_id: str) -> bool:
        """Delete a campaign."""
        campaign = self._get_campaign_model(campaign_id)
        if not campaign:
            return False

        self.db.delete(campaign)
        self.db.commit()

        logger.info(f"Deleted campaign {campaign_id}")
        return True

    # =========================================================================
    # Phase CRUD
    # =========================================================================

    async def list_phases(self, campaign_id: str) -> List[PhaseData]:
        """List all phases for a campaign, ordered by sequence_order."""
        if not self._get_campaign_model(campaign_id):
            return []
        phases = (
            self.db.query(CampaignPhase)
            .filter(CampaignPhase.campaign_id == int(campaign_id))
            .order_by(CampaignPhase.sequence_order)
            .all()
        )

        return [self._phase_to_data(p) for p in phases]

    async def get_phase(self, phase_id: str) -> Optional[PhaseData]:
        """Get a single phase by ID."""
        phase = self._get_phase_model(phase_id)
        if not phase:
            return None
        return self._phase_to_data(phase)

    async def create_phase(self, request: CreatePhaseRequest) -> PhaseData:
        """Create a new phase."""
        if not self._get_campaign_model(request.campaign_id):
            raise ValueError(f"Campaign {request.campaign_id} not found")
        phase = CampaignPhase(
            campaign_id=int(request.campaign_id),
            name=request.name,
            description=request.description,
            sequence_order=request.sequence_order,
            planned_start_date=request.planned_start_date,
            planned_end_date=request.planned_end_date,
            gate_type=request.gate_type.value,
            gate_config=request.gate_config or {},
            workflow_id=request.workflow_id,
            project_id=request.project_id,
            status="pending",
        )

        self.db.add(phase)
        self.db.commit()
        self.db.refresh(phase)

        # Log activity
        await self.log_activity(
            campaign_id=request.campaign_id,
            activity_type="phase_created",
            phase_id=str(phase.id),
            new_value=phase.name,
        )

        logger.info(f"Created phase {phase.id} '{phase.name}' for campaign {request.campaign_id}")

        return self._phase_to_data(phase)

    async def update_phase(
        self, phase_id: str, updates: Dict[str, Any]
    ) -> PhaseData:
        """Update phase fields."""
        phase = self._get_phase_model(phase_id)
        if not phase:
            raise ValueError(f"Phase {phase_id} not found")

        changes = []

        for key, value in updates.items():
            if hasattr(phase, key):
                old_value = getattr(phase, key)
                if old_value != value:
                    setattr(phase, key, value)
                    changes.append((key, str(old_value), str(value)))

        self.db.commit()
        self.db.refresh(phase)

        # Log activities
        for field_name, old_value, new_value in changes:
            await self.log_activity(
                campaign_id=str(phase.campaign_id),
                activity_type="phase_field_updated",
                phase_id=phase_id,
                field_name=field_name,
                old_value=old_value,
                new_value=new_value,
            )

        return self._phase_to_data(phase)

    async def delete_phase(self, phase_id: str) -> bool:
        """Delete a phase."""
        phase = self._get_phase_model(phase_id)
        if not phase:
            return False

        campaign_id = phase.campaign_id
        self.db.delete(phase)
        self.db.commit()

        # Reorder remaining phases
        remaining = (
            self.db.query(CampaignPhase)
            .filter(CampaignPhase.campaign_id == campaign_id)
            .order_by(CampaignPhase.sequence_order)
            .all()
        )

        for i, p in enumerate(remaining):
            p.sequence_order = i + 1

        self.db.commit()

        logger.info(f"Deleted phase {phase_id}")
        return True

    async def transition_phase(
        self, phase_id: str, new_status: PhaseStatus
    ) -> PhaseData:
        """Transition a phase to a new status."""
        phase = self._get_phase_model(phase_id)
        if not phase:
            raise ValueError(f"Phase {phase_id} not found")

        old_status = phase.status
        phase.status = new_status.value

        # Set actual dates based on status
        now = date.today()
        if new_status == PhaseStatus.IN_PROGRESS and not phase.actual_start_date:
            phase.actual_start_date = now
        elif new_status in (PhaseStatus.COMPLETED, PhaseStatus.SKIPPED):
            phase.actual_end_date = now

        self.db.commit()
        self.db.refresh(phase)

        # Log activity
        await self.log_activity(
            campaign_id=str(phase.campaign_id),
            activity_type="phase_status_changed",
            phase_id=phase_id,
            old_value=old_status,
            new_value=new_status.value,
        )

        logger.info(f"Phase {phase_id} transitioned from {old_status} to {new_status.value}")

        return self._phase_to_data(phase)

    # =========================================================================
    # Agent Assignments
    # =========================================================================

    async def list_assignments(
        self, campaign_id: str, phase_id: Optional[str] = None
    ) -> List[AgentAssignmentData]:
        """List agent assignments."""
        query = self.db.query(CampaignAgentAssignment).filter(
            CampaignAgentAssignment.campaign_id == int(campaign_id)
        )

        if phase_id:
            query = query.filter(CampaignAgentAssignment.phase_id == int(phase_id))

        assignments = query.all()
        return [self._assignment_to_data(a) for a in assignments]

    async def assign_agent(
        self, request: AssignAgentRequest
    ) -> AgentAssignmentData:
        """Assign an agent to a campaign or phase."""
        assignment = CampaignAgentAssignment(
            campaign_id=int(request.campaign_id),
            phase_id=int(request.phase_id) if request.phase_id else None,
            agent_id=request.agent_id,
            role=request.role.value,
            can_create_artifacts=request.can_create_artifacts,
            can_complete_phase=request.can_complete_phase,
            can_trigger_workflows=request.can_trigger_workflows,
            checkin_enabled=request.checkin_enabled,
            checkin_interval_hours=request.checkin_interval_hours,
            assigned_by_user_id=self.user_id,
        )

        self.db.add(assignment)
        self.db.commit()
        self.db.refresh(assignment)

        # Log activity
        await self.log_activity(
            campaign_id=request.campaign_id,
            activity_type="agent_assigned",
            phase_id=request.phase_id,
            new_value=f"agent:{request.agent_id} role:{request.role.value}",
        )

        logger.info(
            f"Assigned agent {request.agent_id} to campaign {request.campaign_id} "
            f"as {request.role.value}"
        )

        return self._assignment_to_data(assignment)

    async def remove_assignment(self, assignment_id: str) -> bool:
        """Remove an agent assignment."""
        assignment = (
            self.db.query(CampaignAgentAssignment)
            .filter(CampaignAgentAssignment.id == int(assignment_id))
            .first()
        )

        if not assignment:
            return False

        campaign_id = str(assignment.campaign_id)
        agent_id = assignment.agent_id

        self.db.delete(assignment)
        self.db.commit()

        # Log activity
        await self.log_activity(
            campaign_id=campaign_id,
            activity_type="agent_removed",
            old_value=f"agent:{agent_id}",
        )

        return True

    # =========================================================================
    # Artifacts
    # =========================================================================

    async def list_artifacts(
        self, campaign_id: str, phase_id: Optional[str] = None
    ) -> List[ArtifactData]:
        """List artifacts."""
        query = self.db.query(CampaignArtifact).filter(
            CampaignArtifact.campaign_id == int(campaign_id)
        )

        if phase_id:
            query = query.filter(CampaignArtifact.phase_id == int(phase_id))

        artifacts = query.order_by(CampaignArtifact.created_at.desc()).all()
        return [self._artifact_to_data(a) for a in artifacts]

    async def create_artifact(self, request: CreateArtifactRequest) -> ArtifactData:
        """Create a new artifact."""
        artifact = CampaignArtifact(
            campaign_id=int(request.campaign_id),
            phase_id=int(request.phase_id) if request.phase_id else None,
            name=request.name,
            artifact_type=request.artifact_type.value,
            description=request.description,
            content_id=request.content_id,
            resource_url=request.resource_url,
            artifact_metadata=request.artifact_metadata or {},
            status="in_progress",
            created_by_user_id=self.user_id,
            created_by_agent_id=self.agent_id,
        )

        self.db.add(artifact)
        self.db.commit()
        self.db.refresh(artifact)

        # Log activity
        await self.log_activity(
            campaign_id=request.campaign_id,
            activity_type="artifact_created",
            phase_id=request.phase_id,
            new_value=artifact.name,
        )

        logger.info(f"Created artifact {artifact.id} '{artifact.name}'")

        return self._artifact_to_data(artifact)

    async def update_artifact(
        self, artifact_id: str, updates: Dict[str, Any]
    ) -> ArtifactData:
        """Update artifact fields."""
        artifact = (
            self.db.query(CampaignArtifact)
            .filter(CampaignArtifact.id == int(artifact_id))
            .first()
        )

        if not artifact:
            raise ValueError(f"Artifact {artifact_id} not found")

        for key, value in updates.items():
            if hasattr(artifact, key):
                setattr(artifact, key, value)

        self.db.commit()
        self.db.refresh(artifact)

        return self._artifact_to_data(artifact)

    # =========================================================================
    # Handoffs
    # =========================================================================

    async def create_handoff(
        self,
        campaign_id: str,
        source_phase_id: str,
        target_phase_id: str,
        handoff_data: Dict[str, Any],
        handoff_type: HandoffType = HandoffType.AUTOMATIC,
        notes: Optional[str] = None,
    ) -> HandoffData:
        """Create a handoff between phases."""
        handoff = CampaignHandoff(
            campaign_id=int(campaign_id),
            source_phase_id=int(source_phase_id),
            target_phase_id=int(target_phase_id),
            handoff_data=handoff_data,
            handoff_type=handoff_type.value,
            status="pending",
            notes=notes,
            created_by_user_id=self.user_id,
            created_by_agent_id=self.agent_id,
        )

        self.db.add(handoff)
        self.db.commit()
        self.db.refresh(handoff)

        # Log activity
        await self.log_activity(
            campaign_id=campaign_id,
            activity_type="handoff_created",
            phase_id=source_phase_id,
            activity_metadata={
                "source_phase_id": source_phase_id,
                "target_phase_id": target_phase_id,
            },
        )

        return self._handoff_to_data(handoff)

    async def get_handoff(self, handoff_id: str) -> Optional[HandoffData]:
        """Get a handoff by ID."""
        handoff = (
            self.db.query(CampaignHandoff)
            .filter(CampaignHandoff.id == int(handoff_id))
            .first()
        )

        if not handoff:
            return None

        return self._handoff_to_data(handoff)

    async def execute_handoff(self, handoff_id: str) -> HandoffData:
        """Execute a pending handoff, transferring data to target phase."""
        handoff = (
            self.db.query(CampaignHandoff)
            .filter(CampaignHandoff.id == int(handoff_id))
            .first()
        )

        if not handoff:
            raise ValueError(f"Handoff {handoff_id} not found")

        if handoff.status != "pending":
            raise ValueError(f"Handoff {handoff_id} is not pending (status={handoff.status})")

        try:
            # Mark as transferred
            handoff.status = "transferred"
            handoff.transferred_at = datetime.now(timezone.utc)

            self.db.commit()
            self.db.refresh(handoff)

            # Log activity
            await self.log_activity(
                campaign_id=str(handoff.campaign_id),
                activity_type="handoff_executed",
                activity_metadata={
                    "handoff_id": handoff_id,
                    "source_phase_id": str(handoff.source_phase_id),
                    "target_phase_id": str(handoff.target_phase_id),
                },
            )

            return self._handoff_to_data(handoff)

        except Exception as e:
            handoff.status = "failed"
            handoff.error_message = str(e)
            self.db.commit()
            raise

    # =========================================================================
    # Execution
    # =========================================================================

    async def start_execution(
        self,
        campaign_id: str,
        trigger_type: TriggerType = TriggerType.MANUAL,
        triggered_by_user_id: Optional[int] = None,
        triggered_by_agent_id: Optional[int] = None,
    ) -> ExecutionData:
        """Start campaign execution."""
        # Check for existing active execution
        existing = (
            self.db.query(CampaignExecution)
            .filter(
                CampaignExecution.campaign_id == int(campaign_id),
                CampaignExecution.status.in_(["pending", "running"]),
            )
            .first()
        )

        if existing:
            raise ValueError(
                f"Campaign {campaign_id} already has an active execution (id={existing.id})"
            )

        # Get first phase
        first_phase = (
            self.db.query(CampaignPhase)
            .filter(CampaignPhase.campaign_id == int(campaign_id))
            .order_by(CampaignPhase.sequence_order)
            .first()
        )

        execution = CampaignExecution(
            campaign_id=int(campaign_id),
            status="running",
            current_phase_id=first_phase.id if first_phase else None,
            trigger_type=trigger_type.value,
            triggered_by_user_id=triggered_by_user_id or self.user_id,
            triggered_by_agent_id=triggered_by_agent_id or self.agent_id,
            started_at=datetime.now(timezone.utc),
            execution_state={},
            workflow_executions=[],
        )

        self.db.add(execution)

        # Update campaign status
        campaign = self._get_campaign_model(campaign_id)
        if campaign and campaign.status in ("draft", "scheduled"):
            campaign.status = "active"

        # Start first phase
        if first_phase and first_phase.status == "pending":
            first_phase.status = "in_progress"
            first_phase.actual_start_date = date.today()

        self.db.commit()
        self.db.refresh(execution)

        # Log activity
        await self.log_activity(
            campaign_id=campaign_id,
            activity_type="execution_started",
            activity_metadata={
                "execution_id": str(execution.id),
                "trigger_type": trigger_type.value,
            },
        )

        logger.info(f"Started execution {execution.id} for campaign {campaign_id}")

        return self._execution_to_data(execution)

    async def get_execution(self, execution_id: str) -> Optional[ExecutionData]:
        """Get execution status."""
        execution = (
            self.db.query(CampaignExecution)
            .filter(CampaignExecution.id == int(execution_id))
            .first()
        )

        if not execution:
            return None

        return self._execution_to_data(execution)

    async def get_current_execution(
        self, campaign_id: str
    ) -> Optional[ExecutionData]:
        """Get the current active execution for a campaign."""
        execution = (
            self.db.query(CampaignExecution)
            .filter(
                CampaignExecution.campaign_id == int(campaign_id),
                CampaignExecution.status.in_(["pending", "running", "paused"]),
            )
            .order_by(CampaignExecution.created_at.desc())
            .first()
        )

        if not execution:
            return None

        return self._execution_to_data(execution)

    async def pause_execution(self, execution_id: str) -> ExecutionData:
        """Pause an active execution."""
        execution = (
            self.db.query(CampaignExecution)
            .filter(CampaignExecution.id == int(execution_id))
            .first()
        )

        if not execution:
            raise ValueError(f"Execution {execution_id} not found")

        if execution.status != "running":
            raise ValueError(f"Execution {execution_id} is not running")

        execution.status = "paused"
        execution.paused_at = datetime.now(timezone.utc)

        self.db.commit()
        self.db.refresh(execution)

        # Log activity
        await self.log_activity(
            campaign_id=str(execution.campaign_id),
            activity_type="execution_paused",
            activity_metadata={"execution_id": execution_id},
        )

        return self._execution_to_data(execution)

    async def resume_execution(self, execution_id: str) -> ExecutionData:
        """Resume a paused execution."""
        execution = (
            self.db.query(CampaignExecution)
            .filter(CampaignExecution.id == int(execution_id))
            .first()
        )

        if not execution:
            raise ValueError(f"Execution {execution_id} not found")

        if execution.status != "paused":
            raise ValueError(f"Execution {execution_id} is not paused")

        execution.status = "running"
        execution.paused_at = None

        self.db.commit()
        self.db.refresh(execution)

        # Log activity
        await self.log_activity(
            campaign_id=str(execution.campaign_id),
            activity_type="execution_resumed",
            activity_metadata={"execution_id": execution_id},
        )

        return self._execution_to_data(execution)

    async def cancel_execution(
        self, execution_id: str, reason: Optional[str] = None
    ) -> ExecutionData:
        """Cancel an execution."""
        execution = (
            self.db.query(CampaignExecution)
            .filter(CampaignExecution.id == int(execution_id))
            .first()
        )

        if not execution:
            raise ValueError(f"Execution {execution_id} not found")

        execution.status = "cancelled"
        execution.completed_at = datetime.now(timezone.utc)
        if reason:
            execution.error_message = f"Cancelled: {reason}"

        self.db.commit()
        self.db.refresh(execution)

        # Log activity
        await self.log_activity(
            campaign_id=str(execution.campaign_id),
            activity_type="execution_cancelled",
            activity_metadata={
                "execution_id": execution_id,
                "reason": reason,
            },
        )

        return self._execution_to_data(execution)

    # =========================================================================
    # Activity / Audit
    # =========================================================================

    async def log_activity(
        self,
        campaign_id: str,
        activity_type: str,
        phase_id: Optional[str] = None,
        field_name: Optional[str] = None,
        old_value: Optional[str] = None,
        new_value: Optional[str] = None,
        actor_user_id: Optional[int] = None,
        actor_agent_id: Optional[int] = None,
        activity_metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Log an activity event."""
        activity = CampaignActivity(
            campaign_id=int(campaign_id),
            phase_id=int(phase_id) if phase_id else None,
            activity_type=activity_type,
            field_name=field_name,
            old_value=old_value,
            new_value=new_value,
            actor_user_id=actor_user_id or self.user_id,
            actor_agent_id=actor_agent_id or self.agent_id,
            activity_metadata=activity_metadata or {},
        )

        self.db.add(activity)
        self.db.commit()

    async def list_activities(
        self,
        campaign_id: str,
        phase_id: Optional[str] = None,
        activity_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """List activity events."""
        query = self.db.query(CampaignActivity).filter(
            CampaignActivity.campaign_id == int(campaign_id)
        )

        if phase_id:
            query = query.filter(CampaignActivity.phase_id == int(phase_id))

        if activity_type:
            query = query.filter(CampaignActivity.activity_type == activity_type)

        activities = (
            query.order_by(CampaignActivity.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

        return [a.to_dict() for a in activities]

    # =========================================================================
    # Internal Helpers
    # =========================================================================

    def _get_campaign_model(self, campaign_id: str) -> Optional[Campaign]:
        """Get Campaign model by ID, checking ecosystem scope."""
        return (
            self.db.query(Campaign)
            .filter(
                Campaign.id == int(campaign_id),
                Campaign.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

    def _get_phase_model(self, phase_id: str) -> Optional[CampaignPhase]:
        """Get CampaignPhase model by ID, checking ecosystem scope."""
        return (
            self.db.query(CampaignPhase)
            .join(Campaign, Campaign.id == CampaignPhase.campaign_id)
            .filter(
                CampaignPhase.id == int(phase_id),
                Campaign.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

    def _campaign_to_data(self, campaign: Campaign) -> CampaignData:
        """Convert Campaign model to CampaignData."""
        return CampaignData(
            id=str(campaign.id),
            name=campaign.name,
            provider=self.provider_name,
            status=CampaignStatus(campaign.status),
            campaign_type=CampaignType(campaign.campaign_type),
            ecosystem_id=campaign.ecosystem_id,
            slug=campaign.slug,
            description=campaign.description,
            start_date=campaign.start_date,
            target_end_date=campaign.target_end_date,
            actual_end_date=campaign.actual_end_date,
            visibility=campaign.visibility,
            lead_agent_id=campaign.lead_agent_id,
            created_by_user_id=campaign.created_by_user_id,
            settings=campaign.settings or {},
            external_id=campaign.external_id,
            created_at=campaign.created_at,
            updated_at=campaign.updated_at,
        )

    def _phase_to_data(self, phase: CampaignPhase) -> PhaseData:
        """Convert CampaignPhase model to PhaseData."""
        return PhaseData(
            id=str(phase.id),
            campaign_id=str(phase.campaign_id),
            name=phase.name,
            provider=self.provider_name,
            sequence_order=phase.sequence_order,
            status=PhaseStatus(phase.status),
            description=phase.description,
            planned_start_date=phase.planned_start_date,
            planned_end_date=phase.planned_end_date,
            actual_start_date=phase.actual_start_date,
            actual_end_date=phase.actual_end_date,
            gate_type=GateType(phase.gate_type),
            gate_config=phase.gate_config or {},
            workflow_id=phase.workflow_id,
            project_id=phase.project_id,
            external_id=phase.external_id,
            created_at=phase.created_at,
            updated_at=phase.updated_at,
        )

    def _assignment_to_data(
        self, assignment: CampaignAgentAssignment
    ) -> AgentAssignmentData:
        """Convert CampaignAgentAssignment model to AgentAssignmentData."""
        return AgentAssignmentData(
            id=str(assignment.id),
            campaign_id=str(assignment.campaign_id),
            phase_id=str(assignment.phase_id) if assignment.phase_id else None,
            agent_id=assignment.agent_id,
            role=AgentAssignmentRole(assignment.role),
            can_create_artifacts=assignment.can_create_artifacts,
            can_complete_phase=assignment.can_complete_phase,
            can_trigger_workflows=assignment.can_trigger_workflows,
            checkin_enabled=assignment.checkin_enabled,
            checkin_interval_hours=assignment.checkin_interval_hours,
            assigned_by_user_id=assignment.assigned_by_user_id,
            assigned_at=assignment.assigned_at,
        )

    def _artifact_to_data(self, artifact: CampaignArtifact) -> ArtifactData:
        """Convert CampaignArtifact model to ArtifactData."""
        return ArtifactData(
            id=str(artifact.id),
            campaign_id=str(artifact.campaign_id),
            phase_id=str(artifact.phase_id) if artifact.phase_id else None,
            name=artifact.name,
            artifact_type=ArtifactType(artifact.artifact_type),
            status=ArtifactStatus(artifact.status),
            description=artifact.description,
            content_id=artifact.content_id,
            resource_url=artifact.resource_url,
            artifact_metadata=artifact.artifact_metadata or {},
            created_by_user_id=artifact.created_by_user_id,
            created_by_agent_id=artifact.created_by_agent_id,
            created_at=artifact.created_at,
            updated_at=artifact.updated_at,
        )

    def _handoff_to_data(self, handoff: CampaignHandoff) -> HandoffData:
        """Convert CampaignHandoff model to HandoffData."""
        return HandoffData(
            id=str(handoff.id),
            campaign_id=str(handoff.campaign_id),
            source_phase_id=str(handoff.source_phase_id),
            target_phase_id=str(handoff.target_phase_id),
            handoff_type=HandoffType(handoff.handoff_type),
            status=handoff.status,
            handoff_data=handoff.handoff_data or {},
            notes=handoff.notes,
            transferred_at=handoff.transferred_at,
            created_at=handoff.created_at,
        )

    def _execution_to_data(self, execution: CampaignExecution) -> ExecutionData:
        """Convert CampaignExecution model to ExecutionData."""
        return ExecutionData(
            id=str(execution.id),
            campaign_id=str(execution.campaign_id),
            status=ExecutionStatus(execution.status),
            current_phase_id=str(execution.current_phase_id) if execution.current_phase_id else None,
            trigger_type=TriggerType(execution.trigger_type),
            triggered_by_user_id=execution.triggered_by_user_id,
            triggered_by_agent_id=execution.triggered_by_agent_id,
            execution_state=execution.execution_state or {},
            workflow_executions=execution.workflow_executions or [],
            started_at=execution.started_at,
            completed_at=execution.completed_at,
            error_message=execution.error_message,
        )


def _to_plain(value: Any) -> Any:
    """Convert dataclasses/enums recursively into JSON-friendly structures."""
    if is_dataclass(value):
        return {k: _to_plain(v) for k, v in asdict(value).items()}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {k: _to_plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_plain(v) for v in value]
    return value


def _resolve_trigger_type(trigger_type: Optional[str]) -> TriggerType:
    if not trigger_type:
        return TriggerType.MANUAL
    try:
        return TriggerType(trigger_type)
    except ValueError:
        return TriggerType.MANUAL


async def load_campaign_for_orchestration(
    campaign_id: int,
    ecosystem_id: int,
    execution_id: Optional[int] = None,
    **_: Any,
) -> Dict[str, Any]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        campaign = await provider.get_campaign(str(campaign_id))
        phases = await provider.list_phases(str(campaign_id))
        execution = None
        if execution_id is not None:
            execution = await provider.get_execution(str(execution_id))
        else:
            execution = await provider.get_current_execution(str(campaign_id))

        return {
            "campaign": _to_plain(campaign),
            "phases": _to_plain(phases),
            "execution": _to_plain(execution),
        }
    finally:
        db.close()


async def initialize_campaign_execution(
    campaign_id: int,
    ecosystem_id: int,
    execution_id: Optional[int] = None,
    trigger_type: Optional[str] = None,
    triggered_by_user_id: Optional[int] = None,
    triggered_by_agent_id: Optional[int] = None,
    **_: Any,
) -> Dict[str, Any]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        if execution_id is not None:
            execution = await provider.get_execution(str(execution_id))
            if execution:
                return _to_plain(execution)

        execution = await provider.start_execution(
            campaign_id=str(campaign_id),
            trigger_type=_resolve_trigger_type(trigger_type),
            triggered_by_user_id=triggered_by_user_id,
            triggered_by_agent_id=triggered_by_agent_id,
        )
        return _to_plain(execution)
    finally:
        db.close()


async def update_campaign_status(
    campaign_id: int,
    ecosystem_id: int,
    new_status: str,
    execution_id: Optional[int] = None,
    **_: Any,
) -> Dict[str, Any]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        campaign = await provider.update_campaign(str(campaign_id), {"status": new_status})
        return {
            "campaign": _to_plain(campaign),
            "execution_id": execution_id,
            "status": new_status,
        }
    finally:
        db.close()


async def get_next_phase_to_process(
    campaign_id: int,
    ecosystem_id: int,
    execution_id: Optional[int] = None,
    resume_from_phase_id: Optional[int] = None,
    **_: Any,
) -> Optional[Dict[str, Any]]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        phases = await provider.list_phases(str(campaign_id))
        if not phases:
            return None

        if resume_from_phase_id is not None:
            for phase in phases:
                if int(phase.id) == int(resume_from_phase_id):
                    return _to_plain(phase)

        if execution_id is not None:
            execution = await provider.get_execution(str(execution_id))
            if execution and execution.current_phase_id:
                for phase in phases:
                    if phase.id == execution.current_phase_id:
                        return _to_plain(phase)

        for phase in phases:
            if phase.status not in {PhaseStatus.COMPLETED, PhaseStatus.SKIPPED}:
                return _to_plain(phase)
        return None
    finally:
        db.close()


async def pause_for_gate(
    campaign_id: int,
    phase_id: int,
    execution_id: int,
    gate_type: str,
    message: str,
    scheduled_at: Optional[str] = None,
    **_: Any,
) -> Dict[str, Any]:
    return {
        "status": "paused",
        "campaign_id": campaign_id,
        "phase_id": phase_id,
        "execution_id": execution_id,
        "gate_type": gate_type,
        "message": message,
        "scheduled_at": scheduled_at,
    }


async def request_phase_approval(
    campaign_id: int,
    phase_id: int,
    execution_id: int,
    approvers: Optional[List[Any]] = None,
    **_: Any,
) -> Dict[str, Any]:
    return {
        "status": "pending_approval",
        "campaign_id": campaign_id,
        "phase_id": phase_id,
        "execution_id": execution_id,
        "approvers": approvers or [],
    }


async def start_phase(
    campaign_id: int,
    phase_id: int,
    execution_id: int,
    ecosystem_id: int,
    **_: Any,
) -> Dict[str, Any]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        phase = await provider.transition_phase(str(phase_id), PhaseStatus.IN_PROGRESS)
        return {
            "phase": _to_plain(phase),
            "campaign_id": campaign_id,
            "execution_id": execution_id,
        }
    finally:
        db.close()


async def notify_phase_agents(
    campaign_id: int,
    phase_id: int,
    ecosystem_id: int,
    notification_type: str = "phase_started",
    **_: Any,
) -> Dict[str, Any]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        assignments = await provider.list_assignments(str(campaign_id), str(phase_id))
        return {
            "status": "sent",
            "notification_type": notification_type,
            "phase_id": phase_id,
            "notified_agent_ids": [a.agent_id for a in assignments],
            "notified_count": len(assignments),
        }
    finally:
        db.close()


async def check_phase_completion(
    campaign_id: int,
    phase_id: int,
    execution_id: int,
    workflow_result: Optional[Dict[str, Any]] = None,
    **_: Any,
) -> Dict[str, Any]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        campaign = db.query(Campaign).filter(Campaign.id == int(campaign_id)).first()
        ecosystem_id = campaign.ecosystem_id if campaign else 1
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        phase = await provider.get_phase(str(phase_id))
        if workflow_result and isinstance(workflow_result, dict):
            sub_status = workflow_result.get("status")
            if sub_status in {"failed", "error"}:
                return {
                    "status": "failed",
                    "campaign_id": campaign_id,
                    "phase_id": phase_id,
                    "execution_id": execution_id,
                    "failure_reason": workflow_result.get("error") or "Subworkflow failed",
                }
            if sub_status in {"completed", "success"}:
                return {
                    "status": "completed",
                    "campaign_id": campaign_id,
                    "phase_id": phase_id,
                    "execution_id": execution_id,
                    "completion_data": workflow_result,
                }

        phase_status = phase.status.value if phase else "in_progress"
        if phase_status == "completed":
            return {
                "status": "completed",
                "campaign_id": campaign_id,
                "phase_id": phase_id,
                "execution_id": execution_id,
                "completion_data": {},
            }
        return {
            "status": "in_progress",
            "campaign_id": campaign_id,
            "phase_id": phase_id,
            "execution_id": execution_id,
        }
    finally:
        db.close()


async def handle_phase_failure(
    campaign_id: int,
    phase_id: int,
    execution_id: int,
    failure_reason: Optional[str] = None,
    **_: Any,
) -> Dict[str, Any]:
    return {
        "status": "failed",
        "campaign_id": campaign_id,
        "phase_id": phase_id,
        "execution_id": execution_id,
        "failure_reason": failure_reason or "Phase execution failed",
    }


async def complete_phase(
    campaign_id: int,
    phase_id: int,
    execution_id: int,
    ecosystem_id: int,
    completion_data: Optional[Dict[str, Any]] = None,
    **_: Any,
) -> Dict[str, Any]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        phase = await provider.transition_phase(str(phase_id), PhaseStatus.COMPLETED)
        return {
            "status": "completed",
            "phase": _to_plain(phase),
            "campaign_id": campaign_id,
            "execution_id": execution_id,
            "handoff_data": completion_data or {},
        }
    finally:
        db.close()


async def create_phase_handoff(
    campaign_id: int,
    source_phase_id: int,
    execution_id: int,
    handoff_data: Optional[Dict[str, Any]] = None,
    **_: Any,
) -> Dict[str, Any]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        # Infer ecosystem from campaign record
        campaign = db.query(Campaign).filter(Campaign.id == int(campaign_id)).first()
        ecosystem_id = campaign.ecosystem_id if campaign else 1
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        phases = await provider.list_phases(str(campaign_id))

        next_phase = None
        current_order = None
        for phase in phases:
            if int(phase.id) == int(source_phase_id):
                current_order = phase.sequence_order
                break
        if current_order is not None:
            for phase in phases:
                if phase.sequence_order == current_order + 1:
                    next_phase = phase
                    break

        if not next_phase:
            return {
                "status": "skipped",
                "execution_id": execution_id,
                "message": "No subsequent phase for handoff",
            }

        handoff = await provider.create_handoff(
            campaign_id=str(campaign_id),
            source_phase_id=str(source_phase_id),
            target_phase_id=str(next_phase.id),
            handoff_data=handoff_data or {},
        )
        return _to_plain(handoff)
    finally:
        db.close()


async def log_campaign_activity(
    campaign_id: int,
    phase_id: Optional[int] = None,
    execution_id: Optional[int] = None,
    activity_type: str = "phase_completed",
    metadata: Optional[Dict[str, Any]] = None,
    **_: Any,
) -> Dict[str, Any]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        campaign = db.query(Campaign).filter(Campaign.id == int(campaign_id)).first()
        ecosystem_id = campaign.ecosystem_id if campaign else 1
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        await provider.log_activity(
            campaign_id=str(campaign_id),
            phase_id=str(phase_id) if phase_id is not None else None,
            activity_type=activity_type,
            activity_metadata=metadata or {"execution_id": execution_id},
        )
        return {"status": "logged", "campaign_id": campaign_id, "activity_type": activity_type}
    finally:
        db.close()


async def advance_to_next_phase(
    campaign_id: int,
    execution_id: int,
    completed_phase_id: int,
    **_: Any,
) -> Dict[str, Any]:
    return {
        "status": "advanced",
        "campaign_id": campaign_id,
        "execution_id": execution_id,
        "completed_phase_id": completed_phase_id,
    }


async def pause_execution(
    campaign_id: int,
    execution_id: int,
    pause_reason: Optional[str] = None,
    current_phase_id: Optional[int] = None,
    **_: Any,
) -> Dict[str, Any]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        campaign = db.query(Campaign).filter(Campaign.id == int(campaign_id)).first()
        ecosystem_id = campaign.ecosystem_id if campaign else 1
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        execution = await provider.pause_execution(str(execution_id))
        return {
            "status": "paused",
            "execution": _to_plain(execution),
            "reason": pause_reason,
            "current_phase_id": current_phase_id,
        }
    finally:
        db.close()


async def complete_campaign(
    campaign_id: int,
    execution_id: int,
    ecosystem_id: int,
    **_: Any,
) -> Dict[str, Any]:
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        provider = InternalCampaignProvider(db=db, ecosystem_id=ecosystem_id)
        campaign = await provider.update_campaign(str(campaign_id), {"status": CampaignStatus.COMPLETED.value})
        return {
            "status": "completed",
            "campaign": _to_plain(campaign),
            "execution_id": execution_id,
        }
    finally:
        db.close()
