"""
Credential Cache Preloader

Handles startup and lazy preloading of credentials into the three-tier cache.
Includes stampede prevention via distributed locking and warm markers.

Usage:
    # At startup (in runtime/api.py)
    from modules.services.credential_preloader import preload_active_ecosystems
    asyncio.create_task(preload_active_ecosystems(delay_seconds=10))

    # For lazy preloading of specific ecosystem
    from modules.services.credential_preloader import ensure_ecosystem_warm
    await ensure_ecosystem_warm(ecosystem_id=5)
"""

import os
import asyncio
import logging
from typing import List, Optional, Set
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Configuration
DEFAULT_PRELOAD_DELAY = 10  # seconds after startup
DEFAULT_PRELOAD_BATCH_SIZE = 5  # concurrent ecosystem preloads
DEFAULT_PRELOAD_TIMEOUT = 30  # max seconds per ecosystem


async def preload_active_ecosystems(
    delay_seconds: int = DEFAULT_PRELOAD_DELAY,
    batch_size: int = DEFAULT_PRELOAD_BATCH_SIZE,
    timeout_seconds: int = DEFAULT_PRELOAD_TIMEOUT,
) -> dict:
    """
    Preload credentials for all active ecosystems into cache.

    This should be called during API startup to warm the credential cache.
    It delays briefly to allow database connections to stabilize, then
    loads credentials for each active ecosystem.

    Args:
        delay_seconds: Seconds to wait before starting preload
        batch_size: Number of ecosystems to preload concurrently
        timeout_seconds: Max seconds to wait per ecosystem

    Returns:
        Summary dict with counts and timing
    """
    # Check if preloading is enabled
    if os.getenv("CREDENTIAL_CACHE_PRELOAD", "true").lower() != "true":
        logger.info("Credential cache preloading disabled via CREDENTIAL_CACHE_PRELOAD")
        return {"status": "disabled"}

    # Check if caching is enabled at all
    if os.getenv("CREDENTIAL_CACHE_ENABLED", "true").lower() != "true":
        logger.info("Credential cache disabled, skipping preload")
        return {"status": "cache_disabled"}

    # Delay to allow system to stabilize
    if delay_seconds > 0:
        logger.info(f"Credential preload scheduled in {delay_seconds}s")
        await asyncio.sleep(delay_seconds)

    start_time = datetime.now(timezone.utc)
    result = {
        "status": "started",
        "started_at": start_time.isoformat(),
        "ecosystems_loaded": 0,
        "total_credentials": 0,
        "errors": [],
    }

    try:
        # Get list of active ecosystems
        ecosystem_ids = await _get_active_ecosystem_ids()

        if not ecosystem_ids:
            result["status"] = "no_ecosystems"
            logger.info("No active ecosystems found for credential preload")
            return result

        logger.info(f"Starting credential preload for {len(ecosystem_ids)} ecosystems")

        # Preload in batches
        from modules.services.credential_cache_manager import get_credential_cache_manager
        cache_manager = get_credential_cache_manager()

        # Process in batches
        for i in range(0, len(ecosystem_ids), batch_size):
            batch = ecosystem_ids[i:i + batch_size]

            # Create tasks for batch
            tasks = [
                _preload_ecosystem_with_timeout(
                    cache_manager, eco_id, timeout_seconds
                )
                for eco_id in batch
            ]

            # Execute batch
            batch_results = await asyncio.gather(*tasks, return_exceptions=True)

            # Process results
            for eco_id, batch_result in zip(batch, batch_results):
                if isinstance(batch_result, Exception):
                    result["errors"].append({
                        "ecosystem_id": eco_id,
                        "error": str(batch_result)
                    })
                elif batch_result > 0:
                    result["ecosystems_loaded"] += 1
                    result["total_credentials"] += batch_result

        # Calculate duration
        end_time = datetime.now(timezone.utc)
        duration = (end_time - start_time).total_seconds()

        result["status"] = "completed"
        result["completed_at"] = end_time.isoformat()
        result["duration_seconds"] = round(duration, 2)

        logger.info(
            f"Credential preload completed: {result['ecosystems_loaded']} ecosystems, "
            f"{result['total_credentials']} credentials in {duration:.2f}s"
        )

        return result

    except Exception as e:
        result["status"] = "error"
        result["error"] = str(e)
        logger.error(f"Credential preload failed: {e}")
        return result


async def _preload_ecosystem_with_timeout(
    cache_manager,
    ecosystem_id: int,
    timeout: int
) -> int:
    """Preload a single ecosystem with timeout."""
    try:
        # Run sync preload in thread pool
        loop = asyncio.get_event_loop()
        return await asyncio.wait_for(
            loop.run_in_executor(
                None,
                cache_manager.preload_ecosystem,
                ecosystem_id
            ),
            timeout=timeout
        )
    except asyncio.TimeoutError:
        logger.warning(f"Preload timeout for ecosystem {ecosystem_id}")
        return 0
    except Exception as e:
        logger.warning(f"Preload failed for ecosystem {ecosystem_id}: {e}")
        raise


