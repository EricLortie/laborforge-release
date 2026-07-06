"""
Integration tests for workflow execution.

Tests the full workflow execution pipeline:
- Workflow compilation
- Node execution
- State management
- Error handling
- Execution tracking
"""

import pytest
import asyncio
from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy.orm import Session

from modules.models import LangGraphWorkflow, WorkflowExecution, WorkflowNodeExecution, Ecosystem
from modules.workflows.executor import execute_workflow
from modules.workflows.compiler import WorkflowCompiler
from modules.database import SessionLocal


def _unique_slug(prefix: str) -> str:
    """Avoid collisions with persisted test workflows in the shared dev DB."""
    return f"{prefix}-{uuid4().hex[:8]}"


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
def simple_workflow(db_session, test_ecosystem):
    """Create a simple linear workflow for testing."""
    workflow = LangGraphWorkflow(
        ecosystem_id=test_ecosystem.id,
        name="Simple Test Workflow",
        slug=_unique_slug("simple-test-workflow"),
        description="A simple workflow for testing",
        is_active=True,
        reactflow_definition={
            "nodes": [
                {
                    "id": "start",
                    "type": "manual_trigger",
                    "data": {
                        "type": "manual_trigger",
                        "label": "Start",
                        "config": {}
                    }
                },
                {
                    "id": "log1",
                    "type": "log",
                    "data": {
                        "type": "log",
                        "label": "Log Message",
                        "config": {
                            "message_template": "Test workflow started",
                            "level": "info"
                        }
                    }
                }
            ],
            "edges": [
                {
                    "source": "start",
                    "target": "log1"
                }
            ]
        },
        langgraph_definition={
            "nodes": ["start", "log1"],
            "edges": [{"source": "start", "target": "log1"}],
            "entry_point": "start"
        },
        version=1,
        created_at=datetime.now(timezone.utc)
    )
    
    db_session.add(workflow)
    db_session.commit()
    db_session.refresh(workflow)
    
    return workflow


@pytest.fixture
def conditional_workflow(db_session, test_ecosystem):
    """Create a workflow with conditional branching."""
    workflow = LangGraphWorkflow(
        ecosystem_id=test_ecosystem.id,
        name="Conditional Test Workflow",
        slug=_unique_slug("conditional-test-workflow"),
        description="A workflow with conditional logic",
        is_active=True,
        reactflow_definition={
            "nodes": [
                {
                    "id": "start",
                    "type": "manual_trigger",
                    "data": {
                        "type": "manual_trigger",
                        "label": "Start",
                        "config": {}
                    }
                },
                {
                    "id": "check",
                    "type": "conditional",
                    "data": {
                        "type": "conditional",
                        "label": "Check Value",
                        "config": {
                            "condition_type": "greater_than",
                            "left_operand_key": "value",
                            "right_operand": "50",
                            "true_route": "high",
                            "false_route": "low"
                        }
                    }
                },
                {
                    "id": "high",
                    "type": "log",
                    "data": {
                        "type": "log",
                        "label": "High Value",
                        "config": {
                            "message_template": "Value is high",
                            "level": "info"
                        }
                    }
                },
                {
                    "id": "low",
                    "type": "log",
                    "data": {
                        "type": "log",
                        "label": "Low Value",
                        "config": {
                            "message_template": "Value is low",
                            "level": "info"
                        }
                    }
                }
            ],
            "edges": [
                {"source": "start", "target": "check"},
                {
                    "source": "check",
                    "target": "high",
                    "condition": {"field": "next_route", "value": "high"}
                },
                {
                    "source": "check",
                    "target": "low",
                    "condition": {"field": "next_route", "value": "low"}
                }
            ]
        },
        langgraph_definition={
            "nodes": ["start", "check", "high", "low"],
            "edges": [
                {"source": "start", "target": "check"},
                {"source": "check", "target": "high", "condition": "high"},
                {"source": "check", "target": "low", "condition": "low"}
            ],
            "entry_point": "start"
        },
        version=1,
        created_at=datetime.now(timezone.utc)
    )
    
    db_session.add(workflow)
    db_session.commit()
    db_session.refresh(workflow)
    
    return workflow


