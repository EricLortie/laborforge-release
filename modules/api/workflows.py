"""
Workflow API Endpoints

This module provides FastAPI endpoints for managing and executing LangGraph workflows.
"""

import logging
import json
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session
from sqlalchemy import and_

from modules.database import get_db
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import build_rest_caller_context
from modules.models import (
    LangGraphWorkflow,
    WorkflowExecution,
    WorkflowApprovalRequest,
    WorkflowNodeExecution,
    User,
    Ecosystem
)
from sqlalchemy import func, desc, case
from modules.api.auth import current_active_user
from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.workflows import WorkflowCompiler, WorkflowExecutor, CompilationError, ExecutionError
from modules.workflows.queries import get_available_workflows, get_workflow_by_id
from modules.workflows.validator import WorkflowValidator, WorkflowValidationError
from modules.services.version_service import VersionService
from modules.log_handlers_utils import get_logger
from modules.cache_manager import cache_manager
from modules.error_handler import create_safe_500_error
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.timeline.emitters import emit_scoped_timeline_event

logger = get_logger("api.workflows")
router = APIRouter(prefix="/api/workflows", tags=["workflows"])


def _wk(prefix: str, scope: str, *parts: Any) -> str:
    """Build namespaced cache key for workflow endpoints."""
    return cache_manager.build_key("api", "workflows", "v1", prefix, scope, *[str(p) for p in parts])


def _get_workflow_by_slug(
    db: Session,
    slug: str,
    ecosystem_id: int,
    user: User,
    allow_cross_ecosystem: bool = False
) -> LangGraphWorkflow:
    """
    Get a workflow by slug with proper access control.

    Args:
        db: Database session
        slug: Workflow slug
        ecosystem_id: Current ecosystem ID
        user: Current user
        allow_cross_ecosystem: If True and user is superuser, allow access to workflows in any ecosystem

    Returns:
        LangGraphWorkflow object

    Raises:
        HTTPException: 404 if workflow not found
    """
    if user.is_superuser and allow_cross_ecosystem:
        workflow = db.query(LangGraphWorkflow).filter(LangGraphWorkflow.slug == slug).first()
        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")
    else:
        # Check user's ecosystem first
        workflow = db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.slug == slug,
            LangGraphWorkflow.ecosystem_id == ecosystem_id
        ).first()

        # Check for public workflows from admin ecosystem if not found
        if not workflow:
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.slug == slug,
                LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                LangGraphWorkflow.is_public == True
            ).first()

        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found in this ecosystem")

    return _serialize_workflow_response(workflow, current_user)


# ─── Pydantic Models ────────────────────────────────────────────────────


class WorkflowCreate(BaseModel):
    """Request model for creating a workflow"""
    name: str = Field(..., min_length=1, max_length=255)
    slug: str = Field(..., min_length=1, max_length=255, pattern="^[a-z0-9-]+$")
    description: Optional[str] = None
    reactflow_definition: Dict[str, Any] = Field(..., description="ReactFlow JSON with nodes and edges")
    is_active: bool = True
    schedule_cron: Optional[str] = Field(None, description="Cron expression for scheduled execution")
    timeout_seconds: int = Field(3600, ge=1, le=86400)
    max_retries: int = Field(3, ge=0, le=10)


class WorkflowUpdate(BaseModel):
    """Request model for updating a workflow"""
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    reactflow_definition: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None
    schedule_cron: Optional[str] = None
    timeout_seconds: Optional[int] = Field(None, ge=1, le=86400)
    max_retries: Optional[int] = Field(None, ge=0, le=10)


class WorkflowResponse(BaseModel):
    """Response model for workflow data"""
    id: int
    ecosystem_id: int
    name: str
    slug: str
    description: Optional[str]
    is_active: bool
    is_public: bool
    is_system: bool = False  # System workflows are read-only
    schedule_cron: Optional[str]
    timeout_seconds: int
    max_retries: int
    version: int
    created_by_user_id: Optional[int]
    created_at: datetime
    updated_at: datetime
    last_executed_at: Optional[datetime]
    execution_count: int
    runtime_limits: Optional[Dict[str, Any]] = None
    uses_restricted_nodes: bool = False
    restricted_node_types: List[str] = Field(default_factory=list)
    viewer_can_execute: bool = True
    ineligibility_reasons: List[str] = Field(default_factory=list)
    
    model_config = ConfigDict(from_attributes=True)


class WorkflowDetailResponse(WorkflowResponse):
    """Detailed workflow response including definitions"""
    reactflow_definition: Dict[str, Any]
    langgraph_definition: Dict[str, Any]
    workflow_category: str = "standard"
    conversation_integration: bool = False
    participant_config: Optional[Dict[str, Any]] = None
    can_be_called_as_subworkflow: bool = False
    input_schema: Optional[Dict[str, Any]] = None
    output_schema: Optional[Dict[str, Any]] = None


class WorkflowExecuteRequest(BaseModel):
    """Request model for executing a workflow"""
    input_state: Dict[str, Any] = Field(default_factory=dict, description="Initial state data")
    config_overrides: Optional[Dict[str, Any]] = Field(None, description="Optional config overrides")


class WorkflowExecutionResponse(BaseModel):
    """Response model for workflow execution"""
    id: int
    workflow_id: int
    status: str
    trigger_type: str
    triggered_by_user_id: Optional[int]
    started_at: datetime
    completed_at: Optional[datetime]
    duration_ms: Optional[int]
    nodes_executed: int
    error_message: Optional[str]
    
    model_config = ConfigDict(from_attributes=True)


class WorkflowExecutionDetailResponse(WorkflowExecutionResponse):
    """Detailed execution response including state"""
    input_state: Dict[str, Any]
    output_state: Optional[Dict[str, Any]]
    current_node: Optional[str]
    retry_count: int


class WorkflowValidationResponse(BaseModel):
    """Response model for workflow validation"""
    valid: bool
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    workflow_info: Optional[Dict[str, Any]] = None


class NodeTypeInfo(BaseModel):
    """Information about a node type"""
    type: str
    category: str
    description: str
    config_schema: Dict[str, Any]


class NodeTypeCatalogEntry(BaseModel):
    """Frontend-friendly node catalog entry with policy information."""
    type: str
    category: str
    label: str
    description: str
    config_schema: Dict[str, Any]
    restricted: bool = False
    required_role: Optional[str] = None
    security_level: str = "low"
    available: bool = True
    current_user_role: str


# ─── Helper Functions ────────────────────────────────────────────────────


