"""
Calendar-specific lifecycle hooks + non-CRUD endpoint handlers.

Wired in by ``imports/packages/platform/system/provider_kinds/calendar.yaml``
as the kind's lifecycle hooks and ``extra_endpoints``. The
``modules/api/_provider_kinds/router_factory.py`` factory takes care of
the CRUD + OAuth surface; this module covers:

- ``sync_provider_watch`` — keeps each provider's watch subscription
  fresh on list/create/update; called from the on_list / on_create /
  on_update / on_oauth_disconnect hooks.
- ``serialize_watch_rollup`` — pulls watch_* fields out of the
  watch-subscription service for the read serializer.
- ``pre_create_calendar_provider`` / ``pre_update_calendar_provider`` —
  derive ``display_name`` from ``provider_name`` and seed
  ``capabilities`` from the calendar-providers factory.
- ``on_delete_calendar_provider`` — deletes the watch subscription
  before the row is removed.
- ``on_oauth_disconnect_calendar_provider`` — clears
  ``sync_enabled`` / ``sync_error`` / ``last_sync_at`` and re-syncs the
  watch.
- ``list_calendars``, ``list_events``, ``create_event``,
  ``delete_event``, ``get_free_busy``, ``get_available_provider_types``
  — the 6 calendar-specific endpoint handlers.

All field-level behaviors here are byte-equal to the original
``modules/api/calendar_providers.py`` so the migration is a no-op for
clients.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from modules.api.agents import get_current_ecosystem_id
from modules.api.auth import current_active_user
from modules.api.calendar_schemas import (
    CalendarRead,
    EventCreate,
    EventRead,
    FreeBusyRequest,
)
from modules.database import get_db
from modules.models import CalendarProvider as CalendarProviderModel, User
from modules.services.watch_subscription_service import WatchSubscriptionService

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────
# Lifecycle hooks (referenced by calendar.yaml)
# ──────────────────────────────────────────────────────────────────────


def sync_provider_watch(provider: CalendarProviderModel, db: Session) -> None:
    """Ensure the provider's watch subscription is registered + fresh.

    Byte-equal to the original ``_sync_provider_watch`` in
    ``calendar_providers.py``. Called from on_list / on_create /
    on_update / on_oauth_disconnect.
    """
    try:
        WatchSubscriptionService(db, provider.ecosystem_id).ensure_calendar_provider_watch(
            provider
        )
        db.flush()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed to sync calendar provider watch for provider %s: %s",
            provider.id,
            exc,
        )


def serialize_watch_rollup(
    provider: CalendarProviderModel,
    db: Session,
    ecosystem_id: int,
) -> dict:
    """Roll up the watch-subscription state into the serializer envelope.

    Returns the dict of ``watch_*`` fields that the factory merges into
    the standard envelope before constructing ``CalendarProviderRead``.
    Byte-equal to the watch fields produced by the original
    ``_serialize_provider``.
    """
    watch_service = WatchSubscriptionService(db, ecosystem_id)
    watch = watch_service.get_watch_for_provider(
        "calendar", provider.provider_name, int(provider.id)
    )
    watch_delivery_count = (
        len([d for d in (watch.deliveries or []) if d.is_active]) if watch else 0
    )
    watch_event_count = len(watch.inbound_events or []) if watch else 0
    return {
        "watch_id": watch.id if watch else None,
        "watch_status": watch.status if watch else "unconfigured",
        "watch_mode": watch.mode if watch else None,
        "watch_last_polled_at": watch.last_polled_at if watch else None,
        "watch_next_sync_at": watch.next_sync_at if watch else None,
        "watch_lease_expires_at": watch.lease_expires_at if watch else None,
        "watch_last_error": watch.last_error if watch else None,
        "watch_delivery_count": watch_delivery_count,
        "watch_event_count": watch_event_count,
    }


def pre_create_calendar_provider(
    provider: CalendarProviderModel,
    payload,  # noqa: ANN001
    db: Session,
) -> None:
    """Pre-persist hook: set display_name and default capabilities.

    Matches the original ``create_calendar_provider`` behavior — derive
    a display_name from provider_name and seed capabilities from the
    calendar-providers factory's available-providers map.
    """
    if not getattr(provider, "display_name", None):
        provider.display_name = provider.provider_name.replace("_", " ").title()

    if not getattr(provider, "capabilities", None):
        # Avoid eager import of the calendar providers factory at module
        # load time — only resolve when the hook fires.
        from modules.calendar_providers.factory import list_available_providers

        available = list_available_providers()
        provider.capabilities = (
            available.get(provider.provider_name, {}).get("capabilities", {})
        )


def pre_update_calendar_provider(
    provider: CalendarProviderModel,
    payload,  # noqa: ANN001
    db: Session,
) -> None:
    """Pre-commit hook: recompute display_name if provider_name changed."""
    if getattr(payload, "provider_name", None) is not None:
        provider.display_name = payload.provider_name.replace("_", " ").title()


def on_delete_calendar_provider(
    provider: CalendarProviderModel,
    db: Session,
) -> None:
    """Pre-delete hook: tear down the watch subscription."""
    try:
        WatchSubscriptionService(db, provider.ecosystem_id).delete_watch_for_provider(
            "calendar", provider.provider_name, int(provider.id)
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed to delete calendar provider watch for provider %s: %s",
            provider.id,
            exc,
        )


def on_oauth_disconnect_calendar_provider(
    provider: CalendarProviderModel,
    db: Session,
) -> None:
    """OAuth-disconnect hook: clear sync state, re-sync the watch."""
    provider.sync_enabled = False
    provider.sync_error = None
    provider.last_sync_at = None
    sync_provider_watch(provider, db)


# ──────────────────────────────────────────────────────────────────────
# Helper: get a configured calendar client
# ──────────────────────────────────────────────────────────────────────


async def _get_calendar_client(
    provider: CalendarProviderModel,
    db: Session,
    ecosystem_id: int,
):
    from modules.calendar_providers.factory import get_calendar_client

    return get_calendar_client(
        provider_name=provider.provider_name,
        ecosystem_id=ecosystem_id,
        db=db,
    )


def _require_oauth_authenticated(provider: CalendarProviderModel) -> None:
    if provider.oauth_status != "authenticated":
        raise HTTPException(
            status_code=400,
            detail=(
                f"Provider requires OAuth authentication. "
                f"Status: {provider.oauth_status}"
            ),
        )


def _get_provider_or_404(
    provider_id: int, ecosystem_id: int, db: Session
) -> CalendarProviderModel:
    provider = (
        db.query(CalendarProviderModel)
        .filter(
            CalendarProviderModel.id == provider_id,
            CalendarProviderModel.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if not provider:
        raise HTTPException(status_code=404, detail="Calendar provider not found")
    return provider


# ──────────────────────────────────────────────────────────────────────
# Extra-endpoint handlers (referenced by calendar.yaml)
# ──────────────────────────────────────────────────────────────────────


async def list_calendars(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> List[CalendarRead]:
    """List all calendars accessible via this provider.

    Byte-equal to the original ``list_calendars`` endpoint, minus the
    ``_require_admin_or_superuser`` call (the factory enforces the
    policy on the route before this handler runs via the factory-mounted
    CRUD; for extras the policy is enforced inline here).
    """
    # NOTE: The factory does NOT enforce admin policy on extra_endpoints
    # automatically — extras are responsible for their own policy check
    # so each kind can choose. Here we match the original calendar
    # behavior (LAX_MEMBERSHIP).
    from modules.api._provider_kinds.policy_helpers import require_admin_or_superuser
    from modules.api._provider_kinds.kind_config import AdminPolicy

    require_admin_or_superuser(
        user=user, ecosystem_id=ecosystem_id, db=db, policy=AdminPolicy.LAX_MEMBERSHIP
    )

    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_oauth_authenticated(provider)

    try:
        client = await _get_calendar_client(provider, db, ecosystem_id)
        calendars = await client.list_calendars()
        primary_calendar = next(
            (cal for cal in calendars if cal.is_primary),
            calendars[0] if calendars else None,
        )
        provider.default_calendar_id = provider.default_calendar_id or (
            primary_calendar.id if primary_calendar else None
        )
        provider.sync_enabled = True
        provider.last_sync_at = datetime.now(timezone.utc)
        provider.sync_error = None
        sync_provider_watch(provider, db)

        watch_service = WatchSubscriptionService(db, ecosystem_id)
        watch = watch_service.get_watch_for_provider(
            "calendar", provider.provider_name, int(provider.id)
        )
        if watch:
            watch_service.mark_watch_polled(
                watch,
                cursor_state={
                    "calendar_count": len(calendars),
                    "default_calendar_id": provider.default_calendar_id,
                    "last_sync_at": (
                        provider.last_sync_at.isoformat()
                        if provider.last_sync_at
                        else None
                    ),
                },
                poll_interval_seconds=(
                    (watch.watch_config or {}).get("poll_interval_seconds")
                    if watch
                    else None
                ),
            )
        db.commit()

        return [
            CalendarRead(
                id=cal.id,
                name=cal.name,
                provider=cal.provider,
                description=cal.description,
                is_primary=cal.is_primary,
                is_read_only=cal.is_read_only,
                timezone=cal.timezone,
                color=cal.color,
                owner_email=cal.owner_email,
            )
            for cal in calendars
        ]
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        provider.sync_error = str(e)
        sync_provider_watch(provider, db)
        db.commit()
        logger.error("Error listing calendars for provider %s: %s", provider_id, e)
        raise HTTPException(status_code=500, detail="Failed to list calendars")


async def list_events(
    provider_id: int,
    calendar_id: str,
    start: Optional[datetime] = Query(None, description="Start of date range"),
    end: Optional[datetime] = Query(None, description="End of date range"),
    query: Optional[str] = Query(None, description="Text search query"),
    max_results: int = Query(100, le=500),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> List[EventRead]:
    """List events in a calendar within a date range."""
    from modules.api._provider_kinds.policy_helpers import require_admin_or_superuser
    from modules.api._provider_kinds.kind_config import AdminPolicy

    require_admin_or_superuser(
        user=user, ecosystem_id=ecosystem_id, db=db, policy=AdminPolicy.LAX_MEMBERSHIP
    )

    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_oauth_authenticated(provider)

    if start is None:
        start = datetime.now(timezone.utc)
    if end is None:
        end = start + timedelta(days=30)

    try:
        client = await _get_calendar_client(provider, db, ecosystem_id)
        events = await client.list_events(
            calendar_id=calendar_id,
            start=start,
            end=end,
            query=query,
            max_results=max_results,
        )
        return [
            EventRead(
                id=event.id,
                title=event.title,
                description=event.description,
                start_time=event.start_time,
                end_time=event.end_time,
                calendar_id=event.calendar_id,
                provider=event.provider,
                location=event.location,
                is_all_day=event.is_all_day,
                status=(
                    event.status.value
                    if hasattr(event.status, "value")
                    else str(event.status)
                ),
                attendees=[
                    {
                        "email": a.email,
                        "name": a.name,
                        "status": (
                            a.status.value
                            if hasattr(a.status, "value")
                            else str(a.status)
                        ),
                    }
                    for a in event.attendees
                ],
                html_link=event.html_link,
                hangout_link=event.hangout_link,
            )
            for event in events
        ]
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error listing events for provider %s: %s", provider_id, e)
        raise HTTPException(status_code=500, detail="Failed to list events")


async def create_event(
    provider_id: int,
    calendar_id: str,
    payload: EventCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> EventRead:
    """Create a new event in a calendar."""
    from modules.api._provider_kinds.policy_helpers import require_admin_or_superuser
    from modules.api._provider_kinds.kind_config import AdminPolicy

    require_admin_or_superuser(
        user=user, ecosystem_id=ecosystem_id, db=db, policy=AdminPolicy.LAX_MEMBERSHIP
    )

    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_oauth_authenticated(provider)

    try:
        from modules.calendar_providers.base import CreateEventRequest

        client = await _get_calendar_client(provider, db, ecosystem_id)
        request = CreateEventRequest(
            title=payload.title,
            start_time=payload.start_time,
            end_time=payload.end_time,
            description=payload.description,
            location=payload.location,
            is_all_day=payload.is_all_day,
            attendees=payload.attendees,
            conference_solution=payload.conference_solution,
        )
        event = await client.create_event(calendar_id=calendar_id, event=request)
        logger.info("Event created: %s in calendar %s", event.title, calendar_id)
        return EventRead(
            id=event.id,
            title=event.title,
            description=event.description,
            start_time=event.start_time,
            end_time=event.end_time,
            calendar_id=event.calendar_id,
            provider=event.provider,
            location=event.location,
            is_all_day=event.is_all_day,
            status=(
                event.status.value
                if hasattr(event.status, "value")
                else str(event.status)
            ),
            attendees=[
                {
                    "email": a.email,
                    "name": a.name,
                    "status": (
                        a.status.value
                        if hasattr(a.status, "value")
                        else str(a.status)
                    ),
                }
                for a in event.attendees
            ],
            html_link=event.html_link,
            hangout_link=event.hangout_link,
        )
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error creating event for provider %s: %s", provider_id, e)
        raise HTTPException(status_code=500, detail="Failed to create event")


async def delete_event(
    provider_id: int,
    calendar_id: str,
    event_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Delete an event from a calendar."""
    from modules.api._provider_kinds.policy_helpers import require_admin_or_superuser
    from modules.api._provider_kinds.kind_config import AdminPolicy

    require_admin_or_superuser(
        user=user, ecosystem_id=ecosystem_id, db=db, policy=AdminPolicy.LAX_MEMBERSHIP
    )

    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_oauth_authenticated(provider)

    try:
        client = await _get_calendar_client(provider, db, ecosystem_id)
        await client.delete_event(calendar_id=calendar_id, event_id=event_id)
        logger.info("Event deleted: %s from calendar %s", event_id, calendar_id)
        return None
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error deleting event for provider %s: %s", provider_id, e)
        raise HTTPException(status_code=500, detail="Failed to delete event")


