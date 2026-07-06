"""Canonical donated-key awareness helper shared by the dispatcher guard (#1081),
the threshold monitor (#1077), and the degradation summary's provider path.

openrouter-scoped, platform/None → admin ecosystem, fail-CLOSED.
"""
from __future__ import annotations

import modules.services.provider_key_pool_service as pkps
from modules.services.provider_key_pool_service import provider_served_by_donated_pool


def test_served_when_pool_available(monkeypatch):
    monkeypatch.setattr(pkps, "has_pool_failover", lambda provider, eco: True)
    assert provider_served_by_donated_pool("openrouter", 1) is True


def test_platform_null_ecosystem_uses_admin(monkeypatch):
    from modules.constants import ADMIN_ECOSYSTEM_ID

    seen = {}

    def hpf(provider, eco):
        seen["eco"] = eco
        return True

    monkeypatch.setattr(pkps, "has_pool_failover", hpf)
    assert provider_served_by_donated_pool("openrouter", None) is True
    assert seen["eco"] == ADMIN_ECOSYSTEM_ID


def test_keyless_tenant_not_served(monkeypatch):
    monkeypatch.setattr(pkps, "has_pool_failover", lambda provider, eco: eco == 1)
    assert provider_served_by_donated_pool("openrouter", 7) is False


def test_non_openrouter_not_served():
    assert provider_served_by_donated_pool("anthropic", 1) is False
    assert provider_served_by_donated_pool(None, 1) is False


def test_fail_closed_on_error(monkeypatch):
    def boom(provider, eco):
        raise RuntimeError("pool down")

    monkeypatch.setattr(pkps, "has_pool_failover", boom)
    # A pool bug must never make a genuinely-dead provider look healthy.
    assert provider_served_by_donated_pool("openrouter", 1) is False
