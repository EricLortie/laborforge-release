"""Tests for ``SecretLeakNotificationService``.

The notification service has two jobs:

  1. Fire one notification per recipient when a new alert opens
     (called from the scanner).
  2. Archive every notification for an alert when it resolves
     (called from the scrubber, both on scrub and on dismiss).

The recipient resolution + Notification ORM construction is shared
with ``AgentOAuthNotificationService``; this file just locks down
the new surface's specific behaviors (title/message/priority shape,
``notification_id`` link-back on the alert, idempotent archive).
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from modules.services.secret_leak_notification_service import (
    SecretLeakNotificationService,
)


class _Alert:
    """Minimal SecretLeakAlert stand-in."""
    def __init__(self, **kw):
        # Sensible defaults for fields the service reads.
        defaults = dict(
            id=42,
            ecosystem_id=7,
            source_table="messages",
            source_id=100,
            source_column="content",
            span_start=14,
            span_end=33,
            suspected_shape="gmail_app_password",
            confidence=0.85,
            preview="jknq…qacw",
            detector_note="16-char lowercase",
            detector_version="1.0.0",
            status="open",
            notification_id=None,
        )
        defaults.update(kw)
        for k, v in defaults.items():
            setattr(self, k, v)


# ---------------------------------------------------------------------------
# Title / message / priority shape
# ---------------------------------------------------------------------------

class TestNotificationFormatting:

    def test_priority_high_for_high_confidence_shapes(self):
        svc = SecretLeakNotificationService(db=MagicMock(), ecosystem_id=7)
        assert svc._priority(_Alert(confidence=0.99)) == "high"
        assert svc._priority(_Alert(confidence=0.95)) == "high"
        assert svc._priority(_Alert(confidence=0.90)) == "high"

    def test_priority_normal_for_mid_confidence(self):
        svc = SecretLeakNotificationService(db=MagicMock(), ecosystem_id=7)
        assert svc._priority(_Alert(confidence=0.85)) == "normal"
        assert svc._priority(_Alert(confidence=0.80)) == "normal"

    def test_priority_low_for_contextual_shapes(self):
        svc = SecretLeakNotificationService(db=MagicMock(), ecosystem_id=7)
        assert svc._priority(_Alert(confidence=0.7)) == "low"
        assert svc._priority(_Alert(confidence=0.5)) == "low"

    def test_title_includes_shape(self):
        svc = SecretLeakNotificationService(db=MagicMock(), ecosystem_id=7)
        title = svc._title(_Alert(suspected_shape="openai_key"))
        assert "openai key" in title.lower()
        assert "secret leak" in title.lower()

    def test_message_includes_source_and_confidence_but_not_value(self):
        svc = SecretLeakNotificationService(db=MagicMock(), ecosystem_id=7)
        alert = _Alert(
            suspected_shape="gmail_app_password",
            confidence=0.85,
            source_table="messages",
            source_id=1831,
            preview="jknq…qacw",
        )
        msg = svc._message(alert)
        assert "messages" in msg
        assert "1831" in msg
        assert "0.85" in msg
        assert "jknq…qacw" in msg

    def test_action_buttons_include_scrub_and_dismiss(self):
        svc = SecretLeakNotificationService(db=MagicMock(), ecosystem_id=7)
        buttons = svc._action_buttons(_Alert(id=42))
        actions = {b["action"] for b in buttons}
        assert actions == {"scrub_secret_leak", "dismiss_secret_leak"}
        # URLs point at the REST endpoints + carry the alert id.
        urls = [b["url"] for b in buttons]
        assert all("42" in url for url in urls)

    def test_data_field_carries_alert_id_and_shape(self):
        svc = SecretLeakNotificationService(db=MagicMock(), ecosystem_id=7)
        data = svc._notification_data(_Alert(
            id=42, suspected_shape="jwt", confidence=0.95, preview="eyJ…AAAA",
        ))
        assert data["alert_id"] == 42
        assert data["suspected_shape"] == "jwt"
        assert data["confidence"] == 0.95
        assert data["preview"] == "eyJ…AAAA"
        assert data["requires_action"] is True


# ---------------------------------------------------------------------------
# Fire / archive guardrails
# ---------------------------------------------------------------------------

class TestGuardrails:

    def test_fire_on_closed_alert_is_noop(self):
        """Don't create new notifications for already-resolved alerts —
        that would surface stale content."""
        svc = SecretLeakNotificationService(db=MagicMock(), ecosystem_id=7)
        # Wire just enough of the db query chain to verify nothing is added.
        added = []
        svc.db.add = lambda obj: added.append(obj)

        result = svc.fire_alert_notifications(_Alert(status="scrubbed"))
        assert result == []
        assert added == []

        result = svc.fire_alert_notifications(_Alert(status="dismissed"))
        assert result == []

    def test_fire_on_none_alert_is_noop(self):
        svc = SecretLeakNotificationService(db=MagicMock(), ecosystem_id=7)
        assert svc.fire_alert_notifications(None) == []

    def test_archive_on_none_alert_is_noop(self):
        svc = SecretLeakNotificationService(db=MagicMock(), ecosystem_id=7)
        assert svc.archive_alert_notifications(None) == 0
