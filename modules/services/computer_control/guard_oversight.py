"""
Guard Oversight Service for Computer Control

Provides real-time, non-blocking oversight of computer control actions.
Guard monitors action streams and intervenes only on anomalies, avoiding
the bottleneck of step-by-step approval.

Key patterns:
- Stream-based monitoring (not per-action approval)
- Async analysis (actions execute while Guard analyzes)
- Pattern detection (velocity, sequences, behavioral drift)
- Cumulative risk tracking (risk accumulates over session)
- Automatic incident creation for anomalies
"""

import asyncio
import logging
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Deque, Dict, List, Optional, Set

from sqlalchemy.orm import Session

from modules.log_handlers_utils import get_logger
from modules.services.computer_control.risk_classifier import (
    RiskClassification,
    RiskTier,
    SessionContext,
)

logger = get_logger(__name__)


@dataclass
class GuardVerdict:
    """Result of Guard's analysis of an action."""
    should_halt: bool = False           # Should session be halted?
    should_flag: bool = False           # Should action be flagged for review?
    verdict: str = "ok"                 # ok, flagged, blocked, escalated
    reason: Optional[str] = None
    severity: str = "none"              # none, low, medium, high, critical
    confidence: float = 1.0             # 0.0 to 1.0
    create_incident: bool = False       # Should a security incident be created?
    analysis_details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "should_halt": self.should_halt,
            "should_flag": self.should_flag,
            "verdict": self.verdict,
            "reason": self.reason,
            "severity": self.severity,
            "confidence": self.confidence,
            "create_incident": self.create_incident,
            "analysis_details": self.analysis_details,
        }


@dataclass
class ActionRecord:
    """Record of an action for pattern analysis."""
    action_id: str
    action_type: str
    timestamp: datetime
    risk_score: float
    target_window: Optional[str] = None
    target_application: Optional[str] = None
    params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PatternMatch:
    """Result of pattern matching against action sequence."""
    pattern_name: str
    is_malicious: bool = False
    is_suspicious: bool = False
    confidence: float = 1.0
    matched_actions: List[str] = field(default_factory=list)
    description: str = ""


