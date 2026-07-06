"""Tests for ``modules.tasks.secret_leak_scan.run_secret_leak_scan``.

These tests exercise the worker function (not the Celery task wrapper)
so they run as plain unit tests without spinning up a worker. The
Celery wrapper is a thin shell around the worker; its behavior is
``open session → run worker → close session → return dict``.

Contract being locked in:

  1. Recent messages get scanned; older ones don't (lookback window
     respected).
  2. A detection opens one ``SecretLeakAlert`` row with the right
     ecosystem_id (from the parent conversation), source coordinates,
     and shape.
  3. Repeat detections on the same span+shape are silently deduped
     (unique-index conflict → counted as duplicate, not opened
     again).
  4. ``max_alerts`` caps the per-tick blast radius.
  5. A detector exception on one row doesn't break the rest of the
     scan.
  6. Messages without a parent conversation (no ecosystem_id) are
     skipped — alerts are always tenant-scoped.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List
from unittest.mock import MagicMock, patch

import pytest

from modules.tasks.secret_leak_scan import (
    DEFAULT_LOOKBACK_HOURS,
    DEFAULT_MAX_ALERTS_PER_TICK,
    ScanRunResult,
    run_secret_leak_scan,
)


# ---------------------------------------------------------------------------
# Fakes — small enough to inline; mimic the SQLAlchemy surface the
# worker actually touches (db.query(...).join(...).filter(...).order_by(...).all()).
# ---------------------------------------------------------------------------

class _FakeMessage:
    def __init__(self, *, id: int, content: str, created_at: datetime,
                 conversation_ecosystem_id: int):
        self.id = id
        self.content = content
        self.created_at = created_at
        # Stored here for fake-db convenience; the real Message reaches
        # ecosystem_id through Conversation join.
        self.conversation_ecosystem_id = conversation_ecosystem_id


class _FakeAlert:
    """The worker inserts these via ``db.add()``. We track them in a
    list so tests can assert on what was inserted."""

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


class _FakeDB:
    """Minimal SQLAlchemy-ish session stand-in.

    The worker's query is:
        db.query(Message, Conversation.ecosystem_id)
          .join(Conversation, Conversation.id == Message.conversation_id)
          .filter(Message.created_at >= since)
          .filter(Message.content.isnot(None))
          .order_by(Message.id.asc())
          .all()

    We don't need to faithfully model all of that — we just return the
    seeded messages whose ``created_at`` is within the window.
    """

    def __init__(self, messages: List[_FakeMessage]):
        self.messages = list(messages)
        self.alerts: List[_FakeAlert] = []
        # Track which (table, id, span_start, span_end, shape) tuples
        # already exist so we can simulate the unique index conflict.
        self._existing_alert_keys: set = set()
        self.committed = False
        self._raise_integrity_on_keys: set = set()

    def query(self, *args):
        return _FakeQuery(self, args)

    def add(self, obj):
        if obj.__class__.__name__ == "SecretLeakAlert":
            key = (
                obj.source_table, obj.source_id,
                obj.span_start, obj.span_end, obj.suspected_shape,
            )
            if key in self._existing_alert_keys or key in self._raise_integrity_on_keys:
                from sqlalchemy.exc import IntegrityError
                raise IntegrityError("unique violation", {}, Exception("duplicate"))
            self._existing_alert_keys.add(key)
            self.alerts.append(obj)

    def flush(self):
        pass

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def begin_nested(self):
        # Return a fake savepoint that has .commit() / .rollback() no-ops.
        return _FakeSavepoint()


class _FakeSavepoint:
    def commit(self): pass
    def rollback(self): pass


class _FakeQuery:
    def __init__(self, db, args):
        self.db = db
        # We don't inspect ``args`` — the worker's query always wants
        # (Message, Conversation.ecosystem_id) for now.
        self._since: datetime | None = None

    def join(self, *a, **kw):
        return self

    def filter(self, *clauses):
        for clause in clauses:
            text = str(clause).lower()
            try:
                right = clause.right.value
            except AttributeError:
                right = None
            if "created_at" in text and right is not None:
                self._since = right
        return self

    def order_by(self, *a, **kw):
        return self

    def all(self):
        rows: list = []
        for m in self.db.messages:
            if self._since and m.created_at < self._since:
                continue
            rows.append((m, m.conversation_ecosystem_id))
        return rows


def _utc(year=2026, month=5, day=24, hour=12, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


def _fixed_clock(at: datetime):
    return lambda: at


# No model patching — the worker imports the real ORM classes, but the
# fake DB intercepts every operation it performs (``query``, ``add``,
# ``flush``, ``commit``, ``begin_nested``). The real SQLAlchemy types
# are inert without a session backend; their constructors just set
# attributes.


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------

class TestHappyPath:

    def test_clean_messages_yield_no_alerts(self):
        now = _utc()
        msgs = [
            _FakeMessage(
                id=1, content="The agent fetched seven new emails.",
                created_at=now - timedelta(minutes=5),
                conversation_ecosystem_id=42,
            ),
            _FakeMessage(
                id=2, content="No credentials anywhere in this message body.",
                created_at=now - timedelta(minutes=10),
                conversation_ecosystem_id=42,
            ),
        ]
        db = _FakeDB(msgs)

        result = run_secret_leak_scan(db, clock=_fixed_clock(now))

        assert result.rows_scanned == 2
        assert result.detections_seen == 0
        assert result.alerts_opened == 0
        assert db.alerts == []

    def test_gmail_app_password_opens_alert(self):
        now = _utc()
        msgs = [
            _FakeMessage(
                id=10, content="App password: jknq enkn nljv qacw end",
                created_at=now - timedelta(minutes=5),
                conversation_ecosystem_id=42,
            ),
        ]
        db = _FakeDB(msgs)

        result = run_secret_leak_scan(db, clock=_fixed_clock(now))

        assert result.rows_scanned == 1
        assert result.detections_seen == 1
        assert result.alerts_opened == 1
        assert result.by_shape == {"gmail_app_password": 1}

        # The alert row has the right shape.
        alert = db.alerts[0]
        assert alert.source_table == "messages"
        assert alert.source_id == 10
        assert alert.source_column == "content"
        assert alert.ecosystem_id == 42
        assert alert.suspected_shape == "gmail_app_password"
        # Preview is set; the raw value never appears in the alert.
        assert "qacw" in alert.preview  # last-4 visible
        assert "jknq enkn nljv qacw" not in alert.preview

    def test_message_with_multiple_distinct_secrets_opens_one_per_span(self):
        now = _utc()
        body = (
            "Keys: sk-proj-a1B2c3D4e5F6g7H8i9J0 and ya29.aBCDEFGHIJKLMNOPQRST"
        )
        msgs = [
            _FakeMessage(
                id=20, content=body,
                created_at=now - timedelta(minutes=5),
                conversation_ecosystem_id=42,
            ),
        ]
        db = _FakeDB(msgs)

        result = run_secret_leak_scan(db, clock=_fixed_clock(now))

        assert result.alerts_opened == 2
        shapes = sorted(a.suspected_shape for a in db.alerts)
        assert shapes == ["google_oauth_access_token", "openai_key"]


# ---------------------------------------------------------------------------
# Window respect
# ---------------------------------------------------------------------------

class TestLookbackWindow:

    def test_older_than_lookback_window_skipped(self):
        now = _utc()
        msgs = [
            # 1h ago — inside default 2h window.
            _FakeMessage(
                id=1, content="App password: jknq enkn nljv qacw end",
                created_at=now - timedelta(hours=1),
                conversation_ecosystem_id=42,
            ),
            # 5h ago — outside default 2h window.
            _FakeMessage(
                id=2, content="App password: aaaa bbbb cccc dddd end",
                created_at=now - timedelta(hours=5),
                conversation_ecosystem_id=42,
            ),
        ]
        db = _FakeDB(msgs)

        result = run_secret_leak_scan(db, clock=_fixed_clock(now))

        assert result.rows_scanned == 1
        assert result.alerts_opened == 1

    def test_custom_lookback_window(self):
        now = _utc()
        msgs = [
            _FakeMessage(
                id=1, content="App password: jknq enkn nljv qacw end",
                created_at=now - timedelta(hours=10),
                conversation_ecosystem_id=42,
            ),
        ]
        db = _FakeDB(msgs)

        # 24h lookback catches the 10h-old message.
        result = run_secret_leak_scan(db, clock=_fixed_clock(now), lookback_hours=24)

        assert result.rows_scanned == 1
        assert result.alerts_opened == 1


# ---------------------------------------------------------------------------
# Idempotency (unique-index conflict path)
# ---------------------------------------------------------------------------

class TestIdempotency:

    def test_repeat_scan_does_not_open_duplicate_alerts(self):
        now = _utc()
        msg = _FakeMessage(
            id=10, content="App password: jknq enkn nljv qacw end",
            created_at=now - timedelta(minutes=5),
            conversation_ecosystem_id=42,
        )
        db = _FakeDB([msg])

        first = run_secret_leak_scan(db, clock=_fixed_clock(now))
        second = run_secret_leak_scan(db, clock=_fixed_clock(now))

        assert first.alerts_opened == 1
        assert second.alerts_opened == 0
        # Second pass sees the existing key and counts as duplicate.
        assert second.alerts_skipped_duplicate == 1
        # Only one row in the alerts table.
        assert len(db.alerts) == 1


# ---------------------------------------------------------------------------
# Safety caps + failure isolation
# ---------------------------------------------------------------------------

class TestSafetyCaps:

    def test_max_alerts_caps_blast_radius(self):
        now = _utc()
        # 5 messages, each with a fresh app-password — would open
        # 5 alerts if uncapped.
        msgs = [
            _FakeMessage(
                id=i, content=f"App password: aaaa bbbb cccc {i:04d}".replace(str(i), "z" * (4 - len(str(i)))),
                created_at=now - timedelta(minutes=i),
                conversation_ecosystem_id=42,
            )
            for i in range(1, 6)
        ]
        # Build unique app-password values so we hit 5 distinct
        # detections (the detector dedups identical spans).
        contents = [
            "App password: aaaa bbbb cccc dddd",
            "App password: eeee ffff gggg hhhh",
            "App password: iiii jjjj kkkk llll",
            "App password: mmmm nnnn oooo pppp",
            "App password: qqqq rrrr ssss tttt",
        ]
        msgs = [
            _FakeMessage(
                id=i + 1, content=contents[i],
                created_at=now - timedelta(minutes=i + 1),
                conversation_ecosystem_id=42,
            )
            for i in range(5)
        ]
        db = _FakeDB(msgs)

        result = run_secret_leak_scan(db, clock=_fixed_clock(now), max_alerts=2)

        assert result.alerts_opened == 2  # capped

    def test_detector_exception_on_one_row_does_not_break_scan(self, monkeypatch):
        now = _utc()
        msgs = [
            _FakeMessage(
                id=1, content="poison",
                created_at=now - timedelta(minutes=5),
                conversation_ecosystem_id=42,
            ),
            _FakeMessage(
                id=2, content="App password: jknq enkn nljv qacw end",
                created_at=now - timedelta(minutes=5),
                conversation_ecosystem_id=42,
            ),
        ]
        db = _FakeDB(msgs)

        # Make the detector raise on the first row only.
        from modules.tasks import secret_leak_scan as task_mod
        real_scan = task_mod.scan_text
        call_count = {"n": 0}

        def _flaky_scan(text):
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise RuntimeError("simulated detector crash")
            return real_scan(text)

        monkeypatch.setattr(task_mod, "scan_text", _flaky_scan)

        result = run_secret_leak_scan(db, clock=_fixed_clock(now))

        # Both rows attempted (scan didn't bail on row 1).
        assert result.rows_scanned == 2
        # One detection got through.
        assert result.alerts_opened == 1
        # Error counter incremented.
        assert result.errors >= 1


# ---------------------------------------------------------------------------
# Tenant scoping
# ---------------------------------------------------------------------------

class TestTenantScoping:

    def test_message_without_ecosystem_is_skipped(self):
        """Messages from conversations missing ecosystem_id (system /
        cross-tenant) don't get alerts in phase 1."""
        now = _utc()
        msgs = [
            _FakeMessage(
                id=1, content="App password: jknq enkn nljv qacw end",
                created_at=now - timedelta(minutes=5),
                conversation_ecosystem_id=None,  # no tenant
            ),
        ]
        db = _FakeDB(msgs)

        result = run_secret_leak_scan(db, clock=_fixed_clock(now))

        assert result.detections_seen == 1
        # Detection was seen but no alert opened because there's no
        # ecosystem to attach it to.
        assert result.alerts_opened == 0
        assert db.alerts == []

    def test_alerts_carry_source_conversations_ecosystem_id(self):
        now = _utc()
        msgs = [
            _FakeMessage(
                id=1, content="App password: jknq enkn nljv qacw end",
                created_at=now - timedelta(minutes=5),
                conversation_ecosystem_id=7,
            ),
            _FakeMessage(
                id=2, content="OpenAI: sk-proj-a1B2c3D4e5F6g7H8i9J0",
                created_at=now - timedelta(minutes=5),
                conversation_ecosystem_id=99,
            ),
        ]
        db = _FakeDB(msgs)

        result = run_secret_leak_scan(db, clock=_fixed_clock(now))

        assert result.alerts_opened == 2
        eco_ids = sorted(a.ecosystem_id for a in db.alerts)
        assert eco_ids == [7, 99]


# ---------------------------------------------------------------------------
# Smoke: default constants
# ---------------------------------------------------------------------------

def test_default_lookback_is_reasonable():
    assert 1 <= DEFAULT_LOOKBACK_HOURS <= 24


def test_default_max_alerts_caps_blast_radius():
    assert 1 <= DEFAULT_MAX_ALERTS_PER_TICK <= 10_000
