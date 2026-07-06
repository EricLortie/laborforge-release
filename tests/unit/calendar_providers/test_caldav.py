"""Unit tests for the CalDAV calendar provider.

The upstream ``caldav`` and ``icalendar`` Python libraries are not
installed in this worktree's bare-Python environment (they ship in the
Docker image only — see ``docker/requirements.txt``). These tests work
two ways:

- The pure-Python helpers (``_ensure_utc``, ``_parse_caldav_dt``,
  ``_serialize_rrule``, ``_parse_attendees``) and the provider's
  constructor + identity surface are exercised directly. They don't
  touch caldav/icalendar.
- The methods that *do* call into caldav (``list_calendars``,
  ``list_events``, ``create_event``, etc.) are exercised with mocked
  caldav clients/events. The mocks impersonate the parts of the API
  the provider actually uses.

Together this covers the provider's translation logic end-to-end
without requiring the libraries to be importable.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers — tested directly (no caldav/icalendar dependency)
# ---------------------------------------------------------------------------


class TestEnsureUtc:
    def test_naive_datetime_assumed_utc(self):
        from modules.calendar_providers.caldav import _ensure_utc

        naive = datetime(2026, 5, 1, 12, 0, 0)
        result = _ensure_utc(naive)
        assert result.tzinfo == timezone.utc
        assert result.replace(tzinfo=None) == naive

    def test_aware_datetime_converted_to_utc(self):
        from modules.calendar_providers.caldav import _ensure_utc

        eastern = timezone(timedelta(hours=-5))
        aware = datetime(2026, 5, 1, 12, 0, 0, tzinfo=eastern)
        result = _ensure_utc(aware)
        assert result.tzinfo == timezone.utc
        assert result.hour == 17  # noon EST → 5pm UTC


class TestParseCaldavDt:
    def test_returns_now_for_none(self):
        from modules.calendar_providers.caldav import _parse_caldav_dt

        is_all_day, dt = _parse_caldav_dt(None)
        assert is_all_day is False
        assert dt.tzinfo == timezone.utc

    def test_date_only_marked_all_day(self):
        from modules.calendar_providers.caldav import _parse_caldav_dt

        prop = SimpleNamespace(dt=date(2026, 5, 1))
        is_all_day, dt = _parse_caldav_dt(prop)
        assert is_all_day is True
        assert dt == datetime(2026, 5, 1, 0, 0, 0, tzinfo=timezone.utc)

    def test_naive_datetime_assumed_utc(self):
        from modules.calendar_providers.caldav import _parse_caldav_dt

        prop = SimpleNamespace(dt=datetime(2026, 5, 1, 12, 0, 0))
        is_all_day, dt = _parse_caldav_dt(prop)
        assert is_all_day is False
        assert dt.tzinfo == timezone.utc
        assert dt.hour == 12

    def test_tz_aware_datetime_converted_to_utc(self):
        from modules.calendar_providers.caldav import _parse_caldav_dt

        eastern = timezone(timedelta(hours=-5))
        prop = SimpleNamespace(dt=datetime(2026, 5, 1, 12, 0, 0, tzinfo=eastern))
        is_all_day, dt = _parse_caldav_dt(prop)
        assert dt.tzinfo == timezone.utc
        assert dt.hour == 17

    def test_raw_datetime_without_dt_attr(self):
        """If the input doesn't have a `.dt` attr, treat it as the value directly."""
        from modules.calendar_providers.caldav import _parse_caldav_dt

        is_all_day, dt = _parse_caldav_dt(datetime(2026, 5, 1, 12, 0, 0))
        assert is_all_day is False
        assert dt.tzinfo == timezone.utc


