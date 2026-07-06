"""
MCP Reliability Simulation Engine

Tests MCP server behavior:
- Server startup/shutdown
- Tool discovery under load
- Timeout handling
- Connection pool management
"""

from modules.simulation.mcp.engine import MCPSimulationEngine

__all__ = ["MCPSimulationEngine"]
