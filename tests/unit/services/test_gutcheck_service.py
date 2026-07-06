"""Unit tests for GutcheckService — the curated instinct-panel orchestrator.

These tests are deterministic and never hit a real DB, LLM, or Redis. They
exercise the parts that carry the security + correctness contract:

- cross-ecosystem availability isolation (the pure predicate),
- selection resolution (explicit / profile / default, cap, skipped),
- result caching (hit/miss, only ``ok`` verdicts cached),
- fail-soft per-verdict behaviour,
- and that every per-instinct call is billed to the CALLER ecosystem.
"""

from __future__ import annotations

import sys
import types
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

# ``modules.cache_manager`` does ``import redis`` at module load. The Docker test
# image ships redis-py, but a bare host may not — and these tests never touch a
# real Redis (the cache is monkeypatched). Stub the module so the import resolves
# either way; if redis IS installed this is a no-op.
if "redis" not in sys.modules:
    try:  # pragma: no cover - environment dependent
        import redis  # noqa: F401
    except ModuleNotFoundError:  # pragma: no cover - environment dependent
        sys.modules["redis"] = types.ModuleType("redis")

from modules.services import gutcheck_service as gc
from modules.services.gutcheck_service import GutcheckService, GutcheckResult


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #


def _instinct(slug, *, kind=None, eco=99, platform=False, enabled=True, reflex=True):
    """A fake reflex-instinct Agent row."""
    return SimpleNamespace(
        slug=slug,
        name=slug.title(),
        persona=f"{slug} persona",
        enabled=enabled,
        is_platform_agent=platform,
        ecosystem_id=eco,
        settings={"instinct": {"kind": kind or slug, "reflex": reflex,
                               "tier": "background"}},
        tags=["instinct"],
        updated_at=datetime(2026, 6, 29, tzinfo=timezone.utc),
    )


def _service(ecosystem_id=2, *, bundled=None):
    svc = GutcheckService(db=MagicMock(), ecosystem_id=ecosystem_id)
    if bundled is not None:
        svc._bundled = bundled
    return svc


# Real instinct kinds that have reflex contracts in the registry.
PLATFORM_KINDS = ["gonogo", "gatekeeper", "shipit", "onvoice", "sentiment"]


# --------------------------------------------------------------------------- #
# Availability / cross-ecosystem isolation
# --------------------------------------------------------------------------- #


class TestAvailabilityPredicate:
    def test_platform_instinct_cascades_to_any_ecosystem(self):
        a = _instinct("gonogo", platform=True, eco=1)
        assert GutcheckService.is_available_to(a, ecosystem_id=2) is True
        assert GutcheckService.is_available_to(a, ecosystem_id=7) is True

    def test_own_tenant_instinct_is_available(self):
        a = _instinct("house-style", kind="onvoice", platform=False, eco=2)
        assert GutcheckService.is_available_to(a, ecosystem_id=2) is True

    def test_other_tenants_instinct_is_isolated(self):
        # ecosystem 3's private instinct must be invisible to ecosystem 2
        a = _instinct("rival-secret", kind="gatekeeper", platform=False, eco=3)
        assert GutcheckService.is_available_to(a, ecosystem_id=2) is False

    def test_admin_agent_never_participates(self):
        a = _instinct("admin", kind="gonogo", platform=True, eco=1)
        assert GutcheckService.is_available_to(a, ecosystem_id=2) is False

    def test_disabled_instinct_excluded(self):
        a = _instinct("gonogo", platform=True, enabled=False)
        assert GutcheckService.is_available_to(a, ecosystem_id=2) is False

    def test_non_instinct_excluded(self):
        a = SimpleNamespace(slug="researcher", name="R", persona="p", enabled=True,
                            is_platform_agent=True, ecosystem_id=1, settings={},
                            tags=[], updated_at=None)
        assert GutcheckService.is_available_to(a, ecosystem_id=2) is False

    def test_non_reflex_instinct_excluded(self):
        # the capable-end instinct (Bot) has reflex disabled
        a = _instinct("bot", kind="gonogo", platform=True, reflex=False)
        assert GutcheckService.is_available_to(a, ecosystem_id=2) is False

    def test_available_instincts_applies_predicate_over_query(self):
        rows = [
            _instinct("gonogo", platform=True, eco=1),
            _instinct("admin", kind="gonogo", platform=True, eco=1),  # excluded
            _instinct("rival", kind="shipit", platform=False, eco=3),  # excluded
            _instinct("mine", kind="onvoice", platform=False, eco=2),  # included
        ]
        svc = _service(ecosystem_id=2)
        svc.db.query.return_value.filter.return_value.all.return_value = rows
        got = {a.slug for a in svc.available_instincts()}
        assert got == {"gonogo", "mine"}


# --------------------------------------------------------------------------- #
# Profile / config resolution
# --------------------------------------------------------------------------- #


