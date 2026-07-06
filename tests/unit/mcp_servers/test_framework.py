"""
Unit tests for the MCP Server Framework.

Tests the core framework components:
- BaseMCPServer abstract base class
- @mcp_tool decorator
- MCPContext dataclass
- UIResourceManager stub
"""

import pytest
from typing import Dict, Any, Optional, List
from unittest.mock import AsyncMock, MagicMock, patch


class TestMCPToolDecorator:
    """Tests for the @mcp_tool decorator."""

    def test_decorator_marks_method(self):
        """Test that decorator marks method with _mcp_tool attribute."""
        from modules.mcp_servers._framework import mcp_tool

        @mcp_tool(name="test_tool", description="A test tool")
        async def my_tool(self, arg1: str) -> Dict[str, Any]:
            return {"result": arg1}

        assert hasattr(my_tool, "_mcp_tool")
        assert my_tool._mcp_tool is True

    def test_decorator_stores_metadata(self):
        """Test that decorator stores name and description."""
        from modules.mcp_servers._framework import mcp_tool

        @mcp_tool(name="custom_name", description="Custom description")
        async def my_tool(self):
            pass

        assert my_tool._mcp_name == "custom_name"
        assert my_tool._mcp_description == "Custom description"

    def test_decorator_uses_function_name_as_default(self):
        """Test that decorator uses function name if no name provided."""
        from modules.mcp_servers._framework import mcp_tool

        @mcp_tool(description="A tool")
        async def my_test_tool(self):
            pass

        assert my_test_tool._mcp_name == "my_test_tool"

    def test_decorator_uses_docstring_as_description(self):
        """Test that decorator uses docstring if no description provided."""
        from modules.mcp_servers._framework import mcp_tool

        @mcp_tool(name="tool")
        async def my_tool(self):
            """This is the docstring description."""
            pass

        assert my_tool._mcp_description == "This is the docstring description."

    def test_decorator_stores_ui_resource(self):
        """Test that decorator stores ui_resource for MCP Apps."""
        from modules.mcp_servers._framework import mcp_tool

        @mcp_tool(
            name="dashboard",
            description="Show dashboard",
            ui_resource="ui://analytics/dashboard"
        )
        async def get_dashboard(self):
            pass

        assert get_dashboard._mcp_ui_resource == "ui://analytics/dashboard"

    def test_decorator_rejects_estimated_duration_string(self):
        """Raw string for ``estimated_duration`` fails fast at import time.

        Companion regression to PR #463: there, ``DurationEstimate.MEDIUM``
        (no such enum member) raised AttributeError at attribute lookup.
        The wrong-type case — passing a raw string that *looks* valid like
        ``"medium"`` — used to slip past the signature, since Python
        doesn't enforce parameter type hints at runtime, and would then
        corrupt ``ToolAnnotations.to_dict()`` downstream. This guard
        promotes it to a clear TypeError at the decorator line.
        """
        from modules.mcp_servers._framework import mcp_tool

        with pytest.raises(TypeError, match="estimated_duration"):

            @mcp_tool(name="bad", estimated_duration="moderate")  # type: ignore[arg-type]
            async def bad_tool(self):
                pass

    def test_decorator_rejects_estimated_duration_wrong_enum(self):
        """A foreign Enum value is also rejected — not just raw strings."""
        from enum import Enum

        from modules.mcp_servers._framework import mcp_tool

        class WrongEnum(str, Enum):
            MODERATE = "moderate"

        with pytest.raises(TypeError, match="DurationEstimate"):

            @mcp_tool(name="bad", estimated_duration=WrongEnum.MODERATE)  # type: ignore[arg-type]
            async def bad_tool(self):
                pass

    def test_decorator_accepts_estimated_duration_enum(self):
        """The happy path still works — DurationEstimate values pass."""
        from modules.mcp_servers._framework import mcp_tool
        from modules.mcp_servers._framework.annotations import DurationEstimate

        @mcp_tool(name="ok", estimated_duration=DurationEstimate.MODERATE)
        async def ok_tool(self):
            pass

        assert ok_tool._mcp_annotations.estimatedDuration is DurationEstimate.MODERATE

    def test_decorator_accepts_estimated_duration_none(self):
        """``None`` (the default) is unchanged — no annotation overhead."""
        from modules.mcp_servers._framework import mcp_tool

        @mcp_tool(name="ok")
        async def ok_tool(self):
            pass

        # No annotations produced when no shortcuts were set.
        assert ok_tool._mcp_annotations is None

    def test_decorator_rejects_non_tool_annotations(self):
        """``annotations=...`` must be a ToolAnnotations instance."""
        from modules.mcp_servers._framework import mcp_tool

        with pytest.raises(TypeError, match="annotations"):

            @mcp_tool(name="bad", annotations={"readOnly": True})  # type: ignore[arg-type]
            async def bad_tool(self):
                pass


