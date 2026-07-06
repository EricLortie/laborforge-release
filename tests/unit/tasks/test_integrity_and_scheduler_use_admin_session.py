"""Regression guard: cross-tenant integrity/snapshot generators must
construct ``AdminSessionLocal`` sessions (BYPASSRLS), not the
RLS-bound ``SessionLocal``.

Companion to ``test_dashboard_snapshot_uses_admin_session.py`` (which
pins the Celery snapshot tasks). This file pins THREE additional call
sites the June 2026 status-page audit identified as having the same
RLS fail-closed regression:

  1. ``modules/scheduler/__init__.py`` — the in-process scheduler's
     snapshot-generation handler. A third writer alongside the Celery
     task and the seed warmup; if it runs under ``laborforge_app`` it
     bakes ``memories_total: 0`` into the snapshot the same way.

  2. ``modules/tasks/diagnostics_tasks.py::run_scheduled_health_check``
     — constructs ``PlatformIntegrityService``, which runs
     ``memory.storage_limits``: an aggregate over ``agent_memories``
     that fail-closes to "0 total memories across 0 ecosystems" under
     the app role. This is THE check that disagreed with
     ``memory.system_health`` in the audit (one used admin role and
     reported 120; this one used app role and reported 0).

  3. ``modules/tasks/diagnostics_tasks.py::run_scheduled_comprehensive_audit``
     — same service, same checks, same RLS issue.

Source-inspection tests because the unit suite runs without a DB and
the end-to-end behaviour is verified by the audit's "two checks
disagree" symptom going away after the next reset cycle.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEDULER_FILE = REPO_ROOT / "modules" / "scheduler" / "__init__.py"
DIAGNOSTICS_FILE = REPO_ROOT / "modules" / "tasks" / "diagnostics_tasks.py"


def _block_around(text: str, anchor: str, before: int = 0, after: int = 25) -> str:
    """Return ``before`` lines before and ``after`` lines after the
    line containing ``anchor`` (first match). Used to scope source-
    inspection assertions to a specific function body."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if anchor in line:
            start = max(0, i - before)
            end = min(len(lines), i + after)
            return "\n".join(lines[start:end])
    raise AssertionError(f"Anchor not found in source: {anchor!r}")


class TestSchedulerSnapshotUsesAdminSession:
    """The in-process scheduler's dashboard snapshot path must use
    AdminSessionLocal so cross-tenant memory aggregation works.
    """

    def test_snapshot_generation_block_uses_admin_session(self):
        if not SCHEDULER_FILE.is_file():
            pytest.skip("scheduler/__init__.py not in this checkout")
        text = SCHEDULER_FILE.read_text(encoding="utf-8")
        # The snapshot generation block is anchored by the service
        # instantiation. Scope the assertion to ~30 lines around it.
        block = _block_around(text, "DashboardSnapshotService(db)", before=12, after=4)
        assert "AdminSessionLocal()" in block, (
            "The scheduler's DashboardSnapshotService construction site "
            "is still using SessionLocal (laborforge_app, RLS-bound). "
            "Cross-tenant snapshot aggregation fails-closed on agent_memories "
            "under that role. Switch to AdminSessionLocal — see PR #691 "
            "for the same fix on the Celery path and the run_seed warmup."
        )
        # And the same block must NOT be using the bare SessionLocal().
        # (We're not policing other SessionLocal sites in the file; those
        # operate on RLS-exempt tables like Task and are correct as-is.)
        assert "db = SessionLocal()" not in block, (
            "Snapshot-generation block in scheduler still constructs a "
            "SessionLocal()-bound session. Should be AdminSessionLocal()."
        )


class TestDiagnosticsTasksUseAdminSession:
    """run_scheduled_health_check and run_scheduled_comprehensive_audit
    both construct PlatformIntegrityService, which runs cross-tenant
    integrity checks (notably ``memory.storage_limits``). Both must
    use AdminSessionLocal.
    """

    def _check_block_for_admin_session(self, anchor: str) -> None:
        if not DIAGNOSTICS_FILE.is_file():
            pytest.skip("tasks/diagnostics_tasks.py not in this checkout")
        text = DIAGNOSTICS_FILE.read_text(encoding="utf-8")
        block = _block_around(text, anchor, before=2, after=18)
        assert "AdminSessionLocal()" in block, (
            f"Block anchored at {anchor!r} must use AdminSessionLocal() — "
            f"PlatformIntegrityService runs memory.storage_limits which "
            f"aggregates over agent_memories cross-tenant. SessionLocal "
            f"(laborforge_app) fail-closes that aggregation to 0 rows."
        )

    def test_run_scheduled_health_check_uses_admin_session(self):
        # Anchored on the PlatformIntegrityService import / construction,
        # which is unique to the health-check task.
        self._check_block_for_admin_session("logger.info(\"Running scheduled health check...\")")

    def test_run_scheduled_comprehensive_audit_uses_admin_session(self):
        self._check_block_for_admin_session(
            "logger.info(\"Running scheduled comprehensive audit...\")"
        )


class TestOtherSessionLocalUsesAreUnchanged:
    """Sanity: confirm we didn't accidentally rewrite SessionLocal()
    sites that legitimately operate on RLS-exempt tables (Task,
    LangGraphWorkflow, DiagnosticHistory).

    If this fails, the scope of the change widened beyond what was
    audited.  Re-narrow before merge.
    """

    def test_diagnostics_cleanup_still_uses_session_local(self):
        """``cleanup_diagnostic_history`` operates on DiagnosticHistory
        (no RLS) and never aggregates across tenants. Should still use
        SessionLocal() — switching it would be a no-op behaviour change
        and would make the audit pattern less clear.
        """
        if not DIAGNOSTICS_FILE.is_file():
            pytest.skip("tasks/diagnostics_tasks.py not in this checkout")
        text = DIAGNOSTICS_FILE.read_text(encoding="utf-8")
        block = _block_around(
            text,
            "Cleaning up diagnostic history",
            before=4,
            after=10,
        )
        assert "SessionLocal()" in block and "AdminSessionLocal" not in block, (
            "cleanup_diagnostic_history switched away from SessionLocal — "
            "narrow the fix back to ONLY the integrity-running tasks "
            "(run_scheduled_health_check and run_scheduled_comprehensive_audit)."
        )

    def test_external_mcp_probe_still_uses_session_local(self):
        """run_scheduled_external_mcp_readiness_probe doesn't query
        agent_memories or any RLS-protected table.  Same audit principle
        as above.
        """
        if not DIAGNOSTICS_FILE.is_file():
            pytest.skip("tasks/diagnostics_tasks.py not in this checkout")
        text = DIAGNOSTICS_FILE.read_text(encoding="utf-8")
        block = _block_around(
            text,
            "Running scheduled external MCP readiness probe",
            before=4,
            after=8,
        )
        assert "SessionLocal()" in block and "AdminSessionLocal" not in block, (
            "run_scheduled_external_mcp_readiness_probe switched away from "
            "SessionLocal — it doesn't touch RLS-protected tables and "
            "should remain on the app role."
        )