def get_user_ecosystem(user: User, db: Session, ecosystem_id: int) -> Ecosystem:
    """Resolve a request-scoped ecosystem with membership enforcement."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ecosystem not found"
        )
    return ecosystem


def _get_restricted_node_types_for_definition(reactflow_definition: Dict[str, Any]) -> List[str]:
    """Return restricted node types present in a workflow definition."""
    from modules.workflows.compiler import get_node_metadata

    restricted_types = set()
    for node in (reactflow_definition or {}).get("nodes", []):
        node_type = (
            node.get("type")
            or node.get("data", {}).get("type")
            or ""
        )
        if not node_type:
            continue
        metadata = get_node_metadata(node_type)
        if metadata.get("restricted"):
            restricted_types.add(node_type)
    return sorted(restricted_types)


def _build_runtime_limits(workflow: LangGraphWorkflow) -> Dict[str, Any]:
    return {
        "timeout_seconds": workflow.timeout_seconds,
        "max_retries": workflow.max_retries,
        "schedule_cron": workflow.schedule_cron,
        "is_active": workflow.is_active,
    }


def _serialize_workflow_response(
    workflow: LangGraphWorkflow,
    current_user: User,
) -> Dict[str, Any]:
    """Attach policy/runtime metadata to workflow responses."""
    restricted_node_types = _get_restricted_node_types_for_definition(
        workflow.reactflow_definition or {}
    )
    ineligibility_reasons: List[str] = []
    if not workflow.is_active:
        ineligibility_reasons.append("Workflow is inactive.")

    payload = jsonable_encoder(workflow)
    payload.update(
        {
            "runtime_limits": _build_runtime_limits(workflow),
            "uses_restricted_nodes": bool(restricted_node_types),
            "restricted_node_types": restricted_node_types,
            "viewer_can_execute": len(ineligibility_reasons) == 0,
            "ineligibility_reasons": ineligibility_reasons,
        }
    )
    return payload


# Restricted node types that bypass normal permission boundaries
# These can only be used by superusers (system workflow authors)
RESTRICTED_NODE_TYPES_FOR_TENANTS = {"mcp_tool_call"}


def validate_tenant_workflow_nodes(
    reactflow_definition: Dict[str, Any],
    is_superuser: bool
) -> List[str]:
    """
    Validate that non-superuser workflows don't use restricted node types.

    Restricted node types like mcp_tool_call bypass normal MCP permission
    boundaries and should only be used in system-authored workflows.

    Args:
        reactflow_definition: The workflow's ReactFlow definition
        is_superuser: Whether the current user is a superuser

    Returns:
        List of validation errors (empty if valid)
    """
    if is_superuser:
        # Superusers can use any node type (for system workflows)
        return []

    errors = []
    nodes = reactflow_definition.get("nodes", [])

    for node in nodes:
        node_type = node.get("type", "")
        node_id = node.get("id", "unknown")

        if node_type in RESTRICTED_NODE_TYPES_FOR_TENANTS:
            errors.append(
                f"Node '{node_id}' uses restricted type '{node_type}'. "
                f"This node type is only available for system workflows. "
                f"Use 'agent_call' or 'function_call' nodes instead."
            )

    return errors


# ─── CRUD Endpoints ────────────────────────────────────────────────────


@router.post("/", response_model=WorkflowDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_workflow(
    workflow_data: WorkflowCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """
    Create a new workflow.

    The workflow definition will be validated before creation.

    LOGICAL SECTIONS (147 lines):
    1. Ecosystem Lookup (lines ~185-186) - Get user's ecosystem
    2. Workflow Validation (lines ~188-224) - Validate definition and security
    3. Enhanced Validation (lines ~226-274) - Validate tools/agents availability
    4. Duplicate Check (lines ~276-288) - Check for duplicate slug
    5. Workflow Creation (lines ~290-307) - Create and persist workflow
    6. Version Snapshot (lines ~309-315) - Create initial version
    7. Return Response (lines ~317-319) - Log and return workflow
    """
    # =============================================================
    # SECTION 1: ECOSYSTEM LOOKUP
    # Get user's ecosystem
    # =============================================================
    logger.info(f"Creating workflow: {workflow_data.name}")

    # Get user's ecosystem
    ecosystem = get_user_ecosystem(current_user, db, ecosystem_id)

    # =============================================================
    # SECTION 2: WORKFLOW VALIDATION
    # Validate definition structure and security
    # =============================================================
    # Validate workflow definition
    try:
        # Determine user role for security checks
        user_role = "superuser" if current_user.is_superuser else "user"
        
        compiler = WorkflowCompiler(workflow_data.reactflow_definition, user_role=user_role)
        errors = compiler.validate()
        
        if errors:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "message": "Workflow validation failed",
                    "errors": errors
                }
            )
        
        # Check security permissions
        security_errors = compiler.validate_security()
        if security_errors:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "message": "Workflow contains restricted nodes",
                    "errors": security_errors
                }
            )

        # Check for restricted node types (tenant workflow validation)
        tenant_errors = validate_tenant_workflow_nodes(
            workflow_data.reactflow_definition,
            current_user.is_superuser
        )
        if tenant_errors:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "message": "Workflow contains node types restricted to system workflows",
                    "errors": tenant_errors
                }
            )

        # Get workflow info for langgraph_definition
        workflow_info = compiler.get_workflow_info()
        
    except Exception as e:
        logger.error(f"Workflow validation failed: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Workflow validation failed"
        )

    # =============================================================
    # SECTION 3: ENHANCED VALIDATION
    # Validate tools/agents availability
    # =============================================================
    # Enhanced validation: Check tool/agent availability
    try:
        validator = WorkflowValidator(db)
        temp_workflow = LangGraphWorkflow(
            ecosystem_id=ecosystem.id,
            name=workflow_data.name,
            slug=workflow_data.slug,
            description=workflow_data.description,
            reactflow_definition=workflow_data.reactflow_definition,
            langgraph_definition=workflow_info,
            can_be_called_as_subworkflow=False
        )
        
        validation_result = validator.validate_workflow(
            temp_workflow,
            ecosystem.id,
            raise_on_error=False
        )
        
        if not validation_result["valid"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "message": "Workflow validation failed",
                    "errors": validation_result["errors"],
                    "warnings": validation_result["warnings"]
                }
            )
        
        # Log warnings if any
        if validation_result["warnings"]:
            logger.warning(
                f"Workflow created with warnings: {validation_result['warnings']}"
            )
        
    except WorkflowValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": e.message,
                "errors": e.errors
            }
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Enhanced workflow validation failed: {str(e)}")
        # Don't fail on validation errors, just log them
        logger.warning("Continuing with workflow creation despite validation issues")

    # =============================================================
    # SECTION 4: DUPLICATE CHECK
    # Check for duplicate slug in ecosystem -- keeps the 409 REST contract
    # (the service also checks; this is a courtesy for a helpful message).
    # =============================================================
    existing = db.query(LangGraphWorkflow).filter(
        and_(
            LangGraphWorkflow.ecosystem_id == ecosystem.id,
            LangGraphWorkflow.slug == workflow_data.slug
        )
    ).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Workflow with slug '{workflow_data.slug}' already exists in this ecosystem"
        )

    # =============================================================
    # SECTION 5: WORKFLOW CREATION
    # Convergence: route through WorkflowService so the row created via
    # this REST endpoint is bit-identical to one created via the seeder
    # or future MCP write tools. The service handles row insertion,
    # version snapshot, and summary trigger.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    # =============================================================
    from modules.services.entity_management import WorkflowService

    workflow_service = WorkflowService(
        db=db,
        user_id=current_user.id,
        caller=build_rest_caller_context(current_user, ecosystem.id),
    )
    result = workflow_service.create(
        ecosystem_id=ecosystem.id,
        name=workflow_data.name,
        slug=workflow_data.slug,
        description=workflow_data.description,
        reactflow_definition=workflow_data.reactflow_definition,
        langgraph_definition=workflow_info,
        fields={
            "is_active": workflow_data.is_active,
            "schedule_cron": workflow_data.schedule_cron,
            "timeout_seconds": workflow_data.timeout_seconds,
            "max_retries": workflow_data.max_retries,
        },
    )
    if not result.success or result.entity is None:
        # Service-level slug collision lands here as a 409 too, just in
        # case the pre-check above raced with another writer.
        message = result.error or "Failed to create workflow"
        if "already exists" in message:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)
    workflow = result.entity

    # =============================================================
    # SECTION 7: RETURN RESPONSE
    # Log and emit timeline. Version snapshot and summary trigger are
    # already fired by WorkflowService above.
    # =============================================================
    logger.info(f"Created workflow {workflow.id}: {workflow.name} (v{workflow.version})")

    await emit_scoped_timeline_event(
        db,
        event_type="workflow_definition_created",
        ecosystem_id=int(ecosystem.id),
        agent_id=None,
        title=f"Workflow created: {workflow.name}",
        summary=workflow.description,
        source_type="workflow",
        source_id=int(workflow.id),
        target_scope_type="workflow",
        target_scope_id=int(workflow.id),
        metadata={
            "workflow_id": int(workflow.id),
            "workflow_slug": workflow.slug,
            "subscription_target_label": workflow.name,
            "action_url": f"/workflows/{workflow.slug}" if workflow.slug else None,
            "actor_user_id": current_user.id,
        },
    )

    return workflow


@router.get("/", response_model=List[WorkflowDetailResponse])
async def list_workflows(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    is_active: Optional[bool] = None,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """
    List workflows available to the user's ecosystem.
    
    Includes:
    - Workflows owned by the ecosystem
    - Public workflows from ecosystem 1 (system defaults)
    
    Returns full workflow definitions including reactflow_definition and langgraph_definition
    so the frontend can display node counts and other metadata.
    
    Supports filtering by active status and pagination.
    """
    ecosystem = get_user_ecosystem(current_user, db, ecosystem_id)
    
    # Get all available workflows (cascading from ecosystem 1)
    workflows = get_available_workflows(db, ecosystem.id)
    
    # Apply additional filters
    if is_active is not None:
        workflows = [w for w in workflows if w.is_active == is_active]
    
    # Apply pagination
    workflows = workflows[skip:skip + limit]
    
    return [_serialize_workflow_response(workflow, current_user) for workflow in workflows]


@router.get("/{slug}", response_model=WorkflowDetailResponse)
async def get_workflow(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """
    Get a specific workflow by slug.

    Respects cascading access:
    - Returns workflow if owned by user's ecosystem
    - Returns workflow if it's a public workflow from admin ecosystem
    """
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)
    return _serialize_workflow_response(workflow, current_user)


@router.put("/{slug}", response_model=WorkflowDetailResponse)
async def update_workflow(
    slug: str,
    workflow_data: WorkflowUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """
    Update a workflow.

    If reactflow_definition is updated, it will be validated.
    """
    require_ecosystem_membership(db, current_user, ecosystem_id)

    workflow = db.query(LangGraphWorkflow).filter(
        and_(
            LangGraphWorkflow.slug == slug,
            LangGraphWorkflow.ecosystem_id == ecosystem_id
        )
    ).first()

    if not workflow:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow {slug} not found"
        )
    
    # Prevent editing system workflows
    if workflow.is_system:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="System workflows cannot be modified. Fork this workflow to create an editable copy."
        )
    
    # Update fields
    update_data = workflow_data.model_dump(exclude_unset=True)
    
    # Validate if reactflow_definition is being updated
    if "reactflow_definition" in update_data:
        try:
            compiler = WorkflowCompiler(update_data["reactflow_definition"])
            errors = compiler.validate()

            if errors:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "message": "Workflow validation failed",
                        "errors": errors
                    }
                )

            # Check for restricted node types (tenant workflow validation)
            tenant_errors = validate_tenant_workflow_nodes(
                update_data["reactflow_definition"],
                current_user.is_superuser
            )
            if tenant_errors:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "message": "Workflow contains node types restricted to system workflows",
                        "errors": tenant_errors
                    }
                )

            # Update langgraph_definition with new info
            update_data["langgraph_definition"] = compiler.get_workflow_info()

            # Enhanced validation: Check tool/agent availability
            validator = WorkflowValidator(db)
            temp_workflow = LangGraphWorkflow(
                id=workflow.id,
                ecosystem_id=ecosystem_id,
                name=update_data.get("name", workflow.name),
                slug=workflow.slug,
                description=update_data.get("description", workflow.description),
                reactflow_definition=update_data["reactflow_definition"],
                langgraph_definition=update_data["langgraph_definition"],
                can_be_called_as_subworkflow=workflow.can_be_called_as_subworkflow,
                input_schema=workflow.input_schema,
                output_schema=workflow.output_schema
            )
            
            validation_result = validator.validate_workflow(
                temp_workflow,
                ecosystem_id,
                raise_on_error=False
            )
            
            if not validation_result["valid"]:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "message": "Workflow validation failed",
                        "errors": validation_result["errors"],
                        "warnings": validation_result["warnings"]
                    }
                )
            
            # Log warnings if any
            if validation_result["warnings"]:
                logger.warning(
                    f"Workflow updated with warnings: {validation_result['warnings']}"
                )
            
        except WorkflowValidationError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "message": e.message,
                    "errors": e.errors
                }
            )
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Workflow validation failed: {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Workflow validation failed"
            )
    
    # Convergence: route the row mutation through WorkflowService so an
    # update via this REST endpoint produces the same write semantics
    # (version bump, version snapshot, summary trigger) as the seeder
    # and any future MCP write tools.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    from modules.services.entity_management import WorkflowService

    workflow_service = WorkflowService(
        db=db,
        user_id=current_user.id,
        caller=build_rest_caller_context(current_user, workflow.ecosystem_id),
    )
    update_result = workflow_service.update(
        workflow_id=workflow.id,
        updates=update_data,
        # The API has already cleared is_system above; the service mirrors
        # the 403 contract but we don't double-check here.
        allow_system=False,
    )
    if not update_result.success or update_result.entity is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=update_result.error or "Failed to update workflow",
        )
    workflow = update_result.entity

    logger.info(f"Updated workflow {workflow.id}: {workflow.name} (v{workflow.version})")

    await emit_scoped_timeline_event(
        db,
        event_type="workflow_definition_updated",
        ecosystem_id=int(ecosystem_id),
        agent_id=None,
        title=f"Workflow updated: {workflow.name}",
        summary=workflow.description,
        source_type="workflow",
        source_id=int(workflow.id),
        target_scope_type="workflow",
        target_scope_id=int(workflow.id),
        metadata={
            "workflow_id": int(workflow.id),
            "workflow_slug": workflow.slug,
            "subscription_target_label": workflow.name,
            "action_url": f"/workflows/{workflow.slug}" if workflow.slug else None,
            "actor_user_id": current_user.id,
            "workflow_version": int(workflow.version),
        },
    )

    return _serialize_workflow_response(workflow, current_user)


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """Delete a workflow"""
    require_ecosystem_membership(db, current_user, ecosystem_id)

    workflow = db.query(LangGraphWorkflow).filter(
        and_(
            LangGraphWorkflow.slug == slug,
            LangGraphWorkflow.ecosystem_id == ecosystem_id
        )
    ).first()

    if not workflow:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow {slug} not found"
        )

    # Prevent deleting system workflows
    if workflow.is_system:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="System workflows cannot be deleted."
        )

    workflow_id = int(workflow.id)
    workflow_name = workflow.name
    workflow_slug = workflow.slug
    db.delete(workflow)
    db.commit()

    logger.info(f"Deleted workflow {slug}: {workflow.name}")
    await emit_scoped_timeline_event(
        db,
        event_type="workflow_definition_deleted",
        ecosystem_id=int(ecosystem_id),
        agent_id=None,
        title=f"Workflow deleted: {workflow_name}",
        summary="The workflow was removed.",
        source_type="workflow",
        source_id=workflow_id,
        target_scope_type="workflow",
        target_scope_id=workflow_id,
        metadata={
            "workflow_id": workflow_id,
            "workflow_slug": workflow_slug,
            "subscription_target_label": workflow_name,
            "action_url": "/workflows",
            "actor_user_id": current_user.id,
        },
    )
    
    return None


# ─── Execution Endpoints ────────────────────────────────────────────────


@router.post("/{slug}/execute")
async def execute_workflow(
    slug: str,
    execute_request: WorkflowExecuteRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """
    Execute a workflow and stream progress.

    Returns a Server-Sent Events (SSE) stream with execution updates.
    """
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    if not workflow.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Workflow is not active"
        )

    logger.info(f"Executing workflow {slug}: {workflow.name}")
    
    # Create executor
    # WorkflowExecutor manages its own async DB session; do not pass a sync Session here.
    executor = WorkflowExecutor()
    
    # Stream execution progress
    async def generate_stream():
        """Generate SSE stream of execution events"""
        try:
            async for event in executor.execute_workflow(
                workflow=workflow,
                input_state=execute_request.input_state,
                trigger_type="manual",
                triggered_by_user_id=current_user.id,
                config_overrides=execute_request.config_overrides
            ):
                # Format as Server-Sent Event
                yield f"data: {json.dumps(event)}\n\n"
                
                # If execution completed, close stream
                if event.get("completed"):
                    break
        
        except Exception as e:
            logger.error(f"Workflow execution error: {str(e)}", exc_info=True)
            error_event = {
                "status": "failed",
                "error": str(e),
                "error_type": type(e).__name__,
                "completed": True
            }
            yield f"data: {json.dumps(error_event)}\n\n"
    
    return StreamingResponse(
        generate_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"  # Disable nginx buffering
        }
    )


@router.get("/{slug}/executions", response_model=List[WorkflowExecutionResponse])
async def list_executions(
    slug: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    status_filter: Optional[str] = Query(None, description="Filter by status"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """List executions for a workflow"""
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    query = db.query(WorkflowExecution).filter(
        WorkflowExecution.workflow_id == workflow.id
    )
    
    if status_filter:
        query = query.filter(WorkflowExecution.status == status_filter)
    
    executions = query.order_by(WorkflowExecution.started_at.desc()).offset(skip).limit(limit).all()
    
    return executions


@router.get("/{slug}/executions/{execution_id:int}", response_model=WorkflowExecutionDetailResponse)
async def get_execution(
    slug: str,
    execution_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """Get detailed execution information"""
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    execution = db.query(WorkflowExecution).filter(
        and_(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.workflow_id == workflow.id
        )
    ).first()
    
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution {execution_id} not found"
        )
    
    return execution


@router.post("/{slug}/executions/{execution_id:int}/cancel", status_code=status.HTTP_200_OK)
async def cancel_execution(
    slug: str,
    execution_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """Cancel a running execution"""
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    # WorkflowExecutor manages its own async DB session; do not pass a sync Session here.
    executor = WorkflowExecutor()
    success = await executor.cancel_execution(execution_id)
    
    if not success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Execution cannot be cancelled (not running or not found)"
        )
    
    logger.info(f"Cancelled execution {execution_id} for workflow {slug}")
    
    return {"message": "Execution cancelled successfully"}


@router.post("/{slug}/executions/{execution_id:int}/resume", status_code=status.HTTP_200_OK)
async def resume_execution(
    slug: str,
    execution_id: int,
    checkpoint_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """Resume a paused workflow execution from its durable checkpoint."""
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)
    execution = db.query(WorkflowExecution).filter(
        and_(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.workflow_id == workflow.id,
        )
    ).first()

    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution {execution_id} not found",
        )

    if execution.status != "paused":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Execution {execution_id} is not paused",
        )

    executor = WorkflowExecutor()
    events: List[Dict[str, Any]] = []
    async for event in executor.resume_execution(execution, checkpoint_id=checkpoint_id):
        events.append(event)

    final_event = events[-1] if events else {"status": execution.status}
    return {
        "message": "Execution resumed successfully",
        "execution_id": execution_id,
        "status": final_event.get("status", execution.status),
        "events": events,
    }


class WorkflowRuntimeApprovalDecisionRequest(BaseModel):
    """Decision payload for runtime workflow approval gates."""

    action: str = Field(..., description="approve or deny")
    reason: Optional[str] = Field(None, description="Optional approval or denial reason")
    checkpoint_id: Optional[str] = Field(None, description="Optional checkpoint override for resume")


@router.post("/approval-requests/{request_id}/decision", status_code=status.HTTP_200_OK)
async def decide_runtime_approval_request(
    request_id: str,
    payload: WorkflowRuntimeApprovalDecisionRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Approve or deny a paused workflow runtime approval request and resume if possible."""
    from modules.services.runtime_approval_service import WorkflowRuntimeApprovalService

    approval_request = db.query(WorkflowApprovalRequest).filter(
        WorkflowApprovalRequest.request_id == request_id
    ).first()
    if not approval_request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow approval request not found",
        )

    if approval_request.ecosystem_id is not None and approval_request.ecosystem_id != ecosystem_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Approval request is not accessible in this ecosystem",
        )

    if not current_user.is_superuser:
        require_ecosystem_membership(db, current_user, ecosystem_id)

    service = WorkflowRuntimeApprovalService(db)
    return await service.decide_request(
        request_id=request_id,
        action=payload.action,
        reviewer_user_id=current_user.id,
        reason=payload.reason,
        checkpoint_id=payload.checkpoint_id,
    )


