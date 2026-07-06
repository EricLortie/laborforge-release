"""
Unit tests for the Search MCP Server.

Tests the 5 search tools:
- brave_search: Web search using Brave's index
- tavily_search: AI-powered search with Tavily
- web_search: Generic search with fallback
- wikipedia_search: Wikipedia article search
- health_check: Server health status

Implements MCP 2025-11-25 specification testing with:
- Tool titles for human-readable display
- Output schemas for structured response validation
- Annotations for behavior hints (readOnly, cacheable, etc.)
"""

import pytest
from unittest.mock import Mock, MagicMock, AsyncMock, patch
from datetime import datetime, timezone
from typing import Dict, Any


class TestSearchServerImport:
    """Test that the server can be imported and instantiated."""

    def test_import_server(self):
        """Server module should be importable."""
        from modules.mcp_servers.search.server import SearchServer
        assert SearchServer is not None

    def test_instantiate_server(self):
        """Server should instantiate without errors."""
        from modules.mcp_servers.search.server import SearchServer
        server = SearchServer()
        assert server is not None
        assert server.SERVER_NAME == "search-mcp-server"
        assert server.SERVER_VERSION == "1.1.0"

    def test_server_description(self):
        """Server should have appropriate description."""
        from modules.mcp_servers.search.server import SearchServer
        server = SearchServer()
        assert server.SERVER_DESCRIPTION is not None
        assert "search" in server.SERVER_DESCRIPTION.lower()


class TestToolRegistration:
    """Test that all expected tools are registered."""

    @pytest.fixture
    def server(self):
        """Create a SearchServer instance."""
        from modules.mcp_servers.search.server import SearchServer
        return SearchServer()

    def test_tools_registered_count(self, server):
        """Server should have expected number of tools registered."""
        # 5 tools + health_check = 6 total (health_check is built-in)
        # But health_check is auto-registered, so we expect 5 declared + 1 health_check
        assert len(server._tool_definitions) == 5

    def test_brave_search_registered(self, server):
        """brave_search tool should be registered."""
        assert "brave_search" in server._tool_definitions
        tool = server._tool_definitions["brave_search"]
        assert tool.description is not None
        assert "Brave" in tool.description

    def test_tavily_search_registered(self, server):
        """tavily_search tool should be registered."""
        assert "tavily_search" in server._tool_definitions
        tool = server._tool_definitions["tavily_search"]
        assert tool.description is not None
        assert "Tavily" in tool.description

    def test_web_search_registered(self, server):
        """web_search tool should be registered."""
        assert "web_search" in server._tool_definitions
        tool = server._tool_definitions["web_search"]
        assert tool.description is not None
        assert "fallback" in tool.description.lower() or "generic" in tool.description.lower()

    def test_wikipedia_search_registered(self, server):
        """wikipedia_search tool should be registered."""
        assert "wikipedia_search" in server._tool_definitions
        tool = server._tool_definitions["wikipedia_search"]
        assert tool.description is not None
        assert "Wikipedia" in tool.description

    def test_health_check_registered(self, server):
        """health_check tool should be registered."""
        assert "health_check" in server._tool_definitions

    def test_all_tools_have_descriptions(self, server):
        """All tools should have descriptions."""
        for name, tool_def in server._tool_definitions.items():
            assert tool_def.description, f"Tool '{name}' missing description"


