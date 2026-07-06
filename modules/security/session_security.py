"""
Session Security Service

Implements session-level security features:
- Idle timeout (logout after inactivity)
- Session activity tracking
- Session validation with timeout checks
"""

import os
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from modules.log_handlers_utils import StructuredLogger

logger = StructuredLogger("session_security")


# Session timeout configuration
SESSION_IDLE_TIMEOUT_MINUTES = int(os.getenv("SESSION_IDLE_TIMEOUT_MINUTES", "30"))
SESSION_ABSOLUTE_TIMEOUT_HOURS = int(os.getenv("SESSION_ABSOLUTE_TIMEOUT_HOURS", "24"))


def update_session_activity(session, db) -> None:
    """
    Update session activity timestamp.

    Call this on each authenticated request to track activity.
    """
    now = datetime.now(timezone.utc)

    session.last_activity = now
    # Set next idle timeout
    session.idle_timeout_at = now + timedelta(minutes=SESSION_IDLE_TIMEOUT_MINUTES)

    try:
        db.commit()
    except Exception as e:
        logger.warning(f"Failed to update session activity: {e}")
        db.rollback()


def check_session_valid(session) -> Tuple[bool, Optional[str]]:
    """
    Check if session is still valid (not expired, not idle).

    Returns:
        Tuple of (is_valid, reason_if_invalid)
    """
    if not session:
        return False, "session_not_found"

    if not session.is_active:
        return False, "session_revoked"

    now = datetime.now(timezone.utc)

    # Check absolute expiration
    if session.expires_at and session.expires_at < now:
        return False, "session_expired"

    # Check idle timeout
    if session.idle_timeout_at and session.idle_timeout_at < now:
        return False, "session_idle_timeout"

    return True, None


def invalidate_idle_sessions(db) -> int:
    """
    Mark idle sessions as inactive.

    Run this periodically (e.g., via Celery beat) to clean up idle sessions.

    Returns:
        Number of sessions invalidated
    """
    from modules.models import UserSession

    now = datetime.now(timezone.utc)

    # Find sessions that have exceeded idle timeout
    idle_sessions = (
        db.query(UserSession)
        .filter(
            UserSession.is_active == True,
            UserSession.idle_timeout_at != None,
            UserSession.idle_timeout_at < now,
        )
        .all()
    )

    count = 0
    for session in idle_sessions:
        session.is_active = False
        count += 1
        logger.info(
            "session.idle_timeout",
            {
                "session_id": session.id,
                "user_id": session.user_id,
                "last_activity": session.last_activity.isoformat() if session.last_activity else None,
            },
            str(session.user_id),
            None,
        )

    if count > 0:
        db.commit()

    return count


def get_session_info(session) -> dict:
    """
    Get session information for display to user.

    Returns:
        Dict with session details
    """
    if not session:
        return {}

    now = datetime.now(timezone.utc)

    return {
        "id": session.id,
        "created_at": session.created_at.isoformat() if session.created_at else None,
        "last_activity": session.last_activity.isoformat() if session.last_activity else None,
        "expires_at": session.expires_at.isoformat() if session.expires_at else None,
        "idle_timeout_at": session.idle_timeout_at.isoformat() if session.idle_timeout_at else None,
        "device_info": session.device_info,
        "ip_address": session.ip_address,
        "is_current": False,  # Set by caller if this is the current session
        "idle_remaining_seconds": (
            max(0, int((session.idle_timeout_at - now).total_seconds()))
            if session.idle_timeout_at
            else None
        ),
    }


def extend_session(session, db, extend_minutes: Optional[int] = None) -> bool:
    """
    Extend a session's idle timeout.

    Args:
        session: UserSession instance
        db: Database session
        extend_minutes: Minutes to extend (default: SESSION_IDLE_TIMEOUT_MINUTES)

    Returns:
        True if extended successfully
    """
    if not session or not session.is_active:
        return False

    extend_by = extend_minutes or SESSION_IDLE_TIMEOUT_MINUTES
    now = datetime.now(timezone.utc)

    session.idle_timeout_at = now + timedelta(minutes=extend_by)
    session.last_activity = now

    try:
        db.commit()
        return True
    except Exception:
        db.rollback()
        return False
