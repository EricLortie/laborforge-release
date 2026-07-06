"""
Focus Status API
Endpoints for managing agent and ecosystem focus status.
"""

from typing import Optional
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status, Request
from pydantic import BaseModel, Field, ConfigDict, field_validator
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import FocusStatus, Agent, Ecosystem, User, UserEcosystemMembership
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser, require_ecosystem_admin_or_superuser, require_ecosystem_membership
from modules.api.dependencies import get_ecosystem_id_from_header
from modules.log_handlers_utils import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/focus-status", tags=["focus-status"])


# Pydantic Schemas
class FocusStatusCreate(BaseModel):
    """Create or update a focus status."""
    entity_type: str = Field(..., description="Entity type: 'agent' or 'ecosystem'")
    entity_id: int = Field(..., description="ID of the agent or ecosystem")
    status_text: str = Field(..., max_length=100, description="Focus status text (max 100 characters)")
    
    @field_validator('entity_type')
    @classmethod
    def validate_entity_type(cls, v):
        if v not in ['agent', 'ecosystem']:
            raise ValueError("entity_type must be 'agent' or 'ecosystem'")
        return v
    
    @field_validator('status_text')
    @classmethod
    def validate_status_text(cls, v):
        if not v or not v.strip():
            raise ValueError("status_text cannot be empty")
        if len(v) > 100:
            raise ValueError("status_text must be 100 characters or less")
        return v.strip()


class FocusStatusUpdate(BaseModel):
    """Update an existing focus status."""
    status_text: str = Field(..., max_length=100, description="Focus status text (max 100 characters)")
    
    @field_validator('status_text')
    @classmethod
    def validate_status_text(cls, v):
        if not v or not v.strip():
            raise ValueError("status_text cannot be empty")
        if len(v) > 100:
            raise ValueError("status_text must be 100 characters or less")
        return v.strip()


class FocusStatusRead(BaseModel):
    """Focus status response."""
    id: int
    entity_type: str
    entity_id: int
    status_text: str
    created_at: str
    updated_at: str
    
    model_config = ConfigDict(from_attributes=True)


def _get_ecosystem_focus_cooldown_seconds(ecosystem: Ecosystem) -> int:
    """
    Read the configured cooldown for ecosystem focus updates.

    Config location:
      ecosystem.settings.focus_status.cooldown_seconds
    """
    try:
        settings = getattr(ecosystem, "settings", None) or {}
        focus_cfg = settings.get("focus_status") or {}
        raw = focus_cfg.get("cooldown_seconds")
        if raw is None:
            return 60
        val = int(raw)
        return max(0, val)
    except Exception:
        return 60


def _enforce_focus_cooldown(existing: FocusStatus, *, cooldown_seconds: int):
    if cooldown_seconds <= 0:
        return
    try:
        updated_at = getattr(existing, "updated_at", None)
        if not updated_at:
            return
        now = datetime.now(timezone.utc)
        elapsed = (now - updated_at).total_seconds()
        if elapsed < cooldown_seconds:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Focus status can be updated every {cooldown_seconds}s (try again in {int(cooldown_seconds - elapsed)}s)",
            )
    except HTTPException:
        raise
    except Exception:
        return