class TestMCP2025Compliance:
    """Test MCP 2025-11-25 specification compliance."""

    @pytest.fixture
    def server(self):
        """Create a SearchServer instance."""
        from modules.mcp_servers.search.server import SearchServer
        return SearchServer()

    def test_tools_have_titles(self, server):
        """Tools should have human-readable titles (MCP 2025-11-25)."""
        titled_tools = []

        for tool_name, tool_def in server._tool_definitions.items():
            if tool_name == "health_check":
                continue  # health_check doesn't need title
            if tool_def.title:
                titled_tools.append(tool_name)

        # All 4 main search tools should have titles
        expected_titles = ["brave_search", "tavily_search", "web_search", "wikipedia_search"]
        for tool_name in expected_titles:
            assert tool_name in titled_tools, f"Tool '{tool_name}' should have a title"

    def test_brave_search_has_correct_title(self, server):
        """brave_search should have correct title."""
        tool = server._tool_definitions["brave_search"]
        assert tool.title == "Brave Web Search"

    def test_tavily_search_has_correct_title(self, server):
        """tavily_search should have correct title."""
        tool = server._tool_definitions["tavily_search"]
        assert tool.title == "Tavily AI Search"

    def test_wikipedia_search_has_correct_title(self, server):
        """wikipedia_search should have correct title."""
        tool = server._tool_definitions["wikipedia_search"]
        assert tool.title == "Wikipedia Search"

    def test_web_search_has_correct_title(self, server):
        """web_search should have correct title."""
        tool = server._tool_definitions["web_search"]
        assert tool.title == "Web Search"

    def test_tools_have_output_schemas(self, server):
        """Search tools should have output schemas (MCP 2025-11-25)."""
        expected_with_schema = ["brave_search", "tavily_search", "web_search", "wikipedia_search"]

        for tool_name in expected_with_schema:
            tool = server._tool_definitions[tool_name]
            assert tool.output_schema is not None, f"Tool '{tool_name}' should have output_schema"
            assert isinstance(tool.output_schema, dict)

    def test_search_results_schema_structure(self, server):
        """Search result schemas should have expected structure."""
        tool = server._tool_definitions["brave_search"]
        schema = tool.output_schema

        assert schema["type"] == "object"
        assert "properties" in schema
        assert "status" in schema["properties"]
        assert "query" in schema["properties"]
        assert "results" in schema["properties"]

    def test_wikipedia_results_schema_structure(self, server):
        """Wikipedia result schema should have expected structure."""
        tool = server._tool_definitions["wikipedia_search"]
        schema = tool.output_schema

        assert schema["type"] == "object"
        assert "properties" in schema
        assert "status" in schema["properties"]
        assert "title" in schema["properties"]
        assert "summary" in schema["properties"]

    def test_tool_input_schemas_valid(self, server):
        """Tool input schemas should be valid dicts."""
        for tool_name, tool_def in server._tool_definitions.items():
            schema = tool_def.input_schema
            assert isinstance(schema, dict), f"Tool '{tool_name}' has invalid input schema type"

    def test_tool_definitions_format(self, server):
        """Tool definitions should be in MCP format."""
        definitions = server.get_tool_definitions()
        assert isinstance(definitions, list)
        assert len(definitions) > 0

        for tool in definitions:
            assert "name" in tool
            assert "description" in tool
            assert "inputSchema" in tool


class TestToolAnnotations:
    """Test tool annotations for behavior hints."""

    @pytest.fixture
    def server(self):
        """Create a SearchServer instance."""
        from modules.mcp_servers.search.server import SearchServer
        return SearchServer()

    def test_brave_search_is_read_only(self, server):
        """brave_search should be marked as read_only."""
        tool = server._tool_definitions["brave_search"]
        assert tool.annotations is not None
        assert tool.annotations.readOnly is True

    def test_brave_search_is_cacheable(self, server):
        """brave_search should be marked as cacheable."""
        tool = server._tool_definitions["brave_search"]
        assert tool.annotations is not None
        assert tool.annotations.cacheable is True

    def test_brave_search_is_idempotent(self, server):
        """brave_search should be marked as idempotent."""
        tool = server._tool_definitions["brave_search"]
        assert tool.annotations is not None
        assert tool.annotations.idempotent is True

    def test_tavily_search_annotations(self, server):
        """tavily_search should have read_only, cacheable, idempotent annotations."""
        tool = server._tool_definitions["tavily_search"]
        assert tool.annotations is not None
        assert tool.annotations.readOnly is True
        assert tool.annotations.cacheable is True
        assert tool.annotations.idempotent is True

    def test_wikipedia_search_annotations(self, server):
        """wikipedia_search should have read_only, cacheable, idempotent annotations."""
        tool = server._tool_definitions["wikipedia_search"]
        assert tool.annotations is not None
        assert tool.annotations.readOnly is True
        assert tool.annotations.cacheable is True
        assert tool.annotations.idempotent is True

    def test_web_search_annotations(self, server):
        """web_search should have read_only, cacheable, idempotent annotations."""
        tool = server._tool_definitions["web_search"]
        assert tool.annotations is not None
        assert tool.annotations.readOnly is True
        assert tool.annotations.cacheable is True
        assert tool.annotations.idempotent is True

    def test_tools_have_ui_resources(self, server):
        """Search tools should have UI resources for result display."""
        for tool_name in ["brave_search", "tavily_search", "web_search", "wikipedia_search"]:
            tool = server._tool_definitions[tool_name]
            assert tool.ui_resource is not None
            assert "search" in tool.ui_resource.lower()


