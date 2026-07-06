"""
Unit tests for MCP Apps UI functionality.

Tests the complete MCP Apps implementation including:
- UIResourceManager for serving HTML components
- UI component file discovery and serving
- SDK injection into components
- Tool definitions with ui_resource metadata
- Resource endpoints in FastAPI app
- Component registry and scaffolding
"""

import pytest
import tempfile
import os
from pathlib import Path
from typing import Dict, Any
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient


class TestUIResourceManager:
    """Tests for the UIResourceManager class."""

    def test_init_with_default_ui_dir(self):
        """Test UIResourceManager initializes with server name."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        manager = UIResourceManager("test-server")
        assert manager.server_name == "test-server"
        # ui_dir is None when not provided (expected behavior)
        assert manager.ui_dir is None

    def test_init_with_custom_ui_dir(self):
        """Test UIResourceManager initializes with custom ui_dir."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        custom_dir = Path("/custom/ui/path")
        manager = UIResourceManager("test-server", ui_dir=custom_dir)
        assert manager.ui_dir == custom_dir

    def test_list_resources_returns_empty_for_nonexistent_dir(self):
        """Test list_resources returns empty list when ui_dir doesn't exist."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        manager = UIResourceManager("test-server", ui_dir=Path("/nonexistent/path"))
        resources = manager.list_resources()
        assert resources == []

    def test_list_resources_discovers_html_files(self):
        """Test list_resources discovers HTML files in ui_dir."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        with tempfile.TemporaryDirectory() as tmpdir:
            # Create test HTML files
            (Path(tmpdir) / "component-a.html").write_text("<html><head><title>A</title></head></html>")
            (Path(tmpdir) / "component-b.html").write_text("<html><head><title>B</title></head></html>")
            (Path(tmpdir) / "not-html.txt").write_text("ignore me")

            manager = UIResourceManager("test-server", ui_dir=Path(tmpdir))
            resources = manager.list_resources()

            assert len(resources) == 2
            uris = [r["uri"] for r in resources]
            assert "ui://test-server/component-a" in uris
            assert "ui://test-server/component-b" in uris

    def test_list_resources_extracts_metadata(self):
        """Test list_resources extracts mcp:name and mcp:description metadata."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        with tempfile.TemporaryDirectory() as tmpdir:
            html_content = """<!DOCTYPE html>
<html>
<head>
    <title>Test</title>
    <meta name="mcp:name" content="Test Component">
    <meta name="mcp:description" content="A test component for testing">
</head>
<body></body>
</html>"""
            (Path(tmpdir) / "test-component.html").write_text(html_content)

            manager = UIResourceManager("test-server", ui_dir=Path(tmpdir))
            resources = manager.list_resources()

            assert len(resources) == 1
            assert resources[0]["name"] == "Test Component"
            assert resources[0]["description"] == "A test component for testing"

    def test_read_resource_returns_html_with_sdk(self):
        """Test read_resource returns HTML content with SDK injected."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        with tempfile.TemporaryDirectory() as tmpdir:
            html_content = """<!DOCTYPE html>
<html>
<head><title>Test</title></head>
<body><div>Content</div></body>
</html>"""
            (Path(tmpdir) / "test.html").write_text(html_content)

            manager = UIResourceManager("test-server", ui_dir=Path(tmpdir))
            result = manager.read_resource("ui://test-server/test")

            assert result is not None
            assert "contents" in result
            assert len(result["contents"]) == 1
            content = result["contents"][0]
            assert "uri" in content
            assert "mimeType" in content
            assert "text" in content
            assert content["mimeType"] == "text/html"
            # SDK should be injected
            assert "MCPApp" in content["text"] or "mcpApp" in content["text"].lower()
            assert "postMessage" in content["text"]

    def test_read_resource_returns_none_for_invalid_uri(self):
        """Test read_resource returns None for invalid URI scheme."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        manager = UIResourceManager("test-server")
        result = manager.read_resource("http://invalid/uri")
        assert result is None

    def test_read_resource_returns_none_for_wrong_server(self):
        """Test read_resource returns None when server name doesn't match."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        manager = UIResourceManager("test-server")
        result = manager.read_resource("ui://other-server/component")
        assert result is None

    def test_read_resource_returns_none_for_missing_file(self):
        """Test read_resource returns None when component file doesn't exist."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        with tempfile.TemporaryDirectory() as tmpdir:
            manager = UIResourceManager("test-server", ui_dir=Path(tmpdir))
            result = manager.read_resource("ui://test-server/nonexistent")
            assert result is None

    def test_sdk_injection_preserves_html_structure(self):
        """Test SDK injection preserves original HTML structure."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        with tempfile.TemporaryDirectory() as tmpdir:
            html_content = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>My Component</title>
    <style>.test { color: red; }</style>
