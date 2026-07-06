"""Expand a trace into its full cross-subsystem operation — `GET /api/traces/{trace_id}`.

Returns the correlated bundle (agent events + messages + tool calls + logs + LLM
cost + federation hops) for one `trace_id`, via the shared `TraceService`.
Visibility is principal-derived and fail-closed (same model as `/api/activity`).
"""
import logging
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.database import get_db
from modules.models import User
from modules.timeline.activity_query_service import ActivityAccessError, ActivityPrincipal
from modules.timeline.trace_service import TraceService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/traces", tags=["activity"])


@router.get("/{trace_id}")
async def get_trace(
    trace_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
) -> Dict[str, Any]:
    """Reconstruct one operation by `trace_id`. 403 if the caller can't read every
    ecosystem the trace touches; `found: false` if the trace has no rows."""
    principal = ActivityPrincipal.from_user(db, current_user)
    try:
        return TraceService(db).expand(principal, trace_id)
    except ActivityAccessError as e:
        raise HTTPException(status_code=403, detail=e.message)
