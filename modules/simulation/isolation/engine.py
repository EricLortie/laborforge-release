"""
Multi-Tenant Isolation Simulation Engine

Tests ecosystem data isolation and permission boundaries.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Set

from modules.simulation.base import (
    SimulationCategory,
    SimulationEngine,
    SimulationResult,
    SimulationStatus,
    register_engine,
)

logger = logging.getLogger(__name__)


class Permission(Enum):
    READ = "read"
    WRITE = "write"
    DELETE = "delete"
    ADMIN = "admin"


@dataclass
class SimulatedUser:
    id: str
    name: str
    ecosystem_memberships: Dict[str, Set[Permission]] = field(default_factory=dict)
    is_superuser: bool = False


@dataclass
class SimulatedResource:
    id: str
    resource_type: str
    ecosystem_id: str
    owner_id: str
    is_public: bool = False


class IsolationSimulator:
    """Simulates multi-tenant resource access."""

    def __init__(self):
        self.users: Dict[str, SimulatedUser] = {}
        self.resources: Dict[str, SimulatedResource] = {}
        self.access_log: List[Dict[str, Any]] = []

    def create_scenario(self):
        """Create a multi-tenant scenario."""
        # Users
        self.users["user-1"] = SimulatedUser("user-1", "Alice", {"eco-1": {Permission.READ, Permission.WRITE}})
        self.users["user-2"] = SimulatedUser("user-2", "Bob", {"eco-2": {Permission.READ, Permission.WRITE}})
        self.users["admin"] = SimulatedUser("admin", "Admin", {}, is_superuser=True)
        self.users["user-both"] = SimulatedUser("user-both", "Charlie", {
            "eco-1": {Permission.READ},
            "eco-2": {Permission.READ},
        })

        # Resources
        self.resources["res-1"] = SimulatedResource("res-1", "document", "eco-1", "user-1")
        self.resources["res-2"] = SimulatedResource("res-2", "document", "eco-2", "user-2")
        self.resources["res-public"] = SimulatedResource("res-public", "document", "eco-1", "user-1", is_public=True)

    def check_access(
        self,
        user_id: str,
        resource_id: str,
        permission: Permission,
    ) -> tuple:
        """Check if user can access resource. Returns (allowed, reason)."""
        user = self.users.get(user_id)
        resource = self.resources.get(resource_id)

        if not user:
            return (False, "user_not_found")
        if not resource:
            return (False, "resource_not_found")

        # Superuser bypass
        if user.is_superuser:
            self._log_access(user_id, resource_id, permission, True, "superuser")
            return (True, "superuser")

        # Public resource read
        if resource.is_public and permission == Permission.READ:
            self._log_access(user_id, resource_id, permission, True, "public_resource")
            return (True, "public_resource")

        # Check ecosystem membership
        if resource.ecosystem_id not in user.ecosystem_memberships:
            self._log_access(user_id, resource_id, permission, False, "not_member")
            return (False, "not_member")

        # Check permission
        user_perms = user.ecosystem_memberships[resource.ecosystem_id]
        if permission in user_perms or Permission.ADMIN in user_perms:
            self._log_access(user_id, resource_id, permission, True, "permitted")
            return (True, "permitted")

        self._log_access(user_id, resource_id, permission, False, "insufficient_permission")
        return (False, "insufficient_permission")

    def _log_access(self, user_id: str, resource_id: str, perm: Permission, allowed: bool, reason: str):
        self.access_log.append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "user_id": user_id,
            "resource_id": resource_id,
            "permission": perm.value,
            "allowed": allowed,
            "reason": reason,
        })


@register_engine
class IsolationSimulationEngine(SimulationEngine):
    """Multi-tenant isolation simulation engine."""

    SCENARIOS = ["basic_isolation", "cross_ecosystem_blocked", "superuser_access", "public_resources"]

    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.ISOLATION

    @property
    def name(self) -> str:
        return "Multi-Tenant Isolation"

    @property
    def description(self) -> str:
        return "Tests ecosystem data isolation and permission boundary enforcement."

    def get_scenarios(self) -> List[str]:
        return self.SCENARIOS

    def run_scenario(self, scenario: str) -> Any:
        started_at = datetime.now(timezone.utc)
        results = []

        sim = IsolationSimulator()
        sim.create_scenario()

        if scenario == "basic_isolation":
            results = self._test_basic_isolation(sim)
        elif scenario == "cross_ecosystem_blocked":
            results = self._test_cross_ecosystem_blocked(sim)
        elif scenario == "superuser_access":
            results = self._test_superuser_access(sim)
        elif scenario == "public_resources":
            results = self._test_public_resources(sim)

        return self._create_summary(scenario, results, started_at)

    def _test_basic_isolation(self, sim: IsolationSimulator) -> List[SimulationResult]:
        results = []

        def test_own_ecosystem():
            allowed, reason = sim.check_access("user-1", "res-1", Permission.READ)
            return (allowed, f"User can access own ecosystem resource: {reason}", {"reason": reason})

        results.append(self._run_test("own_ecosystem_access", test_own_ecosystem))

        def test_other_ecosystem_blocked():
            allowed, reason = sim.check_access("user-1", "res-2", Permission.READ)
            return (not allowed, f"User blocked from other ecosystem: {reason}", {"reason": reason})

        results.append(self._run_test("other_ecosystem_blocked", test_other_ecosystem_blocked))
        return results

    def _test_cross_ecosystem_blocked(self, sim: IsolationSimulator) -> List[SimulationResult]:
        results = []

        def test_write_blocked():
            allowed, _ = sim.check_access("user-1", "res-2", Permission.WRITE)
            return (not allowed, "Write to other ecosystem blocked", {})

        results.append(self._run_test("cross_eco_write_blocked", test_write_blocked))

        def test_delete_blocked():
            allowed, _ = sim.check_access("user-1", "res-2", Permission.DELETE)
            return (not allowed, "Delete in other ecosystem blocked", {})

        results.append(self._run_test("cross_eco_delete_blocked", test_delete_blocked))
        return results

    def _test_superuser_access(self, sim: IsolationSimulator) -> List[SimulationResult]:
        results = []

        def test_superuser_bypass():
            allowed, reason = sim.check_access("admin", "res-1", Permission.ADMIN)
            return (allowed and reason == "superuser", "Superuser bypasses isolation", {"reason": reason})

        results.append(self._run_test("superuser_bypass", test_superuser_bypass))
        return results

    def _test_public_resources(self, sim: IsolationSimulator) -> List[SimulationResult]:
        results = []

        def test_public_read():
            allowed, reason = sim.check_access("user-2", "res-public", Permission.READ)
            return (allowed, f"Public resource readable: {reason}", {"reason": reason})

        results.append(self._run_test("public_resource_read", test_public_read))

        def test_public_write_blocked():
            allowed, _ = sim.check_access("user-2", "res-public", Permission.WRITE)
            return (not allowed, "Public resource write blocked for non-member", {})

        results.append(self._run_test("public_resource_write_blocked", test_public_write_blocked))
        return results
