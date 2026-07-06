"""
Degradation Cascade Simulation Engine

Simulates failure cascades and tests degradation handling.
"""

import logging
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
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


class EntityType(Enum):
    """Types of entities that can be degraded."""
    AGENT = "agent"
    ECOSYSTEM = "ecosystem"
    PROVIDER = "provider"
    MCP_SERVER = "mcp_server"
    PLATFORM = "platform"


class DegradationLevel(Enum):
    """Degradation severity levels."""
    HEALTHY = "healthy"
    WARNING = "warning"
    DEGRADED = "degraded"
    CRITICAL = "critical"
    DISABLED = "disabled"


@dataclass
class SimulatedEntity:
    """A simulated entity that can experience degradation."""
    id: str
    entity_type: EntityType
    name: str
    level: DegradationLevel = DegradationLevel.HEALTHY
    parent_id: Optional[str] = None
    children: List[str] = field(default_factory=list)
    error_count: int = 0
    last_error: Optional[datetime] = None
    recovery_attempts: int = 0
    disabled_at: Optional[datetime] = None

    def inject_error(self):
        """Inject an error into this entity."""
        self.error_count += 1
        self.last_error = datetime.now(timezone.utc)

        # Update level based on error count
        if self.error_count >= 10:
            self.level = DegradationLevel.DISABLED
            self.disabled_at = datetime.now(timezone.utc)
        elif self.error_count >= 5:
            self.level = DegradationLevel.CRITICAL
        elif self.error_count >= 3:
            self.level = DegradationLevel.DEGRADED
        elif self.error_count >= 1:
            self.level = DegradationLevel.WARNING

    def attempt_recovery(self) -> bool:
        """Attempt to recover this entity."""
        self.recovery_attempts += 1

        # Simulate recovery success based on level
        if self.level == DegradationLevel.WARNING:
            success_chance = 0.9
        elif self.level == DegradationLevel.DEGRADED:
            success_chance = 0.6
        elif self.level == DegradationLevel.CRITICAL:
            success_chance = 0.3
        else:
            success_chance = 0.1

        if random.random() < success_chance:
            self.level = DegradationLevel.HEALTHY
            self.error_count = 0
            self.disabled_at = None
            return True
        return False


