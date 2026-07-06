from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from modules.services.notification_service import NotificationService


def _existing_with_buttons(buttons):
    """A stand-in for an unread, still-pending notification row carrying an
    approve/deny pill, that a dedupe-collapsing follow-up will update."""
    return SimpleNamespace(
        action_buttons=list(buttons),
        data={},
        group_count=1,
        group_key=None,
        dedupe_key="engagement:5",
        last_event_at=None,
        type="engagement_request",
        title="old",
        message="old",
        priority="normal",
        category=None,
        action_url=None,
    )


def _db_with_existing(existing):
    db = MagicMock()
    # Template lookup (no .order_by in that chain) → None.
    db.query.return_value.filter.return_value.first.return_value = None
    # Dedupe lookup (has .order_by) → the existing row.
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = existing
    return db


def _service(existing):
    service = NotificationService(_db_with_existing(existing), ecosystem_id=1)
    # Delivery (websocket/preferences) runs after the upsert and isn't under test.
    service._deliver_notification = AsyncMock()
    return service


_PILL = [
    {"label": "Approve", "action": "approve", "value": "", "style": "primary"},
    {"label": "Decline", "action": "deny", "value": "", "style": "danger"},
]


@pytest.mark.asyncio
async def test_collapse_preserves_action_buttons_when_followup_omits_them():
    # A reminder that collapses onto a pending request must NOT strip its pill.
    existing = _existing_with_buttons(_PILL)
    service = _service(existing)

    result = await service.create_notification(
        user_id=1,
        notification_type="engagement_request",
        title="Still waiting on you",
        message="reminder",
        action_buttons=None,  # follow-up doesn't re-supply buttons
        dedupe_key="engagement:5",
    )

    assert result is existing
    assert existing.action_buttons == _PILL  # preserved, not wiped


@pytest.mark.asyncio
async def test_collapse_clears_action_buttons_on_explicit_empty():
    # An explicit [] still means "remove the buttons".
    existing = _existing_with_buttons(_PILL)
    service = _service(existing)

    await service.create_notification(
        user_id=1,
        notification_type="engagement_request",
        title="Resolved",
        message="done",
        action_buttons=[],  # explicit clear
        dedupe_key="engagement:5",
    )

    assert existing.action_buttons == []


def test_resolve_agent_owner_user_id_uses_created_by_user_id():
    db = MagicMock()
    agent = MagicMock()
    agent.created_by_user_id = 17
    db.query.return_value.filter.return_value.first.return_value = agent

    service = NotificationService(db, ecosystem_id=1)

    assert service._resolve_agent_owner_user_id(53) == 17


def test_resolve_agent_owner_user_id_returns_none_without_owner():
    db = MagicMock()
    agent = MagicMock(spec=())
    db.query.return_value.filter.return_value.first.return_value = agent

    service = NotificationService(db, ecosystem_id=1)

    assert service._resolve_agent_owner_user_id(53) is None
