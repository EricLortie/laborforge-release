"""
Voice Session Cleanup Tasks.

Celery tasks for cleaning up stale and orphaned voice sessions.

Handles:
- Expiring sessions that were created but never connected
- Marking abandoned sessions as failed
- Cleaning up session data after TTL
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Tuple

from modules.celery_app import celery_app
from modules.database import SessionLocal
from modules.models import VoiceSession

logger = logging.getLogger(__name__)


# Session timeout thresholds
SESSION_CREATED_TIMEOUT_MINUTES = 10  # Sessions created but never connected
SESSION_ACTIVE_TIMEOUT_HOURS = 4  # Active sessions with no activity
SESSION_RETENTION_DAYS = 30  # Keep ended/failed session records for this long


@celery_app.task(
    name="voice_sessions.cleanup_stale",
    bind=True,
    max_retries=3,
    default_retry_delay=300,  # 5 minutes
    autoretry_for=(Exception,),
    retry_backoff=True,
    soft_time_limit=600,  # 10 minutes
    time_limit=720,  # 12 minutes hard limit
)
def cleanup_stale_voice_sessions(self) -> Dict[str, Any]:
    """
    Clean up stale voice sessions.

    This task handles three scenarios:
    1. Sessions in 'created' state that never connected (expire them)
    2. Sessions in 'active' state with no activity (mark as abandoned)
    3. Old completed sessions past retention period (archive/delete)

    Runs every 15 minutes (configured in celery_app.py beat_schedule).
    """
    db = SessionLocal()
    results = {
        "expired_sessions": 0,
        "abandoned_sessions": 0,
        "cleaned_sessions": 0,
        "errors": [],
    }

    try:
        logger.info("Starting voice session cleanup task")

        # 1. Expire sessions that were created but never connected
        expired, exp_errors = _expire_unconnected_sessions(db)
        results["expired_sessions"] = expired
        results["errors"].extend(exp_errors)

        # 2. Mark abandoned active sessions
        abandoned, abn_errors = _mark_abandoned_sessions(db)
        results["abandoned_sessions"] = abandoned
        results["errors"].extend(abn_errors)

        # 3. Clean up old completed sessions
        cleaned, cln_errors = _cleanup_old_sessions(db)
        results["cleaned_sessions"] = cleaned
        results["errors"].extend(cln_errors)

        db.commit()

        total_processed = expired + abandoned + cleaned
        logger.info(
            "Voice session cleanup completed: "
            f"expired={expired}, abandoned={abandoned}, cleaned={cleaned}, "
            f"errors={len(results['errors'])}"
        )

        return {
            "success": True,
            **results,
            "total_processed": total_processed,
        }

    except Exception as e:
        logger.error(f"Voice session cleanup failed: {e}", exc_info=True)
        db.rollback()
        raise
    finally:
        db.close()


def _expire_unconnected_sessions(db) -> Tuple[int, List[str]]:
    """
    Expire sessions that were created but never connected.

    These are sessions where a token was generated but the user
    never actually joined the LiveKit room.
    """
    errors = []
    expired_count = 0

    try:
        cutoff_time = datetime.now(timezone.utc) - timedelta(minutes=SESSION_CREATED_TIMEOUT_MINUTES)

        # Find sessions that are still in 'created' state and are older than cutoff
        stale_created = db.query(VoiceSession).filter(
            VoiceSession.status == "created",
            VoiceSession.created_at < cutoff_time,
        ).all()

        if not stale_created:
            logger.debug("No unconnected sessions to expire")
            return 0, []

        logger.info(f"Found {len(stale_created)} unconnected sessions to expire")

        for session in stale_created:
            try:
                session.status = "expired"
                session.ended_at = datetime.now(timezone.utc)
                session.session_metadata = {
                    **session.session_metadata,
                    "expired_reason": "never_connected",
                    "expired_at": datetime.now(timezone.utc).isoformat(),
                }
                expired_count += 1
                logger.debug(f"Expired session {session.session_id}")
            except Exception as e:
                error_msg = f"Failed to expire session {session.session_id}: {e}"
                logger.error(error_msg)
                errors.append(error_msg)

    except Exception as e:
        error_msg = f"Error expiring unconnected sessions: {e}"
        logger.error(error_msg, exc_info=True)
        errors.append(error_msg)

    return expired_count, errors


def _mark_abandoned_sessions(db) -> Tuple[int, List[str]]:
    """
    Mark active sessions that appear abandoned.

    These are sessions that were connected but have had no activity
    for an extended period (likely the user closed the browser without
    proper cleanup).
    """
    errors = []
    abandoned_count = 0

    try:
        cutoff_time = datetime.now(timezone.utc) - timedelta(hours=SESSION_ACTIVE_TIMEOUT_HOURS)

        # Find sessions that are still 'active' but haven't been updated
        stale_active = db.query(VoiceSession).filter(
            VoiceSession.status == "active",
            VoiceSession.updated_at < cutoff_time,
        ).all()

        if not stale_active:
            logger.debug("No abandoned sessions to mark")
            return 0, []

        logger.info(f"Found {len(stale_active)} potentially abandoned sessions")

        for session in stale_active:
            try:
                session.status = "failed"
                session.ended_at = datetime.now(timezone.utc)

                # Calculate duration if we have started_at
                if session.started_at:
                    duration = (session.ended_at - session.started_at).total_seconds()
                    session.duration_seconds = int(duration)

                session.session_metadata = {
                    **session.session_metadata,
                    "failed_reason": "abandoned",
                    "abandoned_at": datetime.now(timezone.utc).isoformat(),
                    "last_activity_at": session.updated_at.isoformat() if session.updated_at else None,
                }
                abandoned_count += 1
                logger.debug(f"Marked session {session.session_id} as abandoned")
            except Exception as e:
                error_msg = f"Failed to mark session {session.session_id} as abandoned: {e}"
                logger.error(error_msg)
                errors.append(error_msg)

    except Exception as e:
        error_msg = f"Error marking abandoned sessions: {e}"
        logger.error(error_msg, exc_info=True)
        errors.append(error_msg)

    return abandoned_count, errors


def _cleanup_old_sessions(db) -> Tuple[int, List[str]]:
    """
    Clean up old completed sessions past retention period.

    We keep session records for analytics/debugging but eventually
    need to clean them up to manage database size.
    """
    errors = []
    cleaned_count = 0

    try:
        cutoff_date = datetime.now(timezone.utc) - timedelta(days=SESSION_RETENTION_DAYS)

        # Find old completed/failed/expired sessions
        old_sessions = db.query(VoiceSession).filter(
            VoiceSession.status.in_(["ended", "failed", "expired"]),
            VoiceSession.ended_at < cutoff_date,
        ).all()

        if not old_sessions:
            logger.debug("No old sessions to clean up")
            return 0, []

        logger.info(f"Found {len(old_sessions)} old sessions to clean up")

        for session in old_sessions:
            try:
                db.delete(session)
                cleaned_count += 1
                logger.debug(f"Deleted old session {session.session_id}")
            except Exception as e:
                error_msg = f"Failed to delete session {session.session_id}: {e}"
                logger.error(error_msg)
                errors.append(error_msg)

    except Exception as e:
        error_msg = f"Error cleaning up old sessions: {e}"
        logger.error(error_msg, exc_info=True)
        errors.append(error_msg)

    return cleaned_count, errors


@celery_app.task(
    name="voice_sessions.get_stats",
    bind=True,
    soft_time_limit=60,
    time_limit=120,
)
def get_voice_session_stats(self, ecosystem_id: int = None) -> Dict[str, Any]:
    """
    Get voice session statistics.

    Used for monitoring and dashboard display.

    Args:
        ecosystem_id: Optional filter by ecosystem

    Returns:
        Dict with session counts by status, average duration, etc.
    """
    db = SessionLocal()

    try:
        from sqlalchemy import func

        query = db.query(VoiceSession)
        if ecosystem_id:
            query = query.filter(VoiceSession.ecosystem_id == ecosystem_id)

        # Count by status
        status_counts = db.query(
            VoiceSession.status,
            func.count(VoiceSession.id)
        ).group_by(VoiceSession.status)

        if ecosystem_id:
            status_counts = status_counts.filter(VoiceSession.ecosystem_id == ecosystem_id)

        status_dict = {status: count for status, count in status_counts.all()}

        # Average duration for completed sessions
        avg_duration_query = db.query(func.avg(VoiceSession.duration_seconds)).filter(
            VoiceSession.status == "ended",
            VoiceSession.duration_seconds.isnot(None),
        )
        if ecosystem_id:
            avg_duration_query = avg_duration_query.filter(VoiceSession.ecosystem_id == ecosystem_id)

        avg_duration = avg_duration_query.scalar() or 0

        # Sessions in last 24 hours
        last_24h = datetime.now(timezone.utc) - timedelta(hours=24)
        recent_count = query.filter(VoiceSession.created_at >= last_24h).count()

        return {
            "status_counts": status_dict,
            "total_sessions": sum(status_dict.values()),
            "average_duration_seconds": round(avg_duration, 2),
            "sessions_last_24h": recent_count,
            "ecosystem_id": ecosystem_id,
        }

    except Exception as e:
        logger.error(f"Failed to get voice session stats: {e}", exc_info=True)
        raise
    finally:
        db.close()