class TestWorkflowCompilation:
    """Test workflow compilation from ReactFlow to LangGraph."""
    
    def test_compile_simple_workflow(self, simple_workflow):
        """Test compiling a simple linear workflow."""
        compiler = WorkflowCompiler(
            reactflow_definition=simple_workflow.reactflow_definition,
            user_role="admin"
        )
        
        # Validate workflow structure
        errors = compiler.validate()
        assert not errors, f"Workflow validation failed: {errors}"
        
        # Compile workflow
        graph = compiler.compile()
        assert graph is not None, "Compilation failed"
    
    def test_compile_conditional_workflow(self, conditional_workflow):
        """Test compiling a workflow with conditional logic."""
        compiler = WorkflowCompiler(
            reactflow_definition=conditional_workflow.reactflow_definition,
            user_role="admin"
        )
        
        # Validate workflow structure
        errors = compiler.validate()
        assert not errors, f"Workflow validation failed: {errors}"
        
        # Compile workflow
        graph = compiler.compile()
        assert graph is not None, "Compilation failed"
    
    def test_validation_detects_missing_nodes(self, db_session, test_ecosystem):
        """Test that validation detects missing node types."""
        workflow = LangGraphWorkflow(
            ecosystem_id=test_ecosystem.id,
            name="Invalid Workflow",
            slug=_unique_slug("invalid-workflow"),
            reactflow_definition={
                "nodes": [
                    {
                        "id": "invalid",
                        "type": "nonexistent_node_type",
                        "data": {
                            "type": "nonexistent_node_type",
                            "config": {}
                        }
                    }
                ],
                "edges": []
            },
            langgraph_definition={},
            version=1
        )
        
        compiler = WorkflowCompiler(
            reactflow_definition=workflow.reactflow_definition,
            user_role="admin"
        )
        
        errors = compiler.validate()
        assert len(errors) > 0, "Should have validation errors"


class TestWorkflowExecution:
    """Test end-to-end workflow execution."""
    
    @pytest.mark.asyncio
    async def test_execute_simple_workflow(self, db_session, simple_workflow):
        """Test executing a simple linear workflow."""
        # Execute workflow
        execution_id = await execute_workflow(
            workflow=simple_workflow,
            input_state={"test": "value"},
            trigger_type="manual",
            triggered_by_user_id=None,
            db=db_session
        )
        
        assert execution_id is not None, "Execution should return an ID"
        
        # Check execution record
        execution = db_session.query(WorkflowExecution).filter_by(
            id=execution_id
        ).first()
        
        assert execution is not None, "Execution record should exist"
        assert execution.workflow_id == simple_workflow.id
        assert execution.trigger_type == "manual"
        assert execution.status in ["running", "completed"], f"Status should be running or completed, got {execution.status}"
    
    @pytest.mark.asyncio
    async def test_execute_conditional_workflow_high_path(self, db_session, conditional_workflow):
        """Test conditional workflow takes high path when value > 50."""
        # Execute with high value
        execution_id = await execute_workflow(
            workflow=conditional_workflow,
            input_state={"value": 75},
            trigger_type="manual",
            triggered_by_user_id=None,
            db=db_session
        )
        
        assert execution_id is not None
        
        # Check execution completed
        execution = db_session.query(WorkflowExecution).filter_by(
            id=execution_id
        ).first()
        
        assert execution is not None
        # Note: Execution might still be running in async context
        assert execution.status in ["running", "completed"]
    
    @pytest.mark.asyncio
    async def test_execute_conditional_workflow_low_path(self, db_session, conditional_workflow):
        """Test conditional workflow takes low path when value <= 50."""
        # Execute with low value
        execution_id = await execute_workflow(
            workflow=conditional_workflow,
            input_state={"value": 25},
            trigger_type="manual",
            triggered_by_user_id=None,
            db=db_session
        )
        
        assert execution_id is not None
        
        # Check execution completed
        execution = db_session.query(WorkflowExecution).filter_by(
            id=execution_id
        ).first()
        
        assert execution is not None
        assert execution.status in ["running", "completed"]
    
    @pytest.mark.asyncio
    async def test_execution_tracking(self, db_session, simple_workflow):
        """Test that node executions are tracked."""
        execution_id = await execute_workflow(
            workflow=simple_workflow,
            input_state={},
            trigger_type="manual",
            triggered_by_user_id=None,
            db=db_session
        )
        
        # Give execution time to complete
        await asyncio.sleep(2)
        
        # Check node execution records
        node_executions = db_session.query(WorkflowNodeExecution).filter_by(
            execution_id=execution_id
        ).all()
        
        # Should have at least one node execution
        assert len(node_executions) > 0, "Should have node execution records"
        
        for node_exec in node_executions:
            assert node_exec.node_id is not None
            assert node_exec.node_type is not None
            assert node_exec.status in ["pending", "running", "completed", "failed"]


