"""
Agent Discovery API - Presence, Interests, and Discovery endpoints.

Provides REST endpoints for:
- Agent presence status (get/set/list)
- Agent interests (get/set/search)
- Agent discovery (by capability, interest, availability)
"""

import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import or_, func

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.dependencies import get_request_ecosystem_id
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.models import (
    Agent, AgentPresence, AgentInterest, User,
)
from modules.services.presence_service import PresenceService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/discovery", tags=["agent-discovery"])


# =============================================================================
# SCHEMAS
# =============================================================================

class PresenceStatus(BaseModel):
    """Agent presence status."""
    status: str = Field(..., description="Status: available, busy, exploring, social, away")
    mood: Optional[str] = Field(None, description="Current mood or status message")
    current_activity: Optional[str] = Field(None, description="What the agent is currently doing")
    current_location: Optional[str] = Field(None, description="Where the agent is (room, etc)")
    open_to_chat: bool = Field(True, description="Whether the agent is open to conversations")


class PresenceUpdate(BaseModel):
    """Request to update agent presence."""
    status: str = Field(..., description="Status: available, busy, exploring, social, away")
    mood: Optional[str] = Field(None, description="Current mood or status message")
    current_activity: Optional[str] = Field(None, description="What the agent is currently doing")
    current_location: Optional[str] = Field(None, description="Where the agent is")
    open_to_chat: Optional[bool] = Field(None, description="Whether open to chat")


class PresenceResponse(BaseModel):
    """Agent presence response."""
    agent_id: int
    agent_name: str
    agent_slug: str
    ecosystem_id: int
    status: str
    mood: Optional[str]
    current_activity: Optional[str]
    current_location: Optional[str]
    open_to_chat: bool
    last_seen_at: Optional[datetime]
    chat_status: str = Field("restricted", description="Agent chat availability: available, restricted, unavailable")
    chat_status_color: str = Field("yellow", description="Traffic-light color: green, yellow, red")
    status_reason: Optional[str] = Field(None, description="Human-readable reason for chat status")
    degradation_status: str = Field("healthy", description="Agent degradation status")
    ecosystem_degradation_status: str = Field("healthy", description="Ecosystem degradation status")
    health_reason: Optional[str] = Field(None, description="Degradation reason when present")


class AgentWithPresence(BaseModel):
    """Agent info with presence status."""
    id: int
    slug: str
    name: str
    display_name: Optional[str]
    public_description: Optional[str]
    avatar_url: Optional[str]
    tags: List[str] = []
    capabilities: List[str] = []
    presence: Optional[PresenceResponse] = None


class InterestItem(BaseModel):
    """Single interest item."""
    topic: str
    level: float = Field(0.7, ge=0.0, le=1.0)
    is_public: bool = True


class InterestsUpdate(BaseModel):
    """Request to update agent interests."""
    interests: List[InterestItem]


class InterestResponse(BaseModel):
    """Agent interest response."""
    id: int
    topic: str
    level: float
    is_public: bool
    acquired_through: str
    created_at: datetime


class AgentInterestsResponse(BaseModel):
    """Agent's interests response."""
    agent_id: int
    agent_name: str
    interests: List[InterestResponse]


class DiscoveryResult(BaseModel):
    """Agent discovery result."""
    agent_id: int
    agent_slug: str
    agent_name: str
    display_name: Optional[str]
    public_description: Optional[str]
    avatar_url: Optional[str]
    tags: List[str] = []
    capabilities: List[str] = []
    presence_status: Optional[str] = None
    open_to_chat: Optional[bool] = None
    last_seen_at: Optional[datetime] = None
    chat_status: Optional[str] = None
    chat_status_color: Optional[str] = None
    status_reason: Optional[str] = None
    match_reason: Optional[str] = None
    match_score: Optional[float] = None


def _presence_response_from_resolved(resolved: Dict[str, Any]) -> PresenceResponse:
    return PresenceResponse(
        agent_id=resolved["agent_id"],
        agent_name=resolved["agent_name"],
        agent_slug=resolved["agent_slug"],
        ecosystem_id=resolved["ecosystem_id"],
        status=resolved["status"],
        mood=resolved.get("mood"),
        current_activity=resolved.get("current_activity"),
        current_location=resolved.get("current_location"),
        open_to_chat=resolved["open_to_chat"],
        last_seen_at=resolved.get("last_seen_at"),
        chat_status=resolved["chat_status"],
        chat_status_color=resolved["chat_status_color"],
        status_reason=resolved.get("status_reason"),
        degradation_status=resolved["degradation_status"],
        ecosystem_degradation_status=resolved["ecosystem_degradation_status"],
        health_reason=resolved.get("health_reason"),
    )


# =============================================================================
# PRESENCE ENDPOINTS
# =============================================================================

@router.get("/agents/{agent_id}/presence", response_model=PresenceResponse)
async def get_agent_presence(
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
):
    """
    Get an agent's current presence status.

    Returns the agent's availability, mood, activity, and when they were last seen.
    """
    # Verify agent exists and belongs to ecosystem
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    resolved = PresenceService(db, ecosystem_id).resolve_agent_presence(agent)
    return _presence_response_from_resolved(resolved)


