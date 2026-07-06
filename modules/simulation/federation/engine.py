"""
Federation Simulation Engine

Wraps the existing federation testing framework to integrate
with the unified simulation architecture.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from modules.simulation.base import (
    SimulationCategory,
    SimulationEngine,
    SimulationResult,
    SimulationStatus,
    SimulationSummary,
    register_engine,
)

logger = logging.getLogger(__name__)

# Import existing federation testing components
from modules.federation.testing.generator import GeneratorConfig, SyntheticGenerator
from modules.federation.testing.harness import FederationTestHarness, TestStatus


@register_engine
class FederationSimulationEngine(SimulationEngine):
    """
    Federation simulation engine.

    Uses the existing federation testing framework but integrates
    with the unified simulation architecture.
    """

    SCENARIOS = [
        "basic",
        "multi_env",
        "degraded",
        "isolated",
        "mixed_protocols",
    ]

    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.FEDERATION

    @property
    def name(self) -> str:
        return "Federation Simulation"

    @property
    def description(self) -> str:
        return (
            "Tests cross-instance federation: A2A discovery, multi-env linking, "
            "trust enforcement, and resilience to unhealthy peers."
        )

    def get_scenarios(self) -> List[str]:
        return self.SCENARIOS

    def run_scenario(self, scenario: str) -> SimulationSummary:
        """Run a federation scenario using the existing harness."""
        started_at = datetime.now(timezone.utc)

        # Configure generator
        seed = self.config.get("seed")
        generator_config = GeneratorConfig(seed=seed)
        harness = FederationTestHarness(
            generator_config=generator_config,
            verbose=self.config.get("verbose", False),
        )

        # Run scenario
        logger.info(f"Running federation scenario: {scenario}")

        if scenario == "custom":
            instances = self.config.get("instances", 5)
            harness_result = harness.run_custom_network(
                num_instances=instances,
                seed=seed,
            )
        else:
            harness_result = harness.run_scenario(scenario)

        # Convert results to unified format
        results = []
        for test in harness_result.tests:
            results.append(SimulationResult(
                name=test.name,
                category=self.category,
                status=self._convert_status(test.status),
                duration_ms=test.duration_ms,
                message=test.message,
                details=test.details,
                error=test.error,
            ))

        return self._create_summary(
            scenario=scenario,
            results=results,
            started_at=started_at,
            config={
                "seed": seed,
                "network_instances": harness_result.network_summary.get("instance_count", 0),
                "network_agents": harness_result.network_summary.get("total_agents", 0),
            },
        )

    def _convert_status(self, test_status: TestStatus) -> SimulationStatus:
        """Convert harness TestStatus to SimulationStatus."""
        mapping = {
            TestStatus.PASSED: SimulationStatus.PASSED,
            TestStatus.FAILED: SimulationStatus.FAILED,
            TestStatus.ERROR: SimulationStatus.ERROR,
            TestStatus.SKIPPED: SimulationStatus.SKIPPED,
            TestStatus.PENDING: SimulationStatus.PENDING,
            TestStatus.RUNNING: SimulationStatus.RUNNING,
        }
        return mapping.get(test_status, SimulationStatus.ERROR)