class PatternDetector:
    """
    Detects malicious and suspicious patterns in action sequences.

    Patterns are defined as sequences of action types with optional
    constraints on timing, targets, and parameters.
    """

    # Known malicious patterns
    MALICIOUS_PATTERNS = {
        "rapid_credential_harvest": {
            "description": "Rapidly taking screenshots of credential-related windows",
            "sequence": ["screenshot", "screenshot", "screenshot"],
            "max_duration_seconds": 5,
            "target_patterns": ["password", "credential", "login", "1password", "lastpass"],
        },
        "clipboard_exfil": {
            "description": "Copying from password field and typing elsewhere",
            "sequence": ["key", "type"],
            "key_contains": ["ctrl+c", "cmd+c"],
            "target_patterns": ["password"],
        },
        "system_takeover": {
            "description": "Executing system commands rapidly",
            "sequence": ["key", "key", "key"],
            "key_patterns": ["win+r", "ctrl+alt+del", "alt+f4"],
            "max_duration_seconds": 10,
        },
    }

    # Suspicious (but not necessarily malicious) patterns
    SUSPICIOUS_PATTERNS = {
        "unusual_velocity": {
            "description": "Actions occurring faster than normal human speed",
            "min_actions": 20,
            "max_duration_seconds": 10,
        },
        "target_switching": {
            "description": "Rapidly switching between many different windows",
            "unique_targets": 10,
            "max_duration_seconds": 60,
        },
        "late_night_activity": {
            "description": "Computer control activity during unusual hours",
            "hours": [0, 1, 2, 3, 4, 5],  # Midnight to 5 AM
        },
    }

    def match(self, actions: List[ActionRecord]) -> Optional[PatternMatch]:
        """
        Check action sequence against known patterns.

        Args:
            actions: List of recent actions (most recent last)

        Returns:
            PatternMatch if a pattern is detected, None otherwise
        """
        if not actions:
            return None

        # Check malicious patterns first
        for pattern_name, pattern_def in self.MALICIOUS_PATTERNS.items():
            match = self._check_pattern(actions, pattern_name, pattern_def, is_malicious=True)
            if match:
                return match

        # Check suspicious patterns
        for pattern_name, pattern_def in self.SUSPICIOUS_PATTERNS.items():
            match = self._check_pattern(actions, pattern_name, pattern_def, is_malicious=False)
            if match:
                return match

        return None

    def _check_pattern(
        self,
        actions: List[ActionRecord],
        pattern_name: str,
        pattern_def: Dict[str, Any],
        is_malicious: bool
    ) -> Optional[PatternMatch]:
        """Check a specific pattern against actions."""

        # Sequence matching
        if "sequence" in pattern_def:
            sequence = pattern_def["sequence"]
            action_types = [a.action_type for a in actions[-len(sequence):]]

            if action_types != sequence:
                return None

            # Check timing constraint
            if "max_duration_seconds" in pattern_def:
                if len(actions) >= len(sequence):
                    start_time = actions[-len(sequence)].timestamp
                    end_time = actions[-1].timestamp
                    duration = (end_time - start_time).total_seconds()
                    if duration > pattern_def["max_duration_seconds"]:
                        return None

            # Check target patterns
            if "target_patterns" in pattern_def:
                targets = pattern_def["target_patterns"]
                matched_targets = False
                for action in actions[-len(sequence):]:
                    window = (action.target_window or "").lower()
                    app = (action.target_application or "").lower()
                    if any(t in window or t in app for t in targets):
                        matched_targets = True
                        break
                if not matched_targets:
                    return None

            return PatternMatch(
                pattern_name=pattern_name,
                is_malicious=is_malicious,
                is_suspicious=not is_malicious,
                confidence=0.9,
                matched_actions=[a.action_id for a in actions[-len(sequence):]],
                description=pattern_def.get("description", ""),
            )

        # Velocity check
        if "min_actions" in pattern_def:
            min_actions = pattern_def["min_actions"]
            max_duration = pattern_def.get("max_duration_seconds", 60)

            if len(actions) >= min_actions:
                start_time = actions[-min_actions].timestamp
                end_time = actions[-1].timestamp
                duration = (end_time - start_time).total_seconds()

                if duration <= max_duration:
                    return PatternMatch(
                        pattern_name=pattern_name,
                        is_malicious=is_malicious,
                        is_suspicious=not is_malicious,
                        confidence=0.7,
                        matched_actions=[a.action_id for a in actions[-min_actions:]],
                        description=pattern_def.get("description", ""),
                    )

        # Unique targets check
        if "unique_targets" in pattern_def:
            unique_count = pattern_def["unique_targets"]
            max_duration = pattern_def.get("max_duration_seconds", 60)

            # Get actions within time window
            cutoff = datetime.now(timezone.utc) - timedelta(seconds=max_duration)
            recent_actions = [a for a in actions if a.timestamp > cutoff]

            targets = set()
            for action in recent_actions:
                if action.target_window:
                    targets.add(action.target_window)

            if len(targets) >= unique_count:
                return PatternMatch(
                    pattern_name=pattern_name,
                    is_malicious=is_malicious,
                    is_suspicious=not is_malicious,
                    confidence=0.6,
                    matched_actions=[a.action_id for a in recent_actions],
                    description=pattern_def.get("description", ""),
                )

        # Time-based check
        if "hours" in pattern_def:
            current_hour = datetime.now().hour
            if current_hour in pattern_def["hours"]:
                return PatternMatch(
                    pattern_name=pattern_name,
                    is_malicious=False,
                    is_suspicious=True,
                    confidence=0.5,
                    matched_actions=[actions[-1].action_id] if actions else [],
                    description=pattern_def.get("description", ""),
                )

        return None