class TestBraveSearchTool:
    """Tests for brave_search tool."""

    @pytest.fixture
    def server(self):
        """Create a SearchServer instance."""
        from modules.mcp_servers.search.server import SearchServer
        return SearchServer()

    @pytest.fixture
    def mock_registry(self):
        """Create a mock search provider registry."""
        registry = Mock()
        return registry

    @pytest.fixture
    def mock_search_result(self):
        """Create a mock search result."""
        result = Mock()
        result.query = "test query"
        result.instant_answer = "Test answer"
        result.results = [
            Mock(title="Result 1", url="https://example.com/1", content="Content 1", metadata={}),
            Mock(title="Result 2", url="https://example.com/2", content="Content 2", metadata={}),
        ]
        result.total_results = 2
        result.search_time_ms = 150.5
        result.metadata = {}
        return result

    @pytest.mark.asyncio
    async def test_brave_search_requires_query(self, server):
        """brave_search should require query parameter."""
        result = await server._brave_search(query="", ecosystem_id=1)
        assert result["status"] == "error"
        assert "query" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_brave_search_requires_ecosystem_id(self, server):
        """brave_search should require ecosystem_id parameter."""
        result = await server._brave_search(query="test query", ecosystem_id=None)
        assert result["status"] == "error"
        assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_brave_search_success(self, server, mock_registry, mock_search_result):
        """brave_search should return results on success."""
        mock_provider = Mock()
        mock_provider.search.return_value = mock_search_result
        mock_registry.get_provider.return_value = mock_provider

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            result = await server._brave_search(query="test query", ecosystem_id=1)

            assert result["status"] == "success"
            assert result["query"] == "test query"
            assert result["provider"] == "brave"
            assert len(result["results"]) == 2
            assert result["total_results"] == 2
            assert result["search_time_ms"] == 150.5

    @pytest.mark.asyncio
    async def test_brave_search_with_count_and_freshness(self, server, mock_registry, mock_search_result):
        """brave_search should pass count and freshness to provider."""
        mock_provider = Mock()
        mock_provider.search.return_value = mock_search_result
        mock_registry.get_provider.return_value = mock_provider

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            result = await server._brave_search(
                query="test query",
                ecosystem_id=1,
                count=5,
                freshness="pd"
            )

            mock_provider.search.assert_called_once()
            call_kwargs = mock_provider.search.call_args[1]
            assert call_kwargs["count"] == 5
            assert call_kwargs["freshness"] == "pd"

    @pytest.mark.asyncio
    async def test_brave_search_api_key_not_configured(self, server, mock_registry):
        """brave_search should return error when API key not configured."""
        mock_registry.get_provider.side_effect = ValueError("BRAVE_API_KEY not configured")

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            result = await server._brave_search(query="test query", ecosystem_id=1)

            assert result["status"] == "error"
            assert "BRAVE_API_KEY" in result["error"]
            assert "suggestion" in result

    @pytest.mark.asyncio
    async def test_brave_search_provider_error(self, server, mock_registry):
        """brave_search should handle provider errors gracefully."""
        mock_provider = Mock()
        mock_provider.search.side_effect = Exception("Provider API error")
        mock_registry.get_provider.return_value = mock_provider

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            result = await server._brave_search(query="test query", ecosystem_id=1)

            assert result["status"] == "error"
            assert "Search failed" in result["error"]


class TestTavilySearchTool:
    """Tests for tavily_search tool."""

    @pytest.fixture
    def server(self):
        """Create a SearchServer instance."""
        from modules.mcp_servers.search.server import SearchServer
        return SearchServer()

    @pytest.fixture
    def mock_registry(self):
        """Create a mock search provider registry."""
        registry = Mock()
        return registry

    @pytest.fixture
    def mock_search_result(self):
        """Create a mock search result with relevance scores."""
        result = Mock()
        result.query = "test query"
        result.instant_answer = "AI-powered answer"
        result.results = [
            Mock(title="Result 1", url="https://example.com/1", content="Content 1", relevance_score=0.95),
            Mock(title="Result 2", url="https://example.com/2", content="Content 2", relevance_score=0.85),
        ]
        result.total_results = 2
        result.search_time_ms = 200.0
        return result

    @pytest.mark.asyncio
    async def test_tavily_search_requires_query(self, server):
        """tavily_search should require query parameter."""
        result = await server._tavily_search(query="", ecosystem_id=1)
        assert result["status"] == "error"
        assert "query" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_tavily_search_requires_ecosystem_id(self, server):
        """tavily_search should require ecosystem_id parameter."""
        result = await server._tavily_search(query="test query", ecosystem_id=None)
        assert result["status"] == "error"
        assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_tavily_search_success(self, server, mock_registry, mock_search_result):
        """tavily_search should return results on success."""
        mock_provider = Mock()
        mock_provider.search.return_value = mock_search_result
        mock_registry.get_provider.return_value = mock_provider

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            result = await server._tavily_search(query="test query", ecosystem_id=1)

            assert result["status"] == "success"
            assert result["query"] == "test query"
            assert result["provider"] == "tavily"
            assert result["answer"] == "AI-powered answer"
            assert len(result["results"]) == 2
            # Tavily includes relevance_score
            assert "relevance_score" in result["results"][0]

    @pytest.mark.asyncio
    async def test_tavily_search_api_key_not_configured(self, server, mock_registry):
        """tavily_search should return error when API key not configured."""
        mock_registry.get_provider.side_effect = ValueError("TAVILY_API_KEY not configured")

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            result = await server._tavily_search(query="test query", ecosystem_id=1)

            assert result["status"] == "error"
            assert "TAVILY_API_KEY" in result["error"]
            assert "suggestion" in result

    @pytest.mark.asyncio
    async def test_tavily_search_provider_error(self, server, mock_registry):
        """tavily_search should handle provider errors gracefully."""
        mock_provider = Mock()
        mock_provider.search.side_effect = Exception("Tavily API error")
        mock_registry.get_provider.return_value = mock_provider

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            result = await server._tavily_search(query="test query", ecosystem_id=1)

            assert result["status"] == "error"
            assert "Search failed" in result["error"]


