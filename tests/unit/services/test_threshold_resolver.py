"""Unit tests for ThresholdResolver.

The resolver layers cascading-config overrides on top of the hardcoded
defaults in ``degradation_thresholds.py``. These tests pin the
contract:

- No override → return the hardcoded default unchanged.
- Partial override → other fields fall through to the default.
- Type coercion → strings that look like numbers are coerced; junk
  values fall back to the default with a warning rather than crashing.
- Bounds → out-of-range values are clamped, not honored as-is.
- Unknown threshold keys in the override map are ignored (typo defense).
- Platform-scope overrides resolve from the admin ecosystem cascade
  regardless of which ecosystem_id the caller passes.
"""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.degradation_thresholds import (
    AGENT_THRESHOLDS,
    ECOSYSTEM_THRESHOLDS,
    PLATFORM_THRESHOLDS,
    DegradationScope,
    ThresholdConfig,
)
from modules.services.threshold_resolver import (
    DEFAULT_PROVIDER_RECOVERY_HEALTH_THRESHOLD,
    DEFAULT_RECOVERY_HYSTERESIS_MINUTES,
    ThresholdResolver,
)


def _resolver_with_settings(settings_by_ecosystem):
    """Build a ThresholdResolver whose cascade returns a canned dict per ecosystem.

    The cascade is the only side-effect we mock; everything else exercises
    the real resolver code path (dataclass replace, coercion, clamping).
    """
    db = MagicMock(name="db_session")
    resolver = ThresholdResolver(db)

    fake_config_manager = MagicMock(name="cascading_config")
    fake_config_manager.get_all_settings_for_ecosystem.side_effect = (
        lambda eco_id: dict(settings_by_ecosystem.get(int(eco_id), {}))
    )
    # Bypass the lazy import via direct attribute assignment.
    resolver._config_manager = fake_config_manager
    return resolver


# ---------------------------------------------------------------------------
# Defaults / pass-through
# ---------------------------------------------------------------------------


def test_no_overrides_returns_default_threshold_unchanged():
    """An ecosystem with no `thresholds` settings sees the hardcoded defaults."""
    resolver = _resolver_with_settings({1: {}})
    base = ECOSYSTEM_THRESHOLDS["task_failure_rate"]

    resolved = resolver.get(
        DegradationScope.ECOSYSTEM.value, "task_failure_rate", ecosystem_id=1
    )

    assert resolved == base, "with no overrides, resolver must return the singleton default"


def test_no_overrides_returns_default_hysteresis():
    resolver = _resolver_with_settings({ADMIN_ECOSYSTEM_ID: {}})

    assert resolver.hysteresis_minutes() == DEFAULT_RECOVERY_HYSTERESIS_MINUTES
    assert (
        resolver.provider_recovery_health_threshold()
        == DEFAULT_PROVIDER_RECOVERY_HEALTH_THRESHOLD
    )


def test_iter_for_scope_yields_every_default_when_no_overrides():
    resolver = _resolver_with_settings({1: {}})

    yielded = list(resolver.iter_for_scope(DegradationScope.ECOSYSTEM.value, 1))
    assert {key for key, _ in yielded} == set(ECOSYSTEM_THRESHOLDS.keys())
    for key, threshold in yielded:
        assert threshold == ECOSYSTEM_THRESHOLDS[key]


# ---------------------------------------------------------------------------
# Override application
# ---------------------------------------------------------------------------


def test_partial_override_falls_through_to_default_for_other_fields():
    """Only override window_minutes; other fields must match the default."""
    resolver = _resolver_with_settings({
        1: {
            "thresholds": {
                "overrides": {
                    "ecosystem.task_failure_rate": {"window_minutes": 30},
                }
            }
        }
    })
    base = ECOSYSTEM_THRESHOLDS["task_failure_rate"]

    resolved = resolver.get(
        DegradationScope.ECOSYSTEM.value, "task_failure_rate", ecosystem_id=1
    )

    assert resolved.window_minutes == 30
    # Every other overridable field still matches default.
    for field_name in (
        "warning_threshold",
        "critical_threshold",
        "recovery_threshold",
        "min_sample_size",
    ):
        assert getattr(resolved, field_name) == getattr(base, field_name)


