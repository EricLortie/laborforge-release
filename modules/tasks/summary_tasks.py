"""
Document Summarization Tasks

Background tasks for generating AI-powered document and conversation summaries.
"""
import asyncio
import logging
from typing import Dict, Any
from sqlalchemy import select

from modules.celery_app import celery_app
from modules.tasks.base import AsyncDatabaseTask
from modules.models import Content

logger = logging.getLogger(__name__)

class NonRetryableSummarizationError(RuntimeError):
    """Raised when summarization fails in a way that should not be auto-retried."""
    pass


@celery_app.task(
    base=AsyncDatabaseTask,
    bind=True,
    name='modules.tasks.summary_tasks.summarize_document',
    max_retries=2,
    default_retry_delay=120,  # 2 minutes between retries
    acks_late=True,
    soft_time_limit=600,  # 10 minutes
    time_limit=660  # 11 minutes
)
def summarize_document(
    self,
    content_id: int,
    ecosystem_id: int,
    content_title: str = None,
    content_type: str = None,
    chunk_count: int = 0,
    collection_name: str = None
) -> Dict[str, Any]:
    """
    Trigger document summarization workflow via Summarizer agent.
    
    This is called automatically after RAG processing completes.
    The Summarizer agent will analyze the document and call create_summary() tool.
    
    Args:
        content_id: Content ID to summarize
        ecosystem_id: Ecosystem ID
        content_title: Document title
        content_type: Document MIME type
        chunk_count: Number of chunks created
        collection_name: Vector collection name
    
    Returns:
        Dict with workflow execution results
    """
    # Cost-control gate (forensics, 2026-06-13 prod run): the Summarizer agent
    # made 2,786 LLM calls / 21.8M input tokens (~41% of the run's spend) into a
    # flapping/open provider circuit; 29% returned "[ALL PROVIDERS FAILED]". This
    # task drives that workflow with large per-document input, so when the shared
    # LLM backbone is account-down, skip cheaply instead of fanning the prompt
    # across the 3-provider retry chain for a guaranteed failure. The bootstrap
    # dispatcher has a softer gate, but worker tasks fire on a stagger AFTER that
    # check and via other triggers (inactivity, API), so they must re-check the
    # circuit at their own execution time. Idempotent: the next bootstrap tick
    # re-queues once the circuit closes.
    from modules.tasks._llm_gate import skip_if_backbone_down
    _gate = skip_if_backbone_down("summarize_document")
    if _gate is not None:
        return _gate

    from modules.database import SessionLocal
    from modules.launch.convergence_policy import evaluate_launch_convergence

    _conv_db = SessionLocal()
    try:
        conv = evaluate_launch_convergence(
            _conv_db,
            "summarize",
            ecosystem_id=ecosystem_id,
            task_type="document_summarization_backfill",
        )
        if not conv.allowed:
            return {
                "success": True,
                "deferred": True,
                "reason": conv.reason,
                "message": conv.message,
                "resume_after_seconds": conv.resume_after_seconds,
            }
    finally:
        _conv_db.close()

    # Fail-fast (no wasted tokens): if create_summary — the load-bearing write
    # tool — is circuit-blocked (e.g. its MCP server is mid-outage), skip cheaply
    # instead of running the Summarizer LLM on a turn that cannot persist anything.
    # filter_available_tools auto-probes the circuit after cooldown, and the
    # summary bootstrap re-queues, so this self-heals once the tool recovers.
    try:
        from modules.mcp.tool_circuit_breaker import get_tool_circuit_breaker_service
        if get_tool_circuit_breaker_service().is_tool_blocked("create_summary", ecosystem_id):
            logger.warning(
                "[SUMMARY] create_summary circuit open (cooldown); skipping document %s "
                "to avoid a doomed LLM run. Re-queues after circuit recovery.",
                content_id,
            )
            return {"status": "skipped", "reason": "create_summary_circuit_open", "content_id": content_id}
    except Exception as _cb_err:
        logger.debug("[SUMMARY] create_summary circuit pre-check failed (continuing): %s", _cb_err)

    async def _async_summarize():
        nonlocal content_title, content_type
        # Create async session INSIDE asyncio.run() context
        from modules.database import get_async_session_local
        from modules.models import EcosystemDocumentChunk
        async_session_factory = get_async_session_local()
        async_db = async_session_factory()

        try:
            logger.info(f"[SUMMARY] Triggering summarization for document {content_id}")

            # Get content and validate it's ready for summarization
            result = await async_db.execute(
                select(Content).filter(Content.id == content_id)
            )
            content = result.scalar_one_or_none()

            if not content:
                raise NonRetryableSummarizationError(
                    f"Content {content_id} not found"
                )

            # Check if document has been vectorized
            if not content.vector_document_id:
                raise NonRetryableSummarizationError(
                    f"Content {content_id} has no vector_document_id - vectorization may have failed"
                )

            if content.vector_processing_status not in ('completed', 'ready_for_chat'):
                raise NonRetryableSummarizationError(
                    f"Content {content_id} vector_processing_status is '{content.vector_processing_status}', not completed"
                )

            # Verify either DB chunks exist or fallback sampling can read the stored file.
            chunks_result = await async_db.execute(
                select(EcosystemDocumentChunk.id)
                .filter(EcosystemDocumentChunk.document_id == content.vector_document_id)
                .limit(1)
            )
            has_db_chunks = chunks_result.scalar_one_or_none() is not None
            if not has_db_chunks:
                from modules.content.document_sampler import sample_document_chunks

                fallback_sample = await sample_document_chunks(
                    collection_name=collection_name or "",
                    content_id=content_id,
                    ecosystem_id=ecosystem_id,
                    sample_strategy="beginning_and_end",
                    max_chunks=1,
                    min_chunks=1,
                )
                if not fallback_sample.get("chunks"):
                    raise NonRetryableSummarizationError(
                        f"Content {content_id} has vector_document_id but no chunks and no storage fallback content"
                    )
                logger.warning(
                    "[SUMMARY] Content %s has no DB chunks; proceeding with storage fallback sampling",
                    content_id,
                )

            # Update title/type from content if not provided
            if not content_title:
                content_title = content.filename
            if not content_type:
                content_type = getattr(content, 'content_type', 'application/octet-stream')
            
            # Initialize workflow trigger with async session
            from modules.conversations.workflow_trigger import WorkflowTrigger
            workflow_trigger = WorkflowTrigger(async_db, ecosystem_id)
            
            # Trigger summarization workflow (async)
            result = await workflow_trigger.trigger_document_summarization(
                content_id=content_id,
                content_title=content_title,
                content_type=content_type,
                chunk_count=chunk_count,
                collection_name=collection_name
            )
            
            if result.get('success'):
                logger.info(
                    f"[SUMMARY] Document {content_id} summarization triggered: "
                    f"workflow_id={result.get('workflow_execution_id')}"
                )
                return result
            else:
                error = result.get("error") or "Unknown error"
                logger.error(
                    "[SUMMARY] Document %s summarization failed (workflow_id=%s): %s",
                    content_id,
                    result.get("workflow_execution_id"),
                    error,
                )
                # Fail the Celery task so it shows up clearly in worker logs and task UIs.
                # Do not auto-retry for workflow definition / configuration errors.
                raise NonRetryableSummarizationError(error)
            
        except Exception as e:
            # Non-retryable failures should be visible immediately (no slow retry loop).
            if isinstance(e, NonRetryableSummarizationError):
                logger.error("[SUMMARY] Non-retryable summarization failure for document %s: %s", content_id, e)
                raise

            logger.error("[SUMMARY] Summarization error for document %s: %s", content_id, e, exc_info=True)
            # Retry with exponential backoff for transient execution issues.
            raise self.retry(exc=e, countdown=120 * (self.request.retries + 1))
        finally:
            # Close async session
            await async_db.close()

    # Check seeding gate - defer task if seeding is in progress to avoid rate limiting
    try:
        from modules.seeding_gate import is_seeding_in_progress
        if is_seeding_in_progress():
            logger.info(
                "[SUMMARY] Seeding in progress - deferring document %s summarization (retry in 5 min)",
                content_id
            )
            # Retry task after 5 minutes to allow seeding to complete
            raise self.retry(countdown=300, max_retries=10)
    except self.MaxRetriesExceededError:
        logger.warning("[SUMMARY] Document %s deferred too many times, proceeding anyway", content_id)
    except Exception as e:
        if "retry" in str(type(e).__name__).lower():
            raise  # Re-raise retry exceptions
        logger.debug("[SUMMARY] Seeding gate check failed: %s", e)

    try:
        from modules.database import SessionLocal
        from modules.services.summary_dedupe_service import begin_summarization_work

        sync_db = SessionLocal()
        try:
            claim = begin_summarization_work(
                sync_db,
                subject_type="document",
                subject_id=content_id,
                ecosystem_id=ecosystem_id,
                trigger_source="summarize_document_worker",
                generation_method="workflow",
                extra={"content_title": content_title, "chunk_count": int(chunk_count or 0)},
            )
            sync_db.commit()
            if not claim.should_queue:
                logger.info("[SUMMARY] Skipping document %s: %s", content_id, claim.message)
                return {"success": True, "skipped": True, "reason": claim.message, "summary_id": claim.summary_id}
        finally:
            sync_db.close()
    except Exception as e:
        logger.warning("[SUMMARY] Reservation claim failed for document %s: %s", content_id, e)
        raise self.retry(exc=e, countdown=120 * (self.request.retries + 1))

    # Run async function in new event loop for Celery prefork workers.
    #
    # On failure, release the reservation so the Celery retry mechanism can
    # actually re-acquire on the next attempt. Without this, the reservation
    # stays in state=running for up to the 2-hour TTL, every retry sees
    # `already_queued` from the dedupe gate, and bails immediately — so the
    # task's max_retries=2 was effectively unused for any failure inside
    # the workflow. NonRetryableSummarizationError still re-raises (operator-
    # facing failure) but also releases so a future manual trigger can run.
    try:
        return asyncio.run(_async_summarize())
    except Exception:
        try:
            from modules.database import SessionLocal as _SessionLocalRelease
            from modules.services.summary_dedupe_service import (
                release_summarization_reservation,
            )
            release_db = _SessionLocalRelease()
            try:
                release_summarization_reservation(
                    release_db,
                    subject_type="document",
                    subject_id=content_id,
                    reason="summarize_document Celery task failed",
                )
                release_db.commit()
            finally:
                release_db.close()
        except Exception as release_err:
            # Reservation release is best-effort — never mask the original
            # exception, just log so the operator can release manually if
            # needed.
            logger.warning(
                "[SUMMARY] Failed to release reservation after summarize_document failure for content %s: %s",
                content_id, release_err,
            )
        raise


