"""Presence API for humans and agents."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.models import User, UserEcosystemMembership
from modules.services.presence_service import PresenceService


router = APIRouter(prefix="/api/presence", tags=["presence"])


class HumanPresenceResponse(BaseModel):
    entity_kind: str
    user_id: int
    username: Optional[str] = None
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    online_state: str
    visible: bool
    last_seen_at: Optional[Any] = None
    status_reason: Optional[str] = None


class AgentPresenceStatusResponse(BaseModel):
    entity_kind: str
    agent_id: int
    agent_name: str
    agent_slug: str
    ecosystem_id: Optional[int] = None
    status: str
    mood: Optional[str] = None
    current_activity: Optional[str] = None
    current_location: Optional[str] = None
    open_to_chat: bool
    last_seen_at: Optional[Any] = None
    chat_status: str
    chat_status_color: str
    status_reason: Optional[str] = None
    degradation_status: str
    ecosystem_degradation_status: str
    health_reason: Optional[str] = None


class EcosystemPresenceSnapshot(BaseModel):
    ecosystem_id: int
    config: Dict[str, Any]
    humans: List[HumanPresenceResponse]
    agents: List[AgentPresenceStatusResponse]


def _require_ecosystem_member(db: Session, ecosystem_id: int, user: User) -> None:
    if user.is_superuser:
        return
    membership = (
        db.query(UserEcosystemMembership.id)
        .filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Ecosystem membership required to view presence",
        )


@router.post("/heartbeat", response_model=HumanPresenceResponse)
async def heartbeat(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Touch the current user's active session and return their own status."""
    _require_ecosystem_member(db, ecosystem_id, current_user)
    return PresenceService(db, ecosystem_id).touch_user(current_user.id)


@router.get("/me", response_model=HumanPresenceResponse)
async def get_my_presence(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Return privacy-aware presence for the current user."""
    _require_ecosystem_member(db, ecosystem_id, current_user)
    return PresenceService(db, ecosystem_id).resolve_user_presence(
        current_user.id,
        viewer_user_id=current_user.id,
    )


@router.get("/ecosystem", response_model=EcosystemPresenceSnapshot)
async def get_ecosystem_presence(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Batch human and agent presence for chat/sidebar UI surfaces."""
    _require_ecosystem_member(db, ecosystem_id, current_user)
    return PresenceService(db, ecosystem_id).ecosystem_presence_snapshot(current_user.id)
