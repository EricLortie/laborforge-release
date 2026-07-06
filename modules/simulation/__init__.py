"""
LaborForge Simulation Framework

Comprehensive simulation and testing infrastructure for validating
platform behavior across various scenarios and failure modes.

Categories:
- federation: Cross-instance discovery, multi-env linking, trust
- providers: LLM failover, rate limits, quota exhaustion
- degradation: Cascade behavior, auto-recovery, circuit breakers
- isolation: Multi-tenant boundaries, permission enforcement
- mcp: Server reliability, tool discovery, timeout handling
- infrastructure: Redis, database, Celery failure scenarios

Usage:
    # Run all simulations
    python -m modules.simulation run --all

    # Run specific category
    python -m modules.simulation run --category federation

    # List available simulations
    python -m modules.simulation list

    # Get simulation health status
    python -m modules.simulation status
"""

from modules.simulation.base import (
    SimulationCategory,
    SimulationResult,
    SimulationSummary,
    SimulationEngine,
    SimulationRegistry,
)
from modules.simulation.runner import SimulationRunner

__all__ = [
    "SimulationCategory",
    "SimulationResult",
    "SimulationSummary",
    "SimulationEngine",
    "SimulationRegistry",
    "SimulationRunner",
]
