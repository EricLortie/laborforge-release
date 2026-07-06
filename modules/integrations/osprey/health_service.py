"""
Osprey health service.

Provides transport liveness, outbox backlog, and verdict ingest metrics.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from modules.integrations.osprey.outbox_service import OutboxService
from modules.integrations.osprey.publisher import InternalTransportAdapter
from modules.models import OspreyVerdict

logger = logging.getLogger(__name__)


class HealthService:
    """Health metrics for Osprey integration."""

    def __init__(self, db: Session):
        self.db = db
        self._outbox = OutboxService(db)
        self._transport = InternalTransportAdapter()

    def get_health(self, ecosystem_id: Optional[int] = None) -> dict:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        verdict_query = self.db.query(OspreyVerdict).filter(OspreyVerdict.created_at >= cutoff)
        if ecosystem_id is not None:
            verdict_query = verdict_query.filter(OspreyVerdict.ecosystem_id == ecosystem_id)
        verdict_count = verdict_query.count()

        return {
            "transport_healthy": self._transport.healthy(),
            "outbox_pending": self._outbox.get_backlog_count(ecosystem_id=ecosystem_id),
            "outbox_due": self._outbox.get_due_backlog_count(ecosystem_id=ecosystem_id),
            "verdict_count_24h": verdict_count,
        }

    def is_healthy(self) -> bool:
        try:
            return self._transport.healthy()
        except Exception:
            return False
