"""
Seeding Gate for LaborForge

Provides a mechanism to block scheduled task execution while database seeding
is in progress. This prevents race conditions where Celery Beat tries to execute
tasks before agents are fully configured.

Usage:
    # At start of seeding:
    from modules.seeding_gate import set_seeding_in_progress
    set_seeding_in_progress(True)

    # At end of seeding:
    set_seeding_in_progress(False)

    # In task execution:
    from modules.seeding_gate import is_seeding_in_progress
    if is_seeding_in_progress():
        return {"skipped": True, "reason": "seeding_in_progress"}
"""

import os
from modules.redis_url import resolve_redis_url
import logging
from typing import Dict, Optional
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Redis key for the seeding gate
SEEDING_GATE_KEY = "laborforge:seeding:in_progress"
SEEDING_GATE_TIMESTAMP_KEY = "laborforge:seeding:started_at"
SEEDING_COMPLETED_KEY = "laborforge:seeding:completed_at"

# Last-resort fallbacks for seeding gate bounds. Authoritative values live
# in cascading_config under `seeding_gate.{max_duration_seconds,
# warmup_seconds}` (admin ecosystem); resolved lazily on first access.
_DEFAULT_SEEDING_GATE_MAX_DURATION_SECONDS = 1800  # 30 minutes
_DEFAULT_WARMUP_PERIOD_SECONDS = 300  # 5 minutes


def _seeding_gate_tuning() -> Dict[str, int]:
    """Process-cached resolver for the seeding_gate config group.

    Delegates to ``modules.runtime_tuning.cached_admin_runtime_config`` so
    the cache + DB-session lifecycle is shared across all admin-scoped
    runtime resolvers.
    """
    from modules.runtime_tuning import cached_admin_runtime_config

    return cached_admin_runtime_config(
        "seeding_gate",
        default={
            "max_duration_seconds": _DEFAULT_SEEDING_GATE_MAX_DURATION_SECONDS,
            "warmup_seconds": _DEFAULT_WARMUP_PERIOD_SECONDS,
        },
    )


def _seeding_gate_max_duration_seconds() -> int:
    return int(_seeding_gate_tuning().get("max_duration_seconds", _DEFAULT_SEEDING_GATE_MAX_DURATION_SECONDS))


def _seeding_gate_warmup_seconds() -> int:
    return int(_seeding_gate_tuning().get("warmup_seconds", _DEFAULT_WARMUP_PERIOD_SECONDS))


# Backwards-compatible aliases for callers that still import the constants.
SEEDING_GATE_MAX_DURATION_SECONDS = _DEFAULT_SEEDING_GATE_MAX_DURATION_SECONDS
WARMUP_PERIOD_SECONDS = _DEFAULT_WARMUP_PERIOD_SECONDS


def _sync_platform_seed_load_state(in_progress: bool, *, completed_at: Optional[datetime] = None) -> None:
    """Best-effort sync of the persisted platform load-state."""
    try:
        from modules.database import SessionLocal
        from modules.services.load_state_service import LoadStateService

        db = SessionLocal()
        try:
            service = LoadStateService(db)
            if in_progress:
                service.start_load_state(
                    scope="platform",
                    entity_id=None,
                    state_type="seed",
                    title="Platform seed in progress",
                    summary="Large seed/import work is running. Search, summaries, and autonomous maintenance may be delayed.",
                    status="running",
                    impact_level="soft",
                    capability_hints=["autonomy_deferred", "summarization_delayed", "search_partial"],
                    source="seeding_gate",
                )
            else:
                service.complete_load_state(
                    scope="platform",
                    entity_id=None,
                    state_type="seed",
                    summary="Seed completed. Background jobs are warming back up.",
                    ended_at=completed_at,
                )
        finally:
            db.close()
    except Exception as e:
        logger.debug("[SEEDING_GATE] Could not sync platform load state: %s", e)


def _get_redis_client():
    """Get Redis client, returning None if unavailable."""
    try:
        from modules.cache_manager import RedisCacheManager
        manager = RedisCacheManager()
        return manager._redis_client or manager._get_redis_client()
    except Exception as e:
        logger.debug(f"Could not get Redis client: {e}")
        return None


