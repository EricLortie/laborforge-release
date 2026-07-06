"""Unit tests for the engagement nudge sweep (the active-patience beat).

The cadence DECISION (when to nudge/escalate/skip) is owned and exhaustively
tested by nudge_plan in test_engagement_service.py. These tests pin the SWEEP's
orchestration: it acts only on due engagements, advances their clock, re-notifies
the human (collapsing on the engagement dedupe_key), and escalates at high
priority — with a mocked DB and notification service (no real Postgres).
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.services.engagement_service import (
    ENGAGEMENT_SETTINGS_KEY,
    EngagementStatus,
    build_engagement_state,
)
from modules.tasks.human_engagement_tasks import _process_engagement_nudges_impl

UTC = timezone.utc


def _next_weekday(dt, target):
    while dt.weekday() != target:
        dt += timedelta(days=1)
    return dt


NOW = _next_weekday(datetime(2026, 6, 1, 13, 0, tzinfo=UTC), 0)  # a Monday
PREV_MONDAY = NOW - timedelta(days=7)


def _state(anchor, *, status=EngagementStatus.AWAITING, count=0):
    state = build_engagement_state(
        ask_title="Approve the public 'About Eric' piece",
        ask_summary="Buddy needs your yes before publishing.",
        human_user_id=1,
        opened_by_agent_id=9,
        now=anchor,
        deadline_business_days=5,
        timezone_name="UTC",
        conversation_id=1,
        thread_id="th",
        nudge_interval_business_days=2,
        max_nudges=3,
    )
    state["nudge"]["count"] = count
    state["status"] = status
    return state


def _campaign(cid, state):
    return SimpleNamespace(id=cid, ecosystem_id=1, settings={ENGAGEMENT_SETTINGS_KEY: state})


def _mock_db(rows):
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = rows
    return db


@pytest.mark.asyncio
async def test_sweep_nudges_escalates_and_skips():
    due = _campaign(1, _state(PREV_MONDAY, count=0))        # due → nudge
    not_due = _campaign(2, _state(NOW, count=0))            # opened now → not due → skip
    escalate = _campaign(3, _state(PREV_MONDAY, count=3))   # budget spent → escalate once
    closed = _campaign(4, _state(PREV_MONDAY, count=0, status=EngagementStatus.CLOSED))  # inert
    db = _mock_db([due, not_due, escalate, closed])

    with patch("modules.tasks.human_engagement_tasks.SessionLocal", return_value=db), patch(
        "modules.services.notification_service.NotificationService"
    ) as NS:
        NS.return_value.create_notification = AsyncMock()
        result = await _process_engagement_nudges_impl(now=NOW)

    assert result["status"] == "success"
    assert result["nudged"] == 1
    assert result["escalated"] == 1
    assert result["scanned"] == 4

    # due engagement: clock advanced, count bumped, not escalated
    due_nudge = due.settings[ENGAGEMENT_SETTINGS_KEY]["nudge"]
    assert due_nudge["count"] == 1
    assert due_nudge["last_event_at"] == NOW.isoformat()
    assert due_nudge["escalated"] is False

    # escalated engagement: flagged
    assert escalate.settings[ENGAGEMENT_SETTINGS_KEY]["nudge"]["escalated"] is True

    # untouched
    assert not_due.settings[ENGAGEMENT_SETTINGS_KEY]["nudge"]["count"] == 0
    assert closed.settings[ENGAGEMENT_SETTINGS_KEY]["nudge"]["count"] == 0

    # two notifications, both collapsing on the engagement's dedupe key; escalation is high priority
    calls = NS.return_value.create_notification.await_args_list
    assert len(calls) == 2
    priorities = {c.kwargs["priority"] for c in calls}
    assert priorities == {"normal", "high"}
    for c in calls:
        assert c.kwargs["dedupe_key"].startswith("engagement:")
        assert c.kwargs["notification_type"] == "engagement_request"

    db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_sweep_is_noop_when_nothing_due():
    not_due = _campaign(1, _state(NOW, count=0))
    db = _mock_db([not_due])
    with patch("modules.tasks.human_engagement_tasks.SessionLocal", return_value=db), patch(
        "modules.services.notification_service.NotificationService"
    ) as NS:
        NS.return_value.create_notification = AsyncMock()
        result = await _process_engagement_nudges_impl(now=NOW)
    assert result == {"status": "success", "nudged": 0, "escalated": 0, "scanned": 1}
    NS.return_value.create_notification.assert_not_awaited()


@pytest.mark.asyncio
async def test_sweep_does_not_nudge_on_weekend():
    # The sweep is scheduled weekday-only, but defend the decision too: even if it
    # runs on a Saturday, a due engagement is not nudged.
    saturday = NOW + timedelta(days=5)
    assert saturday.weekday() == 5
    due = _campaign(1, _state(PREV_MONDAY, count=0))
    db = _mock_db([due])
    with patch("modules.tasks.human_engagement_tasks.SessionLocal", return_value=db), patch(
        "modules.services.notification_service.NotificationService"
    ) as NS:
        NS.return_value.create_notification = AsyncMock()
        result = await _process_engagement_nudges_impl(now=saturday)
    assert result["nudged"] == 0 and result["escalated"] == 0
    NS.return_value.create_notification.assert_not_awaited()
