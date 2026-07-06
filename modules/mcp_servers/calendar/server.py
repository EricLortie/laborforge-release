"""
MCP Calendar Server Implementation

Calendar management tools for AI agents to interact with
calendar providers like Google Calendar and Outlook.

Migrated to standardized MCP framework.
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, timedelta, timezone

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

logger = logging.getLogger(__name__)


class CalendarServer(BaseMCPServer):
    """
    MCP Calendar Server for calendar management.

    Provides tools for:
    - Listing calendars and events
    - Creating, updating, and deleting events
    - Checking free/busy times
    - Managing attendees and scheduling
    """

    SERVER_NAME = "calendar-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Calendar management for agents (Google Calendar, Outlook)"

    async def _get_calendar_client(
        self,
        ecosystem_id: int,
        db,
        provider_name: Optional[str] = None,
        agent_id: Optional[int] = None,
    ):
        """Get a calendar client for the ecosystem or agent."""
        from modules.calendar_providers.factory import (
            get_calendar_client,
            get_default_calendar_client,
            get_calendar_client_for_agent,
        )

        # If agent_id provided, try to use agent bindings
        if agent_id:
            client = get_calendar_client_for_agent(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                db=db,
                provider_name=provider_name,
            )
            if client:
                return client

        # Fall back to ecosystem-level
        if provider_name:
            return get_calendar_client(
                provider_name=provider_name,
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )
        else:
            client = get_default_calendar_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )
            if not client:
                raise ValueError("No calendar provider configured for this ecosystem")
            return client

    @mcp_tool(
        name="list_calendars",
        description="List all accessible calendars for the agent",
        ui_resource="ui://calendar/picker",
    )
    async def _list_calendars(
        self,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List all accessible calendars."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = await self._get_calendar_client(ecosystem_id, db, provider_name, agent_id)
            calendars = await client.list_calendars()

            return {
                "status": "success",
                "calendars": [
                    {
                        "id": cal.id,
                        "name": cal.name,
                        "provider": cal.provider,
                        "description": cal.description,
                        "is_primary": cal.is_primary,
                        "is_read_only": cal.is_read_only,
                        "timezone": cal.timezone,
                        "color": cal.color,
                    }
                    for cal in calendars
                ],
                "count": len(calendars),
            }
        except Exception as e:
            logger.error(f"Error listing calendars: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_calendar",
        description="Get details of a specific calendar",
    )
    async def _get_calendar(
        self,
        calendar_id: str,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get details of a specific calendar."""
        if not calendar_id:
            return {"status": "error", "error": "calendar_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = await self._get_calendar_client(ecosystem_id, db, provider_name, agent_id)
            calendar = await client.get_calendar(calendar_id)

            if not calendar:
                return {"status": "error", "error": "Calendar not found"}

            return {
                "status": "success",
                "calendar": {
                    "id": calendar.id,
                    "name": calendar.name,
                    "provider": calendar.provider,
                    "description": calendar.description,
                    "is_primary": calendar.is_primary,
                    "timezone": calendar.timezone,
                },
            }
        except Exception as e:
            logger.error(f"Error getting calendar {calendar_id}: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_events",
        description="List events in a calendar within a date range",
    )
    async def _list_events(
        self,
        calendar_id: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        query: Optional[str] = None,
        max_results: int = 50,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List events in a calendar within a date range."""
        if not calendar_id:
            return {"status": "error", "error": "calendar_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            # Parse dates
            if start_date:
                start = datetime.fromisoformat(start_date.replace("Z", "+00:00"))
            else:
                start = datetime.now(timezone.utc)

            if end_date:
                end = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
            else:
                end = start + timedelta(days=30)

            client = await self._get_calendar_client(ecosystem_id, db, provider_name, agent_id)
            events = await client.list_events(
                calendar_id=calendar_id,
                start=start,
                end=end,
                query=query,
                max_results=max_results,
            )

            return {
                "status": "success",
                "events": [
                    {
                        "id": event.id,
                        "title": event.title,
                        "description": event.description,
                        "start_time": event.start_time.isoformat(),
                        "end_time": event.end_time.isoformat(),
                        "location": event.location,
                        "is_all_day": event.is_all_day,
                        "status": event.status.value if hasattr(event.status, "value") else str(event.status),
                        "attendees": [
                            {
                                "email": a.email,
                                "name": a.name,
                                "status": a.status.value if hasattr(a.status, "value") else str(a.status),
                            }
                            for a in event.attendees
                        ],
                        "html_link": event.html_link,
                        "hangout_link": event.hangout_link,
                    }
                    for event in events
                ],
                "count": len(events),
                "date_range": {"start": start.isoformat(), "end": end.isoformat()},
            }
        except Exception as e:
            logger.error(f"Error listing events: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_event",
        description="Get details of a specific event",
    )
    async def _get_event(
        self,
        calendar_id: str,
        event_id: str,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get details of a specific event."""
        if not calendar_id or not event_id:
            return {"status": "error", "error": "calendar_id and event_id are required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = await self._get_calendar_client(ecosystem_id, db, provider_name, agent_id)
            event = await client.get_event(calendar_id, event_id)

            if not event:
                return {"status": "error", "error": "Event not found"}

            return {
                "status": "success",
                "event": {
                    "id": event.id,
                    "title": event.title,
                    "description": event.description,
                    "start_time": event.start_time.isoformat(),
                    "end_time": event.end_time.isoformat(),
                    "location": event.location,
                    "is_all_day": event.is_all_day,
                    "status": event.status.value if hasattr(event.status, "value") else str(event.status),
                    "attendees": [
                        {
                            "email": a.email,
                            "name": a.name,
                            "status": a.status.value if hasattr(a.status, "value") else str(a.status),
                        }
                        for a in event.attendees
                    ],
                    "reminders": [
                        {
                            "minutes_before": r.minutes_before,
                            "method": r.method.value if hasattr(r.method, "value") else str(r.method),
                        }
                        for r in event.reminders
                    ],
                    "html_link": event.html_link,
                    "hangout_link": event.hangout_link,
                    "recurrence_rule": event.recurrence_rule,
                },
            }
        except Exception as e:
            logger.error(f"Error getting event {event_id}: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="create_event",
        description="Create a new calendar event",
    )
    async def _create_event(
        self,
        calendar_id: str,
        title: str,
        start_time: str,
        end_time: str,
        description: Optional[str] = None,
        location: Optional[str] = None,
        attendees: Optional[List[str]] = None,
        is_all_day: bool = False,
        create_meeting_link: bool = False,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a new calendar event."""
        if not calendar_id or not title or not start_time or not end_time:
            return {"status": "error", "error": "calendar_id, title, start_time, and end_time are required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.calendar_providers.base import CreateEventRequest

            # Parse times
            start = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
            end = datetime.fromisoformat(end_time.replace("Z", "+00:00"))

            request = CreateEventRequest(
                title=title,
                start_time=start,
                end_time=end,
                description=description,
                location=location,
                attendees=attendees or [],
                is_all_day=is_all_day,
                conference_solution="hangoutsMeet" if create_meeting_link else None,
            )

            client = await self._get_calendar_client(ecosystem_id, db, provider_name, agent_id)
            event = await client.create_event(calendar_id=calendar_id, event=request)

            logger.info(f"Created event '{title}' in calendar {calendar_id}")

            return {
                "status": "success",
                "event": {
                    "id": event.id,
                    "title": event.title,
                    "start_time": event.start_time.isoformat(),
                    "end_time": event.end_time.isoformat(),
                    "html_link": event.html_link,
                    "hangout_link": event.hangout_link,
                },
                "message": f"Event '{title}' created successfully",
            }
        except Exception as e:
            logger.error(f"Error creating event: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="update_event",
        description="Update an existing calendar event",
    )
    async def _update_event(
        self,
        calendar_id: str,
        event_id: str,
        title: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        description: Optional[str] = None,
        location: Optional[str] = None,
        attendees: Optional[List[str]] = None,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Update an existing calendar event."""
        if not calendar_id or not event_id:
            return {"status": "error", "error": "calendar_id and event_id are required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.calendar_providers.base import UpdateEventRequest

            # Parse times if provided
            start = datetime.fromisoformat(start_time.replace("Z", "+00:00")) if start_time else None
            end = datetime.fromisoformat(end_time.replace("Z", "+00:00")) if end_time else None

            request = UpdateEventRequest(
                title=title,
                start_time=start,
                end_time=end,
                description=description,
                location=location,
                attendees=attendees,
            )

            client = await self._get_calendar_client(ecosystem_id, db, provider_name, agent_id)
            event = await client.update_event(
                calendar_id=calendar_id,
                event_id=event_id,
                event=request,
            )

            logger.info(f"Updated event {event_id} in calendar {calendar_id}")

            return {
                "status": "success",
                "event": {
                    "id": event.id,
                    "title": event.title,
                    "start_time": event.start_time.isoformat(),
                    "end_time": event.end_time.isoformat(),
                    "html_link": event.html_link,
                },
                "message": "Event updated successfully",
            }
        except Exception as e:
            logger.error(f"Error updating event {event_id}: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="delete_event",
        description="Delete a calendar event",
    )
    async def _delete_event(
        self,
        calendar_id: str,
        event_id: str,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Delete a calendar event."""
        if not calendar_id or not event_id:
            return {"status": "error", "error": "calendar_id and event_id are required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = await self._get_calendar_client(ecosystem_id, db, provider_name, agent_id)
            success = await client.delete_event(calendar_id=calendar_id, event_id=event_id)

            if success:
                logger.info(f"Deleted event {event_id} from calendar {calendar_id}")
                return {"status": "success", "message": "Event deleted successfully"}
            else:
                return {"status": "error", "error": "Failed to delete event"}
        except Exception as e:
            logger.error(f"Error deleting event {event_id}: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="check_free_busy",
        description="Check free/busy times for calendars",
    )
    async def _check_free_busy(
        self,
        calendar_ids: List[str],
        start_time: str,
        end_time: str,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Check free/busy times for calendars."""
        if not calendar_ids or not start_time or not end_time:
            return {"status": "error", "error": "calendar_ids, start_time, and end_time are required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            start = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
            end = datetime.fromisoformat(end_time.replace("Z", "+00:00"))

            client = await self._get_calendar_client(ecosystem_id, db, provider_name, agent_id)
            free_busy = await client.get_free_busy(
                calendar_ids=calendar_ids,
                start=start,
                end=end,
            )

            return {
                "status": "success",
                "free_busy": {
                    cal_id: [
                        {"start": slot.start.isoformat(), "end": slot.end.isoformat(), "status": slot.status}
                        for slot in slots
                    ]
                    for cal_id, slots in free_busy.items()
                },
                "time_range": {"start": start.isoformat(), "end": end.isoformat()},
            }
        except Exception as e:
            logger.error(f"Error checking free/busy: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="find_available_slots",
        description="Find available time slots across calendars",
    )
    async def _find_available_slots(
        self,
        calendar_ids: List[str],
        start_date: str,
        end_date: str,
        duration_minutes: int = 30,
        working_hours_start: int = 9,
        working_hours_end: int = 17,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Find available time slots across calendars."""
        if not calendar_ids or not start_date or not end_date:
            return {"status": "error", "error": "calendar_ids, start_date, and end_date are required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            start = datetime.fromisoformat(start_date.replace("Z", "+00:00"))
            end = datetime.fromisoformat(end_date.replace("Z", "+00:00"))

            client = await self._get_calendar_client(ecosystem_id, db, provider_name, agent_id)
            free_busy = await client.get_free_busy(
                calendar_ids=calendar_ids,
                start=start,
                end=end,
            )

            # Collect all busy periods
            all_busy = []
            for cal_id, slots in free_busy.items():
                for slot in slots:
                    all_busy.append((slot.start, slot.end))

            # Sort by start time
            all_busy.sort(key=lambda x: x[0])

            # Find available slots
            available_slots = []
            duration = timedelta(minutes=duration_minutes)
            current = start

            while current + duration <= end:
                # Check if within working hours
                if current.hour >= working_hours_start and (current + duration).hour <= working_hours_end:
                    # Check if slot is free
                    slot_end = current + duration
                    is_available = True

                    for busy_start, busy_end in all_busy:
                        if not (slot_end <= busy_start or current >= busy_end):
                            is_available = False
                            current = busy_end
                            break

                    if is_available:
                        available_slots.append(
                            {"start": current.isoformat(), "end": slot_end.isoformat()}
                        )
                        current = current + timedelta(minutes=30)
                    else:
                        continue
                else:
                    # Move to next day's working hours
                    if current.hour >= working_hours_end:
                        current = current.replace(hour=working_hours_start, minute=0, second=0) + timedelta(days=1)
                    else:
                        current = current.replace(hour=working_hours_start, minute=0, second=0)

            return {
                "status": "success",
                "available_slots": available_slots[:20],
                "duration_minutes": duration_minutes,
                "working_hours": f"{working_hours_start}:00 - {working_hours_end}:00",
            }
        except Exception as e:
            logger.error(f"Error finding available slots: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_calendar_providers",
        description="List configured calendar providers for the ecosystem",
    )
    async def _list_calendar_providers(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List configured calendar providers for the ecosystem."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import CalendarProvider

            providers = (
                db.query(CalendarProvider)
                .filter(
                    CalendarProvider.ecosystem_id == ecosystem_id,
                    CalendarProvider.is_active == True,
                )
                .all()
            )

            return {
                "status": "success",
                "providers": [
                    {
                        "id": p.id,
                        "provider_name": p.provider_name,
                        "is_default": p.is_default,
                        "oauth_status": p.oauth_status,
                        "capabilities": p.capabilities or {},
                    }
                    for p in providers
                ],
                "count": len(providers),
            }
        except Exception as e:
            logger.error(f"Error listing calendar providers: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Calendar MCP Server."""
        db = self._get_db_session()
        try:
            from sqlalchemy import text

            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": self.SERVER_NAME,
                "version": self.SERVER_VERSION,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tools_count": len(self._tool_definitions),
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": self.SERVER_NAME,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        finally:
            db.close()
