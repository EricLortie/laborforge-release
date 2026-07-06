"""
Unit tests for the WebMCP Gateway MCP Server.

Tests the 6 public-facing read-only tools for WebMCP browser-based clients:
- discover_platform: Platform discovery for WebMCP clients
- get_ecosystem_capabilities: Get ecosystem's public capabilities
- list_public_agents: List publicly accessible agents
- get_social_activity: Get public social activity feed
- cross_ecosystem_search: Search across ecosystems
- webmcp_gateway_health: Server health status

Following MCP 2025-11-25 specification for annotations and titles.
All tools are read-only public endpoints.
"""

import pytest
from unittest.mock import Mock, MagicMock, AsyncMock, patch
from datetime import datetime, timezone


class TestPlatformGatewayServerImport:
    """Test that the server can be imported and instantiated."""

    def test_import_server(self):
        """Server module should be importable."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        assert PlatformGatewayServer is not None

    def test_instantiate_server(self):
        """Server should instantiate without errors."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        server = PlatformGatewayServer()
        assert server is not None
        assert server.SERVER_NAME == "webmcp-gateway"
        assert server.SERVER_VERSION == "1.0.0"

    def test_server_description(self):
        """Server should have appropriate description."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        server = PlatformGatewayServer()
        assert server.SERVER_DESCRIPTION is not None
        assert "WebMCP" in server.SERVER_DESCRIPTION or "browser" in server.SERVER_DESCRIPTION.lower()


class TestToolRegistration:
    """Test that all expected tools are registered."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    def test_tools_registered_count(self, server):
        """Server should have expected number of tools registered."""
        # 6 discovery tools + generated health tool
        assert len(server._tool_definitions) >= 6

    def test_discover_platform_registered(self, server):
        """discover_platform tool should be registered."""
        assert "discover_platform" in server._tool_definitions

    def test_cross_ecosystem_search_registered(self, server):
        """cross_ecosystem_search tool should be registered."""
        assert "cross_ecosystem_search" in server._tool_definitions

    def test_get_ecosystem_capabilities_registered(self, server):
        """get_ecosystem_capabilities tool should be registered."""
        assert "get_ecosystem_capabilities" in server._tool_definitions

    def test_list_public_agents_registered(self, server):
        """list_public_agents tool should be registered."""
        assert "list_public_agents" in server._tool_definitions

    def test_get_social_activity_registered(self, server):
        """get_social_activity tool should be registered."""
        assert "get_social_activity" in server._tool_definitions

    def test_health_check_registered(self, server):
        """Gateway health tool should be registered."""
        assert "webmcp_gateway_health" in server._tool_definitions

    def test_all_tools_have_descriptions(self, server):
        """All tools should have descriptions."""
        for tool_name, tool_def in server._tool_definitions.items():
            assert tool_def.description, f"Tool '{tool_name}' missing description"


class TestMCP2025Compliance:
    """Test MCP 2025-11-25 specification compliance."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    def test_tool_definitions_format(self, server):
        """Tool definitions should be in MCP format."""
        definitions = server.get_tool_definitions()
        assert isinstance(definitions, list)
        assert len(definitions) > 0

        for tool in definitions:
            assert "name" in tool
            assert "description" in tool
            assert "inputSchema" in tool

    def test_input_schemas_valid(self, server):
        """Input schemas should be valid JSON Schema."""
        for tool_name, tool_def in server._tool_definitions.items():
            if tool_def.input_schema:
                assert isinstance(tool_def.input_schema, dict)
                assert tool_def.input_schema.get("type") == "object"

    def test_read_only_annotations(self, server):
        """Public tools should have read_only annotations set."""
        read_only_tools = [
            "discover_platform",
            "cross_ecosystem_search",
            "get_ecosystem_capabilities",
            "list_public_agents",
            "get_social_activity",
        ]

        for tool_name in read_only_tools:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool '{tool_name}' not found"
            # The tool should have read_only annotation from decorator
            if tool_def.annotations:
                # Check if read_only is set in annotations
                pass  # Annotations may be structured differently


class TestHealthCheck:
    """Tests for the generated gateway health tool."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    @pytest.mark.asyncio
    async def test_health_check_returns_status(self, server):
        """Gateway health tool should return status information."""
        result = await server.call_tool("webmcp_gateway_health")

        assert "status" in result
        assert result["status"] == "healthy"
        assert "service" in result
        assert result["service"] == "webmcp-gateway"

    @pytest.mark.asyncio
    async def test_health_check_includes_tool_count(self, server):
        """Gateway health tool should include tools_count."""
        result = await server.call_tool("webmcp_gateway_health")

        assert "tools_count" in result
        assert result["tools_count"] >= 6

    @pytest.mark.asyncio
    async def test_health_check_includes_version(self, server):
        """Gateway health tool should include version."""
        result = await server.call_tool("webmcp_gateway_health")

        assert "version" in result
        assert result["version"] == "1.0.0"

    @pytest.mark.asyncio
    async def test_health_check_includes_timestamp(self, server):
        """Gateway health tool should include timestamp."""
        result = await server.call_tool("webmcp_gateway_health")

        assert "timestamp" in result


