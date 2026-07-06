"""Tests for `is_server_configured()` Pattern 6 — instance.secrets fallback.

Historical context: external Docker MCP servers (e.g. liminal-game) had
their shared-secret JWT signing key written into
`MCPServerInstance.secrets` by `_seed_external_docker_mcp_instances`, but
the discovery filter only consulted `ecosystem_secrets`. The split-store
contract meant a fully-seeded instance got filtered out as "missing
required credentials", tools never surfaced, and POLYGONE agents had
zero ability to call into the Liminal game engine.

Pattern 6 closes the gap: when the caller passes the instance,
`is_server_configured` consults the instance's `secrets` JSONB column as a
fifth/sixth lookup. The seed path now also mirrors generated values into
ecosystem_secrets so Pattern 5 hits independently — but Pattern 6 is the
defensive backstop for any future seed path that forgets the mirror.

These tests cover the fallback in isolation. Integration coverage (the
full seed-then-filter loop) lives under tests/integration/mcp/.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.mcp.tool_discovery import is_server_configured


def _make_definition(name: str, required_secrets):
    """Stub MCPServerDefinition. Avoids any ORM round-trip."""
    return SimpleNamespace(
        name=name,
        required_secrets=required_secrets,
    )


def _make_instance(secrets: dict | None):
    """Stub MCPServerInstance — only `secrets` is consulted by Pattern 6."""
    return SimpleNamespace(secrets=secrets)


@pytest.fixture
def silent_cred_service():
    """Patch UnifiedCredentialService so Patterns 1–5 all return empty.

    This forces the filter to fall through to Pattern 6 (instance.secrets)
    when an instance is passed, or fail closed when it isn't.
    """
    with patch("modules.services.credential_service.UnifiedCredentialService") as cls:
        instance = MagicMock()
        instance.get_provider_credentials.return_value = SimpleNamespace(
            is_configured=False, api_key=None, custom_config=None, custom_endpoint=None,
        )
        instance.get_tool_api_key.return_value = None
        instance.get_system_secret.return_value = None
        cls.return_value = instance
        yield cls


class TestPattern6InstanceSecretsFallback:
    """Pattern 6: instance.secrets is the canonical store for externally-
    seeded shared secrets. Must be honored when the caller passes the
    instance, ignored otherwise."""

    def test_instance_secrets_satisfies_required_key(self, silent_cred_service):
        definition = _make_definition(
            "liminal-game", required_secrets=["LIMINAL_AUTH_SECRET"],
        )
        instance = _make_instance({"LIMINAL_AUTH_SECRET": "deadbeef"})
        assert is_server_configured(definition, ecosystem_id=8, db=MagicMock(), instance=instance) is True

    def test_lowercase_key_also_matches(self, silent_cred_service):
        # Seeders sometimes store with snake_case lowercase; lookup should
        # try the snake_case form too.
        definition = _make_definition(
            "liminal-game", required_secrets=["LIMINAL_AUTH_SECRET"],
        )
        instance = _make_instance({"liminal_auth_secret": "deadbeef"})
        assert is_server_configured(definition, ecosystem_id=8, db=MagicMock(), instance=instance) is True

    def test_dict_form_with_key_field_resolves(self, silent_cred_service):
        # The full manifest dict shape (passed via capability_metadata.secret_details).
        definition = _make_definition(
            "liminal-game",
            required_secrets=[{
                "key": "LIMINAL_AUTH_SECRET",
                "env_var": "LIMINAL_AUTH_SECRET",
                "acquisition_method": "generate",
            }],
        )
        instance = _make_instance({"LIMINAL_AUTH_SECRET": "deadbeef"})
        assert is_server_configured(definition, ecosystem_id=8, db=MagicMock(), instance=instance) is True

    def test_empty_value_in_instance_secrets_is_treated_as_missing(self, silent_cred_service):
        definition = _make_definition(
            "liminal-game", required_secrets=["LIMINAL_AUTH_SECRET"],
        )
        instance = _make_instance({"LIMINAL_AUTH_SECRET": ""})
        assert is_server_configured(definition, ecosystem_id=8, db=MagicMock(), instance=instance) is False

    def test_none_instance_falls_through_to_other_patterns(self, silent_cred_service):
        # Without an instance, the filter cannot use Pattern 6. With all
        # other patterns mocked to return empty, the secret is unresolved.
        definition = _make_definition(
            "liminal-game", required_secrets=["LIMINAL_AUTH_SECRET"],
        )
        assert is_server_configured(definition, ecosystem_id=8, db=MagicMock(), instance=None) is False

    def test_unrelated_secret_in_instance_does_not_satisfy(self, silent_cred_service):
        definition = _make_definition(
            "liminal-game", required_secrets=["LIMINAL_AUTH_SECRET"],
        )
        instance = _make_instance({"SOME_OTHER_SECRET": "x"})
        assert is_server_configured(definition, ecosystem_id=8, db=MagicMock(), instance=instance) is False

    def test_non_dict_secrets_field_safely_ignored(self, silent_cred_service):
        # Legacy rows may have stringified JSON or None — must not crash.
        definition = _make_definition(
            "liminal-game", required_secrets=["LIMINAL_AUTH_SECRET"],
        )
        for bogus in [None, "{}", [], 42]:
            instance = _make_instance(bogus)
            assert is_server_configured(
                definition, ecosystem_id=8, db=MagicMock(), instance=instance,
            ) is False

    def test_no_required_secrets_always_passes(self, silent_cred_service):
        # The instance fallback only matters when required_secrets is non-
        # empty; servers without required secrets are always considered
        # configured.
        definition = _make_definition("admin", required_secrets=[])
        assert is_server_configured(definition, ecosystem_id=1, db=MagicMock(), instance=None) is True

    def test_pattern_5_takes_precedence_when_satisfied(self):
        # When ecosystem_secrets has the value (Pattern 5), Pattern 6 is
        # never consulted. Verify by setting instance.secrets to empty AND
        # making the cred service return a value.
        with patch("modules.services.credential_service.UnifiedCredentialService") as cls:
            cred = MagicMock()
            cred.get_provider_credentials.return_value = SimpleNamespace(
                is_configured=False, api_key=None, custom_config=None, custom_endpoint=None,
            )
            cred.get_tool_api_key.return_value = None
            # Pattern 4 (mcp namespace) returns nothing
            # Pattern 5 (server's own namespace) returns the value
            def _system_secret(component, name):
                if component == "liminal_game" and name == "liminal_auth_secret":
                    return "from-ecosystem-secrets"
                return None
            cred.get_system_secret.side_effect = _system_secret
            cls.return_value = cred

            definition = _make_definition(
                "liminal-game", required_secrets=["LIMINAL_AUTH_SECRET"],
            )
            # Empty instance secrets — should not matter
            instance = _make_instance({})
            assert is_server_configured(
                definition, ecosystem_id=8, db=MagicMock(), instance=instance,
            ) is True
