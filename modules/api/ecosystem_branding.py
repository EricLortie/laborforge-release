"""
Ecosystem Branding API - AI-powered image generation for ecosystem branding.

This module provides endpoints for triggering LangGraph workflows that generate
ecosystem logos and cover photos using the ImageGenerationNode and UpdateDatabaseFieldNode.
"""

import logging
import asyncio
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel

from modules.database import get_db
from modules.models import Ecosystem, LangGraphWorkflow, User, WorkflowExecution
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_admin_or_superuser
from modules.workflows.executor import WorkflowExecutor, ExecutionError

router = APIRouter()
logger = logging.getLogger(__name__)

async def _start_workflow_and_get_execution_id(
    *,
    workflow: LangGraphWorkflow,
    input_state: dict,
    trigger_type: str,
    triggered_by_user_id: int,
) -> int:
    """
    Start a workflow execution and return its execution_id immediately,
    while continuing execution in the background.

    This is critical for UI/ops: it lets the frontend poll `/status` and see
    upstream failures (missing API keys, invalid model config, provider errors)
    instead of failing silently.
    """
    executor = WorkflowExecutor(db=None)  # Executor will create/own its own session
    stream = executor.execute_workflow(
        workflow=workflow,
        input_state=input_state,
        trigger_type=trigger_type,
        triggered_by_user_id=triggered_by_user_id,
    )

    execution_id: int | None = None
    async for event in stream:
        if isinstance(event, dict) and event.get("execution_id") is not None:
            execution_id = int(event["execution_id"])
            break

    if execution_id is None:
        raise RuntimeError("Workflow stream did not yield an execution_id")

    async def _consume_remaining_events() -> None:
        try:
            async for event in stream:
                if isinstance(event, dict) and event.get("completed") is True:
                    break
        except Exception as e:
            logger.error(
                "Background workflow stream failed (execution_id=%s): %s",
                execution_id,
                e,
                exc_info=True,
            )

    asyncio.create_task(_consume_remaining_events())
    return execution_id


async def _run_workflow_in_background(
    workflow: LangGraphWorkflow,
    input_state: dict,
    trigger_type: str,
    triggered_by_user_id: int
):
    """
    Run workflow execution in background, consuming all events.
    This allows the API to return immediately while workflow continues.
    
    The executor creates its own execution record and yields execution_id in events.
    We track the execution and update status as events come in.
    
    IMPORTANT: The executor creates and owns its own database session.
    This prevents "connection is closed" errors when multiple workflows
    run concurrently (e.g., logo + cover_photo generation).
    """
    # Let executor create and own its own session - don't pass one from outside
    # This prevents connection conflicts when multiple workflows run concurrently
    executor = WorkflowExecutor(db=None)  # Executor will create its own session
    
    try:
        async for event in executor.execute_workflow(
            workflow=workflow,
            input_state=input_state,
            trigger_type=trigger_type,
            triggered_by_user_id=triggered_by_user_id
        ):
            # Log progress
            if "node_id" in event:
                logger.info(f"Background workflow {workflow.slug} - Node: {event['node_id']}")
            
            # Check completion
            if event.get("completed"):
                status = event.get("status")
                if status == "completed":
                    logger.info(f"Background workflow {workflow.slug} completed successfully")
                elif status == "failed":
                    logger.error(f"Background workflow {workflow.slug} failed: {event.get('error')}")
                break
    except Exception as e:
        logger.error(f"Background workflow {workflow.slug} failed: {e}", exc_info=True)
        # Log recommendations for common errors
        error_str = str(e).lower()
        if "connection" in error_str or "closed" in error_str:
            logger.error(
                f"Background workflow {workflow.slug} failed: {e}\n"
                "Recommendations:\n"
                "- Check network connectivity\n"
                "- Verify external service endpoints are correct\n"
                "- Retry the operation"
            )


class GenerateBrandingRequest(BaseModel):
    """Request to generate ecosystem branding image."""
    image_type: str  # "logo" or "cover_photo"
    additional_context: str | None = None  # Optional additional guidance for the agent
    force: bool = False  # If True, regenerate even if image already exists


