"""A fail-closed task blocked by an activity-control PAUSE must be DEFERRED, not
permanently skipped. The pause is recoverable operator/degradation state; without
a deferral marker the dispatcher stamps status='skipped' and the task silently
vanishes — a paused-autonomy window loses every fail-closed task it scans, and
they never resurface on resume. _guard_retry_delay_seconds is the contract that
turns a guard result into a reschedule.
"""
from __future__ import annotations

from modules.tasks.scheduled_tasks import _guard_retry_delay_seconds


def test_activity_control_blocked_now_defers():
    # The shape the gate returns after the fix: deferred + resume_after_seconds.
    guard = {
        "skipped": True,
        "reason": "activity_control_blocked",
        "deferred": True,
        "resume_after_seconds": 300,
    }
    # Non-None delay => the dispatcher reschedules (status stays 'scheduled')
    # instead of marking it permanently skipped.
    assert _guard_retry_delay_seconds(guard) == 300


def test_resume_after_seconds_floor_is_60():
    guard = {"deferred": True, "resume_after_seconds": 5}
    assert _guard_retry_delay_seconds(guard) == 60


def test_legacy_activity_block_without_marker_would_skip():
    # Regression doc: the pre-fix shape (no deferred marker) yields None, which
    # the dispatcher turns into a permanent skip — the bug this closes.
    guard = {"skipped": True, "reason": "activity_control_blocked"}
    assert _guard_retry_delay_seconds(guard) is None
