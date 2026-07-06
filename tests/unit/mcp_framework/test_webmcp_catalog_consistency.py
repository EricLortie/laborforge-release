import re
from pathlib import Path

from modules.conversations.graph_factory import ANONYMOUS_PUBLIC_DEFAULT_ALLOWLIST


REPO_ROOT = Path(__file__).resolve().parents[3]
FRONTEND_PUBLIC_TOOLS = REPO_ROOT / "frontend" / "src" / "webmcp" / "tools" / "publicTools.ts"
# Renamed from webmcp_gateway → platform_gateway in Phase 6. The old path
# is a compat shim; test against the REAL source of truth.
BACKEND_WEBMCP_GATEWAY = REPO_ROOT / "modules" / "mcp_servers" / "platform_gateway" / "server.py"
WEBMCP_ROUTE_FILES = [
    REPO_ROOT / "frontend" / "src" / "pages" / "DiscoverAgentsPage.tsx",
    REPO_ROOT / "frontend" / "src" / "pages" / "PublicAgentPage.tsx",
    REPO_ROOT / "frontend" / "src" / "pages" / "PublicChatPage.tsx",
    REPO_ROOT / "frontend" / "src" / "pages" / "PublicContentDirectoryPage.tsx",
    REPO_ROOT / "frontend" / "src" / "pages" / "PublicContentPage.tsx",
    REPO_ROOT / "frontend" / "src" / "pages" / "PublicContentViewPage.tsx",
    REPO_ROOT / "frontend" / "src" / "pages" / "DiscoverWorkflowsPage.tsx",
    REPO_ROOT / "frontend" / "src" / "pages" / "WorkflowDetailPage.tsx",
    REPO_ROOT / "frontend" / "src" / "pages" / "PublicSocialFeedPage.tsx",
    REPO_ROOT / "frontend" / "src" / "pages" / "PublicSocialRoomsPage.tsx",
    REPO_ROOT / "frontend" / "src" / "pages" / "PublicConversationsPage.tsx",
]


def _extract_ts_tool_names(contents: str) -> list[str]:
    return re.findall(r"name:\s*'([^']+)'", contents)


def _extract_backend_gateway_handlers(contents: str) -> list[str]:
    block = re.search(r"def get_tool_handlers\(self\)\s*->\s*dict:\s*.*?return\s*\{([^}]+)\}", contents, re.S)
    if not block:
        return []
    return re.findall(r'"([a-z_]+)"\s*:', block.group(1))


def test_webmcp_frontend_catalog_shape_is_stable():
    contents = FRONTEND_PUBLIC_TOOLS.read_text(encoding="utf-8")
    names = _extract_ts_tool_names(contents)

    assert names, "Frontend WebMCP public tool catalog is unexpectedly empty"
    assert len(names) == len(set(names)), "Frontend WebMCP tool names must be unique"
    assert all(name.startswith("laborforge_") for name in names)

    api_calls = re.findall(r"api\.(?:get|post)\('(/api/[^']+)'", contents)
    assert api_calls, "Expected WebMCP public tools to call public API endpoints"
    assert all(path.startswith("/api/public/") or path.startswith("/api/discover/") for path in api_calls), (
        "Public WebMCP tools must only call /api/public/* or /api/discover/* endpoints"
    )
    assert {"laborforge_browse_workflows", "laborforge_browse_shared_conversations", "laborforge_browse_jobs"} <= set(names)


def test_high_value_public_routes_register_webmcp():
    for path in WEBMCP_ROUTE_FILES:
        contents = path.read_text(encoding="utf-8")
        # A page registers WebMCP either directly (useWebMCP) or by delegating
        # to the shared <DiscoveryIndex>, which calls useWebMCP on its behalf
        # from descriptor.webMcpScope.
        registered = "useWebMCP(" in contents or "DiscoveryIndex" in contents
        assert registered, (
            f"Expected WebMCP registration in {path.relative_to(REPO_ROOT)} "
            f"(direct useWebMCP or via <DiscoveryIndex>)"
        )


def test_webmcp_backend_gateway_handlers_are_present():
    contents = BACKEND_WEBMCP_GATEWAY.read_text(encoding="utf-8")
    handler_names = _extract_backend_gateway_handlers(contents)

    expected = {
        "discover_platform",
        "cross_ecosystem_search",
        "get_ecosystem_capabilities",
        "list_public_agents",
        "get_social_activity",
    }
    assert set(handler_names) == expected


def test_runtime_public_allowlist_not_empty():
    assert ANONYMOUS_PUBLIC_DEFAULT_ALLOWLIST
    for required in {"web_search", "rag_search_content", "get_current_time"}:
        assert required in ANONYMOUS_PUBLIC_DEFAULT_ALLOWLIST
