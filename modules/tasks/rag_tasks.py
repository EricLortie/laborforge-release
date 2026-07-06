"""
RAG Processing Tasks

Background tasks for document vectorization, chunking, and embedding generation.
These are CPU/GPU intensive and should run in dedicated worker processes.

Uses LLM priority system to ensure background work doesn't block interactive chat.
RAG processing uses LOW priority to yield to user conversations.
"""
import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Tuple

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.tasks.base import DatabaseTask
from modules.models import Task, Content, Agent

logger = logging.getLogger(__name__)

_GRACEFUL_RAG_PAUSE_PATTERNS = [
    "ecosystem unavailable",
    "workspace is temporarily unavailable",
    "ecosystem is inactive",
    "no active vector provider configured",
    "no vector provider configured",
    "no embedding model or provider configured",
    "no default embedding model configured",
    "chromadb not reachable",
    "could not get vector provider instance",
    "provider unavailable",
    "insufficient credits",
    "payment required",
    "quota exceeded",
    "rate limit",
    "too many requests",
    "all providers failed",
    "temporarily disabled due to",
    "platform background processing is paused",
    "platform automation is paused",
    "admin ecosystem is degraded",
]


def _get_rag_processing_filename(content: Content) -> str:
    """Normalize filenames for downstream document validation without changing display names."""
    filename = content.filename or ""
    return filename.replace("/", "__").replace("\\", "__")


def _is_graceful_rag_pause(error_message: str) -> bool:
    """Return True when RAG should pause instead of failing hard."""
    message = (error_message or "").strip().lower()
    if not message:
        return False
    return any(pattern in message for pattern in _GRACEFUL_RAG_PAUSE_PATTERNS)


def _rollback_task_session(self, *, context: str) -> None:
    """Clear a failed SQLAlchemy transaction before the task does more DB work."""
    try:
        self.db.rollback()
    except Exception as rollback_error:
        logger.warning(
            "[RAG] Failed to rollback task DB session during %s: %s",
            context,
            rollback_error,
        )


def _mark_rag_task_paused(self, task: Task, content_id: int, reason: str) -> None:
    """Persist a graceful paused state for retryable RAG blockers."""
    task.status = "paused"
    task.error = reason[:2000] if len(reason) > 2000 else reason
    task.rag_metadata = {
        "processing_stage": "paused",
        "error": reason,
        "progress": task.rag_progress or 0,
        "retry_eligible": True,
        "graceful_pause": True,
    }
    self.db.commit()

    content = self.db.query(Content).filter(Content.id == content_id).first()
    if content:
        content.vector_processing_status = "pending"
        msg = reason if len(reason) <= 2000 else reason[:2000] + "…"
        content.vector_processing_error = msg
        content.vector_processed_at = None
        self.db.commit()


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.rag_tasks.process_document_for_rag',
    max_retries=3,
    default_retry_delay=60,  # 1 minute between retries
    acks_late=True,  # Acknowledge after completion (reliable delivery)
    reject_on_worker_lost=True,  # Re-queue if worker crashes
    soft_time_limit=600,  # 10 minutes soft limit (reduced from 30)
    time_limit=660,  # 11 minutes hard limit
)
def process_document_for_rag(
    self,
    content_id: int,
    ecosystem_id: int,
    task_id: str,
    collection_name: str = None,
    **processing_options
) -> Dict[str, Any]:
    """
    Process a document for RAG (embeddings, chunking, vector storage).
    
    This runs in a dedicated Celery worker process and will NOT block the API.
    Progress updates are stored in Celery's result backend (Redis).
    
    LLM Priority: LOW (background processing)
    - Document vectorization is background work
    - Embedding generation yields to interactive chat
    
    Args:
        content_id: ID of the content to process
        ecosystem_id: Ecosystem ID for multi-tenancy
        task_id: LaborForge Task ID for tracking
        collection_name: Optional collection name
        **processing_options: Chunking strategy, chunk size, overlap, etc.
    
    Returns:
        Dict with success status, chunks created, collection name
    """
    # C3: skip when the LLM/embedding backbone is account-down. RAG processing
    # embeds every chunk; with the provider circuit OPEN each chunk fails on
    # "insufficient credits" (the doc was already left in a non-completed state
    # before this fix). The doc stays eligible, so bootstrap_pending_rag (also
    # gated) re-queues it once the backbone recovers — the work isn't lost.
    # Distinct from _check_rag_system_readiness, which gates on ecosystem/
    # platform degradation, not on the shared provider's credit state.
    from modules.tasks._llm_gate import skip_if_backbone_down
    if skip_if_backbone_down("RAG.process_document_for_rag") is not None:
        return {
            "success": False,
            "paused": True,
            "skipped": True,
            "reason": "LLM backbone unavailable — deferred until provider recovers",
        }

    from modules.launch.convergence_policy import evaluate_launch_convergence

    conv = evaluate_launch_convergence(self.db, "rag", ecosystem_id=ecosystem_id)
    if not conv.allowed:
        return {
            "success": False,
            "paused": True,
            "deferred": True,
            "reason": conv.reason,
            "message": conv.message,
            "resume_after_seconds": conv.resume_after_seconds,
        }

    # Set LLM priority to LOW for RAG processing (embedding calls)
    # This ensures interactive chat always takes precedence
    with celery_llm_priority_context('low_priority'):
        return _process_document_for_rag_impl(
            self, content_id, ecosystem_id, task_id, collection_name, **processing_options
        )


