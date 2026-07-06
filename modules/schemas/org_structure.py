"""
Pydantic schemas for the Organizational Structure System.

Provides request/response models for roles, assignments, routing, and delegation.
"""

from pydantic import BaseModel, Field
from typing import Dict, Any, Optional, List
from datetime import datetime
from enum import Enum


# =============================================================================
# ENUMS
# =============================================================================

class OrgRoleScope(str, Enum):
    """Scope of an organizational role."""
    PLATFORM = "platform"  # Cross-ecosystem visibility
    ECOSYSTEM = "ecosystem"  # Local to ecosystem
    TEAM = "team"  # Sub-group within ecosystem


class TemporalLayer(str, Enum):
    """Temporal layer for role response characteristics."""
    STRATEGIC = "strategic"  # Long-horizon decisions
    TACTICAL = "tactical"  # Medium-horizon coordination
    REACTIVE = "reactive"  # Immediate response


class RoleCategory(str, Enum):
    """Category of organizational role."""
    EXECUTIVE = "executive"
    SUPPORT = "support"
    CREATIVE = "creative"
    TECHNICAL = "technical"
    SOCIAL = "social"


class AssignmentType(str, Enum):
    """Type of role assignment."""
    PRIMARY = "primary"  # Main holder
    BACKUP = "backup"  # Fallback
    DELEGATE = "delegate"  # Temporary delegation
    TRAINEE = "trainee"  # Shadow mode


class RoutingMode(str, Enum):
    """Routing distribution mode."""
    ROUND_ROBIN = "round_robin"
    PRIORITY = "priority"
    LEAST_BUSY = "least_busy"
    RANDOM = "random"
    BROADCAST = "broadcast"


class DelegationType(str, Enum):
    """Type of delegation."""
    TASK = "task"  # Single task
    CONVERSATION = "conversation"  # Handoff conversation
    FULL_ROLE = "full_role"  # Full role authority


class DelegationStatus(str, Enum):
    """Status of a delegation."""
    PENDING = "pending"
    ACCEPTED = "accepted"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    EXPIRED = "expired"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class Urgency(str, Enum):
    """Urgency level for routing and delegation."""
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


# =============================================================================
# AUTHORITY & ROUTING CONFIG SCHEMAS
# =============================================================================

class AuthorityConfig(BaseModel):
    """Configuration for role authority and permissions."""
    can_escalate_to: List[str] = Field(default_factory=list, description="Roles this role can escalate to")
    can_delegate_to: List[str] = Field(default_factory=list, description="Roles this role can delegate to")
    can_create_tasks: bool = Field(default=False, description="Can create tasks for others")
    can_access_cross_ecosystem: bool = Field(default=False, description="Can access cross-ecosystem data")
    max_concurrent_delegations: int = Field(default=5, description="Maximum concurrent delegations")


class RoutingConfig(BaseModel):
    """Configuration for role routing behavior."""
    handles_inquiry_types: List[str] = Field(default_factory=list, description="Inquiry types this role handles")
    fallback_role: Optional[str] = Field(None, description="Fallback role if unavailable")
    escalation_role: Optional[str] = Field(None, description="Role to escalate to")
    auto_route_keywords: List[str] = Field(default_factory=list, description="Keywords for auto-routing")


class MatchConfig(BaseModel):
    """Configuration for routing rule matching."""
    inquiry_types: List[str] = Field(default_factory=list, description="Inquiry types to match")
    keywords: List[str] = Field(default_factory=list, description="Keywords to match (any)")
    source_channels: List[str] = Field(default_factory=list, description="Source channels to match")
    sentiment: List[str] = Field(default_factory=list, description="Sentiment values to match")
    urgency: List[str] = Field(default_factory=list, description="Urgency levels to match")
    user_tier: List[str] = Field(default_factory=list, description="User tiers to match")
    custom_conditions: List[Dict[str, Any]] = Field(default_factory=list, description="Custom conditions")


class RoutingBehavior(BaseModel):
    """Configuration for routing behavior."""
    mode: RoutingMode = Field(default=RoutingMode.PRIORITY, description="Routing distribution mode")
    max_queue_depth: int = Field(default=10, description="Maximum queue depth")
    timeout_seconds: int = Field(default=300, description="Routing timeout")
    auto_escalate_after_seconds: int = Field(default=600, description="Auto-escalate after seconds")
    require_acknowledgment: bool = Field(default=True, description="Require acknowledgment")