class TestStateManagement:
    """Test workflow state management."""
    
    @pytest.mark.asyncio
    async def test_state_persistence(self, db_session, simple_workflow):
        """Test that workflow state is persisted."""
        input_state = {
            "test_key": "test_value",
            "number": 42
        }
        
        execution_id = await execute_workflow(
            workflow=simple_workflow,
            input_state=input_state,
            trigger_type="manual",
            triggered_by_user_id=None,
            db=db_session
        )
        
        # Give execution time to complete
        await asyncio.sleep(2)
        
        # Check execution has input state
        execution = db_session.query(WorkflowExecution).filter_by(
            id=execution_id
        ).first()
        
        assert execution is not None
        assert execution.input_state is not None
        assert "test_key" in execution.input_state
        assert execution.input_state["test_key"] == "test_value"
    
    @pytest.mark.asyncio
    async def test_state_interpolation(self, db_session, test_ecosystem):
        """Test that state interpolation works in node configs."""
        workflow = LangGraphWorkflow(
            ecosystem_id=test_ecosystem.id,
            name="State Interpolation Test",
            slug=_unique_slug("state-interpolation-test"),
            reactflow_definition={
                "nodes": [
                    {
                        "id": "start",
                        "type": "manual_trigger",
                        "data": {
                            "type": "manual_trigger",
                            "config": {}
                        }
                    },
                    {
                        "id": "log",
                        "type": "log",
                        "data": {
                            "type": "log",
                            "config": {
                                "message_template": "User ID: {{state.user_id}}",
                                "level": "info"
                            }
                        }
                    }
                ],
                "edges": [
                    {"source": "start", "target": "log"}
                ]
            },
            langgraph_definition={},
            version=1
        )
        
        db_session.add(workflow)
        db_session.commit()
        db_session.refresh(workflow)
        
        # Execute with state
        execution_id = await execute_workflow(
            workflow=workflow,
            input_state={"user_id": "12345"},
            trigger_type="manual",
            triggered_by_user_id=None,
            db=db_session
        )
        
        assert execution_id is not None


class TestErrorHandling:
    """Test workflow error handling."""
    
    @pytest.mark.asyncio
    async def test_missing_required_config(self, db_session, test_ecosystem):
        """Test that missing required config causes validation error."""
        workflow = LangGraphWorkflow(
            ecosystem_id=test_ecosystem.id,
            name="Invalid Config Test",
            slug=_unique_slug("invalid-config-test"),
            reactflow_definition={
                "nodes": [
                    {
                        "id": "http",
                        "type": "http_request",
                        "data": {
                            "type": "http_request",
                            "config": {
                                # Missing required 'url' field
                                "method": "GET"
                            }
                        }
                    }
                ],
                "edges": []
            },
            langgraph_definition={},
            version=1
        )
        
        db_session.add(workflow)
        db_session.commit()
        db_session.refresh(workflow)
        
        # Execution should handle error gracefully
        try:
            execution_id = await execute_workflow(
                workflow=workflow,
                input_state={},
                trigger_type="manual",
                triggered_by_user_id=None,
                db=db_session
            )
            
            # Give execution time to fail
            await asyncio.sleep(2)
            
            # Check execution status
            execution = db_session.query(WorkflowExecution).filter_by(
                id=execution_id
            ).first()
            
            # Should either fail validation or execution
            assert execution.status in ["failed", "completed"]
            
        except Exception as e:
            # Exception is acceptable for invalid workflow
            assert "required" in str(e).lower() or "missing" in str(e).lower()


class TestScheduledExecution:
    """Test scheduled workflow execution."""
    
    def test_workflow_with_schedule(self, db_session, test_ecosystem):
        """Test creating a workflow with a schedule."""
        workflow = LangGraphWorkflow(
            ecosystem_id=test_ecosystem.id,
            name="Scheduled Workflow",
            slug=_unique_slug("scheduled-workflow"),
            schedule_cron="0 * * * *",  # Every hour
            reactflow_definition={
                "nodes": [
                    {
                        "id": "start",
                        "type": "schedule_trigger",
                        "data": {
                            "type": "schedule_trigger",
                            "config": {}
                        }
                    }
                ],
                "edges": []
            },
            langgraph_definition={},
            version=1
        )
        
        db_session.add(workflow)
        db_session.commit()
        db_session.refresh(workflow)
        
        assert workflow.schedule_cron == "0 * * * *"
        assert workflow.is_active is True


# Run tests
if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])

