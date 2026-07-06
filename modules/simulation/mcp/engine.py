"""
MCP Reliability Simulation Engine

Tests MCP server reliability and tool discovery.
"""

import logging
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List

from modules.simulation.base import (
    SimulationCategory,
    SimulationEngine,
    SimulationResult,
    register_engine,
)

logger = logging.getLogger(__name__)


class ServerState(Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    ERROR = "error"


@dataclass
class SimulatedMCPServer:
    name: str
    tools: List[str]
    state: ServerState = ServerState.STOPPED
    startup_time_ms: int = 500
    error_rate: float = 0.0
    timeout_rate: float = 0.0
    request_count: int = 0

    def start(self) -> bool:
        if self.state != ServerState.STOPPED:
            return False
        self.state = ServerState.STARTING
        time.sleep(self.startup_time_ms / 1000.0)
        if random.random() < self.error_rate:
            self.state = ServerState.ERROR
            return False
        self.state = ServerState.RUNNING
        return True

    def stop(self):
        self.state = ServerState.STOPPING
        time.sleep(0.1)
        self.state = ServerState.STOPPED

    def discover_tools(self) -> Dict[str, Any]:
        self.request_count += 1
        if self.state != ServerState.RUNNING:
            return {"success": False, "error": "server_not_running"}
        if random.random() < self.timeout_rate:
            return {"success": False, "error": "timeout"}
        if random.random() < self.error_rate:
            return {"success": False, "error": "discovery_failed"}
        return {"success": True, "tools": self.tools}

    def execute_tool(self, tool_name: str, params: Dict) -> Dict[str, Any]:
        self.request_count += 1
        if self.state != ServerState.RUNNING:
            return {"success": False, "error": "server_not_running"}
        if tool_name not in self.tools:
            return {"success": False, "error": "tool_not_found"}
        if random.random() < self.timeout_rate:
            return {"success": False, "error": "timeout"}
        return {"success": True, "result": f"Executed {tool_name}"}


@register_engine
class MCPSimulationEngine(SimulationEngine):
    """MCP reliability simulation engine."""

    SCENARIOS = ["basic_lifecycle", "discovery_under_load", "timeout_handling", "server_restart"]

    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.MCP

    @property
    def name(self) -> str:
        return "MCP Reliability"

    @property
    def description(self) -> str:
        return "Tests MCP server lifecycle, tool discovery, and timeout handling."

    def get_scenarios(self) -> List[str]:
        return self.SCENARIOS

    def run_scenario(self, scenario: str) -> Any:
        started_at = datetime.now(timezone.utc)
        results = []

        if scenario == "basic_lifecycle":
            results = self._test_basic_lifecycle()
        elif scenario == "discovery_under_load":
            results = self._test_discovery_under_load()
        elif scenario == "timeout_handling":
            results = self._test_timeout_handling()
        elif scenario == "server_restart":
            results = self._test_server_restart()

        return self._create_summary(scenario, results, started_at)

    def _test_basic_lifecycle(self) -> List[SimulationResult]:
        results = []
        server = SimulatedMCPServer("test-server", ["tool_a", "tool_b"])

        def test_start():
            success = server.start()
            return (success, f"Server started: {server.state.value}", {"state": server.state.value})

        results.append(self._run_test("server_start", test_start))

        def test_discover():
            resp = server.discover_tools()
            return (resp["success"], f"Discovered {len(resp.get('tools', []))} tools", resp)

        results.append(self._run_test("tool_discovery", test_discover))

        def test_execute():
            resp = server.execute_tool("tool_a", {})
            return (resp["success"], "Tool execution succeeded", resp)

        results.append(self._run_test("tool_execution", test_execute))

        def test_stop():
            server.stop()
            return (server.state == ServerState.STOPPED, "Server stopped", {"state": server.state.value})

        results.append(self._run_test("server_stop", test_stop))
        return results

    def _test_discovery_under_load(self) -> List[SimulationResult]:
        results = []
        server = SimulatedMCPServer("load-server", ["t1", "t2", "t3"], error_rate=0.05)
        server.start()

        def test_many_discoveries():
            successes = 0
            for _ in range(100):
                if server.discover_tools()["success"]:
                    successes += 1
            success_rate = successes / 100
            return (success_rate > 0.9, f"Discovery success rate: {success_rate:.0%}", {"success_rate": success_rate})

        results.append(self._run_test("discovery_load_test", test_many_discoveries))
        return results

    def _test_timeout_handling(self) -> List[SimulationResult]:
        results = []
        server = SimulatedMCPServer("timeout-server", ["tool"], timeout_rate=0.3)
        server.start()

        def test_timeout_detection():
            timeouts = 0
            for _ in range(20):
                resp = server.discover_tools()
                if resp.get("error") == "timeout":
                    timeouts += 1
            return (timeouts > 0, f"Detected {timeouts} timeouts", {"timeout_count": timeouts})

        results.append(self._run_test("timeout_detection", test_timeout_detection))
        return results

    def _test_server_restart(self) -> List[SimulationResult]:
        results = []
        server = SimulatedMCPServer("restart-server", ["tool"])

        def test_restart_cycle():
            server.start()
            assert server.state == ServerState.RUNNING
            server.stop()
            assert server.state == ServerState.STOPPED
            server.start()
            return (server.state == ServerState.RUNNING, "Server restart succeeded", {})

        results.append(self._run_test("restart_cycle", test_restart_cycle))
        return results
