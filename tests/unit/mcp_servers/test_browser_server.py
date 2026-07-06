"""
Unit tests for the Browser MCP Server.

Tests the unified browser automation interface that routes to
Playwright (local) or Browserbase (cloud) based on configuration.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch


class TestBrowserServerInit:
    """Tests for BrowserServer initialization."""

    def test_server_initialization(self):
        """Test that server initializes correctly."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()

        assert server.SERVER_NAME == "browser-mcp-server"
        assert server.SERVER_VERSION == "1.0.0"
        assert len(server._tool_definitions) > 0

    def test_server_tools_registered(self):
        """Test that all expected tools are registered."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()
        tool_names = list(server._tool_definitions.keys())

        expected_tools = [
            "browse_url",
            "browser_click",
            "browser_fill",
            "browser_screenshot",
            "browser_get_content",
            "browser_execute_task",
            "browser_extract_data",
            "health_check",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Tool '{tool}' not registered"

    def test_browse_url_schema(self):
        """Test that browse_url has correct input schema."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()
        browse_tool = server._tool_definitions.get("browse_url")

        assert browse_tool is not None
        schema = browse_tool.input_schema

        # Check required params
        assert "url" in schema.get("properties", {})

        # Check optional params exist
        assert "wait_for" in schema.get("properties", {})
        assert "get_screenshot" in schema.get("properties", {})
        assert "prefer_cloud" in schema.get("properties", {})


class TestBrowserBackendSelection:
    """Tests for backend selection logic."""

    def test_backend_enum_values(self):
        """Test BrowserBackend enum has expected values."""
        from modules.mcp_servers.browser.server import BrowserBackend

        assert BrowserBackend.PLAYWRIGHT.value == "playwright"
        assert BrowserBackend.BROWSERBASE.value == "browserbase"
        assert BrowserBackend.AUTO.value == "auto"

    @patch("modules.mcp_servers.browser.server.CascadingConfigManager")
    def test_get_backend_defaults_to_playwright(self, mock_config_manager):
        """Test that backend defaults to Playwright when no Browserbase keys."""
        from modules.mcp_servers.browser.server import BrowserServer, BrowserBackend

        mock_instance = MagicMock()
        mock_instance.get_secrets_for_ecosystem.return_value = {}
        mock_config_manager.return_value = mock_instance

        server = BrowserServer()
        backend = server._get_backend(ecosystem_id=1)

        assert backend == BrowserBackend.PLAYWRIGHT

    @patch("modules.mcp_servers.browser.server.CascadingConfigManager")
    def test_get_backend_uses_browserbase_when_configured(self, mock_config_manager):
        """Test that backend uses Browserbase when keys are configured."""
        from modules.mcp_servers.browser.server import BrowserServer, BrowserBackend

        mock_instance = MagicMock()
        mock_instance.get_secrets_for_ecosystem.return_value = {
            "BROWSERBASE_API_KEY": "test-key",
            "BROWSERBASE_PROJECT_ID": "test-project",
        }
        mock_config_manager.return_value = mock_instance

        server = BrowserServer()
        backend = server._get_backend(ecosystem_id=1, prefer_cloud=True)

        assert backend == BrowserBackend.BROWSERBASE

    @patch("modules.mcp_servers.browser.server.CascadingConfigManager")
    def test_get_backend_requires_cloud_features(self, mock_config_manager):
        """Test that cloud features trigger Browserbase selection."""
        from modules.mcp_servers.browser.server import BrowserServer, BrowserBackend

        mock_instance = MagicMock()
        mock_instance.get_secrets_for_ecosystem.return_value = {
            "BROWSERBASE_API_KEY": "test-key",
            "BROWSERBASE_PROJECT_ID": "test-project",
        }
        mock_config_manager.return_value = mock_instance

        server = BrowserServer()
        backend = server._get_backend(
            ecosystem_id=1,
            require_cloud_features=["anti_detect", "captcha"]
        )

        assert backend == BrowserBackend.BROWSERBASE


