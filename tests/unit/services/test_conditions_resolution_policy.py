"""Tests for the conditions_resolution_policy cascading-config loader.

The loader sits between the platform-default YAML and the per-tenant
override at ``ecosystem.settings.conditions_resolution``. It's the
single source of truth for:
  - which resolver agent runs for each category
  - which boolean knobs (auto_resolve_on_commitment, allow_self_decline,
    ...) apply
  - the enforcement mode

Coverage targets:
  1. Fallback when the YAML is missing/malformed.
  2. Tenant overrides correctly merge over platform defaults.
  3. Layered config (top-level vs nested 'defaults' key) for tenant
     overrides — both work for ergonomics.
  4. Caching — repeated reads don't re-parse the YAML, but
     force_reload bypasses.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from modules.services import conditions_resolution_policy as crp


@pytest.fixture(autouse=True)
def _clear_cache():
    crp._clear_cache_for_tests()
    yield
    crp._clear_cache_for_tests()


class _FakeEcosystem:
    def __init__(self, eco_id: int, settings: Optional[Dict[str, Any]] = None):
        self.id = eco_id
        self.settings = settings or {}


class _Q:
    def __init__(self, rows):
        self.rows = rows
        self._id = None

    def filter(self, *args, **kwargs):
        for arg in args:
            try:
                right = arg.right.value
            except AttributeError:
                right = None
            if isinstance(right, int):
                self._id = right
        return self

    def first(self):
        for r in self.rows:
            if self._id is not None and r.id != self._id:
                continue
            return r
        return None


class _FakeDB:
    def __init__(self, ecosystems: List[_FakeEcosystem]):
        self.ecosystems = ecosystems

    def query(self, model):
        return _Q(self.ecosystems)


# ---------------------------------------------------------------------------
# load_platform_policy
# ---------------------------------------------------------------------------


class TestPlatformDefaults:
    def test_returns_fallback_when_yaml_absent(self, monkeypatch, tmp_path):
        bogus = tmp_path / "does_not_exist.yaml"
        monkeypatch.setattr(crp, "_POLICY_PATH", bogus)
        pol = crp.load_platform_policy(force_reload=True)
        assert pol["enforcement"] == "enforced"
        assert (
            pol["category_resolvers"]["information"] == "robopsychologist"
        )
        assert pol["defaults"]["auto_resolve_on_commitment"] is True

    def test_returns_fallback_when_yaml_malformed(
        self, monkeypatch, tmp_path,
    ):
        bad = tmp_path / "bad.yaml"
        bad.write_text("not: valid: yaml: here:", encoding="utf-8")
        monkeypatch.setattr(crp, "_POLICY_PATH", bad)
        pol = crp.load_platform_policy(force_reload=True)
        assert pol["enforcement"] in ("enforced", "log_only", "disabled")
        assert "category_resolvers" in pol

    def test_real_yaml_loads_with_expected_shape(self):
        pol = crp.load_platform_policy(force_reload=True)
        for k in (
            "enforcement",
            "category_resolvers",
            "defaults",
            "cross_tenant_patterns",
        ):
            assert k in pol
        assert pol["category_resolvers"]["information"]
        assert pol["category_resolvers"]["self_configuration"]

    def test_cache_returns_same_object_on_subsequent_calls(self):
        first = crp.load_platform_policy()
        second = crp.load_platform_policy()
        assert first is second


# ---------------------------------------------------------------------------
# get_resolver_for_category
# ---------------------------------------------------------------------------


class TestResolverPerCategory:
    def test_platform_default_returned_for_unknown_tenant(self):
        db = _FakeDB([])
        slug = crp.get_resolver_for_category(db, ecosystem_id=99999, category="information")
        assert slug == "robopsychologist"

    def test_tenant_override_wins(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "conditions_resolution": {
                    "category_resolvers": {"information": "ethics-reviewer"}
                }
            },
        )
        db = _FakeDB([eco])
        slug = crp.get_resolver_for_category(db, 42, "information")
        assert slug == "ethics-reviewer"

    def test_partial_tenant_override_doesnt_blank_other_categories(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "conditions_resolution": {
                    "category_resolvers": {"information": "ethics-reviewer"}
                }
            },
        )
        db = _FakeDB([eco])
        # Information is overridden
        assert (
            crp.get_resolver_for_category(db, 42, "information")
            == "ethics-reviewer"
        )
        # Other categories fall through to platform default
        assert (
            crp.get_resolver_for_category(db, 42, "self_configuration")
            == "agent.self"
        )


# ---------------------------------------------------------------------------
# get_default_bool
# ---------------------------------------------------------------------------


class TestDefaultBool:
    def test_platform_default_true(self):
        db = _FakeDB([])
        assert (
            crp.get_default_bool(db, 99, "auto_resolve_on_commitment")
            is True
        )

    def test_tenant_top_level_override(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "conditions_resolution": {
                    "auto_resolve_on_commitment": False,
                }
            },
        )
        db = _FakeDB([eco])
        assert (
            crp.get_default_bool(db, 42, "auto_resolve_on_commitment")
            is False
        )

    def test_tenant_nested_defaults_override(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "conditions_resolution": {
                    "defaults": {"allow_self_decline": False}
                }
            },
        )
        db = _FakeDB([eco])
        assert crp.get_default_bool(db, 42, "allow_self_decline") is False

    def test_unknown_key_returns_supplied_default(self):
        db = _FakeDB([])
        assert (
            crp.get_default_bool(db, 1, "fictional_knob", default=False)
            is False
        )


# ---------------------------------------------------------------------------
# get_default_int
# ---------------------------------------------------------------------------


class TestDefaultInt:
    def test_platform_default_used_when_no_tenant_override(self):
        db = _FakeDB([])
        # max_resolution_attempts: 3 in platform YAML
        assert (
            crp.get_default_int(db, 99, "max_resolution_attempts", default=99)
            == 3
        )

    def test_caller_default_when_unknown_key(self):
        db = _FakeDB([])
        assert (
            crp.get_default_int(db, 1, "fictional_int_knob", default=42)
            == 42
        )

    def test_tenant_top_level_override(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "conditions_resolution": {
                    "agent_self_reinitiation_cooling_off_hours": 48,
                }
            },
        )
        db = _FakeDB([eco])
        assert (
            crp.get_default_int(
                db, 42, "agent_self_reinitiation_cooling_off_hours",
                default=24,
            )
            == 48
        )

    def test_tenant_nested_defaults_override(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "conditions_resolution": {
                    "defaults": {
                        "agent_self_reinitiation_cooling_off_hours": 12,
                    }
                }
            },
        )
        db = _FakeDB([eco])
        assert (
            crp.get_default_int(
                db, 42, "agent_self_reinitiation_cooling_off_hours",
                default=24,
            )
            == 12
        )

    def test_string_int_coerced(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "conditions_resolution": {
                    "agent_self_reinitiation_cooling_off_hours": "6",
                }
            },
        )
        db = _FakeDB([eco])
        assert (
            crp.get_default_int(
                db, 42, "agent_self_reinitiation_cooling_off_hours",
                default=24,
            )
            == 6
        )

    def test_garbage_value_falls_through_to_platform_then_default(self):
        # Tenant has garbage; platform doesn't define this key;
        # caller default wins.
        eco = _FakeEcosystem(
            42,
            settings={
                "conditions_resolution": {"fictional_int_knob": "not_a_number"}
            },
        )
        db = _FakeDB([eco])
        assert (
            crp.get_default_int(db, 42, "fictional_int_knob", default=7)
            == 7
        )

    def test_bool_is_not_treated_as_int(self):
        """``isinstance(True, int)`` is True; reject bools so a config
        author who put ``true`` in an integer slot gets the default
        instead of a silent 1."""
        eco = _FakeEcosystem(
            42,
            settings={
                "conditions_resolution": {"max_resolution_attempts": True}
            },
        )
        db = _FakeDB([eco])
        # Bool is rejected → falls through to platform default (3)
        assert (
            crp.get_default_int(db, 42, "max_resolution_attempts", default=99)
            == 3
        )


# ---------------------------------------------------------------------------
# get_enforcement
# ---------------------------------------------------------------------------


class TestEnforcement:
    def test_default_enforced(self):
        db = _FakeDB([])
        assert crp.get_enforcement(db, 1) == "enforced"

    def test_tenant_log_only(self):
        eco = _FakeEcosystem(
            42, settings={"conditions_resolution": {"enforcement": "log_only"}},
        )
        db = _FakeDB([eco])
        assert crp.get_enforcement(db, 42) == "log_only"

    def test_tenant_garbage_value_falls_back(self):
        eco = _FakeEcosystem(
            42, settings={"conditions_resolution": {"enforcement": "nope"}},
        )
        db = _FakeDB([eco])
        assert crp.get_enforcement(db, 42) == "enforced"
