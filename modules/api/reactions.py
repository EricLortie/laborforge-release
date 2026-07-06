"""
Generic Reactions API - Polymorphic reactions for any entity type.

Provides REST endpoints for adding/removing reactions to any reactable entity:
- Agents, ecosystems, workflows, content, conversations, etc.

Uses the polymorphic ReactionService for multi-tenant support.
"""

import logging
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.models import User
from modules.services.reaction_service import (
    ReactionService,
    add_reaction,
    remove_reaction,
    get_reaction,
    ReactionResult,
)
from modules.services.reaction_type_service import get_valid_reaction_slugs
from modules.mixins.reactable import REACTABLE_SUBJECT_TYPES, is_valid_subject_type
from modules.log_handlers.database_handler import LoggingContext
from modules.timeline.emitters import emit_social_event
from modules.monitoring import emit_social_event_monitoring, MonitoringEventType

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reactions", tags=["reactions"])


async def get_ecosystem_id(x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")) -> int:
    """Extract ecosystem ID from request header."""
    return x_ecosystem_id


# =============================================================================
# PYDANTIC SCHEMAS
# =============================================================================

class ReactionCreate(BaseModel):
    """Add a reaction to an entity."""
    subject_type: str = Field(..., description="Type of entity (social_post, agent, ecosystem, etc.)")
    subject_id: int = Field(..., description="ID of the entity")
    reaction_type: str = Field(..., description="Reaction type slug")


class ReactionRemove(BaseModel):
    """Remove a reaction from an entity."""
    subject_type: str = Field(..., description="Type of entity")
    subject_id: int = Field(..., description="ID of the entity")


class ReactionResponse(BaseModel):
    """Response for reaction operations."""
    success: bool
    subject_type: str
    subject_id: int
    reaction_type: Optional[str] = None
    reaction_counts: Optional[Dict[str, int]] = None
    is_new: bool = False
    is_update: bool = False
    is_removal: bool = False
    action_cost: int = 0
    error: Optional[str] = None


class ReactionsListResponse(BaseModel):
    """Response for listing reactions."""
    subject_type: str
    subject_id: int
    reactions: List[Dict[str, Any]]
    total: int
    reaction_counts: Dict[str, int]


class SubjectTypesResponse(BaseModel):
    """Response for listing valid subject types."""
    subject_types: List[str]


# =============================================================================
# ENDPOINTS
# =============================================================================

@router.get("/subject-types", response_model=SubjectTypesResponse)
async def get_subject_types():
    """
    Get the list of valid subject types that can receive reactions.

    This is useful for discovering what entity types support reactions.
    """
    return SubjectTypesResponse(subject_types=sorted(REACTABLE_SUBJECT_TYPES))


@router.post("", response_model=ReactionResponse)
async def add_reaction_endpoint(
    reaction_data: ReactionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id),
):
    """
    Add or update a reaction to any entity.

    Supports reactions to:
    - social_post, social_room, social_activity
    - agent, ecosystem, conversation
    - workflow, workflow_execution, task
    - content, job_template, mcp_server_definition

    Each user can only have one reaction per subject.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    # Validate subject type
    if not is_valid_subject_type(reaction_data.subject_type):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid subject_type: {reaction_data.subject_type}. Valid types: {sorted(REACTABLE_SUBJECT_TYPES)}"
        )

    # Use polymorphic ReactionService
    result = await add_reaction(
        db=db,
        subject_type=reaction_data.subject_type,
        subject_id=reaction_data.subject_id,
        reaction_type=reaction_data.reaction_type,
        reactor_user_id=current_user.id,
        reactor_ecosystem_id=ecosystem_id,
    )

    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)

    with LoggingContext(ecosystem_id=ecosystem_id, user_id=current_user.id):
        logger.info(
            f"Reaction {result.reaction_type} on {reaction_data.subject_type}/{reaction_data.subject_id}",
            extra={
                "subject_type": reaction_data.subject_type,
                "subject_id": reaction_data.subject_id,
                "reaction_type": result.reaction_type,
                "is_new": result.is_new,
                "is_update": result.is_update,
                "action_cost": result.action_cost,
                "category": "reactions",
            }
        )

    return ReactionResponse(
        success=True,
        subject_type=reaction_data.subject_type,
        subject_id=reaction_data.subject_id,
        reaction_type=result.reaction_type,
        reaction_counts=result.reaction_counts,
        is_new=result.is_new,
        is_update=result.is_update,
        action_cost=result.action_cost,
    )


@router.delete("", response_model=ReactionResponse)
async def remove_reaction_endpoint(
    reaction_data: ReactionRemove,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Remove the current user's reaction from an entity.
    """
    # Validate subject type
    if not is_valid_subject_type(reaction_data.subject_type):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid subject_type: {reaction_data.subject_type}. Valid types: {sorted(REACTABLE_SUBJECT_TYPES)}"
        )

    # Use polymorphic ReactionService
    result = await remove_reaction(
        db=db,
        subject_type=reaction_data.subject_type,
        subject_id=reaction_data.subject_id,
        reactor_user_id=current_user.id,
    )

    if not result.success:
        raise HTTPException(status_code=404, detail=result.error or "No reaction found")

    with LoggingContext(user_id=current_user.id):
        logger.info(
            f"Reaction removed from {reaction_data.subject_type}/{reaction_data.subject_id}",
            extra={
                "subject_type": reaction_data.subject_type,
                "subject_id": reaction_data.subject_id,
                "old_reaction_type": result.old_reaction_type,
                "category": "reactions",
            }
        )

    return ReactionResponse(
        success=True,
        subject_type=reaction_data.subject_type,
        subject_id=reaction_data.subject_id,
        reaction_type=result.old_reaction_type,
        reaction_counts=result.reaction_counts,
        is_removal=True,
    )


