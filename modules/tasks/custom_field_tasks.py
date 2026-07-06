"""
Custom Field Tasks

Background tasks for:
- Extracting custom field values from conversations (LLM-based)
- Cleanup of old audit logs
- Backfilling extraction tracking
"""
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional, List

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.tasks.base import DatabaseTask, acquire_task_lock, release_task_lock

logger = logging.getLogger(__name__)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.custom_field_tasks.extract_custom_fields',
    max_retries=2,
    soft_time_limit=300,  # 5 minutes
    time_limit=360  # 6 minutes
)
def extract_custom_fields(self) -> Dict[str, Any]:
    """
    Extract custom field values from recent conversations.

    Runs every 15 minutes via Celery Beat.
    Uses LLM to analyze conversations and extract custom field values
    based on field extraction hints.

    LLM Priority: NORMAL (via 'default' queue)
    """
    # A1: skip cheaply when the shared LLM backbone is account-down.
    from modules.tasks._llm_gate import skip_if_backbone_down
    _gate = skip_if_backbone_down("CUSTOM_FIELDS.extract_custom_fields")
    if _gate is not None:
        return _gate

    from modules.launch.convergence_policy import evaluate_launch_convergence

    conv = evaluate_launch_convergence(self.db, "autonomous")
    if not conv.allowed:
        return {
            "skipped": True,
            "deferred": True,
            "reason": conv.reason,
            "message": conv.message,
            "resume_after_seconds": conv.resume_after_seconds,
        }

    lock_acquired, lock_key = acquire_task_lock("extract_custom_fields", ttl=900)
    if not lock_acquired:
        logger.info("[CUSTOM_FIELDS] Task already running, skipping (lock held)")
        return {"skipped": True, "reason": "lock_held"}

    with celery_llm_priority_context('default'):
        try:
            logger.info("[CUSTOM_FIELDS] Starting custom field extraction task")

            from modules.models import Ecosystem, CustomFieldExtractionTracking
            from sqlalchemy import and_

            # Get all active ecosystems
            ecosystems = self.db.query(Ecosystem).filter(
                Ecosystem.is_active == True  # noqa: E712
            ).all()

            total_stats = {
                'ecosystems_processed': 0,
                'conversations_processed': 0,
                'fields_extracted': 0,
                'succeeded': 0,
                'failed': 0,
                'errors': []
            }

            for ecosystem in ecosystems:
                try:
                    logger.info(f"[CUSTOM_FIELDS] Processing ecosystem {ecosystem.id}: {ecosystem.name}")

                    # Get conversations pending extraction for this ecosystem
                    pending = self.db.query(CustomFieldExtractionTracking).filter(
                        and_(
                            CustomFieldExtractionTracking.ecosystem_id == ecosystem.id,
                            CustomFieldExtractionTracking.extraction_status.in_(['pending', 'failed']),
                            CustomFieldExtractionTracking.extraction_enabled == True,  # noqa: E712
                            CustomFieldExtractionTracking.messages_since_extraction >= 3,
                        )
                    ).order_by(
                        CustomFieldExtractionTracking.extraction_priority,
                        CustomFieldExtractionTracking.updated_at
                    ).limit(10).all()

                    for tracking in pending:
                        try:
                            result = asyncio.run(_extract_conversation_fields(
                                self.db,
                                tracking.conversation_id,
                                ecosystem.id,
                            ))

                            if result['success']:
                                tracking.extraction_status = 'completed'
                                tracking.last_extraction_at = datetime.now(timezone.utc)
                                tracking.total_extractions += 1
                                tracking.fields_extracted += result.get('fields_count', 0)
                                tracking.messages_since_extraction = 0
                                tracking.error_count = 0
                                tracking.last_error = None

                                total_stats['fields_extracted'] += result.get('fields_count', 0)
                                total_stats['succeeded'] += 1
                            else:
                                tracking.extraction_status = 'failed'
                                tracking.error_count += 1
                                tracking.last_error = result.get('error', 'Unknown error')
                                total_stats['failed'] += 1

                            total_stats['conversations_processed'] += 1

                        except Exception as e:
                            logger.error(f"[CUSTOM_FIELDS] Error extracting conversation {tracking.conversation_id}: {e}")
                            tracking.extraction_status = 'failed'
                            tracking.error_count += 1
                            tracking.last_error = str(e)
                            total_stats['failed'] += 1

                    self.db.commit()
                    total_stats['ecosystems_processed'] += 1

                except Exception as e:
                    logger.error(f"[CUSTOM_FIELDS] Error processing ecosystem {ecosystem.id}: {e}")
                    total_stats['errors'].append(f"Ecosystem {ecosystem.id}: {str(e)}")

            logger.info(
                f"[CUSTOM_FIELDS] Extraction completed: "
                f"Ecosystems: {total_stats['ecosystems_processed']}, "
                f"Processed: {total_stats['conversations_processed']}, "
                f"Fields: {total_stats['fields_extracted']}, "
                f"Succeeded: {total_stats['succeeded']}, "
                f"Failed: {total_stats['failed']}"
            )

            return {
                'success': len(total_stats['errors']) == 0,
                **total_stats
            }

        except Exception as e:
            logger.error(f"[CUSTOM_FIELDS] Extraction task failed: {e}")
            logger.exception("Full traceback:")
            raise self.retry(exc=e)

        finally:
            release_task_lock(lock_key)


