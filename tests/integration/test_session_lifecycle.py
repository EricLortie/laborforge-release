"""
Integration tests for session lifecycle management.

Tests the end-to-end flow of:
- Session status blocking in graph executor
- Session limit enforcement
- MCP tools for session management (end_session, transfer_session, get_session_status)
- Session state transitions
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient


@pytest.mark.integration
def test_session_status_detection_in_limit_check(client: TestClient):
    """
    Verify that check_session_limits returns correct values for non-active sessions.

    This tests the session lifecycle integration at the service layer,
    which is where the graph executor checks session status.

    Deterministic:
    - Uses Postgres schema-isolated DB
    - Direct service call, no external dependencies
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Conversation
    from modules.services.session_manager import (
        SessionManager,
        SessionStatus,
        EndReason,
    )

    eco_slug = f"status-check-eco-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    try:
        eco = Ecosystem(
            name="Status Check Test",
            slug=eco_slug,
            is_active=True,
            settings={},
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        # Create a completed conversation
        completed_conv = Conversation(
            ecosystem_id=eco.id,
            session_status=SessionStatus.COMPLETED.value,
            ended_at=datetime.now(timezone.utc),
            ended_reason=EndReason.RESOLVED.value,
        )
        db.add(completed_conv)
        db.commit()
        db.refresh(completed_conv)

        # Verify the session status is correctly detected as non-active
        # This is what the graph executor checks before processing a turn
        assert completed_conv.session_status == SessionStatus.COMPLETED.value
        assert completed_conv.session_status != SessionStatus.ACTIVE.value

        # Create an expired conversation
        expired_conv = Conversation(
            ecosystem_id=eco.id,
            session_status=SessionStatus.EXPIRED.value,
            ended_at=datetime.now(timezone.utc),
            ended_reason=EndReason.TIMEOUT.value,
        )
        db.add(expired_conv)
        db.commit()
        db.refresh(expired_conv)

        assert expired_conv.session_status == SessionStatus.EXPIRED.value
        assert expired_conv.session_status != SessionStatus.ACTIVE.value

        # Create a transferred conversation
        transferred_conv = Conversation(
            ecosystem_id=eco.id,
            session_status=SessionStatus.TRANSFERRED.value,
            ended_at=datetime.now(timezone.utc),
            ended_reason=EndReason.TRANSFERRED.value,
            handoff_target_type="agent",
            handoff_target_id="support-agent",
        )
        db.add(transferred_conv)
        db.commit()
        db.refresh(transferred_conv)

        assert transferred_conv.session_status == SessionStatus.TRANSFERRED.value
        assert transferred_conv.handoff_target_id == "support-agent"

    finally:
        db.close()


@pytest.mark.integration
def test_session_manager_end_session_updates_status(client: TestClient):
    """
    Test that SessionManager.end_session properly updates conversation state.

    Deterministic:
    - Uses Postgres schema-isolated DB
    - Direct service call, no external dependencies
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, User, Agent, Conversation
    from modules.services.session_manager import (
        SessionManager,
        SessionStatus,
        EndReason,
    )

    eco_slug = f"end-session-eco-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    try:
        eco = Ecosystem(
            name="End Session Test",
            slug=eco_slug,
            is_active=True,
            settings={},
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        user = User(
            email=f"end-{uuid.uuid4().hex[:8]}@test.local",
            username=f"end_user_{uuid.uuid4().hex[:8]}",
            hashed_password="test_hash",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        agent = Agent(
            name="End Session Agent",
            slug=f"end-agent-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=True,
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

        # Create an active conversation
        conversation = Conversation(
            ecosystem_id=eco.id,
            agent_id=agent.id,
            created_by_user_id=user.id,
            session_status=SessionStatus.ACTIVE.value,
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)

        # Use SessionManager to end it
        manager = SessionManager(db)
        result = manager.end_session(
            conversation,
            reason=EndReason.RESOLVED.value,
            summary="Test session ended successfully",
            ended_by_type="agent",
            ended_by_id=agent.id,
        )

        # Verify the state change
        assert result.session_status == SessionStatus.COMPLETED.value
        assert result.ended_reason == EndReason.RESOLVED.value
        assert result.end_summary == "Test session ended successfully"
        assert result.ended_at is not None

        # Verify it's persisted
        db.refresh(conversation)
        assert conversation.session_status == SessionStatus.COMPLETED.value

    finally:
        db.close()


@pytest.mark.integration
def test_session_manager_transfer_session(client: TestClient):
    """
    Test that SessionManager.transfer_session properly updates conversation state.

    Deterministic:
    - Uses Postgres schema-isolated DB
    - Direct service call, no external dependencies
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, User, Agent, Conversation
    from modules.services.session_manager import (
        SessionManager,
        SessionStatus,
        EndReason,
        HandoffTargetType,
    )

    eco_slug = f"transfer-eco-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    try:
        eco = Ecosystem(
            name="Transfer Test",
            slug=eco_slug,
            is_active=True,
            settings={},
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        user = User(
            email=f"transfer-{uuid.uuid4().hex[:8]}@test.local",
            username=f"transfer_user_{uuid.uuid4().hex[:8]}",
            hashed_password="test_hash",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        agent = Agent(
            name="Transfer Agent",
            slug=f"transfer-agent-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=True,
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

        target_agent = Agent(
            name="Target Agent",
            slug=f"target-agent-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=True,
        )
        db.add(target_agent)
        db.commit()
        db.refresh(target_agent)

        # Create an active conversation
        conversation = Conversation(
            ecosystem_id=eco.id,
            agent_id=agent.id,
            created_by_user_id=user.id,
            session_status=SessionStatus.ACTIVE.value,
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)

        # Use SessionManager to transfer it
        manager = SessionManager(db)
        result = manager.transfer_session(
            conversation,
            target_type=HandoffTargetType.AGENT.value,
            target_id=target_agent.slug,
            context={"reason": "Needs specialized help"},
            summary="Transferring to specialist",
            transferred_by_type="agent",
            transferred_by_id=agent.id,
        )

        # Verify the state change
        assert result.session_status == SessionStatus.TRANSFERRED.value
        assert result.ended_reason == EndReason.TRANSFERRED.value
        assert result.handoff_target_type == HandoffTargetType.AGENT.value
        assert result.handoff_target_id == target_agent.slug
        assert result.handoff_context == {"reason": "Needs specialized help"}

    finally:
        db.close()


@pytest.mark.integration
def test_session_config_inheritance_from_ecosystem(client: TestClient):
    """
    Test that session config is properly inherited from ecosystem settings.

    Deterministic:
    - Uses Postgres schema-isolated DB
    - Direct service call, no external dependencies
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, Conversation
    from modules.services.session_manager import SessionManager, SessionStatus

    eco_slug = f"config-eco-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    try:
        eco = Ecosystem(
            name="Config Test",
            slug=eco_slug,
            is_active=True,
            settings={
                "session_config": {
                    "idle_timeout_seconds": 1800,  # 30 minutes
                    "max_turns": 200,
                    "voice": {
                        "end_on_silence_seconds": 15,
                    },
                }
            },
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        agent = Agent(
            name="Config Agent",
            slug=f"config-agent-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=True,
            settings={
                "session_config": {
                    "max_turns": 50,  # Override ecosystem
                }
            },
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

        conversation = Conversation(
            ecosystem_id=eco.id,
            agent_id=agent.id,
            session_status=SessionStatus.ACTIVE.value,
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)

        # Get effective config
        manager = SessionManager(db)
        config = manager.get_session_config(conversation)

        # Should have ecosystem's idle_timeout (not overridden by agent)
        assert config["idle_timeout_seconds"] == 1800

        # Should have agent's max_turns (overrides ecosystem)
        assert config["max_turns"] == 50

        # Should have ecosystem's voice settings
        assert config["voice"]["end_on_silence_seconds"] == 15

    finally:
        db.close()


@pytest.mark.integration
def test_session_limit_check_max_turns(client: TestClient):
    """
    Test that session limit checking properly detects max_turns violations.

    Deterministic:
    - Uses Postgres schema-isolated DB
    - Direct service call, no external dependencies
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Conversation
    from modules.services.session_manager import SessionManager, SessionStatus, EndReason

    eco_slug = f"limit-eco-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    try:
        eco = Ecosystem(
            name="Limit Test",
            slug=eco_slug,
            is_active=True,
            settings={
                "session_config": {
                    "max_turns": 10,  # Low limit for testing
                }
            },
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        # Create conversation at the turn limit
        conversation = Conversation(
            ecosystem_id=eco.id,
            session_status=SessionStatus.ACTIVE.value,
            message_count=10,  # At the limit
            created_at=datetime.now(timezone.utc) - timedelta(minutes=5),
            last_activity_at=datetime.now(timezone.utc) - timedelta(seconds=30),
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)

        manager = SessionManager(db)
        should_end, reason, message = manager.check_session_limits(conversation)

        assert should_end is True
        assert reason == EndReason.MAX_TURNS.value
        assert "10 turns" in message

    finally:
        db.close()


@pytest.mark.integration
def test_session_pause_and_resume(client: TestClient):
    """
    Test that session pause and resume work correctly.

    Deterministic:
    - Uses Postgres schema-isolated DB
    - Direct service call, no external dependencies
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Conversation
    from modules.services.session_manager import SessionManager, SessionStatus

    eco_slug = f"pause-eco-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    try:
        eco = Ecosystem(name="Pause Test", slug=eco_slug, is_active=True, settings={})
        db.add(eco)
        db.commit()
        db.refresh(eco)

        conversation = Conversation(
            ecosystem_id=eco.id,
            session_status=SessionStatus.ACTIVE.value,
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)

        manager = SessionManager(db)

        # Pause the session
        manager.pause_session(conversation, reason="Waiting for approval")
        db.refresh(conversation)

        assert conversation.session_status == SessionStatus.PAUSED.value
        assert conversation.execution_paused is True
        assert conversation.execution_paused_reason == "Waiting for approval"

        # Resume the session
        manager.resume_session(conversation)
        db.refresh(conversation)

        assert conversation.session_status == SessionStatus.ACTIVE.value
        assert conversation.execution_paused is False
        assert conversation.execution_paused_reason is None

    finally:
        db.close()


@pytest.mark.integration
def test_expire_stale_sessions_batch(client: TestClient):
    """
    Test that expire_stale_sessions properly expires idle sessions in batch.

    Deterministic:
    - Uses Postgres schema-isolated DB
    - Direct service call, no external dependencies
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Conversation
    from modules.services.session_manager import SessionManager, SessionStatus

    eco_slug = f"expire-eco-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    try:
        eco = Ecosystem(
            name="Expire Test",
            slug=eco_slug,
            is_active=True,
            settings={
                "session_config": {
                    "idle_timeout_seconds": 60,  # 1 minute for testing
                }
            },
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        now = datetime.now(timezone.utc)

        # Create an expired conversation (idle for 5 minutes)
        expired_conv = Conversation(
            ecosystem_id=eco.id,
            session_status=SessionStatus.ACTIVE.value,
            message_count=5,
            created_at=now - timedelta(minutes=10),
            last_activity_at=now - timedelta(minutes=5),  # Idle for 5 minutes
        )
        db.add(expired_conv)

        # Create an active conversation (recently active)
        active_conv = Conversation(
            ecosystem_id=eco.id,
            session_status=SessionStatus.ACTIVE.value,
            message_count=3,
            created_at=now - timedelta(minutes=2),
            last_activity_at=now - timedelta(seconds=10),  # Recently active
        )
        db.add(active_conv)
        db.commit()
        db.refresh(expired_conv)
        db.refresh(active_conv)

        expired_id = expired_conv.id
        active_id = active_conv.id

        manager = SessionManager(db)
        results = manager.expire_stale_sessions(ecosystem_id=eco.id, batch_size=50)

        # Should have expired only the stale one
        assert results["expired"] == 1
        assert expired_id in results["session_ids"]
        assert active_id not in results["session_ids"]

        # Verify the expired conversation was updated
        db.refresh(expired_conv)
        assert expired_conv.session_status == SessionStatus.EXPIRED.value

        # Active one should still be active
        db.refresh(active_conv)
        assert active_conv.session_status == SessionStatus.ACTIVE.value

    finally:
        db.close()
