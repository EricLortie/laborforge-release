"""Audit completeness tests (Phase 6.5).

CLAUDE.md and the launch plan call for audit-log guarantees:

  - Every privileged operation produces a LogEntry row.
  - Log rows are append-only against the request-path role
    (`laborforge_app`): no DELETE, no UPDATE on log_entries.
  - LogEntry schema has the columns required for compliance auditing.
  - Static check: no code path in modules/api/ or modules/services/
    mutates log_entries (UPDATE / DELETE / TRUNCATE).

This file is the structural / mechanical guard. Per-operation completeness
("create_user produces a LogEntry") belongs in a follow-up that wraps
each privileged op end-to-end.

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/test_audit_log_completeness.py -v
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import text


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


# ---------------------------------------------------------------------------
# Schema contract — LogEntry has the columns compliance needs
# ---------------------------------------------------------------------------


class TestLogEntrySchema:
    """LogEntry must carry the fields a regulator would expect: who,
    what, when, in what tenant, with what outcome."""

    def test_log_entry_model_imports(self):
        from modules.models import LogEntry
        assert LogEntry is not None

    def test_log_entry_has_compliance_required_columns(self):
        from modules.models import LogEntry

        columns = {c.name for c in LogEntry.__table__.columns}

        # Identity + temporal: WHO and WHEN
        assert "timestamp" in columns
        assert "user_id" in columns
        assert "agent_id" in columns

        # Tenant scope: in which ecosystem did this happen?
        assert "ecosystem_id" in columns
        assert "log_scope" in columns
        assert "tenant_isolated" in columns

        # Action / outcome: WHAT and how did it go?
        assert "message" in columns
        assert "level" in columns
        assert "category" in columns
        assert "success" in columns

        # Tracing for cross-service correlation
        assert "trace_id" in columns
        assert "span_id" in columns
        assert "operation_name" in columns

    def test_tenant_isolated_column_is_indexed(self):
        from modules.models import LogEntry

        for col in LogEntry.__table__.columns:
            if col.name == "ecosystem_id":
                assert col.index, "ecosystem_id must be indexed for tenant queries"


# ---------------------------------------------------------------------------
# Static check — no app code mutates log_entries
# ---------------------------------------------------------------------------


class TestNoMutationOfLogEntries:
    """Audit logs must be append-only. Scan modules/api/ and
    modules/services/ for code paths that would mutate log_entries.

    Excludes:
      - test files (this file itself is exempt)
      - migrations
      - audit-justified maintenance code (gated behind explicit allow comments)
    """

    EXCLUDED_DIRS = {
        "alembic",
        "tests",
        "_pending_migrations",
        "frozen_schemas",
        "__pycache__",
        ".pyc",
    }

    # Patterns that would mutate log_entries.
    MUTATION_PATTERNS = [
        re.compile(r"\bUPDATE\s+log_entries\b", re.IGNORECASE),
        re.compile(r"\bDELETE\s+FROM\s+log_entries\b", re.IGNORECASE),
        re.compile(r"\bTRUNCATE\s+log_entries\b", re.IGNORECASE),
        # SQLAlchemy ORM forms
        re.compile(r"LogEntry\)\s*\.update\("),
        re.compile(r"LogEntry\)\s*\.delete\("),
        re.compile(r"db\.delete\(.*LogEntry\b"),
    ]

    # Files allowed to mutate log_entries (e.g. retention policy code with
    # a documented audit justification).
    ALLOWED_FILES = {
        # GDPR-style cascade: when a memory entity is purged, audit log
        # rows ABOUT that entity must also be removed. Runs via the
        # admin (BYPASSRLS) role, not the request path. The DELETE is
        # narrowly scoped to rows matching the purged entity_id and
        # cannot rewrite history about other entities.
        "modules/services/memory_purge_service.py",
        # Log retention: the prune_log_entries beat task DELETEs log_entries
        # older than the configured window to keep the table bounded. Runs
        # under laborforge_admin (AdminDatabaseTask), NOT the request path,
        # and is purely age-scoped — it cannot target or rewrite specific
        # audit history. See modules/tasks/log_retention_tasks.py.
        "modules/tasks/log_retention_tasks.py",
    }

    def _scan_files(self, base_dir: Path) -> list[tuple[str, int, str]]:
        violations: list[tuple[str, int, str]] = []
        for path in base_dir.rglob("*.py"):
            sp = str(path)
            if any(excl in sp for excl in self.EXCLUDED_DIRS):
                continue
            rel = str(path.relative_to(PROJECT_ROOT)).replace("\\", "/")
            if rel in self.ALLOWED_FILES:
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except Exception:
                continue
            for line_idx, line in enumerate(content.splitlines(), start=1):
                if line.strip().startswith("#"):
                    continue
                for pat in self.MUTATION_PATTERNS:
                    if pat.search(line):
                        violations.append((rel, line_idx, line.strip()))
                        break
        return violations

    def test_modules_api_does_not_mutate_log_entries(self):
        violations = self._scan_files(PROJECT_ROOT / "modules" / "api")
        assert not violations, (
            "Found code in modules/api/ that mutates log_entries — "
            "audit logs must be append-only.\nViolations: "
            f"{violations[:5]}"
            + (f" ... and {len(violations) - 5} more" if len(violations) > 5 else "")
        )

    def test_modules_services_does_not_mutate_log_entries(self):
        violations = self._scan_files(PROJECT_ROOT / "modules" / "services")
        assert not violations, (
            "Found code in modules/services/ that mutates log_entries — "
            "audit logs must be append-only.\nViolations: "
            f"{violations[:5]}"
            + (f" ... and {len(violations) - 5} more" if len(violations) > 5 else "")
        )

    def test_modules_tasks_does_not_mutate_log_entries(self):
        # Celery beat tasks include things like log retention. If one of
        # those legitimately needs to mutate, add a justified exemption to
        # ALLOWED_FILES.
        violations = self._scan_files(PROJECT_ROOT / "modules" / "tasks")
        assert not violations, (
            "Found code in modules/tasks/ that mutates log_entries — "
            "if retention is needed, add a justified ALLOWED_FILES entry "
            "with a comment explaining the audit policy. "
            f"Violations: {violations[:5]}"
        )


# ---------------------------------------------------------------------------
# DB role contract — laborforge_app should not have DELETE on log_entries
# ---------------------------------------------------------------------------


class TestLogEntryRolePrivileges:
    """The request-path role (`laborforge_app`) must not have DELETE on
    log_entries. INSERT yes (so request handlers can log); UPDATE/DELETE
    no (so a compromised request path can't tamper with the audit trail).

    Skips in dev environments where the test DB doesn't have the RLS
    roles configured (the schema-isolated test DB connects as postgres
    superuser by default).
    """

    def test_app_role_lacks_delete_on_log_entries(self):
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            # If we're running as a BYPASSRLS / superuser role, the grant
            # check below isn't meaningful — production must run as
            # laborforge_app so the grants actually apply.
            current_role = db.execute(text("SELECT current_user")).scalar()
            is_super = db.execute(
                text(
                    "SELECT rolsuper OR rolbypassrls "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            ).scalar()
            if is_super:
                pytest.skip(
                    f"Current role {current_role!r} bypasses RLS / has "
                    "superuser. Run against a non-superuser role to "
                    "verify the grant contract."
                )

            # Probe the actual grants on log_entries for the current role.
            # has_table_privilege returns True iff the role can perform the
            # named action.
            can_insert = db.execute(
                text(
                    "SELECT has_table_privilege(current_user, 'log_entries', 'INSERT')"
                )
            ).scalar()
            can_update = db.execute(
                text(
                    "SELECT has_table_privilege(current_user, 'log_entries', 'UPDATE')"
                )
            ).scalar()
            can_delete = db.execute(
                text(
                    "SELECT has_table_privilege(current_user, 'log_entries', 'DELETE')"
                )
            ).scalar()

            # Request-path role: append-only.
            assert can_insert, (
                f"Role {current_role!r} cannot INSERT into log_entries — "
                "request handlers won't be able to log."
            )

            # Request-path role: append-only — UPDATE must be revoked so a
            # compromised handler cannot rewrite audit history. Enforced by
            # alembic migration aud1tappnd_revoke_update_on_log_entries_from_app
            # and by the initdb bootstrap.
            assert not can_update, (
                f"Role {current_role!r} has UPDATE on log_entries — audit "
                "trail can be rewritten from the request path. Check that "
                "the REVOKE migration "
                "(aud1tappnd_revoke_update_on_log_entries_from_app) has "
                "been applied."
            )

            # Request-path role: append-only — DELETE must also be revoked so a
            # compromised handler cannot destroy audit history. Enforced by
            # alembic migration aud1tdelete1_revoke_delete_on_log_entries
            # (sibling to the UPDATE revoke above). Legitimate pruning runs
            # under laborforge_admin (the prune_log_entries retention beat
            # task), not the request-path role.
            assert not can_delete, (
                f"Role {current_role!r} has DELETE on log_entries — audit "
                "trail can be destroyed from the request path. Check that "
                "the REVOKE migration "
                "(aud1tdelete1_revoke_delete_on_log_entries) has been applied."
            )
        finally:
            db.close()


# ---------------------------------------------------------------------------
# Manual write — verify the table actually accepts an audit row
# ---------------------------------------------------------------------------


class TestLogEntryWritePath:
    """Sanity: the model can be instantiated, written, and read back.
    If this fails, every audit log write in production is silently
    broken."""

    def test_can_insert_and_read_back_a_log_entry(self):
        import uuid as _uuid
        from datetime import datetime, timezone

        from modules.database import SessionLocal
        from modules.models import LogEntry

        db = SessionLocal()
        log_id = str(_uuid.uuid4())
        try:
            entry = LogEntry(
                log_id=log_id,
                timestamp=datetime.now(timezone.utc),
                level=20,
                message="test_audit: insert + read-back probe",
                category="test",
                tenant_isolated=False,
            )
            db.add(entry)
            db.commit()

            roundtrip = (
                db.query(LogEntry).filter(LogEntry.log_id == log_id).first()
            )
            assert roundtrip is not None
            assert roundtrip.message.startswith("test_audit:")
        finally:
            # Clean up after ourselves. This is the ONE place in the
            # codebase that legitimately deletes a log entry — and it's
            # a test fixture, not application code.
            db.query(LogEntry).filter(LogEntry.log_id == log_id).delete()
            db.commit()
            db.close()
