"""
Federation Testing Framework

Simulation and testing tools for validating federation capabilities:
- Mock remote instances with varied configurations
- Synthetic ecosystem and agent generation
- End-to-end scenario testing
- Integration validation for multi-environment setups

Usage:
    python -m modules.federation.testing run --scenarios all
    python -m modules.federation.testing run --scenarios a2a_discovery,agent_migration
    python -m modules.federation.testing generate --instances 5 --agents-per 10
"""

from modules.federation.testing.simulator import (
    SimulatedInstance,
    InstanceConfig,
    SimulationNetwork,
)
from modules.federation.testing.generator import (
    SyntheticGenerator,
    GeneratorConfig,
)
from modules.federation.testing.harness import (
    FederationTestHarness,
    TestResult,
    ScenarioResult,
)

__all__ = [
    "SimulatedInstance",
    "InstanceConfig",
    "SimulationNetwork",
    "SyntheticGenerator",
    "GeneratorConfig",
    "FederationTestHarness",
    "TestResult",
    "ScenarioResult",
]
