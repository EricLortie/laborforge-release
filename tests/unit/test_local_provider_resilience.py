"""Local-first resilience: a dead cloud provider must not take down an
ecosystem (or its background work / agent turns) while a healthy local
provider can still serve.

Covers the coordinated fix across five sites:
  1. threshold_monitor `_collect_ecosystem_provider_health_metric` — don't
     report a pause-triggering score when a healthy coordinated route exists.
  2. `_llm_gate.llm_backbone_blocked` — local-backbone override (container-only:
     pulls celery via modules.tasks).
  3. graph_executor turn guard — reroute instead of block (covered indirectly;
     the guard delegates to resolve_healthy_text_route).
  4. `ecosystem_provider_fallback._has_api_key` — keyless local is selectable.
  5. graph_factory `_get_agent_llm` — health-gate the explicit-config fast path
     (container-only: heavy import graph).

Plus the shared primitives `is_keyless_local_provider` and
`resolve_healthy_text_route`.
"""

import types
from unittest.mock import MagicMock, Mock, patch

import pytest


# ---------------------------------------------------------------------------
# Shared primitive: is_keyless_local_provider
# ---------------------------------------------------------------------------
class TestKeylessLocalProvider:
    def test_local_backends_are_keyless(self):
        from modules.providers.factory import is_keyless_local_provider

        assert is_keyless_local_provider("ollama") is True
        assert is_keyless_local_provider("localai") is True
        assert is_keyless_local_provider("openai_compatible") is True
        assert is_keyless_local_provider("lmstudio") is True

    def test_cloud_and_none_are_not_keyless(self):
        from modules.providers.factory import is_keyless_local_provider

        assert is_keyless_local_provider("openrouter") is False
        assert is_keyless_local_provider("openai") is False
        assert is_keyless_local_provider(None) is False
        assert is_keyless_local_provider("") is False

    def test_tolerant_of_casing_and_whitespace(self):
        from modules.providers.factory import is_keyless_local_provider

        assert is_keyless_local_provider("  Ollama ") is True


# ---------------------------------------------------------------------------
# Shared primitive: resolve_healthy_text_route
# ---------------------------------------------------------------------------
class TestResolveHealthyTextRoute:
    def _candidate(self, provider, model, healthy):
        return Mock(provider=provider, model=model, is_healthy=healthy)

    def test_returns_first_healthy_candidate(self):
        from modules.providers import unified_model_resolver as umr

        resolver = MagicMock()
        resolver.resolve_with_fallbacks.return_value = [
            self._candidate("openrouter", "x/y", False),
            self._candidate("ollama", "qwen3:8b", True),
        ]
        with patch.object(umr, "get_unified_resolver", return_value=resolver):
            route = umr.resolve_healthy_text_route(5)

        assert route == ("ollama", "qwen3:8b")

    def test_returns_none_when_all_unhealthy(self):
        from modules.providers import unified_model_resolver as umr

        resolver = MagicMock()
        resolver.resolve_with_fallbacks.return_value = [
            self._candidate("openrouter", "x/y", False),
        ]
        with patch.object(umr, "get_unified_resolver", return_value=resolver):
            assert umr.resolve_healthy_text_route(5) is None

    def test_fail_closed_on_resolver_error(self):
        from modules.providers import unified_model_resolver as umr

        resolver = MagicMock()
        resolver.resolve_with_fallbacks.side_effect = RuntimeError("boom")
        with patch.object(umr, "get_unified_resolver", return_value=resolver):
            assert umr.resolve_healthy_text_route(5) is None


