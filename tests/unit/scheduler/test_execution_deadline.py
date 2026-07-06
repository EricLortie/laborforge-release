"""OPS-21: scheduled tasks must run under an enforced in-task deadline.

Before this, execute_scheduled_task wired no timeout — a hung agent turn or job
runner ran until Celery's signal-based soft limit SIGKILLed the prefork child,
and acks_late + reject_on_worker_lost then redelivered it, so one stuck turn
accumulated hours of wall-clock (4 compliance jobs ran 7h16m before being
cancelled). The fix bounds the whole task-function dispatch with
``asyncio.wait_for`` at a deadline capped *below* the Celery soft limit, so the
turn is cancelled cleanly and the resulting TimeoutError flows into the existing
failure handler (reschedule recurring / fail one-shots) — the task is acked,
never SIGKILLed and redelivered.

Hermetic: no DB, no LLM.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from modules.scheduler import UnifiedTaskScheduler


def _task(*, execution_timeout=None, action_type=None, task_type=None, task_id="t-1"):
    return SimpleNamespace(
        execution_timeout=execution_timeout,
        action_type=action_type,
        task_type=task_type,
        task_id=task_id,
    )


# ---------------------------------------------------------------------------
# _resolve_execution_deadline_seconds — cap below the Celery soft limit
# ---------------------------------------------------------------------------

def test_deadline_uses_explicit_execution_timeout_when_under_celery_limit():
    # 900s (the compliance jobs' value) is well under the 1800s soft limit.
    deadline = UnifiedTaskScheduler._resolve_execution_deadline_seconds(
        _task(execution_timeout=900)
    )
    assert deadline == 900.0


def test_deadline_capped_below_celery_soft_limit():
    # A task asking for 2h cannot actually run 2h — Celery would SIGKILL at the
    # soft limit. The deadline must cap below it so cancellation is clean.
    deadline = UnifiedTaskScheduler._resolve_execution_deadline_seconds(
        _task(execution_timeout=7200)
    )
    from modules.celery_app import celery_app

    soft_limit = (celery_app.conf.task_annotations or {}).get("*", {}).get(
        "soft_time_limit"
    ) or celery_app.conf.task_soft_time_limit
    assert deadline < float(soft_limit)
    assert deadline == pytest.approx(float(soft_limit) - 30.0)


def test_deadline_falls_back_to_type_default():
    # No explicit timeout -> get_task_timeout resolves a per-type default, still
    # capped below the soft limit.
    deadline = UnifiedTaskScheduler._resolve_execution_deadline_seconds(
        _task(action_type="chat")  # CONVERSATION_TASK_TIMEOUT = 1200
    )
    assert deadline == 1200.0


# ---------------------------------------------------------------------------
# _run_task_function_with_deadline — actually cancels a hung turn
# ---------------------------------------------------------------------------

def _bare_scheduler():
    # Bypass __init__ — we only exercise the deadline wrapper.
    return UnifiedTaskScheduler.__new__(UnifiedTaskScheduler)


def test_deadline_cancels_a_hung_task_function():
    svc = _bare_scheduler()

    async def _hangs(task, db, func_name):
        await asyncio.sleep(5)  # would hang well past the deadline
        return {"ok": True}

    svc._route_task_function = _hangs

    with pytest.raises(TimeoutError) as exc:
        asyncio.run(
            svc._run_task_function_with_deadline(
                _task(task_id="stuck-1"), None, "execute_agent_task", 0.05
            )
        )
    # Descriptive message (a bare asyncio.TimeoutError stringifies to "").
    assert "stuck-1" in str(exc.value)
    assert "deadline" in str(exc.value)


def test_fast_task_function_returns_normally_under_deadline():
    svc = _bare_scheduler()

    async def _fast(task, db, func_name):
        return {"ok": True, "func": func_name}

    svc._route_task_function = _fast

    result = asyncio.run(
        svc._run_task_function_with_deadline(
            _task(), None, "run_job_schedules", 5.0
        )
    )
    assert result == {"ok": True, "func": "run_job_schedules"}
