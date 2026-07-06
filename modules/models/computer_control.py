# modules/models/computer_control.py
"""
Computer Control Models

Models for remote computer control functionality:
- ComputerControlSession: Active sessions where CLI clients are connected
- ComputerControlAction: Audit log of all computer control actions
- ComputerControlGuardVerdict: Guard agent verdicts for actions
- ComputerControlSessionStats: Real-time session statistics
- ComputerControlIncident: Security incidents detected during sessions
"""

from sqlalchemy import (
    Column, Integer, String, Text, Boolean, Float,
    ForeignKey, Index, TIMESTAMP, Numeric
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship, backref
from sqlalchemy.sql import func

from modules.models.base import Base


class ComputerControlSession(Base):
    """Active computer control session between agent and CLI client."""
    __tablename__ = "computer_control_sessions"
    __table_args__ = (
        Index("ix_computer_control_sessions_ecosystem_connected", "ecosystem_id", "connected"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), unique=True, nullable=False, index=True)

    # CLI identification
    cli_instance_id = Column(String(64), nullable=True)
    client_name = Column(String(255), nullable=True)
    hostname = Column(String(255), nullable=True)
    os_type = Column(String(50), nullable=True)

    # Display info
    display_width = Column(Integer, nullable=True)
    display_height = Column(Integer, nullable=True)
    scale_factor = Column(Float, default=1.0)

    # Connection state
    connected = Column(Boolean, default=False, nullable=False)
    connected_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_heartbeat = Column(TIMESTAMP(timezone=True), nullable=True)

    # Multi-tenancy
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Permission config
    permission_config = Column(JSONB, default={}, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", backref=backref("computer_control_sessions", lazy="dynamic"))
    user = relationship("User", backref=backref("computer_control_sessions", lazy="dynamic"))

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "session_id": self.session_id,
            "cli_instance_id": self.cli_instance_id,
            "client_name": self.client_name,
            "hostname": self.hostname,
            "os_type": self.os_type,
            "display_width": self.display_width,
            "display_height": self.display_height,
            "scale_factor": self.scale_factor,
            "connected": self.connected,
            "connected_at": self.connected_at.isoformat() if self.connected_at else None,
            "last_heartbeat": self.last_heartbeat.isoformat() if self.last_heartbeat else None,
            "ecosystem_id": self.ecosystem_id,
            "user_id": self.user_id,
            "permission_config": self.permission_config,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f"<ComputerControlSession(id={self.id}, session_id='{self.session_id}', connected={self.connected})>"


class ComputerControlAction(Base):
    """Audit log of all computer control actions."""
    __tablename__ = "computer_control_actions"
    __table_args__ = (
        Index("ix_computer_control_actions_session_requested", "session_id", "requested_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    action_id = Column(String(64), unique=True, nullable=False, index=True)
    session_id = Column(String(64), ForeignKey("computer_control_sessions.session_id", ondelete="CASCADE"), nullable=False)

    # Action details
    action_type = Column(String(50), nullable=False)
    action_params = Column(JSONB, default={}, nullable=False)

    # Execution context
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)

    # Result
    status = Column(String(20), default="pending", nullable=False)
    result = Column(JSONB, default={}, nullable=False)
    error_message = Column(Text, nullable=True)

    # Timing
    requested_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    approved_at = Column(TIMESTAMP(timezone=True), nullable=True)
    executed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)

    # Screenshot references
    screenshot_before_key = Column(String(512), nullable=True)
    screenshot_after_key = Column(String(512), nullable=True)

    # Relationships
    session = relationship("ComputerControlSession", backref=backref("actions", lazy="dynamic"))
    agent = relationship("Agent", foreign_keys=[agent_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "action_id": self.action_id,
            "session_id": self.session_id,
            "action_type": self.action_type,
            "action_params": self.action_params,
            "agent_id": self.agent_id,
            "conversation_id": self.conversation_id,
            "status": self.status,
            "result": self.result,
            "error_message": self.error_message,
            "requested_at": self.requested_at.isoformat() if self.requested_at else None,
            "approved_at": self.approved_at.isoformat() if self.approved_at else None,
            "executed_at": self.executed_at.isoformat() if self.executed_at else None,
            "duration_ms": self.duration_ms,
        }

    def __repr__(self):
        return f"<ComputerControlAction(id={self.id}, action_id='{self.action_id}', type='{self.action_type}', status='{self.status}')>"


class ComputerControlGuardVerdict(Base):
    """
    Guard agent verdicts for computer control actions.
    """
    __tablename__ = "computer_control_guard_verdicts"
    __table_args__ = (
        Index("ix_cc_guard_verdicts_action", "action_id"),
        Index("ix_cc_guard_verdicts_session", "session_id"),
        Index("ix_cc_guard_verdicts_verdict", "verdict"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    action_id = Column(String(64), ForeignKey("computer_control_actions.action_id", ondelete="CASCADE"), nullable=False)
    session_id = Column(String(64), nullable=False, index=True)
    guard_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Verdict
    verdict = Column(String(30), nullable=False)
    confidence = Column(Numeric(4, 3), nullable=False, default=1.0)
    reason = Column(Text, nullable=True)
    analysis_details = Column(JSONB, default={}, nullable=False)

    # Risk classification
    risk_score = Column(Numeric(5, 2), nullable=True)
    risk_tier = Column(String(30), nullable=True)
    risk_factors = Column(JSONB, default={}, nullable=False)

    # Timing
    analysis_started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    analysis_completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    analysis_duration_ms = Column(Integer, nullable=True)

    # Response action
    response_action = Column(String(50), nullable=True)
    response_executed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    action = relationship("ComputerControlAction", foreign_keys=[action_id],
                          primaryjoin="ComputerControlGuardVerdict.action_id == ComputerControlAction.action_id")
    guard_agent = relationship("Agent", foreign_keys=[guard_agent_id])

    def __repr__(self):
        return f"<ComputerControlGuardVerdict(id={self.id}, action_id='{self.action_id}', verdict='{self.verdict}')>"


class ComputerControlSessionStats(Base):
    """
    Real-time statistics for computer control sessions.
    """
    __tablename__ = "computer_control_session_stats"
    __table_args__ = (
        Index("ix_cc_session_stats_ecosystem", "ecosystem_id"),
        Index("ix_cc_session_stats_agent", "agent_id"),
        {"extend_existing": True},
    )

    session_id = Column(String(64), ForeignKey("computer_control_sessions.session_id", ondelete="CASCADE"),
                        primary_key=True, nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Action counters
    total_actions = Column(Integer, default=0, nullable=False)
    screenshots_taken = Column(Integer, default=0, nullable=False)
    clicks_performed = Column(Integer, default=0, nullable=False)
    keystrokes_typed = Column(Integer, default=0, nullable=False)
    scrolls_performed = Column(Integer, default=0, nullable=False)

    # Risk tracking
    cumulative_risk_score = Column(Numeric(10, 2), default=0, nullable=False)
    peak_risk_score = Column(Numeric(5, 2), default=0, nullable=False)
    actions_auto_approved = Column(Integer, default=0, nullable=False)
    actions_guard_reviewed = Column(Integer, default=0, nullable=False)
    actions_flagged = Column(Integer, default=0, nullable=False)
    actions_blocked = Column(Integer, default=0, nullable=False)
    actions_human_approved = Column(Integer, default=0, nullable=False)

    # Timing
    session_started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_action_at = Column(TIMESTAMP(timezone=True), nullable=True)
    session_ended_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Patterns
    common_targets = Column(JSONB, default=[], nullable=False)
    action_velocity_avg = Column(Numeric(5, 2), nullable=True)
    behavioral_baseline_id = Column(String(64), nullable=True)

    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    session = relationship("ComputerControlSession", foreign_keys=[session_id],
                           primaryjoin="ComputerControlSessionStats.session_id == ComputerControlSession.session_id")
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])

    def __repr__(self):
        return f"<ComputerControlSessionStats(session_id='{self.session_id}', actions={self.total_actions})>"


class ComputerControlIncident(Base):
    """
    Security incidents detected during computer control sessions.
    """
    __tablename__ = "computer_control_incidents"
    __table_args__ = (
        Index("ix_cc_incidents_session", "session_id"),
        Index("ix_cc_incidents_ecosystem", "ecosystem_id"),
        Index("ix_cc_incidents_severity", "severity"),
        Index("ix_cc_incidents_status", "response_status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    incident_id = Column(String(64), unique=True, nullable=False, index=True)

    session_id = Column(String(64), ForeignKey("computer_control_sessions.session_id", ondelete="SET NULL"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    detecting_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Incident details
    severity = Column(String(20), nullable=False)
    incident_type = Column(String(50), nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=False)

    # Evidence
    related_action_ids = Column(JSONB, default=[], nullable=False)
    evidence_summary = Column(JSONB, default={}, nullable=False)
    risk_score_at_detection = Column(Numeric(5, 2), nullable=True)

    # Response
    response_status = Column(String(30), default="open", nullable=False)
    response_actions = Column(JSONB, default=[], nullable=False)
    resolved_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    resolved_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolved_at = Column(TIMESTAMP(timezone=True), nullable=True)
    resolution_notes = Column(Text, nullable=True)

    # Auto-response
    session_halted = Column(Boolean, default=False, nullable=False)
    user_notified = Column(Boolean, default=False, nullable=False)
    escalated_to_human = Column(Boolean, default=False, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    session = relationship("ComputerControlSession", foreign_keys=[session_id],
                           primaryjoin="ComputerControlIncident.session_id == ComputerControlSession.session_id")
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    detecting_agent = relationship("Agent", foreign_keys=[detecting_agent_id])
    resolved_by_agent = relationship("Agent", foreign_keys=[resolved_by_agent_id])
    resolved_by_user = relationship("User", foreign_keys=[resolved_by_user_id])

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "incident_id": self.incident_id,
            "session_id": self.session_id,
            "ecosystem_id": self.ecosystem_id,
            "severity": self.severity,
            "incident_type": self.incident_type,
            "title": self.title,
            "description": self.description,
            "related_action_ids": self.related_action_ids,
            "response_status": self.response_status,
            "session_halted": self.session_halted,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
        }

    def __repr__(self):
        return f"<ComputerControlIncident(id={self.id}, incident_id='{self.incident_id}', type='{self.incident_type}', severity='{self.severity}')>"