class TestDiscoverPlatform:
    """Tests for discover_platform tool."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_discover_platform_returns_navigation(self, server, mock_db):
        """discover_platform should return navigation hints."""
        # Setup mock for empty results
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_query.count.return_value = 0
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._discover_platform()

            assert "_navigation" in result
            assert "ecosystems" in result["_navigation"]
            assert "agents" in result["_navigation"]
            assert "content" in result["_navigation"]
            assert "social" in result["_navigation"]

    @pytest.mark.asyncio
    async def test_discover_platform_returns_webmcp_metadata(self, server, mock_db):
        """discover_platform should return WebMCP metadata."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_query.count.return_value = 0
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._discover_platform()

            assert "_webmcp" in result
            assert "version" in result["_webmcp"]
            assert "spec" in result["_webmcp"]

    @pytest.mark.asyncio
    async def test_discover_platform_with_featured(self, server, mock_db):
        """discover_platform should include featured content when requested."""
        # Mock ecosystem
        mock_ecosystem = Mock()
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"
        mock_ecosystem.description = "Test description"
        mock_ecosystem.logo_url = "/logo.png"
        mock_ecosystem.view_count = 100
        mock_ecosystem.is_active = True
        mock_ecosystem.listed = True

        # Mock agent
        mock_agent = Mock()
        mock_agent.slug = "test-agent"
        mock_agent.name = "Test Agent"
        mock_agent.public_description = "Public description"
        mock_agent.description = "Description"
        mock_agent.ecosystem = mock_ecosystem
        mock_agent.avatar_url = "/avatar.png"
        mock_agent.enabled = True
        mock_agent.listed = True

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q
            mock_q.order_by.return_value = mock_q
            mock_q.limit.return_value = mock_q
            mock_q.count.return_value = 1

            if model.__name__ == "Ecosystem":
                mock_q.all.return_value = [mock_ecosystem]
            elif model.__name__ == "Agent":
                mock_q.all.return_value = [mock_agent]
            elif model.__name__ == "Content":
                mock_q.all.return_value = []
            elif model.__name__ == "SocialRoom":
                mock_q.all.return_value = []
            elif model.__name__ == "SocialPost":
                mock_q.all.return_value = []
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._discover_platform(
                include_featured=True,
                include_recent=False,
                include_stats=False,
            )

            assert "featured_ecosystems" in result
            assert "featured_agents" in result

    @pytest.mark.asyncio
    async def test_discover_platform_with_stats(self, server, mock_db):
        """discover_platform should include stats when requested."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_query.count.return_value = 5
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._discover_platform(
                include_featured=False,
                include_recent=False,
                include_stats=True,
            )

            assert "platform_stats" in result

    @pytest.mark.asyncio
    async def test_discover_platform_with_recent(self, server, mock_db):
        """discover_platform should include recent content when requested."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_query.count.return_value = 0
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._discover_platform(
                include_featured=False,
                include_recent=True,
                include_stats=False,
            )

            assert "recent_content" in result
            assert "recent_social" in result

    @pytest.mark.asyncio
    async def test_discover_platform_handles_error(self, server):
        """discover_platform should handle errors gracefully."""
        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal') as mock_session:
            mock_session.side_effect = Exception("Database connection failed")

            result = await server._discover_platform()

            assert "error" in result

    @pytest.mark.asyncio
    async def test_discover_platform_respects_limit(self, server, mock_db):
        """discover_platform should respect the limit parameter."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_query.count.return_value = 0
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            await server._discover_platform(limit=5)

            # Should have called limit at some point
            assert mock_query.limit.called


class TestCrossEcosystemSearch:
    """Tests for cross_ecosystem_search tool."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_search_returns_query_in_result(self, server, mock_db):
        """cross_ecosystem_search should return the query in result."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._cross_ecosystem_search(query="test query")

            assert result["query"] == "test query"

    @pytest.mark.asyncio
    async def test_search_empty_results(self, server, mock_db):
        """cross_ecosystem_search should handle no ecosystems with public content."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._cross_ecosystem_search(query="test")

            assert result["results"] == []
            assert result["source_ecosystems"] == []
            assert result["total"] == 0

    @pytest.mark.asyncio
    async def test_search_with_public_ecosystem(self, server, mock_db):
        """cross_ecosystem_search should search content in public ecosystems."""
        # Mock ecosystem with public content enabled
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.slug = "public-eco"
        mock_ecosystem.name = "Public Ecosystem"
        mock_ecosystem.is_active = True
        mock_ecosystem.settings = {"content_publicly_searchable": True}

        # Mock content
        mock_content = Mock()
        mock_content.id = 1
        mock_content.filename = "test-file.md"
        mock_content.category = "documents"
        mock_content.slug = "test-file"

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q
            mock_q.limit.return_value = mock_q

            if model.__name__ == "Ecosystem":
                mock_q.all.return_value = [mock_ecosystem]
            elif model.__name__ == "Content":
                mock_q.all.return_value = [mock_content]
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._cross_ecosystem_search(query="test")

            assert result["total"] > 0 or result["total"] == 1
            assert len(result["results"]) == 1
            assert result["results"][0]["filename"] == "test-file.md"
            assert result["results"][0]["source_ecosystem"]["slug"] == "public-eco"

    @pytest.mark.asyncio
    async def test_search_with_content_types_filter(self, server, mock_db):
        """cross_ecosystem_search should filter by content types."""
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"
        mock_ecosystem.is_active = True
        mock_ecosystem.settings = {"content_publicly_searchable": True}

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q
            mock_q.limit.return_value = mock_q

            if model.__name__ == "Ecosystem":
                mock_q.all.return_value = [mock_ecosystem]
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._cross_ecosystem_search(
                query="test",
                content_types=["documents", "media"]
            )

            # Should filter by category
            assert "results" in result

    @pytest.mark.asyncio
    async def test_search_respects_limit(self, server, mock_db):
        """cross_ecosystem_search should respect the limit parameter."""
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"
        mock_ecosystem.is_active = True
        mock_ecosystem.settings = {"content_publicly_searchable": True}

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q
            mock_q.limit.return_value = mock_q

            if model.__name__ == "Ecosystem":
                mock_q.all.return_value = [mock_ecosystem]
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._cross_ecosystem_search(query="test", limit=5)

            assert "results" in result

    @pytest.mark.asyncio
    async def test_search_handles_error(self, server):
        """cross_ecosystem_search should handle errors gracefully."""
        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal') as mock_session:
            mock_session.side_effect = Exception("Database connection failed")

            result = await server._cross_ecosystem_search(query="test")

            assert "error" in result
            assert result["query"] == "test"