class TestBrowseUrlValidation:
    """Tests for browse_url input validation."""

    @pytest.mark.asyncio
    async def test_browse_url_requires_url(self):
        """Test browse_url returns error when no URL provided."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()

        result = await server.browse_url(
            url="",
            ecosystem_id=1,
        )

        assert result["status"] == "error"
        assert "URL is required" in result["error"]

    @pytest.mark.asyncio
    async def test_browse_url_requires_ecosystem(self):
        """Test browse_url returns error when no ecosystem_id."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()

        result = await server.browse_url(
            url="https://example.com",
            ecosystem_id=None,
        )

        assert result["status"] == "error"
        assert "ecosystem_id is required" in result["error"]


class TestBrowserClickValidation:
    """Tests for browser_click input validation."""

    @pytest.mark.asyncio
    async def test_browser_click_requires_selector(self):
        """Test browser_click returns error when no selector provided."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()

        result = await server.browser_click(
            selector="",
            ecosystem_id=1,
        )

        assert result["status"] == "error"
        assert "Selector is required" in result["error"]

    @pytest.mark.asyncio
    async def test_browser_click_requires_ecosystem(self):
        """Test browser_click returns error when no ecosystem_id."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()

        result = await server.browser_click(
            selector="#submit-button",
            ecosystem_id=None,
        )

        assert result["status"] == "error"
        assert "ecosystem_id is required" in result["error"]


class TestBrowserFillValidation:
    """Tests for browser_fill input validation."""

    @pytest.mark.asyncio
    async def test_browser_fill_requires_selector_and_value(self):
        """Test browser_fill returns error when missing selector or value."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()

        result = await server.browser_fill(
            selector="",
            value="test",
            ecosystem_id=1,
        )

        assert result["status"] == "error"
        assert "Selector and value are required" in result["error"]


class TestBrowserScreenshot:
    """Tests for browser_screenshot tool."""

    @pytest.mark.asyncio
    async def test_browser_screenshot_requires_ecosystem(self):
        """Test browser_screenshot returns error when no ecosystem_id."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()

        result = await server.browser_screenshot(
            ecosystem_id=None,
        )

        assert result["status"] == "error"
        assert "ecosystem_id is required" in result["error"]


class TestBrowserExecuteTask:
    """Tests for browser_execute_task tool (natural language tasks)."""

    @pytest.mark.asyncio
    async def test_execute_task_requires_task(self):
        """Test browser_execute_task returns error when no task provided."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()

        result = await server.browser_execute_task(
            task="",
            ecosystem_id=1,
        )

        assert result["status"] == "error"
        assert "Task description is required" in result["error"]

    @pytest.mark.asyncio
    async def test_execute_task_requires_ecosystem(self):
        """Test browser_execute_task returns error when no ecosystem_id."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()

        result = await server.browser_execute_task(
            task="Click the login button",
            ecosystem_id=None,
        )

        assert result["status"] == "error"
        assert "ecosystem_id is required" in result["error"]


class TestBrowserExtractData:
    """Tests for browser_extract_data tool."""

    @pytest.mark.asyncio
    async def test_extract_data_requires_instruction(self):
        """Test browser_extract_data returns error when no instruction."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()

        result = await server.browser_extract_data(
            instruction="",
            ecosystem_id=1,
        )

        assert result["status"] == "error"
        assert "Extraction instruction is required" in result["error"]


class TestToolActionCosts:
    """Tests for tool action cost assignments."""

    def test_browse_url_read_only(self):
        """Test that browse_url is marked read_only."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()
        browse_tool = server._tool_definitions.get("browse_url")

        assert browse_tool is not None
        assert browse_tool.read_only is True

    def test_browser_click_not_read_only(self):
        """Test that browser_click is NOT read_only (modifies state)."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()
        click_tool = server._tool_definitions.get("browser_click")

        assert click_tool is not None
        assert click_tool.read_only is False

    def test_browser_screenshot_read_only(self):
        """Test that browser_screenshot is read_only."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()
        screenshot_tool = server._tool_definitions.get("browser_screenshot")

        assert screenshot_tool is not None
        assert screenshot_tool.read_only is True


class TestHealthCheck:
    """Tests for health_check tool."""

    @pytest.mark.asyncio
    async def test_health_check_basic(self):
        """Test basic health check."""
        from modules.mcp_servers.browser.server import BrowserServer

        server = BrowserServer()

        result = await server._health_check()

        assert result["status"] == "healthy"
        assert result["service"] == "browser-mcp-server"
        assert "tools_count" in result