async def get_free_busy(
    provider_id: int,
    payload: FreeBusyRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get free/busy information for calendars."""
    from modules.api._provider_kinds.policy_helpers import require_admin_or_superuser
    from modules.api._provider_kinds.kind_config import AdminPolicy

    require_admin_or_superuser(
        user=user, ecosystem_id=ecosystem_id, db=db, policy=AdminPolicy.LAX_MEMBERSHIP
    )

    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_oauth_authenticated(provider)

    try:
        client = await _get_calendar_client(provider, db, ecosystem_id)
        free_busy = await client.get_free_busy(
            calendar_ids=payload.calendar_ids,
            start=payload.start,
            end=payload.end,
        )
        return {
            calendar_id: [
                {
                    "start": slot.start.isoformat(),
                    "end": slot.end.isoformat(),
                    "status": slot.status,
                }
                for slot in slots
            ]
            for calendar_id, slots in free_busy.items()
        }
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error getting free/busy for provider %s: %s", provider_id, e)
        raise HTTPException(status_code=500, detail="Failed to get free/busy")


async def get_available_provider_types(
    user: User = Depends(current_active_user),
):
    """Get list of available calendar provider types."""
    from modules.calendar_providers.factory import list_available_providers

    available = list_available_providers()
    result = []
    for name, info in available.items():
        result.append(
            {
                "type": name,
                "name": info.get("display_name", name),
                "description": info.get("description", ""),
                "oauth_required": info.get("oauth_required", True),
                "capabilities": info.get("capabilities", {}),
            }
        )
    return {"providers": result}
