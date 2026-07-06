from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from modules.database import SessionLocal
from modules.models import Content, ContentCategory, Ecosystem, FileRecord, Summary
from modules.models.vector_db import EcosystemDocumentChunk
from modules.services.file_storage_service import FileStorageService
from modules.services.summary_dedupe_service import mark_summary_generation_completed

logger = logging.getLogger(__name__)

READY_VECTOR_STATUSES = {"completed", "ready_for_chat"}
PENDING_VECTOR_STATUSES = {"not_started", "pending", "queued", "processing"}
NON_VECTOR_ELIGIBLE_STATUSES = {"not_eligible", "skipped", "not_applicable"}
NON_PUBLIC_SUMMARY_STATUSES = {"draft", "archived"}
RECOVERABLE_VECTOR_ERROR_PATTERNS = (
    "ecosystem unavailable",
    "provider",
    "degraded",
    "temporarily unavailable",
    "background capabilities may be delayed",
    "rate limit",
    "quota",
    "insufficient credits",
    "payment required",
)
MAX_EXAMPLE_ROWS = 40


def _new_ecosystem_bucket(ecosystem: Ecosystem) -> Dict[str, Any]:
    return {
        "ecosystem_id": int(ecosystem.id),
        "ecosystem_slug": ecosystem.slug,
        "ecosystem_name": ecosystem.name,
        "listed": bool(getattr(ecosystem, "listed", False)),
        "access_level": getattr(ecosystem, "access_level", None),
        "seeded_docs": 0,
        "vector_ready_docs": 0,
        "vector_pending_docs": 0,
        "vector_deferred_docs": 0,
        "vector_failed_docs": 0,
        "vector_inconsistent_docs": 0,
        "eligible_for_summary_docs": 0,
        "eligible_missing_chunks_docs": 0,
        "eligible_storage_fallback_docs": 0,
        "summarized_docs": 0,
        "public_eligible_docs": 0,
        "public_listed_docs": 0,
        "examples": [],
    }


def _is_publishable_summary(summary: Summary | None) -> bool:
    if not summary:
        return False
    return str(getattr(summary, "status", "") or "").strip().lower() not in NON_PUBLIC_SUMMARY_STATUSES


def _is_public_ecosystem(ecosystem: Ecosystem) -> bool:
    return bool(getattr(ecosystem, "listed", False)) and str(getattr(ecosystem, "access_level", "") or "").strip().lower() == "public"


def _is_public_category(content: Content) -> bool:
    category = getattr(content, "category_rel", None)
    if not category:
        return True
    return bool(getattr(category, "is_public", False))


def _is_publicly_listable_content(content: Content, ecosystem: Ecosystem) -> bool:
    if bool(getattr(content, "is_private", False)):
        return False
    if not _is_public_category(content):
        return False

    access_level = str(getattr(content, "access_level", "") or "inherit").strip().lower()
    if access_level == "public":
        return True
    if access_level == "inherit":
        return _is_public_ecosystem(ecosystem)
    return False


def _is_recoverable_vector_gap(content: Content) -> bool:
    message = " ".join(
        [
            str(getattr(content, "vector_processing_status", "") or ""),
            str(getattr(content, "vector_processing_error", "") or ""),
        ]
    ).strip().lower()
    return any(pattern in message for pattern in RECOVERABLE_VECTOR_ERROR_PATTERNS)


def _append_example(bucket: Dict[str, Any], payload: Dict[str, Any]) -> None:
    examples = bucket.setdefault("examples", [])
    if len(examples) < MAX_EXAMPLE_ROWS:
        examples.append(payload)


