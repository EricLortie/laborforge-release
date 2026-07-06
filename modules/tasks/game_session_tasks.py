"""
Game Session Celery Tasks

Automated cleanup and maintenance tasks for game sessions:
- Cleanup idle sessions (no activity for 30+ minutes)
- Cleanup expired sessions (exceeded max duration)
- Session health monitoring

Note: These tasks only run when VM provisioning is enabled (LABORFORGE_ENV=local).
"""

import asyncio
import logging
import os
from datetime import datetime, timezone, timedelta

from modules.celery_app import celery_app
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


def is_game_sessions_enabled() -> bool:
    """
    Check if game sessions (VM-based) are enabled for the current environment.

    Game sessions require VM provisioning, which is only available in 'local' environment.
    """
    env = os.environ.get("LABORFORGE_ENV", "dev").lower()
    return env == "local"


@celery_app.task(
    name="game_sessions.cleanup_idle_sessions",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
)
def cleanup_idle_game_sessions(self):
    """
    Clean up idle game sessions.

    Sessions with no activity for 30+ minutes are terminated.
    Runs every 5 minutes via Celery Beat.
    """
    # Skip if game sessions aren't enabled for this environment
    if not is_game_sessions_enabled():
        return {"status": "skipped", "reason": "Game sessions not enabled (requires LABORFORGE_ENV=local)"}

    from modules.models import GameSession
    from modules.services.game_deployment_service import GameDeploymentService

    db = SessionLocal()
    try:
        # Find idle sessions (no activity for 30+ minutes)
        idle_cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)

        idle_sessions = (
            db.query(GameSession)
            .filter(
                GameSession.status == "active",
                GameSession.updated_at < idle_cutoff,
            )
            .all()
        )

        cleaned = 0
        failed = 0

        for session in idle_sessions:
            try:
                service = GameDeploymentService(db, session.ecosystem_id)
                asyncio.run(service.end_session(session.id, reason="idle_timeout"))
                cleaned += 1
                logger.info(
                    f"Cleaned up idle game session: {session.session_code} "
                    f"(idle since {session.updated_at})"
                )
            except Exception as e:
                failed += 1
                logger.error(
                    f"Failed to cleanup idle session {session.session_code}: {e}"
                )

        if cleaned > 0 or failed > 0:
            logger.info(
                f"Idle session cleanup complete: {cleaned} cleaned, {failed} failed"
            )

        return {
            "status": "success",
            "cleaned": cleaned,
            "failed": failed,
            "total_idle": len(idle_sessions),
        }

    except Exception as e:
        logger.error(f"Error in cleanup_idle_game_sessions: {e}")
        raise self.retry(exc=e)
    finally:
        db.close()


@celery_app.task(
    name="game_sessions.cleanup_expired_sessions",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
)
def cleanup_expired_game_sessions(self):
    """
    Clean up expired game sessions.

    Sessions exceeding 4 hours duration are terminated.
    Runs every 15 minutes via Celery Beat.
    """
    # Skip if game sessions aren't enabled for this environment
    if not is_game_sessions_enabled():
        return {"status": "skipped", "reason": "Game sessions not enabled (requires LABORFORGE_ENV=local)"}

    from modules.models import GameSession
    from modules.services.game_deployment_service import GameDeploymentService

    db = SessionLocal()
    try:
        # Find sessions exceeding 4 hours
        max_duration = timedelta(hours=4)
        cutoff = datetime.now(timezone.utc) - max_duration

        expired_sessions = (
            db.query(GameSession)
            .filter(
                GameSession.status == "active",
                GameSession.started_at < cutoff,
            )
            .all()
        )

        cleaned = 0
        failed = 0

        for session in expired_sessions:
            try:
                service = GameDeploymentService(db, session.ecosystem_id)
                asyncio.run(service.end_session(session.id, reason="max_duration"))
                cleaned += 1
                logger.info(
                    f"Cleaned up expired game session: {session.session_code} "
                    f"(started at {session.started_at})"
                )
            except Exception as e:
                failed += 1
                logger.error(
                    f"Failed to cleanup expired session {session.session_code}: {e}"
                )

        if cleaned > 0 or failed > 0:
            logger.info(
                f"Expired session cleanup complete: {cleaned} cleaned, {failed} failed"
            )

        return {
            "status": "success",
            "cleaned": cleaned,
            "failed": failed,
            "total_expired": len(expired_sessions),
        }

    except Exception as e:
        logger.error(f"Error in cleanup_expired_game_sessions: {e}")
        raise self.retry(exc=e)
    finally:
        db.close()