class TestProfileResolution:
    def test_bundled_profiles_used_when_no_override(self):
        svc = _service(bundled={"profiles": {"qa": ["shipit", "onvoice"]},
                               "default_profile": "qa"})
        svc._get_setting = lambda key, default=None: default  # no overrides
        assert svc.resolve_profiles() == {"qa": ["shipit", "onvoice"]}
        assert svc.resolve_default_profile() == "qa"

    def test_cascading_override_merges_per_key(self):
        svc = _service(bundled={"profiles": {"qa": ["shipit"], "decision": ["gonogo"]}})

        def fake_setting(key, default=None):
            if key == gc.SETTING_PROFILES:
                return {"qa": ["onvoice", "sentiment"]}  # overrides qa, keeps decision
            return default

        svc._get_setting = fake_setting
        profiles = svc.resolve_profiles()
        assert profiles["qa"] == ["onvoice", "sentiment"]
        assert profiles["decision"] == ["gonogo"]

    def test_max_instincts_none_means_no_cap(self):
        svc = _service(bundled={"max_instincts": None})
        svc._get_setting = lambda key, default=None: default
        assert svc.resolve_max_instincts() is None

    def test_max_instincts_override_wins(self):
        svc = _service(bundled={"max_instincts": 5})
        svc._get_setting = lambda key, default=None: 2 if key == gc.SETTING_MAX_INSTINCTS else default
        assert svc.resolve_max_instincts() == 2

    def test_cache_ttl_zero_disables(self):
        svc = _service(bundled={"cache_ttl_seconds": 0})
        svc._get_setting = lambda key, default=None: default
        assert svc.resolve_cache_ttl() is None


# --------------------------------------------------------------------------- #
# Selection
# --------------------------------------------------------------------------- #


class TestSelection:
    def _svc(self):
        svc = _service(bundled={"profiles": {"qa": ["shipit", "onvoice", "gonogo"]},
                               "default_profile": "qa", "max_instincts": None})
        svc._get_setting = lambda key, default=None: default
        return svc

    def test_explicit_selection_intersects_available(self):
        svc = self._svc()
        out = svc.resolve_selection(
            available_slugs=["shipit", "onvoice"],
            instincts=["shipit", "nope"],
        )
        assert out["selected"] == ["shipit"]
        assert {"slug": "nope", "reason": "not_available"} in out["skipped"]
        assert out["error"] is None

    def test_explicit_with_nothing_available_errors(self):
        svc = self._svc()
        out = svc.resolve_selection(available_slugs=["shipit"], instincts=["nope"])
        assert out["selected"] == []
        assert out["error"] == "no_available_instincts_selected"

    def test_profile_selection(self):
        svc = self._svc()
        out = svc.resolve_selection(
            available_slugs=["shipit", "onvoice", "gonogo"], profile="qa")
        assert out["selected"] == ["shipit", "onvoice", "gonogo"]
        assert out["profile"] == "qa"

    def test_default_profile_when_unspecified(self):
        svc = self._svc()
        out = svc.resolve_selection(available_slugs=["shipit", "onvoice", "gonogo"])
        assert out["profile"] == "qa"
        assert out["selected"] == ["shipit", "onvoice", "gonogo"]

    def test_unknown_profile_errors(self):
        svc = self._svc()
        out = svc.resolve_selection(available_slugs=["shipit"], profile="bogus")
        assert out["error"] == "unknown_profile:bogus"

    def test_cap_moves_overflow_to_skipped(self):
        svc = _service(bundled={"profiles": {"qa": ["shipit", "onvoice", "gonogo"]},
                               "default_profile": "qa", "max_instincts": 2})
        svc._get_setting = lambda key, default=None: default
        out = svc.resolve_selection(
            available_slugs=["shipit", "onvoice", "gonogo"], profile="qa")
        assert out["selected"] == ["shipit", "onvoice"]
        assert {"slug": "gonogo", "reason": "over_max_instincts"} in out["skipped"]

    def test_duplicate_explicit_slugs_collapsed(self):
        svc = self._svc()
        out = svc.resolve_selection(
            available_slugs=["shipit"], instincts=["shipit", "shipit"])
        assert out["selected"] == ["shipit"]


# --------------------------------------------------------------------------- #
# Run: caching, parallelism, billing, fail-soft
# --------------------------------------------------------------------------- #


class _FakeCache:
    def __init__(self):
        self.store = {}
        self.sets = []

    def build_key(self, *parts):
        return ":".join(str(p) for p in parts)

    def get_json(self, key):
        return self.store.get(key)

    def set_json(self, key, data, ttl=3600):
        self.store[key] = data
        self.sets.append((key, ttl))
        return True


