"""The `local_dev_federated` seed profile + its post-seed federation peering.

A purpose-built local-dev posture: oss_minimal's cheap, no-LLM body (admin
ecosystem only) PLUS a post-seed discovery peer to production. Agents live in
prod; dev federates to them instead of paying to host the population.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.seeding.seed_contracts import (
    STRATEGY_PROFILE_MAP,
    get_active_seed_contract,
    resolve_active_seed_profile,
)
from modules.seeding.seed_federation_peers import resolve_federation_seed_peers, seed_federation_peers


# --- contract resolution -------------------------------------------------

def test_strategy_resolves_to_profile():
    assert STRATEGY_PROFILE_MAP["dev-federated"] == "local_dev_federated"
    assert resolve_active_seed_profile(strategy="dev-federated") == "local_dev_federated"


def test_profile_is_cheap_admin_only_no_llm_body():
    c = get_active_seed_contract(profile="local_dev_federated")
    # Inherits oss_minimal via `extends`: admin only, audits non-strict (no-LLM),
    # no ambient job fleets -> ~$0 idle burn.
    assert c.ecosystem_slugs == ["admin"]
    assert c.content_audit_strict is False
    assert c.onboarding_audit_strict is False
    assert c.job_slugs("social_launch") == []
    assert c.job_slugs("critical_activity") == []


def test_profile_declares_prod_federation_peer():
    peers = get_active_seed_contract(profile="local_dev_federated").federation_seed_peers
    assert [p["base_url"] for p in peers] == ["https://laborforge.io"]
    assert peers[0]["trust_level"] == "trusted"


def test_other_profiles_declare_no_peers():
    assert get_active_seed_contract(profile="oss_minimal").federation_seed_peers == []
    assert get_active_seed_contract(profile="prod_launch").federation_seed_peers == []


# --- seed_federation_peers (remote verification mocked) ------------------

def _patch_service(monkeypatch, *, valid, card=None, error=None):
    import modules.services.platform_instance_service as pis

    class _Svc:
        def __init__(self, db):
            pass

        def verify_remote_instance(self, base_url, timeout=15.0):
            return valid, card, error

    monkeypatch.setattr(pis, "PlatformInstanceService", _Svc)


def test_registers_verified_peer(monkeypatch):
    _patch_service(
        monkeypatch,
        valid=True,
        card={"instance_id": "prod-xyz", "public_key": "k", "key_version": 2, "capabilities": {}},
    )
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None  # no existing rows

    res = seed_federation_peers(db, peers=[{"base_url": "https://laborforge.io/", "display_name": "Prod"}])

    assert res["registered"] == ["https://laborforge.io"]  # trailing slash normalized
    assert db.add.called and db.commit.called
    added = db.add.call_args[0][0]
    assert added.base_url == "https://laborforge.io"
    assert added.instance_id == "prod-xyz"
    assert added.public_key == "k"
    assert added.trust_level == "verified"
    assert added.added_by == "seed"


def test_registers_trusted_peer(monkeypatch):
    _patch_service(
        monkeypatch,
        valid=True,
        card={"instance_id": "prod-xyz", "public_key": "k", "key_version": 2, "capabilities": {}},
    )
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None

    res = seed_federation_peers(
        db,
        peers=[{
            "base_url": "https://laborforge.io",
            "display_name": "Prod",
            "trust_level": "trusted",
        }],
    )

    assert res["registered"] == ["https://laborforge.io"]
    added = db.add.call_args[0][0]
    assert added.trust_level == "trusted"


def test_unreachable_peer_is_fail_open(monkeypatch):
    _patch_service(monkeypatch, valid=False, card=None, error="connection refused")
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None

    res = seed_federation_peers(db, peers=[{"base_url": "https://laborforge.io"}])

    assert res["unreachable"] == ["https://laborforge.io"]
    assert not db.add.called  # nothing persisted; seed proceeds


def test_existing_peer_is_skipped(monkeypatch):
    # verify must NOT be called when the peer already exists
    def _boom(*a, **k):
        raise AssertionError("verify_remote_instance must not run for an existing peer")

    import modules.services.platform_instance_service as pis
    monkeypatch.setattr(pis.PlatformInstanceService, "verify_remote_instance", _boom, raising=False)

    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(instance_id="existing")

    res = seed_federation_peers(db, peers=[{"base_url": "https://laborforge.io"}])

    assert res["skipped_existing"] == ["https://laborforge.io"]
    assert not db.add.called


def test_upgrades_existing_peer_to_trusted(monkeypatch):
    import modules.services.platform_instance_service as pis

    def _boom(*a, **k):
        raise AssertionError("verify_remote_instance must not run for an existing peer")

    monkeypatch.setattr(pis.PlatformInstanceService, "verify_remote_instance", _boom, raising=False)

    existing = SimpleNamespace(instance_id="existing", trust_level="verified", base_url="https://laborforge.io")
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = existing

    res = seed_federation_peers(
        db,
        peers=[{"base_url": "https://laborforge.io", "trust_level": "trusted"}],
    )

    assert existing.trust_level == "trusted"
    assert "https://laborforge.io (trust upgraded)" in res["registered"]
    db.commit.assert_called()


def test_resolve_federation_seed_peers_merges_env(monkeypatch):
    monkeypatch.setenv("FEDERATION_SEED_PEERS", "https://dev.example.com,https://dev.example.com")
    peers = resolve_federation_seed_peers([{"base_url": "https://laborforge.io", "trust_level": "trusted"}])
    urls = [p["base_url"] for p in peers]
    assert urls == ["https://laborforge.io", "https://dev.example.com"]


def test_no_peers_is_noop(monkeypatch):
    db = MagicMock()
    res = seed_federation_peers(db, peers=[])
    assert res == {"registered": [], "skipped_existing": [], "unreachable": [], "errors": []}
    assert not db.add.called
