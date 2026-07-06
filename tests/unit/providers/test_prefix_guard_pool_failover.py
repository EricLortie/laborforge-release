"""The prefix-guard auth/budget cooldown bypass must recognize a donated key even
for background/embedding calls that don't set the ecosystem logging context
(ecosystem_id=None) — those fall back to the platform/admin pool — and for
modality-suffixed provider keys (openrouter:embeddings → openrouter). Otherwise a
served ecosystem's embeddings (and any context-less call) fail fast on the
primary's cooldown instead of serving via the donated key.
"""
from __future__ import annotations

import modules.providers.litellm_prefix_guard as guard
import modules.services.provider_key_pool_service as pkps
from modules.constants import ADMIN_ECOSYSTEM_ID


def test_context_present_served_with_bucket_suffix(monkeypatch):
    monkeypatch.setattr(pkps, "has_pool_failover", lambda p, e: p == "openrouter" and e == 8)
    assert guard._pool_failover_available("openrouter:embeddings", 8) is True


def test_missing_context_falls_back_to_admin_pool(monkeypatch):
    seen = {}

    def hpf(provider, eco):
        seen["eco"] = eco
        return provider == "openrouter" and eco == ADMIN_ECOSYSTEM_ID

    monkeypatch.setattr(pkps, "has_pool_failover", hpf)
    assert guard._pool_failover_available("openrouter:embeddings", None) is True
    assert seen["eco"] == ADMIN_ECOSYSTEM_ID


def test_no_donation_fails_closed(monkeypatch):
    monkeypatch.setattr(pkps, "has_pool_failover", lambda p, e: False)
    assert guard._pool_failover_available("openrouter", None) is False
    assert guard._pool_failover_available("openrouter:embeddings", 8) is False


def test_non_openrouter_not_bypassed(monkeypatch):
    monkeypatch.setattr(pkps, "has_pool_failover", lambda p, e: True)
    assert guard._pool_failover_available("anthropic", 8) is False