class TestWikipediaSearchTool:
    """Tests for wikipedia_search tool."""

    @pytest.fixture
    def server(self):
        """Create a SearchServer instance."""
        from modules.mcp_servers.search.server import SearchServer
        return SearchServer()

    @pytest.mark.asyncio
    async def test_wikipedia_search_requires_query(self, server):
        """wikipedia_search should require query parameter."""
        result = await server._wikipedia_search(query="")
        assert result["status"] == "error"
        assert "query" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_wikipedia_search_success(self, server):
        """wikipedia_search should return results on success."""
        search_response = {
            "query": {
                "search": [
                    {"title": "Python (programming language)", "snippet": "A programming language"},
                    {"title": "Python (snake)", "snippet": "A type of snake"},
                ]
            }
        }

        extract_response = {
            "query": {
                "pages": {
                    "12345": {
                        "title": "Python (programming language)",
                        "extract": "Python is a high-level programming language.",
                        "fullurl": "https://en.wikipedia.org/wiki/Python_(programming_language)",
                    }
                }
            }
        }

        with patch("requests.get") as mock_get:
            mock_search_resp = Mock()
            mock_search_resp.json.return_value = search_response
            mock_search_resp.raise_for_status = Mock()

            mock_extract_resp = Mock()
            mock_extract_resp.json.return_value = extract_response
            mock_extract_resp.raise_for_status = Mock()

            mock_get.side_effect = [mock_search_resp, mock_extract_resp]

            result = await server._wikipedia_search(query="Python programming")

            assert result["status"] == "success"
            assert result["query"] == "Python programming"
            assert result["provider"] == "wikipedia"
            assert result["title"] == "Python (programming language)"
            assert "programming language" in result["summary"]
            assert len(result["related_results"]) > 0

    @pytest.mark.asyncio
    async def test_wikipedia_search_no_results(self, server):
        """wikipedia_search should handle no results gracefully."""
        search_response = {
            "query": {
                "search": []
            }
        }

        with patch("requests.get") as mock_get:
            mock_resp = Mock()
            mock_resp.json.return_value = search_response
            mock_resp.raise_for_status = Mock()
            mock_get.return_value = mock_resp

            result = await server._wikipedia_search(query="xyznonexistent12345")

            assert result["status"] == "success"
            assert "No Wikipedia articles found" in result.get("message", "")

    @pytest.mark.asyncio
    async def test_wikipedia_search_timeout(self, server):
        """wikipedia_search should handle timeout errors."""
        import requests

        with patch("requests.get") as mock_get:
            mock_get.side_effect = requests.exceptions.Timeout("Request timed out")

            result = await server._wikipedia_search(query="test query")

            assert result["status"] == "error"
            assert "timed out" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_wikipedia_search_request_error(self, server):
        """wikipedia_search should handle request errors gracefully."""
        with patch("requests.get") as mock_get:
            mock_get.side_effect = Exception("Network error")

            result = await server._wikipedia_search(query="test query")

            assert result["status"] == "error"
            assert "failed" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_wikipedia_search_strips_html_from_snippets(self, server):
        """wikipedia_search should strip HTML tags from snippets."""
        search_response = {
            "query": {
                "search": [
                    {"title": "Main Article", "snippet": "Normal text"},
                    {"title": "Related Article", "snippet": 'Text with <span class="searchmatch">highlight</span> tags'},
                ]
            }
        }

        extract_response = {
            "query": {
                "pages": {
                    "123": {
                        "title": "Main Article",
                        "extract": "Main article content",
                        "fullurl": "https://en.wikipedia.org/wiki/Main_Article",
                    }
                }
            }
        }

        with patch("requests.get") as mock_get:
            mock_search_resp = Mock()
            mock_search_resp.json.return_value = search_response
            mock_search_resp.raise_for_status = Mock()

            mock_extract_resp = Mock()
            mock_extract_resp.json.return_value = extract_response
            mock_extract_resp.raise_for_status = Mock()

            mock_get.side_effect = [mock_search_resp, mock_extract_resp]

            result = await server._wikipedia_search(query="test")

            # Check that HTML tags are stripped from related results
            for related in result.get("related_results", []):
                assert "<span" not in related["snippet"]
                assert "</span>" not in related["snippet"]


