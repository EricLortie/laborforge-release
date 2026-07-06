"""Regression test: embedding-dimension cache is process-wide, not per-instance.

`VectorProviderService._get_embedding_dimension` resolves an embedding model's
dimension by embedding a "dim-probe" token through the backbone, and its docstring
promises this fires "at most once per (ecosystem, model) pair per process". The
cache used to live on `self._dimension_cache` (per-instance), but a fresh
`VectorProviderService` is constructed for EVERY document during vectorization —
so the probe actually fired once per document. Under a reset-convergence burst
that re-saturated the embedding backbone on every doc and became a transient
failure point (a probe that lost the race returned no dimension →
`get_or_create_collection` returned None → the document failed with "Failed to get
or create collection").

The cache is now module-level, keyed by (ecosystem_id, embedding_model). These
tests pin that contract: the cache is shared across instances, isolated per
ecosystem, and the expensive probe is skipped on a cache hit.
"""

from __future__ import annotations

import modules.services.vector_provider_service as vps
from modules.services.vector_provider_service import VectorProviderService


def _svc(ecosystem_id):
    # Only the dimension-cache helpers are exercised; no DB work happens, so a
    # placeholder session is fine.
    return VectorProviderService(db=None, ecosystem_id=ecosystem_id)


def setup_function(_):
    # Isolate each test from process-wide cache state left by others.
    vps._dimension_cache_global.clear()


def test_cache_is_shared_across_instances():
    # Instance A (e.g. the service built for document 1) caches the dimension...
    a = _svc(ecosystem_id=3)
    a._set_cached_dimension("ollama:bge-m3", 1024)

    # ...and a *separate* instance for the same ecosystem+model (document 2) sees
    # it without re-probing. This is the whole fix: per-instance caching failed here.
    b = _svc(ecosystem_id=3)
    assert b._get_cached_dimension("ollama:bge-m3") == 1024


def test_cache_is_isolated_per_ecosystem():
    _svc(ecosystem_id=3)._set_cached_dimension("ollama:bge-m3", 1024)
    # A different ecosystem must not read ecosystem 3's cached value.
    assert _svc(ecosystem_id=7)._get_cached_dimension("ollama:bge-m3") is None


def test_cache_miss_returns_none():
    assert _svc(ecosystem_id=3)._get_cached_dimension("ollama:bge-m3") is None


def test_get_embedding_dimension_skips_probe_on_cache_hit(monkeypatch):
    # Force the resolution path past the "configured dimension" short-circuit so
    # the cache check is what answers.
    monkeypatch.setattr(
        VectorProviderService, "_get_configured_embedding_dimension", lambda self, model: None
    )
    # If the cache is consulted, the provider-probe machinery must never run.
    def _boom(self, *a, **k):
        raise AssertionError("probe ran despite a warm cache")
    monkeypatch.setattr(VectorProviderService, "_get_cached_provider_instance", _boom)

    # Warm the process-wide cache, then resolve from a brand-new instance.
    _svc(ecosystem_id=3)._set_cached_dimension("ollama:bge-m3", 1024)
    assert _svc(ecosystem_id=3)._get_embedding_dimension("ollama:bge-m3") == 1024


def test_cache_is_module_level_not_instance_attribute():
    # Guards against a regression back to `self._dimension_cache`.
    assert not hasattr(_svc(ecosystem_id=3), "_dimension_cache")
    assert isinstance(vps._dimension_cache_global, dict)
