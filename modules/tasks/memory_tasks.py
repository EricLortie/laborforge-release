"""
Memory Management Tasks

Background tasks for extracting and consolidating agent memories.
Uses LLM priority system to ensure background work doesn't block interactive chat.

Also includes memory lifecycle management:
- Expiring memories with TTL
- Creating verification tasks for stale memories
- Escalation for recurring issues
"""
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.tasks.base import (
    AdminDatabaseTask,
    DatabaseTask,
    acquire_task_lock,
    release_task_lock,
)

logger = logging.getLogger(__name__)


def backfill_memory_extraction_tracking(db) -> Dict[str, Any]:
    """
    Backfill MemoryExtractionTracking records for conversations that don't have them.

    This is a one-time operation to enable memory extraction for existing conversations
    that were created before the tracking system was in place.

    Can be called directly from the seeder or as a management task.

    Args:
        db: SQLAlchemy database session

    Returns:
        Dict with backfill statistics
    """
    from sqlalchemy import func, and_
    from modules.models import Conversation, Message, MemoryExtractionTracking

    stats = {
        "conversations_checked": 0,
        "tracking_records_created": 0,
        "already_tracked": 0,
        "skipped_no_messages": 0,
    }

    try:
        from modules.models import Ecosystem
        from modules.database_rls import rls_ecosystem_context

        # Iterate per-ecosystem so RLS policies apply correctly.  Without
        # this, the query runs with no ``app.ecosystem_id`` and RLS returns
        # zero rows — the backfill would silently do nothing.
        ecosystems = (
            db.query(Ecosystem.id)
            .filter(Ecosystem.is_active == True)  # noqa: E712
            .all()
        )

        untracked_conversations = []
        for (eco_id,) in ecosystems:
            with rls_ecosystem_context(eco_id):
                tracked_ids = db.query(MemoryExtractionTracking.conversation_id).filter(
                    MemoryExtractionTracking.ecosystem_id == eco_id,
                ).subquery()
                batch = (
                    db.query(Conversation)
                    .filter(
                        Conversation.ecosystem_id == eco_id,
                        ~Conversation.id.in_(tracked_ids),
                    )
                    .all()
                )
                untracked_conversations.extend(batch)

        logger.info(f"[MEMORY_BACKFILL] Found {len(untracked_conversations)} conversations without tracking")

        for conversation in untracked_conversations:
            stats["conversations_checked"] += 1

            # Count messages in this conversation
            message_count = db.query(func.count(Message.id)).filter(
                Message.conversation_id == conversation.id
            ).scalar() or 0

            if message_count < 3:
                stats["skipped_no_messages"] += 1
                continue

            # Get user_id from the conversation (first human participant)
            user_id = None
            if conversation.participants:
                for p in conversation.participants:
                    if hasattr(p, 'user_id') and p.user_id:
                        user_id = p.user_id
                        break

            # Create tracking record
            tracking = MemoryExtractionTracking(
                conversation_id=conversation.id,
                ecosystem_id=conversation.ecosystem_id,
                user_id=user_id,
                extraction_status="pending",
                messages_since_extraction=message_count,  # All messages need processing
            )
            db.add(tracking)
            stats["tracking_records_created"] += 1

            # Commit in batches
            if stats["tracking_records_created"] % 100 == 0:
                db.commit()
                logger.info(f"[MEMORY_BACKFILL] Progress: {stats['tracking_records_created']} tracking records created")

        db.commit()

        logger.info(
            f"[MEMORY_BACKFILL] Backfill complete: "
            f"checked={stats['conversations_checked']}, "
            f"created={stats['tracking_records_created']}, "
            f"skipped={stats['skipped_no_messages']}"
        )

        return {"success": True, **stats}

    except Exception as e:
        logger.error(f"[MEMORY_BACKFILL] Error: {e}")
        db.rollback()
        return {"success": False, "error": str(e), **stats}


@celery_app.task(
    # AdminDatabaseTask because this task writes to agent_memories (RLS-
    # protected) across all ecosystems. Plain DatabaseTask would fail with
    # InsufficientPrivilege on every write.
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.extract_memories',
    max_retries=2,
    soft_time_limit=300,  # 5 minutes (reduced from 14)
    time_limit=360  # 6 minutes
)
def extract_memories(self) -> Dict[str, Any]:
    """
    Extract memories from recent conversations, isolated per ecosystem.

    Runs every 15 minutes via Celery Beat.
    Analyzes conversations and extracts key information to agent memories.
    Iterates all active ecosystems to ensure tenant isolation.

    LLM Priority: NORMAL (via 'default' queue)
    - Memory extraction is regular background work
    - Will yield to CRITICAL priority (interactive chat)

    Returns:
        Dict with extraction statistics
    """
    # A1: skip cheaply when the shared LLM backbone is account-down. Memory
    # extraction is LLM-heavy; otherwise it piles failed calls against an open
    # provider circuit every 15 min. Next tick re-runs once the circuit closes.
    from modules.tasks._llm_gate import skip_if_backbone_down
    _gate = skip_if_backbone_down("MEMORY.extract_memories")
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

    # Acquire distributed lock to prevent duplicate task execution
    lock_acquired, lock_key = acquire_task_lock("extract_memories", ttl=900)  # 15 min lock
    if not lock_acquired:
        logger.info("[MEMORY] Task already running, skipping (lock held)")
        return {"skipped": True, "reason": "lock_held"}

    # Set LLM priority based on Celery queue (default -> NORMAL)
    with celery_llm_priority_context('default'):
        try:
            logger.info("[MEMORY] Starting memory extraction task (priority: NORMAL)")

            from modules.scheduler.memory_extraction_task import ScheduledMemoryExtractor
            from modules.models import Ecosystem

            # Get all active ecosystems for tenant-isolated processing
            ecosystems = self.db.query(Ecosystem).filter(
                Ecosystem.is_active == True
            ).all()

            total_stats = {
                'ecosystems_processed': 0,
                'total_memories_extracted': 0,
                'conversations_processed': 0,
                'succeeded': 0,
                'failed': 0,
                'errors': []
            }

            # Create memory extractor
            extractor = ScheduledMemoryExtractor(self.db)

            for ecosystem in ecosystems:
                try:
                    logger.info(f"[MEMORY] Processing ecosystem {ecosystem.id}: {ecosystem.name}")

                    # Process pending memory extractions for this ecosystem (batch of 20 per ecosystem)
                    result = asyncio.run(extractor.process_pending_extractions(
                        batch_size=20,
                        ecosystem_id=ecosystem.id
                    ))

                    # Aggregate stats
                    total_stats['ecosystems_processed'] += 1
                    total_stats['total_memories_extracted'] += result.get('memories_extracted', 0)
                    total_stats['conversations_processed'] += result.get('processed', 0)
                    total_stats['succeeded'] += result.get('succeeded', 0)
                    total_stats['failed'] += result.get('failed', 0)

                    if result.get('processed', 0) > 0:
                        logger.info(
                            f"[MEMORY] Ecosystem {ecosystem.id}: "
                            f"Processed: {result.get('processed', 0)}, "
                            f"Succeeded: {result.get('succeeded', 0)}, "
                            f"Memories: {result.get('memories_extracted', 0)}"
                        )

                except Exception as e:
                    logger.error(f"[MEMORY] Error processing ecosystem {ecosystem.id}: {e}")
                    total_stats['errors'].append(f"Ecosystem {ecosystem.id}: {str(e)}")

            logger.info(
                f"[MEMORY] Memory extraction completed: "
                f"Ecosystems: {total_stats['ecosystems_processed']}, "
                f"Processed: {total_stats['conversations_processed']}, "
                f"Succeeded: {total_stats['succeeded']}, "
                f"Failed: {total_stats['failed']}, "
                f"Memories extracted: {total_stats['total_memories_extracted']}"
            )

            return {
                'success': len(total_stats['errors']) == 0,
                **total_stats
            }

        except Exception as e:
            logger.error(f"[MEMORY] Memory extraction task failed: {e}")
            logger.exception("Full traceback:")
            raise self.retry(exc=e)

        finally:
            # Always release the lock when done
            release_task_lock(lock_key)


