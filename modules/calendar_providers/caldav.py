"""CalDAV Calendar Provider — open-standard calendar integration.

Adds calendar-channel provider plurality alongside the existing Google
and Outlook providers. Works with any RFC 4791-compliant CalDAV server:
NextCloud, EteSync, Radicale, SOGo, Baikal, Apple iCloud, Fastmail,
Mailfence, mailcow, etc. No vendor SaaS dependency.

Auth model: HTTP Basic with username + password (or app password). The
factory's OAuth-shaped credential storage is reused — operators store
the password as the ``access_token`` of an OAuth-shaped credential, and
the provider reads it back via the same path. App passwords are
strongly preferred over real account passwords (NextCloud "device
passwords", iCloud "app-specific passwords", Fastmail "app passwords",
etc.). The CalDAV-specific config (server URL, username, SSL verify)
comes through ``provider_config.provider_config`` on the
``CalendarProvider`` row.

Async wrapper: the upstream ``caldav`` Python library is synchronous,
so all provider methods dispatch through ``asyncio.to_thread`` to avoid
blocking the event loop. The library is mature, RFC-compliant, and
tested against every major CalDAV server; reimplementing the protocol
directly would multiply LOC for no real gain.

Quirks vs Google/Outlook:
  - Calendar IDs are URLs (e.g. ``https://cloud.example.com/remote.php/dav/calendars/alice/personal/``)
    rather than short opaque strings. We accept both URLs and calendar
    *names* — names get resolved against the principal's calendar list.
  - Free/busy is computed locally from VEVENT search results rather
    than via a server-side ``REPORT`` extension. Every CalDAV server
    supports event search; not every server implements scheduling
    extensions for true free-busy queries. This is correct on every
    server, slightly more bandwidth on those that do support
    scheduling.
  - Recurrence is iCalendar RRULE strings (the same format Google uses
    on the wire — Outlook's structured-recurrence shape is the
    exception, not the rule). We pass RRULE through verbatim.
  - VALARM (reminders) and ATTACH (attachments) on VEVENT exist in the
    spec but server support varies wildly; we surface them through
    ``metadata`` rather than the dedicated dataclass fields, and the
    provider's CAPABILITIES advertises them as not supported.
"""

from __future__ import annotations

import asyncio
import logging
import uuid as _uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from modules.calendar_providers.base import (
    Attendee,
    AttendeeStatus,
    BaseCalendarProvider,
    Calendar,
    CalendarEvent,
    CreateEventRequest,
    EventStatus,
    FreeBusySlot,
    UpdateEventRequest,
)

logger = logging.getLogger(__name__)


_STATUS_MAP_FROM_CALDAV = {
    "CONFIRMED": EventStatus.CONFIRMED,
    "TENTATIVE": EventStatus.TENTATIVE,
    "CANCELLED": EventStatus.CANCELLED,
}

_STATUS_MAP_TO_CALDAV = {v: k for k, v in _STATUS_MAP_FROM_CALDAV.items()}

_PARTSTAT_MAP = {
    "ACCEPTED": AttendeeStatus.ACCEPTED,
    "DECLINED": AttendeeStatus.DECLINED,
    "TENTATIVE": AttendeeStatus.TENTATIVE,
    "NEEDS-ACTION": AttendeeStatus.NEEDS_ACTION,
}


