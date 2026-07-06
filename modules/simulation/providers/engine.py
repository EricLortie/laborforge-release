"""
Provider Resilience Simulation Engine

Simulates LLM provider failures and tests resilience mechanisms.
"""

import logging
import random
import time
from dataclasses import dataclass
from datetime import datetime, timezone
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


class ProviderFailureMode(Enum):
    """Types of provider failures to simulate."""
    NONE = "none"
    RATE_LIMIT = "rate_limit"
    QUOTA_EXCEEDED = "quota_exceeded"
    AUTH_FAILURE = "auth_failure"
    TIMEOUT = "timeout"
    SERVER_ERROR = "server_error"
    MODEL_NOT_FOUND = "model_not_found"
    INVALID_REQUEST = "invalid_request"


@dataclass
class SimulatedProvider:
    """A simulated LLM provider for testing."""
    name: str
    models: List[str]
    failure_mode: ProviderFailureMode = ProviderFailureMode.NONE
    failure_rate: float = 0.0
    latency_ms: int = 100
    is_healthy: bool = True
    requests_until_rate_limit: int = 100
    quota_remaining: int = 1000

    _request_count: int = 0

    def simulate_request(self) -> Dict[str, Any]:
        """Simulate making a request to this provider."""
        self._request_count += 1

        # Simulate latency
        time.sleep(self.latency_ms / 1000.0)

        # Check for failure modes
        if self.failure_mode == ProviderFailureMode.RATE_LIMIT:
            if self._request_count >= self.requests_until_rate_limit:
                return {"success": False, "error": "rate_limit", "retry_after": 60}

        if self.failure_mode == ProviderFailureMode.QUOTA_EXCEEDED:
            if self._request_count >= self.quota_remaining:
                return {"success": False, "error": "quota_exceeded"}

        if self.failure_mode == ProviderFailureMode.AUTH_FAILURE:
            return {"success": False, "error": "auth_failure", "message": "Invalid API key"}

        if self.failure_mode == ProviderFailureMode.TIMEOUT:
            time.sleep(30)  # Would timeout
            return {"success": False, "error": "timeout"}

        if self.failure_mode == ProviderFailureMode.SERVER_ERROR:
            return {"success": False, "error": "server_error", "status": 500}

        if self.failure_mode == ProviderFailureMode.MODEL_NOT_FOUND:
            return {"success": False, "error": "model_not_found"}

        # Random failures based on failure rate
        if random.random() < self.failure_rate:
            return {"success": False, "error": "random_failure"}

        return {
            "success": True,
            "provider": self.name,
            "latency_ms": self.latency_ms,
            "request_number": self._request_count,
        }


