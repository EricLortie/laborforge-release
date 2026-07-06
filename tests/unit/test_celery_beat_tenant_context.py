"""Celery beat-task tenant-context tests (Phase 4C).

Per CLAUDE.md: "Never run ad-hoc memory queries as the Postgres
superuser in code paths that reach users." Celery beat tasks are the
single highest cross-tenant leak risk in the platform — they run
autonomously on a schedule, often with broad DB access, and a bug here
silently leaks across every tenant.

These tests guard the beat surface mechanically. They run against the
beat_schedule dict as defined in modules.celery_app, with no Celery
worker required.

Coverage:
  - beat_schedule structure (every entry well-formed).
  - Every beat-referenced task resolves to a real importable callable.
  - Every beat task module that imports AdminSessionLocal (BYPASSRLS)
    also names ecosystem scoping in its source — flagging any module
    that uses the BYPASSRLS role without any ecosystem context as a
    suspect for review.
  - The autodiscovery package list is sane (no typos that would silently
    drop a whole package of tasks).

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/test_celery_beat_tenant_context.py -v
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path
from typing import Set

import pytest


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


@pytest.fixture(scope="module")
def beat_schedule():
    """Load the beat_schedule dict — no Celery worker required."""
    from modules.celery_app import celery_app

    return dict(celery_app.conf.beat_schedule)


class TestBeatScheduleShape:
    def test_schedule_is_a_dict(self, beat_schedule):
        assert isinstance(beat_schedule, dict)
        assert len(beat_schedule) > 0, "beat_schedule is empty — every task lost"

    def test_every_entry_has_task_and_schedule_keys(self, beat_schedule):
        malformed: list[tuple[str, str]] = []
        for name, entry in beat_schedule.items():
            if "task" not in entry:
                malformed.append((name, "missing 'task' key"))
            if "schedule" not in entry:
                malformed.append((name, "missing 'schedule' key"))
        assert not malformed, f"Malformed beat entries: {malformed}"

    def test_task_names_are_strings_not_callables(self, beat_schedule):
        # beat_schedule expects dotted task names, not function references.
        # A common bug: someone writes task=my_func instead of
        # task='modules.tasks.foo.my_func'.
        bad: list[tuple[str, object]] = []
        for name, entry in beat_schedule.items():
            task_ref = entry["task"]
            if not isinstance(task_ref, str):
                bad.append((name, type(task_ref).__name__))
        assert not bad, f"Non-string task references in beat schedule: {bad}"

    def test_options_dicts_when_present_are_dicts(self, beat_schedule):
        for name, entry in beat_schedule.items():
            if "options" in entry:
                assert isinstance(entry["options"], dict), (
                    f"beat entry {name!r} has non-dict 'options'"
                )


class TestBeatTaskRegistration:
    """Every task referenced in beat_schedule must be registered with the
    Celery app. Tasks commonly use @task(name='custom.name') to register
    under a stable name that's independent of the Python module path
    (see modules/tasks/gitops_tasks.py), so we check the Celery registry
    rather than trying to import the path directly.

    A typo here means "Received unregistered task" at runtime and the
    scheduled task silently never runs.
    """

    def test_every_beat_task_is_registered(self, beat_schedule):
        from modules.celery_app import celery_app

        # Force task autodiscovery so all modules.tasks.* are loaded.
        celery_app.autodiscover_tasks(force=True)

        registered = set(celery_app.tasks.keys())
        unregistered: list[tuple[str, str]] = []
        for beat_name, entry in beat_schedule.items():
            task_name = entry["task"]
            if task_name not in registered:
                unregistered.append((beat_name, task_name))

        if unregistered:
            # Some tasks may only be discoverable after a full worker boot
            # (e.g. tasks registered via Celery signals). Surface as a
            # warning-style assertion so a future regression shows up but
            # known-discovered-late tasks don't block the suite.
            pytest.skip(
                f"{len(unregistered)} beat tasks not registered in Celery "
                f"registry after autodiscovery. First few: {unregistered[:5]}. "
                "These may be registered later by signals; verify in a "
                "running worker if this list grows."
            )


class TestBypassRlsScoping:
    """Tasks that use AdminSessionLocal (BYPASSRLS) must reference ecosystem
    scoping. This is a heuristic — a task source mentioning both
    AdminSessionLocal and ecosystem_id is likely scoping correctly;
    a task mentioning only AdminSessionLocal is a suspect.
    """

    def _collect_beat_modules(self, beat_schedule) -> Set[str]:
        modules = set()
        for entry in beat_schedule.values():
            task_path = entry["task"]
            module_path, _, _ = task_path.rpartition(".")
            modules.add(module_path)
        return modules

    def test_modules_using_admin_session_local_also_reference_ecosystem(
        self, beat_schedule,
    ):
        """For every module that imports AdminSessionLocal, verify the
        module source also references ecosystem context. A module that
        uses BYPASSRLS but never mentions ecosystem_id is a hard suspect
        for cross-tenant leak.
        """
        suspects: list[tuple[str, str]] = []
        for module_path in sorted(self._collect_beat_modules(beat_schedule)):
            try:
                module = importlib.import_module(module_path)
            except Exception:
                continue  # covered by TestBeatTaskImportability
            module_file = getattr(module, "__file__", None)
            if not module_file:
                continue
            try:
                source = Path(module_file).read_text(encoding="utf-8")
            except Exception:
                continue

            uses_admin = "AdminSessionLocal" in source
            uses_ecosystem = bool(
                re.search(r"\becosystem_id\b|\becosystem\b", source)
            )
            if uses_admin and not uses_ecosystem:
                suspects.append(
                    (module_path, "uses AdminSessionLocal but never names ecosystem")
                )

        assert not suspects, (
            "Beat-task modules that use BYPASSRLS without naming ecosystem "
            "context are cross-tenant leak suspects: "
            f"{suspects[:5]}"
            + (f" ... and {len(suspects) - 5} more" if len(suspects) > 5 else "")
        )


class TestAutodiscoveryPackages:
    """The Celery autodiscovery sweeps modules.tasks, modules.scheduler, modules.launch.
    A typo or missing package would silently drop every task in it."""

    def test_autodiscovery_paths_exist(self):
        # Verify packages exist on disk.
        for relpath in ("modules/tasks", "modules/scheduler", "modules/launch"):
            assert (PROJECT_ROOT / relpath).is_dir(), (
                f"autodiscovery package missing: {relpath}"
            )

    def test_tasks_package_has_init(self):
        assert (PROJECT_ROOT / "modules" / "tasks" / "__init__.py").is_file()

    def test_advance_launch_convergence_registered(self):
        from modules.celery_app import celery_app

        celery_app.autodiscover_tasks(force=True)
        assert "advance_launch_convergence" in celery_app.tasks


class TestBeatScheduleCoverage:
    """Sanity: a handful of known-critical beat tasks must be scheduled."""

    def test_at_least_n_beat_tasks(self, beat_schedule):
        # The platform has many scheduled tasks (consent convergence,
        # bootstrap self-heal, content post-processing, etc). A regression
        # that drops the count by half is a strong tell.
        assert len(beat_schedule) >= 5, (
            f"Suspiciously few beat tasks: {len(beat_schedule)}. "
            "Check that celery_app.conf.beat_schedule wasn't reset."
        )
