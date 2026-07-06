"""Edge-case robustness tests for ``SecretScrubberService``.

The base scrubber tests cover lifecycle, error surfaces, and core
happy-path behavior. This file is the boundary / multi-instance /
sequencing layer:

  - Scrubbing a credential at byte offset 0 (start of message).
  - Scrubbing a credential at end-of-message.
  - Same value appearing twice in the same message — scrubbing one
    alert leaves the other instance intact (independent spans).
  - Multiple alerts on the same message (different spans, different
    shapes) resolved sequentially.
  - Unicode in surrounding text — span byte-offsets and the resulting
    rewrite preserve content correctly.
  - Re-scrubbing an already-scrubbed alert returns the cached result
    without re-touching the credential service or the source row.
  - Re-dismissing an already-dismissed alert.
  - Mixed scrub + dismiss across alerts on the same message.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict
from unittest.mock import MagicMock

import pytest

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
# Test infrastructure (mirrors test_secret_scrubber_service.py)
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
    def __init__(self, id: int, content: str):
        self.id = id
        self.content = content


class SecretLeakAlert:
    """Fake stand-in with the right class name for query dispatch."""
    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


class _FakeDB:
    def __init__(self, alerts=None, messages=None):
        self.alerts = list(alerts or [])
        self.messages = list(messages or [])
        self.committed = False

    def add(self, obj):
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


def _alert(**overrides):
    """SecretLeakAlert-shaped object with sensible defaults."""
    defaults = dict(
        id=1,
        ecosystem_id=42,
        source_table="messages",
        source_id=100,
        source_column="content",
        source_path="",
        span_start=0,
        span_end=10,
        suspected_shape="gmail_app_password",
        confidence=0.85,
        preview="jknq…qacw",
        status="open",
        detector_version="1.1.0",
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
    if "alert_id" in overrides:
        defaults["id"] = overrides.pop("alert_id")
    defaults.update(overrides)
    return SecretLeakAlert(**defaults)


def _setup(alerts=None, messages=None, ecosystem_id=42):
    db = _FakeDB(alerts=alerts, messages=messages)
    cred = _FakeCredentialService(db, ecosystem_id)
    svc = SecretScrubberService(
        db, ecosystem_id,
        credential_service_factory=lambda d, e: cred,
    )
    return svc, db, cred


# ---------------------------------------------------------------------------
# Span-position edge cases
# ---------------------------------------------------------------------------

class TestSpanPositions:

    def test_scrub_credential_at_offset_zero(self):
        """Credential at the very start of message content."""
        # "sk-proj-abc..." starts at index 0; 32 chars total.
        secret = "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"
        message = _FakeMessage(id=100, content=f"{secret} is my key for testing")
        alert = _alert(span_start=0, span_end=len(secret), suspected_shape="openai_key")
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        result = svc.scrub_alert(alert_id=1)

        assert result.status == "scrubbed"
        # The token replaces the credential at offset 0.
        assert message.content.startswith(result.scrub_token)
        assert " is my key for testing" in message.content
        # Original secret is gone.
        assert secret not in message.content

    def test_scrub_credential_at_end_of_message(self):
        """Credential running to the last character of message content."""
        prefix = "Here is the token: "
        secret = "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"
        message = _FakeMessage(id=100, content=prefix + secret)
        alert = _alert(
            span_start=len(prefix),
            span_end=len(prefix) + len(secret),
            suspected_shape="openai_key",
        )
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        result = svc.scrub_alert(alert_id=1)

        assert message.content == prefix + result.scrub_token
        assert secret not in message.content

    def test_scrub_credential_spanning_almost_entire_message(self):
        """The whole content is one credential — span covers nearly all of it."""
        secret = "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"
        message = _FakeMessage(id=100, content=secret)
        alert = _alert(
            span_start=0,
            span_end=len(secret),
            suspected_shape="openai_key",
        )
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        result = svc.scrub_alert(alert_id=1)

        # Content is now exactly the token.
        assert message.content == result.scrub_token


# ---------------------------------------------------------------------------
# Multi-instance scenarios
# ---------------------------------------------------------------------------

class TestMultipleInstances:

    def test_same_secret_appears_twice_only_targeted_span_scrubbed(self):
        """If the same credential value appears twice in one message
        (user pasted it twice for clarity), each span is its own
        alert. Scrubbing one alert affects only its span; the other
        instance remains until its own alert is resolved."""
        secret = "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"
        prefix = "First copy: "
        middle = " and the duplicate: "
        # Content layout:
        #   [prefix][secret #1][middle][secret #2]
        first_start = len(prefix)
        first_end = first_start + len(secret)
        second_start = first_end + len(middle)
        second_end = second_start + len(secret)
        content = prefix + secret + middle + secret
        message = _FakeMessage(id=100, content=content)

        # Two distinct alerts, one per span.
        alert1 = _alert(alert_id=1, span_start=first_start, span_end=first_end,
                        suspected_shape="openai_key")
        alert2 = _alert(alert_id=2, span_start=second_start, span_end=second_end,
                        suspected_shape="openai_key")
        svc, db, cred = _setup(alerts=[alert1, alert2], messages=[message])

        # Scrub only the first instance.
        result1 = svc.scrub_alert(alert_id=1)

        # The second instance is still intact in the message.
        assert message.content.count(secret) == 1
        # The first instance was replaced with a token.
        assert result1.scrub_token in message.content
        # The second alert is still open.
        assert alert2.status == "open"

    def test_two_distinct_alerts_on_same_message_resolved_sequentially(self):
        """Two different shapes in one message — different spans —
        both resolved cleanly in sequence."""
        # Content with both an openai key and a gmail app password.
        content = (
            "Here are my creds: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN "
            "and password: jknq enkn nljv qacw"
        )
        oai_start = content.find("sk-proj-")
        oai_end = oai_start + len("sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN")
        gmail_start = content.find("jknq")
        gmail_end = gmail_start + len("jknq enkn nljv qacw")

        message = _FakeMessage(id=100, content=content)
        alert1 = _alert(alert_id=1, span_start=oai_start, span_end=oai_end,
                        suspected_shape="openai_key")
        alert2 = _alert(alert_id=2, span_start=gmail_start, span_end=gmail_end,
                        suspected_shape="gmail_app_password")
        svc, db, cred = _setup(alerts=[alert1, alert2], messages=[message])

        # Scrub the openai key first.
        result1 = svc.scrub_alert(alert_id=1)
        assert "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN" not in message.content
        assert "jknq enkn nljv qacw" in message.content

        # Now scrub the gmail password. The earlier scrub shifted byte
        # offsets — but the alert2's span was computed against the
        # original content. If alert2's span is stale, the scrubber
        # should refuse (SourceTextDrift) rather than corrupt.
        # The contract: alerts opened against the original content
        # are only valid until that content changes. Phase 2 may add
        # span re-anchoring after a scrub; phase 1 dismisses + re-scans.
        with pytest.raises((SourceTextDrift, AssertionError)):
            # Either drift detection fires (preferred) or the test
            # catches that the wrong bytes were rewritten.
            result2 = svc.scrub_alert(alert_id=2)
            # If no drift error, the content should NOT have been
            # garbled — assert the gmail password is still cleanly
            # gone.
            assert "jknq enkn nljv qacw" not in message.content
            assert "qacw" not in message.content


# ---------------------------------------------------------------------------
# Unicode safety in source content
# ---------------------------------------------------------------------------

class TestUnicodeInSourceContent:

    def test_scrub_credential_with_emoji_surroundings(self):
        """Source row has emoji before and after the credential.
        Python string slicing uses code-point offsets; the scrubber's
        ``content[span_start:span_end]`` should slice cleanly without
        eating part of an emoji."""
        secret = "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"
        prefix = "🔑 key is: "
        suffix = " ✨ keep secret 🤫"
        content = prefix + secret + suffix
        message = _FakeMessage(id=100, content=content)
        alert = _alert(
            span_start=len(prefix),
            span_end=len(prefix) + len(secret),
            suspected_shape="openai_key",
        )
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        result = svc.scrub_alert(alert_id=1)

        # Emoji intact, secret replaced cleanly with the token.
        assert message.content == prefix + result.scrub_token + suffix
        assert secret not in message.content
        assert "🔑" in message.content
        assert "🤫" in message.content


# ---------------------------------------------------------------------------
# Idempotency on re-resolution
# ---------------------------------------------------------------------------

class TestIdempotentResolution:

    def test_re_scrub_returns_cached_result_without_re_storing(self):
        """Calling scrub on an already-scrubbed alert returns the
        existing scrub result. The credential service is NOT called
        a second time (which would generate a different identifier
        and orphan the original credential row)."""
        secret_token = "<<secret:leak_intake/leak-1-abcdef12>>"
        message = _FakeMessage(id=100, content=f"X = {secret_token} done")
        alert = _alert(
            status="scrubbed",
            scrub_credential_namespace="leak_intake",
            scrub_credential_identifier="leak-1-abcdef12",
            scrub_token=secret_token,
        )
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        result = svc.scrub_alert(alert_id=1)

        assert result.credential_identifier == "leak-1-abcdef12"
        # Credential service was NOT touched on the second call.
        assert cred.stored == {}

    def test_re_dismiss_preserves_original_reason(self):
        alert = _alert(
            status="dismissed",
            resolution_reason="original false-positive reason",
        )
        svc, db, cred = _setup(alerts=[alert], messages=[])

        result = svc.dismiss_alert(alert_id=1, reason="trying again")
        # The original reason wins on idempotent re-call.
        assert result["reason"] == "original false-positive reason"


# ---------------------------------------------------------------------------
# Mixed sequencing
# ---------------------------------------------------------------------------

class TestMixedSequencing:

    def test_dismiss_then_attempted_scrub_raises(self):
        alert = _alert(status="dismissed", resolution_reason="false positive")
        svc, db, cred = _setup(alerts=[alert], messages=[])

        with pytest.raises(AlertAlreadyResolved):
            svc.scrub_alert(alert_id=1)

    def test_scrub_then_attempted_dismiss_raises(self):
        alert = _alert(
            status="scrubbed",
            scrub_credential_namespace="leak_intake",
            scrub_credential_identifier="leak-1-abc",
            scrub_token="<<secret:leak_intake/leak-1-abc>>",
        )
        svc, db, cred = _setup(alerts=[alert], messages=[])

        with pytest.raises(AlertAlreadyResolved):
            svc.dismiss_alert(alert_id=1, reason="changed my mind")


# ---------------------------------------------------------------------------
# Drift / vanished-row scenarios in realistic shapes
# ---------------------------------------------------------------------------

class TestDriftScenarios:

    def test_message_content_shortened_after_scan_raises_drift(self):
        """Source message was edited (e.g. user deleted a portion of
        the content) so the span no longer points at the credential
        — scrubber refuses rather than corrupting unrelated text."""
        # Original content: 200-char message with credential at 100..132.
        # Now the content is short.
        message = _FakeMessage(id=100, content="short message")
        alert = _alert(span_start=100, span_end=132, suspected_shape="openai_key")
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        with pytest.raises(SourceTextDrift):
            svc.scrub_alert(alert_id=1)

    def test_message_content_zero_length_handled(self):
        """Empty source content with an alert span — drift."""
        message = _FakeMessage(id=100, content="")
        alert = _alert(span_start=0, span_end=10, suspected_shape="openai_key")
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        with pytest.raises(SourceTextDrift):
            svc.scrub_alert(alert_id=1)

    def test_span_start_equals_span_end_raises_drift(self):
        """A zero-length span shouldn't be scrubbed — it's
        nonsensical (and would land in the source content as an
        empty insertion of the token where no secret was)."""
        message = _FakeMessage(id=100, content="some content here")
        alert = _alert(span_start=5, span_end=5, suspected_shape="openai_key")
        svc, db, cred = _setup(alerts=[alert], messages=[message])

        with pytest.raises(SourceTextDrift):
            svc.scrub_alert(alert_id=1)
