"""
Unit tests for the Simulation MCP Server.

Tests the 5 simulation tools:
- simulation_run: Execute a simulation
- simulation_status: Get status of running simulation
- simulation_list: List available simulations
- simulation_history: Get past simulation results
- health_check: Server health check

Following MCP 2025-11-25 specification for annotations and titles.
"""

import pytest
from unittest.mock import Mock, MagicMock, AsyncMock, patch
from datetime import datetime, timezone
from typing import Dict, Any, List
from enum import Enum


class TestSimulationServerImport:
    """Test that the server can be imported and instantiated."""

    def test_import_server(self):
        """Server module should be importable."""
        from modules.mcp_servers.simulation.server import SimulationServer
        assert SimulationServer is not None

    def test_instantiate_server(self):
        """Server should instantiate without errors."""
        from modules.mcp_servers.simulation.server import SimulationServer
        server = SimulationServer()
        assert server is not None
        assert server.SERVER_NAME == "simulation-mcp-server"
        assert server.SERVER_VERSION == "1.0.0"

    def test_server_description(self):
        """Server should have a description."""
        from modules.mcp_servers.simulation.server import SimulationServer
        server = SimulationServer()
        assert server.SERVER_DESCRIPTION is not None
        assert "simulation" in server.SERVER_DESCRIPTION.lower()


class TestToolRegistration:
    """Test that all 5 tools are properly registered."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    def test_tools_count(self, server):
        """Server should have exactly 5 tools (4 simulation + health_check)."""
        # 4 simulation tools + 1 built-in health_check
        assert len(server._tool_definitions) == 5

    def test_simulation_run_registered(self, server):
        """simulation_run tool should be registered."""
        assert "simulation_run" in server._tool_definitions

    def test_simulation_status_registered(self, server):
        """simulation_status tool should be registered."""
        assert "simulation_status" in server._tool_definitions

    def test_simulation_list_registered(self, server):
        """simulation_list tool should be registered."""
        assert "simulation_list" in server._tool_definitions

    def test_simulation_history_registered(self, server):
        """simulation_history tool should be registered."""
        assert "simulation_history" in server._tool_definitions

    def test_health_check_registered(self, server):
        """health_check tool should be registered."""
        assert "health_check" in server._tool_definitions

    def test_tool_definitions_have_handlers(self, server):
        """Each tool definition should have a callable handler."""
        for name, tool_def in server._tool_definitions.items():
            assert callable(tool_def.handler), f"Tool {name} missing handler"

    def test_tool_definitions_have_descriptions(self, server):
        """All tools should have descriptions."""
        for name, tool_def in server._tool_definitions.items():
            assert tool_def.description, f"Tool {name} missing description"


class TestMCP2025Compliance:
    """Test MCP 2025-11-25 specification compliance."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    def test_tools_have_titles(self, server):
        """Tools should have human-readable titles (MCP 2025-11-25)."""
        tools_with_titles = [
            "simulation_run",
            "simulation_status",
            "simulation_list",
            "simulation_history",
        ]
        for tool_name in tools_with_titles:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool {tool_name} not found"
            assert tool_def.title is not None, f"Tool {tool_name} missing title"

    def test_simulation_run_title(self, server):
        """simulation_run should have 'Run Simulation' title."""
        tool_def = server._tool_definitions.get("simulation_run")
        assert tool_def.title == "Run Simulation"

    def test_simulation_status_title(self, server):
        """simulation_status should have 'Simulation Status' title."""
        tool_def = server._tool_definitions.get("simulation_status")
        assert tool_def.title == "Simulation Status"

    def test_simulation_list_title(self, server):
        """simulation_list should have 'List Simulations' title."""
        tool_def = server._tool_definitions.get("simulation_list")
        assert tool_def.title == "List Simulations"

    def test_simulation_history_title(self, server):
        """simulation_history should have 'Simulation History' title."""
        tool_def = server._tool_definitions.get("simulation_history")
        assert tool_def.title == "Simulation History"

    def test_get_tool_definitions_returns_mcp_format(self, server):
        """get_tool_definitions should return MCP protocol format."""
        definitions = server.get_tool_definitions()
        assert isinstance(definitions, list)
        assert len(definitions) == 5

        for tool in definitions:
            assert "name" in tool
            assert "description" in tool
            assert "inputSchema" in tool


