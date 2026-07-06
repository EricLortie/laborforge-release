# modules/models/campaigns.py
"""
Campaign / Sprint Orchestration Models

Campaigns are time-bounded, multi-phase collaborative agent work containers.
They provide orchestration for marketing campaigns, development sprints,
publishing pipelines, research projects, and other multi-step workflows.

Architecture:
- Campaign: Container with timeline, status, and ownership
- CampaignPhase: Ordered work stages with gates and workflow bindings
- CampaignAgentAssignment: Role-based agent assignments (lead, contributor, reviewer)
- CampaignArtifact: Deliverables produced during phases
- CampaignHandoff: State transfer between phases
- CampaignExecution: Running instance tracking
- CampaignActivity: Audit trail for all changes

Provider pattern: Internal PostgreSQL + future external providers (Linear, Jira, GitHub)
"""

from modules.models.base import (
    Base,
    Column,
    Integer,
    String,
    Boolean,
    Text,
    ForeignKey,
    TIMESTAMP,
    Date,
    func,
    UniqueConstraint,
    Index,
    JSONB,
    relationship,
)


class Campaign(Base):
    """
    Campaign container for time-bounded, multi-phase collaborative work.

    Campaign types:
    - marketing: Marketing campaigns, content calendars
    - sprint: Development sprints, iterations
    - publishing: Content publishing pipelines
    - research: Research projects, investigations
    - custom: User-defined campaign types

    Status lifecycle: draft -> scheduled -> active -> (paused) -> completed/cancelled

    Visibility levels:
    - private: Only creator and assigned agents
    - ecosystem: All ecosystem members
    - public: Discoverable by anyone
    """
    __tablename__ = "campaigns"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "slug", name="uq_campaign_slug_per_ecosystem"),
        Index("ix_campaign_ecosystem_status", "ecosystem_id", "status"),
        Index("ix_campaign_ecosystem_type", "ecosystem_id", "campaign_type"),
        Index("ix_campaign_dates", "start_date", "target_end_date"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Identity
    name = Column(String(255), nullable=False)
    slug = Column(String(100), nullable=False)  # URL-friendly identifier
    description = Column(Text, nullable=True)
    campaign_type = Column(String(20), default="custom", nullable=False)  # marketing, sprint, publishing, research, custom

    # Timeline
    start_date = Column(Date, nullable=True)
    target_end_date = Column(Date, nullable=True)
    actual_end_date = Column(Date, nullable=True)

    # Status
    status = Column(String(20), default="draft", nullable=False, index=True)  # draft, scheduled, active, paused, completed, cancelled

    # Ownership
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    lead_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)  # Primary coordinating agent

    # Configuration
    settings = Column(JSONB, default={}, nullable=False)  # Extensible config: auto_advance, notifications, etc.
    visibility = Column(String(20), default="ecosystem", nullable=False)  # private, ecosystem, public

    # Sync (for external providers)
    sync_status = Column(String(20), default="local_only", nullable=False)  # local_only, syncing, synced, conflict
    external_id = Column(String(255), nullable=True)  # ID from Linear/Jira/GitHub
    external_provider = Column(String(50), nullable=True)  # linear, jira, github, asana
    last_synced_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    lead_agent = relationship("Agent", foreign_keys=[lead_agent_id])
    phases = relationship("CampaignPhase", back_populates="campaign", cascade="all, delete-orphan", order_by="CampaignPhase.sequence_order")
    agent_assignments = relationship("CampaignAgentAssignment", back_populates="campaign", cascade="all, delete-orphan")
    artifacts = relationship("CampaignArtifact", back_populates="campaign", cascade="all, delete-orphan")
    executions = relationship("CampaignExecution", back_populates="campaign", cascade="all, delete-orphan")
    activities = relationship("CampaignActivity", back_populates="campaign", cascade="all, delete-orphan")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "name": self.name,
            "slug": self.slug,
            "description": self.description,
            "campaign_type": self.campaign_type,
            "start_date": self.start_date.isoformat() if self.start_date else None,
            "target_end_date": self.target_end_date.isoformat() if self.target_end_date else None,
            "actual_end_date": self.actual_end_date.isoformat() if self.actual_end_date else None,
            "status": self.status,
            "created_by_user_id": self.created_by_user_id,
            "lead_agent_id": self.lead_agent_id,
            "settings": self.settings,
            "visibility": self.visibility,
            "sync_status": self.sync_status,
            "external_id": self.external_id,
            "external_provider": self.external_provider,
            "phase_count": len(self.phases) if self.phases else 0,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<Campaign(id={self.id}, name='{self.name}', status='{self.status}')>"


