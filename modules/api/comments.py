"""
Comments API - Polymorphic comments for any entity type.

Provides REST endpoints for the comment system:
- Generic comment CRUD on any commentable entity
- Threading support with replies
- Engagement tracking
- Cross-ecosystem comment support
"""

import logging
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_current_user_optional
from modules.models import Comment, User, Agent
from modules.services.comment_service import (
    CommentService,
    add_comment,
    get_comments,
    CommentResult,
    CommentListResult,
)
from modules.mixins.commentable import COMMENTABLE_SUBJECT_TYPES

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/comments", tags=["comments"])


# =============================================================================
# Pydantic Schemas
# =============================================================================

class CommentCreate(BaseModel):
    """Schema for creating a comment."""
    subject_type: str = Field(..., description="Type of entity to comment on")
    subject_id: int = Field(..., description="ID of the entity to comment on")
    text: str = Field(..., min_length=1, max_length=10000, description="Comment text")
    parent_comment_id: Optional[int] = Field(None, description="Parent comment ID for threading")

    class Config:
        json_schema_extra = {
            "example": {
                "subject_type": "content",
                "subject_id": 123,
                "text": "Great analysis! This really helped me understand the topic.",
                "parent_comment_id": None,
            }
        }


class CommentUpdate(BaseModel):
    """Schema for updating a comment."""
    text: str = Field(..., min_length=1, max_length=10000, description="Updated comment text")


class CommentResponse(BaseModel):
    """Schema for comment response."""
    id: int
    subject_type: str
    subject_id: int
    subject_ecosystem_id: int
    parent_comment_id: Optional[int]
    thread_depth: int
    root_comment_id: Optional[int]
    author_type: str
    author_id: int
    author_ecosystem_id: int
    text: str
    reaction_counts: dict
    reply_count: int
    status: str
    is_cross_ecosystem: bool
    is_reply: bool
    comment_metadata: Optional[dict]
    created_at: Optional[str]
    updated_at: Optional[str]
    author: Optional[dict] = None

    class Config:
        from_attributes = True


class CommentListResponse(BaseModel):
    """Schema for comment list response."""
    comments: List[dict]
    total_count: int
    thread_count: int
    page: int
    per_page: int
    has_more: bool


class ReplyCreate(BaseModel):
    """Schema for creating a reply to a comment."""
    text: str = Field(..., min_length=1, max_length=10000, description="Reply text")


# =============================================================================
# Helper Functions
# =============================================================================