def collect_post_seed_content_audit(
    db: Session,
    *,
    ecosystem_slugs: Optional[List[str]] = None,
) -> Dict[str, Any]:
    ecosystem_query = db.query(Ecosystem)
    if ecosystem_slugs:
        ecosystem_query = ecosystem_query.filter(Ecosystem.slug.in_(ecosystem_slugs))
    ecosystems = {
        int(eco.id): eco
        for eco in ecosystem_query.all()
    }
    by_ecosystem: Dict[int, Dict[str, Any]] = {
        eco_id: _new_ecosystem_bucket(eco) for eco_id, eco in ecosystems.items()
    }

    contents = (
        db.query(Content)
        .options(joinedload(Content.category_rel))
        .order_by(Content.ecosystem_id.asc(), Content.id.asc())
        .all()
    )

    summary_rows = (
        db.query(Summary)
        .filter(
            Summary.subject_type == "document",
            Summary.status.notin_(list(NON_PUBLIC_SUMMARY_STATUSES)),
        )
        .all()
    )
    summary_by_content_id = {
        int(summary.subject_id): summary
        for summary in summary_rows
        if getattr(summary, "subject_id", None) is not None
    }

    chunk_count_rows = (
        db.query(
            EcosystemDocumentChunk.document_id,
            func.count(EcosystemDocumentChunk.id),
        )
        .group_by(EcosystemDocumentChunk.document_id)
        .all()
    )
    chunk_counts = {
        int(document_id): int(count or 0)
        for document_id, count in chunk_count_rows
        if document_id is not None
    }

    totals = {
        "seeded_docs": 0,
        "vector_ready_docs": 0,
        "vector_pending_docs": 0,
        "vector_deferred_docs": 0,
        "vector_failed_docs": 0,
        "vector_inconsistent_docs": 0,
        "eligible_for_summary_docs": 0,
        "eligible_missing_chunks_docs": 0,
        "eligible_storage_fallback_docs": 0,
        "summarized_docs": 0,
        "public_eligible_docs": 0,
        "public_listed_docs": 0,
    }

    file_rows = (
        db.query(FileRecord.ecosystem_id, FileRecord.canonical_key)
        .all()
    )
    file_keys = {
        (int(ecosystem_id), str(canonical_key))
        for ecosystem_id, canonical_key in file_rows
        if ecosystem_id is not None and canonical_key
    }

    for content in contents:
        eco_id = int(getattr(content, "ecosystem_id", 0) or 0)
        ecosystem = ecosystems.get(eco_id)
        if not ecosystem:
            continue

        bucket = by_ecosystem.setdefault(eco_id, _new_ecosystem_bucket(ecosystem))
        bucket["seeded_docs"] += 1
        totals["seeded_docs"] += 1

        vector_status = str(getattr(content, "vector_processing_status", "") or "").strip().lower()
        has_vector_doc = getattr(content, "vector_document_id", None) is not None
        has_vector_collection = getattr(content, "vector_collection_id", None) is not None
        is_vector_ready = vector_status in READY_VECTOR_STATUSES
        is_vector_pending = vector_status in PENDING_VECTOR_STATUSES
        is_vector_not_eligible = vector_status in NON_VECTOR_ELIGIBLE_STATUSES
        is_recoverable_vector_gap = is_vector_pending and _is_recoverable_vector_gap(content)
        is_vector_failed = (
            vector_status not in READY_VECTOR_STATUSES
            and vector_status not in PENDING_VECTOR_STATUSES
            and vector_status not in NON_VECTOR_ELIGIBLE_STATUSES
            and bool(vector_status)
        ) or bool(getattr(content, "vector_processing_error", None))
        if is_recoverable_vector_gap:
            is_vector_failed = False

        summary = summary_by_content_id.get(int(content.id))
        has_summary = _is_publishable_summary(summary)

        if is_vector_ready:
            bucket["vector_ready_docs"] += 1
            totals["vector_ready_docs"] += 1
        elif is_recoverable_vector_gap:
            bucket["vector_deferred_docs"] += 1
            totals["vector_deferred_docs"] += 1
            _append_example(
                bucket,
                {
                    "content_id": int(content.id),
                    "filename": content.filename,
                    "issue": "vector_deferred",
                    "vector_status": vector_status,
                    "vector_error": getattr(content, "vector_processing_error", None),
                },
            )
        elif is_vector_pending:
            bucket["vector_pending_docs"] += 1
            totals["vector_pending_docs"] += 1
            _append_example(
                bucket,
                {
                    "content_id": int(content.id),
                    "filename": content.filename,
                    "issue": "vector_pending",
                    "vector_status": vector_status,
                },
            )
        elif is_vector_not_eligible:
            continue
        elif is_vector_failed:
            bucket["vector_failed_docs"] += 1
            totals["vector_failed_docs"] += 1
            _append_example(
                bucket,
                {
                    "content_id": int(content.id),
                    "filename": content.filename,
                    "issue": "vector_failed",
                    "vector_status": vector_status,
                    "vector_error": getattr(content, "vector_processing_error", None),
                },
            )

        if is_vector_ready and not (has_vector_doc and has_vector_collection):
            bucket["vector_inconsistent_docs"] += 1
            totals["vector_inconsistent_docs"] += 1
            _append_example(
                bucket,
                {
                    "content_id": int(content.id),
                    "filename": content.filename,
                    "issue": "vector_ready_missing_ids",
                    "vector_status": vector_status,
                    "vector_document_id": getattr(content, "vector_document_id", None),
                    "vector_collection_id": getattr(content, "vector_collection_id", None),
                },
            )

        if not (is_vector_ready and has_vector_doc and has_vector_collection):
            continue

        bucket["eligible_for_summary_docs"] += 1
        totals["eligible_for_summary_docs"] += 1

        chunk_count = chunk_counts.get(int(content.vector_document_id), 0)
        if chunk_count <= 0:
            has_storage_fallback = (
                getattr(content, "path", None)
                and (int(content.ecosystem_id), str(content.path)) in file_keys
            )
            if has_storage_fallback:
                bucket["eligible_storage_fallback_docs"] += 1
                totals["eligible_storage_fallback_docs"] += 1
            else:
                bucket["eligible_missing_chunks_docs"] += 1
                totals["eligible_missing_chunks_docs"] += 1
                _append_example(
                    bucket,
                    {
                        "content_id": int(content.id),
                        "filename": content.filename,
                        "issue": "missing_chunks",
                        "vector_document_id": int(content.vector_document_id),
                    },
                )

        if has_summary:
            bucket["summarized_docs"] += 1
            totals["summarized_docs"] += 1
        else:
            _append_example(
                bucket,
                {
                    "content_id": int(content.id),
                    "filename": content.filename,
                    "issue": "missing_summary",
                },
            )

        if _is_publicly_listable_content(content, ecosystem):
            bucket["public_eligible_docs"] += 1
            totals["public_eligible_docs"] += 1
            if has_summary:
                bucket["public_listed_docs"] += 1
                totals["public_listed_docs"] += 1
            else:
                _append_example(
                    bucket,
                    {
                        "content_id": int(content.id),
                        "filename": content.filename,
                        "issue": "public_gap_missing_summary",
                    },
                )

    ecosystems_out: List[Dict[str, Any]] = []
    failure_count = 0
    for eco_id in sorted(by_ecosystem):
        bucket = by_ecosystem[eco_id]
        bucket["summary_gap_docs"] = bucket["eligible_for_summary_docs"] - bucket["summarized_docs"]
        bucket["public_gap_docs"] = bucket["public_eligible_docs"] - bucket["public_listed_docs"]
        bucket["ok"] = not any(
            (
                bucket["vector_pending_docs"],
                bucket["vector_failed_docs"],
                bucket["vector_inconsistent_docs"],
                bucket["eligible_missing_chunks_docs"],
                bucket["summary_gap_docs"],
                bucket["public_gap_docs"],
            )
        )
        if not bucket["ok"]:
            failure_count += 1
        ecosystems_out.append(bucket)

    totals["summary_gap_docs"] = totals["eligible_for_summary_docs"] - totals["summarized_docs"]
    totals["public_gap_docs"] = totals["public_eligible_docs"] - totals["public_listed_docs"]

    success = not any(
        (
            totals["vector_pending_docs"],
            totals["vector_failed_docs"],
            totals["vector_inconsistent_docs"],
            totals["eligible_missing_chunks_docs"],
            totals["summary_gap_docs"],
            totals["public_gap_docs"],
        )
    )

    return {
        "success": success,
        "failure_count": failure_count,
        "totals": totals,
        "ecosystems": ecosystems_out,
    }


