"""
Osprey event publisher.

Flushes pending outbox records to Osprey's transport layer.
MVP transport is an internal HTTP bridge; the interface is pluggable
for future Kafka/PubSub adapters without changing calling code.
"""

import logging
from typing import Optional, Protocol

from sqlalchemy.orm import Session

from modules.integrations.osprey.outbox_service import OutboxService

logger = logging.getLogger(__name__)


class TransportAdapter(Protocol):
    """Interface for Osprey transport backends."""

    def send(self, payload: dict) -> bool:
        """Deliver a serialized event payload. Returns True on success."""
        ...

    def healthy(self) -> bool:
        """Quick liveness probe for the transport."""
        ...


class InternalTransportAdapter:
    """MVP adapter: marks events as published locally (consumed via internal API)."""

    def send(self, payload: dict) -> bool:
        return True

    def healthy(self) -> bool:
        return True


class Publisher:
    """Flush pending outbox events through the configured transport."""

    def __init__(self, db: Session, transport: Optional[TransportAdapter] = None):
        self.db = db
        self.outbox = OutboxService(db)
        self.transport = transport or InternalTransportAdapter()

    def flush(self, *, limit: int = 100, ecosystem_id: Optional[int] = None) -> dict:
        """Process pending outbox entries.

        Returns summary dict with counts for published/failed/skipped.
        """
        pending = self.outbox.get_pending(limit=limit, ecosystem_id=ecosystem_id)
        stats = {"published": 0, "failed": 0, "total": len(pending)}

        for row in pending:
            try:
                success = self.transport.send(row.payload)
                if success:
                    self.outbox.mark_published(row.id)
                    stats["published"] += 1
                else:
                    self.outbox.mark_failed(row.id, "Transport returned failure")
                    stats["failed"] += 1
            except Exception as e:
                self.outbox.mark_failed(row.id, str(e))
                stats["failed"] += 1
                logger.warning("Failed to publish outbox event %s: %s", row.event_id, e)

        self.db.commit()
        return stats

    def is_healthy(self) -> bool:
        return self.transport.healthy()