def _check_rag_system_readiness(db, ecosystem_id: int) -> Tuple[bool, str]:
    """
    Verify RAG system dependencies are available before processing.

    Checks:
    1. Ecosystem is active (not degraded/disabled)
    2. Vector provider is configured and accessible
    3. Embedding provider/model is configured
    4. ChromaDB (if used) is reachable

    Returns:
        tuple: (is_ready: bool, error_message: str)
    """
    from modules.services.vector_provider_service import VectorProviderService
    from modules.cascading_config import CascadingConfigManager
    from modules.services.degradation_thresholds import DegradationScope, DegradationStatus
    from modules.models import DegradationState, Ecosystem

    try:
        # RAG processing is part of the repair loop, so warning/degraded
        # background gates must not prevent it from clearing vector failures.
        # Still honor hard stop states where operators intentionally disable work.
        platform_stop = db.query(DegradationState).filter(
            DegradationState.scope == DegradationScope.PLATFORM.value,
            DegradationState.entity_id.is_(None),
            DegradationState.status.in_([
                DegradationStatus.MAINTENANCE.value,
                DegradationStatus.DISABLED.value,
            ]),
            DegradationState.recovered_at.is_(None),
        ).first()
        if platform_stop:
            return False, f"Platform unavailable: {platform_stop.reason or platform_stop.status}"

        ecosystem_stop = db.query(DegradationState).filter(
            DegradationState.scope == DegradationScope.ECOSYSTEM.value,
            DegradationState.entity_id == ecosystem_id,
            DegradationState.status == DegradationStatus.DISABLED.value,
            DegradationState.recovered_at.is_(None),
        ).first()
        if ecosystem_stop:
            return False, f"Ecosystem unavailable: {ecosystem_stop.reason or ecosystem_stop.status}"

        # Check ecosystem is_active flag
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and not ecosystem.is_active:
            return False, f"Ecosystem '{ecosystem.name}' is inactive"

        # Check vector provider
        vector_service = VectorProviderService(db, ecosystem_id)
        provider = vector_service.get_active_provider()
        if not provider:
            return False, "No active vector provider configured"

        # Check embedding model configuration
        cfg = CascadingConfigManager(db)
        embedding_model = cfg.get_vector_setting(ecosystem_id, "default_embedding_model", None)
        if not embedding_model:
            # Also check provider_configs for embedding provider
            all_settings = cfg.get_all_settings_for_ecosystem(ecosystem_id)
            provider_configs = all_settings.get("provider_configs", {})

            # Look for any configured embedding provider
            embedding_providers = ["openai", "anthropic", "cohere", "together", "huggingface"]
            has_embedding_provider = False
            for prov in embedding_providers:
                prov_config = provider_configs.get(prov, {})
                if prov_config.get("is_enabled") and prov_config.get("config_data", {}).get("embedding_model"):
                    has_embedding_provider = True
                    break

            if not has_embedding_provider:
                return False, "No embedding model or provider configured"

        # If using ChromaDB, verify connectivity
        if provider.provider_name == "chroma":
            try:
                import chromadb
                from chromadb.config import Settings as _ChromaSettings
                import os

                chroma_host = os.environ.get("CHROMA_HOST", "chroma")
                chroma_port = int(os.environ.get("CHROMA_PORT", "8000"))
                # anonymized_telemetry=False suppresses the posthog
                # capture() signature mismatch that spams logs.
                client = chromadb.HttpClient(
                    host=chroma_host,
                    port=chroma_port,
                    settings=_ChromaSettings(anonymized_telemetry=False),
                )
                # Simple heartbeat check
                client.heartbeat()
            except Exception as e:
                return False, f"ChromaDB not reachable: {e}"

        return True, ""

    except Exception as e:
        return False, f"System readiness check failed: {e}"


