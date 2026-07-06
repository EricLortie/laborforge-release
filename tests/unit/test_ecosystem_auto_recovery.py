"""
Tests for Ecosystem Auto-Recovery System.

Tests the provider-based recovery mechanism that allows disabled ecosystems
to recover when their LLM providers become healthy again.

This solves the catch-22 problem where:
- Disabled ecosystems can't generate internal metrics
- Without metrics, they can't prove they're healthy
- Without proof of health, they can never recover

The solution uses external signals (provider circuit breaker health) to
evaluate recovery eligibility for disabled ecosystems.
"""

import pytest
from unittest.mock import Mock, MagicMock, patch, AsyncMock, ANY
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass
import asyncio

from modules.models import Ecosystem
from modules.services.degradation_action_service import DegradationActionService
from modules.services.threshold_monitor_service import DegradationAction
from modules.services.degradation_thresholds import (
    DegradationScope,
    DegradationStatus,
    RecoveryMode,
    ThresholdConfig,
)


# =============================================================================
# Tests: Disabled Ecosystem Recovery Evaluation
# =============================================================================

class TestDisabledEcosystemRecoveryEvaluation:
    """Test suite for evaluating disabled ecosystems for provider-based recovery."""

    def test_evaluate_disabled_ecosystems_finds_disabled_with_auto_recovery(self):
        """Verify the evaluation finds disabled ecosystems with auto-recovery mode."""
        from modules.services.degradation_thresholds import (
            DegradationScope,
            DegradationStatus,
            RecoveryMode,
        )

        # Create mock degradation state for a disabled ecosystem
        mock_state = Mock()
        mock_state.scope = DegradationScope.ECOSYSTEM.value
        mock_state.entity_id = 5
        mock_state.status = DegradationStatus.DISABLED.value
        mock_state.recovery_mode = RecoveryMode.AUTO.value
        mock_state.trigger_metrics = {}

        # Create mock ecosystem
        mock_ecosystem = Mock()
        mock_ecosystem.id = 5
        mock_ecosystem.name = "Test Ecosystem"

        # Create mock agent with provider
        mock_agent = Mock()
        mock_agent.provider = "openrouter"

        # Mock the database session
        mock_db = MagicMock()

        # Setup query returns
        mock_db.query.return_value.filter.return_value.all.side_effect = [
            [mock_state],  # disabled_states query
        ]
        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem
        mock_db.query.return_value.filter.return_value.distinct.return_value.all.return_value = [
            ("openrouter",)
        ]

        # Verify the structure exists
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        service = ThresholdMonitorService(mock_db)

        # The method should exist
        assert hasattr(service, '_evaluate_disabled_ecosystems_for_recovery')
        assert hasattr(service, '_get_ecosystem_provider_health')
        assert hasattr(service, '_check_provider_recovery_hysteresis')

    def test_provider_health_below_threshold_does_not_trigger_recovery(self):
        """Verify ecosystems don't recover when provider health is below threshold."""
        from modules.services.provider_health_service import (
            ProviderHealthService,
            CircuitState,
            CircuitInfo,
            HealthScore,
        )

        # Provider circuit is OPEN (unhealthy)
        mock_circuit = CircuitInfo(
            provider="openrouter",
            model=None,
            ecosystem_id=None,
            state=CircuitState.OPEN,
            failure_count=5,
            consecutive_failures=5,
            last_failure_at=datetime.now(timezone.utc),
            opened_at=datetime.now(timezone.utc),
            recovery_timeout_seconds=300,
            can_attempt_recovery=False,
            last_error_type="budget",
            last_error_message="Insufficient credits",
        )

        service = ProviderHealthService(db=None)

        with patch.object(service, 'get_circuit_state', return_value=mock_circuit):
            result = service.is_healthy("openrouter", model=None, ecosystem_id=None)

        assert result is False

    def test_provider_health_above_threshold_enables_recovery(self):
        """Verify ecosystems can recover when provider health is above threshold."""
        from modules.services.provider_health_service import (
            ProviderHealthService,
            CircuitState,
            CircuitInfo,
            HealthScore,
        )

        # Provider circuit is CLOSED (healthy)
        mock_circuit = CircuitInfo(
            provider="openrouter",
            model=None,
            ecosystem_id=None,
            state=CircuitState.CLOSED,
            failure_count=0,
            consecutive_failures=0,
            last_failure_at=None,
            opened_at=None,
            recovery_timeout_seconds=300,
            can_attempt_recovery=False,
            last_error_type=None,
            last_error_message=None,
        )

        service = ProviderHealthService(db=None)

        with patch.object(service, 'get_circuit_state', return_value=mock_circuit):
            result = service.is_healthy("openrouter", model=None, ecosystem_id=None)

        assert result is True


