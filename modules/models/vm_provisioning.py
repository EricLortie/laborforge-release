# modules/models/vm_provisioning.py
"""
VM Provisioning Models

Models for virtual machine provisioning and management:
- VMInstance: Tracks provisioned VMs across providers (local, docker, GCP, AWS)
- VMBootstrapToken: One-time tokens for VM bootstrap and platform connection
- VMQuotaUsage: Monthly quota tracking per ecosystem and agent
- VMProvisioningApproval: Approval requests for over-quota or cloud VMs
- VMTemplateUsage: Individual VM template usage events
- VMTemplateAnalytics: Aggregated analytics for VM templates
"""

from sqlalchemy import (
    Column, Integer, String, Text, Boolean, Date,
    ForeignKey, Index, UniqueConstraint, TIMESTAMP, Numeric
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from modules.models.base import Base


class VMInstance(Base):
    """
    Tracks provisioned VM instances across all providers.

    Lifecycle: provisioning -> ready -> running -> stopped -> terminated
    """
    __tablename__ = "vm_instances"
    __table_args__ = (
        Index("ix_vm_instances_ecosystem", "ecosystem_id"),
        Index("ix_vm_instances_ecosystem_status", "ecosystem_id", "status"),
        UniqueConstraint("instance_id", name="uq_vm_instance_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    instance_id = Column(String(128), nullable=False, index=True)

    # Identity
    name = Column(String(255), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    requested_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    requested_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Provider and spec
    provider = Column(String(50), nullable=False)
    template_id = Column(String(100), nullable=True)
    cpus = Column(Integer, default=2, nullable=False)
    memory_gb = Column(Integer, default=4, nullable=False)
    disk_gb = Column(Integer, default=20, nullable=False)
    gpu_type = Column(String(50), nullable=True)
    gpu_count = Column(Integer, default=0, nullable=False)
    region = Column(String(50), nullable=True)
    base_image = Column(String(255), nullable=True)

    # Networking
    public_ip = Column(String(45), nullable=True)
    private_ip = Column(String(45), nullable=True)

    # Status
    status = Column(String(30), default="provisioning", nullable=False)
    error_message = Column(Text, nullable=True)

    # Computer control integration
    control_session_id = Column(String(64), nullable=True, index=True)
    control_mode = Column(String(30), default="supervised", nullable=False)
    allowed_agents = Column(JSONB, default=[], nullable=False)
    allowed_actions = Column(JSONB, default=[], nullable=False)

    # Lifecycle
    max_lifetime_seconds = Column(Integer, nullable=True)
    idle_timeout_seconds = Column(Integer, nullable=True)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_activity_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Cost tracking
    hourly_cost_usd = Column(Numeric(10, 4), default=0, nullable=False)
    total_cost_usd = Column(Numeric(10, 2), default=0, nullable=False)
    max_cost_usd = Column(Numeric(10, 2), nullable=True)

    # Metadata
    labels = Column(JSONB, default={}, nullable=False)
    provider_metadata = Column(JSONB, default={}, nullable=False)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    ready_at = Column(TIMESTAMP(timezone=True), nullable=True)
    terminated_at = Column(TIMESTAMP(timezone=True), nullable=True)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    requested_by_agent = relationship("Agent", foreign_keys=[requested_by_agent_id])
    requested_by_user = relationship("User", foreign_keys=[requested_by_user_id])

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "instance_id": self.instance_id,
            "name": self.name,
            "ecosystem_id": self.ecosystem_id,
            "provider": self.provider,
            "template_id": self.template_id,
            "cpus": self.cpus,
            "memory_gb": self.memory_gb,
            "disk_gb": self.disk_gb,
            "gpu_type": self.gpu_type,
            "status": self.status,
            "public_ip": self.public_ip,
            "private_ip": self.private_ip,
            "control_session_id": self.control_session_id,
            "control_mode": self.control_mode,
            "hourly_cost_usd": float(self.hourly_cost_usd) if self.hourly_cost_usd else 0,
            "total_cost_usd": float(self.total_cost_usd) if self.total_cost_usd else 0,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "ready_at": self.ready_at.isoformat() if self.ready_at else None,
        }

    def __repr__(self):
        return f"<VMInstance(id={self.id}, name='{self.name}', provider='{self.provider}', status='{self.status}')>"


class VMBootstrapToken(Base):
    """
    One-time tokens for VM bootstrap and platform connection.
    """
    __tablename__ = "vm_bootstrap_tokens"
    __table_args__ = (
        Index("ix_vm_bootstrap_tokens_ecosystem", "ecosystem_id"),
        Index("ix_vm_bootstrap_tokens_expires", "expires_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    token_id = Column(String(64), unique=True, nullable=False, index=True)
    token_hash = Column(String(128), nullable=False)

    # Context
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    vm_instance_id = Column(Integer, ForeignKey("vm_instances.id", ondelete="CASCADE"), nullable=True)
    requested_by = Column(String(255), nullable=False)

    # Permissions
    control_mode = Column(String(30), default="supervised", nullable=False)
    allowed_agents = Column(JSONB, default=[], nullable=False)
    allowed_actions = Column(JSONB, default=[], nullable=False)

    # Lifecycle
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    consumed = Column(Boolean, default=False, nullable=False)
    consumed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    consumed_by_ip = Column(String(45), nullable=True)

    # Extra data
    extra_data = Column(JSONB, default={}, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    vm_instance = relationship("VMInstance", foreign_keys=[vm_instance_id])

    def __repr__(self):
        return f"<VMBootstrapToken(id={self.id}, token_id='{self.token_id}', consumed={self.consumed})>"


class VMQuotaUsage(Base):
    """
    Tracks VM quota usage per ecosystem and agent.
    """
    __tablename__ = "vm_quota_usage"
    __table_args__ = (
        Index("ix_vm_quota_usage_ecosystem_period", "ecosystem_id", "period_start"),
        UniqueConstraint("ecosystem_id", "agent_id", "period_start", name="uq_vm_quota_usage"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True)

    # Period tracking
    period_start = Column(Date, nullable=False)
    period_end = Column(Date, nullable=False)

    # Usage counters
    vms_provisioned = Column(Integer, default=0, nullable=False)
    vm_hours_used = Column(Numeric(10, 2), default=0, nullable=False)
    cost_incurred_usd = Column(Numeric(10, 2), default=0, nullable=False)
    gpu_hours_used = Column(Numeric(10, 2), default=0, nullable=False)

    # Peak tracking
    peak_concurrent_vms = Column(Integer, default=0, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])

    def __repr__(self):
        return f"<VMQuotaUsage(ecosystem_id={self.ecosystem_id}, period={self.period_start}, hours={self.vm_hours_used})>"


class VMProvisioningApproval(Base):
    """
    Approval requests for VM provisioning.
    """
    __tablename__ = "vm_provisioning_approvals"
    __table_args__ = (
        Index("ix_vm_approvals_ecosystem", "ecosystem_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    approval_id = Column(String(64), unique=True, nullable=False, index=True)

    # Request details
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    requested_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    requested_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Provision config
    provision_config = Column(JSONB, nullable=False)

    # Why approval is needed
    approval_reason = Column(String(50), nullable=False)
    quota_details = Column(JSONB, nullable=True)

    # Status
    status = Column(String(30), default="pending", nullable=False)
    decided_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(TIMESTAMP(timezone=True), nullable=True)
    decision_note = Column(Text, nullable=True)

    # Result
    vm_instance_id = Column(Integer, ForeignKey("vm_instances.id", ondelete="SET NULL"), nullable=True)

    # Expiry
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    requested_by_agent = relationship("Agent", foreign_keys=[requested_by_agent_id])
    requested_by_user = relationship("User", foreign_keys=[requested_by_user_id])
    decided_by_user = relationship("User", foreign_keys=[decided_by_user_id])
    vm_instance = relationship("VMInstance", foreign_keys=[vm_instance_id])

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "approval_id": self.approval_id,
            "ecosystem_id": self.ecosystem_id,
            "provision_config": self.provision_config,
            "approval_reason": self.approval_reason,
            "status": self.status,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "decided_at": self.decided_at.isoformat() if self.decided_at else None,
        }

    def __repr__(self):
        return f"<VMProvisioningApproval(id={self.id}, approval_id='{self.approval_id}', status='{self.status}')>"


class VMTemplateUsage(Base):
    """
    Tracks individual VM template usage events for analytics.
    """
    __tablename__ = "vm_template_usage"
    __table_args__ = (
        Index("ix_vm_template_usage_template", "template_id"),
        Index("ix_vm_template_usage_ecosystem", "ecosystem_id"),
        Index("ix_vm_template_usage_category", "category"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # What was provisioned
    template_id = Column(String(64), nullable=True)
    category = Column(String(32), nullable=True)
    provider = Column(String(32), nullable=False)

    # Custom spec tracking
    custom_spec = Column(JSONB, nullable=True)

    # Who requested it
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    vm_instance_id = Column(Integer, ForeignKey("vm_instances.id", ondelete="SET NULL"), nullable=True)

    # Outcome tracking
    status = Column(String(32), nullable=False)
    error_message = Column(Text, nullable=True)

    # Timing metrics
    provision_duration_ms = Column(Integer, nullable=True)
    ready_duration_ms = Column(Integer, nullable=True)
    total_runtime_seconds = Column(Integer, nullable=True)

    # Resource usage
    cpu_seconds_used = Column(Numeric(12, 2), nullable=True)
    memory_gb_seconds_used = Column(Numeric(12, 2), nullable=True)
    actions_executed = Column(Integer, default=0, nullable=False)

    # Value metrics
    purpose = Column(Text, nullable=True)
    task_completed = Column(Boolean, nullable=True)
    agent_satisfaction = Column(Integer, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    terminated_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    vm_instance = relationship("VMInstance", foreign_keys=[vm_instance_id])

    def __repr__(self):
        return f"<VMTemplateUsage(id={self.id}, template='{self.template_id}', status='{self.status}')>"


class VMTemplateAnalytics(Base):
    """
    Aggregated analytics for VM templates.
    """
    __tablename__ = "vm_template_analytics"
    __table_args__ = (
        UniqueConstraint("template_id", "period_start", "ecosystem_id", name="uq_vm_template_analytics"),
        Index("ix_vm_template_analytics_template", "template_id"),
        Index("ix_vm_template_analytics_period", "period_start"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Scope
    template_id = Column(String(64), nullable=False)
    category = Column(String(32), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True)

    # Period
    period_start = Column(Date, nullable=False)
    period_end = Column(Date, nullable=False)

    # Usage counts
    total_provisions = Column(Integer, default=0, nullable=False)
    successful_provisions = Column(Integer, default=0, nullable=False)
    failed_provisions = Column(Integer, default=0, nullable=False)
    unique_agents = Column(Integer, default=0, nullable=False)

    # Timing metrics
    avg_provision_duration_ms = Column(Integer, nullable=True)
    avg_runtime_seconds = Column(Integer, nullable=True)
    total_runtime_seconds = Column(Integer, default=0, nullable=False)

    # Resource consumption
    total_cpu_seconds = Column(Numeric(14, 2), default=0, nullable=False)
    total_memory_gb_seconds = Column(Numeric(14, 2), default=0, nullable=False)
    total_actions_executed = Column(Integer, default=0, nullable=False)

    # Success metrics
    success_rate = Column(Numeric(5, 4), nullable=True)
    task_completion_rate = Column(Numeric(5, 4), nullable=True)
    avg_satisfaction = Column(Numeric(3, 2), nullable=True)

    # Value assessment
    value_score = Column(Numeric(5, 2), nullable=True)
    trending = Column(String(16), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def __repr__(self):
        return f"<VMTemplateAnalytics(template='{self.template_id}', period={self.period_start}, provisions={self.total_provisions})>"
