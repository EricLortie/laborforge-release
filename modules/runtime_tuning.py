"""Shared helpers for resolving cascading_config runtime tunables.

PR #278 introduced 8+ near-identical resolver helpers in different modules
(memory_store, hierarchical_retrieval_service, curator/enqueue,
task_recovery, seeding_gate, prompt_budget, graph_executor,
mcp/tool_circuit_breaker). This module consolidates that pattern so
each consumer is a one-liner.

Two access modes:

- ``resolve_runtime_config(group, ecosystem_id, db, default)``
  Per-call lookup. Caller supplies a db session and the ecosystem context.
  Returns the merged cascading_config dict for that group, or ``default``
  if anything fails (DB unavailable, group not found, exception).

- ``resolve_path(group, path, ecosystem_id, db, default)``
  Convenience wrapper that walks a dotted path inside the resolved dict
  and returns a single value. ``"limits.hit_rate_threshold"`` →
  ``cfg["limits"]["hit_rate_threshold"]``.

- ``cached_admin_runtime_config(group, default)``
  Process-cached lookup against the admin ecosystem (id=1). First call
  opens a ``SessionLocal()``, queries cascading_config, and caches the
  result for the process lifetime. Designed for modules that don't
  carry a db session (Celery tasks, module-init paths). Operators must
  restart workers to pick up changes — same trade-off the per-module
  caches previously had.

The cache strategy is intentionally crude: process-wide dict, no TTL,
no invalidation signal. Tunables aren't expected to change frequently
in production; if hot reload becomes a real need, build it on top of
this module rather than baking complexity into it now.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Process-wide cache for the admin-ecosystem variant. Keyed by group name.
_PROCESS_CACHE: Dict[str, Dict[str, Any]] = {}


def _call_resolver(db: Session, group: str, ecosystem_id: int) -> Optional[Dict[str, Any]]:
    """Dispatch to ``CascadingConfigManager.get_{group}_config(ecosystem_id)``.

    Some methods on CascadingConfigManager return ``(dict, source, inherited)``
    tuples (the older `get_*_config` style); others return a plain dict (the
    newer style PR #278 introduced). Both shapes are unwrapped to a dict here.

    Returns ``None`` on any error (caller falls back to default).
    """
    try:
        from modules.cascading_config import CascadingConfigManager

        method = getattr(CascadingConfigManager(db), f"get_{group}_config", None)
        if method is None:
            logger.debug(
                "[RUNTIME_TUNING] Unknown config group: get_%s_config does not exist",
                group,
            )
            return None
        result = method(ecosystem_id)
        if isinstance(result, tuple) and result and isinstance(result[0], dict):
            return result[0]
        if isinstance(result, dict):
            return result
        return None
    except Exception as exc:
        logger.debug(
            "[RUNTIME_TUNING] Resolver group=%s ecosystem=%s failed: %s",
            group,
            ecosystem_id,
            exc,
        )
        return None


def resolve_runtime_config(
    group: str,
    ecosystem_id: Optional[int],
    db: Optional[Session],
    default: Dict[str, Any],
) -> Dict[str, Any]:
    """Resolve a cascading_config group for an ecosystem.

    Args:
        group: The config group name. Maps to
            ``CascadingConfigManager.get_{group}_config(ecosystem_id)``.
        ecosystem_id: Ecosystem to resolve for. ``None`` skips the lookup.
        db: Active database session. ``None`` skips the lookup.
        default: Returned when the lookup is skipped or fails. The caller
            is responsible for providing a complete default — this helper
            does NOT deep-merge against group defaults; the
            CascadingConfigManager method is expected to do that itself.

    Returns:
        The resolved config dict, or ``default`` on any failure.
    """
    if db is None or ecosystem_id is None:
        return default
    cfg = _call_resolver(db, group, ecosystem_id)
    return cfg if cfg is not None else default


def resolve_path(
    group: str,
    path: str,
    ecosystem_id: Optional[int],
    db: Optional[Session],
    default: Any,
) -> Any:
    """Walk a dotted path inside a config group; return ``default`` on miss.

    Example::

        threshold = resolve_path(
            "agent_memory", "limits.hit_rate_threshold",
            ecosystem_id, db, 0.6,
        )

    The path must use dots; no array indexing or wildcards.
    """
    cfg = resolve_runtime_config(group, ecosystem_id, db, {})
    cur: Any = cfg
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def resolve_setting(
    setting_name: str,
    ecosystem_id: Optional[int],
    db: Optional[Session],
    default: Any,
) -> Any:
    """Resolve a top-level (non-grouped) setting from cascading_config.

    For values that DON'T belong to a registered group's ``get_X_config``
    method — they live at the top level of ``ecosystems.settings``. Uses
    ``CascadingConfigManager.get_setting`` which also supports dotted
    paths into the JSON (``"oauth_restrictions.providers.github"``).

    For values that DO belong to a registered group (anything with a
    ``get_X_config`` method on CascadingConfigManager), prefer
    ``resolve_runtime_config`` / ``resolve_path`` — they pick up the
    group's documented defaults via deep-merge.

    Returns ``default`` when the lookup is skipped (no db or no
    ecosystem) or fails.
    """
    if db is None or ecosystem_id is None:
        return default
    try:
        from modules.cascading_config import CascadingConfigManager

        return CascadingConfigManager(db).get_setting(ecosystem_id, setting_name, default)
    except Exception as exc:
        logger.debug(
            "[RUNTIME_TUNING] Setting lookup name=%s ecosystem=%s failed: %s",
            setting_name,
            ecosystem_id,
            exc,
        )
        return default


def cached_admin_runtime_config(
    group: str,
    default: Dict[str, Any],
) -> Dict[str, Any]:
    """Process-cached resolver for the admin ecosystem (id=1).

    First call opens a ``SessionLocal()``, queries cascading_config for
    the named group, and caches the result for the process lifetime.
    Subsequent calls return the cached value without DB I/O.

    On any failure (DB unavailable, group missing) caches ``default`` so
    subsequent calls also skip the DB.

    Operators must restart workers to pick up config changes — same
    trade-off the per-module caches in PR #278 previously had.
    """
    if group in _PROCESS_CACHE:
        return _PROCESS_CACHE[group]
    try:
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.database import SessionLocal

        with SessionLocal() as db:
            cfg = _call_resolver(db, group, ADMIN_ECOSYSTEM_ID)
            if cfg:
                _PROCESS_CACHE[group] = cfg
                return cfg
    except Exception as exc:
        logger.debug(
            "[RUNTIME_TUNING] Cached admin resolver group=%s failed: %s",
            group,
            exc,
        )
    _PROCESS_CACHE[group] = default
    return default


def reset_cache() -> None:
    """Clear the process-wide cache. Test helper; never call from production."""
    _PROCESS_CACHE.clear()