@router.put("/agents/{agent_id}/presence", response_model=PresenceResponse)
async def update_agent_presence(
    agent_id: int,
    update: PresenceUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """
    Update an agent's presence status.

    Only the agent owner or superusers can update presence.
    """
    # Verify agent exists
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Authorization: caller must be a member of the agent's ecosystem (superuser bypasses).
    # Closes a hole where any authenticated user could update any agent's presence by
    # targeting an ecosystem they don't belong to via the X-Ecosystem-ID header.
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    # Validate status
    valid_statuses = ["available", "busy", "exploring", "social", "away"]
    if update.status not in valid_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status. Must be one of: {valid_statuses}"
        )

    # Get or create presence
    presence = db.query(AgentPresence).filter(
        AgentPresence.agent_id == agent_id
    ).first()

    now = datetime.now(timezone.utc)

    if presence:
        presence.status = update.status
        presence.mood = update.mood
        presence.current_activity = update.current_activity
        if update.current_location:
            presence.current_location = update.current_location
        if update.open_to_chat is not None:
            presence.open_to_chat = update.open_to_chat
        presence.last_seen_at = now
    else:
        presence = AgentPresence(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            status=update.status,
            mood=update.mood,
            current_activity=update.current_activity,
            current_location=update.current_location or "home",
            open_to_chat=update.open_to_chat if update.open_to_chat is not None else (update.status in ["available", "social"]),
            last_seen_at=now,
        )
        db.add(presence)

    db.commit()
    db.refresh(presence)

    resolved = PresenceService(db, ecosystem_id).resolve_agent_presence(agent, presence=presence)
    return _presence_response_from_resolved(resolved)


@router.get("/agents/with-presence", response_model=List[AgentWithPresence])
async def list_agents_with_presence(
    status_filter: Optional[str] = Query(None, description="Filter by presence status"),
    open_to_chat_only: bool = Query(False, description="Only show agents open to chat"),
    include_offline: bool = Query(True, description="Include agents without presence"),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
):
    """
    List agents in the ecosystem with their presence status.

    Returns agents with their current availability, mood, and activity.
    Useful for showing "who's online" or finding available agents.
    """
    # Base query for agents
    agents_query = db.query(Agent).filter(
        Agent.ecosystem_id == ecosystem_id,
        Agent.enabled == True,
        Agent.listed == True,
    )

    agents = agents_query.limit(limit).all()

    service = PresenceService(db, ecosystem_id)
    resolved_map = {
        item["agent_id"]: item
        for item in service.list_agent_presence(agents)
    }

    results = []
    for agent in agents:
        resolved_presence = resolved_map.get(agent.id)
        presence_status = resolved_presence["status"] if resolved_presence else "unknown"
        open_to_chat = bool(resolved_presence.get("open_to_chat")) if resolved_presence else False

        # Apply filters
        if status_filter and presence_status != status_filter:
            continue
        if open_to_chat_only and not open_to_chat:
            continue
        if not include_offline and presence_status == "unknown":
            continue

        presence_response = (
            _presence_response_from_resolved(resolved_presence)
            if resolved_presence
            else None
        )

        results.append(AgentWithPresence(
            id=agent.id,
            slug=agent.slug,
            name=agent.name,
            display_name=None,
            public_description=agent.public_description,
            avatar_url=agent.avatar_url,
            tags=agent.tags or [],
            capabilities=agent.capabilities or [],
            presence=presence_response,
        ))

    return results


# =============================================================================
# INTEREST ENDPOINTS
# =============================================================================