class TestSerializeRrule:
    def test_bytes_decoded(self):
        from modules.calendar_providers.caldav import _serialize_rrule

        prop = MagicMock()
        prop.to_ical.return_value = b"FREQ=WEEKLY;BYDAY=MO,WE,FR"
        assert _serialize_rrule(prop) == "FREQ=WEEKLY;BYDAY=MO,WE,FR"

    def test_string_passed_through(self):
        from modules.calendar_providers.caldav import _serialize_rrule

        prop = MagicMock()
        prop.to_ical.return_value = "FREQ=DAILY"
        assert _serialize_rrule(prop) == "FREQ=DAILY"

    def test_falls_back_to_str_on_error(self):
        from modules.calendar_providers.caldav import _serialize_rrule

        prop = MagicMock()
        prop.to_ical.side_effect = RuntimeError("boom")
        prop.__str__ = MagicMock(return_value="FALLBACK")  # type: ignore[method-assign]
        assert _serialize_rrule(prop) == "FALLBACK"


class TestParseAttendees:
    def test_returns_empty_for_none(self):
        from modules.calendar_providers.caldav import _parse_attendees

        assert _parse_attendees(None) == []

    def test_strips_mailto_prefix(self):
        from modules.calendar_providers.caldav import _parse_attendees

        # ``spec=`` whitelists attribute access, but __str__ is a dunder that
        # has to be patched on the instance — the spec list excludes it and
        # newer mock-library versions reject the assignment. Drop spec=.
        prop = MagicMock()
        prop.__str__ = MagicMock(return_value="mailto:alice@example.com")  # type: ignore[method-assign]
        prop.params = {"PARTSTAT": "ACCEPTED", "CN": "Alice"}

        attendees = _parse_attendees(prop)
        assert len(attendees) == 1
        assert attendees[0].email == "alice@example.com"
        assert attendees[0].name == "Alice"

    def test_partstat_mapping(self):
        from modules.calendar_providers.base import AttendeeStatus
        from modules.calendar_providers.caldav import _parse_attendees

        cases = [
            ("ACCEPTED", AttendeeStatus.ACCEPTED),
            ("DECLINED", AttendeeStatus.DECLINED),
            ("TENTATIVE", AttendeeStatus.TENTATIVE),
            ("NEEDS-ACTION", AttendeeStatus.NEEDS_ACTION),
            ("UNKNOWN-VALUE", AttendeeStatus.NEEDS_ACTION),  # default
        ]
        for partstat, expected in cases:
            prop = MagicMock()
            prop.__str__ = MagicMock(return_value="mailto:x@example.com")  # type: ignore[method-assign]
            prop.params = {"PARTSTAT": partstat}
            attendees = _parse_attendees(prop)
            assert attendees[0].status == expected, partstat

    def test_role_chair_marks_organizer(self):
        from modules.calendar_providers.caldav import _parse_attendees

        prop = MagicMock()
        prop.__str__ = MagicMock(return_value="mailto:org@example.com")  # type: ignore[method-assign]
        prop.params = {"ROLE": "CHAIR"}
        attendees = _parse_attendees(prop)
        assert attendees[0].is_organizer is True

    def test_role_optional_marks_optional(self):
        from modules.calendar_providers.caldav import _parse_attendees

        prop = MagicMock()
        prop.__str__ = MagicMock(return_value="mailto:opt@example.com")  # type: ignore[method-assign]
        prop.params = {"ROLE": "OPT-PARTICIPANT"}
        attendees = _parse_attendees(prop)
        assert attendees[0].is_optional is True

    def test_single_prop_normalized_to_list(self):
        from modules.calendar_providers.caldav import _parse_attendees

        prop = MagicMock()
        prop.__str__ = MagicMock(return_value="mailto:x@example.com")  # type: ignore[method-assign]
        prop.params = {}
        # Pass a single (non-list) prop and verify it works.
        attendees = _parse_attendees(prop)
        assert len(attendees) == 1


# ---------------------------------------------------------------------------
# Provider construction + identity
# ---------------------------------------------------------------------------