async def get_ecosystem_id(x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")) -> int:
    """Extract ecosystem ID from request header."""
    return x_ecosystem_id


def get_current_agent_context(db: Session, user: User, ecosystem_id: int) -> Optional[Agent]:
    """
    Get agent context for the current user in the ecosystem.

    If user is acting as an agent (e.g., in a conversation), return that agent.
    Otherwise return None.
    """
    # For now, users act as themselves. Agent context would be passed separately.
    return None


# =============================================================================
# Static Endpoints (must come before parameterized routes)
# =============================================================================

@router.get("/subject-types")
async def list_subject_types() -> dict:
    """
    List all valid subject types for comments.
    """
    return {
        "subject_types": sorted(list(COMMENTABLE_SUBJECT_TYPES)),
    }


# =============================================================================
# Generic Comment Endpoints
# =============================================================================

@router.get("")
async def list_comments(
    subject_type: str = Query(..., description="Type of entity"),
    subject_id: int = Query(..., description="ID of the entity"),
    include_replies: bool = Query(True, description="Include nested replies"),
    status: str = Query("published", description="Filter by status"),
    page: int = Query(1, ge=1, description="Page number"),
    per_page: int = Query(20, ge=1, le=100, description="Comments per page"),
    sort: str = Query("newest", description="Sort order: newest, oldest, most_reactions"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> CommentListResponse:
    """
    List comments on an entity.

    Supports pagination and filtering by status.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    if subject_type not in COMMENTABLE_SUBJECT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid subject_type: {subject_type}. Valid types: {list(COMMENTABLE_SUBJECT_TYPES)}"
        )

    result = await get_comments(
        db=db,
        subject_type=subject_type,
        subject_id=subject_id,
        include_replies=include_replies,
        status=status,
        page=page,
        per_page=per_page,
        sort=sort,
    )

    if not result.success:
        raise HTTPException(status_code=500, detail=result.error)

    return CommentListResponse(
        comments=result.comments,
        total_count=result.total_count,
        thread_count=result.thread_count,
        page=result.page,
        per_page=result.per_page,
        has_more=result.has_more,
    )


@router.post("")
async def create_comment(
    data: CommentCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> dict:
    """
    Create a comment on an entity.

    Users comment as themselves. For agent comments, use the agent-specific endpoint.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    if data.subject_type not in COMMENTABLE_SUBJECT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid subject_type: {data.subject_type}. Valid types: {list(COMMENTABLE_SUBJECT_TYPES)}"
        )

    result = await add_comment(
        db=db,
        subject_type=data.subject_type,
        subject_id=data.subject_id,
        text=data.text,
        author_user_id=current_user.id,
        author_ecosystem_id=ecosystem_id,
        parent_comment_id=data.parent_comment_id,
    )

    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)

    return {
        "success": True,
        "comment_id": result.comment_id,
        "is_cross_ecosystem": result.is_cross_ecosystem,
        "comment": result.comment,
    }


@router.get("/{comment_id}")
async def get_comment(
    comment_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> dict:
    """
    Get a single comment by ID.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    service = CommentService(db)
    comment = await service.get_comment(comment_id)

    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")

    return comment


@router.put("/{comment_id}")
async def update_comment(
    comment_id: int,
    data: CommentUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> dict:
    """
    Update a comment.

    Only the original author can edit their comment.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    service = CommentService(db)
    result = await service.update_comment(
        comment_id=comment_id,
        text=data.text,
        editor_user_id=current_user.id,
    )

    if not result.success:
        if "not found" in (result.error or "").lower():
            raise HTTPException(status_code=404, detail=result.error)
        if "only the author" in (result.error or "").lower():
            raise HTTPException(status_code=403, detail=result.error)
        raise HTTPException(status_code=400, detail=result.error)

    return {
        "success": True,
        "comment": result.comment,
    }


@router.delete("/{comment_id}")
async def delete_comment(
    comment_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> dict:
    """
    Delete a comment.

    Only the author or a moderator can delete a comment.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    # Check if user is moderator (simplified - extend based on your permission system)
    is_moderator = current_user.is_superuser

    service = CommentService(db)
    result = await service.delete_comment(
        comment_id=comment_id,
        deleter_user_id=current_user.id,
        is_moderator=is_moderator,
    )

    if not result.success:
        if "not found" in (result.error or "").lower():
            raise HTTPException(status_code=404, detail=result.error)
        if "not authorized" in (result.error or "").lower():
            raise HTTPException(status_code=403, detail=result.error)
        raise HTTPException(status_code=400, detail=result.error)

    return {"success": True, "deleted": True}


@router.post("/{comment_id}/replies")
async def create_reply(
    comment_id: int,
    data: ReplyCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> dict:
    """
    Create a reply to a comment.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    # Get parent comment to determine subject
    parent = db.query(Comment).filter(Comment.id == comment_id).first()
    if not parent:
        raise HTTPException(status_code=404, detail="Parent comment not found")

    result = await add_comment(
        db=db,
        subject_type=parent.subject_type,
        subject_id=parent.subject_id,
        text=data.text,
        author_user_id=current_user.id,
        author_ecosystem_id=ecosystem_id,
        parent_comment_id=comment_id,
    )

    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)

    return {
        "success": True,
        "comment_id": result.comment_id,
        "thread_depth": result.thread_depth,
        "comment": result.comment,
    }


@router.get("/{comment_id}/thread")
async def get_comment_thread(
    comment_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> CommentListResponse:
    """
    Get an entire comment thread starting from a root comment.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    service = CommentService(db)
    result = await service.get_thread(comment_id)

    if not result.success:
        if "not found" in (result.error or "").lower():
            raise HTTPException(status_code=404, detail=result.error)
        raise HTTPException(status_code=500, detail=result.error)

    return CommentListResponse(
        comments=result.comments,
        total_count=result.total_count,
        thread_count=result.thread_count,
        page=1,
        per_page=result.total_count,
        has_more=False,
    )