def test_full_override_replaces_all_listed_fields():
    resolver = _resolver_with_settings({
        1: {
            "thresholds": {
                "overrides": {
                    "ecosystem.task_failure_rate": {
                        "window_minutes": 30,
                        "warning_threshold": 25.0,
                        "critical_threshold": 50.0,
                        "recovery_threshold": 10.0,
                        "min_sample_size": 8,
                    }
                }
            }
        }
    })

    resolved = resolver.get(
        DegradationScope.ECOSYSTEM.value, "task_failure_rate", ecosystem_id=1
    )

    assert resolved.window_minutes == 30
    assert resolved.warning_threshold == 25.0
    assert resolved.critical_threshold == 50.0
    assert resolved.recovery_threshold == 10.0
    assert resolved.min_sample_size == 8


def test_override_returns_distinct_object_doesnt_mutate_singleton():
    """Resolver must never mutate the module-level ECOSYSTEM_THRESHOLDS dict."""
    base_before = replace(ECOSYSTEM_THRESHOLDS["task_failure_rate"])
    resolver = _resolver_with_settings({
        1: {"thresholds": {"overrides": {"ecosystem.task_failure_rate": {"window_minutes": 12}}}},
    })

    resolved = resolver.get(
        DegradationScope.ECOSYSTEM.value, "task_failure_rate", ecosystem_id=1
    )

    assert resolved is not ECOSYSTEM_THRESHOLDS["task_failure_rate"]
    assert resolved.window_minutes == 12
    # Module-level singleton is unchanged.
    assert ECOSYSTEM_THRESHOLDS["task_failure_rate"] == base_before


def test_iter_for_scope_returns_resolved_thresholds_with_overrides_applied():
    resolver = _resolver_with_settings({
        1: {
            "thresholds": {
                "overrides": {
                    "ecosystem.task_failure_rate": {"window_minutes": 30},
                    "ecosystem.llm_provider_health": {"window_minutes": 10},
                }
            }
        }
    })

    yielded = dict(resolver.iter_for_scope(DegradationScope.ECOSYSTEM.value, 1))

    assert yielded["task_failure_rate"].window_minutes == 30
    assert yielded["llm_provider_health"].window_minutes == 10
    # Untouched key still equals the default.
    assert yielded["overall_error_rate"] == ECOSYSTEM_THRESHOLDS["overall_error_rate"]


# ---------------------------------------------------------------------------
# Hysteresis + provider-recovery overrides
# ---------------------------------------------------------------------------


def test_hysteresis_override_honored():
    resolver = _resolver_with_settings({
        7: {"thresholds": {"recovery_hysteresis_minutes": 2}},
    })

    assert resolver.hysteresis_minutes(7) == 2


def test_hysteresis_clamped_above_max():
    resolver = _resolver_with_settings({
        7: {"thresholds": {"recovery_hysteresis_minutes": 99999}},
    })
    # Resolver clamps to the documented max (240 min / 4 h).
    assert resolver.hysteresis_minutes(7) == 240


def test_hysteresis_clamped_below_min():
    resolver = _resolver_with_settings({
        7: {"thresholds": {"recovery_hysteresis_minutes": -10}},
    })
    assert resolver.hysteresis_minutes(7) == 0


def test_provider_recovery_health_threshold_override():
    resolver = _resolver_with_settings({
        7: {"thresholds": {"provider_recovery_health_threshold": 0.65}},
    })

    assert resolver.provider_recovery_health_threshold(7) == 0.65


def test_provider_recovery_health_threshold_clamped():
    resolver = _resolver_with_settings({
        7: {"thresholds": {"provider_recovery_health_threshold": 5.0}},
    })
    # 5.0 is out of [0.0, 1.0] — clamp to 1.0.
    assert resolver.provider_recovery_health_threshold(7) == 1.0