@router.post("/{ecosystem_id}/generate-branding")
async def generate_ecosystem_branding(
    ecosystem_id: int,
    request: GenerateBrandingRequest,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Trigger LangGraph workflow to generate ecosystem branding image.
    
    This executes the "generate-ecosystem-branding" workflow which:
    1. Uses ImageGenerationNode to generate the image
    2. Uploads to ecosystem's file storage
    3. Uses UpdateDatabaseFieldNode to update logo_url or cover_photo_url
    4. Logs success
    
    The workflow executes asynchronously and returns immediately with execution ID.
    """
    try:
        # Verify ecosystem exists and user has access
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ecosystem {ecosystem_id} not found"
            )
        
        # Require admin/owner access for branding operations
        require_ecosystem_admin_or_superuser(db, current_user, ecosystem_id)

        # Validate image_type
        if request.image_type not in ["logo", "cover_photo"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="image_type must be 'logo' or 'cover_photo'"
            )
        
        # Find the workflow
        workflow = db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.slug == "generate-ecosystem-branding",
            LangGraphWorkflow.is_active == True
        ).first()
        
        if not workflow:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Branding generation workflow not found. Please run database seeding."
            )
        
        # Pre-load all workflow attributes that might be accessed later
        # to prevent lazy loading after session closes
        _ = workflow.reactflow_definition
        _ = workflow.ecosystem_id
        _ = workflow.name
        _ = workflow.slug
        
        # Expunge workflow from session so it can be used in background task
        # The workflow object will work as a detached instance with all attributes loaded
        db.expunge(workflow)
        
        # Simplified workflow input - EntityImageService handles prompt templating internally
        # Only pass custom prompt if user provided additional context
        input_state = {
            "ecosystem_id": ecosystem_id,
            "image_type": request.image_type,
            "force": request.force,
        }

        # Only include prompt if user provided additional context
        if request.additional_context:
            input_state["prompt"] = request.additional_context
        
        # Launch workflow in background task
        # This allows API to return immediately while workflow executes async
        execution_id = await _start_workflow_and_get_execution_id(
            workflow=workflow,
            input_state=input_state,
            trigger_type="api",
            triggered_by_user_id=current_user.id,
        )
        
        image_type_label = "logo" if request.image_type == "logo" else "cover photo"
        
        logger.info(
            f"Started branding generation workflow for ecosystem {ecosystem_id} "
            f"(type: {request.image_type})"
        )
        
        return {
            "success": True,
            "workflow_slug": workflow.slug,
            "execution_id": execution_id,
            "message": f"{image_type_label.capitalize()} generation started",
            "status": "running",
            "note": "The image is being generated in the background. Refresh the page in a few moments to see the result."
        }
        
    except HTTPException:
        raise
    except ExecutionError as e:
        logger.error(f"Workflow execution error: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Workflow execution failed"
        )
    except Exception as e:
        logger.error(f"Error triggering branding generation workflow: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to start branding generation"
        )


@router.get("/{ecosystem_id}/generate-branding/{execution_id}/status")
async def get_branding_generation_status(
    ecosystem_id: int,
    execution_id: int,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Get the status of a branding generation workflow execution.
    
    Returns execution status, current node, error messages, and timing information.
    """
    try:
        # Verify ecosystem exists and user has access
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ecosystem {ecosystem_id} not found"
            )
        
        # Find the execution and verify it belongs to this ecosystem (by execution attribution)
        execution = db.query(WorkflowExecution).filter(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.ecosystem_id == ecosystem_id,
        ).first()
        
        if not execution:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Execution {execution_id} not found"
            )
        
        # Verify user has access (admin/owner access required)
        require_ecosystem_admin_or_superuser(db, current_user, ecosystem_id)

        # Get workflow info
        workflow = execution.workflow if hasattr(execution, 'workflow') else None
        
        return {
            "execution_id": execution.id,
            "status": execution.status,  # "pending", "running", "completed", "failed"
            "workflow_slug": workflow.slug if workflow else None,
            "workflow_name": workflow.name if workflow else None,
            "started_at": execution.started_at.isoformat() if execution.started_at else None,
            "completed_at": execution.completed_at.isoformat() if execution.completed_at else None,
            "duration_ms": execution.duration_ms,
            "error_message": execution.error_message,
            "error_node": execution.error_node,
            "current_node": execution.current_node,
            "nodes_executed": execution.nodes_executed or 0
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting execution status: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get execution status"
        )


