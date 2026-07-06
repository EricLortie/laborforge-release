"""Regression guard: dashboard snapshot tasks must use AdminDatabaseTask.

Background — June 2026 status-page audit
----------------------------------------

The public status page started showing ``memories_total: 0`` despite the
``memory.system_health`` integrity check independently reporting ~120
memories in the same DB.  Two integrity checks even disagreed with each
other (one bypassed RLS, one didn't).

Root cause: ``modules.tasks.dashboard_tasks.generate_dashboard_snapshot``
and ``generate_ecosystem_snapshot`` ran under ``base=DatabaseTask``,
which uses ``SessionLocal()`` (the ``laborforge_app`` Postgres role —
NO ``BYPASSRLS``).  When the snapshot generator did
``self.db.query(AgentMemory).count()`` it hit the RLS ``tenant_isolation``
policy on ``agent_memories`` (FORCE ROW LEVEL SECURITY, alembic
``7a1e9c0b2d4f``) with no ``app.ecosystem_id`` session variable set —
fail-closed, zero rows.  The snapshot was then read by ``/status`` and
the broken zero propagated to every memory metric on the public page.

The fix is to use ``AdminDatabaseTask`` (``laborforge_admin``,
``BYPASSRLS``).  Its docstring even calls out "memory metric
aggregation, cost reconciliation, cross-tenant cleanup" as the canonical
use case.

These tests pin the base-class contract via source inspection so a
future "drop ``Admin`` for consistency" cleanup can't silently revert
the regression.
"""

from __future__ import annotations

import inspect

from modules.tasks import dashboard_tasks
from modules.tasks.base import AdminDatabaseTask


class TestSnapshotTasksUseAdminSession:
    def test_generate_dashboard_snapshot_uses_admin_session(self):
        """Platform-wide snapshot must run under BYPASSRLS or memory counts
        and any other RLS-protected aggregation will silently return 0.
        """
        task = dashboard_tasks.generate_dashboard_snapshot
        # Celery task instances expose the base class via __class__ MRO.
        assert isinstance(task, AdminDatabaseTask) or issubclass(
            type(task), AdminDatabaseTask
        ), (
            "generate_dashboard_snapshot must use AdminDatabaseTask "
            "(BYPASSRLS); see test docstring for the fail-closed RLS "
            "regression this guards against."
        )

    def test_generate_ecosystem_snapshot_uses_admin_session(self):
        """Per-ecosystem snapshot ALSO runs across multiple RLS-protected
        tables; while it has an ecosystem_id it'd still need to set
        app.ecosystem_id inside the transaction to read memory tables under
        laborforge_app.  Easier and consistent to keep it on the same admin
        path as the orchestrator.
        """
        task = dashboard_tasks.generate_ecosystem_snapshot
        assert isinstance(task, AdminDatabaseTask) or issubclass(
            type(task), AdminDatabaseTask
        ), (
            "generate_ecosystem_snapshot must use AdminDatabaseTask "
            "(BYPASSRLS) for the same reason as generate_dashboard_snapshot."
        )


class TestSeedWarmupUsesAdminSession:
    """The post-seed warmup at scripts/seed/run_seed.py builds initial
    snapshots so /status isn't stale until the next Celery beat tick.
    That code path was using the seed orchestrator's own ``db`` session
    (RLS-bound) and so baked the same broken zero into the very first
    snapshot served after every fresh seed.

    Pin the source to ensure the warmup explicitly uses AdminSessionLocal.
    Source-inspection because run_seed runs in a different stack than
    the test runner and importing it pulls a large dependency graph.
    """

    def test_run_seed_warmup_imports_admin_session_local(self):
        from pathlib import Path

        seed_py = (
            Path(__file__).resolve().parents[3]
            / "scripts"
            / "seed"
            / "run_seed.py"
        )
        if not seed_py.is_file():
            import pytest

            pytest.skip("run_seed.py not found in this checkout")
        text = seed_py.read_text(encoding="utf-8")

        # The warmup block is delineated by the "Warm dashboard snapshots"
        # comment.  We want to confirm that block imports AdminSessionLocal
        # rather than reusing the outer `db` for DashboardSnapshotService.
        warmup_anchor = "Warm dashboard snapshots immediately so /status"
        assert warmup_anchor in text, (
            "Couldn't locate the dashboard warmup block in run_seed.py; "
            "if it moved, update this test."
        )
        warmup_section = text[text.index(warmup_anchor):]
        warmup_section = warmup_section[: warmup_section.find("\n        except ") + 200]

        assert "AdminSessionLocal" in warmup_section, (
            "Dashboard warmup block in run_seed.py must instantiate "
            "DashboardSnapshotService with an AdminSessionLocal (BYPASSRLS) "
            "session.  Using the outer `db` (laborforge_app) makes "
            "memories_total: 0 the baked-in value on every fresh seed."
        )
        assert "DashboardSnapshotService(admin_db)" in warmup_section or (
            "DashboardSnapshotService(\n" in warmup_section
            and "admin_db" in warmup_section
        ), (
            "DashboardSnapshotService must be constructed with the admin_db "
            "session (not the outer `db`)."
        )


class TestAdminDatabaseTaskStillExportsExpectedShape:
    """If someone renames AdminDatabaseTask or changes its session attr,
    the tests above will fail in confusing ways.  This narrow test gives
    the next maintainer a clear signal about what changed.
    """

    def test_admin_database_task_has_db_property(self):
        assert hasattr(AdminDatabaseTask, "db"), (
            "AdminDatabaseTask must expose a `db` property returning a "
            "session bound to AdminSessionLocal (BYPASSRLS)."
        )
        # The property's getter source should mention AdminSessionLocal.
        db_prop = inspect.getsource(AdminDatabaseTask.db.fget)
        assert "AdminSessionLocal" in db_prop, (
            "AdminDatabaseTask.db must instantiate AdminSessionLocal — "
            "anything else defeats the BYPASSRLS contract that snapshot "
            "aggregation relies on."
        )
