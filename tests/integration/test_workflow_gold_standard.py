"""
Integration tests for Workflow Gold Standard features (Phase 10).

Tests:
- Workflow testing/validation
- Workflow creation via MCP
- Approval workflow
- Agent workflow assignment
- Self-healing (auto-rollback, circuit breaker)
"""

import pytest
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from sqlalchemy.orm import Session

from modules.models import (
    LangGraphWorkflow, WorkflowExecution, WorkflowTestRun,
    WorkflowApproval, AgentWorkflowAssignment, Ecosystem, Agent, User
)
from modules.database import SessionLocal


@pytest.fixture
def db_session():
    """Create a database session for tests."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def test_ecosystem(db_session):
    """Get or create test ecosystem."""
    ecosystem = db_session.query(Ecosystem).filter_by(id=1).first()
    if not ecosystem:
        ecosystem = Ecosystem(
            id=1,
            name="Test Ecosystem",
            slug="test-ecosystem",
            is_active=True,
            created_at=datetime.now(timezone.utc)
        )
        db_session.add(ecosystem)
        db_session.commit()
    return ecosystem


@pytest.fixture
def test_agent(db_session, test_ecosystem):
    """Get or create test agent."""
    agent = db_session.query(Agent).filter_by(slug="test-agent-gold").first()
    if not agent:
        agent = Agent(
            ecosystem_id=test_ecosystem.id,
            name="Test Agent Gold",
            slug="test-agent-gold",
            enabled=True,
        )
        db_session.add(agent)
        db_session.commit()
    return agent


@pytest.fixture
def test_workflow(db_session, test_ecosystem):
    """Create a test workflow."""
    workflow = LangGraphWorkflow(
        ecosystem_id=test_ecosystem.id,
        name="Gold Standard Test Workflow",
        slug=f"gold-test-{datetime.now().timestamp()}",
        description="Test workflow for gold standard features",
        is_active=True,
        reactflow_definition={
            "nodes": [
                {
                    "id": "trigger",
                    "type": "manual_trigger",
                    "data": {"type": "manual_trigger", "label": "Start", "config": {}}
                },
                {
                    "id": "log1",
                    "type": "log",
                    "data": {"type": "log", "label": "Log", "config": {"message": "Test"}}
                }
            ],
            "edges": [{"id": "e1", "source": "trigger", "target": "log1"}]
        },
        langgraph_definition={
            "nodes": [
                {"id": "trigger", "type": "manual_trigger", "name": "Start"},
                {"id": "log1", "type": "log", "name": "Log"}
            ],
            "edges": [{"source": "trigger", "target": "log1"}]
        },
        input_schema={"type": "object", "properties": {"message": {"type": "string"}}},
    )
    db_session.add(workflow)
    db_session.commit()
    db_session.refresh(workflow)
    yield workflow
    # Cleanup
    db_session.delete(workflow)
    db_session.commit()


class TestWorkflowTesting:
    """Tests for workflow testing service."""

    @pytest.mark.asyncio
    async def test_validate_workflow_definition(self, db_session, test_workflow, test_ecosystem):
        """Test workflow structure validation."""
        from modules.services.workflow_testing_service import WorkflowTestingService

        service = WorkflowTestingService(db_session, test_ecosystem.id)
        result = await service.validate_workflow_definition(test_workflow.id)

        assert result.status in ["passed", "warnings"]
        assert result.structure_valid is True
        assert result.nodes_analyzed == 2

    @pytest.mark.asyncio
    async def test_validate_workflow_input(self, db_session, test_workflow, test_ecosystem):
        """Test input validation."""
        from modules.services.workflow_testing_service import WorkflowTestingService

        service = WorkflowTestingService(db_session, test_ecosystem.id)

        # Valid input
        result = await service.validate_workflow_input(
            test_workflow.id,
            {"message": "Hello"}
        )
        assert result.validation_passed is True

    @pytest.mark.asyncio
    async def test_preview_execution(self, db_session, test_workflow, test_ecosystem):
        """Test execution preview."""
        from modules.services.workflow_testing_service import WorkflowTestingService

        service = WorkflowTestingService(db_session, test_ecosystem.id)
        result = await service.preview_execution(test_workflow.id)

        assert result.execution_preview is not None
        assert len(result.execution_preview) == 2  # trigger + log
        assert result.estimated_duration_ms is not None

    @pytest.mark.asyncio
    async def test_dry_run(self, db_session, test_workflow, test_ecosystem):
        """Test full dry-run."""
        from modules.services.workflow_testing_service import WorkflowTestingService

        service = WorkflowTestingService(db_session, test_ecosystem.id)
        result = await service.dry_run(test_workflow.id, {"message": "Test"})

        assert result.test_type == "dry_run"
        assert result.status in ["passed", "warnings"]

    def test_inspect_workflow_nodes(self, db_session, test_workflow, test_ecosystem):
        """Test node inspection."""
        from modules.services.workflow_testing_service import WorkflowTestingService

        service = WorkflowTestingService(db_session, test_ecosystem.id)
        result = service.inspect_workflow_nodes(test_workflow.id)

        assert result["total_nodes"] == 2
        assert result["total_edges"] == 1
        assert len(result["nodes"]) == 2


class TestWorkflowApproval:
    """Tests for workflow approval service."""

    @pytest.mark.asyncio
    async def test_request_approval(self, db_session, test_workflow, test_ecosystem):
        """Test creating approval request."""
        from modules.services.workflow_approval_service import WorkflowApprovalService

        # Enable approval requirement
        test_workflow.requires_approval = True
        db_session.commit()

        service = WorkflowApprovalService(db_session, test_ecosystem.id)
        result = await service.request_approval(
            workflow_id=test_workflow.id,
            approval_type="deployment",
            target_workspace="production",
            target_version=1,
            request_reason="Test deployment",
        )

        assert result.status == "pending"
        assert result.approval_type == "deployment"
        assert result.expires_at is not None

        # Cleanup
        db_session.delete(result)
        db_session.commit()

    def test_get_pending_approvals(self, db_session, test_workflow, test_ecosystem):
        """Test listing pending approvals."""
        from modules.services.workflow_approval_service import WorkflowApprovalService

        service = WorkflowApprovalService(db_session, test_ecosystem.id)
        approvals = service.get_pending_approvals()

        assert isinstance(approvals, list)


class TestAgentWorkflowAssignment:
    """Tests for agent workflow assignment."""

    def test_create_assignment(self, db_session, test_workflow, test_agent):
        """Test assigning workflow to agent."""
        assignment = AgentWorkflowAssignment(
            agent_id=test_agent.id,
            workflow_id=test_workflow.id,
            can_execute=True,
            can_modify=False,
            assignment_reason="Test assignment",
        )
        db_session.add(assignment)
        db_session.commit()
        db_session.refresh(assignment)

        assert assignment.id is not None
        assert assignment.can_execute is True
        assert assignment.can_modify is False

        # Cleanup
        db_session.delete(assignment)
        db_session.commit()

    def test_query_agent_assignments(self, db_session, test_workflow, test_agent):
        """Test querying agent's workflow assignments."""
        # Create assignment
        assignment = AgentWorkflowAssignment(
            agent_id=test_agent.id,
            workflow_id=test_workflow.id,
            can_execute=True,
        )
        db_session.add(assignment)
        db_session.commit()

        # Query
        assignments = db_session.query(AgentWorkflowAssignment).filter(
            AgentWorkflowAssignment.agent_id == test_agent.id
        ).all()

        assert len(assignments) >= 1

        # Cleanup
        db_session.delete(assignment)
        db_session.commit()


