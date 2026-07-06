"""
Base Calendar Provider

Abstract base class for all calendar provider implementations.
Follows the same provider pattern as email, phone, and storage providers.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Optional
from enum import Enum


class EventStatus(str, Enum):
    """Calendar event status."""
    CONFIRMED = "confirmed"
    TENTATIVE = "tentative"
    CANCELLED = "cancelled"


class AttendeeStatus(str, Enum):
    """Attendee response status."""
    ACCEPTED = "accepted"
    DECLINED = "declined"
    TENTATIVE = "tentative"
    NEEDS_ACTION = "needs_action"


class ReminderMethod(str, Enum):
    """Reminder delivery method."""
    EMAIL = "email"
    POPUP = "popup"
    SMS = "sms"


@dataclass
class Attendee:
    """Calendar event attendee."""
    email: str
    name: Optional[str] = None
    status: AttendeeStatus = AttendeeStatus.NEEDS_ACTION
    is_organizer: bool = False
    is_optional: bool = False
    comment: Optional[str] = None


@dataclass
class Reminder:
    """Calendar event reminder."""
    minutes_before: int
    method: ReminderMethod = ReminderMethod.POPUP


@dataclass
class FreeBusySlot:
    """Free/busy time slot."""
    start: datetime
    end: datetime
    status: str = "busy"  # busy, free, tentative


@dataclass
class Calendar:
    """
    Standard calendar format across all providers.
    Normalized representation regardless of underlying provider.
    """
    id: str
    name: str
    provider: str
    description: Optional[str] = None
    is_primary: bool = False
    is_read_only: bool = False
    timezone: Optional[str] = None
    color: Optional[str] = None
    owner_email: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "name": self.name,
            "provider": self.provider,
            "description": self.description,
            "is_primary": self.is_primary,
            "is_read_only": self.is_read_only,
            "timezone": self.timezone,
            "color": self.color,
            "owner_email": self.owner_email,
            "metadata": self.metadata,
        }


@dataclass
class CalendarEvent:
    """
    Standard event format across all calendar providers.
    Normalized representation regardless of underlying provider.
    """
    id: str
    title: str
    start_time: datetime
    end_time: datetime
    calendar_id: str
    provider: str
    description: Optional[str] = None
    location: Optional[str] = None
    is_all_day: bool = False
    status: EventStatus = EventStatus.CONFIRMED
    attendees: List[Attendee] = field(default_factory=list)
    reminders: List[Reminder] = field(default_factory=list)
    recurrence_rule: Optional[str] = None  # RRULE format
    recurring_event_id: Optional[str] = None  # Parent event ID for instances
    html_link: Optional[str] = None  # Link to view in provider's UI
    hangout_link: Optional[str] = None  # Video conference link
    attachments: List[Dict[str, str]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "title": self.title,
            "start_time": self.start_time.isoformat() if self.start_time else None,
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "calendar_id": self.calendar_id,
            "provider": self.provider,
            "description": self.description,
            "location": self.location,
            "is_all_day": self.is_all_day,
            "status": self.status.value if isinstance(self.status, EventStatus) else self.status,
            "attendees": [
                {
                    "email": a.email,
                    "name": a.name,
                    "status": a.status.value if isinstance(a.status, AttendeeStatus) else a.status,
                    "is_organizer": a.is_organizer,
                    "is_optional": a.is_optional,
                }
                for a in self.attendees
            ],
            "reminders": [
                {"minutes_before": r.minutes_before, "method": r.method.value}
                for r in self.reminders
            ],
            "recurrence_rule": self.recurrence_rule,
            "recurring_event_id": self.recurring_event_id,
            "html_link": self.html_link,
            "hangout_link": self.hangout_link,
            "attachments": self.attachments,
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


@dataclass
class CreateEventRequest:
    """Request to create a calendar event."""
    title: str
    start_time: datetime
    end_time: datetime
    calendar_id: str = "primary"
    description: Optional[str] = None
    location: Optional[str] = None
    is_all_day: bool = False
    attendees: List[str] = field(default_factory=list)  # List of email addresses
    reminders: List[Reminder] = field(default_factory=list)
    recurrence_rule: Optional[str] = None
    conference_solution: Optional[str] = None  # "hangoutsMeet", "teams", etc.


@dataclass
class UpdateEventRequest:
    """Request to update a calendar event."""
    title: Optional[str] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    description: Optional[str] = None
    location: Optional[str] = None
    attendees: Optional[List[str]] = None
    reminders: Optional[List[Reminder]] = None
    status: Optional[EventStatus] = None


class BaseCalendarProvider(ABC):
    """
    Abstract base class for calendar provider implementations.

    All calendar providers (Google, Outlook, Apple, etc.) must implement
    this interface to ensure consistent behavior across the platform.
    """

    def __init__(
        self,
        access_token: str,
        refresh_token: Optional[str] = None,
        token_expiry: Optional[datetime] = None,
        **kwargs
    ):
        """
        Initialize the calendar provider.

        Args:
            access_token: OAuth access token for API calls
            refresh_token: OAuth refresh token for token renewal
            token_expiry: When the access token expires
            **kwargs: Provider-specific configuration
        """
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.token_expiry = token_expiry
        self.config = kwargs

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return the provider identifier (e.g., 'google_calendar')."""
        ...

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Return human-readable provider name (e.g., 'Google Calendar')."""
        ...

    @abstractmethod
    async def list_calendars(self) -> List[Calendar]:
        """
        List all accessible calendars for the authenticated user.

        Returns:
            List of Calendar objects
        """
        ...

    @abstractmethod
    async def get_calendar(self, calendar_id: str) -> Optional[Calendar]:
        """
        Get a specific calendar by ID.

        Args:
            calendar_id: The calendar identifier

        Returns:
            Calendar object or None if not found
        """
        ...

    @abstractmethod
    async def list_events(
        self,
        calendar_id: str,
        start: datetime,
        end: datetime,
        query: Optional[str] = None,
        max_results: int = 100,
        single_events: bool = True,
    ) -> List[CalendarEvent]:
        """
        List events in a calendar within a date range.

        Args:
            calendar_id: The calendar to query
            start: Start of date range
            end: End of date range
            query: Optional text search query
            max_results: Maximum number of events to return
            single_events: If True, expand recurring events into instances

        Returns:
            List of CalendarEvent objects
        """
        ...

    @abstractmethod
    async def get_event(self, calendar_id: str, event_id: str) -> Optional[CalendarEvent]:
        """
        Get a specific event by ID.

        Args:
            calendar_id: The calendar containing the event
            event_id: The event identifier

        Returns:
            CalendarEvent object or None if not found
        """
        ...

    @abstractmethod
    async def create_event(
        self,
        calendar_id: str,
        event: CreateEventRequest,
    ) -> CalendarEvent:
        """
        Create a new calendar event.

        Args:
            calendar_id: The calendar to create the event in
            event: Event creation request

        Returns:
            Created CalendarEvent object
        """
        ...

    @abstractmethod
    async def update_event(
        self,
        calendar_id: str,
        event_id: str,
        event: UpdateEventRequest,
    ) -> CalendarEvent:
        """
        Update an existing calendar event.

        Args:
            calendar_id: The calendar containing the event
            event_id: The event to update
            event: Update request with fields to change

        Returns:
            Updated CalendarEvent object
        """
        ...

    @abstractmethod
    async def delete_event(self, calendar_id: str, event_id: str) -> bool:
        """
        Delete a calendar event.

        Args:
            calendar_id: The calendar containing the event
            event_id: The event to delete

        Returns:
            True if deleted successfully
        """
        ...

    @abstractmethod
    async def get_free_busy(
        self,
        calendar_ids: List[str],
        start: datetime,
        end: datetime,
    ) -> Dict[str, List[FreeBusySlot]]:
        """
        Get free/busy information for calendars.

        Args:
            calendar_ids: List of calendar IDs to check
            start: Start of time range
            end: End of time range

        Returns:
            Dict mapping calendar_id to list of busy slots
        """
        ...

    async def find_available_slots(
        self,
        calendar_ids: List[str],
        start: datetime,
        end: datetime,
        duration_minutes: int = 30,
        working_hours: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, datetime]]:
        """
        Find available time slots across multiple calendars.

        Default implementation using get_free_busy. Providers can override
        if they have native support.

        Args:
            calendar_ids: Calendars to check for availability
            start: Start of search range
            end: End of search range
            duration_minutes: Required meeting duration
            working_hours: Optional working hours constraints

        Returns:
            List of available slots with start/end times
        """
        # Get busy times
        free_busy = await self.get_free_busy(calendar_ids, start, end)

        # Merge all busy slots
        all_busy = []
        for slots in free_busy.values():
            all_busy.extend(slots)

        # Sort by start time
        all_busy.sort(key=lambda x: x.start)

        # Find gaps
        available = []
        current = start
        duration = timedelta(minutes=duration_minutes)

        for busy in all_busy:
            if busy.start > current + duration:
                available.append({
                    "start": current,
                    "end": busy.start,
                })
            current = max(current, busy.end)

        # Check remaining time
        if end > current + duration:
            available.append({
                "start": current,
                "end": end,
            })

        return available

    async def refresh_access_token(self) -> Optional[str]:
        """
        Refresh the OAuth access token if expired.

        Returns:
            New access token or None if refresh failed
        """
        # Default implementation - providers should override
        return None

    def is_token_expired(self) -> bool:
        """Check if the access token is expired or about to expire."""
        if not self.token_expiry:
            return False
        # Consider expired if less than 5 minutes remaining
        return datetime.now(timezone.utc) > self.token_expiry - timedelta(minutes=5)

    @abstractmethod
    def get_capabilities(self) -> Dict[str, bool]:
        """
        Return provider capabilities.

        Returns:
            Dict of capability flags
        """
        ...
