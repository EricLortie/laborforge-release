"""
RLHF Feedback API - RLHF-style feedback on LLM message responses.

Provides REST endpoints for RLHF feedback:
- Add/remove feedback on messages
- Get feedback for messages
- Analytics aggregation
- Training data export (superuser only)
"""

import logging
from typing import Optional, List, Dict, Any
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_current_user_optional
from modules.models import User, Message
from modules.services.rlhf_feedback_service import (
    RLHFFeedbackService,
    get_rlhf_types,
    RLHF_REACTION_TYPES,
    RLHF_ISSUE_CATEGORIES,
)


async def get_ecosystem_id(x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")) -> int:
    """Extract ecosystem ID from request header."""
    return x_ecosystem_id


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/rlhf", tags=["rlhf"])


# ============================================================================
# Pydantic Schemas
# ============================================================================

class RLHFTypesResponse(BaseModel):
    """Response schema for available RLHF types."""
    reaction_types: List[Dict[str, Any]]
    issue_categories: List[Dict[str, Any]]


class RLHFFeedbackCreate(BaseModel):
    """Request schema for adding RLHF feedback."""
    message_id: int = Field(..., description="ID of the assistant message to rate")
    reaction_type: str = Field(
        ...,
        description="Feedback type: helpful, not_helpful, accurate, inaccurate"
    )
    issue_categories: Optional[List[str]] = Field(
        None,
        description="Issue categories for negative feedback (e.g., hallucination, off_topic)"
    )
    feedback_text: Optional[str] = Field(
        None,
        max_length=2000,
        description="Optional freeform feedback text"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "message_id": 123,
                "reaction_type": "not_helpful",
                "issue_categories": ["hallucination", "verbose"],
                "feedback_text": "The response made up facts about the API."
            }
        }


class RLHFFeedbackResponse(BaseModel):
    """Response schema for feedback operations."""
    success: bool
    reaction_id: Optional[int] = None
    message_id: Optional[int] = None
    reaction_type: Optional[str] = None
    is_new: bool = False
    is_update: bool = False
    feedback_metadata: Optional[Dict[str, Any]] = None
    reaction_counts: Optional[Dict[str, int]] = None
    error: Optional[str] = None


class RLHFFeedbackDetail(BaseModel):
    """Schema for feedback detail."""
    id: int
    reaction_type: str
    is_positive: bool
    reactor_type: str
    reactor_id: Optional[int] = None
    feedback_metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[str] = None


class RLHFAnalyticsResponse(BaseModel):
    """Response schema for RLHF analytics."""
    total_feedback: int
    positive_count: int
    negative_count: int
    positive_rate: float
    issue_distribution: Dict[str, int]
    model_performance: Dict[str, Dict[str, int]]
    feedback_by_date: Dict[str, int]


class RLHFExportRequest(BaseModel):
    """Request schema for training data export."""
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    include_negative_only: bool = False
    model_filter: Optional[str] = None
    limit: int = Field(default=10000, le=100000)


class RLHFTrainingExample(BaseModel):
    """Schema for a single training example."""
    message_id: int
    conversation_id: int
    ecosystem_id: int
    prompt: str
    response: str
    feedback_type: str
    is_positive: bool
    issue_categories: List[str] = Field(default_factory=list)
    feedback_text: Optional[str] = None
    model_used: Optional[str] = None
    provider_used: Optional[str] = None
    reactor_type: str
    reactor_id: Optional[int] = None
    created_at: Optional[str] = None


# ============================================================================
# API Endpoints
# ============================================================================

@router.get("/types", response_model=RLHFTypesResponse)
async def get_feedback_types(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
) -> RLHFTypesResponse:
    """
    Get available RLHF reaction types and issue categories.

    Returns all reaction types (helpful, not_helpful, accurate, inaccurate)
    and issue categories (hallucination, off_topic, etc.) that can be used
    when providing feedback.
    """
    types = get_rlhf_types()
    return RLHFTypesResponse(**types)