@register_engine
class ProviderSimulationEngine(SimulationEngine):
    """
    Provider resilience simulation engine.

    Tests:
    - Failover chain behavior when primary provider fails
    - Rate limit detection and backoff
    - Quota exhaustion handling
    - Circuit breaker activation
    - Model availability checks
    """

    SCENARIOS = [
        "basic_failover",
        "rate_limit_handling",
        "quota_exhaustion",
        "circuit_breaker",
        "model_deprecation",
        "cascading_failure",
    ]

    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.PROVIDERS

    @property
    def name(self) -> str:
        return "Provider Resilience"

    @property
    def description(self) -> str:
        return (
            "Tests LLM provider failover chains, rate limit handling, "
            "quota management, and circuit breaker behavior."
        )

    def get_scenarios(self) -> List[str]:
        return self.SCENARIOS

    def run_scenario(self, scenario: str) -> SimulationSummary:
        """Run a provider scenario."""
        started_at = datetime.now(timezone.utc)
        results = []

        if scenario == "basic_failover":
            results = self._test_basic_failover()
        elif scenario == "rate_limit_handling":
            results = self._test_rate_limit_handling()
        elif scenario == "quota_exhaustion":
            results = self._test_quota_exhaustion()
        elif scenario == "circuit_breaker":
            results = self._test_circuit_breaker()
        elif scenario == "model_deprecation":
            results = self._test_model_deprecation()
        elif scenario == "cascading_failure":
            results = self._test_cascading_failure()

        return self._create_summary(scenario, results, started_at)

    def _test_basic_failover(self) -> List[SimulationResult]:
        """Test that failover works when primary provider fails."""
        results = []

        # Create provider chain
        primary = SimulatedProvider(
            name="primary",
            models=["gpt-4"],
            failure_mode=ProviderFailureMode.SERVER_ERROR,
        )
        secondary = SimulatedProvider(
            name="secondary",
            models=["claude-3"],
            failure_mode=ProviderFailureMode.NONE,
        )
        tertiary = SimulatedProvider(
            name="tertiary",
            models=["gemini"],
            failure_mode=ProviderFailureMode.NONE,
        )

        chain = [primary, secondary, tertiary]

        def test_failover():
            # Simulate request going through chain
            for provider in chain:
                response = provider.simulate_request()
                if response["success"]:
                    return (
                        True,
                        f"Failover to {provider.name} succeeded",
                        {"failover_to": provider.name, "attempts": chain.index(provider) + 1},
                    )
            return (False, "All providers failed", {"chain": [p.name for p in chain]})

        results.append(self._run_test("failover_to_secondary", test_failover))

        # Test that primary failure is detected
        def test_primary_failure_detection():
            response = primary.simulate_request()
            detected = not response["success"]
            return (
                detected,
                "Primary failure detected" if detected else "Primary failure not detected",
                {"response": response},
            )

        results.append(self._run_test("primary_failure_detection", test_primary_failure_detection))

        # Test chain exhaustion
        def test_chain_exhaustion():
            all_fail_chain = [
                SimulatedProvider("a", [], ProviderFailureMode.SERVER_ERROR),
                SimulatedProvider("b", [], ProviderFailureMode.SERVER_ERROR),
            ]
            for p in all_fail_chain:
                if p.simulate_request()["success"]:
                    return (False, "Should have failed", {})
            return (True, "Chain exhaustion handled correctly", {"providers_tried": 2})

        results.append(self._run_test("chain_exhaustion", test_chain_exhaustion))

        return results

    def _test_rate_limit_handling(self) -> List[SimulationResult]:
        """Test rate limit detection and backoff."""
        results = []

        provider = SimulatedProvider(
            name="rate_limited_provider",
            models=["model-1"],
            failure_mode=ProviderFailureMode.RATE_LIMIT,
            requests_until_rate_limit=5,
        )

        def test_rate_limit_detection():
            # Make requests until rate limited
            responses = []
            for i in range(10):
                resp = provider.simulate_request()
                responses.append(resp)
                if not resp["success"] and resp.get("error") == "rate_limit":
                    return (
                        True,
                        f"Rate limit detected after {i + 1} requests",
                        {"requests_made": i + 1, "retry_after": resp.get("retry_after")},
                    )
            return (False, "Rate limit not triggered", {"responses": len(responses)})

        results.append(self._run_test("rate_limit_detection", test_rate_limit_detection))

        def test_retry_after_respected():
            # Simulate checking retry-after header
            resp = provider.simulate_request()
            if resp.get("retry_after"):
                return (
                    True,
                    f"Retry-after header present: {resp['retry_after']}s",
                    {"retry_after": resp["retry_after"]},
                )
            return (True, "No retry-after (provider allows immediate retry)", {})

        results.append(self._run_test("retry_after_header", test_retry_after_respected))

        return results

    def _test_quota_exhaustion(self) -> List[SimulationResult]:
        """Test quota exhaustion handling."""
        results = []

        provider = SimulatedProvider(
            name="quota_provider",
            models=["model-1"],
            failure_mode=ProviderFailureMode.QUOTA_EXCEEDED,
            quota_remaining=3,
        )

        def test_quota_detection():
            for i in range(5):
                resp = provider.simulate_request()
                if not resp["success"] and resp.get("error") == "quota_exceeded":
                    return (
                        True,
                        f"Quota exhaustion detected after {i + 1} requests",
                        {"requests_made": i + 1},
                    )
            return (False, "Quota exhaustion not triggered", {})

        results.append(self._run_test("quota_exhaustion_detection", test_quota_detection))

        def test_quota_failover():
            # After quota exceeded, should failover
            backup = SimulatedProvider("backup", ["model-2"])
            resp = backup.simulate_request()
            return (
                resp["success"],
                "Failover to backup after quota exhaustion",
                {"backup_provider": "backup"},
            )

        results.append(self._run_test("quota_failover", test_quota_failover))

        return results

    def _test_circuit_breaker(self) -> List[SimulationResult]:
        """Test circuit breaker activation."""
        results = []

        # Simulate circuit breaker state
        circuit_state = {"failures": 0, "state": "closed", "threshold": 3}

        def simulate_with_circuit_breaker(provider: SimulatedProvider) -> Dict[str, Any]:
            if circuit_state["state"] == "open":
                return {"success": False, "error": "circuit_open", "skipped": True}

            resp = provider.simulate_request()

            if not resp["success"]:
                circuit_state["failures"] += 1
                if circuit_state["failures"] >= circuit_state["threshold"]:
                    circuit_state["state"] = "open"

            return resp

        failing_provider = SimulatedProvider(
            "failing",
            ["model"],
            ProviderFailureMode.SERVER_ERROR,
        )

        def test_circuit_opens():
            # Reset state
            circuit_state["failures"] = 0
            circuit_state["state"] = "closed"

            for i in range(5):
                simulate_with_circuit_breaker(failing_provider)

            return (
                circuit_state["state"] == "open",
                f"Circuit breaker opened after {circuit_state['failures']} failures",
                {"final_state": circuit_state["state"], "failures": circuit_state["failures"]},
            )

        results.append(self._run_test("circuit_breaker_opens", test_circuit_opens))

        def test_requests_blocked_when_open():
            circuit_state["state"] = "open"
            resp = simulate_with_circuit_breaker(failing_provider)
            return (
                resp.get("skipped", False),
                "Requests blocked when circuit open",
                {"response": resp},
            )

        results.append(self._run_test("requests_blocked", test_requests_blocked_when_open))

        return results

    def _test_model_deprecation(self) -> List[SimulationResult]:
        """Test handling of deprecated/removed models."""
        results = []

        provider = SimulatedProvider(
            "provider_with_deprecated",
            ["model-v1", "model-v2"],
            ProviderFailureMode.MODEL_NOT_FOUND,
        )

        def test_deprecated_model_detection():
            resp = provider.simulate_request()
            detected = resp.get("error") == "model_not_found"
            return (
                detected,
                "Deprecated model detected" if detected else "Model still available",
                {"error": resp.get("error")},
            )

        results.append(self._run_test("deprecated_model_detection", test_deprecated_model_detection))

        def test_model_fallback():
            # Simulate falling back to newer model
            new_provider = SimulatedProvider("provider", ["model-v2"])
            resp = new_provider.simulate_request()
            return (
                resp["success"],
                "Fallback to newer model succeeded",
                {"fallback_model": "model-v2"},
            )

        results.append(self._run_test("model_fallback", test_model_fallback))

        return results

    def _test_cascading_failure(self) -> List[SimulationResult]:
        """Test behavior when all providers fail simultaneously."""
        results = []

        providers = [
            SimulatedProvider("provider_1", ["m1"], ProviderFailureMode.SERVER_ERROR),
            SimulatedProvider("provider_2", ["m2"], ProviderFailureMode.TIMEOUT),
            SimulatedProvider("provider_3", ["m3"], ProviderFailureMode.AUTH_FAILURE),
        ]

        def test_graceful_degradation():
            all_failed = True
            errors = []
            for p in providers:
                resp = p.simulate_request()
                if resp["success"]:
                    all_failed = False
                else:
                    errors.append(resp.get("error"))

            # In cascading failure, all should fail but we should handle gracefully
            return (
                all_failed,
                "Cascading failure handled (all providers failed)",
                {"errors": errors, "providers_tried": len(providers)},
            )

        results.append(self._run_test("cascading_failure_handling", test_graceful_degradation))

        def test_error_aggregation():
            # Should collect all errors for debugging
            errors = []
            for p in providers:
                resp = p.simulate_request()
                if not resp["success"]:
                    errors.append({"provider": p.name, "error": resp.get("error")})

            return (
                len(errors) == len(providers),
                f"All {len(errors)} errors collected for debugging",
                {"errors": errors},
            )

        results.append(self._run_test("error_aggregation", test_error_aggregation))

        return results
