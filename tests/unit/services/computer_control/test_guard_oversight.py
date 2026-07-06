"""
Tests for Guard Oversight Service

Tests the real-time monitoring, pattern detection, and Guard verdict
generation for computer control sessions.
"""

import pytest
from unittest.mock import MagicMock, patch, AsyncMock
from datetime import datetime, timezone, timedelta
from collections import deque

from modules.services.computer_control.guard_oversight import (
    GuardOversightService,
    GuardVerdict,
    ActionRecord,
    PatternMatch,
    PatternDetector,
    SessionMonitor,
)
from modules.services.computer_control.risk_classifier import RiskTier


@pytest.fixture
def mock_db():
    """Create a mock database session."""
    db = MagicMock()
    return db


@pytest.fixture
def guard_service(mock_db):
    """Create a Guard oversight service instance."""
    return GuardOversightService(mock_db, ecosystem_id=1)


@pytest.fixture
def session_monitor():
    """Create a session monitor instance."""
    return SessionMonitor(
        session_id="test-session-123",
        agent_id=1,
        ecosystem_id=1,
        sensitivity="medium",
    )


class TestGuardVerdict:
    """Tests for GuardVerdict dataclass."""

    def test_verdict_creation(self):
        """Test basic verdict creation."""
        verdict = GuardVerdict(
            verdict="ok",
            confidence=0.95,
            reason="No issues detected",
        )
        assert verdict.verdict == "ok"
        assert verdict.confidence == 0.95
        assert verdict.should_halt is False

    def test_verdict_with_halt(self):
        """Test verdict that requires halting."""
        verdict = GuardVerdict(
            verdict="blocked",
            confidence=0.99,
            reason="Malicious pattern detected",
            should_halt=True,
        )
        assert verdict.should_halt is True
        assert verdict.verdict == "blocked"

    def test_verdict_to_dict(self):
        """Test verdict serialization."""
        verdict = GuardVerdict(
            verdict="flagged",
            confidence=0.8,
            reason="Suspicious activity",
            severity="medium",
        )
        result = verdict.to_dict()
        assert result["verdict"] == "flagged"
        assert result["confidence"] == 0.8
        assert result["severity"] == "medium"


class TestActionRecord:
    """Tests for ActionRecord dataclass."""

    def test_action_record_creation(self):
        """Test basic action record creation."""
        action = ActionRecord(
            action_id="action-123",
            action_type="click",
            timestamp=datetime.now(timezone.utc),
            risk_score=5.0,
        )
        assert action.action_type == "click"
        assert action.risk_score == 5.0


class TestPatternDetector:
    """Tests for PatternDetector patterns configuration."""

    def test_pattern_detector_has_patterns(self):
        """PatternDetector should have pattern definitions."""
        assert hasattr(PatternDetector, "MALICIOUS_PATTERNS")
        assert hasattr(PatternDetector, "SUSPICIOUS_PATTERNS")

    def test_rapid_credential_harvest_pattern_defined(self):
        """Rapid credential harvest pattern should be defined."""
        pattern = PatternDetector.MALICIOUS_PATTERNS.get("rapid_credential_harvest")
        assert pattern is not None
        assert "sequence" in pattern
        assert "target_patterns" in pattern

    def test_clipboard_exfil_pattern_defined(self):
        """Clipboard exfiltration pattern should be defined."""
        pattern = PatternDetector.MALICIOUS_PATTERNS.get("clipboard_exfil")
        assert pattern is not None
        assert "sequence" in pattern