class TestWebSearchTool:
    """Tests for web_search tool (fallback search)."""

    @pytest.fixture
    def server(self):
        """Create a SearchServer instance."""
        from modules.mcp_servers.search.server import SearchServer
        return SearchServer()

    @pytest.fixture
    def mock_registry(self):
        """Create a mock search provider registry."""
        registry = Mock()
        return registry

    @pytest.mark.asyncio
    async def test_web_search_requires_query(self, server):
        """web_search should require query parameter."""
        result = await server._web_search(query="", ecosystem_id=1)
        assert result["status"] == "error"
        assert "query" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_web_search_uses_brave_first(self, server, mock_registry):
        """web_search should try Brave first when ecosystem_id provided."""
        mock_result = Mock()
        mock_result.query = "test"
        mock_result.instant_answer = None
        mock_result.results = [Mock(title="Result", url="https://example.com", content="Content", metadata={})]
        mock_result.total_results = 1
        mock_result.search_time_ms = 100
        mock_result.metadata = {}

        mock_provider = Mock()
        mock_provider.search.return_value = mock_result
        mock_registry.get_provider.return_value = mock_provider

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            result = await server._web_search(query="test", ecosystem_id=1)

            assert result["status"] == "success"
            assert result["provider"] == "brave"
            mock_registry.get_provider.assert_called_with(
                ecosystem_id=1,
                provider_id="brave",
                operation_type="search"
            )

    @pytest.mark.asyncio
    async def test_web_search_fallback_to_tavily(self, server, mock_registry):
        """web_search should fallback to Tavily when Brave fails."""
        mock_result = Mock()
        mock_result.query = "test"
        mock_result.instant_answer = "Answer"
        mock_result.results = [Mock(title="Result", url="https://example.com", content="Content", relevance_score=0.9)]
        mock_result.total_results = 1
        mock_result.search_time_ms = 150

        mock_brave_provider = Mock()
        mock_brave_provider.search.side_effect = Exception("Brave API error")

        mock_tavily_provider = Mock()
        mock_tavily_provider.search.return_value = mock_result

        def get_provider_side_effect(ecosystem_id, provider_id, operation_type):
            if provider_id == "brave":
                return mock_brave_provider
            elif provider_id == "tavily":
                return mock_tavily_provider

        mock_registry.get_provider.side_effect = get_provider_side_effect

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            result = await server._web_search(query="test", ecosystem_id=1)

            assert result["status"] == "success"
            assert result["provider"] == "tavily"

    @pytest.mark.asyncio
    async def test_web_search_fallback_to_wikipedia(self, server, mock_registry):
        """web_search should fallback to Wikipedia when Brave and Tavily fail."""
        mock_registry.get_provider.side_effect = ValueError("API key not configured")

        search_response = {
            "query": {
                "search": [
                    {"title": "Test Article", "snippet": "Test content"},
                ]
            }
        }

        extract_response = {
            "query": {
                "pages": {
                    "123": {
                        "title": "Test Article",
                        "extract": "Test article content.",
                        "fullurl": "https://en.wikipedia.org/wiki/Test_Article",
                    }
                }
            }
        }

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            with patch("requests.get") as mock_get:
                mock_search_resp = Mock()
                mock_search_resp.json.return_value = search_response
                mock_search_resp.raise_for_status = Mock()

                mock_extract_resp = Mock()
                mock_extract_resp.json.return_value = extract_response
                mock_extract_resp.raise_for_status = Mock()

                mock_get.side_effect = [mock_search_resp, mock_extract_resp]

                result = await server._web_search(query="test", ecosystem_id=1)

                assert result["status"] == "success"
                assert result["provider"] == "wikipedia"

    @pytest.mark.asyncio
    async def test_web_search_without_ecosystem_uses_wikipedia(self, server):
        """web_search should use Wikipedia directly when no ecosystem_id."""
        search_response = {
            "query": {
                "search": [
                    {"title": "Test Article", "snippet": "Test content"},
                ]
            }
        }

        extract_response = {
            "query": {
                "pages": {
                    "123": {
                        "title": "Test Article",
                        "extract": "Test article content.",
                        "fullurl": "https://en.wikipedia.org/wiki/Test_Article",
                    }
                }
            }
        }

        with patch("requests.get") as mock_get:
            mock_search_resp = Mock()
            mock_search_resp.json.return_value = search_response
            mock_search_resp.raise_for_status = Mock()

            mock_extract_resp = Mock()
            mock_extract_resp.json.return_value = extract_response
            mock_extract_resp.raise_for_status = Mock()

            mock_get.side_effect = [mock_search_resp, mock_extract_resp]

            result = await server._web_search(query="test", ecosystem_id=None)

            assert result["status"] == "success"
            assert result["provider"] == "wikipedia"