class TestToolAnnotations:
    """Test MCP 2025-11-25 tool annotations."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    def test_simulation_run_has_progress_annotation(self, server):
        """simulation_run should have progress=True annotation (long-running)."""
        tool_def = server._tool_definitions.get("simulation_run")
        assert tool_def is not None
        assert tool_def.annotations is not None
        assert tool_def.annotations.progress is True

    def test_simulation_run_has_long_duration(self, server):
        """simulation_run should have LONG estimated duration."""
        from modules.mcp_servers._framework.annotations import DurationEstimate
        tool_def = server._tool_definitions.get("simulation_run")
        assert tool_def.annotations is not None
        assert tool_def.annotations.estimatedDuration == DurationEstimate.LONG

    def test_read_only_tools_have_annotation(self, server):
        """Read-only tools should have readOnly annotation."""
        read_only_tools = [
            "simulation_status",
            "simulation_list",
            "simulation_history",
        ]
        for tool_name in read_only_tools:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool {tool_name} not found"
            if tool_def.annotations:
                assert tool_def.annotations.readOnly is True, \
                    f"Tool {tool_name} should be marked readOnly"

    def test_read_only_tools_are_cacheable(self, server):
        """Read-only tools should be cacheable."""
        read_only_tools = [
            "simulation_status",
            "simulation_list",
            "simulation_history",
        ]
        for tool_name in read_only_tools:
            tool_def = server._tool_definitions.get(tool_name)
            if tool_def and tool_def.annotations:
                assert tool_def.annotations.cacheable is True, \
                    f"Tool {tool_name} should be cacheable"

    def test_read_only_tools_are_idempotent(self, server):
        """Read-only tools should be idempotent."""
        read_only_tools = [
            "simulation_status",
            "simulation_list",
            "simulation_history",
        ]
        for tool_name in read_only_tools:
            tool_def = server._tool_definitions.get(tool_name)
            if tool_def and tool_def.annotations:
                assert tool_def.annotations.idempotent is True, \
                    f"Tool {tool_name} should be idempotent"


class TestInputValidation:
    """Test input validation for all tools."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    @pytest.mark.asyncio
    async def test_simulation_run_accepts_no_parameters(self, server):
        """simulation_run should run with no parameters (runs all)."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.run_category.return_value = []
            mock_runner.save_results.return_value = "/tmp/results"
            mock_runner.get_simulation_health.return_value = {"status": "healthy"}
            mock_runner_cls.return_value = mock_runner

            with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
                mock_registry.get_categories.return_value = []

                result = await server._simulation_run()

                assert result["status"] in ["success", "degraded"]

    @pytest.mark.asyncio
    async def test_simulation_run_accepts_category(self, server):
        """simulation_run should accept category parameter."""
        tool_def = server._tool_definitions.get("simulation_run")
        assert tool_def is not None

        # Check input schema has category parameter
        schema = tool_def.input_schema
        assert "properties" in schema
        assert "category" in schema["properties"]

    @pytest.mark.asyncio
    async def test_simulation_run_accepts_scenario(self, server):
        """simulation_run should accept scenario parameter."""
        tool_def = server._tool_definitions.get("simulation_run")
        assert tool_def is not None

        schema = tool_def.input_schema
        assert "properties" in schema
        assert "scenario" in schema["properties"]

    @pytest.mark.asyncio
    async def test_simulation_run_accepts_run_all(self, server):
        """simulation_run should accept run_all parameter."""
        tool_def = server._tool_definitions.get("simulation_run")
        assert tool_def is not None

        schema = tool_def.input_schema
        assert "properties" in schema
        assert "run_all" in schema["properties"]

    @pytest.mark.asyncio
    async def test_simulation_run_accepts_save(self, server):
        """simulation_run should accept save parameter."""
        tool_def = server._tool_definitions.get("simulation_run")
        assert tool_def is not None

        schema = tool_def.input_schema
        assert "properties" in schema
        assert "save" in schema["properties"]

    @pytest.mark.asyncio
    async def test_simulation_history_accepts_limit(self, server):
        """simulation_history should accept limit parameter."""
        tool_def = server._tool_definitions.get("simulation_history")
        assert tool_def is not None

        schema = tool_def.input_schema
        assert "properties" in schema
        assert "limit" in schema["properties"]


class TestSimulationRun:
    """Test simulation_run tool."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    @pytest.fixture
    def mock_summary(self):
        """Create a mock simulation summary."""
        summary = Mock()
        summary.scenario = "test_scenario"
        summary.status = Mock(value="passed")
        summary.passed_count = 5
        summary.failed_count = 0
        summary.total = 5
        summary.pass_rate = 100.0
        summary.duration_ms = 1234.56
        return summary

    @pytest.fixture
    def mock_category(self):
        """Create a mock simulation category."""
        cat = Mock()
        cat.value = "federation"
        return cat

    @pytest.mark.asyncio
    async def test_simulation_run_success(self, server, mock_summary, mock_category):
        """simulation_run should execute simulations and return results."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.run_category.return_value = [mock_summary]
            mock_runner.save_results.return_value = "/tmp/results/run_123"
            mock_runner.get_simulation_health.return_value = {"status": "healthy"}
            mock_runner_cls.return_value = mock_runner

            with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
                mock_registry.get_categories.return_value = [mock_category]

                result = await server._simulation_run()

                assert result["status"] == "success"
                assert "results" in result
                assert "summary" in result
                assert "health" in result
                assert "generated_at" in result

    @pytest.mark.asyncio
    async def test_simulation_run_with_category(self, server, mock_summary, mock_category):
        """simulation_run should filter by category."""
        with patch('modules.simulation.base.SimulationCategory') as mock_cat_enum:
            mock_cat_enum.return_value = mock_category

            with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
                mock_runner = Mock()
                mock_runner.run_category.return_value = [mock_summary]
                mock_runner.save_results.return_value = "/tmp/results"
                mock_runner.get_simulation_health.return_value = {"status": "healthy"}
                mock_runner_cls.return_value = mock_runner

                result = await server._simulation_run(category="federation")

                assert result["status"] == "success"
                mock_runner.run_category.assert_called()

    @pytest.mark.asyncio
    async def test_simulation_run_invalid_category(self, server):
        """simulation_run should return error for invalid category."""
        with patch('modules.simulation.base.SimulationCategory') as mock_cat_enum:
            mock_cat_enum.side_effect = ValueError("Unknown category")

            with patch('modules.simulation.runner.SimulationRunner'):
                result = await server._simulation_run(category="invalid_category")

                assert result["status"] == "error"
                assert "Unknown category" in result["error"]
                assert "available_categories" in result

    @pytest.mark.asyncio
    async def test_simulation_run_with_run_all(self, server, mock_summary, mock_category):
        """simulation_run should run all categories when run_all=True."""
        with patch('modules.simulation.base.SimulationCategory') as mock_cat_enum:
            mock_cat_enum.__iter__ = Mock(return_value=iter([mock_category]))

            with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
                mock_runner = Mock()
                mock_runner.run_category.return_value = [mock_summary]
                mock_runner.save_results.return_value = "/tmp/results"
                mock_runner.get_simulation_health.return_value = {"status": "healthy"}
                mock_runner_cls.return_value = mock_runner

                result = await server._simulation_run(run_all=True)

                assert result["status"] in ["success", "degraded"]

    @pytest.mark.asyncio
    async def test_simulation_run_with_scenario_filter(self, server, mock_summary, mock_category):
        """simulation_run should filter by scenario."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.run_category.return_value = [mock_summary]
            mock_runner.save_results.return_value = "/tmp/results"
            mock_runner.get_simulation_health.return_value = {"status": "healthy"}
            mock_runner_cls.return_value = mock_runner

            with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
                mock_registry.get_categories.return_value = [mock_category]

                result = await server._simulation_run(scenario="test_scenario_1,test_scenario_2")

                assert result["status"] == "success"

    @pytest.mark.asyncio
    async def test_simulation_run_without_save(self, server, mock_summary, mock_category):
        """simulation_run should not save results when save=False."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.run_category.return_value = [mock_summary]
            mock_runner.get_simulation_health.return_value = {"status": "healthy"}
            mock_runner_cls.return_value = mock_runner

            with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
                mock_registry.get_categories.return_value = [mock_category]

                result = await server._simulation_run(save=False)

                assert result["status"] == "success"
                assert result["saved_to"] is None
                mock_runner.save_results.assert_not_called()

    @pytest.mark.asyncio
    async def test_simulation_run_returns_summary_stats(self, server, mock_summary, mock_category):
        """simulation_run should return comprehensive summary statistics."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.run_category.return_value = [mock_summary]
            mock_runner.save_results.return_value = "/tmp/results"
            mock_runner.get_simulation_health.return_value = {"status": "healthy"}
            mock_runner_cls.return_value = mock_runner

            with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
                mock_registry.get_categories.return_value = [mock_category]

                result = await server._simulation_run()

                assert "summary" in result
                summary = result["summary"]
                assert "categories_run" in summary
                assert "total_tests" in summary
                assert "passed" in summary
                assert "failed" in summary
                assert "pass_rate" in summary

    @pytest.mark.asyncio
    async def test_simulation_run_handles_exception(self, server):
        """simulation_run should handle exceptions gracefully."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner_cls.side_effect = Exception("Simulation engine error")

            result = await server._simulation_run()

            assert result["status"] == "error"
            assert "Simulation engine error" in result["error"]


class TestSimulationStatus:
    """Test simulation_status tool."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    @pytest.mark.asyncio
    async def test_simulation_status_success(self, server):
        """simulation_status should return health status."""
        mock_health = {
            "status": "healthy",
            "last_run": "2024-01-15T12:00:00Z",
            "pass_rate": 95.0,
            "categories": {
                "federation": "passing",
                "providers": "passing",
            }
        }

        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.get_simulation_health.return_value = mock_health
            mock_runner_cls.return_value = mock_runner

            result = await server._simulation_status()

            assert result["status"] == "success"
            assert "health" in result
            assert result["health"]["status"] == "healthy"

    @pytest.mark.asyncio
    async def test_simulation_status_handles_error(self, server):
        """simulation_status should handle errors gracefully."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.get_simulation_health.side_effect = Exception("Health check failed")
            mock_runner_cls.return_value = mock_runner

            result = await server._simulation_status()

            assert result["status"] == "error"
            assert "Health check failed" in result["error"]

    @pytest.mark.asyncio
    async def test_simulation_status_returns_health_details(self, server):
        """simulation_status should return detailed health information."""
        mock_health = {
            "status": "degraded",
            "last_run": "2024-01-15T12:00:00Z",
            "pass_rate": 75.0,
            "categories": {
                "federation": "passing",
                "providers": "failing",
            },
            "recommendations": ["Fix provider tests"]
        }

        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.get_simulation_health.return_value = mock_health
            mock_runner_cls.return_value = mock_runner

            result = await server._simulation_status()

            assert result["status"] == "success"
            assert result["health"]["status"] == "degraded"


class TestSimulationList:
    """Test simulation_list tool."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    @pytest.mark.asyncio
    async def test_simulation_list_success(self, server):
        """simulation_list should return available simulations."""
        mock_engines = [
            {
                "category": "federation",
                "scenarios": ["discovery", "trust_enforcement", "a2a_protocol"]
            },
            {
                "category": "providers",
                "scenarios": ["failover", "rate_limiting", "circuit_breakers"]
            }
        ]

        with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
            mock_registry.list_engines.return_value = mock_engines

            result = await server._simulation_list()

            assert result["status"] == "success"
            assert "categories" in result
            assert result["total_categories"] == 2
            assert result["total_scenarios"] == 6

    @pytest.mark.asyncio
    async def test_simulation_list_empty(self, server):
        """simulation_list should handle empty results."""
        with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
            mock_registry.list_engines.return_value = []

            result = await server._simulation_list()

            assert result["status"] == "success"
            assert result["categories"] == []
            assert result["total_categories"] == 0
            assert result["total_scenarios"] == 0

    @pytest.mark.asyncio
    async def test_simulation_list_handles_error(self, server):
        """simulation_list should handle errors gracefully."""
        with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
            mock_registry.list_engines.side_effect = Exception("Registry error")

            result = await server._simulation_list()

            assert result["status"] == "error"
            assert "Registry error" in result["error"]


