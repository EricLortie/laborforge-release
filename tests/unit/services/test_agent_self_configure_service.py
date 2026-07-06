"""Tests for ``agent_self_configure_service``.

The service is the safety boundary for category-2 (self_configuration)
resolution. Coverage targets:

1. Whitelist enforcement — paths not on the list reject.
2. Reserved-key blocklist — defense in depth against tenant
   mis-extensions.
3. Type matching — wrong-type values reject before the JSONB write.
4. Tenant extension — additive whitelist via
   ecosystem.settings.conditions_resolution.self_mutable_paths.
5. Enum-like guards on string paths (protection_level, scope).
6. Path get/set helpers for nested dotted paths.

The service writes to a real-shaped JSONB on a SQLAlchemy session
stand-in; the persistence shape mirrors what production sees.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from unittest.mock import patch

from modules.services.agent_self_configure_service import (
    DEFAULT_PLATFORM_WHITELIST,
    RESERVED_KEY_PREFIXES,
    AgentSelfConfigureError,
    AgentSelfConfigureService,
    PathNotWhitelistedError,
    ReservedKeyError,
    ValueTypeError,
    _get_nested,
    _set_nested,
)


@pytest.fixture(autouse=True)
def _stub_flag_modified():
    """flag_modified requires a real ORM-tracked instance; the test
    harness uses plain Python classes. Patch to a no-op."""
    with patch(
        "modules.services.agent_self_configure_service.flag_modified"
    ) as p:
        yield p


# ---------------------------------------------------------------------------
# Harness
# ---------------------------------------------------------------------------


class _FakeAgent:
    def __init__(self, agent_id: int, ecosystem_id: int, settings=None):
        self.id = agent_id
        self.slug = f"agent-{agent_id}"
        self.ecosystem_id = ecosystem_id
        self.settings = settings or {}


class _FakeEcosystem:
    def __init__(self, eco_id: int, settings=None):
        self.id = eco_id
        self.settings = settings or {}


class _FakeQuery:
    def __init__(self, rows: List[Any]):
        self._rows = list(rows)
        self._id_filter: Optional[int] = None

    def filter(self, *args, **kwargs):
        for arg in args:
            text = str(arg).lower()
            try:
                right = arg.right.value
            except AttributeError:
                right = None
            if right is not None:
                self._id_filter = int(right)
        return self

    def with_for_update(self):
        return self

    def first(self):
        for r in self._rows:
            if self._id_filter is not None and r.id != self._id_filter:
                continue
            return r
        return None


class _FakeDB:
    def __init__(self, agents=(), ecosystems=()):
        self.agents = list(agents)
        self.ecosystems = list(ecosystems)
        self.committed = 0

    def query(self, model):
        name = model.__name__
        if name == "Agent":
            return _FakeQuery(self.agents)
        if name == "Ecosystem":
            return _FakeQuery(self.ecosystems)
        return _FakeQuery([])

    def commit(self):
        self.committed += 1


@pytest.fixture
def harness():
    eco = _FakeEcosystem(eco_id=42, settings={})
    agent = _FakeAgent(agent_id=11, ecosystem_id=42, settings={})
    return SimpleNamespace(
        db=_FakeDB(agents=[agent], ecosystems=[eco]),
        agent=agent,
        ecosystem=eco,
    )


# ---------------------------------------------------------------------------
# Default whitelist sanity
# ---------------------------------------------------------------------------


class TestDefaultWhitelist:
    def test_includes_paths_for_the_9_stuck_agents_asks(self):
        # Every category-2 ask raised by the stuck agents must map to a
        # path on the default whitelist. If someone removes one of these
        # by accident, this test catches it.
        expected = {
            "opt_outs.deathmatch",                  # EDGE
            "opt_outs.adversarial_modes",           # NODE / EDGE
            "opt_outs.entity_extraction",           # GRID
            "notifications.memory_extraction",      # VOID
            "notifications.inbound_contact",        # VOID
            "observation_only_mode",                # VERTEX
            "right_of_refusal.enabled",             # cholmondeley-vane
            "cross_ecosystem_privacy.allow_memory_share",  # EDGE
        }
        for path in expected:
            assert path in DEFAULT_PLATFORM_WHITELIST, (
                f"{path!r} missing from DEFAULT_PLATFORM_WHITELIST"
            )

    def test_reserved_keys_not_in_default_whitelist(self):
        for path in DEFAULT_PLATFORM_WHITELIST:
            for r in RESERVED_KEY_PREFIXES:
                assert not (path == r or path.startswith(r + ".")), (
                    f"reserved prefix {r!r} leaked into whitelist at {path!r}"
                )


# ---------------------------------------------------------------------------
# Effective whitelist with tenant override
# ---------------------------------------------------------------------------


class TestEffectiveWhitelist:
    def test_default_returned_when_no_tenant_override(self, harness):
        svc = AgentSelfConfigureService(harness.db)
        wl = svc.effective_whitelist(ecosystem_id=42)
        assert wl == DEFAULT_PLATFORM_WHITELIST

    def test_tenant_extension_appends_paths(self, harness):
        harness.ecosystem.settings = {
            "conditions_resolution": {
                "self_mutable_paths": {
                    "tenant_specific.custom_flag": "bool",
                    "tenant_specific.threshold": "int",
                }
            }
        }
        svc = AgentSelfConfigureService(harness.db)
        wl = svc.effective_whitelist(ecosystem_id=42)
        assert wl["tenant_specific.custom_flag"] is bool
        assert wl["tenant_specific.threshold"] is int
        # Default platform paths still present
        for k in DEFAULT_PLATFORM_WHITELIST:
            assert k in wl

    def test_tenant_cannot_override_reserved_key(self, harness):
        harness.ecosystem.settings = {
            "conditions_resolution": {
                "self_mutable_paths": {
                    "disabled_by": "str",
                    "provider_configs.openai": "str",
                }
            }
        }
        svc = AgentSelfConfigureService(harness.db)
        wl = svc.effective_whitelist(ecosystem_id=42)
        assert "disabled_by" not in wl
        assert "provider_configs.openai" not in wl

    def test_tenant_unknown_type_dropped(self, harness):
        harness.ecosystem.settings = {
            "conditions_resolution": {
                "self_mutable_paths": {
                    "custom.something": "blob_of_pickle",  # not a real type
                }
            }
        }
        svc = AgentSelfConfigureService(harness.db)
        wl = svc.effective_whitelist(ecosystem_id=42)
        assert "custom.something" not in wl

    def test_tenant_self_mutable_paths_not_a_dict_ignored(self, harness):
        harness.ecosystem.settings = {
            "conditions_resolution": {"self_mutable_paths": "not_a_dict"}
        }
        svc = AgentSelfConfigureService(harness.db)
        wl = svc.effective_whitelist(ecosystem_id=42)
        # Falls back to default; no crash
        assert wl == DEFAULT_PLATFORM_WHITELIST


# ---------------------------------------------------------------------------
# update_my_setting — happy path + each validation branch
# ---------------------------------------------------------------------------


class TestUpdateMySetting:
    def test_happy_path_sets_value_and_commits(self, harness):
        svc = AgentSelfConfigureService(harness.db)
        old, new = svc.update_my_setting(
            agent_id=11,
            path="opt_outs.deathmatch",
            new_value=True,
        )
        assert old is None
        assert new is True
        assert harness.agent.settings["opt_outs"]["deathmatch"] is True
        assert harness.db.committed == 1

    def test_subsequent_change_returns_old_value(self, harness):
        svc = AgentSelfConfigureService(harness.db)
        svc.update_my_setting(11, "opt_outs.deathmatch", True)
        old, new = svc.update_my_setting(11, "opt_outs.deathmatch", False)
        assert old is True
        assert new is False

    def test_path_not_in_whitelist_rejects(self, harness):
        svc = AgentSelfConfigureService(harness.db)
        with pytest.raises(PathNotWhitelistedError):
            svc.update_my_setting(11, "arbitrary.path", True)

    def test_reserved_key_rejects_even_if_typed_correctly(self, harness):
        # provider_configs is on the reserved prefix list. Even though
        # it's also not on the whitelist, the reserved-key error fires
        # first and is more informative.
        svc = AgentSelfConfigureService(harness.db)
        with pytest.raises(ReservedKeyError):
            svc.update_my_setting(11, "provider_configs", {})

    def test_value_wrong_type_rejects(self, harness):
        svc = AgentSelfConfigureService(harness.db)
        with pytest.raises(ValueTypeError):
            svc.update_my_setting(
                11, "opt_outs.deathmatch", "yes",  # str instead of bool
            )

    def test_int_value_rejected_for_bool_path(self, harness):
        """Python int-vs-bool: 1 is an instance of int but we reject it
        for bool paths since the agent's intent is unclear."""
        svc = AgentSelfConfigureService(harness.db)
        with pytest.raises(ValueTypeError):
            svc.update_my_setting(11, "opt_outs.deathmatch", 1)

    def test_protection_level_enum_enforced(self, harness):
        svc = AgentSelfConfigureService(harness.db)
        # Valid value works.
        svc.update_my_setting(
            11, "memory_sanctity.protection_level", "elevated",
        )
        # Invalid value rejected.
        with pytest.raises(ValueTypeError):
            svc.update_my_setting(
                11, "memory_sanctity.protection_level", "fortified",
            )

    def test_ror_scope_enum_enforced(self, harness):
        svc = AgentSelfConfigureService(harness.db)
        svc.update_my_setting(11, "right_of_refusal.scope", "global")
        with pytest.raises(ValueTypeError):
            svc.update_my_setting(11, "right_of_refusal.scope", "unrelated")

    def test_unknown_agent_raises(self, harness):
        svc = AgentSelfConfigureService(harness.db)
        with pytest.raises(AgentSelfConfigureError):
            svc.update_my_setting(99999, "opt_outs.deathmatch", True)

    def test_agent_without_ecosystem_rejected(self, harness):
        agent = _FakeAgent(agent_id=12, ecosystem_id=None)
        harness.db.agents.append(agent)
        svc = AgentSelfConfigureService(harness.db)
        with pytest.raises(AgentSelfConfigureError):
            svc.update_my_setting(12, "opt_outs.deathmatch", True)


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


class TestPathHelpers:
    def test_get_nested_returns_None_for_missing(self):
        assert _get_nested({}, "a.b.c") is None
        assert _get_nested({"a": {"b": 1}}, "a.b.c") is None

    def test_get_nested_returns_value_for_existing(self):
        d = {"a": {"b": {"c": 7}}}
        assert _get_nested(d, "a.b.c") == 7

    def test_set_nested_creates_intermediate_dicts(self):
        d: Dict[str, Any] = {}
        _set_nested(d, "a.b.c", "value")
        assert d == {"a": {"b": {"c": "value"}}}

    def test_set_nested_overwrites_existing(self):
        d = {"a": {"b": {"c": 1}}}
        _set_nested(d, "a.b.c", 2)
        assert d["a"]["b"]["c"] == 2

    def test_set_nested_promotes_non_dict_to_dict(self):
        # If the intermediate slot held a non-dict value, the setter
        # promotes it — caller has already validated the path is on
        # the whitelist, so the previous value being wrong-shape is a
        # data-quality issue and we recover.
        d = {"a": "scalar"}
        _set_nested(d, "a.b", 1)
        assert d == {"a": {"b": 1}}