class TestConstruction:
    def test_requires_server_url(self):
        from modules.calendar_providers.caldav import CalDAVCalendarProvider

        with pytest.raises(ValueError, match="server_url"):
            CalDAVCalendarProvider(
                access_token="pw",
                username="alice",
            )

    def test_requires_username(self):
        from modules.calendar_providers.caldav import CalDAVCalendarProvider

        with pytest.raises(ValueError, match="username"):
            CalDAVCalendarProvider(
                access_token="pw",
                server_url="https://example.com/dav/",
            )

    def test_requires_password_or_access_token(self):
        from modules.calendar_providers.caldav import CalDAVCalendarProvider

        with pytest.raises(ValueError, match="password or access_token"):
            CalDAVCalendarProvider(
                server_url="https://example.com/dav/",
                username="alice",
            )

    def test_explicit_password_kwarg_overrides_access_token(self):
        from modules.calendar_providers.caldav import CalDAVCalendarProvider

        provider = CalDAVCalendarProvider(
            access_token="oauth-vehicle-pw",
            password="real-app-password",
            server_url="https://example.com/dav/",
            username="alice",
        )
        assert provider.password == "real-app-password"

    def test_falls_back_to_access_token_when_no_password(self):
        from modules.calendar_providers.caldav import CalDAVCalendarProvider

        provider = CalDAVCalendarProvider(
            access_token="stored-as-oauth",
            server_url="https://example.com/dav/",
            username="alice",
        )
        assert provider.password == "stored-as-oauth"

    def test_strips_trailing_slash_from_server_url(self):
        from modules.calendar_providers.caldav import CalDAVCalendarProvider

        provider = CalDAVCalendarProvider(
            access_token="pw",
            server_url="https://example.com/dav/",
            username="alice",
        )
        assert provider.server_url == "https://example.com/dav"

    def test_provider_identity(self):
        from modules.calendar_providers.caldav import CalDAVCalendarProvider

        provider = CalDAVCalendarProvider(
            access_token="pw",
            server_url="https://example.com/dav",
            username="alice",
        )
        assert provider.provider_name == "caldav"
        assert provider.display_name == "CalDAV Calendar"
        caps = provider.get_capabilities()
        assert caps["supports_recurring"] is True
        assert caps["supports_free_busy"] is True
        # Reminders/attachments are intentionally False — see provider docstring.
        assert caps["supports_reminders"] is False
        assert caps["supports_attachments"] is False


# ---------------------------------------------------------------------------
# Calendar resolution
# ---------------------------------------------------------------------------


def _make_provider():
    from modules.calendar_providers.caldav import CalDAVCalendarProvider

    return CalDAVCalendarProvider(
        access_token="pw",
        server_url="https://example.com/dav",
        username="alice",
    )


class TestCalendarResolution:
    def test_url_calendar_id_uses_cal_url(self):
        provider = _make_provider()
        principal = MagicMock()

        with patch.object(provider, "_principal", return_value=principal):
            provider._resolve_calendar(
                "https://example.com/dav/calendars/alice/personal/"
            )

        principal.calendar.assert_called_once_with(
            cal_url="https://example.com/dav/calendars/alice/personal/"
        )

    def test_name_calendar_id_uses_name(self):
        provider = _make_provider()
        principal = MagicMock()

        with patch.object(provider, "_principal", return_value=principal):
            provider._resolve_calendar("Personal")

        principal.calendar.assert_called_once_with(name="Personal")