class TestBaseMCPServer:
    """Tests for the BaseMCPServer abstract base class."""

    def test_init_with_default_config(self):
        """Test initialization with default config."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TestServer(BaseMCPServer):
            @mcp_tool(name="test", description="Test tool")
            async def test_tool(self, **kwargs):
                return {"status": "ok"}

        server = TestServer()
        assert server.config == {}

    def test_init_with_custom_config(self):
        """Test initialization with custom config."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TestServer(BaseMCPServer):
            @mcp_tool(name="test", description="Test tool")
            async def test_tool(self, **kwargs):
                return {"status": "ok"}

        config = {"name": "custom-server", "timeout": 30}
        server = TestServer(config)
        assert server.config == config
        assert server.config["name"] == "custom-server"

    def test_get_tool_handlers_discovers_decorated_methods(self):
        """Test that get_tool_handlers finds all @mcp_tool decorated methods."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TestServer(BaseMCPServer):
            @mcp_tool(name="tool_one", description="First tool")
            async def tool_one(self, **kwargs):
                return {"result": 1}

            @mcp_tool(name="tool_two", description="Second tool")
            async def tool_two(self, **kwargs):
                return {"result": 2}

            async def not_a_tool(self):
                """This should not be discovered."""
                pass

        server = TestServer()
        handlers = server.get_tool_handlers()

        assert "tool_one" in handlers
        assert "tool_two" in handlers
        assert "not_a_tool" not in handlers
        # Base class includes health_check, so we have 3 tools total
        assert "health_check" in handlers
        assert len(handlers) == 3

    @pytest.mark.asyncio
    async def test_call_tool_executes_handler(self):
        """Test that call_tool executes the correct handler."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TestServer(BaseMCPServer):
            @mcp_tool(name="echo", description="Echo input")
            async def echo(self, message: str = "default", **kwargs):
                return {"echo": message}

        server = TestServer()
        result = await server.call_tool("echo", message="hello")

        assert result["echo"] == "hello"

    @pytest.mark.asyncio
    async def test_call_tool_returns_error_for_unknown_tool(self):
        """Test that call_tool returns error for unknown tool."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TestServer(BaseMCPServer):
            @mcp_tool(name="known", description="Known tool")
            async def known(self, **kwargs):
                return {"status": "ok"}

        server = TestServer()
        result = await server.call_tool("unknown_tool")

        assert result["status"] == "error"
        assert "unknown_tool" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_call_tool_handles_exceptions(self):
        """Test that call_tool catches and wraps exceptions."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TestServer(BaseMCPServer):
            @mcp_tool(name="failing", description="Always fails")
            async def failing(self, **kwargs):
                raise ValueError("Intentional error")

        server = TestServer()
        result = await server.call_tool("failing")

        assert result["status"] == "error"
        assert "Intentional error" in result["error"]

    def test_get_tool_definitions_generates_schemas(self):
        """Test that get_tool_definitions generates proper schemas."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TestServer(BaseMCPServer):
            @mcp_tool(name="search", description="Search for items")
            async def search(
                self,
                query: str,
                limit: int = 10,
                include_archived: bool = False,
                **kwargs
            ):
                return {"results": []}

        server = TestServer()
        definitions = server.get_tool_definitions()

        # Should include search + health_check from base class
        assert len(definitions) == 2

        # Find the search tool definition
        search_def = next((d for d in definitions if d["name"] == "search"), None)
        assert search_def is not None
        assert search_def["description"] == "Search for items"
        assert "inputSchema" in search_def

        schema = search_def["inputSchema"]
        assert schema["type"] == "object"
        assert "query" in schema["properties"]
        assert "limit" in schema["properties"]
        assert "include_archived" in schema["properties"]

    @pytest.mark.asyncio
    async def test_health_check_included_by_default(self):
        """Test that health_check tool is included by default."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TestServer(BaseMCPServer):
            @mcp_tool(name="custom", description="Custom tool")
            async def custom(self, **kwargs):
                return {"ok": True}

        server = TestServer()
        result = await server.call_tool("health_check")

        assert result["status"] == "healthy"