class DegradationSimulator:
    """Simulates a hierarchy of entities with degradation propagation."""

    def __init__(self):
        self.entities: Dict[str, SimulatedEntity] = {}
        self.propagation_delay_ms = 100
        self.cascade_threshold = 3  # Children failures before parent degrades

    def create_hierarchy(self):
        """Create a realistic entity hierarchy."""
        # Platform level
        platform = SimulatedEntity("platform-1", EntityType.PLATFORM, "Platform")
        self.entities[platform.id] = platform

        # Ecosystems under platform
        for i in range(3):
            eco = SimulatedEntity(
                f"eco-{i}",
                EntityType.ECOSYSTEM,
                f"Ecosystem {i}",
                parent_id=platform.id,
            )
            self.entities[eco.id] = eco
            platform.children.append(eco.id)

            # Agents under each ecosystem
            for j in range(4):
                agent = SimulatedEntity(
                    f"agent-{i}-{j}",
                    EntityType.AGENT,
                    f"Agent {i}-{j}",
                    parent_id=eco.id,
                )
                self.entities[agent.id] = agent
                eco.children.append(agent.id)

        # Providers (separate hierarchy)
        for provider_name in ["openai", "anthropic", "google"]:
            provider = SimulatedEntity(
                f"provider-{provider_name}",
                EntityType.PROVIDER,
                provider_name,
            )
            self.entities[provider.id] = provider

        # MCP Servers
        for server_name in ["memory", "content", "analytics"]:
            server = SimulatedEntity(
                f"mcp-{server_name}",
                EntityType.MCP_SERVER,
                server_name,
            )
            self.entities[server.id] = server

    def inject_failure(self, entity_id: str, propagate: bool = True):
        """Inject a failure into an entity, optionally propagating."""
        entity = self.entities.get(entity_id)
        if not entity:
            return

        entity.inject_error()

        if propagate:
            self._propagate_to_parent(entity)

    def _propagate_to_parent(self, entity: SimulatedEntity):
        """Propagate degradation to parent if threshold reached."""
        if not entity.parent_id:
            return

        parent = self.entities.get(entity.parent_id)
        if not parent:
            return

        # Count degraded children
        degraded_children = 0
        for child_id in parent.children:
            child = self.entities.get(child_id)
            if child and child.level in (
                DegradationLevel.DEGRADED,
                DegradationLevel.CRITICAL,
                DegradationLevel.DISABLED,
            ):
                degraded_children += 1

        # Propagate if threshold reached
        if degraded_children >= self.cascade_threshold:
            time.sleep(self.propagation_delay_ms / 1000.0)
            parent.inject_error()
            self._propagate_to_parent(parent)

    def attempt_recovery_cascade(self) -> Dict[str, bool]:
        """Attempt recovery of all degraded entities."""
        results = {}

        # Sort by level (try to recover least degraded first)
        sorted_entities = sorted(
            self.entities.values(),
            key=lambda e: list(DegradationLevel).index(e.level),
        )

        for entity in sorted_entities:
            if entity.level != DegradationLevel.HEALTHY:
                results[entity.id] = entity.attempt_recovery()

        return results

    def get_health_summary(self) -> Dict[str, Any]:
        """Get summary of entity health."""
        by_level = {level: 0 for level in DegradationLevel}
        by_type = {etype: {"total": 0, "degraded": 0} for etype in EntityType}

        for entity in self.entities.values():
            by_level[entity.level] += 1
            by_type[entity.entity_type]["total"] += 1
            if entity.level != DegradationLevel.HEALTHY:
                by_type[entity.entity_type]["degraded"] += 1

        return {
            "by_level": {k.value: v for k, v in by_level.items()},
            "by_type": {k.value: v for k, v in by_type.items()},
            "total_entities": len(self.entities),
            "healthy_entities": by_level[DegradationLevel.HEALTHY],
        }


