"""
Summaries API - REST endpoints for managing and retrieving summaries.

Provides access to the universal summary system for transforming raw
data into scannable, actionable information.
"""

import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Header
from sqlalchemy.orm import Session
from modules.database import get_db
from modules.models import DetailedLogContext, LogEntry, Summary, User
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser, require_ecosystem_membership
from modules.log_handlers.tracing import get_current_trace_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/summaries", tags=["summaries"])

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _compute_is_stale(summary: Summary) -> bool:
    """
    Compute staleness for UI without relying on a DB column.

    Rules:
    - expired if expires_at is set and in the past
    - ongoing summaries become stale if not updated in 7+ days
    """
    from datetime import datetime, timezone, timedelta

    try:
        now = datetime.now(timezone.utc)
        if getattr(summary, "expires_at", None) and summary.expires_at < now:
            return True
        if (getattr(summary, "status", None) or "") == "ongoing":
            seven_days_ago = now - timedelta(days=7)
            if getattr(summary, "updated_at", None) and summary.updated_at < seven_days_ago:
                return True
    except Exception:
        # Fail closed: don't treat unknown as stale.
        return False
    return False

def _raise_summaries_500(
    *,
    db: Session,
    user: User,
    ecosystem_id: Optional[int],
    operation: str,
    error: Exception,
):
    """
    Fail loudly *with a durable log_id* so the UI can provide an in-app investigation flow.
    Avoid leaking internal exception strings to the client; store them in DetailedLogContext.
    """
    import uuid
    import traceback as tb
    from datetime import datetime, timezone

    log_id = str(uuid.uuid4())
    trace_id = get_current_trace_id()

    try:
        db.add(
            LogEntry(
                log_id=log_id,
                timestamp=datetime.now(timezone.utc),
                level=40,
                message=f"Summaries API error: {operation}",
                logger=__name__,
                category="summaries",
                severity="high",
                error_type=type(error).__name__,
                ecosystem_id=ecosystem_id,
                log_scope="ecosystem" if ecosystem_id else "request",
                tenant_isolated=bool(ecosystem_id),
                user_id=getattr(user, "id", None),
                operation_name=operation,
                success=False,
                is_retryable=True,
                trace_id=trace_id,
                has_details=True,
                context={
                    "log_id": log_id,
                    "trace_id": trace_id,
                    "operation": operation,
                },
            )
        )
        db.add(
            DetailedLogContext(
                log_id=log_id,
                detailed_context={
                    "operation": operation,
                    "ecosystem_id": ecosystem_id,
                    "user_id": getattr(user, "id", None),
                    "error_class": type(error).__name__,
                    "error_message": str(error),
                },
                traceback="".join(tb.format_exception(type(error), error, error.__traceback__)),
            )
        )
        db.flush()
    except Exception:
        # Never block the API response on logging failures.
        pass

    raise HTTPException(
        status_code=500,
        detail=(
            "Failed to retrieve summaries.\n\n"
            f"log_id: {log_id}\n"
            f"trace_id: {trace_id}"
        ),
    )


