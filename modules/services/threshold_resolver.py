"""Per-ecosystem cascading-config resolver for degradation thresholds.

Why this exists
---------------
Pre-resolver, `ThresholdMonitorService` read ``window_minutes``,
``warning_threshold`` etc. straight off the module-level constants in
``degradation_thresholds.py`` and used class attributes
``RECOVERY_HYSTERESIS_MINUTES`` and ``PROVIDER_RECOVERY_HEALTH_THRESHOLD``
for the recovery dance. Every tenant got the same windows; tuning one
required a code edit and a redeploy. For a multi-tenant launch where a
high-traffic paying customer wants 5-minute recovery and a quiet dev
ecosystem is fine with the default 60, that's not viable.

The resolver layers cascading-config overrides on top of the hardcoded
defaults via the existing admin → ecosystem → defaults cascade. A
tenant ecosystem.yaml can carry::

    settings:
      thresholds:
        recovery_hysteresis_minutes: 2
        provider_recovery_health_threshold: 0.80
        overrides:
          "ecosystem.task_failure_rate":
            window_minutes: 30
            warning_threshold: 25.0
            critical_threshold: 50.0
            recovery_threshold: 10.0
          "ecosystem.llm_provider_health":
            window_minutes: 10

and platform-level knobs are read from the admin ecosystem's settings.

Resolution rules
----------------
- Only the JSON-friendly numeric fields of ``ThresholdConfig`` are
  overridable: ``window_minutes``, ``warning_threshold``,
  ``critical_threshold``, ``recovery_threshold``, ``min_sample_size``.
  Behavioral fields (``inverted``, ``recovery_mode``, ``key``,
  ``description``) are intentionally NOT overridable — flipping
  ``inverted`` mid-flight or remapping ``recovery_mode`` from MANUAL to
  AUTO is a code-level decision, not a tenant knob.
- Type coercion is best-effort: an override that fails to coerce
  (e.g., ``"a lot"`` for ``window_minutes``) is logged at warning and
  the hardcoded default is used.
- Partial overrides work: if a tenant specifies only ``window_minutes``,
  the other fields fall through to the hardcoded values.
- Unknown threshold keys in the overrides map are logged once and
  ignored (typo defense).
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, Dict, Iterable, Optional, Tuple

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.degradation_thresholds import (
    AGENT_THRESHOLDS,
    ECOSYSTEM_THRESHOLDS,
    PLATFORM_THRESHOLDS,
    DegradationScope,
    ThresholdConfig,
)

logger = logging.getLogger(__name__)


# Hardcoded fallbacks for the platform-wide knobs that pre-resolver
# lived as class attributes on ThresholdMonitorService. The resolver
# layers cascading_config on top of these.
DEFAULT_RECOVERY_HYSTERESIS_MINUTES: int = 5
DEFAULT_PROVIDER_RECOVERY_HEALTH_THRESHOLD: float = 0.85

# Sensible bounds — clamping prevents misconfiguration from disabling
# the threshold system entirely (e.g., a 0-minute window that always
# evaluates empty, or a -1 hysteresis that recovers instantly).
_MIN_HYSTERESIS_MINUTES = 0
_MAX_HYSTERESIS_MINUTES = 240   # 4 hours
_MIN_WINDOW_MINUTES = 1
_MAX_WINDOW_MINUTES = 7 * 24 * 60  # 7 days
_MIN_HEALTH_THRESHOLD = 0.0
_MAX_HEALTH_THRESHOLD = 1.0

# Fields on ThresholdConfig that callers can override.
_OVERRIDABLE_FIELDS: Tuple[str, ...] = (
    "window_minutes",
    "warning_threshold",
    "critical_threshold",
    "recovery_threshold",
    "min_sample_size",
)


def _scope_dict(scope: str) -> Dict[str, ThresholdConfig]:
    """Return the static defaults dict for a given scope label."""
    if scope == DegradationScope.AGENT.value:
        return AGENT_THRESHOLDS
    if scope == DegradationScope.ECOSYSTEM.value:
        return ECOSYSTEM_THRESHOLDS
    if scope == DegradationScope.PLATFORM.value:
        return PLATFORM_THRESHOLDS
    raise ValueError(
        f"Unknown threshold scope {scope!r}; expected one of "
        f"agent / ecosystem / platform"
    )


def _coerce_like(current: Any, raw: Any) -> Any:
    """Coerce ``raw`` to the type of ``current``. Raises on failure."""
    # Bools are ints in Python; check bool first to avoid surprise.
    if isinstance(current, bool):
        return bool(raw)
    if isinstance(current, int):
        return int(raw)
    if isinstance(current, float):
        return float(raw)
    return type(current)(raw)


def _clamp(value: Any, *, lo: Any, hi: Any) -> Any:
    return max(lo, min(hi, value))


# Prefix-to-scope mapping. Threshold keys are namespaced as
# "<scope>.<unqualified_name>" — see modules/services/degradation_
# thresholds.py for the canonical definitions. We use the prefix to tell
# whether an override key belongs to a *different* scope (intentional
# cross-scope artifact of the cascading-config flat overrides dict) vs.
# is genuinely unknown (operator typo).
_KEY_PREFIX_BY_SCOPE: Dict[str, str] = {
    DegradationScope.AGENT.value: "agent.",
    DegradationScope.ECOSYSTEM.value: "ecosystem.",
    DegradationScope.PLATFORM.value: "platform.",
}


def _is_cross_scope_key(override_key: str, *, current_scope: str) -> bool:
    """True if ``override_key`` is legitimately a different scope's key.

    Operators set ``ecosystem.*`` overrides in the admin ecosystem's
    settings so they cascade to every tenant. The platform-scope iterator
    inevitably also sees those entries when it reads admin's overrides
    directly. Without this check the iterator logged them as typos on
    every 5-minute beat tick, drowning out real misconfiguration.
    """
    own_prefix = _KEY_PREFIX_BY_SCOPE.get(current_scope)
    if own_prefix and override_key.startswith(own_prefix):
        # Belongs to the current scope but isn't in defaults — that IS
        # a typo (e.g., ``ecosystem.task_failures_rate`` with the extra
        # ``s``). Keep the warning loud.
        return False
    for other_scope, prefix in _KEY_PREFIX_BY_SCOPE.items():
        if other_scope == current_scope:
            continue
        if override_key.startswith(prefix):
            return True
    return False


class ThresholdResolver:
    """Resolve effective ThresholdConfig values for a given ecosystem.

    The resolver is cheap to construct and cheap to call repeatedly —
    cascading-config lookups are already memoized inside
    ``CascadingConfigManager.get_all_settings_for_ecosystem``. No
    additional caching layer is added here so the resolver always sees
    fresh tenant settings (callers who want stricter caching can wrap
    a single resolver instance and reuse it).
    """

    def __init__(self, db: Session):
        self.db = db
        self._config_manager = None  # lazy init to keep import-time light
        # Once-per-process tracking of unknown threshold keys per scope so
        # we don't log the same typo every 5-minute beat tick.
        self._warned_unknown: set = set()

    # -- public API --------------------------------------------------------

    def get(
        self,
        scope: str,
        key: str,
        ecosystem_id: int = ADMIN_ECOSYSTEM_ID,
    ) -> Optional[ThresholdConfig]:
        """Return the effective ThresholdConfig for ``scope.key`` resolved
        for ``ecosystem_id``. Returns None if the threshold isn't defined.
        """
        defaults = _scope_dict(scope)
        base = defaults.get(key)
        if base is None:
            return None
        overrides = self._read_threshold_overrides(scope, ecosystem_id)
        return self._apply_override(base, overrides.get(base.key) or {})

    def iter_for_scope(
        self,
        scope: str,
        ecosystem_id: int = ADMIN_ECOSYSTEM_ID,
    ) -> Iterable[Tuple[str, ThresholdConfig]]:
        """Yield ``(unqualified_key, resolved_threshold)`` for every
        threshold in the given scope, with overrides applied.

        Notes on cross-scope keys: ``settings.thresholds.overrides`` is a
        single flat dict and the cascading_config machinery merges admin's
        overrides into every ecosystem's effective settings. That's
        intentional — operators set platform-wide defaults for
        ``ecosystem.*`` thresholds in the admin ecosystem's overrides block
        and they cascade to every tenant. The trade-off is that the
        platform-scope iterator also sees those ``ecosystem.*`` keys when
        it reads admin's overrides directly. Those are legitimate-but-
        wrong-scope, not typos, and we silently skip them. Only keys that
        don't match ANY known scope produce a typo warning.
        """
        defaults = _scope_dict(scope)
        overrides = self._read_threshold_overrides(scope, ecosystem_id)
        known_keys = {cfg.key for cfg in defaults.values()}
        for override_key in overrides.keys():
            if override_key in known_keys:
                continue
            # Distinguish cross-scope keys (intentional cascade artifact)
            # from genuine typos. Cross-scope keys still get ignored at
            # this scope, but silently — the OTHER scope's iterator will
            # pick them up.
            if _is_cross_scope_key(override_key, current_scope=scope):
                continue
            marker = (scope, ecosystem_id, override_key)
            if marker not in self._warned_unknown:
                self._warned_unknown.add(marker)
                logger.warning(
                    "[THRESHOLD] ecosystem=%s scope=%s has override for "
                    "unknown threshold key %r — ignoring (valid keys: %s)",
                    ecosystem_id, scope, override_key, sorted(known_keys),
                )
        for unqualified_key, base in defaults.items():
            yield unqualified_key, self._apply_override(base, overrides.get(base.key) or {})

    def hysteresis_minutes(self, ecosystem_id: int = ADMIN_ECOSYSTEM_ID) -> int:
        """Resolve ``recovery_hysteresis_minutes`` for the given ecosystem.

        Falls back to ``DEFAULT_RECOVERY_HYSTERESIS_MINUTES`` if the
        cascade has no value or the value can't be coerced. Clamped to
        ``[0, 240]`` to prevent footguns.
        """
        settings = self._read_thresholds_settings(ecosystem_id)
        raw = settings.get("recovery_hysteresis_minutes")
        if raw is None:
            return DEFAULT_RECOVERY_HYSTERESIS_MINUTES
        try:
            value = int(raw)
        except (TypeError, ValueError):
            logger.warning(
                "[THRESHOLD] ecosystem=%s recovery_hysteresis_minutes=%r "
                "is not coercible to int — using default %d",
                ecosystem_id, raw, DEFAULT_RECOVERY_HYSTERESIS_MINUTES,
            )
            return DEFAULT_RECOVERY_HYSTERESIS_MINUTES
        return _clamp(value, lo=_MIN_HYSTERESIS_MINUTES, hi=_MAX_HYSTERESIS_MINUTES)

    def provider_recovery_health_threshold(
        self,
        ecosystem_id: int = ADMIN_ECOSYSTEM_ID,
    ) -> float:
        """Resolve ``provider_recovery_health_threshold`` for the
        ecosystem. Falls back to
        ``DEFAULT_PROVIDER_RECOVERY_HEALTH_THRESHOLD``. Clamped to
        ``[0.0, 1.0]``."""
        settings = self._read_thresholds_settings(ecosystem_id)
        raw = settings.get("provider_recovery_health_threshold")
        if raw is None:
            return DEFAULT_PROVIDER_RECOVERY_HEALTH_THRESHOLD
        try:
            value = float(raw)
        except (TypeError, ValueError):
            logger.warning(
                "[THRESHOLD] ecosystem=%s provider_recovery_health_threshold=%r "
                "is not coercible to float — using default %.2f",
                ecosystem_id, raw, DEFAULT_PROVIDER_RECOVERY_HEALTH_THRESHOLD,
            )
            return DEFAULT_PROVIDER_RECOVERY_HEALTH_THRESHOLD
        return _clamp(value, lo=_MIN_HEALTH_THRESHOLD, hi=_MAX_HEALTH_THRESHOLD)

    # -- internals ---------------------------------------------------------

    @property
    def config_manager(self):
        if self._config_manager is None:
            from modules.cascading_config import CascadingConfigManager
            self._config_manager = CascadingConfigManager(self.db)
        return self._config_manager

    def _read_thresholds_settings(self, ecosystem_id: int) -> Dict[str, Any]:
        """Read ``settings.thresholds`` from the cascade. Platform-level
        callers pass ``ADMIN_ECOSYSTEM_ID`` because the admin ecosystem
        is the canonical home for platform-wide config."""
        try:
            settings = self.config_manager.get_all_settings_for_ecosystem(ecosystem_id) or {}
        except Exception as e:
            logger.warning(
                "[THRESHOLD] cascade read failed for ecosystem=%s (%s); "
                "using hardcoded defaults",
                ecosystem_id, e,
            )
            return {}
        node = settings.get("thresholds")
        return node if isinstance(node, dict) else {}

    def _read_threshold_overrides(self, scope: str, ecosystem_id: int) -> Dict[str, Dict[str, Any]]:
        """Per-key override map under ``settings.thresholds.overrides``.

        Platform-scope thresholds always read from the admin ecosystem's
        cascade — they're not tenant-scoped. Agent and ecosystem scopes
        read from the target ecosystem.
        """
        if scope == DegradationScope.PLATFORM.value:
            ecosystem_id = ADMIN_ECOSYSTEM_ID
        thresholds_settings = self._read_thresholds_settings(ecosystem_id)
        overrides = thresholds_settings.get("overrides")
        return overrides if isinstance(overrides, dict) else {}

    def _apply_override(
        self,
        base: ThresholdConfig,
        override: Dict[str, Any],
    ) -> ThresholdConfig:
        """Return a new ThresholdConfig with overridable fields applied.

        The original ``base`` instance (a module-level singleton) is
        never mutated — ``dataclasses.replace`` produces a fresh
        instance.
        """
        if not override:
            return base
        kwargs: Dict[str, Any] = {}
        for field_name in _OVERRIDABLE_FIELDS:
            if field_name not in override:
                continue
            raw = override[field_name]
            current = getattr(base, field_name)
            try:
                value = _coerce_like(current, raw)
            except (TypeError, ValueError):
                logger.warning(
                    "[THRESHOLD] override %s.%s=%r is not coercible to %s — "
                    "keeping default %r",
                    base.key, field_name, raw, type(current).__name__, current,
                )
                continue
            if field_name == "window_minutes":
                value = _clamp(value, lo=_MIN_WINDOW_MINUTES, hi=_MAX_WINDOW_MINUTES)
            kwargs[field_name] = value
        if not kwargs:
            return base
        # __post_init__ on ThresholdConfig recomputes recovery_threshold
        # if it's None — replace() preserves explicit values, including
        # the original recovery_threshold default-derivation result, so
        # tenants that override only `warning_threshold` keep their
        # original recovery_threshold unless they override that too.
        return replace(base, **kwargs)
