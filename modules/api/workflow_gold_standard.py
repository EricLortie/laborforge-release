"""
Workflow Gold Standard API Endpoints

REST API for workflow testing, approval, assignment, and self-healing features.
Phase 10: Agent self-service workflow capabilities.
"""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from modules.database import get_db
from modules.api.dependencies import get_current_ecosystem_id
from modules.api.auth import get_current_user
from modules.models import User, LangGraphWorkflow

router = APIRouter(prefix="/api/workflow-gold-standard", tags=["workflow-gold-standard"])


# =============================================================================
# SCHEMAS
# =============================================================================

class WorkflowTestRequest(BaseModel):
    input_data: Optional[Dict[str, Any]] = Field(default=None, description="Test input data")


class WorkflowCreateRequest(BaseModel):
    name: str = Field(..., description="Workflow name")
    description: str = Field(..., description="Workflow description")
    nodes: List[Dict[str, Any]] = Field(..., description="ReactFlow node definitions")
    edges: List[Dict[str, Any]] = Field(..., description="ReactFlow edge definitions")
    workflow_category: str = Field(default="standard", description="Workflow category")
    input_schema: Optional[Dict[str, Any]] = Field(default=None, description="Input JSON schema")
    output_schema: Optional[Dict[str, Any]] = Field(default=None, description="Output JSON schema")
    tags: Optional[List[str]] = Field(default=None, description="Searchable tags")
    can_be_called_as_subworkflow: bool = Field(default=False, description="Allow as subworkflow")


class ApprovalRequestCreate(BaseModel):
    approval_type: str = Field(..., description="Type: deployment, publish_template, share_public, enable_self_healing")
    target_workspace: Optional[str] = Field(default=None, description="Target workspace for deployment")
    target_version: Optional[int] = Field(default=None, description="Version number to deploy")
    request_reason: Optional[str] = Field(default=None, description="Reason for request")
    request_context: Optional[Dict[str, Any]] = Field(default=None, description="Additional context")
    priority: str = Field(default="normal", description="Priority: low, normal, high, critical")


class ApprovalDecision(BaseModel):
    review_comments: Optional[str] = Field(default=None, description="Review comments")
    auto_execute: bool = Field(default=True, description="Execute action immediately if approved")


class WorkflowAssignmentRequest(BaseModel):
    target_agent_id: int = Field(..., description="Agent to assign workflow to")
    can_execute: bool = Field(default=True, description="Can execute workflow")
    can_modify: bool = Field(default=False, description="Can fork/modify workflow")
    can_deploy: bool = Field(default=False, description="Can deploy versions")
    assignment_reason: Optional[str] = Field(default=None, description="Reason for assignment")


class AutoRollbackConfig(BaseModel):
    enabled: bool = Field(default=True, description="Enable auto-rollback")
    threshold: float = Field(default=0.3, ge=0.0, le=1.0, description="Failure rate threshold")
    window_minutes: int = Field(default=60, ge=1, description="Time window for failure calculation")


class CircuitBreakerConfig(BaseModel):
    enabled: bool = Field(default=True, description="Enable circuit breaker")
    max_failures: int = Field(default=5, ge=1, description="Consecutive failures before tripping")
    reset_seconds: int = Field(default=300, ge=1, description="Seconds before attempting reset")


# =============================================================================
# TESTING ENDPOINTS
# =============================================================================

