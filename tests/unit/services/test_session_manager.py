"""
Unit tests for SessionManager service.

Tests cover:
- Session configuration inheritance (conversation → agent → ecosystem → defaults)
- Session limit checking (max_turns, max_duration, idle_timeout)
- Session state transitions (end, transfer, pause, resume)
- Expired session detection
- Session summary generation
"""

import pytest
from unittest.mock import Mock, MagicMock, patch
from datetime import datetime, timezone, timedelta

from modules.services.session_manager import (
    SessionManager,
    SessionStatus,
    EndReason,
    HandoffTargetType,
    DEFAULT_SESSION_CONFIG,
    get_session_manager,
)


class TestSessionConfigInheritance:
    """Test suite for session configuration inheritance."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.commit = Mock()
        return db

    @pytest.fixture
    def mock_conversation(self):
        """Create a mock conversation with full hierarchy."""
        # Create nested mocks for ecosystem and agent
        ecosystem = Mock()
        ecosystem.settings = {
            "session_config": {
                "idle_timeout_seconds": 600,  # 10 minutes (overrides default 5)
                "max_turns": 75,
            }
        }

        agent = Mock()
        agent.settings = {
            "session_config": {
                "idle_timeout_seconds": 900,  # 15 minutes (overrides ecosystem)
            }
        }

        conversation = Mock()
        conversation.ecosystem = ecosystem
        conversation.agent = agent
        conversation.session_config = None
        conversation.session_status = SessionStatus.ACTIVE.value

        return conversation

    def test_default_config_returned_when_no_overrides(self, mock_db):
        """Test that default config is returned when no overrides exist."""
        conversation = Mock()
        conversation.ecosystem = None
        conversation.agent = None
        conversation.session_config = None

        manager = SessionManager(mock_db)
        config = manager.get_session_config(conversation)

        assert config["idle_timeout_seconds"] == DEFAULT_SESSION_CONFIG["idle_timeout_seconds"]
        assert config["max_duration_seconds"] == DEFAULT_SESSION_CONFIG["max_duration_seconds"]
        assert config["max_turns"] == DEFAULT_SESSION_CONFIG["max_turns"]

    def test_ecosystem_config_overrides_defaults(self, mock_db):
        """Test that ecosystem config overrides defaults."""
        ecosystem = Mock()
        ecosystem.settings = {
            "session_config": {
                "idle_timeout_seconds": 600,
                "max_turns": 75,
            }
        }

        conversation = Mock()
        conversation.ecosystem = ecosystem
        conversation.agent = None
        conversation.session_config = None

        manager = SessionManager(mock_db)
        config = manager.get_session_config(conversation)

        assert config["idle_timeout_seconds"] == 600
        assert config["max_turns"] == 75
        # Default should still apply for non-overridden keys
        assert config["max_duration_seconds"] == DEFAULT_SESSION_CONFIG["max_duration_seconds"]

    def test_agent_config_overrides_ecosystem(self, mock_db, mock_conversation):
        """Test that agent config overrides ecosystem config."""
        manager = SessionManager(mock_db)
        config = manager.get_session_config(mock_conversation)

        # Agent's 900 should override ecosystem's 600
        assert config["idle_timeout_seconds"] == 900
        # Ecosystem's 75 should still apply (agent didn't override)
        assert config["max_turns"] == 75

    def test_conversation_config_overrides_all(self, mock_db, mock_conversation):
        """Test that conversation-specific config overrides everything."""
        mock_conversation.session_config = {
            "idle_timeout_seconds": 120,  # 2 minutes
            "max_turns": 20,
        }

        manager = SessionManager(mock_db)
        config = manager.get_session_config(mock_conversation)

        assert config["idle_timeout_seconds"] == 120
        assert config["max_turns"] == 20

    def test_nested_config_merging(self, mock_db):
        """Test that nested config sections are properly merged."""
        ecosystem = Mock()
        ecosystem.settings = {
            "session_config": {
                "voice": {
                    "end_on_silence_seconds": 15,
                    "goodbye_phrases": ["Goodbye", "See you"],
                }
            }
        }

        agent = Mock()
        agent.settings = {
            "session_config": {
                "voice": {
                    "end_on_silence_seconds": 20,  # Override one nested key
                }
            }
        }

        conversation = Mock()
        conversation.ecosystem = ecosystem
        conversation.agent = agent
        conversation.session_config = None

        manager = SessionManager(mock_db)
        config = manager.get_session_config(conversation)

        # Should have merged voice config
        assert config["voice"]["end_on_silence_seconds"] == 20
        # And preserved non-overridden nested values
        assert config["voice"]["goodbye_phrases"] == ["Goodbye", "See you"]


class TestSessionLimitChecking:
    """Test suite for session limit enforcement."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return Mock()

    @pytest.fixture
    def basic_conversation(self):
        """Create a basic conversation for limit testing."""
        conversation = Mock()
        conversation.ecosystem = None
        conversation.agent = None
        conversation.session_config = None
        conversation.message_count = 0
        conversation.created_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        conversation.last_activity_at = datetime.now(timezone.utc) - timedelta(seconds=30)
        conversation.updated_at = datetime.now(timezone.utc) - timedelta(seconds=30)
        return conversation

    def test_no_limits_exceeded(self, mock_db, basic_conversation):
        """Test that check returns False when no limits exceeded."""
        manager = SessionManager(mock_db)
        should_end, reason, message = manager.check_session_limits(basic_conversation)

        assert should_end is False
        assert reason is None
        assert message is None

    def test_max_turns_exceeded(self, mock_db, basic_conversation):
        """Test detection of max_turns limit."""
        basic_conversation.message_count = 100  # Default max_turns is 100

        manager = SessionManager(mock_db)
        should_end, reason, message = manager.check_session_limits(basic_conversation)

        assert should_end is True
        assert reason == EndReason.MAX_TURNS.value
        assert "100 turns" in message

    def test_max_duration_exceeded(self, mock_db, basic_conversation):
        """Test detection of max_duration limit."""
        # Set created_at to 2 hours ago (default max is 1 hour)
        basic_conversation.created_at = datetime.now(timezone.utc) - timedelta(hours=2)

        manager = SessionManager(mock_db)
        should_end, reason, message = manager.check_session_limits(basic_conversation)

        assert should_end is True
        assert reason == EndReason.MAX_DURATION.value
        assert "60 minutes" in message  # 3600 seconds = 60 minutes

    def test_idle_timeout_exceeded(self, mock_db, basic_conversation):
        """Test detection of idle timeout."""
        # Set last_activity to 10 minutes ago (default idle timeout is 5 minutes)
        basic_conversation.last_activity_at = datetime.now(timezone.utc) - timedelta(minutes=10)

        manager = SessionManager(mock_db)
        should_end, reason, message = manager.check_session_limits(basic_conversation)

        assert should_end is True
        assert reason == EndReason.TIMEOUT.value
        assert "5 minutes" in message  # 300 seconds = 5 minutes

    def test_uses_updated_at_if_no_last_activity(self, mock_db, basic_conversation):
        """Test that updated_at is used when last_activity_at is None."""
        basic_conversation.last_activity_at = None
        basic_conversation.updated_at = datetime.now(timezone.utc) - timedelta(minutes=10)

        manager = SessionManager(mock_db)
        should_end, reason, message = manager.check_session_limits(basic_conversation)

        assert should_end is True
        assert reason == EndReason.TIMEOUT.value

    def test_custom_limits_from_config(self, mock_db, basic_conversation):
        """Test that custom limits from config are respected."""
        basic_conversation.session_config = {
            "max_turns": 10,
            "idle_timeout_seconds": 60,  # 1 minute
        }
        basic_conversation.message_count = 5  # Under custom limit
        basic_conversation.last_activity_at = datetime.now(timezone.utc) - timedelta(seconds=90)

        manager = SessionManager(mock_db)
        should_end, reason, message = manager.check_session_limits(basic_conversation)

        # Should hit idle timeout with custom 60-second limit
        assert should_end is True
        assert reason == EndReason.TIMEOUT.value