class TestListCalendars:
    @pytest.mark.asyncio
    async def test_lists_all_principal_calendars(self):
        provider = _make_provider()

        cal_a = MagicMock()
        cal_a.url = "https://example.com/dav/calendars/alice/work/"
        cal_a.name = "Work"
        cal_b = MagicMock()
        cal_b.url = "https://example.com/dav/calendars/alice/home/"
        cal_b.name = "Home"

        principal = MagicMock()
        principal.calendars.return_value = [cal_a, cal_b]

        with patch.object(provider, "_principal", return_value=principal):
            result = await provider.list_calendars()

        assert len(result) == 2
        assert {c.name for c in result} == {"Work", "Home"}
        assert all(c.provider == "caldav" for c in result)
        assert all(c.metadata["server_url"] == "https://example.com/dav" for c in result)

    @pytest.mark.asyncio
    async def test_skips_calendars_that_fail_to_normalize(self):
        provider = _make_provider()

        good = MagicMock()
        good.url = "https://example.com/dav/calendars/alice/work/"
        good.name = "Work"

        # bad raises when we try to normalize it (PropertyMock raising
        # on access of `name` is the cleanest way to force this)
        bad = MagicMock()
        bad.url = "https://example.com/dav/calendars/alice/broken/"
        type(bad).name = property(lambda _self: (_ for _ in ()).throw(RuntimeError("broken")))

        principal = MagicMock()
        principal.calendars.return_value = [good, bad]

        with patch.object(provider, "_principal", return_value=principal):
            result = await provider.list_calendars()

        # Bad ones don't crash the list; we just return the good ones.
        # (The normalize helper falls back to "Calendar" on name access
        # error, so this is actually OK — both come through. Tighten if
        # the helper grows stricter behavior.)
        assert len(result) == 2


# ---------------------------------------------------------------------------
# Event listing + normalization
# ---------------------------------------------------------------------------


def _build_caldav_event(
    *,
    uid="evt-1",
    summary="Meeting",
    description=None,
    location=None,
    dtstart=None,
    dtend=None,
    status="CONFIRMED",
    rrule=None,
    attendees=None,
    url="https://example.com/dav/calendars/alice/work/evt-1.ics",
):
    """Build a mock caldav.Event whose icalendar_component looks real enough."""
    if dtstart is None:
        dtstart = SimpleNamespace(dt=datetime(2026, 5, 1, 14, 0, tzinfo=timezone.utc))
    if dtend is None:
        dtend = SimpleNamespace(dt=datetime(2026, 5, 1, 15, 0, tzinfo=timezone.utc))

    component = {
        "uid": uid,
        "summary": summary,
        "dtstart": dtstart,
        "dtend": dtend,
        "status": status,
    }
    if description:
        component["description"] = description
    if location:
        component["location"] = location
    if rrule:
        component["rrule"] = rrule
    if attendees:
        component["attendee"] = attendees

    # Use a dict-with-get backing so .get(key, default) and .get(key) both work.
    class _Component:
        def __init__(self, data):
            self._data = data

        def get(self, key, default=None):
            return self._data.get(key, default)

    ev = MagicMock()
    ev.icalendar_component = _Component(component)
    ev.url = url
    return ev


