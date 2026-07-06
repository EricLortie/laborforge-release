"""Unit tests for the Outlook Calendar provider.

httpx mocked at the AsyncClient level. Focus on:
  - Microsoft Graph endpoint paths + query shapes (different from Google)
  - Event JSON shape translation (split start/end with timeZone, etc.)
  - Pagination via @odata.nextLink
  - Token refresh via the MS identity endpoint
  - Provider registers with the factory at the expected name
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from modules.calendar_providers.base import (
    Attendee,
    CreateEventRequest,
    EventStatus,
    Reminder,
    ReminderMethod,
    UpdateEventRequest,
)
from modules.calendar_providers.outlook import (
    OutlookCalendarProvider,
    _format_dt_for_query,
    _parse_attendee_status,
    _parse_event_status,
    _parse_iso,
)


def _provider(**kwargs) -> OutlookCalendarProvider:
    defaults = {
        "access_token": "fake-token",
        "refresh_token": "fake-refresh",
    }
    defaults.update(kwargs)
    return OutlookCalendarProvider(**defaults)


def _mock_response(
    status: int = 200, body: Optional[Dict[str, Any]] = None,
) -> httpx.Response:
    request = httpx.Request("GET", "https://graph.microsoft.com/x")
    return httpx.Response(
        status_code=status,
        json=body or {},
        request=request,
    )


# ----- declared interface --------------------------------------------------


def test_provider_name_matches_factory_registration():
    """The factory in `modules/calendar_providers/factory.py` registers
    this class under the string 'microsoft_outlook'. If anyone changes
    one without the other, this test catches it."""
    assert _provider().provider_name == "microsoft_outlook"


def test_capabilities_include_teams_video():
    caps = _provider().get_capabilities()
    assert caps["supports_video_conferencing"] is True
    assert caps["supports_attendees"] is True
    assert caps["supports_recurring"] is True


# ----- list_calendars + pagination ----------------------------------------


@pytest.mark.asyncio
async def test_list_calendars_parses_value_array():
    p = _provider()
    fake = _mock_response(200, {
        "value": [
            {"id": "cal1", "name": "Work", "isDefaultCalendar": True,
             "canEdit": True, "owner": {"address": "user@example.com"}},
            {"id": "cal2", "name": "Personal", "isDefaultCalendar": False,
             "canEdit": True, "owner": {"address": "user@example.com"}},
        ],
    })
    # Match the pattern used by every sibling test below: stub ``_client``
    # so the ``client`` property's lazy-init short-circuits, and put the
    # AsyncMock on ``request``. The previous ``patch.object(p.__class__,
    # "client", ...)`` clobbered the property with a plain MagicMock and
    # broke the await chain.
    p._client = MagicMock()
    p._client.request = AsyncMock(return_value=fake)
    cals = await p.list_calendars()

    assert len(cals) == 2
    assert cals[0].name == "Work"
    assert cals[0].is_primary is True
    assert cals[0].provider == "microsoft_outlook"


@pytest.mark.asyncio
async def test_list_calendars_follows_next_link():
    """@odata.nextLink continues pagination across multiple HTTP calls."""
    p = _provider()
    page1 = _mock_response(200, {
        "value": [{"id": "cal1", "name": "Work", "isDefaultCalendar": True,
                   "canEdit": True}],
        "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/calendars?$skip=1",
    })
    page2 = _mock_response(200, {
        "value": [{"id": "cal2", "name": "Personal", "isDefaultCalendar": False,
                   "canEdit": True}],
    })

    p._client = MagicMock()
    p._client.request = AsyncMock(side_effect=[page1, page2])
    cals = await p.list_calendars()

    assert len(cals) == 2
    assert p._client.request.await_count == 2


@pytest.mark.asyncio
async def test_get_calendar_returns_none_on_404():
    """Find-or-None semantics — 404 must not bubble."""
    p = _provider()
    request = httpx.Request("GET", "https://graph.microsoft.com/me/calendars/missing")
    fake = httpx.Response(status_code=404, request=request)

    async def _request(*args, **kwargs):
        # raise_for_status path:
        raise httpx.HTTPStatusError("404", request=request, response=fake)

    p._client = MagicMock()
    p._client.request = AsyncMock(side_effect=_request)
    result = await p.get_calendar("missing")
    assert result is None


# ----- list_events: calendarView vs events --------------------------------


@pytest.mark.asyncio
async def test_list_events_uses_calendar_view_when_single_events_true():
    """single_events=True → calendarView endpoint (expands recurring).
    This matches Google's singleEvents=True behaviour."""
    p = _provider()
    fake = _mock_response(200, {"value": []})

    p._client = MagicMock()
    p._client.request = AsyncMock(return_value=fake)
    await p.list_events(
        calendar_id="cal1",
        start=datetime(2026, 5, 1, tzinfo=timezone.utc),
        end=datetime(2026, 5, 7, tzinfo=timezone.utc),
        single_events=True,
    )
    call = p._client.request.call_args
    assert "/calendarView" in call.args[1]
    assert "startDateTime" in call.kwargs.get("params") or {}
    assert "endDateTime" in call.kwargs.get("params") or {}