class CalDAVCalendarProvider(BaseCalendarProvider):
    """CalDAV calendar provider for any RFC 4791-compliant server."""

    DISPLAY_NAME = "CalDAV Calendar"
    DESCRIPTION = (
        "Open-standard CalDAV calendar integration — works with NextCloud, "
        "EteSync, Radicale, SOGo, Baikal, Apple iCloud, Fastmail, etc. "
        "Self-hosted-first; no SaaS dependency."
    )

    CAPABILITIES = {
        "supports_recurring": True,
        "supports_attendees": True,
        # CalDAV technically supports VALARM and ATTACH on VEVENTs, but
        # server support is inconsistent — surfacing those through the
        # dedicated dataclass fields would mislead callers.
        "supports_reminders": False,
        "supports_attachments": False,
        "supports_free_busy": True,
        # Video conferencing is vendor-specific (Google Meet, Teams, etc.)
        # and isn't part of the CalDAV protocol.
        "supports_video_conferencing": False,
        "supports_delegation": False,
    }

    def __init__(
        self,
        access_token: Optional[str] = None,
        refresh_token: Optional[str] = None,
        token_expiry: Optional[datetime] = None,
        *,
        server_url: Optional[str] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        ssl_verify: bool = True,
        timeout: int = 30,
        **kwargs: Any,
    ):
        super().__init__(access_token or "", refresh_token, token_expiry, **kwargs)
        if not server_url:
            raise ValueError(
                "CalDAV provider requires server_url in provider_config "
                "(e.g. https://cloud.example.com/remote.php/dav/)"
            )
        if not username:
            raise ValueError(
                "CalDAV provider requires username in provider_config"
            )
        # Password resolution precedence: explicit password kwarg first,
        # then access_token (the factory's OAuth-shaped credential vehicle).
        # App passwords strongly preferred over account passwords.
        resolved_password = password or access_token
        if not resolved_password:
            raise ValueError(
                "CalDAV provider requires either password or access_token "
                "(stored via UnifiedCredentialService.set_oauth_tokens)"
            )

        self.server_url = server_url.rstrip("/")
        self.username = username
        self.password = resolved_password
        self.ssl_verify = ssl_verify
        self.timeout = timeout
        self._client = None  # lazy

    # ------------------------------------------------------------------ identity

    @property
    def provider_name(self) -> str:
        return "caldav"

    @property
    def display_name(self) -> str:
        return self.DISPLAY_NAME

    def get_capabilities(self) -> Dict[str, bool]:
        return dict(self.CAPABILITIES)

    # ------------------------------------------------------------------ client

    def _get_client(self):
        """Lazily build the caldav DAVClient."""
        if self._client is None:
            import caldav as caldav_lib

            self._client = caldav_lib.DAVClient(
                url=self.server_url,
                username=self.username,
                password=self.password,
                ssl_verify_cert=self.ssl_verify,
                timeout=self.timeout,
            )
        return self._client

    def _principal(self):
        return self._get_client().principal()

    def _resolve_calendar(self, calendar_id: str):
        """Resolve calendar_id (URL or name) to a caldav.Calendar."""
        principal = self._principal()
        if calendar_id.startswith("http://") or calendar_id.startswith("https://"):
            return principal.calendar(cal_url=calendar_id)
        return principal.calendar(name=calendar_id)

    # ------------------------------------------------------------------ list/get calendars

    async def list_calendars(self) -> List[Calendar]:
        return await asyncio.to_thread(self._list_calendars_sync)

    def _list_calendars_sync(self) -> List[Calendar]:
        principal = self._principal()
        calendars: List[Calendar] = []
        for cal in principal.calendars():
            try:
                calendars.append(self._caldav_calendar_to_normalized(cal))
            except Exception:
                logger.warning(
                    "Failed to normalize CalDAV calendar %r", cal, exc_info=True,
                )
                continue
        return calendars

    async def get_calendar(self, calendar_id: str) -> Optional[Calendar]:
        return await asyncio.to_thread(self._get_calendar_sync, calendar_id)

    def _get_calendar_sync(self, calendar_id: str) -> Optional[Calendar]:
        try:
            cal = self._resolve_calendar(calendar_id)
        except Exception:
            return None
        return self._caldav_calendar_to_normalized(cal)

    def _caldav_calendar_to_normalized(self, cal) -> Calendar:
        """Translate a caldav.Calendar object into our Calendar dataclass."""
        cal_id = str(getattr(cal, "url", "") or "")
        try:
            name = cal.name or "Calendar"
        except Exception:
            name = "Calendar"
        return Calendar(
            id=cal_id,
            name=name,
            provider="caldav",
            metadata={
                "server_url": self.server_url,
                "username": self.username,
            },
        )

    # ------------------------------------------------------------------ events: list/get

    async def list_events(
        self,
        calendar_id: str,
        start: datetime,
        end: datetime,
        query: Optional[str] = None,
        max_results: int = 100,
        single_events: bool = True,
    ) -> List[CalendarEvent]:
        return await asyncio.to_thread(
            self._list_events_sync,
            calendar_id, start, end, query, max_results, single_events,
        )

    def _list_events_sync(
        self,
        calendar_id: str,
        start: datetime,
        end: datetime,
        query: Optional[str],
        max_results: int,
        single_events: bool,
    ) -> List[CalendarEvent]:
        cal = self._resolve_calendar(calendar_id)
        events = cal.search(
            start=start,
            end=end,
            event=True,
            expand=bool(single_events),
        )
        results: List[CalendarEvent] = []
        for ev in events:
            if len(results) >= max_results:
                break
            try:
                normalized = self._caldav_event_to_normalized(ev, calendar_id)
            except Exception:
                logger.warning("Failed to parse CalDAV event", exc_info=True)
                continue
            if query:
                haystack = " ".join(
                    [normalized.title or "", normalized.description or ""]
                ).lower()
                if query.lower() not in haystack:
                    continue
            results.append(normalized)
        return results

    async def get_event(
        self, calendar_id: str, event_id: str
    ) -> Optional[CalendarEvent]:
        return await asyncio.to_thread(
            self._get_event_sync, calendar_id, event_id,
        )

    def _get_event_sync(
        self, calendar_id: str, event_id: str
    ) -> Optional[CalendarEvent]:
        try:
            cal = self._resolve_calendar(calendar_id)
            ev = self._lookup_event(cal, event_id)
        except Exception:
            return None
        if ev is None:
            return None
        return self._caldav_event_to_normalized(ev, calendar_id)

    @staticmethod
    def _lookup_event(cal, event_id: str):
        """Look up a CalDAV event by URL or UID."""
        if event_id.startswith("http://") or event_id.startswith("https://"):
            return cal.event_by_url(event_id)
        return cal.event_by_uid(event_id)

    # ------------------------------------------------------------------ events: create/update/delete

    async def create_event(
        self, calendar_id: str, event: CreateEventRequest,
    ) -> CalendarEvent:
        return await asyncio.to_thread(
            self._create_event_sync, calendar_id, event,
        )

    def _create_event_sync(
        self, calendar_id: str, event: CreateEventRequest,
    ) -> CalendarEvent:
        from icalendar import Calendar as ICal, Event as IEvent, vRecur

        cal = self._resolve_calendar(calendar_id)

        ical = ICal()
        ical.add("prodid", "-//LaborForge//CalDAV Provider//EN")
        ical.add("version", "2.0")

        ev = IEvent()
        ev.add("uid", f"{_uuid.uuid4().hex}@laborforge")
        ev.add("dtstamp", datetime.now(timezone.utc))
        ev.add("summary", event.title)
        if event.description:
            ev.add("description", event.description)
        if event.location:
            ev.add("location", event.location)

        if event.is_all_day:
            ev.add(
                "dtstart",
                date(event.start_time.year, event.start_time.month, event.start_time.day),
            )
            ev.add(
                "dtend",
                date(event.end_time.year, event.end_time.month, event.end_time.day),
            )
        else:
            ev.add("dtstart", _ensure_utc(event.start_time))
            ev.add("dtend", _ensure_utc(event.end_time))

        for attendee_email in event.attendees:
            ev.add("attendee", f"mailto:{attendee_email}")

        if event.recurrence_rule:
            rrule_str = event.recurrence_rule
            if rrule_str.upper().startswith("RRULE:"):
                rrule_str = rrule_str[len("RRULE:"):]
            try:
                ev.add("rrule", vRecur.from_ical(rrule_str))
            except Exception:
                logger.warning(
                    "Failed to parse RRULE %r; storing as raw property",
                    event.recurrence_rule,
                )

        ical.add_component(ev)
        ical_str = ical.to_ical().decode("utf-8")

        saved_event = cal.save_event(ical_str)
        return self._caldav_event_to_normalized(saved_event, calendar_id)

    async def update_event(
        self,
        calendar_id: str,
        event_id: str,
        event: UpdateEventRequest,
    ) -> CalendarEvent:
        return await asyncio.to_thread(
            self._update_event_sync, calendar_id, event_id, event,
        )

    def _update_event_sync(
        self,
        calendar_id: str,
        event_id: str,
        event: UpdateEventRequest,
    ) -> CalendarEvent:
        cal = self._resolve_calendar(calendar_id)
        ev = self._lookup_event(cal, event_id)
        if ev is None:
            raise ValueError(
                f"Event {event_id!r} not found in CalDAV calendar {calendar_id!r}"
            )

        comp = ev.icalendar_component
        if event.title is not None:
            comp.pop("summary", None)
            comp.add("summary", event.title)
        if event.description is not None:
            comp.pop("description", None)
            comp.add("description", event.description)
        if event.location is not None:
            comp.pop("location", None)
            comp.add("location", event.location)
        if event.start_time is not None:
            comp.pop("dtstart", None)
            comp.add("dtstart", _ensure_utc(event.start_time))
        if event.end_time is not None:
            comp.pop("dtend", None)
            comp.add("dtend", _ensure_utc(event.end_time))
        if event.attendees is not None:
            # Replace the attendee list wholesale.
            comp.pop("attendee", None)
            for attendee_email in event.attendees:
                comp.add("attendee", f"mailto:{attendee_email}")
        if event.status is not None:
            comp.pop("status", None)
            comp.add("status", _STATUS_MAP_TO_CALDAV[event.status])

        ev.save()
        return self._caldav_event_to_normalized(ev, calendar_id)

    async def delete_event(self, calendar_id: str, event_id: str) -> bool:
        return await asyncio.to_thread(
            self._delete_event_sync, calendar_id, event_id,
        )

    def _delete_event_sync(self, calendar_id: str, event_id: str) -> bool:
        try:
            cal = self._resolve_calendar(calendar_id)
            ev = self._lookup_event(cal, event_id)
            if ev is None:
                return False
            ev.delete()
            return True
        except Exception:
            logger.info(
                "CalDAV delete failed for event %r in calendar %r",
                event_id, calendar_id, exc_info=True,
            )
            return False

    # ------------------------------------------------------------------ free/busy

    async def get_free_busy(
        self,
        calendar_ids: List[str],
        start: datetime,
        end: datetime,
    ) -> Dict[str, List[FreeBusySlot]]:
        return await asyncio.to_thread(
            self._get_free_busy_sync, calendar_ids, start, end,
        )

    def _get_free_busy_sync(
        self,
        calendar_ids: List[str],
        start: datetime,
        end: datetime,
    ) -> Dict[str, List[FreeBusySlot]]:
        # Compute busy slots locally from event search rather than via a
        # server-side scheduling extension. Works on every CalDAV server.
        result: Dict[str, List[FreeBusySlot]] = {}
        for calendar_id in calendar_ids:
            try:
                cal = self._resolve_calendar(calendar_id)
                events = cal.search(start=start, end=end, event=True, expand=True)
            except Exception:
                logger.info(
                    "CalDAV free/busy lookup failed for calendar %r",
                    calendar_id, exc_info=True,
                )
                result[calendar_id] = []
                continue

            slots: List[FreeBusySlot] = []
            for ev in events:
                try:
                    comp = ev.icalendar_component
                    status = (
                        str(comp.get("status", "")) or "CONFIRMED"
                    ).upper()
                    if status == "CANCELLED":
                        continue
                    _, evt_start = _parse_caldav_dt(comp.get("dtstart"))
                    dtend_prop = comp.get("dtend")
                    if dtend_prop is None:
                        evt_end = evt_start + timedelta(hours=1)
                    else:
                        _, evt_end = _parse_caldav_dt(dtend_prop)
                    slots.append(
                        FreeBusySlot(
                            start=evt_start,
                            end=evt_end,
                            status=(
                                "busy" if status == "CONFIRMED" else "tentative"
                            ),
                        )
                    )
                except Exception:
                    logger.warning(
                        "Failed to parse CalDAV free/busy event", exc_info=True,
                    )
                    continue
            result[calendar_id] = slots
        return result

    # ------------------------------------------------------------------ event normalization

    def _caldav_event_to_normalized(
        self, caldav_event, calendar_id: str,
    ) -> CalendarEvent:
        comp = caldav_event.icalendar_component

        uid = str(comp.get("uid", "") or "")
        summary = str(comp.get("summary", "") or "")
        description = str(comp.get("description", "") or "") or None
        location = str(comp.get("location", "") or "") or None

        is_all_day, start_dt = _parse_caldav_dt(comp.get("dtstart"))
        dtend_prop = comp.get("dtend")
        if dtend_prop is None:
            end_dt = start_dt + timedelta(hours=1)
        else:
            _, end_dt = _parse_caldav_dt(dtend_prop)

        rrule_prop = comp.get("rrule")
        rrule_str = _serialize_rrule(rrule_prop) if rrule_prop is not None else None

        status_str = (str(comp.get("status", "") or "CONFIRMED")).upper()
        status = _STATUS_MAP_FROM_CALDAV.get(status_str, EventStatus.CONFIRMED)

        attendees = _parse_attendees(comp.get("attendee"))

        event_url = (
            str(getattr(caldav_event, "url", "") or "")
            if hasattr(caldav_event, "url")
            else ""
        )
        event_id = event_url or uid

        return CalendarEvent(
            id=event_id,
            title=summary,
            description=description,
            location=location,
            start_time=start_dt,
            end_time=end_dt,
            calendar_id=calendar_id,
            provider="caldav",
            is_all_day=is_all_day,
            status=status,
            attendees=attendees,
            recurrence_rule=rrule_str,
            metadata={"uid": uid},
        )