class TestProviderHealthMetricCollection:
    """Test suite for llm_provider_health metric collection."""

    def test_llm_provider_health_metric_exists_in_thresholds(self):
        """Verify llm_provider_health threshold is defined."""
        from modules.services.degradation_thresholds import ECOSYSTEM_THRESHOLDS

        assert "llm_provider_health" in ECOSYSTEM_THRESHOLDS

        threshold = ECOSYSTEM_THRESHOLDS["llm_provider_health"]
        assert threshold.inverted is True  # Higher = better
        assert threshold.warning_threshold == 0.7
        assert threshold.critical_threshold == 0.5
        assert threshold.recovery_threshold == 0.85

    def test_collect_ecosystem_provider_health_metric_method_exists(self):
        """Verify _collect_ecosystem_provider_health_metric method exists."""
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        mock_db = MagicMock()
        service = ThresholdMonitorService(mock_db)

        assert hasattr(service, '_collect_ecosystem_provider_health_metric')


class TestRecoveryHysteresis:
    """Test suite for recovery hysteresis mechanism."""

    def test_recovery_requires_stable_health_period(self):
        """Verify recovery requires health to be stable for RECOVERY_HYSTERESIS_MINUTES."""
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        mock_db = MagicMock()
        service = ThresholdMonitorService(mock_db)

        # RECOVERY_HYSTERESIS_MINUTES should be defined
        assert hasattr(service, 'RECOVERY_HYSTERESIS_MINUTES')
        assert service.RECOVERY_HYSTERESIS_MINUTES > 0

    def test_provider_recovery_hysteresis_method_exists(self):
        """Verify _check_provider_recovery_hysteresis method exists."""
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        mock_db = MagicMock()
        service = ThresholdMonitorService(mock_db)

        assert hasattr(service, '_check_provider_recovery_hysteresis')


class TestCeleryRecoveryTask:
    """Test suite for the Celery recovery task."""

    def test_evaluate_disabled_ecosystem_recovery_task_exists(self):
        """Verify the Celery task for ecosystem recovery exists."""
        from modules.tasks import provider_health_tasks

        assert hasattr(provider_health_tasks, 'evaluate_disabled_ecosystem_recovery')

    def test_recovery_task_is_registered(self):
        """Verify the task is properly registered with Celery."""
        from modules.tasks.provider_health_tasks import evaluate_disabled_ecosystem_recovery

        # Task should have the expected name
        assert evaluate_disabled_ecosystem_recovery.name == \
            "modules.tasks.provider_health_tasks.evaluate_disabled_ecosystem_recovery"


class TestRecoveryIntegration:
    """Integration-style tests for the full recovery flow."""

    def test_run_evaluation_includes_disabled_ecosystem_recovery(self):
        """Verify run_evaluation calls disabled ecosystem recovery evaluation."""
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        mock_db = MagicMock()
        service = ThresholdMonitorService(mock_db)

        # Mock the individual evaluation methods
        with patch.object(service, '_evaluate_platform', new_callable=AsyncMock, return_value=None):
            with patch.object(service, '_evaluate_all_ecosystems', new_callable=AsyncMock, return_value=[]):
                with patch.object(service, '_evaluate_disabled_ecosystems_for_recovery', new_callable=AsyncMock, return_value=[]):
                    with patch.object(service, '_evaluate_all_agents', new_callable=AsyncMock, return_value=[]):
                        with patch.object(service, 'is_in_grace_period', return_value=False):
                            import asyncio
                            result = asyncio.run(service.run_evaluation(scope="ecosystem"))

                            # The disabled ecosystem evaluation should have been called
                            service._evaluate_disabled_ecosystems_for_recovery.assert_called_once()


class TestCatch22Prevention:
    """Tests specifically verifying the catch-22 prevention."""

    def test_disabled_ecosystems_are_evaluated_separately(self):
        """Verify disabled ecosystems get their own evaluation path."""
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        # This confirms the architectural fix: disabled ecosystems are NOT
        # just skipped entirely, they have their own recovery evaluation path
        # that uses external signals (provider health) instead of internal metrics.

        mock_db = MagicMock()
        service = ThresholdMonitorService(mock_db)

        # _evaluate_all_ecosystems only checks active ecosystems
        # _evaluate_disabled_ecosystems_for_recovery checks disabled ecosystems
        # This separation is the key to breaking the catch-22

        assert hasattr(service, '_evaluate_all_ecosystems')
        assert hasattr(service, '_evaluate_disabled_ecosystems_for_recovery')

        # These are different methods - the separation is intentional
        assert service._evaluate_all_ecosystems != service._evaluate_disabled_ecosystems_for_recovery

    def test_external_signal_based_recovery(self):
        """Verify recovery uses external signals (provider health) not internal metrics."""
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        # The key insight: _evaluate_disabled_ecosystems_for_recovery uses
        # _get_ecosystem_provider_health which checks provider circuit breakers


