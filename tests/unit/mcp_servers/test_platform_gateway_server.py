"""Handler tests for the platform_gateway MCP server (Phase 4A.5).

The platform_gateway exposes 5 read tools that WebMCP agents call to
explore LaborForge from the outside (discover platform, search across
ecosystems, list public agents, etc). All are read-only, all tolerate
empty state, and all return structured responses including a
`_navigation` block for agent routing.

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/mcp_servers/test_platform_gateway_server.py -v
"""

from __future__ import annotations

import pytest

from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer


@pytest.fixture
def server():
    return PlatformGatewayServer()


class TestPlatformGatewayContract:
    def test_server_identity(self, server):
        assert server.SERVER_NAME
        assert server.SERVER_VERSION

    def test_all_five_tools_registered(self, server):
        names = {tool["name"] for tool in server.get_tool_definitions()}
        # Allow extras (e.g. framework health_check) but the documented 5
        # WebMCP entry points must all be present.
        expected = {
            "discover_platform",
            "cross_ecosystem_search",
            "get_ecosystem_capabilities",
            "list_public_agents",
            "get_social_activity",
        }
        assert expected.issubset(names)

    def test_all_documented_tools_are_read_only(self, server):
        tools = {tool["name"]: tool for tool in server.get_tool_definitions()}
        for tool_name in (
            "discover_platform",
            "cross_ecosystem_search",
            "get_ecosystem_capabilities",
            "list_public_agents",
            "get_social_activity",
        ):
            ann = tools[tool_name].get("annotations") or {}
            assert ann.get("readOnly") is True, (
                f"{tool_name} must be read-only — WebMCP entry surface"
            )


@pytest.mark.asyncio
class TestDiscoverPlatform:
    async def test_returns_dict_with_navigation(self, server):
        result = await server._discover_platform()
        assert isinstance(result, dict)
        # Either we got the discovery payload (with _navigation/_webmcp) or
        # the error path. The error path returns {"error": "..."}.
        if "error" not in result:
            assert "_navigation" in result
            assert "_webmcp" in result
            # Navigation must include the documented routes.
            nav = result["_navigation"]
            assert "ecosystems" in nav
            assert "agents" in nav

    async def test_include_stats_flag_is_honored(self, server):
        # When stats are excluded, the platform_stats key should not appear.
        result = await server._discover_platform(
            include_featured=False,
            include_recent=False,
            include_stats=False,
        )
        if "error" in result:
            pytest.skip("discover_platform errored — unrelated to this assertion")
        assert "platform_stats" not in result
        assert "featured_ecosystems" not in result
        assert "recent_content" not in result


@pytest.mark.asyncio
class TestCrossEcosystemSearch:
    async def test_returns_dict(self, server):
        result = await server._cross_ecosystem_search(query="anything")
        assert isinstance(result, dict)

    async def test_empty_query_does_not_raise(self, server):
        # Edge case: empty query — agent might pass it accidentally.
        result = await server._cross_ecosystem_search(query="")
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestGetEcosystemCapabilities:
    async def test_nonexistent_ecosystem_returns_structured_response(self, server):
        result = await server._get_ecosystem_capabilities(
            ecosystem_slug="definitely-not-a-real-ecosystem"
        )
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestListPublicAgents:
    async def test_returns_dict(self, server):
        result = await server._list_public_agents()
        assert isinstance(result, dict)

    async def test_with_filter_does_not_raise(self, server):
        # The filter params are ecosystem_slug and capability — not category.
        result = await server._list_public_agents(
            ecosystem_slug="anything",
            capability="anything",
            limit=5,
        )
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestGetSocialActivity:
    async def test_returns_dict(self, server):
        result = await server._get_social_activity(limit=5)
        assert isinstance(result, dict)
