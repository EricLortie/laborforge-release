"""
Base Campaign Provider

Abstract base class and data structures for campaign/sprint providers.
Follows the same adapter pattern as project providers.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Dict, Any
from datetime import date, datetime


class CampaignStatus(Enum):
    """Campaign lifecycle states."""
    DRAFT = "draft"
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class PhaseStatus(Enum):
    """Phase lifecycle states."""
    PENDING = "pending"
    BLOCKED = "blocked"
    IN_PROGRESS = "in_progress"
    REVIEW = "review"
    COMPLETED = "completed"
    SKIPPED = "skipped"


class CampaignType(Enum):
    """Campaign type categories."""
    MARKETING = "marketing"
    SPRINT = "sprint"
    PUBLISHING = "publishing"
    RESEARCH = "research"
    CUSTOM = "custom"


class GateType(Enum):
    """Phase gate transition types."""
    MANUAL = "manual"
    AUTO_ON_COMPLETE = "auto_on_complete"
    APPROVAL_REQUIRED = "approval_required"
    SCHEDULED = "scheduled"


class AgentAssignmentRole(Enum):
    """Agent assignment roles."""
    LEAD = "lead"
    CONTRIBUTOR = "contributor"
    REVIEWER = "reviewer"
    OBSERVER = "observer"


class ArtifactType(Enum):
    """Artifact content types."""
    DOCUMENT = "document"
    CODE = "code"
    DATASET = "dataset"
    MEDIA = "media"
    REPORT = "report"
    OTHER = "other"


class ArtifactStatus(Enum):
    """Artifact lifecycle states."""
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    REVIEW = "review"
    APPROVED = "approved"
    REJECTED = "rejected"


class HandoffType(Enum):
    """Handoff types between phases."""
    AUTOMATIC = "automatic"
    MANUAL = "manual"
    CONDITIONAL = "conditional"


class ExecutionStatus(Enum):
    """Campaign execution states."""
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TriggerType(Enum):
    """Execution trigger types."""
    MANUAL = "manual"
    SCHEDULED = "scheduled"
    EVENT = "event"


@dataclass
class CampaignData:
    """Unified campaign data structure returned by providers."""
    id: str
    name: str
    provider: str
    status: CampaignStatus
    campaign_type: CampaignType
    ecosystem_id: Optional[int] = None
    slug: Optional[str] = None
    description: Optional[str] = None
    start_date: Optional[date] = None
    target_end_date: Optional[date] = None
    actual_end_date: Optional[date] = None
    visibility: str = "ecosystem"
    lead_agent_id: Optional[int] = None
    created_by_user_id: Optional[int] = None
    settings: Dict[str, Any] = field(default_factory=dict)
    url: Optional[str] = None  # External provider URL
    external_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class PhaseData:
    """Unified phase data structure returned by providers."""
    id: str
    campaign_id: str
    name: str
    provider: str
    sequence_order: int
    status: PhaseStatus
    description: Optional[str] = None
    planned_start_date: Optional[date] = None
    planned_end_date: Optional[date] = None
    actual_start_date: Optional[date] = None
    actual_end_date: Optional[date] = None
    gate_type: GateType = GateType.MANUAL
    gate_config: Dict[str, Any] = field(default_factory=dict)
    workflow_id: Optional[int] = None
    project_id: Optional[int] = None
    external_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class AgentAssignmentData:
    """Agent assignment data structure."""
    id: str
    campaign_id: str
    phase_id: Optional[str]
    agent_id: int
    role: AgentAssignmentRole
    can_create_artifacts: bool = True
    can_complete_phase: bool = False
    can_trigger_workflows: bool = True
    checkin_enabled: bool = False
    checkin_interval_hours: int = 24
    assigned_by_user_id: Optional[int] = None
    assigned_at: Optional[datetime] = None


@dataclass
class ArtifactData:
    """Artifact data structure."""
    id: str
    campaign_id: str
    phase_id: Optional[str]
    name: str
    artifact_type: ArtifactType
    status: ArtifactStatus
    description: Optional[str] = None
    content_id: Optional[int] = None
    resource_url: Optional[str] = None
    artifact_metadata: Dict[str, Any] = field(default_factory=dict)
    created_by_user_id: Optional[int] = None
    created_by_agent_id: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class HandoffData:
    """Handoff data structure for phase transitions."""
    id: str
    campaign_id: str
    source_phase_id: str
    target_phase_id: str
    handoff_type: HandoffType
    status: str
    handoff_data: Dict[str, Any] = field(default_factory=dict)
    notes: Optional[str] = None
    transferred_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


@dataclass
class ExecutionData:
    """Campaign execution data structure."""
    id: str
    campaign_id: str
    status: ExecutionStatus
    current_phase_id: Optional[str] = None
    trigger_type: TriggerType = TriggerType.MANUAL
    triggered_by_user_id: Optional[int] = None
    triggered_by_agent_id: Optional[int] = None
    execution_state: Dict[str, Any] = field(default_factory=dict)
    workflow_executions: List[Dict[str, Any]] = field(default_factory=list)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None


@dataclass
class CreateCampaignRequest:
    """Request body for creating a campaign."""
    name: str
    campaign_type: CampaignType
    slug: Optional[str] = None  # Auto-generated if not provided
    description: Optional[str] = None
    start_date: Optional[date] = None
    target_end_date: Optional[date] = None
    visibility: str = "ecosystem"
    lead_agent_id: Optional[int] = None
    settings: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CreatePhaseRequest:
    """Request body for creating a phase."""
    campaign_id: str
    name: str
    sequence_order: int
    description: Optional[str] = None
    planned_start_date: Optional[date] = None
    planned_end_date: Optional[date] = None
    gate_type: GateType = GateType.MANUAL
    gate_config: Dict[str, Any] = field(default_factory=dict)
    workflow_id: Optional[int] = None
    project_id: Optional[int] = None


@dataclass
class CreateArtifactRequest:
    """Request body for creating an artifact."""
    campaign_id: str
    name: str
    artifact_type: ArtifactType
    phase_id: Optional[str] = None
    description: Optional[str] = None
    content_id: Optional[int] = None
    resource_url: Optional[str] = None
    artifact_metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AssignAgentRequest:
    """Request body for assigning an agent."""
    campaign_id: str
    agent_id: int
    role: AgentAssignmentRole = AgentAssignmentRole.CONTRIBUTOR
    phase_id: Optional[str] = None
    can_create_artifacts: bool = True
    can_complete_phase: bool = False
    can_trigger_workflows: bool = True
    checkin_enabled: bool = False
    checkin_interval_hours: int = 24


class BaseCampaignProvider(ABC):
    """
    Abstract base class for campaign/sprint providers.

    Implementations must handle:
    - Campaign CRUD operations
    - Phase management
    - Agent assignments
    - Artifact tracking
    - Handoffs between phases
    - Execution management

    For external providers (Linear, Jira, GitHub), implementations should:
    - Map external concepts to the unified model
    - Handle bidirectional sync when supported
    - Provide fallback for unsupported operations
    """

    DISPLAY_NAME: str = "Unknown"
    DESCRIPTION: str = ""

    # Provider capabilities - override in implementations
    CAPABILITIES: Dict[str, bool] = {
        "supports_campaigns": True,
        "supports_phases": True,
        "supports_milestones": False,
        "supports_sprints": False,
        "supports_roadmaps": False,
        "supports_agent_assignments": False,
        "supports_artifacts": False,
        "supports_handoffs": False,
        "supports_workflows": False,
        "supports_executions": False,
        "supports_sync": False,
    }

    # Status mapping dictionaries - override in external implementations
    STATUS_MAP: Dict[str, CampaignStatus] = {}
    PHASE_STATUS_MAP: Dict[str, PhaseStatus] = {}
    TYPE_MAP: Dict[str, CampaignType] = {}

    def __init__(self, access_token: str = "", refresh_token: str = "", **kwargs):
        """
        Initialize the provider.

        Args:
            access_token: OAuth access token for external providers
            refresh_token: OAuth refresh token for external providers
            **kwargs: Additional provider-specific configuration
        """
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.config = kwargs

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Provider identifier (e.g., 'internal', 'linear', 'jira')."""
        pass

    # =========================================================================
    # Campaign CRUD
    # =========================================================================

    @abstractmethod
    async def list_campaigns(
        self,
        status_filter: Optional[CampaignStatus] = None,
        type_filter: Optional[CampaignType] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[CampaignData]:
        """List campaigns with optional filtering."""
        pass

    @abstractmethod
    async def get_campaign(self, campaign_id: str) -> Optional[CampaignData]:
        """Get a single campaign by ID."""
        pass

    @abstractmethod
    async def create_campaign(self, request: CreateCampaignRequest) -> CampaignData:
        """Create a new campaign."""
        pass

    @abstractmethod
    async def update_campaign(
        self, campaign_id: str, updates: Dict[str, Any]
    ) -> CampaignData:
        """Update campaign fields."""
        pass

    @abstractmethod
    async def delete_campaign(self, campaign_id: str) -> bool:
        """Delete a campaign. Returns True if successful."""
        pass

    async def update_campaign_status(
        self, campaign_id: str, new_status: CampaignStatus
    ) -> CampaignData:
        """Convenience method to update campaign status."""
        return await self.update_campaign(campaign_id, {"status": new_status.value})

    # =========================================================================
    # Phase CRUD
    # =========================================================================

    @abstractmethod
    async def list_phases(self, campaign_id: str) -> List[PhaseData]:
        """List all phases for a campaign, ordered by sequence_order."""
        pass

    @abstractmethod
    async def get_phase(self, phase_id: str) -> Optional[PhaseData]:
        """Get a single phase by ID."""
        pass

    @abstractmethod
    async def create_phase(self, request: CreatePhaseRequest) -> PhaseData:
        """Create a new phase."""
        pass

    @abstractmethod
    async def update_phase(
        self, phase_id: str, updates: Dict[str, Any]
    ) -> PhaseData:
        """Update phase fields."""
        pass

    @abstractmethod
    async def delete_phase(self, phase_id: str) -> bool:
        """Delete a phase. Returns True if successful."""
        pass

    @abstractmethod
    async def transition_phase(
        self, phase_id: str, new_status: PhaseStatus
    ) -> PhaseData:
        """Transition a phase to a new status."""
        pass

    async def get_current_phase(self, campaign_id: str) -> Optional[PhaseData]:
        """Get the current active phase for a campaign."""
        phases = await self.list_phases(campaign_id)
        for phase in phases:
            if phase.status == PhaseStatus.IN_PROGRESS:
                return phase
        return None

    async def advance_phase(
        self, campaign_id: str, notes: Optional[str] = None
    ) -> Optional[PhaseData]:
        """
        Complete current phase and start next one.
        Returns the newly started phase, or None if no more phases.
        """
        phases = await self.list_phases(campaign_id)
        current_idx = None

        for i, phase in enumerate(phases):
            if phase.status == PhaseStatus.IN_PROGRESS:
                current_idx = i
                break

        if current_idx is None:
            return None

        # Complete current phase
        await self.transition_phase(phases[current_idx].id, PhaseStatus.COMPLETED)

        # Start next phase if available
        if current_idx + 1 < len(phases):
            next_phase = phases[current_idx + 1]
            return await self.transition_phase(next_phase.id, PhaseStatus.IN_PROGRESS)

        return None

    # =========================================================================
    # Agent Assignments
    # =========================================================================

    async def list_assignments(
        self, campaign_id: str, phase_id: Optional[str] = None
    ) -> List[AgentAssignmentData]:
        """List agent assignments. Override in implementations that support this."""
        raise NotImplementedError(
            f"{self.provider_name} does not support agent assignments"
        )

    async def assign_agent(
        self, request: AssignAgentRequest
    ) -> AgentAssignmentData:
        """Assign an agent to a campaign or phase."""
        raise NotImplementedError(
            f"{self.provider_name} does not support agent assignments"
        )

    async def remove_assignment(self, assignment_id: str) -> bool:
        """Remove an agent assignment."""
        raise NotImplementedError(
            f"{self.provider_name} does not support agent assignments"
        )

    # =========================================================================
    # Artifacts
    # =========================================================================

    async def list_artifacts(
        self, campaign_id: str, phase_id: Optional[str] = None
    ) -> List[ArtifactData]:
        """List artifacts. Override in implementations that support this."""
        raise NotImplementedError(
            f"{self.provider_name} does not support artifacts"
        )

    async def create_artifact(self, request: CreateArtifactRequest) -> ArtifactData:
        """Create a new artifact."""
        raise NotImplementedError(
            f"{self.provider_name} does not support artifacts"
        )

    async def update_artifact(
        self, artifact_id: str, updates: Dict[str, Any]
    ) -> ArtifactData:
        """Update artifact fields."""
        raise NotImplementedError(
            f"{self.provider_name} does not support artifacts"
        )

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
        raise NotImplementedError(
            f"{self.provider_name} does not support handoffs"
        )

    async def get_handoff(self, handoff_id: str) -> Optional[HandoffData]:
        """Get a handoff by ID."""
        raise NotImplementedError(
            f"{self.provider_name} does not support handoffs"
        )

    async def execute_handoff(self, handoff_id: str) -> HandoffData:
        """Execute a pending handoff, transferring data to target phase."""
        raise NotImplementedError(
            f"{self.provider_name} does not support handoffs"
        )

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
        raise NotImplementedError(
            f"{self.provider_name} does not support executions"
        )

    async def get_execution(self, execution_id: str) -> Optional[ExecutionData]:
        """Get execution status."""
        raise NotImplementedError(
            f"{self.provider_name} does not support executions"
        )

    async def get_current_execution(
        self, campaign_id: str
    ) -> Optional[ExecutionData]:
        """Get the current active execution for a campaign."""
        raise NotImplementedError(
            f"{self.provider_name} does not support executions"
        )

    async def pause_execution(self, execution_id: str) -> ExecutionData:
        """Pause an active execution."""
        raise NotImplementedError(
            f"{self.provider_name} does not support executions"
        )

    async def resume_execution(self, execution_id: str) -> ExecutionData:
        """Resume a paused execution."""
        raise NotImplementedError(
            f"{self.provider_name} does not support executions"
        )

    async def cancel_execution(
        self, execution_id: str, reason: Optional[str] = None
    ) -> ExecutionData:
        """Cancel an execution."""
        raise NotImplementedError(
            f"{self.provider_name} does not support executions"
        )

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
        """Log an activity event. Override in implementations that support this."""
        pass  # Default no-op for providers that don't support activity logging

    async def list_activities(
        self,
        campaign_id: str,
        phase_id: Optional[str] = None,
        activity_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """List activity events."""
        return []  # Default empty list for providers that don't support this

    # =========================================================================
    # Sync (for external providers)
    # =========================================================================

    async def sync_from_external(self, campaign_id: str) -> CampaignData:
        """Pull latest state from external provider."""
        raise NotImplementedError(
            f"{self.provider_name} does not support sync"
        )

    async def sync_to_external(self, campaign_id: str) -> CampaignData:
        """Push local changes to external provider."""
        raise NotImplementedError(
            f"{self.provider_name} does not support sync"
        )

    # =========================================================================
    # Mapping Helpers
    # =========================================================================

    def _map_status(self, external_status: str) -> CampaignStatus:
        """Map external status string to CampaignStatus enum."""
        return self.STATUS_MAP.get(external_status, CampaignStatus.DRAFT)

    def _map_phase_status(self, external_status: str) -> PhaseStatus:
        """Map external status string to PhaseStatus enum."""
        return self.PHASE_STATUS_MAP.get(external_status, PhaseStatus.PENDING)

    def _map_type(self, external_type: str) -> CampaignType:
        """Map external type string to CampaignType enum."""
        return self.TYPE_MAP.get(external_type, CampaignType.CUSTOM)