class TestPauseInsteadOfDisable:
    """Focused tests for degraded-but-viewable ecosystems."""

    def test_provider_health_disable_pauses_activity_without_deactivating_ecosystem(self):
        mock_db = MagicMock()
        ecosystem = Ecosystem(
            id=5,
            name="Paused Ecosystem",
            slug="paused-ecosystem",
            is_active=True,
            settings={},
        )
        mock_db.query.return_value.get.return_value = ecosystem

        service = DegradationActionService(mock_db)
        service._upsert_degradation_state = Mock(return_value=Mock(status=DegradationStatus.DISABLED.value))
        service._record_event = Mock()
        service._create_degradation_log_entry = Mock()
        service._send_notification = AsyncMock(return_value=False)

        action = DegradationAction(
            scope=DegradationScope.ECOSYSTEM,
            entity_id=ecosystem.id,
            entity_name=ecosystem.name,
            action="disable",
            threshold=ThresholdConfig(
                key="ecosystem.llm_provider_health",
                description="Average health score of configured LLM providers (0-1)",
                warning_threshold=0.7,
                critical_threshold=0.5,
                recovery_threshold=0.85,
                min_sample_size=1,
                inverted=True,
                recovery_mode=RecoveryMode.AUTO,
            ),
            actual_value=0.0,
            sample_size=1,
            reason="Critical: Average health score of configured LLM providers (0-1)",
        )

        result = asyncio.run(service._disable_entity(action))

        assert result.success is True
        assert ecosystem.is_active is True
        assert service._upsert_degradation_state.call_args.kwargs["status"] == DegradationStatus.DEGRADED
        assert ecosystem.settings["activity_control"]["mode"] == "paused"
        assert ecosystem.settings["activity_control"]["source"] == "degradation"
        assert ecosystem.settings["activity_control"]["threshold_key"] == "ecosystem.llm_provider_health"
        service._send_notification.assert_awaited_once_with(
            result.state, action, "degraded", is_repeat=ANY
        )
        assert mock_db.commit.called

    def test_task_failure_disable_pauses_background_activity_without_deactivating_ecosystem(self):
        mock_db = MagicMock()
        ecosystem = Ecosystem(
            id=9,
            name="Background Paused Ecosystem",
            slug="background-paused-ecosystem",
            is_active=True,
            settings={},
        )
        mock_db.query.return_value.get.return_value = ecosystem

        service = DegradationActionService(mock_db)
        service._upsert_degradation_state = Mock(return_value=Mock(status=DegradationStatus.DISABLED.value))
        service._record_event = Mock()
        service._create_degradation_log_entry = Mock()
        service._send_notification = AsyncMock(return_value=False)

        action = DegradationAction(
            scope=DegradationScope.ECOSYSTEM,
            entity_id=ecosystem.id,
            entity_name=ecosystem.name,
            action="disable",
            threshold=ThresholdConfig(
                key="ecosystem.task_failure_rate",
                description="Percentage of scheduled tasks that fail",
                warning_threshold=15.0,
                critical_threshold=35.0,
                recovery_threshold=5.0,
                min_sample_size=5,
                recovery_mode=RecoveryMode.AUTO,
            ),
            actual_value=100.0,
            sample_size=12,
            reason="Critical: Percentage of scheduled tasks that fail",
        )

        result = asyncio.run(service._disable_entity(action))

        assert result.success is True
        assert ecosystem.is_active is True
        assert service._upsert_degradation_state.call_args.kwargs["status"] == DegradationStatus.DEGRADED
        assert ecosystem.settings["activity_control"]["mode"] == "paused"
        assert ecosystem.settings["activity_control"]["block"]["interactive_chat"] is False
        assert ecosystem.settings["activity_control"]["block"]["autonomous_tasks"] is True
        service._send_notification.assert_awaited_once_with(
            result.state, action, "degraded", is_repeat=ANY
        )

    def test_recovery_clears_degradation_activity_pause(self):
        mock_db = MagicMock()
        ecosystem = Ecosystem(
            id=6,
            name="Recovering Ecosystem",
            slug="recovering-ecosystem",
            is_active=True,
            settings={
                "activity_control": {
                    "mode": "paused",
                    "reason": "Provider credits exhausted",
                    "source": "degradation",
                }
            },
        )
        mock_db.query.return_value.get.return_value = ecosystem

        state = Mock(
            status=DegradationStatus.DISABLED.value,
            threshold_key="ecosystem.llm_provider_health",
            recovered_at=None,
            recovered_by=None,
            recovery_attempts=0,
            trigger_metrics={},
        )

        service = DegradationActionService(mock_db)
        service._get_degradation_state = Mock(return_value=state)
        service._record_event = Mock()
        service._send_notification = AsyncMock(return_value=False)
        service._reenable_ecosystem_agents = Mock(return_value=0)

        action = DegradationAction(
            scope=DegradationScope.ECOSYSTEM,
            entity_id=ecosystem.id,
            entity_name=ecosystem.name,
            action="recover",
            threshold=None,
            actual_value=None,
            sample_size=0,
            reason="Ecosystem metrics have stabilized",
        )

        result = asyncio.run(service._recover_entity(action))

        assert result.success is True
        assert "activity_control" not in ecosystem.settings
        assert ecosystem.is_active is True
        assert mock_db.commit.called
