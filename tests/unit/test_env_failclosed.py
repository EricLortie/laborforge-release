"""Fail-closed environment resolution.

Both the MCP-profile resolver and the seed-contract resolver must treat an
unset/unknown environment as PRODUCTION, mirroring the canonical classifier in
modules.security.environment. The old fail-open 'dev' / 'local_launch_dev'
defaults caused the laborforge.io launch (2026-06-13) to seed dev-only MCP
servers and (potentially) the dev launch contract on a prod stack that set
ENVIRONMENT=production but not LABORFORGE_ENV / SEED_PROFILE.
"""

import pytest

from modules.mcp_environment_profiles import get_current_environment
from modules.seeding.seed_contracts import resolve_active_seed_profile


def _clear(monkeypatch):
    for var in (
        "LABORFORGE_ENV",
        "ENVIRONMENT",
        "SEED_PROFILE",
        "SEEDING_STRATEGY",
        "SEEDING_ENVIRONMENT",
    ):
        monkeypatch.delenv(var, raising=False)


# ── MCP environment profile ────────────────────────────────────────────────

def test_mcp_env_unset_everything_is_prod(monkeypatch):
    _clear(monkeypatch)
    # No LABORFORGE_ENV, no ENVIRONMENT -> fail closed to prod.
    assert get_current_environment() == "prod"


def test_mcp_env_environment_production_is_prod(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")
    assert get_current_environment() == "prod"


def test_mcp_env_environment_development_is_dev(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "development")
    assert get_current_environment() == "dev"


def test_mcp_env_explicit_local_is_honored(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")  # explicit LABORFORGE_ENV wins
    monkeypatch.setenv("LABORFORGE_ENV", "local")
    assert get_current_environment() == "local"


def test_mcp_env_explicit_prod_is_honored(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("LABORFORGE_ENV", "prod")
    assert get_current_environment() == "prod"


def test_mcp_env_unknown_value_fails_closed_to_prod(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("LABORFORGE_ENV", "banana")
    assert get_current_environment() == "prod"


def test_mcp_env_staging_fails_closed_to_prod(monkeypatch):
    # staging is production-grade per the canonical classifier.
    _clear(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "staging")
    assert get_current_environment() == "prod"


# ── Seed contract profile ──────────────────────────────────────────────────

def test_seed_profile_unset_everything_is_prod_launch(monkeypatch):
    _clear(monkeypatch)
    assert resolve_active_seed_profile() == "prod_launch"


def test_seed_profile_environment_production_is_prod_launch(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")
    assert resolve_active_seed_profile() == "prod_launch"


def test_seed_profile_environment_development_is_local_launch_dev(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "development")
    assert resolve_active_seed_profile() == "local_launch_dev"


def test_seed_profile_explicit_wins(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")  # explicit SEED_PROFILE wins
    monkeypatch.setenv("SEED_PROFILE", "oss_minimal")
    assert resolve_active_seed_profile() == "oss_minimal"


@pytest.mark.parametrize("strategy,expected", [
    ("minimal", "oss_minimal"),
    ("production", "prod_launch"),
])
def test_seed_profile_strategy_mapping(monkeypatch, strategy, expected):
    _clear(monkeypatch)
    monkeypatch.setenv("SEEDING_STRATEGY", strategy)
    assert resolve_active_seed_profile() == expected
