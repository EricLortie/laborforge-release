"""Source excerpts for public content cards when AI summary body is empty."""

from __future__ import annotations

import asyncio
import logging
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.models import Content, EcosystemDocumentChunk, Summary
from modules.services.file_storage_service import FileStorageService
from modules.utils.plain_text_excerpt import plain_text_excerpt_from_raw

logger = logging.getLogger(__name__)

_TEXT_EXCERPT_EXTENSIONS = frozenset(
    {"md", "markdown", "txt", "text", "html", "htm", "csv", "json"}
)


def _summary_has_display_body(summary: Optional[Summary]) -> bool:
    if summary is None or summary.summary is None:
        return False
    return bool(str(summary.summary).strip())


def _text_extension(filename: str) -> bool:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext in _TEXT_EXCERPT_EXTENSIONS


def first_chunk_text_by_document_ids(db: Session, document_ids: List[int]) -> Dict[int, str]:
    """Map ecosystem_documents.id -> text of the lowest-index chunk."""
    if not document_ids:
        return {}

    ranked = (
        db.query(
            EcosystemDocumentChunk.document_id,
            EcosystemDocumentChunk.content,
            func.row_number()
            .over(
                partition_by=EcosystemDocumentChunk.document_id,
                order_by=EcosystemDocumentChunk.chunk_index.asc(),
            )
            .label("rn"),
        )
        .filter(EcosystemDocumentChunk.document_id.in_(document_ids))
        .subquery()
    )

    rows = (
        db.query(ranked.c.document_id, ranked.c.content)
        .filter(ranked.c.rn == 1)
        .all()
    )
    return {int(did): (txt or "") for (did, txt) in rows}


async def _read_text_file_prefix(
    db: Session,
    ecosystem_id: int,
    path: str,
    max_bytes: int = 32768,
) -> Optional[str]:
    """Read a UTF-8 prefix of a stored text-like object. Returns None on failure."""
    try:
        storage = FileStorageService(db, ecosystem_id)
        file_data = await storage.download_file_by_key(path)
        if not file_data:
            return None

        if isinstance(file_data, (bytes, bytearray)):
            raw = bytes(file_data)
        elif hasattr(file_data, "read"):
            raw = file_data.read()
            try:
                file_data.close()
            except Exception:
                pass
        else:
            raw = bytes(file_data)

        raw = raw[:max_bytes]
        return raw.decode("utf-8", errors="replace")
    except Exception as e:
        logger.debug(
            "content excerpt file read skipped: ecosystem_id=%s path=%s err=%s",
            ecosystem_id,
            path[:80] if path else "",
            e,
        )
        return None


async def build_source_excerpt_by_content_id(
    db: Session,
    contents: List[Content],
    summaries: Dict[int, Summary],
    *,
    max_plain_chars: int = 280,
) -> Dict[int, str]:
    """
    For content rows without a non-empty summary.summary, build a short plain excerpt
    from the first vector chunk when possible, otherwise from the file head for text types.
    """
    candidates: List[Content] = [c for c in contents if not _summary_has_display_body(summaries.get(c.id))]
    if not candidates:
        return {}

    doc_ids = [c.vector_document_id for c in candidates if getattr(c, "vector_document_id", None)]
    chunk_by_doc = first_chunk_text_by_document_ids(db, doc_ids)

    out: Dict[int, str] = {}
    file_reads: List[Tuple[Content, asyncio.Task]] = []

    for c in candidates:
        raw: Optional[str] = None
        vid = getattr(c, "vector_document_id", None)
        if vid:
            raw = chunk_by_doc.get(int(vid))
        if raw and raw.strip():
            plain = plain_text_excerpt_from_raw(raw, max_chars=max_plain_chars)
            if plain:
                out[c.id] = plain
                continue

        if not _text_extension(c.filename):
            continue

        eco_id = getattr(c, "ecosystem_id", None)
        path = getattr(c, "path", None)
        if not eco_id or not path:
            continue

        file_reads.append(
            (
                c,
                asyncio.create_task(_read_text_file_prefix(db, int(eco_id), str(path))),
            )
        )

    if file_reads:
        texts = await asyncio.gather(*[t for _, t in file_reads], return_exceptions=True)
        for (content_row, _), text in zip(file_reads, texts):
            if isinstance(text, BaseException) or not text or not str(text).strip():
                continue
            plain = plain_text_excerpt_from_raw(str(text), max_chars=max_plain_chars)
            if plain and content_row.id not in out:
                out[content_row.id] = plain

    return out
