"""Tests for BrowserSessionService.

This service is critical platform infrastructure for multi-step
browser flows — every agent that wants to chain browser operations
across multiple tool calls goes through it. The failure modes are
"hard to test but need to be solid": race conditions on expiry, TTL
math, cross-tenant access, idempotency of close/fail.

Test surface organization:

- Create: backend validation, attribution validation, TTL defaults,
  initial state passthrough.
- Read: get_session active-only by default, include_inactive flag,
  expired-flip-on-read, cross-ecosystem rejection, list filtering.
- Update: touch happy path, touch on expired raises, state merge
  semantics (partial updates, not overwrite), backend_session_id
  reissue.
- Close/Fail: idempotency, reason recording, distinct lifecycle
  states.
- Maintenance: sweep_expired marks correctly, purge_old_closed
  respects retention window.
- Tenant isolation: every service method enforces ecosystem_id.

Integration-testing this end-to-end (real Postgres + real Playwright
+ real Browserbase) is expensive and most failures here surface at
state-transition boundaries, not at backend-interaction time. The
unit-level surface is exhaustive on purpose.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

import pytest

from modules.services.browser_session_service import (
    DEFAULT_AUDIT_RETENTION,
    DEFAULT_SESSION_TTL,
    BrowserSessionError,
    BrowserSessionInfo,
    BrowserSessionNotFound,
    BrowserSessionService,
    BrowserSessionWrongEcosystem,
)


# ---------------------------------------------------------------------------
# In-memory test harness
# ---------------------------------------------------------------------------

class _FakeDB:
    """Minimal in-memory shim for the queries this service makes."""

    def __init__(self, agents=None, conversations=None, sessions=None):
        self.agents: List[Any] = list(agents or [])
        self.conversations: List[Any] = list(conversations or [])
        self.sessions: List[Any] = list(sessions or [])
        self.added: List[Any] = []
        self.deleted: List[Any] = []
        self.committed = 0
        self.flushed = 0
        self._next_id = 1000

    def add(self, obj):
        if obj.__class__.__name__ == "BrowserSession":
            if not getattr(obj, "id", None):
                obj.id = self._next_id
                self._next_id += 1
            self.sessions.append(obj)
        self.added.append(obj)

    def delete(self, obj):
        self.deleted.append(obj)
        if obj in self.sessions:
            self.sessions.remove(obj)

    def flush(self):
        self.flushed += 1

    def commit(self):
        self.committed += 1

    def query(self, model):
        return _FakeQuery(self, model)


class _FakeQuery:
    def __init__(self, db: _FakeDB, model):
        self.db = db
        self.model = model
        self._filters = []

    def filter(self, *args):
        self._filters.extend(args)
        return self

    def order_by(self, *args):
        return self

    def limit(self, _n):
        return self

    def first(self):
        rows = self._resolve()
        return rows[0] if rows else None

    def all(self):
        return self._resolve()

    def _resolve(self):
        model_name = getattr(self.model, "__name__", str(self.model))
        if "Agent" in model_name:
            rows = list(self.db.agents)
        elif "Conversation" in model_name:
            rows = list(self.db.conversations)
        elif "BrowserSession" in model_name:
            rows = list(self.db.sessions)
        else:
            rows = []
        for clause in self._filters:
            rows = self._apply(rows, clause)
        return rows

    @staticmethod
    def _apply(rows, clause):
        text = str(clause).lower()
        try:
            right = clause.right.value
        except AttributeError:
            try:
                # status.in_() shape
                right = list(clause.right.element.clauses)
                right = [c.value for c in right]
            except Exception:
                right = None

        if "agents.id" in text and right is not None:
            return [r for r in rows if getattr(r, "id", None) == right]
        if "conversations.id" in text and right is not None:
            return [r for r in rows if getattr(r, "id", None) == right]
        if "browser_sessions.session_id" in text and right is not None:
            return [r for r in rows if getattr(r, "session_id", None) == right]
        if "browser_sessions.ecosystem_id" in text and right is not None:
            return [r for r in rows if getattr(r, "ecosystem_id", None) == right]
        if "browser_sessions.agent_id" in text and right is not None:
            return [r for r in rows if getattr(r, "agent_id", None) == right]
        if "browser_sessions.conversation_id" in text and right is not None:
            return [r for r in rows if getattr(r, "conversation_id", None) == right]
        if "browser_sessions.status" in text:
            if isinstance(right, list):
                return [r for r in rows if getattr(r, "status", None) in right]
            if right is not None:
                return [r for r in rows if getattr(r, "status", None) == right]
        if "browser_sessions.expires_at" in text and right is not None:
            return [r for r in rows if getattr(r, "expires_at", None) and r.expires_at <= right]
        if "browser_sessions.closed_at" in text:
            if "is not none" in text:
                return [r for r in rows if getattr(r, "closed_at", None) is not None]
            if right is not None:
                return [r for r in rows if getattr(r, "closed_at", None) and r.closed_at <= right]
        return rows


def _make_agent(*, agent_id=10, ecosystem_id=42):
    return SimpleNamespace(id=agent_id, ecosystem_id=ecosystem_id)


def _make_conversation(*, conversation_id=100, ecosystem_id=42):
    return SimpleNamespace(id=conversation_id, ecosystem_id=ecosystem_id)


# ---------------------------------------------------------------------------
# create_session
# ---------------------------------------------------------------------------

class TestCreateSession:

    def test_minimum_required_fields(self):
        db = _FakeDB()
        svc = BrowserSessionService(db, ecosystem_id=42)
        info = svc.create_session(backend="playwright")
        assert info.session_id  # uuid hex
        assert info.ecosystem_id == 42
        assert info.backend == "playwright"
        assert info.status == "active"
        # Default TTL applied
        created = datetime.fromisoformat(info.created_at)
        expires = datetime.fromisoformat(info.expires_at)
        delta = expires - created
        assert abs(delta.total_seconds() - DEFAULT_SESSION_TTL.total_seconds()) < 5

    def test_backend_required(self):
        db = _FakeDB()
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionError):
            svc.create_session(backend="")
        with pytest.raises(BrowserSessionError):
            svc.create_session(backend="   ")

    def test_with_full_attribution(self):
        db = _FakeDB(
            agents=[_make_agent(agent_id=10, ecosystem_id=42)],
            conversations=[_make_conversation(conversation_id=100, ecosystem_id=42)],
        )
        svc = BrowserSessionService(db, ecosystem_id=42)
        info = svc.create_session(
            backend="browserbase",
            agent_id=10,
            conversation_id=100,
            backend_session_id="bb-session-abc123",
            initial_state={"current_url": "https://substack.com/sign-in"},
        )
        assert info.agent_id == 10
        assert info.conversation_id == 100
        assert info.backend_session_id == "bb-session-abc123"
        assert info.state["current_url"] == "https://substack.com/sign-in"

    def test_custom_ttl(self):
        db = _FakeDB()
        svc = BrowserSessionService(db, ecosystem_id=42)
        info = svc.create_session(backend="playwright", ttl=timedelta(hours=12))
        created = datetime.fromisoformat(info.created_at)
        expires = datetime.fromisoformat(info.expires_at)
        assert abs((expires - created).total_seconds() - 12 * 3600) < 5

    def test_rejects_agent_in_different_ecosystem(self):
        db = _FakeDB(agents=[_make_agent(agent_id=10, ecosystem_id=99)])
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionError, match="belongs to ecosystem 99"):
            svc.create_session(backend="playwright", agent_id=10)

    def test_rejects_missing_agent(self):
        db = _FakeDB(agents=[])
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionError, match="not found"):
            svc.create_session(backend="playwright", agent_id=999)

    def test_rejects_conversation_in_different_ecosystem(self):
        db = _FakeDB(
            conversations=[_make_conversation(conversation_id=100, ecosystem_id=99)],
        )
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionError, match="belongs to ecosystem 99"):
            svc.create_session(backend="playwright", conversation_id=100)


# ---------------------------------------------------------------------------
# get_session
# ---------------------------------------------------------------------------

class TestGetSession:

    def _make_session(self, **overrides):
        defaults = dict(
            id=1,
            session_id="sess-abc",
            ecosystem_id=42,
            agent_id=None,
            conversation_id=None,
            backend="playwright",
            backend_session_id=None,
            status="active",
            state={},
            last_error=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            last_used_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + DEFAULT_SESSION_TTL,
            closed_at=None,
        )
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    def test_get_active_session(self):
        sess = self._make_session()
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        info = svc.get_session("sess-abc")
        assert info is not None
        assert info.session_id == "sess-abc"

    def test_get_returns_none_for_missing(self):
        db = _FakeDB()
        svc = BrowserSessionService(db, ecosystem_id=42)
        assert svc.get_session("nope") is None

    def test_cross_ecosystem_raises_wrong_ecosystem(self):
        sess = self._make_session(ecosystem_id=99)
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionWrongEcosystem):
            svc.get_session("sess-abc")

    def test_get_returns_none_for_closed_by_default(self):
        sess = self._make_session(status="closed")
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        assert svc.get_session("sess-abc") is None

    def test_get_returns_closed_when_include_inactive(self):
        sess = self._make_session(status="closed")
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        info = svc.get_session("sess-abc", include_inactive=True)
        assert info is not None and info.status == "closed"

    def test_expired_row_flipped_to_expired_on_read(self):
        """Active row whose expires_at has passed → service flips status
        to expired as a side effect of get_session."""
        sess = self._make_session(
            status="active",
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        result = svc.get_session("sess-abc")
        assert result is None  # not returned for active-only callers
        assert sess.status == "expired"
        assert sess.closed_at is not None

    def test_expired_row_returned_when_include_inactive(self):
        sess = self._make_session(
            status="active",
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        info = svc.get_session("sess-abc", include_inactive=True)
        assert info is not None and info.status == "expired"


# ---------------------------------------------------------------------------
# touch_session
# ---------------------------------------------------------------------------

class TestTouchSession:

    def _make_active(self, **overrides):
        defaults = dict(
            id=1,
            session_id="sess-abc",
            ecosystem_id=42,
            agent_id=None,
            conversation_id=None,
            backend="playwright",
            backend_session_id=None,
            status="active",
            state={"old": "value"},
            last_error=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            last_used_at=datetime.now(timezone.utc) - timedelta(minutes=10),
            expires_at=datetime.now(timezone.utc) + DEFAULT_SESSION_TTL,
            closed_at=None,
        )
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    def test_touch_refreshes_last_used_at(self):
        sess = self._make_active()
        old_last_used = sess.last_used_at
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        svc.touch_session("sess-abc")
        assert sess.last_used_at > old_last_used

    def test_touch_merges_state_not_overwrites(self):
        sess = self._make_active(state={"a": 1, "b": 2})
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        svc.touch_session("sess-abc", state_updates={"b": 99, "c": 3})
        assert sess.state == {"a": 1, "b": 99, "c": 3}

    def test_touch_updates_backend_session_id(self):
        sess = self._make_active(backend_session_id="old-handle")
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        svc.touch_session("sess-abc", backend_session_id="new-handle")
        assert sess.backend_session_id == "new-handle"

    def test_touch_missing_raises_not_found(self):
        db = _FakeDB()
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionNotFound):
            svc.touch_session("nope")

    def test_touch_closed_raises(self):
        sess = self._make_active(status="closed")
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionError):
            svc.touch_session("sess-abc")

    def test_touch_expired_marks_and_raises(self):
        sess = self._make_active(
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=10),
        )
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionError, match="expired"):
            svc.touch_session("sess-abc")
        assert sess.status == "expired"


# ---------------------------------------------------------------------------
# close / fail
# ---------------------------------------------------------------------------

class TestCloseAndFail:

    def _make_active(self):
        return SimpleNamespace(
            id=1,
            session_id="sess-abc",
            ecosystem_id=42,
            agent_id=None,
            conversation_id=None,
            backend="playwright",
            backend_session_id=None,
            status="active",
            state={},
            last_error=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            last_used_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + DEFAULT_SESSION_TTL,
            closed_at=None,
        )

    def test_close_active_returns_true(self):
        sess = self._make_active()
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        assert svc.close_session("sess-abc") is True
        assert sess.status == "closed"
        assert sess.closed_at is not None

    def test_close_idempotent(self):
        sess = self._make_active()
        sess.status = "closed"
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        assert svc.close_session("sess-abc") is False

    def test_close_missing_returns_false(self):
        db = _FakeDB()
        svc = BrowserSessionService(db, ecosystem_id=42)
        assert svc.close_session("nope") is False

    def test_close_with_reason_recorded_in_state(self):
        sess = self._make_active()
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        svc.close_session("sess-abc", reason="agent finished publish flow")
        assert sess.state["close_reason"] == "agent finished publish flow"
        assert "closed_at_iso" in sess.state

    def test_fail_marks_failed_with_error(self):
        sess = self._make_active()
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        assert svc.fail_session("sess-abc", error="backend timeout") is True
        assert sess.status == "failed"
        assert sess.last_error == "backend timeout"

    def test_fail_requires_error_message(self):
        sess = self._make_active()
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionError):
            svc.fail_session("sess-abc", error="")
        with pytest.raises(BrowserSessionError):
            svc.fail_session("sess-abc", error="   ")

    def test_fail_idempotent_on_already_closed(self):
        sess = self._make_active()
        sess.status = "closed"
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        assert svc.fail_session("sess-abc", error="late error") is False


# ---------------------------------------------------------------------------
# extend_session
# ---------------------------------------------------------------------------

class TestExtendSession:

    def test_extend_from_now_not_from_old_expires_at(self):
        """A near-expired session that's still active should get a
        fresh TTL window measured from now, not from the old expires_at."""
        old_expires = datetime.now(timezone.utc) + timedelta(seconds=30)
        sess = SimpleNamespace(
            id=1,
            session_id="sess-abc",
            ecosystem_id=42,
            agent_id=None,
            conversation_id=None,
            backend="playwright",
            backend_session_id=None,
            status="active",
            state={},
            last_error=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            last_used_at=datetime.now(timezone.utc),
            expires_at=old_expires,
            closed_at=None,
        )
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        svc.extend_session("sess-abc", extension=timedelta(hours=4))
        # New expires_at should be ~now+4h, not old_expires+4h.
        expected = datetime.now(timezone.utc) + timedelta(hours=4)
        assert abs((sess.expires_at - expected).total_seconds()) < 5


# ---------------------------------------------------------------------------
# Maintenance sweeps
# ---------------------------------------------------------------------------

class TestSweepsAndPurges:

    def _make_session(self, **overrides):
        defaults = dict(
            id=1,
            session_id="sess",
            ecosystem_id=42,
            agent_id=None,
            conversation_id=None,
            backend="playwright",
            backend_session_id=None,
            status="active",
            state={},
            last_error=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            last_used_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + DEFAULT_SESSION_TTL,
            closed_at=None,
        )
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    def test_sweep_marks_expired_active_rows(self):
        active = self._make_session(
            session_id="s1",
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        unaffected = self._make_session(
            id=2, session_id="s2",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        )
        db = _FakeDB(sessions=[active, unaffected])
        svc = BrowserSessionService(db, ecosystem_id=42)
        marked = svc.sweep_expired()
        assert marked == 1
        assert active.status == "expired"
        assert unaffected.status == "active"

    def test_purge_deletes_old_closed_rows(self):
        old_closed = self._make_session(
            session_id="old",
            status="closed",
            closed_at=datetime.now(timezone.utc) - timedelta(days=10),
        )
        recent_closed = self._make_session(
            id=2, session_id="recent",
            status="closed",
            closed_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )
        active = self._make_session(id=3, session_id="active", status="active")
        db = _FakeDB(sessions=[old_closed, recent_closed, active])
        svc = BrowserSessionService(db, ecosystem_id=42)
        purged = svc.purge_old_closed_sessions()
        assert purged == 1
        assert old_closed in db.deleted
        assert recent_closed not in db.deleted
        assert active not in db.deleted


# ---------------------------------------------------------------------------
# list_active_sessions
# ---------------------------------------------------------------------------

class TestListActiveSessions:

    def _make_session(self, **overrides):
        defaults = dict(
            id=1,
            session_id="s",
            ecosystem_id=42,
            agent_id=None,
            conversation_id=None,
            backend="playwright",
            backend_session_id=None,
            status="active",
            state={},
            last_error=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            last_used_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + DEFAULT_SESSION_TTL,
            closed_at=None,
        )
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    def test_lists_only_active(self):
        active = self._make_session(session_id="a")
        closed = self._make_session(id=2, session_id="b", status="closed")
        db = _FakeDB(sessions=[active, closed])
        svc = BrowserSessionService(db, ecosystem_id=42)
        results = svc.list_active_sessions()
        ids = [r.session_id for r in results]
        assert "a" in ids and "b" not in ids

    def test_filter_by_agent(self):
        a1 = self._make_session(id=1, session_id="a", agent_id=10)
        a2 = self._make_session(id=2, session_id="b", agent_id=11)
        db = _FakeDB(sessions=[a1, a2])
        svc = BrowserSessionService(db, ecosystem_id=42)
        results = svc.list_active_sessions(agent_id=10)
        assert [r.session_id for r in results] == ["a"]

    def test_filter_by_conversation(self):
        c1 = self._make_session(id=1, session_id="a", conversation_id=100)
        c2 = self._make_session(id=2, session_id="b", conversation_id=101)
        db = _FakeDB(sessions=[c1, c2])
        svc = BrowserSessionService(db, ecosystem_id=42)
        results = svc.list_active_sessions(conversation_id=100)
        assert [r.session_id for r in results] == ["a"]


# ---------------------------------------------------------------------------
# Tenant isolation invariants
# ---------------------------------------------------------------------------

class TestTenantIsolation:

    def _make_session(self, **overrides):
        defaults = dict(
            id=1,
            session_id="sess-cross",
            ecosystem_id=99,  # different ecosystem
            agent_id=None,
            conversation_id=None,
            backend="playwright",
            backend_session_id=None,
            status="active",
            state={},
            last_error=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            last_used_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + DEFAULT_SESSION_TTL,
            closed_at=None,
        )
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    def test_touch_cross_ecosystem_raises(self):
        sess = self._make_session()
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionWrongEcosystem):
            svc.touch_session("sess-cross")

    def test_close_cross_ecosystem_raises(self):
        sess = self._make_session()
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionWrongEcosystem):
            svc.close_session("sess-cross")

    def test_extend_cross_ecosystem_raises(self):
        sess = self._make_session()
        db = _FakeDB(sessions=[sess])
        svc = BrowserSessionService(db, ecosystem_id=42)
        with pytest.raises(BrowserSessionWrongEcosystem):
            svc.extend_session("sess-cross")
