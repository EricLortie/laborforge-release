"""
Tests for the agent-package seeder copying `ui_components` +
`ui_action_policy` from the manifest into `Agent.settings.ui_surface`.

Runtime enforcement of those declarations (frontend resource gate +
dispatcher policy gate) is meaningless if the data doesn't make it from
manifest → DB. This file pins that step.

Run via Docker:
  docker exec laborforge-dev-api-1 pytest tests/unit/import_package/test_ui_surface_seeding.py -v
"""

from unittest.mock import MagicMock

import pytest

from modules.services.agent_package_service import AgentPackageInstaller


def _build_attrs(
    manifest_overrides: dict | None = None,
    agent_config_overrides: dict | None = None,
) -> dict:
    """Drive `_build_agent_attrs` directly with minimal manifest + config.

    We're testing the manifest → settings.ui_surface transformation, not
    the full installation pipeline. The installer's other dependencies
    are not exercised here.
    """
    installer = AgentPackageInstaller(db=MagicMock(), user_id=None)
    manifest = {
        "format_version": "1.0",
        "package_id": "test",
        "agent_slug": "test-agent",
        "agent_name": "Test Agent",
        "display_name": "Test Agent",
        "version": "1.0.0",
    }
    if manifest_overrides:
        manifest.update(manifest_overrides)

    agent_config: dict = {"name": "Test Agent"}
    if agent_config_overrides:
        agent_config.update(agent_config_overrides)

    ecosystem = MagicMock()
    ecosystem.id = 7
    ecosystem.slug = "test-eco"

    return installer._build_agent_attrs(
        agent_config=agent_config,
        manifest=manifest,
        ecosystem=ecosystem,
        slug="test-agent",
    )


# ---------------------------------------------------------------------------
# Manifest UI fields → settings.ui_surface
# ---------------------------------------------------------------------------


def test_manifest_without_ui_fields_keeps_settings_unchanged():
    """An agent that doesn't declare ui_components / ui_action_policy must
    not get an empty `ui_surface` block — that would shift it from
    'DEFAULT-ALLOW (no declaration)' into 'strict-mode with empty allow-list'."""
    attrs = _build_attrs()
    settings = attrs["settings"]
    # settings can legitimately be None when no agent_config.settings AND
    # no manifest UI fields exist — that's the no-declaration state.
    assert settings is None or "ui_surface" not in settings


def test_manifest_ui_components_only_lands_under_settings_ui_surface():
    components = [
        {
            "name": "simulation-surface",
            "mcp_server": "polygone-ui",
            "resource_uri": "ui://polygone-ui/simulation-surface",
            "surfaces": ["chat"],
        }
    ]
    attrs = _build_attrs(manifest_overrides={"ui_components": components})
    settings = attrs["settings"]
    assert settings is not None
    assert "ui_surface" in settings
    assert settings["ui_surface"]["components"] == components
    # action_policy must not appear when only components is declared.
    assert "action_policy" not in settings["ui_surface"]


def test_manifest_ui_action_policy_only_lands_under_settings_ui_surface():
    policy = {
        "allow_tool_calls": ["get_simulation_surface"],
        "allow_prompts": True,
        "require_confirmation": [],
        "allow_synthetic_turns": True,
    }
    attrs = _build_attrs(manifest_overrides={"ui_action_policy": policy})
    settings = attrs["settings"]
    assert settings is not None
    assert settings["ui_surface"]["action_policy"] == policy
    assert "components" not in settings["ui_surface"]


def test_manifest_with_both_ui_components_and_policy_lands_under_one_block():
    components = [
        {
            "name": "event-feed",
            "mcp_server": "polygone-ui",
            "resource_uri": "ui://polygone-ui/event-feed",
        }
    ]
    policy = {"allow_tool_calls": ["*"]}
    attrs = _build_attrs(
        manifest_overrides={
            "ui_components": components,
            "ui_action_policy": policy,
        }
    )
    surface = attrs["settings"]["ui_surface"]
    assert surface["components"] == components
    assert surface["action_policy"] == policy


