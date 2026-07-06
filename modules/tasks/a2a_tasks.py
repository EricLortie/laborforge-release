"""
A2A Protocol Tasks

Celery tasks for A2A protocol operations including:
- Agent Card cache invalidation
- Scheduled cache refresh
"""

import logging
from typing import Optional

from celery import shared_task

logger = logging.getLogger(__name__)

# Cache configuration
A2A_AGENT_CARD_CACHE_KEY = "a2a:agent_card"
A2A_AGENT_CARD_TTL = 300  # 5 minutes


@shared_task(name="tasks.a2a.invalidate_agent_card_cache")
def invalidate_agent_card_cache(ecosystem_id: Optional[int] = None):
    """
    Invalidate the A2A Agent Card cache.

    Called when:
    - An agent is created, updated, or deleted
    - Agent visibility settings change
    - Ecosystem A2A settings change

    Args:
        ecosystem_id: Optional ecosystem ID that changed. If None, invalidates all.
    """
    try:
        from modules.cache_manager import RedisCacheManager

        cache = RedisCacheManager()

        if ecosystem_id:
            # Invalidate specific ecosystem cache
            pattern = cache.build_key("a2a", f"eco:{ecosystem_id}", "*")
            deleted = _delete_keys_by_pattern(cache, pattern)
            logger.info(f"[A2A] Invalidated {deleted} cache keys for ecosystem {ecosystem_id}")

        # Always invalidate the main Agent Card cache
        main_key = cache.build_key(A2A_AGENT_CARD_CACHE_KEY)
        cache.redis_client.delete(main_key)

        # Also invalidate skills cache
        skills_pattern = cache.build_key("a2a", "skills", "*")
        deleted = _delete_keys_by_pattern(cache, skills_pattern)

        logger.info(f"[A2A] Agent Card cache invalidated (ecosystem_id={ecosystem_id})")

        return {"status": "success", "ecosystem_id": ecosystem_id}

    except Exception as e:
        logger.warning(f"[A2A] Cache invalidation failed: {e}")
        return {"status": "error", "error": str(e)}


@shared_task(name="tasks.a2a.refresh_agent_card_cache")
def refresh_agent_card_cache():
    """
    Refresh the A2A Agent Card cache proactively.

    Scheduled task to ensure cache is warm for requests.
    Runs every 5 minutes.
    """
    try:
        from modules.database import SessionLocal
        from modules.protocols.a2a.generator import A2ACardGenerator
        from modules.cache_manager import RedisCacheManager
        from modules.models import Ecosystem
        from modules.constants import ADMIN_ECOSYSTEM_ID
        import json
        import os

        db = SessionLocal()
        cache = RedisCacheManager()

        try:
            # Boot-time race guard: PlatformInstanceService.ensure_instance_identity()
            # (called inside A2ACardGenerator) raises ValueError when the admin
            # ecosystem doesn't yet exist. Celery beat fires this task on a 5-minute
            # cadence and can hit it before the seeder has run; that produces a
            # noisy `logger.exception` traceback with "Admin ecosystem (id=1) not
            # found" once per startup. Detect that case up front and skip with an
            # info-level log instead — the next scheduled tick will succeed once
            # the seeder has created admin ecosystem.
            admin = db.query(Ecosystem).filter(
                Ecosystem.id == ADMIN_ECOSYSTEM_ID
            ).first()
            if not admin:
                logger.info(
                    "[A2A] Agent Card cache refresh skipped: admin ecosystem "
                    "(id=%d) not yet seeded; next scheduled tick will retry.",
                    ADMIN_ECOSYSTEM_ID,
                )
                return {"status": "skipped", "reason": "admin_ecosystem_not_seeded"}

            # Generate fresh Agent Card
            base_url = (
                os.getenv("LABORFORGE_PUBLIC_BASE_URL") or
                os.getenv("BASE_URL") or
                ""
            ).rstrip("/")

            generator = A2ACardGenerator(db, base_url)
            card = generator.generate_agent_card(sign=True)

            # Cache the card
            card_json = json.dumps(card.to_json(), default=str)
            main_key = cache.build_key(A2A_AGENT_CARD_CACHE_KEY)
            cache.redis_client.setex(main_key, A2A_AGENT_CARD_TTL, card_json)

            logger.info(f"[A2A] Agent Card cache refreshed ({len(card.skills)} skills)")

            return {
                "status": "success",
                "skills_count": len(card.skills),
                "cached_key": main_key,
            }

        finally:
            db.close()

    except Exception as e:
        logger.exception(f"[A2A] Agent Card cache refresh failed: {e}")
        return {"status": "error", "error": str(e)}


def _delete_keys_by_pattern(cache, pattern: str) -> int:
    """Delete all keys matching a pattern using SCAN."""
    deleted = 0
    try:
        cursor = 0
        while True:
            cursor, keys = cache.redis_client.scan(cursor, match=pattern, count=100)
            if keys:
                cache.redis_client.delete(*keys)
                deleted += len(keys)
            if cursor == 0:
                break
    except Exception as e:
        logger.warning(f"[A2A] Error deleting keys by pattern {pattern}: {e}")
    return deleted


def get_cached_agent_card() -> Optional[dict]:
    """
    Get the cached A2A Agent Card.

    Returns:
        Cached Agent Card dict, or None if not cached.
    """
    try:
        from modules.cache_manager import RedisCacheManager
        import json

        cache = RedisCacheManager()
        main_key = cache.build_key(A2A_AGENT_CARD_CACHE_KEY)

        cached = cache.redis_client.get(main_key)
        if cached:
            return json.loads(cached)
        return None

    except Exception as e:
        logger.debug(f"[A2A] Cache read failed: {e}")
        return None


def cache_agent_card(card_dict: dict, ttl: int = A2A_AGENT_CARD_TTL):
    """
    Cache an A2A Agent Card.

    Args:
        card_dict: The Agent Card as a dictionary
        ttl: Time-to-live in seconds (default 5 minutes)
    """
    try:
        from modules.cache_manager import RedisCacheManager
        import json

        cache = RedisCacheManager()
        main_key = cache.build_key(A2A_AGENT_CARD_CACHE_KEY)

        card_json = json.dumps(card_dict, default=str)
        cache.redis_client.setex(main_key, ttl, card_json)

    except Exception as e:
        logger.debug(f"[A2A] Cache write failed: {e}")