@celery_app.task(
    base=AsyncDatabaseTask,
    bind=True,
    name='modules.tasks.summary_tasks.summarize_conversation',
    max_retries=2,
    acks_late=True,
    soft_time_limit=600,  # 10 minutes
    time_limit=660  # 11 minutes
)
def summarize_conversation(
    self,
    conversation_id: int,
    ecosystem_id: int
) -> Dict[str, Any]:
    """
    Trigger conversation summarization workflow.
    
    Args:
        conversation_id: Conversation ID to summarize
        ecosystem_id: Ecosystem ID
    
    Returns:
        Dict with workflow execution results
    """
    # Cost-control gate (forensics, 2026-06-13 prod run): conversation-analysis
    # ran the Summarizer agent into a flapping/open provider circuit, dominating
    # the run's spend with workflow-type conversations that returned "[ALL
    # PROVIDERS FAILED]". When the shared LLM backbone is account-down, skip
    # cheaply rather than starting a multi-turn Summarizer loop that fans the
    # full conversation history across the 3-provider retry chain. The bootstrap
    # dispatcher has a softer gate, but worker tasks fire on a stagger AFTER that
    # check and via other triggers (inactivity, API), so they must re-check the
    # circuit at their own execution time. Idempotent: the next bootstrap tick
    # re-queues once the circuit closes.
    from modules.tasks._llm_gate import skip_if_backbone_down
    _gate = skip_if_backbone_down("summarize_conversation")
    if _gate is not None:
        return _gate

    # Fail-fast (no wasted tokens): skip if create_summary is circuit-blocked.
    # See summarize_document for the rationale; self-heals after circuit recovery.
    try:
        from modules.mcp.tool_circuit_breaker import get_tool_circuit_breaker_service
        if get_tool_circuit_breaker_service().is_tool_blocked("create_summary", ecosystem_id):
            logger.warning(
                "[SUMMARY] create_summary circuit open (cooldown); skipping conversation %s "
                "to avoid a doomed LLM run. Re-queues after circuit recovery.",
                conversation_id,
            )
            return {"status": "skipped", "reason": "create_summary_circuit_open", "conversation_id": conversation_id}
    except Exception as _cb_err:
        logger.debug("[SUMMARY] create_summary circuit pre-check failed (continuing): %s", _cb_err)

    async def _async_summarize():
        # Create async session INSIDE asyncio.run() context
        from modules.database import get_async_session_local
        async_session_factory = get_async_session_local()
        async_db = async_session_factory()
        
        try:
            logger.info(f"[SUMMARY] Triggering summarization for conversation {conversation_id}")
            
            # Initialize workflow trigger with async session
            from modules.conversations.workflow_trigger import WorkflowTrigger
            workflow_trigger = WorkflowTrigger(async_db, ecosystem_id)
            
            # Trigger conversation analysis workflow (async)
            result = await workflow_trigger.trigger_conversation_analysis(
                conversation_id=conversation_id
            )
            
            if result.get('success'):
                logger.info(
                    f"[SUMMARY] Conversation {conversation_id} analysis triggered: "
                    f"workflow_id={result.get('workflow_execution_id')}"
                )
                return result

            # success=False — fail loudly so the outer wrapper's release
            # path fires and the reservation gets unblocked. Mirrors the
            # document-summarization path (lines 143-153). Without raising,
            # the wrapper at the bottom of this task ONLY catches
            # exceptions, so soft failures from workflow_trigger were
            # silently returned and left the Summary row stuck at
            # status='draft' with reservation state='running' until the
            # 2-hour TTL expired.
            error = result.get("error") or "Unknown error"
            logger.error(
                "[SUMMARY] Conversation %s analysis failed (workflow_id=%s): %s",
                conversation_id,
                result.get("workflow_execution_id"),
                error,
            )
            raise NonRetryableSummarizationError(error)

        except Exception as e:
            # Non-retryable failures should be visible immediately — same
            # pattern as summarize_document. NonRetryableSummarizationError
            # is the soft-failure signal from workflow_trigger; let it
            # propagate so the outer wrapper releases the reservation.
            if isinstance(e, NonRetryableSummarizationError):
                logger.error(
                    "[SUMMARY] Non-retryable conversation summarization failure for conversation %s: %s",
                    conversation_id, e,
                )
                raise

            logger.error(f"[SUMMARY] Conversation summarization failed: {e}")
            logger.exception("Full traceback:")
            raise self.retry(exc=e)
        finally:
            # Close async session
            await async_db.close()

    # Check seeding gate - defer task if seeding is in progress to avoid rate limiting
    try:
        from modules.seeding_gate import is_seeding_in_progress
        if is_seeding_in_progress():
            logger.info(
                "[SUMMARY] Seeding in progress - deferring conversation %s summarization (retry in 5 min)",
                conversation_id
            )
            # Retry task after 5 minutes to allow seeding to complete
            raise self.retry(countdown=300, max_retries=10)
    except self.MaxRetriesExceededError:
        logger.warning("[SUMMARY] Conversation %s deferred too many times, proceeding anyway", conversation_id)
    except Exception as e:
        if "retry" in str(type(e).__name__).lower():
            raise  # Re-raise retry exceptions
        logger.debug("[SUMMARY] Seeding gate check failed: %s", e)

    try:
        from modules.database import SessionLocal
        from modules.services.summary_dedupe_service import begin_summarization_work
        from modules.models import Conversation

        sync_db = SessionLocal()
        try:
            conversation = sync_db.query(Conversation).filter(Conversation.id == conversation_id).first()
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
            if conversation and (
                (conversation.title or "").startswith(operational_prefixes)
                or conversation.conversation_type == "journal"
            ):
                logger.info(
                    "[SUMMARY] Skipping operational conversation %s (%s)",
                    conversation_id,
                    conversation.title,
                )
                return {
                    "success": True,
                    "skipped": True,
                    "reason": "system/journal/operational conversation",
                }

            claim = begin_summarization_work(
                sync_db,
                subject_type="conversation",
                subject_id=conversation_id,
                ecosystem_id=ecosystem_id,
                trigger_source="summarize_conversation_worker",
                generation_method="workflow",
            )
            sync_db.commit()
            if not claim.should_queue:
                logger.info("[SUMMARY] Skipping conversation %s: %s", conversation_id, claim.message)
                return {"success": True, "skipped": True, "reason": claim.message, "summary_id": claim.summary_id}
        finally:
            sync_db.close()
    except Exception as e:
        logger.warning("[SUMMARY] Reservation claim failed for conversation %s: %s", conversation_id, e)
        raise self.retry(exc=e, countdown=120 * (self.request.retries + 1))

    # Run async function in new event loop for Celery prefork workers.
    # See summarize_document for the same dedup-failure-release rationale —
    # without releasing the reservation on failure, Celery retries are
    # swallowed by the dedupe gate until the 2-hour TTL.
    try:
        return asyncio.run(_async_summarize())
    except Exception:
        try:
            from modules.database import SessionLocal as _SessionLocalRelease
            from modules.services.summary_dedupe_service import (
                release_summarization_reservation,
            )
            release_db = _SessionLocalRelease()
            try:
                release_summarization_reservation(
                    release_db,
                    subject_type="conversation",
                    subject_id=conversation_id,
                    reason="summarize_conversation Celery task failed",
                )
                release_db.commit()
            finally:
                release_db.close()
        except Exception as release_err:
            logger.warning(
                "[SUMMARY] Failed to release reservation after summarize_conversation failure for conversation %s: %s",
                conversation_id, release_err,
            )
        raise


