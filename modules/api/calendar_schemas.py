"""
Pydantic schemas for the calendar provider router.

Extracted from ``modules/api/calendar_providers.py`` as part of the
integration-providers initiative (PR 2 calendar pilot). Field
definitions are byte-equal to the originals so the generated OpenAPI
spec and any frontend client codegen stay stable.

Two groups:

- Provider CRUD: ``CalendarProviderBase``, ``CalendarProviderCreate``,
  ``CalendarProviderUpdate``, ``CalendarProviderRead`` — consumed by the
  router factory via the kind YAML.
- Calendar / event domain: ``CalendarRead``, ``EventRead``,
  ``EventCreate``, ``EventUpdate``, ``FreeBusyRequest``,
  ``FreeBusySlotRead`` — consumed by handlers in
  ``modules/api/calendar_extras.py`` for the kind's extra endpoints.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


# ──────────────────────────────────────────────────────────────────────
# Provider CRUD schemas (consumed by the router factory)
# ──────────────────────────────────────────────────────────────────────


class CalendarProviderBase(BaseModel):
    """Base calendar provider schema."""

    provider_name: str = Field(
        ...,
        description="Provider type (google_calendar, microsoft_outlook, etc.)",
    )
    provider_config: Dict[str, Any] = Field(
        default_factory=dict, description="Provider-specific configuration"
    )
    is_default: bool = Field(
        default=False, description="Whether this is the default provider"
    )
    is_active: bool = Field(
        default=True, description="Whether this provider is active"
    )


class CalendarProviderCreate(CalendarProviderBase):
    """Schema for creating a calendar provider."""


class CalendarProviderUpdate(BaseModel):
    """Schema for updating a calendar provider (all fields optional)."""

    provider_name: Optional[str] = None
    provider_config: Optional[Dict[str, Any]] = None
    is_default: Optional[bool] = None
    is_active: Optional[bool] = None


class CalendarProviderRead(CalendarProviderBase):
    """Schema for reading a calendar provider."""

    id: int
    ecosystem_id: int
    display_name: Optional[str] = None
    connected_account_id: Optional[int] = None
    oauth_status: str
    oauth_user_id: Optional[int]
    oauth_connected_at: Optional[datetime]
    oauth_expires_at: Optional[datetime]
    oauth_scopes: List[str]
    capabilities: Dict[str, Any]
    default_calendar_id: Optional[str] = None
    sync_enabled: bool = False
    last_sync_at: Optional[datetime] = None
    sync_error: Optional[str] = None
    watch_id: Optional[int] = None
    watch_status: str = "unconfigured"
    watch_mode: Optional[str] = None
    watch_last_polled_at: Optional[datetime] = None
    watch_next_sync_at: Optional[datetime] = None
    watch_lease_expires_at: Optional[datetime] = None
    watch_last_error: Optional[str] = None
    watch_delivery_count: int = 0
    watch_event_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ──────────────────────────────────────────────────────────────────────
# Calendar / event domain schemas (used by extra-endpoint handlers)
# ──────────────────────────────────────────────────────────────────────


class CalendarRead(BaseModel):
    """Schema for a calendar."""

    id: str
    name: str
    provider: str
    description: Optional[str] = None
    is_primary: bool = False
    is_read_only: bool = False
    timezone: Optional[str] = None
    color: Optional[str] = None
    owner_email: Optional[str] = None


class EventRead(BaseModel):
    """Schema for a calendar event."""

    id: str
    title: str
    description: Optional[str] = None
    start_time: datetime
    end_time: datetime
    calendar_id: str
    provider: str
    location: Optional[str] = None
    is_all_day: bool = False
    status: str
    attendees: List[Dict[str, Any]] = []
    html_link: Optional[str] = None
    hangout_link: Optional[str] = None


class EventCreate(BaseModel):
    """Schema for creating an event."""

    title: str
    start_time: datetime
    end_time: datetime
    description: Optional[str] = None
    location: Optional[str] = None
    is_all_day: bool = False
    attendees: List[str] = Field(
        default_factory=list,
        description="List of attendee email addresses",
    )
    conference_solution: Optional[str] = Field(
        None,
        description="e.g. 'hangoutsMeet' for Google Meet",
    )


class EventUpdate(BaseModel):
    """Schema for updating an event."""

    title: Optional[str] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    description: Optional[str] = None
    location: Optional[str] = None
    attendees: Optional[List[str]] = None


class FreeBusyRequest(BaseModel):
    """Request for free/busy information."""

    calendar_ids: List[str]
    start: datetime
    end: datetime


class FreeBusySlotRead(BaseModel):
    """Free/busy slot."""

    start: datetime
    end: datetime
    status: str
