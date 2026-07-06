"""Tests for the lock_in_pending_policy_changes Celery task.

Closes the agent_policy_revision_with_input commitment step 2 — the
Celery sweep that finalizes deferred policy changes when their
comment window elapses.

Coverage focuses on the task's outer envelope, not the sweep logic
itself (the underlying ``AgentPolicyChangeRequestService.sweep_due_
lock_ins`` has 3 dedicated tests in test_agent_policy_change_service.py).
What's specific to the Celery task:

  * Wraps the service call in the standard Celery retry / structured-
    return pattern.
  * Logs an INFO line when entries are applied, DEBUG otherwise.
  * Returns ``{"success": True, "applied_count": N, "applied": [...]}``
    matching the contract other sweep tasks use.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import patch

import pytest


def _stub_task_self(db):
    """Fabricate a Celery task ``self`` with the attrs the task body reads."""
    return SimpleNamespace(
        db=db,
        request=SimpleNamespace(retries=0),
        max_retries=2,
        retry=lambda exc: (_ for _ in ()).throw(exc),  # raises if invoked
    )


class TestLockInPendingPolicyChangesTask:
    def test_returns_success_with_applied_summary(self):
        from modules.tasks.scheduled_tasks import lock_in_pending_policy_changes

        applied = [
            {
                "agent_id": 11,
                "change_id": "abc-123",
                "fields": {"chat_policy": "rate_limited"},
            },
            {
                "agent_id": 22,
                "change_id": "def-456",
                "fields": {"fork_policy": "open", "embed_policy": "public"},
            },
        ]
        task_self = _stub_task_self(db=SimpleNamespace())

        with patch(
            "modules.services.agent_policy_change_service."
            "AgentPolicyChangeRequestService.sweep_due_lock_ins",
            return_value=applied,
        ):
            # Celery binds `self`; call the underlying function via `.run`
            # with an explicit task_self stand-in.
            result = lock_in_pending_policy_changes.run.__func__(task_self)

        assert result["success"] is True
        assert result["applied_count"] == 2
        assert len(result["applied"]) == 2
        # Fields summarized as a list of field-name strings (NOT the
        # full new-value payload — that's PII-adjacent and not the
        # point of the sweep's logs).
        assert set(result["applied"][0]["fields"]) == {"chat_policy"}
        assert set(result["applied"][1]["fields"]) == {"fork_policy", "embed_policy"}

    def test_empty_applied_list_still_success(self):
        from modules.tasks.scheduled_tasks import lock_in_pending_policy_changes

        task_self = _stub_task_self(db=SimpleNamespace())

        with patch(
            "modules.services.agent_policy_change_service."
            "AgentPolicyChangeRequestService.sweep_due_lock_ins",
            return_value=[],
        ):
            # Celery binds `self`; call the underlying function via `.run`
            # with an explicit task_self stand-in.
            result = lock_in_pending_policy_changes.run.__func__(task_self)

        assert result["success"] is True
        assert result["applied_count"] == 0
        assert result["applied"] == []

    def test_service_exception_returns_failure_envelope_when_no_retries_left(self):
        """Once max retries elapsed, exception comes back as a
        structured failure rather than crashing the worker."""
        from modules.tasks.scheduled_tasks import lock_in_pending_policy_changes

        task_self = _stub_task_self(db=SimpleNamespace())
        # Simulate "retries exhausted"
        task_self.request = SimpleNamespace(retries=2)
        task_self.max_retries = 2

        with patch(
            "modules.services.agent_policy_change_service."
            "AgentPolicyChangeRequestService.sweep_due_lock_ins",
            side_effect=RuntimeError("DB down"),
        ):
            # Celery binds `self`; call the underlying function via `.run`
            # with an explicit task_self stand-in.
            result = lock_in_pending_policy_changes.run.__func__(task_self)

        assert result["success"] is False
        assert "DB down" in result["error"]

    def test_service_exception_triggers_retry_when_retries_remain(self):
        """First failure triggers a retry, not an immediate failure."""
        from modules.tasks.scheduled_tasks import lock_in_pending_policy_changes

        retried = []

        def _retry(exc):
            retried.append(exc)
            raise exc  # mimic Celery's retry()

        task_self = SimpleNamespace(
            db=SimpleNamespace(),
            request=SimpleNamespace(retries=0),
            max_retries=2,
            retry=_retry,
        )

        with patch(
            "modules.services.agent_policy_change_service."
            "AgentPolicyChangeRequestService.sweep_due_lock_ins",
            side_effect=RuntimeError("transient"),
        ), pytest.raises(RuntimeError):
            lock_in_pending_policy_changes.run.__func__(task_self)

        assert len(retried) == 1


class TestBeatSchedule:
    """Pin the schedule entry so a future cleanup doesn't accidentally
    delete the task from the beat plan."""

    def test_lock_in_policy_changes_in_beat_schedule(self):
        from modules.celery_app import celery_app

        schedule = celery_app.conf.beat_schedule or {}
        # Find the entry by its task name.
        entries = {
            name: spec
            for name, spec in schedule.items()
            if spec.get("task") == (
                "modules.tasks.scheduled_tasks.lock_in_pending_policy_changes"
            )
        }
        assert len(entries) == 1, (
            f"expected exactly one beat entry for "
            f"lock_in_pending_policy_changes, got {list(entries)}"
        )
        # Sanity: queue + priority match the other sweep tasks' shape.
        name, spec = next(iter(entries.items()))
        assert spec["options"]["queue"] == "low_priority"
