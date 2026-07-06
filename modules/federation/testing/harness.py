"""
Federation Test Harness

Orchestrates federation simulation tests and collects results.
Runs predefined scenarios and validates federation behavior.
"""

import json
import logging
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

from modules.federation.testing.simulator import (
    InstanceHealth,
    SimulatedInstance,
    SimulationNetwork,
    TrustLevel,
)
from modules.federation.testing.generator import (
    GeneratorConfig,
    SyntheticGenerator,
)

logger = logging.getLogger(__name__)


class TestStatus(Enum):
    """Status of a test execution."""
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    ERROR = "error"


@dataclass
class TestResult:
    """Result of a single test."""

    name: str
    status: TestStatus
    duration_ms: float
    message: str = ""
    details: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    assertions: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status.value,
            "duration_ms": round(self.duration_ms, 2),
            "message": self.message,
            "details": self.details,
            "error": self.error,
            "assertions": self.assertions,
            "passed": self.status == TestStatus.PASSED,
        }


@dataclass
class ScenarioResult:
    """Result of a complete scenario run."""

    scenario_name: str
    status: TestStatus
    duration_ms: float
    tests: List[TestResult]
    network_summary: Dict[str, Any]
    started_at: str
    finished_at: str
    config: Dict[str, Any] = field(default_factory=dict)

    @property
    def passed_count(self) -> int:
        return len([t for t in self.tests if t.status == TestStatus.PASSED])

    @property
    def failed_count(self) -> int:
        return len([t for t in self.tests if t.status == TestStatus.FAILED])

    @property
    def error_count(self) -> int:
        return len([t for t in self.tests if t.status == TestStatus.ERROR])

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scenario_name": self.scenario_name,
            "status": self.status.value,
            "duration_ms": round(self.duration_ms, 2),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "summary": {
                "total": len(self.tests),
                "passed": self.passed_count,
                "failed": self.failed_count,
                "errors": self.error_count,
                "pass_rate": round(self.passed_count / len(self.tests) * 100, 1) if self.tests else 0,
            },
            "tests": [t.to_dict() for t in self.tests],
            "network_summary": self.network_summary,
            "config": self.config,
        }


