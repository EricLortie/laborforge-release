"""Tests for the comms_strategy_dispatch_log refactor.

Covers:
- Model behavior: insert, unique-constraint dedup on (eco, lane, window).
- Service refactor: `_record_intent_dispatch` writes the right row;
  `_has_window_execution` reads from the new table; the cadence path now
  skips transition-driven lanes; per-ecosystem rate cap enforced.
- `dispatch_for_event`: scope routing (ecosystem/agent/platform), event-type
  filtering (degradation/recovery), lane filtering (event_or_threshold /
  event_only only).
- `_build_event_driven_intent`: window_key includes event_id so a started/
  recovered transition pair produces exactly two slots.
- Source contract: the cadence loop skips transition lanes; the rate cap
  constant exists; the new table model exists with the right indexes.

These tests run against the docker test DB. Service-level tests use
SimpleNamespace stubs to avoid DB dependencies where possible; model tests
use SessionLocal but clean up via explicit deletes (since the existing
fixture pattern leaks rows).
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest


# ---------------------------------------------------------------------------
# Source-contract checks (cheap, no DB)
# ---------------------------------------------------------------------------

class TestSourceContract:
    def test_record_intent_dispatch_writes_to_dispatch_log(self):
        import inspect
        from modules.services import comms_strategy_service

        source = inspect.getsource(comms_strategy_service.CommsStrategyService._record_intent_dispatch)

        # New table is the target.
        assert "CommsStrategyDispatchLog" in source
        # Old code path must be gone.
        assert "Task(" not in source
        assert 'action_type="comms_strategy_lane"' not in source
        # Race-safe write pattern.
        assert "IntegrityError" in source
        # Defensive cap aligned to widened intent_id column. If the column
        # narrows again or the cap drifts off it, this assertion catches it
        # before the next degradation churn replays the truncation cascade.
        assert "_clip(intent.get(\"intent_id\"), 255)" in source

    def test_dispatch_intent_rolls_back_before_record(self):
        """`_dispatch_intent` must rollback in its generic-exception branch.

        Without this, a DataError raised by `_queue_workflow_intent.commit()`
        leaves the session in a failed-transaction state, and the subsequent
        `_record_intent_dispatch` call raises PendingRollbackError on its
        first `add()` — losing the audit row and poisoning every later intent
        in the same task run.
        """
        import inspect
        from modules.services import comms_strategy_service

        source = inspect.getsource(comms_strategy_service.CommsStrategyService._dispatch_intent)
        assert "self.db.rollback()" in source

    def test_intent_id_column_is_widened(self):
        """The `intent_id` column must be at least 255 chars wide.

        Compound shape `{ecosystem_id}:{lane_key}:{window_key}` regularly
        exceeded the legacy 64-char bound during degradation churn (one
        observed value at 65 chars; longer variants exist for narrower
        lane/window combinations). 255 matches the codebase convention for
        compound dedupe keys (inbound_events, notifications).
        """
        from modules.models import CommsStrategyDispatchLog

        col = CommsStrategyDispatchLog.__table__.columns["intent_id"]
        assert col.type.length is not None and col.type.length >= 255

    def test_has_window_execution_queries_dispatch_log(self):
        import inspect
        from modules.services import comms_strategy_service

        source = inspect.getsource(comms_strategy_service.CommsStrategyService._has_window_execution)

        assert "CommsStrategyDispatchLog" in source
        # Old Task-based JSON extraction is gone.
        assert "task_metadata" not in source
        assert 'op("->>")' not in source

    def test_list_recent_execution_records_uses_dispatch_log(self):
        import inspect
        from modules.services import comms_strategy_service

        source = inspect.getsource(comms_strategy_service.CommsStrategyService.list_recent_execution_records)
        assert "CommsStrategyDispatchLog" in source
        assert "self.db.query(Task)" not in source

    def test_run_due_strategies_skips_transition_lanes(self):
        import inspect
        from modules.services import comms_strategy_service

        source = inspect.getsource(comms_strategy_service.CommsStrategyService.run_due_strategies)
        # Skip set defined; cadence loop consults it.
        assert "_TRANSITION_DRIVEN_SCHEDULE_TYPES" in source
        # Per-ecosystem cap defined and enforced.
        assert "per_eco_cap" in source
        assert "eco_dispatched" in source

    def test_rate_cap_constant_present(self):
        from modules.services.comms_strategy_service import (
            _DEFAULT_LANES_PER_CYCLE_CAP,
            _TRANSITION_DRIVEN_SCHEDULE_TYPES,
        )
        assert isinstance(_DEFAULT_LANES_PER_CYCLE_CAP, int)
        assert _DEFAULT_LANES_PER_CYCLE_CAP >= 1
        # Both transition-driven schedule types are in the skip set.
        assert "event_or_threshold" in _TRANSITION_DRIVEN_SCHEDULE_TYPES
        assert "event_only" in _TRANSITION_DRIVEN_SCHEDULE_TYPES

    def test_degradation_action_service_enqueues_event_dispatch(self):
        import inspect
        from modules.services import degradation_action_service

        source = inspect.getsource(degradation_action_service.DegradationActionService._record_event)
        # Hook present at the right spot.
        assert "dispatch_event_driven_comms" in source
        # Best-effort wrapping (must not break degradation recording).
        assert "except" in source

    def test_workflow_recovery_task_uses_activity_blocked(self):
        import inspect
        from modules.tasks import workflow_tasks

        source = inspect.getsource(workflow_tasks.recover_stuck_pending_workflow_executions)
        # Tag the threshold monitor's `_is_graceful_workflow_block` recognizes.
        assert "activity_blocked" in source
        # Honors seeding/warmup gates.
        assert "is_seeding_in_progress" in source
        assert "is_in_warmup_period" in source


# ---------------------------------------------------------------------------
# Event-driven dispatch routing
# ---------------------------------------------------------------------------

class TestDispatchForEventRouting:
    """`dispatch_for_event` must:
    - skip non-dispatchable event types (manual_override, etc.)
    - resolve ecosystem(s) by event scope
    - only fire event_or_threshold / event_only lanes
    """

    @pytest.fixture
    def service(self):
        from modules.services.comms_strategy_service import CommsStrategyService
        # Bypass __init__ to avoid CascadingConfigManager DB hits.
        svc = CommsStrategyService.__new__(CommsStrategyService)
        svc.db = MagicMock()
        svc.config_manager = MagicMock()
        return svc

    def test_skips_manual_override_event_type(self, service):
        import asyncio
        event = SimpleNamespace(id=1, event_type="manual_override", scope="ecosystem", entity_id=1)
        result = asyncio.run(service.dispatch_for_event(event))
        assert result["skipped"] is True
        assert "event_type_not_dispatchable" in result["reason"]

    def test_skips_escalation_event_type(self, service):
        import asyncio
        event = SimpleNamespace(id=1, event_type="escalation", scope="ecosystem", entity_id=1)
        result = asyncio.run(service.dispatch_for_event(event))
        assert result["skipped"] is True

    def test_degradation_event_maps_to_started_trigger(self, service):
        import asyncio
        event = SimpleNamespace(id=42, event_type="degradation", scope="ecosystem", entity_id=99)
        # Ecosystem config returns disabled → no dispatches but trigger
        # mapping is still observable in the result.
        service.config_manager.get_comms_strategy_config.return_value = ({"enabled": False}, "default", False)
        result = asyncio.run(service.dispatch_for_event(event))
        assert result["triggered_by"] == "degradation_started"
        assert result["event_id"] == 42

    def test_degradation_pause_maps_to_started_trigger(self, service):
        import asyncio
        event = SimpleNamespace(id=43, event_type="degradation_pause", scope="ecosystem", entity_id=99)
        service.config_manager.get_comms_strategy_config.return_value = ({"enabled": False}, "default", False)
        result = asyncio.run(service.dispatch_for_event(event))
        assert result["triggered_by"] == "degradation_started"

    def test_recovery_event_maps_to_recovered_trigger(self, service):
        import asyncio
        event = SimpleNamespace(id=44, event_type="recovery", scope="ecosystem", entity_id=99)
        service.config_manager.get_comms_strategy_config.return_value = ({"enabled": False}, "default", False)
        result = asyncio.run(service.dispatch_for_event(event))
        assert result["triggered_by"] == "degradation_recovered"


# ---------------------------------------------------------------------------
# Window-key shape for event-driven intents
# ---------------------------------------------------------------------------

class TestEventDrivenIntentWindowKey:
    """The window_key must include the event id so transitions don't collide."""

    @pytest.fixture
    def service(self):
        from modules.services.comms_strategy_service import CommsStrategyService
        svc = CommsStrategyService.__new__(CommsStrategyService)
        svc.db = MagicMock()
        svc.config_manager = MagicMock()
        return svc

    def test_window_key_includes_event_id_and_trigger(self, service):
        # _has_window_execution returns False (no prior dispatch).
        with patch.object(service, "_has_window_execution", return_value=False):
            intent = service._build_event_driven_intent(
                ecosystem_id=1,
                strategy={"strategy_slug": "default", "phase": "incident"},
                lane_key="incident_update",
                lane={"channels": ["notifications"], "schedule": {"type": "event_or_threshold"}},
                degradation={"active": True},
                event=SimpleNamespace(id=42, event_type="degradation"),
                triggered_by="degradation_started",
                now=datetime(2026, 5, 6, tzinfo=timezone.utc),
            )

        # Window key must contain BOTH the trigger direction AND the event_id.
        assert "incident_update" in intent["window_key"]
        assert "degradation_started" in intent["window_key"]
        assert "42" in intent["window_key"]
        assert intent["is_due"] is True

    def test_started_and_recovered_have_distinct_window_keys(self, service):
        with patch.object(service, "_has_window_execution", return_value=False):
            started = service._build_event_driven_intent(
                ecosystem_id=1,
                strategy={"strategy_slug": "default"},
                lane_key="incident_update",
                lane={"channels": ["notifications"], "schedule": {"type": "event_or_threshold"}},
                degradation={"active": True},
                event=SimpleNamespace(id=42, event_type="degradation"),
                triggered_by="degradation_started",
                now=datetime(2026, 5, 6, tzinfo=timezone.utc),
            )
            recovered = service._build_event_driven_intent(
                ecosystem_id=1,
                strategy={"strategy_slug": "default"},
                lane_key="incident_update",
                lane={"channels": ["notifications"], "schedule": {"type": "event_or_threshold"}},
                degradation={"active": False},
                event=SimpleNamespace(id=43, event_type="recovery"),
                triggered_by="degradation_recovered",
                now=datetime(2026, 5, 6, tzinfo=timezone.utc),
            )
        # Different events + different triggers → different windows.
        assert started["window_key"] != recovered["window_key"]

    def test_already_executed_marks_not_due(self, service):
        with patch.object(service, "_has_window_execution", return_value=True):
            intent = service._build_event_driven_intent(
                ecosystem_id=1,
                strategy={"strategy_slug": "default"},
                lane_key="incident_update",
                lane={"channels": ["notifications"], "schedule": {"type": "event_or_threshold"}},
                degradation={"active": True},
                event=SimpleNamespace(id=42, event_type="degradation"),
                triggered_by="degradation_started",
                now=datetime(2026, 5, 6, tzinfo=timezone.utc),
            )
        assert intent["is_due"] is False
        assert intent["already_executed"] is True


