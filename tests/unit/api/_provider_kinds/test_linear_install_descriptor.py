"""PR #15: verify Linear is a complete, consistent install target.

Linear is the reference **tier-A OAuth-with-no-co-write** install
(distinct from Discord's bot-token shape and Google Calendar's
OAuth+ConnectedAccount shape).

These tests are deliberately code-light: they assert the existing
project-kind YAML descriptor + the ``INTEGRATION_OAUTH_CONFIGS``
entry for Linear are mutually consistent so an install ceremony
can run through to ``active`` without hitting a config mismatch
mid-flow.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import pytest
import yaml


_KIND_YAML_SEARCH_DIRS = [
    Path("/app/imports/packages/platform/system/provider_kinds"),
    Path("imports/packages/platform/system/provider_kinds"),
]


def _load_project_yaml() -> Dict[str, Any]:
    for d in _KIND_YAML_SEARCH_DIRS:
        candidate = d / "project.yaml"
        if candidate.is_file():
            return yaml.safe_load(candidate.read_text(encoding="utf-8"))
    pytest.skip(
        "project.yaml not present in this environment "
        f"(searched {[str(p) for p in _KIND_YAML_SEARCH_DIRS]})"
    )


# ---------------------------------------------------------------------------
# Descriptor presence
# ---------------------------------------------------------------------------


class TestProjectDescriptorPresence:
    def test_integration_self_block_present(self):
        data = _load_project_yaml()
        assert "integration_self" in data, (
            "project kind YAML must carry an integration_self block — "
            "Linear (PR #15) is one of the providers it covers"
        )

    def test_credential_shapes_cover_linear_oauth(self):
        block = _load_project_yaml()["integration_self"]
        shapes = block.get("credential_shapes") or []
        slots = {s["slot"] for s in shapes}
        # Linear's OAuth response shape lands access_token +
        # refresh_token. Both must be declared shapes or the install
        # ceremony's per-shape capability check will refuse storage.
        assert "access_token" in slots
        assert "refresh_token" in slots

    def test_credential_shapes_cover_client_secret(self):
        # The "bring your own Linear OAuth app" path needs the tenant
        # to supply client_id + client_secret before initiate_oauth
        # can build the authorize URL.
        block = _load_project_yaml()["integration_self"]
        shapes = block.get("credential_shapes") or []
        slots = {s["slot"] for s in shapes}
        assert "client_secret" in slots, (
            "Linear install needs tenant-supplied client_secret on the "
            "BYO-OAuth-app path"
        )

    def test_install_ceremony_states_are_complete(self):
        block = _load_project_yaml()["integration_self"]
        ceremony = block.get("install_ceremony") or []
        # The state machine must walk every state the MCP tools
        # advance through.
        required = {
            "proposed",
            "awaiting_creds",
            "credentials_stored",
            "binding_created",
            "verified",
            "active",
        }
        missing = required - set(ceremony)
        assert not missing, (
            f"install_ceremony missing required states: {sorted(missing)}"
        )

    def test_no_co_writes_for_project_kind(self):
        # Linear (and Jira / GitHub Issues) install at the workspace
        # level, not the user-account level — no ``ConnectedAccount``
        # co-write. If a future PR adds one, this test should fail
        # loudly so the runbook can be updated alongside.
        block = _load_project_yaml()["integration_self"]
        co_writes = block.get("co_writes") or []
        assert co_writes == [], (
            f"project kind unexpectedly declares co_writes={co_writes!r}; "
            f"update LINEAR_AGENT_INSTALL.md to describe the new shape"
        )


# ---------------------------------------------------------------------------
# OAuth config presence
# ---------------------------------------------------------------------------


class TestLinearOAuthConfig:
    def test_config_registered(self):
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        assert "linear" in INTEGRATION_OAUTH_CONFIGS

    def test_provider_type_is_project(self):
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        cfg = INTEGRATION_OAUTH_CONFIGS["linear"]
        assert cfg.provider_type == "project"

    def test_authorize_and_token_endpoints_set(self):
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        cfg = INTEGRATION_OAUTH_CONFIGS["linear"]
        assert cfg.authorization_endpoint.startswith("https://linear.app/")
        assert cfg.token_endpoint.startswith("https://api.linear.app/")

    def test_supports_refresh_true(self):
        # Refresh is needed for long-running agent installs. If a
        # future Linear API change removes refresh support, this test
        # is the canary.
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        cfg = INTEGRATION_OAUTH_CONFIGS["linear"]
        assert cfg.supports_refresh is True

    def test_scope_set_covers_issue_create(self):
        # Minimum capability surface for a useful Linear agent: read +
        # create issues + create comments. If we ever trim this we
        # need to update the runbook.
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        cfg = INTEGRATION_OAUTH_CONFIGS["linear"]
        scopes = set(cfg.default_scopes)
        assert "read" in scopes
        assert "issues:create" in scopes
        assert "comments:create" in scopes


# ---------------------------------------------------------------------------
# Cross-consistency
# ---------------------------------------------------------------------------


class TestDescriptorOAuthAlignment:
    def test_oauth_token_shapes_in_descriptor_match_oauth_response(self):
        """The OAuth code-exchange returns ``access_token`` +
        ``refresh_token``. Both must have a credential slot in the
        descriptor or ``_store_integration_credential`` will reject
        them post-OAuth.
        """
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        cfg = INTEGRATION_OAUTH_CONFIGS["linear"]
        block = _load_project_yaml()["integration_self"]
        slots = {s["slot"] for s in block.get("credential_shapes") or []}
        assert "access_token" in slots
        # Refresh advertised → must have a slot.
        if cfg.supports_refresh:
            assert "refresh_token" in slots
