"""
Generalized watch/subscription background tasks.
"""

import logging

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.watch_tasks.renew_integration_watches",
    max_retries=0,
    soft_time_limit=120,
    time_limit=150,
)
def renew_integration_watches(self):
    """Refresh due watch leases and heartbeat state."""
    from modules.services.watch_subscription_service import WatchSubscriptionService

    service = WatchSubscriptionService(self.db)
    renewed = service.renew_due_watches()
    self.db.commit()
    logger.debug("[WATCH] Renewed %s integration watch lease(s)", renewed)
    return {"success": True, "renewed": renewed}


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.watch_tasks.poll_calendar_watches",
    max_retries=0,
    soft_time_limit=240,
    time_limit=270,
)
def poll_calendar_watches(self):
    """Poll active calendar watches to keep account health and sync state fresh."""
    import asyncio
    from datetime import datetime, timezone

    from modules.calendar_providers.factory import get_calendar_client
    from modules.models import CalendarProvider
    from modules.services.watch_subscription_service import WatchSubscriptionService

    async def _run() -> dict:
        service = WatchSubscriptionService(self.db)
        watches = service.get_due_watches(provider_type="calendar")
        polled = 0

        for watch in watches:
            provider = self.db.query(CalendarProvider).filter(
                CalendarProvider.id == watch.provider_id,
                CalendarProvider.ecosystem_id == watch.ecosystem_id,
            ).first()
            if not provider:
                continue
            if provider.oauth_status != "authenticated":
                continue

            try:
                client = get_calendar_client(
                    provider_name=provider.provider_name,
                    ecosystem_id=provider.ecosystem_id,
                    db=self.db,
                )
                calendars = await client.list_calendars()
                now = datetime.now(timezone.utc)
                if calendars:
                    primary = next((calendar for calendar in calendars if calendar.is_primary), calendars[0])
                    provider.default_calendar_id = provider.default_calendar_id or primary.id
                provider.sync_enabled = True
                provider.last_sync_at = now
                provider.sync_error = None
                self.db.add(provider)
                service.ensure_calendar_provider_watch(provider)
                service.mark_watch_polled(
                    watch,
                    cursor_state={
                        "last_sync_at": now.isoformat(),
                        "calendar_count": len(calendars),
                        "default_calendar_id": provider.default_calendar_id,
                    },
                    poll_interval_seconds=(watch.watch_config or {}).get("poll_interval_seconds"),
                )
                polled += 1
            except Exception as exc:
                provider.sync_error = str(exc)
                self.db.add(provider)
                service.ensure_calendar_provider_watch(provider)
                service.mark_watch_polled(
                    watch,
                    poll_interval_seconds=(watch.watch_config or {}).get("poll_interval_seconds"),
                    error=str(exc),
                )

        self.db.commit()
        logger.debug("[WATCH] Polled %s calendar watch(es)", polled)
        return {"success": True, "polled": polled}

    return asyncio.run(_run())
