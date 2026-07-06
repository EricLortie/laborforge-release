"""Tests for ApprovalGateService.

The service handles every state transition in the approval lifecycle
(pending → approved/denied/timed_out/errored), enforces tenant
isolation at every method, and survives process restarts via the DB
row. The failures here surface at state-transition boundaries — the
exact spots that integration tests at the next layer up have a hard
time exercising. Unit coverage is exhaustive on purpose.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

import pytest

from modules.services.approval_gate_service import (
    DEFAULT_APPROVAL_TIMEOUT,
    ApprovalAlreadyDecided,
    ApprovalGateError,
    ApprovalGateService,
    ApprovalOutcome,
    ApprovalRequestInfo,
    ApprovalRequestNotFound,
    ApprovalRequestWrongEcosystem,
)


# ---------------------------------------------------------------------------
# In-memory db harness
# ---------------------------------------------------------------------------

class _FakeDB:
    def __init__(self, agents=None, conversations=None, requests=None, users=None):
        self.agents: List[Any] = list(agents or [])
        self.conversations: List[Any] = list(conversations or [])
        self.requests: List[Any] = list(requests or [])
        self.users: List[Any] = list(users or [])
        self.added: List[Any] = []
        self.deleted: List[Any] = []
        self.committed = 0
        self._next_id = 1000

    def add(self, obj):
        if obj.__class__.__name__ == "ToolApprovalRequest":
            if not getattr(obj, "id", None):
                obj.id = self._next_id
                self._next_id += 1
            self.requests.append(obj)
        self.added.append(obj)

    def delete(self, obj):
        self.deleted.append(obj)
        if obj in self.requests:
            self.requests.remove(obj)

    def flush(self):
        pass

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

    def join(self, *args, **kwargs):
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
        elif "ToolApprovalRequest" in model_name:
            rows = list(self.db.requests)
        elif "User" in model_name:
            rows = list(self.db.users)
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
                right = [c.value for c in clause.right.element.clauses]
            except Exception:
                right = None

        if "agents.id" in text and right is not None:
            return [r for r in rows if getattr(r, "id", None) == right]
        if "conversations.id" in text and right is not None:
            return [r for r in rows if getattr(r, "id", None) == right]
        if "tool_approval_requests.request_id" in text and right is not None:
            return [r for r in rows if getattr(r, "request_id", None) == right]
        if "tool_approval_requests.ecosystem_id" in text and right is not None:
            return [r for r in rows if getattr(r, "ecosystem_id", None) == right]
        if "tool_approval_requests.agent_id" in text and right is not None:
            return [r for r in rows if getattr(r, "agent_id", None) == right]
        if "tool_approval_requests.status" in text:
            if isinstance(right, list):
                return [r for r in rows if getattr(r, "status", None) in right]
            if right is not None:
                return [r for r in rows if getattr(r, "status", None) == right]
        if "tool_approval_requests.expires_at" in text and right is not None:
            return [r for r in rows if getattr(r, "expires_at", None) and r.expires_at <= right]
        if "tool_approval_requests.decided_at" in text:
            if "is not none" in text:
                return [r for r in rows if getattr(r, "decided_at", None) is not None]
            if right is not None:
                return [r for r in rows if getattr(r, "decided_at", None) and r.decided_at <= right]
        return rows


def _make_agent(*, agent_id=10, ecosystem_id=42):
    return SimpleNamespace(id=agent_id, ecosystem_id=ecosystem_id)


def _make_conversation(*, conversation_id=100, ecosystem_id=42):
    return SimpleNamespace(id=conversation_id, ecosystem_id=ecosystem_id)


_NULL_DISPATCHER = lambda row, db: None  # no-op for tests


# ---------------------------------------------------------------------------
# create_request
# ---------------------------------------------------------------------------

class TestCreateRequest:

    def test_minimum_fields(self):
        db = _FakeDB(agents=[_make_agent()])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        info = svc.create_request(agent_id=10, tool_name="publish_post")
        assert info.request_id  # uuid hex
        assert info.tool_name == "publish_post"
        assert info.status == "pending"
        assert info.ecosystem_id == 42
        # Default TTL applied
        requested = datetime.fromisoformat(info.requested_at_iso)
        expires = datetime.fromisoformat(info.expires_at_iso)
        delta = expires - requested
        assert abs(delta.total_seconds() - DEFAULT_APPROVAL_TIMEOUT.total_seconds()) < 5

    def test_with_full_context(self):
        db = _FakeDB(
            agents=[_make_agent()],
            conversations=[_make_conversation()],
        )
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        info = svc.create_request(
            agent_id=10,
            tool_name="publish_post",
            server_name="social-mcp-server",
            tool_args={"draft_id": 99, "title": "test"},
            approval_context="Publish draft 99 to Substack",
            conversation_id=100,
            tags=["publish", "social"],
            timeout=timedelta(minutes=10),
        )
        assert info.server_name == "social-mcp-server"
        assert info.tool_args == {"draft_id": 99, "title": "test"}
        assert info.approval_context == "Publish draft 99 to Substack"
        assert info.conversation_id == 100
        assert info.tags == ["publish", "social"]

    def test_tool_name_required(self):
        db = _FakeDB(agents=[_make_agent()])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        with pytest.raises(ApprovalGateError):
            svc.create_request(agent_id=10, tool_name="")
        with pytest.raises(ApprovalGateError):
            svc.create_request(agent_id=10, tool_name="   ")

    def test_agent_must_exist(self):
        db = _FakeDB(agents=[])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        with pytest.raises(ApprovalGateError, match="not found"):
            svc.create_request(agent_id=999, tool_name="x")

    def test_cross_ecosystem_agent_rejected(self):
        db = _FakeDB(agents=[_make_agent(ecosystem_id=99)])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        with pytest.raises(ApprovalGateError, match="belongs to ecosystem 99"):
            svc.create_request(agent_id=10, tool_name="x")

    def test_cross_ecosystem_conversation_rejected(self):
        db = _FakeDB(
            agents=[_make_agent()],
            conversations=[_make_conversation(ecosystem_id=99)],
        )
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        with pytest.raises(ApprovalGateError, match="belongs to ecosystem 99"):
            svc.create_request(
                agent_id=10, tool_name="x",
                conversation_id=100,
            )

    def test_dispatcher_called_when_enabled(self):
        db = _FakeDB(agents=[_make_agent()])
        dispatch_calls = []
        def _dispatcher(row, db):
            dispatch_calls.append(row)
            return "notif-abc"
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_dispatcher)
        info = svc.create_request(agent_id=10, tool_name="x")
        assert len(dispatch_calls) == 1
        # notification_id surfaces on the row.
        row = next(r for r in db.requests if r.request_id == info.request_id)
        assert row.notification_id == "notif-abc"

    def test_dispatcher_skipped_when_disabled(self):
        db = _FakeDB(agents=[_make_agent()])
        dispatch_calls = []
        def _dispatcher(row, db):
            dispatch_calls.append(row)
            return None
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_dispatcher)
        svc.create_request(agent_id=10, tool_name="x", dispatch_notification=False)
        assert dispatch_calls == []

    def test_dispatcher_exception_is_non_fatal(self):
        """A notification-dispatcher exception must not abort the
        request creation — the row is already valuable for the audit
        trail even if notification delivery fails."""
        db = _FakeDB(agents=[_make_agent()])
        def _dispatcher(row, db):
            raise RuntimeError("smtp blew up")
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_dispatcher)
        info = svc.create_request(agent_id=10, tool_name="x")
        assert info.status == "pending"


# ---------------------------------------------------------------------------
# record_decision
# ---------------------------------------------------------------------------

class TestRecordDecision:

    def _make_pending(self, **overrides):
        defaults = dict(
            id=1,
            request_id="req-abc",
            ecosystem_id=42,
            agent_id=10,
            conversation_id=None,
            tool_name="publish_post",
            server_name=None,
            tool_args={},
            approval_context=None,
            status="pending",
            approver_user_id=None,
            decision_source=None,
            decision_reason=None,
            requested_at=datetime.now(timezone.utc) - timedelta(minutes=1),
            decided_at=None,
            expires_at=datetime.now(timezone.utc) + DEFAULT_APPROVAL_TIMEOUT,
            notification_id=None,
            tags=[],
        )
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    def test_approve_happy_path(self):
        row = self._make_pending()
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        info = svc.record_decision(
            "req-abc", decision="approved",
            approver_user_id=5, decision_source="ui_button",
            reason="Looks fine",
        )
        assert info.status == "approved"
        assert info.approver_user_id == 5
        assert info.decision_source == "ui_button"
        assert info.decision_reason == "Looks fine"
        assert info.decided_at_iso is not None

    def test_deny_happy_path(self):
        row = self._make_pending()
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        info = svc.record_decision(
            "req-abc", decision="denied",
            approver_user_id=5, decision_source="ui_button",
        )
        assert info.status == "denied"

    @pytest.mark.parametrize("bad", ["yes", "no", "approve", "rejected", "APPROVED"])
    def test_invalid_decision_string_rejected(self, bad):
        row = self._make_pending()
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        with pytest.raises(ApprovalGateError):
            svc.record_decision("req-abc", decision=bad)

    def test_missing_approver_for_ui_button_rejected(self):
        row = self._make_pending()
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        with pytest.raises(ApprovalGateError):
            svc.record_decision(
                "req-abc", decision="approved",
                approver_user_id=None, decision_source="ui_button",
            )

    def test_auto_rule_source_doesnt_require_approver(self):
        """Auto-rule decisions can land without a human user — the
        decision_source distinction is what audit queries pivot on."""
        row = self._make_pending()
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        info = svc.record_decision(
            "req-abc", decision="approved",
            decision_source="auto_rule",
        )
        assert info.status == "approved"
        assert info.approver_user_id is None

    def test_already_decided_raises(self):
        row = self._make_pending(status="approved")
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        with pytest.raises(ApprovalAlreadyDecided):
            svc.record_decision(
                "req-abc", decision="denied",
                approver_user_id=5, decision_source="ui_button",
            )

    def test_missing_row_raises(self):
        db = _FakeDB()
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        with pytest.raises(ApprovalRequestNotFound):
            svc.record_decision(
                "no-such", decision="approved",
                approver_user_id=5, decision_source="ui_button",
            )

    def test_cross_ecosystem_raises(self):
        row = self._make_pending(ecosystem_id=99)
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        with pytest.raises(ApprovalRequestWrongEcosystem):
            svc.record_decision(
                "req-abc", decision="approved",
                approver_user_id=5, decision_source="ui_button",
            )


# ---------------------------------------------------------------------------
# mark_timed_out
# ---------------------------------------------------------------------------

class TestMarkTimedOut:

    def test_pending_to_timed_out(self):
        row = SimpleNamespace(
            id=1, request_id="req-abc", ecosystem_id=42, agent_id=10,
            conversation_id=None, tool_name="x", server_name=None,
            tool_args={}, approval_context=None,
            status="pending", approver_user_id=None,
            decision_source=None, decision_reason=None,
            requested_at=datetime.now(timezone.utc), decided_at=None,
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
            notification_id=None, tags=[],
        )
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        info = svc.mark_timed_out("req-abc")
        assert info.status == "timed_out"
        assert info.decision_source == "timeout_sweep"

    def test_idempotent_on_terminal(self):
        """Calling mark_timed_out on an already-decided row is a no-op
        (returns the existing state). Background sweeps run on a
        timer and shouldn't fight with operator decisions."""
        row = SimpleNamespace(
            id=1, request_id="req-abc", ecosystem_id=42, agent_id=10,
            conversation_id=None, tool_name="x", server_name=None,
            tool_args={}, approval_context=None,
            status="approved", approver_user_id=5,
            decision_source="ui_button", decision_reason=None,
            requested_at=datetime.now(timezone.utc),
            decided_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
            notification_id=None, tags=[],
        )
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        info = svc.mark_timed_out("req-abc")
        assert info.status == "approved"


