"""is_provider_healthy is the single root for the execution + background-task
gating surface (factory fail-fast, graph_executor turn guard, dispatcher,
ontology/summary tasks). It must report a provider as healthy when a donated pool
key is serving it via failover, even if the primary circuit is open/half-open —
otherwise the platform 'recovers' but the donated key never actually serves a turn.

Short-circuits on a healthy primary; fail-CLOSED when both primary and pool are down.
"""
from __future__ import annotations

import modules.services.provider_health_service as phs
import modules.services.provider_key_pool_service as pkps


def test_healthy_primary_short_circuits(monkeypatch):
    monkeypatch.setattr(phs.ProviderHealthService, "is_healthy", lambda self, p, m, e: True)
    # If the pool check were consulted here it would raise — proving the
    # short-circuit means the hot path never pays for it.
    def boom(provider, eco):
        raise AssertionError("pool check must not run on a healthy primary")

    monkeypatch.setattr(pkps, "provider_served_by_donated_pool", boom)
    assert phs.is_provider_healthy("openrouter", "x", 1) is True


def test_unhealthy_primary_but_pool_serves(monkeypatch):
    monkeypatch.setattr(phs.ProviderHealthService, "is_healthy", lambda self, p, m, e: False)
    monkeypatch.setattr(pkps, "provider_served_by_donated_pool", lambda provider, eco: True)
    assert phs.is_provider_healthy("openrouter", "x", 1) is True


def test_both_down_is_unhealthy(monkeypatch):
    monkeypatch.setattr(phs.ProviderHealthService, "is_healthy", lambda self, p, m, e: False)
    monkeypatch.setattr(pkps, "provider_served_by_donated_pool", lambda provider, eco: False)
    assert phs.is_provider_healthy("openrouter", "x", 1) is False


def test_pool_check_fail_closed(monkeypatch):
    monkeypatch.setattr(phs.ProviderHealthService, "is_healthy", lambda self, p, m, e: False)

    def boom(provider, eco):
        raise RuntimeError("pool down")

    monkeypatch.setattr(pkps, "provider_served_by_donated_pool", boom)
    assert phs.is_provider_healthy("openrouter", "x", 1) is False
