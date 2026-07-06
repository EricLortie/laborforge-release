"""
Cache Preheater (safe, DB-only)

This module provides conservative cache preheating that:
- Does NOT call external providers (no model listing, no network)
- Uses Redis locks + warm markers to avoid stampedes across workers
- Is safe to trigger opportunistically from API endpoints
"""

from __future__ import annotations

import logging
import os
from typing import Optional

from modules.cache_manager import cache_manager
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


def _enabled() -> bool:
    return str(os.getenv("CACHE_PREHEAT_ENABLED", "true")).strip().lower() == "true"


def _k_warm_marker(ecosystem_id: int) -> str:
    return cache_manager.build_key("warm", "v1", "eco", str(ecosystem_id), "settings")


def _k_warm_lock(ecosystem_id: int) -> str:
    return cache_manager.build_key("warm_lock", "v1", "eco", str(ecosystem_id), "settings")


def preheat_settings_caches(ecosystem_id: int, *, marker_ttl_seconds: int = 900) -> bool:
    """
    Preheat the most common Settings caches for an ecosystem.

    Safe scope:
    - /settings/providers (providers list)
    - /settings/providers/{provider}/full-config (provider full config, DB-only)

    Returns True if a warmup ran, False if skipped (disabled, locked, or already warm).
    """
    if not _enabled():
        return False

    # Redis may be unavailable; in that case, skip silently.
    if cache_manager.redis_client is None:
        return False

    marker_key = _k_warm_marker(ecosystem_id)
    try:
        if cache_manager.redis_client.get(marker_key):
            return False
    except Exception:
        # If Redis is flaky, don't risk breaking request paths.
        return False

    lock_key = _k_warm_lock(ecosystem_id)
    try:
        # SETNX lock with short TTL to avoid stampedes
        acquired = cache_manager.redis_client.set(lock_key, "1", nx=True, ex=60)
        if not acquired:
            return False
    except Exception:
        return False

    db = SessionLocal()
    try:
        from modules.providers.factory import get_available_providers
        from modules.ecosystem_api_keys import ecosystem_api_key_manager

        providers = get_available_providers(ecosystem_id) or {}

        # Store providers list in both new/legacy keys (settings.py also does this; this is just preheat)
        cache_manager.set_json(
            cache_manager.build_key("api", "providers", "v1", "eco", str(ecosystem_id)),
            providers,
            ttl=3600,
        )
        cache_manager.set_json(f"providers:ecosystem:{ecosystem_id}", providers, ttl=3600)

        # Preheat provider full configs for active providers only (DB-only)
        for provider_name, provider_info in providers.items():
            if not provider_info or not provider_info.get("is_active", False):
                continue

            try:
                full_cfg = ecosystem_api_key_manager.get_provider_full_configuration(
                    db, ecosystem_id, provider_name
                )
                if not full_cfg:
                    continue

                cache_manager.set_json(
                    cache_manager.build_key(
                        "api", "provider_full_config", "v1", "eco", str(ecosystem_id), "p", provider_name
                    ),
                    full_cfg,
                    ttl=3600,
                )
                cache_manager.set_json(
                    f"provider_full_config:{provider_name}:ecosystem:{ecosystem_id}",
                    full_cfg,
                    ttl=3600,
                )
            except Exception:
                # Best-effort: never fail warmup on single provider config.
                continue

        # Warm marker: prevents re-warm for a short period
        try:
            cache_manager.redis_client.setex(marker_key, marker_ttl_seconds, "1")
        except Exception:
            pass

        logger.debug("Preheated settings caches for ecosystem_id=%s", ecosystem_id)
        return True

    finally:
        try:
            db.close()
        except Exception:
            pass
        # lock auto-expires via EX


def _k_ontology_warm_marker(ecosystem_id: int) -> str:
    return cache_manager.build_key("warm", "v1", "eco", str(ecosystem_id), "ontology")


def _k_ontology_warm_lock(ecosystem_id: int) -> str:
    return cache_manager.build_key("warm_lock", "v1", "eco", str(ecosystem_id), "ontology")


def preheat_ontology_caches(ecosystem_id: int, *, marker_ttl_seconds: int = 1800) -> bool:
    """
    Preheat ontology caches for an ecosystem.

    Safe scope:
    - Ontology schema (entity types, relationship types, terminology)
    - Ontology stats (entity counts, relationship counts)

    Only warms caches for ecosystems with ontology enabled.
    Returns True if a warmup ran, False if skipped (disabled, locked, or already warm).
    """
    if not _enabled():
        return False

    if cache_manager.redis_client is None:
        return False

    marker_key = _k_ontology_warm_marker(ecosystem_id)
    try:
        if cache_manager.redis_client.get(marker_key):
            return False
    except Exception:
        return False

    lock_key = _k_ontology_warm_lock(ecosystem_id)
    try:
        acquired = cache_manager.redis_client.set(lock_key, "1", nx=True, ex=60)
        if not acquired:
            return False
    except Exception:
        return False

    db = SessionLocal()
    try:
        from modules.models import Ecosystem
        from modules.services.ontology_service import OntologyService

        # Check if ontology is enabled for this ecosystem
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            return False

        settings = ecosystem.settings or {}
        if not settings.get("ontology", {}).get("enabled", False):
            return False

        # Warm the ontology schema cache
        service = OntologyService(db, ecosystem_id)
        schema = service.get_active_ontology()

        if schema:
            # Also warm stats (lightweight query)
            service.get_stats()
            logger.debug("Preheated ontology caches for ecosystem_id=%s", ecosystem_id)

        # Warm marker: prevents re-warm for a period
        try:
            cache_manager.redis_client.setex(marker_key, marker_ttl_seconds, "1")
        except Exception:
            pass

        return True

    finally:
        try:
            db.close()
        except Exception:
            pass


def preheat_all_ontology_caches(*, marker_ttl_seconds: int = 1800) -> int:
    """
    Preheat ontology caches for all ecosystems with ontology enabled.

    Returns the number of ecosystems warmed.
    """
    if not _enabled():
        return 0

    db = SessionLocal()
    warmed_count = 0
    try:
        from modules.models import Ecosystem

        ecosystems = db.query(Ecosystem).all()
        for eco in ecosystems:
            settings = eco.settings or {}
            if settings.get("ontology", {}).get("enabled", False):
                # Close this DB session and let preheat_ontology_caches create its own
                if preheat_ontology_caches(eco.id, marker_ttl_seconds=marker_ttl_seconds):
                    warmed_count += 1

        return warmed_count

    finally:
        try:
            db.close()
        except Exception:
            pass

