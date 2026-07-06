"""
Transactional outbox service for Osprey events.

Writes OspreyEventV1 records into the outbox table within the caller's
DB transaction. A separate publisher task flushes pending records.

Design constraints:
- Outbox writes participate in the caller's transaction (no separate commit).
- Events are deduplicated by (ecosystem_id, event_id).
- Retry scheduling uses exponential backoff with configurable caps.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from sqlalchemy.orm import Session

from modules.integrations.osprey.contracts import OspreyEventV1
from modules.models import OspreyEventOutbox

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
BASE_BACKOFF_SECONDS = 30


def _next_attempt_at(attempt_count: int) -> datetime:
    delay = BASE_BACKOFF_SECONDS * (2 ** attempt_count)
    return datetime.now(timezone.utc) + timedelta(seconds=min(delay, 3600))


class OutboxService:
    """Write and manage Osprey outbox entries."""

    def __init__(self, db: Session):
        self.db = db

    def enqueue(self, event: OspreyEventV1) -> OspreyEventOutbox:
        """Persist an event into the outbox within the current transaction.

        Returns the created outbox row. The caller is responsible for
        committing the transaction (or relying on request-scoped commit).
        """
        existing = (
            self.db.query(OspreyEventOutbox)
            .filter(
                OspreyEventOutbox.ecosystem_id == event.tenant.ecosystem_id,
                OspreyEventOutbox.event_id == event.event_id,
            )
            .first()
        )
        if existing:
            logger.debug("Outbox event %s already exists for ecosystem %s", event.event_id, event.tenant.ecosystem_id)
            return existing

        row = OspreyEventOutbox(
            event_id=event.event_id,
            ecosystem_id=event.tenant.ecosystem_id,
            correlation_id=event.correlation_id,
            event_type=event.action.type,
            payload=event.model_dump(mode="json"),
            publish_status="pending",
            attempt_count=0,
            next_attempt_at=datetime.now(timezone.utc),
        )
        self.db.add(row)
        self.db.flush()
        return row

    def get_pending(self, *, limit: int = 100, ecosystem_id: Optional[int] = None) -> List[OspreyEventOutbox]:
        """Fetch outbox entries ready for publishing."""
        now = datetime.now(timezone.utc)
        query = (
            self.db.query(OspreyEventOutbox)
            .filter(
                OspreyEventOutbox.publish_status == "pending",
                OspreyEventOutbox.attempt_count < MAX_ATTEMPTS,
                OspreyEventOutbox.next_attempt_at <= now,
            )
            .order_by(OspreyEventOutbox.created_at)
        )
        if ecosystem_id is not None:
            query = query.filter(OspreyEventOutbox.ecosystem_id == ecosystem_id)
        return query.limit(limit).all()

    def mark_published(self, outbox_id: int) -> None:
        row = self.db.query(OspreyEventOutbox).get(outbox_id)
        if row:
            row.publish_status = "published"
            row.last_error = None
            self.db.flush()

    def mark_failed(self, outbox_id: int, error: str) -> None:
        row = self.db.query(OspreyEventOutbox).get(outbox_id)
        if not row:
            return
        row.attempt_count += 1
        row.last_error = error[:2000] if error else None
        if row.attempt_count >= MAX_ATTEMPTS:
            row.publish_status = "dead_letter"
            logger.warning("Outbox event %s dead-lettered after %d attempts", row.event_id, row.attempt_count)
        else:
            row.next_attempt_at = _next_attempt_at(row.attempt_count)
        self.db.flush()

    def get_backlog_count(self, ecosystem_id: Optional[int] = None) -> int:
        query = self.db.query(OspreyEventOutbox).filter(OspreyEventOutbox.publish_status == "pending")
        if ecosystem_id is not None:
            query = query.filter(OspreyEventOutbox.ecosystem_id == ecosystem_id)
        return query.count()

    def get_due_backlog_count(self, ecosystem_id: Optional[int] = None) -> int:
        """Count pending outbox entries that are eligible to flush now."""
        now = datetime.now(timezone.utc)
        query = self.db.query(OspreyEventOutbox).filter(
            OspreyEventOutbox.publish_status == "pending",
            OspreyEventOutbox.attempt_count < MAX_ATTEMPTS,
            OspreyEventOutbox.next_attempt_at <= now,
        )
        if ecosystem_id is not None:
            query = query.filter(OspreyEventOutbox.ecosystem_id == ecosystem_id)
        return query.count()
