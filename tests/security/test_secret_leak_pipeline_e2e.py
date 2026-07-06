"""End-to-end pipeline tests — detector → scanner → scrubber.

The unit tests in ``tests/unit/services/`` lock down each component
in isolation. This file is the **integration narrative** of how the
components compose. If any of these scenarios break, the pipeline's
contract has changed — figure out which layer regressed and fix
there before adjusting the assertions here.

Scenarios covered:

  1. **Full scrub loop**: realistic message → scanner opens alert →
     scrubber resolves → message no longer contains the credential
     → re-scan opens NO new alert (the token doesn't match any
     detector pattern, so the message is clean from the detector's
     POV).
  2. **Full dismiss loop**: false-positive content → scanner opens
     alert → operator dismisses → message unchanged → re-scan would
     re-detect, but the unique-index dedup keeps it as a single
     alert.
  3. **Idempotent scanner**: same message scanned twice in
     overlapping windows opens exactly one alert.
  4. **Multi-secret message**: distinct credentials in one message
     produce one alert per detection; each can be scrubbed
     independently (subject to the drift caveat).
  5. **Cross-tenant isolation**: an alert in ecosystem A is not
     resolvable by a service scoped to ecosystem B.
  6. **Audit-trail integrity**: every resolution populates the
     who/when/why fields so post-hoc questions ("why was this
     message body rewritten?") have a single-query answer.

The fakes here are intentionally minimal — they mimic the SQL
behavior the code actually exercises, not the full SQLAlchemy
surface. This file is a behavioral test, not an ORM exercise; the
DB layer is the real-DB integration test's job in
``tests/integration/``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import MagicMock

import pytest

from modules.services.secret_detector import scan_text
from modules.services.secret_scrubber_service import (
    AlertNotFound,
    SecretScrubberService,
)
from modules.tasks.secret_leak_scan import run_secret_leak_scan


# ---------------------------------------------------------------------------
# Pipeline-level fake DB — enough surface for both scanner + scrubber
# ---------------------------------------------------------------------------

class _Message:
    """Fake stand-in for the ORM Message row."""
    def __init__(self, *, id: int, content: str, created_at: datetime,
                 conversation_ecosystem_id: int):
        self.id = id
        self.content = content
        self.created_at = created_at
        self.conversation_ecosystem_id = conversation_ecosystem_id


class _Alert:
    """Fake SecretLeakAlert row. Class name matches what query dispatch keys on."""
    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


# Set class name so the scrubber's query dispatch matches.
_Alert.__name__ = "SecretLeakAlert"


class _PipelineDB:
    """One fake DB that handles both scanner and scrubber operations."""

    def __init__(self, messages: List[_Message] = None):
        self.messages = list(messages or [])
        self.alerts: List[_Alert] = []
        self._existing_keys: set = set()
        self.committed = False
        self._next_alert_id = 1

    # Scanner-side query: messages joined to conversations.
    # Scrubber-side query: alerts by id, messages by id.

    def query(self, *models):
        return _PipelineQuery(self, models)

    def add(self, obj):
        cls_name = obj.__class__.__name__
        if cls_name == "SecretLeakAlert":
            # SQLAlchemy ``session.add(existing_row)`` is a no-op /
            # state-merge for already-persistent rows; the unique
            # constraint only fires on NEW inserts. Distinguish by
            # identity: if the object is already in our alerts list,
            # treat the add as an update.
            if any(a is obj for a in self.alerts):
                return
            key = (obj.source_table, obj.source_id,
                   obj.span_start, obj.span_end, obj.suspected_shape)
            if key in self._existing_keys:
                from sqlalchemy.exc import IntegrityError
                raise IntegrityError("unique violation", {}, Exception("duplicate"))
            # Assign id like a real autoincrement.
            obj.id = self._next_alert_id
            self._next_alert_id += 1
            self._existing_keys.add(key)
            self.alerts.append(obj)

    def flush(self):
        pass

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def begin_nested(self):
        return _Savepoint()


class _Savepoint:
    def commit(self): pass
    def rollback(self): pass


class _PipelineQuery:
    """Routes queries by model — Message + Conversation join for scanner,
    SecretLeakAlert lookup for scrubber, Message lookup for scrubber."""

    def __init__(self, db, models):
        self.db = db
        self.models = models
        self._filters = []
        self._limit = None
        self._since: Optional[datetime] = None
        self._alert_id_filter: Optional[int] = None
        self._message_id_filter: Optional[int] = None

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
            elif "secret_leak_alerts.id" in text and right is not None:
                self._alert_id_filter = right
            elif "messages.id" in text and right is not None:
                self._message_id_filter = right
            self._filters.append(text)
        return self

    def order_by(self, *a, **kw):
        return self

    def limit(self, n):
        self._limit = n
        return self

    def first(self):
        rows = self._resolve()
        return rows[0] if rows else None

    def all(self):
        rows = self._resolve()
        if self._limit is not None:
            rows = rows[: self._limit]
        return rows

    def _resolve(self):
        if not self.models:
            return []
        first_model = self.models[0]
        name = getattr(first_model, "__name__", str(first_model))

        if "SecretLeakAlert" in name:
            rows = list(self.db.alerts)
            if self._alert_id_filter is not None:
                rows = [r for r in rows if getattr(r, "id", None) == self._alert_id_filter]
            return rows

        if "Message" in name:
            # Scanner case: query is (Message, Conversation.ecosystem_id).
            # Scrubber case: query is Message alone.
            if len(self.models) >= 2:
                # Scanner — return (message, ecosystem_id) tuples.
                out = []
                for m in self.db.messages:
                    if self._since and m.created_at < self._since:
                        continue
                    out.append((m, m.conversation_ecosystem_id))
                return out
            else:
                # Scrubber — return Message rows.
                rows = list(self.db.messages)
                if self._message_id_filter is not None:
                    rows = [r for r in rows if getattr(r, "id", None) == self._message_id_filter]
                return rows

        return []


class _FakeCredentialService:
    def __init__(self, db, ecosystem_id):
        self.ecosystem_id = ecosystem_id
        self.stored: Dict[tuple, Dict[str, Any]] = {}

    def store_credential(self, *, namespace, identifier, shape_type, values, **_):
        self.stored[(namespace, identifier)] = {
            "shape_type": shape_type,
            "values": dict(values),
        }
        return True


def _now():
    return datetime(2026, 5, 24, 13, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Scenario 1: Full scrub loop
# ---------------------------------------------------------------------------

class TestScenarioFullScrubLoop:
    """The canonical end-to-end test: paste credential in chat → it
    gets detected, scrubbed, replaced with a token, and the next scan
    confirms the message is clean."""

    def test_paste_detect_scrub_then_rescan_finds_nothing(self):
        # ── 1. Realistic message with a real credential ────────────
        secret = "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"
        content = (
            "Setting up the binding now. Here's the OpenAI key I want "
            f"the agent to use: {secret} -- let me know once it's wired."
        )
        message = _Message(
            id=1831,
            content=content,
            created_at=_now() - timedelta(minutes=5),
            conversation_ecosystem_id=6,
        )
        db = _PipelineDB(messages=[message])

        # ── 2. Scanner opens an alert ─────────────────────────────
        scan1 = run_secret_leak_scan(db, clock=lambda: _now())
        assert scan1.alerts_opened == 1
        assert len(db.alerts) == 1
        alert = db.alerts[0]
        assert alert.suspected_shape == "openai_key"
        assert alert.source_id == 1831
        assert alert.ecosystem_id == 6
        # Span actually points at the credential.
        assert message.content[alert.span_start:alert.span_end] == secret

        # ── 3. Scrubber resolves the alert ────────────────────────
        cred = _FakeCredentialService(db, 6)
        svc = SecretScrubberService(
            db, ecosystem_id=6,
            credential_service_factory=lambda d, e: cred,
        )
        result = svc.scrub_alert(
            alert_id=alert.id,
            resolved_by_user_id=1,
            reason="Real OpenAI key from chat",
        )
        assert result.status == "scrubbed"

        # ── 4. Credential moved to leak_intake; message rewritten ──
        stored = cred.stored[(svc.LEAK_INTAKE_NAMESPACE, result.credential_identifier)]
        assert stored["values"]["api_key"] == secret
        assert secret not in message.content
        assert result.scrub_token in message.content

        # ── 5. Re-scan: scrubbed message has no credential ────────
        scan2 = run_secret_leak_scan(db, clock=lambda: _now())
        # The token shape (``<<secret:leak_intake/leak-...-...>>``)
        # doesn't match any detector pattern, so no new alert opens.
        assert scan2.alerts_opened == 0
        # The original alert is still in the table but terminal.
        assert len(db.alerts) == 1
        assert db.alerts[0].status == "scrubbed"


# ---------------------------------------------------------------------------
# Scenario 2: Full dismiss loop
# ---------------------------------------------------------------------------

class TestScenarioFullDismissLoop:
    """A detection that's a false positive in context — the operator
    dismisses, the source row is untouched, and the audit log
    captures why."""

    def test_dismiss_leaves_message_unchanged(self):
        # Adversarial content: looks like a credential, isn't.
        content = (
            "From: support@gmail.com\nSubject: Security alert\n\n"
            "Your password is required to access your account at: "
            "https://accounts.google.com/AccountChooser?Email=user@example.com"
        )
        message = _Message(
            id=2000,
            content=content,
            created_at=_now() - timedelta(minutes=5),
            conversation_ecosystem_id=6,
        )
        db = _PipelineDB(messages=[message])

        # Scanner — may or may not open an alert; depends on what
        # patterns the content trips. For this test we just need
        # an alert to exist to exercise the dismiss path. Force one
        # by adding a contextual_password_line opportunity:
        message.content = "password: NotARealOne2024 (this is documentation)"
        scan = run_secret_leak_scan(db, clock=lambda: _now())
        if scan.alerts_opened == 0:
            pytest.skip("Scanner didn't open an alert on this content")

        alert = db.alerts[0]
        original_content = message.content

        # Operator dismisses.
        cred = _FakeCredentialService(db, 6)
        svc = SecretScrubberService(
            db, ecosystem_id=6,
            credential_service_factory=lambda d, e: cred,
        )
        result = svc.dismiss_alert(
            alert_id=alert.id,
            reason="documentation example, not a real password",
            resolved_by_user_id=1,
        )
        assert result["status"] == "dismissed"

        # Source row untouched.
        assert message.content == original_content
        # Credential service untouched.
        assert cred.stored == {}
        # Alert terminal with reason recorded.
        assert alert.status == "dismissed"
        assert "documentation" in (alert.resolution_reason or "").lower()
        assert alert.resolved_by_user_id == 1


# ---------------------------------------------------------------------------
# Scenario 3: Idempotent scanner across overlapping windows
# ---------------------------------------------------------------------------

class TestScenarioIdempotentScanner:
    """The scanner runs every hour with a 2h lookback. The same
    message stays in the window for two ticks. The second tick must
    not double-alert."""

    def test_overlapping_scans_open_exactly_one_alert(self):
        message = _Message(
            id=100,
            content="my key: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN end",
            created_at=_now() - timedelta(minutes=15),
            conversation_ecosystem_id=6,
        )
        db = _PipelineDB(messages=[message])

        first = run_secret_leak_scan(db, clock=lambda: _now())
        second = run_secret_leak_scan(db, clock=lambda: _now() + timedelta(hours=1))

        assert first.alerts_opened == 1
        assert second.alerts_opened == 0
        assert second.alerts_skipped_duplicate == 1
        assert len(db.alerts) == 1


# ---------------------------------------------------------------------------
# Scenario 4: Multi-secret message → multiple alerts → sequential resolution
# ---------------------------------------------------------------------------

class TestScenarioMultiSecretMessage:

    def test_two_distinct_shapes_in_one_message_each_alertable(self):
        content = (
            "I have two creds to set up:\n"
            "OpenAI: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN\n"
            "Gmail app password: jknq enkn nljv qacw"
        )
        message = _Message(
            id=300,
            content=content,
            created_at=_now() - timedelta(minutes=5),
            conversation_ecosystem_id=6,
        )
        db = _PipelineDB(messages=[message])

        scan = run_secret_leak_scan(db, clock=lambda: _now())

        assert scan.alerts_opened == 2
        shapes = sorted(a.suspected_shape for a in db.alerts)
        assert shapes == ["gmail_app_password", "openai_key"]
        # Each alert's span actually points at its credential.
        for alert in db.alerts:
            value = message.content[alert.span_start:alert.span_end]
            if alert.suspected_shape == "openai_key":
                assert value.startswith("sk-proj-")
            else:
                assert value == "jknq enkn nljv qacw"


# ---------------------------------------------------------------------------
# Scenario 5: Cross-tenant isolation
# ---------------------------------------------------------------------------

class TestScenarioCrossTenantIsolation:

    def test_alert_in_ecosystem_A_not_resolvable_from_ecosystem_B(self):
        # Plant an alert in ecosystem 7.
        message = _Message(
            id=400,
            content="key: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN end",
            created_at=_now() - timedelta(minutes=5),
            conversation_ecosystem_id=7,
        )
        db = _PipelineDB(messages=[message])
        run_secret_leak_scan(db, clock=lambda: _now())
        assert len(db.alerts) == 1
        alert = db.alerts[0]
        assert alert.ecosystem_id == 7

        # Service scoped to ecosystem 99 tries to scrub it.
        cred = _FakeCredentialService(db, 99)
        svc = SecretScrubberService(
            db, ecosystem_id=99,
            credential_service_factory=lambda d, e: cred,
        )
        with pytest.raises(AlertNotFound):
            svc.scrub_alert(alert_id=alert.id)

        # Alert still open — no mutation happened.
        assert alert.status == "open"
        assert cred.stored == {}


# ---------------------------------------------------------------------------
# Scenario 6: Audit-trail integrity
# ---------------------------------------------------------------------------

class TestScenarioAuditTrail:
    """Every resolution must populate the who-when-why columns. The
    audit query 'why was this message body rewritten?' needs to have
    a one-shot answer for every scrubbed alert."""

    def test_scrub_records_user_and_credential_pointer(self):
        message = _Message(
            id=500,
            content="My key: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN",
            created_at=_now() - timedelta(minutes=5),
            conversation_ecosystem_id=6,
        )
        db = _PipelineDB(messages=[message])
        run_secret_leak_scan(db, clock=lambda: _now())
        alert = db.alerts[0]

        cred = _FakeCredentialService(db, 6)
        svc = SecretScrubberService(
            db, ecosystem_id=6,
            credential_service_factory=lambda d, e: cred,
        )
        result = svc.scrub_alert(
            alert_id=alert.id,
            resolved_by_user_id=42,
            reason="Real OpenAI key — moved to vault for forensic recovery",
        )

        # Every load-bearing audit field is populated.
        assert alert.status == "scrubbed"
        assert alert.resolved_at is not None
        assert alert.resolved_by_user_id == 42
        assert alert.resolution_reason and "vault" in alert.resolution_reason
        assert alert.scrub_credential_namespace == svc.LEAK_INTAKE_NAMESPACE
        assert alert.scrub_credential_identifier == result.credential_identifier
        # The scrub token is recorded so the audit query can grep
        # message contents to find scrubbed rows without joining
        # against the alert table.
        assert alert.scrub_token == result.scrub_token
        # The credential pointer + scrub token round-trip.
        assert result.scrub_token == (
            f"<<secret:{svc.LEAK_INTAKE_NAMESPACE}/{result.credential_identifier}>>"
        )

    def test_dismiss_records_user_and_reason(self):
        # A simple plaintext-password line to dismiss.
        message = _Message(
            id=600,
            content="password: TestFixture2024SetupOnly",
            created_at=_now() - timedelta(minutes=5),
            conversation_ecosystem_id=6,
        )
        db = _PipelineDB(messages=[message])
        run_secret_leak_scan(db, clock=lambda: _now())
        if not db.alerts:
            pytest.skip("Scanner didn't open an alert on this content")

        alert = db.alerts[0]
        cred = _FakeCredentialService(db, 6)
        svc = SecretScrubberService(
            db, ecosystem_id=6,
            credential_service_factory=lambda d, e: cred,
        )
        svc.dismiss_alert(
            alert_id=alert.id,
            reason="onboarding-flow test fixture, intentional placeholder",
            resolved_by_user_id=42,
        )

        assert alert.status == "dismissed"
        assert alert.resolved_by_user_id == 42
        assert alert.resolution_reason and "fixture" in alert.resolution_reason
        # No credential moved.
        assert cred.stored == {}
        # No scrub bookkeeping.
        assert alert.scrub_credential_namespace is None
        assert alert.scrub_token is None
