"""Tests for the local-coding-agent production environment gate.

The local-coding-agent is the platform's dev maintenance profile —
admin-tier categories, all MCP servers visible, no explicit allowlist.
Its threat model assumes a controlled dev/local box, not a public-
facing prod control plane. This module pins the contract:

    bootstrap_local_coding_agent refuses with a structured error in
    prod and only proceeds in non-prod environments.

The bootstrap function is the funnel point for every documented call
site (CLI reset, FastAPI startup task, manual Celery trigger, the three
superuser HTTP endpoints, the MCP server tool). Gating here catches
every path. The endpoints themselves are ALSO gated at router level in
runtime/api.py (defense in depth) but that's structural, not testable
at unit-level.

Per the platform's "no operator-facing env knobs for safety properties"
rule (feedback_no_operator_env_knobs.md), there is no override flag.
The gate uses get_current_environment() which derives from
LABORFORGE_ENV via the normal classification table.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


class TestBootstrapProdGate:
    """The bootstrap function must refuse in prod and proceed in non-prod."""

    @pytest.mark.parametrize("env", ["local", "dev", "minimal", "admin_only"])
    def test_non_prod_environments_proceed(self, env):
        """Every non-prod environment value should let bootstrap run.

        Patching at the service layer so we don't actually create rows;
        we just verify the env gate doesn't short-circuit the call.
        """
        from modules.services import local_coding_agent_registration_service as svc

        with patch.object(svc, "get_current_environment", return_value=env), \
             patch.object(svc, "LocalCodingAgentRegistrationService") as MockService:
            mock_instance = MagicMock()
            mock_instance.bootstrap.return_value = {"success": True, "agent_id": 99}
            MockService.return_value = mock_instance

            result = svc.bootstrap_local_coding_agent(db=MagicMock(), force=True)

        assert result["success"] is True
        assert result["agent_id"] == 99
        MockService.assert_called_once()
        mock_instance.bootstrap.assert_called_once_with(force=True)

    def test_prod_environment_refuses(self):
        """Prod must return a structured error without touching the service."""
        from modules.services import local_coding_agent_registration_service as svc

        with patch.object(svc, "get_current_environment", return_value="prod"), \
             patch.object(svc, "LocalCodingAgentRegistrationService") as MockService:

            result = svc.bootstrap_local_coding_agent(db=MagicMock(), force=True)

        assert result["success"] is False
        assert "prod" in result["error"].lower()
        assert result["environment"] == "prod"
        # The remediation message points operators at the right replacement
        assert "ExternalAgentAccess" in result["remediation"]
        # Critically: the registration service was NEVER instantiated
        MockService.assert_not_called()

    def test_prod_error_response_shape_is_stable(self):
        """Pin the exact shape so callers (CLI, FastAPI startup, the
        Celery task, the HTTP endpoints) can rely on it. Any change here
        is breaking; bump deliberately."""
        from modules.services import local_coding_agent_registration_service as svc

        with patch.object(svc, "get_current_environment", return_value="prod"):
            result = svc.bootstrap_local_coding_agent(db=MagicMock(), force=True)

        # Required keys
        for key in ("success", "error", "environment", "remediation"):
            assert key in result, f"missing key {key} in prod refusal shape"

        # Required values
        assert result["success"] is False
        assert isinstance(result["error"], str) and result["error"]
        assert result["environment"] == "prod"

    def test_unknown_environment_treated_as_non_prod(self):
        """get_current_environment can return values not in the standard set
        (e.g. workstation maps to 'local' per the mapping). Anything that
        isn't literally 'prod' should be allowed through. We test with a
        synthetic 'staging-eu' that the gate doesn't recognise to verify
        the gate uses equality, not membership in a non-prod set."""
        from modules.services import local_coding_agent_registration_service as svc

        with patch.object(svc, "get_current_environment", return_value="staging-eu"), \
             patch.object(svc, "LocalCodingAgentRegistrationService") as MockService:
            mock_instance = MagicMock()
            mock_instance.bootstrap.return_value = {"success": True}
            MockService.return_value = mock_instance

            result = svc.bootstrap_local_coding_agent(db=MagicMock(), force=True)

        # Gate is "not prod" — anything other than 'prod' passes.
        # If we wanted to tighten this further (only specific allowed
        # envs), this test should fail and a different gate predicate
        # used.
        assert result["success"] is True
        mock_instance.bootstrap.assert_called_once()
