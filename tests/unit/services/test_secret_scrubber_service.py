"""Tests for ``SecretScrubberService``.

Contract being locked in:

  1. Scrub action: secret moves to ``UnifiedCredentialService`` under
     the ``leak_intake`` namespace; source row's content is rewritten
     with an opaque ``<<secret:leak_intake/<id>>>`` token at the
     matched span; alert row transitions ``open → scrubbed`` with
     bookkeeping fields filled.
  2. Dismiss action: alert row transitions ``open → dismissed`` with
     a required reason; source row untouched; credential service
     untouched.
  3. Both actions are terminal: re-scrubbing a scrubbed alert is a
     no-op (returns existing result); re-dismissing is also a no-op;
     cross-action transitions raise.
  4. Span drift: if the source text changed between scan and scrub,
     the scrubber refuses to mutate (would corrupt unrelated content).
  5. Source row vanished: a hard error operator can resolve via
     dismissal.
  6. Cross-tenant isolation: alert in ecosystem 99 not accessible
     from a service scoped to ecosystem 42.
"""

from __future__ import annotations

import pytest
from types import SimpleNamespace
from typing import Any, Dict, Optional
from unittest.mock import MagicMock

from modules.services.secret_scrubber_service import (
    AlertAlreadyResolved,
    AlertNotFound,
    ScrubResult,
    SecretScrubberError,
    SecretScrubberService,
    SourceRowVanished,
    SourceTextDrift,
    UnsupportedSourceTable,
)


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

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


class _FakeMessage:
    """Stand-in for ``modules.models.Message`` rows in scrubber tests."""

    def __init__(self, id: int, content: str):
        self.id = id
        self.content = content


class _FakeDB:
    """Tracks SecretLeakAlert + Message rows for the scrubber path."""

    def __init__(self, alerts=None, messages=None):
        self.alerts = list(alerts or [])
        self.messages = list(messages or [])
        self.committed = False

    def add(self, obj):
        # The scrubber re-adds rows it's modifying — no-op for the
        # fake (the row references are already in self.alerts /
        # self.messages).
        pass

    def commit(self):
        self.committed = True

    def query(self, model):
        return _FakeQuery(self, model)


class _FakeQuery:
    def __init__(self, db, model):
        self.db = db
        self.model = model
        self._filters = []

    def filter(self, *args):
        self._filters.extend(args)
        return self

    def first(self):
        rows = self._resolve()
        return rows[0] if rows else None

    def _resolve(self):
        name = getattr(self.model, "__name__", str(self.model))
        if "SecretLeakAlert" in name:
            rows = list(self.db.alerts)
        elif "Message" in name:
            rows = list(self.db.messages)
        else:
            return []
        for clause in self._filters:
            text = str(clause).lower()
            try:
                right = clause.right.value
            except AttributeError:
                right = None
            if "secret_leak_alerts.id" in text and right is not None:
                rows = [r for r in rows if getattr(r, "id", None) == right]
            elif "messages.id" in text and right is not None:
                rows = [r for r in rows if getattr(r, "id", None) == right]
        return rows


class SecretLeakAlert:
    """Fake stand-in for the ORM model — name matches what the
    service's query dispatch keys on. Plain attribute-bag class."""

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


def _alert(**overrides):
    """Build a SecretLeakAlert-shaped object for the fake DB.

    All fields have sensible defaults; pass any keyword to override.
    """
    defaults = dict(
        id=1,
        ecosystem_id=42,
        source_table="messages",
        source_id=100,
        source_column="content",
        source_path="",
        span_start=14,
        span_end=33,
        suspected_shape="gmail_app_password",
        confidence=0.85,
        preview="jknq…qacw",
        status="open",
        detector_version="1.0.0",
        detector_note=None,
        resolved_at=None,
        resolved_by_user_id=None,
        resolved_by_agent_id=None,
        resolution_reason=None,
        scrub_credential_namespace=None,
        scrub_credential_identifier=None,
        scrub_token=None,
        extra={},
        notification_id=None,
    )
    # Test-friendly alias: allow ``alert_id`` for clarity but store as ``id``.
    if "alert_id" in overrides:
        defaults["id"] = overrides.pop("alert_id")
    defaults.update(overrides)
    return SecretLeakAlert(**defaults)


def _setup(alerts=None, messages=None, ecosystem_id=42):
    """Construct a service + the fake credential service it holds."""
    db = _FakeDB(alerts=alerts, messages=messages)
    cred = _FakeCredentialService(db, ecosystem_id)
    svc = SecretScrubberService(
        db, ecosystem_id,
        credential_service_factory=lambda d, e: cred,
    )
    return svc, db, cred


# ---------------------------------------------------------------------------
# Scrub: happy path
# ---------------------------------------------------------------------------

