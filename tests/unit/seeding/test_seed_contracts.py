import logging
from pathlib import Path

from modules.seeding.seed_contracts import (
    get_active_seed_contract,
    get_seed_ecosystem_filter,
    load_seed_contract,
    resolve_active_seed_profile,
)


def test_resolve_active_seed_profile_maps_cli_strategies(monkeypatch):
    monkeypatch.delenv("SEED_PROFILE", raising=False)
    monkeypatch.setenv("SEEDING_STRATEGY", "minimal")
    assert resolve_active_seed_profile() == "oss_minimal"

    monkeypatch.setenv("SEEDING_STRATEGY", "full")
    assert resolve_active_seed_profile() == "local_launch_dev"


def test_load_seed_contract_profiles_from_platform_manifest(monkeypatch):
    load_seed_contract.cache_clear()
    monkeypatch.setenv("SEED_PROFILE", "prod_launch")

    contract = get_active_seed_contract(config_dir=Path("imports"))

    assert contract.profile == "prod_launch"
    assert "athenaeum" in contract.ecosystem_slugs
    assert "baseline-social" in contract.job_slugs("social_launch")
    assert "launch.proof_matrix" in contract.final_gate.block_check_keys


def test_oss_minimal_contract_scopes_to_admin(monkeypatch):
    load_seed_contract.cache_clear()
    monkeypatch.setenv("SEED_PROFILE", "oss_minimal")

    contract = get_active_seed_contract(config_dir=Path("imports"))

    assert contract.ecosystem_slugs == ["admin"]
    assert contract.job_slugs("social_launch") == []
    assert get_seed_ecosystem_filter(contract) == ["admin"]


def test_oss_minimal_content_audit_is_lenient(monkeypatch):
    load_seed_contract.cache_clear()
    monkeypatch.setenv("SEED_PROFILE", "oss_minimal")

    contract = get_active_seed_contract(config_dir=Path("imports"))

    assert contract.content_audit_strict is False
    assert contract.onboarding_audit_strict is False


def test_prod_launch_content_audit_stays_strict(monkeypatch):
    load_seed_contract.cache_clear()
    monkeypatch.setenv("SEED_PROFILE", "prod_launch")

    contract = get_active_seed_contract(config_dir=Path("imports"))

    assert contract.content_audit_strict is True
    assert contract.onboarding_audit_strict is True


def test_subset_env_scopes_contract_to_selection(monkeypatch):
    """SEED_ECOSYSTEM_SLUGS narrows the scope the integrity gates evaluate.

    Without this, a subset seed leaves the omitted ecosystems with no proofs
    and the final integrity gate blocks the seed (exit 15).
    """
    load_seed_contract.cache_clear()
    monkeypatch.setenv("SEED_PROFILE", "prod_launch")
    monkeypatch.setenv("SEED_ECOSYSTEM_SLUGS", "admin,hipster-energy")

    contract = get_active_seed_contract(config_dir=Path("imports"))

    assert contract.ecosystem_slugs == ["admin", "hipster-energy"]
    # ecosystem_contracts() iterates ecosystem_slugs, so the gate set narrows too.
    assert {c.slug for c in contract.ecosystem_contracts()} == {"admin", "hipster-energy"}
    # credential replication derives from ecosystem_slugs, so the selection propagates.
    assert "admin" in contract.credential_replication_slugs


def test_subset_env_unset_is_identical_to_full(monkeypatch):
    """The full-seed path is byte-identical when no subset is selected (regression guard)."""
    load_seed_contract.cache_clear()
    monkeypatch.delenv("SEED_ECOSYSTEM_SLUGS", raising=False)
    monkeypatch.setenv("SEED_PROFILE", "prod_launch")

    contract = get_active_seed_contract(config_dir=Path("imports"))

    slugs = contract.ecosystem_slugs
    for expected in ("admin", "athenaeum", "hipster-energy", "polygone"):
        assert expected in slugs
    assert len(slugs) >= 5


def test_subset_keeps_disk_present_ecosystem_not_in_profile(monkeypatch):
    """An on-disk ecosystem the profile never declared is still a valid subset target."""
    load_seed_contract.cache_clear()
    monkeypatch.setenv("SEED_PROFILE", "oss_minimal")  # declares only `admin`
    monkeypatch.setenv("SEED_ECOSYSTEM_SLUGS", "admin,hipster-energy")

    contract = get_active_seed_contract(config_dir=Path("imports"))

    assert contract.ecosystem_slugs == ["admin", "hipster-energy"]
    # hipster-energy has no contract entry under oss_minimal → empty (safe) proof set,
    # so the proof matrix passes trivially for it rather than choking.
    extra = contract.ecosystem_contract("hipster-energy")
    assert extra is not None
    assert extra.proof == {}


def test_subset_drops_and_warns_unknown_slug(monkeypatch, caplog):
    """A typo'd slug (not in profile, not on disk) is dropped and logged once."""
    load_seed_contract.cache_clear()
    monkeypatch.setenv("SEED_PROFILE", "oss_minimal")
    monkeypatch.setenv("SEED_ECOSYSTEM_SLUGS", "admin,does-not-exist")

    contract = get_active_seed_contract(config_dir=Path("imports"))
    with caplog.at_level(logging.WARNING, logger="modules.seeding.seed_contracts"):
        slugs = contract.ecosystem_slugs

    assert slugs == ["admin"]
    assert any("does-not-exist" in record.getMessage() for record in caplog.records)


def test_get_seed_ecosystem_filter_returns_raw_env_subset(monkeypatch):
    """The importer filter returns the operator's raw subset verbatim (seeds what's asked)."""
    load_seed_contract.cache_clear()
    monkeypatch.setenv("SEED_PROFILE", "oss_minimal")
    monkeypatch.setenv("SEED_ECOSYSTEM_SLUGS", "admin,hipster-energy")

    contract = get_active_seed_contract(config_dir=Path("imports"))

    assert get_seed_ecosystem_filter(contract) == ["admin", "hipster-energy"]

