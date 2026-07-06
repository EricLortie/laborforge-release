"""Pin the regression: the job-schedule-runner seeder must surface
which active ecosystems landed without a runner Task — that's the
structural failure mode behind every "ecosystem has no activity"
incident.

Why this exists
---------------
The seeder iterates active ecosystems and creates a
``job_schedule_runner_{eco.id}`` Task for each one. That task is the
fan-out entry point for every per-agent scheduled job in the
ecosystem. If the seeder errors partway through, or the inactive
filter excludes an ecosystem that later becomes active, the
ecosystem ends up producing nothing.

The original seeder returned ``{created, skipped, errors}`` — which
only counts successful creates and exceptions, not the
"successfully iterated but no runner exists" gap. That's the case
the downstream comms-strategy filter
(``_ecosystem_has_real_activity``) and the integrity-check
``scheduled_runner_health`` see, and the operator has no signal
about which ecosystems were affected without a separate DB query.

The seeder now exposes:

- ``inactive_skipped``: ecosystems excluded by the ``is_active=True``
  filter. Distinct from "task already existed" because these
  weren't even considered.
- ``without_runner``: active ecosystems that ended this run without
  a runner Task. Always empty on a clean seed; non-empty means a
  partial failure landed and the operator should investigate before
  trusting the seed.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


def _make_ecosystem(eco_id: int, slug: str, is_active: bool = True):
    """Lightweight Ecosystem stand-in for the seeder loop. The real
    model has many fields the seeder doesn't read; only id/slug/
    is_active matter to this code path."""
    return SimpleNamespace(id=eco_id, slug=slug, is_active=is_active)


def _patched_db_with_ecosystems(ecosystems, runner_rows_for_ids):
    """Build a MagicMock db that mimics the SQLAlchemy queries the
    seeder makes:

    - ``db.query(Ecosystem).all()`` returns the given list
    - ``db.query(Task.ecosystem_id).filter(...).all()`` returns
      ``runner_rows_for_ids`` (tuples of (ecosystem_id,))

    The Ecosystem vs Task discrimination is by which class is passed
    to ``.query()`` — we route the side_effect accordingly.
    """
    from modules.models import Ecosystem, Task

    db = MagicMock()

    def query_side_effect(arg):
        if arg is Ecosystem:
            chain = MagicMock()
            chain.all.return_value = ecosystems
            return chain
        if arg is Task.ecosystem_id or arg is Task:
            chain = MagicMock()
            chain.filter.return_value.filter.return_value.all.return_value = [
                (eco_id,) for eco_id in runner_rows_for_ids
            ]
            return chain
        return MagicMock()

    db.query.side_effect = query_side_effect
    return db


def test_inactive_ecosystems_are_recorded_separately():
    """An ``is_active=False`` ecosystem is excluded from the iteration
    loop but must be visible in ``inactive_skipped`` so an operator
    can see which tenants need recovery before downstream comms
    behaviour makes sense."""
    from modules.jobs import job_schedule_runner_seeder

    ecos = [
        _make_ecosystem(1, "alpha", is_active=True),
        _make_ecosystem(2, "beta", is_active=False),
        _make_ecosystem(3, "gamma", is_active=False),
    ]
    db = _patched_db_with_ecosystems(ecos, runner_rows_for_ids=[1])

    # Stub TaskService to claim every create succeeded.
    fake_result = SimpleNamespace(skipped=False, created=True, skip_reason=None)
    with patch.object(
        job_schedule_runner_seeder, "TaskService"
    ) as svc_cls:
        svc_cls.return_value.create_task.return_value = fake_result
        results = job_schedule_runner_seeder.seed_job_schedule_runner_tasks(db)

    assert results["created"] == 1
    inactive_slugs = {row["ecosystem_slug"] for row in results["inactive_skipped"]}
    assert inactive_slugs == {"beta", "gamma"}
    # The skipped counter is for dedupe hits, not inactive filters.
    assert results["skipped"] == 0


def test_without_runner_lists_active_ecos_that_lack_a_runner_after_seed():
    """If the create call errors for an ecosystem, the audit query at
    the end of the seeder must surface that ecosystem in
    ``without_runner`` so the operator sees the failure even when the
    individual error is buried in the errors list."""
    from modules.jobs import job_schedule_runner_seeder

    ecos = [
        _make_ecosystem(1, "alpha", is_active=True),
        _make_ecosystem(2, "beta", is_active=True),
    ]
    # Only alpha gets a runner in the audit query
    db = _patched_db_with_ecosystems(ecos, runner_rows_for_ids=[1])

    # First create succeeds (alpha), second raises (beta).
    fake_ok = SimpleNamespace(skipped=False, created=True, skip_reason=None)
    create_calls = []

    def create_side_effect(**kwargs):
        create_calls.append(kwargs.get("ecosystem_id"))
        if kwargs.get("ecosystem_id") == 2:
            raise RuntimeError("boom")
        return fake_ok

    with patch.object(
        job_schedule_runner_seeder, "TaskService"
    ) as svc_cls:
        svc_cls.return_value.create_task.side_effect = create_side_effect
        results = job_schedule_runner_seeder.seed_job_schedule_runner_tasks(db)

    assert results["created"] == 1
    assert len(results["errors"]) == 1
    assert results["errors"][0]["ecosystem_slug"] == "beta"
    # Audit caught beta as runner-less.
    assert results["without_runner"] == [{"ecosystem_id": 2, "ecosystem_slug": "beta"}]


def test_without_runner_is_empty_on_clean_seed():
    """The happy-path: all active ecos got their runner. The audit
    list must be empty so operators can grep for non-empty
    ``without_runner`` as the immediate warning signal."""
    from modules.jobs import job_schedule_runner_seeder

    ecos = [
        _make_ecosystem(1, "alpha"),
        _make_ecosystem(2, "beta"),
    ]
    db = _patched_db_with_ecosystems(ecos, runner_rows_for_ids=[1, 2])

    fake_ok = SimpleNamespace(skipped=False, created=True, skip_reason=None)
    with patch.object(
        job_schedule_runner_seeder, "TaskService"
    ) as svc_cls:
        svc_cls.return_value.create_task.return_value = fake_ok
        results = job_schedule_runner_seeder.seed_job_schedule_runner_tasks(db)

    assert results["created"] == 2
    assert results["without_runner"] == []
    assert results["inactive_skipped"] == []


def test_skipped_counter_for_dedupe_hits_unchanged():
    """The existing ``skipped`` counter (dedupe by task_id, meaning the
    runner already existed) must still work alongside the new
    ``inactive_skipped`` and ``without_runner`` fields."""
    from modules.jobs import job_schedule_runner_seeder

    ecos = [
        _make_ecosystem(1, "alpha"),
    ]
    db = _patched_db_with_ecosystems(ecos, runner_rows_for_ids=[1])

    fake_dedup = SimpleNamespace(skipped=True, created=False, skip_reason="exists")
    with patch.object(
        job_schedule_runner_seeder, "TaskService"
    ) as svc_cls:
        svc_cls.return_value.create_task.return_value = fake_dedup
        results = job_schedule_runner_seeder.seed_job_schedule_runner_tasks(db)

    assert results["skipped"] == 1
    assert results["created"] == 0
    # The audit query found the existing runner so without_runner stays empty.
    assert results["without_runner"] == []


def test_warning_log_fires_when_active_ecosystem_lacks_runner(caplog):
    """A non-empty ``without_runner`` is the load-bearing operator
    signal. Without a log message at WARNING level, an operator
    inspecting the seed output stream has to read the structured
    result dict to spot the failure. Log it so it surfaces in
    standard log scanning too."""
    from modules.jobs import job_schedule_runner_seeder

    ecos = [_make_ecosystem(1, "alpha"), _make_ecosystem(2, "beta")]
    db = _patched_db_with_ecosystems(ecos, runner_rows_for_ids=[1])  # beta missing

    def create_side_effect(**kwargs):
        if kwargs.get("ecosystem_id") == 2:
            raise RuntimeError("boom")
        return SimpleNamespace(skipped=False, created=True, skip_reason=None)

    with patch.object(
        job_schedule_runner_seeder, "TaskService"
    ) as svc_cls:
        svc_cls.return_value.create_task.side_effect = create_side_effect
        with caplog.at_level("WARNING"):
            job_schedule_runner_seeder.seed_job_schedule_runner_tasks(db)

    assert any(
        "no runner Task" in rec.getMessage() and "beta" in rec.getMessage()
        for rec in caplog.records
    ), (
        "Expected a WARNING log naming the runner-less ecosystem(s). "
        "This is the operator-visible signal for a partial seed."
    )
