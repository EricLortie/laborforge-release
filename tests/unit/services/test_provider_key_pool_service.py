"""Tests for ProviderKeyPoolService — the deterministic donated-key engine.

The DB-touching bits are isolated into small helpers, so the
selection/rotation logic is tested by patching those (no live DB, no fragile
clause-sniffing). Intake + status are tested against a minimal fake session.
See docs/architecture/DONATED_KEY_POOL.md.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.services.provider_key_pool_service import (
    ProviderKeyPoolService,
    ResolvedPoolKey,
    apply_donated_key_failover,
)


# ---------------------------------------------------------------------------
# Minimal fake session — ignores filters (the test controls the row set) so
# there's no dependency on SQLAlchemy clause introspection.
# ---------------------------------------------------------------------------
class _FakeQ:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *a, **k):
        return self

    def order_by(self, *a, **k):
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None


class _FakeDB:
    def __init__(self, rows=None):
        self._rows = list(rows or [])
        self.added = []
        self.committed = 0

    def query(self, *a, **k):
        return _FakeQ(self._rows)

    def add(self, obj):
        if not getattr(obj, "id", None):
            obj.id = 1000 + len(self.added)
        self.added.append(obj)

    def commit(self):
        self.committed += 1

    def refresh(self, obj):
        pass


def _row(ident, *, priority=100, balance=None, status="active", provider="openrouter", rid=None, last_checked_at=None):
    return SimpleNamespace(
        id=rid if rid is not None else abs(hash(ident)) % 10000,
        ecosystem_id=1,
        provider=provider,
        secret_namespace="donated_llm_keys",
        secret_identifier=ident,
        status=status,
        priority=priority,
        balance_usd=balance,
        donor_label=None,
        last_checked_at=last_checked_at,
        last_used_at=None,
        last_error=None,
    )


def _svc(db=None, ecosystem_id=1, cred=None):
    factory = (lambda _db, _eco: cred) if cred is not None else None
    return ProviderKeyPoolService(db or _FakeDB(), ecosystem_id, credential_service_factory=factory)


# ---------------------------------------------------------------------------
# active_key — selection
# ---------------------------------------------------------------------------

def test_active_key_returns_best_resolvable():
    svc = _svc()
    svc.is_enabled = lambda: True
    svc._selectable_rows = lambda provider: [_row("a"), _row("b")]
    svc._resolve_secret = lambda ns, ident: {"a": "key-a", "b": "key-b"}.get(ident)

    got = svc.active_key("openrouter")
    assert isinstance(got, ResolvedPoolKey)
    assert got.secret_identifier == "a"
    assert got.api_key == "key-a"


def test_active_key_skips_unresolvable_secret():
    svc = _svc()
    svc.is_enabled = lambda: True
    svc._selectable_rows = lambda provider: [_row("a"), _row("b")]
    # First key's secret is missing (revoked/deleted) -> fall through to next.
    svc._resolve_secret = lambda ns, ident: None if ident == "a" else "key-b"

    got = svc.active_key("openrouter")
    assert got is not None and got.secret_identifier == "b"


def test_active_key_none_when_disabled():
    svc = _svc()
    svc.is_enabled = lambda: False
    svc._selectable_rows = lambda provider: [_row("a")]
    svc._resolve_secret = lambda ns, ident: "key-a"
    assert svc.active_key("openrouter") is None


def test_active_key_none_when_pool_empty():
    svc = _svc()
    svc.is_enabled = lambda: True
    svc._selectable_rows = lambda provider: []
    assert svc.active_key("openrouter") is None


# ---------------------------------------------------------------------------
# _selectable_rows — deterministic ordering
# ---------------------------------------------------------------------------

def test_selectable_rows_orders_by_priority_then_balance_nulls_last():
    rows = [
        _row("low_prio_high_bal", priority=200, balance=999, rid=1),
        _row("hi_prio_null_bal", priority=10, balance=None, rid=2),
        _row("hi_prio_big_bal", priority=10, balance=500, rid=3),
        _row("hi_prio_small_bal", priority=10, balance=5, rid=4),
    ]
    svc = _svc(_FakeDB(rows))
    ordered = [r.secret_identifier for r in svc._selectable_rows("openrouter")]
    # priority 10 group first, within it most-credits-first then NULL last;
    # priority 200 last.
    assert ordered == ["hi_prio_big_bal", "hi_prio_small_bal", "hi_prio_null_bal", "low_prio_high_bal"]


# ---------------------------------------------------------------------------
# rotate — deterministic failover
# ---------------------------------------------------------------------------

def test_rotate_marks_failed_and_returns_next():
    db = _FakeDB()
    svc = _svc(db)
    svc.mark_failed = MagicMock()
    nxt = ResolvedPoolKey(pool_id=7, secret_identifier="b", api_key="key-b", provider="openrouter", balance_usd=50.0)
    svc.active_key = MagicMock(return_value=nxt)
    svc._mark_used = MagicMock()

    got = svc.rotate("openrouter", failed_secret_identifier="a", reason="credit_exhaustion_402")

    assert got is nxt
    svc.mark_failed.assert_called_once()
    assert svc.mark_failed.call_args.kwargs["reason"] == "credit_exhaustion_402"
    # a rotation event (from a -> b) was recorded
    events = [o for o in db.added if o.__class__.__name__ == "ProviderKeyRotationEvent"]
    assert len(events) == 1 and events[0].from_ref == "a" and events[0].to_ref == "b"


def test_rotate_primary_failure_has_no_failed_id():
    db = _FakeDB()
    svc = _svc(db)
    svc.mark_failed = MagicMock()
    nxt = ResolvedPoolKey(pool_id=7, secret_identifier="b", api_key="key-b", provider="openrouter", balance_usd=None)
    svc.active_key = MagicMock(return_value=nxt)
    svc._mark_used = MagicMock()

    got = svc.rotate("openrouter", failed_secret_identifier=None, reason="credit_exhaustion_402")

    assert got is nxt
    svc.mark_failed.assert_not_called()  # no pool row to demote when the primary failed
    events = [o for o in db.added if o.__class__.__name__ == "ProviderKeyRotationEvent"]
    assert events[0].from_ref == "primary" and events[0].to_ref == "b"


def test_rotate_returns_none_when_queue_dry():
    db = _FakeDB()
    svc = _svc(db)
    svc.mark_failed = MagicMock()
    svc.active_key = MagicMock(return_value=None)

    got = svc.rotate("openrouter", failed_secret_identifier="a", reason="auth_failure_401")

    assert got is None
    svc.mark_failed.assert_called_once()
    # no promotion event when there's nothing to rotate to
    events = [o for o in db.added if o.__class__.__name__ == "ProviderKeyRotationEvent"]
    assert events == []


# ---------------------------------------------------------------------------
# mark_failed — status mapping
# ---------------------------------------------------------------------------

def test_mark_failed_credit_reason_sets_exhausted():
    row = _row("a", status="active")
    db = _FakeDB([row])
    svc = _svc(db)
    svc.mark_failed("a", reason="credit_exhaustion_402", detail="insufficient credits")
    assert row.status == "exhausted"
    assert db.committed >= 1


def test_mark_failed_auth_reason_sets_auth_failed():
    row = _row("a", status="active")
    db = _FakeDB([row])
    svc = _svc(db)
    svc.mark_failed("a", reason="auth_failure_401")
    assert row.status == "auth_failed"


# ---------------------------------------------------------------------------
# record_donation — intake
# ---------------------------------------------------------------------------

def test_record_donation_stores_secret_and_enqueues_row():
    db = _FakeDB()
    cred = MagicMock()
    svc = _svc(db, cred=cred)

    row = svc.record_donation("openrouter", "sk-or-xyz", donor_label="Ada", balance_usd=12.5)

    # secret stored encrypted (pointer only on the row)
    cred.store_credential.assert_called_once()
    assert cred.store_credential.call_args.kwargs["values"] == {"api_key": "sk-or-xyz"}
    # a pool row was enqueued, active, with the donor + balance + a secret_ref
    pool_rows = [o for o in db.added if o.__class__.__name__ == "ProviderKeyPool"]
    assert len(pool_rows) == 1
    assert row.status == "active"
    assert row.provider == "openrouter"
    assert row.donor_label == "Ada"
    assert float(row.balance_usd) == 12.5
    assert row.secret_namespace == "donated_llm_keys" and row.secret_identifier


# ---------------------------------------------------------------------------
# is_enabled — per-ecosystem toggle
# ---------------------------------------------------------------------------

class _FakeCCM:
    """Stand-in for CascadingConfigManager: returns `value`, or the passed
    default when `value` is None (mirrors get_setting's cascade-to-default)."""
    value = None

    def __init__(self, db):
        pass

    def get_setting(self, ecosystem_id, setting_name, default=None):
        assert setting_name == "donated_keys.enabled"
        return _FakeCCM.value if _FakeCCM.value is not None else default


def test_is_enabled_resolves_via_cascading_config_default_on(monkeypatch):
    monkeypatch.setattr("modules.cascading_config.CascadingConfigManager", _FakeCCM)
    svc = ProviderKeyPoolService(_FakeDB(), 1)
    # Nothing set anywhere -> cascades to the hardcoded default (enabled).
    _FakeCCM.value = None
    assert svc.is_enabled() is True


def test_is_enabled_resolves_via_cascading_config_explicit(monkeypatch):
    monkeypatch.setattr("modules.cascading_config.CascadingConfigManager", _FakeCCM)
    svc = ProviderKeyPoolService(_FakeDB(), 7)
    _FakeCCM.value = False
    assert svc.is_enabled() is False
    _FakeCCM.value = True
    assert svc.is_enabled() is True


def test_get_config_reports_inherited_when_no_override(monkeypatch):
    eco = SimpleNamespace(id=5, settings={})
    svc = ProviderKeyPoolService(_FakeDB([eco]), 5)
    monkeypatch.setattr(svc, "is_enabled", lambda: True)
    cfg = svc.get_config()
    assert cfg == {"enabled": True, "inherited": True, "default_enabled": True}


def test_get_config_detects_own_override(monkeypatch):
    eco = SimpleNamespace(id=5, settings={"donated_keys": {"enabled": False}})
    svc = ProviderKeyPoolService(_FakeDB([eco]), 5)
    monkeypatch.setattr(svc, "is_enabled", lambda: False)
    cfg = svc.get_config()
    assert cfg["inherited"] is False
    assert cfg["enabled"] is False
    assert cfg["default_enabled"] is True


# ---------------------------------------------------------------------------
# active_validated_key — the failover cascade (Phase 1b)
# ---------------------------------------------------------------------------

def test_active_validated_key_returns_first_passing_probe():
    svc = _svc()
    svc.is_enabled = lambda: True
    svc._selectable_rows = lambda provider: [_row("a", status="untested"), _row("b", status="untested")]
    svc._resolve_secret = lambda ns, ident: f"key-{ident}"
    svc._probe_key = MagicMock(return_value=(True, 7.5))
    svc._record_health = MagicMock()

    got = svc.active_validated_key("openrouter")
    assert got is not None
    assert got.secret_identifier == "a" and got.api_key == "key-a"
    assert got.balance_usd == 7.5
    svc._record_health.assert_called_once()


def test_active_validated_key_cascades_past_dead_key():
    svc = _svc()
    svc.is_enabled = lambda: True
    svc._selectable_rows = lambda provider: [_row("a", status="untested"), _row("b", status="untested")]
    svc._resolve_secret = lambda ns, ident: f"key-{ident}"
    # first probe fails -> demote + advance; second passes
    svc._probe_key = MagicMock(side_effect=[(False, None), (True, None)])
    svc._record_health = MagicMock()
    svc.mark_failed = MagicMock()

    got = svc.active_validated_key("openrouter")
    assert got is not None and got.secret_identifier == "b"
    svc.mark_failed.assert_called_once()
    assert svc.mark_failed.call_args.kwargs["reason"] == "health_check_failed"


def test_active_validated_key_trusts_fresh_active_without_probing():
    svc = _svc()
    svc.is_enabled = lambda: True
    fresh = _row("a", status="active", last_checked_at=datetime.now(timezone.utc))
    svc._selectable_rows = lambda provider: [fresh]
    svc._resolve_secret = lambda ns, ident: "key-a"
    svc._probe_key = MagicMock()  # must NOT be called for a fresh active key

    got = svc.active_validated_key("openrouter")
    assert got is not None and got.secret_identifier == "a"
    svc._probe_key.assert_not_called()


def test_active_validated_key_reprobes_stale_active():
    svc = _svc()
    svc.is_enabled = lambda: True
    stale = _row("a", status="active", last_checked_at=datetime.now(timezone.utc) - timedelta(hours=1))
    svc._selectable_rows = lambda provider: [stale]
    svc._resolve_secret = lambda ns, ident: "key-a"
    svc._probe_key = MagicMock(return_value=(True, None))
    svc._record_health = MagicMock()

    got = svc.active_validated_key("openrouter")
    assert got is not None
    svc._probe_key.assert_called_once()


def test_active_validated_key_none_when_disabled():
    svc = _svc()
    svc.is_enabled = lambda: False
    svc._selectable_rows = lambda provider: [_row("a")]
    assert svc.active_validated_key("openrouter") is None


def test_active_validated_key_none_when_all_keys_dead():
    svc = _svc()
    svc.is_enabled = lambda: True
    svc._selectable_rows = lambda provider: [_row("a", status="untested")]
    svc._resolve_secret = lambda ns, ident: "key-a"
    svc._probe_key = MagicMock(return_value=(False, None))
    svc.mark_failed = MagicMock()

    assert svc.active_validated_key("openrouter") is None
    svc.mark_failed.assert_called_once()


# ---------------------------------------------------------------------------
# apply_donated_key_failover — the gated, fail-safe resolver entry point
# ---------------------------------------------------------------------------

def test_failover_returns_pool_key_when_all_conditions_met():
    pool = MagicMock()
    pool.is_enabled.return_value = True
    resolved = ResolvedPoolKey(pool_id=3, secret_identifier="a", api_key="key-a", provider="openrouter", balance_usd=5.0)
    pool.active_validated_key.return_value = resolved

    got = apply_donated_key_failover(
        _FakeDB(), 1, "openrouter", in_failover_check=lambda p: True, pool=pool
    )
    assert got is resolved


def test_failover_passthrough_when_provider_not_capable():
    pool = MagicMock()
    got = apply_donated_key_failover(
        _FakeDB(), 1, "anthropic", in_failover_check=lambda p: True, pool=pool
    )
    assert got is None
    pool.is_enabled.assert_not_called()  # short-circuits before touching the pool


def test_failover_passthrough_when_toggle_off():
    pool = MagicMock()
    pool.is_enabled.return_value = False
    got = apply_donated_key_failover(
        _FakeDB(), 1, "openrouter", in_failover_check=lambda p: True, pool=pool
    )
    assert got is None
    pool.active_validated_key.assert_not_called()


def test_failover_passthrough_when_primary_healthy():
    pool = MagicMock()
    pool.is_enabled.return_value = True
    got = apply_donated_key_failover(
        _FakeDB(), 1, "openrouter", in_failover_check=lambda p: False, pool=pool
    )
    assert got is None
    pool.active_validated_key.assert_not_called()


def test_failover_is_failsafe_on_error():
    pool = MagicMock()
    pool.is_enabled.side_effect = RuntimeError("boom")
    # Must swallow and return None — never break primary credential resolution.
    got = apply_donated_key_failover(
        _FakeDB(), 1, "openrouter", in_failover_check=lambda p: True, pool=pool
    )
    assert got is None


# ---------------------------------------------------------------------------
# provider_in_failover_state — the deterministic "primary failed" signal
# ---------------------------------------------------------------------------

def test_provider_in_failover_state_reads_circuit_cooldowns():
    import time as _t

    from modules.providers import litellm_prefix_guard as guard

    prov = "openrouter"
    bucket = guard._budget_bucket(prov)
    guard._last_auth_failure_at.pop(prov, None)
    guard._last_budget_failure_at.pop(bucket, None)
    try:
        # No recorded failure -> not in failover.
        assert guard.provider_in_failover_state(prov) is False

        # A recent auth (401) failure trips it.
        guard._last_auth_failure_at[prov] = _t.time()
        assert guard.provider_in_failover_state(prov) is True
        guard._last_auth_failure_at.pop(prov, None)

        # A recent budget (402) failure trips it too (keyed by budget bucket).
        guard._last_budget_failure_at[bucket] = _t.time()
        assert guard.provider_in_failover_state(prov) is True

        # An old failure (beyond the cooldown) does not.
        guard._last_budget_failure_at[bucket] = _t.time() - 10_000
        assert guard.provider_in_failover_state(prov) is False
    finally:
        guard._last_auth_failure_at.pop(prov, None)
        guard._last_budget_failure_at.pop(bucket, None)


# ---------------------------------------------------------------------------
# health_check / retest_key — recovery + admin (Phase 4)
# ---------------------------------------------------------------------------

def test_health_check_reactivates_recovered_down_keys():
    svc = _svc()
    rows = [_row("a", status="auth_failed"), _row("b", status="exhausted"), _row("c", status="active")]
    svc.list_pool = lambda provider=None: rows
    svc._resolve_secret = lambda ns, ident: f"key-{ident}"
    svc._probe_key = MagicMock(return_value=(True, 4.0))
    svc._record_health = MagicMock()

    summary = svc.health_check()
    assert summary == {"total": 3, "checked": 2, "reactivated": 2}
    # the active key 'c' is never probed (recovery-only)
    assert svc._probe_key.call_count == 2


def test_health_check_noops_on_healthy_or_revoked_pool():
    svc = _svc()
    rows = [_row("a", status="active"), _row("b", status="revoked")]
    svc.list_pool = lambda provider=None: rows
    svc._probe_key = MagicMock()

    summary = svc.health_check()
    assert summary == {"total": 2, "checked": 0, "reactivated": 0}
    svc._probe_key.assert_not_called()  # zero probes -> zero cost


def test_health_check_leaves_still_dead_key_down():
    svc = _svc()
    svc.list_pool = lambda provider=None: [_row("a", status="auth_failed")]
    svc._resolve_secret = lambda ns, ident: "key-a"
    svc._probe_key = MagicMock(return_value=(False, None))
    svc._record_health = MagicMock()

    summary = svc.health_check()
    assert summary == {"total": 1, "checked": 1, "reactivated": 0}
    svc._record_health.assert_not_called()


def test_retest_key_reactivates_on_pass():
    db = _FakeDB([_row("a", status="auth_failed", rid=5)])
    svc = _svc(db)
    svc._resolve_secret = lambda ns, ident: "key-a"
    svc._probe_key = MagicMock(return_value=(True, 9.0))
    svc._record_health = MagicMock()

    out = svc.retest_key(5)
    assert out is not None and out["id"] == 5
    svc._record_health.assert_called_once()


def test_retest_key_demotes_on_fail():
    db = _FakeDB([_row("a", status="active", rid=5)])
    svc = _svc(db)
    svc._resolve_secret = lambda ns, ident: "key-a"
    svc._probe_key = MagicMock(return_value=(False, None))
    svc.mark_failed = MagicMock()

    out = svc.retest_key(5)
    assert out is not None
    svc.mark_failed.assert_called_once()
    assert svc.mark_failed.call_args.kwargs["reason"] == "health_check_failed"


def test_retest_key_not_found_returns_none():
    assert _svc(_FakeDB([])).retest_key(999) is None


def test_retest_key_revoked_stays_revoked():
    svc = _svc(_FakeDB([_row("a", status="revoked", rid=5)]))
    svc._probe_key = MagicMock()
    out = svc.retest_key(5)
    assert out is not None and out["status"] == "revoked"
    svc._probe_key.assert_not_called()


def test_health_check_task_sync_aggregates(monkeypatch):
    from modules.tasks import donated_key_pool_tasks as task_mod

    class _Q:
        def distinct(self):
            return self

        def all(self):
            return [(1,), (2,)]

    class _DB:
        def query(self, *a, **k):
            return _Q()

    seen = []

    class _Svc:
        def __init__(self, db, eco):
            self.eco = eco

        def health_check(self):
            seen.append(self.eco)
            return {"total": 2, "checked": 1, "reactivated": 1}

    monkeypatch.setattr(
        "modules.services.provider_key_pool_service.ProviderKeyPoolService", _Svc
    )

    out = task_mod.health_check_donated_key_pools_sync(_DB())
    assert out["ecosystems"] == 2
    assert out["probed"] == 2 and out["reactivated"] == 2
    assert sorted(seen) == [1, 2]


# ---------------------------------------------------------------------------
# has_pool_failover (circuit-guard signal) + _probe_openrouter_key key-limit +
# clear_provider_degradation (recovery glue)
# ---------------------------------------------------------------------------

def _sess_with_close():
    return SimpleNamespace(close=lambda: None)


def test_has_pool_failover_gating():
    from modules.services import provider_key_pool_service as mod
    mod.invalidate_pool_failover_cache()
    assert mod.has_pool_failover("anthropic", 1) is False   # unsupported provider
    assert mod.has_pool_failover("openrouter", None) is False  # no ecosystem


def test_has_pool_failover_true_when_enabled_with_keys(monkeypatch):
    from modules.services import provider_key_pool_service as mod
    mod.invalidate_pool_failover_cache()

    class _Svc:
        def __init__(self, db, eco):
            pass

        def is_enabled(self):
            return True

        def _selectable_rows(self, provider):
            return [object()]

    monkeypatch.setattr(mod, "ProviderKeyPoolService", _Svc)
    monkeypatch.setattr("modules.database.SessionLocal", _sess_with_close)
    assert mod.has_pool_failover("openrouter", 1) is True


def test_has_pool_failover_false_when_disabled(monkeypatch):
    from modules.services import provider_key_pool_service as mod
    mod.invalidate_pool_failover_cache()

    class _Svc:
        def __init__(self, db, eco):
            pass

        def is_enabled(self):
            return False

        def _selectable_rows(self, provider):
            return [object()]

    monkeypatch.setattr(mod, "ProviderKeyPoolService", _Svc)
    monkeypatch.setattr("modules.database.SessionLocal", _sess_with_close)
    assert mod.has_pool_failover("openrouter", 2) is False


def test_has_pool_failover_fail_closed(monkeypatch):
    from modules.services import provider_key_pool_service as mod
    mod.invalidate_pool_failover_cache()

    def _boom():
        raise RuntimeError("db down")

    monkeypatch.setattr("modules.database.SessionLocal", _boom)
    assert mod.has_pool_failover("openrouter", 3) is False  # never disables the guard


def _resp(code, data):
    return SimpleNamespace(status_code=code, json=lambda: {"data": data})


def test_probe_openrouter_key_uses_key_limit(monkeypatch):
    from modules.services import provider_key_pool_service as mod

    def _get(url, **kw):
        if "auth/key" in url:
            return _resp(200, {"limit": 5, "limit_remaining": 5, "usage": 0})
        return _resp(200, {"total_credits": 1300, "total_usage": 1280})

    monkeypatch.setattr("requests.get", _get)
    ok, bal = mod._probe_openrouter_key("sk-or-x")
    assert ok is True and bal == 5.0  # the KEY's limit, not the ~$20 account total


def test_probe_openrouter_key_uncapped_falls_back_to_account(monkeypatch):
    from modules.services import provider_key_pool_service as mod

    def _get(url, **kw):
        if "auth/key" in url:
            return _resp(200, {"limit": None})
        return _resp(200, {"total_credits": 30, "total_usage": 12})

    monkeypatch.setattr("requests.get", _get)
    ok, bal = mod._probe_openrouter_key("sk-or-x")
    assert ok is True and bal == 18.0  # uncapped key -> account remaining


def test_clear_provider_degradation_resolves_states():
    from modules.services.provider_key_pool_service import clear_provider_degradation
    d1 = SimpleNamespace(
        status="degraded", recovered_at=None, entity_id=4,
        threshold_key="ecosystem.llm_provider_health",
    )
    db = _FakeDB([d1])
    out = clear_provider_degradation(db, 4, "openrouter")
    assert out["degradations_resolved"] == 1
    assert d1.status == "healthy" and d1.recovered_at is not None