class TestHealthCheck:
    """Tests for health_check tool."""

    @pytest.fixture
    def server(self):
        """Create a SearchServer instance."""
        from modules.mcp_servers.search.server import SearchServer
        return SearchServer()

    @pytest.mark.asyncio
    async def test_health_check_returns_status(self, server):
        """health_check should return status information."""
        mock_registry = Mock()
        mock_registry.providers = {"brave": Mock(), "tavily": Mock()}

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            with patch("requests.get") as mock_get:
                mock_resp = Mock()
                mock_resp.json.return_value = {"query": {"general": {}}}
                mock_resp.raise_for_status = Mock()
                mock_get.return_value = mock_resp

                result = await server._health_check()

                assert result["status"] == "healthy"
                assert result["service"] == "search-mcp-server"
                assert result["version"] == "1.1.0"
                assert "timestamp" in result
                assert "tools_count" in result
                assert "providers" in result

    @pytest.mark.asyncio
    async def test_health_check_includes_provider_status(self, server):
        """health_check should include provider availability status."""
        mock_registry = Mock()
        mock_registry.providers = {"brave": Mock(), "tavily": Mock()}

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            with patch("requests.get") as mock_get:
                mock_resp = Mock()
                mock_resp.json.return_value = {"query": {"general": {}}}
                mock_resp.raise_for_status = Mock()
                mock_get.return_value = mock_resp

                result = await server._health_check()

                assert "providers" in result
                assert "wikipedia" in result["providers"]
                assert "brave" in result["providers"]
                assert "tavily" in result["providers"]

    @pytest.mark.asyncio
    async def test_health_check_wikipedia_unavailable(self, server):
        """health_check should report Wikipedia unavailable on error."""
        mock_registry = Mock()
        mock_registry.providers = {"brave": Mock()}

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            with patch("requests.get") as mock_get:
                mock_get.side_effect = Exception("Wikipedia API error")

                result = await server._health_check()

                assert "providers" in result
                assert "unavailable" in result["providers"]["wikipedia"]

    @pytest.mark.asyncio
    async def test_health_check_missing_providers(self, server):
        """health_check should report providers not registered."""
        mock_registry = Mock()
        mock_registry.providers = {}  # No providers registered

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            with patch("requests.get") as mock_get:
                mock_resp = Mock()
                mock_resp.json.return_value = {"query": {"general": {}}}
                mock_resp.raise_for_status = Mock()
                mock_get.return_value = mock_resp

                result = await server._health_check()

                assert result["providers"]["brave"] == "not registered"
                assert result["providers"]["tavily"] == "not registered"

    @pytest.mark.asyncio
    async def test_health_check_registry_error(self, server):
        """health_check should handle registry errors gracefully."""
        with patch("modules.providers.search.registry.get_search_provider_registry") as mock_get_registry:
            mock_get_registry.side_effect = Exception("Registry initialization failed")

            with patch("requests.get") as mock_get:
                mock_resp = Mock()
                mock_resp.json.return_value = {"query": {"general": {}}}
                mock_resp.raise_for_status = Mock()
                mock_get.return_value = mock_resp

                result = await server._health_check()

                assert "error" in result["providers"]["brave"]
                assert "error" in result["providers"]["tavily"]


