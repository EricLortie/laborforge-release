# modules/api/public/guest_api.py
"""Public guest session helpers (status + conversation tracking)."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.api.dependencies import get_current_user_optional
from modules.api.public.chat import assert_public_conversation_access
from modules.database import get_db
from modules.middleware import rate_limit_public_endpoint
from modules.models import Conversation, User
from modules.security.guest_sessions import GuestSessionManager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/guest", tags=["public-guest"])


def _guest_session_id(request: Request, response: Response) -> Optional[str]:
    try:
        mgr = GuestSessionManager()
        identity, _ = mgr.get_or_create_session(request, response)
        return getattr(identity, "session_id", None)
    except Exception as e:
        logger.debug("guest session resolve failed: %s", e)
        return None


@router.get("/status")
async def get_public_guest_status(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
) -> Dict[str, Any]:
    """Guest status for anonymous browsers (cookie-backed session)."""
    if viewer is not None:
        return {
            "is_guest": False,
            "user": {
                "id": viewer.id,
                "username": viewer.username,
                "display_name": viewer.display_name or viewer.username,
                "email": viewer.email,
            },
        }

    await rate_limit_public_endpoint(
        request,
        resource_type="guest_status",
        resource_id=0,
        interaction_type="view",
        user=None,
    )

    guest_session_id = _guest_session_id(request, response)
    if not guest_session_id:
        return {
            "is_guest": True,
            "guest": {
                "display_name": "Guest",
                "session_id_short": None,
                "trust_level": "new",
                "conversation_count": 0,
                "has_data": False,
                "created_at": None,
            },
        }

    short = guest_session_id[:8].upper()
    count = (
        db.query(func.count(Conversation.id))
        .filter(
            Conversation.conversation_metadata.contains(
                {"guest_session_id": guest_session_id}
            )
        )
        .scalar()
        or 0
    )

    return {
        "is_guest": True,
        "guest": {
            "display_name": f"Guest #{short}",
            "session_id_short": short,
            "trust_level": "returning" if count else "new",
            "conversation_count": int(count),
            "has_data": bool(count),
            "created_at": None,
        },
    }


@router.post("/track-conversation")
async def track_guest_conversation(
    request: Request,
    response: Response,
    conversation_id: int = Query(..., ge=1, description="Conversation to associate with this guest session"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
) -> Dict[str, str]:
    """Record that the current guest session touched a conversation (client hint).

    Validates guest access the same way as public chat read paths. Idempotent.
    """
    if viewer is not None:
        return {"status": "ignored", "detail": "authenticated"}

    await rate_limit_public_endpoint(
        request,
        resource_type="guest_track_conversation",
        resource_id=conversation_id,
        interaction_type="view",
        user=None,
    )

    guest_session_id = _guest_session_id(request, response)
    if not guest_session_id:
        raise HTTPException(status_code=400, detail="Guest session required")

    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    assert_public_conversation_access(conv, db=db, viewer=None, guest_session_id=guest_session_id)

    return {"status": "ok"}
