"""
Storage Lifecycle Tasks
Celery beat tasks that enforce file/content retention, hard-purge soft-deleted
rows past their grace window, and sweep orphan vector documents.

These tasks operate cross-tenant via AdminDatabaseTask (BYPASSRLS) so a single
beat tick can iterate every active ecosystem. Per-ecosystem retention values
come from cascading_config.get_storage_lifecycle_config so tenants can override
the platform defaults via ecosystem.settings.storage_lifecycle.

Beat schedule entries live in modules/celery_app.py.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.celery_app import celery_app
from modules.tasks.base import AdminDatabaseTask
from modules.cascading_config import CascadingConfigManager
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import (
    Content,
    Conversation,
    Ecosystem,
    EcosystemDocument,
    EcosystemDocumentChunk,
    EcosystemVectorCollection,
    FileRecord,
)

logger = logging.getLogger(__name__)


# =============================================================================
# Helpers
# =============================================================================


def _retention(db: Session, ecosystem_id: int) -> Dict[str, Any]:
    """Resolve the storage_lifecycle config block for an ecosystem.

    Returns just the dict (not the cascading metadata tuple).
    """
    cfg, _, _ = CascadingConfigManager(db).get_storage_lifecycle_config(ecosystem_id)
    return cfg


def _cutoff(days: Optional[int]) -> Optional[datetime]:
    if days is None or days <= 0:
        return None
    return datetime.now(timezone.utc) - timedelta(days=int(days))


def _active_ecosystem_ids(db: Session) -> List[int]:
    return [
        eid for (eid,) in db.query(Ecosystem.id).filter(Ecosystem.is_active == True).all()  # noqa: E712
    ]


# =============================================================================
# Retention enforcement: chat attachments
# =============================================================================


@celery_app.task(
    name="storage_lifecycle.expire_chat_attachments",
    base=AdminDatabaseTask,
    bind=True,
    max_retries=2,
    default_retry_delay=600,
    soft_time_limit=900,
    time_limit=1080,
)
def expire_chat_attachments(self):
    """Soft-delete chat-uploaded Content rows past the configured retention.

    Conservative: only touches Content rows where conversation_id IS NOT NULL
    (chat attachments) and uploaded_at is older than the per-ecosystem
    chat_attachment_days. Library content (no conversation_id) is never
    auto-expired by this task.

    Skips rows with FileRecord.lf_legal_hold=True via the same canonical_key
    join pattern delete_content uses.
    """
    db = self.db
    total_marked = 0
    by_ecosystem: Dict[int, int] = {}

    for ecosystem_id in _active_ecosystem_ids(db):
        cfg = _retention(db, ecosystem_id)
        days = cfg.get("retention", {}).get("chat_attachment_days")
        cutoff = _cutoff(days)
        if cutoff is None:
            continue

        candidates = (
            db.query(Content)
            .filter(
                Content.ecosystem_id == ecosystem_id,
                Content.conversation_id.isnot(None),
                Content.uploaded_at < cutoff,
                Content.deleted_at.is_(None),
            )
            .limit(int(cfg.get("sweep", {}).get("purge_batch_size", 100)))
            .all()
        )

        for content in candidates:
            if _has_legal_hold(db, content.ecosystem_id, content.path):
                continue
            content.deleted_at = datetime.now(timezone.utc)
            content.deleted_reason = f"retention:chat_attachment:{days}d"
            # Mirror to vector doc so RAG retrieval drops it immediately
            if content.vector_document_id:
                vd = db.query(EcosystemDocument).filter(
                    EcosystemDocument.id == content.vector_document_id
                ).first()
                if vd is not None and vd.deleted_at is None:
                    vd.deleted_at = content.deleted_at
            total_marked += 1
            by_ecosystem[ecosystem_id] = by_ecosystem.get(ecosystem_id, 0) + 1

        db.commit()

    logger.info(
        "expire_chat_attachments: marked=%d ecosystems=%s",
        total_marked,
        by_ecosystem,
    )
    return {"marked": total_marked, "by_ecosystem": by_ecosystem}


# =============================================================================
# Retention enforcement: archived-conversation attachments
# =============================================================================


@celery_app.task(
    name="storage_lifecycle.expire_archived_conversation_attachments",
    base=AdminDatabaseTask,
    bind=True,
    max_retries=2,
    default_retry_delay=600,
    soft_time_limit=900,
    time_limit=1080,
)
def expire_archived_conversation_attachments(self):
    """Soft-delete attachments on conversations archived past retention.

    Distinct from expire_chat_attachments: this fires once a conversation is
    archived (Conversation.archived_at is not NULL or status='archived') and
    enough time has passed since archival.
    """
    db = self.db
    total_marked = 0
    by_ecosystem: Dict[int, int] = {}

    for ecosystem_id in _active_ecosystem_ids(db):
        cfg = _retention(db, ecosystem_id)
        days = cfg.get("retention", {}).get("archived_conversation_days")
        cutoff = _cutoff(days)
        if cutoff is None:
            continue

        archived_conv_ids = [
            cid for (cid,) in db.query(Conversation.id)
            .filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.archived_at.isnot(None),
                Conversation.archived_at < cutoff,
            ).all()
        ]
        if not archived_conv_ids:
            continue

        candidates = (
            db.query(Content)
            .filter(
                Content.ecosystem_id == ecosystem_id,
                Content.conversation_id.in_(archived_conv_ids),
                Content.deleted_at.is_(None),
            )
            .limit(int(cfg.get("sweep", {}).get("purge_batch_size", 100)))
            .all()
        )

        for content in candidates:
            if _has_legal_hold(db, content.ecosystem_id, content.path):
                continue
            content.deleted_at = datetime.now(timezone.utc)
            content.deleted_reason = f"retention:archived_conversation:{days}d"
            if content.vector_document_id:
                vd = db.query(EcosystemDocument).filter(
                    EcosystemDocument.id == content.vector_document_id
                ).first()
                if vd is not None and vd.deleted_at is None:
                    vd.deleted_at = content.deleted_at
            total_marked += 1
            by_ecosystem[ecosystem_id] = by_ecosystem.get(ecosystem_id, 0) + 1

        db.commit()

    logger.info(
        "expire_archived_conversation_attachments: marked=%d ecosystems=%s",
        total_marked,
        by_ecosystem,
    )
    return {"marked": total_marked, "by_ecosystem": by_ecosystem}


# =============================================================================
# Hard purge: Content rows past grace window
# =============================================================================


@celery_app.task(
    name="storage_lifecycle.purge_soft_deleted_content",
    base=AdminDatabaseTask,
    bind=True,
    max_retries=1,
    default_retry_delay=900,
    soft_time_limit=1800,
    time_limit=2100,
)
def purge_soft_deleted_content(self):
    """Hard-purge Content rows whose soft-delete grace window has expired.

    Invokes the same destructive cascade `DELETE /content/{id}?hard=true`
    runs (RAG tasks → vector chunks/docs → storage object → Content row),
    via the async helper from modules/api/content.py.
    """
    db = self.db
    total_purged = 0
    by_ecosystem: Dict[int, int] = {}

    # Lazy import to avoid circular import on Celery worker boot
    from modules.api.content import _hard_purge_content_async

    for ecosystem_id in _active_ecosystem_ids(db):
        cfg = _retention(db, ecosystem_id)
        days = cfg.get("retention", {}).get("soft_delete_grace_days")
        cutoff = _cutoff(days)
        if cutoff is None:
            continue

        candidates = (
            db.query(Content)
            .filter(
                Content.ecosystem_id == ecosystem_id,
                Content.deleted_at.isnot(None),
                Content.deleted_at < cutoff,
                Content.purged_at.is_(None),
            )
            .limit(int(cfg.get("sweep", {}).get("purge_batch_size", 100)))
            .all()
        )

        for content in candidates:
            if _has_legal_hold(db, content.ecosystem_id, content.path):
                continue
            try:
                asyncio.run(_hard_purge_content_async(db, content, ecosystem_id))
                total_purged += 1
                by_ecosystem[ecosystem_id] = by_ecosystem.get(ecosystem_id, 0) + 1
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "purge_soft_deleted_content: failed for content_id=%s "
                    "ecosystem_id=%s: %s",
                    content.id, ecosystem_id, exc,
                )
                db.rollback()

        db.commit()

    logger.info(
        "purge_soft_deleted_content: purged=%d ecosystems=%s",
        total_purged,
        by_ecosystem,
    )
    return {"purged": total_purged, "by_ecosystem": by_ecosystem}


# =============================================================================
# Hard purge: FileRecord rows past grace window
# =============================================================================


@celery_app.task(
    name="storage_lifecycle.purge_soft_deleted_files",
    base=AdminDatabaseTask,
    bind=True,
    max_retries=1,
    default_retry_delay=900,
    soft_time_limit=1800,
    time_limit=2100,
)
def purge_soft_deleted_files(self):
    """Hard-purge FileRecord rows past grace window (storage + DB)."""
    db = self.db
    total_purged = 0
    by_ecosystem: Dict[int, int] = {}

    from modules.api.file_storage import _hard_purge_file_async

    for ecosystem_id in _active_ecosystem_ids(db):
        cfg = _retention(db, ecosystem_id)
        days = cfg.get("retention", {}).get("soft_delete_grace_days")
        cutoff = _cutoff(days)
        if cutoff is None:
            continue

        candidates = (
            db.query(FileRecord)
            .filter(
                FileRecord.ecosystem_id == ecosystem_id,
                FileRecord.deleted_at.isnot(None),
                FileRecord.deleted_at < cutoff,
                FileRecord.purged_at.is_(None),
                FileRecord.lf_legal_hold == False,  # noqa: E712
            )
            .limit(int(cfg.get("sweep", {}).get("purge_batch_size", 100)))
            .all()
        )

        for file_record in candidates:
            try:
                asyncio.run(_hard_purge_file_async(db, file_record, ecosystem_id))
                total_purged += 1
                by_ecosystem[ecosystem_id] = by_ecosystem.get(ecosystem_id, 0) + 1
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "purge_soft_deleted_files: failed for file_id=%s "
                    "ecosystem_id=%s: %s",
                    file_record.id, ecosystem_id, exc,
                )
                db.rollback()

        db.commit()

    logger.info(
        "purge_soft_deleted_files: purged=%d ecosystems=%s",
        total_purged,
        by_ecosystem,
    )
    return {"purged": total_purged, "by_ecosystem": by_ecosystem}


# =============================================================================
# Orphan sweep: EcosystemDocument rows whose Content is gone
# =============================================================================


@celery_app.task(
    name="storage_lifecycle.sweep_orphan_vector_documents",
    base=AdminDatabaseTask,
    bind=True,
    max_retries=2,
    default_retry_delay=600,
    soft_time_limit=900,
    time_limit=1080,
)
def sweep_orphan_vector_documents(self):
    """Drop EcosystemDocument + chunks for vector docs whose Content is gone.

    A vector document becomes an orphan when:
      - Its source Content row is hard-purged (deleted from DB), OR
      - Its source Content row is soft-deleted past the grace window (we
        already mirror deleted_at to the vector doc on soft-delete, so this
        path is for stragglers / pre-mirror data).

    For safety, only deletes vector docs that are EITHER:
      - Soft-deleted with deleted_at < cutoff, OR
      - Have NO Content row referencing them via vector_document_id.
    """
    db = self.db
    total_dropped = 0
    by_ecosystem: Dict[int, int] = {}

    for ecosystem_id in _active_ecosystem_ids(db):
        cfg = _retention(db, ecosystem_id)
        if not cfg.get("sweep", {}).get("orphan_vector_docs_enabled", True):
            continue
        days = cfg.get("retention", {}).get("soft_delete_grace_days")
        cutoff = _cutoff(days)
        batch_size = int(cfg.get("sweep", {}).get("purge_batch_size", 100))

        # Path A: vector docs soft-deleted past grace window
        if cutoff is not None:
            soft_candidates = (
                db.query(EcosystemDocument)
                .filter(
                    EcosystemDocument.ecosystem_id == ecosystem_id,
                    EcosystemDocument.deleted_at.isnot(None),
                    EcosystemDocument.deleted_at < cutoff,
                )
                .limit(batch_size)
                .all()
            )
            for vd in soft_candidates:
                if _drop_vector_document(db, vd):
                    total_dropped += 1
                    by_ecosystem[ecosystem_id] = by_ecosystem.get(ecosystem_id, 0) + 1

        # Path B: vector docs nobody references via Content.vector_document_id
        # (Content was hard-purged but the vector doc lingered.)
        referenced_ids = {
            cid for (cid,) in db.query(Content.vector_document_id)
            .filter(
                Content.ecosystem_id == ecosystem_id,
                Content.vector_document_id.isnot(None),
            ).all()
        }
        unreferenced_q = (
            db.query(EcosystemDocument)
            .filter(EcosystemDocument.ecosystem_id == ecosystem_id)
            .limit(batch_size)
        )
        for vd in unreferenced_q.all():
            if vd.id in referenced_ids:
                continue
            if _drop_vector_document(db, vd):
                total_dropped += 1
                by_ecosystem[ecosystem_id] = by_ecosystem.get(ecosystem_id, 0) + 1

        db.commit()

    logger.info(
        "sweep_orphan_vector_documents: dropped=%d ecosystems=%s",
        total_dropped,
        by_ecosystem,
    )
    return {"dropped": total_dropped, "by_ecosystem": by_ecosystem}


# =============================================================================
# Internals
# =============================================================================


def _has_legal_hold(db: Session, ecosystem_id: int, canonical_key: str) -> bool:
    if not canonical_key:
        return False
    held = (
        db.query(FileRecord)
        .filter(
            FileRecord.ecosystem_id == ecosystem_id,
            FileRecord.canonical_key == canonical_key,
            FileRecord.lf_legal_hold == True,  # noqa: E712
        )
        .first()
    )
    return held is not None


def _drop_vector_document(db: Session, vd: EcosystemDocument) -> bool:
    """Delete chunks + the document row + empty parent collection.

    Returns True on successful drop, False on error (logged).
    """
    try:
        for chunk in db.query(EcosystemDocumentChunk).filter(
            EcosystemDocumentChunk.document_id == vd.id
        ).all():
            db.delete(chunk)
        collection_id = vd.collection_id
        db.delete(vd)
        db.flush()
        if collection_id is not None:
            remaining = db.query(EcosystemDocument).filter(
                EcosystemDocument.collection_id == collection_id
            ).count()
            if remaining == 0:
                col = db.query(EcosystemVectorCollection).filter(
                    EcosystemVectorCollection.id == collection_id
                ).first()
                if col is not None:
                    db.delete(col)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "_drop_vector_document: failed for vector_doc_id=%s: %s", vd.id, exc
        )
        db.rollback()
        return False
