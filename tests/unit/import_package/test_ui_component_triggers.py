"""
Tests for the agent-package manifest's ``ui_components[].triggers``
schema — the declarative wiring from tool calls to UI components that
lets tenants bind data → render with zero platform code.

Run via Docker:
  docker exec laborforge-dev-api-1 pytest tests/unit/import_package/test_ui_component_triggers.py -v
"""

import pytest
from pydantic import ValidationError

from modules.import_package.models import (
    AgentPackageManifest,
    UIComponentDeclaration,
    UIComponentToolMatch,
    UIComponentTriggers,
)


class TestUIComponentToolMatch:
    def test_mcp_server_only_is_valid(self):
        """Matching by server alone is the 'one renderer for all tools
        from this server' shape."""
        match = UIComponentToolMatch(mcp_server="liminal-game")
        assert match.mcp_server == "liminal-game"
        assert match.tool_name is None

    def test_tool_name_only_is_valid(self):
        match = UIComponentToolMatch(tool_name="GetSimulationSurface")
        assert match.tool_name == "GetSimulationSurface"
        assert match.mcp_server is None

    def test_both_set_is_valid(self):
        match = UIComponentToolMatch(
            mcp_server="liminal-game", tool_name="GetSimulationSurface"
        )
        assert match.mcp_server == "liminal-game"
        assert match.tool_name == "GetSimulationSurface"

    def test_empty_rejects(self):
        """At least one field must be set — otherwise the trigger
        matches everything, which would be a footgun."""
        with pytest.raises((ValueError, ValidationError)):
            UIComponentToolMatch()


class TestUIComponentDeclaration:
    def _base(self, **overrides):
        base = {
            "name": "simulation-surface",
            "mcp_server": "ecosystem-ui",
            "resource_uri": "ui://ecosystem-ui/polygone/simulation-surface",
        }
        base.update(overrides)
        return base

    def test_declaration_without_triggers_still_parses(self):
        """Backward compat — components can declare a UI without binding
        to a tool (manual render via skills, or rendering via a tool
        that emits its own _meta.ui)."""
        decl = UIComponentDeclaration(**self._base())
        assert decl.triggers is None

    def test_declaration_with_full_trigger(self):
        decl = UIComponentDeclaration(
            **self._base(
                triggers={
                    "tool_results_matching": {
                        "mcp_server": "liminal-game",
                        "tool_name": "GetSimulationSurface",
                    }
                }
            )
        )
        assert decl.triggers is not None
        assert decl.triggers.tool_results_matching is not None
        assert decl.triggers.tool_results_matching.mcp_server == "liminal-game"
        assert decl.triggers.tool_results_matching.tool_name == "GetSimulationSurface"

    def test_declaration_with_server_wildcard_trigger(self):
        decl = UIComponentDeclaration(
            **self._base(
                triggers={"tool_results_matching": {"mcp_server": "liminal-game"}}
            )
        )
        assert decl.triggers.tool_results_matching.tool_name is None
        assert decl.triggers.tool_results_matching.mcp_server == "liminal-game"


class TestAgentManifestUIComponentsWithTriggers:
    def _minimal(self, **overrides):
        base = {
            "format_version": "1.0",
            "package_id": "test-agent",
            "display_name": "Test",
            "description": "Test",
            "version": "1.0.0",
            "agent_slug": "test-agent",
            "agent_name": "Test",
        }
        base.update(overrides)
        return base

    def test_manifest_accepts_components_with_triggers(self):
        manifest = AgentPackageManifest(
            **self._minimal(
                ui_components=[
                    {
                        "name": "simulation-surface",
                        "mcp_server": "ecosystem-ui",
                        "resource_uri": "ui://ecosystem-ui/polygone/simulation-surface",
                        "triggers": {
                            "tool_results_matching": {
                                "mcp_server": "liminal-game",
                                "tool_name": "GetSimulationSurface",
                            }
                        },
                    }
                ]
            )
        )
        assert manifest.ui_components is not None
        assert len(manifest.ui_components) == 1
        comp = manifest.ui_components[0]
        assert comp.triggers is not None
        assert comp.triggers.tool_results_matching.mcp_server == "liminal-game"

    def test_manifest_mixes_components_with_and_without_triggers(self):
        """Mixing styles is allowed — some components bind to tools, some
        are manually invoked. Useful for skill-driven UIs."""
        manifest = AgentPackageManifest(
            **self._minimal(
                ui_components=[
                    {
                        "name": "auto-bound",
                        "mcp_server": "ecosystem-ui",
                        "resource_uri": "ui://ecosystem-ui/polygone/a",
                        "triggers": {
                            "tool_results_matching": {"mcp_server": "liminal-game"}
                        },
                    },
                    {
                        "name": "manual",
                        "mcp_server": "ecosystem-ui",
                        "resource_uri": "ui://ecosystem-ui/polygone/b",
                    },
                ]
            )
        )
        assert manifest.ui_components[0].triggers is not None
        assert manifest.ui_components[1].triggers is None

    def test_invalid_trigger_propagates_validation_error(self):
        with pytest.raises(ValidationError):
            AgentPackageManifest(
                **self._minimal(
                    ui_components=[
                        {
                            "name": "bad",
                            "mcp_server": "ecosystem-ui",
                            "resource_uri": "ui://ecosystem-ui/polygone/x",
                            "triggers": {"tool_results_matching": {}},
                        }
                    ]
                )
            )

    def test_round_trip_via_json(self):
        """Serialize-then-parse must preserve the triggers block."""
        original = AgentPackageManifest(
            **self._minimal(
                ui_components=[
                    {
                        "name": "x",
                        "mcp_server": "ecosystem-ui",
                        "resource_uri": "ui://ecosystem-ui/polygone/x",
                        "triggers": {
                            "tool_results_matching": {
                                "mcp_server": "liminal-game",
                                "tool_name": "GetFoo",
                            }
                        },
                    }
                ]
            )
        )
        as_dict = original.model_dump(mode="json", exclude_none=True)
        reloaded = AgentPackageManifest(**as_dict)
        m = reloaded.ui_components[0].triggers.tool_results_matching
        assert m.mcp_server == "liminal-game"
        assert m.tool_name == "GetFoo"
