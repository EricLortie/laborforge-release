"""
System Readiness Service - Gates tasks until the system is fully operational.

This service provides a centralized way for background tasks, scheduled jobs,
and startup hooks to check if the system is ready for execution.

Key Checks:
- Database connectivity
- LLM provider config per ecosystem (is_ecosystem_ready) and coarse system bar (is_system_ready)

Usage:
    from modules.services.system_readiness_service import (
        is_system_ready,
        is_ecosystem_ready,
        evaluate_onboarding_readiness,
        wait_for_system_ready,
        wait_for_ecosystem_ready,
    )

    # Quick check
    if is_system_ready():
        # System is ready, proceed with task
        pass

    # Check specific ecosystem
    if is_ecosystem_ready(ecosystem_id=1):
        # Ecosystem has working provider config
        pass

    # Blocking wait with timeout (for startup tasks)
    await wait_for_system_ready(timeout_seconds=60)
"""

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

# Cache for readiness state to avoid repeated DB queries
_readiness_cache: Dict[str, Tuple[bool, datetime]] = {}
# Positive results (ready) can be cached a bit longer; negative results expire
# quickly so seed/import races and post-credential import recover without
# waiting a full “long” TTL.
_POSITIVE_CACHE_TTL_SECONDS = 30
_NEGATIVE_CACHE_TTL_SECONDS = 8


def _is_cache_valid(key: str) -> bool:
    """Check if cached readiness value is still valid."""
    if key not in _readiness_cache:
        return False
    value, cached_at = _readiness_cache[key]
    age = (datetime.now(timezone.utc) - cached_at).total_seconds()
    ttl = _NEGATIVE_CACHE_TTL_SECONDS if value is False else _POSITIVE_CACHE_TTL_SECONDS
    return age < ttl


def _get_cached(key: str) -> Optional[bool]:
    """Get cached readiness value if valid."""
    if _is_cache_valid(key):
        return _readiness_cache[key][0]
    return None


def _set_cached(key: str, value: bool) -> None:
    """Cache readiness value."""
    _readiness_cache[key] = (value, datetime.now(timezone.utc))


def clear_readiness_cache() -> None:
    """Clear all cached readiness values (useful after config changes)."""
    global _readiness_cache
    _readiness_cache = {}


def is_database_ready() -> bool:
    """Check if the database is accessible."""
    try:
        from modules.database import SessionLocal
        from sqlalchemy import text
        db = SessionLocal()
        try:
            # Simple query to verify connectivity
            db.execute(text("SELECT 1"))
            return True
        finally:
            db.close()
    except Exception as e:
        logger.debug(f"Database not ready: {e}")
        return False


def is_provider_configured(ecosystem_id: int) -> Tuple[bool, str]:
    """
    Check if an ecosystem has at least one working LLM provider configured.

    Returns:
        Tuple of (is_configured, reason)
    """
    cache_key = f"provider_config_{ecosystem_id}"
    cached = _get_cached(cache_key)
    if cached is not None:
        return cached, "cached"

    try:
        from modules.database import SessionLocal
        from modules.cascading_config import CascadingConfigManager

        db = SessionLocal()
        try:
            config_mgr = CascadingConfigManager(db)

            # Try to get any working provider config
            # Check common providers in priority order
            providers_to_check = ["openrouter", "anthropic", "openai", "google", "ollama"]

            for provider in providers_to_check:
                try:
                    config = config_mgr.get_provider_config(ecosystem_id, provider)
                    if config:
                        # Check if it's a real config (has api_key that's not a placeholder)
                        api_key = config.get("api_key", "")
                        if api_key and api_key not in ("placeholder", "your-api-key-here", ""):
                            _set_cached(cache_key, True)
                            return True, f"Provider {provider} configured"
                except Exception:
                    continue

            # Try fallback to admin ecosystem if this isn't admin
            if ecosystem_id != 1:
                for provider in providers_to_check:
                    try:
                        config = config_mgr.get_provider_config(1, provider)
                        if config:
                            api_key = config.get("api_key", "")
                            if api_key and api_key not in ("placeholder", "your-api-key-here", ""):
                                _set_cached(cache_key, True)
                                return True, f"Provider {provider} configured (via admin fallback)"
                    except Exception:
                        continue

            _set_cached(cache_key, False)
            return False, "No valid provider configuration found"

        finally:
            db.close()

    except Exception as e:
        logger.warning(f"Error checking provider config for ecosystem {ecosystem_id}: {e}")
        return False, str(e)


def is_ecosystem_ready(ecosystem_id: int) -> bool:
    """
    Check if a specific ecosystem is ready for agent execution.

    Checks:
    - Provider is configured with valid credentials
    """
    is_ready, reason = is_provider_configured(ecosystem_id)
    if not is_ready:
        logger.debug(f"Ecosystem {ecosystem_id} not ready: {reason}")
    return is_ready


# Robopsychologist and admin-spine stages run against ecosystem_id=1 in onboarding.
ONBOARDING_ADMIN_ECOSYSTEM_ID: int = 1


