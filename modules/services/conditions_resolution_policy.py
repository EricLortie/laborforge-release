"""
Conditions Resolution Policy Loader

Cascading-config loader for ``conditions_resolution_policy.yaml`` +
tenant overrides at ``ecosystem.settings.conditions_resolution``.

Calling sites (Phase 2 self-configure, Phase 3 re-engagement, Phase
4 auto-match, Phase 2 self-decline) re-implemented the cascading
read independently; this module centralizes the contract so:

  1. Adding a new policy knob touches one place (the YAML defaults +
     this loader's typed accessors).
  2. The merge order — platform default → ecosystem.settings →
     (future) agent.settings — is consistent across every callsite.
  3. Tests can patch one loader instead of hunting through services.

Process-cached read of the YAML so we don't hit the filesystem on
every request. Cache invalidates only on process restart; tenants who
edit the YAML must restart the API. Tenant overrides via DB read live
behind the loader and are NOT cached because they change at runtime.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Resolved at module-load time. The YAML lives under
# imports/packages/platform/system/ alongside the other platform
# system configs.
_POLICY_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "imports"
    / "packages"
    / "platform"
    / "system"
    / "conditions_resolution_policy.yaml"
)

# Process-level cache. None means "haven't loaded yet"; an empty dict
# means "load failed but cache the failure to avoid retry loops".
_platform_cache: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------------------
# Defaults — fallback if the YAML is missing or malformed
# ---------------------------------------------------------------------------

_FALLBACK_DEFAULTS: Dict[str, Any] = {
    "enforcement": "enforced",
    "category_resolvers": {
        "information": "robopsychologist",
        "self_configuration": "agent.self",
        "ecosystem_policy": "ecosystem.operator",
        "platform_policy": "platform.operator",
        "human_required": "human",
    },
    "defaults": {
        "auto_resolve_on_commitment": True,
        "allow_self_decline": True,
        "max_resolution_attempts": 3,
        "reengagement_timeout_seconds": 3600,
    },
    "cross_tenant_patterns": {
        "enabled": True,
        "min_agents": 2,
        "min_ecosystems": 2,
    },
    "notifications": {
        "notify_on_conditions_raised": True,
        "notify_on_condition_resolved": True,
        "notify_on_condition_declined": True,
        "notify_on_auto_match": True,
    },
}


# ---------------------------------------------------------------------------
# Platform-level read
# ---------------------------------------------------------------------------


def load_platform_policy(force_reload: bool = False) -> Dict[str, Any]:
    """Return the platform-default policy dict.

    Cached at process scope; pass ``force_reload=True`` from tests
    to bypass the cache.
    """
    global _platform_cache
    if _platform_cache is not None and not force_reload:
        return _platform_cache

    try:
        import yaml  # local import — keep tests pure-python until needed
    except ImportError:
        logger.warning(
            "PyYAML not available; using built-in fallback for conditions "
            "resolution policy"
        )
        _platform_cache = dict(_FALLBACK_DEFAULTS)
        return _platform_cache

    if not _POLICY_PATH.exists():
        logger.warning(
            "conditions_resolution_policy.yaml not found at %s; using "
            "fallback defaults", _POLICY_PATH,
        )
        _platform_cache = dict(_FALLBACK_DEFAULTS)
        return _platform_cache

    try:
        with _POLICY_PATH.open("r", encoding="utf-8") as fh:
            parsed = yaml.safe_load(fh) or {}
    except Exception as exc:  # noqa: BLE001 — be resilient at boot
        logger.warning(
            "Failed to parse conditions_resolution_policy.yaml: %s; "
            "using fallback defaults",
            exc,
        )
        _platform_cache = dict(_FALLBACK_DEFAULTS)
        return _platform_cache

    if not isinstance(parsed, dict):
        logger.warning(
            "conditions_resolution_policy.yaml did not parse to a dict; "
            "using fallback defaults",
        )
        _platform_cache = dict(_FALLBACK_DEFAULTS)
        return _platform_cache

    # Shallow-merge with fallback so missing top-level keys fall back
    # rather than crash a caller.
    merged: Dict[str, Any] = {}
    for key, default in _FALLBACK_DEFAULTS.items():
        if key not in parsed:
            merged[key] = default
        elif isinstance(default, dict) and isinstance(parsed[key], dict):
            # One level deep dict merge — enough for this policy's shape.
            sub = dict(default)
            sub.update(parsed[key])
            merged[key] = sub
        else:
            merged[key] = parsed[key]
    # Carry through any extra top-level keys (e.g. future additions).
    for k, v in parsed.items():
        if k not in merged:
            merged[k] = v

    _platform_cache = merged
    return _platform_cache


# ---------------------------------------------------------------------------
# Effective (tenant-aware) reads — used by services
# ---------------------------------------------------------------------------


def get_resolver_for_category(
    db: Session,
    ecosystem_id: Optional[int],
    category: str,
) -> str:
    """Return the resolver slug for a category in this tenant.

    Falls through: ecosystem override → platform default. The slug
    may be a literal agent slug (``"robopsychologist"``) or a
    namespaced form (``"ecosystem.<slug>"`` /
    ``"platform.<slug>"``) — callers resolve the namespacing.
    """
    eco_override = _read_tenant_override(db, ecosystem_id)
    if eco_override:
        resolvers = eco_override.get("category_resolvers") or {}
        if category in resolvers and resolvers[category]:
            return str(resolvers[category])
    platform = load_platform_policy()
    resolvers = platform.get("category_resolvers") or {}
    return str(resolvers.get(category, ""))


def get_default_bool(
    db: Session,
    ecosystem_id: Optional[int],
    key: str,
    default: bool = True,
) -> bool:
    """Return a per-tenant boolean knob (auto_resolve_on_commitment /
    allow_self_decline / ...). Falls through: tenant → platform → default.
    """
    eco_override = _read_tenant_override(db, ecosystem_id)
    if eco_override:
        # Tenants override either at the top level or under ``defaults``;
        # accept both for ergonomics.
        for layer in ((eco_override.get("defaults") or {}), eco_override):
            if key in layer:
                return bool(layer[key])
    platform = load_platform_policy()
    platform_defaults = platform.get("defaults") or {}
    if key in platform_defaults:
        return bool(platform_defaults[key])
    return default


def get_default_int(
    db: Session,
    ecosystem_id: Optional[int],
    key: str,
    default: int,
) -> int:
    """Return a per-tenant integer knob (max_resolution_attempts /
    agent_self_reinitiation_cooling_off_hours / ...). Same fall-through
    as ``get_default_bool``: tenant → platform → default. Malformed
    values fall back to the platform default and then the caller-
    supplied default; the platform never raises on bad config.
    """
    def _coerce(raw: Any) -> Optional[int]:
        if isinstance(raw, bool):  # bool is an int subclass; reject it
            return None
        if isinstance(raw, int):
            return raw
        if isinstance(raw, str):
            try:
                return int(raw.strip())
            except (TypeError, ValueError):
                return None
        return None

    eco_override = _read_tenant_override(db, ecosystem_id)
    if eco_override:
        for layer in ((eco_override.get("defaults") or {}), eco_override):
            if key in layer:
                coerced = _coerce(layer[key])
                if coerced is not None:
                    return coerced
    platform = load_platform_policy()
    platform_defaults = platform.get("defaults") or {}
    if key in platform_defaults:
        coerced = _coerce(platform_defaults[key])
        if coerced is not None:
            return coerced
    return default


def get_enforcement(
    db: Session,
    ecosystem_id: Optional[int],
) -> str:
    """Return ``"disabled" | "log_only" | "enforced"``.

    Falls through: tenant → platform → ``"enforced"``.
    """
    eco_override = _read_tenant_override(db, ecosystem_id)
    if eco_override:
        val = eco_override.get("enforcement")
        if val in ("disabled", "log_only", "enforced"):
            return val
    platform = load_platform_policy()
    val = platform.get("enforcement")
    return val if val in ("disabled", "log_only", "enforced") else "enforced"


# ---------------------------------------------------------------------------
# Tenant override read
# ---------------------------------------------------------------------------


def _read_tenant_override(
    db: Session, ecosystem_id: Optional[int],
) -> Optional[Dict[str, Any]]:
    """Pull ecosystem.settings.conditions_resolution.

    Returns None when no ecosystem, no settings, or no override block.
    """
    if ecosystem_id is None:
        return None
    from modules.models import Ecosystem

    eco = (
        db.query(Ecosystem)
        .filter(Ecosystem.id == ecosystem_id)
        .first()
    )
    if eco is None or not eco.settings:
        return None
    override = (eco.settings or {}).get("conditions_resolution")
    if not isinstance(override, dict):
        return None
    return override


# ---------------------------------------------------------------------------
# Test helper — clear the cache between tests
# ---------------------------------------------------------------------------


def _clear_cache_for_tests() -> None:
    global _platform_cache
    _platform_cache = None