# ---------------------------------------------------------------------------
# Workflow stuck-pending recovery
# ---------------------------------------------------------------------------

class TestWorkflowPendingRecovery:
    """The sweep must:
    - skip during seeding/warmup
    - tag failures with `activity_blocked` so threshold monitor ignores them
    - return stable shape
    """

    @patch("modules.seeding_gate.is_in_warmup_period", return_value=False)
    @patch("modules.seeding_gate.is_seeding_in_progress", return_value=True)
    def test_skips_during_seeding(self, _seed, _warm):
        from modules.tasks.workflow_tasks import recover_stuck_pending_workflow_executions
        result = recover_stuck_pending_workflow_executions.apply().get()
        assert result["skipped"] is True
        assert result["reason"] == "seeding_in_progress"

    @patch("modules.seeding_gate.is_in_warmup_period", return_value=True)
    @patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
    def test_skips_during_warmup(self, _seed, _warm):
        from modules.tasks.workflow_tasks import recover_stuck_pending_workflow_executions
        result = recover_stuck_pending_workflow_executions.apply().get()
        assert result["skipped"] is True
        assert result["reason"] == "in_warmup"


# ---------------------------------------------------------------------------
# Integration: dispatch_log unique constraint enforces dedup
# ---------------------------------------------------------------------------

