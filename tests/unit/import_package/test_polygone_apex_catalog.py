"""
Catalog consistency for the POLYGONE × Liminal reference integration.

Pins the cross-file invariants that make the *data-only* tenant pattern
work end-to-end without any tenant Python:
  - APEX agent manifest declares the right ``required_mcp_servers``,
    ``ui_components``, ``ui_action_policy`` shape.
  - Every UI component APEX declares resolves to a real file under
    ``imports/packages/platform/ecosystems/polygone/ui-assets/``.
  - Every ``triggers.tool_results_matching`` references a server
    APEX has access to via ``required_mcp_servers``.
  - The ``ecosystem-ui`` server package + Python module are wired.
  - No tenant-specific Python lives under ``modules/mcp_servers/``
    (the architectural contract: tenants ship data, not code).

If any of these drift, the integration silently breaks at chat time
(tool result fires, no _meta.ui synthesized, no inline render). This
test fails-loud instead.

Run via Docker:
  docker exec laborforge-dev-api-1 pytest tests/unit/import_package/test_polygone_apex_catalog.py -v
"""

import json
import re
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
APEX_MANIFEST = REPO_ROOT / "imports" / "packages" / "agents" / "apex" / "manifest.json"
POLYGONE_UI_ASSETS = (
    REPO_ROOT / "imports" / "packages" / "platform" / "ecosystems" / "polygone" / "ui-assets"
)
ECOSYSTEM_UI_PACKAGE = (
    REPO_ROOT / "imports" / "packages" / "mcp_servers" / "ecosystem-ui"
)
ECOSYSTEM_UI_MODULE = REPO_ROOT / "modules" / "mcp_servers" / "ecosystem_ui"


