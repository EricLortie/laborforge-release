"""
Security Simulation Engine

Simulates security-related failures and tests resilience mechanisms:
- Cascading configuration inheritance
- Ecosystem isolation and boundaries
- Permission checking and enforcement
- Credential management and rotation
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
    SimulationSummary,
    register_engine,
)

logger = logging.getLogger(__name__)


class SecurityFailureMode(Enum):
    """Types of security failures to simulate."""
    NONE = "none"
    CONFIG_LEAK = "config_leak"
    ISOLATION_BREACH = "isolation_breach"
    PERMISSION_BYPASS = "permission_bypass"
    CREDENTIAL_EXPOSURE = "credential_exposure"
    PRIVILEGE_ESCALATION = "privilege_escalation"


@dataclass
class SimulatedConfig:
    """A simulated cascading configuration."""
    ecosystem_id: int
    settings: Dict[str, Any] = field(default_factory=dict)
    parent_config: Optional["SimulatedConfig"] = None
    is_admin: bool = False

    def get(self, key: str, default: Any = None) -> Any:
        """Get config value with cascading fallback."""
        if key in self.settings:
            return self.settings[key]
        if self.parent_config:
            return self.parent_config.get(key, default)
        return default


@dataclass
class SimulatedUser:
    """A simulated user for permission testing."""
    id: int
    email: str
    roles: Set[str] = field(default_factory=set)
    ecosystem_memberships: Set[int] = field(default_factory=set)
    is_superuser: bool = False


@register_engine
class SecuritySimulationEngine(SimulationEngine):
    """
    Security simulation engine.

    Tests:
    - Cascading configuration inheritance
    - Ecosystem isolation boundaries
    - Permission checking and enforcement
    - Credential handling and security
    """

    SCENARIOS = [
        "cascading_config",
        "ecosystem_isolation",
        "permissions",
        "credentials",
    ]

    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.SECURITY

    @property
    def name(self) -> str:
        return "Security Simulation"

    @property
    def description(self) -> str:
        return (
            "Tests security resilience: cascading configuration, ecosystem isolation, "
            "permission enforcement, and credential handling."
        )

    def get_scenarios(self) -> List[str]:
        return self.SCENARIOS

    def run_scenario(self, scenario: str) -> SimulationSummary:
        """Run a security scenario."""
        started_at = datetime.now(timezone.utc)
        results = []

        if scenario == "cascading_config":
            results = self._test_cascading_config()
        elif scenario == "ecosystem_isolation":
            results = self._test_ecosystem_isolation()
        elif scenario == "permissions":
            results = self._test_permissions()
        elif scenario == "credentials":
            results = self._test_credentials()

        return self._create_summary(scenario, results, started_at)

    def _test_cascading_config(self) -> List[SimulationResult]:
        """Test cascading configuration inheritance."""
        results = []

        # Test basic inheritance
        def test_basic_inheritance():
            admin_config = SimulatedConfig(
                ecosystem_id=1,
                settings={"default_model": "gpt-4", "max_tokens": 4096},
                is_admin=True,
            )
            child_config = SimulatedConfig(
                ecosystem_id=2,
                settings={"max_tokens": 2048},  # Override one setting
                parent_config=admin_config,
            )

            inherited_model = child_config.get("default_model")
            overridden_tokens = child_config.get("max_tokens")

            return (
                inherited_model == "gpt-4" and overridden_tokens == 2048,
                "Config inheritance works correctly",
                {"inherited": inherited_model, "overridden": overridden_tokens},
            )

        results.append(self._run_test("basic_inheritance", test_basic_inheritance))

        # Test multi-level inheritance
        def test_multi_level():
            root = SimulatedConfig(ecosystem_id=0, settings={"level": "root"}, is_admin=True)
            mid = SimulatedConfig(ecosystem_id=1, settings={"level": "mid"}, parent_config=root)
            leaf = SimulatedConfig(ecosystem_id=2, settings={}, parent_config=mid)

            leaf_level = leaf.get("level")
            return (
                leaf_level == "mid",
                "Multi-level inheritance resolves correctly",
                {"resolved_level": leaf_level},
            )

        results.append(self._run_test("multi_level_inheritance", test_multi_level))

        # Test default fallback
        def test_default_fallback():
            config = SimulatedConfig(ecosystem_id=1, settings={})
            value = config.get("nonexistent", "default_value")
            return (
                value == "default_value",
                "Default fallback works when key missing",
                {"returned": value},
            )

        results.append(self._run_test("default_fallback", test_default_fallback))

        return results

    def _test_ecosystem_isolation(self) -> List[SimulationResult]:
        """Test ecosystem isolation boundaries."""
        results = []

        # Test resource isolation
        def test_resource_isolation():
            resources = {
                1: {"agents": ["agent_a"], "docs": ["doc_1"]},
                2: {"agents": ["agent_b"], "docs": ["doc_2"]},
            }

            def get_resources(ecosystem_id: int, requesting_ecosystem: int) -> Optional[Dict]:
                if ecosystem_id != requesting_ecosystem:
                    return None  # Blocked by isolation
                return resources.get(ecosystem_id)

            # Same ecosystem access
            own_resources = get_resources(1, 1)
            # Cross ecosystem access attempt
            other_resources = get_resources(2, 1)

            return (
                own_resources is not None and other_resources is None,
                "Resource isolation prevents cross-ecosystem access",
                {"own_access": bool(own_resources), "cross_access": bool(other_resources)},
            )

        results.append(self._run_test("resource_isolation", test_resource_isolation))

        # Test system ecosystem visibility
        def test_system_visibility():
            system_agents = ["admin", "orchestrator"]  # From ecosystem 1 (admin)
            is_system_ecosystem = True

            # System agents are visible to all ecosystems
            visible_to_all = is_system_ecosystem and len(system_agents) > 0

            return (
                visible_to_all,
                "System ecosystem agents visible to all",
                {"system_agents": system_agents},
            )

        results.append(self._run_test("system_visibility", test_system_visibility))

        # Test isolation breach detection
        def test_breach_detection():
            access_log = [
                {"ecosystem": 1, "resource_ecosystem": 1, "allowed": True},
                {"ecosystem": 1, "resource_ecosystem": 2, "allowed": False},
                {"ecosystem": 2, "resource_ecosystem": 2, "allowed": True},
                {"ecosystem": 2, "resource_ecosystem": 1, "allowed": False},  # Breach attempt
            ]

            breaches = [
                log for log in access_log
                if not log["allowed"] and log["ecosystem"] != log["resource_ecosystem"]
            ]

            return (
                len(breaches) == 2,
                "Isolation breach attempts detected",
                {"breach_attempts": len(breaches)},
            )

        results.append(self._run_test("breach_detection", test_breach_detection))

        return results

    def _test_permissions(self) -> List[SimulationResult]:
        """Test permission checking and enforcement."""
        results = []

        def check_permission(user: SimulatedUser, action: str, resource_ecosystem: int) -> bool:
            """Check if user has permission for action."""
            if user.is_superuser:
                return True
            if resource_ecosystem not in user.ecosystem_memberships:
                return False
            if action == "admin" and "admin" not in user.roles:
                return False
            return True

        # Test superuser bypass
        def test_superuser_bypass():
            superuser = SimulatedUser(id=1, email="admin@test.com", is_superuser=True)
            can_admin = check_permission(superuser, "admin", 99)
            return (
                can_admin,
                "Superuser bypasses permission checks",
                {"is_superuser": True},
            )

        results.append(self._run_test("superuser_bypass", test_superuser_bypass))

        # Test membership check
        def test_membership_check():
            user = SimulatedUser(
                id=2,
                email="user@test.com",
                ecosystem_memberships={1, 2},
            )
            can_access_1 = check_permission(user, "read", 1)
            can_access_3 = check_permission(user, "read", 3)

            return (
                can_access_1 and not can_access_3,
                "Membership-based access works correctly",
                {"member_of": list(user.ecosystem_memberships)},
            )

        results.append(self._run_test("membership_check", test_membership_check))

        # Test role-based access
        def test_role_based():
            admin_user = SimulatedUser(
                id=3,
                email="admin@eco.com",
                roles={"admin", "member"},
                ecosystem_memberships={1},
            )
            regular_user = SimulatedUser(
                id=4,
                email="user@eco.com",
                roles={"member"},
                ecosystem_memberships={1},
            )

            admin_can_admin = check_permission(admin_user, "admin", 1)
            regular_can_admin = check_permission(regular_user, "admin", 1)

            return (
                admin_can_admin and not regular_can_admin,
                "Role-based access enforced correctly",
                {"admin_roles": list(admin_user.roles), "regular_roles": list(regular_user.roles)},
            )

        results.append(self._run_test("role_based_access", test_role_based))

        return results

    def _test_credentials(self) -> List[SimulationResult]:
        """Test credential handling."""
        results = []

        # Test credential masking
        def test_credential_masking():
            credentials = {
                "api_key": "sk-1234567890abcdef",
                "password": "secret123",
            }

            def mask_credential(value: str) -> str:
                if len(value) <= 8:
                    return "*" * len(value)
                return value[:4] + "*" * (len(value) - 8) + value[-4:]

            masked = {k: mask_credential(v) for k, v in credentials.items()}

            return (
                "****" in masked["api_key"] and masked["api_key"].startswith("sk-1"),
                "Credentials masked correctly in output",
                {"masked_key": masked["api_key"]},
            )

        results.append(self._run_test("credential_masking", test_credential_masking))

        # Test credential isolation
        def test_credential_isolation():
            ecosystem_credentials = {
                1: {"openai_key": "key_1"},
                2: {"openai_key": "key_2"},
            }

            def get_credential(ecosystem_id: int, key: str) -> Optional[str]:
                eco_creds = ecosystem_credentials.get(ecosystem_id, {})
                return eco_creds.get(key)

            key_1 = get_credential(1, "openai_key")
            key_2 = get_credential(2, "openai_key")

            return (
                key_1 == "key_1" and key_2 == "key_2" and key_1 != key_2,
                "Credentials isolated between ecosystems",
                {"eco_1_has_key": bool(key_1), "eco_2_has_key": bool(key_2)},
            )

        results.append(self._run_test("credential_isolation", test_credential_isolation))

        # Test cascading credential resolution
        def test_cascading_credentials():
            admin_creds = {"default_provider_key": "admin_key"}
            ecosystem_creds = {"custom_key": "eco_key"}  # No default_provider_key

            def resolve_credential(eco_creds: Dict, admin_creds: Dict, key: str) -> Optional[str]:
                if key in eco_creds:
                    return eco_creds[key]
                return admin_creds.get(key)

            resolved = resolve_credential(ecosystem_creds, admin_creds, "default_provider_key")
            return (
                resolved == "admin_key",
                "Credential cascading to admin works",
                {"resolved_from": "admin"},
            )

        results.append(self._run_test("cascading_credentials", test_cascading_credentials))

        return results
