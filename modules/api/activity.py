"""Authenticated, unified activity read endpoint — `GET /api/activity`.

A visibility-aware view over the `AgentEvent` stream, scoped platform | ecosystem
| agent via the shared `ActivityQueryService`. Returns the row shape the frontend
ActivityTable consumes (Phase 3). This is the authenticated counterpart to the
public `/api/public/.../activity/table` surface — same data, principal-derived
visibility instead of a public-safe allowlist.
"""
import logging
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.database import get_db
from modules.models import User
from modules.timeline.activity_query_service import (
    ActivityAccessError,
    ActivityFilters,
    ActivityPrincipal,
    ActivityQueryService,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/activity", tags=["activity"])


@router.get("")
async def get_activity(
    scope: str = "ecosystem",  # platform | ecosystem | agent
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    category: Optional[str] = None,
    event_type: Optional[str] = None,
    status: Optional[str] = None,
    trace_id: Optional[str] = None,
    since_hours: Optional[int] = None,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    sort_order: str = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
) -> Dict[str, Any]:
    """Recent activity, scoped + filtered, with principal-derived visibility.

    - `scope=platform` → superuser only (cross-ecosystem)
    - `scope=ecosystem` → member of `ecosystem_id` (or superuser)
    - `scope=agent` → self, or a member of the agent's ecosystem

    Out-of-scope requests fail closed with 403.
    """
    principal = ActivityPrincipal.from_user(db, current_user)
    filters = ActivityFilters(
        scope=scope,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        category=category,
        event_type=event_type,
        status=status,
        trace_id=trace_id,
        since_hours=since_hours,
        start=start,
        end=end,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )
    try:
        return ActivityQueryService(db).query(principal, filters)
    except ActivityAccessError as e:
        raise HTTPException(status_code=403, detail=e.message)