@router.get("/{summary_id}")
def get_summary_by_id(
    summary_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get a summary by ID.
    
    Returns the complete summary object with all metadata.
    """
    try:
        summary = db.query(Summary).filter(Summary.id == summary_id).first()
        
        if not summary:
            raise HTTPException(status_code=404, detail=f"Summary {summary_id} not found")
        
        # Check ecosystem access
        require_ecosystem_membership(db, user, summary.ecosystem_id)
        
        # Increment view count
        summary.view_count += 1
        from datetime import datetime, timezone
        summary.last_viewed_at = datetime.now(timezone.utc)
        db.commit()
        
        return {
            "summary_id": summary.id,
            "ecosystem_id": summary.ecosystem_id,
            "subject_type": summary.subject_type,
            "subject_id": summary.subject_id,
            "title": summary.title,
            "summary": summary.summary,
            "key_points": summary.key_points,
            "sentiment": summary.sentiment,
            "status": summary.status,
            "category": summary.category,
            "tags": summary.tags,
            "confidence": summary.confidence,
            "version": summary.version,
            "view_count": summary.view_count,
            "helpful_count": summary.helpful_count,
            "unhelpful_count": summary.unhelpful_count,
            "is_stale": _compute_is_stale(summary),
            "extended_data": summary.extended_data,
            "subject_url": summary.subject_url,
            "generated_by_agent_id": summary.generated_by_agent_id,
            "generation_method": summary.generation_method,
            "created_at": summary.created_at.isoformat() if summary.created_at else None,
            "updated_at": summary.updated_at.isoformat() if summary.updated_at else None,
            "expires_at": summary.expires_at.isoformat() if summary.expires_at else None
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get summary {summary_id}: {e}", exc_info=True)
        _raise_summaries_500(db=db, user=user, ecosystem_id=getattr(summary, "ecosystem_id", None) if "summary" in locals() else None, operation="get_summary_by_id", error=e)


@router.get("/by-subject/{subject_type}/{subject_id}")
def get_summary_by_subject(
    subject_type: str,
    subject_id: int,
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get a summary by subject type and ID.
    
    This is the most common lookup - find the summary for a specific entity.
    Returns 404 if no summary exists (not an error - just means it hasn't been created yet).
    """
    try:
        # Check ecosystem access
        require_ecosystem_membership(db, user, ecosystem_id)
        
        summary = db.query(Summary).filter(
            Summary.ecosystem_id == ecosystem_id,
            Summary.subject_type == subject_type,
            Summary.subject_id == subject_id
        ).first()
        
        if not summary:
            return {
                "found": False,
                "subject_type": subject_type,
                "subject_id": subject_id,
                "message": "No summary exists for this entity"
            }
        
        # Increment view count
        summary.view_count += 1
        from datetime import datetime, timezone
        summary.last_viewed_at = datetime.now(timezone.utc)
        db.commit()
        
        return {
            "found": True,
            "summary_id": summary.id,
            "ecosystem_id": summary.ecosystem_id,
            "subject_type": summary.subject_type,
            "subject_id": summary.subject_id,
            "title": summary.title,
            "summary": summary.summary,
            "key_points": summary.key_points,
            "sentiment": summary.sentiment,
            "status": summary.status,
            "category": summary.category,
            "tags": summary.tags,
            "confidence": summary.confidence,
            "version": summary.version,
            "view_count": summary.view_count,
            "helpful_count": summary.helpful_count,
            "unhelpful_count": summary.unhelpful_count,
            "is_stale": _compute_is_stale(summary),
            "extended_data": summary.extended_data,
            "subject_url": summary.subject_url,
            "created_at": summary.created_at.isoformat() if summary.created_at else None,
            "updated_at": summary.updated_at.isoformat() if summary.updated_at else None
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get summary for {subject_type}/{subject_id}: {e}", exc_info=True)
        _raise_summaries_500(db=db, user=user, ecosystem_id=ecosystem_id, operation="get_summary_by_subject", error=e)


@router.get("/")
def list_summaries(
    subject_type: Optional[str] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
    sentiment: Optional[str] = None,
    only_stale: bool = False,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    List summaries with optional filtering.
    
    Useful for dashboards, finding stale summaries, and analytics.
    """
    try:
        # Check ecosystem access
        require_ecosystem_membership(db, user, ecosystem_id)
        
        # Build query
        query = db.query(Summary).filter(Summary.ecosystem_id == ecosystem_id)
        
        if subject_type:
            query = query.filter(Summary.subject_type == subject_type)
        
        if status:
            query = query.filter(Summary.status == status)
        
        if category:
            query = query.filter(Summary.category == category)
        
        if sentiment:
            query = query.filter(Summary.sentiment == sentiment)
        
        if only_stale:
            from datetime import datetime, timezone, timedelta
            from sqlalchemy import and_, or_
            
            now = datetime.now(timezone.utc)
            seven_days_ago = now - timedelta(days=7)
            query = query.filter(
                or_(
                    Summary.expires_at < now,
                    and_(
                        Summary.status == "ongoing",
                        Summary.updated_at < seven_days_ago
                    )
                )
            )
        
        # Get total count
        total_count = query.count()
        
        # Apply pagination
        summaries = query.order_by(Summary.updated_at.desc()).offset(offset).limit(limit).all()
        
        results = []
        for s in summaries:
            results.append({
                "summary_id": s.id,
                "ecosystem_id": s.ecosystem_id,
                "subject_type": s.subject_type,
                "subject_id": s.subject_id,
                "title": s.title,
                "summary": s.summary,  # Include full summary text
                "key_points": s.key_points or [],  # Include key points
                "tags": s.tags or [],  # Include tags (keywords)
                "sentiment": s.sentiment,
                "status": s.status,
                "category": s.category,
                "confidence": s.confidence,
                "version": s.version,
                "is_stale": _compute_is_stale(s),
                "view_count": s.view_count,
                "helpful_count": s.helpful_count,
                "unhelpful_count": s.unhelpful_count,
                "subject_url": s.subject_url,
                "extended_data": s.extended_data,
                "created_at": s.created_at.isoformat() if s.created_at else None,
                "updated_at": s.updated_at.isoformat() if s.updated_at else None,
                "expires_at": s.expires_at.isoformat() if s.expires_at else None
            })
        
        return {
            "summaries": results,
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "filters_applied": {
                "subject_type": subject_type,
                "status": status,
                "category": category,
                "sentiment": sentiment,
                "only_stale": only_stale
            }
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to list summaries: {e}", exc_info=True)
        _raise_summaries_500(db=db, user=user, ecosystem_id=ecosystem_id, operation="list_summaries", error=e)


@router.post("/{summary_id}/feedback")
def record_feedback(
    summary_id: int,
    feedback: str = Query(..., pattern="^(helpful|unhelpful)$"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Record user feedback on summary quality.
    
    Tracks which summaries are useful for continuous improvement.
    """
    try:
        summary = db.query(Summary).filter(Summary.id == summary_id).first()
        
        if not summary:
            raise HTTPException(status_code=404, detail=f"Summary {summary_id} not found")
        
        # Check ecosystem access
        require_ecosystem_membership(db, user, summary.ecosystem_id)
        
        if feedback == "helpful":
            summary.helpful_count += 1
        else:
            summary.unhelpful_count += 1
        
        db.commit()
        
        logger.info(f"User {user.id} marked summary {summary_id} as {feedback}")
        
        return {
            "success": True,
            "summary_id": summary_id,
            "feedback": feedback,
            "helpful_count": summary.helpful_count,
            "unhelpful_count": summary.unhelpful_count
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to record feedback for summary {summary_id}: {e}", exc_info=True)
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to record feedback")


@router.get("/stats")
def get_summary_stats(
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get summary statistics for an ecosystem.
    
    Useful for dashboards and monitoring.
    """
    try:
        # Check ecosystem access
        require_ecosystem_membership(db, user, ecosystem_id)
        
        from sqlalchemy import func, and_
        from datetime import datetime, timezone, timedelta
        
        # Total summaries
        total_summaries = db.query(func.count(Summary.id)).filter(
            Summary.ecosystem_id == ecosystem_id
        ).scalar()
        
        # By subject type
        by_subject_type = db.query(
            Summary.subject_type,
            func.count(Summary.id)
        ).filter(
            Summary.ecosystem_id == ecosystem_id
        ).group_by(Summary.subject_type).all()
        
        # By status
        by_status = db.query(
            Summary.status,
            func.count(Summary.id)
        ).filter(
            Summary.ecosystem_id == ecosystem_id
        ).group_by(Summary.status).all()
        
        # By sentiment
        by_sentiment = db.query(
            Summary.sentiment,
            func.count(Summary.id)
        ).filter(
            Summary.ecosystem_id == ecosystem_id
        ).group_by(Summary.sentiment).all()
        
        # Stale summaries
        now = datetime.now(timezone.utc)
        seven_days_ago = now - timedelta(days=7)
        stale_count = db.query(func.count(Summary.id)).filter(
            Summary.ecosystem_id == ecosystem_id,
            or_(
                Summary.expires_at < now,
                and_(
                    Summary.status == "ongoing",
                    Summary.updated_at < seven_days_ago
                )
            )
        ).scalar()
        
        # Average confidence
        avg_confidence = db.query(func.avg(Summary.confidence)).filter(
            Summary.ecosystem_id == ecosystem_id
        ).scalar()
        
        # Total views
        total_views = db.query(func.sum(Summary.view_count)).filter(
            Summary.ecosystem_id == ecosystem_id
        ).scalar() or 0
        
        # Feedback ratio
        total_helpful = db.query(func.sum(Summary.helpful_count)).filter(
            Summary.ecosystem_id == ecosystem_id
        ).scalar() or 0
        
        total_unhelpful = db.query(func.sum(Summary.unhelpful_count)).filter(
            Summary.ecosystem_id == ecosystem_id
        ).scalar() or 0
        
        return {
            "ecosystem_id": ecosystem_id,
            "total_summaries": total_summaries,
            "by_subject_type": dict(by_subject_type),
            "by_status": dict(by_status),
            "by_sentiment": dict(by_sentiment),
            "stale_count": stale_count,
            "average_confidence": float(avg_confidence) if avg_confidence else 0.0,
            "total_views": total_views,
            "feedback": {
                "helpful": total_helpful,
                "unhelpful": total_unhelpful,
                "ratio": total_helpful / (total_helpful + total_unhelpful) if (total_helpful + total_unhelpful) > 0 else 0.0
            }
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get summary stats: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get stats")