@pytest.mark.asyncio
async def test_list_events_uses_events_endpoint_when_single_events_false():
    p = _provider()
    fake = _mock_response(200, {"value": []})

    p._client = MagicMock()
    p._client.request = AsyncMock(return_value=fake)
    await p.list_events(
        calendar_id="cal1",
        start=datetime(2026, 5, 1, tzinfo=timezone.utc),
        end=datetime(2026, 5, 7, tzinfo=timezone.utc),
        single_events=False,
    )
    call = p._client.request.call_args
    assert call.args[1].endswith("/events")
    # Plain events endpoint uses $filter.
    assert "$filter" in call.kwargs["params"]


# ----- create_event: body shape -------------------------------------------


@pytest.mark.asyncio
async def test_create_event_translates_to_graph_shape():
    """CreateEventRequest must come out as Graph's split start/end +
    timeZone JSON. attendees → emailAddress.address shape."""
    p = _provider()
    fake = _mock_response(201, {
        "id": "evt1",
        "subject": "Meeting",
        "start": {"dateTime": "2026-05-01T10:00:00", "timeZone": "UTC"},
        "end": {"dateTime": "2026-05-01T11:00:00", "timeZone": "UTC"},
    })

    p._client = MagicMock()
    p._client.request = AsyncMock(return_value=fake)
    req = CreateEventRequest(
        title="Meeting",
        description="Quarterly review",
        start_time=datetime(2026, 5, 1, 10, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 5, 1, 11, 0, tzinfo=timezone.utc),
        attendees=["alice@example.com", "bob@example.com"],
        reminders=[Reminder(minutes_before=15)],
    )
    await p.create_event(calendar_id="cal1", event=req)

    call = p._client.request.call_args
    body = call.kwargs["json"]
    assert body["subject"] == "Meeting"
    assert body["start"] == {"dateTime": "2026-05-01T10:00:00", "timeZone": "UTC"}
    assert body["end"] == {"dateTime": "2026-05-01T11:00:00", "timeZone": "UTC"}
    assert body["attendees"][0] == {
        "emailAddress": {"address": "alice@example.com"}, "type": "required",
    }
    assert body["isReminderOn"] is True
    assert body["reminderMinutesBeforeStart"] == 15
    # HTML body wrapping
    assert body["body"]["contentType"] == "HTML"


@pytest.mark.asyncio
async def test_create_event_with_teams_meeting_flags_online():
    p = _provider()
    fake = _mock_response(201, {"id": "evt2"})
    p._client = MagicMock()
    p._client.request = AsyncMock(return_value=fake)

    req = CreateEventRequest(
        title="Standup",
        start_time=datetime(2026, 5, 2, 9, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 5, 2, 9, 30, tzinfo=timezone.utc),
        conference_solution="teamsForBusiness",
    )
    await p.create_event(calendar_id="cal1", event=req)

    body = p._client.request.call_args.kwargs["json"]
    assert body["isOnlineMeeting"] is True
    assert body["onlineMeetingProvider"] == "teamsForBusiness"


# ----- delete_event: 404 returns False ------------------------------------


@pytest.mark.asyncio
async def test_delete_event_returns_false_on_404():
    p = _provider()
    request = httpx.Request("DELETE", "https://graph.microsoft.com/x")
    fake_404 = httpx.Response(status_code=404, request=request)

    async def _request(*args, **kwargs):
        raise httpx.HTTPStatusError("404", request=request, response=fake_404)

    p._client = MagicMock()
    p._client.request = AsyncMock(side_effect=_request)
    result = await p.delete_event(calendar_id="cal1", event_id="missing")
    assert result is False


# ----- get_free_busy ------------------------------------------------------