def _get_redis_client_direct():
    """Get Redis client directly for cases where cache_manager isn't available."""
    try:
        import redis
        redis_url = resolve_redis_url(default=None)
        if redis_url:
            return redis.from_url(redis_url)

        host = os.getenv("REDIS_HOST", "redis")
        port = int(os.getenv("REDIS_PORT", "6379"))
        db = int(os.getenv("REDIS_DB", "0"))
        return redis.Redis(host=host, port=port, db=db, decode_responses=True)
    except Exception as e:
        logger.debug(f"Could not create direct Redis client: {e}")
        return None


def set_seeding_in_progress(in_progress: bool) -> bool:
    """
    Set or clear the seeding-in-progress gate.

    Args:
        in_progress: True to block task execution, False to allow it

    Returns:
        True if the gate was set/cleared successfully, False otherwise
    """
    try:
        client = _get_redis_client_direct()
        if not client:
            logger.warning("[SEEDING_GATE] Redis not available, cannot set seeding gate")
            return False

        if in_progress:
            # Set the gate with the current timestamp
            timestamp = datetime.now(timezone.utc).isoformat()
            client.set(SEEDING_GATE_KEY, "1")
            client.set(SEEDING_GATE_TIMESTAMP_KEY, timestamp)
            client.delete(SEEDING_COMPLETED_KEY)  # Clear previous completion time
            _sync_platform_seed_load_state(True)
            logger.info(f"[SEEDING_GATE] Seeding gate ACTIVATED at {timestamp}")
        else:
            # Clear the gate and record completion time
            completed_dt = datetime.now(timezone.utc)
            completed_at = completed_dt.isoformat()
            client.delete(SEEDING_GATE_KEY)
            client.delete(SEEDING_GATE_TIMESTAMP_KEY)
            client.set(SEEDING_COMPLETED_KEY, completed_at)
            _sync_platform_seed_load_state(False, completed_at=completed_dt)
            logger.info(f"[SEEDING_GATE] Seeding gate DEACTIVATED at {completed_at} - task execution enabled")

        return True
    except Exception as e:
        logger.error(f"[SEEDING_GATE] Failed to set seeding gate: {e}")
        return False


def is_seeding_in_progress() -> bool:
    """
    Check if seeding is currently in progress.

    Returns:
        True if seeding is in progress and tasks should be skipped,
        False if tasks can execute normally
    """
    try:
        client = _get_redis_client_direct()
        if not client:
            # If Redis is unavailable, allow task execution
            # (better to run tasks than block indefinitely)
            return False

        gate_value = client.get(SEEDING_GATE_KEY)
        if not gate_value:
            return False

        # Check if gate has been active too long (auto-clear stale gates)
        timestamp_str = client.get(SEEDING_GATE_TIMESTAMP_KEY)
        if timestamp_str:
            try:
                started_at = datetime.fromisoformat(timestamp_str)
                now = datetime.now(timezone.utc)
                elapsed = (now - started_at).total_seconds()

                _max_duration = _seeding_gate_max_duration_seconds()
                if elapsed > _max_duration:
                    logger.warning(
                        f"[SEEDING_GATE] Gate has been active for {elapsed:.0f}s "
                        f"(max: {_max_duration}s) - auto-clearing stale gate"
                    )
                    set_seeding_in_progress(False)
                    return False
            except Exception as e:
                logger.debug(f"Could not parse gate timestamp: {e}")

        return True
    except Exception as e:
        logger.debug(f"[SEEDING_GATE] Error checking seeding gate: {e}")
        # On error, allow task execution
        return False


