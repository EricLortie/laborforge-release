"""Unit tests for the in-process MCP permission cache.

Covers the four behaviors required by the cache contract:
1. Cache hit returns the same decision as the DB without re-querying.
2. TTL expiry forces a re-query.
3. _evict_permission_cache removes the entry and forces a re-query.
4. Concurrent writes don't corrupt the dict.
"""

from __future__ import annotations

import threading
from unittest.mock import MagicMock, patch

import pytest

from modules.mcp import tool_execution as te


def _make_db_mock(*, permission_row=None):
    """Build a SessionLocal mock that satisfies validate_mcp_tool_permission.

    Returns (session_local_mock, db_mock). session_local_mock.call_count is
    the spy used to assert how often the function had to open a session.
    """
    agent = MagicMock(id=1, ecosystem_id=10)
    server = MagicMock(id=2, ecosystem_id=None, enabled=True)

    def query_side(model):
        # Lazy imports inside the function under test mean we have to match
        # by class name rather than identity.
        name = getattr(model, "__name__", str(model))
        q = MagicMock()
        q.filter.return_value = q
        if name == "Agent":
            q.first.return_value = agent
        elif name == "MCPServerInstance":
            q.first.return_value = server
        elif name == "AgentMCPPermission":
            q.first.return_value = permission_row
        else:
            q.first.return_value = None
        return q

    db = MagicMock()
    db.query.side_effect = query_side
    return MagicMock(return_value=db), db


@pytest.fixture(autouse=True)
def _isolate_cache():
    te._evict_permission_cache()
    yield
    te._evict_permission_cache()


def test_cache_hit_returns_same_result_without_requerying():
    """Second call for same (agent, server) skips SessionLocal entirely."""
    perm = MagicMock(enabled=True, allowed_tools=None, denied_tools=["banned"])
    session_local, _db = _make_db_mock(permission_row=perm)

    with patch.object(te, "SessionLocal", session_local):
        # Miss -> queries DB.
        ok1, _ = te.validate_mcp_tool_permission(
            agent_id=1, server_id=2, tool_name="ok", ecosystem_id=10
        )
        assert ok1 is True
        assert session_local.call_count == 1

        # Hit -> no DB.
        ok2, _ = te.validate_mcp_tool_permission(
            agent_id=1, server_id=2, tool_name="ok", ecosystem_id=10
        )
        assert ok2 is True
        assert session_local.call_count == 1, "cache hit must not open a session"

        # Per-tool decision replays against snapshot (still no DB).
        ok3, reason3 = te.validate_mcp_tool_permission(
            agent_id=1, server_id=2, tool_name="banned", ecosystem_id=10
        )
        assert ok3 is False
        assert reason3 == "Tool 'banned' is explicitly denied for agent"
        assert session_local.call_count == 1


def test_ttl_expiry_triggers_requery(monkeypatch):
    """After the TTL window elapses, the next call must re-query the DB."""
    session_local, _db = _make_db_mock()
    with patch.object(te, "SessionLocal", session_local):
        te.validate_mcp_tool_permission(
            agent_id=1, server_id=2, tool_name="t", ecosystem_id=10
        )
        assert session_local.call_count == 1

        # Fast-forward time past the TTL.
        original_time = te._time.time
        fake_now = original_time() + te._PERMISSION_CACHE_TTL_SECONDS + 1
        monkeypatch.setattr(te._time, "time", lambda: fake_now)

        te.validate_mcp_tool_permission(
            agent_id=1, server_id=2, tool_name="t", ecosystem_id=10
        )
        assert session_local.call_count == 2


def test_eviction_helper_drops_entries_and_forces_requery():
    """The three eviction modes (pair / server / clear-all) work correctly."""
    session_local, _db = _make_db_mock()
    with patch.object(te, "SessionLocal", session_local):
        # Populate cache for three pairs.
        for aid, sid in [(1, 10), (1, 20), (2, 10)]:
            te.validate_mcp_tool_permission(
                agent_id=aid, server_id=sid, tool_name="t", ecosystem_id=10
            )
        baseline = session_local.call_count
        assert baseline == 3

        # Pair eviction.
        assert te._evict_permission_cache(agent_id=1, server_id=10) == 1
        assert te._get_cached_permission_snapshot(1, 10) is None
        assert te._get_cached_permission_snapshot(1, 20) is not None
        assert te._get_cached_permission_snapshot(2, 10) is not None

        # Server-wide eviction (used by instance DELETE) drops every entry
        # for that server, leaves others alone.
        assert te._evict_permission_cache(server_id=20) == 1
        assert te._get_cached_permission_snapshot(1, 20) is None
        assert te._get_cached_permission_snapshot(2, 10) is not None

        # Forces a re-query on next call.
        te.validate_mcp_tool_permission(
            agent_id=1, server_id=10, tool_name="t", ecosystem_id=10
        )
        assert session_local.call_count == baseline + 1

        # Clear-all.
        assert te._evict_permission_cache() >= 1
        assert te._get_cached_permission_snapshot(2, 10) is None


def test_concurrent_writes_do_not_corrupt_cache():
    """Many threads populating the cache in parallel produce a consistent dict."""
    session_local, _db = _make_db_mock()
    errors: list[BaseException] = []

    def worker(agent_id: int):
        try:
            for _ in range(20):
                te.validate_mcp_tool_permission(
                    agent_id=agent_id,
                    server_id=2,
                    tool_name="t",
                    ecosystem_id=10,
                )
        except BaseException as e:  # pragma: no cover
            errors.append(e)

    # Start at 1: agent_id=0 short-circuits before reaching the cache.
    agent_ids = list(range(1, 17))
    # Patch SessionLocal once for all threads — patch.object isn't thread-safe
    # because __exit__ restores the original attribute, and overlapping
    # enter/exit windows can briefly unpatch SessionLocal under another thread.
    with patch.object(te, "SessionLocal", session_local):
        threads = [threading.Thread(target=worker, args=(aid,)) for aid in agent_ids]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert errors == [], f"worker threads raised: {errors}"
    for aid in agent_ids:
        assert te._get_cached_permission_snapshot(aid, 2) is not None