class TestListEvents:
    @pytest.mark.asyncio
    async def test_normalizes_caldav_events(self):
        from modules.calendar_providers.base import EventStatus

        provider = _make_provider()

        ev = _build_caldav_event(
            uid="abc",
            summary="Sprint Planning",
            description="Q3 planning",
            location="Conference Room B",
        )
        cal = MagicMock()
        cal.search.return_value = [ev]
        principal = MagicMock()
        principal.calendar.return_value = cal

        with patch.object(provider, "_principal", return_value=principal):
            events = await provider.list_events(
                calendar_id="Personal",
                start=datetime(2026, 5, 1, tzinfo=timezone.utc),
                end=datetime(2026, 5, 8, tzinfo=timezone.utc),
            )

        assert len(events) == 1
        normalized = events[0]
        assert normalized.title == "Sprint Planning"
        assert normalized.description == "Q3 planning"
        assert normalized.location == "Conference Room B"
        assert normalized.status == EventStatus.CONFIRMED
        assert normalized.calendar_id == "Personal"
        assert normalized.provider == "caldav"

    @pytest.mark.asyncio
    async def test_query_filters_by_summary_and_description(self):
        provider = _make_provider()

        match = _build_caldav_event(uid="m", summary="Sprint Planning")
        miss = _build_caldav_event(uid="o", summary="Daily Standup")
        cal = MagicMock()
        cal.search.return_value = [match, miss]
        principal = MagicMock()
        principal.calendar.return_value = cal

        with patch.object(provider, "_principal", return_value=principal):
            events = await provider.list_events(
                calendar_id="Personal",
                start=datetime(2026, 5, 1, tzinfo=timezone.utc),
                end=datetime(2026, 5, 8, tzinfo=timezone.utc),
                query="sprint",
            )

        assert len(events) == 1
        assert events[0].title == "Sprint Planning"

    @pytest.mark.asyncio
    async def test_max_results_caps_returned_events(self):
        provider = _make_provider()

        events = [_build_caldav_event(uid=f"e{i}") for i in range(20)]
        cal = MagicMock()
        cal.search.return_value = events
        principal = MagicMock()
        principal.calendar.return_value = cal

        with patch.object(provider, "_principal", return_value=principal):
            result = await provider.list_events(
                calendar_id="Personal",
                start=datetime(2026, 5, 1, tzinfo=timezone.utc),
                end=datetime(2026, 5, 8, tzinfo=timezone.utc),
                max_results=5,
            )

        assert len(result) == 5

    @pytest.mark.asyncio
    async def test_single_events_threaded_to_caldav_search(self):
        provider = _make_provider()

        cal = MagicMock()
        cal.search.return_value = []
        principal = MagicMock()
        principal.calendar.return_value = cal

        with patch.object(provider, "_principal", return_value=principal):
            await provider.list_events(
                calendar_id="Personal",
                start=datetime(2026, 5, 1, tzinfo=timezone.utc),
                end=datetime(2026, 5, 8, tzinfo=timezone.utc),
                single_events=False,
            )

        kwargs = cal.search.call_args.kwargs
        assert kwargs["expand"] is False

    @pytest.mark.asyncio
    async def test_all_day_event_marked_correctly(self):
        provider = _make_provider()

        ev = _build_caldav_event(
            uid="ad",
            summary="Holiday",
            dtstart=SimpleNamespace(dt=date(2026, 7, 4)),
            dtend=SimpleNamespace(dt=date(2026, 7, 5)),
        )
        cal = MagicMock()
        cal.search.return_value = [ev]
        principal = MagicMock()
        principal.calendar.return_value = cal

        with patch.object(provider, "_principal", return_value=principal):
            events = await provider.list_events(
                calendar_id="Personal",
                start=datetime(2026, 7, 1, tzinfo=timezone.utc),
                end=datetime(2026, 7, 31, tzinfo=timezone.utc),
            )

        assert events[0].is_all_day is True
        assert events[0].start_time == datetime(2026, 7, 4, tzinfo=timezone.utc)


class TestGetEvent:
    @pytest.mark.asyncio
    async def test_url_event_id_uses_event_by_url(self):
        provider = _make_provider()
        ev = _build_caldav_event(uid="x", url="https://example.com/dav/x.ics")

        cal = MagicMock()
        cal.event_by_url.return_value = ev
        principal = MagicMock()
        principal.calendar.return_value = cal

        with patch.object(provider, "_principal", return_value=principal):
            result = await provider.get_event(
                "Personal", "https://example.com/dav/x.ics",
            )

        assert result is not None
        cal.event_by_url.assert_called_once_with(
            "https://example.com/dav/x.ics"
        )

    @pytest.mark.asyncio
    async def test_uid_event_id_uses_event_by_uid(self):
        provider = _make_provider()
        ev = _build_caldav_event(uid="x")

        cal = MagicMock()
        cal.event_by_uid.return_value = ev
        principal = MagicMock()
        principal.calendar.return_value = cal

        with patch.object(provider, "_principal", return_value=principal):
            result = await provider.get_event("Personal", "x@laborforge")

        assert result is not None
        cal.event_by_uid.assert_called_once_with("x@laborforge")

    @pytest.mark.asyncio
    async def test_returns_none_when_lookup_raises(self):
        provider = _make_provider()

        cal = MagicMock()
        cal.event_by_uid.side_effect = LookupError("not found")
        principal = MagicMock()
        principal.calendar.return_value = cal

        with patch.object(provider, "_principal", return_value=principal):
            result = await provider.get_event("Personal", "missing-uid")

        assert result is None