def get_seeding_gate_status() -> dict:
    """
    Get detailed status of the seeding gate.

    Returns:
        Dict with gate status details for diagnostics
    """
    try:
        client = _get_redis_client_direct()
        if not client:
            return {
                "available": False,
                "reason": "redis_unavailable",
                "in_progress": False,
            }

        gate_value = client.get(SEEDING_GATE_KEY)
        timestamp_str = client.get(SEEDING_GATE_TIMESTAMP_KEY)

        in_progress = bool(gate_value)
        started_at = None
        elapsed_seconds = None

        if timestamp_str:
            try:
                started_at = datetime.fromisoformat(timestamp_str)
                elapsed_seconds = (datetime.now(timezone.utc) - started_at).total_seconds()
            except Exception:
                pass

        return {
            "available": True,
            "in_progress": in_progress,
            "started_at": started_at.isoformat() if started_at else None,
            "elapsed_seconds": elapsed_seconds,
            "max_duration_seconds": _seeding_gate_max_duration_seconds(),
            "will_auto_clear": (
                bool(elapsed_seconds)
                and elapsed_seconds > _seeding_gate_max_duration_seconds()
            ),
        }
    except Exception as e:
        return {
            "available": False,
            "reason": str(e),
            "in_progress": False,
        }


def get_seeding_completed_at() -> Optional[datetime]:
    """
    Get the timestamp when seeding last completed.

    Returns:
        datetime if seeding has completed, None otherwise
    """
    try:
        client = _get_redis_client_direct()
        if not client:
            return None

        completed_str = client.get(SEEDING_COMPLETED_KEY)
        if completed_str:
            return datetime.fromisoformat(completed_str)
        return None
    except Exception as e:
        logger.debug(f"[SEEDING_GATE] Error getting completion time: {e}")
        return None


def is_in_warmup_period() -> bool:
    """
    Check if system is in post-seeding warmup period.

    During warmup, only essential system tasks should run.
    Regular scheduled tasks should wait.

    Returns:
        True if in warmup period, False otherwise
    """
    completed_at = get_seeding_completed_at()
    if not completed_at:
        return False

    # Ensure completed_at is timezone-aware
    if completed_at.tzinfo is None:
        completed_at = completed_at.replace(tzinfo=timezone.utc)

    warmup_ends = completed_at.timestamp() + _seeding_gate_warmup_seconds()
    now = datetime.now(timezone.utc).timestamp()

    return now < warmup_ends


def get_warmup_remaining_seconds() -> Optional[float]:
    """
    Get seconds remaining in warmup period.

    Returns:
        Seconds remaining, 0 if warmup complete, None if never seeded
    """
    completed_at = get_seeding_completed_at()
    if not completed_at:
        return None

    # Ensure completed_at is timezone-aware
    if completed_at.tzinfo is None:
        completed_at = completed_at.replace(tzinfo=timezone.utc)

    warmup_ends = completed_at.timestamp() + _seeding_gate_warmup_seconds()
    now = datetime.now(timezone.utc).timestamp()

    remaining = warmup_ends - now
    return max(0, remaining)


def wait_for_seeding_complete(timeout_seconds: int = 300, poll_interval: float = 2.0) -> bool:
    """
    Synchronously wait for seeding to complete.

    Args:
        timeout_seconds: Maximum time to wait (default 5 minutes)
        poll_interval: How often to check (default 2 seconds)

    Returns:
        True if seeding completed, False if timeout
    """
    import time

    elapsed = 0.0
    while elapsed < timeout_seconds:
        if not is_seeding_in_progress():
            logger.info(f"[SEEDING_GATE] Seeding completed after {elapsed:.1f}s wait")
            return True
        time.sleep(poll_interval)
        elapsed += poll_interval

    logger.warning(f"[SEEDING_GATE] Timeout waiting for seeding after {timeout_seconds}s")
    return False


async def wait_for_seeding_complete_async(timeout_seconds: int = 300, poll_interval: float = 2.0) -> bool:
    """
    Asynchronously wait for seeding to complete.

    Args:
        timeout_seconds: Maximum time to wait (default 5 minutes)
        poll_interval: How often to check (default 2 seconds)

    Returns:
        True if seeding completed, False if timeout
    """
    import asyncio

    elapsed = 0.0
    while elapsed < timeout_seconds:
        if not is_seeding_in_progress():
            logger.info(f"[SEEDING_GATE] Seeding completed after {elapsed:.1f}s wait")
            return True
        await asyncio.sleep(poll_interval)
        elapsed += poll_interval

    logger.warning(f"[SEEDING_GATE] Timeout waiting for seeding after {timeout_seconds}s")
    return False