class TestSessionStateTransitions:
    """Test suite for session state transitions."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.commit = Mock()
        return db

    @pytest.fixture
    def active_conversation(self):
        """Create an active conversation for state transition testing."""
        conversation = Mock()
        conversation.id = 123
        conversation.session_status = SessionStatus.ACTIVE.value
        conversation.ended_at = None
        conversation.ended_reason = None
        conversation.ended_by_entity_type = None
        conversation.ended_by_entity_id = None
        conversation.end_summary = None
        conversation.status = "active"
        return conversation

    def test_end_session_resolved(self, mock_db, active_conversation):
        """Test ending session with 'resolved' reason."""
        manager = SessionManager(mock_db)
        result = manager.end_session(
            active_conversation,
            reason=EndReason.RESOLVED.value,
            summary="User's issue was resolved",
            ended_by_type="agent",
            ended_by_id=42,
        )

        assert result.session_status == SessionStatus.COMPLETED.value
        assert result.ended_reason == EndReason.RESOLVED.value
        assert result.end_summary == "User's issue was resolved"
        assert result.ended_by_entity_type == "agent"
        assert result.ended_by_entity_id == 42
        assert result.ended_at is not None
        mock_db.commit.assert_called_once()

    def test_end_session_timeout_sets_expired_status(self, mock_db, active_conversation):
        """Test that timeout reason sets expired status."""
        manager = SessionManager(mock_db)
        result = manager.end_session(
            active_conversation,
            reason=EndReason.TIMEOUT.value,
            ended_by_type="system",
        )

        assert result.session_status == SessionStatus.EXPIRED.value
        assert result.ended_reason == EndReason.TIMEOUT.value

    def test_end_session_error_sets_terminated_status(self, mock_db, active_conversation):
        """Test that error reason sets terminated status."""
        manager = SessionManager(mock_db)
        result = manager.end_session(
            active_conversation,
            reason=EndReason.ERROR.value,
            ended_by_type="system",
        )

        assert result.session_status == SessionStatus.TERMINATED.value
        assert result.status == "failed"  # Legacy status field

    def test_end_already_ended_session_noop(self, mock_db, active_conversation):
        """Test that ending an already ended session is a no-op."""
        active_conversation.session_status = SessionStatus.COMPLETED.value

        manager = SessionManager(mock_db)
        result = manager.end_session(
            active_conversation,
            reason=EndReason.USER_ENDED.value,
        )

        # Should return unchanged (no commit since no change)
        assert result.session_status == SessionStatus.COMPLETED.value
        mock_db.commit.assert_not_called()

    def test_transfer_session(self, mock_db, active_conversation):
        """Test transferring session to another agent."""
        manager = SessionManager(mock_db)
        result = manager.transfer_session(
            active_conversation,
            target_type=HandoffTargetType.AGENT.value,
            target_id="support-agent",
            context={"issue_type": "billing"},
            summary="Transferring to billing support",
            transferred_by_type="agent",
            transferred_by_id=42,
        )

        assert result.session_status == SessionStatus.TRANSFERRED.value
        assert result.ended_reason == EndReason.TRANSFERRED.value
        assert result.handoff_target_type == HandoffTargetType.AGENT.value
        assert result.handoff_target_id == "support-agent"
        assert result.handoff_context == {"issue_type": "billing"}
        mock_db.commit.assert_called_once()

    def test_transfer_non_active_session_raises(self, mock_db, active_conversation):
        """Test that transferring non-active session raises error."""
        active_conversation.session_status = SessionStatus.COMPLETED.value

        manager = SessionManager(mock_db)
        with pytest.raises(ValueError, match="Cannot transfer session"):
            manager.transfer_session(
                active_conversation,
                target_type=HandoffTargetType.HUMAN.value,
                target_id="human-queue",
            )

    def test_pause_session(self, mock_db, active_conversation):
        """Test pausing a session."""
        manager = SessionManager(mock_db)
        result = manager.pause_session(
            active_conversation,
            reason="Waiting for external data",
        )

        assert result.session_status == SessionStatus.PAUSED.value
        assert result.execution_paused is True
        assert result.execution_paused_reason == "Waiting for external data"
        mock_db.commit.assert_called_once()

    def test_resume_session(self, mock_db, active_conversation):
        """Test resuming a paused session."""
        active_conversation.session_status = SessionStatus.PAUSED.value
        active_conversation.execution_paused = True
        active_conversation.execution_paused_reason = "Was paused"

        manager = SessionManager(mock_db)
        result = manager.resume_session(active_conversation)

        assert result.session_status == SessionStatus.ACTIVE.value
        assert result.execution_paused is False
        assert result.execution_paused_reason is None
        mock_db.commit.assert_called_once()

    def test_accept_transfer(self, mock_db, active_conversation):
        """Test accepting a transferred session."""
        active_conversation.session_status = SessionStatus.TRANSFERRED.value
        active_conversation.handoff_accepted_at = None

        manager = SessionManager(mock_db)
        result = manager.accept_transfer(active_conversation)

        assert result.handoff_accepted_at is not None
        mock_db.commit.assert_called_once()


class TestExpiredSessionDetection:
    """Test suite for expired session detection."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session with query support."""
        db = Mock()
        db.commit = Mock()
        return db

    def test_get_expired_sessions_filters_correctly(self, mock_db):
        """Test that expired session detection works correctly."""
        # Create mock conversations - some expired, some not
        now = datetime.now(timezone.utc)

        expired_conv = Mock()
        expired_conv.ecosystem = None
        expired_conv.agent = None
        expired_conv.session_config = None
        expired_conv.session_status = SessionStatus.ACTIVE.value
        expired_conv.message_count = 10
        expired_conv.created_at = now - timedelta(minutes=10)
        expired_conv.last_activity_at = now - timedelta(minutes=10)  # Expired
        expired_conv.updated_at = now - timedelta(minutes=10)

        active_conv = Mock()
        active_conv.ecosystem = None
        active_conv.agent = None
        active_conv.session_config = None
        active_conv.session_status = SessionStatus.ACTIVE.value
        active_conv.message_count = 5
        active_conv.created_at = now - timedelta(minutes=2)
        active_conv.last_activity_at = now - timedelta(seconds=30)  # Active
        active_conv.updated_at = now - timedelta(seconds=30)

        # Set up query mock to return both conversations
        mock_db.query.return_value.filter.return_value.limit.return_value.all.return_value = [
            expired_conv, active_conv
        ]

        manager = SessionManager(mock_db)
        expired = manager.get_expired_sessions(limit=100)

        # Only the expired one should be returned
        assert len(expired) == 1
        assert expired[0] == expired_conv


