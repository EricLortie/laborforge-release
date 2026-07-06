"""The recovery probe must probe with a key that actually works so a successful
probe can close a stuck circuit and bring the platform back online.

Resolution order (provider_health_probe._resolve_probe_api_key):
  1. a funded donated pool key — the platform is already serving past the breaker
     on it via failover, so a successful probe with it legitimately closes it;
  2. the resolved admin DB **primary** — on DB-credentialled deployments the real
     key lives in the DB, not the env var, so when the donated pool is exhausted
     and the operator restores the primary, the probe recovers via that DB key;
  3. the env primary — last resort.

Without (2) the probe fell straight to the (unset) env var once the donated pool
ran dry, failed every tick, and left every circuit stuck half_open forever even
though serving worked again — the deadlock these tests guard against.
"""
from __future__ import annotations

import modules.tasks.provider_health_probe as p


class _PK:
    api_key = "sk-or-DONATED"


class _Svc:
    def __init__(self, db, eco):
        pass

    def active_validated_key(self, provider):
        return _PK()


class _DB:
    def close(self):
        pass


class _Creds:
    def __init__(self, api_key):
        self.api_key = api_key


class _UCS:
    _key = None

    def __init__(self, db, eco):
        pass

    def get_provider_credentials(self, provider):
        return _Creds(_UCS._key)


def _patch_pool(monkeypatch, *, available, db_primary=None):
    monkeypatch.setattr(
        "modules.services.provider_key_pool_service.has_pool_failover",
        lambda provider, eco: available,
    )
    monkeypatch.setattr(
        "modules.services.provider_key_pool_service.ProviderKeyPoolService", _Svc
    )
    monkeypatch.setattr("modules.database.SessionLocal", lambda: _DB())
    _UCS._key = db_primary
    monkeypatch.setattr(
        "modules.services.credential_service.UnifiedCredentialService", _UCS
    )


def test_prefers_donated_key_when_pooled(monkeypatch):
    _patch_pool(monkeypatch, available=True, db_primary="sk-or-DBPRIMARY")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-ENVPRIMARY")
    # Donated key wins even when a DB primary and an env primary are present.
    assert p._resolve_probe_api_key("openrouter") == "sk-or-DONATED"


def test_openrouter_transport_variant_still_resolves(monkeypatch):
    _patch_pool(monkeypatch, available=True)
    assert p._resolve_probe_api_key("openrouter_chat") == "sk-or-DONATED"


def test_falls_back_to_db_primary_when_pool_exhausted(monkeypatch):
    # No funded donated key, but the operator restored the DB primary — the probe
    # must use it (not the unset env var) to recover. This is the deadlock fix.
    _patch_pool(monkeypatch, available=False, db_primary="sk-or-DBPRIMARY")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-ENVPRIMARY")
    assert p._resolve_probe_api_key("openrouter") == "sk-or-DBPRIMARY"


def test_falls_back_to_env_when_no_pool_and_no_db_key(monkeypatch):
    _patch_pool(monkeypatch, available=False, db_primary=None)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-ENVPRIMARY")
    assert p._resolve_probe_api_key("openrouter") == "sk-or-ENVPRIMARY"


def test_fail_open_to_env_on_pool_error(monkeypatch):
    def boom(provider, eco):
        raise RuntimeError("pool subsystem down")

    monkeypatch.setattr(
        "modules.services.provider_key_pool_service.has_pool_failover", boom
    )
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-ENVPRIMARY")
    # A lookup error must never crash the probe — drop to env primary.
    assert p._resolve_probe_api_key("openrouter") == "sk-or-ENVPRIMARY"


def test_non_openrouter_returns_none():
    # Prior default preserved: only openrouter has a pool today.
    assert p._resolve_probe_api_key("anthropic") is None
    assert p._resolve_probe_api_key("") is None
    assert p._resolve_probe_api_key(None) is None