@celery_app.task(
    base=AsyncDatabaseTask,
    bind=True,
    name='modules.tasks.summary_tasks.check_conversation_inactivity',
    max_retries=0,  # No retries - inactivity checks are fire-and-forget
    acks_late=True,
    soft_time_limit=60,
    time_limit=90
)
def check_conversation_inactivity(
    self,
    conversation_id: int,
    ecosystem_id: int
) -> Dict[str, Any]:
    """
    Check if a conversation is still inactive and trigger summarization if so.

    This task is scheduled after each message with a delay. When it runs,
    it checks if any new messages have been added since scheduling.
    If not, it triggers summarization.

    Args:
        conversation_id: Conversation ID to check
        ecosystem_id: Ecosystem ID

    Returns:
        Dict with check result
    """
    from modules.database import SessionLocal
    from modules.models import Conversation, Message
    from datetime import datetime, timezone, timedelta
    from modules.launch.convergence_policy import evaluate_launch_convergence

    db = SessionLocal()
    try:
        conv = evaluate_launch_convergence(
            db,
            "summarize",
            ecosystem_id=ecosystem_id,
            task_type="conversation_summarization_backfill",
        )
        if not conv.allowed:
            return {
                "status": "deferred",
                "reason": conv.reason,
                "resume_after_seconds": conv.resume_after_seconds,
            }

        # Get conversation and check last activity
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id
        ).first()

        if not conversation:
            return {"status": "skipped", "reason": "conversation not found"}

        # Skip workflow-created conversations to prevent feedback loops
        # These are created by workflows calling agents and should not trigger
        # additional analysis workflows
        if conversation.title and (
            conversation.title.startswith("Workflow agent call:") or
            conversation.title.startswith("Workflow multi-agent") or
            conversation.title.startswith("Summarization Session:") or
            conversation.workflow_id is not None
        ):
            logger.debug(
                f"[INACTIVITY] Skipping workflow-created conversation {conversation_id}: {conversation.title[:50]}"
            )
            return {"status": "skipped", "reason": "workflow-created conversation"}

        # Check ecosystem processing settings
        from modules.services.on_demand_processing import OnDemandProcessingService
        processing_service = OnDemandProcessingService(db, ecosystem_id)

        if not processing_service.should_process_immediately("conversation_summary"):
            return {"status": "skipped", "reason": "batch mode enabled"}

        config = processing_service.get_processing_config("conversation_summary")
        inactivity_minutes = config.get("inactivity_minutes", 5)
        min_messages = config.get("min_messages", 2)

        # Get message count
        message_count = db.query(Message).filter(
            Message.conversation_id == conversation_id
        ).count()

        if message_count < min_messages:
            return {
                "status": "skipped",
                "reason": f"below message threshold ({message_count}/{min_messages})"
            }

        # Check last activity
        last_activity = conversation.last_activity_at or conversation.updated_at
        if last_activity:
            if last_activity.tzinfo is None:
                last_activity = last_activity.replace(tzinfo=timezone.utc)

            now = datetime.now(timezone.utc)
            inactive_for = (now - last_activity).total_seconds() / 60

            if inactive_for < inactivity_minutes:
                # Still active, schedule another check
                from modules.services.on_demand_processing import schedule_inactivity_check
                remaining_seconds = int((inactivity_minutes - inactive_for) * 60) + 30
                schedule_inactivity_check(conversation_id, ecosystem_id, remaining_seconds)
                return {
                    "status": "rescheduled",
                    "reason": f"still active ({inactive_for:.1f}/{inactivity_minutes} min)"
                }

        # Conversation is inactive, trigger summarization
        result = processing_service.trigger_conversation_summary(
            conversation_id,
            message_count=message_count,
            force=True  # Skip inactivity check since we just did it
        )

        logger.info(
            f"[INACTIVITY] Triggered summarization for conversation {conversation_id}: {result}"
        )
        return result

    except Exception as e:
        logger.error(f"[INACTIVITY] Check failed for conversation {conversation_id}: {e}")
        return {"status": "error", "error": str(e)}
    finally:
        db.close()