class TestScrubHappyPath:

    def test_scrub_moves_secret_to_credential_service(self):
        message = _FakeMessage(id=100, content="App password: jknq enkn nljv qacw end")
        # span: "jknq enkn nljv qacw" starts at index 14, ends at 33.
        alert = _alert(span_start=14, span_end=33)
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        result = svc.scrub_alert(alert_id=1, resolved_by_user_id=7, reason="real gmail app password")

        assert isinstance(result, ScrubResult)
        assert result.status == "scrubbed"
        # Credential stored under leak_intake namespace with the matched value.
        stored = cred.stored[(svc.LEAK_INTAKE_NAMESPACE, result.credential_identifier)]
        assert stored["values"]["api_key"] == "jknq enkn nljv qacw"
        assert stored["shape_type"] == "api_key"

    def test_scrub_rewrites_source_content_with_opaque_token(self):
        message = _FakeMessage(id=100, content="App password: jknq enkn nljv qacw end")
        alert = _alert(span_start=14, span_end=33)
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        result = svc.scrub_alert(alert_id=1, resolved_by_user_id=7, reason="real")

        # The source row's content no longer contains the raw secret.
        assert "jknq enkn nljv qacw" not in message.content
        # The opaque token IS in the source row, in the exact position
        # the secret used to be.
        assert result.scrub_token in message.content
        assert message.content == f"App password: {result.scrub_token} end"

    def test_scrub_marks_alert_terminal_with_bookkeeping(self):
        message = _FakeMessage(id=100, content="App password: jknq enkn nljv qacw end")
        alert = _alert(span_start=14, span_end=33)
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        result = svc.scrub_alert(alert_id=1, resolved_by_user_id=7, reason="real")

        assert alert.status == "scrubbed"
        assert alert.scrub_credential_namespace == svc.LEAK_INTAKE_NAMESPACE
        assert alert.scrub_credential_identifier == result.credential_identifier
        assert alert.scrub_token == result.scrub_token
        assert alert.resolved_by_user_id == 7
        assert alert.resolved_at is not None
        assert "real" in (alert.resolution_reason or "")
        assert db.committed is True

    def test_default_reason_when_none_provided(self):
        message = _FakeMessage(id=100, content="App password: jknq enkn nljv qacw end")
        alert = _alert(span_start=14, span_end=33)
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        result = svc.scrub_alert(alert_id=1)

        # When no reason is passed, the service synthesizes one
        # naming the credential it moved the secret to.
        assert "leak_intake" in (alert.resolution_reason or "")

    def test_identifier_is_unique_per_scrub(self):
        """Two distinct alerts on the same source row get distinct
        credential identifiers — the random suffix protects against
        collision."""
        message_a = _FakeMessage(id=100, content="key1: sk-proj-AAAAAAAAAAAAAAAAAAAA end")
        message_b = _FakeMessage(id=101, content="key2: sk-proj-BBBBBBBBBBBBBBBBBBBB end")
        alert_a = _alert(alert_id=1, source_id=100, span_start=6, span_end=34)
        alert_b = _alert(alert_id=2, source_id=101, span_start=6, span_end=34)
        svc, db, cred = _setup(alerts=[alert_a, alert_b], messages=[message_a, message_b])

        r1 = svc.scrub_alert(alert_id=1)
        r2 = svc.scrub_alert(alert_id=2)
        assert r1.credential_identifier != r2.credential_identifier
        # Both prefixed with the alert id for traceability.
        assert r1.credential_identifier.startswith("leak-1-")
        assert r2.credential_identifier.startswith("leak-2-")


# ---------------------------------------------------------------------------
# Scrub: idempotency + terminal-state guards
# ---------------------------------------------------------------------------

class TestScrubTerminalStates:

    def test_re_scrubbing_already_scrubbed_alert_is_noop(self):
        message = _FakeMessage(id=100, content="App password: <<secret:leak_intake/leak-1-abc12345>> end")
        alert = _alert(
            span_start=14, span_end=33,
            status="scrubbed",
            scrub_credential_namespace="leak_intake",
            scrub_credential_identifier="leak-1-abc12345",
            scrub_token="<<secret:leak_intake/leak-1-abc12345>>",
        )
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        # Second scrub returns the existing result without re-mutating.
        result = svc.scrub_alert(alert_id=1)
        assert result.status == "scrubbed"
        assert result.credential_identifier == "leak-1-abc12345"
        # Credential service was NOT called this time.
        assert cred.stored == {}

    def test_scrubbing_dismissed_alert_raises(self):
        message = _FakeMessage(id=100, content="App password: jknq enkn nljv qacw end")
        alert = _alert(span_start=14, span_end=33, status="dismissed")
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        with pytest.raises(AlertAlreadyResolved):
            svc.scrub_alert(alert_id=1)


