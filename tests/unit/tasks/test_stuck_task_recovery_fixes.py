"""Unit tests for the stuck-task recovery bug fixes.

Bugs fixed:
  B. `find_stuck_scheduled_tasks` only matched tasks with non-null
     `scheduled_for`. Recurring workflow tasks (e.g. comms_strategy_lane)
     populate `next_run` instead, so when they got marked `queued` and a
     dispatch failure left them orphaned, the recovery system never saw
     them. Result: 883 phantom-queued tasks accumulated, saturating the
     `active_total >= 75` backpressure check and blocking dispatch of
     ALL other scheduled work.

  C. `recover_stale_recurring_tasks` revived failed/skipped tasks but
     left `retry_count` untouched. A task that was failed because of
     stuck-in-queue (an artificial failure) carried its accumulated
     retry count forward and instantly re-failed on the next stuck
     check. This created the zombie loop where 15 recurring system
     tasks (run_job_schedules ×9, evaluate_degradation_thresholds,
     generate_dashboard_snapshot, …) had retry_count of 16–20 against
     max_retries of 1–3.

These tests cover the post-fix behavior using SimpleNamespace stubs
where possible to keep them fast and isolated from the real DB.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock


def _now():
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Bug B — phantom queued tasks must be caught by find_stuck_scheduled_tasks
# ---------------------------------------------------------------------------

class TestFindStuckScheduledTasksPhantomQueued:
    """The new branch must catch tasks where status='queued' is stale even
    when scheduled_for is NULL (the comms_strategy_lane case)."""

    def test_source_includes_phantom_queued_branch(self):
        """Verify the function body has the new OR-of-two-stuck-conditions
        shape that catches phantom-queued rows alongside scheduled-overdue.
        """
        import inspect
        from modules.tasks import task_recovery

        source = inspect.getsource(task_recovery.find_stuck_scheduled_tasks)

        # Original branch must still be present.
        assert "Task.scheduled_for < cutoff" in source, (
            "Original scheduled_for-based detection must remain"
        )
        # New phantom-queued branch.
        assert 'Task.status == "queued"' in source and "Task.updated_at < cutoff" in source, (
            "Phantom-queued branch (status=queued AND updated_at < cutoff) "
            "must be added to catch tasks with NULL scheduled_for. See Bug B."
        )
        # The two branches must be OR'd, not AND'd — this was the literal bug.
        assert "or_(" in source, (
            "The two stuck-detection branches must be combined under or_()"
        )
        # NULL-safe ordering.
        assert "coalesce" in source.lower(), (
            "Ordering must coalesce scheduled_for/updated_at to handle NULL "
            "scheduled_for in phantom-queued rows"
        )

    def test_function_callable_with_mock_db(self):
        """Smoke test — function is invocable and returns a list."""
        from modules.tasks.task_recovery import find_stuck_scheduled_tasks

        fake_db = MagicMock()
        chain = fake_db.query.return_value
        chain.filter.return_value = chain
        chain.order_by.return_value = chain
        chain.limit.return_value = chain
        chain.all.return_value = []

        result = find_stuck_scheduled_tasks(fake_db, max_tasks=50, threshold_seconds=1800)

        assert result == []
        assert chain.filter.called
        assert chain.order_by.called
        assert chain.limit.called


# ---------------------------------------------------------------------------
# Bug C — recover_stale_recurring_tasks must reset retry_count on revival
# ---------------------------------------------------------------------------

class TestReviveResetsRetryCount:
    """The revival code path must zero out retry_count so the next stuck
    check doesn't immediately trip max_retries again."""

    def test_revived_task_has_retry_count_zeroed(self):
        """Verify the in-place attribute set on the revival path."""
        # We can't easily call the celery task body directly, but we can
        # call the inner code by verifying the source has the right shape.
        # (Integration-level coverage of the celery task itself comes from
        # the warmup-gate suite which exercises .apply().)
        import inspect
        from modules.tasks import scheduled_tasks

        source = inspect.getsource(scheduled_tasks.recover_stale_recurring_tasks)

        # The fix must zero retry_count on the revival path.
        assert "task.retry_count = 0" in source, (
            "recover_stale_recurring_tasks must reset retry_count when "
            "reviving a task — otherwise stuck-in-queue accumulated "
            "retries carry over and instantly re-fail. See Bug C."
        )
        # Sanity: it must still reset consecutive_failures (existing behavior).
        assert "task.consecutive_failures = 0" in source
        # And it must transition status back to scheduled.
        assert "task.status = 'scheduled'" in source


# ---------------------------------------------------------------------------
# Integration-style: simulate the SQL filter behavior end-to-end
# ---------------------------------------------------------------------------