class AvailableHours(BaseModel):
    """Configuration for availability hours."""
    timezone: str = Field(default="UTC", description="Timezone")
    hours: Dict[str, List[int]] = Field(default_factory=dict, description="Hours by day (e.g., {'mon': [9, 17]})")


# =============================================================================
# ORG ROLE SCHEMAS
# =============================================================================

class OrgRoleBase(BaseModel):
    """Base schema for OrgRole."""
    slug: str = Field(..., min_length=1, max_length=100, description="Unique identifier")
    display_name: str = Field(..., min_length=1, max_length=200, description="Display name")
    description: Optional[str] = Field(None, description="Role description")
    scope: OrgRoleScope = Field(default=OrgRoleScope.ECOSYSTEM, description="Role scope")
    temporal_layer: TemporalLayer = Field(default=TemporalLayer.TACTICAL, description="Temporal layer")
    category: Optional[RoleCategory] = Field(None, description="Role category")


class OrgRoleCreate(OrgRoleBase):
    """Schema for creating an OrgRole."""
    authority_config: AuthorityConfig = Field(default_factory=AuthorityConfig)
    routing_config: RoutingConfig = Field(default_factory=RoutingConfig)
    required_jobs: List[str] = Field(default_factory=list, description="Required job slugs")
    visibility: str = Field(default="ecosystem", description="Visibility level")
    is_system: bool = Field(default=False, description="Is system role")
    federated: bool = Field(default=False, description="Advertise via federation")
    federation_config: Optional[Dict[str, Any]] = Field(None)


class OrgRoleUpdate(BaseModel):
    """Schema for updating an OrgRole."""
    display_name: Optional[str] = Field(None, min_length=1, max_length=200)
    description: Optional[str] = None
    scope: Optional[OrgRoleScope] = None
    temporal_layer: Optional[TemporalLayer] = None
    category: Optional[RoleCategory] = None
    authority_config: Optional[AuthorityConfig] = None
    routing_config: Optional[RoutingConfig] = None
    required_jobs: Optional[List[str]] = None
    visibility: Optional[str] = None
    is_active: Optional[bool] = None
    federated: Optional[bool] = None
    federation_config: Optional[Dict[str, Any]] = None


class OrgRoleResponse(OrgRoleBase):
    """Response schema for OrgRole."""
    id: int
    owner_ecosystem_id: Optional[int]
    authority_config: Dict[str, Any] = Field(default_factory=dict)
    routing_config: Dict[str, Any] = Field(default_factory=dict)
    required_jobs: List[str] = Field(default_factory=list)
    visibility: str
    is_system: bool
    is_active: bool
    federated: bool
    federation_config: Optional[Dict[str, Any]]
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# =============================================================================
# ORG ROLE INSTALL SCHEMAS
# =============================================================================

class OrgRoleInstallCreate(BaseModel):
    """Schema for installing a role in an ecosystem."""
    role_id: int = Field(..., description="ID of the role to install")
    config_overrides: Optional[Dict[str, Any]] = Field(None, description="Local config overrides")
    priority: int = Field(default=0, description="Priority for role resolution")


class OrgRoleInstallUpdate(BaseModel):
    """Schema for updating a role installation."""
    status: Optional[str] = Field(None, description="Installation status")
    config_overrides: Optional[Dict[str, Any]] = None
    priority: Optional[int] = None


class OrgRoleInstallResponse(BaseModel):
    """Response schema for OrgRoleInstall."""
    id: int
    ecosystem_id: int
    role_id: int
    role_slug: Optional[str]
    role_display_name: Optional[str]
    status: str
    config_overrides: Dict[str, Any] = Field(default_factory=dict)
    priority: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# =============================================================================
# ORG ROLE ASSIGNMENT SCHEMAS
# =============================================================================

class OrgRoleAssignmentCreate(BaseModel):
    """Schema for assigning an agent OR user to a role.

    Either agent_id OR user_id must be provided, but not both.
    For agent assignments, use agent_id.
    For human user assignments, use user_id.
    """
    agent_id: Optional[int] = Field(None, description="ID of the agent to assign (mutually exclusive with user_id)")
    user_id: Optional[int] = Field(None, description="ID of the user to assign (mutually exclusive with agent_id)")
    role_install_id: int = Field(..., description="ID of the role installation")
    priority: int = Field(default=0, description="Assignment priority")
    assignment_type: AssignmentType = Field(default=AssignmentType.PRIMARY)
    available_hours: Optional[AvailableHours] = None

    @property
    def is_valid(self) -> bool:
        """Validate that exactly one of agent_id or user_id is set."""
        return (self.agent_id is not None) != (self.user_id is not None)