@celery_app.task(
    base=AsyncDatabaseTask,
    bind=True,
    name='modules.tasks.summary_tasks.trigger_entity_summarization',
    max_retries=2,
    default_retry_delay=60,
    acks_late=True,
    soft_time_limit=300,  # 5 minutes
    time_limit=360  # 6 minutes
)
def trigger_entity_summarization(
    self,
    subject_type: str,
    subject_id: int,
    ecosystem_id: int,
    user_id: int = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Generic Celery task to trigger entity summarization.

    This is the async entry point for the SummaryTriggerService.
    Use this when you want fire-and-forget summarization from non-async code.

    Args:
        subject_type: Type of entity (e.g., "job_template", "workflow")
        subject_id: ID of the entity
        ecosystem_id: Ecosystem context
        user_id: Optional user who triggered summarization
        force_refresh: If True, regenerate even if summary exists

    Returns:
        Dict with status and optional task_id
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        logger.info(
            f"[SUMMARY] Async trigger for {subject_type} #{subject_id} "
            f"(ecosystem={ecosystem_id}, force={force_refresh})"
        )

        from modules.services.summary_trigger_service import SummaryTriggerService
        service = SummaryTriggerService(db)

        result = service.trigger_summarization(
            subject_type=subject_type,
            subject_id=subject_id,
            ecosystem_id=ecosystem_id,
            user_id=user_id,
            force_refresh=force_refresh,
        )

        if result.get("status") == "error":
            logger.warning(
                f"[SUMMARY] Failed to trigger {subject_type} #{subject_id}: "
                f"{result.get('message')}"
            )
        else:
            logger.info(
                f"[SUMMARY] Triggered {subject_type} #{subject_id}: "
                f"status={result.get('status')}, task={result.get('task_id')}"
            )

        return result

    except Exception as e:
        logger.error(
            f"[SUMMARY] Error triggering {subject_type} #{subject_id}: {e}",
            exc_info=True
        )
        raise self.retry(exc=e)
    finally:
        db.close()