@celery_app.task(
    # AdminDatabaseTask: writes to agent_memories (RLS-protected).
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.extract_single_conversation',
    max_retries=2,
    soft_time_limit=60,  # 1 minute
    time_limit=90  # 1.5 minutes
)
def extract_single_conversation(self, conversation_id: int) -> Dict[str, Any]:
    """
    Extract memories from a single conversation immediately.

    Triggered when ecosystem has memory.extraction_mode = "immediate".
    Queued via Celery for async processing without blocking the conversation.

    LLM Priority: NORMAL (via 'default' queue)

    Args:
        conversation_id: ID of the conversation to extract memories from

    Returns:
        Dict with extraction statistics
    """
    with celery_llm_priority_context('default'):
        try:
            logger.info(f"[MEMORY] Starting immediate extraction for conversation {conversation_id}")

            # Use shared extraction helper
            from modules.scheduler.memory_extraction_task import extract_conversation_memories
            import asyncio

            success, memories_count, error = asyncio.run(
                extract_conversation_memories(self.db, conversation_id, min_messages=3)
            )

            if success:
                logger.info(
                    f"[MEMORY] Immediate extraction complete: conversation {conversation_id}, "
                    f"{memories_count} memories extracted"
                )
                return {
                    'success': True,
                    'conversation_id': conversation_id,
                    'memories_extracted': memories_count
                }
            else:
                if error and "Already extracting" in error:
                    return {'success': True, 'skipped': True, 'reason': 'already_extracting'}
                elif error and "Insufficient" in error:
                    return {'success': True, 'skipped': True, 'reason': 'insufficient_messages'}
                else:
                    logger.warning(f"[MEMORY] Extraction failed for {conversation_id}: {error}")
                    return {'success': False, 'error': error}

        except Exception as e:
            logger.error(f"[MEMORY] Immediate extraction failed for conversation {conversation_id}: {e}")
            logger.exception("Full traceback:")
            raise self.retry(exc=e)