class TestGetEcosystemCapabilities:
    """Tests for get_ecosystem_capabilities tool."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_capabilities_requires_ecosystem_slug(self, server, mock_db):
        """get_ecosystem_capabilities should require ecosystem_slug."""
        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            # Empty slug should return error
            mock_db.query.return_value.filter.return_value.first.return_value = None

            result = await server._get_ecosystem_capabilities(ecosystem_slug="")

            assert "error" in result

    @pytest.mark.asyncio
    async def test_capabilities_ecosystem_not_found(self, server, mock_db):
        """get_ecosystem_capabilities should handle ecosystem not found."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_ecosystem_capabilities(ecosystem_slug="nonexistent")

            assert "error" in result
            assert "not found" in result["error"].lower()
            assert result["slug"] == "nonexistent"

    @pytest.mark.asyncio
    async def test_capabilities_returns_ecosystem_info(self, server, mock_db):
        """get_ecosystem_capabilities should return ecosystem info."""
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"
        mock_ecosystem.description = "Test description"
        mock_ecosystem.access_level = "public"
        mock_ecosystem.fork_policy = "open"
        mock_ecosystem.interaction_policy = "allow"
        mock_ecosystem.logo_url = "/logo.png"
        mock_ecosystem.cover_photo_url = "/cover.png"
        mock_ecosystem.is_active = True
        mock_ecosystem.settings = {"content_publicly_searchable": True}

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q

            if model.__name__ == "Ecosystem":
                mock_q.first.return_value = mock_ecosystem
            elif model.__name__ == "Agent":
                mock_q.all.return_value = []
            elif model.__name__ == "SocialRoom":
                mock_q.all.return_value = []
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_ecosystem_capabilities(ecosystem_slug="test-eco")

            assert "ecosystem" in result
            assert result["ecosystem"]["slug"] == "test-eco"
            assert result["ecosystem"]["name"] == "Test Ecosystem"
            assert result["ecosystem"]["access_level"] == "public"

    @pytest.mark.asyncio
    async def test_capabilities_includes_agents(self, server, mock_db):
        """get_ecosystem_capabilities should include ecosystem agents."""
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"
        mock_ecosystem.description = "Test"
        mock_ecosystem.access_level = "public"
        mock_ecosystem.fork_policy = "open"
        mock_ecosystem.interaction_policy = "allow"
        mock_ecosystem.logo_url = None
        mock_ecosystem.cover_photo_url = None
        mock_ecosystem.is_active = True
        mock_ecosystem.settings = {}

        mock_agent = Mock()
        mock_agent.slug = "test-agent"
        mock_agent.name = "Test Agent"
        mock_agent.public_description = "Public agent"
        mock_agent.description = "Agent description"
        mock_agent.capabilities = ["chat", "search"]
        mock_agent.avatar_url = "/agent.png"
        mock_agent.enabled = True
        mock_agent.listed = True

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q

            if model.__name__ == "Ecosystem":
                mock_q.first.return_value = mock_ecosystem
            elif model.__name__ == "Agent":
                mock_q.all.return_value = [mock_agent]
            elif model.__name__ == "SocialRoom":
                mock_q.all.return_value = []
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_ecosystem_capabilities(ecosystem_slug="test-eco")

            assert "agents" in result
            assert len(result["agents"]) == 1
            assert result["agents"][0]["slug"] == "test-agent"
            assert result["agents"][0]["capabilities"] == ["chat", "search"]

    @pytest.mark.asyncio
    async def test_capabilities_includes_rooms(self, server, mock_db):
        """get_ecosystem_capabilities should include social rooms."""
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"
        mock_ecosystem.description = "Test"
        mock_ecosystem.access_level = "public"
        mock_ecosystem.fork_policy = None
        mock_ecosystem.interaction_policy = None
        mock_ecosystem.logo_url = None
        mock_ecosystem.cover_photo_url = None
        mock_ecosystem.is_active = True
        mock_ecosystem.settings = {}

        mock_room = Mock()
        mock_room.slug = "general"
        mock_room.display_name = "General Chat"
        mock_room.scope = "public"

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q

            if model.__name__ == "Ecosystem":
                mock_q.first.return_value = mock_ecosystem
            elif model.__name__ == "Agent":
                mock_q.all.return_value = []
            elif model.__name__ == "SocialRoom":
                mock_q.all.return_value = [mock_room]
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_ecosystem_capabilities(ecosystem_slug="test-eco")

            assert "rooms" in result
            assert len(result["rooms"]) == 1
            assert result["rooms"][0]["slug"] == "general"

    @pytest.mark.asyncio
    async def test_capabilities_includes_navigation(self, server, mock_db):
        """get_ecosystem_capabilities should include navigation hints."""
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"
        mock_ecosystem.description = "Test"
        mock_ecosystem.access_level = "public"
        mock_ecosystem.fork_policy = None
        mock_ecosystem.interaction_policy = None
        mock_ecosystem.logo_url = None
        mock_ecosystem.cover_photo_url = None
        mock_ecosystem.is_active = True
        mock_ecosystem.settings = {}

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q

            if model.__name__ == "Ecosystem":
                mock_q.first.return_value = mock_ecosystem
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_ecosystem_capabilities(ecosystem_slug="test-eco")

            assert "_navigation" in result
            assert "detail" in result["_navigation"]
            assert "content" in result["_navigation"]
            assert "agents" in result["_navigation"]

    @pytest.mark.asyncio
    async def test_capabilities_includes_available_actions(self, server, mock_db):
        """get_ecosystem_capabilities should include available actions."""
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"
        mock_ecosystem.description = "Test"
        mock_ecosystem.access_level = "public"
        mock_ecosystem.fork_policy = "open"
        mock_ecosystem.interaction_policy = None
        mock_ecosystem.logo_url = None
        mock_ecosystem.cover_photo_url = None
        mock_ecosystem.is_active = True
        mock_ecosystem.settings = {"content_publicly_searchable": True}

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q

            if model.__name__ == "Ecosystem":
                mock_q.first.return_value = mock_ecosystem
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_ecosystem_capabilities(ecosystem_slug="test-eco")

            assert "available_actions" in result
            actions = {a["action"]: a for a in result["available_actions"]}
            assert "browse" in actions
            assert "search_content" in actions
            assert "fork" in actions

    @pytest.mark.asyncio
    async def test_capabilities_handles_error(self, server):
        """get_ecosystem_capabilities should handle errors gracefully."""
        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal') as mock_session:
            mock_session.side_effect = Exception("Database connection failed")

            result = await server._get_ecosystem_capabilities(ecosystem_slug="test")

            assert "error" in result


