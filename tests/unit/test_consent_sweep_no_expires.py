"""Drift guard: consent-resolution sweep tasks must NOT have an
``expires`` setting in the Celery beat schedule.

Audited on 2026-06-01: under heavy seed-time load (~700 documents
queued for embedding on ``low_priority``), every dispatch of
``auto_classify_open_conditions`` got revoked before reaching the
worker (7 dispatches, 7 revoked, 0 executed). The 9 stuck
``conditions_pending`` agents were never classified or matched against
seeded commitments.

Root cause: each consent-resolution sweep had ``expires=480`` or
``expires=600`` seconds. Idempotent + cheap sweeps shouldn't expire —
a delayed dispatch still produces correct results. The expiration was
a wrong-shape defense against running stale tasks.

Fix: drop ``expires`` from these specific tasks. This test guards
against accidentally re-adding it (e.g. via a copy-paste from another
sweep config that legitimately needs expiration).
"""

from __future__ import annotations


SWEEP_TASKS_THAT_MUST_NOT_EXPIRE = (
    # No-LLM keyword-pattern classifier sweep
    "modules.tasks.scheduled_tasks.auto_classify_open_conditions",
    # Auto-match sweep: condition.commitment_type → ecosystem_commitments
    "modules.tasks.scheduled_tasks.resolve_conditions_auto_match",
    # Policy-change deferral lock-in sweep
    "modules.tasks.scheduled_tasks.lock_in_pending_policy_changes",
)


def test_consent_sweeps_have_no_expires_setting():
    from modules.celery_app import celery_app

    schedule = celery_app.conf.beat_schedule or {}
    failures = []

    for entry_name, spec in schedule.items():
        task_name = spec.get("task")
        if task_name not in SWEEP_TASKS_THAT_MUST_NOT_EXPIRE:
            continue
        options = spec.get("options") or {}
        if "expires" in options:
            failures.append(
                f"  {entry_name} (task={task_name}) has expires="
                f"{options['expires']} — should be omitted"
            )

    assert not failures, (
        "Consent-resolution sweep tasks must NOT have an `expires` "
        "setting (idempotent + cheap, delayed dispatches still produce "
        "correct results; expiration causes 100% revocation under "
        "queue load):\n" + "\n".join(failures)
    )


def test_consent_sweeps_are_still_scheduled():
    """Sanity: removing ``expires`` shouldn't have removed the
    schedule entries themselves."""
    from modules.celery_app import celery_app

    schedule = celery_app.conf.beat_schedule or {}
    scheduled_tasks = {spec.get("task") for spec in schedule.values()}

    missing = [
        t for t in SWEEP_TASKS_THAT_MUST_NOT_EXPIRE
        if t not in scheduled_tasks
    ]
    assert not missing, (
        f"Consent-resolution sweep tasks not in beat schedule: {missing}"
    )


def test_consent_sweeps_stay_on_low_priority_queue():
    """The fix removed ``expires`` only — queue + priority assignment
    is unchanged."""
    from modules.celery_app import celery_app

    schedule = celery_app.conf.beat_schedule or {}
    for entry_name, spec in schedule.items():
        task_name = spec.get("task")
        if task_name not in SWEEP_TASKS_THAT_MUST_NOT_EXPIRE:
            continue
        options = spec.get("options") or {}
        assert options.get("queue") == "low_priority", (
            f"{entry_name} should stay on low_priority queue, "
            f"got {options.get('queue')!r}"
        )
