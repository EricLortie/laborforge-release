"""
Google Calendar Provider

Implementation of the calendar provider interface for Google Calendar API.
Uses OAuth2 for authentication.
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


class GoogleCalendarProvider(BaseCalendarProvider):
    """
    Google Calendar API provider implementation.

    Uses the Google Calendar API v3 with OAuth2 authentication.
    """

    DISPLAY_NAME = "Google Calendar"
    DESCRIPTION = "Google Calendar integration via Google Calendar API"

    CAPABILITIES = {
        "supports_recurring": True,
        "supports_attendees": True,
        "supports_reminders": True,
        "supports_attachments": True,
        "supports_free_busy": True,
        "supports_video_conferencing": True,
        "supports_delegation": True,
    }

    API_BASE_URL = "https://www.googleapis.com/calendar/v3"

    def __init__(
        self,
        access_token: str,
        refresh_token: Optional[str] = None,
        token_expiry: Optional[datetime] = None,
        **kwargs
    ):
        super().__init__(access_token, refresh_token, token_expiry, **kwargs)
        self._client: Optional[httpx.AsyncClient] = None

    @property
    def provider_name(self) -> str:
        return "google_calendar"

    @property
    def display_name(self) -> str:
        return self.DISPLAY_NAME

    @property
    def client(self) -> httpx.AsyncClient:
        """Get or create HTTP client with auth headers."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.API_BASE_URL,
                headers={
                    "Authorization": f"Bearer {self.access_token}",
                    "Content-Type": "application/json",
                },
                timeout=30.0,
            )
        return self._client

    async def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict] = None,
        json: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """Make an API request with error handling."""
        try:
            response = await self.client.request(
                method=method,
                url=path,
                params=params,
                json=json,
            )
            response.raise_for_status()
            return response.json() if response.content else {}
        except httpx.HTTPStatusError as e:
            logger.error(f"Google Calendar API error: {e.response.status_code} - {e.response.text}")
            raise
        except Exception as e:
            logger.error(f"Google Calendar request failed: {e}")
            raise

    def _parse_datetime(self, dt_info: Dict[str, Any]) -> datetime:
        """Parse Google's datetime format."""
        if "dateTime" in dt_info:
            dt_str = dt_info["dateTime"]
            # Handle timezone offset
            return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        elif "date" in dt_info:
            # All-day event
            return datetime.strptime(dt_info["date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc)

    def _format_datetime(self, dt: datetime, all_day: bool = False) -> Dict[str, str]:
        """Format datetime for Google API."""
        if all_day:
            return {"date": dt.strftime("%Y-%m-%d")}
        return {"dateTime": dt.isoformat(), "timeZone": "UTC"}

    def _parse_attendee(self, attendee: Dict[str, Any]) -> Attendee:
        """Parse Google attendee to standard format."""
        status_map = {
            "accepted": AttendeeStatus.ACCEPTED,
            "declined": AttendeeStatus.DECLINED,
            "tentative": AttendeeStatus.TENTATIVE,
            "needsAction": AttendeeStatus.NEEDS_ACTION,
        }
        return Attendee(
            email=attendee.get("email", ""),
            name=attendee.get("displayName"),
            status=status_map.get(attendee.get("responseStatus", "needsAction"), AttendeeStatus.NEEDS_ACTION),
            is_organizer=attendee.get("organizer", False),
            is_optional=attendee.get("optional", False),
            comment=attendee.get("comment"),
        )

    def _parse_event(self, event: Dict[str, Any], calendar_id: str) -> CalendarEvent:
        """Parse Google event to standard format."""
        status_map = {
            "confirmed": EventStatus.CONFIRMED,
            "tentative": EventStatus.TENTATIVE,
            "cancelled": EventStatus.CANCELLED,
        }

        reminders = []
        if "reminders" in event and "overrides" in event["reminders"]:
            for r in event["reminders"]["overrides"]:
                method_map = {
                    "email": ReminderMethod.EMAIL,
                    "popup": ReminderMethod.POPUP,
                    "sms": ReminderMethod.SMS,
                }
                reminders.append(Reminder(
                    minutes_before=r.get("minutes", 10),
                    method=method_map.get(r.get("method", "popup"), ReminderMethod.POPUP),
                ))

        attendees = [
            self._parse_attendee(a) for a in event.get("attendees", [])
        ]

        attachments = [
            {"title": a.get("title", ""), "url": a.get("fileUrl", "")}
            for a in event.get("attachments", [])
        ]

        return CalendarEvent(
            id=event["id"],
            title=event.get("summary", "(No title)"),
            description=event.get("description"),
            start_time=self._parse_datetime(event.get("start", {})),
            end_time=self._parse_datetime(event.get("end", {})),
            calendar_id=calendar_id,
            provider=self.provider_name,
            location=event.get("location"),
            is_all_day="date" in event.get("start", {}),
            status=status_map.get(event.get("status", "confirmed"), EventStatus.CONFIRMED),
            attendees=attendees,
            reminders=reminders,
            recurrence_rule=event.get("recurrence", [None])[0] if event.get("recurrence") else None,
            recurring_event_id=event.get("recurringEventId"),
            html_link=event.get("htmlLink"),
            hangout_link=event.get("hangoutLink"),
            attachments=attachments,
            metadata={
                "etag": event.get("etag"),
                "creator": event.get("creator"),
                "organizer": event.get("organizer"),
                "visibility": event.get("visibility"),
                "transparency": event.get("transparency"),
            },
            created_at=datetime.fromisoformat(event["created"].replace("Z", "+00:00")) if event.get("created") else None,
            updated_at=datetime.fromisoformat(event["updated"].replace("Z", "+00:00")) if event.get("updated") else None,
        )

    async def list_calendars(self) -> List[Calendar]:
        """List all accessible calendars."""
        data = await self._request("GET", "/users/me/calendarList")

        calendars = []
        for item in data.get("items", []):
            calendars.append(Calendar(
                id=item["id"],
                name=item.get("summary", ""),
                provider=self.provider_name,
                description=item.get("description"),
                is_primary=item.get("primary", False),
                is_read_only=item.get("accessRole") == "reader",
                timezone=item.get("timeZone"),
                color=item.get("backgroundColor"),
                owner_email=item.get("id") if "@" in item.get("id", "") else None,
                metadata={
                    "access_role": item.get("accessRole"),
                    "foreground_color": item.get("foregroundColor"),
                    "selected": item.get("selected"),
                },
            ))

        return calendars

    async def get_calendar(self, calendar_id: str) -> Optional[Calendar]:
        """Get a specific calendar by ID."""
        try:
            item = await self._request("GET", f"/calendars/{calendar_id}")
            return Calendar(
                id=item["id"],
                name=item.get("summary", ""),
                provider=self.provider_name,
                description=item.get("description"),
                timezone=item.get("timeZone"),
                metadata={"etag": item.get("etag")},
            )
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return None
            raise

    async def list_events(
        self,
        calendar_id: str,
        start: datetime,
        end: datetime,
        query: Optional[str] = None,
        max_results: int = 100,
        single_events: bool = True,
    ) -> List[CalendarEvent]:
        """List events in a calendar within a date range."""
        params = {
            "timeMin": start.isoformat() + "Z" if start.tzinfo is None else start.isoformat(),
            "timeMax": end.isoformat() + "Z" if end.tzinfo is None else end.isoformat(),
            "maxResults": max_results,
            "singleEvents": str(single_events).lower(),
            "orderBy": "startTime" if single_events else "updated",
        }

        if query:
            params["q"] = query

        data = await self._request("GET", f"/calendars/{calendar_id}/events", params=params)

        return [
            self._parse_event(event, calendar_id)
            for event in data.get("items", [])
        ]

    async def get_event(self, calendar_id: str, event_id: str) -> Optional[CalendarEvent]:
        """Get a specific event by ID."""
        try:
            event = await self._request("GET", f"/calendars/{calendar_id}/events/{event_id}")
            return self._parse_event(event, calendar_id)
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return None
            raise

    async def create_event(
        self,
        calendar_id: str,
        event: CreateEventRequest,
    ) -> CalendarEvent:
        """Create a new calendar event."""
        body: Dict[str, Any] = {
            "summary": event.title,
            "start": self._format_datetime(event.start_time, event.is_all_day),
            "end": self._format_datetime(event.end_time, event.is_all_day),
        }

        if event.description:
            body["description"] = event.description

        if event.location:
            body["location"] = event.location

        if event.attendees:
            body["attendees"] = [{"email": email} for email in event.attendees]

        if event.reminders:
            body["reminders"] = {
                "useDefault": False,
                "overrides": [
                    {"method": r.method.value, "minutes": r.minutes_before}
                    for r in event.reminders
                ],
            }

        if event.recurrence_rule:
            body["recurrence"] = [event.recurrence_rule]

        if event.conference_solution == "hangoutsMeet":
            body["conferenceData"] = {
                "createRequest": {
                    "requestId": f"meet-{datetime.now().timestamp()}",
                    "conferenceSolutionKey": {"type": "hangoutsMeet"},
                }
            }

        params = {}
        if event.conference_solution:
            params["conferenceDataVersion"] = 1

        created = await self._request(
            "POST",
            f"/calendars/{calendar_id}/events",
            params=params,
            json=body,
        )

        return self._parse_event(created, calendar_id)

    async def update_event(
        self,
        calendar_id: str,
        event_id: str,
        event: UpdateEventRequest,
    ) -> CalendarEvent:
        """Update an existing calendar event."""
        # First get the current event
        current = await self._request("GET", f"/calendars/{calendar_id}/events/{event_id}")

        # Apply updates
        if event.title is not None:
            current["summary"] = event.title

        if event.description is not None:
            current["description"] = event.description

        if event.location is not None:
            current["location"] = event.location

        if event.start_time is not None:
            current["start"] = self._format_datetime(event.start_time)

        if event.end_time is not None:
            current["end"] = self._format_datetime(event.end_time)

        if event.attendees is not None:
            current["attendees"] = [{"email": email} for email in event.attendees]

        if event.reminders is not None:
            current["reminders"] = {
                "useDefault": False,
                "overrides": [
                    {"method": r.method.value, "minutes": r.minutes_before}
                    for r in event.reminders
                ],
            }

        if event.status is not None:
            status_map = {
                EventStatus.CONFIRMED: "confirmed",
                EventStatus.TENTATIVE: "tentative",
                EventStatus.CANCELLED: "cancelled",
            }
            current["status"] = status_map.get(event.status, "confirmed")

        updated = await self._request(
            "PUT",
            f"/calendars/{calendar_id}/events/{event_id}",
            json=current,
        )

        return self._parse_event(updated, calendar_id)

    async def delete_event(self, calendar_id: str, event_id: str) -> bool:
        """Delete a calendar event."""
        try:
            await self._request("DELETE", f"/calendars/{calendar_id}/events/{event_id}")
            return True
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return True  # Already deleted
            raise

    async def get_free_busy(
        self,
        calendar_ids: List[str],
        start: datetime,
        end: datetime,
    ) -> Dict[str, List[FreeBusySlot]]:
        """Get free/busy information for calendars."""
        body = {
            "timeMin": start.isoformat() + "Z" if start.tzinfo is None else start.isoformat(),
            "timeMax": end.isoformat() + "Z" if end.tzinfo is None else end.isoformat(),
            "items": [{"id": cal_id} for cal_id in calendar_ids],
        }

        data = await self._request("POST", "/freeBusy", json=body)

        result = {}
        for cal_id, cal_data in data.get("calendars", {}).items():
            slots = []
            for busy in cal_data.get("busy", []):
                slots.append(FreeBusySlot(
                    start=datetime.fromisoformat(busy["start"].replace("Z", "+00:00")),
                    end=datetime.fromisoformat(busy["end"].replace("Z", "+00:00")),
                    status="busy",
                ))
            result[cal_id] = slots

        return result

    def get_capabilities(self) -> Dict[str, bool]:
        """Return provider capabilities."""
        return self.CAPABILITIES.copy()

    async def close(self):
        """Close the HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None