</head>
<body>
    <div id="app">Hello World</div>
    <script>console.log('original');</script>
</body>
</html>"""
            (Path(tmpdir) / "component.html").write_text(html_content)

            manager = UIResourceManager("test-server", ui_dir=Path(tmpdir))
            result = manager.read_resource("ui://test-server/component")

            assert result is not None
            html = result["contents"][0]["text"]
            # Original content preserved
            assert "My Component" in html
            assert '<div id="app">Hello World</div>' in html
            assert "console.log('original')" in html
            # SDK added
            assert "MCPApp" in html or "window.mcpApp" in html

    def test_read_resource_caches_results(self):
        """Test that read_resource caches results for performance."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        with tempfile.TemporaryDirectory() as tmpdir:
            html_content = "<html><body>Test</body></html>"
            (Path(tmpdir) / "cached.html").write_text(html_content)

            manager = UIResourceManager("test-server", ui_dir=Path(tmpdir))

            # First read
            result1 = manager.read_resource("ui://test-server/cached")
            assert result1 is not None

            # Second read should use cache
            result2 = manager.read_resource("ui://test-server/cached")
            assert result2 is not None

            # Both should have same content
            assert result1["contents"][0]["text"] == result2["contents"][0]["text"]

            # Check cache was populated
            assert "ui://test-server/cached" in manager._resource_cache


class TestToolDefinitionsWithUIResource:
    """Tests for tool definitions including ui_resource metadata."""

    def test_tool_definition_includes_meta_ui(self):
        """Test that tool definitions include _meta.ui when ui_resource is set."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TestServer(BaseMCPServer):
            @mcp_tool(
                name="search",
                description="Search for items",
                ui_resource="ui://test/search-results"
            )
            async def search(self, query: str, **kwargs):
                return {"results": []}

        server = TestServer()
        definitions = server.get_tool_definitions()

        search_def = next((d for d in definitions if d["name"] == "search"), None)
        assert search_def is not None
        assert "_meta" in search_def
        assert "ui" in search_def["_meta"]
        assert search_def["_meta"]["ui"]["resourceUri"] == "ui://test/search-results"

    def test_tool_definition_without_ui_resource_has_no_meta(self):
        """Test that tool definitions without ui_resource don't have _meta."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TestServer(BaseMCPServer):
            @mcp_tool(name="simple", description="Simple tool")
            async def simple(self, **kwargs):
                return {"ok": True}

        server = TestServer()
        definitions = server.get_tool_definitions()

        simple_def = next((d for d in definitions if d["name"] == "simple"), None)
        assert simple_def is not None
        assert "_meta" not in simple_def

    def test_multiple_tools_with_different_ui_resources(self):
        """Test multiple tools can have different ui_resource values."""
        from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

        class TestServer(BaseMCPServer):
            @mcp_tool(name="tool_a", description="A", ui_resource="ui://test/comp-a")
            async def tool_a(self, **kwargs):
                return {}

            @mcp_tool(name="tool_b", description="B", ui_resource="ui://test/comp-b")
            async def tool_b(self, **kwargs):
                return {}

            @mcp_tool(name="tool_c", description="C")  # No UI
            async def tool_c(self, **kwargs):
                return {}

        server = TestServer()
        definitions = server.get_tool_definitions()

        tool_a = next((d for d in definitions if d["name"] == "tool_a"), None)
        tool_b = next((d for d in definitions if d["name"] == "tool_b"), None)
        tool_c = next((d for d in definitions if d["name"] == "tool_c"), None)

        assert tool_a["_meta"]["ui"]["resourceUri"] == "ui://test/comp-a"
        assert tool_b["_meta"]["ui"]["resourceUri"] == "ui://test/comp-b"
        assert "_meta" not in tool_c


