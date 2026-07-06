"""The dispatcher's pre-execution provider-health guard must NOT skip an LLM task
as 'provider_unhealthy' when a donated pool key is serving the provider — the
serving path is already donated-key-aware (#1058/#1060), so skipping the task
before it runs means the platform recovers but agents never run and the donated
token is never used.

See scheduled_tasks._provider_served_by_donated_pool.
"""
from __future__ import annotations

import modules.tasks.scheduled_tasks as st


def test_bypass_when_pool_available(monkeypatch):
    monkeypatch.setattr(
        "modules.services.provider_key_pool_service.has_pool_failover",
        lambda provider, eco: True,
    )
    assert st._provider_served_by_donated_pool("openrouter", 1) is True


def test_platform_null_ecosystem_uses_admin(monkeypatch):
    from modules.constants import ADMIN_ECOSYSTEM_ID
    seen = {}

    def hpf(provider, eco):
        seen["eco"] = eco
        return True

    monkeypatch.setattr("modules.services.provider_key_pool_service.has_pool_failover", hpf)
    assert st._provider_served_by_donated_pool("openrouter", None) is True
    assert seen["eco"] == ADMIN_ECOSYSTEM_ID


def test_keyless_tenant_not_bypassed(monkeypatch):
    monkeypatch.setattr(
        "modules.services.provider_key_pool_service.has_pool_failover",
        lambda provider, eco: eco == 1,
    )
    assert st._provider_served_by_donated_pool("openrouter", 7) is False


def test_non_openrouter_not_bypassed():
    assert st._provider_served_by_donated_pool("anthropic", 1) is False
    assert st._provider_served_by_donated_pool(None, 1) is False


def test_fail_closed_on_error(monkeypatch):
    def boom(provider, eco):
        raise RuntimeError("pool down")

    monkeypatch.setattr("modules.services.provider_key_pool_service.has_pool_failover", boom)
    # A pool bug must never force a genuinely-dead provider to run.
    assert st._provider_served_by_donated_pool("openrouter", 1) is False
