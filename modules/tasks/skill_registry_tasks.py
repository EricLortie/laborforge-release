"""
Skill Registry Background Tasks

Celery tasks for syncing skills with external registries
and maintaining registry health.

Note: These tasks check for enabled registries before executing.
If no external registries are configured, they skip execution.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


def has_enabled_registries(db) -> bool:
    """Check if any external skill registries are enabled."""
    from modules.models import SkillRegistry
    return db.query(SkillRegistry).filter(SkillRegistry.is_enabled == True).count() > 0  # noqa: E712


def has_imported_skills_with_sync(db) -> bool:
    """Check if any imported skills have sync policies configured."""
    from modules.models import Skill
    return db.query(Skill).filter(
        Skill.source_registry.isnot(None),
        Skill.sync_policy.in_(["daily", "on_access"]),
        Skill.is_active == True,  # noqa: E712
    ).count() > 0


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.skill_registry_tasks.sync_daily_skills",
    max_retries=2,
    soft_time_limit=540,  # 9 minutes
    time_limit=600,  # 10 minutes
)
def sync_daily_skills(self) -> Dict[str, Any]:
    """
    Sync skills with sync_policy='daily' from external registries.

    Runs daily at 3:30 AM via Celery Beat.
    Iterates all ecosystems and syncs imported skills that have
    sync_policy='daily'.

    LLM Priority: LOW (via 'low_priority' queue)
    - Registry sync is non-interactive background work
    - Should not interfere with user operations

    Returns:
        Dict with sync statistics
    """
    # Skip if no imported skills with sync policies exist
    if not has_imported_skills_with_sync(self.db):
        logger.debug("[SKILL_REGISTRY] No imported skills with sync policy, skipping daily sync")
        return {"status": "skipped", "reason": "No imported skills with sync policy configured"}

    with celery_llm_priority_context("low_priority"):
        try:
            logger.info("[SKILL_REGISTRY] Starting daily skill sync task")

            from modules.models import Ecosystem, Skill
            from modules.services.external_skill_service import ExternalSkillService

            # Get all active ecosystems
            ecosystems = (
                self.db.query(Ecosystem)
                .filter(Ecosystem.is_active == True)  # noqa: E712
                .all()
            )

            total_stats = {
                "ecosystems_processed": 0,
                "skills_checked": 0,
                "skills_updated": 0,
                "skills_failed": 0,
                "errors": [],
            }

            for ecosystem in ecosystems:
                try:
                    # Get skills with daily sync policy
                    skills = (
                        self.db.query(Skill)
                        .filter(
                            Skill.ecosystem_id == ecosystem.id,
                            Skill.source_registry.isnot(None),
                            Skill.sync_policy == "daily",
                            Skill.is_active == True,  # noqa: E712
                        )
                        .all()
                    )

                    if not skills:
                        continue

                    logger.info(
                        f"[SKILL_REGISTRY] Ecosystem {ecosystem.id}: "
                        f"Found {len(skills)} skills with daily sync"
                    )

                    total_stats["ecosystems_processed"] += 1

                    # Create service instance
                    service = ExternalSkillService(self.db, ecosystem.id)

                    for skill in skills:
                        total_stats["skills_checked"] += 1
                        try:
                            result = asyncio.run(service.sync_skill(skill.id))

                            if result.success:
                                if result.was_updated:
                                    total_stats["skills_updated"] += 1
                                    logger.info(
                                        f"[SKILL_REGISTRY] Synced skill '{skill.slug}': "
                                        f"v{result.previous_version} -> v{result.new_version}"
                                    )
                            else:
                                total_stats["skills_failed"] += 1
                                if result.error:
                                    total_stats["errors"].append(
                                        f"Skill {skill.id}: {result.error}"
                                    )

                        except Exception as e:
                            total_stats["skills_failed"] += 1
                            total_stats["errors"].append(f"Skill {skill.id}: {str(e)}")
                            logger.warning(
                                f"[SKILL_REGISTRY] Failed to sync skill {skill.id}: {e}"
                            )

                except Exception as e:
                    logger.error(
                        f"[SKILL_REGISTRY] Error processing ecosystem {ecosystem.id}: {e}"
                    )
                    total_stats["errors"].append(f"Ecosystem {ecosystem.id}: {str(e)}")

            logger.info(
                f"[SKILL_REGISTRY] Daily sync completed: "
                f"ecosystems={total_stats['ecosystems_processed']}, "
                f"checked={total_stats['skills_checked']}, "
                f"updated={total_stats['skills_updated']}, "
                f"failed={total_stats['skills_failed']}"
            )

            return {
                "success": total_stats["skills_failed"] == 0,
                **total_stats,
            }

        except Exception as e:
            logger.error(f"[SKILL_REGISTRY] Daily sync task failed: {e}")
            logger.exception("Full traceback:")
            raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.skill_registry_tasks.check_registry_health",
    max_retries=1,
    soft_time_limit=120,  # 2 minutes
    time_limit=180,  # 3 minutes
)
def check_registry_health(self) -> Dict[str, Any]:
    """
    Check health of all enabled skill registries.

    Runs hourly at :45 via Celery Beat.
    Updates health_status and last_health_check for each registry.

    Returns:
        Dict with health check results
    """
    # Skip if no registries are enabled
    if not has_enabled_registries(self.db):
        logger.debug("[SKILL_REGISTRY] No enabled registries, skipping health check")
        return {"status": "skipped", "reason": "No external registries enabled"}

    try:
        logger.info("[SKILL_REGISTRY] Starting registry health check task")

        from modules.models import SkillRegistry
        from modules.registries import SkillRegistryFactory

        # Get all enabled registries
        registries = (
            self.db.query(SkillRegistry)
            .filter(SkillRegistry.is_enabled == True)  # noqa: E712
            .all()
        )

        results = {
            "checked": 0,
            "healthy": 0,
            "degraded": 0,
            "down": 0,
            "details": [],
        }

        for registry in registries:
            try:
                result = asyncio.run(
                    SkillRegistryFactory.check_health(
                        registry.slug, self.db, ecosystem_id=None
                    )
                )

                results["checked"] += 1

                if result.status.value == "healthy":
                    results["healthy"] += 1
                elif result.status.value == "degraded":
                    results["degraded"] += 1
                else:
                    results["down"] += 1

                results["details"].append(
                    {
                        "slug": registry.slug,
                        "status": result.status.value,
                        "latency_ms": result.latency_ms,
                        "error": result.error,
                    }
                )

                logger.info(
                    f"[SKILL_REGISTRY] Health check {registry.slug}: "
                    f"status={result.status.value}, latency={result.latency_ms}ms"
                )

            except Exception as e:
                logger.warning(
                    f"[SKILL_REGISTRY] Failed health check for {registry.slug}: {e}"
                )
                results["checked"] += 1
                results["down"] += 1
                results["details"].append(
                    {
                        "slug": registry.slug,
                        "status": "error",
                        "error": str(e),
                    }
                )

        logger.info(
            f"[SKILL_REGISTRY] Health check completed: "
            f"checked={results['checked']}, "
            f"healthy={results['healthy']}, "
            f"degraded={results['degraded']}, "
            f"down={results['down']}"
        )

        return {"success": True, **results}

    except Exception as e:
        logger.error(f"[SKILL_REGISTRY] Health check task failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.skill_registry_tasks.refresh_registry_catalogs",
    max_retries=1,
    soft_time_limit=300,  # 5 minutes
    time_limit=360,  # 6 minutes
)
def refresh_registry_catalogs(self) -> Dict[str, Any]:
    """
    Clear registry caches to force fresh data on next access.

    Runs weekly on Sunday at 4:00 AM via Celery Beat.
    This ensures cached search results and skill previews are refreshed.

    Returns:
        Dict with refresh status
    """
    # Skip if no registries are enabled
    if not has_enabled_registries(self.db):
        logger.debug("[SKILL_REGISTRY] No enabled registries, skipping catalog refresh")
        return {"status": "skipped", "reason": "No external registries enabled"}

    try:
        logger.info("[SKILL_REGISTRY] Starting registry catalog refresh task")

        from modules.models import SkillRegistry
        from modules.registries import SkillRegistryFactory

        # Get all enabled registries
        registries = (
            self.db.query(SkillRegistry)
            .filter(SkillRegistry.is_enabled == True)  # noqa: E712
            .all()
        )

        results = {
            "registries_refreshed": 0,
            "caches_cleared": [],
        }

        for registry in registries:
            try:
                # Clear adapter cache
                SkillRegistryFactory.clear_cache(registry.slug)

                # Clear the RegistryCache for this registry
                cache = SkillRegistryFactory.get_cache(registry.slug)
                asyncio.run(cache.invalidate_all())

                results["registries_refreshed"] += 1
                results["caches_cleared"].append(registry.slug)

                logger.info(f"[SKILL_REGISTRY] Cleared cache for {registry.slug}")

            except Exception as e:
                logger.warning(
                    f"[SKILL_REGISTRY] Failed to refresh cache for {registry.slug}: {e}"
                )

        logger.info(
            f"[SKILL_REGISTRY] Catalog refresh completed: "
            f"registries={results['registries_refreshed']}"
        )

        return {"success": True, **results}

    except Exception as e:
        logger.error(f"[SKILL_REGISTRY] Catalog refresh task failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)