@router.get("/{subject_type}/{subject_id}", response_model=ReactionsListResponse)
async def get_reactions_endpoint(
    subject_type: str,
    subject_id: int,
    reaction_type: Optional[str] = Query(None, description="Filter by reaction type"),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get reactions for an entity.

    Returns list of reactions with reactor information.
    """
    # Validate subject type
    if not is_valid_subject_type(subject_type):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid subject_type: {subject_type}. Valid types: {sorted(REACTABLE_SUBJECT_TYPES)}"
        )

    service = ReactionService(db)
    reactions = service.get_reactions(
        subject_type=subject_type,
        subject_id=subject_id,
        reaction_type=reaction_type,
        limit=limit,
    )

    # Format reactions for response
    from modules.models import Agent, User as UserModel

    reaction_list = []
    for r in reactions:
        reactor_info = {}
        if r.reactor_agent_id:
            agent = db.query(Agent).filter(Agent.id == r.reactor_agent_id).first()
            if agent:
                reactor_info = {
                    "type": "agent",
                    "id": agent.id,
                    "name": agent.name,
                    "slug": agent.slug,
                    "ecosystem_id": agent.ecosystem_id,
                }
        elif r.reactor_user_id:
            user = db.query(UserModel).filter(UserModel.id == r.reactor_user_id).first()
            if user:
                reactor_info = {
                    "type": "user",
                    "id": user.id,
                    "name": user.username or f"User {user.id}",
                }

        reaction_list.append({
            "id": r.id,
            "reaction_type": r.reaction_type,
            "reactor": reactor_info,
            "reactor_ecosystem_id": r.reactor_ecosystem_id,
            "is_cross_ecosystem": r.is_cross_ecosystem,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        })

    # Get counts
    counts = service.count_reactions_by_type(subject_type, subject_id)

    return ReactionsListResponse(
        subject_type=subject_type,
        subject_id=subject_id,
        reactions=reaction_list,
        total=len(reaction_list),
        reaction_counts=counts,
    )


@router.get("/{subject_type}/{subject_id}/my-reaction")
async def get_my_reaction_endpoint(
    subject_type: str,
    subject_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get the current user's reaction on an entity.

    Returns the reaction type or null if no reaction.
    """
    # Validate subject type
    if not is_valid_subject_type(subject_type):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid subject_type: {subject_type}. Valid types: {sorted(REACTABLE_SUBJECT_TYPES)}"
        )

    reaction_type = get_reaction(
        db=db,
        subject_type=subject_type,
        subject_id=subject_id,
        reactor_user_id=current_user.id,
    )

    return {
        "subject_type": subject_type,
        "subject_id": subject_id,
        "reaction_type": reaction_type,
        "has_reaction": reaction_type is not None,
    }
