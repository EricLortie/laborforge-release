"""
On-Demand Processing Service

Unified service for triggering memory extraction, conversation summarization,
and content summarization based on ecosystem settings.

Ecosystem settings (cascaded via CascadingConfigManager):
- processing.memory.mode: "immediate" | "batch"
- processing.memory.threshold: int (messages before extraction)
- processing.conversation_summary.mode: "immediate" | "batch"
- processing.conversation_summary.inactivity_minutes: int
- processing.conversation_summary.min_messages: int
- processing.content_summary.mode: "immediate" | "batch"
"""

import logging
from typing import Optional, Dict, Any
from datetime import datetime, timezone, timedelta
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class OnDemandProcessingService:
    """
    Service for triggering on-demand processing tasks based on ecosystem settings.

    This service provides a unified interface for:
    - Memory extraction after conversations
    - Conversation summarization on inactivity
    - Content summarization after vectorization

    Each operation checks the ecosystem's processing mode setting before triggering.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._config_manager = None

    @property
    def config_manager(self):
        """Lazy-load config manager to avoid import cycles."""
        if self._config_manager is None:
            from modules.cascading_config import CascadingConfigManager
            self._config_manager = CascadingConfigManager(self.db)
        return self._config_manager

    def _get_nested_setting(self, settings: Dict[str, Any], path: str) -> Any:
        """
        Get a nested setting value using dot notation.

        Args:
            settings: The settings dict to search
            path: Dot-notation path like "processing.memory.mode"

        Returns:
            The value at the path, or None if not found
        """
        if not settings:
            return None

        keys = path.split(".")
        value = settings
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return None
        return value

    def get_processing_mode(self, processing_type: str) -> str:
        """
        Get the processing mode for a given type.

        Args:
            processing_type: One of "memory", "conversation_summary", "content_summary"

        Returns:
            "immediate" or "batch"
        """
        # Get the full processing config from ecosystem settings
        processing_config = self.config_manager.get_setting(
            self.ecosystem_id, "processing"
        ) or {}

        # Navigate to the specific type's mode
        type_config = processing_config.get(processing_type, {})
        mode = type_config.get("mode") if isinstance(type_config, dict) else None

        # Fall back to legacy settings for backward compatibility
        if mode is None:
            if processing_type == "memory":
                # Check legacy memory.extraction_mode
                memory_config = self.config_manager.get_setting(
                    self.ecosystem_id, "memory"
                ) or {}
                mode = memory_config.get("extraction_mode") if isinstance(memory_config, dict) else None

        return mode or "immediate"  # Default to immediate

    def get_processing_config(self, processing_type: str) -> Dict[str, Any]:
        """
        Get the full processing configuration for a given type.

        Args:
            processing_type: One of "memory", "conversation_summary", "content_summary"

        Returns:
            Dict with mode and type-specific settings
        """
        # Get the full processing config from ecosystem settings
        processing_config = self.config_manager.get_setting(
            self.ecosystem_id, "processing"
        ) or {}

        # Get type-specific config
        type_config = processing_config.get(processing_type, {})
        if not isinstance(type_config, dict):
            type_config = {}

        # Apply defaults
        defaults = {
            "memory": {"mode": "immediate", "threshold": 3, "min_save_importance": 0.6},
            "conversation_summary": {
                "mode": "immediate",
                "inactivity_minutes": 5,
                "min_messages": 2,
                # Require this many NEW messages since last summary to trigger re-summarization
                # Higher threshold = less frequent re-summaries = lower token cost
                "min_new_messages_for_resummary": 10,
            },
            "content_summary": {"mode": "immediate"}
        }

        return {**defaults.get(processing_type, {}), **type_config}

    def should_process_immediately(self, processing_type: str) -> bool:
        """Check if the given processing type should run immediately."""
        return self.get_processing_mode(processing_type) == "immediate"

    def trigger_memory_extraction(
        self,
        conversation_id: int,
        message_count: int = 0
    ) -> Dict[str, Any]:
        """
        Trigger memory extraction for a conversation if conditions are met.

        Args:
            conversation_id: ID of the conversation
            message_count: Number of messages since last extraction

        Returns:
            Dict with status and optional task details
        """
        if not self.should_process_immediately("memory"):
            return {"status": "skipped", "reason": "batch mode enabled"}

        config = self.get_processing_config("memory")
        threshold = config.get("threshold", 3)

        if message_count < threshold:
            return {
                "status": "skipped",
                "reason": f"below threshold ({message_count}/{threshold})"
            }

        try:
            from modules.tasks.memory_tasks import extract_single_conversation
            extract_single_conversation.delay(conversation_id)
            logger.info(
                f"[ON_DEMAND] Triggered memory extraction for conversation {conversation_id}"
            )
            return {"status": "triggered", "conversation_id": conversation_id}
        except Exception as e:
            logger.error(f"[ON_DEMAND] Memory extraction trigger failed: {e}")
            return {"status": "error", "error": str(e)}

    def trigger_conversation_summary(
        self,
        conversation_id: int,
        last_activity: Optional[datetime] = None,
        message_count: int = 0,
        force: bool = False
    ) -> Dict[str, Any]:
        """
        Trigger conversation summarization if conditions are met.

        Args:
            conversation_id: ID of the conversation
            last_activity: Timestamp of last activity (for inactivity check)
            message_count: Number of messages in conversation
            force: Skip mode and threshold checks

        Returns:
            Dict with status and optional task details
        """
        if not force and not self.should_process_immediately("conversation_summary"):
            return {"status": "skipped", "reason": "batch mode enabled"}

        config = self.get_processing_config("conversation_summary")
        min_messages = config.get("min_messages", 2)
        inactivity_minutes = config.get("inactivity_minutes", 5)

        if not force and message_count < min_messages:
            return {
                "status": "skipped",
                "reason": f"below message threshold ({message_count}/{min_messages})"
            }

        # Check inactivity window if last_activity provided
        if not force and last_activity:
            now = datetime.now(timezone.utc)
            if last_activity.tzinfo is None:
                last_activity = last_activity.replace(tzinfo=timezone.utc)
            inactive_for = (now - last_activity).total_seconds() / 60

            if inactive_for < inactivity_minutes:
                return {
                    "status": "skipped",
                    "reason": f"not inactive long enough ({inactive_for:.1f}/{inactivity_minutes} min)"
                }

        # DEDUPLICATION: Check if this conversation should be summarized
        # This prevents triggering workflows for system conversations or already-summarized ones
        try:
            from modules.models import Summary, Conversation

            # Get the conversation
            conversation = self.db.query(Conversation).filter(
                Conversation.id == conversation_id
            ).first()

            if not conversation:
                return {"status": "skipped", "reason": "conversation not found"}

            # Skip workflow-created conversations to prevent feedback loops
            # These are created by workflows calling agents and should not be summarized
            operational_prefixes = (
                "Workflow agent call:",
                "Workflow multi-agent",
                "Auto-summarize",
                "Invocation:",
                "Summarization Session:",
                "Ecosystem startup bootstrap",
                "Create initial public post",
                "Initialize The Town Square",
                "One-off:",
            )
            title = conversation.title or ""
            if title.startswith(operational_prefixes) or conversation.conversation_type == "journal":
                logger.debug(
                    f"[ON_DEMAND] Skipping system conversation {conversation_id}: {conversation.title[:50]}"
                )
                return {"status": "skipped", "reason": "system/journal/operational conversation"}

            # Also skip if conversation has a workflow_id (was created by a workflow)
            if conversation.workflow_id is not None:
                logger.debug(
                    f"[ON_DEMAND] Skipping workflow-created conversation {conversation_id}"
                )
                return {"status": "skipped", "reason": "workflow-created conversation"}

            # Check for existing summary
            existing_summary = self.db.query(Summary).filter(
                Summary.subject_type == "conversation",
                Summary.subject_id == conversation_id,
                Summary.status != "archived",
            ).first()

            if existing_summary:
                current_msg_count = conversation.message_count or message_count
                min_new_messages = config.get("min_new_messages_for_resummary", 10)

                # Get the message count from when the summary was created
                # Check conversation_metadata.summarization.message_count_at_summary first
                # (set by upsert_conversation_summarization_status tool in workflow)
                # Then fall back to Summary.extended_data.message_count
                conv_meta = conversation.conversation_metadata or {}
                summarization_meta = conv_meta.get("summarization", {}) if isinstance(conv_meta, dict) else {}
                last_summary_msg_count = (
                    summarization_meta.get("message_count_at_summary")
                    if isinstance(summarization_meta, dict) else None
                )
                if last_summary_msg_count is None:
                    # Fallback to extended_data on Summary
                    last_summary_msg_count = existing_summary.extended_data.get(
                        "message_count"
                    ) if existing_summary.extended_data else None

                if last_summary_msg_count is not None:
                    # We have a message count - use it to check for new messages
                    new_messages = current_msg_count - last_summary_msg_count
                    if new_messages < min_new_messages:
                        logger.debug(
                            f"[ON_DEMAND] Skipping conversation {conversation_id}: "
                            f"not enough new messages ({new_messages}/{min_new_messages} required)"
                        )
                        return {
                            "status": "skipped",
                            "reason": f"not enough new messages for re-summary ({new_messages}/{min_new_messages})",
                            "summary_id": existing_summary.id
                        }
                else:
                    # No message count in summary - fall back to timestamp check
                    conv_last_activity = (
                        conversation.last_activity_at or
                        conversation.last_message_at or
                        conversation.updated_at
                    )

                    if conv_last_activity and conv_last_activity.tzinfo is None:
                        conv_last_activity = conv_last_activity.replace(tzinfo=timezone.utc)

                    summary_time = existing_summary.updated_at or existing_summary.created_at
                    if summary_time and summary_time.tzinfo is None:
                        summary_time = summary_time.replace(tzinfo=timezone.utc)

                    # Skip if summary is newer than last activity
                    if summary_time and conv_last_activity and summary_time >= conv_last_activity:
                        logger.debug(
                            f"[ON_DEMAND] Skipping conversation {conversation_id}: "
                            f"already summarized (no message count, using timestamp)"
                        )
                        return {
                            "status": "skipped",
                            "reason": "already summarized since last activity",
                            "summary_id": existing_summary.id
                        }

        except Exception as e:
            # Don't fail the trigger on deduplication check errors - just log and continue
            logger.warning(f"[ON_DEMAND] Deduplication check failed for conversation {conversation_id}: {e}")

        # Check for in-flight workflow to prevent race with bootstrap/API triggers
        try:
            from modules.tasks.summary_bootstrap_tasks import _has_recent_workflow_inflight
            if _has_recent_workflow_inflight(
                self.db,
                ecosystem_id=self.ecosystem_id,
                workflow_slug="conversation-analysis",
                key="conversation_id",
                key_value=conversation_id,
            ):
                logger.debug(
                    f"[ON_DEMAND] Skipping conversation {conversation_id}: workflow already in-flight"
                )
                return {"status": "skipped", "reason": "workflow already in-flight"}
        except Exception as e:
            # Don't fail on in-flight check errors - just log and continue
            logger.debug(f"[ON_DEMAND] In-flight check failed for conversation {conversation_id}: {e}")

        try:
            from modules.services.summary_dedupe_service import reserve_summarization_work
            from modules.tasks.summary_tasks import summarize_conversation

            reservation = reserve_summarization_work(
                self.db,
                subject_type="conversation",
                subject_id=conversation_id,
                ecosystem_id=self.ecosystem_id,
                trigger_source="on_demand_conversation_summary",
                force_refresh=force,
                extra={"message_count": int(message_count or 0)},
            )
            if not reservation.should_queue:
                self.db.commit()
                return {
                    "status": "skipped" if reservation.status != "already_queued" else "triggered",
                    "reason": reservation.message,
                    "summary_id": reservation.summary_id,
                }
            self.db.commit()

            summarize_conversation.delay(conversation_id, self.ecosystem_id)
            logger.info(
                f"[ON_DEMAND] Triggered conversation summary for {conversation_id}"
            )
            return {"status": "triggered", "conversation_id": conversation_id}
        except Exception as e:
            logger.error(f"[ON_DEMAND] Conversation summary trigger failed: {e}")
            return {"status": "error", "error": str(e)}

    def trigger_content_summary(
        self,
        content_id: int,
        content_title: str = None,
        content_type: str = None,
        chunk_count: int = 0,
        collection_name: str = None,
        force: bool = False
    ) -> Dict[str, Any]:
        """
        Trigger content/document summarization if conditions are met.

        Args:
            content_id: ID of the content
            content_title: Title of the document
            content_type: MIME type
            chunk_count: Number of chunks created
            collection_name: Vector collection name
            force: Skip mode check

        Returns:
            Dict with status and optional task details
        """
        if not force and not self.should_process_immediately("content_summary"):
            return {"status": "skipped", "reason": "batch mode enabled"}

        # Skip if no chunks were created
        if chunk_count == 0:
            return {"status": "skipped", "reason": "no chunks created"}

        # Check for existing summary (unless force)
        if not force:
            try:
                from modules.models import Summary
                existing = self.db.query(Summary).filter(
                    Summary.subject_type == "document",
                    Summary.subject_id == content_id,
                    Summary.status != "archived",
                ).first()
                if existing:
                    logger.debug(
                        f"[ON_DEMAND] Skipping content {content_id}: already summarized"
                    )
                    return {
                        "status": "skipped",
                        "reason": "already summarized",
                        "summary_id": existing.id
                    }
            except Exception as e:
                logger.debug(f"[ON_DEMAND] Summary check failed for content {content_id}: {e}")

        # Check for in-flight workflow to prevent race with bootstrap/API triggers
        try:
            from modules.tasks.summary_bootstrap_tasks import _has_recent_workflow_inflight
            if _has_recent_workflow_inflight(
                self.db,
                ecosystem_id=self.ecosystem_id,
                workflow_slug="document-summarization",
                key="content_id",
                key_value=content_id,
            ):
                logger.debug(
                    f"[ON_DEMAND] Skipping content {content_id}: workflow already in-flight"
                )
                return {"status": "skipped", "reason": "workflow already in-flight"}
        except Exception as e:
            logger.debug(f"[ON_DEMAND] In-flight check failed for content {content_id}: {e}")

        try:
            from modules.services.summary_dedupe_service import reserve_summarization_work
            from modules.tasks.summary_tasks import summarize_document

            reservation = reserve_summarization_work(
                self.db,
                subject_type="document",
                subject_id=content_id,
                ecosystem_id=self.ecosystem_id,
                trigger_source="on_demand_content_summary",
                force_refresh=force,
                extra={"content_title": content_title, "chunk_count": int(chunk_count or 0)},
            )
            if not reservation.should_queue:
                self.db.commit()
                return {
                    "status": "skipped" if reservation.status != "already_queued" else "triggered",
                    "reason": reservation.message,
                    "summary_id": reservation.summary_id,
                }
            self.db.commit()

            summarize_document.delay(
                content_id=content_id,
                ecosystem_id=self.ecosystem_id,
                content_title=content_title,
                content_type=content_type,
                chunk_count=chunk_count,
                collection_name=collection_name
            )
            logger.info(f"[ON_DEMAND] Triggered content summary for {content_id}")
            return {"status": "triggered", "content_id": content_id}
        except Exception as e:
            logger.error(f"[ON_DEMAND] Content summary trigger failed: {e}")
            return {"status": "error", "error": str(e)}


def get_on_demand_service(db: Session, ecosystem_id: int) -> OnDemandProcessingService:
    """Factory function to create OnDemandProcessingService."""
    return OnDemandProcessingService(db, ecosystem_id)


def trigger_conversation_processing(
    db: Session,
    conversation_id: int,
    ecosystem_id: int,
    message_count: int = 0,
    last_activity: Optional[datetime] = None
) -> Dict[str, Any]:
    """
    Convenience function to trigger all conversation-related processing.

    Triggers both memory extraction and conversation summarization
    based on ecosystem settings.

    Args:
        db: Database session
        conversation_id: ID of the conversation
        ecosystem_id: Ecosystem ID
        message_count: Number of messages
        last_activity: Last activity timestamp

    Returns:
        Dict with results for each processing type
    """
    service = OnDemandProcessingService(db, ecosystem_id)

    results = {
        "memory": service.trigger_memory_extraction(conversation_id, message_count),
        "summary": service.trigger_conversation_summary(
            conversation_id,
            last_activity=last_activity,
            message_count=message_count
        )
    }

    return results


def on_conversation_end(
    db: Session,
    conversation_id: int,
    ecosystem_id: int,
    message_count: int = 0
) -> Dict[str, Any]:
    """
    Hook to call when a conversation ends (user disconnects, session closes, etc.).

    This immediately triggers summarization regardless of inactivity timer,
    since we know the conversation has ended.

    Args:
        db: Database session
        conversation_id: ID of the conversation
        ecosystem_id: Ecosystem ID
        message_count: Number of messages in conversation

    Returns:
        Dict with trigger results
    """
    service = OnDemandProcessingService(db, ecosystem_id)

    if not service.should_process_immediately("conversation_summary"):
        return {"status": "skipped", "reason": "batch mode enabled"}

    config = service.get_processing_config("conversation_summary")
    min_messages = config.get("min_messages", 2)

    if message_count < min_messages:
        return {
            "status": "skipped",
            "reason": f"below message threshold ({message_count}/{min_messages})"
        }

    # Force trigger since conversation explicitly ended
    return service.trigger_conversation_summary(
        conversation_id,
        message_count=message_count,
        force=True
    )


def schedule_inactivity_check(conversation_id: int, ecosystem_id: int, delay_seconds: int = 300):
    """
    Schedule an inactivity check for a conversation.

    This can be called after each message to reset the inactivity timer.
    When the timer fires, it will check if the conversation is still inactive
    and trigger summarization if so.

    Args:
        conversation_id: ID of the conversation
        ecosystem_id: Ecosystem ID
        delay_seconds: Seconds to wait before checking (default 5 minutes)
    """
    try:
        from modules.tasks.summary_tasks import check_conversation_inactivity
        check_conversation_inactivity.apply_async(
            args=[conversation_id, ecosystem_id],
            countdown=delay_seconds
        )
        logger.debug(
            f"[ON_DEMAND] Scheduled inactivity check for conversation {conversation_id} "
            f"in {delay_seconds}s"
        )
    except Exception as e:
        logger.debug(f"[ON_DEMAND] Failed to schedule inactivity check: {e}")