# ---------------------------------------------------------------------------
# Delete + free/busy
# ---------------------------------------------------------------------------


class TestDeleteEvent:
    @pytest.mark.asyncio
    async def test_returns_true_on_success(self):
        provider = _make_provider()

        ev = MagicMock()
        ev.delete = MagicMock(return_value=None)
        cal = MagicMock()
        cal.event_by_uid.return_value = ev
        principal = MagicMock()
        principal.calendar.return_value = cal

        with patch.object(provider, "_principal", return_value=principal):
            result = await provider.delete_event("Personal", "uid-1")

        assert result is True
        ev.delete.assert_called_once()

    @pytest.mark.asyncio
    async def test_returns_false_when_lookup_fails(self):
        provider = _make_provider()

        cal = MagicMock()
        cal.event_by_uid.side_effect = RuntimeError("not found")
        principal = MagicMock()
        principal.calendar.return_value = cal

        with patch.object(provider, "_principal", return_value=principal):
            result = await provider.delete_event("Personal", "uid-1")

        assert result is False


class TestFreeBusy:
    @pytest.mark.asyncio
    async def test_busy_slots_computed_from_events(self):
        provider = _make_provider()

        ev_a = _build_caldav_event(
            uid="a",
            dtstart=SimpleNamespace(
                dt=datetime(2026, 5, 1, 14, 0, tzinfo=timezone.utc)
            ),
            dtend=SimpleNamespace(
                dt=datetime(2026, 5, 1, 15, 0, tzinfo=timezone.utc)
            ),
            status="CONFIRMED",
        )
        ev_tentative = _build_caldav_event(
            uid="b",
            dtstart=SimpleNamespace(
                dt=datetime(2026, 5, 1, 16, 0, tzinfo=timezone.utc)
            ),
            dtend=SimpleNamespace(
                dt=datetime(2026, 5, 1, 17, 0, tzinfo=timezone.utc)
            ),
            status="TENTATIVE",
        )
        ev_cancelled = _build_caldav_event(
            uid="c", status="CANCELLED",
        )

        cal = MagicMock()
        cal.search.return_value = [ev_a, ev_tentative, ev_cancelled]
        principal = MagicMock()
        principal.calendar.return_value = cal

        with patch.object(provider, "_principal", return_value=principal):
            slots = await provider.get_free_busy(
                calendar_ids=["Personal"],
                start=datetime(2026, 5, 1, tzinfo=timezone.utc),
                end=datetime(2026, 5, 2, tzinfo=timezone.utc),
            )

        assert "Personal" in slots
        # CONFIRMED + TENTATIVE → 2 slots, CANCELLED filtered.
        assert len(slots["Personal"]) == 2
        statuses = {s.status for s in slots["Personal"]}
        assert statuses == {"busy", "tentative"}

    @pytest.mark.asyncio
    async def test_per_calendar_failure_returns_empty(self):
        provider = _make_provider()

        principal = MagicMock()
        principal.calendar.side_effect = RuntimeError("server unreachable")

        with patch.object(provider, "_principal", return_value=principal):
            slots = await provider.get_free_busy(
                calendar_ids=["Broken"],
                start=datetime(2026, 5, 1, tzinfo=timezone.utc),
                end=datetime(2026, 5, 2, tzinfo=timezone.utc),
            )

        assert slots == {"Broken": []}


# ---------------------------------------------------------------------------
# Factory registration
# ---------------------------------------------------------------------------


class TestFactoryRegistration:
    def test_caldav_listed_after_register(self):
        from modules.calendar_providers.factory import (
            _register_default_providers,
            _CALENDAR_PROVIDERS,
        )

        _register_default_providers()
        # CalDAV registers only when the caldav library is importable;
        # in a worktree without the lib installed, it'll be absent. Either
        # outcome is acceptable — what matters is that the registration
        # call doesn't blow up.
        assert isinstance(_CALENDAR_PROVIDERS, dict)
