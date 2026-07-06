"""The provider-health degradation metric must treat a provider as healthy when
a donated pool key is serving it — otherwise the 5-minute threshold monitor
re-measures the (broke) primary circuit and re-degrades the platform on every
worker restart, undoing the donate-time recovery (the restart flicker).

See ThresholdMonitorService._provider_served_by_donated_pool.
"""
from __future__ import annotations

import modules.services.threshold_monitor_service as tms


def _svc():
    # Bypass __init__ — the helper uses no instance state.
    return tms.ThresholdMonitorService.__new__(tms.ThresholdMonitorService)


def test_bypasses_when_pool_available(monkeypatch):
    monkeypatch.setattr(
        "modules.services.provider_key_pool_service.has_pool_failover",
        lambda provider, eco: True,
    )
    svc = _svc()
    assert svc._provider_served_by_donated_pool("openrouter", 1) is True


def test_platform_null_ecosystem_uses_admin(monkeypatch):
    from modules.constants import ADMIN_ECOSYSTEM_ID
    seen = {}

    def hpf(provider, eco):
        seen["eco"] = eco
        return True

    monkeypatch.setattr("modules.services.provider_key_pool_service.has_pool_failover", hpf)
    svc = _svc()
    assert svc._provider_served_by_donated_pool("openrouter", None) is True
    assert seen["eco"] == ADMIN_ECOSYSTEM_ID


def test_keyless_tenant_not_bypassed(monkeypatch):
    monkeypatch.setattr(
        "modules.services.provider_key_pool_service.has_pool_failover",
        lambda provider, eco: eco == 1,
    )
    svc = _svc()
    assert svc._provider_served_by_donated_pool("openrouter", 7) is False


def test_non_openrouter_not_bypassed():
    svc = _svc()
    assert svc._provider_served_by_donated_pool("anthropic", 1) is False
    assert svc._provider_served_by_donated_pool("", 1) is False


def test_fail_closed_on_error(monkeypatch):
    def boom(provider, eco):
        raise RuntimeError("pool down")

    monkeypatch.setattr("modules.services.provider_key_pool_service.has_pool_failover", boom)
    svc = _svc()
    # A pool bug must never mask a genuinely-dead provider as healthy.
    assert svc._provider_served_by_donated_pool("openrouter", 1) is False