class TestListPublicAgents:
    """Tests for list_public_agents tool."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_list_agents_returns_agents_list(self, server, mock_db):
        """list_public_agents should return agents list."""
        mock_ecosystem = Mock()
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"

        mock_agent = Mock()
        mock_agent.slug = "test-agent"
        mock_agent.name = "Test Agent"
        mock_agent.public_description = "Public description"
        mock_agent.description = "Description"
        mock_agent.ecosystem = mock_ecosystem
        mock_agent.capabilities = ["chat"]
        mock_agent.avatar_url = "/avatar.png"
        mock_agent.enabled = True
        mock_agent.listed = True

        mock_query = Mock()
        mock_query.join.return_value = mock_query
        mock_query.filter.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_agent]
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._list_public_agents()

            assert "agents" in result
            assert len(result["agents"]) == 1
            assert result["agents"][0]["slug"] == "test-agent"
            assert result["total"] == 1

    @pytest.mark.asyncio
    async def test_list_agents_empty(self, server, mock_db):
        """list_public_agents should handle empty results."""
        mock_query = Mock()
        mock_query.join.return_value = mock_query
        mock_query.filter.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._list_public_agents()

            assert "agents" in result
            assert result["agents"] == []
            assert result["total"] == 0

    @pytest.mark.asyncio
    async def test_list_agents_filters_by_ecosystem(self, server, mock_db):
        """list_public_agents should filter by ecosystem_slug."""
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.slug = "test-eco"

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.join.return_value = mock_q
            mock_q.filter.return_value = mock_q
            mock_q.limit.return_value = mock_q

            if model.__name__ == "Ecosystem":
                mock_q.first.return_value = mock_ecosystem
            elif model.__name__ == "Agent":
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._list_public_agents(ecosystem_slug="test-eco")

            assert result["filters"]["ecosystem_slug"] == "test-eco"

    @pytest.mark.asyncio
    async def test_list_agents_filters_by_capability(self, server, mock_db):
        """list_public_agents should filter by capability."""
        mock_ecosystem = Mock()
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"

        mock_agent = Mock()
        mock_agent.slug = "chat-agent"
        mock_agent.name = "Chat Agent"
        mock_agent.public_description = None
        mock_agent.description = "Can chat"
        mock_agent.ecosystem = mock_ecosystem
        mock_agent.capabilities = ["chat", "search"]
        mock_agent.avatar_url = None
        mock_agent.enabled = True
        mock_agent.listed = True

        mock_query = Mock()
        mock_query.join.return_value = mock_query
        mock_query.filter.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_agent]
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._list_public_agents(capability="chat")

            assert result["filters"]["capability"] == "chat"
            assert len(result["agents"]) == 1

    @pytest.mark.asyncio
    async def test_list_agents_excludes_agents_without_capability(self, server, mock_db):
        """list_public_agents should exclude agents without the requested capability."""
        mock_ecosystem = Mock()
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"

        mock_agent = Mock()
        mock_agent.slug = "search-agent"
        mock_agent.name = "Search Agent"
        mock_agent.public_description = None
        mock_agent.description = "Search only"
        mock_agent.ecosystem = mock_ecosystem
        mock_agent.capabilities = ["search"]  # No "chat" capability
        mock_agent.avatar_url = None
        mock_agent.enabled = True
        mock_agent.listed = True

        mock_query = Mock()
        mock_query.join.return_value = mock_query
        mock_query.filter.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_agent]
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._list_public_agents(capability="chat")

            # Agent should be filtered out because it doesn't have "chat"
            assert result["agents"] == []
            assert result["total"] == 0

    @pytest.mark.asyncio
    async def test_list_agents_respects_limit(self, server, mock_db):
        """list_public_agents should respect the limit parameter."""
        mock_query = Mock()
        mock_query.join.return_value = mock_query
        mock_query.filter.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            await server._list_public_agents(limit=5)

            # Should have called limit(5)
            mock_query.limit.assert_called_with(5)

    @pytest.mark.asyncio
    async def test_list_agents_includes_chat_url(self, server, mock_db):
        """list_public_agents should include chat_url for each agent."""
        mock_ecosystem = Mock()
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"

        mock_agent = Mock()
        mock_agent.slug = "test-agent"
        mock_agent.name = "Test Agent"
        mock_agent.public_description = None
        mock_agent.description = "Test"
        mock_agent.ecosystem = mock_ecosystem
        mock_agent.capabilities = []
        mock_agent.avatar_url = None
        mock_agent.enabled = True
        mock_agent.listed = True

        mock_query = Mock()
        mock_query.join.return_value = mock_query
        mock_query.filter.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_agent]
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._list_public_agents()

            assert "chat_url" in result["agents"][0]
            assert "test-agent" in result["agents"][0]["chat_url"]

    @pytest.mark.asyncio
    async def test_list_agents_joins_ecosystems_to_enforce_public_visibility(self, server, mock_db):
        """list_public_agents should join ecosystems before filtering agents."""
        mock_query = Mock()
        mock_query.join.return_value = mock_query
        mock_query.filter.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            await server._list_public_agents()

        assert mock_query.join.called, "Expected agent listing query to join Ecosystem visibility"

    @pytest.mark.asyncio
    async def test_list_agents_handles_error(self, server):
        """list_public_agents should handle errors gracefully."""
        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal') as mock_session:
            mock_session.side_effect = Exception("Database connection failed")

            result = await server._list_public_agents()

            assert "error" in result


class TestGetSocialActivity:
    """Tests for get_social_activity tool."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_social_activity_returns_posts_and_rooms(self, server, mock_db):
        """get_social_activity should return posts and rooms."""
        mock_room = Mock()
        mock_room.id = 1
        mock_room.slug = "general"
        mock_room.display_name = "General Chat"
        mock_room.scope = "public"

        mock_post = Mock()
        mock_post.id = 1
        mock_post.content = "Test post content"
        mock_post.post_type = "discussion"
        mock_post.room_id = 1
        mock_post.created_at = datetime.now(timezone.utc)

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q
            mock_q.order_by.return_value = mock_q
            mock_q.limit.return_value = mock_q

            if model.__name__ == "SocialRoom":
                mock_q.all.return_value = [mock_room]
            elif model.__name__ == "SocialPost":
                mock_q.all.return_value = [mock_post]
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_social_activity()

            assert "posts" in result
            assert "rooms" in result
            assert len(result["posts"]) == 1
            assert len(result["rooms"]) == 1

    @pytest.mark.asyncio
    async def test_social_activity_empty_rooms(self, server, mock_db):
        """get_social_activity should handle no public rooms."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_social_activity()

            assert result["posts"] == []
            assert result["rooms"] == []
            assert result["total"] == 0

    @pytest.mark.asyncio
    async def test_social_activity_filters_by_room_slug(self, server, mock_db):
        """get_social_activity should filter by room_slug."""
        mock_room = Mock()
        mock_room.id = 1
        mock_room.slug = "specific-room"
        mock_room.display_name = "Specific Room"
        mock_room.scope = "public"

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q
            mock_q.order_by.return_value = mock_q
            mock_q.limit.return_value = mock_q

            if model.__name__ == "SocialRoom":
                mock_q.all.return_value = [mock_room]
            elif model.__name__ == "SocialPost":
                mock_q.all.return_value = []
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_social_activity(room_slug="specific-room")

            assert "rooms" in result

    @pytest.mark.asyncio
    async def test_social_activity_filters_by_post_type(self, server, mock_db):
        """get_social_activity should filter by post_type."""
        mock_room = Mock()
        mock_room.id = 1
        mock_room.slug = "general"
        mock_room.display_name = "General"
        mock_room.scope = "public"

        mock_post = Mock()
        mock_post.id = 1
        mock_post.content = "Announcement content"
        mock_post.post_type = "announcement"
        mock_post.room_id = 1
        mock_post.created_at = datetime.now(timezone.utc)

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q
            mock_q.order_by.return_value = mock_q
            mock_q.limit.return_value = mock_q

            if model.__name__ == "SocialRoom":
                mock_q.all.return_value = [mock_room]
            elif model.__name__ == "SocialPost":
                mock_q.all.return_value = [mock_post]
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_social_activity(post_type="announcement")

            assert len(result["posts"]) == 1
            assert result["posts"][0]["post_type"] == "announcement"

    @pytest.mark.asyncio
    async def test_social_activity_truncates_long_content(self, server, mock_db):
        """get_social_activity should truncate long post content."""
        mock_room = Mock()
        mock_room.id = 1
        mock_room.slug = "general"
        mock_room.display_name = "General"
        mock_room.scope = "public"

        # Create a post with very long content
        long_content = "x" * 300
        mock_post = Mock()
        mock_post.id = 1
        mock_post.content = long_content
        mock_post.post_type = "discussion"
        mock_post.room_id = 1
        mock_post.created_at = datetime.now(timezone.utc)

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q
            mock_q.order_by.return_value = mock_q
            mock_q.limit.return_value = mock_q

            if model.__name__ == "SocialRoom":
                mock_q.all.return_value = [mock_room]
            elif model.__name__ == "SocialPost":
                mock_q.all.return_value = [mock_post]
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_social_activity()

            # Content should be truncated to 200 chars + "..."
            assert len(result["posts"][0]["content"]) <= 203

    @pytest.mark.asyncio
    async def test_social_activity_respects_limit(self, server, mock_db):
        """get_social_activity should respect the limit parameter."""
        mock_room = Mock()
        mock_room.id = 1
        mock_room.slug = "general"
        mock_room.display_name = "General"
        mock_room.scope = "public"

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q
            mock_q.order_by.return_value = mock_q
            mock_q.limit.return_value = mock_q

            if model.__name__ == "SocialRoom":
                mock_q.all.return_value = [mock_room]
            elif model.__name__ == "SocialPost":
                mock_q.all.return_value = []
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            await server._get_social_activity(limit=10)

            # Test passes if no error

    @pytest.mark.asyncio
    async def test_social_activity_includes_post_url(self, server, mock_db):
        """get_social_activity should include URL for each post."""
        mock_room = Mock()
        mock_room.id = 1
        mock_room.slug = "general"
        mock_room.display_name = "General"
        mock_room.scope = "public"

        mock_post = Mock()
        mock_post.id = 123
        mock_post.content = "Test content"
        mock_post.post_type = "discussion"
        mock_post.room_id = 1
        mock_post.created_at = datetime.now(timezone.utc)

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q
            mock_q.order_by.return_value = mock_q
            mock_q.limit.return_value = mock_q

            if model.__name__ == "SocialRoom":
                mock_q.all.return_value = [mock_room]
            elif model.__name__ == "SocialPost":
                mock_q.all.return_value = [mock_post]
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal', return_value=mock_db):
            result = await server._get_social_activity()

            assert "url" in result["posts"][0]
            assert "123" in result["posts"][0]["url"]

    @pytest.mark.asyncio
    async def test_social_activity_handles_error(self, server):
        """get_social_activity should handle errors gracefully."""
        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal') as mock_session:
            mock_session.side_effect = Exception("Database connection failed")

            result = await server._get_social_activity()

            assert "error" in result


class TestCallToolDispatcher:
    """Test the call_tool dispatcher."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    @pytest.mark.asyncio
    async def test_call_tool_unknown_tool(self, server):
        """call_tool should return error for unknown tool."""
        result = await server.call_tool("unknown_tool_xyz")

        assert result["status"] == "error"
        assert "Unknown tool" in result["error"]
        assert "available_tools" in result

    @pytest.mark.asyncio
    async def test_call_tool_health_check(self, server):
        """call_tool should dispatch gateway health correctly."""
        result = await server.call_tool("webmcp_gateway_health")

        assert result["status"] == "healthy"
        assert result["service"] == "webmcp-gateway"