class TestSimulationHistory:
    """Test simulation_history tool."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    @pytest.mark.asyncio
    async def test_simulation_history_success(self, server):
        """simulation_history should return past results."""
        mock_history = [
            {
                "run_id": "run_001",
                "timestamp": "2024-01-15T12:00:00Z",
                "pass_rate": 95.0,
                "categories_run": 5
            },
            {
                "run_id": "run_002",
                "timestamp": "2024-01-14T12:00:00Z",
                "pass_rate": 90.0,
                "categories_run": 5
            }
        ]

        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.get_results_history.return_value = mock_history
            mock_runner_cls.return_value = mock_runner

            result = await server._simulation_history()

            assert result["status"] == "success"
            assert "history" in result
            assert result["count"] == 2

    @pytest.mark.asyncio
    async def test_simulation_history_with_limit(self, server):
        """simulation_history should respect limit parameter."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.get_results_history.return_value = []
            mock_runner_cls.return_value = mock_runner

            await server._simulation_history(limit=5)

            mock_runner.get_results_history.assert_called_once_with(limit=5)

    @pytest.mark.asyncio
    async def test_simulation_history_default_limit(self, server):
        """simulation_history should use default limit of 10."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.get_results_history.return_value = []
            mock_runner_cls.return_value = mock_runner

            await server._simulation_history()

            mock_runner.get_results_history.assert_called_once_with(limit=10)

    @pytest.mark.asyncio
    async def test_simulation_history_empty(self, server):
        """simulation_history should handle empty results."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.get_results_history.return_value = []
            mock_runner_cls.return_value = mock_runner

            result = await server._simulation_history()

            assert result["status"] == "success"
            assert result["history"] == []
            assert result["count"] == 0

    @pytest.mark.asyncio
    async def test_simulation_history_handles_error(self, server):
        """simulation_history should handle errors gracefully."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.get_results_history.side_effect = Exception("History retrieval failed")
            mock_runner_cls.return_value = mock_runner

            result = await server._simulation_history()

            assert result["status"] == "error"
            assert "History retrieval failed" in result["error"]


class TestHealthCheck:
    """Test health_check tool."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    @pytest.mark.asyncio
    async def test_health_check_returns_healthy(self, server):
        """health_check should return healthy status."""
        result = await server.call_tool("health_check")

        assert result["status"] == "healthy"
        assert result["service"] == "simulation-mcp-server"
        assert "version" in result
        assert "timestamp" in result
        assert "tools_count" in result
        assert result["tools_count"] == 5