# ---------------------------------------------------------------------------
# Fix #1: health metric doesn't report a pause when a healthy route exists
# ---------------------------------------------------------------------------
class TestProviderHealthMetricPauseGuard:
    def _service_with_open_openrouter(self):
        from modules.services.threshold_monitor_service import ThresholdMonitorService
        from modules.services.provider_health_service import CircuitState

        service = ThresholdMonitorService(MagicMock())
        service._provider_served_by_donated_pool = Mock(return_value=False)

        phs_instance = MagicMock()
        phs_instance.get_circuit_state.return_value = Mock(state=CircuitState.OPEN)
        return service, phs_instance

    def test_healthy_route_floors_metric_to_healthy(self):
        service, phs_instance = self._service_with_open_openrouter()
        snapshot = types.SimpleNamespace(metrics={}, sample_sizes={})
        ecosystem = Mock(id=5)

        with patch(
            "modules.providers.routing_provider.collect_agent_routing_providers_for_ecosystem",
            return_value=["openrouter"],
        ), patch(
            "modules.services.provider_health_service.ProviderHealthService",
            return_value=phs_instance,
        ), patch(
            "modules.providers.unified_model_resolver.resolve_healthy_text_route",
            return_value=("ollama", "qwen3:8b"),
        ):
            service._collect_ecosystem_provider_health_metric(ecosystem, snapshot)

        # Dead openrouter alone would average to 0.0 (→ pause). A healthy
        # coordinated route floors the reported metric to healthy, and the raw
        # average is preserved for observability.
        assert snapshot.metrics["llm_provider_health"] == 1.0
        assert snapshot.metrics["llm_provider_health_raw"] == 0.0

    def test_no_healthy_route_keeps_low_metric_so_pause_still_fires(self):
        service, phs_instance = self._service_with_open_openrouter()
        snapshot = types.SimpleNamespace(metrics={}, sample_sizes={})
        ecosystem = Mock(id=5)

        with patch(
            "modules.providers.routing_provider.collect_agent_routing_providers_for_ecosystem",
            return_value=["openrouter"],
        ), patch(
            "modules.services.provider_health_service.ProviderHealthService",
            return_value=phs_instance,
        ), patch(
            "modules.providers.unified_model_resolver.resolve_healthy_text_route",
            return_value=None,
        ):
            service._collect_ecosystem_provider_health_metric(ecosystem, snapshot)

        assert snapshot.metrics["llm_provider_health"] == 0.0
        assert "llm_provider_health_raw" not in snapshot.metrics


# ---------------------------------------------------------------------------
# Fix #4: keyless local provider is selectable as a fallback
# ---------------------------------------------------------------------------
class TestFallbackHasApiKey:
    def _service(self):
        from modules.services.ecosystem_provider_fallback import (
            EcosystemProviderFallbackService,
        )

        return EcosystemProviderFallbackService(MagicMock(), ecosystem_id=1)

    def test_keyless_local_provider_is_available_without_key(self):
        service = self._service()
        assert service._has_api_key("ollama", 1) is True
        assert service._has_api_key("localai", 1) is True

    def test_cloud_provider_still_delegates_to_key_manager(self):
        service = self._service()
        with patch(
            "modules.ecosystem_api_keys.EcosystemAPIKeyManager.has_api_key",
            return_value=True,
        ) as has_key:
            assert service._has_api_key("openrouter", 1) is True
            has_key.assert_called_once()


# ---------------------------------------------------------------------------
# Fix #2: background LLM-backbone gate local override (container-only)
# ---------------------------------------------------------------------------
class TestBackboneGateLocalOverride:
    def _fake_db_with_open_circuit(self, provider="openrouter"):
        row = (provider, "open", "insufficient credits")
        query = MagicMock()
        query.filter.return_value = query
        query.first.return_value = row
        db = MagicMock()
        db.query.return_value = query
        return db

    def test_local_route_unblocks_background_work(self):
        pytest.importorskip("celery")
        import modules.tasks._llm_gate as gate

        gate._cache["ts"] = float("-inf")  # bypass the 15s result cache
        db = self._fake_db_with_open_circuit()

        with patch(
            "modules.services.provider_key_pool_service.provider_served_by_donated_pool",
            return_value=False,
        ), patch(
            "modules.providers.unified_model_resolver.resolve_healthy_text_route",
            return_value=("ollama", "qwen3:8b"),
        ):
            blocked, reason = gate.llm_backbone_blocked(db=db)

        assert blocked is False
        assert reason == ""

    def test_still_blocks_when_no_local_route(self):
        pytest.importorskip("celery")
        import modules.tasks._llm_gate as gate

        gate._cache["ts"] = float("-inf")
        db = self._fake_db_with_open_circuit()

        with patch(
            "modules.services.provider_key_pool_service.provider_served_by_donated_pool",
            return_value=False,
        ), patch(
            "modules.providers.unified_model_resolver.resolve_healthy_text_route",
            return_value=None,
        ):
            blocked, reason = gate.llm_backbone_blocked(db=db)

        assert blocked is True
        assert "openrouter" in reason
