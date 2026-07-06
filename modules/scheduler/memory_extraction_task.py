"""
Scheduled Memory Extraction Task

Batch processes pending memory extractions every 15 minutes.
More efficient than per-turn extraction:
- Lower LLM API costs
- Better extraction quality (more context)
- No impact on conversation responsiveness
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, func

logger = logging.getLogger(__name__)

# Maximum number of extraction errors before marking as permanently failed
# Prevents infinite retry loops when there's a persistent non-config error
MAX_EXTRACTION_ERRORS = 5


async def extract_conversation_memories(
    db: Session,
    conversation_id: int,
    min_messages: int = 3
) -> Tuple[bool, int, Optional[str]]:
    """
    Extract memories from a single conversation.

    This is the shared extraction logic used by both immediate (Celery task)
    and batch (scheduled) extraction flows.

    Args:
        db: Database session
        conversation_id: ID of the conversation to extract from
        min_messages: Minimum messages required for extraction

    Returns:
        Tuple of (success, memories_extracted, error_message)
    """
    from modules.models import MemoryExtractionTracking, Message, Conversation
    from modules.conversations.memory_extractor import get_memory_extractor, MemoryExtractionConfigError

    # Get tracking record with row-level lock to prevent race conditions
    # Two concurrent workers checking the same conversation would both see
    # "pending" status without this lock, causing duplicate extractions
    try:
        tracking = db.query(MemoryExtractionTracking).filter(
            MemoryExtractionTracking.conversation_id == conversation_id
        ).with_for_update(nowait=True).first()
    except Exception as lock_error:
        # Another worker has the lock - this is expected in concurrent scenarios
        # Log at debug level since it's normal behavior
        logger.debug(
            f"Could not acquire lock for conversation {conversation_id}: {lock_error}"
        )
        return True, 0, "Extraction in progress by another worker"

    if not tracking:
        return False, 0, "No tracking record found"

    # Check if already being processed (now atomic with the lock)
    if tracking.extraction_status == "extracting":
        return True, 0, "Already extracting"

    # Mark as extracting (still under lock)
    tracking.extraction_status = "extracting"
    tracking.updated_at = func.now()
    db.commit()

    try:
        # Get conversation
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id
        ).first()

        if not conversation:
            tracking.extraction_status = "failed"
            tracking.last_error = "Conversation not found"
            tracking.error_count += 1
            db.commit()
            return False, 0, "Conversation not found"

        # Get messages since last extraction
        query = db.query(Message).filter(
            Message.conversation_id == conversation_id
        )

        if tracking.last_extracted_message_id:
            query = query.filter(Message.id > tracking.last_extracted_message_id)

        messages = query.order_by(Message.created_at).all()

        if len(messages) < min_messages:
            tracking.extraction_status = "completed"
            tracking.messages_since_extraction = len(messages)
            db.commit()
            return True, 0, f"Insufficient messages ({len(messages)}/{min_messages})"

        # Get memory extractor and extract
        extractor = get_memory_extractor(db)
        memory_ids = await extractor.extract_from_conversation(
            conversation=conversation,
            messages=messages,
            min_messages=min_messages
        )

        # Update tracking on success
        tracking.extraction_status = "completed"
        tracking.last_extraction_at = func.now()
        tracking.messages_since_extraction = 0
        tracking.error_count = 0
        tracking.last_error = None

        if messages:
            tracking.last_extracted_message_id = messages[-1].id

        db.commit()

        logger.info(
            f"Extracted {len(memory_ids)} memories from conversation "
            f"{conversation_id} ({len(messages)} messages)"
        )

        return True, len(memory_ids), None

    except MemoryExtractionConfigError as e:
        # Config errors won't be fixed by retry
        tracking.extraction_status = "failed"
        tracking.last_error = f"CONFIG_ERROR: {str(e)[:450]}"
        tracking.error_count += 1
        tracking.updated_at = func.now()
        db.commit()
        return False, 0, f"Config error: {e}"

    except Exception as e:
        tracking.error_count += 1
        tracking.last_error = str(e)[:500]
        tracking.updated_at = func.now()

        # Check if we've exceeded max errors - mark as failed to prevent infinite loops
        if tracking.error_count >= MAX_EXTRACTION_ERRORS:
            tracking.extraction_status = "failed"
            tracking.last_error = f"MAX_ERRORS_EXCEEDED ({tracking.error_count}): {str(e)[:400]}"
            logger.error(
                f"Memory extraction for conversation {conversation_id} failed permanently "
                f"after {tracking.error_count} errors. Last error: {e}"
            )
        else:
            # Reset to pending for retry
            tracking.extraction_status = "pending"
            logger.warning(
                f"Memory extraction for conversation {conversation_id} failed "
                f"(attempt {tracking.error_count}/{MAX_EXTRACTION_ERRORS}): {e}"
            )

        db.commit()
        return False, 0, str(e)


class ScheduledMemoryExtractor:
    """
    Scheduled batch memory extraction service.
    
    Processes conversations with pending memory extractions in batches.
    Runs every 15 minutes via APScheduler.
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    async def process_pending_extractions(self, batch_size: int = 20, ecosystem_id: int = None) -> Dict[str, Any]:
        """
        Process conversations with pending memory extractions.

        Workflow:
        1. Find conversations with ≥3 new messages
        2. Extract memories for each conversation (batch LLM calls)
        3. Update tracking status
        4. Handle errors gracefully

        Args:
            batch_size: Maximum number of conversations to process per run
            ecosystem_id: If provided, only process conversations in this ecosystem

        Returns:
            Dict with processing statistics
        """
        from modules.models import MemoryExtractionTracking
        from sqlalchemy import desc

        stats = {
            "processed": 0,
            "succeeded": 0,
            "failed": 0,
            "memories_extracted": 0,
            "ecosystem_id": ecosystem_id,
            "start_time": datetime.now(timezone.utc)
        }

        try:
            # Find conversations pending extraction (≥3 messages)
            query = self.db.query(MemoryExtractionTracking).filter(
                and_(
                    MemoryExtractionTracking.extraction_status == "pending",
                    MemoryExtractionTracking.messages_since_extraction >= 3
                )
            )

            # Filter by ecosystem if provided (required for tenant isolation)
            if ecosystem_id is not None:
                query = query.filter(MemoryExtractionTracking.ecosystem_id == ecosystem_id)

            pending = query.order_by(
                desc(MemoryExtractionTracking.messages_since_extraction)
            ).limit(batch_size).all()

            if not pending:
                logger.debug("No conversations pending memory extraction")
                return stats

            logger.info(f"Processing {len(pending)} conversations for memory extraction")

            for tracking in pending:
                stats["processed"] += 1

                # Use shared extraction helper
                success, memories_count, error = await extract_conversation_memories(
                    self.db,
                    tracking.conversation_id,
                    min_messages=3
                )

                if success:
                    stats["succeeded"] += 1
                    stats["memories_extracted"] += memories_count
                else:
                    stats["failed"] += 1
                    if error:
                        logger.warning(f"Extraction failed for {tracking.conversation_id}: {error}")

            # Calculate duration
            stats["duration_seconds"] = (datetime.now(timezone.utc) - stats["start_time"]).total_seconds()

            logger.info(
                f"Memory extraction batch complete: "
                f"{stats['succeeded']}/{stats['processed']} succeeded, "
                f"{stats['memories_extracted']} memories extracted, "
                f"{stats['duration_seconds']:.2f}s"
            )

            return stats

        except Exception as e:
            logger.error(f"Error in scheduled memory extraction: {e}", exc_info=True)
            stats["error"] = str(e)
            return stats


# Module-level job function (moved out of register function for APScheduler serialization)
_db_session_factory = None

async def extraction_job():
    """
    Job wrapper that creates a database session.
    
    Must be at module level for APScheduler serialization.
    """
    if _db_session_factory is None:
        logger.error("Database session factory not initialized")
        return
        
    db = _db_session_factory()
    try:
        extractor = ScheduledMemoryExtractor(db)
        stats = await extractor.process_pending_extractions(batch_size=20)
        
        if stats.get("error"):
            logger.error(f"Memory extraction batch failed: {stats['error']}")
        elif stats["processed"] > 0:
            logger.info(
                f"Memory extraction batch: {stats['succeeded']}/{stats['processed']} succeeded, "
                f"{stats['memories_extracted']} memories extracted"
            )
    finally:
        db.close()


# NOTE: APScheduler registration removed - this task now runs via Celery Beat:
# - memory-extraction-every-15-minutes (every 15 minutes)
# See modules/celery_app.py beat_schedule for configuration.


# Public API
__all__ = [
    "ScheduledMemoryExtractor",
    "extraction_job",
]

