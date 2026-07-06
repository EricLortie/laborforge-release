"""
Game Sessions API Endpoints.

REST API for game session lifecycle management.
Enables creating, joining, managing, and ending game sessions.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.models import User, GameSession, GameSessionParticipant, Agent
from modules.schemas.game_sessions import (
    GameSessionCreate,
    GameSessionResponse,
    GameSessionDetailResponse,
    GameSessionSummaryResponse,
    GameSessionListResponse,
    GameSessionJoinRequest,
    GameSessionEndRequest,
    GameSessionMetricsResponse,
    GameSessionParticipantResponse,
    ParticipantMetrics,
    AgentSessionHistoryResponse,
    AgentSessionHistoryItem,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["game-sessions"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _check_ecosystem_platform(db: Session, ecosystem_id: int):
    """Check ecosystem may use game sessions (core platform or polygone infra)."""
    from modules.models import Ecosystem

    from modules.platform_ecosystem_constants import ecosystem_allows_vm_game_infra

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ecosystem not found",
        )

    if not ecosystem_allows_vm_game_infra(ecosystem):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Game sessions are only available for platform ecosystems",
        )

    return ecosystem


# ---------------------------------------------------------------------------
# Session CRUD
# ---------------------------------------------------------------------------


@router.post(
    "/",
    response_model=GameSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a game session",
    description="Create a new game session with VM provisioning.",
)
async def create_game_session(
    request: GameSessionCreate,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Create a new game session."""
    _check_ecosystem_platform(db, ecosystem_id)
    await require_ecosystem_membership_or_superuser(db, ecosystem_id, user)

    from modules.services.game_deployment_service import GameDeploymentService

    try:
        service = GameDeploymentService(db, ecosystem_id)
        session = await service.create_game_session(
            game_mode=request.game_mode,
            game_config=request.game_config,
            max_agents=request.max_agents,
            display_name=request.display_name,
        )

        return GameSessionResponse.model_validate(session)

    except Exception as e:
        logger.error(f"Failed to create game session: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@router.get(
    "/",
    response_model=GameSessionListResponse,
    summary="List game sessions",
    description="List game sessions in the ecosystem.",
)
async def list_game_sessions(
    status_filter: Optional[str] = Query(
        None,
        alias="status",
        description="Filter by status: active, pending, completed",
    ),
    game_mode: Optional[str] = Query(None, description="Filter by game mode"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """List game sessions."""
    _check_ecosystem_platform(db, ecosystem_id)
    await require_ecosystem_membership_or_superuser(db, ecosystem_id, user)

    query = db.query(GameSession).filter(GameSession.ecosystem_id == ecosystem_id)

    if status_filter:
        if status_filter == "active":
            query = query.filter(GameSession.status.in_(["active", "starting"]))
        elif status_filter == "pending":
            query = query.filter(
                GameSession.status.in_(["pending", "provisioning", "registering"])
            )
        elif status_filter == "completed":
            query = query.filter(
                GameSession.status.in_(["completed", "cancelled", "failed"])
            )
        else:
            query = query.filter(GameSession.status == status_filter)

    if game_mode:
        query = query.filter(GameSession.game_mode == game_mode)

    total = query.count()
    sessions = (
        query.order_by(GameSession.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )

    return GameSessionListResponse(
        sessions=[GameSessionSummaryResponse.model_validate(s) for s in sessions],
        total=total,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/{session_code}",
    response_model=GameSessionDetailResponse,
    summary="Get game session",
    description="Get details of a specific game session.",
)
async def get_game_session(
    session_code: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Get game session details."""
    _check_ecosystem_platform(db, ecosystem_id)
    await require_ecosystem_membership_or_superuser(db, ecosystem_id, user)

    session = (
        db.query(GameSession)
        .filter(
            GameSession.session_code == session_code,
            GameSession.ecosystem_id == ecosystem_id,
        )
        .first()
    )

    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    participants = [
        GameSessionParticipantResponse.model_validate(p)
        for p in session.participants
    ]

    return GameSessionDetailResponse(
        session=GameSessionResponse.model_validate(session),
        participants=participants,
    )


# ---------------------------------------------------------------------------
# Session Participation
# ---------------------------------------------------------------------------


@router.post(
    "/{session_code}/join",
    response_model=GameSessionParticipantResponse,
    summary="Join game session",
    description="Join a game session as a player, observer, or commander.",
)
async def join_game_session(
    session_code: str,
    request: GameSessionJoinRequest,
    agent_id: int = Query(..., description="ID of the agent joining"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Join a game session."""
    _check_ecosystem_platform(db, ecosystem_id)
    await require_ecosystem_membership_or_superuser(db, ecosystem_id, user)

    from modules.services.game_deployment_service import GameDeploymentService

    # Verify agent belongs to ecosystem
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id)
        .first()
    )
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found in this ecosystem",
        )

    # Get session
    session = (
        db.query(GameSession)
        .filter(
            GameSession.session_code == session_code,
            GameSession.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    try:
        service = GameDeploymentService(db, ecosystem_id)
        participant = await service.join_session(
            session_id=session.id,
            agent_id=agent_id,
            role=request.role,
            team=request.team,
        )

        return GameSessionParticipantResponse.model_validate(participant)

    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )


@router.post(
    "/{session_code}/leave",
    response_model=GameSessionParticipantResponse,
    summary="Leave game session",
    description="Leave a game session.",
)
async def leave_game_session(
    session_code: str,
    agent_id: int = Query(..., description="ID of the agent leaving"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Leave a game session."""
    _check_ecosystem_platform(db, ecosystem_id)
    await require_ecosystem_membership_or_superuser(db, ecosystem_id, user)

    from modules.services.game_deployment_service import GameDeploymentService

    # Get session
    session = (
        db.query(GameSession)
        .filter(
            GameSession.session_code == session_code,
            GameSession.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    try:
        service = GameDeploymentService(db, ecosystem_id)
        participant = await service.leave_session(
            session_id=session.id,
            agent_id=agent_id,
        )

        return GameSessionParticipantResponse.model_validate(participant)

    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )


# ---------------------------------------------------------------------------
# Session Lifecycle
# ---------------------------------------------------------------------------


@router.post(
    "/{session_code}/end",
    response_model=GameSessionResponse,
    summary="End game session",
    description="End a game session and clean up resources.",
)
async def end_game_session(
    session_code: str,
    request: GameSessionEndRequest = None,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """End a game session."""
    _check_ecosystem_platform(db, ecosystem_id)
    await require_ecosystem_membership_or_superuser(db, ecosystem_id, user)

    from modules.services.game_deployment_service import GameDeploymentService

    # Get session
    session = (
        db.query(GameSession)
        .filter(
            GameSession.session_code == session_code,
            GameSession.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    reason = request.reason if request else "completed"

    try:
        service = GameDeploymentService(db, ecosystem_id)
        session = await service.end_session(
            session_id=session.id,
            reason=reason,
        )

        return GameSessionResponse.model_validate(session)

    except Exception as e:
        logger.error(f"Failed to end game session: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


# ---------------------------------------------------------------------------
# Session Metrics
# ---------------------------------------------------------------------------


@router.get(
    "/{session_code}/metrics",
    response_model=GameSessionMetricsResponse,
    summary="Get session metrics",
    description="Get performance metrics for a game session.",
)
async def get_game_session_metrics(
    session_code: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Get session metrics."""
    _check_ecosystem_platform(db, ecosystem_id)
    await require_ecosystem_membership_or_superuser(db, ecosystem_id, user)

    session = (
        db.query(GameSession)
        .filter(
            GameSession.session_code == session_code,
            GameSession.ecosystem_id == ecosystem_id,
        )
        .first()
    )

    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    participants = [
        ParticipantMetrics(
            agent_id=p.agent_id,
            agent_name=p.agent.name if p.agent else None,
            role=p.role,
            team=p.team,
            score=p.score,
            kills=p.kills,
            deaths=p.deaths,
            actions_taken=p.actions_taken,
            stats=p.stats,
        )
        for p in session.participants
    ]

    return GameSessionMetricsResponse(
        session_code=session.session_code,
        game_mode=session.game_mode,
        status=session.status,
        duration_seconds=session.duration_seconds,
        total_agents_joined=session.total_agents_joined,
        metrics=session.metrics,
        participants=participants,
        estimated_cost_usd=float(session.estimated_cost_usd) if session.estimated_cost_usd else None,
        actual_cost_usd=float(session.actual_cost_usd) if session.actual_cost_usd else None,
    )


# ---------------------------------------------------------------------------
# Agent Session History
# ---------------------------------------------------------------------------


@router.get(
    "/agents/{agent_id}/sessions",
    response_model=AgentSessionHistoryResponse,
    summary="Get agent session history",
    description="Get game sessions an agent has participated in.",
)
async def get_agent_session_history(
    agent_id: int,
    include_completed: bool = Query(False, description="Include completed sessions"),
    limit: int = Query(20, ge=1, le=100),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Get agent's session history."""
    _check_ecosystem_platform(db, ecosystem_id)
    await require_ecosystem_membership_or_superuser(db, ecosystem_id, user)

    # Verify agent exists
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id)
        .first()
    )
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )

    query = (
        db.query(GameSessionParticipant)
        .join(GameSession)
        .filter(
            GameSessionParticipant.agent_id == agent_id,
            GameSession.ecosystem_id == ecosystem_id,
        )
    )

    if not include_completed:
        query = query.filter(GameSession.status.in_(["active", "starting"]))

    participants = (
        query.order_by(GameSessionParticipant.joined_at.desc())
        .limit(limit)
        .all()
    )

    sessions = [
        AgentSessionHistoryItem(
            session=GameSessionSummaryResponse.model_validate(p.session),
            participant=GameSessionParticipantResponse.model_validate(p),
        )
        for p in participants
    ]

    return AgentSessionHistoryResponse(
        agent_id=agent_id,
        sessions=sessions,
        total=len(sessions),
    )
