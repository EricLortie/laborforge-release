"""A donated key with $0 balance is VALID (200 on /auth/key) but UNUSABLE (402 on
completion). It must be demoted to `exhausted`, or it keeps status='active' →
has_pool_failover stays True → the degradation monitor floors the provider score
and the out-of-money outage never surfaces (everything reads "operational" while
the platform is broke).
"""
from __future__ import annotations

from modules.services.provider_key_pool_service import (
    ProviderKeyPoolService,
    ResolvedPoolKey,
    _balance_exhausted,
)


class _Row:
    def __init__(self, id, status="active", balance=None, sid=None):
        self.id = id
        self.status = status
        self.balance_usd = balance
        self.secret_identifier = sid or f"sid{id}"
        self.secret_namespace = "ns"
        self.provider = "openrouter"
        self.last_checked_at = None
        self.priority = 100


def _service(rows, probe_results, *, fresh=False):
    svc = ProviderKeyPoolService(db=None, ecosystem_id=1)
    svc.is_enabled = lambda: True
    svc._selectable_rows = lambda provider: rows
    svc.list_pool = lambda provider=None: rows
    svc._resolve_secret = lambda ns, sid: "key-" + sid
    svc._is_fresh = lambda ts: fresh
    svc._to_resolved = lambda row, api_key, balance=None: ResolvedPoolKey(
        int(row.id), row.secret_identifier, api_key, row.provider, balance
    )
    recovered: list = []
    svc._record_health = lambda pool_id, balance: recovered.append(pool_id)
    failed: list = []

    def _mark_failed(sid, *, reason, detail=None):
        failed.append((sid, reason))
        for r in rows:
            if r.secret_identifier == sid:
                r.status = "exhausted" if reason.startswith("credit") else "auth_failed"

    svc.mark_failed = _mark_failed
    svc._probe_key = lambda provider, api_key: probe_results[api_key]
    return svc, failed, recovered


def test_balance_exhausted_predicate():
    assert _balance_exhausted(0) is True
    assert _balance_exhausted(-0.01) is True
    assert _balance_exhausted(0.5) is False
    assert _balance_exhausted(None) is False


def test_active_validated_key_demotes_zero_balance():
    svc, failed, _ = _service([_Row(1)], {"key-sid1": (True, 0.0)})
    assert svc.active_validated_key("openrouter") is None
    assert failed == [("sid1", "credit_exhausted")]


def test_active_validated_key_serves_funded():
    svc, failed, _ = _service([_Row(1)], {"key-sid1": (True, 4.2)})
    out = svc.active_validated_key("openrouter")
    assert out is not None and out.api_key == "key-sid1"
    assert failed == []


def test_active_validated_key_skips_fresh_zero_balance_then_demotes():
    # A fresh-active row whose KNOWN balance is 0 must not be trusted blindly;
    # it falls through to the probe, which confirms $0 and demotes it.
    svc, failed, _ = _service([_Row(1, balance=0.0)], {"key-sid1": (True, 0.0)}, fresh=True)
    assert svc.active_validated_key("openrouter") is None
    assert failed == [("sid1", "credit_exhausted")]


def test_health_check_demotes_exhausted_active_and_recovers_funded_down():
    active_zero = _Row(1, status="active", sid="a")
    down_funded = _Row(2, status="exhausted", sid="b")
    svc, failed, recovered = _service(
        [active_zero, down_funded], {"key-a": (True, 0.0), "key-b": (True, 7.0)}
    )
    res = svc.health_check(only_recoverable=True)
    assert ("a", "credit_exhausted") in failed   # active $0 → demoted
    assert 2 in recovered                          # down + funded → reactivated
    assert res["exhausted"] == 1 and res["reactivated"] == 1