@router.get("/agent/{agent_id}", response_model=Optional[FocusStatusRead])
async def get_agent_focus_status(
    agent_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get the focus status for an agent.
    
    Returns None if no focus status is set.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    # Verify agent exists and belongs to ecosystem
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Get focus status
    focus_status = db.query(FocusStatus).filter(
        FocusStatus.entity_type == "agent",
        FocusStatus.entity_id == agent_id
    ).first()
    
    return focus_status


@router.get("/ecosystem/{ecosystem_id}", response_model=Optional[FocusStatusRead])
async def get_ecosystem_focus_status(
    ecosystem_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get the focus status for an ecosystem.
    
    Returns None if no focus status is set.
    """
    require_ecosystem_membership(db, user, ecosystem_id)
    
    # Verify ecosystem exists
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Get focus status
    focus_status = db.query(FocusStatus).filter(
        FocusStatus.entity_type == "ecosystem",
        FocusStatus.entity_id == ecosystem_id
    ).first()
    
    return focus_status


@router.post("/", response_model=FocusStatusRead)
async def create_or_update_focus_status(
    data: FocusStatusCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Create or update a focus status for an agent or ecosystem.
    
    If a focus status already exists, it will be updated.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    # Agent focus is a member-scoped signal; ecosystem focus is an admin-scoped signal.
    if data.entity_type == "ecosystem":
        require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    else:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    # Verify entity exists and belongs to ecosystem
    if data.entity_type == "agent":
        entity = db.query(Agent).filter(
            Agent.id == data.entity_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()
        if not entity:
            raise HTTPException(status_code=404, detail="Agent not found")
    elif data.entity_type == "ecosystem":
        if data.entity_id != ecosystem_id:
            raise HTTPException(status_code=403, detail="Cannot set focus status for other ecosystems")
        entity = db.query(Ecosystem).filter(Ecosystem.id == data.entity_id).first()
        if not entity:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Check if focus status already exists
    existing = db.query(FocusStatus).filter(
        FocusStatus.entity_type == data.entity_type,
        FocusStatus.entity_id == data.entity_id
    ).first()
    
    if existing:
        # No-op updates (reduces spam + avoids bumping updated_at)
        if existing.status_text == data.status_text:
            return existing

        # Ecosystem focus spam control: cooldown
        if data.entity_type == "ecosystem" and entity:
            cooldown = _get_ecosystem_focus_cooldown_seconds(entity)
            _enforce_focus_cooldown(existing, cooldown_seconds=cooldown)

        # Update existing
        existing.status_text = data.status_text
        db.commit()
        db.refresh(existing)
        logger.info(
            "Updated focus status: entity_type=%s entity_id=%s updated_by_user_id=%s",
            data.entity_type,
            data.entity_id,
            user.id,
        )
        return existing
    else:
        # Create new
        new_status = FocusStatus(
            entity_type=data.entity_type,
            entity_id=data.entity_id,
            status_text=data.status_text
        )
        db.add(new_status)
        db.commit()
        db.refresh(new_status)
        logger.info(
            "Created focus status: entity_type=%s entity_id=%s created_by_user_id=%s",
            data.entity_type,
            data.entity_id,
            user.id,
        )
        return new_status


@router.put("/agent/{agent_id}", response_model=FocusStatusRead)
async def update_agent_focus_status(
    agent_id: int,
    data: FocusStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Update the focus status for an agent.
    
    Creates a new focus status if one doesn't exist.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    # Verify agent exists and belongs to ecosystem
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Get or create focus status
    focus_status = db.query(FocusStatus).filter(
        FocusStatus.entity_type == "agent",
        FocusStatus.entity_id == agent_id
    ).first()
    
    if focus_status:
        focus_status.status_text = data.status_text
    else:
        focus_status = FocusStatus(
            entity_type="agent",
            entity_id=agent_id,
            status_text=data.status_text
        )
        db.add(focus_status)
    
    db.commit()
    db.refresh(focus_status)
    logger.info(f"Updated agent {agent_id} focus status: {data.status_text}")
    return focus_status


@router.put("/ecosystem/{ecosystem_id}", response_model=FocusStatusRead)
async def update_ecosystem_focus_status(
    ecosystem_id: int,
    data: FocusStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Update the focus status for an ecosystem.
    
    Creates a new focus status if one doesn't exist.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    
    # Verify ecosystem exists
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Get or create focus status
    focus_status = db.query(FocusStatus).filter(
        FocusStatus.entity_type == "ecosystem",
        FocusStatus.entity_id == ecosystem_id
    ).first()
    
    if focus_status:
        if focus_status.status_text == data.status_text:
            return focus_status
        cooldown = _get_ecosystem_focus_cooldown_seconds(ecosystem)
        _enforce_focus_cooldown(focus_status, cooldown_seconds=cooldown)
        focus_status.status_text = data.status_text
    else:
        focus_status = FocusStatus(
            entity_type="ecosystem",
            entity_id=ecosystem_id,
            status_text=data.status_text
        )
        db.add(focus_status)
    
    db.commit()
    db.refresh(focus_status)
    logger.info(
        "Updated ecosystem focus status: ecosystem_id=%s updated_by_user_id=%s",
        ecosystem_id,
        user.id,
    )
    return focus_status


@router.delete("/agent/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent_focus_status(
    agent_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Delete the focus status for an agent.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    # Verify agent exists and belongs to ecosystem
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Delete focus status
    focus_status = db.query(FocusStatus).filter(
        FocusStatus.entity_type == "agent",
        FocusStatus.entity_id == agent_id
    ).first()
    
    if focus_status:
        db.delete(focus_status)
        db.commit()
        logger.info(f"Deleted agent {agent_id} focus status")
    
    return None


@router.delete("/ecosystem/{ecosystem_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ecosystem_focus_status(
    ecosystem_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Delete the focus status for an ecosystem.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    
    # Verify ecosystem exists
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Delete focus status
    focus_status = db.query(FocusStatus).filter(
        FocusStatus.entity_type == "ecosystem",
        FocusStatus.entity_id == ecosystem_id
    ).first()
    
    if focus_status:
        db.delete(focus_status)
        db.commit()
        logger.info(f"Deleted ecosystem {ecosystem_id} focus status")
    
    return None
