"""Admin and ecosystem-scoped public access observability APIs."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_admin_or_superuser
from modules.api.auth import get_current_superuser, current_active_user
from modules.database import get_db
from modules.models import User, Agent
from modules.services.public_access_admin_service import (
    get_public_access_correlation,
    list_active_rate_limit_windows,
    list_public_interactions,
    list_rate_limit_events,
)

admin_router = APIRouter(prefix="/admin/public-access", tags=["public-access"])
ecosystem_router = APIRouter(
    prefix="/ecosystems/{ecosystem_id}/public-access",
    tags=["public-access"],
)


def _require_ecosystem_admin(db: Session, user: User, ecosystem_id: int) -> None:
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)


@admin_router.get("/rate-limits")
def admin_list_rate_limits(
    agent_id: Optional[int] = Query(None),
    ecosystem_id: Optional[int] = Query(None),
    resource_type: str = Query("agent_chat"),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    _ = user
    return {
        "items": list_active_rate_limit_windows(
            db,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            resource_type=resource_type,
            redact=False,
            limit=limit,
        )
    }


@admin_router.get("/rate-limit-events")
def admin_list_rate_limit_events(
    agent_id: Optional[int] = Query(None),
    ecosystem_id: Optional[int] = Query(None),
    identifier: Optional[str] = Query(None),
    trigger: Optional[str] = Query(None),
    hours: int = Query(24, ge=1, le=168),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    _ = user
    return list_rate_limit_events(
        db,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        identifier=identifier,
        trigger=trigger,
        hours=hours,
        redact=False,
        limit=limit,
        offset=offset,
    )


@admin_router.get("/public-interactions")
def admin_list_public_interactions(
    agent_id: Optional[int] = Query(None),
    ecosystem_id: Optional[int] = Query(None),
    hours: int = Query(24, ge=1, le=168),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    _ = user
    return list_public_interactions(
        db,
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        hours=hours,
        limit=limit,
        offset=offset,
        redact=False,
    )


@admin_router.get("/correlation")
def admin_public_access_correlation(
    agent_id: int = Query(...),
    identifier: Optional[str] = Query(None),
    hours: int = Query(24, ge=1, le=168),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    _ = user
    result = get_public_access_correlation(
        db,
        agent_id=agent_id,
        identifier=identifier,
        hours=hours,
        redact=False,
    )
    if not result.get("success"):
        raise HTTPException(status_code=404, detail=result.get("error", "Not found"))
    return result


@ecosystem_router.get("/rate-limits")
def ecosystem_list_rate_limits(
    ecosystem_id: int,
    agent_id: Optional[int] = Query(None),
    resource_type: str = Query("agent_chat"),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    _require_ecosystem_admin(db, user, ecosystem_id)
    return {
        "items": list_active_rate_limit_windows(
            db,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            resource_type=resource_type,
            redact=True,
            limit=limit,
        )
    }


@ecosystem_router.get("/rate-limit-events")
def ecosystem_list_rate_limit_events(
    ecosystem_id: int,
    agent_id: Optional[int] = Query(None),
    identifier: Optional[str] = Query(None),
    trigger: Optional[str] = Query(None),
    hours: int = Query(24, ge=1, le=168),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    _require_ecosystem_admin(db, user, ecosystem_id)
    return list_rate_limit_events(
        db,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        identifier=identifier,
        trigger=trigger,
        hours=hours,
        redact=True,
        limit=limit,
        offset=offset,
    )


@ecosystem_router.get("/correlation")
def ecosystem_public_access_correlation(
    ecosystem_id: int,
    agent_id: int = Query(...),
    identifier: Optional[str] = Query(None),
    hours: int = Query(24, ge=1, le=168),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    _require_ecosystem_admin(db, user, ecosystem_id)
    from modules.models import Agent as AgentModel

    agent = db.query(AgentModel).filter(AgentModel.id == agent_id).first()
    if not agent or agent.ecosystem_id != ecosystem_id:
        raise HTTPException(status_code=404, detail="Agent not found in ecosystem")
    result = get_public_access_correlation(
        db,
        agent_id=agent_id,
        identifier=identifier,
        hours=hours,
        redact=True,
    )
    if not result.get("success"):
        raise HTTPException(status_code=404, detail=result.get("error", "Not found"))
    return result
