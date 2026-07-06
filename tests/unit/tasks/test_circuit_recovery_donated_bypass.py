"""When a healthy donated pool key is available, circuit recovery must skip the
recovery_timeout back-off and transition open->half_open immediately — the
back-off guards against hammering a *dead* provider, but a donated key already
makes it serviceable. See provider_health_tasks._donated_key_bypasses_cooldown.
"""
from __future__ import annotations

import modules.tasks.provider_health_tasks as t


def test_bypasses_when_pool_available(monkeypatch):
    monkeypatch.setattr(
        "modules.services.provider_key_pool_service.has_pool_failover",
        lambda provider, eco: True,
    )
    assert t._donated_key_bypasses_cooldown("openrouter", 1) is True


def test_scoped_to_ecosystem(monkeypatch):
    # has_pool_failover is checked against the circuit's ecosystem (tenant pools
    # are tenant-scoped); a tenant without a donated key does NOT bypass.
    seen = {}

    def hpf(provider, eco):
        seen["eco"] = eco
        return eco == 1

    monkeypatch.setattr("modules.services.provider_key_pool_service.has_pool_failover", hpf)
    assert t._donated_key_bypasses_cooldown("openrouter", 7) is False
    assert seen["eco"] == 7
    assert t._donated_key_bypasses_cooldown("openrouter", 1) is True


def test_platform_null_ecosystem_uses_admin(monkeypatch):
    from modules.constants import ADMIN_ECOSYSTEM_ID
    seen = {}

    def hpf(provider, eco):
        seen["eco"] = eco
        return True

    monkeypatch.setattr("modules.services.provider_key_pool_service.has_pool_failover", hpf)
    # A platform-wide circuit (ecosystem_id None) resolves to the admin ecosystem.
    assert t._donated_key_bypasses_cooldown("openrouter", None) is True
    assert seen["eco"] == ADMIN_ECOSYSTEM_ID


def test_non_openrouter_no_bypass():
    assert t._donated_key_bypasses_cooldown("anthropic", 1) is False
    assert t._donated_key_bypasses_cooldown(None, 1) is False


def test_fail_closed_on_error(monkeypatch):
    def boom(provider, eco):
        raise RuntimeError("pool subsystem down")

    monkeypatch.setattr("modules.services.provider_key_pool_service.has_pool_failover", boom)
    # Any error keeps the normal timeout — a pool bug can't weaken circuit protection.
    assert t._donated_key_bypasses_cooldown("openrouter", 1) is False