class OrgRoleAssignmentUpdate(BaseModel):
    """Schema for updating a role assignment."""
    priority: Optional[int] = None
    assignment_type: Optional[AssignmentType] = None
    is_active: Optional[bool] = None
    available_hours: Optional[AvailableHours] = None


class OrgRoleAssignmentResponse(BaseModel):
    """Response schema for OrgRoleAssignment with polymorphic assignee support."""
    id: int
    # Polymorphic assignee fields (preferred for display)
    assignee_type: str = Field(..., description="Type of assignee: 'agent' or 'user'")
    assignee_name: Optional[str] = Field(None, description="Display name of the assignee")
    assignee_slug: Optional[str] = Field(None, description="Slug or username of the assignee")
    assignee_avatar_url: Optional[str] = Field(None, description="Avatar URL of the assignee")
    # Agent-specific fields (for backward compatibility)
    agent_id: Optional[int] = None
    agent_slug: Optional[str] = None
    agent_name: Optional[str] = None
    agent_avatar_url: Optional[str] = None
    # User-specific fields
    user_id: Optional[int] = None
    user_username: Optional[str] = None
    user_display_name: Optional[str] = None
    user_avatar_url: Optional[str] = None
    # Role and ecosystem
    role_install_id: int
    ecosystem_id: int
    priority: int
    assignment_type: str
    is_active: bool
    is_available: bool
    available_hours: Optional[Dict[str, Any]]
    delegated_by_agent_id: Optional[int]
    delegation_expires_at: Optional[datetime]
    delegation_reason: Optional[str]
    assignments_handled: int
    avg_response_time_ms: Optional[int]
    satisfaction_score: Optional[float]
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# =============================================================================
# ORG ROUTING RULE SCHEMAS
# =============================================================================

class OrgRoutingRuleCreate(BaseModel):
    """Schema for creating a routing rule."""
    slug: str = Field(..., min_length=1, max_length=100)
    display_name: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None
    match_config: MatchConfig = Field(..., description="Matching criteria")
    target_role_slug: str = Field(..., description="Target role for routing")
    fallback_role_slug: Optional[str] = Field(None, description="Fallback role")
    routing_behavior: RoutingBehavior = Field(default_factory=RoutingBehavior)
    priority: int = Field(default=0, description="Rule priority (higher = first)")


class OrgRoutingRuleUpdate(BaseModel):
    """Schema for updating a routing rule."""
    display_name: Optional[str] = None
    description: Optional[str] = None
    match_config: Optional[MatchConfig] = None
    target_role_slug: Optional[str] = None
    fallback_role_slug: Optional[str] = None
    routing_behavior: Optional[RoutingBehavior] = None
    priority: Optional[int] = None
    is_active: Optional[bool] = None


class OrgRoutingRuleResponse(BaseModel):
    """Response schema for OrgRoutingRule."""
    id: int
    ecosystem_id: Optional[int]
    slug: str
    display_name: str
    description: Optional[str]
    match_config: Dict[str, Any]
    target_role_slug: str
    fallback_role_slug: Optional[str]
    routing_behavior: Dict[str, Any]
    priority: int
    is_active: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# =============================================================================
# ROUTING REQUEST/RESPONSE SCHEMAS
# =============================================================================

class RoutingRequest(BaseModel):
    """Request schema for routing an inquiry."""
    inquiry_type: str = Field(..., description="Type of inquiry")
    description: Optional[str] = Field(None, description="Inquiry description")
    text: Optional[str] = Field(None, description="Full text for keyword matching")
    source_channel: Optional[str] = Field(None, description="Source channel")
    urgency: Urgency = Field(default=Urgency.NORMAL)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class RoutingResult(BaseModel):
    """Result of routing an inquiry."""
    success: bool
    target_agent_id: Optional[int] = None
    target_agent_slug: Optional[str] = None
    target_agent_name: Optional[str] = None
    target_role_slug: Optional[str] = None
    matched_rule_slug: Optional[str] = None
    routing_path: List[str] = Field(default_factory=list, description="Path of routing decisions")
    fallback_agents: List[Dict[str, Any]] = Field(default_factory=list, description="Fallback options")
    message: Optional[str] = None


