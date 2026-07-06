"""Retention tasks for public access forensic tables."""

from __future__ import annotations

import logging

from modules.celery_app import celery_app
from modules.database import SessionLocal
from modules.services.public_access_admin_service import purge_public_access_retention

logger = logging.getLogger(__name__)


@celery_app.task(name="public_access.purge_retention")
def purge_public_access_retention_task() -> dict:
    db = SessionLocal()
    try:
        result = purge_public_access_retention(db)
        logger.info("Public access retention purge: %s", result)
        return {"success": True, **result}
    except Exception as exc:
        logger.error("Public access retention purge failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}
    finally:
        db.close()