class TestSelfHealing:
    """Tests for self-healing service."""

    def test_enable_auto_rollback(self, db_session, test_workflow, test_ecosystem):
        """Test enabling auto-rollback."""
        from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

        service = WorkflowSelfHealingService(db_session, test_ecosystem.id)
        workflow = service.enable_auto_rollback(
            test_workflow.id,
            threshold=0.25,
            window_minutes=30,
        )

        assert workflow.auto_rollback_enabled is True
        assert float(workflow.auto_rollback_threshold) == 0.25
        assert workflow.auto_rollback_window_minutes == 30

    def test_enable_circuit_breaker(self, db_session, test_workflow, test_ecosystem):
        """Test enabling circuit breaker."""
        from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

        service = WorkflowSelfHealingService(db_session, test_ecosystem.id)
        workflow = service.enable_circuit_breaker(
            test_workflow.id,
            max_failures=3,
            reset_seconds=120,
        )

        assert workflow.circuit_breaker_enabled is True
        assert workflow.circuit_breaker_state == "closed"
        assert workflow.circuit_breaker_max_failures == 3
        assert workflow.circuit_breaker_reset_seconds == 120

    def test_circuit_breaker_state_transitions(self, db_session, test_workflow, test_ecosystem):
        """Test circuit breaker state transitions."""
        from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

        service = WorkflowSelfHealingService(db_session, test_ecosystem.id)

        # Enable with low threshold for testing
        service.enable_circuit_breaker(test_workflow.id, max_failures=2)

        # Record failures
        result1 = service.record_execution_result(test_workflow.id, success=False)
        assert result1["state_after"] == "closed"  # Not tripped yet

        result2 = service.record_execution_result(test_workflow.id, success=False)
        assert result2["state_after"] == "open"  # Tripped!

        # Check blocking
        is_blocked, state = service.check_circuit_breaker(test_workflow.id)
        assert is_blocked is True
        assert state == "open"

        # Reset manually
        service.reset_circuit_breaker(test_workflow.id)
        is_blocked, state = service.check_circuit_breaker(test_workflow.id)
        assert is_blocked is False
        assert state == "closed"

    def test_get_workflow_health(self, db_session, test_workflow, test_ecosystem):
        """Test getting workflow health status."""
        from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

        service = WorkflowSelfHealingService(db_session, test_ecosystem.id)
        health = service.get_workflow_health(test_workflow.id)

        assert "health_status" in health
        assert "failure_rate_1h" in health
        assert "failure_rate_24h" in health
        assert "auto_rollback" in health
        assert "circuit_breaker" in health

    def test_calculate_failure_rate(self, db_session, test_workflow, test_ecosystem):
        """Test failure rate calculation."""
        from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

        # Create some executions
        for i in range(5):
            status = "failed" if i < 2 else "completed"  # 40% failure rate
            execution = WorkflowExecution(
                workflow_id=test_workflow.id,
                ecosystem_id=test_ecosystem.id,
                status=status,
                trigger_type="test",
                input_state={},
            )
            db_session.add(execution)
        db_session.commit()

        service = WorkflowSelfHealingService(db_session, test_ecosystem.id)
        failure_rate = service._calculate_failure_rate(test_workflow.id, window_minutes=60)

        assert failure_rate == 0.4  # 2/5 = 40%

        # Cleanup
        db_session.query(WorkflowExecution).filter(
            WorkflowExecution.workflow_id == test_workflow.id
        ).delete()
        db_session.commit()