# ---------------------------------------------------------------------------
# Coercion / invalid value handling
# ---------------------------------------------------------------------------


def test_string_number_override_is_coerced():
    """YAML can produce stringy numbers; resolver should coerce, not reject."""
    resolver = _resolver_with_settings({
        1: {"thresholds": {"overrides": {"ecosystem.task_failure_rate": {"window_minutes": "30"}}}},
    })
    resolved = resolver.get(
        DegradationScope.ECOSYSTEM.value, "task_failure_rate", ecosystem_id=1
    )
    assert resolved.window_minutes == 30
    assert isinstance(resolved.window_minutes, int)


def test_uncoercible_override_falls_back_to_default(caplog):
    base = ECOSYSTEM_THRESHOLDS["task_failure_rate"]
    resolver = _resolver_with_settings({
        1: {"thresholds": {"overrides": {"ecosystem.task_failure_rate": {"window_minutes": "a lot"}}}},
    })

    with caplog.at_level("WARNING", logger="modules.services.threshold_resolver"):
        resolved = resolver.get(
            DegradationScope.ECOSYSTEM.value, "task_failure_rate", ecosystem_id=1
        )

    assert resolved.window_minutes == base.window_minutes
    # Warning logged so an operator who set a junk value sees it.
    assert any("not coercible" in r.message for r in caplog.records)


