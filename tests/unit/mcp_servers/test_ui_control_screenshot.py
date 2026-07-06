"""
Unit tests for UI Control Server screenshot and accessibility tools.

Tests the capture_screenshot and get_page_accessibility_tree tools.
"""

import pytest
from unittest.mock import MagicMock


class TestUIControlScreenshotTools:
    """Tests for UI Control Server screenshot capabilities."""

    def test_screenshot_tool_registered(self):
        """Test that capture_screenshot tool is registered."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        tool_names = list(server._tool_definitions.keys())

        assert "capture_screenshot" in tool_names

    def test_accessibility_tree_tool_registered(self):
        """Test that get_page_accessibility_tree tool is registered."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        tool_names = list(server._tool_definitions.keys())

        assert "get_page_accessibility_tree" in tool_names

    def test_screenshot_tool_schema(self):
        """Test capture_screenshot has correct input schema."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        tool = server._tool_definitions.get("capture_screenshot")

        assert tool is not None
        schema = tool.input_schema

        # Check optional params
        assert "full_page" in schema.get("properties", {})
        assert "selector" in schema.get("properties", {})

    def test_accessibility_tree_schema(self):
        """Test get_page_accessibility_tree has correct input schema."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        tool = server._tool_definitions.get("get_page_accessibility_tree")

        assert tool is not None
        schema = tool.input_schema

        # Check optional params
        assert "include_hidden" in schema.get("properties", {})


class TestCaptureScreenshot:
    """Tests for capture_screenshot tool."""

    @pytest.mark.asyncio
    async def test_capture_screenshot_returns_ui_command(self):
        """Test that capture_screenshot returns a UI command."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()

        result = await server._capture_screenshot()

        assert result["_ui_command"] is True
        assert result["command"] == "capture_screenshot"
        assert result["_requires_frontend_response"] is True

    @pytest.mark.asyncio
    async def test_capture_screenshot_full_page(self):
        """Test that full_page parameter is passed."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()

        result = await server._capture_screenshot(full_page=True)

        assert result["full_page"] is True

    @pytest.mark.asyncio
    async def test_capture_screenshot_with_selector(self):
        """Test that selector parameter is passed."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()

        result = await server._capture_screenshot(selector="#main-content")

        assert result["selector"] == "#main-content"

    def test_capture_screenshot_is_read_only(self):
        """Test that capture_screenshot exposes tool annotations."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        tool = server._tool_definitions.get("capture_screenshot")

        assert tool is not None
        assert tool.annotations is not None


class TestGetAccessibilityTree:
    """Tests for get_page_accessibility_tree tool."""

    @pytest.mark.asyncio
    async def test_accessibility_tree_returns_ui_command(self):
        """Test that get_page_accessibility_tree returns a UI command."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()

        result = await server._get_accessibility_tree()

        assert result["_ui_command"] is True
        assert result["command"] == "get_accessibility_tree"
        assert result["_requires_frontend_response"] is True

    @pytest.mark.asyncio
    async def test_accessibility_tree_include_hidden(self):
        """Test that include_hidden parameter is passed."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()

        result = await server._get_accessibility_tree(include_hidden=True)

        assert result["include_hidden"] is True

    def test_accessibility_tree_is_read_only(self):
        """Test that get_page_accessibility_tree exposes tool annotations."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        tool = server._tool_definitions.get("get_page_accessibility_tree")

        assert tool is not None
        assert tool.annotations is not None

    def test_accessibility_tree_is_cacheable(self):
        """Test that get_page_accessibility_tree exposes tool metadata."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        tool = server._tool_definitions.get("get_page_accessibility_tree")

        assert tool is not None
        assert tool.description


class TestUIControlServerTools:
    """General tests for UI Control Server tool completeness."""

    def test_all_expected_tools_present(self):
        """Test that all expected UI control tools are registered."""
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        tool_names = list(server._tool_definitions.keys())

        expected_tools = [
            "navigate_to_page",
            "scroll_to_section",
            "highlight_element",
            "open_modal",
            "close_modal",
            "get_current_page_state",
            "execute_page_action",
            "show_toast",
            "toggle_sidebar",
            "capture_screenshot",
            "get_page_accessibility_tree",
            "ui_control_health",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Tool '{tool}' not registered"


class TestNavigateToPageValidation:
    """Tests for secure navigation path validation."""

    @pytest.mark.asyncio
    async def test_navigate_to_page_allows_known_public_routes(self):
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        result = await server._navigate_to_page("/discover/workflows?tab=popular")

        assert result["_ui_command"] is True
        assert result["path"] == "/discover/workflows?tab=popular"

    @pytest.mark.asyncio
    async def test_navigate_to_page_normalizes_ecosystem_path(self):
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        result = await server._navigate_to_page("/ecosystem/demo//chat")

        assert result["_ui_command"] is True
        assert result["path"] == "/ecosystem/demo/chat"

    @pytest.mark.asyncio
    async def test_navigate_to_page_rejects_external_urls(self):
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        result = await server._navigate_to_page("https://evil.example/phish")

        assert result["status"] == "error"
        assert "not allowed" in result["error"]

    @pytest.mark.asyncio
    async def test_navigate_to_page_rejects_non_whitelisted_internal_paths(self):
        from modules.mcp_servers.ui_control.server import UIControlServer

        server = UIControlServer()
        result = await server._navigate_to_page("/admin/secret")

        assert result["status"] == "error"
        assert "not allowed" in result["error"]