def _process_document_for_rag_impl(
    self,
    content_id: int,
    ecosystem_id: int,
    task_id: str,
    collection_name: str = None,
    **processing_options
) -> Dict[str, Any]:
    """Internal implementation of process_document_for_rag."""
    try:
        _rollback_task_session(self, context="task_start")
        logger.info(f"[RAG] Starting processing for document {content_id} (ecosystem {ecosystem_id})")

        # Get the Task record from database
        task = self.db.query(Task).filter(Task.task_id == task_id).first()
        if not task:
            raise ValueError(f"Task {task_id} not found in database")

        # System readiness check - verify dependencies before processing
        is_ready, readiness_error = _check_rag_system_readiness(self.db, ecosystem_id)
        if not is_ready:
            error_msg = f"RAG system not ready: {readiness_error}"
            if _is_graceful_rag_pause(error_msg):
                logger.warning("[RAG] Pausing processing for content %s: %s", content_id, error_msg)
                _mark_rag_task_paused(self, task, content_id, error_msg)
                return {"success": False, "paused": True, "reason": error_msg}

            logger.error(f"[RAG] {error_msg}")
            task.status = "failed"
            task.error = error_msg
            task.rag_metadata = {
                "processing_stage": "failed",
                "error": error_msg,
                "progress": 0,
                "retry_eligible": True,  # Transient error, eligible for retry via bootstrap
            }
            self.db.commit()
            return {"success": False, "error": error_msg}

        # Update Celery task state (progress tracking)
        self.update_state(
            state='PROGRESS',
            meta={
                'progress': 10,
                'stage': 'Initializing',
                'content_id': content_id
            }
        )
        
        # Update LaborForge Task record
        task.status = "processing"
        task.rag_progress = 10
        task.rag_metadata = {
            "processing_stage": "initializing",
            "progress": 10,
            "stage_details": "Starting document processing",
            "celery_task_id": self.request.id
        }
        self.db.commit()
        
        # Get content record
        content = self.db.query(Content).filter(Content.id == content_id).first()
        if not content:
            raise ValueError(f"Content {content_id} not found")
        
        # Safety check: Verify content is still eligible for RAG processing
        # (This prevents processing files that were marked as ineligible after task creation)
        from modules.services.content_rag_eligibility import ContentRAGEligibilityService
        eligibility_service = ContentRAGEligibilityService(ecosystem_id, self.db)
        
        is_eligible, reason = eligibility_service.is_eligible_for_rag(
            content_id=content_id,
            filename=_get_rag_processing_filename(content),
            mime_type=getattr(content, 'content_type', None)
        )
        
        if not is_eligible:
            logger.warning(f"[RAG] Content {content_id} ({content.filename}) is not eligible for RAG processing: {reason}")
            # Update task and content status
            task.status = "failed"
            task.rag_metadata = {
                'processing_stage': 'failed',
                'error': f"Content not eligible for RAG: {reason}",
                'progress': 0
            }
            content.vector_processing_status = "not_eligible"
            content.vector_processing_error = f"Skipped: {reason}"
            self.db.commit()
            # Don't retry - this is a permanent condition
            return {
                'success': False,
                'error': f"Content not eligible for RAG processing: {reason}",
                'content_id': content_id
            }
        
        logger.info(f"[RAG] Processing document: {content.filename}")
        
        # Update progress - content validation
        self.update_state(state='PROGRESS', meta={'progress': 20, 'stage': 'Validating'})
        task.rag_progress = 20
        task.rag_metadata['processing_stage'] = 'validating'
        task.rag_metadata['progress'] = 20
        task.rag_metadata['stage_details'] = 'Content validated'
        self.db.commit()
        
        # Initialize vector service
        from modules.services.content_vector_service import ContentVectorService
        vector_service = ContentVectorService(self.db, ecosystem_id)
        
        # Update progress - starting vectorization
        self.update_state(state='PROGRESS', meta={'progress': 30, 'stage': 'Chunking'})
        task.rag_progress = 30
        task.rag_metadata['processing_stage'] = 'chunking'
        task.rag_metadata['progress'] = 30
        task.rag_metadata['stage_details'] = 'Chunking document'
        self.db.commit()
        
        # Process content for vector storage (async operation)
        # Run async code in this worker's event loop
        result = asyncio.run(vector_service.process_content_for_vector(
            content_id=content_id,
            collection_name=collection_name,
            processing_options=processing_options
        ))
        
        # Check if processing succeeded
        if not result.get('success', False):
            error_msg = result.get('error', 'Unknown error during vector processing')
            logger.error(f"[RAG] Vector processing failed for content {content_id}: {error_msg}")
            _rollback_task_session(self, context="vector_processing_failure")
            raise RuntimeError(f"Vector processing failed: {error_msg}")
        
        # Update progress - embedding
        self.update_state(state='PROGRESS', meta={'progress': 70, 'stage': 'Embedding'})
        task.rag_progress = 70
        task.rag_metadata['processing_stage'] = 'embedding'
        task.rag_metadata['progress'] = 70
        task.rag_metadata['stage_details'] = f"Generated embeddings for {result.get('chunks_created', 0)} chunks"
        self.db.commit()
        
        # Update progress - finalizing
        self.update_state(state='PROGRESS', meta={'progress': 90, 'stage': 'Finalizing'})
        task.rag_progress = 90
        task.rag_metadata['processing_stage'] = 'finalizing'
        task.rag_metadata['progress'] = 90
        task.rag_metadata['stage_details'] = 'Finalizing vector storage'
        self.db.commit()
        
        # Update task with final results
        task.status = "completed"
        task.rag_progress = 100
        task.rag_result_summary = f"Processed {result.get('chunks_created', 0)} chunks"
        task.rag_metadata = {
            'content_id': content_id,
            'collection_name': result.get('collection_name'),
            'chunks_created': result.get('chunks_created', 0),
            'processing_time': result.get('processing_time', 0),
            'processing_stage': 'completed',
            'progress': 100,
            'stage_details': f"Completed: {result.get('chunks_created', 0)} chunks created"
        }
        task.completed_at = datetime.now(timezone.utc)
        self.db.commit()
        
        logger.info(f"[RAG] Document {content_id} processed successfully: {result.get('chunks_created', 0)} chunks")

        # Trigger auto-summarization based on ecosystem processing mode
        chunks_created = result.get('chunks_created', 0)
        if chunks_created > 0:
            try:
                from modules.services.on_demand_processing import OnDemandProcessingService
                processing_service = OnDemandProcessingService(self.db, ecosystem_id)
                summary_result = processing_service.trigger_content_summary(
                    content_id=content_id,
                    content_title=content.filename,
                    content_type=getattr(content, 'content_type', 'application/octet-stream'),
                    chunk_count=chunks_created,
                    collection_name=result.get('collection_name')
                )
                if summary_result.get('status') == 'skipped':
                    logger.info(
                        "[RAG] Content summarization skipped for %s: %s",
                        content_id, summary_result.get('reason')
                    )
            except Exception as e:
                logger.warning(
                    "[RAG] Failed to trigger content summarization for %s: %s",
                    content_id, e
                )
        else:
            logger.warning(
                "[RAG] Skipping summarization for document %s - no chunks created (empty or unsupported content)",
                content_id
            )
        
        return {
            'success': True,
            'content_id': content_id,
            'chunks_created': result.get('chunks_created', 0),
            'collection_name': result.get('collection_name'),
            'processed_at': datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        error_msg = str(e)
        _rollback_task_session(self, context="exception_handler")
        if _is_graceful_rag_pause(error_msg):
            logger.warning(
                "[RAG] Gracefully pausing document processing (ecosystem_id=%s content_id=%s task_id=%s): %s",
                ecosystem_id,
                content_id,
                task_id,
                error_msg,
            )
            try:
                _rollback_task_session(self, context="pause_persist")
                task = self.db.query(Task).filter(Task.task_id == task_id).first()
                if task:
                    _mark_rag_task_paused(self, task, content_id, error_msg)
            except Exception as pause_db_error:
                logger.error("Failed to persist paused RAG task state: %s", pause_db_error)
            return {"success": False, "paused": True, "reason": error_msg}

        logger.error(
            "[RAG] Failed to process document (ecosystem_id=%s content_id=%s task_id=%s): %s",
            ecosystem_id,
            content_id,
            task_id,
            e,
            exc_info=True,
        )
        
        # Update task status to failed
        try:
            _rollback_task_session(self, context="task_failure_update")
            task = self.db.query(Task).filter(Task.task_id == task_id).first()
            if task:
                task.status = "failed"
                # Store error in BOTH task.error AND rag_metadata for proper status display
                task.error = error_msg[:2000] if len(error_msg) > 2000 else error_msg
                task.rag_metadata = {
                    'processing_stage': 'failed',
                    'error': error_msg,
                    'progress': task.rag_progress or 0
                }
                self.db.commit()
        except Exception as db_error:
            logger.error(f"Failed to update task status: {db_error}")

        # Persist failure on Content row too (so the UI can show a reason).
        # This is safe even when Celery retries; a later retry will set status back to "processing".
        try:
            _rollback_task_session(self, context="content_failure_update")
            content = self.db.query(Content).filter(Content.id == content_id).first()
            if content:
                content.vector_processing_status = "failed"
                # Keep error reasonably sized for UI + DB
                msg = str(e)
                if msg and len(msg) > 2000:
                    msg = msg[:2000] + "…"
                content.vector_processing_error = msg
                content.vector_processed_at = None
                self.db.commit()
        except Exception as content_db_error:
            logger.error("Failed to persist content vector failure (content_id=%s): %s", content_id, content_db_error)

        # Emit a database-backed LogEntry so the failure appears in /logging.
        # Celery workers may not have the API's DatabaseHandler attached, so we write explicitly here.
        try:
            _rollback_task_session(self, context="failure_log_entry")
            import uuid
            import traceback as _traceback
            from modules.models import LogEntry, DetailedLogContext
            from modules.log_handlers_utils import EventCategory, ErrorSeverity

            tb = _traceback.format_exc()
            log_id = str(uuid.uuid4())
            # Include a short error summary in the message so the /logging table is useful without expanding details.
            err_preview = str(e) if e is not None else ""
            if err_preview and len(err_preview) > 180:
                err_preview = err_preview[:180] + "…"
            suffix = f": {err_preview}" if err_preview else ""
            message = f"RAG vectorization failed for content_id={content_id} (task_id={task_id}){suffix}"

            entry = LogEntry(
                log_id=log_id,
                timestamp=datetime.now(timezone.utc),
                level=40,  # ERROR
                message=message,
                logger="modules.tasks.rag_tasks",
                category=EventCategory.SYSTEM.value,
                severity=ErrorSeverity.HIGH.value,
                error_type=type(e).__name__,
                ecosystem_id=ecosystem_id,
                log_scope="ecosystem",
                tenant_isolated=True,
                operation_name="rag_document_processing",
                task_id=str(task_id),
                context={
                    "content_id": content_id,
                    "ecosystem_id": ecosystem_id,
                    "task_id": task_id,
                    "error": str(e),
                    "celery_task_id": getattr(self.request, "id", None),
                },
                has_details=True,
                success=False,
            )
            self.db.add(entry)
            self.db.add(
                DetailedLogContext(
                    log_id=log_id,
                    detailed_context={
                        "content_id": content_id,
                        "ecosystem_id": ecosystem_id,
                        "task_id": task_id,
                        "exception_type": type(e).__name__,
                        "exception_message": str(e),
                    },
                    traceback=tb,
                )
            )
            self.db.commit()
        except Exception as log_db_error:
            logger.error("Failed to emit LogEntry for RAG failure (content_id=%s): %s", content_id, log_db_error)
        
        # Celery will auto-retry based on task config
        raise self.retry(exc=e, countdown=60)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.rag_tasks.reprocess_document',
    max_retries=2,
    acks_late=True
)
def reprocess_document(
    self,
    document_id: int,
    ecosystem_id: int
) -> Dict[str, Any]:
    """
    Re-process an existing vector document with current settings.
    
    Args:
        document_id: Vector document ID to reprocess
        ecosystem_id: Ecosystem ID
    
    Returns:
        Dict with success status
    """
    try:
        logger.info(f"[RAG] Re-processing vector document {document_id}")
        
        from modules.models import EcosystemDocument
        
        doc = self.db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id
        ).first()
        
        if not doc or not doc.content_id:
            raise ValueError(f"Document {document_id} not found or has no content")
        
        # Queue reprocessing as a new RAG task
        from modules.models import Task
        import uuid
        
        task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=ecosystem_id,
            task_type="content_vector_processing",
            status="queued",
            input_data={'content_id': doc.content_id}
        )
        self.db.add(task)
        self.db.commit()
        
        # Queue the processing task
        process_document_for_rag.delay(
            content_id=doc.content_id,
            ecosystem_id=ecosystem_id,
            task_id=task.task_id
        )
        
        return {'success': True, 'task_id': task.task_id}
        
    except Exception as e:
        logger.error(f"[RAG] Re-processing failed: {e}")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.rag_tasks.cleanup_stale_conversation_collections',
    max_retries=1,
    acks_late=True,
    soft_time_limit=300,  # 5 minutes
    time_limit=360,  # 6 minutes
)
def cleanup_stale_conversation_collections(
    self,
    max_age_days: int = 30,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Clean up stale conversation collections.

    Conversation collections that haven't been accessed in max_age_days
    and whose conversations are archived or deleted are removed.

    Args:
        max_age_days: Maximum age in days before collection is considered stale
        dry_run: If True, only report what would be cleaned (no deletion)

    Returns:
        Dict with cleanup results
    """
    try:
        from datetime import timedelta
        from modules.models import Conversation
        from modules.models.vector_db import EcosystemVectorCollection
        from modules.services.vector_provider_service import VectorProviderService

        logger.info(f"[RAG] Starting conversation collection cleanup (max_age={max_age_days} days, dry_run={dry_run})")

        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)

        # Find stale conversation collections
        stale_collections = self.db.query(EcosystemVectorCollection).filter(
            EcosystemVectorCollection.search_tier == "conversation",
            EcosystemVectorCollection.updated_at < cutoff,
        ).all()

        deleted_collections = []
        skipped_collections = []

        for collection in stale_collections:
            conv_id = collection.conversation_id

            if conv_id:
                # Check if conversation still exists and is active
                conversation = self.db.query(Conversation).filter(
                    Conversation.id == conv_id
                ).first()

                # Delete if conversation doesn't exist or is archived
                should_delete = (
                    not conversation or
                    getattr(conversation, 'status', 'active') == 'archived'
                )

                if should_delete:
                    if not dry_run:
                        try:
                            # Delete from vector DB
                            provider_service = VectorProviderService(
                                self.db,
                                collection.ecosystem_id
                            )
                            vector_provider = provider_service._get_vector_provider()
                            if vector_provider:
                                vector_provider.delete_collection(collection.collection_name)

                            # Delete from database
                            self.db.delete(collection)

                        except Exception as e:
                            logger.warning(
                                f"Failed to delete collection {collection.collection_name}: {e}"
                            )
                            skipped_collections.append({
                                "name": collection.collection_name,
                                "reason": str(e)
                            })
                            continue

                    deleted_collections.append(collection.collection_name)
                else:
                    skipped_collections.append({
                        "name": collection.collection_name,
                        "reason": "conversation still active"
                    })

        if not dry_run and deleted_collections:
            self.db.commit()

        logger.info(
            f"[RAG] Conversation collection cleanup complete: "
            f"{len(deleted_collections)} deleted, {len(skipped_collections)} skipped"
        )

        return {
            "success": True,
            "dry_run": dry_run,
            "deleted_count": len(deleted_collections),
            "deleted_collections": deleted_collections,
            "skipped_count": len(skipped_collections),
            "skipped_collections": skipped_collections,
            "max_age_days": max_age_days,
        }

    except Exception as e:
        logger.error(f"[RAG] Conversation collection cleanup failed: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
        }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.rag_tasks.ensure_global_collections',
    max_retries=2,
    acks_late=True,
)
def ensure_global_collections(self) -> Dict[str, Any]:
    """
    Ensure platform and public collections exist.

    This should be called during platform startup to create
    the global singleton collections.

    Returns:
        Dict with creation results
    """
    try:
        from modules.services.tiered_collection_manager import TieredCollectionManager
        from modules.constants import ADMIN_ECOSYSTEM_ID

        logger.info("[RAG] Ensuring global collections exist")

        manager = TieredCollectionManager(self.db, ADMIN_ECOSYSTEM_ID)

        # Run async function
        loop = asyncio.get_event_loop()
        results = loop.run_until_complete(manager.ensure_global_collections_exist())

        self.db.commit()

        logger.info(f"[RAG] Global collections ensured: {results}")

        return {
            "success": True,
            "collections": results,
        }

    except Exception as e:
        logger.error(f"[RAG] Failed to ensure global collections: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
        }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.rag_tasks.update_agent_search_preferences',
    max_retries=1,
    acks_late=True,
    soft_time_limit=120,  # 2 minutes
    time_limit=180,  # 3 minutes
)
def update_agent_search_preferences(
    self,
    agent_id: int,
    ecosystem_id: int,
    blend_existing: bool = True,
    blend_weight: float = 0.7,
) -> Dict[str, Any]:
    """
    Update an agent's search preferences based on citation history.

    This task analyzes the agent's citation patterns and updates their
    search preferences for personalization.

    Args:
        agent_id: ID of the agent to update preferences for
        ecosystem_id: Ecosystem ID
        blend_existing: Whether to blend with existing preferences
        blend_weight: Weight for existing preferences (0-1)

    Returns:
        Dict with update results
    """
    try:
        from modules.services.rag_enhancements import AgentPreferenceLearner

        logger.info(f"[RAG] Updating search preferences for agent {agent_id}")

        learner = AgentPreferenceLearner(self.db, ecosystem_id)
        result = learner.update_agent_preferences(
            agent_id=agent_id,
            blend_existing=blend_existing,
            blend_weight=blend_weight,
        )

        if result.get("success"):
            logger.info(
                f"[RAG] Updated preferences for agent {agent_id}: "
                f"{result.get('citations_analyzed', 0)} citations analyzed"
            )
        else:
            logger.warning(f"[RAG] Failed to update preferences: {result.get('error')}")

        return result

    except Exception as e:
        logger.error(f"[RAG] Failed to update agent preferences: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
        }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.rag_tasks.update_all_agent_preferences',
    max_retries=1,
    acks_late=True,
    soft_time_limit=600,  # 10 minutes
    time_limit=660,  # 11 minutes
)
def update_all_agent_preferences(
    self,
    ecosystem_id: int,
    min_citations: int = 5,
) -> Dict[str, Any]:
    """
    Update search preferences for all agents in an ecosystem with citations.

    This is a batch task that can be scheduled to run periodically.

    Args:
        ecosystem_id: Ecosystem ID
        min_citations: Minimum citations required to update preferences

    Returns:
        Dict with batch update results
    """
    try:
        from sqlalchemy import func
        from modules.models.vector_db import ChunkCitation

        logger.info(f"[RAG] Batch updating search preferences for ecosystem {ecosystem_id}")

        # Find agents with enough citations (filter by ecosystem via agent relationship)
        agents_with_citations = self.db.query(
            ChunkCitation.agent_id,
            func.count(ChunkCitation.id).label("citation_count"),
        ).join(
            Agent, ChunkCitation.agent_id == Agent.id
        ).filter(
            Agent.ecosystem_id == ecosystem_id
        ).group_by(
            ChunkCitation.agent_id
        ).having(
            func.count(ChunkCitation.id) >= min_citations
        ).all()

        results = {
            "updated": 0,
            "skipped": 0,
            "failed": 0,
            "agents": [],
        }

        for agent_id, citation_count in agents_with_citations:
            try:
                # Queue individual update task
                update_agent_search_preferences.delay(
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                )
                results["updated"] += 1
                results["agents"].append({
                    "agent_id": agent_id,
                    "citations": citation_count,
                })
            except Exception as e:
                logger.warning(f"Failed to queue preference update for agent {agent_id}: {e}")
                results["failed"] += 1

        logger.info(
            f"[RAG] Queued preference updates for {results['updated']} agents "
            f"in ecosystem {ecosystem_id}"
        )

        return {
            "success": True,
            "ecosystem_id": ecosystem_id,
            **results,
        }

    except Exception as e:
        logger.error(f"[RAG] Batch preference update failed: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
        }
