"""
Unit tests for the agent-package UI surface declarations:

  - UIComponentDeclaration (ui:// URI validation, surface allowlist)
  - UIActionPolicy (defaults, gating shape)
  - AgentPackageManifest.{ui_components, ui_action_policy} (optional,
    backward-compatible)

Run via Docker:
  docker exec laborforge-dev-api-1 pytest tests/unit/import_package/test_ui_surface.py -v
"""

import pytest
from pydantic import ValidationError

from modules.import_package.models import (
    AgentPackageManifest,
    UIActionPolicy,
    UIComponentDeclaration,
)


class TestUIComponentDeclaration:
    """Validate UIComponentDeclaration shape and ui:// URI guard."""

    def _required(self, **overrides):
        base = {
            "name": "glossary-card",
            "mcp_server": "content",
            "resource_uri": "ui://content/glossary-card",
        }
        base.update(overrides)
        return base

    def test_minimal_declaration(self):
        decl = UIComponentDeclaration(**self._required())
        assert decl.name == "glossary-card"
        assert decl.mcp_server == "content"
        # Default surface is chat-only.
        assert decl.surfaces == ["chat"]

    def test_accepts_multiple_surfaces(self):
        decl = UIComponentDeclaration(
            **self._required(surfaces=["chat", "panel"])
        )
        assert decl.surfaces == ["chat", "panel"]

    def test_rejects_unknown_surface(self):
        with pytest.raises(ValidationError):
            UIComponentDeclaration(
                **self._required(surfaces=["chat", "kitchen-sink"])
            )

    def test_rejects_non_ui_scheme(self):
        for bad in [
            "https://content/glossary-card",
            "ui:content/glossary-card",
            "glossary-card",
            "",
        ]:
            with pytest.raises(ValidationError):
                UIComponentDeclaration(
                    **self._required(resource_uri=bad)
                )

    def test_rejects_uri_without_server_segment(self):
        for bad in ["ui://", "ui:///component", "ui://content"]:
            with pytest.raises(ValidationError):
                UIComponentDeclaration(
                    **self._required(resource_uri=bad)
                )

    def test_mime_type_optional(self):
        decl = UIComponentDeclaration(
            **self._required(mime_type=(
                "application/vnd.mcp-ui.remote-dom+javascript; framework=react"
            ))
        )
        assert decl.mime_type is not None
        assert "remote-dom" in decl.mime_type


class TestUIActionPolicy:
    """Validate UIActionPolicy defaults and shape."""

    def test_defaults(self):
        policy = UIActionPolicy()
        # Defaults are deliberately conservative for tool dispatch and
        # permissive for prompts/synthetic-turns. Conservative-tool is the
        # safe stance; tightening prompts/turns can be a future evolution
        # once we see what agents actually want.
        assert policy.allow_tool_calls == []
        assert policy.allow_prompts is True
        assert policy.require_confirmation == []
        assert policy.allow_synthetic_turns is True

    def test_wildcard_allow(self):
        policy = UIActionPolicy(allow_tool_calls=["*"])
        assert policy.allow_tool_calls == ["*"]

    def test_explicit_tool_list(self):
        policy = UIActionPolicy(
            allow_tool_calls=["search_docs", "add_memory"],
            require_confirmation=["archive_entity"],
            allow_synthetic_turns=False,
        )
        assert "archive_entity" in policy.require_confirmation
        assert policy.allow_synthetic_turns is False


class TestAgentPackageManifestUISurface:
    """Validate the agent manifest still parses without UI fields, and
    accepts the new optional UI fields in their full form."""

    def _minimal_kwargs(self, **overrides):
        base = {
            "format_version": "1.0",
            "package_id": "researcher",
            "display_name": "Researcher",
            "description": "Research assistant",
            "version": "1.0.0",
            "agent_slug": "researcher",
            "agent_name": "Researcher",
        }
        base.update(overrides)
        return base

    def test_manifest_without_ui_fields_still_parses(self):
        """Backward compatibility: existing manifests must keep working."""
        manifest = AgentPackageManifest(**self._minimal_kwargs())
        assert manifest.ui_components is None
        assert manifest.ui_action_policy is None

    def test_manifest_with_ui_components(self):
        manifest = AgentPackageManifest(
            **self._minimal_kwargs(
                ui_components=[
                    {
                        "name": "glossary-card",
                        "mcp_server": "content",
                        "resource_uri": "ui://content/glossary-card",
                        "description": "Glossary entry card",
                    },
                    {
                        "name": "memory-form",
                        "mcp_server": "memory",
                        "resource_uri": "ui://memory/add-memory-form",
                        "surfaces": ["chat", "modal"],
                    },
                ]
            )
        )
        assert manifest.ui_components is not None
        assert len(manifest.ui_components) == 2
        names = [c.name for c in manifest.ui_components]
        assert "glossary-card" in names
        assert "memory-form" in names

    def test_manifest_with_action_policy(self):
        manifest = AgentPackageManifest(
            **self._minimal_kwargs(
                ui_action_policy={
                    "allow_tool_calls": ["search_docs"],
                    "require_confirmation": ["archive_entity"],
                    "allow_prompts": False,
                }
            )
        )
        assert manifest.ui_action_policy is not None
        assert manifest.ui_action_policy.allow_prompts is False
        assert "search_docs" in manifest.ui_action_policy.allow_tool_calls
        # Untouched defaults stay default.
        assert manifest.ui_action_policy.allow_synthetic_turns is True

    def test_round_trip_via_json(self):
        """Round-trip a manifest with UI surface through dump/load."""
        original = AgentPackageManifest(
            **self._minimal_kwargs(
                ui_components=[
                    {
                        "name": "settings-form",
                        "mcp_server": "admin",
                        "resource_uri": "ui://admin/settings-form",
                    }
                ],
                ui_action_policy={"allow_tool_calls": ["*"]},
            )
        )
        as_dict = original.model_dump(mode="json", exclude_none=True)
        reloaded = AgentPackageManifest(**as_dict)
        assert reloaded.ui_components is not None
        assert reloaded.ui_components[0].name == "settings-form"
        assert reloaded.ui_action_policy is not None
        assert reloaded.ui_action_policy.allow_tool_calls == ["*"]

    def test_bad_resource_uri_rejected_at_manifest_level(self):
        """Validation errors at the nested level bubble up to the manifest."""
        with pytest.raises(ValidationError):
            AgentPackageManifest(
                **self._minimal_kwargs(
                    ui_components=[
                        {
                            "name": "bad",
                            "mcp_server": "content",
                            "resource_uri": "https://example.org/bad",
                        }
                    ]
                )
            )