class TestCallToolDispatcher:
    """Test the call_tool dispatcher."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    @pytest.mark.asyncio
    async def test_call_tool_unknown_tool(self, server):
        """call_tool should return error for unknown tool."""
        result = await server.call_tool("nonexistent_tool")

        assert result["status"] == "error"
        assert "Unknown tool" in result["error"]
        assert "available_tools" in result

    @pytest.mark.asyncio
    async def test_call_tool_dispatches_simulation_run(self, server):
        """call_tool should dispatch to simulation_run."""
        # Mock at the source module level since imports happen inside function
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.run_category.return_value = []
            mock_runner.save_results.return_value = "/tmp/results"
            mock_runner.get_simulation_health.return_value = {"status": "healthy"}
            mock_runner_cls.return_value = mock_runner

            with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
                mock_registry.get_categories.return_value = []

                result = await server.call_tool("simulation_run", category="federation")

                assert result["status"] in ["success", "degraded"]

    @pytest.mark.asyncio
    async def test_call_tool_dispatches_simulation_status(self, server):
        """call_tool should dispatch to simulation_status."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.get_simulation_health.return_value = {"status": "healthy"}
            mock_runner_cls.return_value = mock_runner

            result = await server.call_tool("simulation_status")

            assert result["status"] == "success"
            assert "health" in result

    @pytest.mark.asyncio
    async def test_call_tool_dispatches_simulation_list(self, server):
        """call_tool should dispatch to simulation_list."""
        with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
            mock_registry.list_engines.return_value = []

            result = await server.call_tool("simulation_list")

            assert result["status"] == "success"
            assert "categories" in result

    @pytest.mark.asyncio
    async def test_call_tool_dispatches_simulation_history(self, server):
        """call_tool should dispatch to simulation_history."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.get_results_history.return_value = []
            mock_runner_cls.return_value = mock_runner

            result = await server.call_tool("simulation_history", limit=5)

            assert result["status"] == "success"
            assert "history" in result

    @pytest.mark.asyncio
    async def test_call_tool_health_check(self, server):
        """call_tool should dispatch health_check correctly."""
        result = await server.call_tool("health_check")

        assert result["status"] == "healthy"
        assert result["service"] == "simulation-mcp-server"


class TestErrorHandling:
    """Test error handling in tool execution."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    @pytest.mark.asyncio
    async def test_simulation_run_handles_import_error(self, server):
        """simulation_run should handle import errors."""
        with patch.dict('sys.modules', {'modules.simulation.base': None}):
            with patch('builtins.__import__', side_effect=ImportError("Module not found")):
                # The actual implementation catches exceptions
                result = await server._simulation_run()
                # Should return error status
                assert "error" in result or result["status"] == "error"

    @pytest.mark.asyncio
    async def test_simulation_status_handles_runner_error(self, server):
        """simulation_status should handle runner initialization errors."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner_cls.side_effect = Exception("Runner initialization failed")

            result = await server._simulation_status()

            assert result["status"] == "error"

    @pytest.mark.asyncio
    async def test_simulation_list_handles_registry_error(self, server):
        """simulation_list should handle registry errors."""
        with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
            mock_registry.list_engines.side_effect = Exception("Registry unavailable")

            result = await server._simulation_list()

            assert result["status"] == "error"

    @pytest.mark.asyncio
    async def test_simulation_history_handles_file_error(self, server):
        """simulation_history should handle file system errors."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.get_results_history.side_effect = IOError("File not found")
            mock_runner_cls.return_value = mock_runner

            result = await server._simulation_history()

            assert result["status"] == "error"