@celery_app.task(
    # AdminDatabaseTask: consolidation writes/merges/deletes rows in
    # agent_memories across all tenants (RLS-protected).
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.consolidate_memories',
    max_retries=1,
    soft_time_limit=1740,  # 29 minutes
    time_limit=1800  # 30 minutes
)
def consolidate_memories(self) -> Dict[str, Any]:
    """
    Consolidate, prune, and optimize agent memories.
    
    Runs daily at 2 AM UTC via Celery Beat.
    
    Operations performed:
    1. Prune old, low-importance memories
    2. Find and merge duplicate memories
    3. Enforce capacity limits per entity
    
    LLM Priority: LOW (via 'low_priority' queue)
    - Memory consolidation is non-urgent maintenance
    - Will yield to all higher priority work
    
    Returns:
        Dict with consolidation statistics
    """
    # A1: skip cheaply when the shared LLM backbone is account-down.
    from modules.tasks._llm_gate import skip_if_backbone_down
    _gate = skip_if_backbone_down("MEMORY.consolidate_memories")
    if _gate is not None:
        return _gate

    # Set LLM priority based on Celery queue (low_priority -> LOW)
    with celery_llm_priority_context('low_priority'):
        try:
            logger.info("[MEMORY] Starting memory consolidation task (priority: LOW)")
            
            from modules.services.memory_consolidation_service import get_consolidation_service
            from modules.models import Ecosystem
            
            # Get consolidation service
            service = get_consolidation_service(self.db)
            
            # Get all active ecosystems
            ecosystems = self.db.query(Ecosystem).filter(
                Ecosystem.is_active == True
            ).all()
            
            total_stats = {
                'ecosystems_processed': 0,
                'entities_processed': 0,
                'duplicates_found': 0,
                'memories_merged': 0,
                'memories_deleted': 0,
                'memories_pruned': 0,
                'errors': []
            }
            
            for ecosystem in ecosystems:
                try:
                    logger.info(f"[MEMORY] Processing ecosystem {ecosystem.id}: {ecosystem.name}")
                    
                    # Run full maintenance for this ecosystem
                    result = service.run_full_maintenance(
                        ecosystem_id=ecosystem.id,
                        entity_type=None,  # All entity types (users and agents)
                        limit_entities=100
                    )
                    
                    # Aggregate stats
                    total_stats['ecosystems_processed'] += 1
                    total_stats['entities_processed'] += result.get('entities_processed', 0)
                    total_stats['duplicates_found'] += result.get('total_duplicates_found', 0)
                    total_stats['memories_merged'] += result.get('total_merged', 0)
                    total_stats['memories_deleted'] += result.get('total_deleted', 0)
                    total_stats['memories_pruned'] += result.get('pruned', 0)
                    
                    if result.get('errors'):
                        total_stats['errors'].extend(result['errors'])
                    
                except Exception as e:
                    logger.error(f"[MEMORY] Error processing ecosystem {ecosystem.id}: {e}")
                    total_stats['errors'].append(f"Ecosystem {ecosystem.id}: {str(e)}")
            
            # Log completion with appropriate level based on errors
            if total_stats['errors']:
                logger.warning(
                    f"[MEMORY] Memory consolidation completed WITH ERRORS: "
                    f"Ecosystems: {total_stats['ecosystems_processed']}, "
                    f"Entities: {total_stats['entities_processed']}, "
                    f"Duplicates: {total_stats['duplicates_found']}, "
                    f"Merged: {total_stats['memories_merged']}, "
                    f"Deleted: {total_stats['memories_deleted']}, "
                    f"Pruned: {total_stats['memories_pruned']}, "
                    f"ERRORS: {len(total_stats['errors'])}"
                )
                # Log each error for visibility
                for i, error in enumerate(total_stats['errors'][:10]):  # Limit to first 10
                    logger.warning(f"[MEMORY] Consolidation error {i+1}: {error}")
                if len(total_stats['errors']) > 10:
                    logger.warning(
                        f"[MEMORY] ... and {len(total_stats['errors']) - 10} more errors"
                    )
            else:
                logger.info(
                    f"[MEMORY] Memory consolidation completed successfully: "
                    f"Ecosystems: {total_stats['ecosystems_processed']}, "
                    f"Entities: {total_stats['entities_processed']}, "
                    f"Duplicates: {total_stats['duplicates_found']}, "
                    f"Merged: {total_stats['memories_merged']}, "
                    f"Deleted: {total_stats['memories_deleted']}, "
                    f"Pruned: {total_stats['memories_pruned']}"
                )

            return {
                'success': len(total_stats['errors']) == 0,
                **total_stats
            }
            
        except Exception as e:
            logger.error(f"[MEMORY] Memory consolidation task failed: {e}")
            logger.exception("Full traceback:")
            raise self.retry(exc=e)


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.backfill_memory_tracking',
    max_retries=1,
    soft_time_limit=840,  # 14 minutes
    time_limit=900  # 15 minutes
)
def backfill_memory_tracking(self) -> Dict[str, Any]:
    """
    Celery task wrapper for backfilling MemoryExtractionTracking records.

    Creates tracking records for all conversations that don't have them,
    enabling memory extraction for historical conversations.

    This is typically run once after deployment or as part of database seeding.

    LLM Priority: LOW (no LLM calls, just database operations)

    Returns:
        Dict with backfill statistics
    """
    try:
        logger.info("[MEMORY] Starting memory tracking backfill task")
        result = backfill_memory_extraction_tracking(self.db)
        logger.info(f"[MEMORY] Backfill complete: {result}")
        return result
    except Exception as e:
        logger.error(f"[MEMORY] Memory tracking backfill failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)


# =============================================================================
# Memory Lifecycle Management Tasks
# Prevents memory feedback loops by expiring stale memories and creating
# verification tasks for memories that need re-verification.
# =============================================================================


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.cleanup_expired_memories',
    max_retries=1,
    soft_time_limit=300,  # 5 minutes
    time_limit=360  # 6 minutes
)
def cleanup_expired_memories(self) -> Dict[str, Any]:
    """
    Delete memories that have passed their expiration time.

    Runs every hour via Celery Beat.
    Memories with expires_at in the past are removed to prevent
    stale information from persisting in agent memory.

    Uses ``AdminDatabaseTask`` and iterates per-ecosystem with
    ``rls_ecosystem_context`` so RLS policies apply correctly rather
    than silently filtering everything to zero rows.

    Returns:
        Dict with cleanup statistics
    """
    lock_acquired, lock_key = acquire_task_lock("cleanup_expired_memories", ttl=300)
    if not lock_acquired:
        logger.info("[MEMORY] Expired memory cleanup already running, skipping")
        return {"skipped": True, "reason": "lock_held"}

    try:
        logger.info("[MEMORY] Starting expired memory cleanup")

        from modules.models import AgentMemory, Ecosystem
        from modules.database_rls import rls_ecosystem_context

        now = datetime.now(timezone.utc)

        stats = {
            "total_expired": 0,
            "deleted": 0,
            "by_category": {},
            "errors": [],
            "ecosystems_processed": 0,
        }

        ecosystems = (
            self.db.query(Ecosystem.id)
            .filter(Ecosystem.is_active == True)  # noqa: E712
            .all()
        )

        for (eco_id,) in ecosystems:
            with rls_ecosystem_context(eco_id):
                expired_memories = (
                    self.db.query(AgentMemory)
                    .filter(
                        AgentMemory.ecosystem_id == eco_id,
                        AgentMemory.expires_at.isnot(None),
                        AgentMemory.expires_at < now,
                    )
                    .all()
                )
                stats["total_expired"] += len(expired_memories)

                for memory in expired_memories:
                    try:
                        category = memory.memory_category or "unknown"
                        stats["by_category"][category] = stats["by_category"].get(category, 0) + 1

                        logger.debug(
                            f"[MEMORY] Deleting expired memory {memory.memory_id} "
                            f"(eco={eco_id}, category={category}, expired_at={memory.expires_at})"
                        )

                        self.db.delete(memory)
                        stats["deleted"] += 1

                        if stats["deleted"] % 50 == 0:
                            self.db.commit()

                    except Exception as e:
                        logger.error(f"[MEMORY] Error deleting memory {memory.memory_id}: {e}")
                        stats["errors"].append(str(e))

                self.db.commit()
            stats["ecosystems_processed"] += 1

        logger.info(
            f"[MEMORY] Expired memory cleanup complete: "
            f"found={stats['total_expired']}, deleted={stats['deleted']}, "
            f"ecosystems={stats['ecosystems_processed']}, "
            f"categories={stats['by_category']}"
        )

        return {"success": True, **stats}

    except Exception as e:
        logger.error(f"[MEMORY] Expired memory cleanup failed: {e}")
        logger.exception("Full traceback:")
        self.db.rollback()
        raise self.retry(exc=e)

    finally:
        release_task_lock(lock_key)


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.create_verification_tasks',
    max_retries=1,
    soft_time_limit=300,  # 5 minutes
    time_limit=360  # 6 minutes
)
def create_verification_tasks(self) -> Dict[str, Any]:
    """
    Create agent tasks for memories that need verification.

    Runs every 4 hours via Celery Beat.
    Finds memories where requires_verification=True and haven't been
    verified recently, then creates agent tasks to re-verify them.

    This prevents the memory feedback loop where agents trust old
    error memories without checking if issues are resolved.

    Returns:
        Dict with task creation statistics
    """
    lock_acquired, lock_key = acquire_task_lock("create_verification_tasks", ttl=300)
    if not lock_acquired:
        logger.info("[MEMORY] Verification task creation already running, skipping")
        return {"skipped": True, "reason": "lock_held"}

    try:
        logger.info("[MEMORY] Starting verification task creation")

        from modules.models import AgentMemory, Agent, Task, Ecosystem
        from modules.memory_categories import get_category_config, ESCALATION_THRESHOLDS
        from modules.database_rls import rls_ecosystem_context
        from sqlalchemy import and_, or_

        now = datetime.now(timezone.utc)
        verification_threshold = now - timedelta(hours=4)  # Memories not verified in 4+ hours

        # Iterate per-ecosystem so RLS policies apply correctly.  Without
        # this, the task would run with no ``app.ecosystem_id`` set and
        # silently return zero rows from RLS-filtered tables.
        ecosystems = (
            self.db.query(Ecosystem.id)
            .filter(Ecosystem.is_active == True)  # noqa: E712
            .all()
        )

        memories_to_verify = []
        for (eco_id,) in ecosystems:
            with rls_ecosystem_context(eco_id):
                batch = (
                    self.db.query(AgentMemory)
                    .filter(
                        AgentMemory.ecosystem_id == eco_id,
                        AgentMemory.requires_verification == True,  # noqa: E712
                        or_(
                            AgentMemory.last_verified_at.is_(None),
                            AgentMemory.last_verified_at < verification_threshold,
                        ),
                    )
                    .limit(100)
                    .all()
                )
                memories_to_verify.extend(batch)

        stats = {
            "memories_found": len(memories_to_verify),
            "tasks_created": 0,
            "escalations": 0,
            "by_category": {},
            "errors": []
        }

        for memory in memories_to_verify:
            try:
                category = memory.memory_category or "general"
                stats["by_category"][category] = stats["by_category"].get(category, 0) + 1

                # Get agent for this memory. Filter by entity_type='agent' too —
                # AgentMemory rows can have entity_type ∈ {agent, user, ecosystem},
                # and a bare ``Agent.id == memory.entity_id`` lookup on a
                # user-typed memory would either miss or grab an unrelated
                # agent that happens to share that integer id.
                if memory.entity_type != "agent":
                    continue
                agent = self.db.query(Agent).filter(
                    Agent.id == memory.entity_id,
                    Agent.enabled == True,
                ).first()

                if not agent:
                    continue

                # Determine prompt based on category config or stored prompt
                config = get_category_config(category)
                verification_prompt = memory.verification_prompt or (
                    config.verification_prompt_template.format(
                        content=memory.content[:200]
                    ) if config.verification_prompt_template else
                    f"Verify if this is still accurate: {memory.content[:200]}"
                )

                # Check for escalation based on occurrence count
                escalation_action = None
                if config.enable_escalation and memory.occurrence_count >= ESCALATION_THRESHOLDS.get("escalate_admin", 4):
                    escalation_action = "escalate"
                    stats["escalations"] += 1

                # Build the verification prompt that the agent will execute.
                # Stored in the Task's `description` column — the model has
                # NO `prompt` column (the original code passed `prompt=...`
                # to `Task(...)` and every insert raised
                # ``'prompt' is an invalid keyword argument for Task``).
                description = (
                    "## Memory Verification Task\n\n"
                    "You have a memory that needs verification. Instead of trusting this memory, "
                    "please test if it's still accurate.\n\n"
                    f"**Memory Content:**\n{memory.content}\n\n"
                    f"**Memory Category:** {category}\n"
                    f"**First Occurred:** {memory.first_occurred_at or memory.created_at}\n"
                    f"**Occurrence Count:** {memory.occurrence_count}\n\n"
                    f"**Instructions:**\n{verification_prompt}\n\n"
                    "**After Verification:**\n"
                    f"1. If the issue is resolved: Call `delete_agent_memory(memory_id=\"{memory.memory_id}\")`\n"
                    f"2. If the issue persists: Call `update_agent_memory(memory_id=\"{memory.memory_id}\", "
                    "correction_reason=\"Re-verified, still occurring\")`\n"
                )
                if escalation_action:
                    description += (
                        f"\n**ESCALATION REQUIRED:** This issue has occurred {memory.occurrence_count} "
                        "times. Please also call `escalate_to_admin` with details.\n"
                    )

                # Deterministic-but-unique task_id. Includes the iso-timestamp
                # of this verification cycle so the same memory can be
                # re-verified across cycles without colliding with the
                # ``UNIQUE(task_id)`` constraint.
                task_id = f"memory_verification_{memory.memory_id}_{now.strftime('%Y%m%dT%H%M%S')}"

                # Create the verification task. Fixed against the model
                # column set on tasks.* (see modules/_models_core.py
                # ``class Task``):
                #   - ``agent_id``       → ``target_agent_id`` (right FK column)
                #   - ``prompt``         → ``description``      (no `prompt` column)
                #   - ``context``        → ``input_data``       (no `context` column)
                #   - missing required: ``task_id``, ``created_by``,
                #     ``provider``, ``action_type``
                # Without this fix every memory verification task INSERT
                # raised ``TypeError: 'agent_id' is an invalid keyword
                # argument for Task``, leaving the memory feedback loop
                # dead — agents never re-verified stale error-memories,
                # which is the load-bearing self-healing path the whole
                # feature exists to provide.
                task = Task(
                    task_id=task_id,
                    task_type="memory_verification",
                    task_category="maintenance",
                    ecosystem_id=memory.ecosystem_id,
                    target_agent_id=agent.id,
                    description=description,
                    status="scheduled",
                    priority="normal" if not escalation_action else "high",
                    input_data={
                        "memory_id": memory.memory_id,
                        "category": category,
                        "occurrence_count": memory.occurrence_count,
                        "requires_escalation": bool(escalation_action),
                    },
                    created_by="system_memory_verification",
                    provider="system",
                    action_type="agent_task",
                    scheduled_for=now,
                )
                self.db.add(task)
                stats["tasks_created"] += 1

                # Update memory to mark verification in progress
                memory.last_verified_at = now
                memory.verification_count = (memory.verification_count or 0) + 1

                # Commit in batches
                if stats["tasks_created"] % 20 == 0:
                    self.db.commit()

            except Exception as e:
                logger.error(f"[MEMORY] Error creating verification task for memory {memory.memory_id}: {e}")
                stats["errors"].append(str(e))

        self.db.commit()

        logger.info(
            f"[MEMORY] Verification task creation complete: "
            f"found={stats['memories_found']}, created={stats['tasks_created']}, "
            f"escalations={stats['escalations']}"
        )

        return {"success": True, **stats}

    except Exception as e:
        logger.error(f"[MEMORY] Verification task creation failed: {e}")
        logger.exception("Full traceback:")
        self.db.rollback()
        raise self.retry(exc=e)

    finally:
        release_task_lock(lock_key)


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.apply_memory_category_defaults',
    max_retries=1,
    soft_time_limit=600,  # 10 minutes
    time_limit=660  # 11 minutes
)
def apply_memory_category_defaults(self) -> Dict[str, Any]:
    """
    Apply category-based defaults to memories that don't have TTL/verification set.

    Runs daily to ensure all error-type memories have appropriate TTL and
    verification flags, even if they were created before this system was in place.

    This is a one-time backfill + ongoing catch-up for memories created
    without proper lifecycle management.

    Returns:
        Dict with update statistics
    """
    lock_acquired, lock_key = acquire_task_lock("apply_memory_category_defaults", ttl=600)
    if not lock_acquired:
        logger.info("[MEMORY] Category defaults application already running, skipping")
        return {"skipped": True, "reason": "lock_held"}

    try:
        logger.info("[MEMORY] Starting memory category defaults application")

        from modules.models import AgentMemory, Ecosystem
        from modules.memory_categories import (
            get_category_config, detect_error_category, calculate_expires_at,
            CATEGORY_CONFIGS, MemoryCategory
        )
        from modules.database_rls import rls_ecosystem_context

        now = datetime.now(timezone.utc)

        # Categories that should have TTL and verification
        error_categories = [
            MemoryCategory.ERROR_TRANSIENT.value,
            MemoryCategory.ERROR_PERSISTENT.value,
            MemoryCategory.BLOCKER_EXTERNAL.value,
            MemoryCategory.OPERATIONAL_STATUS.value,
            MemoryCategory.TOOL_FAILURE.value,
            "error",  # Legacy category
            "operational",  # Legacy category
            "blocker",  # Legacy category
        ]

        # Iterate per-ecosystem so RLS policies apply correctly rather
        # than returning zero rows with no ecosystem context set.
        ecosystems = (
            self.db.query(Ecosystem.id)
            .filter(Ecosystem.is_active == True)  # noqa: E712
            .all()
        )
        memories_to_update = []
        for (eco_id,) in ecosystems:
            with rls_ecosystem_context(eco_id):
                batch = (
                    self.db.query(AgentMemory)
                    .filter(
                        AgentMemory.ecosystem_id == eco_id,
                        AgentMemory.memory_category.in_(error_categories),
                        AgentMemory.expires_at.is_(None),
                    )
                    .limit(500)
                    .all()
                )
                memories_to_update.extend(batch)

        stats = {
            "memories_found": len(memories_to_update),
            "updated": 0,
            "by_category": {},
            "errors": []
        }

        for memory in memories_to_update:
            try:
                category = memory.memory_category or "general"

                # Detect if content suggests a specific error type
                detected_category = detect_error_category(memory.content)
                if detected_category and detected_category != category:
                    # Update to more specific category
                    memory.memory_category = detected_category
                    category = detected_category

                stats["by_category"][category] = stats["by_category"].get(category, 0) + 1

                # Get config and apply defaults
                config = get_category_config(category)

                if config.default_ttl and not memory.expires_at:
                    memory.expires_at = calculate_expires_at(category)

                if config.requires_verification and memory.requires_verification is None:
                    memory.requires_verification = True

                if config.verification_prompt_template and not memory.verification_prompt:
                    memory.verification_prompt = config.verification_prompt_template.format(
                        content=memory.content[:200],
                        tool_name=memory.content.split()[0] if memory.content else "unknown"
                    )

                if not memory.first_occurred_at:
                    memory.first_occurred_at = memory.created_at

                memory.updated_at = now
                stats["updated"] += 1

                # Commit in batches
                if stats["updated"] % 50 == 0:
                    self.db.commit()

            except Exception as e:
                logger.error(f"[MEMORY] Error updating memory {memory.memory_id}: {e}")
                stats["errors"].append(str(e))

        self.db.commit()

        logger.info(
            f"[MEMORY] Category defaults application complete: "
            f"found={stats['memories_found']}, updated={stats['updated']}, "
            f"categories={stats['by_category']}"
        )

        return {"success": True, **stats}

    except Exception as e:
        logger.error(f"[MEMORY] Category defaults application failed: {e}")
        logger.exception("Full traceback:")
        self.db.rollback()
        raise self.retry(exc=e)

    finally:
        release_task_lock(lock_key)