# ─── Validation Endpoints ────────────────────────────────────────────────


@router.post("/validate", response_model=WorkflowValidationResponse)
async def validate_workflow(
    reactflow_definition: Dict[str, Any],
    current_user: User = Depends(current_active_user)
):
    """
    Validate a workflow definition without creating it.
    
    Returns validation errors (including security checks) and workflow information.
    """
    try:
        # Determine user role for security checks
        user_role = "superuser" if current_user.is_superuser else "user"
        
        compiler = WorkflowCompiler(reactflow_definition, user_role=user_role)
        errors = compiler.validate()
        
        # Add security validation errors
        security_errors = compiler.validate_security()
        if security_errors:
            errors.extend(security_errors)
        
        workflow_info = None
        if not errors:
            workflow_info = compiler.get_workflow_info()
        
        return WorkflowValidationResponse(
            valid=len(errors) == 0,
            errors=errors,
            workflow_info=workflow_info
        )
    
    except Exception as e:
        logger.error(f"Validation error: {str(e)}")
        return WorkflowValidationResponse(
            valid=False,
            errors=[f"Validation failed: {str(e)}"]
        )


@router.post("/{slug}/validate-execution", response_model=Dict[str, Any])
async def validate_workflow_execution(
    slug: str,
    input_state: Dict[str, Any],
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """
    Validate workflow before execution.

    Performs comprehensive pre-execution validation including:
    - Workflow structure
    - Node configurations
    - State dependencies
    - Provider availability
    - Resource quotas

    Returns validation result with errors and warnings.
    """
    try:
        # Get workflow by slug
        workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)
        
        # Get ecosystem ID from workflow or user
        ecosystem_id = workflow.ecosystem_id
        
        # Create validator
        from modules.workflows.validator import WorkflowValidator
        validator = WorkflowValidator(db)
        
        # Perform pre-execution validation
        result = validator.validate_pre_execution(
            workflow=workflow,
            ecosystem_id=ecosystem_id,
            input_state=input_state
        )

        result["runtime_limits"] = _build_runtime_limits(workflow)
        if not workflow.is_active:
            result.setdefault("errors", []).append("Workflow is inactive")
            result["valid"] = False
            result["can_execute"] = False
        result["viewer_can_execute"] = bool(result.get("can_execute"))
        result["restricted_node_types"] = _get_restricted_node_types_for_definition(
            workflow.reactflow_definition or {}
        )
        
        return result
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "pre-execution validation", logger)


@router.get("/node-types", response_model=List[str])
async def list_node_types(
    current_user: User = Depends(current_active_user)
):
    """
    List all available node types.
    
    Returns a list of node type identifiers.
    """
    from modules.workflows.compiler import get_node_registry
    return list(get_node_registry().keys())


@router.get("/node-types/catalog", response_model=List[NodeTypeCatalogEntry])
async def list_node_type_catalog(
    current_user: User = Depends(current_active_user)
):
    """List node types with policy metadata for the current user."""
    from modules.workflows.compiler import get_node_registry, get_node_metadata

    user_role = "superuser" if current_user.is_superuser else "user"
    catalog: List[Dict[str, Any]] = []
    for node_type in sorted(get_node_registry().keys()):
        metadata = get_node_metadata(node_type)
        catalog.append(
            {
                "type": node_type,
                "category": metadata.get("category", "system"),
                "label": metadata.get("label", node_type),
                "description": metadata.get("description", ""),
                "config_schema": metadata.get("config_schema", {}),
                "restricted": bool(metadata.get("restricted")),
                "required_role": metadata.get("required_role"),
                "security_level": metadata.get("security_level", "low"),
                "available": not metadata.get("restricted") or user_role == metadata.get("required_role"),
                "current_user_role": user_role,
            }
        )
    return catalog


@router.get("/node-types/{node_type}/metadata", response_model=Dict[str, Any])
async def get_node_type_metadata(
    node_type: str,
    current_user: User = Depends(current_active_user)
):
    """
    Get metadata for a specific node type, including security information.
    
    Returns:
        - restricted: Whether node requires special permissions
        - required_role: Required user role (e.g., "superuser")
        - security_level: Security level ("high", "medium", "low")
        - available: Whether current user can use this node
    """
    from modules.workflows.compiler import get_node_registry, get_node_metadata
    
    registry = get_node_registry()
    if node_type not in registry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Node type '{node_type}' not found"
        )
    
    metadata = get_node_metadata(node_type)
    
    # Add availability check for current user
    user_role = "superuser" if current_user.is_superuser else "user"
    metadata["available"] = not metadata.get("restricted") or user_role == metadata.get("required_role")
    metadata["current_user_role"] = user_role
    
    return metadata


# ─── Phase 2: Dynamic Resource Endpoints ────────────────────────────────