class TestSimulationRunResults:
    """Test simulation_run result formatting."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    @pytest.fixture
    def mock_summaries(self):
        """Create multiple mock simulation summaries."""
        summary1 = Mock()
        summary1.scenario = "scenario_a"
        summary1.status = Mock(value="passed")
        summary1.passed_count = 10
        summary1.failed_count = 0
        summary1.total = 10
        summary1.pass_rate = 100.0
        summary1.duration_ms = 500.0

        summary2 = Mock()
        summary2.scenario = "scenario_b"
        summary2.status = Mock(value="failed")
        summary2.passed_count = 7
        summary2.failed_count = 3
        summary2.total = 10
        summary2.pass_rate = 70.0
        summary2.duration_ms = 750.0

        return [summary1, summary2]

    @pytest.fixture
    def mock_category(self):
        """Create a mock category."""
        cat = Mock()
        cat.value = "test_category"
        return cat

    @pytest.mark.asyncio
    async def test_results_include_per_scenario_data(self, server, mock_summaries, mock_category):
        """simulation_run results should include per-scenario data."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.run_category.return_value = mock_summaries
            mock_runner.save_results.return_value = "/tmp/results"
            mock_runner.get_simulation_health.return_value = {"status": "healthy"}
            mock_runner_cls.return_value = mock_runner

            with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
                mock_registry.get_categories.return_value = [mock_category]

                result = await server._simulation_run()

                assert "results" in result
                assert mock_category.value in result["results"]
                scenarios = result["results"][mock_category.value]
                assert len(scenarios) == 2

                # Verify scenario data structure
                scenario_a = scenarios[0]
                assert "scenario" in scenario_a
                assert "status" in scenario_a
                assert "passed" in scenario_a
                assert "failed" in scenario_a
                assert "total" in scenario_a
                assert "pass_rate" in scenario_a
                assert "duration_ms" in scenario_a

    @pytest.mark.asyncio
    async def test_results_aggregate_totals(self, server, mock_summaries, mock_category):
        """simulation_run should aggregate totals correctly."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.run_category.return_value = mock_summaries
            mock_runner.save_results.return_value = "/tmp/results"
            mock_runner.get_simulation_health.return_value = {"status": "healthy"}
            mock_runner_cls.return_value = mock_runner

            with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
                mock_registry.get_categories.return_value = [mock_category]

                result = await server._simulation_run()

                summary = result["summary"]
                assert summary["total_tests"] == 20
                assert summary["passed"] == 17
                assert summary["failed"] == 3
                assert summary["pass_rate"] == 85.0

    @pytest.mark.asyncio
    async def test_degraded_status_on_low_pass_rate(self, server, mock_summaries, mock_category):
        """simulation_run should return degraded status based on health."""
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.run_category.return_value = mock_summaries
            mock_runner.save_results.return_value = "/tmp/results"
            mock_runner.get_simulation_health.return_value = {"status": "degraded"}
            mock_runner_cls.return_value = mock_runner

            with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
                mock_registry.get_categories.return_value = [mock_category]

                result = await server._simulation_run()

                assert result["status"] == "degraded"


class TestModuleImports:
    """Test that optional simulation module imports are handled."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    @pytest.mark.asyncio
    async def test_handles_missing_workflow_module(self, server):
        """simulation_run should handle missing workflow module."""
        # The server implementation tries to import optional modules
        # and catches ImportError - this test verifies that behavior
        with patch('modules.simulation.runner.SimulationRunner') as mock_runner_cls:
            mock_runner = Mock()
            mock_runner.run_category.return_value = []
            mock_runner.save_results.return_value = None
            mock_runner.get_simulation_health.return_value = {"status": "healthy"}
            mock_runner_cls.return_value = mock_runner

            with patch('modules.simulation.base.SimulationRegistry') as mock_registry:
                mock_registry.get_categories.return_value = []

                # Should not raise even if optional modules are missing
                result = await server._simulation_run()

                assert result["status"] == "success"


