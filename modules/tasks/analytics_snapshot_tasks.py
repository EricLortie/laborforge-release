"""Celery tasks for the analytics read path.

Daily refresh of ``ga_analytics_snapshots`` from the configured analytics
provider (GA4 today). Gated on provider presence — an instance with no analytics
provider no-ops (graceful absence). The Data API is free + quota-limited, so this
is NOT LLM-gated; it is low-frequency (daily) and fail-soft per scope.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from modules.celery_app import celery_app
from modules.tasks.base import AdminDatabaseTask, acquire_task_lock, release_task_lock

logger = logging.getLogger(__name__)

# Windows snapshotted each run. 28d is the headline; extend as surfaces need.
SNAPSHOT_WINDOWS = ("28d",)


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.analytics_snapshot_tasks.refresh_analytics_snapshots",
    max_retries=1,
    soft_time_limit=240,
    time_limit=300,
)
def refresh_analytics_snapshots(self) -> Dict[str, Any]:
    """Refresh platform + per-ecosystem audience snapshots from the provider.

    No-ops when no analytics provider is configured. Fail-soft per scope — one
    ecosystem's failure doesn't abort the rest.
    """
    lock_acquired, lock_key = acquire_task_lock("analytics_snapshots", ttl=3600)
    if not lock_acquired:
        logger.info("[GA_SNAPSHOT] Task already running, skipping (lock held)")
        return {"skipped": True, "reason": "lock_held"}

    try:
        from modules.models import Ecosystem
        from modules.providers.analytics import get_analytics_provider
        from modules.services.ga_analytics_snapshot_service import GaAnalyticsSnapshotService

        platform_provider = get_analytics_provider(self.db)
        if platform_provider is None:
            logger.info("[GA_SNAPSHOT] No analytics provider configured — skipping")
            return {"skipped": True, "reason": "no_analytics_provider"}

        service = GaAnalyticsSnapshotService(self.db)
        saved = 0
        failed = 0

        # Platform scope
        for window in SNAPSHOT_WINDOWS:
            try:
                if service.generate_and_save(platform_provider, scope="platform", window=window):
                    saved += 1
            except Exception as e:
                failed += 1
                logger.warning("[GA_SNAPSHOT] platform window=%s failed: %s", window, e)

        # Per active ecosystem (model A: same property, filtered by the ecosystem dimension)
        ecosystems = self.db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712
        for eco in ecosystems:
            provider = get_analytics_provider(self.db, eco.id)
            if provider is None:
                continue
            for window in SNAPSHOT_WINDOWS:
                try:
                    if service.generate_and_save(
                        provider,
                        scope="ecosystem",
                        window=window,
                        ecosystem_id=eco.id,
                        ecosystem_slug=eco.slug,
                    ):
                        saved += 1
                except Exception as e:
                    failed += 1
                    logger.warning("[GA_SNAPSHOT] eco=%s window=%s failed: %s", eco.slug, window, e)

        return {
            "success": True,
            "snapshots_saved": saved,
            "failed": failed,
            "ecosystems": len(ecosystems),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        logger.error("[GA_SNAPSHOT] refresh failed: %s", e)
        logger.exception("Full traceback:")
        raise self.retry(exc=e)
    finally:
        release_task_lock(lock_key)


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.analytics_snapshot_tasks.cleanup_analytics_snapshots",
    max_retries=1,
    soft_time_limit=120,
    time_limit=180,
)
def cleanup_analytics_snapshots(self, keep_last_n: int = 30) -> Dict[str, Any]:
    """Prune old analytics snapshots, keeping the most recent N per
    (scope, ecosystem_id, window). Mirrors cleanup_dashboard_snapshots."""
    try:
        from modules.services.ga_analytics_snapshot_service import GaAnalyticsSnapshotService

        service = GaAnalyticsSnapshotService(self.db)
        deleted = service.cleanup_old_snapshots(keep_last_n=keep_last_n)
        logger.info("[GA_SNAPSHOT] cleanup deleted %s rows", deleted)
        return {"success": True, "deleted": deleted, "keep_last_n": keep_last_n}
    except Exception as e:
        logger.error("[GA_SNAPSHOT] cleanup failed: %s", e)
        logger.exception("Full traceback:")
        raise self.retry(exc=e)