class TestMCPContext:
    """Tests for the MCPContext dataclass."""

    def test_context_creation(self):
        """Test MCPContext creation with all fields."""
        from modules.mcp_servers._framework import MCPContext

        ctx = MCPContext(
            ecosystem_id=1,
            agent_id=42,
            user_id=100,
            conversation_id=500
        )

        assert ctx.ecosystem_id == 1
        assert ctx.agent_id == 42
        assert ctx.user_id == 100
        assert ctx.conversation_id == 500

    def test_context_optional_fields(self):
        """Test MCPContext with optional fields."""
        from modules.mcp_servers._framework import MCPContext

        ctx = MCPContext(ecosystem_id=1)

        assert ctx.ecosystem_id == 1
        assert ctx.agent_id is None
        assert ctx.user_id is None
        assert ctx.conversation_id is None

    def test_context_to_kwargs(self):
        """Test MCPContext.to_kwargs() method."""
        from modules.mcp_servers._framework import MCPContext

        ctx = MCPContext(
            ecosystem_id=1,
            agent_id=42,
            user_id=100
        )

        kwargs = ctx.to_kwargs()
        assert kwargs["ecosystem_id"] == 1
        assert kwargs["agent_id"] == 42
        assert kwargs["user_id"] == 100
        assert kwargs["conversation_id"] is None


class TestUIResourceManager:
    """Tests for the UIResourceManager."""

    def test_init_creates_manager(self):
        """Test that UIResourceManager initializes correctly."""
        from modules.mcp_servers._framework import UIResourceManager

        manager = UIResourceManager("test-server")
        assert manager.server_name == "test-server"
        # ui_dir is None when not provided (expected behavior)
        assert manager.ui_dir is None

    def test_list_resources_returns_list(self):
        """Test that list_resources returns a list."""
        from modules.mcp_servers._framework import UIResourceManager

        manager = UIResourceManager("test-server")
        resources = manager.list_resources()

        # Returns empty list when no UI files exist (which is expected for test-server)
        assert isinstance(resources, list)

    def test_read_resource_handles_invalid_uri(self):
        """Test that read_resource handles invalid URIs gracefully."""
        from modules.mcp_servers._framework import UIResourceManager

        manager = UIResourceManager("test-server")

        # Invalid scheme should return None
        result = manager.read_resource("http://invalid/uri")
        assert result is None

        # Wrong server should return None
        result = manager.read_resource("ui://other-server/component")
        assert result is None