@router.post("/{workflow_id}/test")
async def test_workflow(
    workflow_id: int,
    request: WorkflowTestRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Perform a dry-run test of a workflow."""
    from modules.services.workflow_testing_service import WorkflowTestingService

    service = WorkflowTestingService(db, ecosystem_id)
    result = await service.dry_run(
        workflow_id=workflow_id,
        input_data=request.input_data or {},
        triggered_by_user_id=current_user.id,
    )

    return {
        "test_run_id": result.id,
        "test_type": result.test_type,
        "status": result.status,
        "validation_passed": result.validation_passed,
        "structure_valid": result.structure_valid,
        "estimated_duration_ms": result.estimated_duration_ms,
        "estimated_cost_usd": float(result.estimated_cost_usd) if result.estimated_cost_usd else None,
        "validation_errors": result.validation_errors,
        "warnings": result.warnings,
        "execution_preview": result.execution_preview,
    }


@router.post("/{workflow_id}/validate")
async def validate_workflow(
    workflow_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Validate workflow structure."""
    from modules.services.workflow_testing_service import WorkflowTestingService

    service = WorkflowTestingService(db, ecosystem_id)
    result = await service.validate_workflow_definition(
        workflow_id=workflow_id,
        triggered_by_user_id=current_user.id,
    )

    return {
        "test_run_id": result.id,
        "structure_valid": result.structure_valid,
        "validation_passed": result.validation_passed,
        "nodes_analyzed": result.nodes_analyzed,
        "validation_errors": result.validation_errors,
        "warnings": result.warnings,
        "node_issues": result.node_issues,
    }


@router.post("/{workflow_id}/preview")
async def preview_workflow(
    workflow_id: int,
    request: WorkflowTestRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Preview workflow execution path."""
    from modules.services.workflow_testing_service import WorkflowTestingService

    service = WorkflowTestingService(db, ecosystem_id)
    result = await service.preview_execution(
        workflow_id=workflow_id,
        input_data=request.input_data,
        triggered_by_user_id=current_user.id,
    )

    return {
        "test_run_id": result.id,
        "execution_preview": result.execution_preview,
        "estimated_duration_ms": result.estimated_duration_ms,
        "estimated_cost_usd": float(result.estimated_cost_usd) if result.estimated_cost_usd else None,
        "estimated_tokens": result.estimated_tokens,
    }


@router.get("/{workflow_id}/nodes")
async def inspect_workflow_nodes(
    workflow_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Inspect workflow node structure."""
    from modules.services.workflow_testing_service import WorkflowTestingService

    service = WorkflowTestingService(db, ecosystem_id)
    return service.inspect_workflow_nodes(workflow_id)


@router.get("/{workflow_id}/test-history")
async def get_test_history(
    workflow_id: int,
    limit: int = Query(default=10, le=50),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Get test run history for a workflow."""
    from modules.services.workflow_testing_service import WorkflowTestingService

    service = WorkflowTestingService(db, ecosystem_id)
    runs = service.get_test_history(workflow_id, limit)

    return {
        "workflow_id": workflow_id,
        "count": len(runs),
        "test_runs": [
            {
                "id": r.id,
                "test_type": r.test_type,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
                "duration_ms": r.duration_ms,
            }
            for r in runs
        ],
    }


# =============================================================================
# CREATION ENDPOINT
# =============================================================================

@router.post("/create")
async def create_workflow(
    request: WorkflowCreateRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Create a new workflow."""
    from slugify import slugify

    # Generate slug (canonical slugify, consistent with WorkflowService)
    slug = slugify(request.name) or "workflow"
    base_slug = slug

    # Ensure unique
    counter = 1
    while db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == ecosystem_id,
        LangGraphWorkflow.slug == slug,
    ).first():
        slug = f"{base_slug}-{counter}"
        counter += 1

    # Build definitions
    reactflow_def = {"nodes": request.nodes, "edges": request.edges}
    langgraph_def = {
        "nodes": [
            {
                "id": n.get("id"),
                "type": n.get("data", {}).get("type"),
                "name": n.get("data", {}).get("label", n.get("id")),
                "config": n.get("data", {}).get("config", {}),
            }
            for n in request.nodes
        ],
        "edges": [
            {
                "source": e.get("source"),
                "target": e.get("target"),
                "condition": e.get("data", {}).get("condition"),
            }
            for e in request.edges
        ],
    }

    workflow = LangGraphWorkflow(
        ecosystem_id=ecosystem_id,
        name=request.name,
        slug=slug,
        description=request.description,
        workflow_category=request.workflow_category,
        reactflow_definition=reactflow_def,
        langgraph_definition=langgraph_def,
        input_schema=request.input_schema,
        output_schema=request.output_schema,
        tags=request.tags or [],
        can_be_called_as_subworkflow=request.can_be_called_as_subworkflow,
        is_active=True,
        version=1,
        created_by_user_id=current_user.id,
    )

    db.add(workflow)
    db.commit()
    db.refresh(workflow)

    return {
        "workflow_id": workflow.id,
        "name": workflow.name,
        "slug": workflow.slug,
        "node_count": len(request.nodes),
        "edge_count": len(request.edges),
    }


# =============================================================================
# APPROVAL ENDPOINTS
# =============================================================================

@router.post("/{workflow_id}/approvals")
async def request_approval(
    workflow_id: int,
    request: ApprovalRequestCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Request approval for a workflow action."""
    from modules.services.workflow_approval_service import WorkflowApprovalService

    service = WorkflowApprovalService(db, ecosystem_id, current_user.id)
    result = await service.request_approval(
        workflow_id=workflow_id,
        approval_type=request.approval_type,
        target_workspace=request.target_workspace,
        target_version=request.target_version,
        request_reason=request.request_reason,
        request_context=request.request_context,
        requested_by_user_id=current_user.id,
        priority=request.priority,
    )

    return {
        "approval_id": result.id,
        "status": result.status,
        "expires_at": result.expires_at.isoformat() if result.expires_at else None,
    }


@router.get("/approvals/pending")
async def get_pending_approvals(
    workflow_id: Optional[int] = Query(default=None),
    approval_type: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Get pending approval requests."""
    from modules.services.workflow_approval_service import WorkflowApprovalService

    service = WorkflowApprovalService(db, ecosystem_id)
    approvals = service.get_pending_approvals(workflow_id, approval_type)

    return {
        "count": len(approvals),
        "approvals": [
            {
                "id": a.id,
                "workflow_id": a.workflow_id,
                "workflow_name": a.workflow.name if a.workflow else None,
                "approval_type": a.approval_type,
                "priority": a.priority,
                "requested_at": a.requested_at.isoformat(),
                "request_reason": a.request_reason,
            }
            for a in approvals
        ],
    }


@router.post("/approvals/{approval_id}/approve")
async def approve_request(
    approval_id: int,
    decision: ApprovalDecision,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Approve an approval request."""
    from modules.services.workflow_approval_service import WorkflowApprovalService

    # Check user has approval permissions (superuser or ecosystem admin)
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can approve requests")

    service = WorkflowApprovalService(db, ecosystem_id)
    result = await service.approve(
        approval_id=approval_id,
        reviewed_by_user_id=current_user.id,
        review_comments=decision.review_comments,
        auto_execute=decision.auto_execute,
    )

    return {
        "approval_id": result.id,
        "status": result.status,
        "executed_at": result.executed_at.isoformat() if result.executed_at else None,
        "execution_result": result.execution_result,
    }


@router.post("/approvals/{approval_id}/reject")
async def reject_request(
    approval_id: int,
    decision: ApprovalDecision,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Reject an approval request."""
    from modules.services.workflow_approval_service import WorkflowApprovalService

    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can reject requests")

    if not decision.review_comments:
        raise HTTPException(status_code=400, detail="Review comments required for rejection")

    service = WorkflowApprovalService(db, ecosystem_id)
    result = await service.reject(
        approval_id=approval_id,
        reviewed_by_user_id=current_user.id,
        review_comments=decision.review_comments,
    )

    return {"approval_id": result.id, "status": result.status}


@router.delete("/approvals/{approval_id}")
async def cancel_approval(
    approval_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Cancel a pending approval request."""
    from modules.services.workflow_approval_service import WorkflowApprovalService

    service = WorkflowApprovalService(db, ecosystem_id)
    result = await service.cancel(approval_id, cancelled_by_user_id=current_user.id)

    return {"approval_id": result.id, "status": result.status}


# =============================================================================
# ASSIGNMENT ENDPOINTS
# =============================================================================

@router.post("/{workflow_id}/assign")
async def assign_workflow(
    workflow_id: int,
    request: WorkflowAssignmentRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Assign a workflow to an agent."""
    from modules.models import AgentWorkflowAssignment, Agent

    # Verify workflow exists
    workflow = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == workflow_id
    ).first()
    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")

    # Verify agent exists
    agent = db.query(Agent).filter(Agent.id == request.target_agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Check existing
    existing = db.query(AgentWorkflowAssignment).filter(
        AgentWorkflowAssignment.agent_id == request.target_agent_id,
        AgentWorkflowAssignment.workflow_id == workflow_id,
    ).first()

    if existing:
        existing.can_execute = request.can_execute
        existing.can_modify = request.can_modify
        existing.can_deploy = request.can_deploy
        existing.assignment_reason = request.assignment_reason
        db.commit()
        return {"assignment_id": existing.id, "updated": True}

    assignment = AgentWorkflowAssignment(
        agent_id=request.target_agent_id,
        workflow_id=workflow_id,
        assigned_by_user_id=current_user.id,
        can_execute=request.can_execute,
        can_modify=request.can_modify,
        can_deploy=request.can_deploy,
        assignment_reason=request.assignment_reason,
    )
    db.add(assignment)
    db.commit()
    db.refresh(assignment)

    return {"assignment_id": assignment.id, "updated": False}


@router.get("/{workflow_id}/assignments")
async def get_workflow_assignments(
    workflow_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Get all agents assigned to a workflow."""
    from modules.models import AgentWorkflowAssignment

    assignments = db.query(AgentWorkflowAssignment).filter(
        AgentWorkflowAssignment.workflow_id == workflow_id
    ).all()

    return {
        "workflow_id": workflow_id,
        "count": len(assignments),
        "assignments": [
            {
                "id": a.id,
                "agent_id": a.agent_id,
                "agent_name": a.agent.name if a.agent else None,
                "can_execute": a.can_execute,
                "can_modify": a.can_modify,
                "can_deploy": a.can_deploy,
                "execution_count": a.execution_count,
            }
            for a in assignments
        ],
    }


@router.delete("/{workflow_id}/assignments/{agent_id}")
async def remove_assignment(
    workflow_id: int,
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Remove a workflow assignment."""
    from modules.models import AgentWorkflowAssignment

    assignment = db.query(AgentWorkflowAssignment).filter(
        AgentWorkflowAssignment.workflow_id == workflow_id,
        AgentWorkflowAssignment.agent_id == agent_id,
    ).first()

    if not assignment:
        raise HTTPException(status_code=404, detail="Assignment not found")

    db.delete(assignment)
    db.commit()

    return {"removed": True}


# =============================================================================
# SELF-HEALING ENDPOINTS
# =============================================================================

@router.get("/{workflow_id}/health")
async def get_workflow_health(
    workflow_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Get workflow health status."""
    from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

    service = WorkflowSelfHealingService(db, ecosystem_id)
    return service.get_workflow_health(workflow_id)


@router.put("/{workflow_id}/auto-rollback")
async def configure_auto_rollback(
    workflow_id: int,
    config: AutoRollbackConfig,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Configure auto-rollback for a workflow."""
    from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

    service = WorkflowSelfHealingService(db, ecosystem_id)

    if config.enabled:
        workflow = service.enable_auto_rollback(
            workflow_id, config.threshold, config.window_minutes
        )
    else:
        workflow = service.disable_auto_rollback(workflow_id)

    return {
        "workflow_id": workflow.id,
        "auto_rollback_enabled": workflow.auto_rollback_enabled,
        "threshold": float(workflow.auto_rollback_threshold) if workflow.auto_rollback_threshold else None,
        "window_minutes": workflow.auto_rollback_window_minutes,
    }


@router.put("/{workflow_id}/circuit-breaker")
async def configure_circuit_breaker(
    workflow_id: int,
    config: CircuitBreakerConfig,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Configure circuit breaker for a workflow."""
    from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

    service = WorkflowSelfHealingService(db, ecosystem_id)

    if config.enabled:
        workflow = service.enable_circuit_breaker(
            workflow_id, config.max_failures, config.reset_seconds
        )
    else:
        workflow = service.disable_circuit_breaker(workflow_id)

    return {
        "workflow_id": workflow.id,
        "circuit_breaker_enabled": workflow.circuit_breaker_enabled,
        "state": workflow.circuit_breaker_state,
        "max_failures": workflow.circuit_breaker_max_failures,
        "reset_seconds": workflow.circuit_breaker_reset_seconds,
    }


@router.post("/{workflow_id}/circuit-breaker/reset")
async def reset_circuit_breaker(
    workflow_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_user),
):
    """Manually reset a tripped circuit breaker."""
    from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

    service = WorkflowSelfHealingService(db, ecosystem_id)
    workflow = service.reset_circuit_breaker(workflow_id)

    return {
        "workflow_id": workflow.id,
        "circuit_breaker_state": workflow.circuit_breaker_state,
        "message": "Circuit breaker reset",
    }
