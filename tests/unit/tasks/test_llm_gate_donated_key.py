"""The shared LLM-backbone gate (consulted by the due-task dispatcher scan and
~15 background beat tasks) must treat the backbone as UP when a donated pool key
is serving the provider, even though the primary-key circuit is correctly open.

Otherwise a broke primary openrouter key makes every backbone-gated task skip
forever and the donated key never serves a single background turn.
"""
from __future__ import annotations

import modules.tasks._llm_gate as gate
import modules.services.provider_key_pool_service as pkps


class _Q:
    def __init__(self, row):
        self._row = row

    def filter(self, *a, **k):
        return self

    def first(self):
        return self._row


class _FakeDB:
    def __init__(self, row):
        self._row = row

    def query(self, *a, **k):
        return _Q(self._row)


def _reset_cache():
    gate._cache["ts"] = float("-inf")


def test_open_circuit_blocks_without_donated_pool(monkeypatch):
    _reset_cache()
    monkeypatch.setattr(pkps, "provider_served_by_donated_pool", lambda p, e: False)
    blocked, reason = gate.llm_backbone_blocked(db=_FakeDB(("openrouter", "open", "auth failure")))
    assert blocked is True
    assert "openrouter" in reason


def test_open_circuit_unblocked_when_donated_pool_serves(monkeypatch):
    _reset_cache()
    seen = {}

    def served(provider, ecosystem_id):
        seen["provider"] = provider
        seen["eco"] = ecosystem_id
        return True

    monkeypatch.setattr(pkps, "provider_served_by_donated_pool", served)
    blocked, reason = gate.llm_backbone_blocked(db=_FakeDB(("openrouter", "half_open", "probe_failure")))
    assert blocked is False
    assert reason == ""
    # The gate must consult the pool with the circuit's provider, platform-scoped.
    assert seen["provider"] == "openrouter"
    assert seen["eco"] is None


def test_closed_circuit_not_blocked(monkeypatch):
    _reset_cache()
    # No open/half_open provider-level row => first() returns None => not blocked,
    # and the pool override must not even be needed.
    def boom(provider, ecosystem_id):
        raise AssertionError("pool check must not run when the circuit is closed")

    monkeypatch.setattr(pkps, "provider_served_by_donated_pool", boom)
    blocked, reason = gate.llm_backbone_blocked(db=_FakeDB(None))
    assert blocked is False
    assert reason == ""