class TestSessionSummary:
    """Test suite for session summary generation."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return Mock()

    def test_get_session_summary(self, mock_db):
        """Test session summary generation."""
        agent = Mock()
        agent.name = "Support Agent"

        ecosystem = Mock()
        ecosystem.name = "Support Ecosystem"

        now = datetime.now(timezone.utc)
        conversation = Mock()
        conversation.id = 123
        conversation.session_status = SessionStatus.COMPLETED.value
        conversation.created_at = now - timedelta(hours=1)
        conversation.ended_at = now
        conversation.ended_reason = EndReason.RESOLVED.value
        conversation.message_count = 15
        conversation.total_tokens = 5000
        conversation.agent = agent
        conversation.agent_id = 42
        conversation.ecosystem = ecosystem
        conversation.ecosystem_id = 1
        conversation.end_summary = "User issue was resolved successfully"
        conversation.handoff_target_type = None

        manager = SessionManager(mock_db)
        summary = manager.get_session_summary(conversation)

        assert summary["session_id"] == 123
        assert summary["session_status"] == SessionStatus.COMPLETED.value
        assert summary["ended_reason"] == EndReason.RESOLVED.value
        assert summary["message_count"] == 15
        assert summary["total_tokens"] == 5000
        assert summary["agent_name"] == "Support Agent"
        assert summary["ecosystem_name"] == "Support Ecosystem"
        assert summary["end_summary"] == "User issue was resolved successfully"
        assert summary["handoff"] is None

    def test_get_session_summary_with_handoff(self, mock_db):
        """Test session summary with handoff information."""
        now = datetime.now(timezone.utc)
        conversation = Mock()
        conversation.id = 456
        conversation.session_status = SessionStatus.TRANSFERRED.value
        conversation.created_at = now - timedelta(minutes=30)
        conversation.ended_at = now
        conversation.ended_reason = EndReason.TRANSFERRED.value
        conversation.message_count = 8
        conversation.total_tokens = 2000
        conversation.agent = None
        conversation.agent_id = None
        conversation.ecosystem = None
        conversation.ecosystem_id = 1
        conversation.end_summary = None
        conversation.handoff_target_type = HandoffTargetType.HUMAN.value
        conversation.handoff_target_id = "support-queue"
        conversation.handoff_accepted_at = now

        manager = SessionManager(mock_db)
        summary = manager.get_session_summary(conversation)

        assert summary["handoff"] is not None
        assert summary["handoff"]["target_type"] == HandoffTargetType.HUMAN.value
        assert summary["handoff"]["target_id"] == "support-queue"
        assert summary["handoff"]["accepted_at"] is not None


class TestFactoryFunction:
    """Test the factory function."""

    def test_get_session_manager_returns_instance(self):
        """Test that factory function returns a SessionManager instance."""
        mock_db = Mock()
        manager = get_session_manager(mock_db)

        assert isinstance(manager, SessionManager)
        assert manager.db == mock_db