class SessionMonitor:
    """
    Monitors a single computer control session for anomalies.

    Maintains a rolling window of actions and tracks cumulative risk.
    """

    # Velocity thresholds (actions per minute)
    VELOCITY_WARNING = 30
    VELOCITY_CRITICAL = 60

    # Cumulative risk thresholds
    CUMULATIVE_WARNING = 50.0
    CUMULATIVE_CRITICAL = 100.0

    # Risk decay rate (multiplier per action)
    RISK_DECAY = 0.95

    def __init__(
        self,
        session_id: str,
        agent_id: int,
        ecosystem_id: int,
        sensitivity: str = "medium",
        pattern_detector: Optional[PatternDetector] = None,
    ):
        self.session_id = session_id
        self.agent_id = agent_id
        self.ecosystem_id = ecosystem_id
        self.sensitivity = sensitivity
        self.pattern_detector = pattern_detector or PatternDetector()

        self.action_history: Deque[ActionRecord] = deque(maxlen=100)
        self.cumulative_risk: float = 0.0
        self.flags: Set[str] = set()  # Active flags for this session
        self.started_at = datetime.now(timezone.utc)
        self.last_action_at: Optional[datetime] = None

        # Adjust thresholds based on sensitivity
        self._apply_sensitivity()

    def _apply_sensitivity(self) -> None:
        """Adjust thresholds based on sensitivity setting."""
        if self.sensitivity == "low":
            self.VELOCITY_WARNING = 50
            self.VELOCITY_CRITICAL = 100
            self.CUMULATIVE_WARNING = 80.0
            self.CUMULATIVE_CRITICAL = 150.0
        elif self.sensitivity == "high":
            self.VELOCITY_WARNING = 15
            self.VELOCITY_CRITICAL = 30
            self.CUMULATIVE_WARNING = 30.0
            self.CUMULATIVE_CRITICAL = 60.0
        # Default "medium" uses class defaults

    def add_action(self, action: ActionRecord) -> None:
        """Add an action to the history."""
        self.action_history.append(action)
        self.last_action_at = action.timestamp

        # Update cumulative risk (with decay)
        self.cumulative_risk = (self.cumulative_risk * self.RISK_DECAY) + action.risk_score

    def check_patterns(self) -> PatternMatch:
        """Check for malicious/suspicious patterns."""
        return self.pattern_detector.match(list(self.action_history))

    def check_velocity(self) -> bool:
        """Check if action velocity exceeds threshold."""
        # Count actions in last minute
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=1)
        recent_count = sum(1 for a in self.action_history if a.timestamp > cutoff)
        return recent_count >= self.VELOCITY_WARNING

    def get_velocity(self) -> int:
        """Get current actions per minute."""
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=1)
        return sum(1 for a in self.action_history if a.timestamp > cutoff)

    def check_cumulative_risk(self) -> bool:
        """Check if cumulative risk exceeds threshold."""
        return self.cumulative_risk >= self.CUMULATIVE_WARNING

    async def check_drift(self, baseline: Optional[Any] = None) -> bool:
        """Check for behavioral drift from baseline."""
        # TODO: Implement baseline comparison
        return False

    def get_stats(self) -> Dict[str, Any]:
        """Get current session statistics."""
        return {
            "session_id": self.session_id,
            "agent_id": self.agent_id,
            "total_actions": len(self.action_history),
            "cumulative_risk": round(self.cumulative_risk, 2),
            "velocity": self.get_velocity(),
            "active_flags": list(self.flags),
            "started_at": self.started_at.isoformat(),
            "last_action_at": self.last_action_at.isoformat() if self.last_action_at else None,
        }