class CampaignPhase(Base):
    """
    Ordered work stages within a campaign.

    Each phase can optionally bind to:
    - A LangGraph workflow for automated execution
    - An internal project for issue tracking
    - Gate conditions for phase transitions

    Status lifecycle: pending -> (blocked) -> in_progress -> review -> completed/skipped

    Gate types:
    - manual: Requires explicit user action to advance
    - auto_on_complete: Advances when all work items complete
    - approval_required: Requires approval from specified users/agents
    - scheduled: Advances at a scheduled time
    """
    __tablename__ = "campaign_phases"
    __table_args__ = (
        UniqueConstraint("campaign_id", "sequence_order", name="uq_phase_campaign_order"),
        Index("ix_phase_campaign_status", "campaign_id", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    campaign_id = Column(Integer, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True)

    # Identity
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    sequence_order = Column(Integer, nullable=False)  # 1, 2, 3... for ordering

    # Timeline
    planned_start_date = Column(Date, nullable=True)
    planned_end_date = Column(Date, nullable=True)
    actual_start_date = Column(Date, nullable=True)
    actual_end_date = Column(Date, nullable=True)

    # Status
    status = Column(String(20), default="pending", nullable=False)  # pending, blocked, in_progress, review, completed, skipped

    # Gate conditions (for phase transitions)
    gate_type = Column(String(20), default="manual", nullable=False)  # manual, auto_on_complete, approval_required, scheduled
    gate_config = Column(JSONB, default={}, nullable=False)  # { approval_required_from: [...], auto_advance_when: {...}, scheduled_at: ... }

    # Workflow binding (optional)
    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="SET NULL"), nullable=True)
    workflow_input_template = Column(JSONB, default={}, nullable=False)  # Template for workflow input_state

    # Project binding (optional)
    project_id = Column(Integer, ForeignKey("internal_projects.id", ondelete="SET NULL"), nullable=True)

    # Sync (for external providers)
    external_id = Column(String(255), nullable=True)
    external_provider = Column(String(50), nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    campaign = relationship("Campaign", back_populates="phases")
    workflow = relationship("LangGraphWorkflow", foreign_keys=[workflow_id])
    project = relationship("InternalProject", foreign_keys=[project_id])
    agent_assignments = relationship("CampaignAgentAssignment", back_populates="phase", cascade="all, delete-orphan")
    artifacts = relationship("CampaignArtifact", back_populates="phase", cascade="all, delete-orphan")
    handoff_outputs = relationship("CampaignHandoff", back_populates="source_phase", foreign_keys="CampaignHandoff.source_phase_id")
    handoff_inputs = relationship("CampaignHandoff", back_populates="target_phase", foreign_keys="CampaignHandoff.target_phase_id")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "campaign_id": self.campaign_id,
            "name": self.name,
            "description": self.description,
            "sequence_order": self.sequence_order,
            "planned_start_date": self.planned_start_date.isoformat() if self.planned_start_date else None,
            "planned_end_date": self.planned_end_date.isoformat() if self.planned_end_date else None,
            "actual_start_date": self.actual_start_date.isoformat() if self.actual_start_date else None,
            "actual_end_date": self.actual_end_date.isoformat() if self.actual_end_date else None,
            "status": self.status,
            "gate_type": self.gate_type,
            "gate_config": self.gate_config,
            "workflow_id": self.workflow_id,
            "project_id": self.project_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<CampaignPhase(id={self.id}, name='{self.name}', order={self.sequence_order})>"


class CampaignAgentAssignment(Base):
    """
    Agent assignments to campaigns and phases.

    Roles:
    - lead: Primary coordinating agent for the campaign/phase
    - contributor: Active participant producing work
    - reviewer: Reviews and approves work products
    - observer: Read-only access for monitoring

    Assignments can be at campaign level (phase_id=NULL) or phase level.
    """
    __tablename__ = "campaign_agent_assignments"
    __table_args__ = (
        UniqueConstraint("campaign_id", "phase_id", "agent_id", name="uq_campaign_agent_assignment"),
        Index("ix_assignment_campaign", "campaign_id"),
        Index("ix_assignment_agent", "agent_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    campaign_id = Column(Integer, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    phase_id = Column(Integer, ForeignKey("campaign_phases.id", ondelete="CASCADE"), nullable=True)  # NULL = campaign-level
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)

    # Role
    role = Column(String(20), default="contributor", nullable=False)  # lead, contributor, reviewer, observer

    # Permissions
    can_create_artifacts = Column(Boolean, default=True, nullable=False)
    can_complete_phase = Column(Boolean, default=False, nullable=False)
    can_trigger_workflows = Column(Boolean, default=True, nullable=False)

    # Scheduling (for periodic check-ins)
    checkin_enabled = Column(Boolean, default=False, nullable=False)
    checkin_interval_hours = Column(Integer, default=24, nullable=False)
    last_checkin_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Metadata
    assigned_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    assignment_notes = Column(Text, nullable=True)

    # Timestamps
    assigned_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    campaign = relationship("Campaign", back_populates="agent_assignments")
    phase = relationship("CampaignPhase", back_populates="agent_assignments")
    agent = relationship("Agent", foreign_keys=[agent_id])
    assigned_by = relationship("User", foreign_keys=[assigned_by_user_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "campaign_id": self.campaign_id,
            "phase_id": self.phase_id,
            "agent_id": self.agent_id,
            "role": self.role,
            "can_create_artifacts": self.can_create_artifacts,
            "can_complete_phase": self.can_complete_phase,
            "can_trigger_workflows": self.can_trigger_workflows,
            "checkin_enabled": self.checkin_enabled,
            "checkin_interval_hours": self.checkin_interval_hours,
            "assigned_at": self.assigned_at.isoformat() if self.assigned_at else None,
        }

    def __repr__(self):
        return f"<CampaignAgentAssignment(campaign={self.campaign_id}, agent={self.agent_id}, role='{self.role}')>"


class CampaignArtifact(Base):
    """
    Deliverables produced during campaign execution.

    Artifact types:
    - document: Written documents, reports, specs
    - code: Code files, scripts, configurations
    - dataset: Data files, exports, analyses
    - media: Images, videos, audio files
    - report: Generated reports and summaries
    - other: Miscellaneous artifacts

    Artifacts can reference internal content (content_id) or external resources (resource_url).
    """
    __tablename__ = "campaign_artifacts"
    __table_args__ = (
        Index("ix_artifact_campaign", "campaign_id"),
        Index("ix_artifact_phase", "phase_id"),
        Index("ix_artifact_type", "artifact_type"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    campaign_id = Column(Integer, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    phase_id = Column(Integer, ForeignKey("campaign_phases.id", ondelete="SET NULL"), nullable=True)

    # Identity
    name = Column(String(255), nullable=False)
    artifact_type = Column(String(20), default="document", nullable=False)  # document, code, dataset, media, report, other
    description = Column(Text, nullable=True)

    # Content reference (one of these should be set)
    content_id = Column(Integer, ForeignKey("content.id", ondelete="SET NULL"), nullable=True)  # Internal content
    resource_url = Column(String(2048), nullable=True)  # External resource URL
    artifact_metadata = Column(JSONB, default={}, nullable=False)  # Additional metadata: file_size, mime_type, etc.

    # Status
    status = Column(String(20), default="in_progress", nullable=False)  # planned, in_progress, review, approved, rejected

    # Ownership
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    campaign = relationship("Campaign", back_populates="artifacts")
    phase = relationship("CampaignPhase", back_populates="artifacts")
    content = relationship("Content", foreign_keys=[content_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "campaign_id": self.campaign_id,
            "phase_id": self.phase_id,
            "name": self.name,
            "artifact_type": self.artifact_type,
            "description": self.description,
            "content_id": self.content_id,
            "resource_url": self.resource_url,
            "artifact_metadata": self.artifact_metadata,
            "status": self.status,
            "created_by_user_id": self.created_by_user_id,
            "created_by_agent_id": self.created_by_agent_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<CampaignArtifact(id={self.id}, name='{self.name}', type='{self.artifact_type}')>"


class CampaignHandoff(Base):
    """
    State transfer between campaign phases.

    Captures output from a source phase and makes it available as input
    to the target phase. Used for passing context, data, and decisions
    through the campaign lifecycle.

    Handoff types:
    - automatic: Generated automatically when phase completes
    - manual: Explicitly created by user or agent
    - conditional: Created based on gate conditions
    """
    __tablename__ = "campaign_handoffs"
    __table_args__ = (
        Index("ix_handoff_campaign", "campaign_id"),
        Index("ix_handoff_source", "source_phase_id"),
        Index("ix_handoff_target", "target_phase_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    campaign_id = Column(Integer, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    source_phase_id = Column(Integer, ForeignKey("campaign_phases.id", ondelete="CASCADE"), nullable=False)
    target_phase_id = Column(Integer, ForeignKey("campaign_phases.id", ondelete="CASCADE"), nullable=False)

    # Handoff data
    handoff_data = Column(JSONB, default={}, nullable=False)  # Output from source, input to target
    handoff_type = Column(String(20), default="automatic", nullable=False)  # automatic, manual, conditional

    # Status
    status = Column(String(20), default="pending", nullable=False)  # pending, transferred, failed
    transferred_at = Column(TIMESTAMP(timezone=True), nullable=True)
    error_message = Column(Text, nullable=True)

    # Audit
    notes = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    campaign = relationship("Campaign", foreign_keys=[campaign_id])
    source_phase = relationship("CampaignPhase", back_populates="handoff_outputs", foreign_keys=[source_phase_id])
    target_phase = relationship("CampaignPhase", back_populates="handoff_inputs", foreign_keys=[target_phase_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "campaign_id": self.campaign_id,
            "source_phase_id": self.source_phase_id,
            "target_phase_id": self.target_phase_id,
            "handoff_data": self.handoff_data,
            "handoff_type": self.handoff_type,
            "status": self.status,
            "transferred_at": self.transferred_at.isoformat() if self.transferred_at else None,
            "notes": self.notes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f"<CampaignHandoff(id={self.id}, {self.source_phase_id}->{self.target_phase_id}, status='{self.status}')>"


class CampaignExecution(Base):
    """
    Running instance of a campaign.

    Tracks the current state of campaign execution including:
    - Current phase being executed
    - Accumulated state across phases
    - Workflow execution references
    - Timing and trigger information

    Status lifecycle: pending -> running -> (paused) -> completed/failed/cancelled
    """
    __tablename__ = "campaign_executions"
    __table_args__ = (
        Index("ix_execution_campaign", "campaign_id"),
        Index("ix_execution_status", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    campaign_id = Column(Integer, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True)

    # Status
    status = Column(String(20), default="pending", nullable=False)  # pending, running, paused, completed, failed, cancelled
    current_phase_id = Column(Integer, ForeignKey("campaign_phases.id", ondelete="SET NULL"), nullable=True)

    # Timeline
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    paused_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # State
    execution_state = Column(JSONB, default={}, nullable=False)  # Accumulated state across phases
    error_message = Column(Text, nullable=True)

    # Trigger
    triggered_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    triggered_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    trigger_type = Column(String(20), default="manual", nullable=False)  # manual, scheduled, event

    # Workflow tracking
    workflow_executions = Column(JSONB, default=[], nullable=False)  # [{phase_id, workflow_execution_id, status}]

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    campaign = relationship("Campaign", back_populates="executions")
    current_phase = relationship("CampaignPhase", foreign_keys=[current_phase_id])
    triggered_by_user = relationship("User", foreign_keys=[triggered_by_user_id])
    triggered_by_agent = relationship("Agent", foreign_keys=[triggered_by_agent_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "campaign_id": self.campaign_id,
            "status": self.status,
            "current_phase_id": self.current_phase_id,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "paused_at": self.paused_at.isoformat() if self.paused_at else None,
            "execution_state": self.execution_state,
            "trigger_type": self.trigger_type,
            "workflow_executions": self.workflow_executions,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<CampaignExecution(id={self.id}, campaign={self.campaign_id}, status='{self.status}')>"


class CampaignActivity(Base):
    """
    Audit trail for campaign changes and events.

    Records all significant activities including:
    - Status changes (phase started, completed, etc.)
    - Field updates (name, description, dates)
    - Artifact creation and updates
    - Agent assignments and removals
    - Execution events
    """
    __tablename__ = "campaign_activities"
    __table_args__ = (
        Index("ix_activity_campaign", "campaign_id"),
        Index("ix_activity_phase", "phase_id"),
        Index("ix_activity_type", "activity_type"),
        Index("ix_activity_created", "created_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    campaign_id = Column(Integer, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    phase_id = Column(Integer, ForeignKey("campaign_phases.id", ondelete="SET NULL"), nullable=True)
    execution_id = Column(Integer, ForeignKey("campaign_executions.id", ondelete="SET NULL"), nullable=True)

    # Activity details
    activity_type = Column(String(50), nullable=False)  # phase_started, phase_completed, artifact_created, status_changed, etc.
    field_name = Column(String(100), nullable=True)  # For field updates
    old_value = Column(Text, nullable=True)
    new_value = Column(Text, nullable=True)
    activity_metadata = Column(JSONB, default={}, nullable=False)  # Additional context

    # Actor
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Timestamp
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    campaign = relationship("Campaign", back_populates="activities")
    phase = relationship("CampaignPhase", foreign_keys=[phase_id])
    execution = relationship("CampaignExecution", foreign_keys=[execution_id])
    actor_user = relationship("User", foreign_keys=[actor_user_id])
    actor_agent = relationship("Agent", foreign_keys=[actor_agent_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "campaign_id": self.campaign_id,
            "phase_id": self.phase_id,
            "execution_id": self.execution_id,
            "activity_type": self.activity_type,
            "field_name": self.field_name,
            "old_value": self.old_value,
            "new_value": self.new_value,
            "activity_metadata": self.activity_metadata,
            "actor_user_id": self.actor_user_id,
            "actor_agent_id": self.actor_agent_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f"<CampaignActivity(id={self.id}, type='{self.activity_type}')>"


# Export all models
__all__ = [
    "Campaign",
    "CampaignPhase",
    "CampaignAgentAssignment",
    "CampaignArtifact",
    "CampaignHandoff",
    "CampaignExecution",
    "CampaignActivity",
]
