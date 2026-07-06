"""
Row-Level Security enforcement tests for agent_memories.

These tests exercise the tenant-isolation backstop added in migration
7a1e9c0b2d4f. They only meaningfully test isolation when `app_db` connects
as a non-BYPASSRLS role (`laborforge_app`) — the docker-compose files and
the initdb script set that up automatically on a fresh volume.

If the test DB happens to connect as postgres superuser, these tests become
permissive (the policy is still evaluated but the superuser bypasses it).
That's documented as a known limitation of RLS + superuser; production must
not connect as superuser, and the gcp_configure_secrets + initdb flow
enforces that.
"""
from __future__ import annotations

import os
import uuid

import pytest

from modules.conversations.memory_store import LaborForgeMemoryStore
from modules.database_rls import rls_ecosystem_context
from modules.models import AgentMemory


def _connection_bypasses_rls(app_db) -> bool:
    """
    Probe whether the current session's role has BYPASSRLS set. We skip
    policy assertions when it does — the tests would appear to fail for the
    wrong reason (superuser seeing everything) instead of exposing a real bug.
    """
    from sqlalchemy import text as _sql_text
    try:
        row = app_db.execute(
            _sql_text(
                "SELECT rolsuper OR rolbypassrls AS bypasses "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ).fetchone()
        return bool(row and row.bypasses)
    except Exception:
        # If we can't probe, assume bypass to avoid false positives.
        return True


def _require_rls_enforced(app_db) -> None:
    """
    Gate for RLS tests: skip locally (so dev-against-superuser doesn't
    produce noise), fail in CI (so an accidentally-misconfigured runner
    role can't ship green builds that prove nothing).

    Set ``PYTEST_RLS_STRICT=1`` in CI environments where the test DB
    role must be RLS-enforced (`laborforge_app`). Without that flag,
    a BYPASSRLS role degrades to skip — matching long-standing local-dev
    behaviour.
    """
    if not _connection_bypasses_rls(app_db):
        return

    msg = (
        "RLS isolation test cannot run against a BYPASSRLS role. "
        "Configure DATABASE_URL to use a non-superuser role "
        "(`laborforge_app` per docker/initdb/01-rls-roles.sh). "
        "The RLS policy is still applied at the DB level but cannot "
        "be exercised from this session."
    )

    if os.environ.get("PYTEST_RLS_STRICT", "").strip().lower() in (
        "1", "true", "yes", "on",
    ):
        pytest.fail(msg)

    pytest.skip(msg)


class TestRLSIsolation:
    def test_query_without_tenant_context_returns_zero_rows(
        self, admin_db, app_db, ecosystem, plain_agent, stub_embedder,
    ):
        """
        Insert a memory (as admin, cross-tenant). Then query agent_memories
        via the app-role session WITHOUT setting app.ecosystem_id. RLS must
        deny all rows.
        """
        _require_rls_enforced(app_db)

        # Insert as admin so we can control the row exists regardless of RLS.
        store = LaborForgeMemoryStore(admin_db, ecosystem_id=ecosystem.id)
        mid = str(uuid.uuid4())
        store.put(
            (ecosystem.id, "agent", plain_agent.id, "facts"),
            mid,
            {"text": "secret-canary-A", "importance": 0.5},
        )

        # No rls_ecosystem_context → app.ecosystem_id is empty → RLS denies.
        app_db.expire_all()
        rows = app_db.query(AgentMemory).filter(
            AgentMemory.memory_id == mid
        ).all()
        assert rows == [], (
            "app session without tenant context must NOT see any memory rows"
        )

    def test_query_with_wrong_tenant_returns_zero_rows(
        self, admin_db, app_db, ecosystem, other_ecosystem, plain_agent, stub_embedder,
    ):
        """A session bound to ecosystem B cannot read ecosystem A's memories."""
        _require_rls_enforced(app_db)

        store = LaborForgeMemoryStore(admin_db, ecosystem_id=ecosystem.id)
        mid = str(uuid.uuid4())
        store.put(
            (ecosystem.id, "agent", plain_agent.id, "facts"),
            mid,
            {"text": "secret-canary-B", "importance": 0.5},
        )

        with rls_ecosystem_context(other_ecosystem.id):
            app_db.expire_all()
            rows = app_db.query(AgentMemory).filter(
                AgentMemory.memory_id == mid
            ).all()
        assert rows == [], (
            "cross-tenant session must NOT see the originating ecosystem's memories"
        )

    def test_query_with_correct_tenant_returns_rows(
        self, admin_db, app_db, ecosystem, plain_agent, stub_embedder,
    ):
        """The matching tenant context unblocks visibility."""
        store = LaborForgeMemoryStore(admin_db, ecosystem_id=ecosystem.id)
        mid = str(uuid.uuid4())
        store.put(
            (ecosystem.id, "agent", plain_agent.id, "facts"),
            mid,
            {"text": "secret-canary-C", "importance": 0.5},
        )

        with rls_ecosystem_context(ecosystem.id):
            app_db.expire_all()
            rows = app_db.query(AgentMemory).filter(
                AgentMemory.memory_id == mid
            ).all()
        assert len(rows) == 1
        assert rows[0].memory_id == mid

    def test_insert_with_wrong_tenant_is_blocked(
        self, app_db, ecosystem, other_ecosystem, plain_agent, stub_embedder,
    ):
        """
        A WITH CHECK clause on the RLS policy prevents inserts that don't
        match the session var — even if the row's ecosystem_id field is set
        to something different in the payload.
        """
        _require_rls_enforced(app_db)

        from sqlalchemy.exc import ProgrammingError, DataError
        import sqlalchemy as sa

        with rls_ecosystem_context(other_ecosystem.id):
            # Try to insert a memory attributed to the OTHER ecosystem's id
            # while session is bound to our own. WITH CHECK should reject.
            mem = AgentMemory(
                ecosystem_id=ecosystem.id,  # <-- mismatch: this will be blocked
                entity_type="agent",
                entity_id=plain_agent.id,
                memory_category="facts",
                memory_id=str(uuid.uuid4()),
                content="contraband",
                importance_score=0.5,
            )
            app_db.add(mem)
            with pytest.raises((sa.exc.IntegrityError, sa.exc.ProgrammingError, Exception)) as excinfo:
                app_db.commit()
        # Error body must reference row security — filters out unrelated failures.
        assert "row-level" in str(excinfo.value).lower() or "policy" in str(excinfo.value).lower() or "check" in str(excinfo.value).lower()
