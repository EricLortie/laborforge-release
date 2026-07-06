"""
Local Coding Agent bootstrap tasks.

Provisions and verifies the generic Local Coding Agent profile used by trusted
local coding runtimes.
"""

import asyncio
import logging
from typing import Dict, Any

from modules.celery_app import celery_app
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


async def bootstrap_local_coding_agent_on_startup(delay_seconds: int = 15) -> Dict[str, Any]:
    """Bootstrap Local Coding Agent registration on API startup.

    Fires shortly after FastAPI startup completes (default 15 s — long enough
    that the DB is ready, short enough that the integration is usable before
    operators start running smoke tests).

    Idempotent: if the JSON-stored token is still valid against the running
    DB, this is a no-op and just verifies. If the JSON token is stale (the
    common case after ``lf reset`` wipes the DB), we force-regenerate the
    access row so the JSON token, DB row, and runtime container all agree.

    Prior version used ``force=False`` and a 60 s delay. The 60 s delay
    left a window where operators running smoke tests right after a reset
    hit ``Invalid authentication token``. The ``force=False`` was
    technically correct for the create-on-empty-DB case, but if the JSON
    token's hash was still in the DB while the agent row had drifted
    (partial reset, manual surgery, container restart between seeding
    and bootstrap), we'd skip the regen and leave inconsistent state.
    ``force=True`` reconciles cleanly without ambiguity.

    The CLI's reset flow also calls the underlying ``bootstrap_local_coding_agent``
    directly as one of its final steps; this startup-time async task is
    the fallback for ``docker compose up`` without a reset (and for the
    rare cases where the CLI step couldn't complete).
    """
    logger.info("Local Coding Agent bootstrap scheduled, waiting %ss...", delay_seconds)
    await asyncio.sleep(delay_seconds)
    logger.info("Starting Local Coding Agent bootstrap...")

    db = SessionLocal()
    try:
        from modules.services.local_coding_agent_registration_service import (
            LocalCodingAgentRegistrationService,
            verify_stored_token,
        )

        token_info = verify_stored_token(db)
        if token_info and token_info.get("valid"):
            logger.info(
                "Local Coding Agent already registered with valid token: agent_id=%s",
                token_info.get("agent_id"),
            )
            return {
                "success": True,
                "action": "verified_existing",
                "agent_id": token_info.get("agent_id"),
            }

        service = LocalCodingAgentRegistrationService(db)
        # force=True so any drift between JSON, agent table, and access table
        # gets reconciled atomically. The verify_stored_token check above
        # already handles the happy "all-three-agree" case as a no-op.
        result = service.bootstrap(force=True)
        if result.get("success"):
            logger.info(
                "Local Coding Agent bootstrap successful: agent_id=%s, token_created=%s",
                result.get("agent", {}).get("id"),
                result.get("access", {}).get("token_created"),
            )
        else:
            logger.warning("Local Coding Agent bootstrap failed: %s", result.get("error"))
        return result
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.error("Local Coding Agent bootstrap error: %s", e, exc_info=True)
        return {"success": False, "error": str(e)}
    finally:
        db.close()


@celery_app.task(bind=True, queue="default")
def bootstrap_local_coding_agent_task(_self, force: bool = False) -> Dict[str, Any]:
    """Celery task to bootstrap Local Coding Agent registration."""
    from modules.services.local_coding_agent_registration_service import (
        bootstrap_local_coding_agent,
    )

    db = SessionLocal()
    try:
        return bootstrap_local_coding_agent(db, force=force)
    finally:
        db.close()


@celery_app.task(bind=True, queue="low_priority")
def verify_local_coding_agent_token_task(_self) -> Dict[str, Any]:
    """Celery task to verify the Local Coding Agent access token."""
    from modules.services.local_coding_agent_registration_service import (
        bootstrap_local_coding_agent,
        verify_stored_token,
    )

    db = SessionLocal()
    try:
        token_info = verify_stored_token(db)
        if token_info and token_info.get("valid"):
            return {
                "success": True,
                "valid": True,
                "agent_id": token_info.get("agent_id"),
            }

        logger.warning("Local Coding Agent token invalid, attempting re-bootstrap...")
        result = bootstrap_local_coding_agent(db, force=True)
        return {
            "success": result.get("success", False),
            "valid": result.get("success", False),
            "rebootstrapped": True,
            "agent_id": result.get("agent", {}).get("id"),
            "error": result.get("error"),
        }
    finally:
        db.close()


@celery_app.task(bind=True, queue="default")
def get_local_coding_agent_status_task(_self) -> Dict[str, Any]:
    """Celery task to get Local Coding Agent registration status."""
    from modules.services.local_coding_agent_registration_service import (
        get_local_coding_agent_status,
    )

    db = SessionLocal()
    try:
        return get_local_coding_agent_status(db)
    finally:
        db.close()
