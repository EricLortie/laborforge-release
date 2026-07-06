"""
Unit tests for AgentDelegationService.

Tests task delegation lifecycle, queries, and statistics.
"""

import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem, AgentDelegation, AgentDelegationActivity
from modules.services.agent_delegation_service import (
    AgentDelegationService,
    DelegationStatus,
    DelegationPriority,
    DelegationTaskType,
)
from modules.database import SessionLocal


@pytest.fixture
def db():
    """Database session for tests."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


@pytest.fixture
def test_ecosystem(db: Session):
    """Get or create a test ecosystem."""
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == "test-delegation").first()
    if not ecosystem:
        ecosystem = Ecosystem(
            name="Test Delegation Ecosystem",
            slug="test-delegation",
            description="Ecosystem for delegation testing",
            access_level="private",
            is_active=True
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def delegator_agent(db: Session, test_ecosystem):
    """Create a delegator agent."""
    agent = db.query(Agent).filter(
        Agent.slug == "test-delegator",
        Agent.ecosystem_id == test_ecosystem.id
    ).first()
    if not agent:
        agent = Agent(
            name="Test Delegator",
            slug="test-delegator",
            persona="A test delegator agent",
            ecosystem_id=test_ecosystem.id,
            enabled=True,
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)
    return agent


@pytest.fixture
def assignee_agent(db: Session, test_ecosystem):
    """Create an assignee agent."""
    agent = db.query(Agent).filter(
        Agent.slug == "test-assignee",
        Agent.ecosystem_id == test_ecosystem.id
    ).first()
    if not agent:
        agent = Agent(
            name="Test Assignee",
            slug="test-assignee",
            persona="A test assignee agent",
            ecosystem_id=test_ecosystem.id,
            enabled=True,
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)
    return agent


@pytest.fixture
def delegation_service(db: Session, test_ecosystem):
    """Create a delegation service instance."""
    return AgentDelegationService(db, test_ecosystem.id)


class TestDelegationCreation:
    """Tests for creating delegations."""

    @pytest.mark.unit
    def test_create_delegation_basic(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Test creating a basic delegation."""
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="Test Task",
            description="A test task description",
        )

        try:
            assert delegation.id is not None
            assert delegation.delegation_id.startswith("del_")
            assert delegation.title == "Test Task"
            assert delegation.status == DelegationStatus.PENDING
            assert delegation.delegator_agent_id == delegator_agent.id
            assert delegation.assignee_agent_id == assignee_agent.id
        finally:
            db.delete(delegation)
            db.commit()

    @pytest.mark.unit
    def test_create_delegation_with_auto_accept(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Test creating a delegation with auto_accept."""
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="Auto-Accepted Task",
            auto_accept=True,
        )

        try:
            assert delegation.status == DelegationStatus.ACCEPTED
            assert delegation.accepted_at is not None
        finally:
            db.delete(delegation)
            db.commit()

    @pytest.mark.unit
    def test_create_delegation_with_priority(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Test creating a delegation with custom priority."""
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="High Priority Task",
            priority=DelegationPriority.HIGH,
        )

        try:
            assert delegation.priority == DelegationPriority.HIGH
        finally:
            db.delete(delegation)
            db.commit()

    @pytest.mark.unit
    def test_create_delegation_with_due_date(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Test creating a delegation with due_in_hours."""
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="Deadline Task",
            due_in_hours=24,
        )

        try:
            assert delegation.due_at is not None
            # Due date should be approximately 24 hours from now
            expected_due = datetime.now(timezone.utc) + timedelta(hours=24)
            diff = abs((delegation.due_at - expected_due).total_seconds())
            assert diff < 60  # Within 1 minute
        finally:
            db.delete(delegation)
            db.commit()

    @pytest.mark.unit
    def test_create_delegation_cannot_delegate_to_self(
        self, delegation_service, delegator_agent
    ):
        """Test that agent cannot delegate to themselves."""
        with pytest.raises(ValueError, match="Cannot delegate to self"):
            delegation_service.create_delegation(
                delegator_agent_id=delegator_agent.id,
                assignee_agent_id=delegator_agent.id,
                title="Self Task",
            )


class TestDelegationLifecycle:
    """Tests for delegation lifecycle management."""

    @pytest.fixture
    def sample_delegation(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Create a sample delegation for lifecycle tests."""
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="Lifecycle Test Task",
        )
        yield delegation
        try:
            db.delete(delegation)
            db.commit()
        except Exception:
            db.rollback()

    @pytest.mark.unit
    def test_accept_delegation(
        self, delegation_service, sample_delegation, assignee_agent
    ):
        """Test accepting a delegation."""
        result = delegation_service.accept_delegation(
            sample_delegation.id,
            assignee_agent.id,
            comment="Happy to help!",
        )

        assert result.status == DelegationStatus.ACCEPTED
        assert result.accepted_at is not None

    @pytest.mark.unit
    def test_start_delegation(
        self, delegation_service, sample_delegation, assignee_agent
    ):
        """Test starting work on a delegation."""
        # Accept first
        delegation_service.accept_delegation(sample_delegation.id, assignee_agent.id)

        # Start work
        result = delegation_service.start_delegation(
            sample_delegation.id,
            assignee_agent.id,
        )

        assert result.status == DelegationStatus.IN_PROGRESS
        assert result.started_at is not None

    @pytest.mark.unit
    def test_complete_delegation(
        self, delegation_service, sample_delegation, assignee_agent
    ):
        """Test completing a delegation."""
        # Accept and start
        delegation_service.accept_delegation(sample_delegation.id, assignee_agent.id)
        delegation_service.start_delegation(sample_delegation.id, assignee_agent.id)

        # Complete
        result = delegation_service.complete_delegation(
            sample_delegation.id,
            assignee_agent.id,
            result_summary="Task completed successfully",
            output_data={"result": "success"},
        )

        assert result.status == DelegationStatus.COMPLETED
        assert result.completed_at is not None
        assert result.result_summary == "Task completed successfully"
        assert result.progress_percent == 100

    @pytest.mark.unit
    def test_decline_delegation(
        self, delegation_service, sample_delegation, assignee_agent
    ):
        """Test declining a delegation."""
        result = delegation_service.decline_delegation(
            sample_delegation.id,
            assignee_agent.id,
            reason="Too busy right now",
        )

        assert result.status == DelegationStatus.DECLINED

    @pytest.mark.unit
    def test_cancel_delegation(
        self, delegation_service, sample_delegation, delegator_agent
    ):
        """Test cancelling a delegation."""
        result = delegation_service.cancel_delegation(
            sample_delegation.id,
            delegator_agent.id,
            reason="Plans changed",
        )

        assert result.status == DelegationStatus.CANCELLED

    @pytest.mark.unit
    def test_wrong_agent_cannot_accept(
        self, delegation_service, sample_delegation, delegator_agent
    ):
        """Test that only assignee can accept."""
        with pytest.raises(ValueError, match="Only the assignee"):
            delegation_service.accept_delegation(
                sample_delegation.id,
                delegator_agent.id,  # Wrong agent
            )

    @pytest.mark.unit
    def test_wrong_agent_cannot_cancel(
        self, delegation_service, sample_delegation, assignee_agent
    ):
        """Test that only delegator can cancel."""
        with pytest.raises(ValueError, match="Only the delegator"):
            delegation_service.cancel_delegation(
                sample_delegation.id,
                assignee_agent.id,  # Wrong agent
            )


