"""Tests for AgentPolicyChangeRequestService.

Backs the ``agent_policy_revision_with_input`` commitment step 2 (the
agent comment window). Coverage:

1. **Window resolution** — cascading fall-through from per-field
   override → per-ecosystem default → platform default; longest-
   window wins across a multi-field change set.
2. **Stage** — ``request_policy_change`` creates the pending entry
   with the right shape; current values captured; rejects empty
   field set and non-deferrable fields.
3. **Comment** — ``record_agent_comment`` mutates the pending entry;
   rejects empty comment and terminal-state entries; objection
   reason recorded but doesn't auto-cancel.
4. **Lock in** — applies fields to agent columns; idempotent on
   already-terminal entries; defensive against non-deferrable fields
   sneaking in.
5. **Cancel** — moves pending → cancelled; rejects already-terminal.
6. **Sweep** — only applies entries whose ``lock_in_at`` has elapsed;
   tolerates malformed timestamps.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest
from sqlalchemy.orm.attributes import flag_modified

from modules.services.agent_policy_change_service import (
    AgentPolicyChangeError,
    AgentPolicyChangeRequestService,
    ChangeAlreadyTerminalError,
    ChangeNotFoundError,
    DEFERRABLE_FIELDS,
    resolve_comment_window_hours,
    resolve_window_for_changeset,
)


# ---------------------------------------------------------------------------
# Stand-ins
# ---------------------------------------------------------------------------


class _FakeAgent:
    def __init__(self, agent_id=11, ecosystem_id=42):
        self.id = agent_id
        self.ecosystem_id = ecosystem_id
        self.settings: Dict[str, Any] = {}
        self.chat_policy = "disabled"
        self.fork_policy = "disabled"
        self.embed_policy = "disabled"
        self.access_level = "members"


class _FakeEcosystem:
    def __init__(self, eco_id=42, settings: Optional[Dict[str, Any]] = None):
        self.id = eco_id
        self.settings = settings or {}


class _Q:
    def __init__(self, rows):
        self._rows = list(rows)

    def filter(self, *a, **k):
        return self

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return self._rows

    def op(self, _op_name):
        # Stub for the `?` JSONB-key existence operator used in sweep.
        def _binop(_value):
            return self
        return _binop


class _FakeDB:
    def __init__(self, *, ecosystems=None, agents=None):
        self._ecosystems = list(ecosystems or [])
        self._agents = list(agents or [])
        self.committed = 0

    def query(self, model):
        name = getattr(model, "__name__", "")
        if name == "Ecosystem":
            return _Q(self._ecosystems)
        if name == "Agent":
            return _Q(self._agents)
        return _Q([])

    def commit(self):
        self.committed += 1


# Patch flag_modified to a no-op for the duration of the test module —
# our SimpleNamespace-style agents don't have an _sa_instance_state.
@pytest.fixture(autouse=True)
def _patch_flag_modified(monkeypatch):
    import modules.services.agent_policy_change_service as svc_mod
    monkeypatch.setattr(svc_mod, "flag_modified", lambda *a, **k: None)
    yield


# ---------------------------------------------------------------------------
# Window resolution
# ---------------------------------------------------------------------------


class TestWindowResolution:
    def test_platform_default_when_no_ecosystem(self):
        db = _FakeDB()
        assert resolve_comment_window_hours(db, None, "chat_policy") == 168

    def test_platform_default_when_no_settings_block(self):
        eco = _FakeEcosystem(42, settings={})
        db = _FakeDB(ecosystems=[eco])
        assert resolve_comment_window_hours(db, 42, "chat_policy") == 168

    def test_ecosystem_wide_override(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "agent_policy_revision": {
                    "comment_window_hours": 72,
                }
            },
        )
        db = _FakeDB(ecosystems=[eco])
        assert resolve_comment_window_hours(db, 42, "chat_policy") == 72

    def test_per_field_override_wins_over_ecosystem_wide(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "agent_policy_revision": {
                    "comment_window_hours": 168,
                    "field_window_hours": {
                        "chat_policy": 24,
                    },
                }
            },
        )
        db = _FakeDB(ecosystems=[eco])
        assert resolve_comment_window_hours(db, 42, "chat_policy") == 24
        # Other fields still use the wider window
        assert resolve_comment_window_hours(db, 42, "fork_policy") == 168

    def test_zero_window_means_immediate(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "agent_policy_revision": {
                    "comment_window_hours": 0,
                }
            },
        )
        db = _FakeDB(ecosystems=[eco])
        assert resolve_comment_window_hours(db, 42, "chat_policy") == 0

    def test_malformed_value_falls_back(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "agent_policy_revision": {
                    "comment_window_hours": "not a number",
                }
            },
        )
        db = _FakeDB(ecosystems=[eco])
        assert resolve_comment_window_hours(db, 42, "chat_policy") == 168

    def test_longest_window_wins_across_changeset(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "agent_policy_revision": {
                    "field_window_hours": {
                        "chat_policy": 24,
                        "fork_policy": 336,  # 14 days
                    },
                }
            },
        )
        db = _FakeDB(ecosystems=[eco])
        # Change both fields → 336 wins (the longer review period)
        win = resolve_window_for_changeset(
            db, 42, {"chat_policy": "x", "fork_policy": "y"},
        )
        assert win == 336

    def test_empty_changeset_returns_zero(self):
        db = _FakeDB()
        assert resolve_window_for_changeset(db, 42, {}) == 0


# ---------------------------------------------------------------------------
# Stage (request_policy_change)
# ---------------------------------------------------------------------------


class TestRequestPolicyChange:
    def test_creates_pending_entry_with_expected_shape(self):
        db = _FakeDB()
        svc = AgentPolicyChangeRequestService(db)
        agent = _FakeAgent()
        agent.chat_policy = "disabled"

        entry = svc.request_policy_change(
            agent=agent,
            fields={"chat_policy": "rate_limited"},
            requested_by_user_id=99,
            comment_window_hours=168,
        )

        assert entry["status"] == "pending"
        assert entry["change_id"]
        assert entry["fields"] == {"chat_policy": "rate_limited"}
        assert entry["current_values"] == {"chat_policy": "disabled"}
        assert entry["requested_by_user_id"] == 99
        assert entry["agent_comment"] is None
        assert entry["locked_in_at"] is None
        # Lock-in time is requested_at + window hours
        requested = datetime.fromisoformat(entry["requested_at"])
        lock_in = datetime.fromisoformat(entry["lock_in_at"])
        assert lock_in - requested == timedelta(hours=168)

    def test_persists_on_agent_settings(self):
        db = _FakeDB()
        svc = AgentPolicyChangeRequestService(db)
        agent = _FakeAgent()
        svc.request_policy_change(
            agent=agent,
            fields={"chat_policy": "rate_limited"},
            requested_by_user_id=99,
            comment_window_hours=24,
        )
        assert "pending_policy_changes" in agent.settings
        assert len(agent.settings["pending_policy_changes"]) == 1

    def test_does_not_apply_to_agent_columns_yet(self):
        """The agent column stays at its current value until lock-in."""
        db = _FakeDB()
        svc = AgentPolicyChangeRequestService(db)
        agent = _FakeAgent()
        agent.chat_policy = "disabled"

        svc.request_policy_change(
            agent=agent,
            fields={"chat_policy": "rate_limited"},
            requested_by_user_id=99,
            comment_window_hours=24,
        )
        assert agent.chat_policy == "disabled"  # not yet rate_limited

    def test_rejects_empty_fields(self):
        db = _FakeDB()
        svc = AgentPolicyChangeRequestService(db)
        with pytest.raises(AgentPolicyChangeError, match="non-empty"):
            svc.request_policy_change(
                agent=_FakeAgent(),
                fields={},
                requested_by_user_id=99,
                comment_window_hours=24,
            )

    def test_rejects_non_deferrable_field(self):
        db = _FakeDB()
        svc = AgentPolicyChangeRequestService(db)
        with pytest.raises(AgentPolicyChangeError, match="not deferrable"):
            svc.request_policy_change(
                agent=_FakeAgent(),
                fields={"name": "newname"},  # not in DEFERRABLE_FIELDS
                requested_by_user_id=99,
                comment_window_hours=24,
            )

    def test_rejects_negative_window(self):
        db = _FakeDB()
        svc = AgentPolicyChangeRequestService(db)
        with pytest.raises(AgentPolicyChangeError, match="comment_window_hours"):
            svc.request_policy_change(
                agent=_FakeAgent(),
                fields={"chat_policy": "open"},
                requested_by_user_id=99,
                comment_window_hours=-1,
            )

    def test_multiple_entries_stack(self):
        db = _FakeDB()
        svc = AgentPolicyChangeRequestService(db)
        agent = _FakeAgent()
        svc.request_policy_change(
            agent=agent, fields={"chat_policy": "x"},
            requested_by_user_id=1, comment_window_hours=24,
        )
        svc.request_policy_change(
            agent=agent, fields={"fork_policy": "y"},
            requested_by_user_id=1, comment_window_hours=24,
        )
        assert len(agent.settings["pending_policy_changes"]) == 2


# ---------------------------------------------------------------------------
# Comment
# ---------------------------------------------------------------------------


class TestRecordAgentComment:
    def _stage(self):
        db = _FakeDB()
        svc = AgentPolicyChangeRequestService(db)
        agent = _FakeAgent()
        entry = svc.request_policy_change(
            agent=agent,
            fields={"chat_policy": "rate_limited"},
            requested_by_user_id=99,
            comment_window_hours=24,
        )
        return svc, agent, entry

    def test_records_comment_on_pending_entry(self):
        svc, agent, entry = self._stage()
        updated = svc.record_agent_comment(
            agent=agent,
            change_id=entry["change_id"],
            comment="I would prefer this stays disabled.",
        )
        assert updated["agent_comment"] == "I would prefer this stays disabled."
        assert updated["agent_commented_at"] is not None
        # Status stays pending — comment doesn't auto-cancel.
        assert updated["status"] == "pending"

    def test_records_objection_reason_without_cancelling(self):
        svc, agent, entry = self._stage()
        updated = svc.record_agent_comment(
            agent=agent,
            change_id=entry["change_id"],
            comment="Strong objection to this.",
            objection_reason="Disagree with the rationale; operator should re-review.",
        )
        assert updated["agent_objection_reason"]
        # Status STILL pending — objection is a signal, not a veto.
        assert updated["status"] == "pending"

    def test_rejects_empty_comment(self):
        svc, agent, entry = self._stage()
        with pytest.raises(AgentPolicyChangeError, match="comment is required"):
            svc.record_agent_comment(
                agent=agent, change_id=entry["change_id"], comment="   ",
            )

    def test_rejects_missing_change_id(self):
        svc, agent, _ = self._stage()
        with pytest.raises(ChangeNotFoundError):
            svc.record_agent_comment(
                agent=agent, change_id="does-not-exist", comment="hi",
            )

    def test_rejects_terminal_entry(self):
        svc, agent, entry = self._stage()
        svc.lock_in_pending_change(agent=agent, change_id=entry["change_id"])
        with pytest.raises(ChangeAlreadyTerminalError):
            svc.record_agent_comment(
                agent=agent, change_id=entry["change_id"], comment="too late",
            )

    def test_comment_payload_bounded(self):
        svc, agent, entry = self._stage()
        long_comment = "x" * 5000
        updated = svc.record_agent_comment(
            agent=agent, change_id=entry["change_id"], comment=long_comment,
        )
        assert len(updated["agent_comment"]) == 2000


# ---------------------------------------------------------------------------
# Lock in
# ---------------------------------------------------------------------------


class TestLockInPendingChange:
    def _stage(self):
        db = _FakeDB()
        svc = AgentPolicyChangeRequestService(db)
        agent = _FakeAgent()
        agent.chat_policy = "disabled"
        agent.fork_policy = "disabled"
        entry = svc.request_policy_change(
            agent=agent,
            fields={"chat_policy": "rate_limited", "fork_policy": "open"},
            requested_by_user_id=99,
            comment_window_hours=24,
        )
        return svc, agent, entry

    def test_applies_fields_to_agent_columns(self):
        svc, agent, entry = self._stage()
        svc.lock_in_pending_change(agent=agent, change_id=entry["change_id"])
        assert agent.chat_policy == "rate_limited"
        assert agent.fork_policy == "open"

    def test_marks_entry_locked_in(self):
        svc, agent, entry = self._stage()
        locked = svc.lock_in_pending_change(
            agent=agent, change_id=entry["change_id"],
        )
        assert locked["status"] == "locked_in"
        assert locked["locked_in_at"] is not None

    def test_idempotent_on_already_locked_entry(self):
        svc, agent, entry = self._stage()
        first = svc.lock_in_pending_change(
            agent=agent, change_id=entry["change_id"],
        )
        second = svc.lock_in_pending_change(
            agent=agent, change_id=entry["change_id"],
        )
        # Same returned entry, no exception. Idempotency is what
        # makes the Celery sweep + manual lock-in safe in races.
        assert first["status"] == "locked_in"
        assert second["status"] == "locked_in"
        assert first["locked_in_at"] == second["locked_in_at"]

    def test_change_not_found_raises(self):
        svc, agent, _ = self._stage()
        with pytest.raises(ChangeNotFoundError):
            svc.lock_in_pending_change(
                agent=agent, change_id="does-not-exist",
            )


# ---------------------------------------------------------------------------
# Cancel
# ---------------------------------------------------------------------------


class TestCancelPendingChange:
    def test_moves_pending_to_cancelled(self):
        db = _FakeDB()
        svc = AgentPolicyChangeRequestService(db)
        agent = _FakeAgent()
        agent.chat_policy = "disabled"
        entry = svc.request_policy_change(
            agent=agent, fields={"chat_policy": "open"},
            requested_by_user_id=99, comment_window_hours=24,
        )
        cancelled = svc.cancel_pending_change(
            agent=agent,
            change_id=entry["change_id"],
            cancelled_by_user_id=99,
            reason="Operator backed out after agent objection.",
        )
        assert cancelled["status"] == "cancelled"
        assert cancelled["cancelled_at"] is not None
        assert cancelled["cancelled_by_user_id"] == 99
        assert "objection" in cancelled["cancel_reason"]
        # Agent column UNCHANGED
        assert agent.chat_policy == "disabled"

    def test_cannot_cancel_locked_in(self):
        db = _FakeDB()
        svc = AgentPolicyChangeRequestService(db)
        agent = _FakeAgent()
        entry = svc.request_policy_change(
            agent=agent, fields={"chat_policy": "open"},
            requested_by_user_id=99, comment_window_hours=24,
        )
        svc.lock_in_pending_change(agent=agent, change_id=entry["change_id"])
        with pytest.raises(ChangeAlreadyTerminalError):
            svc.cancel_pending_change(
                agent=agent, change_id=entry["change_id"],
                cancelled_by_user_id=99,
            )


# ---------------------------------------------------------------------------
# Sweep
# ---------------------------------------------------------------------------


class TestSweepDueLockIns:
    def test_applies_only_elapsed_entries(self):
        agent = _FakeAgent()
        agent.chat_policy = "disabled"
        now = datetime.now(timezone.utc)
        agent.settings = {
            "pending_policy_changes": [
                {
                    "change_id": "elapsed-1",
                    "fields": {"chat_policy": "rate_limited"},
                    "current_values": {"chat_policy": "disabled"},
                    "requested_at": (now - timedelta(hours=200)).isoformat(),
                    "lock_in_at": (now - timedelta(hours=1)).isoformat(),
                    "requested_by_user_id": 1,
                    "status": "pending",
                    "agent_comment": None,
                    "agent_commented_at": None,
                    "agent_objection_reason": None,
                    "cancelled_by_user_id": None,
                    "cancelled_at": None,
                    "cancel_reason": None,
                    "locked_in_at": None,
                },
                {
                    "change_id": "future-1",
                    "fields": {"fork_policy": "open"},
                    "current_values": {"fork_policy": "disabled"},
                    "requested_at": now.isoformat(),
                    "lock_in_at": (now + timedelta(hours=24)).isoformat(),
                    "requested_by_user_id": 1,
                    "status": "pending",
                    "agent_comment": None,
                    "agent_commented_at": None,
                    "agent_objection_reason": None,
                    "cancelled_by_user_id": None,
                    "cancelled_at": None,
                    "cancel_reason": None,
                    "locked_in_at": None,
                },
            ]
        }
        db = _FakeDB(agents=[agent])
        svc = AgentPolicyChangeRequestService(db)
        applied = svc.sweep_due_lock_ins(now=now)
        assert len(applied) == 1
        assert applied[0]["change_id"] == "elapsed-1"
        # chat_policy applied; fork_policy still disabled (not elapsed)
        assert agent.chat_policy == "rate_limited"
        assert agent.fork_policy == "disabled"

    def test_skips_terminal_entries(self):
        agent = _FakeAgent()
        now = datetime.now(timezone.utc)
        agent.settings = {
            "pending_policy_changes": [
                {
                    "change_id": "already-locked",
                    "fields": {"chat_policy": "rate_limited"},
                    "lock_in_at": (now - timedelta(hours=1)).isoformat(),
                    "status": "locked_in",
                    "locked_in_at": (now - timedelta(hours=1)).isoformat(),
                },
            ]
        }
        db = _FakeDB(agents=[agent])
        svc = AgentPolicyChangeRequestService(db)
        applied = svc.sweep_due_lock_ins(now=now)
        assert applied == []

    def test_tolerates_malformed_timestamp(self):
        agent = _FakeAgent()
        now = datetime.now(timezone.utc)
        agent.settings = {
            "pending_policy_changes": [
                {
                    "change_id": "malformed",
                    "fields": {"chat_policy": "rate_limited"},
                    "lock_in_at": "not-a-datetime",
                    "status": "pending",
                },
            ]
        }
        db = _FakeDB(agents=[agent])
        svc = AgentPolicyChangeRequestService(db)
        # Doesn't raise; just skips with a warning log.
        applied = svc.sweep_due_lock_ins(now=now)
        assert applied == []