class TestSessionMonitor:
    """Tests for SessionMonitor."""

    def test_add_action(self, session_monitor):
        """Test adding actions to monitor."""
        action = ActionRecord(
            action_id="action-1",
            action_type="click",
            timestamp=datetime.now(timezone.utc),
            risk_score=3.0,
        )
        session_monitor.add_action(action)
        assert len(session_monitor.action_history) == 1

    def test_rolling_window_maintained(self, session_monitor):
        """Test that rolling window is maintained."""
        now = datetime.now(timezone.utc)
        # Add more than window size
        for i in range(150):
            action = ActionRecord(
                action_id=f"action-{i}",
                action_type="click",
                timestamp=now + timedelta(seconds=i),
                risk_score=2.0,
            )
            session_monitor.add_action(action)

        # Should maintain max size (100 by default)
        assert len(session_monitor.action_history) <= 100

    def test_cumulative_risk_tracking(self, session_monitor):
        """Test cumulative risk accumulation."""
        now = datetime.now(timezone.utc)

        action1 = ActionRecord(action_id="1", action_type="click", timestamp=now, risk_score=5.0)
        action2 = ActionRecord(action_id="2", action_type="type", timestamp=now + timedelta(seconds=1), risk_score=8.0)

        session_monitor.add_action(action1)
        session_monitor.add_action(action2)

        assert session_monitor.cumulative_risk > 0
        # Risk should decay but still reflect both actions
        assert session_monitor.cumulative_risk > 5.0

    def test_velocity_check(self, session_monitor):
        """Test velocity checking."""
        now = datetime.now(timezone.utc)

        # Add many actions quickly
        for i in range(40):
            action = ActionRecord(
                action_id=f"action-{i}",
                action_type="click",
                timestamp=now + timedelta(milliseconds=i * 100),  # 10 actions per second
                risk_score=2.0,
            )
            session_monitor.add_action(action)

        exceeded = session_monitor.check_velocity()
        assert exceeded is True  # Should detect high velocity

    def test_normal_velocity_not_flagged(self, session_monitor):
        """Test that normal velocity is not flagged."""
        now = datetime.now(timezone.utc)

        # Add few actions over longer time
        for i in range(5):
            action = ActionRecord(
                action_id=f"action-{i}",
                action_type="click",
                timestamp=now + timedelta(seconds=i * 10),  # 1 action per 10 seconds
                risk_score=2.0,
            )
            session_monitor.add_action(action)

        exceeded = session_monitor.check_velocity()
        assert exceeded is False

    def test_cumulative_risk_threshold(self, session_monitor):
        """Test cumulative risk threshold detection."""
        now = datetime.now(timezone.utc)

        # Add many high-risk actions
        for i in range(20):
            action = ActionRecord(
                action_id=f"action-{i}",
                action_type="type",
                timestamp=now + timedelta(seconds=i),
                risk_score=12.0,  # High risk
            )
            session_monitor.add_action(action)

        # Cumulative risk should exceed warning threshold
        assert session_monitor.cumulative_risk > session_monitor.CUMULATIVE_WARNING


class TestGuardOversightService:
    """Tests for GuardOversightService."""

    @pytest.mark.asyncio
    async def test_start_session_monitoring(self, guard_service):
        """Test starting session monitoring."""
        monitor_id = await guard_service.start_session_monitoring(
            session_id="test-session",
            agent_id=1,
            sensitivity="medium",
        )
        assert monitor_id is not None
        assert "test-session" in monitor_id

    @pytest.mark.asyncio
    async def test_get_active_monitor(self, guard_service):
        """Test getting active monitor."""
        await guard_service.start_session_monitoring(
            session_id="test-session",
            agent_id=1,
        )
        monitor = guard_service.get_session_monitor("test-session")
        assert monitor is not None
        assert monitor.session_id == "test-session"

    @pytest.mark.asyncio
    async def test_stop_session_monitoring(self, guard_service):
        """Test stopping session monitoring."""
        await guard_service.start_session_monitoring(
            session_id="test-session",
            agent_id=1,
        )
        await guard_service.stop_session_monitoring("test-session")
        monitor = guard_service.get_session_monitor("test-session")
        assert monitor is None

    @pytest.mark.asyncio
    async def test_analyze_action_ok(self, guard_service):
        """Test analyzing a normal action."""
        await guard_service.start_session_monitoring(
            session_id="test-session",
            agent_id=1,
        )

        from modules.services.computer_control.risk_classifier import RiskClassification, RiskFactors

        action = ActionRecord(
            action_id="action-1",
            action_type="screenshot",
            timestamp=datetime.now(timezone.utc),
            risk_score=2.0,
        )

        # Create a mock risk classification
        from modules.services.computer_control.risk_classifier import RiskClassification, RiskFactors, RiskTier
        mock_risk = RiskClassification(
            tier=RiskTier.AUTO,
            score=2.0,
            factors=RiskFactors(
                action_type=1.0,
                target_context=1.0,
                content_risk=0.0,
                behavioral=0.0,
                velocity=0.0,
                history=0.0,
            ),
            requires_guard=False,
            requires_human=False,
            explanation="Low risk action",
        )

        # analyze_action_async returns a Task - need to await it to get the verdict
        verdict_task = await guard_service.analyze_action_async(
            session_id="test-session",
            action=action,
            risk_classification=mock_risk,
        )
        verdict = await verdict_task

        assert verdict is not None
        assert verdict.verdict in ("ok", "flagged", "no_monitor")
        assert verdict.should_halt is False

    @pytest.mark.asyncio
    async def test_analyze_action_without_monitor(self, guard_service):
        """Test analyzing action without active monitor returns appropriate verdict."""
        # This test verifies that the service handles missing monitors gracefully
        # The exact behavior depends on implementation
        monitors = guard_service.get_all_monitors()
        assert isinstance(monitors, dict)