def test_ui_surface_merges_into_existing_agent_config_settings():
    """When `agent.yaml` provides its own settings (voice_profile etc.),
    the manifest's UI fields must merge in, not replace."""
    attrs = _build_attrs(
        manifest_overrides={
            "ui_components": [
                {
                    "name": "x",
                    "mcp_server": "polygone-ui",
                    "resource_uri": "ui://polygone-ui/x",
                }
            ]
        },
        agent_config_overrides={
            "settings": {"existing_key": "preserved"},
        },
    )
    settings = attrs["settings"]
    assert settings["existing_key"] == "preserved"
    assert settings["ui_surface"]["components"][0]["resource_uri"] == (
        "ui://polygone-ui/x"
    )


# ---------------------------------------------------------------------------
# Public agent payload exposes ui_surface
# ---------------------------------------------------------------------------


def test_public_agent_payload_surfaces_ui_surface_from_settings():
    from modules.permissions.access_policy import (
        AccessPolicyChecker,
        PermissionSet,
    )

    surface = {
        "components": [
            {
                "name": "simulation-surface",
                "mcp_server": "polygone-ui",
                "resource_uri": "ui://polygone-ui/simulation-surface",
                "surfaces": ["chat"],
            }
        ],
        "action_policy": {
            "allow_tool_calls": ["get_simulation_surface"],
            "allow_prompts": True,
            "allow_synthetic_turns": True,
        },
    }

    agent = MagicMock()
    agent.id = 1
    agent.slug = "apex"
    agent.name = "APEX"
    agent.enabled = True
    agent.access_level = "public"
    agent.listed = True
    agent.featured = True
    agent.chat_policy = "public"
    agent.chat_rate_limits = None
    agent.fork_policy = "disabled"
    agent.embed_policy = "disabled"
    agent.settings = {"ui_surface": surface, "other_thing": "preserved"}

    perms = PermissionSet(
        discover=True, view=True, interact=True, fork=False, embed=False, rate=False,
        rate_limited=False,
    )

    checker = AccessPolicyChecker(db=MagicMock())
    # sanitize_for_public + can_interact are heavy paths; stub them.
    checker.sanitize_for_public = MagicMock(return_value={"id": 1, "name": "APEX"})

    interaction_result = MagicMock(allowed=True, reason=None)
    checker.can_interact = MagicMock(return_value=interaction_result)

    payload = checker.build_public_agent_payload(agent, viewer=None, perms=perms)
    assert payload["ui_surface"] == surface
    # The non-ui_surface settings must NOT leak into the public payload.
    assert "settings" not in payload


def test_public_agent_payload_returns_none_when_agent_has_no_ui_surface():
    from modules.permissions.access_policy import (
        AccessPolicyChecker,
        PermissionSet,
    )

    agent = MagicMock()
    agent.id = 1
    agent.enabled = True
    agent.access_level = "public"
    agent.listed = True
    agent.featured = True
    agent.chat_policy = "public"
    agent.chat_rate_limits = None
    agent.fork_policy = "disabled"
    agent.embed_policy = "disabled"
    agent.settings = None

    perms = PermissionSet(
        discover=True, view=True, interact=True, fork=False, embed=False, rate=False,
        rate_limited=False,
    )

    checker = AccessPolicyChecker(db=MagicMock())
    checker.sanitize_for_public = MagicMock(return_value={"id": 1})
    checker.can_interact = MagicMock(return_value=MagicMock(allowed=True, reason=None))

    payload = checker.build_public_agent_payload(agent, viewer=None, perms=perms)
    assert payload["ui_surface"] is None


def test_public_agent_payload_handles_malformed_settings_gracefully():
    """Defense in depth — if agent.settings is somehow a list/string (shouldn't
    happen but JSONB is permissive), the public payload still serializes."""
    from modules.permissions.access_policy import (
        AccessPolicyChecker,
        PermissionSet,
    )

    agent = MagicMock()
    agent.id = 1
    agent.enabled = True
    agent.access_level = "public"
    agent.listed = True
    agent.featured = True
    agent.chat_policy = "public"
    agent.chat_rate_limits = None
    agent.fork_policy = "disabled"
    agent.embed_policy = "disabled"
    agent.settings = "this is not a dict"

    perms = PermissionSet(
        discover=True, view=True, interact=True, fork=False, embed=False, rate=False,
        rate_limited=False,
    )

    checker = AccessPolicyChecker(db=MagicMock())
    checker.sanitize_for_public = MagicMock(return_value={"id": 1})
    checker.can_interact = MagicMock(return_value=MagicMock(allowed=True, reason=None))

    payload = checker.build_public_agent_payload(agent, viewer=None, perms=perms)
    assert payload["ui_surface"] is None
