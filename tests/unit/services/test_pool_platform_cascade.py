"""A platform-form donation lands in the admin pool and must serve all PLATFORM
ecosystems — by the SAME cascade rule the credential system uses
(_is_platform_ecosystem / allow_admin_fallback). A tenant ecosystem inherits
nothing and sees only its own (ecosystem-form) donations. Own keys are preferred
over the inherited platform keys.
"""
from __future__ import annotations

import modules.services.credential_service as cs
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.provider_key_pool_service import ProviderKeyPoolService


class _Row:
    def __init__(self, eco, provider="openrouter", status="active", priority=100, balance=None, id=1):
        self.ecosystem_id = eco
        self.provider = provider
        self.status = status
        self.priority = priority
        self.balance_usd = balance
        self.id = id


class _Q:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *a, **k):
        return self

    def all(self):
        return self._rows


class _FakeDB:
    def __init__(self, rows):
        self._rows = rows

    def query(self, *a, **k):
        return _Q(self._rows)


def test_inherits_platform_pool_for_platform_eco(monkeypatch):
    monkeypatch.setattr(cs, "_is_platform_ecosystem", lambda db, eco: True)
    svc = ProviderKeyPoolService(_FakeDB([]), 2)
    assert svc._inherits_platform_pool() is True


def test_no_inherit_for_tenant(monkeypatch):
    monkeypatch.setattr(cs, "_is_platform_ecosystem", lambda db, eco: False)
    svc = ProviderKeyPoolService(_FakeDB([]), 7)
    assert svc._inherits_platform_pool() is False


def test_inherit_fail_closed(monkeypatch):
    def boom(db, eco):
        raise RuntimeError("classifier down")

    monkeypatch.setattr(cs, "_is_platform_ecosystem", boom)
    svc = ProviderKeyPoolService(_FakeDB([]), 2)
    assert svc._inherits_platform_pool() is False


def test_own_keys_preferred_over_inherited_platform(monkeypatch):
    monkeypatch.setattr(cs, "_is_platform_ecosystem", lambda db, eco: True)
    own = _Row(eco=2, priority=100, id=5)
    plat = _Row(eco=ADMIN_ECOSYSTEM_ID, priority=50, id=1)  # better priority, but inherited
    svc = ProviderKeyPoolService(_FakeDB([plat, own]), 2)
    rows = svc._selectable_rows("openrouter")
    # Own ecosystem first despite the platform key's better priority number.
    assert [r.ecosystem_id for r in rows] == [2, ADMIN_ECOSYSTEM_ID]


def test_admin_ecosystem_does_not_self_cascade(monkeypatch):
    calls = {"n": 0}

    def spy(db, eco):
        calls["n"] += 1
        return True

    monkeypatch.setattr(cs, "_is_platform_ecosystem", spy)
    svc = ProviderKeyPoolService(_FakeDB([]), ADMIN_ECOSYSTEM_ID)
    svc._selectable_rows("openrouter")
    # Admin is already the platform pool — it must not consult the cascade gate.
    assert calls["n"] == 0
