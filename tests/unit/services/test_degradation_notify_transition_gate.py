"""Degradation notification is gated on a no-op-repeat signal.

The threshold monitor re-runs the degrade action every cycle a state STAYS
degraded. The notification row dedupes, but each call previously re-emitted a
`notification_updated` activity event -- thousands/day of churn during a steady
provider outage. `_send_notification` suppresses the re-notification when the
caller marks it a repeat (`is_repeat=True`, derived from the proven
`is_repeat_status = previous_status == target_status_value` VALUE comparison).
Hermetic: no DB, no LLM.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from modules.services.degradation_action_service import DegradationActionService


def _action():
    return SimpleNamespace(
        scope=SimpleNamespace(value="ecosystem"),
        entity_id=6,
        entity_name="POLYGONE",
        reason="provider down",
        threshold=None,
        actual_value=None,
    )


def _svc(notif=None, msg=None):
    svc = DegradationActionService.__new__(DegradationActionService)
    svc.db = MagicMock()
    # The notification_service / message_service properties lazily read these.
    svc._notification_service = notif
    svc._message_service = msg
    return svc


def test_suppressed_when_repeat():
    notif = MagicMock()
    notif.create_notification = AsyncMock()
    svc = _svc(notif=notif)
    state = SimpleNamespace(status="degraded", notification_sent=False)

    res = asyncio.run(svc._send_notification(state, _action(), "degraded", is_repeat=True))

    assert res is False
    notif.create_notification.assert_not_called()


def test_notifies_on_genuine_transition():
    notif = MagicMock()
    notif.create_notification = AsyncMock()
    notif.get_ecosystem_admin_user_ids = MagicMock(return_value=[7])
    msg = MagicMock()
    msg.get_notification_title = MagicMock(return_value="Ecosystem Degraded: POLYGONE")
    msg.get_notification_message = MagicMock(return_value="degraded; reason: provider down")
    svc = _svc(notif=notif, msg=msg)
    state = SimpleNamespace(status="degraded", notification_sent=False)

    res = asyncio.run(svc._send_notification(state, _action(), "degraded", is_repeat=False))

    assert res is True
    assert state.notification_sent is True
    notif.create_notification.assert_awaited_once()


def test_default_is_not_repeat():
    # Callers that don't pass is_repeat (recovered/disabled/maintenance) are
    # genuine transitions and always notify.
    notif = MagicMock()
    notif.create_notification = AsyncMock()
    notif.get_ecosystem_admin_user_ids = MagicMock(return_value=[])
    msg = MagicMock()
    msg.get_notification_title = MagicMock(return_value="t")
    msg.get_notification_message = MagicMock(return_value="m")
    svc = _svc(notif=notif, msg=msg)
    state = SimpleNamespace(status="healthy", notification_sent=False)

    res = asyncio.run(svc._send_notification(state, _action(), "recovered"))

    assert res is True
    assert state.notification_sent is True


def test_suppression_independent_of_state_status_type():
    # Regression guard for the original bug: the first cut compared
    # previous_status (a str) against state.status (a DegradationStatus ENUM
    # after the upsert) and never matched, so nothing was suppressed. The guard
    # must depend ONLY on the is_repeat flag, never on state.status's type.
    notif = MagicMock()
    notif.create_notification = AsyncMock()
    svc = _svc(notif=notif)
    enum_like = SimpleNamespace(value="degraded")  # not the bare string "degraded"
    state = SimpleNamespace(status=enum_like, notification_sent=False)

    res = asyncio.run(svc._send_notification(state, _action(), "degraded", is_repeat=True))

    assert res is False
    notif.create_notification.assert_not_called()