class TestComponentRegistry:
    """Tests for the component registry system."""

    def test_register_component(self):
        """Test registering a component in the registry."""
        from modules.mcp_servers._framework.ui_components import (
            register_component,
            get_component,
            ComponentDefinition,
            COMPONENT_REGISTRY,
        )

        # Clear any existing registration for this test
        key = "test-server/test-component"
        if key in COMPONENT_REGISTRY:
            del COMPONENT_REGISTRY[key]

        register_component(
            name="test-component",
            description="A test component",
            server="test-server",
            tool_names=["test_tool"],
            props={"type": "object"},
        )

        component = get_component("test-server", "test-component")
        assert component is not None
        assert component.server == "test-server"
        assert component.name == "test-component"
        assert component.description == "A test component"
        assert "test_tool" in component.tool_names

    def test_list_components(self):
        """Test listing all registered components."""
        from modules.mcp_servers._framework.ui_components import list_components

        components = list_components()
        assert isinstance(components, list)
        # Should have the pre-registered Curator components
        assert len(components) > 0

    def test_list_components_filter_by_server(self):
        """Test filtering components by server name."""
        from modules.mcp_servers._framework.ui_components import list_components

        # Filter by ontology server
        ontology_components = list_components(server="ontology")
        for comp in ontology_components:
            assert comp.server == "ontology"

    def test_generate_component_creates_valid_html(self):
        """Test generate_component creates valid HTML structure."""
        from modules.mcp_servers._framework.ui_components import generate_component

        html = generate_component(
            name="generated",
            server="test",
            description="Auto-generated test component",
        )

        assert "<!DOCTYPE html>" in html
        assert "<html" in html
        assert 'mcp:name"' in html  # Component name metadata
        assert 'mcp:description"' in html  # Description metadata
        assert "</html>" in html


class TestActualUIComponents:
    """Tests for the actual UI components in the codebase."""

    @pytest.fixture
    def ui_component_paths(self):
        """Get paths to all UI component directories."""
        base_path = Path(__file__).parent.parent.parent.parent / "modules" / "mcp_servers"
        servers_with_ui = [
            "analytics", "content", "discovery", "memory",
            "ontology", "search", "social", "vector"
        ]
        return {
            server: base_path / server / "ui"
            for server in servers_with_ui
        }

    def test_all_ui_directories_exist(self, ui_component_paths):
        """Test that all expected UI directories exist."""
        for server, ui_path in ui_component_paths.items():
            assert ui_path.exists(), f"UI directory missing for {server}"
            assert ui_path.is_dir(), f"UI path is not a directory for {server}"

    def test_all_ui_components_have_html_files(self, ui_component_paths):
        """Test that all UI directories have at least one HTML file."""
        for server, ui_path in ui_component_paths.items():
            html_files = list(ui_path.glob("*.html"))
            assert len(html_files) > 0, f"No HTML files in {server}/ui/"

    def test_all_components_have_valid_html_structure(self, ui_component_paths):
        """Test that all HTML components have valid structure."""
        for server, ui_path in ui_component_paths.items():
            for html_file in ui_path.glob("*.html"):
                content = html_file.read_text(encoding="utf-8")
                # Check basic HTML structure
                assert "<!DOCTYPE html>" in content or "<html" in content, \
                    f"{html_file} missing DOCTYPE or html tag"
                assert "<head>" in content, f"{html_file} missing head tag"
                assert "<body>" in content, f"{html_file} missing body tag"
                assert "</html>" in content, f"{html_file} missing closing html tag"

    def test_all_components_have_mcp_metadata(self, ui_component_paths):
        """Test that all HTML components have mcp:name metadata."""
        for server, ui_path in ui_component_paths.items():
            for html_file in ui_path.glob("*.html"):
                content = html_file.read_text(encoding="utf-8")
                assert 'mcp:name' in content, \
                    f"{html_file} missing mcp:name metadata"

    def test_all_components_have_mcp_card_class(self, ui_component_paths):
        """Test that all components use mcp-card class for consistent styling."""
        for server, ui_path in ui_component_paths.items():
            for html_file in ui_path.glob("*.html"):
                content = html_file.read_text(encoding="utf-8")
                assert 'mcp-card' in content, \
                    f"{html_file} should use mcp-card class for base styling"

    def test_all_components_have_mcpapp_integration(self, ui_component_paths):
        """Test that all components integrate with mcpApp API."""
        for server, ui_path in ui_component_paths.items():
            for html_file in ui_path.glob("*.html"):
                content = html_file.read_text(encoding="utf-8")
                # Should have mcpApp integration
                assert 'mcpApp' in content or 'window.mcpApp' in content, \
                    f"{html_file} missing mcpApp integration"

    def test_all_components_have_loading_state(self, ui_component_paths):
        """Test that all components handle loading state."""
        for server, ui_path in ui_component_paths.items():
            for html_file in ui_path.glob("*.html"):
                content = html_file.read_text(encoding="utf-8")
                # Should have loading indicator
                assert 'loading' in content.lower(), \
                    f"{html_file} should handle loading state"