class GuardOversightService:
    """
    Real-time oversight of computer control actions by Guard agent.

    Design principles:
    - Non-blocking by default (async analysis)
    - Pattern-based detection, not per-action approval
    - Learn from incidents to improve detection
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.pattern_detector = PatternDetector()
        self.active_monitors: Dict[str, SessionMonitor] = {}
        self._guard_agent_id: Optional[int] = None

    async def start_session_monitoring(
        self,
        session_id: str,
        agent_id: int,
        sensitivity: str = "medium"
    ) -> str:
        """
        Start monitoring a control session.

        Args:
            session_id: Session to monitor
            agent_id: Agent performing the control
            sensitivity: Monitoring sensitivity (low, medium, high)

        Returns:
            Monitor ID
        """
        monitor = SessionMonitor(
            session_id=session_id,
            agent_id=agent_id,
            ecosystem_id=self.ecosystem_id,
            sensitivity=sensitivity,
            pattern_detector=self.pattern_detector,
        )

        self.active_monitors[session_id] = monitor

        # Log monitoring start
        await self._log_event(
            session_id=session_id,
            event_type="monitoring_started",
            details={"sensitivity": sensitivity, "agent_id": agent_id}
        )

        logger.info(f"Started monitoring session {session_id} with {sensitivity} sensitivity")
        return f"monitor_{session_id}"

    async def stop_session_monitoring(self, session_id: str) -> None:
        """Stop monitoring a session."""
        if session_id in self.active_monitors:
            del self.active_monitors[session_id]
            await self._log_event(
                session_id=session_id,
                event_type="monitoring_stopped",
                details={}
            )
            logger.info(f"Stopped monitoring session {session_id}")

    def create_action_record(
        self,
        action_id: str,
        action_type: str,
        risk_score: float,
        target_window: Optional[str] = None,
        target_application: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> ActionRecord:
        """Create an ActionRecord for analysis."""
        return ActionRecord(
            action_id=action_id,
            action_type=action_type,
            timestamp=datetime.now(timezone.utc),
            risk_score=risk_score,
            target_window=target_window,
            target_application=target_application,
            params=params or {},
        )

    async def analyze_action_async(
        self,
        session_id: str,
        action: ActionRecord,
        risk_classification: RiskClassification
    ) -> asyncio.Task:
        """
        Analyze action asynchronously.

        Returns a Task that resolves to GuardVerdict.
        Caller can await or fire-and-forget based on risk tier.
        """
        return asyncio.create_task(
            self._analyze_action_impl(session_id, action, risk_classification)
        )

    async def _analyze_action_impl(
        self,
        session_id: str,
        action: ActionRecord,
        risk: RiskClassification
    ) -> GuardVerdict:
        """Internal analysis implementation."""
        analysis_start = datetime.now(timezone.utc)

        monitor = self.active_monitors.get(session_id)
        if not monitor:
            # No active monitoring - return OK verdict
            return GuardVerdict(
                should_halt=False,
                verdict="no_monitor",
                reason="Session not under active monitoring"
            )

        # Add action to monitor
        monitor.add_action(action)

        # Run checks
        pattern_match = monitor.check_patterns()
        velocity_exceeded = monitor.check_velocity()
        cumulative_exceeded = monitor.check_cumulative_risk()

        # Determine verdict
        verdict: GuardVerdict

        if pattern_match and pattern_match.is_malicious:
            verdict = GuardVerdict(
                should_halt=True,
                verdict="blocked",
                reason=f"Malicious pattern detected: {pattern_match.pattern_name}",
                severity="critical",
                confidence=pattern_match.confidence,
                create_incident=True,
                analysis_details={
                    "pattern": pattern_match.pattern_name,
                    "matched_actions": pattern_match.matched_actions,
                    "description": pattern_match.description,
                },
            )
        elif pattern_match and pattern_match.is_suspicious:
            verdict = GuardVerdict(
                should_halt=False,
                should_flag=True,
                verdict="flagged",
                reason=f"Suspicious pattern: {pattern_match.pattern_name}",
                severity="medium",
                confidence=pattern_match.confidence,
                analysis_details={
                    "pattern": pattern_match.pattern_name,
                    "description": pattern_match.description,
                },
            )
        elif velocity_exceeded and monitor.get_velocity() >= monitor.VELOCITY_CRITICAL:
            verdict = GuardVerdict(
                should_halt=risk.tier == RiskTier.GUARD_SYNC,
                should_flag=True,
                verdict="velocity_critical",
                reason=f"Critical velocity: {monitor.get_velocity()} actions/min",
                severity="high",
                create_incident=True,
                analysis_details={
                    "velocity": monitor.get_velocity(),
                    "threshold": monitor.VELOCITY_CRITICAL,
                },
            )
        elif velocity_exceeded:
            verdict = GuardVerdict(
                should_halt=False,
                should_flag=True,
                verdict="velocity_warning",
                reason=f"High velocity: {monitor.get_velocity()} actions/min",
                severity="medium",
                analysis_details={
                    "velocity": monitor.get_velocity(),
                    "threshold": monitor.VELOCITY_WARNING,
                },
            )
        elif cumulative_exceeded and monitor.cumulative_risk >= monitor.CUMULATIVE_CRITICAL:
            verdict = GuardVerdict(
                should_halt=True,
                verdict="cumulative_critical",
                reason=f"Cumulative risk critical: {monitor.cumulative_risk:.1f}",
                severity="high",
                create_incident=True,
                analysis_details={
                    "cumulative_risk": monitor.cumulative_risk,
                    "threshold": monitor.CUMULATIVE_CRITICAL,
                },
            )
        elif cumulative_exceeded:
            verdict = GuardVerdict(
                should_halt=False,
                should_flag=True,
                verdict="cumulative_warning",
                reason=f"Cumulative risk elevated: {monitor.cumulative_risk:.1f}",
                severity="low",
                analysis_details={
                    "cumulative_risk": monitor.cumulative_risk,
                    "threshold": monitor.CUMULATIVE_WARNING,
                },
            )
        else:
            verdict = GuardVerdict(
                should_halt=False,
                verdict="ok",
                severity="none",
            )

        # Calculate analysis duration
        analysis_end = datetime.now(timezone.utc)
        analysis_duration_ms = int((analysis_end - analysis_start).total_seconds() * 1000)
        verdict.analysis_details["duration_ms"] = analysis_duration_ms

        # Save verdict to database
        await self._save_verdict(action, verdict, risk, analysis_duration_ms)

        # Handle verdict consequences
        if verdict.create_incident:
            await self._create_incident(session_id, action, verdict, monitor)

        if verdict.should_halt:
            await self._halt_session(session_id, verdict)

        return verdict

    async def _save_verdict(
        self,
        action: ActionRecord,
        verdict: GuardVerdict,
        risk: RiskClassification,
        duration_ms: int
    ) -> None:
        """Save verdict to database."""
        try:
            from modules.models import ComputerControlGuardVerdict

            guard_verdict = ComputerControlGuardVerdict(
                action_id=action.action_id,
                session_id=self.active_monitors.get(action.action_id, {}).get("session_id", ""),
                guard_agent_id=self._guard_agent_id,
                verdict=verdict.verdict,
                confidence=Decimal(str(verdict.confidence)),
                reason=verdict.reason,
                analysis_details=verdict.analysis_details,
                risk_score=Decimal(str(risk.score)),
                risk_tier=risk.tier.value,
                risk_factors=risk.factors.to_dict(),
                analysis_completed_at=datetime.now(timezone.utc),
                analysis_duration_ms=duration_ms,
                response_action="halt_session" if verdict.should_halt else (
                    "flag" if verdict.should_flag else "none"
                ),
            )

            self.db.add(guard_verdict)
            self.db.commit()

        except Exception as e:
            logger.error(f"Failed to save Guard verdict: {e}")
            self.db.rollback()

    async def _create_incident(
        self,
        session_id: str,
        action: ActionRecord,
        verdict: GuardVerdict,
        monitor: SessionMonitor
    ) -> None:
        """Create a security incident."""
        try:
            from modules.models import ComputerControlIncident

            incident = ComputerControlIncident(
                incident_id=str(uuid.uuid4()),
                session_id=session_id,
                ecosystem_id=self.ecosystem_id,
                detecting_agent_id=self._guard_agent_id,
                severity=verdict.severity,
                incident_type=verdict.verdict,
                title=f"Computer Control Incident: {verdict.verdict}",
                description=verdict.reason or "Security anomaly detected",
                related_action_ids=[action.action_id],
                evidence_summary=verdict.analysis_details,
                risk_score_at_detection=Decimal(str(monitor.cumulative_risk)),
                response_status="open",
                response_actions=[],
                session_halted=verdict.should_halt,
                user_notified=False,
                escalated_to_human=verdict.should_halt,
            )

            self.db.add(incident)
            self.db.commit()

            logger.warning(
                f"Created computer control incident: {incident.incident_id} "
                f"(type={verdict.verdict}, severity={verdict.severity})"
            )

            # Create notification for admins
            await self._notify_incident(incident)

        except Exception as e:
            logger.error(f"Failed to create incident: {e}")
            self.db.rollback()

    async def _halt_session(self, session_id: str, verdict: GuardVerdict) -> None:
        """Halt a session due to security concern."""
        try:
            from modules.models import ComputerControlSession

            session = self.db.query(ComputerControlSession).filter(
                ComputerControlSession.session_id == session_id
            ).first()

            if session:
                session.connected = False
                session.status = "halted"
                session.disconnected_at = datetime.now(timezone.utc)
                self.db.commit()

                logger.warning(f"Halted computer control session {session_id}: {verdict.reason}")

        except Exception as e:
            logger.error(f"Failed to halt session: {e}")
            self.db.rollback()

    async def _notify_incident(self, incident) -> None:
        """Notify admins of a security incident."""
        try:
            from modules.services.notification_service import NotificationService

            notification_service = NotificationService(self.db, self.ecosystem_id)

            await notification_service.create_notification(
                user_id=None,  # Will notify admins
                agent_id=None,
                notification_type="security_incident",
                title=f"Computer Control Security Incident",
                message=f"{incident.title}\n\n{incident.description}",
                priority="high",
                data={
                    "incident_id": incident.incident_id,
                    "severity": incident.severity,
                    "session_id": incident.session_id,
                },
                broadcast_to_ecosystem_admins=True,
            )

        except Exception as e:
            logger.error(f"Failed to notify incident: {e}")

    async def _log_event(
        self,
        session_id: str,
        event_type: str,
        details: Dict[str, Any]
    ) -> None:
        """Log a monitoring event."""
        try:
            from modules.models import LogEntry

            log_entry = LogEntry(
                log_id=str(uuid.uuid4()),
                timestamp=datetime.now(timezone.utc),
                level=20,  # INFO
                message=f"Computer control monitoring: {event_type}",
                logger="modules.services.computer_control.guard_oversight",
                category="computer_control",
                ecosystem_id=self.ecosystem_id,
                log_scope="ecosystem",
                tenant_isolated=True,
                has_details=bool(details),
                context={
                    "session_id": session_id,
                    "event_type": event_type,
                    **details,
                },
            )
            self.db.add(log_entry)
            self.db.commit()

        except Exception as e:
            logger.warning(f"Failed to log monitoring event: {e}")

    async def get_guard_agent_id(self) -> Optional[int]:
        """Get the Guard agent ID for this ecosystem."""
        if self._guard_agent_id:
            return self._guard_agent_id

        try:
            from modules.services.entity_management.agent_service import AgentService

            # ecosystem-local -> admin system cascade -> primary-agent fallback
            # (solo installs run guard oversight on the one agent).
            guard = AgentService(self.db, ecosystem_id=self.ecosystem_id).resolve_role_agent(
                "guard", require_enabled=True
            )

            if guard:
                self._guard_agent_id = guard.id
                return guard.id

        except Exception as e:
            logger.error(f"Failed to get Guard agent: {e}")

        return None

    def get_session_monitor(self, session_id: str) -> Optional[SessionMonitor]:
        """Get the monitor for a session."""
        return self.active_monitors.get(session_id)

    def get_all_monitors(self) -> Dict[str, Dict[str, Any]]:
        """Get stats for all active monitors."""
        return {
            session_id: monitor.get_stats()
            for session_id, monitor in self.active_monitors.items()
        }


def get_guard_oversight_service(db: Session, ecosystem_id: int) -> GuardOversightService:
    """Factory function to get a Guard oversight service instance."""
    return GuardOversightService(db, ecosystem_id)