async def _extract_conversation_fields(
    db,
    conversation_id: int,
    ecosystem_id: int,
) -> Dict[str, Any]:
    """
    Extract custom fields from a single conversation using LLM.

    Args:
        db: Database session
        conversation_id: Conversation to extract from
        ecosystem_id: Ecosystem ID

    Returns:
        Dict with extraction results
    """
    from modules.models import Conversation, Message, Agent
    from modules.custom_fields import CustomFieldService

    try:
        # Get conversation with messages
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id
        ).first()

        if not conversation:
            return {'success': False, 'error': 'Conversation not found'}

        # Get extraction hints for conversation entity type
        service = CustomFieldService(db, ecosystem_id)
        hints = service.get_extraction_hints('conversation')

        if not hints:
            return {'success': True, 'fields_count': 0, 'message': 'No extractable fields'}

        # Get recent messages
        messages = db.query(Message).filter(
            Message.conversation_id == conversation_id
        ).order_by(Message.created_at.desc()).limit(20).all()

        if len(messages) < 3:
            return {'success': True, 'fields_count': 0, 'message': 'Insufficient messages'}

        # Get agent for LLM call
        agent = db.query(Agent).filter(
            Agent.id == conversation.agent_id
        ).first()

        if not agent:
            return {'success': False, 'error': 'Agent not found'}

        # Build extraction prompt
        messages_text = "\n".join([
            f"[{m.role}]: {m.content}"
            for m in reversed(messages)
            if m.content
        ])

        field_descriptions = "\n".join([
            f"- {h['field_name']} ({h['field_type']}): {h['extraction_hint']}"
            + (f" Options: {h['options']}" if h.get('options') else "")
            for h in hints
        ])

        prompt = f"""Analyze this conversation and extract the following custom field values.

FIELDS TO EXTRACT:
{field_descriptions}

CONVERSATION:
{messages_text}

Respond with a JSON object containing only the fields you can confidently extract.
Example: {{"field_name": "extracted_value"}}
If you cannot determine a value, omit that field from the response.
"""

        # Call LLM for extraction
        from modules.providers.factory import get_llm_client

        llm = get_llm_client(
            db=db,
            ecosystem_id=ecosystem_id,
            agent_id=agent.id,
            purpose="custom_field_extraction",
        )

        response = await llm.agenerate([[{"role": "user", "content": prompt}]])

        if not response.generations or not response.generations[0]:
            return {'success': False, 'error': 'No LLM response'}

        # Parse response
        import json
        response_text = response.generations[0][0].text.strip()

        # Extract JSON from response
        try:
            # Handle markdown code blocks
            if "```json" in response_text:
                response_text = response_text.split("```json")[1].split("```")[0]
            elif "```" in response_text:
                response_text = response_text.split("```")[1].split("```")[0]

            extracted = json.loads(response_text.strip())
        except json.JSONDecodeError:
            logger.warning(f"[CUSTOM_FIELDS] Failed to parse LLM response: {response_text[:200]}")
            return {'success': False, 'error': 'Failed to parse LLM response'}

        # Set extracted values
        fields_count = 0
        for field_name, value in extracted.items():
            if value is not None:
                success, error = service.set_field_value(
                    entity_type='conversation',
                    entity_id=conversation_id,
                    field_name=field_name,
                    value=value,
                    change_source='llm_extraction',
                    skip_rate_limit=True,  # LLM extraction skips rate limits
                )
                if success:
                    fields_count += 1
                else:
                    logger.warning(f"[CUSTOM_FIELDS] Failed to set {field_name}: {error}")

        db.commit()

        return {
            'success': True,
            'fields_count': fields_count,
            'extracted': list(extracted.keys()),
        }

    except Exception as e:
        logger.error(f"[CUSTOM_FIELDS] Extraction error for conversation {conversation_id}: {e}")
        return {'success': False, 'error': str(e)}


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.custom_field_tasks.extract_single_conversation_fields',
    max_retries=2,
    soft_time_limit=60,
    time_limit=90
)
def extract_single_conversation_fields(self, conversation_id: int) -> Dict[str, Any]:
    """
    Extract custom fields from a single conversation immediately.

    Triggered after conversation ends or on-demand.
    """
    with celery_llm_priority_context('default'):
        try:
            logger.info(f"[CUSTOM_FIELDS] Starting immediate extraction for conversation {conversation_id}")

            from modules.models import Conversation

            conversation = self.db.query(Conversation).filter(
                Conversation.id == conversation_id
            ).first()

            if not conversation:
                return {'success': False, 'error': 'Conversation not found'}

            result = asyncio.run(_extract_conversation_fields(
                self.db,
                conversation_id,
                conversation.ecosystem_id,
            ))

            if result['success']:
                logger.info(
                    f"[CUSTOM_FIELDS] Immediate extraction complete: "
                    f"conversation {conversation_id}, {result.get('fields_count', 0)} fields"
                )
            else:
                logger.warning(f"[CUSTOM_FIELDS] Extraction failed for {conversation_id}: {result.get('error')}")

            return result

        except Exception as e:
            logger.error(f"[CUSTOM_FIELDS] Immediate extraction failed for conversation {conversation_id}: {e}")
            raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.custom_field_tasks.cleanup_audit_logs',
    max_retries=1,
    soft_time_limit=1800,  # 30 minutes
    time_limit=1900
)
def cleanup_audit_logs(self) -> Dict[str, Any]:
    """
    Clean up old custom field audit logs.

    Runs daily to remove audit logs older than retention period.
    Default retention: 90 days (configurable per ecosystem).

    LLM Priority: LOW (no LLM calls)
    """
    try:
        logger.info("[CUSTOM_FIELDS] Starting audit log cleanup task")

        from modules.models import Ecosystem, CustomFieldAuditLog
        from modules.cascading_config import CascadingConfigManager
        from sqlalchemy import and_

        total_deleted = 0

        # Get all active ecosystems
        ecosystems = self.db.query(Ecosystem).filter(
            Ecosystem.is_active == True  # noqa: E712
        ).all()

        for ecosystem in ecosystems:
            try:
                # Get retention days from config (default 90)
                config = CascadingConfigManager(self.db)
                retention_days = config.get_setting(
                    ecosystem.id,
                    "custom_fields.audit_log_retention_days",
                    default=90
                )

                cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)

                # Get definitions for this ecosystem
                from modules.models import CustomFieldDefinition
                definition_ids = [
                    d.id for d in self.db.query(CustomFieldDefinition.id).filter(
                        CustomFieldDefinition.ecosystem_id == ecosystem.id
                    ).all()
                ]

                if not definition_ids:
                    continue

                # Delete old logs
                deleted = self.db.query(CustomFieldAuditLog).filter(
                    and_(
                        CustomFieldAuditLog.definition_id.in_(definition_ids),
                        CustomFieldAuditLog.created_at < cutoff,
                    )
                ).delete(synchronize_session=False)

                total_deleted += deleted

                if deleted > 0:
                    logger.info(
                        f"[CUSTOM_FIELDS] Deleted {deleted} audit logs for ecosystem {ecosystem.slug} "
                        f"(retention: {retention_days} days)"
                    )

            except Exception as e:
                logger.error(f"[CUSTOM_FIELDS] Error cleaning logs for ecosystem {ecosystem.id}: {e}")

        self.db.commit()

        logger.info(f"[CUSTOM_FIELDS] Audit log cleanup completed: {total_deleted} logs deleted")
        return {
            'success': True,
            'total_deleted': total_deleted,
        }

    except Exception as e:
        logger.error(f"[CUSTOM_FIELDS] Audit log cleanup failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.custom_field_tasks.backfill_extraction_tracking',
    max_retries=1,
    soft_time_limit=840,
    time_limit=900
)
def backfill_extraction_tracking(self) -> Dict[str, Any]:
    """
    Backfill CustomFieldExtractionTracking records for conversations
    that don't have them.

    Creates tracking records to enable extraction for existing conversations.
    """
    try:
        logger.info("[CUSTOM_FIELDS] Starting extraction tracking backfill")

        from sqlalchemy import func
        from modules.models import Conversation, Message, CustomFieldExtractionTracking

        stats = {
            "conversations_checked": 0,
            "tracking_records_created": 0,
            "already_tracked": 0,
            "skipped_no_messages": 0,
        }

        # Get conversations without tracking records
        tracked_ids = self.db.query(CustomFieldExtractionTracking.conversation_id).subquery()

        untracked = self.db.query(Conversation).filter(
            ~Conversation.id.in_(tracked_ids)
        ).limit(1000).all()

        logger.info(f"[CUSTOM_FIELDS] Found {len(untracked)} conversations without tracking")

        for conversation in untracked:
            stats["conversations_checked"] += 1

            # Count messages
            message_count = self.db.query(func.count(Message.id)).filter(
                Message.conversation_id == conversation.id
            ).scalar() or 0

            if message_count < 3:
                stats["skipped_no_messages"] += 1
                continue

            # Create tracking record
            tracking = CustomFieldExtractionTracking(
                conversation_id=conversation.id,
                ecosystem_id=conversation.ecosystem_id,
                extraction_status="pending",
                messages_since_extraction=message_count,
            )
            self.db.add(tracking)
            stats["tracking_records_created"] += 1

            # Commit in batches
            if stats["tracking_records_created"] % 100 == 0:
                self.db.commit()
                logger.info(f"[CUSTOM_FIELDS] Progress: {stats['tracking_records_created']} tracking records created")

        self.db.commit()

        logger.info(
            f"[CUSTOM_FIELDS] Backfill complete: "
            f"checked={stats['conversations_checked']}, "
            f"created={stats['tracking_records_created']}, "
            f"skipped={stats['skipped_no_messages']}"
        )

        return {"success": True, **stats}

    except Exception as e:
        logger.error(f"[CUSTOM_FIELDS] Backfill failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)


def update_extraction_tracking_on_message(db, conversation_id: int) -> None:
    """
    Update extraction tracking when a new message is added.

    Called from message creation to increment message count
    and potentially schedule extraction.
    """
    from modules.models import CustomFieldExtractionTracking, Conversation

    try:
        tracking = db.query(CustomFieldExtractionTracking).filter(
            CustomFieldExtractionTracking.conversation_id == conversation_id
        ).first()

        if tracking:
            # Increment message count
            tracking.messages_since_extraction = (tracking.messages_since_extraction or 0) + 1

            # Reset to pending if was completed and enough new messages
            if tracking.extraction_status == 'completed' and tracking.messages_since_extraction >= 5:
                tracking.extraction_status = 'pending'

        else:
            # Create tracking record
            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id
            ).first()

            if conversation:
                tracking = CustomFieldExtractionTracking(
                    conversation_id=conversation_id,
                    ecosystem_id=conversation.ecosystem_id,
                    extraction_status='pending',
                    messages_since_extraction=1,
                )
                db.add(tracking)

    except Exception as e:
        logger.warning(f"[CUSTOM_FIELDS] Failed to update extraction tracking: {e}")