# ---------------------------------------------------------------------------
# await_decision
# ---------------------------------------------------------------------------

class TestAwaitDecision:

    def _make_pending(self, **overrides):
        defaults = dict(
            id=1, request_id="req-abc", ecosystem_id=42, agent_id=10,
            conversation_id=None, tool_name="x", server_name=None,
            tool_args={}, approval_context=None,
            status="pending", approver_user_id=None,
            decision_source=None, decision_reason=None,
            requested_at=datetime.now(timezone.utc), decided_at=None,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
            notification_id=None, tags=[],
        )
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    @pytest.mark.asyncio
    async def test_already_approved_returns_immediately(self):
        row = self._make_pending(
            status="approved", approver_user_id=5,
            decision_source="ui_button",
            decided_at=datetime.now(timezone.utc),
        )
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        outcome = await svc.await_decision("req-abc")
        assert outcome.allowed is True
        assert outcome.status == "approved"

    @pytest.mark.asyncio
    async def test_already_denied_returns_immediately(self):
        row = self._make_pending(
            status="denied", approver_user_id=5,
            decision_source="ui_button",
            decided_at=datetime.now(timezone.utc),
        )
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        outcome = await svc.await_decision("req-abc")
        assert outcome.allowed is False
        assert outcome.status == "denied"

    @pytest.mark.asyncio
    async def test_timeout_returns_timed_out(self):
        # Row exists, stays pending, expires_at near-immediate.
        row = self._make_pending(
            expires_at=datetime.now(timezone.utc) + timedelta(milliseconds=200),
        )
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        outcome = await svc.await_decision(
            "req-abc",
            timeout=timedelta(seconds=2),
            poll_interval=timedelta(milliseconds=250),
        )
        assert outcome.allowed is False
        assert outcome.status == "timed_out"
        # Row is now in timed_out state for audit.
        assert row.status == "timed_out"

    @pytest.mark.asyncio
    async def test_missing_request_raises(self):
        db = _FakeDB()
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        with pytest.raises(ApprovalRequestNotFound):
            await svc.await_decision("no-such")

    @pytest.mark.asyncio
    async def test_earlier_of_call_timeout_and_row_expiry_wins(self):
        """If the caller's timeout is sooner than the row's expires_at,
        the wait must respect the call's timeout (not extend it)."""
        row = self._make_pending(
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        )
        db = _FakeDB(requests=[row])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        start = datetime.now(timezone.utc)
        outcome = await svc.await_decision(
            "req-abc",
            timeout=timedelta(milliseconds=400),
            poll_interval=timedelta(milliseconds=100),
        )
        elapsed = datetime.now(timezone.utc) - start
        # Should resolve in roughly 400ms, not 10 minutes.
        assert elapsed.total_seconds() < 3
        assert outcome.status == "timed_out"