class TestWorkflowGoldStandardModels:
    """Tests for new model fields."""

    def test_workflow_self_healing_fields(self, db_session, test_ecosystem):
        """Test workflow has self-healing fields."""
        workflow = LangGraphWorkflow(
            ecosystem_id=test_ecosystem.id,
            name="Self Healing Test",
            slug=f"self-heal-{datetime.now().timestamp()}",
            is_active=True,
            auto_rollback_enabled=True,
            auto_rollback_threshold=Decimal("0.25"),
            auto_rollback_window_minutes=45,
            circuit_breaker_enabled=True,
            circuit_breaker_max_failures=10,
            circuit_breaker_reset_seconds=600,
            reactflow_definition={"nodes": [], "edges": []},
            langgraph_definition={"nodes": [], "edges": []},
        )
        db_session.add(workflow)
        db_session.commit()

        assert workflow.auto_rollback_enabled is True
        assert float(workflow.auto_rollback_threshold) == 0.25
        assert workflow.circuit_breaker_enabled is True
        assert workflow.circuit_breaker_state == "closed"

        # Cleanup
        db_session.delete(workflow)
        db_session.commit()

    def test_workflow_approval_model(self, db_session, test_workflow, test_ecosystem):
        """Test WorkflowApproval model."""
        approval = WorkflowApproval(
            workflow_id=test_workflow.id,
            ecosystem_id=test_ecosystem.id,
            approval_type="deployment",
            target_workspace="production",
            target_version=1,
            status="pending",
            priority="high",
        )
        db_session.add(approval)
        db_session.commit()

        assert approval.id is not None
        assert approval.status == "pending"

        # Cleanup
        db_session.delete(approval)
        db_session.commit()

    def test_workflow_test_run_model(self, db_session, test_workflow, test_ecosystem):
        """Test WorkflowTestRun model."""
        test_run = WorkflowTestRun(
            workflow_id=test_workflow.id,
            ecosystem_id=test_ecosystem.id,
            test_type="dry_run",
            status="passed",
            validation_passed=True,
            structure_valid=True,
            nodes_analyzed=5,
            estimated_duration_ms=5000,
            estimated_cost_usd=Decimal("0.01"),
        )
        db_session.add(test_run)
        db_session.commit()

        assert test_run.id is not None
        assert test_run.status == "passed"

        # Cleanup
        db_session.delete(test_run)
        db_session.commit()


class TestMCPToolAvailability:
    """Tests that MCP tools are properly registered."""

    def test_workflow_server_has_gold_standard_tools(self):
        """Test that workflow server has new tools."""
        from modules.mcp_servers.workflow.server import WorkflowServer

        server = WorkflowServer(config={})

        # Check tool methods exist
        assert hasattr(server, '_test_workflow_tool')
        assert hasattr(server, '_validate_workflow_definition_tool')
        assert hasattr(server, '_preview_workflow_execution_tool')
        assert hasattr(server, '_inspect_workflow_nodes_tool')
        assert hasattr(server, '_create_workflow_tool')
        assert hasattr(server, '_request_workflow_approval_tool')
        assert hasattr(server, '_get_pending_approvals_tool')
        assert hasattr(server, '_assign_workflow_to_agent_tool')
        assert hasattr(server, '_list_agent_workflows_tool')
        assert hasattr(server, '_enable_auto_rollback_tool')
        assert hasattr(server, '_configure_circuit_breaker_tool')
        assert hasattr(server, '_reset_circuit_breaker_tool')
        assert hasattr(server, '_get_workflow_health_status_tool')