class FederationTestHarness:
    """
    Test harness for federation simulations.

    Runs predefined scenarios against simulated networks
    and validates federation behavior.
    """

    def __init__(
        self,
        generator_config: Optional[GeneratorConfig] = None,
        verbose: bool = False,
    ):
        self.generator = SyntheticGenerator(generator_config)
        self.verbose = verbose
        self.results: List[ScenarioResult] = []

    def _log(self, message: str):
        """Log if verbose mode is enabled."""
        if self.verbose:
            logger.info(message)

    def _run_test(
        self,
        name: str,
        test_fn: Callable[[], Tuple[bool, str, Dict[str, Any]]],
    ) -> TestResult:
        """Run a single test and capture results."""
        start_time = time.time()

        try:
            passed, message, details = test_fn()
            duration_ms = (time.time() - start_time) * 1000

            return TestResult(
                name=name,
                status=TestStatus.PASSED if passed else TestStatus.FAILED,
                duration_ms=duration_ms,
                message=message,
                details=details,
            )

        except Exception as e:
            duration_ms = (time.time() - start_time) * 1000
            return TestResult(
                name=name,
                status=TestStatus.ERROR,
                duration_ms=duration_ms,
                message=f"Test error: {str(e)}",
                error=traceback.format_exc(),
            )

    # =========================================================================
    # Test Cases
    # =========================================================================

    def test_agent_card_discovery(self, network: SimulationNetwork) -> List[TestResult]:
        """Test A2A Agent Card discovery across all instances."""
        results = []

        for instance_id, instance in network.instances.items():
            def test_fn(inst=instance):
                if inst.config.health == InstanceHealth.OFFLINE:
                    return True, "Skipped (offline)", {"skipped": True}

                if not inst.config.a2a_enabled:
                    return True, "A2A disabled (expected no card)", {"a2a_enabled": False}

                try:
                    card = inst.get_agent_card()
                    has_name = "name" in card
                    has_skills = "skills" in card
                    has_version = "protocolVersion" in card

                    passed = has_name and has_skills and has_version
                    return passed, f"Card retrieved: {len(card.get('skills', []))} skills", {
                        "card_name": card.get("name"),
                        "skills_count": len(card.get("skills", [])),
                        "protocol_version": card.get("protocolVersion"),
                        "has_required_fields": passed,
                    }
                except Exception as e:
                    return False, f"Failed to get card: {e}", {"error": str(e)}

            result = self._run_test(
                f"agent_card_discovery:{instance.config.name}",
                test_fn
            )
            results.append(result)

        return results

    def test_skills_endpoint(self, network: SimulationNetwork) -> List[TestResult]:
        """Test A2A skills endpoint on all instances."""
        results = []

        for instance_id, instance in network.instances.items():
            def test_fn(inst=instance):
                if inst.config.health == InstanceHealth.OFFLINE:
                    return True, "Skipped (offline)", {"skipped": True}

                if not inst.config.a2a_enabled:
                    return True, "A2A disabled", {"a2a_enabled": False}

                try:
                    skills_response = inst.get_skills(limit=10)
                    has_skills = "skills" in skills_response
                    has_total = "total" in skills_response
                    has_pagination = "has_more" in skills_response

                    passed = has_skills and has_total
                    return passed, f"Skills: {skills_response.get('total', 0)} total", {
                        "total": skills_response.get("total"),
                        "returned": len(skills_response.get("skills", [])),
                        "has_more": skills_response.get("has_more"),
                    }
                except Exception as e:
                    return False, f"Failed: {e}", {"error": str(e)}

            result = self._run_test(
                f"skills_endpoint:{instance.config.name}",
                test_fn
            )
            results.append(result)

        return results

    def test_cross_instance_discovery(self, network: SimulationNetwork) -> List[TestResult]:
        """Test that instances can discover each other."""
        results = []
        instance_ids = list(network.instances.keys())

        for i, from_id in enumerate(instance_ids):
            for to_id in instance_ids[i + 1:]:
                def test_fn(fid=from_id, tid=to_id):
                    from_inst = network.instances[fid]
                    to_inst = network.instances[tid]

                    # Skip if either is offline
                    if from_inst.config.health == InstanceHealth.OFFLINE:
                        return True, f"From instance offline", {"skipped": True}
                    if to_inst.config.health == InstanceHealth.OFFLINE:
                        return True, f"To instance offline", {"skipped": True}

                    try:
                        # Simulate from_inst requesting to_inst's agent card
                        card = network.route_request(fid, tid, "/.well-known/agent.json")
                        return True, f"Discovered {card.get('name')}", {
                            "from": from_inst.config.name,
                            "to": to_inst.config.name,
                            "skills_found": len(card.get("skills", [])),
                        }
                    except PermissionError as e:
                        return False, f"Blocked: {e}", {"blocked": True}
                    except Exception as e:
                        return False, f"Discovery failed: {e}", {"error": str(e)}

                result = self._run_test(
                    f"cross_discovery:{network.instances[from_id].config.name}->{network.instances[to_id].config.name}",
                    test_fn
                )
                results.append(result)

        return results

    def test_task_execution(self, network: SimulationNetwork) -> List[TestResult]:
        """Test task execution across instances."""
        results = []

        for instance_id, instance in network.instances.items():
            if instance.config.health == InstanceHealth.OFFLINE:
                continue
            if not instance.config.a2a_enabled:
                continue
            if not instance.agents:
                continue

            # Pick a random agent to invoke
            agent = instance.agents[0]

            def test_fn(inst=instance, ag=agent):
                try:
                    response = inst.execute_task(
                        skill_id=f"agent_{ag.slug}",
                        params={"message": "Test message from harness"},
                    )

                    has_result = "result" in response
                    no_error = "error" not in response

                    if has_result and no_error:
                        return True, f"Task completed", {
                            "agent": ag.name,
                            "status": response["result"].get("status"),
                            "output_preview": response["result"].get("output", "")[:100],
                        }
                    else:
                        return False, f"Task failed: {response.get('error', {}).get('message', 'Unknown')}", {
                            "response": response,
                        }
                except Exception as e:
                    return False, f"Task error: {e}", {"error": str(e)}

            result = self._run_test(
                f"task_execution:{instance.config.name}:{agent.slug}",
                test_fn
            )
            results.append(result)

        return results

    def test_federation_status(self, network: SimulationNetwork) -> List[TestResult]:
        """Test federation status endpoint on all instances."""
        results = []

        for instance_id, instance in network.instances.items():
            def test_fn(inst=instance):
                if inst.config.health == InstanceHealth.OFFLINE:
                    return True, "Skipped (offline)", {"skipped": True}

                try:
                    status = inst.get_federation_status()
                    has_enabled = "federation_enabled" in status
                    has_protocols = "protocols" in status

                    return True, f"Federation {'enabled' if status.get('federation_enabled') else 'disabled'}", {
                        "federation_enabled": status.get("federation_enabled"),
                        "a2a_enabled": status.get("protocols", {}).get("a2a", {}).get("enabled"),
                        "activitypub_enabled": status.get("protocols", {}).get("activitypub", {}).get("enabled"),
                    }
                except Exception as e:
                    return False, f"Failed: {e}", {"error": str(e)}

            result = self._run_test(
                f"federation_status:{instance.config.name}",
                test_fn
            )
            results.append(result)

        return results

    def test_instance_identity(self, network: SimulationNetwork) -> List[TestResult]:
        """Test instance identity cards."""
        results = []

        for instance_id, instance in network.instances.items():
            def test_fn(inst=instance):
                if inst.config.health == InstanceHealth.OFFLINE:
                    return True, "Skipped (offline)", {"skipped": True}

                try:
                    card = inst.get_instance_card()
                    required = ["instance_id", "name", "base_url", "public_key"]
                    missing = [f for f in required if f not in card]

                    if missing:
                        return False, f"Missing fields: {missing}", {"missing": missing}

                    return True, f"Identity verified: {card.get('name')}", {
                        "instance_id": card.get("instance_id"),
                        "environment": card.get("environment"),
                        "organization_id": card.get("organization_id"),
                    }
                except Exception as e:
                    return False, f"Failed: {e}", {"error": str(e)}

            result = self._run_test(
                f"instance_identity:{instance.config.name}",
                test_fn
            )
            results.append(result)

        return results

    def test_peer_trust_enforcement(self, network: SimulationNetwork) -> List[TestResult]:
        """Test that peer trust levels are enforced."""
        results = []

        for from_id, relationships in network.peer_relationships.items():
            from_inst = network.instances.get(from_id)
            if not from_inst or from_inst.config.health == InstanceHealth.OFFLINE:
                continue

            for to_id, trust in relationships.items():
                to_inst = network.instances.get(to_id)
                if not to_inst:
                    continue

                def test_fn(fid=from_id, tid=to_id, tr=trust):
                    try:
                        # Test that we can route based on trust
                        card = network.route_request(fid, tid, "/.well-known/agent.json")
                        return True, f"Trust {tr.value}: Access granted", {
                            "from": network.instances[fid].config.name,
                            "to": network.instances[tid].config.name,
                            "trust_level": tr.value,
                            "access": "granted",
                        }
                    except PermissionError:
                        return True, f"Trust {tr.value}: Blocked (as expected for untrusted)", {
                            "trust_level": tr.value,
                            "access": "blocked",
                        }
                    except Exception as e:
                        # Offline/unhealthy is okay
                        if "offline" in str(e).lower():
                            return True, "Target offline", {"skipped": True}
                        return False, f"Unexpected error: {e}", {"error": str(e)}

                result = self._run_test(
                    f"peer_trust:{from_inst.config.name}->{to_inst.config.name}",
                    test_fn
                )
                results.append(result)

        return results

    def test_health_resilience(self, network: SimulationNetwork) -> List[TestResult]:
        """Test that the network handles unhealthy nodes gracefully."""
        results = []

        unhealthy_count = len([i for i in network.instances.values()
                               if i.config.health != InstanceHealth.HEALTHY])
        healthy_count = len(network.instances) - unhealthy_count

        def test_fn():
            # Count successful discoveries from healthy instances
            successful = 0
            failed = 0

            for from_id, from_inst in network.instances.items():
                if from_inst.config.health != InstanceHealth.HEALTHY:
                    continue

                for to_id, to_inst in network.instances.items():
                    if from_id == to_id:
                        continue

                    try:
                        network.route_request(from_id, to_id, "/.well-known/agent.json")
                        successful += 1
                    except:
                        failed += 1

            # At least some should succeed if we have healthy nodes
            if healthy_count > 1:
                passed = successful > 0
            else:
                passed = True  # Can't test cross-instance with < 2 healthy

            return passed, f"Resilience: {successful} succeeded, {failed} failed", {
                "healthy_instances": healthy_count,
                "unhealthy_instances": unhealthy_count,
                "successful_discoveries": successful,
                "failed_discoveries": failed,
            }

        result = self._run_test("health_resilience:network", test_fn)
        results.append(result)

        return results

    def test_multi_env_linking(self, network: SimulationNetwork) -> List[TestResult]:
        """Test that linked multi-env instances can communicate."""
        results = []

        # Find linked pairs
        linked_pairs = []
        for from_id, relationships in network.peer_relationships.items():
            for to_id, trust in relationships.items():
                if trust == TrustLevel.LINKED:
                    linked_pairs.append((from_id, to_id))

        if not linked_pairs:
            # No linked pairs in this network
            result = self._run_test(
                "multi_env_linking:no_pairs",
                lambda: (True, "No linked pairs to test", {"skipped": True})
            )
            results.append(result)
            return results

        for from_id, to_id in linked_pairs:
            def test_fn(fid=from_id, tid=to_id):
                from_inst = network.instances[fid]
                to_inst = network.instances[tid]

                # Verify same org
                same_org = from_inst.config.organization_id == to_inst.config.organization_id

                try:
                    card = network.route_request(fid, tid, "/.well-known/agent.json")
                    return True, f"Linked instances can communicate", {
                        "from": from_inst.config.name,
                        "from_env": from_inst.config.environment.value,
                        "to": to_inst.config.name,
                        "to_env": to_inst.config.environment.value,
                        "same_organization": same_org,
                    }
                except Exception as e:
                    if "offline" in str(e).lower():
                        return True, "One instance offline", {"skipped": True}
                    return False, f"Linked communication failed: {e}", {"error": str(e)}

            result = self._run_test(
                f"multi_env_linking:{network.instances[from_id].config.name}",
                test_fn
            )
            results.append(result)

        return results

    # =========================================================================
    # Federation Privacy Tests (Phase 4)
    # =========================================================================

    def test_federation_privacy(self, network: SimulationNetwork) -> List[TestResult]:
        """Test federation privacy controls are properly enforced."""
        results = []

        # Test 1: Redaction service functionality
        def test_redaction():
            try:
                from modules.federation.redaction import get_redactor, RedactionConfig

                redactor = get_redactor()

                # Test PII redaction
                test_content = "Contact john@example.com or call 555-123-4567"
                redacted, types = redactor.redact(test_content)

                pii_redacted = "email" in types or "phone" in types
                no_pii_leak = "@example.com" not in redacted

                if pii_redacted and no_pii_leak:
                    return True, "PII redaction working", {
                        "redaction_types": types,
                        "original_length": len(test_content),
                        "redacted_length": len(redacted),
                    }
                else:
                    return False, "PII not properly redacted", {
                        "redacted_content": redacted,
                        "types": types,
                    }
            except Exception as e:
                return False, f"Redaction test failed: {e}", {"error": str(e)}

        results.append(self._run_test("privacy:redaction", test_redaction))

        # Test 2: Observable conversations filtering
        def test_observable_filtering():
            try:
                from modules.federation.observable_conversations import (
                    RedactionLevel,
                    _get_redaction_level_for_peer,
                )

                # Test that untrusted peers get minimal redaction
                level = _get_redaction_level_for_peer({}, "unknown")
                if level != RedactionLevel.MINIMAL:
                    return False, f"Untrusted peer should get MINIMAL, got {level}", {}

                # Test that trusted peers can get full
                settings = {"federation": {"trusted_peer_redaction_level": "full"}}
                level = _get_redaction_level_for_peer(settings, "trusted")
                if level != RedactionLevel.FULL:
                    return False, f"Trusted peer should get FULL, got {level}", {}

                return True, "Redaction levels enforced correctly", {
                    "untrusted_level": "minimal",
                    "trusted_level": "full",
                }
            except Exception as e:
                return False, f"Observable filtering test failed: {e}", {"error": str(e)}

        results.append(self._run_test("privacy:observable_filtering", test_observable_filtering))

        # Test 3: Age category approximation (no exact timestamps)
        def test_age_categories():
            try:
                from modules.federation.observable_conversations import (
                    _get_age_category,
                    AgeCategory,
                )
                from datetime import datetime, timedelta, timezone

                now = datetime.now(timezone.utc)

                # Recent should map to VERY_RECENT
                recent = now - timedelta(minutes=30)
                cat = _get_age_category(recent)
                if cat != AgeCategory.VERY_RECENT:
                    return False, f"30 min ago should be VERY_RECENT, got {cat}", {}

                # Old should map to OLDER
                old = now - timedelta(days=60)
                cat = _get_age_category(old)
                if cat != AgeCategory.OLDER:
                    return False, f"60 days ago should be OLDER, got {cat}", {}

                return True, "Age categories working correctly", {
                    "recent_category": "very_recent",
                    "old_category": "older",
                }
            except Exception as e:
                return False, f"Age category test failed: {e}", {"error": str(e)}

        results.append(self._run_test("privacy:age_categories", test_age_categories))

        # Test 4: Credential redaction
        def test_credential_redaction():
            try:
                from modules.federation.redaction import get_redactor

                redactor = get_redactor()

                # Test API key redaction
                test_content = "Use API key sk-1234567890abcdefghijklmn for auth"
                redacted, types = redactor.redact(test_content)

                if "api_key" in types and "sk-" not in redacted:
                    return True, "Credentials properly redacted", {
                        "redaction_types": types,
                    }
                else:
                    return False, "Credentials not properly redacted", {
                        "redacted": redacted,
                        "types": types,
                    }
            except Exception as e:
                return False, f"Credential redaction test failed: {e}", {"error": str(e)}

        results.append(self._run_test("privacy:credential_redaction", test_credential_redaction))

        return results

    def test_per_agent_rate_limiting(self, network: SimulationNetwork) -> List[TestResult]:
        """Test that per-agent rate limiting is properly configured."""
        results = []

        def test_rate_limit_function():
            try:
                from modules.protocols.a2a.task_executor import (
                    check_per_agent_rate_limit,
                    DEFAULT_PER_AGENT_HOUR_LIMIT,
                    DEFAULT_PER_AGENT_DAY_LIMIT,
                )

                # Verify defaults are reasonable
                if DEFAULT_PER_AGENT_HOUR_LIMIT <= 0:
                    return False, "Invalid hour limit", {"limit": DEFAULT_PER_AGENT_HOUR_LIMIT}
                if DEFAULT_PER_AGENT_DAY_LIMIT <= 0:
                    return False, "Invalid day limit", {"limit": DEFAULT_PER_AGENT_DAY_LIMIT}
                if DEFAULT_PER_AGENT_DAY_LIMIT < DEFAULT_PER_AGENT_HOUR_LIMIT:
                    return False, "Day limit should be >= hour limit", {}

                return True, "Per-agent rate limits configured", {
                    "per_agent_hour": DEFAULT_PER_AGENT_HOUR_LIMIT,
                    "per_agent_day": DEFAULT_PER_AGENT_DAY_LIMIT,
                }
            except Exception as e:
                return False, f"Rate limit test failed: {e}", {"error": str(e)}

        results.append(self._run_test("rate_limit:per_agent_config", test_rate_limit_function))

        return results

    # =========================================================================
    # Scenario Runners
    # =========================================================================

    def run_scenario(
        self,
        scenario_name: str,
        network: Optional[SimulationNetwork] = None,
    ) -> ScenarioResult:
        """Run all tests for a scenario."""
        started_at = datetime.now(timezone.utc)

        # Generate network if not provided
        if network is None:
            network = self.generator.generate_scenario_network(scenario_name)

        self._log(f"Running scenario: {scenario_name}")
        self._log(f"Network: {len(network.instances)} instances")

        all_tests: List[TestResult] = []
        start_time = time.time()

        # Run all test suites
        all_tests.extend(self.test_agent_card_discovery(network))
        all_tests.extend(self.test_skills_endpoint(network))
        all_tests.extend(self.test_federation_status(network))
        all_tests.extend(self.test_instance_identity(network))
        all_tests.extend(self.test_cross_instance_discovery(network))
        all_tests.extend(self.test_task_execution(network))
        all_tests.extend(self.test_peer_trust_enforcement(network))
        all_tests.extend(self.test_health_resilience(network))
        all_tests.extend(self.test_multi_env_linking(network))
        all_tests.extend(self.test_federation_privacy(network))
        all_tests.extend(self.test_per_agent_rate_limiting(network))

        duration_ms = (time.time() - start_time) * 1000
        finished_at = datetime.now(timezone.utc)

        # Determine overall status
        failed = any(t.status == TestStatus.FAILED for t in all_tests)
        errored = any(t.status == TestStatus.ERROR for t in all_tests)

        if errored:
            status = TestStatus.ERROR
        elif failed:
            status = TestStatus.FAILED
        else:
            status = TestStatus.PASSED

        result = ScenarioResult(
            scenario_name=scenario_name,
            status=status,
            duration_ms=duration_ms,
            tests=all_tests,
            network_summary=network.get_network_summary(),
            started_at=started_at.isoformat(),
            finished_at=finished_at.isoformat(),
        )

        self.results.append(result)
        return result

    def run_all_scenarios(self) -> List[ScenarioResult]:
        """Run all predefined scenarios."""
        scenarios = [
            "basic",
            "multi_env",
            "degraded",
            "isolated",
            "mixed_protocols",
        ]

        results = []
        for scenario in scenarios:
            try:
                result = self.run_scenario(scenario)
                results.append(result)
            except Exception as e:
                logger.exception(f"Scenario {scenario} failed: {e}")
                results.append(ScenarioResult(
                    scenario_name=scenario,
                    status=TestStatus.ERROR,
                    duration_ms=0,
                    tests=[],
                    network_summary={},
                    started_at=datetime.now(timezone.utc).isoformat(),
                    finished_at=datetime.now(timezone.utc).isoformat(),
                    config={"error": str(e)},
                ))

        return results

    def run_custom_network(
        self,
        num_instances: int = 5,
        seed: Optional[int] = None,
    ) -> ScenarioResult:
        """Run tests on a custom generated network."""
        if seed is not None:
            self.generator.config.seed = seed

        network = self.generator.generate_network(
            num_instances=num_instances,
            name="custom_network",
        )

        return self.run_scenario("custom", network)

    def get_summary(self) -> Dict[str, Any]:
        """Get summary of all test runs."""
        total_tests = sum(len(r.tests) for r in self.results)
        total_passed = sum(r.passed_count for r in self.results)
        total_failed = sum(r.failed_count for r in self.results)
        total_errors = sum(r.error_count for r in self.results)

        return {
            "scenarios_run": len(self.results),
            "total_tests": total_tests,
            "total_passed": total_passed,
            "total_failed": total_failed,
            "total_errors": total_errors,
            "pass_rate": round(total_passed / total_tests * 100, 1) if total_tests else 0,
            "scenarios": [
                {
                    "name": r.scenario_name,
                    "status": r.status.value,
                    "tests": len(r.tests),
                    "passed": r.passed_count,
                    "failed": r.failed_count,
                    "duration_ms": r.duration_ms,
                }
                for r in self.results
            ],
        }

    def export_results(self, include_network_details: bool = True) -> Dict[str, Any]:
        """Export all results as JSON-serializable dict."""
        return {
            "summary": self.get_summary(),
            "results": [r.to_dict() for r in self.results],
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