@router.get("/resources/collections")
async def list_workflow_collections(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """
    List vector collections available for workflow nodes.
    Returns collections from the user's ecosystem.
    """
    ecosystem = get_user_ecosystem(current_user, db, ecosystem_id)
    
    try:
        from modules.models import EcosystemVectorCollection
        
        collections = db.query(EcosystemVectorCollection).filter(
            EcosystemVectorCollection.ecosystem_id == ecosystem.id
        ).all()
        
        return {
            "collections": [
                {
                    "name": c.collection_name,
                    "description": c.description,
                    "document_count": c.document_count or 0,
                    "embedding_model": c.created_for_model,
                    "provider": c.created_for_provider,
                    "auto_created": c.auto_created,
                }
                for c in collections
            ]
        }
    except Exception as e:
        logger.error(f"Error listing collections: {str(e)}")
        return {"collections": []}


@router.get("/resources/embedding-models")
async def list_embedding_models(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """
    List available embedding models for workflow nodes.
    Returns models from configured providers with API keys.
    """
    ecosystem = get_user_ecosystem(current_user, db, ecosystem_id)
    
    try:
        from modules.providers.unified_model_resolver import UnifiedModelResolver
        from modules.services.credential_service import UnifiedCredentialService

        cred_svc = UnifiedCredentialService(db, ecosystem.id)
        provider_names = {
            p["provider"] for p in cred_svc.list_configured_providers(include_cascaded=True)
        }

        models = []
        resolver = UnifiedModelResolver(ecosystem.id)

        # Check each provider with configured credentials (unified secret store)
        for provider in sorted(provider_names):
            try:
                # Get models for this provider
                provider_models = resolver.get_available_models(provider)
                
                # Filter to embedding models only
                for model in provider_models:
                    capabilities = model.get('capabilities', [])
                    if 'embeddings' in capabilities or 'embedding' in model.get('name', '').lower():
                        models.append({
                            "id": f"{provider}:{model['name']}",
                            "name": model.get('display_name', model['name']),
                            "provider": provider,
                            "dimensions": model.get('metadata', {}).get('dimensions'),
                            "max_tokens": model.get('metadata', {}).get('max_tokens'),
                        })
            except Exception as e:
                logger.warning(f"Could not get models for provider {provider}: {e}")
                continue
        
        # Add default/fallback models if none found
        if not models:
            models = [
                {
                    "id": "openai:text-embedding-3-small",
                    "name": "OpenAI Text Embedding 3 Small",
                    "provider": "openai",
                    "dimensions": 1536,
                    "max_tokens": 8191,
                }
            ]
        
        return {"models": models}
        
    except Exception as e:
        logger.error(f"Error listing embedding models: {str(e)}")
        return {"models": []}

@router.get("/resources/tts-voices")
async def list_tts_voices(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """
    List available TTS voices for workflow nodes.
    Returns voices from configured TTS providers (ElevenLabs, OpenAI, etc.).
    """
    ecosystem = get_user_ecosystem(current_user, db, ecosystem_id)
    
    try:
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager
        from modules.services.credential_service import UnifiedCredentialService

        # Get ecosystem settings
        config_manager = CascadingConfigManager()
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem.id)

        cred_svc = UnifiedCredentialService(db, ecosystem.id)
        provider_names = {
            p["provider"] for p in cred_svc.list_configured_providers(include_cascaded=True)
        }

        voices = []

        # Check each provider with configured credentials (unified secret store)
        for provider in sorted(provider_names):
            try:
                # Check if provider supports TTS
                provider_config = ecosystem_settings.get('provider_configs', {}).get(provider, {})
                capabilities = provider_config.get('capabilities', {})
                
                if not capabilities.get('text_to_speech', False):
                    continue
                
                # Get provider client
                cfg = {
                    "providers": {
                        provider: {
                            "client_class": f"modules.providers.{provider}:Client",
                            "chat_model": None,
                        }
                    },
                    "providers_config": ecosystem_settings.get('providers_config', {})
                }
                
                client = get_llm_client(provider, cfg, ecosystem.id, use_litellm=False)
                
                # Check if client has get_voices method
                if hasattr(client, 'get_voices'):
                    provider_voices = client.get_voices()
                    
                    for voice in provider_voices:
                        voices.append({
                            "id": voice.get('voice_id', voice.get('name', '')),
                            "name": voice.get('name', ''),
                            "provider": provider,
                            "description": voice.get('description', ''),
                            "language": voice.get('labels', {}).get('language', 'en'),
                            "gender": voice.get('labels', {}).get('gender', ''),
                            "category": voice.get('category', ''),
                        })
                
            except Exception as e:
                logger.warning(f"Could not get voices for provider {provider}: {e}")
                continue
        
        # Add default voice if none found
        if not voices:
            voices = [
                {
                    "id": "default",
                    "name": "Default Voice",
                    "provider": "system",
                    "description": "System default voice",
                    "language": "en",
                    "gender": "",
                    "category": "default",
                }
            ]
        
        return {"voices": voices}
        
    except Exception as e:
        logger.error(f"Error listing TTS voices: {str(e)}")
        return {"voices": []}


# ─── Metrics Endpoints ──────────────────────────────────────────────────


@router.get("/metrics/system", response_model=Dict[str, Any])
async def get_system_metrics(
    current_user: User = Depends(current_active_user)
):
    """
    Get system-wide workflow metrics.
    
    Returns aggregated metrics for all workflows.
    """
    try:
        from modules.workflows.metrics import get_metrics_collector
        
        collector = get_metrics_collector()
        metrics = collector.get_system_metrics()
        
        return metrics
        
    except Exception as e:
        raise create_safe_500_error(e, "getting system metrics", logger)


@router.get("/metrics/workflows", response_model=List[Dict[str, Any]])
async def get_all_workflow_metrics(
    current_user: User = Depends(current_active_user)
):
    """
    Get metrics for all workflows.
    
    Returns detailed metrics for each workflow.
    """
    try:
        from modules.workflows.metrics import get_metrics_collector
        
        collector = get_metrics_collector()
        metrics = collector.get_all_workflow_metrics()
        
        return metrics

    except Exception as e:
        raise create_safe_500_error(e, "getting all workflow metrics", logger)


@router.get("/{slug}/metrics", response_model=Dict[str, Any])
async def get_workflow_metrics(
    slug: str,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """
    Get metrics for a specific workflow.

    Returns detailed execution metrics including node performance.
    """
    try:
        # Check workflow exists and user has access
        workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

        from modules.workflows.metrics import get_metrics_collector

        collector = get_metrics_collector()
        metrics = collector.get_workflow_metrics(workflow.id)

        if metrics is None:
            # Return empty metrics if no executions yet
            return {
                "workflow_id": workflow.id,
                "workflow_slug": workflow.slug,
                "workflow_name": workflow.name,
                "execution_count": 0,
                "success_count": 0,
                "failure_count": 0,
                "success_rate": 0,
                "total_duration_ms": 0,
                "min_duration_ms": 0,
                "max_duration_ms": 0,
                "avg_duration_ms": 0,
                "node_metrics": {},
                "error_categories": {},
                "trigger_types": {}
            }

        return metrics

    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting workflow metrics", logger)


@router.get("/metrics/executions/recent", response_model=List[Dict[str, Any]])
async def get_recent_executions_metrics(
    limit: int = Query(100, ge=1, le=1000),
    current_user: User = Depends(current_active_user)
):
    """
    Get metrics for recent executions.
    
    Returns a list of recent execution metrics.
    """
    try:
        from modules.workflows.metrics import get_metrics_collector
        
        collector = get_metrics_collector()
        metrics = collector.get_recent_executions(limit=limit)
        
        return metrics
        
    except Exception as e:
        raise create_safe_500_error(e, "getting recent execution metrics", logger)


@router.get("/metrics/summary", response_model=Dict[str, Any])
async def get_metrics_summary(
    workflow_id: Optional[int] = Query(None),
    hours: Optional[int] = Query(None, ge=1, le=720),  # Max 30 days
    current_user: User = Depends(current_active_user)
):
    """
    Get metrics summary with optional filtering.
    
    Can filter by workflow ID and/or time window.
    """
    try:
        from modules.workflows.metrics import get_metrics_collector
        from datetime import timedelta
        
        collector = get_metrics_collector()
        
        time_window = None
        if hours is not None:
            time_window = timedelta(hours=hours)
        
        summary = collector.get_metrics_summary(
            workflow_id=workflow_id,
            time_window=time_window
        )
        
        return summary
        
    except Exception as e:
        raise create_safe_500_error(e, "getting metrics summary", logger)


@router.get("/metrics/nodes", response_model=List[Dict[str, Any]])
async def get_node_performance_metrics(
    node_type: Optional[str] = Query(None),
    current_user: User = Depends(current_active_user)
):
    """
    Get node performance metrics across all workflows.
    
    Can optionally filter by node type.
    """
    try:
        from modules.workflows.metrics import get_metrics_collector
        
        collector = get_metrics_collector()
        metrics = collector.get_node_performance(node_type=node_type)
        
        return metrics
        
    except Exception as e:
        raise create_safe_500_error(e, "getting node performance metrics", logger)


# ─── Queue Management Endpoints ─────────────────────────────────────────


@router.post("/{slug}/queue", response_model=Dict[str, Any])
async def queue_workflow_execution(
    slug: str,
    input_state: Dict[str, Any],
    priority: str = Query("normal", pattern="^(critical|high|normal|low|deferred)$"),
    max_retries: int = Query(3, ge=0, le=10),
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """
    Queue a workflow execution.

    Instead of executing immediately, adds the workflow to the execution queue
    where it will be processed based on priority and concurrency limits.
    """
    try:
        # Check workflow exists and user has access
        workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

        from modules.workflows.queue import get_execution_queue, QueuePriority

        # Map string priority to enum
        priority_map = {
            "critical": QueuePriority.CRITICAL,
            "high": QueuePriority.HIGH,
            "normal": QueuePriority.NORMAL,
            "low": QueuePriority.LOW,
            "deferred": QueuePriority.DEFERRED
        }

        queue = get_execution_queue()
        queue_item_id = await queue.enqueue(
            workflow_id=workflow.id,
            workflow_name=workflow.name,
            input_state=input_state,
            trigger_type="manual",
            triggered_by_user_id=current_user.id,
            priority=priority_map[priority],
            max_retries=max_retries
        )

        return {
            "queue_item_id": queue_item_id,
            "workflow_slug": workflow.slug,
            "priority": priority,
            "status": "queued"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "queuing workflow execution", logger)


@router.get("/queue/status", response_model=Dict[str, Any])
async def get_queue_status(
    current_user: User = Depends(current_active_user)
):
    """
    Get current queue status.
    
    Returns statistics about the execution queue.
    """
    try:
        from modules.workflows.queue import get_execution_queue
        
        queue = get_execution_queue()
        status = queue.get_queue_status()
        
        return status
        
    except Exception as e:
        raise create_safe_500_error(e, "getting queue status", logger)


@router.get("/queue/items", response_model=List[Dict[str, Any]])
async def get_queued_items(
    priority: Optional[str] = Query(None, pattern="^(critical|high|normal|low|deferred)$"),
    current_user: User = Depends(current_active_user)
):
    """
    Get list of queued items.
    
    Can optionally filter by priority.
    """
    try:
        from modules.workflows.queue import get_execution_queue, QueuePriority
        
        queue = get_execution_queue()
        
        priority_enum = None
        if priority:
            priority_map = {
                "critical": QueuePriority.CRITICAL,
                "high": QueuePriority.HIGH,
                "normal": QueuePriority.NORMAL,
                "low": QueuePriority.LOW,
                "deferred": QueuePriority.DEFERRED
            }
            priority_enum = priority_map[priority]
        
        items = queue.get_queued_items(priority=priority_enum)
        
        return items
        
    except Exception as e:
        raise create_safe_500_error(e, "getting queued items", logger)


@router.get("/queue/running", response_model=List[Dict[str, Any]])
async def get_running_items(
    current_user: User = Depends(current_active_user)
):
    """
    Get list of currently running items.
    """
    try:
        from modules.workflows.queue import get_execution_queue
        
        queue = get_execution_queue()
        items = queue.get_running_items()
        
        return items
        
    except Exception as e:
        raise create_safe_500_error(e, "getting running items", logger)


@router.get("/queue/completed", response_model=List[Dict[str, Any]])
async def get_completed_queue_items(
    limit: int = Query(100, ge=1, le=1000),
    current_user: User = Depends(current_active_user)
):
    """
    Get list of completed queue items.
    """
    try:
        from modules.workflows.queue import get_execution_queue
        
        queue = get_execution_queue()
        items = queue.get_completed_items(limit=limit)
        
        return items
        
    except Exception as e:
        raise create_safe_500_error(e, "getting completed items", logger)


# ============================================================================
# Workflow Analytics Endpoints
# ============================================================================

@router.get("/analytics/summary")
async def get_workflow_analytics_summary(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    time_range: str = Query("7d", pattern="^(1d|7d|30d|90d)$"),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get workflow execution analytics summary.
    
    Returns aggregate metrics for workflow executions:
    - Total executions
    - Success rate
    - Average duration
    - Executions by status
    - Workflow overview
    
    **Multi-Database Aware**: Uses WorkflowDataService for consistent data access.
    **Updated**: Now uses WorkflowDataService (v0.32.4)
    """
    try:
        if ecosystem_id is None:
            if not current_user.is_superuser:
                raise HTTPException(status_code=403, detail="Platform workflow analytics requires superuser privileges")
        else:
            if not current_user.is_superuser and ecosystem_id != header_ecosystem_id:
                raise HTTPException(status_code=403, detail="Non-superusers cannot query other ecosystems")
            require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

        from modules.services.workflow_data_service import WorkflowDataService
        
        # Convert legacy time range format
        time_map = {"1d": "1d", "7d": "7d", "1m": "30d", "3m": "90d", "6m": "90d"}
        normalized_time_range = time_map.get(time_range, "7d")

        # Cache (TTL-only): safe staleness for aggregated analytics
        cache_key = None
        try:
            scope = f"eco:{ecosystem_id}" if ecosystem_id is not None else "platform"
            cache_key = _wk("analytics_summary", scope, "range", normalized_time_range)
            cached = cache_manager.get_json(cache_key)
            if cached is not None:
                return cached
        except Exception:
            cache_key = None
        
        # Create service
        service = WorkflowDataService(db, ecosystem_id=ecosystem_id)
        
        # Get comprehensive stats
        stats = service.get_all_stats(
            time_range=normalized_time_range,
            include_node_stats=False,
            include_leaderboard=False,
            include_prompt_graphs=True
        )
        
        # Format response to match legacy API contract
        overview = stats["overview"]
        execution_summary = stats["execution_summary"]
        
        response = {
            "success": True,
            "data": {
                "total_executions": execution_summary["total_executions"],
                "success_count": execution_summary["completed"],
                "failure_count": execution_summary["failed"],
                "success_rate": execution_summary["success_rate"],
                "avg_duration_ms": execution_summary["average_duration_seconds"] * 1000,
                "executions_by_status": {
                    "completed": execution_summary["completed"],
                    "failed": execution_summary["failed"],
                    "running": execution_summary["running"],
                    "pending": execution_summary["pending"],
                    "cancelled": execution_summary["cancelled"]
                },
                "workflow_overview": overview,
                "time_range": time_range
            },
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

        try:
            if cache_key:
                cache_manager.set_json(cache_key, jsonable_encoder(response), ttl=60)
        except Exception:
            pass

        return response
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting workflow analytics summary", logger)


@router.get("/analytics/executions")
async def get_workflow_execution_analytics(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    workflow_id: Optional[int] = Query(None, description="Filter by workflow ID"),
    status: Optional[str] = Query(None, pattern="^(pending|running|completed|failed|cancelled)$"),
    time_range: str = Query("7d", pattern="^(1d|7d|1m|3m|6m)$"),
    limit: int = Query(50, ge=1, le=500),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get detailed workflow execution analytics.

    Returns list of executions with filters for detailed analysis.

    **Multi-Database Aware**: Routes query to ecosystem-specific database if configured.

    LOGICAL SECTIONS (169 lines):
    1. Access Control (lines ~1632-1643) - Verify user permissions
    2. Cache Check (lines ~1645-1665) - Check for cached results
    3. Time Range Parsing (lines ~1667-1679) - Parse time range parameters
    4. All Ecosystems Query Path (lines ~1681-1714) - Query across ecosystems
    5. Single Ecosystem Query Path (lines ~1715-1742) - Query specific ecosystem
    6. Response Formatting (lines ~1744-1768) - Format execution results
    7. Cache Update & Return (lines ~1771-1783) - Update cache and return
    """
    try:
        # =============================================================
        # SECTION 1: ACCESS CONTROL
        # Verify user permissions for analytics
        # =============================================================
        # Access control:
        # - Platform-wide analytics (ecosystem_id omitted) requires superuser.
        # - Ecosystem analytics requires membership unless superuser.
        if ecosystem_id is None:
            if not current_user.is_superuser:
                raise HTTPException(status_code=403, detail="Platform execution analytics requires superuser privileges")
        else:
            if not current_user.is_superuser and ecosystem_id != header_ecosystem_id:
                raise HTTPException(status_code=403, detail="Non-superusers cannot query other ecosystems")
            if not current_user.is_superuser:
                require_ecosystem_membership(current_user, header_ecosystem_id)

        # =============================================================
        # SECTION 2: CACHE CHECK
        # Check for cached results
        # =============================================================
        # Cache after permission checks
        cache_key = None
        try:
            scope = f"eco:{ecosystem_id}" if ecosystem_id is not None else "platform"
            cache_key = _wk(
                "analytics_executions",
                scope,
                "workflow",
                workflow_id if workflow_id is not None else "all",
                "status",
                status if status is not None else "all",
                "range",
                time_range,
                "limit",
                limit,
            )
            cached = cache_manager.get_json(cache_key)
            if cached is not None:
                return cached
        except Exception:
            cache_key = None

        # =============================================================
        # SECTION 3: TIME RANGE PARSING
        # Parse time range parameters
        # =============================================================
        # Parse time range
        from datetime import timedelta
        from modules.services.database_aware_query_service import DatabaseAwareQueryService

        time_delta_map = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "1m": timedelta(days=30),
            "3m": timedelta(days=90),
            "6m": timedelta(days=180)
        }
        time_delta = time_delta_map.get(time_range, timedelta(days=7))
        start_date = datetime.now(timezone.utc) - time_delta

        # =============================================================
        # SECTION 4: ALL ECOSYSTEMS QUERY PATH
        # Query across all ecosystems when no filter specified
        # =============================================================
        # Determine target ecosystem
        target_ecosystem_id = ecosystem_id
        if not target_ecosystem_id:
            # If no ecosystem specified, query all ecosystems
            ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
            
            query_service = DatabaseAwareQueryService(db)
            all_results = []
            
            for ecosystem in ecosystems:
                ecosystem_db = query_service.get_ecosystem_session(ecosystem.id)
                try:
                    query = ecosystem_db.query(WorkflowExecution, LangGraphWorkflow).join(
                        LangGraphWorkflow,
                        WorkflowExecution.workflow_id == LangGraphWorkflow.id
                    ).filter(
                        WorkflowExecution.ecosystem_id == ecosystem.id,
                        WorkflowExecution.started_at >= start_date
                    )
                    
                    if workflow_id:
                        query = query.filter(WorkflowExecution.workflow_id == workflow_id)
                    if status:
                        query = query.filter(WorkflowExecution.status == status)
                    
                    results = query.order_by(desc(WorkflowExecution.started_at)).limit(limit).all()
                    all_results.extend(results)
                finally:
                    if ecosystem_db != db:
                        ecosystem_db.close()
            
            # Sort all results and limit
            all_results.sort(key=lambda x: x[0].started_at or datetime.min, reverse=True)
            results = all_results[:limit]

        # =============================================================
        # SECTION 5: SINGLE ECOSYSTEM QUERY PATH
        # Query specific ecosystem with access checks
        # =============================================================
        else:
            # Check access
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            
            # Get ecosystem database
            query_service = DatabaseAwareQueryService(db)
            ecosystem_db = query_service.get_ecosystem_session(target_ecosystem_id)
            
            try:
                query = ecosystem_db.query(WorkflowExecution, LangGraphWorkflow).join(
                    LangGraphWorkflow,
                    WorkflowExecution.workflow_id == LangGraphWorkflow.id
                ).filter(
                    WorkflowExecution.ecosystem_id == target_ecosystem_id,
                    WorkflowExecution.started_at >= start_date
                )
                
                if workflow_id:
                    query = query.filter(WorkflowExecution.workflow_id == workflow_id)
                if status:
                    query = query.filter(WorkflowExecution.status == status)
                
                results = query.order_by(desc(WorkflowExecution.started_at)).limit(limit).all()
            finally:
                if ecosystem_db != db:
                    ecosystem_db.close()

        # =============================================================
        # SECTION 6: RESPONSE FORMATTING
        # Format execution results for response
        # =============================================================
        # Format response
        executions = []
        for execution, workflow in results:
            executions.append({
                "execution_id": execution.id,
                "workflow_id": workflow.id,
                "workflow_name": workflow.name,
                "ecosystem_id": execution.ecosystem_id or workflow.ecosystem_id,
                "status": execution.status,
                "trigger_type": execution.trigger_type,
                "started_at": execution.started_at.isoformat() if execution.started_at else None,
                "completed_at": execution.completed_at.isoformat() if execution.completed_at else None,
                "duration_ms": execution.duration_ms,
                "nodes_executed": execution.nodes_executed,
                "current_node": execution.current_node,
                "error_message": execution.error_message,
                "error_node": execution.error_node,
                "retry_count": execution.retry_count,
                # Cost tracking fields
                "total_input_tokens": execution.total_input_tokens,
                "total_output_tokens": execution.total_output_tokens,
                "total_cost_usd": float(execution.total_cost_usd) if execution.total_cost_usd is not None else None,
            })

        # =============================================================
        # SECTION 7: CACHE UPDATE & RETURN
        # Update cache and return response
        # =============================================================
        response = {
            "success": True,
            "data": executions,
            "total": len(executions),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

        try:
            if cache_key:
                cache_manager.set_json(cache_key, jsonable_encoder(response), ttl=60)
        except Exception:
            pass

        return response
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting workflow execution analytics", logger)


@router.get("/analytics/nodes")
async def get_workflow_node_analytics(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    workflow_id: Optional[int] = Query(None, description="Filter by workflow ID"),
    time_range: str = Query("7d", pattern="^(1d|7d|1m|3m|6m)$"),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get workflow node execution analytics.

    Returns aggregate metrics for node executions:
    - Execution count per node type
    - Average duration per node type
    - Success rate per node type
    - Slowest nodes

    **Multi-Database Aware**: Routes query to ecosystem-specific database if configured.

    LOGICAL SECTIONS (174 lines):
    1. Cache Check (lines ~1805-1822) - Check for cached results
    2. Time Range Parsing (lines ~1824-1836) - Parse time range parameters
    3. All Ecosystems Query Path (lines ~1838-1870) - Query across ecosystems
    4. Single Ecosystem Query Path (lines ~1871-1899) - Query specific ecosystem
    5. Statistics Aggregation (lines ~1901-1922) - Aggregate by node type
    6. Analytics Calculation (lines ~1923-1940) - Calculate success rates
    7. Response & Cache Update (lines ~1942-1960) - Build and cache response
    """
    try:
        if ecosystem_id is None:
            if not current_user.is_superuser:
                raise HTTPException(status_code=403, detail="Platform node analytics requires superuser privileges")
        else:
            if not current_user.is_superuser and ecosystem_id != header_ecosystem_id:
                raise HTTPException(status_code=403, detail="Non-superusers cannot query other ecosystems")
            require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

        # =============================================================
        # SECTION 1: CACHE CHECK
        # Check for cached results
        # =============================================================
        # Cache (TTL-only): node aggregation can be expensive.
        cache_key = None
        try:
            scope = f"eco:{ecosystem_id}" if ecosystem_id is not None else "platform"
            cache_key = _wk(
                "analytics_nodes",
                scope,
                "workflow",
                workflow_id if workflow_id is not None else "all",
                "range",
                time_range,
            )
            cached = cache_manager.get_json(cache_key)
            if cached is not None:
                return cached
        except Exception:
            cache_key = None

        # =============================================================
        # SECTION 2: TIME RANGE PARSING
        # Parse time range parameters
        # =============================================================
        # Parse time range
        from datetime import timedelta
        from modules.services.database_aware_query_service import DatabaseAwareQueryService

        time_delta_map = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "1m": timedelta(days=30),
            "3m": timedelta(days=90),
            "6m": timedelta(days=180)
        }
        time_delta = time_delta_map.get(time_range, timedelta(days=7))
        start_date = datetime.now(timezone.utc) - time_delta

        # =============================================================
        # SECTION 3: ALL ECOSYSTEMS QUERY PATH
        # Query across all ecosystems when no filter specified
        # =============================================================
        # Determine target ecosystem
        target_ecosystem_id = ecosystem_id
        if not target_ecosystem_id:
            # Query all ecosystems
            ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
            
            query_service = DatabaseAwareQueryService(db)
            all_nodes = []
            
            for ecosystem in ecosystems:
                ecosystem_db = query_service.get_ecosystem_session(ecosystem.id)
                try:
                    query = ecosystem_db.query(WorkflowNodeExecution).join(
                        WorkflowExecution,
                        WorkflowNodeExecution.execution_id == WorkflowExecution.id
                    ).join(
                        LangGraphWorkflow,
                        WorkflowExecution.workflow_id == LangGraphWorkflow.id
                    ).filter(
                        WorkflowExecution.ecosystem_id == ecosystem.id,
                        WorkflowExecution.started_at >= start_date
                    )
                    
                    if workflow_id:
                        query = query.filter(WorkflowExecution.workflow_id == workflow_id)
                    
                    nodes = query.all()
                    all_nodes.extend(nodes)
                finally:
                    if ecosystem_db != db:
                        ecosystem_db.close()
            
            node_executions = all_nodes

        # =============================================================
        # SECTION 4: SINGLE ECOSYSTEM QUERY PATH
        # Query specific ecosystem with access checks
        # =============================================================
        else:
            # Check access
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            
            # Get ecosystem database
            query_service = DatabaseAwareQueryService(db)
            ecosystem_db = query_service.get_ecosystem_session(target_ecosystem_id)
            
            try:
                query = ecosystem_db.query(WorkflowNodeExecution).join(
                    WorkflowExecution,
                    WorkflowNodeExecution.execution_id == WorkflowExecution.id
                ).join(
                    LangGraphWorkflow,
                    WorkflowExecution.workflow_id == LangGraphWorkflow.id
                ).filter(
                    WorkflowExecution.ecosystem_id == target_ecosystem_id,
                    WorkflowExecution.started_at >= start_date
                )
                
                if workflow_id:
                    query = query.filter(WorkflowExecution.workflow_id == workflow_id)
                
                node_executions = query.all()
            finally:
                if ecosystem_db != db:
                    ecosystem_db.close()

        # =============================================================
        # SECTION 5: STATISTICS AGGREGATION
        # Aggregate execution stats by node type
        # =============================================================
        # Aggregate by node type
        node_stats = {}
        for node_exec in node_executions:
            node_type = node_exec.node_type
            if node_type not in node_stats:
                node_stats[node_type] = {
                    "node_type": node_type,
                    "execution_count": 0,
                    "success_count": 0,
                    "failure_count": 0,
                    "durations": []
                }
            
            node_stats[node_type]["execution_count"] += 1
            if node_exec.status == "completed":
                node_stats[node_type]["success_count"] += 1
            elif node_exec.status == "failed":
                node_stats[node_type]["failure_count"] += 1
            
            if node_exec.duration_ms is not None:
                node_stats[node_type]["durations"].append(node_exec.duration_ms)

        # =============================================================
        # SECTION 6: ANALYTICS CALCULATION
        # Calculate success rates and average durations
        # =============================================================
        # Calculate statistics
        node_analytics = []
        for node_type, stats in node_stats.items():
            durations = stats["durations"]
            avg_duration = sum(durations) / len(durations) if durations else 0
            success_rate = (stats["success_count"] / stats["execution_count"] * 100) if stats["execution_count"] > 0 else 0
            
            node_analytics.append({
                "node_type": node_type,
                "execution_count": stats["execution_count"],
                "success_count": stats["success_count"],
                "failure_count": stats["failure_count"],
                "success_rate": round(success_rate, 2),
                "avg_duration_ms": round(avg_duration, 2)
            })
        
        # Sort by execution count
        node_analytics.sort(key=lambda x: x["execution_count"], reverse=True)

        # =============================================================
        # SECTION 7: RESPONSE & CACHE UPDATE
        # Build response and update cache
        # =============================================================
        response = {
            "success": True,
            "data": node_analytics,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

        try:
            if cache_key:
                cache_manager.set_json(cache_key, jsonable_encoder(response), ttl=60)
        except Exception:
            pass

        return response
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting workflow node analytics", logger)


@router.get("/queue/items/{queue_item_id}", response_model=Dict[str, Any])
async def get_queue_item(
    queue_item_id: str,
    current_user: User = Depends(current_active_user)
):
    """
    Get details of a specific queue item.
    """
    try:
        from modules.workflows.queue import get_execution_queue
        
        queue = get_execution_queue()
        item = queue.get_item(queue_item_id)
        
        if not item:
            raise HTTPException(status_code=404, detail="Queue item not found")
        
        return item
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting queue item", logger)


@router.delete("/queue/items/{queue_item_id}", response_model=Dict[str, Any])
async def cancel_queue_item(
    queue_item_id: str,
    current_user: User = Depends(current_active_user)
):
    """
    Cancel a queued execution.
    
    Only works for items that are still in the queue (not yet running).
    """
    try:
        from modules.workflows.queue import get_execution_queue
        
        queue = get_execution_queue()
        cancelled = await queue.cancel(queue_item_id)
        
        if not cancelled:
            raise HTTPException(
                status_code=400,
                detail="Cannot cancel item (not found or already running/completed)"
            )
        
        return {
            "queue_item_id": queue_item_id,
            "status": "cancelled"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "cancelling queue item", logger)


@router.post("/queue/items/{queue_item_id}/retry", response_model=Dict[str, Any])
async def retry_queue_item(
    queue_item_id: str,
    current_user: User = Depends(current_active_user)
):
    """
    Retry a failed execution.
    
    Adds the failed item back to the queue if it hasn't exceeded max retries.
    """
    try:
        from modules.workflows.queue import get_execution_queue
        
        queue = get_execution_queue()
        retried = await queue.retry(queue_item_id)
        
        if not retried:
            raise HTTPException(
                status_code=400,
                detail="Cannot retry item (not found, not failed, or max retries reached)"
            )
        
        return {
            "queue_item_id": queue_item_id,
            "status": "requeued"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "retrying queue item", logger)


# ============================================================================
# Comprehensive Workflow Statistics (New in v0.32.4)
# ============================================================================

@router.get("/stats")
async def get_workflow_stats(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID. If not provided, returns platform-wide stats."),
    time_range: str = Query("7d", pattern="^(1d|7d|30d|90d)$"),
    include_nodes: bool = Query(True, description="Include node execution statistics"),
    include_leaderboard: bool = Query(True, description="Include workflow leaderboard"),
    include_prompt_graphs: bool = Query(True, description="Include prompt graph statistics"),
    node_limit: int = Query(20, ge=1, le=100, description="Max nodes in node stats"),
    workflow_limit: int = Query(10, ge=1, le=50, description="Max workflows in leaderboard"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get comprehensive workflow statistics using WorkflowDataService.
    
    **New in v0.32.4**: Unified endpoint for all workflow analytics.
    
    Returns:
    - Workflow overview (counts, versions, active/inactive)
    - Execution summary (success rates, durations, costs)
    - Node execution statistics (performance, latency by node type)
    - Workflow leaderboard (most executed workflows)
    - Prompt graph statistics
    
    **Multi-Database Aware**: Automatically routes to correct database.
    **Supports**: Platform-wide (superuser) and ecosystem-specific queries.
    
    **Performance**: Uses optimized queries with database-aware routing.
    """
    try:
        from modules.services.workflow_data_service import WorkflowDataService
        
        # Access control aligned with app multitenancy:
        # - Platform-wide stats (ecosystem_id omitted) require superuser.
        # - Ecosystem-scoped stats require membership unless superuser.
        if ecosystem_id is None:
            if not current_user.is_superuser:
                raise HTTPException(status_code=403, detail="Platform workflow stats require superuser privileges")
        else:
            if not current_user.is_superuser:
                # We don't have header_ecosystem_id injected on this endpoint, so enforce membership for requested ecosystem_id.
                require_ecosystem_membership(current_user, ecosystem_id)

        # Cache (TTL-only): expensive aggregation, safe staleness
        cache_key = None
        try:
            scope = f"eco:{ecosystem_id}" if ecosystem_id is not None else "platform"
            cache_key = _wk(
                "stats",
                scope,
                "range",
                time_range,
                "nodes",
                include_nodes,
                "leaderboard",
                include_leaderboard,
                "prompt_graphs",
                include_prompt_graphs,
                "node_limit",
                node_limit,
                "workflow_limit",
                workflow_limit,
            )
            cached = cache_manager.get_json(cache_key)
            if cached is not None:
                return cached
        except Exception:
            cache_key = None
        
        # Check ecosystem access if specified
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Create service (None for platform-wide)
        service = WorkflowDataService(db, ecosystem_id=ecosystem_id)
        
        # Get comprehensive stats
        stats = service.get_all_stats(
            time_range=time_range,
            include_node_stats=include_nodes,
            include_leaderboard=include_leaderboard,
            include_prompt_graphs=include_prompt_graphs,
            node_limit=node_limit,
            workflow_limit=workflow_limit
        )

        response = {
            "success": True,
            "data": stats,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

        try:
            if cache_key:
                cache_manager.set_json(cache_key, jsonable_encoder(response), ttl=60)
        except Exception:
            pass

        return response

    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting workflow stats", logger)


# ============================================================================
# Workflow Trend Analysis & Health Endpoints (Phase 7)
# ============================================================================

@router.get("/analytics/trends")
async def get_workflow_trends(
    workflow_id: Optional[int] = Query(None, description="Specific workflow (None = ecosystem aggregate)"),
    period_type: str = Query("daily", pattern="^(hourly|daily|weekly)$"),
    periods: int = Query(30, ge=7, le=90, description="Number of periods to analyze"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get workflow execution trend analysis.

    Returns historical metrics snapshots with trend detection
    for execution volume, cost, and success rate.

    **Requires**: WorkflowMetricsSnapshot data (generated by scheduled tasks)
    """
    try:
        from modules.services.workflow_metrics_service import WorkflowMetricsService

        service = WorkflowMetricsService(db, ecosystem_id=ecosystem_id)
        trends = service.get_trend_analysis(
            workflow_id=workflow_id,
            period_type=period_type,
            periods=periods,
        )

        return {
            "success": True,
            "workflow_id": workflow_id,
            "ecosystem_id": ecosystem_id,
            "period_type": period_type,
            "periods_analyzed": len(trends.get("data_points", [])),
            **trends,
        }

    except Exception as e:
        raise create_safe_500_error(e, "getting workflow trends", logger)


@router.get("/analytics/health/{slug}")
async def get_workflow_health(
    slug: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get health report for a specific workflow.

    Analyzes recent metrics to determine workflow health status,
    identify issues, and provide recommendations.

    Returns:
    - Health status: healthy, warning, critical, unknown
    - Latest execution metrics
    - Error breakdown
    - Slowest nodes
    - Actionable recommendations
    """
    try:
        from modules.services.workflow_metrics_service import WorkflowMetricsService

        # Get workflow by slug
        workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

        service = WorkflowMetricsService(db, ecosystem_id=ecosystem_id)
        health = service.get_workflow_health_report(workflow.id)

        return {
            "success": True,
            "workflow_slug": workflow.slug,
            "workflow_name": workflow.name,
            **health,
        }

    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting workflow health", logger)


@router.get("/analytics/snapshots")
async def list_workflow_snapshots(
    workflow_id: Optional[int] = Query(None, description="Filter by workflow"),
    period_type: str = Query("daily", pattern="^(hourly|daily|weekly)$"),
    limit: int = Query(30, ge=1, le=100),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    List workflow metrics snapshots.

    Returns raw snapshot records for detailed analysis.
    """
    try:
        from modules.models import WorkflowMetricsSnapshot

        query = db.query(WorkflowMetricsSnapshot).filter(
            WorkflowMetricsSnapshot.ecosystem_id == ecosystem_id,
            WorkflowMetricsSnapshot.period_type == period_type,
        )

        if workflow_id:
            query = query.filter(WorkflowMetricsSnapshot.workflow_id == workflow_id)
        else:
            query = query.filter(WorkflowMetricsSnapshot.workflow_id.is_(None))

        snapshots = (
            query
            .order_by(WorkflowMetricsSnapshot.period_start.desc())
            .limit(limit)
            .all()
        )

        return {
            "success": True,
            "count": len(snapshots),
            "snapshots": [
                {
                    "id": s.id,
                    "period_type": s.period_type,
                    "period_start": s.period_start.isoformat(),
                    "period_end": s.period_end.isoformat(),
                    "total_executions": s.total_executions,
                    "successful_executions": s.successful_executions,
                    "failed_executions": s.failed_executions,
                    "success_rate": (
                        s.successful_executions / s.total_executions * 100
                        if s.total_executions > 0 else 0
                    ),
                    "avg_duration_ms": s.avg_duration_ms,
                    "p95_duration_ms": s.p95_duration_ms,
                    "total_cost_usd": float(s.total_cost_usd),
                    "avg_cost_per_execution": float(s.avg_cost_per_execution or 0),
                    "trigger_breakdown": s.trigger_breakdown,
                    "error_breakdown": s.error_breakdown,
                    "execution_change_pct": float(s.execution_change_pct) if s.execution_change_pct else None,
                    "cost_change_pct": float(s.cost_change_pct) if s.cost_change_pct else None,
                }
                for s in snapshots
            ],
        }

    except Exception as e:
        raise create_safe_500_error(e, "listing workflow snapshots", logger)


@router.post("/analytics/aggregate")
async def trigger_metrics_aggregation(
    period_type: str = Query("hourly", pattern="^(hourly|daily|weekly)$"),
    workflow_id: Optional[int] = Query(None, description="Specific workflow to aggregate"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Manually trigger workflow metrics aggregation.

    Creates metrics snapshots for the last complete period.
    Normally runs automatically via scheduled tasks.

    **Requires**: Superuser privileges
    """
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser privileges required")

    try:
        from modules.services.workflow_metrics_service import WorkflowMetricsService

        service = WorkflowMetricsService(db, ecosystem_id=ecosystem_id)
        snapshots = service.create_snapshot(
            period_type=period_type,
            workflow_id=workflow_id,
        )

        return {
            "success": True,
            "period_type": period_type,
            "snapshots_created": len(snapshots),
            "ecosystem_id": ecosystem_id,
            "workflow_id": workflow_id,
        }

    except Exception as e:
        raise create_safe_500_error(e, "triggering metrics aggregation", logger)


# ============================================================================
# WORKFLOW VERSION MANAGEMENT ENDPOINTS (Phase 8)
# Uses universal VersionService for workspace deployments, rollback, and fork
# ============================================================================

@router.get("/{slug}/versions", response_model=Dict[str, Any])
async def get_workflow_version_history(
    slug: str,
    workspace: Optional[str] = Query(None, description="Filter by workspace"),
    limit: int = Query(50, ge=1, le=100),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get version history for a workflow using the universal versioning system.

    Returns EntityVersion records which support workspace deployments,
    rollback tracking, and fork lineage.
    """
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    from modules.services.version_service import VersionService

    try:
        service = VersionService(db, user_id=current_user.id)
        versions = await service.get_history(
            entity_type="workflow",
            entity_id=workflow.id,
            workspace=workspace,
            limit=limit,
        )

        return {
            "workflow_id": workflow.id,
            "workflow_name": workflow.name,
            "workflow_slug": workflow.slug,
            "total_versions": len(versions),
            "versions": [
                {
                    "id": v.id,
                    "version_number": v.version_number,
                    "version_label": v.version_label,
                    "workspace": v.workspace,
                    "is_active": v.is_active,
                    "change_summary": v.change_summary,
                    "changed_fields": v.changed_fields,
                    "config_hash": v.config_hash[:12] + "..." if v.config_hash else None,
                    "created_at": v.created_at.isoformat() if v.created_at else None,
                    "created_by": v.created_by,
                    "deployed_at": v.deployed_at.isoformat() if v.deployed_at else None,
                    "deployed_by": v.deployed_by,
                    "parent_version_id": v.parent_version_id,
                    "forked_from_version_id": v.forked_from_version_id,
                }
                for v in versions
            ],
        }
    except Exception as e:
        raise create_safe_500_error(e, "getting workflow version history", logger)


@router.get("/{slug}/versions/{version_number:int}", response_model=Dict[str, Any])
async def get_workflow_version_details(
    slug: str,
    version_number: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get detailed information about a specific workflow version.

    Includes full config snapshot and diff from previous version.
    """
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    from modules.services.version_service import VersionService

    try:
        service = VersionService(db)
        version = await service.get_version("workflow", workflow.id, version_number)

        if not version:
            raise HTTPException(
                status_code=404,
                detail=f"Version {version_number} not found for workflow {slug}"
            )

        return {
            "workflow_id": workflow.id,
            "workflow_name": workflow.name,
            "version_number": version.version_number,
            "version_label": version.version_label,
            "workspace": version.workspace,
            "is_active": version.is_active,
            "change_summary": version.change_summary,
            "changed_fields": version.changed_fields,
            "diff_from_previous": version.diff_from_previous,
            "config_snapshot": version.config_snapshot,
            "config_hash": version.config_hash,
            "git_sha": version.git_sha,
            "parent_version_id": version.parent_version_id,
            "forked_from_version_id": version.forked_from_version_id,
            "created_at": version.created_at.isoformat() if version.created_at else None,
            "created_by": version.created_by,
            "deployed_at": version.deployed_at.isoformat() if version.deployed_at else None,
            "deployed_by": version.deployed_by,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting workflow version details", logger)


@router.post("/{slug}/versions/{version_number:int}/deploy", response_model=Dict[str, Any])
async def deploy_workflow_version(
    slug: str,
    version_number: int,
    target_workspace: str = Query("production", pattern="^(development|staging|production)$"),
    require_approval: bool = Query(False, description="Require approval before activation"),
    notes: Optional[str] = Query(None, description="Deployment notes"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Deploy a workflow version to a target workspace.

    Supports development, staging, and production workspaces with optional
    approval workflow for production deployments.
    """
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    # Prevent deploying system workflows (unless superuser)
    if workflow.is_system and not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="System workflows can only be deployed by superusers"
        )

    from modules.services.version_service import VersionService

    try:
        service = VersionService(db, user_id=current_user.id, ecosystem_id=ecosystem_id)
        deployment = await service.deploy_version(
            entity_type="workflow",
            entity_id=workflow.id,
            version_number=version_number,
            target_workspace=target_workspace,
            require_approval=require_approval,
            deployment_notes=notes,
        )

        status_msg = (
            f"Version {version_number} pending approval for {target_workspace}"
            if deployment.status == "pending"
            else f"Version {version_number} deployed to {target_workspace}"
        )

        return {
            "success": True,
            "deployment_id": deployment.id,
            "workflow_id": workflow.id,
            "workflow_name": workflow.name,
            "status": deployment.status,
            "from_version": deployment.from_version,
            "to_version": deployment.to_version,
            "target_workspace": target_workspace,
            "deployed_at": deployment.deployed_at.isoformat() if deployment.deployed_at else None,
            "message": status_msg,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise create_safe_500_error(e, "deploying workflow version", logger)


@router.post("/{slug}/versions/rollback", response_model=Dict[str, Any])
async def rollback_workflow_version(
    slug: str,
    target_version: Optional[int] = Query(None, description="Version to rollback to (default: previous)"),
    workspace: str = Query("production", pattern="^(development|staging|production)$"),
    reason: str = Query(..., min_length=1, description="Reason for rollback (required)"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Rollback a workflow to a previous version using the universal versioning system.

    This uses the EntityVersion rollback which:
    - Tracks rollback reason and audit trail
    - Creates a deployment record
    - Supports workspace-specific rollback
    """
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    # Prevent rolling back system workflows (unless superuser)
    if workflow.is_system and not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="System workflows can only be rolled back by superusers"
        )

    from modules.services.version_service import VersionService

    try:
        service = VersionService(db, user_id=current_user.id)
        deployment = await service.rollback(
            entity_type="workflow",
            entity_id=workflow.id,
            target_version=target_version,
            workspace=workspace,
            reason=reason,
        )

        return {
            "success": True,
            "deployment_id": deployment.id,
            "workflow_id": workflow.id,
            "workflow_name": workflow.name,
            "rolled_back_from": deployment.from_version,
            "rolled_back_to": deployment.to_version,
            "workspace": workspace,
            "reason": reason,
            "message": f"Rolled back from v{deployment.from_version} to v{deployment.to_version} in {workspace}",
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise create_safe_500_error(e, "rolling back workflow", logger)


@router.post("/{slug}/versions/{version_number:int}/restore", response_model=Dict[str, Any])
async def restore_workflow_from_version(
    slug: str,
    version_number: int,
    fields: Optional[List[str]] = Query(None, description="Specific fields to restore (default: all)"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Restore a workflow's configuration from a specific version snapshot.

    This actually updates the workflow's current state to match the version.
    Unlike rollback, this doesn't create a deployment record - it directly
    modifies the workflow entity.
    """
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    # Prevent restoring system workflows (unless superuser)
    if workflow.is_system and not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="System workflows can only be restored by superusers"
        )

    from modules.services.version_service import VersionService

    try:
        service = VersionService(db, user_id=current_user.id)
        entity = await service.restore_from_version(
            entity_type="workflow",
            entity_id=workflow.id,
            version_number=version_number,
            fields=fields,
        )

        return {
            "success": True,
            "workflow_id": workflow.id,
            "workflow_name": entity.name,
            "restored_from_version": version_number,
            "fields_restored": fields or "all",
            "message": f"Restored workflow from version {version_number}",
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise create_safe_500_error(e, "restoring workflow from version", logger)


@router.get("/{slug}/versions/compare", response_model=Dict[str, Any])
async def compare_workflow_versions(
    slug: str,
    from_version: int = Query(..., description="Starting version number"),
    to_version: int = Query(..., description="Ending version number"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Compare two workflow versions and show detailed diff.

    Returns field-by-field comparison of configuration changes.
    """
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    from modules.services.version_service import VersionService

    try:
        service = VersionService(db)
        diff = await service.compare_versions(
            entity_type="workflow",
            entity_id=workflow.id,
            from_version=from_version,
            to_version=to_version,
        )

        return {
            "workflow_id": workflow.id,
            "workflow_name": workflow.name,
            "from_version": diff.get("from_version"),
            "to_version": diff.get("to_version"),
            "from_label": diff.get("from_label"),
            "to_label": diff.get("to_label"),
            "type": diff.get("type"),
            "changed_fields": diff.get("changed_fields", []),
            "diff": diff.get("diff", {}),
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise create_safe_500_error(e, "comparing workflow versions", logger)


@router.post("/{slug}/versions/{version_number:int}/fork", response_model=Dict[str, Any])
async def fork_workflow_version(
    slug: str,
    version_number: int,
    new_slug: str = Query(..., min_length=1, max_length=100, description="Slug for the new workflow"),
    target_ecosystem_id: Optional[int] = Query(None, description="Target ecosystem (default: current)"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Fork a workflow version to create a new workflow.

    Creates a new workflow with configuration from the specified version,
    maintaining lineage tracking back to the source.
    """
    # For forking, allow cross-ecosystem access to public workflows
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user, allow_cross_ecosystem=True)

    # Check if user has access (same ecosystem or workflow is public)
    if workflow.ecosystem_id != ecosystem_id and not workflow.is_public:
        raise HTTPException(
            status_code=403,
            detail="Cannot fork private workflow from another ecosystem"
        )

    # Check for duplicate slug in target ecosystem
    target_eco = target_ecosystem_id or ecosystem_id
    require_ecosystem_membership_or_superuser(db, current_user, target_eco)

    existing = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == target_eco,
        LangGraphWorkflow.slug == new_slug
    ).first()

    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Workflow with slug '{new_slug}' already exists in target ecosystem"
        )

    from modules.services.version_service import VersionService

    try:
        service = VersionService(db, user_id=current_user.id, ecosystem_id=ecosystem_id)
        result = await service.fork_version(
            entity_type="workflow",
            source_entity_id=workflow.id,
            source_version=version_number,
            new_slug=new_slug,
            target_ecosystem_id=target_eco,
        )

        return {
            "success": True,
            "new_workflow_id": result["entity"].id,
            "new_workflow_slug": new_slug,
            "new_workflow_name": result["entity"].name,
            "new_version_number": result["version"].version_number,
            "forked_from": {
                "workflow_id": workflow.id,
                "workflow_slug": workflow.slug,
                "workflow_name": workflow.name,
                "version_number": version_number,
                "version_id": result["forked_from"].id,
            },
            "message": f"Forked {workflow.name} v{version_number} to new workflow {new_slug}",
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise create_safe_500_error(e, "forking workflow version", logger)


# ============================================================================
# WORKFLOW TEMPLATES & SHARING ENDPOINTS (Phase 9)
# Template discovery, instantiation, and cross-ecosystem sharing
# ============================================================================

@router.get("/templates", response_model=Dict[str, Any])
async def list_workflow_templates(
    category: Optional[str] = Query(None, description="Filter by template category"),
    search: Optional[str] = Query(None, description="Search in name/description"),
    tags: Optional[str] = Query(None, description="Comma-separated tags to filter by"),
    include_own: bool = Query(True, description="Include own ecosystem templates"),
    include_public: bool = Query(True, description="Include public templates"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    List available workflow templates.

    Returns templates from:
    - Own ecosystem (if include_own=True)
    - Public templates from admin ecosystem (if include_public=True)

    Templates are workflows marked with is_template=True.
    """
    from sqlalchemy import or_

    query = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.is_template == True,
        LangGraphWorkflow.is_active == True,
    )

    # Build ecosystem filter
    eco_filters = []
    if include_own:
        eco_filters.append(LangGraphWorkflow.ecosystem_id == ecosystem_id)
    if include_public:
        # Public templates from admin ecosystem (ecosystem 1)
        eco_filters.append(
            and_(
                LangGraphWorkflow.is_public == True,
                LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID
            )
        )

    if eco_filters:
        query = query.filter(or_(*eco_filters))
    else:
        # No filters means no results
        return {"templates": [], "total": 0, "skip": skip, "limit": limit}

    # Apply category filter
    if category:
        query = query.filter(LangGraphWorkflow.template_category == category)

    # Apply search filter
    if search:
        search_pattern = f"%{search}%"
        query = query.filter(
            or_(
                LangGraphWorkflow.name.ilike(search_pattern),
                LangGraphWorkflow.description.ilike(search_pattern),
                LangGraphWorkflow.template_description.ilike(search_pattern),
            )
        )

    # Apply tags filter
    if tags:
        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        for tag in tag_list:
            query = query.filter(LangGraphWorkflow.tags.contains([tag]))

    # Get total count
    total = query.count()

    # Apply pagination and get results
    templates = query.order_by(
        LangGraphWorkflow.execution_count.desc(),
        LangGraphWorkflow.name
    ).offset(skip).limit(limit).all()

    return {
        "templates": [
            {
                "id": t.id,
                "name": t.name,
                "slug": t.slug,
                "description": t.description,
                "template_description": t.template_description,
                "template_category": t.template_category,
                "ecosystem_id": t.ecosystem_id,
                "is_public": t.is_public,
                "tags": t.tags,
                "complexity_rating": t.complexity_rating,
                "estimated_cost_per_run": float(t.estimated_cost_per_run) if t.estimated_cost_per_run else None,
                "required_capabilities": t.required_capabilities,
                "execution_count": t.execution_count,
                "preview_image_url": t.preview_image_url,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in templates
        ],
        "total": total,
        "skip": skip,
        "limit": limit,
        "categories": _get_template_categories(db, ecosystem_id),
    }


def _get_template_categories(db: Session, ecosystem_id: int) -> List[str]:
    """Get distinct template categories available to ecosystem."""
    from sqlalchemy import or_, distinct

    categories = db.query(distinct(LangGraphWorkflow.template_category)).filter(
        LangGraphWorkflow.is_template == True,
        LangGraphWorkflow.is_active == True,
        LangGraphWorkflow.template_category.isnot(None),
        or_(
            LangGraphWorkflow.ecosystem_id == ecosystem_id,
            and_(LangGraphWorkflow.is_public == True, LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID)
        )
    ).all()

    return sorted([c[0] for c in categories if c[0]])


@router.get("/templates/{template_id:int}", response_model=Dict[str, Any])
async def get_workflow_template(
    template_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get detailed information about a workflow template.

    Returns full template definition including reactflow_definition
    for preview purposes.
    """
    template = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == template_id,
        LangGraphWorkflow.is_template == True,
    ).first()

    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    # Check access
    if template.ecosystem_id != ecosystem_id:
        if not (template.is_public and template.ecosystem_id == ADMIN_ECOSYSTEM_ID):
            raise HTTPException(status_code=403, detail="Access denied to this template")

    # Count instantiations (forks of this template)
    instantiation_count = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.forked_from_id == template_id
    ).count()

    return {
        "id": template.id,
        "name": template.name,
        "slug": template.slug,
        "description": template.description,
        "template_description": template.template_description,
        "template_category": template.template_category,
        "ecosystem_id": template.ecosystem_id,
        "is_public": template.is_public,
        "tags": template.tags,
        "complexity_rating": template.complexity_rating,
        "estimated_cost_per_run": float(template.estimated_cost_per_run) if template.estimated_cost_per_run else None,
        "required_capabilities": template.required_capabilities,
        "supported_providers": template.supported_providers,
        "execution_count": template.execution_count,
        "instantiation_count": instantiation_count,
        "preview_image_url": template.preview_image_url,
        "reactflow_definition": template.reactflow_definition,  # For preview
        "input_schema": template.input_schema,
        "output_schema": template.output_schema,
        "timeout_seconds": template.timeout_seconds,
        "created_at": template.created_at.isoformat() if template.created_at else None,
        "created_by_user_id": template.created_by_user_id,
    }


@router.post("/templates/{template_id:int}/instantiate", response_model=Dict[str, Any])
async def instantiate_workflow_template(
    template_id: int,
    new_name: str = Query(..., min_length=1, max_length=255, description="Name for new workflow"),
    new_slug: Optional[str] = Query(None, description="Slug for new workflow (auto-generated if not provided)"),
    customize: Optional[Dict[str, Any]] = None,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Create a new workflow from a template.

    This creates a copy of the template workflow in the user's ecosystem
    with the specified name. The new workflow is NOT a template by default.

    Optionally customize:
    - description: Override description
    - timeout_seconds: Override timeout
    - max_retries: Override retries
    - schedule_cron: Set a schedule
    """
    template = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == template_id,
        LangGraphWorkflow.is_template == True,
    ).first()

    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    # Check access
    if template.ecosystem_id != ecosystem_id:
        if not (template.is_public and template.ecosystem_id == ADMIN_ECOSYSTEM_ID):
            raise HTTPException(status_code=403, detail="Access denied to this template")

    # Generate slug if not provided
    if not new_slug:
        from slugify import slugify
        base_slug = slugify(new_name) or "workflow"
        new_slug = base_slug
        counter = 1
        while db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.ecosystem_id == ecosystem_id,
            LangGraphWorkflow.slug == new_slug
        ).first():
            new_slug = f"{base_slug}-{counter}"
            counter += 1

    # Check slug doesn't exist
    if db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == ecosystem_id,
        LangGraphWorkflow.slug == new_slug
    ).first():
        raise HTTPException(
            status_code=409,
            detail=f"Workflow with slug '{new_slug}' already exists"
        )

    # Create new workflow from template
    customize = customize or {}
    new_workflow = LangGraphWorkflow(
        ecosystem_id=ecosystem_id,
        name=new_name,
        slug=new_slug,
        description=customize.get('description', template.description),
        reactflow_definition=template.reactflow_definition,
        langgraph_definition=template.langgraph_definition,
        is_active=True,
        is_public=False,
        is_system=False,
        is_template=False,  # New instance is NOT a template
        workflow_category=template.workflow_category,
        timeout_seconds=customize.get('timeout_seconds', template.timeout_seconds),
        max_retries=customize.get('max_retries', template.max_retries),
        schedule_cron=customize.get('schedule_cron'),
        can_be_called_as_subworkflow=template.can_be_called_as_subworkflow,
        input_schema=template.input_schema,
        output_schema=template.output_schema,
        tags=template.tags.copy() if template.tags else [],
        required_capabilities=template.required_capabilities,
        supported_providers=template.supported_providers,
        forked_from_id=template.id,
        fork_depth=(template.fork_depth or 0) + 1,
        created_by_user_id=current_user.id,
    )

    db.add(new_workflow)
    db.commit()
    db.refresh(new_workflow)

    # Create initial version
    try:
        import asyncio
        version_service = VersionService(db, user_id=current_user.id)
        asyncio.get_event_loop().run_until_complete(
            version_service.create_version(
                entity_type="workflow",
                entity_id=new_workflow.id,
                change_summary=f"Instantiated from template: {template.name}",
                workspace="development",
            )
        )
    except Exception as e:
        logger.warning(f"Failed to create version for instantiated workflow: {e}")

    logger.info(f"Instantiated workflow {new_workflow.id} from template {template_id}")

    return {
        "success": True,
        "workflow_id": new_workflow.id,
        "workflow_name": new_workflow.name,
        "workflow_slug": new_workflow.slug,
        "template_id": template_id,
        "template_name": template.name,
        "message": f"Created workflow '{new_name}' from template '{template.name}'",
    }


@router.post("/{slug}/publish-template", response_model=Dict[str, Any])
async def publish_workflow_as_template(
    slug: str,
    template_category: str = Query(..., description="Template category (automation, analysis, content, etc.)"),
    template_description: Optional[str] = Query(None, description="Extended description for template"),
    make_public: bool = Query(False, description="Make template publicly available"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Publish a workflow as a reusable template.

    Only superusers can make templates public (available to all ecosystems).
    """
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    # Only superusers can make public templates
    if make_public and not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Only superusers can create public templates"
        )

    # Update workflow to be a template
    workflow.is_template = True
    workflow.template_category = template_category
    workflow.template_description = template_description
    if make_public:
        workflow.is_public = True

    db.commit()
    db.refresh(workflow)

    logger.info(f"Published workflow {workflow.slug} as template (public={make_public})")

    return {
        "success": True,
        "workflow_id": workflow.id,
        "workflow_name": workflow.name,
        "is_template": workflow.is_template,
        "is_public": workflow.is_public,
        "template_category": workflow.template_category,
        "message": f"Workflow '{workflow.name}' published as {'public ' if make_public else ''}template",
    }


@router.post("/{slug}/unpublish-template", response_model=Dict[str, Any])
async def unpublish_workflow_template(
    slug: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Remove template status from a workflow.

    The workflow remains usable but won't appear in template listings.
    """
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    workflow.is_template = False
    db.commit()

    return {
        "success": True,
        "workflow_id": workflow.id,
        "workflow_name": workflow.name,
        "message": f"Workflow '{workflow.name}' removed from templates",
    }


@router.post("/{slug}/share", response_model=Dict[str, Any])
async def share_workflow(
    slug: str,
    make_public: bool = Query(True, description="Make workflow publicly accessible"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Share or unshare a workflow publicly.

    Public workflows from admin ecosystem are accessible to all ecosystems.
    Only superusers can share workflows publicly.
    """
    workflow = _get_workflow_by_slug(db, slug, ecosystem_id, current_user)

    if make_public and not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Only superusers can share workflows publicly"
        )

    workflow.is_public = make_public
    db.commit()

    action = "shared publicly" if make_public else "made private"
    logger.info(f"Workflow {workflow.slug} {action}")

    return {
        "success": True,
        "workflow_id": workflow.id,
        "workflow_name": workflow.name,
        "is_public": workflow.is_public,
        "message": f"Workflow '{workflow.name}' {action}",
    }


@router.get("/shared", response_model=Dict[str, Any])
async def list_shared_workflows(
    category: Optional[str] = Query(None, description="Filter by workflow category"),
    search: Optional[str] = Query(None, description="Search in name/description"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    List publicly shared workflows from admin ecosystem.

    These workflows are available for use or forking by all ecosystems.
    """
    from sqlalchemy import or_

    query = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.is_public == True,
        LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        LangGraphWorkflow.is_active == True,
    )

    if category:
        query = query.filter(LangGraphWorkflow.workflow_category == category)

    if search:
        search_pattern = f"%{search}%"
        query = query.filter(
            or_(
                LangGraphWorkflow.name.ilike(search_pattern),
                LangGraphWorkflow.description.ilike(search_pattern),
            )
        )

    total = query.count()

    workflows = query.order_by(
        LangGraphWorkflow.execution_count.desc(),
        LangGraphWorkflow.name
    ).offset(skip).limit(limit).all()

    return {
        "workflows": [
            {
                "id": w.id,
                "name": w.name,
                "slug": w.slug,
                "description": w.description,
                "workflow_category": w.workflow_category,
                "is_template": w.is_template,
                "tags": w.tags,
                "complexity_rating": w.complexity_rating,
                "execution_count": w.execution_count,
                "created_at": w.created_at.isoformat() if w.created_at else None,
            }
            for w in workflows
        ],
        "total": total,
        "skip": skip,
        "limit": limit,
    }