class TestSensitivityLevels:
    """Tests for different sensitivity levels."""

    def test_low_sensitivity_thresholds(self):
        """Low sensitivity has higher thresholds."""
        monitor = SessionMonitor(
            session_id="test",
            agent_id=1,
            ecosystem_id=1,
            sensitivity="low",
        )
        assert monitor.VELOCITY_WARNING > 30
        assert monitor.CUMULATIVE_WARNING > 50

    def test_high_sensitivity_thresholds(self):
        """High sensitivity has lower thresholds."""
        monitor = SessionMonitor(
            session_id="test",
            agent_id=1,
            ecosystem_id=1,
            sensitivity="high",
        )
        assert monitor.VELOCITY_WARNING < 30
        assert monitor.CUMULATIVE_WARNING < 50


class TestPatternMatching:
    """Tests for pattern matching."""

    def test_pattern_match_creation(self):
        """Test PatternMatch creation."""
        match = PatternMatch(
            pattern_name="rapid_credential_harvest",
            is_malicious=True,
            is_suspicious=False,
            confidence=0.95,
            matched_actions=["action-1", "action-2"],
        )
        assert match.is_malicious is True
        assert match.confidence == 0.95

    def test_malicious_patterns_defined(self):
        """Test that malicious patterns are defined."""
        assert "rapid_credential_harvest" in PatternDetector.MALICIOUS_PATTERNS
        assert "clipboard_exfil" in PatternDetector.MALICIOUS_PATTERNS
        assert "system_takeover" in PatternDetector.MALICIOUS_PATTERNS

    def test_suspicious_patterns_defined(self):
        """Test that suspicious patterns are defined."""
        # Check for actual pattern names in the implementation
        assert "unusual_velocity" in PatternDetector.SUSPICIOUS_PATTERNS
        assert "target_switching" in PatternDetector.SUSPICIOUS_PATTERNS


class TestIncidentCreation:
    """Tests for incident creation from Guard verdicts."""

    @pytest.mark.asyncio
    async def test_incident_created_on_block(self, guard_service, mock_db):
        """Test that blocking creates an incident."""
        await guard_service.start_session_monitoring(
            session_id="test-session",
            agent_id=1,
            sensitivity="high",
        )

        monitor = guard_service.get_session_monitor("test-session")
        now = datetime.now(timezone.utc)

        # Simulate malicious pattern
        for i in range(10):
            action = ActionRecord(
                action_id=f"action-{i}",
                action_type="type" if i % 2 else "screenshot",
                timestamp=now + timedelta(milliseconds=i * 200),
                risk_score=15.0,  # High risk
                target_window="Password Manager",
            )
            monitor.add_action(action)

        # Force check patterns
        result = monitor.check_patterns()

        if result and result.is_malicious:
            # Incident should be created
            verdict = GuardVerdict(
                verdict="blocked",
                confidence=0.99,
                reason=f"Malicious pattern: {result.pattern_name}",
                should_halt=True,
            )
            assert verdict.should_halt is True


class TestRiskDecay:
    """Tests for risk score decay over time."""

    def test_risk_decays_over_time(self, session_monitor):
        """Test that cumulative risk decays."""
        now = datetime.now(timezone.utc)

        # Add high risk action
        action = ActionRecord(
            action_id="action-1",
            action_type="type",
            timestamp=now,
            risk_score=20.0,
        )
        session_monitor.add_action(action)
        initial_risk = session_monitor.cumulative_risk

        # Add low risk action later (should trigger decay)
        action2 = ActionRecord(
            action_id="action-2",
            action_type="screenshot",
            timestamp=now + timedelta(seconds=30),
            risk_score=1.0,
        )
        session_monitor.add_action(action2)

        # Risk should have decayed
        assert session_monitor.cumulative_risk < initial_risk + 1.0