@pytest.fixture(scope="module")
def apex() -> dict:
    return json.loads(APEX_MANIFEST.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# APEX manifest shape
# ---------------------------------------------------------------------------


def test_apex_requires_external_and_platform_ui_servers(apex):
    required = set(apex.get("required_mcp_servers") or [])
    assert "liminal-game" in required, (
        "APEX must declare liminal-game in required_mcp_servers — that's "
        "the external tool source"
    )
    assert "ecosystem-ui" in required, (
        "APEX must declare ecosystem-ui in required_mcp_servers — the "
        "platform server that serves its UI assets"
    )


def test_apex_does_not_reference_obsolete_polygone_ui(apex):
    """Architectural contract: no tenant-specific server in
    required_mcp_servers. The legacy polygone-ui server was the
    pattern we're moving away from."""
    required = set(apex.get("required_mcp_servers") or [])
    assert "polygone-ui" not in required
    assert "polygone_ui" not in required


def test_apex_ui_components_use_ecosystem_ui_namespace(apex):
    """All UI components route through the platform ecosystem-ui
    server's ui:// namespace. No tenant gets a custom server name."""
    components = apex.get("ui_components") or []
    assert components, "APEX should declare ui_components"
    for comp in components:
        uri = comp["resource_uri"]
        assert uri.startswith("ui://ecosystem-ui/polygone/"), (
            f"UI component resource_uri must use ui://ecosystem-ui/"
            f"polygone/ namespace; got {uri!r}"
        )
        assert comp["mcp_server"] == "ecosystem-ui"


def test_apex_triggers_point_at_declared_external_server(apex):
    """Every triggers.tool_results_matching.mcp_server must be in the
    agent's required_mcp_servers — otherwise the trigger can never fire."""
    required = set(apex.get("required_mcp_servers") or [])
    for comp in apex.get("ui_components") or []:
        triggers = comp.get("triggers") or {}
        match = triggers.get("tool_results_matching")
        if match is None:
            continue
        server = match.get("mcp_server")
        if server:
            assert server in required, (
                f"UI component {comp['name']!r} triggers from server "
                f"{server!r} which is not in required_mcp_servers"
            )


def test_apex_ui_action_policy_whitelists_external_tools(apex):
    """ui_action_policy must whitelist the tools APEX intends to
    dispatch from its own UI — otherwise the chat dispatcher's
    policyGate (PR #207) will silently block them."""
    policy = apex.get("ui_action_policy") or {}
    allowed = set(policy.get("allow_tool_calls") or [])
    # The three external Liminal tools APEX uses are at minimum:
    for tool in ("GetSimulationSurface", "GetEventFeed", "GetTopology"):
        assert tool in allowed, (
            f"APEX ui_action_policy missing {tool!r} — UI dispatches "
            f"to that tool will be silently blocked"
        )


# ---------------------------------------------------------------------------
# UI asset files exist on disk under the tenant ecosystem
# ---------------------------------------------------------------------------


def test_polygone_ui_assets_directory_exists():
    assert POLYGONE_UI_ASSETS.is_dir(), (
        f"POLYGONE tenant UI assets dir missing: {POLYGONE_UI_ASSETS}. "
        f"This is where the tenant's HTML / Remote-DOM files live."
    )


def test_apex_components_resolve_to_real_files(apex):
    """Every ui_components[].resource_uri must have a backing file in
    the tenant's ui-assets directory."""
    present = {p.stem for p in POLYGONE_UI_ASSETS.glob("*.html")} | {
        p.stem for p in POLYGONE_UI_ASSETS.glob("*.js")
    }
    for comp in apex.get("ui_components") or []:
        uri = comp["resource_uri"]
        # ui://ecosystem-ui/polygone/<component-name>
        m = re.match(r"^ui://ecosystem-ui/polygone/(.+)$", uri)
        assert m, f"Unexpected resource_uri shape: {uri}"
        component = m.group(1)
        assert component in present, (
            f"APEX declares component {component!r} ({uri}) but no file "
            f"exists at {POLYGONE_UI_ASSETS / (component + '.html')}"
        )


# ---------------------------------------------------------------------------
# Platform ecosystem-ui server is wired
# ---------------------------------------------------------------------------


def test_ecosystem_ui_package_exists():
    assert (ECOSYSTEM_UI_PACKAGE / "manifest.json").is_file()
    assert (ECOSYSTEM_UI_PACKAGE / "server.yaml").is_file()


def test_ecosystem_ui_python_module_exists():
    assert (ECOSYSTEM_UI_MODULE / "__init__.py").is_file()
    assert (ECOSYSTEM_UI_MODULE / "server.py").is_file()


def test_ecosystem_ui_registered_in_entrypoint():
    src = (
        REPO_ROOT
        / "modules"
        / "mcp_servers"
        / "_framework"
        / "mcp_entrypoint.py"
    ).read_text(encoding="utf-8")
    assert '"ecosystem-ui"' in src
    assert "EcosystemUIServer" in src


def test_ecosystem_ui_in_dev_env_profile():
    src = (REPO_ROOT / "modules" / "mcp_environment_profiles.py").read_text(
        encoding="utf-8"
    )
    assert "'ecosystem-ui'" in src


# ---------------------------------------------------------------------------
# Architectural contract: no tenant-specific Python under modules/mcp_servers/
# ---------------------------------------------------------------------------


def test_no_tenant_specific_mcp_server_modules():
    """Tenants ship data (manifests + HTML assets), not platform code.
    A tenant-named directory under modules/mcp_servers/ is a
    scalability regression — every new tenant would require a platform
    release. The platform's `ecosystem-ui` server is the generic
    mechanism that replaces all such per-tenant code."""

    tenant_slugs_in_use = {"polygone", "athenaeum", "sonder", "hipster_energy", "hipster-energy"}

    mcp_servers_dir = REPO_ROOT / "modules" / "mcp_servers"
    for entry in mcp_servers_dir.iterdir():
        if not entry.is_dir():
            continue
        name = entry.name.lower()
        for slug in tenant_slugs_in_use:
            assert slug not in name, (
                f"Found tenant-specific MCP server module at {entry}. "
                f"Tenant integrations should use the platform "
                f"ecosystem-ui server with assets under "
                f"imports/packages/platform/ecosystems/{slug}/ui-assets/ "
                f"instead. See docs/architecture/"
                f"TENANT_EXTERNAL_INTEGRATION.md."
            )