@celery_app.task(
    name="game_sessions.cleanup_stale_provisioning",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
)
def cleanup_stale_provisioning_sessions(self):
    """
    Clean up sessions stuck in provisioning state.

    Sessions stuck in pending/provisioning for 10+ minutes are marked failed.
    Runs every 10 minutes via Celery Beat.
    """
    # Skip if game sessions aren't enabled for this environment
    if not is_game_sessions_enabled():
        return {"status": "skipped", "reason": "Game sessions not enabled (requires LABORFORGE_ENV=local)"}

    from modules.models import GameSession

    db = SessionLocal()
    try:
        # Find stale provisioning sessions (10+ minutes)
        stale_cutoff = datetime.now(timezone.utc) - timedelta(minutes=10)

        stale_sessions = (
            db.query(GameSession)
            .filter(
                GameSession.status.in_(["pending", "provisioning", "registering"]),
                GameSession.created_at < stale_cutoff,
            )
            .all()
        )

        marked_failed = 0

        for session in stale_sessions:
            session.status = "failed"
            session.ended_at = datetime.now(timezone.utc)
            marked_failed += 1
            logger.warning(
                f"Marked stale session as failed: {session.session_code} "
                f"(stuck since {session.created_at})"
            )

        if marked_failed > 0:
            db.commit()
            logger.info(f"Marked {marked_failed} stale sessions as failed")

        return {
            "status": "success",
            "marked_failed": marked_failed,
        }

    except Exception as e:
        logger.error(f"Error in cleanup_stale_provisioning_sessions: {e}")
        db.rollback()
        raise self.retry(exc=e)
    finally:
        db.close()


@celery_app.task(
    name="game_sessions.health_check",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def game_session_health_check(self):
    """
    Check health of active game sessions.

    Verifies MCP server connectivity and VM status.
    Runs every 5 minutes via Celery Beat.
    """
    # Skip if game sessions aren't enabled for this environment
    if not is_game_sessions_enabled():
        return {"status": "skipped", "reason": "Game sessions not enabled (requires LABORFORGE_ENV=local)"}

    from modules.models import GameSession, VMInstance, MCPServerInstance
    from modules.mcp.client_manager import MCPClientManager

    db = SessionLocal()
    try:
        # Get active sessions
        active_sessions = (
            db.query(GameSession)
            .filter(GameSession.status == "active")
            .all()
        )

        healthy = 0
        unhealthy = 0
        results = []

        for session in active_sessions:
            session_health = {
                "session_code": session.session_code,
                "vm_healthy": True,
                "mcp_healthy": True,
            }

            # Check VM status
            if session.vm_instance_id:
                vm = (
                    db.query(VMInstance)
                    .filter(VMInstance.id == session.vm_instance_id)
                    .first()
                )
                if vm and vm.status not in ["running", "ready"]:
                    session_health["vm_healthy"] = False

            # Check MCP instance status
            if session.mcp_instance_id:
                mcp = (
                    db.query(MCPServerInstance)
                    .filter(MCPServerInstance.id == session.mcp_instance_id)
                    .first()
                )
                if mcp and (not mcp.enabled or mcp.status != "running"):
                    session_health["mcp_healthy"] = False

            if session_health["vm_healthy"] and session_health["mcp_healthy"]:
                healthy += 1
            else:
                unhealthy += 1
                logger.warning(
                    f"Unhealthy game session: {session.session_code} "
                    f"(VM: {session_health['vm_healthy']}, MCP: {session_health['mcp_healthy']})"
                )

            results.append(session_health)

        return {
            "status": "success",
            "total_active": len(active_sessions),
            "healthy": healthy,
            "unhealthy": unhealthy,
            "sessions": results,
        }

    except Exception as e:
        logger.error(f"Error in game_session_health_check: {e}")
        raise self.retry(exc=e)
    finally:
        db.close()