# ---------------------------------------------------------------------------
# Sweeps
# ---------------------------------------------------------------------------

class TestSweeps:

    def _make_request(self, **overrides):
        defaults = dict(
            id=1, request_id="r", ecosystem_id=42, agent_id=10,
            conversation_id=None, tool_name="x", server_name=None,
            tool_args={}, approval_context=None,
            status="pending", approver_user_id=None,
            decision_source=None, decision_reason=None,
            requested_at=datetime.now(timezone.utc), decided_at=None,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
            notification_id=None, tags=[],
        )
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    def test_sweep_expired_marks_only_past_due_pending(self):
        expired = self._make_request(
            id=1, request_id="r1",
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=5),
        )
        future = self._make_request(
            id=2, request_id="r2",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        already_decided = self._make_request(
            id=3, request_id="r3",
            status="approved",
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=5),
            decided_at=datetime.now(timezone.utc) - timedelta(seconds=10),
        )
        db = _FakeDB(requests=[expired, future, already_decided])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        marked = svc.sweep_expired()
        assert marked == 1
        assert expired.status == "timed_out"
        assert future.status == "pending"
        assert already_decided.status == "approved"

    def test_purge_old_resolved_deletes_past_retention(self):
        old = self._make_request(
            id=1, request_id="r1",
            status="approved",
            decided_at=datetime.now(timezone.utc) - timedelta(days=45),
        )
        recent = self._make_request(
            id=2, request_id="r2",
            status="approved",
            decided_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )
        pending = self._make_request(id=3, request_id="r3", status="pending")
        db = _FakeDB(requests=[old, recent, pending])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        purged = svc.purge_old_resolved()
        assert purged == 1
        assert old in db.deleted
        assert recent not in db.deleted
        assert pending not in db.deleted