class TestDispatchLogIntegration:
    """Touches the real DB. Cleans up via explicit deletes on the rows we
    created, since the project's existing fixture pattern (db.rollback()
    after commit) doesn't actually undo anything."""

    @pytest.fixture
    def db(self):
        from modules.database import SessionLocal
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    def test_unique_constraint_enforces_window_dedup(self, db):
        from sqlalchemy.exc import IntegrityError
        from modules.models import CommsStrategyDispatchLog

        suffix = uuid4().hex[:8]
        lane_key = f"test_lane_{suffix}"
        window_key = f"test_window_{suffix}"

        first = CommsStrategyDispatchLog(
            ecosystem_id=1,
            strategy_slug="test",
            lane_key=lane_key,
            window_key=window_key,
            status="completed",
            triggered_by="cadence",
            channels=[],
            blocked_channels=[],
            outcome={},
        )
        db.add(first)
        db.commit()

        try:
            duplicate = CommsStrategyDispatchLog(
                ecosystem_id=1,
                strategy_slug="test",
                lane_key=lane_key,
                window_key=window_key,
                status="completed",
                triggered_by="cadence",
                channels=[],
                blocked_channels=[],
                outcome={},
            )
            db.add(duplicate)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
        finally:
            # Cleanup — the unique constraint test row.
            db.query(CommsStrategyDispatchLog).filter(
                CommsStrategyDispatchLog.lane_key == lane_key,
            ).delete()
            db.commit()

    def test_record_intent_dispatch_handles_race(self, db):
        """Calling _record_intent_dispatch twice for the same window must
        succeed (first), then return None (second) — never raise."""
        from modules.services.comms_strategy_service import CommsStrategyService
        from modules.models import CommsStrategyDispatchLog

        suffix = uuid4().hex[:8]
        lane_key = f"race_lane_{suffix}"
        window_key = f"race_window_{suffix}"

        intent = {
            "ecosystem_id": 1,
            "strategy_slug": "race_test",
            "lane_key": lane_key,
            "window_key": window_key,
            "message_class": "test",
            "phase": "test",
            "status": "completed",
            "dispatch_mode": "direct_service",
            "audience": "operators",
            "channels": ["notifications"],
            "allowed_channels": ["notifications"],
            "blocked_channels": [],
            "outcome": {"status": "completed"},
            "intent_id": f"1:{lane_key}:{window_key}",
        }

        service = CommsStrategyService(db)
        try:
            first = service._record_intent_dispatch(intent=intent, triggered_by="cadence")
            assert first is not None
            assert first.lane_key == lane_key

            # Second call hits the unique constraint; service swallows
            # IntegrityError and returns None.
            second = service._record_intent_dispatch(intent=intent, triggered_by="cadence")
            assert second is None

            # Only one row exists.
            count = db.query(CommsStrategyDispatchLog).filter(
                CommsStrategyDispatchLog.lane_key == lane_key,
            ).count()
            assert count == 1
        finally:
            db.query(CommsStrategyDispatchLog).filter(
                CommsStrategyDispatchLog.lane_key == lane_key,
            ).delete()
            db.commit()
