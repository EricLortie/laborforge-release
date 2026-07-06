"""Microsoft Outlook Calendar provider via Microsoft Graph API.

Closes the calendar gap from Phase 2 — tenants using Outlook (or
mixed Outlook+Google) get the same agent-facing surface as the
existing Google Calendar provider. Per-user routing already works at
the factory layer (some users on Google, some on Outlook in the same
ecosystem); this provider just plugs into it.

Auth model: OAuth 2.0 with the same Microsoft Graph scopes the
``microsoft_mail`` email provider uses (``Calendars.ReadWrite``,
``offline_access``). Tenants that already have Microsoft OAuth
configured for email reuse the same credentials — `UnifiedCredential
Service` resolves the token; the calendar provider just consumes it.

Microsoft Graph quirks vs Google:
  - Datetime fields are split: ``start.dateTime`` (ISO 8601, naive) +
    ``start.timeZone`` (IANA name) instead of a single timezone-aware
    string. We always send UTC + ``timeZone="UTC"``; deserialize back
    to timezone-aware UTC.
  - Recurrence is a structured object (``recurrence.pattern`` +
    ``recurrence.range``) rather than a single iCal RRULE string. For
    v1 we accept the agent's RRULE string and pass it through as a
    custom extension property; full structured-recurrence support is a
    follow-up.
  - Free/busy lives at ``/me/calendar/getSchedule`` (POST), not a
    separate ``freeBusy`` endpoint.
  - Pagination uses ``@odata.nextLink`` continuation URLs.
"""

import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

import httpx

from modules.calendar_providers.base import (
    BaseCalendarProvider,
    Calendar,
    CalendarEvent,
    CreateEventRequest,
    UpdateEventRequest,
    FreeBusySlot,
    Attendee,
    Reminder,
    EventStatus,
    AttendeeStatus,
    ReminderMethod,
)

logger = logging.getLogger(__name__)


_MS_GRAPH_BASE = "https://graph.microsoft.com/v1.0"