def format_post_seed_content_failures(report: Dict[str, Any]) -> List[str]:
    messages: List[str] = []
    totals = report.get("totals") if isinstance(report.get("totals"), dict) else {}

    if int(totals.get("vector_pending_docs", 0) or 0) > 0:
        messages.append(
            "vector_pending_docs="
            f"{int(totals.get('vector_pending_docs', 0) or 0)}"
        )
    if int(totals.get("vector_failed_docs", 0) or 0) > 0:
        messages.append(
            "vector_failed_docs="
            f"{int(totals.get('vector_failed_docs', 0) or 0)}"
        )
    if int(totals.get("vector_inconsistent_docs", 0) or 0) > 0:
        messages.append(
            "vector_inconsistent_docs="
            f"{int(totals.get('vector_inconsistent_docs', 0) or 0)}"
        )
    if int(totals.get("eligible_missing_chunks_docs", 0) or 0) > 0:
        messages.append(
            "eligible_missing_chunks_docs="
            f"{int(totals.get('eligible_missing_chunks_docs', 0) or 0)}"
        )
    if int(totals.get("summary_gap_docs", 0) or 0) > 0:
        messages.append(
            "summary_gap_docs="
            f"{int(totals.get('summary_gap_docs', 0) or 0)}"
        )
    if int(totals.get("public_gap_docs", 0) or 0) > 0:
        messages.append(
            "public_gap_docs="
            f"{int(totals.get('public_gap_docs', 0) or 0)}"
        )

    for ecosystem in report.get("ecosystems", []):
        if ecosystem.get("ok"):
            continue
        messages.append(
            f"{ecosystem.get('ecosystem_slug')}: pending={ecosystem.get('vector_pending_docs', 0)} "
            f"failed={ecosystem.get('vector_failed_docs', 0)} "
            f"inconsistent={ecosystem.get('vector_inconsistent_docs', 0)} "
            f"missing_chunks={ecosystem.get('eligible_missing_chunks_docs', 0)} "
            f"summary_gap={ecosystem.get('summary_gap_docs', 0)} "
            f"public_gap={ecosystem.get('public_gap_docs', 0)}"
        )
        for example in ecosystem.get("examples", [])[:5]:
            extra = ""
            if example.get("issue") == "vector_failed":
                verr = example.get("vector_error")
                vst = example.get("vector_status")
                if verr:
                    extra = f" vector_error={verr!r}"
                elif vst:
                    extra = f" vector_status={vst!r}"
            messages.append(
                f"{ecosystem.get('ecosystem_slug')} content_id={example.get('content_id')} "
                f"issue={example.get('issue')} filename={example.get('filename')}{extra}"
            )

    return messages


