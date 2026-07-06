"""Unit tests for the post-seed warmup gate on autonomous-task entry points.

Context: a `lf reset` (or container restart) triggers a brief window where the
provider/MCP/checkpoint stack is still settling. Scheduled-task entry points
that fan out LLM work must short-circuit during that window to avoid producing
false-positive failure debris in the conversation transcript.

The seeding gate (`is_seeding_in_progress`) covers the actual seed run; the
warmup gate (`is_in_warmup_period`) covers the post-seed grace period.

These tests run inside the docker api container (DatabaseTask base opens a
real DB session); the gate must fire BEFORE any DB query happens, so the
session is acquired but unused.
"""

from unittest.mock import patch


# ---------------------------------------------------------------------------
# check_and_execute_due_tasks — the autonomous-task scheduler entry
# ---------------------------------------------------------------------------

@patch("modules.seeding_gate.is_in_warmup_period", return_value=False)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=True)
def test_due_task_scan_skips_during_seeding(_seeding, _warmup):
    from modules.tasks.scheduled_tasks import check_and_execute_due_tasks

    out = check_and_execute_due_tasks.apply().get()

    assert out["skipped"] is True
    assert out["reason"] == "seeding_in_progress"
    assert out["tasks_executed"] == 0


@patch("modules.seeding_gate.get_warmup_remaining_seconds", return_value=180.0)
@patch("modules.seeding_gate.is_in_warmup_period", return_value=True)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
def test_due_task_scan_skips_during_warmup(_seeding, _warmup, _remaining):
    from modules.tasks.scheduled_tasks import check_and_execute_due_tasks

    out = check_and_execute_due_tasks.apply().get()

    assert out["skipped"] is True
    assert out["reason"] == "warmup_period"
    assert out["warmup_remaining_seconds"] == 180.0
    assert out["tasks_executed"] == 0


@patch("modules.tasks._llm_gate.skip_if_backbone_down", return_value=None)
@patch("modules.seeding_gate.is_in_warmup_period", return_value=False)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
@patch("modules.launch.convergence_policy.evaluate_launch_convergence")
def test_due_task_scan_runs_when_autonomous_convergence_deferred(mock_eval, _seeding, _warmup, _backbone):
    """Onboard/rag tasks must dispatch while platform is in onboard phase."""
    from modules.launch.convergence_policy import ConvergenceResult
    from modules.tasks.scheduled_tasks import check_and_execute_due_tasks

    def _side_effect(_db, work_kind, **_kwargs):
        if work_kind == "autonomous":
            return ConvergenceResult(
                allowed=False,
                reason="launch_convergence_onboard",
                phase="onboard",
                deferred=True,
            )
        return ConvergenceResult(allowed=True)

    mock_eval.side_effect = _side_effect

    out = check_and_execute_due_tasks.apply().get()

    assert out.get("skipped") is not True
    assert out.get("reason") != "launch_convergence_onboard"
    assert "tasks_found" in out


# ---------------------------------------------------------------------------
# recover_stale_recurring_tasks — re-activates skipped/failed recurring tasks
# ---------------------------------------------------------------------------

@patch("modules.seeding_gate.is_in_warmup_period", return_value=False)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=True)
def test_recover_stale_recurring_skips_during_seeding(_seeding, _warmup):
    from modules.tasks.scheduled_tasks import recover_stale_recurring_tasks

    out = recover_stale_recurring_tasks.apply().get()

    assert out["skipped"] is True
    assert out["reason"] == "seeding_in_progress"


@patch("modules.seeding_gate.get_warmup_remaining_seconds", return_value=120.0)
@patch("modules.seeding_gate.is_in_warmup_period", return_value=True)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
def test_recover_stale_recurring_skips_during_warmup(_seeding, _warmup, _remaining):
    from modules.tasks.scheduled_tasks import recover_stale_recurring_tasks

    out = recover_stale_recurring_tasks.apply().get()

    assert out["skipped"] is True
    assert out["reason"] == "warmup_period"
    assert out["warmup_remaining_seconds"] == 120.0


# ---------------------------------------------------------------------------
# trigger_task_recovery — synthesizes recovery tasks for failed work
# ---------------------------------------------------------------------------

@patch("modules.seeding_gate.is_in_warmup_period", return_value=False)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=True)
def test_trigger_task_recovery_skips_during_seeding(_seeding, _warmup):
    from modules.tasks.scheduled_tasks import trigger_task_recovery

    out = trigger_task_recovery.apply().get()

    assert out["skipped"] is True
    assert out["reason"] == "seeding_in_progress"


@patch("modules.seeding_gate.get_warmup_remaining_seconds", return_value=240.0)
@patch("modules.seeding_gate.is_in_warmup_period", return_value=True)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
def test_trigger_task_recovery_skips_during_warmup(_seeding, _warmup, _remaining):
    from modules.tasks.scheduled_tasks import trigger_task_recovery

    out = trigger_task_recovery.apply().get()

    assert out["skipped"] is True
    assert out["reason"] == "warmup_period"
    assert out["warmup_remaining_seconds"] == 240.0


# ---------------------------------------------------------------------------
# recover_stuck_tasks — marks long-stuck tasks as failed
# ---------------------------------------------------------------------------

@patch("modules.tasks.task_recovery.reconcile_autonomy_backlogs")
@patch("modules.seeding_gate.is_in_warmup_period", return_value=False)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=True)
def test_recover_stuck_tasks_skips_during_seeding(_seeding, _warmup, _autonomy):
    from modules.tasks.task_recovery import recover_stuck_tasks

    out = recover_stuck_tasks.apply().get()

    assert out["skipped"] is True
    assert out["reason"] == "seeding_in_progress"
    _autonomy.assert_not_called()  # gate fires before any work happens


@patch("modules.tasks.task_recovery.reconcile_autonomy_backlogs")
@patch("modules.seeding_gate.get_warmup_remaining_seconds", return_value=60.0)
@patch("modules.seeding_gate.is_in_warmup_period", return_value=True)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
def test_recover_stuck_tasks_skips_during_warmup(_seeding, _warmup, _remaining, _autonomy):
    from modules.tasks.task_recovery import recover_stuck_tasks

    out = recover_stuck_tasks.apply().get()

    assert out["skipped"] is True
    assert out["reason"] == "warmup_period"
    assert out["warmup_remaining_seconds"] == 60.0
    _autonomy.assert_not_called()
