"""
Calendar Providers Module

Provides unified interface for calendar integrations (Google Calendar, Outlook, etc.)
following the same provider pattern as email, phone, and storage providers.

Usage:
    from modules.calendar_providers import get_calendar_client

    client = get_calendar_client(
        provider_name="google_calendar",
        ecosystem_id=ecosystem_id,
        db=db
    )
    events = await client.list_events(calendar_id="primary", start=start, end=end)
"""

from modules.calendar_providers.base import (
    BaseCalendarProvider,
    CalendarEvent,
    Calendar,
    Attendee,
    Reminder,
    FreeBusySlot,
)
from modules.calendar_providers.factory import get_calendar_client

__all__ = [
    "BaseCalendarProvider",
    "CalendarEvent",
    "Calendar",
    "Attendee",
    "Reminder",
    "FreeBusySlot",
    "get_calendar_client",
]
