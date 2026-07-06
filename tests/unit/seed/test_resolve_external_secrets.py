"""Tests for `_resolve_external_secrets()` — the seeder-side secret resolver.

This function is the bridge between manifest-declared `required_secrets`
and the two persistent stores both ends of the JWT pair read from:

  - `MCPServerInstance.secrets` (JSONB) — read by the JWT minter
    (SharedSecretJwtMinter._resolve_signing_secret) to sign outgoing
    requests
  - `ecosystem_secrets` (encrypted DB column) — read by the discovery
    filter is_server_configured (Pattern 5) to gate tool surfacing

Three acquisition methods are supported:

  environment (default): read os.environ[<env_var>]; if absent the secret
    stays unresolved and the filter eventually marks the server as
    "missing required credentials". This is the legacy behaviour.

  generate: mint a fresh `secrets.token_urlsafe(32)` if no existing
    value lives in ecosystem_secrets, otherwise reuse the existing one.
    Subsequent resets preserve the value because ecosystem_secrets is
    checked FIRST and the generated value is persisted.

  manual: ecosystem_secrets is the only source; never auto-generate.
    Operator-supplied values only.

The function's responsibilities:
  1. Resolve each declared secret per its acquisition_method
  2. Mirror resolved values into ecosystem_secrets so Pattern 5 of the
     discovery filter passes
  3. Return the resolved dict for the caller to set as instance.secrets

These tests cover the resolver in isolation with a mocked
UnifiedCredentialService — no DB, no live env.
"""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def mock_cred_service():
    """Mock UnifiedCredentialService — captures set_system_secret writes and
    services get_system_secret reads from a per-test in-memory store."""
    store = {}

    def _get(component, name):
        return store.get((component, name))

    def _set(component, name, value, created_by_user_id=None):
        store[(component, name)] = value
        return True

    with patch("modules.services.credential_service.UnifiedCredentialService") as cls:
        instance = MagicMock()
        instance.get_system_secret.side_effect = _get
        instance.set_system_secret.side_effect = _set
        cls.return_value = instance
        yield store


@pytest.fixture
def clean_env():
    """Snapshot + restore LIMINAL_AUTH_SECRET across tests so they don't leak."""
    saved = os.environ.get("LIMINAL_AUTH_SECRET")
    os.environ.pop("LIMINAL_AUTH_SECRET", None)
    yield
    if saved is None:
        os.environ.pop("LIMINAL_AUTH_SECRET", None)
    else:
        os.environ["LIMINAL_AUTH_SECRET"] = saved


def _call(required_secrets, ecosystem_id=8):
    """Wrapper that imports and calls the function under test."""
    from modules.seed_mcp_instances import _resolve_external_secrets
    return _resolve_external_secrets(
        db=MagicMock(),
        definition_name="liminal-game",
        package_id="liminal-game",
        ecosystem_id=ecosystem_id,
        required_secrets=required_secrets,
    )


class TestAcquisitionMethodGenerate:
    """`generate`: mint fresh value if absent, persist to ecosystem_secrets,
    reuse on subsequent calls."""

    def test_generates_value_when_not_in_ecosystem_secrets(self, mock_cred_service, clean_env):
        out = _call([{
            "key": "LIMINAL_AUTH_SECRET",
            "env_var": "LIMINAL_AUTH_SECRET",
            "acquisition_method": "generate",
        }])
        assert "LIMINAL_AUTH_SECRET" in out
        assert len(out["LIMINAL_AUTH_SECRET"]) >= 32  # token_urlsafe(32) produces ≥43 chars

        # Mirror to ecosystem_secrets
        assert mock_cred_service[("liminal_game", "liminal_auth_secret")] == out["LIMINAL_AUTH_SECRET"]

    def test_reuses_existing_value_across_resets(self, mock_cred_service, clean_env):
        # Simulate a prior run that already persisted the secret
        mock_cred_service[("liminal_game", "liminal_auth_secret")] = "persisted-value-from-prior-reset"

        out = _call([{
            "key": "LIMINAL_AUTH_SECRET",
            "env_var": "LIMINAL_AUTH_SECRET",
            "acquisition_method": "generate",
        }])
        assert out["LIMINAL_AUTH_SECRET"] == "persisted-value-from-prior-reset"

    def test_two_generate_calls_get_distinct_values(self, mock_cred_service, clean_env):
        # First call generates
        out1 = _call([{
            "key": "LIMINAL_AUTH_SECRET",
            "env_var": "LIMINAL_AUTH_SECRET",
            "acquisition_method": "generate",
        }])
        # Clear the store (simulating fresh deploy)
        mock_cred_service.clear()
        out2 = _call([{
            "key": "LIMINAL_AUTH_SECRET",
            "env_var": "LIMINAL_AUTH_SECRET",
            "acquisition_method": "generate",
        }])
        assert out1["LIMINAL_AUTH_SECRET"] != out2["LIMINAL_AUTH_SECRET"]