def evaluate_onboarding_readiness(ecosystem_id: int) -> Tuple[bool, str]:
    """
    Prerequisite for agent onboarding: LLM path for the subject ecosystem and for admin.

    Matches the gates in initiate_agent_onboarding (tenant + admin for Robopsychologist).
    Returns (True, "ok") or (False, "subject") or (False, "admin").
    """
    if not is_ecosystem_ready(ecosystem_id):
        return False, "subject"
    if not is_ecosystem_ready(ONBOARDING_ADMIN_ECOSYSTEM_ID):
        return False, "admin"
    return True, "ok"


def is_onboarding_stack_ready(ecosystem_id: int) -> bool:
    """True if both subject and admin ecosystems pass is_ecosystem_ready (onboarding can run)."""
    return evaluate_onboarding_readiness(ecosystem_id)[0]


def is_system_ready(require_all_ecosystems: bool = False) -> bool:
    """
    Check if the system is ready for background task execution.

    Args:
        require_all_ecosystems: If True, all ecosystems must be ready.
                               If False (default), at least one must be ready.

    Returns:
        True if system is ready for task execution
    """
    cache_key = f"system_ready_{require_all_ecosystems}"
    cached = _get_cached(cache_key)
    if cached is not None:
        return cached

    # First check database
    if not is_database_ready():
        _set_cached(cache_key, False)
        return False

    try:
        from modules.database import SessionLocal
        from modules.models import Ecosystem

        db = SessionLocal()
        try:
            # Get active ecosystems
            ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

            if not ecosystems:
                logger.warning("No active ecosystems found")
                _set_cached(cache_key, False)
                return False

            ready_count = 0
            for eco in ecosystems:
                if is_ecosystem_ready(eco.id):
                    ready_count += 1

            if require_all_ecosystems:
                result = ready_count == len(ecosystems)
            else:
                result = ready_count > 0

            if not result:
                logger.debug(
                    f"System not ready: {ready_count}/{len(ecosystems)} ecosystems have providers"
                )

            _set_cached(cache_key, result)
            return result

        finally:
            db.close()

    except Exception as e:
        logger.warning(f"Error checking system readiness: {e}")
        _set_cached(cache_key, False)
        return False


async def wait_for_system_ready(
    timeout_seconds: float = 60,
    check_interval_seconds: float = 5,
    require_all_ecosystems: bool = False,
) -> bool:
    """
    Wait for the system to become ready, with timeout.

    Args:
        timeout_seconds: Maximum time to wait
        check_interval_seconds: Time between readiness checks
        require_all_ecosystems: If True, wait for all ecosystems to be ready

    Returns:
        True if system became ready, False if timeout
    """
    start_time = datetime.now(timezone.utc)

    while True:
        # Clear cache to get fresh check
        clear_readiness_cache()

        if is_system_ready(require_all_ecosystems):
            elapsed = (datetime.now(timezone.utc) - start_time).total_seconds()
            logger.info(f"System ready after {elapsed:.1f}s")
            return True

        elapsed = (datetime.now(timezone.utc) - start_time).total_seconds()
        if elapsed >= timeout_seconds:
            logger.warning(f"Timeout waiting for system readiness after {timeout_seconds}s")
            return False

        logger.debug(f"System not ready, waiting {check_interval_seconds}s...")
        await asyncio.sleep(check_interval_seconds)


async def wait_for_ecosystem_ready(
    ecosystem_id: int,
    timeout_seconds: float = 120,
    check_interval_seconds: float = 5,
) -> bool:
    """
    Wait until a specific ecosystem can use an LLM (or times out).

    Used at startup for onboarding recovery: admin (ecosystem 1) must be ready before
    re-queuing onboarding, without conflating that with is_system_ready (any tenant).
    """
    start_time = datetime.now(timezone.utc)

    while True:
        clear_readiness_cache()
        if is_ecosystem_ready(ecosystem_id):
            elapsed = (datetime.now(timezone.utc) - start_time).total_seconds()
            logger.info(
                "Ecosystem %s ready after %.1fs",
                ecosystem_id,
                elapsed,
            )
            return True

        elapsed = (datetime.now(timezone.utc) - start_time).total_seconds()
        if elapsed >= timeout_seconds:
            logger.warning(
                "Timeout waiting for ecosystem %s readiness after %ss",
                ecosystem_id,
                timeout_seconds,
            )
            return False

        logger.debug(
            "Ecosystem %s not ready, waiting %ss...",
            ecosystem_id,
            check_interval_seconds,
        )
        await asyncio.sleep(check_interval_seconds)


def get_system_readiness_report() -> Dict[str, Any]:
    """
    Get a detailed report of system readiness status.

    Useful for debugging and admin dashboards.
    """
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "database": is_database_ready(),
        "ecosystems": {},
        "overall_ready": False,
    }

    try:
        from modules.database import SessionLocal
        from modules.models import Ecosystem

        db = SessionLocal()
        try:
            ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

            for eco in ecosystems:
                is_ready, reason = is_provider_configured(eco.id)
                report["ecosystems"][eco.slug] = {
                    "id": eco.id,
                    "ready": is_ready,
                    "reason": reason,
                }

            report["overall_ready"] = is_system_ready()

        finally:
            db.close()

    except Exception as e:
        report["error"] = str(e)

    return report
