"""Unit tests for contract-aware YAML seed entry."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from modules.seeding.contract_aware_yaml_seed import (
    resolve_agent_seed_filters,
    resolve_seeding_environment,
    run_contract_aware_yaml_seed,
)
from modules.seeding.seed_contracts import SeedContract


def _contract(profile: str, *, ecosystems=None, agent_allow=None) -> SeedContract:
    ecosystems = ecosystems or ["admin", "public"]
    raw: dict = {"ecosystems": ecosystems}
    if agent_allow is not None:
        raw["agents"] = {"allow_slugs": agent_allow}
    return SeedContract(
        profile=profile,
        source_path=Path("imports/packages/platform/system/seed_contracts.yaml"),
        raw=raw,
        package_root=Path("imports"),
    )


@pytest.fixture
def sample_contract() -> SeedContract:
    return _contract("prod_launch")


class TestResolveSeedingEnvironment:
    def test_explicit_argument_wins(self):
        assert resolve_seeding_environment("production") == "production"

    def test_empty_env_returns_none(self, monkeypatch):
        monkeypatch.delenv("SEEDING_ENVIRONMENT", raising=False)
        assert resolve_seeding_environment() is None


class TestResolveAgentSeedFilters:
    def test_env_agent_slugs_override_contract(self, monkeypatch, sample_contract):
        monkeypatch.setenv("SEED_AGENT_SLUGS", "admin,helper")
        slugs, tags, caps = resolve_agent_seed_filters(sample_contract)
        assert slugs == ["admin", "helper"]
        assert tags is None
        assert caps is None

    def test_contract_agent_slugs_when_env_unset(self, monkeypatch):
        monkeypatch.delenv("SEED_AGENT_SLUGS", raising=False)
        contract = _contract("solo_agent", ecosystems=["admin"], agent_allow=["admin", "instinct"])
        slugs, _, _ = resolve_agent_seed_filters(contract)
        assert slugs == ["admin", "instinct"]


class TestRunContractAwareYamlSeed:
    @patch("modules.yaml_seeder.YAMLSeeder")
    @patch("modules.seeding.contract_aware_yaml_seed.get_active_seed_contract")
    @patch("modules.seeding.contract_aware_yaml_seed.get_seed_ecosystem_filter")
    def test_passes_contract_filters_to_seed_all(
        self,
        mock_filter,
        mock_contract,
        mock_seeder_cls,
        sample_contract,
    ):
        mock_contract.return_value = sample_contract
        mock_filter.return_value = ["admin", "public"]
        seeder = MagicMock()
        seeder.seed_all.return_value = {"ecosystems": ["admin", "public"]}
        mock_seeder_cls.return_value = seeder
        db = MagicMock()

        result, contract = run_contract_aware_yaml_seed(db)

        assert contract.profile == "prod_launch"
        assert result["ecosystems"] == ["admin", "public"]
        seeder.seed_all.assert_called_once_with(
            ecosystem_slugs=["admin", "public"],
            agent_slugs=None,
            agent_tags=None,
            capabilities=None,
            skip_model_validation=False,
        )
