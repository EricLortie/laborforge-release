"""Focused tests for deterministic scoped subscription delivery."""

# pylint: disable=protected-access

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.services.notification_service import NotificationService
from modules.services.scoped_subscription_delivery_service import (
    ScopedSubscriptionDeliveryService,
)


@pytest.mark.asyncio
async def test_route_event_skips_when_deterministic_scope_family_is_disabled():
    db = MagicMock()
    service = ScopedSubscriptionDeliveryService(db)
    service.subscription_service.get_subscription_config = MagicMock(return_value={})
    service.subscription_service.is_scope_enabled = MagicMock(return_value=False)
    service.subscription_service.list_scoped_subscriptions = MagicMock()

    event = MagicMock(
        event_id="evt-disabled",
        ecosystem_id=7,
        event_metadata={
            "subscription_scope_type": "workflow",
            "subscription_scope_id": 22,
            "subscription_target_kinds": ["workflow_runs"],
        },
    )

    delivered = await service.route_event(event=event)

    assert delivered == 0
    service.subscription_service.list_scoped_subscriptions.assert_not_called()


@pytest.mark.asyncio
async def test_route_event_dedupes_issue_watchers_and_skips_self_notifications():
    db = MagicMock()
    service = ScopedSubscriptionDeliveryService(db)
    service.subscription_service.get_subscription_config = MagicMock(return_value={})
    service.subscription_service.is_scope_enabled = MagicMock(return_value=True)

    subscriber_actor = MagicMock(actor_type="user", actor_id=42)
    subscription_row = MagicMock(
        subscriber_actor=subscriber_actor,
        delivery_channels={"in_app_enabled": True},
    )
    service.subscription_service.list_scoped_subscriptions = MagicMock(return_value=[subscription_row])

    self_watcher = MagicMock(user_id=42, agent_id=None)
    agent_watcher = MagicMock(user_id=None, agent_id=84)
    service._get_issue_watchers = MagicMock(return_value=[self_watcher, agent_watcher])

    event = MagicMock(
        event_id="evt-issue",
        ecosystem_id=9,
        event_type="internal_issue_commented",
        status="completed",
        title="Issue updated",
        summary="A new comment was added.",
        source_type="internal_issue",
        source_id=99,
        event_metadata={
            "subscription_scope_type": "internal_issue",
            "subscription_scope_id": 99,
            "subscription_target_kinds": ["issue_updates"],
            "actor_user_id": 42,
            "subscription_target_label": "ISSUE-99",
            "action_url": "/discover/projects/demo/issues/ISSUE-99",
        },
    )

    notification_instance = MagicMock()
    notification_instance.create_notification = AsyncMock()

    with patch(
        "modules.services.scoped_subscription_delivery_service.NotificationService",
        return_value=notification_instance,
    ) as notification_cls:
        delivered = await service.route_event(event=event)

    assert delivered == 1
    notification_cls.assert_called_once_with(db, ecosystem_id=9)
    notification_instance.create_notification.assert_awaited_once()
    call_kwargs = notification_instance.create_notification.await_args.kwargs
    assert call_kwargs["user_id"] is None
    assert call_kwargs["agent_id"] == 84
    assert call_kwargs["notification_type"] == "issue_watch_update"


@pytest.mark.asyncio
async def test_build_notification_payload_marks_degradation_events_high_priority():
    db = MagicMock()
    service = ScopedSubscriptionDeliveryService(db)
    event = MagicMock(
        event_id="evt-ops",
        event_type="platform_degraded",
        status="completed",
        title="Platform degraded",
        summary="A degradation event was detected.",
        source_type="degradation_event",
        source_id=12,
    )

    with patch.object(
        service,
        "_resolve_action_url",
        return_value="/admin/integrity",
    ):
        payload = service._build_notification_payload(
            event=event,
            target_scope_type="degradation_scope",
            target_scope_id=12,
            target_kinds=["degradation_updates"],
            metadata={"subscription_target_label": "Platform operations"},
        )

    assert payload["notification_type"] == "ops_degradation_update"
    assert payload["priority"] == "high"
    assert payload["action_url"] == "/admin/integrity"
    assert payload["data"]["subscription_family"] == "ops"


@pytest.mark.parametrize(
    ("notification_type", "expected_category"),
    [
        ("workflow_subscription_update", "workflow"),
        ("job_subscription_update", "system"),
        ("issue_watch_update", "system"),
        ("mcp_subscription_update", "system"),
        ("ops_degradation_update", "degradation"),
        ("scoped_subscription_update", "system"),
    ],
)
def test_notification_service_maps_deterministic_notification_categories(
    notification_type: str,
    expected_category: str,
):
    service = NotificationService(MagicMock(), ecosystem_id=1)

    assert service._get_category_from_type(notification_type) == expected_category