class DirectGenerateBrandingRequest(BaseModel):
    """Request for direct branding image generation (bypasses workflow)."""
    image_type: str  # "logo" or "cover_photo"
    force: bool = False  # If True, regenerate even if image already exists
    prompt: str | None = None  # Optional custom prompt override


@router.post("/{ecosystem_id}/generate-branding/direct")
async def generate_ecosystem_branding_direct(
    ecosystem_id: int,
    request: DirectGenerateBrandingRequest,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Generate ecosystem branding image directly using EntityImageService.

    This bypasses the workflow system and calls the image generation service directly.
    Useful for quick regeneration without workflow overhead.

    Returns immediately with generation result (synchronous).
    """
    from modules.services.entity_image_service import EntityImageService

    try:
        # Verify ecosystem exists
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ecosystem {ecosystem_id} not found"
            )

        # Require admin/owner access for direct branding operations
        require_ecosystem_admin_or_superuser(db, current_user, ecosystem_id)

        # Validate image_type
        if request.image_type not in ["logo", "cover_photo"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="image_type must be 'logo' or 'cover_photo'"
            )

        # Generate using EntityImageService
        service = EntityImageService(db, ecosystem_id, max_retries=2)
        result = await service.generate_image(
            entity_type="ecosystem",
            entity_id=ecosystem_id,
            image_type=request.image_type,
            force=request.force,
            prompt_override=request.prompt,
        )

        if result.get("success"):
            action = "regenerated" if request.force else "generated"
            if result.get("skipped"):
                return {
                    "success": True,
                    "skipped": True,
                    "reason": result.get("reason"),
                    "image_url": result.get("image_url"),
                    "message": f"Image generation skipped: {result.get('reason')}"
                }
            return {
                "success": True,
                "skipped": False,
                "image_url": result.get("image_url"),
                "message": f"Successfully {action} {request.image_type}",
                "model": result.get("model"),
                "provider": result.get("provider"),
            }
        else:
            return {
                "success": False,
                "error": result.get("error"),
                "reason": result.get("reason"),
                "message": f"Failed to generate {request.image_type}"
            }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in direct branding generation: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate branding"
        )


class BulkRegenerateBrandingRequest(BaseModel):
    """Request for bulk branding regeneration across ecosystems."""
    ecosystem_ids: list[int] | None = None  # If None, process all active ecosystems
    image_types: list[str] = ["logo", "cover_photo"]  # Which image types to regenerate
    force: bool = True  # Default to force for bulk operations


@router.post("/bulk-regenerate")
async def bulk_regenerate_branding(
    request: BulkRegenerateBrandingRequest,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Bulk regenerate branding images for multiple ecosystems.

    This is an admin operation that regenerates branding for all specified
    ecosystems (or all active ecosystems if none specified).

    Requires superuser privileges.
    """
    from modules.seed_complete_database import generate_ecosystem_branding_images

    # Check superuser access
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Superuser privileges required for bulk operations"
        )

    try:
        # Validate image_types
        valid_types = {"logo", "cover_photo"}
        invalid_types = set(request.image_types) - valid_types
        if invalid_types:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid image types: {invalid_types}. Must be 'logo' or 'cover_photo'"
            )

        # Run the bulk generation
        result = generate_ecosystem_branding_images(
            db,
            force=request.force,
            ecosystem_ids=request.ecosystem_ids,
        )

        return {
            "success": result.get("success", False),
            "force_mode": result.get("force_mode", request.force),
            "ecosystems_processed": result.get("ecosystems_processed", 0),
            "logos_generated": result.get("logos_generated", 0),
            "logos_skipped": result.get("logos_skipped", 0),
            "covers_generated": result.get("covers_generated", 0),
            "covers_skipped": result.get("covers_skipped", 0),
            "errors": result.get("errors"),
            "message": f"Processed {result.get('ecosystems_processed', 0)} ecosystems"
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in bulk branding regeneration: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to regenerate branding"
        )