class TestIntegration:
    """Integration tests for the framework."""

    @pytest.mark.asyncio
    async def test_full_tool_lifecycle(self):
        """Test complete tool discovery and execution lifecycle."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class IntegrationServer(BaseMCPServer):
            def __init__(self, config=None):
                super().__init__(config)
                self.call_count = 0

            @mcp_tool(
                name="increment_counter",
                description="Increment internal counter"
            )
            async def increment_counter(self, amount: int = 1, **kwargs):
                self.call_count += amount
                return {"new_count": self.call_count}

            @mcp_tool(
                name="get_counter",
                description="Get current counter value"
            )
            async def get_counter(self, **kwargs):
                return {"count": self.call_count}

        server = IntegrationServer()

        # Verify tool discovery (includes health_check from base)
        handlers = server.get_tool_handlers()
        assert "increment_counter" in handlers
        assert "get_counter" in handlers
        assert "health_check" in handlers

        # Verify tool definitions
        definitions = server.get_tool_definitions()
        assert len(definitions) == 3  # increment_counter, get_counter, health_check

        # Verify tool execution
        result = await server.call_tool("get_counter")
        assert result["count"] == 0

        result = await server.call_tool("increment_counter", amount=5)
        assert result["new_count"] == 5

        result = await server.call_tool("get_counter")
        assert result["count"] == 5

    @pytest.mark.asyncio
    async def test_context_passed_to_handlers(self):
        """Test that context kwargs are passed to handlers."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class ContextServer(BaseMCPServer):
            @mcp_tool(name="get_context", description="Return received context")
            async def get_context(self, **kwargs):
                return {
                    "ecosystem_id": kwargs.get("ecosystem_id"),
                    "agent_id": kwargs.get("agent_id"),
                    "received_kwargs": list(kwargs.keys())
                }

        server = ContextServer()
        result = await server.call_tool(
            "get_context",
            ecosystem_id=42,
            agent_id=100
        )

        assert result["ecosystem_id"] == 42
        assert result["agent_id"] == 100
        assert "ecosystem_id" in result["received_kwargs"]
        assert "agent_id" in result["received_kwargs"]