def test_uncoercible_hysteresis_falls_back_to_default(caplog):
    resolver = _resolver_with_settings({
        7: {"thresholds": {"recovery_hysteresis_minutes": "soon"}},
    })

    with caplog.at_level("WARNING", logger="modules.services.threshold_resolver"):
        value = resolver.hysteresis_minutes(7)

    assert value == DEFAULT_RECOVERY_HYSTERESIS_MINUTES
    assert any("not coercible" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# Window clamping
# ---------------------------------------------------------------------------


def test_window_minutes_clamped_to_minimum():
    resolver = _resolver_with_settings({
        1: {"thresholds": {"overrides": {"ecosystem.task_failure_rate": {"window_minutes": 0}}}},
    })
    resolved = resolver.get(
        DegradationScope.ECOSYSTEM.value, "task_failure_rate", ecosystem_id=1
    )
    # Clamped to 1 (minimum positive window).
    assert resolved.window_minutes == 1


def test_window_minutes_clamped_to_maximum():
    resolver = _resolver_with_settings({
        1: {
            "thresholds": {
                "overrides": {
                    "ecosystem.task_failure_rate": {"window_minutes": 99999999}
                }
            }
        }
    })
    resolved = resolver.get(
        DegradationScope.ECOSYSTEM.value, "task_failure_rate", ecosystem_id=1
    )
    assert resolved.window_minutes == 7 * 24 * 60  # documented 7-day max


# ---------------------------------------------------------------------------
# Unknown-key + scope handling
# ---------------------------------------------------------------------------


def test_unknown_override_key_logged_once_and_ignored(caplog):
    resolver = _resolver_with_settings({
        1: {"thresholds": {"overrides": {"ecosystem.totaly_made_up_key": {"window_minutes": 30}}}},
    })

    with caplog.at_level("WARNING", logger="modules.services.threshold_resolver"):
        list(resolver.iter_for_scope(DegradationScope.ECOSYSTEM.value, 1))
        # Calling again should NOT produce a second warning.
        list(resolver.iter_for_scope(DegradationScope.ECOSYSTEM.value, 1))

    warnings = [r for r in caplog.records if "unknown threshold key" in r.message]
    assert len(warnings) == 1, "unknown-key warning must dedupe per (scope, ecosystem, key)"


def test_platform_scope_ignores_caller_ecosystem_id_uses_admin():
    """Platform-scope thresholds always read from admin's cascade so a tenant
    can't accidentally rewrite platform-wide knobs by setting them in their own
    ecosystem.yaml."""
    resolver = _resolver_with_settings({
        ADMIN_ECOSYSTEM_ID: {
            "thresholds": {
                "overrides": {"platform.db_health": {"window_minutes": 2}},
            }
        },
        # Tenant ecosystem 7 sets a different value — it must be ignored.
        7: {
            "thresholds": {
                "overrides": {"platform.db_health": {"window_minutes": 99}},
            }
        },
    })

    # Caller passes the tenant ecosystem_id; resolver must read admin's overrides.
    resolved = resolver.get(
        DegradationScope.PLATFORM.value, "db_health", ecosystem_id=7
    )
    assert resolved.window_minutes == 2


def test_get_returns_none_for_unknown_key():
    resolver = _resolver_with_settings({1: {}})
    assert resolver.get(
        DegradationScope.ECOSYSTEM.value, "definitely_not_a_real_key", ecosystem_id=1
    ) is None


def test_unknown_scope_raises():
    resolver = _resolver_with_settings({1: {}})
    with pytest.raises(ValueError):
        list(resolver.iter_for_scope("not_a_scope", 1))


# ---------------------------------------------------------------------------
# Field-level override safety
# ---------------------------------------------------------------------------


def test_non_overridable_fields_ignored():
    """Tenants can't flip ``inverted`` or remap ``recovery_mode`` via cascade —
    those are code-level decisions."""
    resolver = _resolver_with_settings({
        1: {
            "thresholds": {
                "overrides": {
                    "ecosystem.llm_provider_health": {
                        "inverted": False,           # ignored
                        "recovery_mode": "manual",   # ignored
                        "window_minutes": 10,        # honored
                    }
                }
            }
        }
    })
    base = ECOSYSTEM_THRESHOLDS["llm_provider_health"]

    resolved = resolver.get(
        DegradationScope.ECOSYSTEM.value, "llm_provider_health", ecosystem_id=1
    )

    assert resolved.window_minutes == 10
    assert resolved.inverted == base.inverted
    assert resolved.recovery_mode == base.recovery_mode


# ---------------------------------------------------------------------------
# Cascade-failure resilience
# ---------------------------------------------------------------------------


def test_cascade_exception_falls_back_to_defaults(caplog):
    """If ``CascadingConfigManager.get_all_settings_for_ecosystem`` blows up,
    resolver must NOT raise — it returns hardcoded defaults so a config
    bug can't take the threshold system down."""
    db = MagicMock()
    resolver = ThresholdResolver(db)
    bad_config = MagicMock()
    bad_config.get_all_settings_for_ecosystem.side_effect = RuntimeError("db on fire")
    resolver._config_manager = bad_config

    with caplog.at_level("WARNING", logger="modules.services.threshold_resolver"):
        result = resolver.get(
            DegradationScope.ECOSYSTEM.value, "task_failure_rate", ecosystem_id=1
        )

    assert result == ECOSYSTEM_THRESHOLDS["task_failure_rate"]
    assert resolver.hysteresis_minutes(1) == DEFAULT_RECOVERY_HYSTERESIS_MINUTES
    assert any("cascade read failed" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# Cross-scope keys vs genuine typos
# ---------------------------------------------------------------------------


def test_cross_scope_keys_silent_at_other_scope():
    """``settings.thresholds.overrides`` is a single flat dict. When operators
    set an ``ecosystem.*`` override in admin's overrides block (the canonical
    way to set a platform-wide default for a tenant-scope threshold), the
    platform-scope iterator also sees that key. It must NOT emit the typo
    warning for the cross-scope key — only for keys that don't match any
    known scope prefix. This pins the noise-suppression contract.
    """
    from modules.services.threshold_resolver import _is_cross_scope_key

    # Ecosystem.* keys are cross-scope when iterating platform/agent scopes.
    assert _is_cross_scope_key(
        "ecosystem.llm_provider_health", current_scope="platform"
    ) is True
    assert _is_cross_scope_key(
        "ecosystem.task_failure_rate", current_scope="agent"
    ) is True
    # Platform.* keys are cross-scope when iterating ecosystem/agent scopes.
    assert _is_cross_scope_key(
        "platform.db_health", current_scope="ecosystem"
    ) is True
    assert _is_cross_scope_key(
        "platform.celery_health", current_scope="agent"
    ) is True
    # An ecosystem.* key iterated at ECOSYSTEM scope is NOT cross-scope —
    # it belongs here, and if it isn't in defaults it really is a typo.
    assert _is_cross_scope_key(
        "ecosystem.task_failures_rate",  # extra "s" — real typo
        current_scope="ecosystem",
    ) is False
    # Junk with no recognized prefix is also a typo, not cross-scope.
    assert _is_cross_scope_key(
        "totally_made_up_key", current_scope="ecosystem"
    ) is False


def test_iter_platform_scope_ignores_ecosystem_overrides_silently(caplog):
    """The actual end-to-end fix: admin's overrides block carries
    ``ecosystem.llm_provider_health`` so it cascades to every tenant. When
    the platform-scope iterator reads admin's overrides directly it must
    skip that key without a warning.
    """
    resolver = _resolver_with_settings({
        ADMIN_ECOSYSTEM_ID: {
            "thresholds": {
                "overrides": {
                    # Cross-scope: belongs to ecosystem scope, ends up in
                    # admin's overrides as the platform-wide default.
                    "ecosystem.llm_provider_health": {
                        "window_minutes": 20,
                        "recovery_threshold": 0.80,
                    },
                    # In-scope override that should still apply at platform.
                    "platform.db_health": {"window_minutes": 3},
                    # Genuine typo — should still warn.
                    "totaly_made_up_platform_key": {"window_minutes": 1},
                }
            }
        }
    })

    with caplog.at_level("WARNING", logger="modules.services.threshold_resolver"):
        results = list(resolver.iter_for_scope(DegradationScope.PLATFORM.value))

    warnings = [r for r in caplog.records if "unknown threshold key" in r.message]
    # Exactly one warning: the typo. The cross-scope ecosystem.* key is silent.
    assert len(warnings) == 1
    assert "totaly_made_up_platform_key" in warnings[0].message
    assert "ecosystem.llm_provider_health" not in warnings[0].message

    # The in-scope platform.db_health override should still be applied.
    db_health = next(
        (cfg for unq, cfg in results if cfg.key == "platform.db_health"), None
    )
    assert db_health is not None
    assert db_health.window_minutes == 3


def test_iter_ecosystem_scope_still_applies_cross_scope_admin_override():
    """The whole point of putting ``ecosystem.*`` overrides in admin's
    settings is that they cascade to ecosystems via the cascading_config
    deep-merge. This test pins that the merged settings drive the
    iterator at ecosystem scope.
    """
    resolver = _resolver_with_settings({
        # Both admin and tenant resolve to the same dict in this mock
        # because get_all_settings_for_ecosystem normally returns the
        # MERGED (admin + ecosystem) settings to its caller.
        ADMIN_ECOSYSTEM_ID: {
            "thresholds": {
                "overrides": {
                    "ecosystem.llm_provider_health": {
                        "window_minutes": 20,
                        "recovery_threshold": 0.80,
                    }
                }
            }
        },
        7: {
            "thresholds": {
                "overrides": {
                    "ecosystem.llm_provider_health": {
                        "window_minutes": 20,
                        "recovery_threshold": 0.80,
                    }
                }
            }
        },
    })

    results = dict(resolver.iter_for_scope(DegradationScope.ECOSYSTEM.value, ecosystem_id=7))
    cfg = results["llm_provider_health"]
    assert cfg.window_minutes == 20
    assert cfg.recovery_threshold == 0.80
    # Untouched fields fall through to the hardcoded defaults.
    assert cfg.warning_threshold == ECOSYSTEM_THRESHOLDS["llm_provider_health"].warning_threshold
    assert cfg.critical_threshold == ECOSYSTEM_THRESHOLDS["llm_provider_health"].critical_threshold