@pytest.mark.asyncio
async def test_get_free_busy_returns_busy_slots():
    p = _provider()
    fake = _mock_response(200, {
        "value": [
            {
                "scheduleId": "alice@example.com",
                "scheduleItems": [
                    {
                        "status": "busy",
                        "start": {"dateTime": "2026-05-01T10:00:00", "timeZone": "UTC"},
                        "end": {"dateTime": "2026-05-01T11:00:00", "timeZone": "UTC"},
                    },
                ],
            },
        ],
    })

    p._client = MagicMock()
    p._client.request = AsyncMock(return_value=fake)
    result = await p.get_free_busy(
        calendar_ids=["alice@example.com"],
        start=datetime(2026, 5, 1, tzinfo=timezone.utc),
        end=datetime(2026, 5, 7, tzinfo=timezone.utc),
    )

    assert "alice@example.com" in result
    slots = result["alice@example.com"]
    assert len(slots) == 1
    assert slots[0].status == "busy"


@pytest.mark.asyncio
async def test_get_free_busy_with_empty_calendar_ids_returns_empty():
    """Defensive — don't make a no-op POST."""
    p = _provider()
    p._client = MagicMock()
    p._client.request = AsyncMock()  # would fail if called

    result = await p.get_free_busy(
        calendar_ids=[],
        start=datetime(2026, 5, 1, tzinfo=timezone.utc),
        end=datetime(2026, 5, 7, tzinfo=timezone.utc),
    )

    assert result == {}
    p._client.request.assert_not_called()


# ----- token refresh ------------------------------------------------------


@pytest.mark.asyncio
async def test_refresh_access_token_returns_new_token_on_success():
    p = _provider(client_id="cid", client_secret="csec", tenant_id="t1")
    refresh_resp = _mock_response(200, {"access_token": "new-token"})

    with patch("modules.calendar_providers.outlook.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=refresh_resp)

        new = await p.refresh_access_token()
    assert new == "new-token"
    assert p.access_token == "new-token"
    # Verify the right token endpoint was hit.
    posted_url = client_inst.post.call_args.args[0]
    assert "login.microsoftonline.com" in posted_url
    assert "/t1/" in posted_url


@pytest.mark.asyncio
async def test_refresh_access_token_returns_none_when_creds_missing():
    p = _provider()  # no client_id/secret in config
    new = await p.refresh_access_token()
    assert new is None


@pytest.mark.asyncio
async def test_refresh_access_token_returns_none_on_http_error():
    p = _provider(client_id="cid", client_secret="csec")
    request = httpx.Request("POST", "https://login.microsoftonline.com/x")
    err_resp = httpx.Response(status_code=500, request=request)

    with patch("modules.calendar_providers.outlook.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=err_resp)
        client_inst.post.return_value.raise_for_status = MagicMock(
            side_effect=httpx.HTTPStatusError("500", request=request, response=err_resp)
        )

        new = await p.refresh_access_token()
    assert new is None


# ----- internal helpers ---------------------------------------------------


def test_format_dt_for_query_strips_microseconds_and_uses_utc():
    dt = datetime(2026, 5, 1, 10, 30, 45, 123456, tzinfo=timezone.utc)
    s = _format_dt_for_query(dt)
    assert s == "2026-05-01T10:30:45"


def test_format_dt_for_query_assumes_utc_for_naive_datetime():
    dt = datetime(2026, 5, 1, 10, 30, 45)  # no tzinfo
    s = _format_dt_for_query(dt)
    assert s == "2026-05-01T10:30:45"


def test_parse_iso_handles_microseconds():
    """Graph occasionally returns 7-digit fractional seconds; older Pythons
    can't parse those, so we strip them."""
    dt = _parse_iso("2026-05-01T10:30:45.1234567")
    assert dt is not None
    assert dt.year == 2026
    assert dt.tzinfo is timezone.utc


def test_parse_iso_returns_none_for_empty():
    assert _parse_iso(None) is None
    assert _parse_iso("") is None


def test_parse_iso_returns_none_for_garbage():
    assert _parse_iso("not-a-date") is None


@pytest.mark.parametrize("raw,expected", [
    ("accepted", "ACCEPTED"),
    ("declined", "DECLINED"),
    ("tentativelyaccepted", "TENTATIVE"),
    ("tentative", "TENTATIVE"),
    ("none", "NEEDS_ACTION"),
    ("notresponded", "NEEDS_ACTION"),
    (None, "NEEDS_ACTION"),
    ("garbage", "NEEDS_ACTION"),
])
def test_parse_attendee_status(raw, expected):
    assert _parse_attendee_status(raw).name == expected


@pytest.mark.parametrize("raw,expected", [
    ("tentative", "TENTATIVE"),
    ("free", "CANCELLED"),
    ("cancelled", "CANCELLED"),
    ("canceled", "CANCELLED"),
    ("busy", "CONFIRMED"),
    (None, "CONFIRMED"),
])
def test_parse_event_status(raw, expected):
    assert _parse_event_status(raw).name == expected