class TestInputSchemas:
    """Test that input schemas are properly defined."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    def test_simulation_run_schema_valid(self, server):
        """simulation_run should have a valid input schema."""
        tool_def = server._tool_definitions.get("simulation_run")
        assert tool_def is not None

        schema = tool_def.input_schema
        assert schema["type"] == "object"
        assert "properties" in schema

    def test_simulation_status_schema_valid(self, server):
        """simulation_status should have a valid input schema."""
        tool_def = server._tool_definitions.get("simulation_status")
        assert tool_def is not None

        schema = tool_def.input_schema
        assert schema["type"] == "object"

    def test_simulation_list_schema_valid(self, server):
        """simulation_list should have a valid input schema."""
        tool_def = server._tool_definitions.get("simulation_list")
        assert tool_def is not None

        schema = tool_def.input_schema
        assert schema["type"] == "object"

    def test_simulation_history_schema_valid(self, server):
        """simulation_history should have a valid input schema."""
        tool_def = server._tool_definitions.get("simulation_history")
        assert tool_def is not None

        schema = tool_def.input_schema
        assert schema["type"] == "object"
        assert "properties" in schema
        assert "limit" in schema["properties"]


class TestLongRunningAnnotations:
    """Test that long-running tools have appropriate annotations."""

    @pytest.fixture
    def server(self):
        """Create a SimulationServer instance."""
        from modules.mcp_servers.simulation.server import SimulationServer
        return SimulationServer()

    def test_simulation_run_has_progress_true(self, server):
        """simulation_run should have progress=True for long-running execution."""
        tool_def = server._tool_definitions.get("simulation_run")
        assert tool_def is not None
        assert tool_def.annotations is not None
        assert tool_def.annotations.progress is True

    def test_simulation_run_has_estimated_duration(self, server):
        """simulation_run should have estimated duration annotation."""
        from modules.mcp_servers._framework.annotations import DurationEstimate

        tool_def = server._tool_definitions.get("simulation_run")
        assert tool_def is not None
        assert tool_def.annotations is not None
        assert tool_def.annotations.estimatedDuration == DurationEstimate.LONG

    def test_quick_tools_have_fast_duration(self, server):
        """Quick tools should have FAST or default duration."""
        from modules.mcp_servers._framework.annotations import DurationEstimate

        quick_tools = ["simulation_status", "simulation_list", "simulation_history"]
        for tool_name in quick_tools:
            tool_def = server._tool_definitions.get(tool_name)
            if tool_def and tool_def.annotations:
                # Either FAST or not explicitly set (which defaults to FAST)
                assert tool_def.annotations.estimatedDuration in [
                    DurationEstimate.FAST,
                    DurationEstimate.INSTANT,
                    DurationEstimate.MODERATE
                ] or tool_def.annotations.estimatedDuration == DurationEstimate.FAST