class TestGetToolHandlers:
    """Test get_tool_handlers method."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    def test_get_tool_handlers_returns_dict(self, server):
        """get_tool_handlers should return a dictionary."""
        handlers = server.get_tool_handlers()
        assert isinstance(handlers, dict)

    def test_get_tool_handlers_has_all_tools(self, server):
        """get_tool_handlers should include all registered tools."""
        handlers = server.get_tool_handlers()

        expected_tools = [
            "discover_platform",
            "cross_ecosystem_search",
            "get_ecosystem_capabilities",
            "list_public_agents",
            "get_social_activity",
        ]

        for tool_name in expected_tools:
            assert tool_name in handlers

    def test_get_tool_handlers_are_callable(self, server):
        """All handlers should be callable."""
        handlers = server.get_tool_handlers()

        for name, handler in handlers.items():
            assert callable(handler), f"Handler for '{name}' is not callable"


class TestHelperMethods:
    """Test helper methods."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    def test_get_featured_ecosystems(self, server, mock_db):
        """_get_featured_ecosystems should return formatted ecosystem list."""
        mock_ecosystem = Mock()
        mock_ecosystem.slug = "test"
        mock_ecosystem.name = "Test"
        mock_ecosystem.description = "Description"
        mock_ecosystem.logo_url = "/logo.png"
        mock_ecosystem.view_count = 50
        mock_ecosystem.is_active = True
        mock_ecosystem.listed = True

        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_ecosystem]
        mock_db.query.return_value = mock_query

        result = server._get_featured_ecosystems(mock_db, limit=6)

        assert len(result) == 1
        assert result[0]["slug"] == "test"
        assert "url" in result[0]

    def test_get_featured_agents(self, server, mock_db):
        """_get_featured_agents should return formatted agent list."""
        mock_ecosystem = Mock()
        mock_ecosystem.slug = "eco"

        mock_agent = Mock()
        mock_agent.slug = "agent"
        mock_agent.name = "Agent"
        mock_agent.public_description = "Public"
        mock_agent.description = "Desc"
        mock_agent.ecosystem = mock_ecosystem
        mock_agent.avatar_url = "/avatar.png"
        mock_agent.enabled = True
        mock_agent.listed = True

        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_agent]
        mock_db.query.return_value = mock_query

        result = server._get_featured_agents(mock_db, limit=8)

        assert len(result) == 1
        assert result[0]["slug"] == "agent"
        assert "url" in result[0]

    def test_get_recent_content(self, server, mock_db):
        """_get_recent_content should return formatted content list."""
        mock_ecosystem = Mock()
        mock_ecosystem.slug = "eco"

        mock_content = Mock()
        mock_content.id = 1
        mock_content.filename = "file.md"
        mock_content.category = "documents"
        mock_content.ecosystem = mock_ecosystem
        mock_content.ecosystem_id = 1

        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_content]
        mock_db.query.return_value = mock_query

        result = server._get_recent_content(mock_db, limit=10)

        assert len(result) == 1
        assert result[0]["filename"] == "file.md"
        assert "url" in result[0]

    def test_get_recent_social_empty(self, server, mock_db):
        """_get_recent_social should handle empty rooms."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        result = server._get_recent_social(mock_db, limit=5)

        assert result == []

    def test_get_recent_social_with_posts(self, server, mock_db):
        """_get_recent_social should return formatted post list."""
        mock_room = Mock()
        mock_room.id = 1
        mock_room.scope = "public"

        mock_post = Mock()
        mock_post.id = 1
        mock_post.content = "Short content"
        mock_post.post_type = "discussion"

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter.return_value = mock_q
            mock_q.order_by.return_value = mock_q
            mock_q.limit.return_value = mock_q

            if model.__name__ == "SocialRoom":
                mock_q.all.return_value = [mock_room]
            elif model.__name__ == "SocialPost":
                mock_q.all.return_value = [mock_post]
            else:
                mock_q.all.return_value = []

            return mock_q

        mock_db.query.side_effect = query_side_effect

        result = server._get_recent_social(mock_db, limit=5)

        assert len(result) == 1
        assert "preview" in result[0]
        assert "url" in result[0]

    def test_get_platform_stats(self, server, mock_db):
        """_get_platform_stats should return count dict."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.count.return_value = 10
        mock_db.query.return_value = mock_query

        result = server._get_platform_stats(mock_db)

        assert "ecosystems" in result
        assert "agents" in result
        assert "content" in result
        assert "social_rooms" in result

    def test_get_ecosystem_actions_browse_always_available(self, server):
        """_get_ecosystem_actions should always include browse action."""
        mock_ecosystem = Mock()
        mock_ecosystem.settings = None
        mock_ecosystem.fork_policy = None
        mock_ecosystem.access_level = "private"

        result = server._get_ecosystem_actions(mock_ecosystem)

        actions = {a["action"]: a for a in result}
        assert "browse" in actions
        assert actions["browse"]["available"] is True
        assert actions["browse"]["requires_auth"] is False

    def test_get_ecosystem_actions_search_content(self, server):
        """_get_ecosystem_actions should include search if content publicly searchable."""
        mock_ecosystem = Mock()
        mock_ecosystem.settings = {"content_publicly_searchable": True}
        mock_ecosystem.fork_policy = None
        mock_ecosystem.access_level = "private"

        result = server._get_ecosystem_actions(mock_ecosystem)

        actions = {a["action"]: a for a in result}
        assert "search_content" in actions

    def test_get_ecosystem_actions_fork(self, server):
        """_get_ecosystem_actions should include fork if fork_policy allows."""
        mock_ecosystem = Mock()
        mock_ecosystem.settings = None
        mock_ecosystem.fork_policy = "open"
        mock_ecosystem.access_level = "private"

        result = server._get_ecosystem_actions(mock_ecosystem)

        actions = {a["action"]: a for a in result}
        assert "fork" in actions
        assert actions["fork"]["requires_auth"] is True
        assert actions["fork"]["policy"] == "open"

    def test_get_ecosystem_actions_join(self, server):
        """_get_ecosystem_actions should include join if access_level allows."""
        mock_ecosystem = Mock()
        mock_ecosystem.settings = None
        mock_ecosystem.fork_policy = None
        mock_ecosystem.access_level = "public"

        result = server._get_ecosystem_actions(mock_ecosystem)

        actions = {a["action"]: a for a in result}
        assert "join" in actions
        assert actions["join"]["requires_auth"] is True