class TestCallToolDispatcher:
    """Test the call_tool dispatcher."""

    @pytest.fixture
    def server(self):
        """Create a SearchServer instance."""
        from modules.mcp_servers.search.server import SearchServer
        return SearchServer()

    @pytest.mark.asyncio
    async def test_call_tool_unknown_tool(self, server):
        """call_tool should return error for unknown tool."""
        result = await server.call_tool("unknown_tool_xyz")

        assert result["status"] == "error"
        assert "Unknown tool" in result["error"]
        assert "available_tools" in result

    @pytest.mark.asyncio
    async def test_call_tool_health_check(self, server):
        """call_tool should dispatch health_check correctly."""
        mock_registry = Mock()
        mock_registry.providers = {"brave": Mock(), "tavily": Mock()}

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            with patch("requests.get") as mock_get:
                mock_resp = Mock()
                mock_resp.json.return_value = {"query": {"general": {}}}
                mock_resp.raise_for_status = Mock()
                mock_get.return_value = mock_resp

                result = await server.call_tool("health_check")

                assert result["status"] == "healthy"
                assert result["service"] == "search-mcp-server"

    @pytest.mark.asyncio
    async def test_call_tool_brave_search(self, server):
        """call_tool should dispatch brave_search correctly."""
        result = await server.call_tool("brave_search", query="test", ecosystem_id=None)

        # Should fail validation because ecosystem_id is required
        assert result["status"] == "error"
        assert "ecosystem_id" in result["error"]

    @pytest.mark.asyncio
    async def test_call_tool_wikipedia_search(self, server):
        """call_tool should dispatch wikipedia_search correctly."""
        search_response = {
            "query": {
                "search": [
                    {"title": "Test Article", "snippet": "Test content"},
                ]
            }
        }

        extract_response = {
            "query": {
                "pages": {
                    "123": {
                        "title": "Test Article",
                        "extract": "Test article content.",
                        "fullurl": "https://en.wikipedia.org/wiki/Test_Article",
                    }
                }
            }
        }

        with patch("requests.get") as mock_get:
            mock_search_resp = Mock()
            mock_search_resp.json.return_value = search_response
            mock_search_resp.raise_for_status = Mock()

            mock_extract_resp = Mock()
            mock_extract_resp.json.return_value = extract_response
            mock_extract_resp.raise_for_status = Mock()

            mock_get.side_effect = [mock_search_resp, mock_extract_resp]

            result = await server.call_tool("wikipedia_search", query="test")

            assert result["status"] == "success"
            assert result["provider"] == "wikipedia"


class TestOutputSchemaValidation:
    """Test output schema validation (MCP 2025-11-25)."""

    @pytest.fixture
    def server(self):
        """Create a SearchServer instance."""
        from modules.mcp_servers.search.server import SearchServer
        return SearchServer()

    def test_search_results_schema_is_valid(self, server):
        """SEARCH_RESULTS_SCHEMA should be a valid JSON schema."""
        from modules.mcp_servers.search.server import SEARCH_RESULTS_SCHEMA

        assert SEARCH_RESULTS_SCHEMA["type"] == "object"
        assert "status" in SEARCH_RESULTS_SCHEMA["required"]
        props = SEARCH_RESULTS_SCHEMA["properties"]

        assert props["status"]["type"] == "string"
        assert props["query"]["type"] == "string"
        assert props["results"]["type"] == "array"
        assert props["total_results"]["type"] == "integer"

    def test_wikipedia_results_schema_is_valid(self, server):
        """WIKIPEDIA_RESULTS_SCHEMA should be a valid JSON schema."""
        from modules.mcp_servers.search.server import WIKIPEDIA_RESULTS_SCHEMA

        assert WIKIPEDIA_RESULTS_SCHEMA["type"] == "object"
        assert "status" in WIKIPEDIA_RESULTS_SCHEMA["required"]
        props = WIKIPEDIA_RESULTS_SCHEMA["properties"]

        assert props["status"]["type"] == "string"
        assert props["title"]["type"] == "string"
        assert props["summary"]["type"] == "string"
        assert props["url"]["type"] == "string"

    @pytest.mark.asyncio
    async def test_brave_search_output_matches_schema(self, server):
        """brave_search output should match its output schema."""
        mock_result = Mock()
        mock_result.query = "test query"
        mock_result.instant_answer = "Test answer"
        mock_result.results = [
            Mock(title="Result 1", url="https://example.com/1", content="Content 1", metadata={}),
        ]
        mock_result.total_results = 1
        mock_result.search_time_ms = 150.5
        mock_result.metadata = {}

        mock_registry = Mock()
        mock_provider = Mock()
        mock_provider.search.return_value = mock_result
        mock_registry.get_provider.return_value = mock_provider

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            result = await server._brave_search(query="test query", ecosystem_id=1)

            # Verify output matches schema structure
            assert isinstance(result["status"], str)
            assert result["status"] in ["success", "error"]
            assert isinstance(result["query"], str)
            assert isinstance(result["results"], list)
            assert isinstance(result["total_results"], int)
            assert isinstance(result["search_time_ms"], (int, float))

    @pytest.mark.asyncio
    async def test_wikipedia_search_output_matches_schema(self, server):
        """wikipedia_search output should match its output schema."""
        search_response = {
            "query": {
                "search": [
                    {"title": "Test Article", "snippet": "Test content"},
                ]
            }
        }

        extract_response = {
            "query": {
                "pages": {
                    "123": {
                        "title": "Test Article",
                        "extract": "Test article content.",
                        "fullurl": "https://en.wikipedia.org/wiki/Test_Article",
                    }
                }
            }
        }

        with patch("requests.get") as mock_get:
            mock_search_resp = Mock()
            mock_search_resp.json.return_value = search_response
            mock_search_resp.raise_for_status = Mock()

            mock_extract_resp = Mock()
            mock_extract_resp.json.return_value = extract_response
            mock_extract_resp.raise_for_status = Mock()

            mock_get.side_effect = [mock_search_resp, mock_extract_resp]

            result = await server._wikipedia_search(query="test")

            # Verify output matches schema structure
            assert isinstance(result["status"], str)
            assert result["status"] in ["success", "error"]
            assert isinstance(result["query"], str)
            assert isinstance(result["title"], str)
            assert isinstance(result["summary"], str)
            assert isinstance(result["url"], str)