@router.post("", response_model=RLHFFeedbackResponse)
async def add_feedback(
    request: RLHFFeedbackCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> RLHFFeedbackResponse:
    """
    Add RLHF feedback to an assistant message.

    Only assistant messages can receive RLHF feedback.
    Each user can only have one feedback per message (will update if exists).

    For negative feedback (not_helpful, inaccurate), you can optionally
    provide issue_categories to specify what was wrong.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    # Validate message exists
    message = db.query(Message).filter(Message.id == request.message_id).first()
    if not message:
        raise HTTPException(status_code=404, detail="Message not found")

    # Validate message is assistant response
    if message.role != "assistant":
        raise HTTPException(
            status_code=400,
            detail="RLHF feedback can only be added to assistant messages"
        )

    # Validate reaction type
    if request.reaction_type not in RLHF_REACTION_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid reaction_type. Must be one of: {', '.join(RLHF_REACTION_TYPES)}"
        )

    # Validate issue categories
    if request.issue_categories:
        invalid_categories = set(request.issue_categories) - RLHF_ISSUE_CATEGORIES
        if invalid_categories:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid issue categories: {', '.join(invalid_categories)}"
            )

    service = RLHFFeedbackService(db, ecosystem_id)
    result = await service.add_feedback(
        message_id=request.message_id,
        reaction_type=request.reaction_type,
        reactor_user_id=current_user.id,
        issue_categories=request.issue_categories,
        feedback_text=request.feedback_text,
    )

    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)

    return RLHFFeedbackResponse(
        success=result.success,
        reaction_id=result.reaction_id,
        message_id=result.message_id,
        reaction_type=result.reaction_type,
        is_new=result.is_new,
        is_update=result.is_update,
        feedback_metadata=result.feedback_metadata,
        reaction_counts=result.reaction_counts,
    )


@router.delete("/message/{message_id}", response_model=RLHFFeedbackResponse)
async def remove_feedback(
    message_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> RLHFFeedbackResponse:
    """
    Remove RLHF feedback from a message.

    Users can only remove their own feedback.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    service = RLHFFeedbackService(db, ecosystem_id)
    result = await service.remove_feedback(
        message_id=message_id,
        reactor_user_id=current_user.id,
    )

    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)

    return RLHFFeedbackResponse(
        success=result.success,
        message_id=result.message_id,
        reaction_counts=result.reaction_counts,
    )


@router.get("/message/{message_id}", response_model=List[RLHFFeedbackDetail])
async def get_message_feedback(
    message_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> List[RLHFFeedbackDetail]:
    """
    Get all RLHF feedback for a message.

    Returns all feedback with reactor info and metadata.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    service = RLHFFeedbackService(db, ecosystem_id)
    feedback_list = service.get_message_feedback(message_id)

    return [RLHFFeedbackDetail(**f) for f in feedback_list]


@router.get("/message/{message_id}/mine")
async def get_my_feedback(
    message_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> Optional[Dict[str, Any]]:
    """
    Get the current user's feedback on a message.

    Returns null if the user hasn't provided feedback on this message.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    service = RLHFFeedbackService(db, ecosystem_id)
    return service.get_user_feedback(message_id, current_user.id)


@router.get("/analytics", response_model=RLHFAnalyticsResponse)
async def get_analytics(
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> RLHFAnalyticsResponse:
    """
    Get aggregated RLHF feedback analytics.

    Returns:
    - Total feedback count and positive/negative breakdown
    - Issue category distribution
    - Model performance comparison
    - Feedback over time
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    service = RLHFFeedbackService(db, ecosystem_id)
    analytics = service.get_feedback_analytics(
        start_date=start_date,
        end_date=end_date,
    )

    return RLHFAnalyticsResponse(
        total_feedback=analytics.total_feedback,
        positive_count=analytics.positive_count,
        negative_count=analytics.negative_count,
        positive_rate=analytics.positive_rate,
        issue_distribution=analytics.issue_distribution,
        model_performance=analytics.model_performance,
        feedback_by_date=analytics.feedback_by_date,
    )


@router.post("/export", response_model=List[RLHFTrainingExample])
async def export_training_data(
    request: RLHFExportRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> List[RLHFTrainingExample]:
    """
    Export RLHF feedback data for model training.

    **Requires superuser access.**

    Returns training examples with prompt/response pairs and feedback.
    Use include_negative_only=true for error analysis.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Only superusers can export training data"
        )

    service = RLHFFeedbackService(db, ecosystem_id)
    examples = await service.export_for_training(
        start_date=request.start_date,
        end_date=request.end_date,
        include_negative_only=request.include_negative_only,
        model_filter=request.model_filter,
        limit=request.limit,
    )

    return [
        RLHFTrainingExample(
            message_id=ex.message_id,
            conversation_id=ex.conversation_id,
            ecosystem_id=ex.ecosystem_id,
            prompt=ex.prompt,
            response=ex.response,
            feedback_type=ex.feedback_type,
            is_positive=ex.is_positive,
            issue_categories=ex.issue_categories,
            feedback_text=ex.feedback_text,
            model_used=ex.model_used,
            provider_used=ex.provider_used,
            reactor_type=ex.reactor_type,
            reactor_id=ex.reactor_id,
            created_at=ex.created_at.isoformat() if ex.created_at else None,
        )
        for ex in examples
    ]