def _kick_summary_bootstrap(limit: int) -> None:
    if limit <= 0:
        return
    try:
        from modules.tasks.summary_bootstrap_tasks import bootstrap_pending_document_summaries

        result = bootstrap_pending_document_summaries.apply(kwargs={"limit": limit}).get()
        logger.info("Post-seed summary bootstrap kicked: %s", result)
    except Exception as exc:
        logger.warning("Post-seed summary bootstrap failed: %s", exc)


def _decode_file_prefix(file_data: Any, *, max_chars: int = 1800) -> str:
    try:
        file_data.seek(0)
    except Exception:
        pass
    raw = file_data.read(max_chars * 4)
    if isinstance(raw, str):
        return raw[:max_chars]
    return bytes(raw or b"").decode("utf-8", errors="replace")[:max_chars]


def _fallback_summary_text(content: Content, excerpt: str) -> str:
    title = content.filename or f"Content {content.id}"
    normalized = " ".join((excerpt or "").split())
    if not normalized:
        normalized = "Seeded content is available, but no readable text excerpt was produced during reset."
    return (
        f"Seeded document summary for {title}. "
        f"This deterministic fallback was created during post-seed audit so public and discovery "
        f"surfaces remain usable even when LLM summarization is unavailable. "
        f"Excerpt: {normalized[:900]}"
    )