# =============================================================================
# DELEGATION SCHEMAS
# =============================================================================

class DelegationCreate(BaseModel):
    """Schema for creating a delegation."""
    to_agent_id: Optional[int] = Field(None, description="Direct agent ID (or use target_role_slug)")
    target_role_slug: Optional[str] = Field(None, description="Target role to delegate to")
    delegation_type: DelegationType = Field(default=DelegationType.TASK)
    task_description: str = Field(..., min_length=1, description="Description of task")
    task_context: Dict[str, Any] = Field(default_factory=dict)
    conversation_id: Optional[int] = Field(None, description="Conversation to hand off")
    urgency: Urgency = Field(default=Urgency.NORMAL)
    expires_in_hours: Optional[int] = Field(None, description="Hours until expiry")


class DelegationUpdate(BaseModel):
    """Schema for updating a delegation."""
    status: Optional[DelegationStatus] = None
    result_summary: Optional[str] = None
    result_data: Optional[Dict[str, Any]] = None
    satisfaction_rating: Optional[float] = Field(None, ge=0.0, le=1.0)


class DelegationResponse(BaseModel):
    """Response schema for OrgDelegation."""
    id: int
    ecosystem_id: int
    from_agent_id: int
    from_agent_name: Optional[str]
    to_agent_id: int
    to_agent_name: Optional[str]
    target_role_slug: Optional[str]
    delegation_type: str
    task_description: Optional[str]
    conversation_id: Optional[int]
    status: str
    urgency: str
    expires_at: Optional[datetime]
    accepted_at: Optional[datetime]
    completed_at: Optional[datetime]
    result_summary: Optional[str]
    satisfaction_rating: Optional[float]
    is_expired: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# =============================================================================
# ESCALATION SCHEMAS
# =============================================================================

class EscalationRequest(BaseModel):
    """Request schema for escalating an issue."""
    reason: str = Field(..., min_length=1, description="Reason for escalation")
    context: Dict[str, Any] = Field(default_factory=dict, description="Escalation context")
    severity: Urgency = Field(default=Urgency.NORMAL)
    target_level: str = Field(default="next", description="Target level: next, admin, human")
    conversation_id: Optional[int] = None


class EscalationResult(BaseModel):
    """Result of an escalation."""
    success: bool
    escalated_to_agent_id: Optional[int] = None
    escalated_to_agent_slug: Optional[str] = None
    escalated_to_role_slug: Optional[str] = None
    delegation_id: Optional[int] = None
    message: Optional[str] = None


# =============================================================================
# ORG CHART SCHEMAS
# =============================================================================

class OrgChartNode(BaseModel):
    """Node in the org chart."""
    role_slug: str
    role_display_name: str
    scope: str
    temporal_layer: str
    category: Optional[str]
    agents: List[Dict[str, Any]] = Field(default_factory=list)
    children: List["OrgChartNode"] = Field(default_factory=list)


class OrgChart(BaseModel):
    """Full organizational chart."""
    ecosystem_id: int
    ecosystem_name: str
    roles: List[OrgChartNode] = Field(default_factory=list)
    total_roles: int
    total_assignments: int


class WorkChartEntry(BaseModel):
    """Entry in the work chart."""
    agent_id: int
    agent_slug: str
    agent_name: str
    roles: List[str]
    active_delegations_from: int
    active_delegations_to: int
    assignments_handled_week: int


class WorkChart(BaseModel):
    """Work-focused chart showing active assignments."""
    ecosystem_id: int
    time_window: str
    entries: List[WorkChartEntry] = Field(default_factory=list)


class PrimaryAssignee(BaseModel):
    """Primary assignee for a role (agent or user)."""
    type: str = Field(..., description="Type of assignee: 'agent' or 'user'")
    id: int
    slug: str
    name: str
    avatar_url: Optional[str] = None


class CoverageSummary(BaseModel):
    """Shared summary counters for organization coverage views."""
    total_roles: int = 0
    filled_count: int = 0
    covered_count: int = 0
    understaffed_count: int = 0
    vacant_count: int = 0
    coverage_percentage: float = 0.0
    fill_percentage: float = 0.0