class TestAcquisitionMethodEnvironment:
    """`environment` (default): read os.environ. Mirror to ecosystem_secrets
    when found so subsequent reads via the filter Pattern 5 succeed."""

    def test_reads_from_environment_when_set(self, mock_cred_service, clean_env):
        os.environ["LIMINAL_AUTH_SECRET"] = "env-supplied-value"
        out = _call([{
            "key": "LIMINAL_AUTH_SECRET",
            "env_var": "LIMINAL_AUTH_SECRET",
            "acquisition_method": "environment",
        }])
        assert out["LIMINAL_AUTH_SECRET"] == "env-supplied-value"
        assert mock_cred_service[("liminal_game", "liminal_auth_secret")] == "env-supplied-value"

    def test_unresolved_when_env_missing(self, mock_cred_service, clean_env):
        out = _call([{
            "key": "LIMINAL_AUTH_SECRET",
            "env_var": "LIMINAL_AUTH_SECRET",
            "acquisition_method": "environment",
        }])
        assert "LIMINAL_AUTH_SECRET" not in out
        # Nothing persisted either
        assert ("liminal_game", "liminal_auth_secret") not in mock_cred_service

    def test_default_method_is_environment(self, mock_cred_service, clean_env):
        # Omitted acquisition_method defaults to "environment"
        os.environ["LIMINAL_AUTH_SECRET"] = "from-env"
        out = _call([{
            "key": "LIMINAL_AUTH_SECRET",
            "env_var": "LIMINAL_AUTH_SECRET",
        }])
        assert out["LIMINAL_AUTH_SECRET"] == "from-env"


class TestAcquisitionMethodManual:
    """`manual`: ecosystem_secrets only; no auto-generate, no env read."""

    def test_returns_existing_ecosystem_secret(self, mock_cred_service, clean_env):
        mock_cred_service[("liminal_game", "liminal_auth_secret")] = "operator-supplied"
        out = _call([{
            "key": "LIMINAL_AUTH_SECRET",
            "env_var": "LIMINAL_AUTH_SECRET",
            "acquisition_method": "manual",
        }])
        assert out["LIMINAL_AUTH_SECRET"] == "operator-supplied"

    def test_does_not_generate_when_missing(self, mock_cred_service, clean_env):
        out = _call([{
            "key": "LIMINAL_AUTH_SECRET",
            "env_var": "LIMINAL_AUTH_SECRET",
            "acquisition_method": "manual",
        }])
        assert "LIMINAL_AUTH_SECRET" not in out
        # And does not write a value
        assert ("liminal_game", "liminal_auth_secret") not in mock_cred_service

    def test_ignores_env_var_in_manual_mode(self, mock_cred_service, clean_env):
        # Even if env is set, manual mode ignores it — only ecosystem_secrets
        # is the source.
        os.environ["LIMINAL_AUTH_SECRET"] = "env-value-should-be-ignored"
        out = _call([{
            "key": "LIMINAL_AUTH_SECRET",
            "env_var": "LIMINAL_AUTH_SECRET",
            "acquisition_method": "manual",
        }])
        assert "LIMINAL_AUTH_SECRET" not in out


class TestEdgeCases:
    """Defensive shape handling — string entries, missing fields, mixed
    acquisition methods, etc."""

    def test_string_form_treated_as_environment_default(self, mock_cred_service, clean_env):
        # Legacy list-of-strings format from older manifests.
        os.environ["SOME_SECRET"] = "x"
        out = _call(["SOME_SECRET"])
        assert out["SOME_SECRET"] == "x"

    def test_string_form_unresolved_when_env_missing(self, mock_cred_service, clean_env):
        out = _call(["SOME_SECRET"])
        assert out == {}

    def test_missing_key_field_skipped(self, mock_cred_service, clean_env):
        out = _call([{"description": "no key"}])
        assert out == {}

    def test_unknown_acquisition_method_falls_back_to_environment(self, mock_cred_service, clean_env):
        os.environ["SOME_SECRET"] = "fallback-via-env"
        out = _call([{
            "key": "SOME_SECRET",
            "env_var": "SOME_SECRET",
            "acquisition_method": "bogus-method",
        }])
        assert out["SOME_SECRET"] == "fallback-via-env"

    def test_multiple_secrets_independent(self, mock_cred_service, clean_env):
        os.environ["SECRET_A"] = "a-value"
        out = _call([
            {"key": "SECRET_A", "env_var": "SECRET_A", "acquisition_method": "environment"},
            {"key": "SECRET_B", "env_var": "SECRET_B", "acquisition_method": "generate"},
        ])
        assert out["SECRET_A"] == "a-value"
        assert "SECRET_B" in out
        assert len(out["SECRET_B"]) >= 32
        # Both mirrored to ecosystem_secrets
        assert mock_cred_service[("liminal_game", "secret_a")] == "a-value"
        assert mock_cred_service[("liminal_game", "secret_b")] == out["SECRET_B"]