@pytest.fixture
def patched_run(monkeypatch):
    """Patch the cache + invoke_instinct that ``run`` imports lazily."""
    cache = _FakeCache()
    monkeypatch.setattr("modules.cache_manager.cache_manager", cache, raising=False)

    calls = []

    def fake_invoke(session, slug, typed_input, **kwargs):
        calls.append({"slug": slug, "input": typed_input, **kwargs})
        return SimpleNamespace(to_dict=lambda: {
            "ok": True, "slug": slug, "kind": slug,
            "output": {"verdict": "ok"}, "error": None, "latency_ms": 1,
        })

    monkeypatch.setattr(
        "modules.services.instinct_service.invoke_instinct", fake_invoke, raising=False
    )
    # Avoid touching the timeline emitter / DB.
    monkeypatch.setattr(GutcheckService, "_emit_event", lambda *a, **k: None)
    return cache, calls


def _service_with_available(slugs, ecosystem_id=2, **bundled):
    svc = _service(ecosystem_id=ecosystem_id,
                   bundled={"profiles": {"qa": slugs}, "default_profile": "qa",
                            "max_instincts": None, "cache_ttl_seconds": 300,
                            **bundled})
    svc._get_setting = lambda key, default=None: default
    svc.available_instincts = lambda: [_instinct(s, platform=True, eco=1) for s in slugs]
    return svc


class TestRun:
    def test_runs_selected_and_bills_caller_ecosystem(self, patched_run):
        cache, calls = patched_run
        svc = _service_with_available(["shipit", "onvoice"], ecosystem_id=42)
        res = svc.run(target={"text": "hi"}, caller_agent_id=7, caller_conversation_id=9)

        assert isinstance(res, GutcheckResult)
        assert res.ran == 2 and res.cached == 0
        assert {v["slug"] for v in res.verdicts} == {"shipit", "onvoice"}
        # every per-instinct call billed to the CALLER ecosystem, with caller ctx
        assert all(c["billing_ecosystem_id"] == 42 for c in calls)
        assert all(c["caller_agent_id"] == 7 for c in calls)
        assert all(c["caller_conversation_id"] == 9 for c in calls)

    def test_scalar_target_is_wrapped(self, patched_run):
        _cache, calls = patched_run
        svc = _service_with_available(["shipit"])
        svc.run(target="just a string")
        assert calls[0]["input"] == {"content": "just a string"}

    def test_second_run_hits_cache(self, patched_run):
        cache, calls = patched_run
        svc = _service_with_available(["shipit", "onvoice"])
        svc.run(target={"text": "hi"})
        assert len(calls) == 2
        # identical input → fully cached, no new invocations
        res2 = svc.run(target={"text": "hi"})
        assert len(calls) == 2
        assert res2.cached == 2 and res2.ran == 0
        assert all(v["cached"] for v in res2.verdicts)

    def test_changed_input_misses_cache(self, patched_run):
        _cache, calls = patched_run
        svc = _service_with_available(["shipit"])
        svc.run(target={"text": "a"})
        svc.run(target={"text": "b"})
        assert len(calls) == 2

    def test_failed_verdict_not_cached(self, patched_run, monkeypatch):
        cache, _calls = patched_run

        def failing_invoke(session, slug, typed_input, **kwargs):
            return SimpleNamespace(to_dict=lambda: {
                "ok": False, "slug": slug, "kind": slug,
                "error": "contract_violation", "output": None,
            })

        monkeypatch.setattr(
            "modules.services.instinct_service.invoke_instinct",
            failing_invoke, raising=False,
        )
        svc = _service_with_available(["shipit"])
        res = svc.run(target={"text": "hi"})
        assert res.verdicts[0]["ok"] is False
        assert cache.sets == []  # nothing cached

    def test_invoke_exception_is_fail_soft(self, patched_run, monkeypatch):
        cache, _calls = patched_run

        def boom(session, slug, typed_input, **kwargs):
            raise RuntimeError("provider down")

        monkeypatch.setattr(
            "modules.services.instinct_service.invoke_instinct", boom, raising=False
        )
        svc = _service_with_available(["shipit", "onvoice"])
        res = svc.run(target={"text": "hi"})
        assert len(res.verdicts) == 2
        assert all(v["ok"] is False for v in res.verdicts)
        assert all("invocation_failed" in v["error"] for v in res.verdicts)

    def test_caching_disabled_when_ttl_zero(self, patched_run):
        cache, calls = patched_run
        svc = _service_with_available(["shipit"], cache_ttl_seconds=0)
        svc.run(target={"text": "hi"})
        svc.run(target={"text": "hi"})
        assert len(calls) == 2  # ran both times
        assert cache.sets == []

    def test_unknown_profile_returns_error_without_running(self, patched_run):
        _cache, calls = patched_run
        svc = _service_with_available(["shipit"])
        res = svc.run(target={"text": "hi"}, profile="nope")
        assert res.error == "unknown_profile:nope"
        assert calls == []


class TestConstruction:
    def test_requires_ecosystem(self):
        with pytest.raises(ValueError):
            GutcheckService(db=MagicMock(), ecosystem_id=None)
