"""Tests for the LocalAgentRegistrationService.bootstrap prod gate.

PR #344 added a prod gate at the ``bootstrap_local_coding_agent``
wrapper specifically. But the same base class powers cursor, windsurf,
vscode, and generic agent types, and those callers reach
``LocalAgentRegistrationService.bootstrap`` directly without going
through that wrapper. Without a gate on the parent method, those types
were still callable in prod.

This test pins the parent-class gate (defense in depth):

  - Every supported agent type refuses in prod.
  - All non-prod environments proceed.
  - The refusal shape is consistent (success / error / environment /
    agent_type / remediation).

Why two gates: the wrapper gate is the documented surface for
claude-code (still works, fires first, slightly different shape). The
parent-class gate is the backstop for all other agent types and for
any future caller that bypasses the wrapper.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


class TestParentClassProdGate:
    """The bootstrap method on the parent class must refuse in prod for
    every agent type."""

    @pytest.mark.parametrize("agent_type_value", [
        "claude_code", "cursor", "windsurf", "vscode", "generic",
    ])
    def test_prod_refuses_for_every_agent_type(self, agent_type_value):
        """Every supported AgentType must hit the gate when env=prod."""
        from modules.services import local_agent_registration_service as svc

        service = svc.LocalAgentRegistrationService.__new__(svc.LocalAgentRegistrationService)
        service.db = MagicMock()
        service.agent_type = MagicMock(value=agent_type_value)

        with patch("modules.mcp_environment_profiles.get_current_environment", return_value="prod"):
            result = svc.LocalAgentRegistrationService.bootstrap(service)

        assert result["success"] is False
        assert result["environment"] == "prod"
        assert result["agent_type"] == agent_type_value
        assert "ExternalAgentAccess" in result["remediation"]
        # Confirm the gate fires before any DB / admin-ecosystem lookup
        # (those would be called by self.get_admin_ecosystem() — patched out
        # implicitly because we used __new__ without __init__)

    @pytest.mark.parametrize("env", ["local", "dev", "minimal", "admin_only"])
    def test_non_prod_envs_proceed_past_gate(self, env):
        """Non-prod envs should pass the gate and reach get_admin_ecosystem.

        We stub get_admin_ecosystem to return None so we can observe
        that the gate didn't short-circuit; the function reaches the
        admin-eco check and exits cleanly with the documented missing-
        admin-ecosystem error instead of the prod-refusal error.
        """
        from modules.services import local_agent_registration_service as svc

        service = svc.LocalAgentRegistrationService.__new__(svc.LocalAgentRegistrationService)
        service.db = MagicMock()
        service.agent_type = MagicMock(value="claude_code")
        service.get_admin_ecosystem = MagicMock(return_value=None)

        with patch("modules.mcp_environment_profiles.get_current_environment", return_value=env):
            result = svc.LocalAgentRegistrationService.bootstrap(service)

        assert result["success"] is False
        # Different error — proves the gate passed and we reached the
        # admin-ecosystem check downstream
        assert "Admin ecosystem not found" in result["error"]
        # Critically: get_admin_ecosystem WAS called (gate passed)
        service.get_admin_ecosystem.assert_called_once()

    def test_prod_refusal_shape_is_stable(self):
        """Pin the shape so all callers (CLI reset, Celery task, HTTP
        endpoints, MCP tool) can rely on a uniform refusal response."""
        from modules.services import local_agent_registration_service as svc

        service = svc.LocalAgentRegistrationService.__new__(svc.LocalAgentRegistrationService)
        service.db = MagicMock()
        service.agent_type = MagicMock(value="claude_code")

        with patch("modules.mcp_environment_profiles.get_current_environment", return_value="prod"):
            result = svc.LocalAgentRegistrationService.bootstrap(service)

        for key in ("success", "error", "environment", "agent_type", "remediation"):
            assert key in result, f"missing key {key} in prod refusal shape"
        assert result["success"] is False
        assert isinstance(result["error"], str) and result["error"]