@celery_app.task(
    # AdminDatabaseTask: hygiene audit touches memory_extraction_tracking
    # (RLS-protected) and can schedule cross-tenant verification work.
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.trigger_memory_hygiene_audit',
    max_retries=1,
    soft_time_limit=60,
    time_limit=90
)
def trigger_memory_hygiene_audit(
    self,
    ecosystem_id: int,
    target_agent_id: int = None,
    audit_type: str = "verification",
    user_id: int = None,
) -> Dict[str, Any]:
    """
    Celery task to trigger memory hygiene audit via the Auditor agent.

    This is the async entry point called by MemoryHygieneTriggerService.trigger_async().

    Args:
        ecosystem_id: Ecosystem context
        target_agent_id: Optional specific agent to audit
        audit_type: Type of audit - "verification", "cleanup", "full"
        user_id: Optional triggering user

    Returns:
        Dict with trigger result
    """
    try:
        from modules.services.memory_hygiene_trigger_service import MemoryHygieneTriggerService

        service = MemoryHygieneTriggerService(self.db)
        result = service.trigger_memory_audit(
            ecosystem_id=ecosystem_id,
            target_agent_id=target_agent_id,
            audit_type=audit_type,
            user_id=user_id,
        )

        logger.info(f"[MEMORY] Memory hygiene audit trigger result: {result}")
        return result

    except Exception as e:
        logger.error(f"[MEMORY] Failed to trigger memory hygiene audit: {e}")
        return {"status": "error", "message": str(e)}