class TestProgressAndFeedback:
    """Tests for progress updates and feedback."""

    @pytest.fixture
    def in_progress_delegation(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Create an in-progress delegation."""
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="Progress Test Task",
            auto_accept=True,
        )
        delegation_service.start_delegation(delegation.id, assignee_agent.id)
        yield delegation
        try:
            db.delete(delegation)
            db.commit()
        except Exception:
            db.rollback()

    @pytest.mark.unit
    def test_update_progress(
        self, delegation_service, in_progress_delegation, assignee_agent
    ):
        """Test updating progress."""
        result = delegation_service.update_progress(
            in_progress_delegation.id,
            assignee_agent.id,
            progress_percent=50,
            progress_notes="Halfway done",
        )

        assert result.progress_percent == 50
        assert result.progress_notes == "Halfway done"

    @pytest.mark.unit
    def test_progress_clamped_to_range(
        self, delegation_service, in_progress_delegation, assignee_agent
    ):
        """Test that progress is clamped to 0-100."""
        # Over 100
        result = delegation_service.update_progress(
            in_progress_delegation.id,
            assignee_agent.id,
            progress_percent=150,
        )
        assert result.progress_percent == 100

        # Under 0
        result = delegation_service.update_progress(
            in_progress_delegation.id,
            assignee_agent.id,
            progress_percent=-10,
        )
        assert result.progress_percent == 0

    @pytest.mark.unit
    def test_provide_feedback(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Test providing feedback on completed delegation."""
        # Create and complete a delegation
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="Feedback Test Task",
            auto_accept=True,
        )
        delegation_service.complete_delegation(
            delegation.id,
            assignee_agent.id,
            result_summary="Done",
        )

        try:
            # Provide feedback
            result = delegation_service.provide_feedback(
                delegation.id,
                delegator_agent.id,
                feedback="Great work!",
                rating=5,
            )

            assert result.delegator_feedback == "Great work!"
            assert result.feedback_rating == 5
        finally:
            db.delete(delegation)
            db.commit()