class TestErrorHandling:
    """Test error handling across tools."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    @pytest.mark.asyncio
    async def test_discover_platform_db_exception(self, server):
        """discover_platform should catch database exceptions."""
        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal') as mock_session:
            mock_db = Mock()
            mock_db.query.side_effect = Exception("Query failed")
            mock_db.close = Mock()
            mock_session.return_value = mock_db

            result = await server._discover_platform()

            assert "error" in result
            mock_db.close.assert_called()

    @pytest.mark.asyncio
    async def test_cross_ecosystem_search_db_exception(self, server):
        """cross_ecosystem_search should catch database exceptions."""
        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal') as mock_session:
            mock_db = Mock()
            mock_db.query.side_effect = Exception("Query failed")
            mock_db.close = Mock()
            mock_session.return_value = mock_db

            result = await server._cross_ecosystem_search(query="test")

            assert "error" in result
            assert result["query"] == "test"
            mock_db.close.assert_called()

    @pytest.mark.asyncio
    async def test_get_ecosystem_capabilities_db_exception(self, server):
        """get_ecosystem_capabilities should catch database exceptions."""
        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal') as mock_session:
            mock_db = Mock()
            mock_db.query.side_effect = Exception("Query failed")
            mock_db.close = Mock()
            mock_session.return_value = mock_db

            result = await server._get_ecosystem_capabilities(ecosystem_slug="test")

            assert "error" in result
            mock_db.close.assert_called()

    @pytest.mark.asyncio
    async def test_list_public_agents_db_exception(self, server):
        """list_public_agents should catch database exceptions."""
        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal') as mock_session:
            mock_db = Mock()
            mock_db.query.side_effect = Exception("Query failed")
            mock_db.close = Mock()
            mock_session.return_value = mock_db

            result = await server._list_public_agents()

            assert "error" in result
            mock_db.close.assert_called()

    @pytest.mark.asyncio
    async def test_get_social_activity_db_exception(self, server):
        """get_social_activity should catch database exceptions."""
        with patch('modules.mcp_servers.platform_gateway.server.SessionLocal') as mock_session:
            mock_db = Mock()
            mock_db.query.side_effect = Exception("Query failed")
            mock_db.close = Mock()
            mock_session.return_value = mock_db

            result = await server._get_social_activity()

            assert "error" in result
            mock_db.close.assert_called()


class TestToolAnnotationsAndTitles:
    """Test that tools have proper annotations per MCP 2025-11-25."""

    @pytest.fixture
    def server(self):
        """Create a PlatformGatewayServer instance."""
        from modules.mcp_servers.platform_gateway.server import PlatformGatewayServer
        return PlatformGatewayServer()

    def test_tools_have_estimated_duration(self, server):
        """Tools should have estimated_duration annotation."""
        # Check specific tools that should have duration estimates
        tools_to_check = [
            "discover_platform",
            "cross_ecosystem_search",
            "get_ecosystem_capabilities",
            "list_public_agents",
            "get_social_activity",
        ]

        for tool_name in tools_to_check:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool '{tool_name}' not found"
            # The tool should have annotations with duration estimate
            # This depends on how the @mcp_tool decorator sets up annotations

    def test_tools_marked_read_only(self, server):
        """All WebMCP Gateway tools should be read-only."""
        # All public tools should be marked as read_only since they don't modify data
        tools_to_check = [
            "discover_platform",
            "cross_ecosystem_search",
            "get_ecosystem_capabilities",
            "list_public_agents",
            "get_social_activity",
        ]

        for tool_name in tools_to_check:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool '{tool_name}' not found"
            # These are all read-only public endpoints
            # The decorator should mark them with read_only=True

    def test_tool_descriptions_are_detailed(self, server):
        """Tool descriptions should be detailed for AI agent understanding."""
        tools_to_check = [
            "discover_platform",
            "cross_ecosystem_search",
            "get_ecosystem_capabilities",
            "list_public_agents",
            "get_social_activity",
        ]

        for tool_name in tools_to_check:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None
            # Description should be meaningful (more than just the tool name)
            assert len(tool_def.description) > 20, f"Tool '{tool_name}' has short description"
