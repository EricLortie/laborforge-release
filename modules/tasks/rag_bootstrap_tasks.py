"""
RAG Bootstrap Tasks

These tasks exist to make production resets / seeds "self-healing":
- Seeded documents may be inserted before an embedding model or vector provider is configured.
- Once configuration is added (via UI/settings), we should automatically queue RAG processing
  for any eligible documents that are still unprocessed.

This avoids requiring manual "reprocess" clicks after a reset.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)

STALE_RAG_ACTIVE_SECONDS = 1800


def _parse_embedding_model_ref(
    embedding_model: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    """Split ``"provider:model"`` into ``(llm_provider, circuit_model)``.

    The configured ``embedding_model`` in
    ``ecosystem_vector_providers.embedding_model`` uses the canonical
    ``"provider:model"`` format with a colon separator, e.g.
    ``"openrouter:qwen/qwen3-embedding-8b"`` (see the parsing
    convention pinned in ``modules/utils.py:563-565`` and
    ``modules/services/embedding_service.py:325``).

    The ``provider_circuit_breakers`` table, however, stores the model
    in flattened ``"provider/model"`` slash-format — the same string
    LiteLLM uses internally (e.g.
    ``"openrouter/qwen/qwen3-embedding-8b"``). The chat-path preflight
    in ``modules/scheduler/__init__.py::_execute_agent_task`` consults
    circuit state with that slash-format key, so we have to match it
    here too.

    Returns ``(None, None)`` when ``embedding_model`` is missing or
    malformed — the caller treats that as "circuit-unknown, proceed"
    and lets the per-task ``_is_graceful_rag_pause`` path catch any
    real failure.
    """
    if not embedding_model or ":" not in embedding_model:
        return None, None
    llm_provider, _, model_name = embedding_model.partition(":")
    llm_provider = llm_provider.strip()
    model_name = model_name.strip()
    if not llm_provider or not model_name:
        return None, None
    # Circuit-breaker storage is "provider/model" with provider prefix.
    circuit_model = f"{llm_provider}/{model_name}"
    return llm_provider, circuit_model


def _embedding_circuit_open(
    db,
    *,
    ecosystem_id: int,
    embedding_model: Optional[str],
) -> Optional[str]:
    """Return a short reason string when the embedding provider's
    circuit breaker is open at any check scope, otherwise ``None``.

    Mirrors the chat-path pre-flight in
    ``modules/scheduler/__init__.py::_execute_agent_task`` that gates
    new conversation creation on circuit health. Without this, the
    RAG bootstrap beat (every 5 minutes) keeps queuing new tasks
    against a provider that's known-down — each new task gets paused
    immediately and the paused-task count grows unboundedly. Observed
    2026-06-02: 189 paused RAG tasks accumulated over 4h because
    bootstrap kept firing while the OpenRouter embedding circuit was
    open.

    Why this matters here even though embedding tasks themselves
    correctly call ``_is_graceful_rag_pause`` and pause cleanly: the
    bootstrap's existing dedup check (``_has_active_rag_task``) only
    counts ``scheduled / queued / processing`` tasks, not ``paused``.
    So a paused task doesn't prevent a new bootstrap from queuing
    another fresh task for the same content — the cycle never stops
    until the circuit closes. Gating bootstrap on the circuit state
    is the smaller intervention that interrupts that cycle without
    changing the per-task pause semantics.

    Embedding providers often share credentials with the chat
    provider (same OpenRouter account, same OpenAI org). So when the
    chat circuit opens for ``budget``, the embedding circuit is
    already at risk; checking the embedding circuit at the same
    three scopes the chat preflight checks (ecosystem-pinned,
    global-model, global-provider) catches the shared-cred failure
    on whichever scope tripped first.

    The previous version of this helper accepted
    ``embedding_provider`` from the caller, who passed
    ``EcosystemVectorProvider.provider_name``. That was a bug — that
    field is the vector STORAGE backend (e.g. ``"pgvector"``), not
    the LLM provider behind embeddings (``"openrouter"``). The
    circuit-breaker lookup against ``"pgvector"`` always returned
    CLOSED because that's a storage backend with no circuit, so the
    gate never fired and 270+ paused RAG tasks accumulated post-fix.
    Now we parse the LLM provider out of ``embedding_model`` ourselves
    using the canonical ``"provider:model"`` convention, eliminating
    the call-site footgun entirely.
    """
    llm_provider, circuit_model = _parse_embedding_model_ref(embedding_model)
    if not llm_provider:
        return None
    try:
        from modules.services.provider_health_service import (
            ProviderHealthService,
        )
    except Exception:
        # Health service unavailable — don't block bootstrap on it;
        # individual tasks will still pause gracefully on real
        # failure via _is_graceful_rag_pause.
        return None

    health_service = ProviderHealthService(db)
    checks = (
        (ecosystem_id, circuit_model, "ecosystem"),
        (None, circuit_model, "global model"),
        (None, None, "global provider"),
    )
    for scope_eco, scope_model, scope_label in checks:
        try:
            circuit_info = health_service.get_circuit_state(
                provider=llm_provider,
                model=scope_model,
                ecosystem_id=scope_eco,
            )
        except Exception:
            # Probe failure — don't block bootstrap on observability
            # errors; treat as "circuit unknown, proceed".
            continue
        state_value = getattr(getattr(circuit_info, "state", None), "value", None)
        if state_value == "open":
            error_type = (
                getattr(circuit_info, "last_error_type", None) or "unknown"
            )
            return f"circuit_open ({scope_label}, {error_type})"
    return None


def _has_active_rag_task(db, *, ecosystem_id: int, content_id: int) -> bool:
    """
    Best-effort check to avoid creating duplicate RAG tasks for the same content.

    We avoid JSON-path SQL dialect differences by loading a bounded set and checking in Python.
    """
    from modules.models import Task

    now = datetime.now(timezone.utc)
    candidates = (
        db.query(Task)
        .filter(
            Task.ecosystem_id == ecosystem_id,
            Task.action_type == "rag_document_processing",
            Task.status.in_(["scheduled", "queued", "processing", "paused"]),
        )
        .order_by(Task.id.desc())
        .limit(250)
        .all()
    )
    for t in candidates:
        try:
            if int((t.input_data or {}).get("content_id") or -1) == int(content_id):
                if str(t.status or "").lower() == "paused":
                    meta = t.rag_metadata if isinstance(t.rag_metadata, dict) else {}
                    if not meta.get("retry_eligible", True):
                        continue
                updated_at = t.updated_at or t.created_at
                if updated_at:
                    if updated_at.tzinfo is None:
                        updated_at = updated_at.replace(tzinfo=timezone.utc)
                    if (now - updated_at).total_seconds() > STALE_RAG_ACTIVE_SECONDS:
                        continue
                return True
        except Exception:
            continue
    return False


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.rag_bootstrap_tasks.bootstrap_pending_rag",
    max_retries=1,
    default_retry_delay=60,
)
def bootstrap_pending_rag(
    self,
    ecosystem_id: Optional[int] = None,
    limit: int = 15,
) -> Dict[str, Any]:
    """
    Find unprocessed documents and queue RAG processing when configuration exists.

    This is safe to run periodically:
    - It only considers Content rows that are not yet completed and are eligible.
    - It checks for existing in-flight RAG tasks to avoid duplication.
    """
    # A1: skip cheaply when the shared LLM backbone is account-down. RAG
    # bootstrap embeds document bodies; otherwise it retries against an open
    # provider circuit every 5 min.
    from modules.tasks._llm_gate import skip_if_backbone_down
    _gate = skip_if_backbone_down("RAG.bootstrap_pending_rag")
    if _gate is not None:
        return _gate

    from modules.launch.convergence_policy import evaluate_launch_convergence

    conv = evaluate_launch_convergence(self.db, "rag", ecosystem_id=ecosystem_id)
    if not conv.allowed:
        return {
            "success": True,
            "deferred": True,
            "reason": conv.reason,
            "message": conv.message,
            "resume_after_seconds": conv.resume_after_seconds,
        }

    with celery_llm_priority_context("low_priority"):
        return _bootstrap_pending_rag_impl(self, ecosystem_id=ecosystem_id, limit=limit)


def _bootstrap_pending_rag_impl(self, *, ecosystem_id: Optional[int], limit: int) -> Dict[str, Any]:
    from modules.models import Content

    started_at = datetime.now(timezone.utc)
    processed = 0
    queued = 0
    skipped_no_config = 0
    skipped_ineligible = 0
    skipped_already_queued = 0
    skipped_circuit_open = 0
    errors: list[str] = []

    # Include "failed" only when it looks like a transient config/provider issue.
    # We do NOT want to endlessly retry true document parsing/format errors.
    TRANSIENT_FAILURE_HINTS = [
        "Could not get vector provider instance",
        "No active vector provider configured",
        "No vector provider configured",
        "No default embedding model configured",
        "Vector processing failed: Could not get vector provider instance",
        # Rate limiting / throttling errors are transient
        "Timeout waiting for LLM slot",
        "Per-hour limit exceeded",
        "Per-minute limit exceeded",
        "rate limit",
        "Rate limit",
        "429",
        "too many requests",
        "Too Many Requests",
        # Transient embedding failures
        "LLM embeddings transient failure",
        # Collection creation failures (often due to provider/credit issues)
        "Failed to get or create collection",
        # Storage failures caused by provider/config changes can be retried after
        # the vector path is fixed; document parsing errors are still excluded.
        "Failed to store chunks in vector database",
        "PGVector dimension mismatch",
        "Embedding dimensionality mismatch",
        "invalid embedding type",
        "empty embedding",
        "No cookie auth credentials found",
        "Insufficient credits",
        # Provider exhaustion
        "ALL PROVIDERS FAILED",
    ]

    q = (
        self.db.query(Content)
        .filter(Content.vector_processing_status.in_(["pending", "not_started", "failed", "queued", "processing"]))
        .filter(Content.vector_processing_status != "not_eligible")
        .order_by(Content.uploaded_at.asc())
    )
    if ecosystem_id is not None:
        q = q.filter(Content.ecosystem_id == ecosystem_id)

    contents = q.limit(max(1, int(limit))).all()
    if not contents:
        return {
            "success": True,
            "processed": 0,
            "queued": 0,
            "skipped_no_config": 0,
            "skipped_ineligible": 0,
            "skipped_already_queued": 0,
            "skipped_circuit_open": 0,
            "duration_ms": int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000),
        }

    from modules.cascading_config import CascadingConfigManager
    from modules.services.content_rag_eligibility import ContentRAGEligibilityService
    from modules.services.rag_task_service import RAGTaskService
    from modules.services.vector_provider_service import VectorProviderService

    for content in contents:
        processed += 1
        eco_id = int(content.ecosystem_id or 0)
        if not eco_id:
            skipped_ineligible += 1
            continue

        try:
            current_status = (content.vector_processing_status or "").strip()

            if current_status in ("queued", "processing") and _has_active_rag_task(
                self.db,
                ecosystem_id=eco_id,
                content_id=int(content.id),
            ):
                skipped_already_queued += 1
                continue

            # If a previous attempt failed, only retry if it looks transient/config-related.
            if current_status == "failed":
                err = (content.vector_processing_error or "").strip()
                if not err:
                    # Unknown failure: do not auto-retry.
                    skipped_ineligible += 1
                    continue
                if not any(hint in err for hint in TRANSIENT_FAILURE_HINTS):
                    # Non-transient failure: keep failed until manual reprocess.
                    skipped_ineligible += 1
                    continue

            # Eligibility (skip "not_eligible" silently)
            eligibility_service = ContentRAGEligibilityService(eco_id, self.db)
            is_eligible, reason = eligibility_service.is_eligible_for_rag(
                content_id=int(content.id),
                filename=content.filename,
                mime_type=None,
            )
            if not is_eligible:
                content.vector_processing_status = "not_eligible"
                content.vector_processing_error = None
                self.db.commit()
                skipped_ineligible += 1
                logger.info(
                    "[RAG_BOOTSTRAP] Skipping content_id=%s (ecosystem=%s): not eligible (%s)",
                    content.id,
                    eco_id,
                    reason,
                )
                continue

            # Config prerequisites: embedding model + vector provider
            cfg = CascadingConfigManager(self.db)
            embedding_model = cfg.get_vector_setting(eco_id, "default_embedding_model", None)
            if not embedding_model:
                content.vector_processing_status = "not_started"
                content.vector_processing_error = None
                self.db.commit()
                skipped_no_config += 1
                continue

            vector_service = VectorProviderService(self.db, eco_id)
            provider = vector_service.get_active_provider()
            if not provider:
                content.vector_processing_status = "not_started"
                content.vector_processing_error = None
                self.db.commit()
                skipped_no_config += 1
                continue

            # Circuit-breaker pre-flight: if the embedding provider's
            # circuit is open, every new RAG task we queue will fail
            # the same way and end up paused. The per-task
            # ``_is_graceful_rag_pause`` path handles that pause
            # cleanly, but the existing dedup (``_has_active_rag_task``)
            # only counts scheduled/queued/processing tasks — paused
            # ones don't block requeue. Without this gate, the beat
            # accumulates new paused tasks every cycle while the
            # provider is down. Mirrors the chat preflight at
            # modules/scheduler/__init__.py::_execute_agent_task.
            #
            # We pass ``embedding_model`` only; the helper extracts
            # the LLM provider from its ``"provider:model"`` prefix.
            # Earlier versions of this call passed
            # ``provider.provider_name`` (the vector STORAGE backend,
            # e.g. "pgvector") as the LLM provider name — wrong, the
            # circuit lookup found no matching breaker and never
            # fired. See _parse_embedding_model_ref docstring.
            circuit_reason = _embedding_circuit_open(
                self.db,
                ecosystem_id=eco_id,
                embedding_model=embedding_model,
            )
            if circuit_reason is not None:
                # Don't change content state — leave it pending so the
                # next sweep (after recovery) picks it back up. Just
                # don't queue a doomed-to-pause task now.
                skipped_circuit_open += 1
                logger.info(
                    "[RAG_BOOTSTRAP] Skipping content_id=%s (ecosystem=%s): "
                    "embedding_model=%s %s",
                    content.id,
                    eco_id,
                    embedding_model,
                    circuit_reason,
                )
                continue

            # Dedup: don't spawn duplicates
            if _has_active_rag_task(self.db, ecosystem_id=eco_id, content_id=int(content.id)):
                # If content is still marked pending, bump it to queued to reflect reality.
                if content.vector_processing_status != "queued":
                    content.vector_processing_status = "queued"
                    content.vector_processing_error = None
                    self.db.commit()
                skipped_already_queued += 1
                continue

            # Queue with staggered delay to avoid rate limiting from embedding providers
            # Each task is delayed by (queued * 5) seconds to spread the load
            stagger_delay = queued * 5
            rag_service = RAGTaskService(self.db, eco_id)
            rag_service.create_document_processing_task(
                content_id=int(content.id),
                created_by_user_id=int(content.created_by_user_id or 1),
                created_by_agent_id=int(content.agent_id) if content.agent_id else None,
                priority="normal",
                stagger_delay=stagger_delay,
            )
            content.vector_processing_status = "queued"
            content.vector_processing_error = None
            self.db.commit()
            queued += 1
            logger.info("[RAG_BOOTSTRAP] Queued RAG for content_id=%s (ecosystem=%s, delay=%ds)", content.id, eco_id, stagger_delay)

        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            errors.append(f"content_id={getattr(content,'id',None)} ecosystem_id={getattr(content,'ecosystem_id',None)} {msg}")
            try:
                content.vector_processing_status = "failed"
                content.vector_processing_error = msg
                self.db.commit()
            except Exception:
                pass
            logger.error("[RAG_BOOTSTRAP] Failed: %s", msg, exc_info=True)

    if queued >= 3:
        try:
            from modules.services.incident_review_service import (
                IncidentReviewSignal,
                create_incident_review_signal,
            )

            create_incident_review_signal(
                self.db,
                IncidentReviewSignal(
                    incident_type="rag_vectorization_recovery",
                    affected_subsystem="rag-vectorization",
                    scope="ecosystem" if ecosystem_id is not None else "platform",
                    entity_id=ecosystem_id,
                    recovery_state="recovered",
                    severity="medium",
                    title="RAG vectorization recovery batch queued",
                    summary=f"RAG bootstrap queued {queued} retryable content item(s) for vectorization.",
                    source_type="celery_task",
                    source_id=None,
                    evidence={
                        "processed": processed,
                        "queued": queued,
                        "skipped_no_config": skipped_no_config,
                        "skipped_ineligible": skipped_ineligible,
                        "skipped_already_queued": skipped_already_queued,
                        "errors": errors[:10] if errors else [],
                        "started_at": started_at.isoformat(),
                    },
                    created_by="rag_bootstrap_tasks",
                ),
            )
        except Exception as review_error:
            logger.warning(
                "[RAG_BOOTSTRAP] Failed to create incident review signal: %s",
                review_error,
            )

    return {
        "success": len(errors) == 0,
        "processed": processed,
        "queued": queued,
        "skipped_no_config": skipped_no_config,
        "skipped_ineligible": skipped_ineligible,
        "skipped_already_queued": skipped_already_queued,
        "skipped_circuit_open": skipped_circuit_open,
        "errors": errors[:10] if errors else None,
        "duration_ms": int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000),
    }


def refile_misrouted_vectors_core(
    db,
    *,
    ecosystem_id: Optional[int] = None,
    limit: int = 1000,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """Re-file already-vectorized content that is ecosystem-visible but was
    physically stored in an agent-specific collection (the pre-fix routing bug
    where collection selection followed the ingesting agent's identity instead of
    the content's declared visibility).

    For each affected document the chunk vectors are MOVED from the agent
    collection to the ecosystem-wide collection in the vector DB — preserving the
    stored embeddings, so this runs even when the embedding backbone is down — and
    the Postgres rows (EcosystemDocument, EcosystemDocumentChunk, Content) are
    repointed to the ecosystem-wide collection.

    Idempotent: once a content row is repointed it no longer matches the
    agent-specific filter, so re-running drains the backlog. ``dry_run=True``
    (default) reports what WOULD move without changing anything.
    """
    from modules.models import (
        Content,
        EcosystemDocument,
        EcosystemDocumentChunk,
        EcosystemVectorCollection,
        EcosystemVectorProvider,
    )
    from modules.services.content_vector_service import (
        ContentVectorService,
        resolve_content_collection_routing,
    )
    from modules.services.vector_provider_service import VectorProviderService

    started_at = datetime.now(timezone.utc)
    examined = 0
    refiled = 0
    chunks_moved = 0
    skipped_no_document = 0
    skipped_no_chunks = 0
    skipped_unsupported = 0
    errors: list[str] = []
    affected_collection_ids: set[int] = set()

    q = (
        db.query(Content, EcosystemVectorCollection)
        .join(EcosystemVectorCollection, Content.vector_collection_id == EcosystemVectorCollection.id)
        .filter(EcosystemVectorCollection.is_agent_specific == True)  # noqa: E712
        .order_by(Content.id.asc())
    )
    if ecosystem_id is not None:
        q = q.filter(Content.ecosystem_id == ecosystem_id)

    candidates = q.limit(max(1, int(limit))).all()

    provider_instances: dict = {}
    vps_by_eco: dict = {}

    for content, source_collection in candidates:
        # Route by the content's declared visibility. Only re-file rows that should
        # live in the ecosystem-wide collection (target agent id is None).
        target_agent_id, _vis, _tier = resolve_content_collection_routing(content)
        if target_agent_id is not None:
            continue
        examined += 1
        eco = source_collection.ecosystem_id
        try:
            document = (
                db.query(EcosystemDocument)
                .filter(EcosystemDocument.id == content.vector_document_id)
                .first()
                if content.vector_document_id
                else None
            )
            if document is None:
                skipped_no_document += 1
                continue

            chunks = (
                db.query(EcosystemDocumentChunk)
                .filter(EcosystemDocumentChunk.document_id == document.id)
                .all()
            )
            vector_ids = [c.vector_id for c in chunks if c.vector_id]
            if not vector_ids:
                skipped_no_chunks += 1
                continue

            vps = vps_by_eco.get(eco)
            if vps is None:
                vps = VectorProviderService(db, eco)
                vps_by_eco[eco] = vps

            provider_row = (
                db.query(EcosystemVectorProvider)
                .filter(EcosystemVectorProvider.id == source_collection.provider_id)
                .first()
            )

            # Probe-free: resolve the ecosystem-wide collection from the source's
            # known dimension (no embedding call).
            target_collection = vps.get_or_create_ecosystem_collection_for_dimension(
                dimension=source_collection.embedding_dimension,
                embedding_model=source_collection.created_for_model,
                provider=provider_row,
            )
            if target_collection is None:
                errors.append(f"content_id={content.id}: could not resolve target ecosystem collection")
                continue
            if target_collection.id == source_collection.id:
                continue

            if dry_run:
                refiled += 1
                chunks_moved += len(vector_ids)
                affected_collection_ids.add(source_collection.id)
                affected_collection_ids.add(target_collection.id)
                continue

            key = (eco, source_collection.provider_id)
            vp = provider_instances.get(key)
            if vp is None:
                vp = vps.get_provider_instance(provider_row)
                provider_instances[key] = vp
            if vp is None:
                errors.append(f"content_id={content.id}: no vector provider instance")
                continue

            # Move the vectors in the vector DB first (no re-embedding). If the
            # follow-up Postgres update fails, a retry re-detects the row (still
            # agent-linked) and move_documents is a no-op for the already-moved
            # ids, so the metadata repoint still completes — idempotent.
            try:
                moved = vp.move_documents(
                    source_collection.collection_name,
                    target_collection.collection_name,
                    vector_ids,
                )
            except NotImplementedError:
                skipped_unsupported += 1
                logger.warning(
                    "[RAG_REFILE] Provider %s lacks move_documents; content_id=%s left in place "
                    "(re-run vectorize_content with force_reprocess once embeddings are healthy)",
                    getattr(provider_row, "provider_name", "?"),
                    content.id,
                )
                continue

            for c in chunks:
                c.collection_id = target_collection.id
            document.collection_id = target_collection.id
            document.vector_collection_id = target_collection.id
            document.visibility = "ecosystem"
            document.search_tier = (content.search_tier or "ecosystem")
            content.vector_collection_id = target_collection.id
            db.commit()

            refiled += 1
            chunks_moved += int(moved or len(vector_ids))
            affected_collection_ids.add(source_collection.id)
            affected_collection_ids.add(target_collection.id)
            logger.info(
                "[RAG_REFILE] Re-filed content_id=%s doc_id=%s: %s -> %s (%s vectors)",
                content.id,
                document.id,
                source_collection.collection_name,
                target_collection.collection_name,
                moved,
            )
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            msg = f"content_id={getattr(content, 'id', None)}: {type(e).__name__}: {e}"
            errors.append(msg)
            logger.error("[RAG_REFILE] %s", msg, exc_info=True)

    # Refresh denormalized statistics for every collection we touched.
    if not dry_run and affected_collection_ids:
        for cid in list(affected_collection_ids):
            try:
                col = (
                    db.query(EcosystemVectorCollection)
                    .filter(EcosystemVectorCollection.id == cid)
                    .first()
                )
                if col:
                    ContentVectorService(db, col.ecosystem_id)._update_collection_statistics(cid)
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass

    return {
        "success": len(errors) == 0,
        "dry_run": dry_run,
        "ecosystem_id": ecosystem_id,
        "examined": examined,
        "refiled": refiled,
        "chunks_moved": chunks_moved,
        "skipped_no_document": skipped_no_document,
        "skipped_no_chunks": skipped_no_chunks,
        "skipped_unsupported": skipped_unsupported,
        "errors": errors[:20] if errors else None,
        "duration_ms": int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000),
    }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.rag_bootstrap_tasks.refile_misrouted_vectors",
    max_retries=1,
    default_retry_delay=120,
    acks_late=True,
    soft_time_limit=1500,  # 25 minutes
    time_limit=1620,
)
def refile_misrouted_vectors(
    self,
    ecosystem_id: Optional[int] = None,
    limit: int = 1000,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """Celery entrypoint for the misrouted-vector remediation.

    Pure vector relocation — no embedding generation — so it deliberately does NOT
    gate on embedding-backbone health. Safe to run during a provider outage.
    """
    return refile_misrouted_vectors_core(
        self.db,
        ecosystem_id=ecosystem_id,
        limit=limit,
        dry_run=dry_run,
    )


