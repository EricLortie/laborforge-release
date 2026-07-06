"""The donated-key failover must trigger on the PERSISTENT circuit breaker, not
just the ephemeral 60s in-process cooldown — otherwise a quiet platform lapses
back to the broke primary between calls once the cooldown expires (observed live:
a recovered platform froze after its catch-up burst drained).
"""
from __future__ import annotations

import modules.services.provider_key_pool_service as pkps
from modules.services.provider_key_pool_service import apply_donated_key_failover


class _FakePool:
    def __init__(self, enabled=True, key="DONATED_KEY"):
        self._enabled = enabled
        self._key = key

    def is_enabled(self):
        return self._enabled

    def active_validated_key(self, provider):
        return self._key


def test_failover_on_open_circuit_even_when_cooldown_expired():
    # The fix: cooldown lapsed (False) but the circuit is open -> still failover.
    out = apply_donated_key_failover(
        None, 1, "openrouter",
        in_failover_check=lambda p: False,
        circuit_check=lambda db, p, e: True,
        pool=_FakePool(),
    )
    assert out == "DONATED_KEY"


def test_failover_on_cooldown_when_circuit_closed():
    out = apply_donated_key_failover(
        None, 1, "openrouter",
        in_failover_check=lambda p: True,
        circuit_check=lambda db, p, e: False,
        pool=_FakePool(),
    )
    assert out == "DONATED_KEY"


def test_no_failover_when_neither_signal():
    out = apply_donated_key_failover(
        None, 1, "openrouter",
        in_failover_check=lambda p: False,
        circuit_check=lambda db, p, e: False,
        pool=_FakePool(),
    )
    assert out is None


def test_no_failover_when_disabled_even_if_circuit_open():
    out = apply_donated_key_failover(
        None, 1, "openrouter",
        in_failover_check=lambda p: False,
        circuit_check=lambda db, p, e: True,
        pool=_FakePool(enabled=False),
    )
    assert out is None


def test_non_failover_provider_ignored():
    out = apply_donated_key_failover(
        None, 1, "anthropic",
        in_failover_check=lambda p: True,
        circuit_check=lambda db, p, e: True,
        pool=_FakePool(),
    )
    assert out is None


# --- _provider_circuit_in_failover ---

class _Q:
    def __init__(self, row):
        self._row = row

    def filter(self, *a, **k):
        return self

    def first(self):
        return self._row


class _DB:
    def __init__(self, row):
        self._row = row

    def query(self, *a, **k):
        return _Q(self._row)


def test_circuit_helper_true_when_open_row_exists():
    assert pkps._provider_circuit_in_failover(_DB((123,)), "openrouter", 1) is True


def test_circuit_helper_false_when_no_row():
    assert pkps._provider_circuit_in_failover(_DB(None), "openrouter", 1) is False
