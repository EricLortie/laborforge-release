"""
Backfill Conversation activity fields from existing Message rows.

Why:
- New denormalized fields (Conversation.last_activity_at, last_message_at, etc.) are maintained
  automatically on new Message inserts.
- Existing databases need a one-time backfill so lists/schedulers can use these fields immediately.

Run inside the API container:
  docker exec -it laborforge-dev-api-1 python scripts/maintenance/backfill_conversation_activity_fields.py
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Conversation, Message

logger = logging.getLogger(__name__)


def _get_latest_message_id(db: Session, conversation_id: int) -> int | None:
    row = (
        db.query(Message.id)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .first()
    )
    return int(row[0]) if row else None


def main() -> None:
    db: Session = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        logger.info("Backfilling conversation activity fields at %s", now.isoformat())

        conv_ids = [int(r[0]) for r in db.query(Conversation.id).all()]
        updated = 0

        for conv_id in conv_ids:
            last_message_at = db.query(func.max(Message.created_at)).filter(Message.conversation_id == conv_id).scalar()
            last_user_message_at = (
                db.query(func.max(Message.created_at))
                .filter(Message.conversation_id == conv_id, Message.role == "user")
                .scalar()
            )
            last_assistant_message_at = (
                db.query(func.max(Message.created_at))
                .filter(Message.conversation_id == conv_id, Message.role == "assistant")
                .scalar()
            )
            last_message_id = _get_latest_message_id(db, conv_id)

            conv = db.query(Conversation).filter(Conversation.id == conv_id).first()
            if not conv:
                continue

            # Do not overwrite newer values.
            conv.last_message_at = conv.last_message_at or last_message_at
            conv.last_user_message_at = conv.last_user_message_at or last_user_message_at
            conv.last_assistant_message_at = conv.last_assistant_message_at or last_assistant_message_at
            conv.last_message_id = conv.last_message_id or last_message_id
            conv.last_activity_at = conv.last_activity_at or last_message_at or conv.updated_at

            updated += 1
            if updated % 250 == 0:
                db.commit()
                logger.info("Backfilled %s conversations...", updated)

        db.commit()
        logger.info("Backfill complete: %s conversations processed.", updated)
    finally:
        db.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()