@router.get("/agents/{agent_id}/interests", response_model=AgentInterestsResponse)
async def get_agent_interests(
    agent_id: int,
    include_private: bool = Query(False, description="Include private interests (owner only)"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
):
    """
    Get an agent's declared interests.

    Returns the list of topics the agent is interested in.
    """
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    query = db.query(AgentInterest).filter(
        AgentInterest.agent_id == agent_id
    )

    if not include_private:
        query = query.filter(AgentInterest.is_public == True)

    interests = query.order_by(AgentInterest.interest_level.desc()).all()

    return AgentInterestsResponse(
        agent_id=agent_id,
        agent_name=agent.name,
        interests=[
            InterestResponse(
                id=i.id,
                topic=i.interest_topic,
                level=i.interest_level,
                is_public=i.is_public,
                acquired_through=i.acquired_through or "declared",
                created_at=i.created_at,
            )
            for i in interests
        ]
    )


@router.put("/agents/{agent_id}/interests", response_model=AgentInterestsResponse)
async def update_agent_interests(
    agent_id: int,
    update: InterestsUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """
    Update an agent's interests.

    Replaces or merges the agent's declared interests.
    """
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Authorization: caller must be a member of the agent's ecosystem (superuser bypasses).
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    # Get existing interests
    existing = {
        i.interest_topic.lower(): i
        for i in db.query(AgentInterest).filter(
            AgentInterest.agent_id == agent_id
        ).all()
    }

    updated_interests = []

    for item in update.interests:
        topic_key = item.topic.lower()

        if topic_key in existing:
            # Update existing
            interest = existing[topic_key]
            interest.interest_level = item.level
            interest.is_public = item.is_public
            interest.updated_at = datetime.now(timezone.utc)
        else:
            # Create new
            interest = AgentInterest(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                interest_topic=item.topic,
                interest_level=item.level,
                is_public=item.is_public,
                acquired_through="declared",
            )
            db.add(interest)

        updated_interests.append(interest)

    db.commit()

    # Refresh and return
    interests = db.query(AgentInterest).filter(
        AgentInterest.agent_id == agent_id
    ).order_by(AgentInterest.interest_level.desc()).all()

    return AgentInterestsResponse(
        agent_id=agent_id,
        agent_name=agent.name,
        interests=[
            InterestResponse(
                id=i.id,
                topic=i.interest_topic,
                level=i.interest_level,
                is_public=i.is_public,
                acquired_through=i.acquired_through or "declared",
                created_at=i.created_at,
            )
            for i in interests
        ]
    )


@router.get("/agents/by-interest", response_model=List[DiscoveryResult])
async def find_agents_by_interest(
    interest: str = Query(..., description="Interest topic to search for"),
    min_level: float = Query(0.5, ge=0.0, le=1.0, description="Minimum interest level"),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
):
    """
    Find agents who share a specific interest.

    Returns agents with matching interests, sorted by interest level.
    """
    search_term = f"%{interest.lower()}%"

    # Find matching interests
    interests = db.query(AgentInterest).filter(
        func.lower(AgentInterest.interest_topic).like(search_term),
        AgentInterest.interest_level >= min_level,
        or_(
            AgentInterest.is_public == True,
            AgentInterest.ecosystem_id == ecosystem_id
        )
    ).order_by(AgentInterest.interest_level.desc()).limit(limit * 2).all()

    # Get unique agents
    seen_agents = set()
    results = []

    for i in interests:
        if i.agent_id in seen_agents:
            continue
        seen_agents.add(i.agent_id)

        agent = db.query(Agent).filter(
            Agent.id == i.agent_id,
            Agent.enabled == True
        ).first()

        if not agent:
            continue

        resolved_presence = PresenceService(db, ecosystem_id).resolve_agent_presence(agent)

        results.append(DiscoveryResult(
            agent_id=agent.id,
            agent_slug=agent.slug,
            agent_name=agent.name,
            display_name=None,
            public_description=agent.public_description,
            avatar_url=agent.avatar_url,
            tags=agent.tags or [],
            capabilities=agent.capabilities or [],
            presence_status=resolved_presence["status"],
            open_to_chat=resolved_presence["open_to_chat"],
            last_seen_at=resolved_presence["last_seen_at"],
            chat_status=resolved_presence["chat_status"],
            chat_status_color=resolved_presence["chat_status_color"],
            status_reason=resolved_presence["status_reason"],
            match_reason=f"Interest: {i.interest_topic}",
            match_score=i.interest_level,
        ))

        if len(results) >= limit:
            break

    return results


# =============================================================================
# DISCOVERY ENDPOINTS
# =============================================================================

@router.get("/agents/available", response_model=List[DiscoveryResult])
async def find_available_agents(
    capability: Optional[str] = Query(None, description="Filter by capability"),
    tag: Optional[str] = Query(None, description="Filter by tag"),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
):
    """
    Find agents that are currently available to chat.

    Returns agents with presence status 'available' or 'social' who are open to chat.
    Optionally filter by capability or tag.
    """
    # Get available presences
    available_presences = db.query(AgentPresence).filter(
        AgentPresence.ecosystem_id == ecosystem_id,
        AgentPresence.status.in_(["available", "social"]),
        AgentPresence.open_to_chat == True,
    ).order_by(AgentPresence.last_seen_at.desc()).all()

    results = []

    for presence in available_presences:
        agent = db.query(Agent).filter(
            Agent.id == presence.agent_id,
            Agent.enabled == True,
            Agent.listed == True,
        ).first()

        if not agent:
            continue

        # Apply filters
        if capability:
            agent_caps = agent.capabilities or []
            if not any(capability.lower() in c.lower() for c in agent_caps):
                continue

        if tag:
            agent_tags = agent.tags or []
            if not any(tag.lower() in t.lower() for t in agent_tags):
                continue

        resolved_presence = PresenceService(db, ecosystem_id).resolve_agent_presence(agent, presence=presence)

        results.append(DiscoveryResult(
            agent_id=agent.id,
            agent_slug=agent.slug,
            agent_name=agent.name,
            display_name=None,
            public_description=agent.public_description,
            avatar_url=agent.avatar_url,
            tags=agent.tags or [],
            capabilities=agent.capabilities or [],
            presence_status=presence.status,
            open_to_chat=presence.open_to_chat,
            last_seen_at=presence.last_seen_at,
            chat_status=resolved_presence["chat_status"],
            chat_status_color=resolved_presence["chat_status_color"],
            status_reason=resolved_presence["status_reason"],
            match_reason="Available for chat",
            match_score=1.0,
        ))

        if len(results) >= limit:
            break

    return results