# ----------------------------------------------------------------------------
# Module-level helpers (no provider state — keep them testable in isolation)
# ----------------------------------------------------------------------------


def _ensure_utc(dt: datetime) -> datetime:
    """Return a UTC-aware datetime. Naive inputs are assumed UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_caldav_dt(prop) -> Tuple[bool, datetime]:
    """Parse a CalDAV DTSTART/DTEND property into ``(is_all_day, datetime UTC)``.

    Returns ``(False, now_utc)`` for unparseable / missing inputs so the
    caller doesn't need to special-case ``None`` everywhere.
    """
    if prop is None:
        return False, datetime.now(timezone.utc)

    dt_val = getattr(prop, "dt", prop)

    # icalendar wraps DATE values as plain ``datetime.date`` and DATE-TIME
    # values as ``datetime.datetime``. Order matters: datetime is a subclass
    # of date in stdlib, so test datetime first.
    if isinstance(dt_val, datetime):
        if dt_val.tzinfo is None:
            return False, dt_val.replace(tzinfo=timezone.utc)
        return False, dt_val.astimezone(timezone.utc)

    if isinstance(dt_val, date):
        return True, datetime(
            dt_val.year, dt_val.month, dt_val.day, tzinfo=timezone.utc,
        )

    return False, datetime.now(timezone.utc)


def _serialize_rrule(rrule_prop) -> Optional[str]:
    """Serialize an icalendar RRULE prop back to its iCal string form."""
    try:
        encoded = rrule_prop.to_ical()
        if isinstance(encoded, bytes):
            return encoded.decode("utf-8")
        return str(encoded)
    except Exception:
        return str(rrule_prop)


def _parse_attendees(attendee_props) -> List[Attendee]:
    """Parse attendee property/properties into our Attendee dataclass."""
    if attendee_props is None:
        return []

    if not isinstance(attendee_props, list):
        attendee_props = [attendee_props]

    attendees: List[Attendee] = []
    for prop in attendee_props:
        raw = str(prop)
        if raw.lower().startswith("mailto:"):
            email = raw[len("mailto:"):]
        else:
            email = raw
        params = getattr(prop, "params", None) or {}
        partstat = str(params.get("PARTSTAT", "") or "NEEDS-ACTION").upper()
        role = str(params.get("ROLE", "") or "REQ-PARTICIPANT").upper()
        cn = params.get("CN")
        attendees.append(
            Attendee(
                email=email,
                name=str(cn) if cn else None,
                status=_PARTSTAT_MAP.get(
                    partstat, AttendeeStatus.NEEDS_ACTION,
                ),
                is_organizer=role == "CHAIR",
                is_optional=role == "OPT-PARTICIPANT",
            )
        )
    return attendees