class CoverageEntry(BaseModel):
    """Role coverage entry."""
    role_slug: str
    role_display_name: str
    temporal_layer: str = Field(default="tactical", description="Temporal layer of the role")
    scope: str
    required: bool
    filled: bool
    assigned_count: int = Field(default=0, description="Total number of assignees")
    agent_count: int = Field(default=0, description="Legacy: number of agent assignees")
    backup_count: int = Field(default=0, description="Number of backup assignees")
    primary_agent_slug: Optional[str] = Field(None, description="Legacy: primary agent slug")
    # Polymorphic primary assignee (preferred over primary_agent_slug)
    primary_assignee: Optional[PrimaryAssignee] = Field(None, description="Primary assignee details")
    # Legacy agent details for backward compatibility
    primary_agent: Optional[Dict[str, Any]] = Field(None, description="Legacy: primary agent details")
    status: str  # covered, understaffed, vacant


class CoverageReport(BaseModel):
    """Role coverage report."""
    ecosystem_id: int
    ecosystem_slug: Optional[str] = None
    total_roles: int = 0
    filled_count: int = 0
    roles: List[CoverageEntry] = Field(default_factory=list)
    covered_count: int = 0
    understaffed_count: int
    vacant_count: int
    coverage_percentage: float = 0.0
    fill_percentage: float = 0.0
    timestamp: Optional[datetime] = None


# =============================================================================
# FRONTEND SLOT SCHEMAS
# =============================================================================


class FrontendSlotName(str, Enum):
    """Predefined frontend slot names."""
    HERO = "hero"  # Main featured agent (ecosystem card, banner)
    SUPPORT = "support"  # Primary support/chat contact
    SOCIAL = "social"  # Social/community representative
    ANALYST = "analyst"  # Data/analytics contact
    CREATIVE = "creative"  # Creative/design contact
    GREETER = "greeter"  # Welcome/onboarding agent
    # Custom slots are also supported via string values


class FrontendSlotConfig(BaseModel):
    """Configuration for a frontend slot."""
    visible: bool = Field(default=True, description="Show this slot")
    label: Optional[str] = Field(None, description="Custom label")
    icon: Optional[str] = Field(None, description="Icon hint")
    priority: int = Field(default=0, description="Display order")
    conditions: Dict[str, Any] = Field(default_factory=dict, description="Conditional display rules")


class EcosystemFrontendSlotCreate(BaseModel):
    """Schema for creating a frontend slot configuration."""
    slot_name: str = Field(..., min_length=1, max_length=50, description="Slot identifier")
    role_slug: Optional[str] = Field(None, description="Role that fills this slot")
    agent_id: Optional[int] = Field(None, description="Direct agent override")
    fallback_to_primary: bool = Field(default=True, description="Fall back to ecosystem primary")
    fallback_agent_id: Optional[int] = Field(None, description="Specific fallback agent")
    config: FrontendSlotConfig = Field(default_factory=FrontendSlotConfig)


class EcosystemFrontendSlotUpdate(BaseModel):
    """Schema for updating a frontend slot configuration."""
    role_slug: Optional[str] = None
    agent_id: Optional[int] = None
    fallback_to_primary: Optional[bool] = None
    fallback_agent_id: Optional[int] = None
    config: Optional[FrontendSlotConfig] = None
    is_active: Optional[bool] = None


class EcosystemFrontendSlotResponse(BaseModel):
    """Response schema for EcosystemFrontendSlot."""
    id: int
    ecosystem_id: int
    slot_name: str
    role_slug: Optional[str]
    agent_id: Optional[int]
    fallback_to_primary: bool
    fallback_agent_id: Optional[int]
    config: Dict[str, Any] = Field(default_factory=dict)
    is_active: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class FrontendSlotAgent(BaseModel):
    """Agent resolved for a frontend slot."""
    agent_id: int
    agent_slug: str
    agent_name: str
    agent_email: Optional[str] = None
    avatar_url: Optional[str] = None
    persona: Optional[str] = None
    # Resolution info
    resolved_via: str = Field(..., description="How agent was resolved: direct, role, fallback, primary")
    role_slug: Optional[str] = Field(None, description="Role used for resolution, if any")
    slot_config: Dict[str, Any] = Field(default_factory=dict)


class EcosystemFrontendSlotsResponse(BaseModel):
    """Response with all configured frontend slots for an ecosystem."""
    ecosystem_id: int
    ecosystem_slug: str
    slots: Dict[str, Optional[FrontendSlotAgent]] = Field(
        default_factory=dict,
        description="Map of slot_name to resolved agent (or null if unfilled)"
    )