async def _get_active_ecosystem_ids() -> List[int]:
    """Get IDs of all active ecosystems."""
    try:
        from modules.database import SessionLocal
        from modules.models import Ecosystem

        db = SessionLocal()
        try:
            ecosystems = db.query(Ecosystem.id).filter(
                Ecosystem.is_active == True  # noqa: E712
            ).order_by(
                # Prioritize platform ecosystems (admin first)
                Ecosystem.is_platform.desc(),
                Ecosystem.id.asc()
            ).all()

            return [eco.id for eco in ecosystems]
        finally:
            db.close()
    except Exception as e:
        # Cold start: the `ecosystems` table can be missing if the
        # preloader fires before Alembic completes `upgrade head`. Demote
        # that specific case to INFO; non-schema failures keep ERROR.
        # See database_health.is_undefined_table_error.
        from modules.database_health import is_undefined_table_error
        if is_undefined_table_error(e):
            logger.info(
                "credential_preloader: active-ecosystem lookup skipped — "
                "schema not ready yet (ecosystems table missing). Will succeed "
                "after `alembic upgrade head` completes.",
            )
        else:
            logger.error(f"Failed to get active ecosystem IDs: {e}")
        return []


async def ensure_ecosystem_warm(
    ecosystem_id: int,
    force: bool = False
) -> int:
    """
    Ensure an ecosystem's credentials are cached (lazy preload).

    This can be called before operations that need credentials
    to ensure the cache is warm.

    Args:
        ecosystem_id: Ecosystem to warm
        force: Skip warm check and force reload

    Returns:
        Number of credentials loaded (0 if already warm)
    """
    try:
        from modules.services.credential_cache_manager import get_credential_cache_manager
        cache_manager = get_credential_cache_manager()

        # Run sync preload in thread pool
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            lambda: cache_manager.preload_ecosystem(ecosystem_id, force=force)
        )
    except Exception as e:
        logger.warning(f"Failed to warm ecosystem {ecosystem_id}: {e}")
        return 0


def preload_ecosystem_sync(ecosystem_id: int, force: bool = False) -> int:
    """
    Synchronous version of ecosystem preload.

    Use this in contexts where async is not available.

    Args:
        ecosystem_id: Ecosystem to warm
        force: Skip warm check and force reload

    Returns:
        Number of credentials loaded
    """
    try:
        from modules.services.credential_cache_manager import get_credential_cache_manager
        cache_manager = get_credential_cache_manager()
        return cache_manager.preload_ecosystem(ecosystem_id, force=force)
    except Exception as e:
        logger.warning(f"Failed to preload ecosystem {ecosystem_id}: {e}")
        return 0


def invalidate_ecosystem_credentials(ecosystem_id: int) -> int:
    """
    Invalidate all cached credentials for an ecosystem.

    Call this after bulk credential updates or ecosystem reset.

    Args:
        ecosystem_id: Ecosystem to invalidate

    Returns:
        Number of entries invalidated
    """
    try:
        from modules.services.credential_cache_manager import get_credential_cache_manager
        cache_manager = get_credential_cache_manager()
        return cache_manager.invalidate_ecosystem(ecosystem_id)
    except Exception as e:
        logger.warning(f"Failed to invalidate ecosystem {ecosystem_id}: {e}")
        return 0


def invalidate_credential(ecosystem_id: int, key: str) -> None:
    """
    Invalidate a single cached credential.

    Call this after updating a credential.

    Args:
        ecosystem_id: Ecosystem containing the credential
        key: Secret key to invalidate
    """
    try:
        from modules.services.credential_cache_manager import get_credential_cache_manager
        cache_manager = get_credential_cache_manager()
        cache_manager.invalidate_credential(ecosystem_id, key)
    except Exception as e:
        logger.warning(f"Failed to invalidate credential {key}: {e}")


def start_cache_invalidation_subscriber() -> None:
    """
    Start the pub/sub subscriber for cache invalidation.

    Call this during startup to enable cross-container cache invalidation.
    """
    try:
        from modules.services.credential_cache_manager import get_credential_cache_manager
        cache_manager = get_credential_cache_manager()
        cache_manager.start_invalidation_subscriber()
    except Exception as e:
        logger.warning(f"Failed to start invalidation subscriber: {e}")


def get_cache_health() -> dict:
    """
    Get health status of the credential cache.

    Returns:
        Health check result dict
    """
    try:
        from modules.services.credential_cache_manager import get_credential_cache_manager
        cache_manager = get_credential_cache_manager()
        return cache_manager.health_check()
    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


def get_cache_stats() -> dict:
    """
    Get cache statistics.

    Returns:
        Statistics dict with hit rates, counts, etc.
    """
    try:
        from modules.services.credential_cache_manager import get_credential_cache_manager
        cache_manager = get_credential_cache_manager()
        return cache_manager.get_stats()
    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
        }
