"""
Unit tests for Collaboration MCP Server delegation and agent messaging tools.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem, AgentDelegation, Message
from modules.database import SessionLocal
from modules.mcp_servers.collaboration.server import CollaborationServer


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
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == "test-collab-mcp").first()
    if not ecosystem:
        ecosystem = Ecosystem(
            name="Test Collab MCP Ecosystem",
            slug="test-collab-mcp",
            description="Ecosystem for collaboration MCP testing",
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
        Agent.slug == "mcp-delegator",
        Agent.ecosystem_id == test_ecosystem.id
    ).first()
    if not agent:
        agent = Agent(
            name="MCP Delegator",
            slug="mcp-delegator",
            persona="A test delegator",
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
        Agent.slug == "mcp-assignee",
        Agent.ecosystem_id == test_ecosystem.id
    ).first()
    if not agent:
        agent = Agent(
            name="MCP Assignee",
            slug="mcp-assignee",
            persona="A test assignee",
            ecosystem_id=test_ecosystem.id,
            enabled=True,
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)
    return agent


@pytest.fixture
def collab_server():
    """Create a CollaborationServer instance."""
    return CollaborationServer()


class TestDelegateTask:
    """Tests for delegate_task MCP tool."""

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_delegate_task_success(
        self, collab_server, test_ecosystem, delegator_agent, assignee_agent, db
    ):
        """Test successful task delegation."""
        result = await collab_server._delegate_task(
            assignee_agent_id=assignee_agent.id,
            title="MCP Test Task",
            description="Testing delegation via MCP",
            task_type="general",
            priority="normal",
            ecosystem_id=test_ecosystem.id,
            agent_id=delegator_agent.id,
        )

        assert result["status"] == "success"
        assert "delegation" in result
        assert result["delegation"]["title"] == "MCP Test Task"
        assert result["delegation"]["status"] == "accepted"  # auto_accept default

        # Cleanup
        delegation = db.query(AgentDelegation).filter(
            AgentDelegation.id == result["delegation"]["id"]
        ).first()
        if delegation:
            db.delete(delegation)
            db.commit()

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_delegate_task_missing_title(
        self, collab_server, test_ecosystem, delegator_agent, assignee_agent
    ):
        """Test error when title is missing."""
        result = await collab_server._delegate_task(
            assignee_agent_id=assignee_agent.id,
            title="",
            ecosystem_id=test_ecosystem.id,
            agent_id=delegator_agent.id,
        )

        assert result["status"] == "error"
        assert "title is required" in result["error"]

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_delegate_task_to_self(
        self, collab_server, test_ecosystem, delegator_agent
    ):
        """Test error when delegating to self."""
        result = await collab_server._delegate_task(
            assignee_agent_id=delegator_agent.id,
            title="Self Task",
            ecosystem_id=test_ecosystem.id,
            agent_id=delegator_agent.id,
        )

        assert result["status"] == "error"
        assert "yourself" in result["error"].lower()


class TestGetMyDelegations:
    """Tests for get_my_delegations MCP tool."""

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_get_my_delegations(
        self, collab_server, test_ecosystem, delegator_agent, assignee_agent, db
    ):
        """Test getting delegations created by agent."""
        # Create a delegation first
        create_result = await collab_server._delegate_task(
            assignee_agent_id=assignee_agent.id,
            title="Query Test Task",
            ecosystem_id=test_ecosystem.id,
            agent_id=delegator_agent.id,
        )

        try:
            result = await collab_server._get_my_delegations(
                ecosystem_id=test_ecosystem.id,
                agent_id=delegator_agent.id,
            )

            assert result["status"] == "success"
            assert "delegations" in result
            assert result["as_role"] == "delegator"
        finally:
            if create_result["status"] == "success":
                delegation = db.query(AgentDelegation).filter(
                    AgentDelegation.id == create_result["delegation"]["id"]
                ).first()
                if delegation:
                    db.delete(delegation)
                    db.commit()


class TestGetMyAssignedTasks:
    """Tests for get_my_assigned_tasks MCP tool."""

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_get_my_assigned_tasks(
        self, collab_server, test_ecosystem, delegator_agent, assignee_agent, db
    ):
        """Test getting tasks assigned to agent."""
        # Create a delegation first
        create_result = await collab_server._delegate_task(
            assignee_agent_id=assignee_agent.id,
            title="Assigned Task Test",
            ecosystem_id=test_ecosystem.id,
            agent_id=delegator_agent.id,
        )

        try:
            result = await collab_server._get_my_assigned_tasks(
                ecosystem_id=test_ecosystem.id,
                agent_id=assignee_agent.id,
            )

            assert result["status"] == "success"
            assert "delegations" in result
            assert result["as_role"] == "assignee"
        finally:
            if create_result["status"] == "success":
                delegation = db.query(AgentDelegation).filter(
                    AgentDelegation.id == create_result["delegation"]["id"]
                ).first()
                if delegation:
                    db.delete(delegation)
                    db.commit()


class TestDelegationLifecycleTools:
    """Tests for delegation lifecycle MCP tools."""

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_accept_delegation(
        self, collab_server, test_ecosystem, delegator_agent, assignee_agent, db
    ):
        """Test accepting a delegation via MCP."""
        # Create a pending delegation first
        create_result = await collab_server._delegate_task(
            assignee_agent_id=assignee_agent.id,
            title="Lifecycle MCP Test",
            auto_accept=False,  # Keep pending
            ecosystem_id=test_ecosystem.id,
            agent_id=delegator_agent.id,
        )
        delegation_id = create_result["delegation"]["id"]

        try:
            result = await collab_server._accept_delegation(
                delegation_id=delegation_id,
                ecosystem_id=test_ecosystem.id,
                agent_id=assignee_agent.id,
            )

            assert result["status"] == "success"
            assert result["delegation"]["status"] == "accepted"
        finally:
            delegation = db.query(AgentDelegation).filter(
                AgentDelegation.id == delegation_id
            ).first()
            if delegation:
                db.delete(delegation)
                db.commit()

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_complete_delegation(
        self, collab_server, test_ecosystem, delegator_agent, assignee_agent, db
    ):
        """Test completing a delegation via MCP."""
        # Create an auto-accepted delegation
        create_result = await collab_server._delegate_task(
            assignee_agent_id=assignee_agent.id,
            title="Complete Test",
            auto_accept=True,
            ecosystem_id=test_ecosystem.id,
            agent_id=delegator_agent.id,
        )

        try:
            delegation_id = create_result["delegation"]["id"]

            # Complete it
            result = await collab_server._complete_delegation(
                delegation_id=delegation_id,
                result_summary="Task completed via MCP",
                ecosystem_id=test_ecosystem.id,
                agent_id=assignee_agent.id,
            )

            assert result["status"] == "success"
            assert result["delegation"]["status"] == "completed"
        finally:
            delegation = db.query(AgentDelegation).filter(
                AgentDelegation.id == create_result["delegation"]["id"]
            ).first()
            if delegation:
                db.delete(delegation)
                db.commit()

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_update_progress(
        self, collab_server, test_ecosystem, delegator_agent, assignee_agent, db
    ):
        """Test updating progress via MCP."""
        # Create an auto-accepted delegation
        create_result = await collab_server._delegate_task(
            assignee_agent_id=assignee_agent.id,
            title="Progress Test",
            auto_accept=True,
            ecosystem_id=test_ecosystem.id,
            agent_id=delegator_agent.id,
        )

        try:
            delegation_id = create_result["delegation"]["id"]

            # Update progress
            result = await collab_server._update_delegation_progress(
                delegation_id=delegation_id,
                progress_percent=50,
                progress_notes="Halfway there",
                ecosystem_id=test_ecosystem.id,
                agent_id=assignee_agent.id,
            )

            assert result["status"] == "success"
            assert result["delegation"]["progress_percent"] == 50
        finally:
            delegation = db.query(AgentDelegation).filter(
                AgentDelegation.id == create_result["delegation"]["id"]
            ).first()
            if delegation:
                db.delete(delegation)
                db.commit()


class TestDelegationStatistics:
    """Tests for delegation statistics MCP tool."""

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_get_delegation_statistics(
        self, collab_server, test_ecosystem, delegator_agent
    ):
        """Test getting delegation statistics."""
        result = await collab_server._get_delegation_statistics(
            ecosystem_id=test_ecosystem.id,
            agent_id=delegator_agent.id,
            days=30,
        )

        assert result["status"] == "success"
        assert "statistics" in result
        stats = result["statistics"]
        assert "total" in stats
        assert "by_status" in stats
        assert "period_days" in stats


class TestAgentMessagingTools:
    """Tests for direct agent messaging helpers."""

    @staticmethod
    def _build_mock_db(target_agent, source_agent, latest_response=None):
        """Create a session mock that serves the invoke/send message flows."""

        mock_db = MagicMock()

        agent_results = [target_agent, source_agent]

        def query_side_effect(model):
            query = MagicMock()

            if model is Agent:
                query.filter.return_value.first.side_effect = lambda: agent_results.pop(0)
                return query

            if model is Message:
                query.filter.return_value.order_by.return_value.first.return_value = latest_response
                return query

            return query

        def refresh_side_effect(obj):
            if getattr(obj, "id", None):
                return
            if obj.__class__.__name__ == "Conversation":
                obj.id = 1001
            else:
                obj.id = 2002

        mock_db.query.side_effect = query_side_effect
        mock_db.refresh.side_effect = refresh_side_effect
        mock_db.commit = MagicMock()
        mock_db.add = MagicMock()
        mock_db.close = MagicMock()
        return mock_db

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_invoke_agent_times_out_cleanly(self):
        """invoke_agent should return an MCP error payload instead of hanging transport."""

        # ``invoke_agent`` now routes through agent_resolution_service →
        # availability.get_availability_state, which reads consent_status,
        # lifecycle_status, and consent_required. Stub agents need these
        # populated to look "available" to the new helper.
        target_agent = SimpleNamespace(
            id=2,
            name="Target Agent",
            slug="target-agent",
            enabled=True,
            consent_status="consented",
            consent_required=True,
            lifecycle_status="active",
        )
        source_agent = SimpleNamespace(
            id=1,
            name="Source Agent",
            slug="source-agent",
            enabled=True,
            consent_status="consented",
            consent_required=True,
            lifecycle_status="active",
        )
        mock_db = self._build_mock_db(target_agent, source_agent)

        class SlowExecutor:
            def __init__(self, _db):
                self._db = _db

            async def execute_turn(self, **_kwargs):
                await asyncio.sleep(2)
                if False:
                    yield {}

        with patch("modules.database.SessionLocal", return_value=mock_db), patch(
            "modules.conversations.graph_executor.ConversationGraphExecutor",
            SlowExecutor,
        ):
            result = await CollaborationServer()._invoke_agent(
                message="Please reply",
                target_agent_id=2,
                ecosystem_id=1,
                agent_id=1,
                timeout_seconds=1,
            )

        assert result["status"] == "error"
        assert "timed out" in result["error"].lower()
        assert result["conversation_id"] == 1001

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_invoke_agent_uses_persisted_response_when_no_tokens_streamed(self):
        """invoke_agent should return the saved assistant message even when no token chunks are emitted."""

        # ``invoke_agent`` now routes through agent_resolution_service →
        # availability.get_availability_state, which reads consent_status,
        # lifecycle_status, and consent_required. Stub agents need these
        # populated to look "available" to the new helper.
        target_agent = SimpleNamespace(
            id=2,
            name="Target Agent",
            slug="target-agent",
            enabled=True,
            consent_status="consented",
            consent_required=True,
            lifecycle_status="active",
        )
        source_agent = SimpleNamespace(
            id=1,
            name="Source Agent",
            slug="source-agent",
            enabled=True,
            consent_status="consented",
            consent_required=True,
            lifecycle_status="active",
        )
        latest_response = SimpleNamespace(content="ACK")
        mock_db = self._build_mock_db(target_agent, source_agent, latest_response=latest_response)
        call_kwargs = {}

        class SilentExecutor:
            def __init__(self, _db):
                self._db = _db

            async def execute_turn(self, **kwargs):
                call_kwargs.update(kwargs)
                if False:
                    yield {}

        with patch("modules.database.SessionLocal", return_value=mock_db), patch(
            "modules.conversations.graph_executor.ConversationGraphExecutor",
            SilentExecutor,
        ):
            result = await CollaborationServer()._invoke_agent(
                message="Reply with ACK",
                target_agent_id=2,
                ecosystem_id=1,
                agent_id=1,
                timeout_seconds=5,
            )

        assert result["status"] == "success"
        assert result["response"] == "ACK"
        assert call_kwargs["persist_user_message"] is False
        assert call_kwargs["source_user_message_id"] == 2002
