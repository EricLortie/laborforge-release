"""
Infrastructure Failure Simulation Engine

Tests graceful degradation under infrastructure failures.
"""

import logging
import random
from dataclasses import dataclass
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


class ServiceState(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


@dataclass
class SimulatedService:
    name: str
    state: ServiceState = ServiceState.HEALTHY
    connection_pool_size: int = 10
    active_connections: int = 0
    failure_rate: float = 0.0

    def connect(self) -> Dict[str, Any]:
        if self.state == ServiceState.UNAVAILABLE:
            return {"success": False, "error": "service_unavailable"}
        if self.active_connections >= self.connection_pool_size:
            return {"success": False, "error": "pool_exhausted"}
        if random.random() < self.failure_rate:
            return {"success": False, "error": "connection_failed"}
        self.active_connections += 1
        return {"success": True, "connection_id": self.active_connections}

    def disconnect(self):
        if self.active_connections > 0:
            self.active_connections -= 1

    def execute(self, query: str) -> Dict[str, Any]:
        if self.state == ServiceState.UNAVAILABLE:
            return {"success": False, "error": "service_unavailable"}
        if random.random() < self.failure_rate:
            return {"success": False, "error": "execution_failed"}
        return {"success": True, "result": f"Executed: {query}"}


class InfrastructureSimulator:
    """Simulates infrastructure services."""

    def __init__(self):
        self.services: Dict[str, SimulatedService] = {
            "redis": SimulatedService("redis"),
            "postgres": SimulatedService("postgres"),
            "celery": SimulatedService("celery", connection_pool_size=5),
        }
        self.fallback_cache: Dict[str, Any] = {}

    def cache_get(self, key: str) -> Dict[str, Any]:
        redis = self.services["redis"]
        if redis.state == ServiceState.UNAVAILABLE:
            # Fallback to in-memory
            if key in self.fallback_cache:
                return {"success": True, "value": self.fallback_cache[key], "fallback": True}
            return {"success": False, "error": "cache_miss", "fallback": True}
        return {"success": True, "value": f"cached_{key}", "fallback": False}

    def cache_set(self, key: str, value: Any) -> Dict[str, Any]:
        redis = self.services["redis"]
        if redis.state == ServiceState.UNAVAILABLE:
            self.fallback_cache[key] = value
            return {"success": True, "fallback": True}
        return {"success": True, "fallback": False}

    def db_query(self, query: str) -> Dict[str, Any]:
        return self.services["postgres"].execute(query)

    def enqueue_task(self, task: str) -> Dict[str, Any]:
        celery = self.services["celery"]
        if celery.state == ServiceState.UNAVAILABLE:
            return {"success": False, "error": "worker_unavailable", "should_retry": True}
        return {"success": True, "task_id": f"task_{random.randint(1000, 9999)}"}


@register_engine
class InfrastructureSimulationEngine(SimulationEngine):
    """Infrastructure failure simulation engine."""

    SCENARIOS = ["redis_unavailable", "database_issues", "celery_worker_death", "pool_exhaustion"]

    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.INFRASTRUCTURE

    @property
    def name(self) -> str:
        return "Infrastructure Failures"

    @property
    def description(self) -> str:
        return "Tests graceful degradation when Redis, database, or Celery fail."

    def get_scenarios(self) -> List[str]:
        return self.SCENARIOS

    def run_scenario(self, scenario: str) -> Any:
        started_at = datetime.now(timezone.utc)
        results = []

        if scenario == "redis_unavailable":
            results = self._test_redis_unavailable()
        elif scenario == "database_issues":
            results = self._test_database_issues()
        elif scenario == "celery_worker_death":
            results = self._test_celery_worker_death()
        elif scenario == "pool_exhaustion":
            results = self._test_pool_exhaustion()

        return self._create_summary(scenario, results, started_at)

    def _test_redis_unavailable(self) -> List[SimulationResult]:
        results = []
        sim = InfrastructureSimulator()
        sim.services["redis"].state = ServiceState.UNAVAILABLE

        def test_cache_fallback():
            # Write should use fallback
            write_resp = sim.cache_set("key1", "value1")
            # Read from fallback
            read_resp = sim.cache_get("key1")
            return (
                write_resp["fallback"] and read_resp.get("value") == "value1",
                "Cache fallback working",
                {"write": write_resp, "read": read_resp},
            )

        results.append(self._run_test("cache_fallback", test_cache_fallback))

        def test_cache_miss_handled():
            resp = sim.cache_get("nonexistent")
            return (
                not resp["success"] and resp.get("fallback"),
                "Cache miss handled gracefully",
                resp,
            )

        results.append(self._run_test("cache_miss_handling", test_cache_miss_handled))
        return results

    def _test_database_issues(self) -> List[SimulationResult]:
        results = []
        sim = InfrastructureSimulator()
        sim.services["postgres"].failure_rate = 0.3

        def test_intermittent_failures():
            successes = 0
            for i in range(20):
                if sim.db_query(f"SELECT {i}")["success"]:
                    successes += 1
            rate = successes / 20
            return (
                0.5 < rate < 0.9,
                f"Intermittent failures detected: {rate:.0%} success",
                {"success_rate": rate},
            )

        results.append(self._run_test("intermittent_db_failures", test_intermittent_failures))

        def test_db_unavailable():
            sim.services["postgres"].state = ServiceState.UNAVAILABLE
            resp = sim.db_query("SELECT 1")
            return (
                not resp["success"] and resp.get("error") == "service_unavailable",
                "DB unavailability detected",
                resp,
            )

        results.append(self._run_test("db_unavailable_detection", test_db_unavailable))
        return results

    def _test_celery_worker_death(self) -> List[SimulationResult]:
        results = []
        sim = InfrastructureSimulator()
        sim.services["celery"].state = ServiceState.UNAVAILABLE

        def test_task_fails_gracefully():
            resp = sim.enqueue_task("my_task")
            return (
                not resp["success"] and resp.get("should_retry"),
                "Task failure with retry flag",
                resp,
            )

        results.append(self._run_test("task_failure_retry", test_task_fails_gracefully))

        def test_worker_recovery():
            sim.services["celery"].state = ServiceState.HEALTHY
            resp = sim.enqueue_task("my_task")
            return (resp["success"], "Task enqueued after recovery", resp)

        results.append(self._run_test("worker_recovery", test_worker_recovery))
        return results

    def _test_pool_exhaustion(self) -> List[SimulationResult]:
        results = []
        sim = InfrastructureSimulator()
        celery = sim.services["celery"]
        celery.connection_pool_size = 3

        def test_pool_limits():
            connections = []
            for _ in range(5):
                resp = celery.connect()
                connections.append(resp)

            success_count = sum(1 for c in connections if c["success"])
            return (
                success_count == 3,
                f"Pool limited to {success_count} connections",
                {"attempted": 5, "succeeded": success_count},
            )

        results.append(self._run_test("pool_exhaustion", test_pool_limits))
        return results