class TestToolAnnotations:
    """Tests for MCP 2025-11-25 tool annotations."""

    def test_read_only_annotation_in_decorator(self):
        """Test that readOnly annotation is stored by decorator."""
        from modules.mcp_servers._framework import mcp_tool

        @mcp_tool(
            name="search",
            description="Search for items",
            read_only=True,
        )
        async def search(self, query: str):
            return {"results": []}

        assert hasattr(search, "_mcp_annotations")
        assert search._mcp_annotations.readOnly is True

    def test_destructive_annotation_in_decorator(self):
        """Test that destructive annotation is stored by decorator."""
        from modules.mcp_servers._framework import mcp_tool

        @mcp_tool(
            name="delete_item",
            description="Delete an item",
            destructive=True,
            confirmation_required=True,
        )
        async def delete_item(self, item_id: int):
            return {"deleted": True}

        assert hasattr(delete_item, "_mcp_annotations")
        assert delete_item._mcp_annotations.destructive is True
        assert delete_item._mcp_annotations.confirmationRequired is True

    def test_cacheable_annotation_in_decorator(self):
        """Test that cacheable annotation is stored by decorator."""
        from modules.mcp_servers._framework import mcp_tool

        @mcp_tool(
            name="get_data",
            description="Get cached data",
            cacheable=True,
            idempotent=True,
        )
        async def get_data(self):
            return {"data": []}

        assert hasattr(get_data, "_mcp_annotations")
        assert get_data._mcp_annotations.cacheable is True
        assert get_data._mcp_annotations.idempotent is True

    def test_progress_annotation_in_decorator(self):
        """Test that progress annotation is stored by decorator."""
        from modules.mcp_servers._framework import mcp_tool
        from modules.mcp_servers._framework.annotations import DurationEstimate

        @mcp_tool(
            name="long_task",
            description="A long-running task",
            progress=True,
            estimated_duration=DurationEstimate.SLOW,
        )
        async def long_task(self):
            return {"complete": True}

        assert hasattr(long_task, "_mcp_annotations")
        assert long_task._mcp_annotations.progress is True
        assert long_task._mcp_annotations.estimatedDuration == DurationEstimate.SLOW

    def test_annotations_appear_in_mcp_format(self):
        """Test that annotations appear in tools/list response format."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
        from modules.mcp_servers._framework.annotations import DurationEstimate

        class AnnotatedServer(BaseMCPServer):
            @mcp_tool(
                name="search",
                description="Search items",
                read_only=True,
                cacheable=True,
            )
            async def _search(self, query: str, **kwargs):
                return {"results": []}

            @mcp_tool(
                name="delete",
                description="Delete item",
                destructive=True,
                confirmation_required=True,
            )
            async def _delete(self, item_id: int, **kwargs):
                return {"deleted": True}

        server = AnnotatedServer()
        definitions = server.get_tool_definitions()

        # Find the search tool
        search_def = next((d for d in definitions if d["name"] == "search"), None)
        assert search_def is not None
        assert "annotations" in search_def
        assert search_def["annotations"].get("readOnly") is True
        assert search_def["annotations"].get("cacheable") is True

        # Find the delete tool
        delete_def = next((d for d in definitions if d["name"] == "delete"), None)
        assert delete_def is not None
        assert "annotations" in delete_def
        assert delete_def["annotations"].get("destructive") is True
        assert delete_def["annotations"].get("confirmationRequired") is True

    def test_title_in_mcp_format(self):
        """Test that title appears in tools/list response."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TitledServer(BaseMCPServer):
            @mcp_tool(
                name="brave_search",
                title="Web Search",
                description="Search the web",
            )
            async def _brave_search(self, query: str, **kwargs):
                return {"results": []}

        server = TitledServer()
        definitions = server.get_tool_definitions()

        search_def = next((d for d in definitions if d["name"] == "brave_search"), None)
        assert search_def is not None
        assert search_def.get("title") == "Web Search"

    def test_output_schema_in_mcp_format(self):
        """Test that outputSchema appears in tools/list response."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        output_schema = {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "results": {"type": "array"},
            },
            "required": ["status"]
        }

        class SchemaServer(BaseMCPServer):
            @mcp_tool(
                name="search",
                description="Search items",
                output_schema=output_schema,
            )
            async def _search(self, query: str, **kwargs):
                return {"status": "success", "results": []}

        server = SchemaServer()
        definitions = server.get_tool_definitions()

        search_def = next((d for d in definitions if d["name"] == "search"), None)
        assert search_def is not None
        assert "outputSchema" in search_def
        assert search_def["outputSchema"]["type"] == "object"
        assert "status" in search_def["outputSchema"]["properties"]

    def test_duration_estimate_values(self):
        """Test DurationEstimate enum values."""
        from modules.mcp_servers._framework.annotations import DurationEstimate

        assert DurationEstimate.INSTANT.value == "instant"
        assert DurationEstimate.FAST.value == "fast"
        assert DurationEstimate.MODERATE.value == "moderate"
        assert DurationEstimate.SLOW.value == "slow"
        assert DurationEstimate.LONG.value == "long"

    def test_tool_annotations_to_dict(self):
        """Test ToolAnnotations.to_dict() only includes non-default values."""
        from modules.mcp_servers._framework.annotations import (
            ToolAnnotations,
            DurationEstimate,
        )

        # Default annotations should produce empty dict (or minimal dict)
        default_annotations = ToolAnnotations()
        default_dict = default_annotations.to_dict()
        # Default estimated_duration is FAST, which shouldn't appear
        assert "estimatedDuration" not in default_dict

        # Custom annotations should appear in dict
        custom_annotations = ToolAnnotations(
            readOnly=True,
            destructive=True,
            estimatedDuration=DurationEstimate.SLOW,
            category="admin",
        )
        custom_dict = custom_annotations.to_dict()
        assert custom_dict.get("readOnly") is True
        assert custom_dict.get("destructive") is True
        assert custom_dict.get("estimatedDuration") == "slow"
        assert custom_dict.get("category") == "admin"


class TestAnnotationPresets:
    """Tests for annotation preset objects."""

    def test_read_only_preset(self):
        """Test ANNOTATIONS_READ_ONLY preset."""
        from modules.mcp_servers._framework.annotations import ANNOTATIONS_READ_ONLY

        assert ANNOTATIONS_READ_ONLY.readOnly is True
        assert ANNOTATIONS_READ_ONLY.idempotent is True
        assert ANNOTATIONS_READ_ONLY.cacheable is True
        assert ANNOTATIONS_READ_ONLY.destructive is False

    def test_destructive_preset(self):
        """Test ANNOTATIONS_DESTRUCTIVE preset."""
        from modules.mcp_servers._framework.annotations import ANNOTATIONS_DESTRUCTIVE

        assert ANNOTATIONS_DESTRUCTIVE.destructive is True
        assert ANNOTATIONS_DESTRUCTIVE.confirmationRequired is True
        assert ANNOTATIONS_DESTRUCTIVE.idempotent is False

    def test_long_running_preset(self):
        """Test ANNOTATIONS_LONG_RUNNING preset."""
        from modules.mcp_servers._framework.annotations import (
            ANNOTATIONS_LONG_RUNNING,
            DurationEstimate,
        )

        assert ANNOTATIONS_LONG_RUNNING.progress is True
        assert ANNOTATIONS_LONG_RUNNING.estimatedDuration == DurationEstimate.SLOW


class TestSearchServerAnnotations:
    """Tests verifying the search server uses annotations correctly."""

    def test_search_server_has_annotations(self):
        """Test that search server tools have proper annotations."""
        from modules.mcp_servers.search.server import SearchServer

        server = SearchServer({})
        definitions = server.get_tool_definitions()

        # Find brave_search tool
        brave_def = next((d for d in definitions if d["name"] == "brave_search"), None)
        assert brave_def is not None

        # Should have title
        assert brave_def.get("title") == "Brave Web Search"

        # Should have annotations
        assert "annotations" in brave_def
        annotations = brave_def["annotations"]
        assert annotations.get("readOnly") is True
        assert annotations.get("cacheable") is True

        # Should have output schema
        assert "outputSchema" in brave_def
        assert brave_def["outputSchema"]["type"] == "object"

    def test_search_server_all_tools_have_titles(self):
        """Test that all search server tools have titles."""
        from modules.mcp_servers.search.server import SearchServer

        server = SearchServer({})
        definitions = server.get_tool_definitions()

        # Filter out health_check (base class)
        tools = [d for d in definitions if d["name"] != "health_check"]

        for tool in tools:
            assert "title" in tool, f"Tool {tool['name']} missing title"
            assert len(tool["title"]) > 0, f"Tool {tool['name']} has empty title"


class TestMemoryServerAnnotations:
    """Tests verifying the memory server uses annotations correctly."""

    def test_memory_server_has_annotations(self):
        """Test that memory server tools have proper annotations."""
        from modules.mcp_servers.memory.server import MemoryServer

        server = MemoryServer({})
        definitions = server.get_tool_definitions()

        # Find delete_agent_memory tool - should be destructive
        delete_def = next(
            (d for d in definitions if d["name"] == "delete_agent_memory"), None
        )
        assert delete_def is not None
        assert "annotations" in delete_def
        assert delete_def["annotations"].get("destructive") is True
        assert delete_def["annotations"].get("confirmationRequired") is True

        # Find recall_agent_memory tool - should be read-only
        recall_def = next(
            (d for d in definitions if d["name"] == "recall_agent_memory"), None
        )
        assert recall_def is not None
        assert "annotations" in recall_def
        assert recall_def["annotations"].get("readOnly") is True
        assert recall_def["annotations"].get("cacheable") is True