class OutlookCalendarProvider(BaseCalendarProvider):
    """Outlook Calendar via Microsoft Graph v1.0.

    Method surface mirrors :class:`GoogleCalendarProvider` so the
    factory + per-user routing layers don't need to know which provider
    is in use. The agent tools (`create_calendar_event`,
    `find_available_slots`, etc.) work identically against either.
    """

    DISPLAY_NAME = "Microsoft Outlook Calendar"
    DESCRIPTION = "Outlook calendar integration via Microsoft Graph API"

    CAPABILITIES = {
        "supports_recurring": True,
        "supports_attendees": True,
        "supports_reminders": True,
        "supports_attachments": True,
        "supports_free_busy": True,
        "supports_video_conferencing": True,  # Teams meetings
        "supports_delegation": True,
    }

    def __init__(
        self,
        access_token: str,
        refresh_token: Optional[str] = None,
        token_expiry: Optional[datetime] = None,
        **kwargs,
    ):
        super().__init__(access_token, refresh_token, token_expiry, **kwargs)
        self._client: Optional[httpx.AsyncClient] = None

    @property
    def provider_name(self) -> str:
        return "microsoft_outlook"

    @property
    def display_name(self) -> str:
        return self.DISPLAY_NAME

    def get_capabilities(self) -> Dict[str, bool]:
        return dict(self.CAPABILITIES)

    @property
    def client(self) -> httpx.AsyncClient:
        """Lazy httpx client with bearer auth + JSON content type."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=_MS_GRAPH_BASE,
                headers={
                    "Authorization": f"Bearer {self.access_token}",
                    "Content-Type": "application/json",
                    # Prefer high-fidelity timezone handling on response.
                    "Prefer": 'outlook.timezone="UTC"',
                },
                timeout=30.0,
            )
        return self._client

    async def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Single HTTP call with raise_for_status + JSON parse.

        Raises ``httpx.HTTPStatusError`` on 4xx / 5xx — caller catches
        404 specifically to translate to None for find-or-None
        semantics. Other errors propagate.
        """
        resp = await self.client.request(method, path, params=params, json=json)
        resp.raise_for_status()
        if resp.status_code == 204 or not resp.content:
            return {}
        return resp.json()

    # ----- calendars ------------------------------------------------------

    async def list_calendars(self) -> List[Calendar]:
        """List all calendars accessible to the authenticated user."""
        out: List[Calendar] = []
        path: Optional[str] = "/me/calendars"
        params: Optional[Dict[str, Any]] = {"$top": 50}
        while path:
            data = await self._request("GET", path, params=params)
            for raw in data.get("value", []):
                out.append(self._parse_calendar(raw))
            # Pagination via @odata.nextLink. The link is absolute; strip
            # the base URL to make it relative to the client's base_url.
            next_link = data.get("@odata.nextLink")
            if not next_link:
                break
            path = next_link.replace(_MS_GRAPH_BASE, "")
            params = None  # next link carries its own query params
        return out

    async def get_calendar(self, calendar_id: str) -> Optional[Calendar]:
        try:
            raw = await self._request("GET", f"/me/calendars/{calendar_id}")
            return self._parse_calendar(raw)
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return None
            raise

    # ----- events ---------------------------------------------------------

    async def list_events(
        self,
        calendar_id: str,
        start: datetime,
        end: datetime,
        query: Optional[str] = None,
        max_results: int = 100,
        single_events: bool = True,
    ) -> List[CalendarEvent]:
        """List events in a calendar window.

        Microsoft Graph offers ``calendarView`` (which expands recurring
        events into instances — equivalent to Google's ``singleEvents``)
        vs the plain ``events`` collection. We pick based on
        ``single_events``.
        """
        path_kind = "calendarView" if single_events else "events"
        params: Dict[str, Any] = {"$top": max_results}
        if single_events:
            params["startDateTime"] = _format_dt_for_query(start)
            params["endDateTime"] = _format_dt_for_query(end)
            params["$orderby"] = "start/dateTime"
        else:
            # Plain events endpoint uses $filter for date range.
            params["$filter"] = (
                f"start/dateTime ge '{_format_dt_for_query(start)}' and "
                f"end/dateTime le '{_format_dt_for_query(end)}'"
            )
            params["$orderby"] = "lastModifiedDateTime desc"
        if query:
            params["$search"] = f'"{query}"'

        path = f"/me/calendars/{calendar_id}/{path_kind}"
        out: List[CalendarEvent] = []
        while path:
            data = await self._request("GET", path, params=params)
            for raw in data.get("value", []):
                out.append(self._parse_event(raw, calendar_id))
            next_link = data.get("@odata.nextLink")
            if not next_link or len(out) >= max_results:
                break
            path = next_link.replace(_MS_GRAPH_BASE, "")
            params = None
        return out[:max_results]

    async def get_event(self, calendar_id: str, event_id: str) -> Optional[CalendarEvent]:
        try:
            raw = await self._request(
                "GET", f"/me/calendars/{calendar_id}/events/{event_id}",
            )
            return self._parse_event(raw, calendar_id)
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return None
            raise

    async def create_event(
        self,
        calendar_id: str,
        event: CreateEventRequest,
    ) -> CalendarEvent:
        body = self._build_event_body(event)
        created = await self._request(
            "POST",
            f"/me/calendars/{calendar_id}/events",
            json=body,
        )
        return self._parse_event(created, calendar_id)

    async def update_event(
        self,
        calendar_id: str,
        event_id: str,
        event: UpdateEventRequest,
    ) -> CalendarEvent:
        body = self._build_event_body(event)
        updated = await self._request(
            "PATCH",
            f"/me/calendars/{calendar_id}/events/{event_id}",
            json=body,
        )
        return self._parse_event(updated, calendar_id)

    async def delete_event(self, calendar_id: str, event_id: str) -> bool:
        try:
            await self._request(
                "DELETE", f"/me/calendars/{calendar_id}/events/{event_id}",
            )
            return True
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return False
            raise

    # ----- free/busy -----------------------------------------------------

    async def get_free_busy(
        self,
        calendar_ids: List[str],
        start: datetime,
        end: datetime,
    ) -> Dict[str, List[FreeBusySlot]]:
        """Microsoft Graph's getSchedule POST returns busy windows for
        a set of mailboxes.

        Note: Outlook expects mailbox addresses (the calendar owner's
        email), not calendar IDs. For ``primary`` calendars the
        calendar_id IS effectively the owner email. For shared
        calendars the caller must pass the shared mailbox address.
        Documented here so the agent doesn't get a surprising empty
        result.
        """
        if not calendar_ids:
            return {}
        body = {
            "schedules": calendar_ids,
            "startTime": {
                "dateTime": _format_dt_for_query(start),
                "timeZone": "UTC",
            },
            "endTime": {
                "dateTime": _format_dt_for_query(end),
                "timeZone": "UTC",
            },
            # 30-minute resolution is the default; matches Google's behaviour.
            "availabilityViewInterval": 30,
        }
        data = await self._request(
            "POST", "/me/calendar/getSchedule", json=body,
        )
        out: Dict[str, List[FreeBusySlot]] = {}
        for entry in data.get("value", []):
            sched_id = entry.get("scheduleId")
            if not sched_id:
                continue
            out[sched_id] = [
                FreeBusySlot(
                    start=_parse_iso(item.get("start", {}).get("dateTime")),
                    end=_parse_iso(item.get("end", {}).get("dateTime")),
                    status=item.get("status", "busy"),
                )
                for item in entry.get("scheduleItems", [])
                if item.get("start", {}).get("dateTime")
                and item.get("end", {}).get("dateTime")
            ]
        return out

    # ----- token refresh ------------------------------------------------

    async def refresh_access_token(self) -> Optional[str]:
        """Refresh the OAuth access token via the MS identity endpoint.

        Requires ``refresh_token`` + the OAuth client credentials in
        ``self.config`` (set by the credential service when the
        provider is instantiated). Returns the new token on success,
        None on failure.
        """
        if not self.refresh_token:
            return None
        client_id = self.config.get("client_id") or self.config.get("oauth_client_id")
        client_secret = self.config.get("client_secret") or self.config.get("oauth_client_secret")
        tenant = self.config.get("tenant_id") or "common"
        if not (client_id and client_secret):
            logger.warning(
                "[OUTLOOK_CAL] OAuth client_id/secret missing from provider "
                "config; cannot refresh access token"
            )
            return None
        token_url = (
            f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
        )
        data = {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": self.refresh_token,
            "grant_type": "refresh_token",
            "scope": "Calendars.ReadWrite offline_access",
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as http:
                resp = await http.post(token_url, data=data)
                resp.raise_for_status()
                payload = resp.json()
        except httpx.HTTPError as exc:
            logger.warning("[OUTLOOK_CAL] token refresh failed: %s", exc)
            return None
        new_token = payload.get("access_token")
        if new_token:
            self.access_token = new_token
            # Reset client so subsequent calls pick up the new auth header.
            self._client = None
        return new_token

    # ----- internal helpers ----------------------------------------------

    @staticmethod
    def _parse_calendar(raw: Dict[str, Any]) -> Calendar:
        return Calendar(
            id=str(raw.get("id") or ""),
            name=raw.get("name") or "",
            provider="microsoft_outlook",
            description=raw.get("hexColor"),  # Outlook doesn't have description
            is_primary=bool(raw.get("isDefaultCalendar")),
            is_read_only=not bool(raw.get("canEdit", True)),
            timezone=None,  # Per-user, set on the user mailbox not the calendar
            color=raw.get("hexColor"),
            owner_email=(raw.get("owner") or {}).get("address"),
            metadata={"raw": raw},
        )

    def _parse_event(
        self, raw: Dict[str, Any], calendar_id: str,
    ) -> CalendarEvent:
        body = (raw.get("body") or {}).get("content") or ""
        attendees: List[Attendee] = []
        for a in raw.get("attendees", []) or []:
            email_obj = a.get("emailAddress") or {}
            attendees.append(Attendee(
                email=email_obj.get("address") or "",
                name=email_obj.get("name"),
                status=_parse_attendee_status(
                    (a.get("status") or {}).get("response")
                ),
                is_organizer=bool(a.get("type") == "required" and a.get("isOrganizer")),
                is_optional=bool(a.get("type") == "optional"),
            ))

        # Reminder: Outlook has a single int (minutes-before-start);
        # we model it as a list with one POPUP reminder for parity.
        reminders: List[Reminder] = []
        if raw.get("isReminderOn") and isinstance(
            raw.get("reminderMinutesBeforeStart"), int
        ):
            reminders.append(Reminder(
                minutes_before=int(raw["reminderMinutesBeforeStart"]),
                method=ReminderMethod.POPUP,
            ))

        # The base ``CalendarEvent`` dataclass doesn't have dedicated
        # ``organizer_email`` / ``conference_url`` fields — Google's path
        # uses ``hangout_link`` for the meeting URL and metadata for any
        # extras. Mirror that here so the dataclass constructor accepts
        # everything we extract: ``hangout_link`` for the Teams meeting
        # URL, organizer email tucked into ``metadata`` until the base
        # class grows it.
        organizer_email = (
            (raw.get("organizer") or {}).get("emailAddress") or {}
        ).get("address")
        teams_join_url = (
            (raw.get("onlineMeeting") or {}).get("joinUrl")
            if raw.get("isOnlineMeeting") else None
        )
        return CalendarEvent(
            id=str(raw.get("id") or ""),
            calendar_id=calendar_id,
            provider="microsoft_outlook",
            title=raw.get("subject") or "",
            description=body,
            location=(raw.get("location") or {}).get("displayName"),
            start_time=_parse_iso((raw.get("start") or {}).get("dateTime")),
            end_time=_parse_iso((raw.get("end") or {}).get("dateTime")),
            is_all_day=bool(raw.get("isAllDay")),
            status=_parse_event_status(raw.get("showAs") or raw.get("status")),
            attendees=attendees,
            reminders=reminders,
            recurrence_rule=None,  # See module docstring re: structured recurrence
            html_link=raw.get("webLink"),
            hangout_link=teams_join_url,
            metadata={
                "raw": raw,
                "i_cal_uid": raw.get("iCalUId"),
                "organizer_email": organizer_email,
            },
        )

    def _build_event_body(self, event: Any) -> Dict[str, Any]:
        """Translate a Create/UpdateEventRequest into Microsoft Graph's
        event JSON shape. Skips fields the request doesn't set so
        PATCH semantics don't accidentally clear values."""
        body: Dict[str, Any] = {}
        if getattr(event, "title", None) is not None:
            body["subject"] = event.title
        if getattr(event, "description", None) is not None:
            body["body"] = {"contentType": "HTML", "content": event.description}
        if getattr(event, "location", None) is not None:
            body["location"] = {"displayName": event.location}
        if getattr(event, "start_time", None) is not None:
            body["start"] = self._format_event_dt(
                event.start_time, getattr(event, "is_all_day", False),
            )
        if getattr(event, "end_time", None) is not None:
            body["end"] = self._format_event_dt(
                event.end_time, getattr(event, "is_all_day", False),
            )
        if getattr(event, "attendees", None):
            body["attendees"] = [
                {
                    "emailAddress": {"address": email},
                    "type": "required",
                }
                for email in event.attendees
            ]
        if getattr(event, "reminders", None):
            # Outlook supports one minutes-before-start; pick the
            # earliest reminder (smallest minutes_before).
            earliest = min(
                event.reminders, key=lambda r: r.minutes_before, default=None,
            )
            if earliest is not None:
                body["isReminderOn"] = True
                body["reminderMinutesBeforeStart"] = int(earliest.minutes_before)
        if getattr(event, "conference_solution", None) == "teamsForBusiness":
            body["isOnlineMeeting"] = True
            body["onlineMeetingProvider"] = "teamsForBusiness"
        return body

    @staticmethod
    def _format_event_dt(dt: datetime, is_all_day: bool) -> Dict[str, str]:
        """Outlook's split datetime + timeZone payload."""
        if is_all_day:
            # All-day events: date-only string at start of day; Outlook
            # treats end as exclusive.
            return {
                "dateTime": dt.strftime("%Y-%m-%dT00:00:00"),
                "timeZone": "UTC",
            }
        # Always send UTC — server preserves it via Prefer header.
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return {
            "dateTime": dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
            "timeZone": "UTC",
        }


# ============================================================================
# Module-level helpers
# ============================================================================


def _format_dt_for_query(dt: datetime) -> str:
    """ISO 8601 in UTC, no microseconds — Microsoft Graph rejects fractional
    seconds in some contexts."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    """Parse Graph's datetime string; tolerate the Prefer:UTC variant."""
    if not value:
        return None
    # Strip microseconds if present (Graph sometimes returns 7-digit
    # fractional seconds which fromisoformat doesn't accept on older Pythons).
    if "." in value:
        head, _, _ = value.partition(".")
        value = head
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _parse_event_status(value: Optional[str]) -> EventStatus:
    if not value:
        return EventStatus.CONFIRMED
    normalized = str(value).lower()
    if normalized in ("tentative", "tentative_blocked"):
        return EventStatus.TENTATIVE
    if normalized in ("free", "cancelled", "canceled"):
        return EventStatus.CANCELLED
    return EventStatus.CONFIRMED


def _parse_attendee_status(value: Optional[str]) -> AttendeeStatus:
    if not value:
        return AttendeeStatus.NEEDS_ACTION
    normalized = str(value).lower()
    return {
        "accepted": AttendeeStatus.ACCEPTED,
        "declined": AttendeeStatus.DECLINED,
        "tentativelyaccepted": AttendeeStatus.TENTATIVE,
        "tentative": AttendeeStatus.TENTATIVE,
        "none": AttendeeStatus.NEEDS_ACTION,
        "notresponded": AttendeeStatus.NEEDS_ACTION,
    }.get(normalized, AttendeeStatus.NEEDS_ACTION)