def _create_deterministic_summary_backfill(limit: int) -> int:
    """
    Create conservative fallback summaries for vector-ready Content rows.

    This is intentionally deterministic and marked requires_review=True. It keeps
    launch/public surfaces populated when provider credits or workflow execution are
    degraded, while preserving a clear signal that these are not LLM-authored summaries.
    """
    if limit <= 0:
        return 0

    db = SessionLocal()
    created = 0
    try:
        existing_summaries = {
            int(summary.subject_id): summary
            for summary in db.query(Summary)
            .filter(
                Summary.subject_type == "document",
                Summary.status != "archived",
            )
            .all()
            if summary.subject_id is not None
        }

        candidates = (
            db.query(Content)
            .filter(Content.vector_processing_status.in_(list(READY_VECTOR_STATUSES)))
            .filter(Content.vector_document_id.isnot(None))
            .filter(Content.vector_collection_id.isnot(None))
            .order_by(Content.uploaded_at.asc(), Content.id.asc())
            .limit(max(limit * 3, limit))
            .all()
        )

        for content in candidates:
            if created >= limit:
                break
            existing = existing_summaries.get(int(content.id))
            if existing and str(existing.status or "").strip().lower() != "draft":
                continue

            excerpt = ""
            if getattr(content, "path", None):
                try:
                    storage_service = FileStorageService(db, int(content.ecosystem_id))
                    file_data = asyncio.run(storage_service.download_file_by_key(str(content.path)))
                    if file_data:
                        try:
                            excerpt = _decode_file_prefix(file_data)
                        finally:
                            try:
                                file_data.close()
                            except Exception:
                                pass
                except Exception as exc:
                    logger.debug("Deterministic summary fallback could not read content %s: %s", content.id, exc)

            summary_data = {
                "source": "post_seed_content_audit",
                "deterministic_fallback": True,
                "content_id": int(content.id),
                "filename": content.filename,
            }
            if existing:
                existing.title = content.filename or f"Content {content.id}"
                existing.source_title = content.filename
                existing.summary = _fallback_summary_text(content, excerpt)
                existing.key_points = [
                    "Deterministic fallback summary generated during post-seed audit.",
                    "Replace or refresh with an LLM-authored summary when providers are available.",
                ]
                existing.sentiment = "neutral"
                existing.status = "completed"
                existing.category = "document"
                existing.tags = ["post-seed", "deterministic-fallback"]
                existing.generation_method = "automatic"
                existing.confidence = 0.45
                existing.requires_review = True
                existing.extended_data = {
                    **(existing.extended_data if isinstance(existing.extended_data, dict) else {}),
                    **summary_data,
                }
                mark_summary_generation_completed(
                    existing,
                    extra={"completed_by": "post_seed_content_audit"},
                )
            else:
                summary = Summary(
                    ecosystem_id=int(content.ecosystem_id),
                    subject_type="document",
                    subject_id=int(content.id),
                    title=content.filename or f"Content {content.id}",
                    source_title=content.filename,
                    summary=_fallback_summary_text(content, excerpt),
                    key_points=[
                        "Deterministic fallback summary generated during post-seed audit.",
                        "Replace or refresh with an LLM-authored summary when providers are available.",
                    ],
                    sentiment="neutral",
                    status="completed",
                    category="document",
                    tags=["post-seed", "deterministic-fallback"],
                    generation_method="automatic",
                    confidence=0.45,
                    requires_review=True,
                    extended_data=summary_data,
                )
                # Race-safe insert: once the seeding gate clears, the async LLM
                # summarizer can insert a summary for this subject between our
                # existence snapshot (existing_summaries, queried above) and this
                # commit. A savepoint lets us tolerate that collision — defer to
                # the real LLM summary — instead of failing the entire audit batch
                # with a uq_summary_subject UniqueViolation (which surfaced as a
                # spurious seed exit 14 on the first credited prod launch).
                try:
                    with db.begin_nested():
                        db.add(summary)
                        db.flush()
                except IntegrityError:
                    try:
                        db.expunge(summary)
                    except Exception:
                        pass
                    logger.debug(
                        "Deterministic summary fallback skipped content %s: a "
                        "concurrent summary already exists (deferring to it)",
                        content.id,
                    )
                    continue
                existing_summaries[int(content.id)] = summary
            created += 1

        if created:
            db.commit()
        logger.info("Post-seed deterministic summary fallback created %s summaries", created)
        return created
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def run_post_seed_content_audit(
    *,
    wait_timeout_seconds: int = 300,
    poll_interval_seconds: int = 10,
    ecosystem_slugs: Optional[List[str]] = None,
) -> Dict[str, Any]:
    deadline = time.time() + max(0, int(wait_timeout_seconds))
    attempt = 0
    last_report: Dict[str, Any] | None = None

    while True:
        attempt += 1
        db = SessionLocal()
        try:
            last_report = collect_post_seed_content_audit(db, ecosystem_slugs=ecosystem_slugs)
        finally:
            db.close()

        if last_report.get("success"):
            last_report["attempts"] = attempt
            return last_report

        totals = last_report.get("totals") if isinstance(last_report.get("totals"), dict) else {}
        summary_gap = int(totals.get("summary_gap_docs", 0) or 0)
        vector_pending = int(totals.get("vector_pending_docs", 0) or 0)
        if summary_gap > 0:
            from modules.database import SessionLocal as _AuditSession
            from modules.launch.convergence_policy import summarize_allowed_for_audit

            _audit_gate_db = _AuditSession()
            try:
                may_summarize = summarize_allowed_for_audit(_audit_gate_db)
            finally:
                _audit_gate_db.close()
            if not may_summarize:
                logger.info(
                    "Post-seed audit deferring summary kick (vector_pending=%s, convergence gate)",
                    vector_pending,
                )
            else:
                # Queue more work per poll so large backlogs can clear within POST_SEED_CONTENT_AUDIT_TIMEOUT_SECONDS
                # (bootstrap task still caps cost via internal limits).
                _kick_summary_bootstrap(min(max(summary_gap, 1), 40))
                created_fallbacks = _create_deterministic_summary_backfill(min(max(summary_gap, 1), 80))
                if created_fallbacks > 0:
                    db = SessionLocal()
                    try:
                        last_report = collect_post_seed_content_audit(db, ecosystem_slugs=ecosystem_slugs)
                    finally:
                        db.close()
                    if last_report.get("success"):
                        last_report["attempts"] = attempt
                        return last_report
                    totals = last_report.get("totals") if isinstance(last_report.get("totals"), dict) else {}

        remaining = deadline - time.time()
        logger.warning(
            "Post-seed content audit still waiting: pending=%s failed=%s inconsistent=%s missing_chunks=%s summary_gap=%s public_gap=%s remaining_seconds=%s",
            totals.get("vector_pending_docs", 0),
            totals.get("vector_failed_docs", 0),
            totals.get("vector_inconsistent_docs", 0),
            totals.get("eligible_missing_chunks_docs", 0),
            totals.get("summary_gap_docs", 0),
            totals.get("public_gap_docs", 0),
            max(0, int(remaining)),
        )
        if remaining <= 0:
            break
        time.sleep(max(1, int(poll_interval_seconds)))

    assert last_report is not None
    last_report["attempts"] = attempt
    return last_report
