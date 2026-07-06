"""
API Endpoints for Memory Consolidation

Provides manual control over memory consolidation workflows.
Admin users can trigger consolidation for specific users or the entire ecosystem.
"""

import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel

from modules.database import get_db
from modules.api.auth import get_current_user
from modules.models import User
from modules.workflows.memory_consolidation_workflow import get_consolidation_workflow

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/memory-consolidation", tags=["memory_consolidation"])


class ConsolidationRequest(BaseModel):
    """Request model for manual consolidation"""
    user_id: Optional[int] = None  # If None, consolidate all users
    mode: str = "full"  # 'full', 'duplicates_only', 'reflection_only'
    ecosystem_id: int = 1


class ConsolidationResponse(BaseModel):
    """Response model for consolidation"""
    success: bool
    message: str
    consolidation_result: dict


@router.post("/run", response_model=ConsolidationResponse)
async def run_consolidation(
    request: ConsolidationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Manually trigger memory consolidation.
    
    This endpoint allows admin users to run consolidation on-demand:
    - For a specific user (user_id provided)
    - For all users (user_id is None)
    
    Modes:
    - 'full': Complete consolidation (merge, reflect, clean)
    - 'duplicates_only': Fast duplicate detection and merging
    - 'reflection_only': Analyze patterns without modifying memories
    
    Args:
        request: Consolidation parameters
        db: Database session
        current_user: Authenticated user (must be admin)
    
    Returns:
        ConsolidationResponse with results and agent report
    """
    # Require admin role for manual consolidation
    if current_user.role != 'admin':
        raise HTTPException(
            status_code=403,
            detail="Only admin users can trigger memory consolidation"
        )
    
    try:
        workflow = get_consolidation_workflow(db)
        
        if request.user_id:
            # Consolidate for specific user
            logger.info(
                f"Admin {current_user.username} triggered consolidation "
                f"for user {request.user_id} (mode: {request.mode})"
            )
            
            result = await workflow.run_consolidation_for_user(
                user_id=request.user_id,
                ecosystem_id=request.ecosystem_id,
                mode=request.mode
            )
            
            if result.get('success'):
                return ConsolidationResponse(
                    success=True,
                    message=f"Consolidation completed for user {request.user_id}",
                    consolidation_result=result
                )
            else:
                raise HTTPException(
                    status_code=500,
                    detail=f"Consolidation failed: {result.get('error', 'Unknown error')}"
                )
        
        else:
            # Consolidate for all users
            logger.info(
                f"Admin {current_user.username} triggered batch consolidation "
                f"(mode: {request.mode})"
            )
            
            result = await workflow.run_consolidation_for_all_users(
                ecosystem_id=request.ecosystem_id,
                limit=None  # No limit for manual runs
            )
            
            if result.get('success'):
                return ConsolidationResponse(
                    success=True,
                    message=(
                        f"Batch consolidation completed. "
                        f"Processed: {result.get('users_processed', 0)}, "
                        f"Success: {result.get('success_count', 0)}, "
                        f"Errors: {result.get('error_count', 0)}"
                    ),
                    consolidation_result=result
                )
            else:
                raise HTTPException(
                    status_code=500,
                    detail=f"Batch consolidation failed: {result.get('error', 'Unknown error')}"
                )
    
    except Exception as e:
        logger.error(f"Error in manual consolidation endpoint: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Internal server error"
        )


@router.get("/status")
async def get_consolidation_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Get the status of recent consolidation runs.
    
    Returns information about the last consolidation execution:
    - When it ran
    - How many users processed
    - Success/error counts
    - Next scheduled run time
    
    Args:
        db: Database session
        current_user: Authenticated user
    
    Returns:
        Status information
    """
    from modules.scheduler import get_unified_task_scheduler
    from datetime import datetime
    
    try:
        scheduler = get_unified_task_scheduler()
        
        # Get the consolidation job from APScheduler
        job = scheduler._get_scheduler().get_job('memory_consolidation_daily')
        
        if job:
            next_run = job.next_run_time
            return {
                "status": "scheduled",
                "next_run": next_run.isoformat() if next_run else None,
                "job_id": job.id,
                "job_name": job.name
            }
        else:
            return {
                "status": "not_scheduled",
                "message": "Consolidation task is not registered"
            }
    
    except Exception as e:
        logger.error(f"Error getting consolidation status: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Internal server error"
        )


__all__ = ["router"]