class TestEdgeCases:
    """Test edge cases and boundary conditions."""

    @pytest.fixture
    def server(self):
        """Create a SearchServer instance."""
        from modules.mcp_servers.search.server import SearchServer
        return SearchServer()

    @pytest.mark.asyncio
    async def test_brave_search_empty_results(self, server):
        """brave_search should handle empty results gracefully."""
        mock_result = Mock()
        mock_result.query = "obscure query"
        mock_result.instant_answer = None
        mock_result.results = []
        mock_result.total_results = 0
        mock_result.search_time_ms = 100
        mock_result.metadata = {}

        mock_registry = Mock()
        mock_provider = Mock()
        mock_provider.search.return_value = mock_result
        mock_registry.get_provider.return_value = mock_provider

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            result = await server._brave_search(query="obscure query", ecosystem_id=1)

            assert result["status"] == "success"
            assert result["results"] == []
            assert result["total_results"] == 0

    @pytest.mark.asyncio
    async def test_wikipedia_url_encoding(self, server):
        """wikipedia_search should handle spaces in article titles."""
        search_response = {
            "query": {
                "search": [
                    {"title": "Test With Spaces", "snippet": "Content"},
                ]
            }
        }

        extract_response = {
            "query": {
                "pages": {
                    "123": {
                        "title": "Test With Spaces",
                        "extract": "Article content.",
                        # No fullurl - should generate from title
                    }
                }
            }
        }

        with patch("requests.get") as mock_get:
            mock_search_resp = Mock()
            mock_search_resp.json.return_value = search_response
            mock_search_resp.raise_for_status = Mock()

            mock_extract_resp = Mock()
            mock_extract_resp.json.return_value = extract_response
            mock_extract_resp.raise_for_status = Mock()

            mock_get.side_effect = [mock_search_resp, mock_extract_resp]

            result = await server._wikipedia_search(query="test")

            # URL should have underscores instead of spaces
            assert "_" in result["url"] or "Test_With_Spaces" in result["url"]

    @pytest.mark.asyncio
    async def test_brave_search_with_agent_id(self, server):
        """brave_search should pass agent_id to provider."""
        mock_result = Mock()
        mock_result.query = "test"
        mock_result.instant_answer = None
        mock_result.results = []
        mock_result.total_results = 0
        mock_result.search_time_ms = 100
        mock_result.metadata = {}

        mock_registry = Mock()
        mock_provider = Mock()
        mock_provider.search.return_value = mock_result
        mock_registry.get_provider.return_value = mock_provider

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            await server._brave_search(query="test", ecosystem_id=1, agent_id=42)

            call_kwargs = mock_provider.search.call_args[1]
            assert call_kwargs["agent_id"] == 42

    @pytest.mark.asyncio
    async def test_tavily_search_with_agent_id(self, server):
        """tavily_search should pass agent_id to provider."""
        mock_result = Mock()
        mock_result.query = "test"
        mock_result.instant_answer = None
        mock_result.results = []
        mock_result.total_results = 0
        mock_result.search_time_ms = 100

        mock_registry = Mock()
        mock_provider = Mock()
        mock_provider.search.return_value = mock_result
        mock_registry.get_provider.return_value = mock_provider

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            await server._tavily_search(query="test", ecosystem_id=1, agent_id=42)

            call_kwargs = mock_provider.search.call_args[1]
            assert call_kwargs["agent_id"] == 42

    @pytest.mark.asyncio
    async def test_web_search_with_agent_id_passed_through(self, server):
        """web_search should pass agent_id through to underlying searches."""
        mock_result = Mock()
        mock_result.query = "test"
        mock_result.instant_answer = None
        mock_result.results = [Mock(title="R", url="https://x.com", content="C", metadata={})]
        mock_result.total_results = 1
        mock_result.search_time_ms = 100
        mock_result.metadata = {}

        mock_registry = Mock()
        mock_provider = Mock()
        mock_provider.search.return_value = mock_result
        mock_registry.get_provider.return_value = mock_provider

        with patch("modules.providers.search.registry.get_search_provider_registry", return_value=mock_registry):
            await server._web_search(query="test", ecosystem_id=1, agent_id=42)

            call_kwargs = mock_provider.search.call_args[1]
            assert call_kwargs["agent_id"] == 42