# ---------------------------------------------------------------------------
# Dismiss
# ---------------------------------------------------------------------------

class TestDismiss:

    def test_dismiss_marks_alert_terminal(self):
        message = _FakeMessage(id=100, content="legit Slack channel id xoxb-12345")
        alert = _alert(span_start=22, span_end=33, suspected_shape="slack_bot_token")
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        result = svc.dismiss_alert(
            alert_id=1, reason="public bot id, not a credential",
            resolved_by_user_id=7,
        )

        assert result["status"] == "dismissed"
        assert alert.status == "dismissed"
        assert alert.resolution_reason == "public bot id, not a credential"
        assert alert.resolved_by_user_id == 7
        assert alert.resolved_at is not None
        # Source row untouched.
        assert message.content == "legit Slack channel id xoxb-12345"
        # Credential service untouched.
        assert cred.stored == {}

    def test_dismiss_requires_reason(self):
        alert = _alert()
        svc, db, cred = _setup(alerts=[alert], messages=[])

        with pytest.raises(SecretScrubberError):
            svc.dismiss_alert(alert_id=1, reason="")

        with pytest.raises(SecretScrubberError):
            svc.dismiss_alert(alert_id=1, reason="   ")

    def test_re_dismissing_dismissed_alert_is_noop(self):
        alert = _alert(status="dismissed", resolution_reason="prior dismissal")
        svc, db, cred = _setup(alerts=[alert], messages=[])

        result = svc.dismiss_alert(alert_id=1, reason="trying again")
        assert result["status"] == "dismissed"
        # Reason is the original, not the new one.
        assert result["reason"] == "prior dismissal"

    def test_dismissing_scrubbed_alert_raises(self):
        alert = _alert(status="scrubbed")
        svc, db, cred = _setup(alerts=[alert], messages=[])

        with pytest.raises(AlertAlreadyResolved):
            svc.dismiss_alert(alert_id=1, reason="too late")


# ---------------------------------------------------------------------------
# Error surfaces
# ---------------------------------------------------------------------------

class TestErrorSurfaces:

    def test_unknown_alert_raises_not_found(self):
        svc, db, cred = _setup(alerts=[], messages=[])
        with pytest.raises(AlertNotFound):
            svc.scrub_alert(alert_id=999)

    def test_cross_tenant_alert_raises_not_found(self):
        """Alert in ecosystem 99; service scoped to 42 → looks like
        not found (same surface as ProviderVerificationService)."""
        alert = _alert(ecosystem_id=99)
        svc, db, cred = _setup(alerts=[alert], messages=[], ecosystem_id=42)
        with pytest.raises(AlertNotFound):
            svc.scrub_alert(alert_id=1)

    def test_source_row_vanished_raises(self):
        alert = _alert(source_id=99999)
        # No matching Message row in the fake DB.
        svc, db, cred = _setup(alerts=[alert], messages=[])
        with pytest.raises(SourceRowVanished):
            svc.scrub_alert(alert_id=1)

    def test_source_text_drift_raises(self):
        """The source content was edited so the span no longer aligns
        with the original match."""
        # Original alert: span 14..33 on "App password: jknq enkn nljv qacw end"
        # New content: row has been shortened. span 14..33 is out of bounds.
        message = _FakeMessage(id=100, content="App password")
        alert = _alert(span_start=14, span_end=33)
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        with pytest.raises(SourceTextDrift):
            svc.scrub_alert(alert_id=1)

    def test_unsupported_source_table_raises(self):
        alert = _alert(source_table="agent_memories")
        svc, db, cred = _setup(alerts=[alert], messages=[])
        with pytest.raises(UnsupportedSourceTable):
            svc.scrub_alert(alert_id=1)

    def test_unsupported_source_column_for_messages_raises(self):
        """Phase 1 handles ``messages.content`` only — JSONB
        message_metadata is a phase-2 target."""
        message = _FakeMessage(id=100, content="...")
        alert = _alert(source_column="message_metadata")
        svc, db, cred = _setup(alerts=[alert], messages=[message])
        with pytest.raises(UnsupportedSourceTable):
            svc.scrub_alert(alert_id=1)


# ---------------------------------------------------------------------------
# Smoke: ScrubResult shape
# ---------------------------------------------------------------------------

class TestScrubResultShape:

    def test_scrub_result_carries_preview_not_value(self):
        """The result returned to callers (REST endpoint, MCP tool)
        carries the preview, never the raw secret value."""
        message = _FakeMessage(id=100, content="App password: jknq enkn nljv qacw end")
        alert = _alert(span_start=14, span_end=33, preview="jknq…qacw")
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        result = svc.scrub_alert(alert_id=1)
        assert result.preview == "jknq…qacw"
        # The raw value never appears in the result.
        assert "jknq enkn nljv qacw" not in str(result)
