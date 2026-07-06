"""A drained donated pool is a MONEY reason — even when the surviving circuit
error reads as auth/probe_failure (broke primary) rather than a clean 402. So a
provider degradation flags provider_budget_active when the pool that would serve
this ecosystem is exhausted, which fires the "Donate to restore service" button.
A tenant with no donated key of its own is degraded for other reasons → not money.
"""
from __future__ import annotations

import modules.services.degradation_message_service as dms
import modules.services.provider_key_pool_service as pkps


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


def test_platform_eco_with_exhausted_pool_is_money(monkeypatch):
    monkeypatch.setattr(pkps, "has_pool_failover", lambda p, e: False)
    monkeypatch.setattr(pkps.ProviderKeyPoolService, "_inherits_platform_pool", lambda self: True)
    # eco 2 (platform) inherits the admin pool; an exhausted row exists → money.
    assert dms._donated_pool_money_exhausted(_DB((1,)), 2) is True


def test_admin_with_exhausted_pool_is_money(monkeypatch):
    monkeypatch.setattr(pkps, "has_pool_failover", lambda p, e: False)
    from modules.constants import ADMIN_ECOSYSTEM_ID
    assert dms._donated_pool_money_exhausted(_DB((1,)), ADMIN_ECOSYSTEM_ID) is True


def test_funded_pool_is_not_money(monkeypatch):
    monkeypatch.setattr(pkps, "has_pool_failover", lambda p, e: True)
    assert dms._donated_pool_money_exhausted(_DB((1,)), 1) is False


def test_tenant_without_own_exhausted_key_is_not_money(monkeypatch):
    monkeypatch.setattr(pkps, "has_pool_failover", lambda p, e: False)
    monkeypatch.setattr(pkps.ProviderKeyPoolService, "_inherits_platform_pool", lambda self: False)
    # tenant (eco 7), no exhausted row in its own scope → degraded for other
    # reasons (broke primary), not money.
    assert dms._donated_pool_money_exhausted(_DB(None), 7) is False


def test_fail_closed(monkeypatch):
    def boom(p, e):
        raise RuntimeError("pool down")

    monkeypatch.setattr(pkps, "has_pool_failover", boom)
    assert dms._donated_pool_money_exhausted(_DB((1,)), 1) is False
