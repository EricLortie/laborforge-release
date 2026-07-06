"""PR #16: verify Slack is a complete, consistent install target.

Slack is the reference **tier-A OAuth-into-a-workspace-with-bot-
identity** install:

  - OAuth v2 against ``slack.com/oauth/v2/authorize``.
  - Workspace-scoped — no ``ConnectedAccount`` co-write (Slack
    identity stays on the ``CommunicationProvider`` row).
  - Three credential shapes: bot ``access_token`` + per-tenant
    ``client_secret`` + Events API ``signing_secret``.

Tests verify the communication-kind YAML descriptor + the
``INTEGRATION_OAUTH_CONFIGS["slack"]`` entry are mutually consistent
so an install ceremony can run through to ``active`` without hitting
a config mismatch.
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


def _load_communication_yaml() -> Dict[str, Any]:
    for d in _KIND_YAML_SEARCH_DIRS:
        candidate = d / "communication.yaml"
        if candidate.is_file():
            return yaml.safe_load(candidate.read_text(encoding="utf-8"))
    pytest.skip("communication.yaml not present")


# ---------------------------------------------------------------------------
# Descriptor shape
# ---------------------------------------------------------------------------


class TestCommunicationDescriptorForSlack:
    def test_block_present(self):
        data = _load_communication_yaml()
        assert "integration_self" in data

    def test_bot_token_slot_present(self):
        # Discord uses this slot too; the install proposal's
        # provider_name narrows. But the slot must exist or Slack
        # store_integration_credential refuses.
        block = _load_communication_yaml()["integration_self"]
        slots = {s["slot"] for s in block.get("credential_shapes") or []}
        assert "bot_token" in slots

    def test_signing_secret_slot_present(self):
        # Slack's Events API requires signing-secret-based signature
        # verification. Without this slot, the inbound webhook can't
        # be configured.
        block = _load_communication_yaml()["integration_self"]
        slots = {s["slot"] for s in block.get("credential_shapes") or []}
        assert "signing_secret" in slots, (
            "Slack install requires a signing_secret slot for Events "
            "API signature verification"
        )

    def test_oauth_token_slot_present(self):
        # The OAuth v2 token exchange returns the bot ``access_token``
        # which lands here.
        block = _load_communication_yaml()["integration_self"]
        slots = {s["slot"] for s in block.get("credential_shapes") or []}
        assert "access_token" in slots

    def test_install_ceremony_includes_inbound_routing(self):
        block = _load_communication_yaml()["integration_self"]
        ceremony = block.get("install_ceremony") or []
        # Slack's install runs an event subscription smoke step in
        # verify_install (parallels Discord's slash-command sync).
        assert "inbound_routing_configured" in ceremony

    def test_no_co_writes_for_communication_kind(self):
        # Slack identity is workspace-scoped, not user-scoped — no
        # ConnectedAccount co-write. If a future PR adds one, the
        # runbook teardown procedure needs updating because
        # cleaning up the ConnectedAccount would tear down every
        # tenant's Slack install sharing the same Slack workspace.
        block = _load_communication_yaml()["integration_self"]
        co_writes = block.get("co_writes") or []
        assert co_writes == []


# ---------------------------------------------------------------------------
# OAuth config presence
# ---------------------------------------------------------------------------


class TestSlackOAuthConfig:
    def test_config_registered(self):
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        assert "slack" in INTEGRATION_OAUTH_CONFIGS, (
            "Slack OAuth config must be registered for the install "
            "ceremony to run initiate_oauth"
        )

    def test_provider_type_is_communication(self):
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        cfg = INTEGRATION_OAUTH_CONFIGS["slack"]
        assert cfg.provider_type == "communication"

    def test_authorize_and_token_endpoints_point_at_slack(self):
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        cfg = INTEGRATION_OAUTH_CONFIGS["slack"]
        assert "slack.com/oauth/v2/authorize" in cfg.authorization_endpoint
        assert "slack.com/api/oauth.v2.access" in cfg.token_endpoint

    def test_supports_refresh_false(self):
        # Workspace tokens don't expire. Token rotation is opt-in
        # on the Slack app and not enabled at the platform level
        # yet. If we ever flip the app to rotating tokens, this test
        # is the canary to update the install ceremony + refresh
        # service together.
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        cfg = INTEGRATION_OAUTH_CONFIGS["slack"]
        assert cfg.supports_refresh is False

    def test_default_scopes_cover_minimum_bot_capabilities(self):
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        cfg = INTEGRATION_OAUTH_CONFIGS["slack"]
        scopes = set(cfg.default_scopes)
        # Minimum capability surface for a useful Slack agent:
        # respond to mentions, post messages, run slash commands.
        for required in (
            "app_mentions:read",
            "chat:write",
            "commands",
        ):
            assert required in scopes, (
                f"default_scopes missing {required!r} — the install "
                f"ceremony won't produce a usable bot identity"
            )

    def test_token_format_is_bearer(self):
        from modules.services.integration_oauth_service import (
            INTEGRATION_OAUTH_CONFIGS,
        )

        cfg = INTEGRATION_OAUTH_CONFIGS["slack"]
        assert cfg.token_format == "bearer"


# ---------------------------------------------------------------------------
# Cross-consistency
# ---------------------------------------------------------------------------


class TestDescriptorOAuthAlignment:
    def test_oauth_token_response_shape_has_a_slot(self):
        """Slack's ``oauth.v2.access`` returns ``access_token`` (bot
        token, top-level). The descriptor must have a slot for it
        or ``store_integration_credential`` rejects the post-OAuth
        write.
        """
        block = _load_communication_yaml()["integration_self"]
        slots = {s["slot"] for s in block.get("credential_shapes") or []}
        assert "access_token" in slots

    def test_no_refresh_token_slot_required_when_supports_refresh_false(
        self,
    ):
        # The communication kind has a ``refresh_token`` slot
        # declared optional (other kinds in the same shape might
        # eventually use refresh). Slack's OAuth response never
        # populates it, but the slot being declared is fine —
        # ``required: false`` keeps the install from rejecting
        # Slack for not supplying it. This test is a sanity check
        # that the slot stays optional.
        block = _load_communication_yaml()["integration_self"]
        refresh = next(
            (s for s in block.get("credential_shapes") or []
             if s["slot"] == "refresh_token"),
            None,
        )
        if refresh is not None:
            assert refresh.get("required") is False, (
                "refresh_token slot must be optional — Slack's OAuth "
                "v2 response doesn't include one"
            )