class TestSDKFeatures:
    """Tests for the MCP Apps SDK features."""

    def test_sdk_includes_mcpapp_class(self):
        """Test SDK includes MCPApp class definition."""
        from modules.mcp_servers._framework.ui_resources import MCP_APPS_SDK

        assert "class MCPApp" in MCP_APPS_SDK
        assert "connect()" in MCP_APPS_SDK
        assert "getData()" in MCP_APPS_SDK
        assert "updateModelContext" in MCP_APPS_SDK

    def test_sdk_includes_postmessage_handling(self):
        """Test SDK includes postMessage event handling."""
        from modules.mcp_servers._framework.ui_resources import MCP_APPS_SDK

        assert "postMessage" in MCP_APPS_SDK
        assert "addEventListener" in MCP_APPS_SDK
        assert "message" in MCP_APPS_SDK

    def test_shared_utils_includes_escape_html(self):
        """Test shared utils includes XSS protection via escapeHtml."""
        from modules.mcp_servers._framework.ui_components import MCP_SHARED_UTILS

        assert "escapeHtml" in MCP_SHARED_UTILS

    def test_base_styles_include_css_variables(self):
        """Test base styles include CSS variables for theming."""
        from modules.mcp_servers._framework.ui_resources import MCP_APPS_BASE_STYLES

        assert "--mcp-" in MCP_APPS_BASE_STYLES
        assert "--mcp-accent" in MCP_APPS_BASE_STYLES
        assert "--mcp-bg-primary" in MCP_APPS_BASE_STYLES
        assert "--mcp-text-primary" in MCP_APPS_BASE_STYLES

    def test_base_styles_include_utility_classes(self):
        """Test base styles include utility classes."""
        from modules.mcp_servers._framework.ui_resources import MCP_APPS_BASE_STYLES

        assert ".mcp-card" in MCP_APPS_BASE_STYLES
        assert ".mcp-button" in MCP_APPS_BASE_STYLES
        assert ".mcp-loading" in MCP_APPS_BASE_STYLES
        assert ".mcp-spinner" in MCP_APPS_BASE_STYLES


class TestIntegrationScenarios:
    """Integration tests for realistic MCP Apps scenarios."""

    @pytest.mark.asyncio
    async def test_search_tool_returns_ui_metadata(self):
        """Test that search server tools return proper UI metadata."""
        from modules.mcp_servers.search.server import SearchServer

        server = SearchServer()
        definitions = server.get_tool_definitions()

        web_search = next((d for d in definitions if d["name"] == "web_search"), None)
        assert web_search is not None
        assert "_meta" in web_search
        assert web_search["_meta"]["ui"]["resourceUri"] == "ui://search/web-results"

    @pytest.mark.asyncio
    async def test_ontology_tool_returns_ui_metadata(self):
        """Test that ontology server tools return proper UI metadata."""
        from modules.mcp_servers.ontology.server import OntologyServer

        server = OntologyServer()
        definitions = server.get_tool_definitions()

        lookup = next((d for d in definitions if d["name"] == "lookup_glossary_term"), None)
        assert lookup is not None
        assert "_meta" in lookup
        assert lookup["_meta"]["ui"]["resourceUri"] == "ui://ontology/glossary-card"

    @pytest.mark.asyncio
    async def test_analytics_tool_returns_ui_metadata(self):
        """Test that analytics server tools return proper UI metadata."""
        from modules.mcp_servers.analytics.server import AnalyticsServer

        server = AnalyticsServer()
        definitions = server.get_tool_definitions()

        platform = next((d for d in definitions if d["name"] == "collect_platform_analytics"), None)
        assert platform is not None
        assert "_meta" in platform
        assert "ui://analytics/" in platform["_meta"]["ui"]["resourceUri"]

    def test_ui_resource_manager_serves_actual_components(self):
        """Test UIResourceManager can serve actual codebase components."""
        from modules.mcp_servers._framework.ui_resources import UIResourceManager

        # Test with actual search server UI
        search_ui_dir = Path(__file__).parent.parent.parent.parent / "modules" / "mcp_servers" / "search" / "ui"

        if search_ui_dir.exists():
            manager = UIResourceManager("search", ui_dir=search_ui_dir)
            resources = manager.list_resources()

            assert len(resources) > 0
            # Should find web-results component
            web_results = next((r for r in resources if "web-results" in r["uri"]), None)
            assert web_results is not None

            # Should be able to read it
            result = manager.read_resource(web_results["uri"])
            assert result is not None
            assert "contents" in result
            html_content = result["contents"][0]["text"]
            assert "Web Search Results" in html_content or "web" in html_content.lower()