# =============================================================================
# TEAM SCHEMAS
# =============================================================================


class TeamType(str, Enum):
    """Type of team."""
    TEAM = "team"  # Working group
    DEPARTMENT = "department"  # Organizational unit


class TeamMembershipRole(str, Enum):
    """Role within a team."""
    LEAD = "lead"  # Team leader, receives routed tasks first
    MEMBER = "member"  # Standard team member
    OBSERVER = "observer"  # Read-only access, notifications only


class TeamBase(BaseModel):
    """Base schema for Team."""
    slug: str = Field(..., min_length=1, max_length=100, description="Unique identifier within ecosystem")
    display_name: str = Field(..., min_length=1, max_length=200, description="Display name")
    description: Optional[str] = Field(None, description="Team description")
    team_type: TeamType = Field(default=TeamType.TEAM, description="Team type: team or department")


class TeamCreate(TeamBase):
    """Schema for creating a Team."""
    parent_team_slug: Optional[str] = Field(None, description="Parent team slug for hierarchy")
    authority_config: Dict[str, Any] = Field(default_factory=dict, description="Authority configuration")
    settings: Dict[str, Any] = Field(default_factory=dict, description="Team settings")


class TeamUpdate(BaseModel):
    """Schema for updating a Team."""
    display_name: Optional[str] = Field(None, min_length=1, max_length=200)
    description: Optional[str] = None
    team_type: Optional[TeamType] = None
    parent_team_slug: Optional[str] = None
    authority_config: Optional[Dict[str, Any]] = None
    settings: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None


class TeamMemberResponse(BaseModel):
    """Response schema for a team member."""
    id: int
    team_id: int
    agent_id: Optional[int]
    user_id: Optional[int]
    member_type: str = Field(..., description="'agent' or 'user'")
    member_name: Optional[str]
    member_slug: Optional[str]
    membership_role: str
    is_active: bool
    joined_at: datetime

    class Config:
        from_attributes = True


class TeamResponse(TeamBase):
    """Response schema for Team."""
    id: int
    ecosystem_id: int
    parent_team_id: Optional[int]
    parent_team_slug: Optional[str] = None
    authority_config: Dict[str, Any] = Field(default_factory=dict)
    settings: Dict[str, Any] = Field(default_factory=dict)
    is_active: bool
    member_count: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class TeamWithMembersResponse(TeamResponse):
    """Response schema for Team with full member list."""
    members: List[TeamMemberResponse] = Field(default_factory=list)
    lead: Optional[TeamMemberResponse] = None


class TeamMembershipCreate(BaseModel):
    """Schema for adding a member to a team."""
    agent_slug: Optional[str] = Field(None, description="Agent slug (mutually exclusive with user_email)")
    user_email: Optional[str] = Field(None, description="User email (mutually exclusive with agent_slug)")
    membership_role: TeamMembershipRole = Field(default=TeamMembershipRole.MEMBER)


class TeamMembershipUpdate(BaseModel):
    """Schema for updating a team membership."""
    membership_role: Optional[TeamMembershipRole] = None
    is_active: Optional[bool] = None


class TeamHierarchyNode(BaseModel):
    """Node in the team hierarchy tree."""
    id: int
    slug: str
    display_name: str
    team_type: str
    member_count: int
    lead_agent_slug: Optional[str] = None
    children: List["TeamHierarchyNode"] = Field(default_factory=list)


class TeamHierarchy(BaseModel):
    """Full team hierarchy for an ecosystem."""
    ecosystem_id: int
    ecosystem_slug: str
    teams: List[TeamHierarchyNode] = Field(default_factory=list)
    total_teams: int
    total_departments: int


class TeamRoutingRequest(BaseModel):
    """Request schema for routing a task to a team."""
    team_slug: str = Field(..., description="Target team slug")
    task_description: str = Field(..., min_length=1, description="Description of the task")
    routing_mode: RoutingMode = Field(default=RoutingMode.PRIORITY, description="How to select the target agent")


class TeamRoutingResult(BaseModel):
    """Result of routing a task to a team."""
    success: bool
    team_slug: str
    team_display_name: str
    target_agent_id: Optional[int] = None
    target_agent_slug: Optional[str] = None
    target_agent_name: Optional[str] = None
    routing_mode: str
    message: Optional[str] = None


# Allow forward references for recursive models
OrgChartNode.model_rebuild()
TeamHierarchyNode.model_rebuild()