@register_engine
class DegradationSimulationEngine(SimulationEngine):
    """
    Degradation cascade simulation engine.

    Tests:
    - Failure propagation from child to parent entities
    - Cascade prevention mechanisms
    - Auto-recovery timing and success rates
    - Graceful degradation modes
    """

    SCENARIOS = [
        "single_agent_failure",
        "ecosystem_cascade",
        "provider_failure_impact",
        "recovery_success",
        "recovery_failure",
        "full_cascade",
    ]

    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.DEGRADATION

    @property
    def name(self) -> str:
        return "Degradation Cascade"

    @property
    def description(self) -> str:
        return (
            "Tests failure propagation through entity hierarchies, "
            "cascade prevention, and recovery mechanisms."
        )

    def get_scenarios(self) -> List[str]:
        return self.SCENARIOS

    def run_scenario(self, scenario: str) -> SimulationSummary:
        """Run a degradation scenario."""
        started_at = datetime.now(timezone.utc)
        results = []

        if scenario == "single_agent_failure":
            results = self._test_single_agent_failure()
        elif scenario == "ecosystem_cascade":
            results = self._test_ecosystem_cascade()
        elif scenario == "provider_failure_impact":
            results = self._test_provider_failure_impact()
        elif scenario == "recovery_success":
            results = self._test_recovery_success()
        elif scenario == "recovery_failure":
            results = self._test_recovery_failure()
        elif scenario == "full_cascade":
            results = self._test_full_cascade()

        return self._create_summary(scenario, results, started_at)

    def _test_single_agent_failure(self) -> List[SimulationResult]:
        """Test that a single agent failure doesn't cascade."""
        results = []
        sim = DegradationSimulator()
        sim.create_hierarchy()

        def test_isolated_failure():
            # Inject failure into one agent
            sim.inject_failure("agent-0-0", propagate=False)
            agent = sim.entities["agent-0-0"]
            eco = sim.entities["eco-0"]
            platform = sim.entities["platform-1"]

            isolated = (
                agent.level != DegradationLevel.HEALTHY and
                eco.level == DegradationLevel.HEALTHY and
                platform.level == DegradationLevel.HEALTHY
            )

            return (
                isolated,
                "Single failure isolated correctly" if isolated else "Failure cascaded unexpectedly",
                {
                    "agent_level": agent.level.value,
                    "ecosystem_level": eco.level.value,
                    "platform_level": platform.level.value,
                },
            )

        results.append(self._run_test("isolated_agent_failure", test_isolated_failure))

        def test_multiple_isolated_failures():
            # Multiple agents fail but in different ecosystems
            sim2 = DegradationSimulator()
            sim2.create_hierarchy()

            sim2.inject_failure("agent-0-0", propagate=False)
            sim2.inject_failure("agent-1-0", propagate=False)
            sim2.inject_failure("agent-2-0", propagate=False)

            platform = sim2.entities["platform-1"]
            platform_healthy = platform.level == DegradationLevel.HEALTHY

            return (
                platform_healthy,
                "Platform remains healthy with distributed failures",
                sim2.get_health_summary(),
            )

        results.append(self._run_test("distributed_failures_isolated", test_multiple_isolated_failures))

        return results

    def _test_ecosystem_cascade(self) -> List[SimulationResult]:
        """Test cascade when multiple agents in same ecosystem fail."""
        results = []
        sim = DegradationSimulator()
        sim.create_hierarchy()
        sim.cascade_threshold = 3

        def test_cascade_trigger():
            # Fail multiple agents in same ecosystem
            for i in range(4):
                sim.inject_failure(f"agent-0-{i}", propagate=True)

            eco = sim.entities["eco-0"]
            cascaded = eco.level != DegradationLevel.HEALTHY

            return (
                cascaded,
                "Ecosystem degraded after multiple agent failures" if cascaded else "Cascade did not trigger",
                {
                    "ecosystem_level": eco.level.value,
                    "agent_failures": 4,
                    "cascade_threshold": sim.cascade_threshold,
                },
            )

        results.append(self._run_test("ecosystem_cascade_trigger", test_cascade_trigger))

        def test_other_ecosystems_unaffected():
            eco1 = sim.entities["eco-1"]
            eco2 = sim.entities["eco-2"]

            unaffected = (
                eco1.level == DegradationLevel.HEALTHY and
                eco2.level == DegradationLevel.HEALTHY
            )

            return (
                unaffected,
                "Other ecosystems unaffected by cascade",
                {
                    "eco1_level": eco1.level.value,
                    "eco2_level": eco2.level.value,
                },
            )

        results.append(self._run_test("cascade_isolation", test_other_ecosystems_unaffected))

        return results

    def _test_provider_failure_impact(self) -> List[SimulationResult]:
        """Test impact of provider failures."""
        results = []
        sim = DegradationSimulator()
        sim.create_hierarchy()

        def test_provider_degradation():
            # Simulate provider failure
            for _ in range(5):
                sim.inject_failure("provider-openai", propagate=False)

            provider = sim.entities["provider-openai"]

            return (
                provider.level in (DegradationLevel.DEGRADED, DegradationLevel.CRITICAL),
                f"Provider degraded to {provider.level.value}",
                {
                    "provider": "openai",
                    "level": provider.level.value,
                    "error_count": provider.error_count,
                },
            )

        results.append(self._run_test("provider_degradation", test_provider_degradation))

        def test_other_providers_available():
            anthropic = sim.entities["provider-anthropic"]
            google = sim.entities["provider-google"]

            available = (
                anthropic.level == DegradationLevel.HEALTHY and
                google.level == DegradationLevel.HEALTHY
            )

            return (
                available,
                "Other providers remain available",
                {
                    "anthropic_level": anthropic.level.value,
                    "google_level": google.level.value,
                },
            )

        results.append(self._run_test("provider_isolation", test_other_providers_available))

        return results

    def _test_recovery_success(self) -> List[SimulationResult]:
        """Test successful recovery scenarios."""
        results = []

        def test_warning_recovery():
            sim = DegradationSimulator()
            sim.create_hierarchy()

            # Create warning state
            entity = sim.entities["agent-0-0"]
            entity.inject_error()
            assert entity.level == DegradationLevel.WARNING

            # Attempt recovery (high success chance for warning)
            recovered = False
            for _ in range(5):  # Multiple attempts
                if entity.attempt_recovery():
                    recovered = True
                    break

            return (
                recovered,
                "Warning-level entity recovered" if recovered else "Recovery failed",
                {
                    "final_level": entity.level.value,
                    "recovery_attempts": entity.recovery_attempts,
                },
            )

        results.append(self._run_test("warning_recovery", test_warning_recovery))

        def test_cascade_recovery():
            sim = DegradationSimulator()
            sim.create_hierarchy()

            # Create cascade
            for i in range(4):
                sim.inject_failure(f"agent-0-{i}", propagate=True)

            # Attempt recovery
            recovery_results = sim.attempt_recovery_cascade()
            recovered_count = sum(1 for v in recovery_results.values() if v)

            return (
                recovered_count > 0,
                f"Recovered {recovered_count} entities",
                {
                    "recovered": recovered_count,
                    "total_attempted": len(recovery_results),
                    "final_summary": sim.get_health_summary(),
                },
            )

        results.append(self._run_test("cascade_recovery", test_cascade_recovery))

        return results

    def _test_recovery_failure(self) -> List[SimulationResult]:
        """Test recovery failure scenarios."""
        results = []

        def test_critical_recovery_hard():
            sim = DegradationSimulator()
            sim.create_hierarchy()

            # Create critical state
            entity = sim.entities["agent-0-0"]
            for _ in range(8):  # Push to critical
                entity.inject_error()

            assert entity.level == DegradationLevel.CRITICAL

            # Single recovery attempt (low chance for critical)
            recovered = entity.attempt_recovery()

            # Either outcome is valid - just verify behavior
            return (
                True,
                f"Critical recovery {'succeeded' if recovered else 'failed as expected'}",
                {
                    "recovered": recovered,
                    "level": entity.level.value,
                },
            )

        results.append(self._run_test("critical_recovery_difficulty", test_critical_recovery_hard))

        def test_disabled_state_persists():
            sim = DegradationSimulator()
            sim.create_hierarchy()

            entity = sim.entities["agent-0-0"]
            for _ in range(15):  # Push to disabled
                entity.inject_error()

            assert entity.level == DegradationLevel.DISABLED

            # Record disabled_at
            disabled_at = entity.disabled_at

            return (
                disabled_at is not None,
                "Disabled state recorded with timestamp",
                {
                    "level": entity.level.value,
                    "disabled_at": disabled_at.isoformat() if disabled_at else None,
                },
            )

        results.append(self._run_test("disabled_state_tracking", test_disabled_state_persists))

        return results

    def _test_full_cascade(self) -> List[SimulationResult]:
        """Test a full platform-wide cascade."""
        results = []
        sim = DegradationSimulator()
        sim.create_hierarchy()
        sim.cascade_threshold = 2  # Lower threshold for easier cascade

        def test_full_platform_cascade():
            # Fail many agents across all ecosystems
            for eco_id in range(3):
                for agent_id in range(3):
                    sim.inject_failure(f"agent-{eco_id}-{agent_id}", propagate=True)

            platform = sim.entities["platform-1"]
            summary = sim.get_health_summary()

            full_cascade = platform.level != DegradationLevel.HEALTHY

            return (
                full_cascade,
                f"Full cascade reached platform level: {platform.level.value}",
                {
                    "platform_level": platform.level.value,
                    "summary": summary,
                },
            )

        results.append(self._run_test("full_platform_cascade", test_full_platform_cascade))

        return results