# ---------------------------------------------------------------------------
# list_pending
# ---------------------------------------------------------------------------

class TestListPending:

    def _make_request(self, **overrides):
        defaults = dict(
            id=1, request_id="r", ecosystem_id=42, agent_id=10,
            conversation_id=None, tool_name="x", server_name=None,
            tool_args={}, approval_context=None,
            status="pending", approver_user_id=None,
            decision_source=None, decision_reason=None,
            requested_at=datetime.now(timezone.utc), decided_at=None,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
            notification_id=None, tags=[],
        )
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    def test_lists_only_pending(self):
        pending = self._make_request(request_id="p")
        decided = self._make_request(id=2, request_id="d", status="approved")
        db = _FakeDB(requests=[pending, decided])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        results = svc.list_pending()
        assert [r.request_id for r in results] == ["p"]

    def test_filter_by_agent(self):
        a10 = self._make_request(id=1, request_id="a10", agent_id=10)
        a11 = self._make_request(id=2, request_id="a11", agent_id=11)
        db = _FakeDB(requests=[a10, a11])
        svc = ApprovalGateService(db, ecosystem_id=42, dispatcher=_NULL_DISPATCHER)
        results = svc.list_pending(agent_id=10)
        assert [r.request_id for r in results] == ["a10"]


# ---------------------------------------------------------------------------
# Outcome projection
# ---------------------------------------------------------------------------

class TestApprovalOutcome:

    def test_as_error_response_shape(self):
        outcome = ApprovalOutcome(
            allowed=False, status="denied",
            request_id="req-abc",
            reason="not safe",
            approver_user_id=5,
            decided_at_iso="2026-05-22T12:00:00+00:00",
        )
        err = outcome.as_error_response(tool_name="publish_post")
        assert err["status"] == "error"
        assert err["approval_status"] == "denied"
        assert err["approval_reason"] == "not safe"
        assert err["approval_request_id"] == "req-abc"
        assert "publish_post" in err["error"]
