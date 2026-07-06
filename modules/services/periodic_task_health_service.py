from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from modules.database import SessionLocal

logger = logging.getLogger(__name__)

# Cache for table existence check (avoids repeated queries during startup)
_table_exists_cache: Optional[bool] = None


def record_periodic_task_success(
    *,
    task_name: str,
    task_id: Optional[str] = None,
    runtime_ms: Optional[int] = None,
) -> None:
    """
    Best-effort upsert of periodic task health (success).

    This is intentionally best-effort: it should never break the task lifecycle
    if the database is unavailable or migrations are mid-rollout.
    """
    _upsert(
        task_name=task_name,
        last_status="success",
        task_id=task_id,
        runtime_ms=runtime_ms,
        error=None,
        exception_type=None,
    )


def record_periodic_task_failure(
    *,
    task_name: str,
    task_id: Optional[str] = None,
    runtime_ms: Optional[int] = None,
    error: Optional[str] = None,
    exception_type: Optional[str] = None,
) -> None:
    """
    Best-effort upsert of periodic task health (failure).
    """
    _upsert(
        task_name=task_name,
        last_status="failure",
        task_id=task_id,
        runtime_ms=runtime_ms,
        error=error,
        exception_type=exception_type,
    )


def _check_table_exists(db) -> bool:
    """
    Check if periodic_task_health table exists.

    Caches True once found (table won't disappear), but re-checks
    if previously False (table might have been created by migrations).
    """
    global _table_exists_cache

    # If we already know it exists, skip the check
    if _table_exists_cache is True:
        return True

    try:
        from sqlalchemy import inspect
        inspector = inspect(db.bind)
        exists = "periodic_task_health" in inspector.get_table_names()
        if exists:
            _table_exists_cache = True
        return exists
    except Exception:
        # If we can't check, assume it doesn't exist to avoid errors
        return False


def _upsert(
    *,
    task_name: str,
    last_status: str,
    task_id: Optional[str],
    runtime_ms: Optional[int],
    error: Optional[str],
    exception_type: Optional[str],
) -> None:
    if not task_name:
        return

    now = datetime.now(timezone.utc)

    db = SessionLocal()
    try:
        # Check table exists before querying to avoid PostgreSQL error logs
        if not _check_table_exists(db):
            return

        # Import lazily to avoid import cycles and to tolerate missing table during rollout.
        from modules.models import PeriodicTaskHealth

        row = db.query(PeriodicTaskHealth).filter(PeriodicTaskHealth.task_name == task_name).first()
        if not row:
            row = PeriodicTaskHealth(task_name=task_name)
            db.add(row)

        row.last_status = last_status
        row.last_task_id = task_id
        row.last_runtime_ms = runtime_ms
        row.last_error = (error or None)[:4000] if error else None
        row.last_exception_type = (exception_type or None)[:100] if exception_type else None

        if last_status == "success":
            row.last_success_at = now
        else:
            row.last_failure_at = now

        db.commit()
    except Exception:
        # Do not log at ERROR here: this runs inside Celery task signal hooks,
        # and database issues would otherwise create noisy log storms.
        logger.debug("PeriodicTaskHealth upsert failed (best-effort)", exc_info=True)
        try:
            db.rollback()
        except Exception:
            pass
    finally:
        try:
            db.close()
        except Exception:
            pass


