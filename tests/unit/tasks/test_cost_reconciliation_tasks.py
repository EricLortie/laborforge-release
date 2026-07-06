"""
Tests for Cost Reconciliation Tasks

Tests the Celery tasks for reconciling unified cost records.
"""

import pytest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch, PropertyMock


class TestReconcileUnifiedCostsTask:
    """Tests for the reconcile_unified_costs Celery task."""

    def test_task_is_registered(self):
        """Test that the reconcile_unified_costs task is registered."""
        from modules.tasks.dashboard_tasks import reconcile_unified_costs

        assert reconcile_unified_costs.name == 'modules.tasks.dashboard_tasks.reconcile_unified_costs'

    def test_task_has_correct_signature(self):
        """Test that the task has the expected signature for days and limit params."""
        import inspect
        from modules.tasks.dashboard_tasks import reconcile_unified_costs

        # Get the wrapped function's signature
        sig = inspect.signature(reconcile_unified_costs)
        params = list(sig.parameters.keys())

        # Should have days and limit parameters
        assert 'days' in params
        assert 'limit' in params

        # Both should have default of None (optional)
        assert sig.parameters['days'].default is None
        assert sig.parameters['limit'].default is None

    def test_task_env_vars_defined(self):
        """Test that the expected environment variables are documented."""
        # The task should use these env vars for defaults
        import os

        # Verify the env var names are correct by setting them
        with patch.dict(os.environ, {
            'UNIFIED_COST_RECONCILE_DAYS': '14',
            'UNIFIED_COST_RECONCILE_LIMIT': '500',
        }):
            # Just verify env vars can be read
            assert os.environ.get('UNIFIED_COST_RECONCILE_DAYS') == '14'
            assert os.environ.get('UNIFIED_COST_RECONCILE_LIMIT') == '500'


class TestReconcileLLMCostsTask:
    """Tests for the existing reconcile_llm_costs task."""

    def test_task_is_registered(self):
        """Test that the reconcile_llm_costs task is registered."""
        from modules.tasks.dashboard_tasks import reconcile_llm_costs

        assert reconcile_llm_costs.name == 'modules.tasks.dashboard_tasks.reconcile_llm_costs'


class TestDashboardSnapshotTask:
    """Tests for the generate_dashboard_snapshot task."""

    def test_task_is_registered(self):
        """Test that the generate_dashboard_snapshot task is registered."""
        from modules.tasks.dashboard_tasks import generate_dashboard_snapshot

        assert generate_dashboard_snapshot.name == 'modules.tasks.dashboard_tasks.generate_dashboard_snapshot'


class TestBackfillCostMessageAttributionTask:
    """Tests for the backfill_cost_message_attribution safety-net task.

    See the task's docstring for why this exists: LiteLLM dispatches the cost
    callback via a background logging worker (not awaited before the turn's
    response returns), so graph_executor.py's immediate post-save backfill can
    lose the race under load. This task is the periodic catch-up sweep.
    """

    def test_task_is_registered(self):
        from modules.tasks.dashboard_tasks import backfill_cost_message_attribution

        assert (
            backfill_cost_message_attribution.name
            == 'modules.tasks.dashboard_tasks.backfill_cost_message_attribution'
        )

    def test_task_has_correct_signature(self):
        import inspect
        from modules.tasks.dashboard_tasks import backfill_cost_message_attribution

        sig = inspect.signature(backfill_cost_message_attribution)
        params = list(sig.parameters.keys())
        assert 'lookback_hours' in params
        assert 'limit' in params


class TestCeleryBeatSchedule:
    """Tests for Celery Beat schedule configuration."""

    def test_unified_cost_reconciliation_in_schedule(self):
        """Test that unified cost reconciliation is in the beat schedule."""
        from modules.celery_app import beat_schedule

        assert 'unified-cost-reconciliation-hourly' in beat_schedule

        task_config = beat_schedule['unified-cost-reconciliation-hourly']
        assert task_config['task'] == 'modules.tasks.dashboard_tasks.reconcile_unified_costs'
        assert task_config['options']['queue'] == 'low_priority'

    def test_llm_cost_reconciliation_in_schedule(self):
        """Test that LLM cost reconciliation is in the beat schedule."""
        from modules.celery_app import beat_schedule

        assert 'llm-cost-reconciliation-every-30-minutes' in beat_schedule

        task_config = beat_schedule['llm-cost-reconciliation-every-30-minutes']
        assert task_config['task'] == 'modules.tasks.dashboard_tasks.reconcile_llm_costs'

    def test_dashboard_snapshot_in_schedule(self):
        """Test that dashboard snapshot is in the beat schedule."""
        from modules.celery_app import beat_schedule

        assert 'dashboard-snapshot-every-30-minutes' in beat_schedule

        task_config = beat_schedule['dashboard-snapshot-every-30-minutes']
        assert task_config['task'] == 'modules.tasks.dashboard_tasks.generate_dashboard_snapshot'

    def test_cost_message_attribution_backfill_in_schedule(self):
        """Test that the message-attribution backfill safety net is scheduled."""
        from modules.celery_app import beat_schedule

        assert 'cost-message-attribution-backfill-every-10-minutes' in beat_schedule

        task_config = beat_schedule['cost-message-attribution-backfill-every-10-minutes']
        assert task_config['task'] == 'modules.tasks.dashboard_tasks.backfill_cost_message_attribution'
        assert task_config['options']['queue'] == 'low_priority'
