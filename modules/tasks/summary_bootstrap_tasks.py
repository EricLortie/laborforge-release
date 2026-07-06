"""
Summary Bootstrap Tasks

Goal: make resets/seeds self-healing for summaries, the same way RAG bootstrap does for vectorization.

Why this exists:
- Content can be created and made public before summarization runs.
- Summarization can fail transiently (missing tools at the moment, provider hiccups, rate limits).
- We want summaries to eventually exist without manual clicks, once configuration/services recover.

Design:
- Periodic task that queues summarization for:
  1) Documents (Content) that have no Summary(subject_type='document', subject_id=content.id)
  2) Conversations that have no Summary(subject_type='conversation', subject_id=conversation.id)
  3) Job templates that have no publishable Summary(subject_type='job_template', subject_id=template.id)
- Conservative limits and best-effort in-flight dedupe to avoid task storms.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


def _summarization_provider_healthy(db, ecosystem_id: Optional[int]) -> bool:
    """Provider-health gate for the summary bootstrap.

    The bootstrap fires every 10-15 min regardless of provider state. During a
    credit-out / open circuit breaker that meant every cycle reserved work,
    spun up a ``Workflow agent call: Summarizer`` conversation, then failed the
    LLM call — manufacturing thousands of 1-2 message stub conversations and
    poisoned draft reservations for zero summaries. (Same class of churn the
    ontology extractor had before its health gate.)

    Two layers, both fail-open:

    1. The canonical account-wide circuit gate (``llm_backbone_blocked``) — the
       same one the memory/RAG background tasks consult. Unlike
       ``is_provider_healthy`` below, it treats the provider-level circuit as
       down on HALF_OPEN as well as OPEN. That closes the leak where the
       2026-06-13 summary storm slipped through the recurring recovery-probe
       (half_open) windows: ``is_provider_healthy`` allows half_open, so each
       probe window re-opened the dispatch floodgate for a fresh batch.
    2. The per-ecosystem text_generation provider/model health check.

    Fail-open throughout: if health can't be determined, allow the run — the
    gate's only job is to skip when the backbone is *definitely* down.
    """
    try:
        # Layer 1: cheap, cached (~15s) account-wide circuit check. Treats the
        # provider-level circuit as down on OPEN *or* HALF_OPEN.
        from modules.tasks._llm_gate import llm_backbone_blocked

        blocked, reason = llm_backbone_blocked(db=db)
        if blocked:
            logger.info(
                "[SUMMARY_BOOTSTRAP] provider-health gate: LLM backbone down (%s)",
                reason,
            )
            return False

        # Layer 2: per-ecosystem text_generation provider/model health.
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.providers.unified_model_resolver import get_unified_resolver
        from modules.services.provider_health_service import is_provider_healthy

        eco = ecosystem_id or ADMIN_ECOSYSTEM_ID
        resolver = get_unified_resolver()
        provider = resolver.get_provider_for_capability(eco, capability="text_generation")
        model = resolver.get_model_for_capability(eco, capability="text_generation")
        if not provider or not model:
            return True  # can't resolve → don't block; downstream handles it
        return is_provider_healthy(provider, model, eco)
    except Exception as exc:  # never let the gate itself break the task
        logger.debug("[SUMMARY_BOOTSTRAP] provider-health gate failed open: %s", exc)
        return True


def _has_recent_workflow_inflight(db, *, ecosystem_id: int, workflow_slug: str, key: str, key_value: int) -> bool:
    """
    Best-effort check to avoid enqueueing duplicate summarization when a workflow is already running/queued.

    We avoid JSON-path SQL dialect issues by loading a bounded set and checking in Python.
    """
    from modules.models import WorkflowExecution, LangGraphWorkflow

    wf = (
        db.query(LangGraphWorkflow)
        .filter(
            LangGraphWorkflow.slug == workflow_slug,
            LangGraphWorkflow.is_system == True,  # noqa: E712
            LangGraphWorkflow.is_active == True,  # noqa: E712
        )
        .first()
    )
    if not wf:
        return False

    candidates = (
        db.query(WorkflowExecution)
        .filter(
            WorkflowExecution.ecosystem_id == ecosystem_id,
            WorkflowExecution.workflow_id == wf.id,
            WorkflowExecution.status.in_(["running", "queued", "scheduled", "processing"]),
        )
        .order_by(WorkflowExecution.id.desc())
        .limit(200)
        .all()
    )
    for ex in candidates:
        try:
            st = ex.input_state if isinstance(ex.input_state, dict) else {}
            if int(st.get(key) or -1) == int(key_value):
                return True
        except Exception:
            continue
    return False


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.summary_bootstrap_tasks.bootstrap_pending_document_summaries",
    max_retries=1,
    default_retry_delay=60,
)
def bootstrap_pending_document_summaries(
    self,
    ecosystem_id: Optional[int] = None,
    limit: int = 3,  # Reduced from 10 to control LLM costs
) -> Dict[str, Any]:
    """
    Queue document summarization for Content rows that are already vectorized but have no Summary row yet.

    We intentionally require vector_processing_status='completed' because the seeded document summarization
    workflow samples content via the vector DB and requires collection_name.
    """
    with celery_llm_priority_context("low_priority"):
        # Don't fire into a dead provider — this is what churned ~1,440 stub
        # summarizer conversations during the credit-outs. Applies to the beat
        # run (ecosystem_id=None → platform default) and per-ecosystem runs.
        if not _summarization_provider_healthy(self.db, ecosystem_id):
            return {
                "success": True,
                "deferred": True,
                "reason": "provider_unhealthy",
                "message": "summarization provider circuit open; skipping to avoid no-op churn",
            }
        if ecosystem_id is not None:
            try:
                from modules.services.load_state_service import LoadStateService

                load_decision = LoadStateService(self.db).evaluate_task_policy(
                    ecosystem_id,
                    "document_summarization_backfill",
                )
                if not load_decision.get("allowed", True):
                    return {
                        "success": True,
                        "deferred": True,
                        "reason": load_decision.get("reason", "load_state_deferred"),
                        "message": load_decision.get("message"),
                        "resume_after_seconds": load_decision.get("resume_after_seconds"),
                    }
            except Exception as e:
                logger.debug("[SUMMARY_BOOTSTRAP] Load-state evaluation failed open: %s", e)

        try:
            from modules.launch.convergence_policy import evaluate_launch_convergence

            conv = evaluate_launch_convergence(
                self.db,
                "summarize",
                ecosystem_id=ecosystem_id,
            )
            if not conv.allowed:
                return {
                    "success": True,
                    "deferred": True,
                    "reason": conv.reason,
                    "message": conv.message,
                    "resume_after_seconds": conv.resume_after_seconds,
                }
        except Exception as e:
            logger.debug("[SUMMARY_BOOTSTRAP] Launch convergence evaluation failed open: %s", e)

        from sqlalchemy import and_

        from modules.models import Content, Summary, EcosystemVectorCollection
        from modules.services.summary_dedupe_service import (
            is_summary_reservation_stale,
            release_summarization_reservation,
            reserve_summarization_work,
        )
        from modules.tasks.summary_tasks import summarize_document

        started_at = datetime.now(timezone.utc)
        processed = 0
        queued = 0
        skipped_no_collection = 0
        skipped_already_summarized = 0
        skipped_inflight = 0
        stale_drafts_recovered = 0
        errors: list[str] = []

        # ``post_seed_content_audit`` treats ``status in {draft, archived}`` as
        # missing — drafts are placeholder rows from the reservation system,
        # not publishable summaries. The old bootstrap query filtered
        # ``status != "archived"``, which let drafts mask docs that the audit
        # was about to flag as ``missing_summary``. Result: 8 of 9 gaps at
        # 2026-05-23 reset had a ``status="draft"`` placeholder with the
        # reservation stuck in ``state="running"`` from a workflow that died,
        # and the bootstrap returned ``processed=0`` every cycle because it
        # thought they were already done. We now treat drafts as candidates
        # too, then differentiate "draft because workflow is genuinely
        # running right now" (skip) from "draft because workflow died and
        # nothing released the reservation" (release + force_refresh) inside
        # the loop below using ``is_summary_reservation_stale``.
        q = (
            self.db.query(Content)
            .outerjoin(
                Summary,
                and_(
                    Summary.subject_type == "document",
                    Summary.subject_id == Content.id,
                    Summary.status.notin_(["archived", "draft"]),
                ),
            )
            # Some pipelines report a document as ready-for-chat after vectorization.
            # Treat that as eligible for summarization too.
            .filter(Content.vector_processing_status.in_(["completed", "ready_for_chat"]))
            # Only scan documents that do not already have a publishable summary
            # (drafts pass through; we resolve them inside the loop).
            .filter(Summary.id.is_(None))
            # These are required by the summarization workflow; skip obviously ineligible rows up front.
            .filter(Content.vector_collection_id.isnot(None))
            .filter(Content.vector_document_id.isnot(None))
            .order_by(Content.uploaded_at.asc())
        )
        if ecosystem_id is not None:
            q = q.filter(Content.ecosystem_id == ecosystem_id)

        target_queue_count = max(1, int(limit))
        scan_limit = max(target_queue_count * 20, 20)
        contents = q.limit(scan_limit).all()
        for content in contents:
            if queued >= target_queue_count:
                break
            processed += 1
            eco_id = int(getattr(content, "ecosystem_id", 0) or 0)
            if not eco_id:
                continue

            try:
                # Look up any existing non-archived summary row.
                # NOTE: Do NOT filter by ecosystem_id here. The Summary table's unique
                # constraint is on (subject_type, subject_id) alone. Summaries may be
                # created with a different ecosystem_id than the Content's ecosystem
                # (e.g., when the Summarizer agent runs in the admin ecosystem).
                existing = (
                    self.db.query(Summary)
                    .filter(
                        Summary.subject_type == "document",
                        Summary.subject_id == int(content.id),
                        Summary.status != "archived",
                    )
                    .first()
                )
                # Decide what to do based on what's there:
                #   - completed (or any non-draft, non-archived): already done, skip.
                #   - draft + active reservation: workflow is legitimately running right
                #     now, skip-as-inflight rather than double-queue.
                #   - draft + stale reservation: workflow died. Release the stuck
                #     reservation, then fall through to force-refresh re-queue below.
                #   - no row yet: fall through to fresh reservation below.
                force_refresh = False
                if existing:
                    existing_status = str(getattr(existing, "status", "") or "").strip().lower()
                    if existing_status != "draft":
                        # Real completed (or other terminal-good) summary — done.
                        skipped_already_summarized += 1
                        continue
                    if is_summary_reservation_stale(existing):
                        # Stuck draft: release so reserve_summarization_work below can
                        # re-claim with ``force_refresh=True``. Logged so operators
                        # can see how often the doctor path actually runs.
                        release_summarization_reservation(
                            self.db,
                            subject_type="document",
                            subject_id=int(content.id),
                            reason="bootstrap_doctor_stale_running_reservation",
                            extra={"recovered_by": "bootstrap_pending_document_summaries"},
                        )
                        self.db.commit()
                        force_refresh = True
                        stale_drafts_recovered += 1
                        logger.warning(
                            "[SUMMARY_BOOTSTRAP] Recovering stale draft summary "
                            "content_id=%s filename=%s (reservation past TTL).",
                            content.id,
                            content.filename,
                        )
                    else:
                        # Draft + active reservation: someone is genuinely working on it.
                        skipped_inflight += 1
                        continue

                # Resolve collection_name required by the workflow
                collection_name = None
                if getattr(content, "vector_collection_id", None):
                    col = (
                        self.db.query(EcosystemVectorCollection)
                        .filter(
                            EcosystemVectorCollection.id == content.vector_collection_id,
                            EcosystemVectorCollection.ecosystem_id == eco_id,
                        )
                        .first()
                    )
                    if col:
                        collection_name = col.collection_name

                if not collection_name:
                    skipped_no_collection += 1
                    continue

                # Verify the document actually has chunks before queuing summarization
                from modules.models import EcosystemDocumentChunk
                if not content.vector_document_id:
                    skipped_no_collection += 1
                    continue

                chunk_count = (
                    self.db.query(EcosystemDocumentChunk)
                    .filter(EcosystemDocumentChunk.document_id == content.vector_document_id)
                    .count()
                )
                if chunk_count == 0:
                    skipped_no_collection += 1
                    continue

                # In-flight best-effort dedupe (workflow executions)
                if _has_recent_workflow_inflight(
                    self.db,
                    ecosystem_id=eco_id,
                    workflow_slug="document-summarization",
                    key="content_id",
                    key_value=int(content.id),
                ):
                    skipped_inflight += 1
                    continue

                reservation = reserve_summarization_work(
                    self.db,
                    subject_type="document",
                    subject_id=int(content.id),
                    ecosystem_id=eco_id,
                    trigger_source="bootstrap_pending_document_summaries",
                    force_refresh=force_refresh,
                    extra={"content_title": content.filename},
                )
                if not reservation.should_queue:
                    skipped_already_summarized += 1
                    continue
                self.db.commit()

                # Stagger task execution to avoid rate limiting from providers.
                stagger_delay = queued * 5  # 5 seconds between each task
                summarize_document.apply_async(
                    kwargs={
                        "content_id": int(content.id),
                        "ecosystem_id": eco_id,
                        "content_title": content.filename,
                        "content_type": getattr(content, "content_type", None),
                        "chunk_count": chunk_count,
                        "collection_name": collection_name,
                    },
                    countdown=stagger_delay,
                )
                queued += 1
            except Exception as e:
                msg = f"content_id={getattr(content,'id',None)} {type(e).__name__}: {e}"
                errors.append(msg)
                logger.error("[SUMMARY_BOOTSTRAP] Failed to queue document summary: %s", msg, exc_info=True)

        return {
            "success": len(errors) == 0,
            "processed": processed,
            "queued": queued,
            "skipped_already_summarized": skipped_already_summarized,
            "skipped_no_collection": skipped_no_collection,
            "skipped_inflight": skipped_inflight,
            "stale_drafts_recovered": stale_drafts_recovered,
            "errors": errors[:10] if errors else None,
            "duration_ms": int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000),
        }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.summary_bootstrap_tasks.bootstrap_pending_conversation_summaries",
    max_retries=1,
    default_retry_delay=60,
)
def bootstrap_pending_conversation_summaries(
    self,
    ecosystem_id: Optional[int] = None,
    limit: int = 5,  # Reduced from 15 to control LLM costs
) -> Dict[str, Any]:
    """
    Queue conversation analysis for conversations that have no Summary row yet.

    This is conservative: we only consider conversations with >= 2 messages.
    """
    with celery_llm_priority_context("low_priority"):
        if not _summarization_provider_healthy(self.db, ecosystem_id):
            return {
                "success": True,
                "deferred": True,
                "reason": "provider_unhealthy",
                "message": "summarization provider circuit open; skipping to avoid no-op churn",
            }
        if ecosystem_id is not None:
            try:
                from modules.services.load_state_service import LoadStateService

                load_decision = LoadStateService(self.db).evaluate_task_policy(
                    ecosystem_id,
                    "conversation_summarization_backfill",
                )
                if not load_decision.get("allowed", True):
                    return {
                        "success": True,
                        "deferred": True,
                        "reason": load_decision.get("reason", "load_state_deferred"),
                        "message": load_decision.get("message"),
                        "resume_after_seconds": load_decision.get("resume_after_seconds"),
                    }
            except Exception as e:
                logger.debug("[SUMMARY_BOOTSTRAP] Load-state evaluation failed open: %s", e)

        from modules.models import Conversation, Summary
        from modules.services.summary_dedupe_service import (
            is_summary_reservation_stale,
            release_summarization_reservation,
            reserve_summarization_work,
        )
        from modules.tasks.summary_tasks import summarize_conversation

        started_at = datetime.now(timezone.utc)
        processed = 0
        queued = 0
        skipped_too_short = 0
        skipped_already_summarized = 0
        skipped_inflight = 0
        stale_drafts_recovered = 0
        errors: list[str] = []

        # Find the Summarizer agent to exclude its conversations (prevents feedback loop)
        from modules.models import Agent
        from modules.conversations.actor_envelope import INTERNAL_CONVERSATION_TYPES
        summarizer_ids = [
            a.id for a in self.db.query(Agent.id).filter(Agent.slug == "summarizer").all()
        ]

        q = self.db.query(Conversation).order_by(Conversation.updated_at.asc().nullslast())
        if ecosystem_id is not None:
            q = q.filter(Conversation.ecosystem_id == ecosystem_id)

        # Only summarize genuine, user-facing dialogue. Exclude:
        #  - internal/system types (agent-task, journal, agent-agent)
        #  - workflow agent-call scratch (type 'workflow'; legacy rows were
        #    mislabeled 'user-agent' but carry the 'Workflow agent call:' title)
        # Summary cards are for real conversations — not the workflow system's
        # own working conversations. Summarizing those is wasted tokens and was
        # the source of the workflow-agent-call conversation churn.
        skip_types = set(INTERNAL_CONVERSATION_TYPES) | {"workflow", "agent-task"}
        q = q.filter(
            Conversation.conversation_type.notin_(skip_types),
            ~Conversation.title.like("Workflow agent call:%"),
        )

        # Exclude conversations with the Summarizer agent to prevent infinite loop
        # (Summarizer conversations would get summarized, creating more Summarizer conversations)
        if summarizer_ids:
            q = q.filter(Conversation.agent_id.notin_(summarizer_ids))

        conversations = q.limit(max(1, int(limit))).all()
        for conv in conversations:
            processed += 1
            eco_id = int(getattr(conv, "ecosystem_id", 0) or 0)
            if not eco_id:
                continue

            try:
                # Heuristic: skip tiny conversations
                # Use denormalized message_count column instead of loading relationship
                msg_count = getattr(conv, "message_count", 0) or 0
                if msg_count < 2:
                    skipped_too_short += 1
                    continue

                # NOTE: Do NOT filter by ecosystem_id here. The Summary table's unique
                # constraint is on (subject_type, subject_id) alone. Summaries may be
                # created with a different ecosystem_id than the Conversation's ecosystem.
                existing = (
                    self.db.query(Summary)
                    .filter(
                        Summary.subject_type == "conversation",
                        Summary.subject_id == int(conv.id),
                        Summary.status != "archived",
                    )
                    .first()
                )
                # Same draft-vs-completed handling as the document path —
                # see ``bootstrap_pending_document_summaries`` for why.
                force_refresh = False
                if existing:
                    existing_status = str(getattr(existing, "status", "") or "").strip().lower()
                    if existing_status != "draft":
                        skipped_already_summarized += 1
                        continue
                    if is_summary_reservation_stale(existing):
                        release_summarization_reservation(
                            self.db,
                            subject_type="conversation",
                            subject_id=int(conv.id),
                            reason="bootstrap_doctor_stale_running_reservation",
                            extra={"recovered_by": "bootstrap_pending_conversation_summaries"},
                        )
                        self.db.commit()
                        force_refresh = True
                        stale_drafts_recovered += 1
                        logger.warning(
                            "[SUMMARY_BOOTSTRAP] Recovering stale draft summary "
                            "conversation_id=%s (reservation past TTL).",
                            conv.id,
                        )
                    else:
                        skipped_inflight += 1
                        continue

                if _has_recent_workflow_inflight(
                    self.db,
                    ecosystem_id=eco_id,
                    workflow_slug="conversation-analysis",
                    key="conversation_id",
                    key_value=int(conv.id),
                ):
                    skipped_inflight += 1
                    continue

                reservation = reserve_summarization_work(
                    self.db,
                    subject_type="conversation",
                    subject_id=int(conv.id),
                    ecosystem_id=eco_id,
                    trigger_source="bootstrap_pending_conversation_summaries",
                    force_refresh=force_refresh,
                    extra={"message_count": int(msg_count or 0)},
                )
                if not reservation.should_queue:
                    skipped_already_summarized += 1
                    continue
                self.db.commit()

                # Stagger task execution to avoid rate limiting from providers
                stagger_delay = queued * 5  # 5 seconds between each task
                summarize_conversation.apply_async(
                    kwargs={
                        "conversation_id": int(conv.id),
                        "ecosystem_id": eco_id,
                    },
                    countdown=stagger_delay,
                )
                queued += 1
            except Exception as e:
                msg = f"conversation_id={getattr(conv,'id',None)} {type(e).__name__}: {e}"
                errors.append(msg)
                logger.error("[SUMMARY_BOOTSTRAP] Failed to queue conversation summary: %s", msg, exc_info=True)

        return {
            "success": len(errors) == 0,
            "processed": processed,
            "queued": queued,
            "skipped_already_summarized": skipped_already_summarized,
            "skipped_too_short": skipped_too_short,
            "skipped_inflight": skipped_inflight,
            "stale_drafts_recovered": stale_drafts_recovered,
            "errors": errors[:10] if errors else None,
            "duration_ms": int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000),
        }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.summary_bootstrap_tasks.bootstrap_pending_job_template_summaries",
    max_retries=1,
    default_retry_delay=60,
)
def bootstrap_pending_job_template_summaries(
    self,
    ecosystem_id: Optional[int] = None,
    limit: int = 2,
) -> Dict[str, Any]:
    """
    Queue job-template summarization for templates missing a publishable Summary.

    Seeds and package imports create JobTemplate rows without going through POST /jobs, so the
    API-only auto-summarization hook never runs. This task aligns job templates with the same
    self-healing model as document/conversation bootstraps.
    """
    with celery_llm_priority_context("low_priority"):
        if not _summarization_provider_healthy(self.db, ecosystem_id):
            return {
                "success": True,
                "deferred": True,
                "reason": "provider_unhealthy",
                "message": "summarization provider circuit open; skipping to avoid no-op churn",
            }
        from sqlalchemy import and_

        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.models import JobTemplate, Summary
        from modules.services.summary_dedupe_service import (
            is_summary_reservation_stale,
            release_summarization_reservation,
        )
        from modules.services.summary_trigger_service import SummaryTriggerService

        started_at = datetime.now(timezone.utc)
        processed = 0
        queued = 0
        skipped_service = 0
        stale_drafts_recovered = 0
        errors: list[str] = []

        target_queue_count = max(1, min(int(limit), 5))
        scan_limit = max(target_queue_count * 25, 25)

        # Treat drafts as NOT-a-summary in the join (mirrors the document /
        # conversation bootstraps). A draft Summary is a reservation
        # placeholder, not a publishable card — including it here let a
        # template whose Summarizer workflow died sit behind a stuck draft
        # forever, because the row matched the join (draft != archived) so
        # ``Summary.id.is_(None)`` excluded the template from every cycle.
        # Excluding drafts surfaces those templates; the loop below
        # distinguishes "genuinely running" from "died" via the reservation TTL.
        q = (
            self.db.query(JobTemplate)
            .outerjoin(
                Summary,
                and_(
                    Summary.subject_type == "job_template",
                    Summary.subject_id == JobTemplate.id,
                    Summary.status.notin_(["archived", "draft"]),
                ),
            )
            .filter(Summary.id.is_(None))
            .filter(JobTemplate.visibility != "superuser_only")
        )
        if ecosystem_id is not None:
            q = q.filter(JobTemplate.owner_ecosystem_id == ecosystem_id)

        q = q.order_by(JobTemplate.id.asc())
        templates = q.limit(scan_limit).all()

        service = SummaryTriggerService(self.db)
        for template in templates:
            if queued >= target_queue_count:
                break
            processed += 1
            tpl_id = int(getattr(template, "id", 0) or 0)
            if not tpl_id:
                continue

            eco_id = int(template.owner_ecosystem_id or ADMIN_ECOSYSTEM_ID)

            try:
                try:
                    from modules.services.load_state_service import LoadStateService

                    load_decision = LoadStateService(self.db).evaluate_task_policy(
                        eco_id,
                        "summarization_backfill",
                    )
                    if not load_decision.get("allowed", True):
                        skipped_service += 1
                        continue
                except Exception as e:
                    logger.debug("[SUMMARY_BOOTSTRAP] Load-state evaluation failed open: %s", e)

                # Draft-vs-completed handling, identical to the document /
                # conversation bootstraps. A draft + stale reservation means
                # the workflow died and nothing released the slot; without a
                # force-refresh, ``reserve_summarization_work`` returns
                # already_queued for the stuck draft forever and the template
                # never gets a card. A draft + active reservation is a workflow
                # legitimately running right now — skip rather than double-queue.
                force_refresh = False
                existing = (
                    self.db.query(Summary)
                    .filter(
                        Summary.subject_type == "job_template",
                        Summary.subject_id == tpl_id,
                        Summary.status != "archived",
                    )
                    .first()
                )
                if existing:
                    existing_status = str(getattr(existing, "status", "") or "").strip().lower()
                    if existing_status != "draft":
                        skipped_service += 1
                        continue
                    if is_summary_reservation_stale(existing):
                        release_summarization_reservation(
                            self.db,
                            subject_type="job_template",
                            subject_id=tpl_id,
                            reason="bootstrap_doctor_stale_running_reservation",
                            extra={"recovered_by": "bootstrap_pending_job_template_summaries"},
                        )
                        self.db.commit()
                        force_refresh = True
                        stale_drafts_recovered += 1
                        logger.warning(
                            "[SUMMARY_BOOTSTRAP] Recovering stale draft summary "
                            "job_template_id=%s (reservation past TTL).",
                            tpl_id,
                        )
                    else:
                        skipped_service += 1
                        continue

                result = service.trigger_summarization(
                    subject_type="job_template",
                    subject_id=tpl_id,
                    ecosystem_id=eco_id,
                    user_id=None,
                    force_refresh=force_refresh,
                    check_existing=True,
                )
                if result.get("status") == "queued":
                    queued += 1
                else:
                    skipped_service += 1
            except Exception as e:
                # A provider/credit outage (LLM backbone account-down) is not a
                # fault of THIS task — the bootstrap is idempotent and re-queues
                # once the circuit closes. Logging it as a hard ERROR per template
                # every 20 min produced ~1,320 misleading error rows during the
                # credit outage and forced success=False. Defer at INFO when the
                # backbone is down; only genuine, non-provider faults are ERROR.
                from modules.tasks._llm_gate import llm_backbone_blocked
                backbone_down, why = llm_backbone_blocked()
                if backbone_down or "ALL PROVIDERS FAILED" in str(e):
                    skipped_service += 1
                    logger.info(
                        "[SUMMARY_BOOTSTRAP] Deferring job template summary "
                        "(LLM backbone unavailable): job_template_id=%s (%s)",
                        tpl_id, why or type(e).__name__,
                    )
                    continue
                msg = f"job_template_id={tpl_id} {type(e).__name__}: {e}"
                errors.append(msg)
                logger.error("[SUMMARY_BOOTSTRAP] Failed to queue job template summary: %s", msg, exc_info=True)

        return {
            "success": len(errors) == 0,
            "processed": processed,
            "queued": queued,
            "skipped_service": skipped_service,
            "stale_drafts_recovered": stale_drafts_recovered,
            "errors": errors[:10] if errors else None,
            "duration_ms": int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000),
        }