class TestQueries:
    """Tests for delegation queries."""

    @pytest.mark.unit
    def test_get_delegations_created_by(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Test getting delegations created by an agent."""
        # Create a delegation
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="Query Test Task",
        )

        try:
            results = delegation_service.get_delegations_created_by(delegator_agent.id)
            assert len(results) >= 1
            assert any(d.id == delegation.id for d in results)
        finally:
            db.delete(delegation)
            db.commit()

    @pytest.mark.unit
    def test_get_delegations_assigned_to(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Test getting delegations assigned to an agent."""
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="Assigned Test Task",
        )

        try:
            results = delegation_service.get_delegations_assigned_to(assignee_agent.id)
            assert len(results) >= 1
            assert any(d.id == delegation.id for d in results)
        finally:
            db.delete(delegation)
            db.commit()

    @pytest.mark.unit
    def test_get_pending_delegations_for_agent(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Test getting pending delegations for an agent."""
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="Pending Test Task",
        )

        try:
            results = delegation_service.get_pending_delegations_for_agent(
                assignee_agent.id
            )
            assert len(results) >= 1
            assert all(d.status == DelegationStatus.PENDING for d in results)
        finally:
            db.delete(delegation)
            db.commit()


class TestStatistics:
    """Tests for delegation statistics."""

    @pytest.mark.unit
    def test_get_delegation_statistics(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Test getting delegation statistics."""
        # Create and complete a delegation
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="Stats Test Task",
            auto_accept=True,
        )
        delegation_service.complete_delegation(
            delegation.id,
            assignee_agent.id,
            result_summary="Done",
        )

        try:
            stats = delegation_service.get_delegation_statistics(
                agent_id=delegator_agent.id,
                days=30,
            )

            assert "total" in stats
            assert "by_status" in stats
            assert "completed" in stats
            assert stats["period_days"] == 30
        finally:
            db.delete(delegation)
            db.commit()


class TestActivityLogging:
    """Tests for delegation activity logging."""

    @pytest.mark.unit
    def test_activities_logged_on_status_change(
        self, db, delegation_service, delegator_agent, assignee_agent
    ):
        """Test that activities are logged on status changes."""
        delegation = delegation_service.create_delegation(
            delegator_agent_id=delegator_agent.id,
            assignee_agent_id=assignee_agent.id,
            title="Activity Test Task",
        )

        try:
            # Accept
            delegation_service.accept_delegation(delegation.id, assignee_agent.id)

            # Get activities
            activities = delegation_service.get_delegation_activities(delegation.id)

            assert len(activities) >= 2  # created + accepted
            activity_types = [a.activity_type for a in activities]
            assert "created" in activity_types
            assert "status_changed" in activity_types
        finally:
            db.delete(delegation)
            db.commit()