# =============================================================================
# Phase 4 — Memory launch redesign: distill-before-evict + metrics retention
# =============================================================================

@celery_app.task(
    # Admin: iterates across ecosystems for maintenance. Per-tenant work still
    # wraps in rls_ecosystem_context() so RLS-aware code paths (if the admin
    # role had RLS enforced) would work.
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.distill_and_evict',
    max_retries=1,
    soft_time_limit=1200,  # 20 min soft
    time_limit=1500,       # 25 min hard
)
def distill_and_evict(
    self,
    ecosystem_id: int = None,
    age_days: int = 180,
    importance_threshold: float = 0.3,
    max_candidates_per_ecosystem: int = 200,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Distill-before-evict: before deleting a low-importance old memory, run a
    micro-LLM pass to extract any residual salient fact and save it as a new
    memory with `distilled_from_memory_ids` provenance. Then delete the originals.

    This is the 2026 best-practice antidote to the "~50% of memory failures come
    from eviction" finding (Hindsight agent memory benchmark): we don't throw
    away information, we compress it.

    Runs per-ecosystem to keep individual commits small. If ecosystem_id is None,
    iterates over all active ecosystems.

    Args:
        ecosystem_id: Specific tenant, or None for all active ecosystems.
        age_days: Minimum age for eviction candidates.
        importance_threshold: Candidates must be below this score.
        max_candidates_per_ecosystem: Cap per ecosystem to bound cost.
        dry_run: If True, find candidates and log counts, but don't distill/delete.
    """
    # A1: the distillation pass calls a micro-LLM per candidate; skip when the
    # backbone is account-down. dry_run is diagnostic-only (finds + logs
    # candidates, no LLM), so let it through.
    if not dry_run:
        from modules.tasks._llm_gate import skip_if_backbone_down
        _gate = skip_if_backbone_down("MEMORY.distill_and_evict")
        if _gate is not None:
            return _gate

    from sqlalchemy import text as _sql
    from modules.models import Ecosystem
    from modules.database_rls import rls_ecosystem_context

    stats: Dict[str, Any] = {
        "ecosystems_processed": 0,
        "candidates_found": 0,
        "distilled_memories_created": 0,
        "memories_deleted": 0,
        "errors": [],
    }

    if ecosystem_id is None:
        ecosystems = [
            e.id for e in self.db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        ]
    else:
        ecosystems = [ecosystem_id]

    for eco_id in ecosystems:
        try:
            with rls_ecosystem_context(eco_id):
                # Find eviction candidates — low importance, old, unaccessed.
                rows = self.db.execute(
                    _sql("""
                        SELECT memory_id, content, memory_category, about_entity_type,
                               about_entity_id, is_institutional, importance_score,
                               entity_type, entity_id
                        FROM agent_memories
                        WHERE ecosystem_id = :eco
                          AND importance_score < :imp
                          AND created_at < NOW() - (:days || ' days')::interval
                          AND (last_accessed_at IS NULL OR last_accessed_at < NOW() - (:days || ' days')::interval)
                          AND superseded_by_memory_id IS NULL
                        ORDER BY importance_score ASC, last_accessed_at ASC NULLS FIRST
                        LIMIT :cap
                    """),
                    {
                        "eco": eco_id,
                        "imp": importance_threshold,
                        "days": age_days,
                        "cap": max_candidates_per_ecosystem,
                    },
                ).fetchall()

            stats["ecosystems_processed"] += 1
            stats["candidates_found"] += len(rows)

            if not rows or dry_run:
                continue

            # Distill: cluster by (about_entity_type, about_entity_id) and extract
            # one residual memory per cluster via a single LLM call per cluster.
            # Clusters with no about_entity fall through to per-memory distill.
            from modules.tasks.memory_tasks import _distill_cluster
            clusters: Dict[tuple, list] = {}
            for r in rows:
                key = (
                    r.about_entity_type or "_self_",
                    r.about_entity_id or -1,
                    r.memory_category or "general",
                )
                clusters.setdefault(key, []).append(r)

            for cluster_key, cluster_rows in clusters.items():
                try:
                    created, deleted = _distill_cluster(
                        db=self.db,
                        ecosystem_id=eco_id,
                        cluster_key=cluster_key,
                        rows=cluster_rows,
                    )
                    stats["distilled_memories_created"] += created
                    stats["memories_deleted"] += deleted
                except Exception as e:  # noqa: BLE001
                    stats["errors"].append(f"eco={eco_id} cluster={cluster_key}: {e}")
                    logger.warning("Distill cluster failed: %s", e)
                    continue

        except Exception as e:  # noqa: BLE001
            stats["errors"].append(f"eco={eco_id}: {e}")
            logger.error("distill_and_evict failed for ecosystem %s: %s", eco_id, e)
            continue

    logger.info(
        "distill_and_evict done: %s candidates, %s distilled, %s deleted, %s ecosystems",
        stats["candidates_found"], stats["distilled_memories_created"],
        stats["memories_deleted"], stats["ecosystems_processed"],
    )
    return stats


def _distill_cluster(
    *,
    db,
    ecosystem_id: int,
    cluster_key: tuple,
    rows: list,
) -> tuple:
    """
    Internal: compress one cluster of eviction candidates into a single residual
    memory, then delete the originals. Returns (created_count, deleted_count).

    Strategy: concatenate contents, ask the ecosystem's fast capability model to
    produce one short fact summarizing the cluster. If the model fails or
    returns empty, we delete the originals anyway — that's the point of "evict",
    and the distillation is opportunistic.
    """
    import uuid
    import hashlib
    from sqlalchemy import text as _sql

    if not rows:
        return (0, 0)

    about_type, about_id, category = cluster_key

    # Assemble a compact prompt. Cap each source content to 400 chars so a big
    # cluster doesn't blow the context window.
    joined = "\n".join(f"- {r.content[:400]}" for r in rows)
    source_ids = [r.memory_id for r in rows]

    distilled_text: str = ""
    try:
        # Use the ecosystem's text_generation model via cascading config.
        # Distillation is nice-to-have — if the call fails we fall through and
        # just delete, preserving the eviction guarantee.
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager

        mgr = CascadingConfigManager(db)
        cfg = mgr.get_all_settings_for_ecosystem(ecosystem_id) or {}
        mc = mgr.get_default_model_config(
            ecosystem_id=ecosystem_id, capability="text_generation",
        ) or {}
        provider = mc.get("provider")
        model_name = mc.get("model")
        if not (provider and model_name):
            raise RuntimeError("no text_generation model configured")
        prompt = (
            "You are compressing a set of low-importance memories before they are deleted. "
            "Extract at most one concise fact (<=160 chars) that summarizes what, if anything, "
            "is worth preserving from this cluster. Return only the fact, or the literal string "
            "'NONE' if nothing is worth preserving.\n\n"
            f"Subject: {about_type}:{about_id}\nCategory: {category}\n\n"
            f"Memories to compress:\n{joined}"
        )
        client = get_llm_client(provider=provider, cfg=cfg, ecosystem_id=ecosystem_id)
        llm = client.to_langchain_model(model=model_name, temperature=0)
        # Tag the resulting cost row with the right ecosystem; without this
        # the global litellm cost callback would attribute distillation
        # spend to the admin ecosystem. The `operation` tag lands in
        # request_metadata.task_id so the attribution-quality integrity
        # check accepts this Celery-driven background path as attributed.
        from modules.providers.litellm_cost_callback import call_context
        with call_context(
            ecosystem_id=ecosystem_id,
            operation="memory.distillation",
        ):
            response = llm.invoke([
                {"role": "system", "content": "You are a precise summarizer. Respond with one short fact or the literal string NONE."},
                {"role": "user", "content": prompt},
            ])
        raw = (getattr(response, "content", "") or "").strip()
        if raw and raw.upper() != "NONE" and len(raw) <= 240:
            distilled_text = raw
    except Exception as e:  # noqa: BLE001
        logger.debug("Distillation LLM call failed (proceeding to delete): %s", e)

    created = 0
    if distilled_text:
        # Insert the distilled memory with provenance linking back to the sources.
        new_id = str(uuid.uuid4())
        # Use first source row's entity identity so the distilled memory has a
        # place to live in the namespace.
        first = rows[0]
        content_hash = hashlib.sha256(distilled_text.encode()).hexdigest()
        db.execute(
            _sql("""
                INSERT INTO agent_memories (
                    ecosystem_id, entity_type, entity_id, memory_category,
                    memory_type, tier, schema_version,
                    memory_id, content, content_hash,
                    about_entity_type, about_entity_id,
                    is_institutional, importance_score,
                    distilled_from_memory_ids,
                    created_at, extracted_at
                ) VALUES (
                    :eco, :et, :eid, :cat,
                    'semantic_fact', 'archival', '1.0',
                    :mid, :content, :chash,
                    :about_t, :about_id,
                    :inst, 0.45,
                    CAST(:sources AS jsonb),
                    NOW(), NOW()
                )
            """),
            {
                "eco": ecosystem_id,
                "et": first.entity_type,
                "eid": first.entity_id,
                "cat": category if category != "general" else (first.memory_category or "general"),
                "mid": new_id,
                "content": distilled_text,
                "chash": content_hash,
                "about_t": None if about_type == "_self_" else about_type,
                "about_id": None if about_id == -1 else about_id,
                "inst": bool(first.is_institutional),
                "sources": __import__("json").dumps(source_ids),
            },
        )
        created = 1

    # Delete the originals.
    db.execute(
        _sql("DELETE FROM agent_memories WHERE memory_id = ANY(:ids)"),
        {"ids": source_ids},
    )
    db.commit()
    return (created, len(source_ids))


@celery_app.task(
    # Admin: cross-tenant DELETE on retrieval_metrics (RLS-protected).
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.prune_retrieval_metrics',
    max_retries=1,
    soft_time_limit=120,
    time_limit=180,
)
def prune_retrieval_metrics(self, age_days: int = 30) -> Dict[str, Any]:
    """
    Delete RetrievalMetric rows older than `age_days`. Keeps the table bounded.
    The admin dashboard aggregates from this table; 30 days is enough history
    for trend detection without paying unbounded storage cost.
    """
    from sqlalchemy import text as _sql
    try:
        result = self.db.execute(
            _sql("""
                DELETE FROM retrieval_metrics
                WHERE created_at < NOW() - (:days || ' days')::interval
            """),
            {"days": age_days},
        )
        self.db.commit()
        deleted = result.rowcount or 0
        logger.info("prune_retrieval_metrics: deleted %s rows (> %s days)", deleted, age_days)
        return {"deleted": deleted, "age_days": age_days}
    except Exception as e:
        logger.error("prune_retrieval_metrics failed: %s", e)
        self.db.rollback()
        return {"deleted": 0, "error": str(e)}


@celery_app.task(
    # Admin: DDL on agent_memories indexes requires table-owner privilege;
    # the admin role owns the table (set up in docker/initdb/01-rls-roles.sh).
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.reindex_vector_indexes',
    max_retries=1,
    soft_time_limit=600,
    time_limit=900,
)
def reindex_vector_indexes(self, ecosystem_id: int = None) -> Dict[str, Any]:
    """
    Rebuild vector indexes. IVFFlat benefits from periodic REINDEX as data grows;
    HNSW usually doesn't but a scheduled monthly run is cheap insurance.

    If ecosystem_id is None, reindexes the global pgvector-backed tables (the
    default native backend). For external backends (qdrant, pinecone, etc.),
    delegate to the backend's reindex() method.
    """
    from modules.providers.memory.vector_index import get_vector_index
    if ecosystem_id is None:
        ecosystem_id = 1  # admin / platform default
    try:
        idx = get_vector_index(self.db, ecosystem_id)
        result = idx.reindex()
        logger.info("reindex_vector_indexes done: %s", result)
        return result
    except Exception as e:  # noqa: BLE001
        logger.error("reindex_vector_indexes failed: %s", e)
        return {"reindexed": False, "error": str(e)}


# =============================================================================
# Embedding backfill — fast-path memory write support
# =============================================================================
#
# The save_agent_memory MCP tool has a fast path (importance < 0.5,
# non-institutional, no-verification category) that persists memories with
# embedding=NULL and queues a backfill task here. Tool returns in <500ms
# instead of waiting ~5-10s for two synchronous embedding round-trips.
#
# Two tasks:
#   1. backfill_memory_embedding(memory_id, ecosystem_id) — fires per-memory
#      from the MCP tool. Idempotent: no-op when the row already has a
#      vector (handles re-queue + manual re-embed races).
#
#   2. sweep_orphan_memory_embeddings() — periodic Celery-beat task that
#      finds NULL-embedding rows older than the deferral grace window and
#      queues backfill for each. Safety net for tasks that fail / get
#      queued during worker outages / land before the worker picks up
#      the LIMINAL_AUTH_SECRET style of bootstrap state.

@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.backfill_memory_embedding',
    max_retries=3,
    default_retry_delay=15,  # exponential after first retry
    soft_time_limit=30,
    time_limit=60,
)
def backfill_memory_embedding(self, memory_id: str, ecosystem_id: int) -> Dict[str, Any]:
    """Fill in the embedding column for a memory row written in fast-path.

    Idempotent. Safe to re-run, safe to land out-of-order with respect to
    the periodic sweep. Returns a result dict with status/reason so the
    Celery result backend has a useful payload for debugging.

    Args:
        memory_id: The UUID-string memory_id of the row to backfill.
        ecosystem_id: The ecosystem the memory belongs to. Used to scope
            the memory store + select the right embedding model from
            cascading config.

    Returns:
        Dict with keys:
          status: "skipped_not_found" | "skipped_already_embedded" |
                  "skipped_no_text" | "embedded" | "embed_failed"
          memory_id, ecosystem_id, reason (when applicable)
    """
    # C3: skip when the LLM/embedding backbone is account-down. This task
    # embeds one memory row; with the provider circuit OPEN it can only fail.
    # The row stays orphan (NULL embedding), so sweep_orphan_memory_embeddings
    # re-queues it once the backbone recovers — no work is lost.
    from modules.tasks._llm_gate import llm_backbone_blocked
    _blocked, _reason = llm_backbone_blocked(db=self.db)
    if _blocked:
        logger.info(
            "[MEMORY_BACKFILL] %s skipped — LLM backbone down (%s); sweep re-queues on recovery",
            memory_id, _reason,
        )
        return {
            "status": "skipped_backbone_down",
            "memory_id": memory_id,
            "ecosystem_id": ecosystem_id,
            "reason": _reason,
        }

    from modules.models import AgentMemory
    from modules.conversations.memory_store import LaborForgeMemoryStore

    db = self.db
    row = db.query(AgentMemory).filter(
        AgentMemory.memory_id == memory_id,
        AgentMemory.ecosystem_id == ecosystem_id,
    ).first()

    if row is None:
        logger.info(
            "[MEMORY_BACKFILL] %s not found in eco=%d — likely deleted before "
            "backfill ran; nothing to do.",
            memory_id, ecosystem_id,
        )
        return {
            "status": "skipped_not_found",
            "memory_id": memory_id,
            "ecosystem_id": ecosystem_id,
        }

    # Already has an embedding (per-dim column populated)? Nothing to do.
    if row.embedding_1024 is not None or row.embedding_1536 is not None:
        return {
            "status": "skipped_already_embedded",
            "memory_id": memory_id,
            "ecosystem_id": ecosystem_id,
        }

    text = row.content or ""
    if not text.strip():
        # Defensive: don't try to embed empty content. Mark the row so the
        # sweeper doesn't keep picking it up forever.
        return {
            "status": "skipped_no_text",
            "memory_id": memory_id,
            "ecosystem_id": ecosystem_id,
        }

    try:
        store = LaborForgeMemoryStore(db, ecosystem_id=ecosystem_id)
        result = store._compute_embedding_result(text)
        if not result.ok or not result.vector:
            logger.info(
                "[MEMORY_BACKFILL] embedding still unavailable for %s "
                "(reason=%s); will retry on next sweep.",
                memory_id, result.reason,
            )
            return {
                "status": "embed_failed",
                "memory_id": memory_id,
                "ecosystem_id": ecosystem_id,
                "reason": result.reason,
            }
        store._apply_embedding_to_row(row, result)
        db.commit()
        return {
            "status": "embedded",
            "memory_id": memory_id,
            "ecosystem_id": ecosystem_id,
            "dim": result.dim,
            "model": result.model,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "[MEMORY_BACKFILL] %s failed in eco=%d: %s",
            memory_id, ecosystem_id, exc,
        )
        # Bounded retries via the task config; on exhaustion the sweep
        # task is the final safety net.
        raise self.retry(exc=exc)


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.memory_tasks.sweep_orphan_memory_embeddings',
    max_retries=0,  # safety-net task; failure → next beat tick retries
    soft_time_limit=120,
    time_limit=180,
)
def sweep_orphan_memory_embeddings(self) -> Dict[str, Any]:
    """Find NULL-embedding memory rows older than the deferral grace and
    queue per-row backfill tasks for each.

    Conservative bounds keep the sweep cheap:
      - only rows older than 30 seconds (gives the per-row backfill task
        time to run first; avoids racing fresh fast-path writes)
      - limit per pass: 200 rows (caps queue burst on first run after a
        worker outage)
      - only rows where BOTH embedding_1024 AND embedding_1536 are NULL
        (rows in one dim but not the other are intentional, not orphan)

    Runs every minute via Celery beat. Idempotent — re-queues are a
    no-op (backfill task short-circuits when row is already embedded).
    """
    # A1: skip cheaply when the shared LLM backbone is account-down. This is
    # the every-minute sweep that dominated the June-2026 retry storm — each
    # queued backfill would wait out the embedding slot timeout and fail.
    from modules.tasks._llm_gate import skip_if_backbone_down
    _gate = skip_if_backbone_down("MEMORY.sweep_orphan_memory_embeddings")
    if _gate is not None:
        return _gate

    from modules.models import AgentMemory

    cutoff = datetime.now(timezone.utc) - timedelta(seconds=30)
    orphans = (
        self.db.query(AgentMemory.memory_id, AgentMemory.ecosystem_id)
        .filter(
            AgentMemory.embedding_1024.is_(None),
            AgentMemory.embedding_1536.is_(None),
            AgentMemory.created_at < cutoff,
        )
        .order_by(AgentMemory.created_at.asc())
        .limit(200)
        .all()
    )

    queued = 0
    for memory_id, ecosystem_id in orphans:
        try:
            backfill_memory_embedding.apply_async(
                args=[memory_id, ecosystem_id],
                countdown=1,
            )
            queued += 1
        except Exception as queue_err:  # noqa: BLE001
            # Best-effort: keep sweeping; next tick picks this row up.
            logger.info(
                "[MEMORY_SWEEP] failed to queue %s/eco=%d: %s",
                memory_id, ecosystem_id, queue_err,
            )

    if queued:
        logger.info(
            "[MEMORY_SWEEP] queued backfill for %d orphan embedding row(s)",
            queued,
        )
    return {"queued": queued, "candidates_scanned": len(orphans)}
