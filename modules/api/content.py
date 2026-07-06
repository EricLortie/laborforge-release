# modules/api/content.py

from __future__ import annotations

import asyncio
import os
import shutil
import logging
from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    UploadFile,
    File,
    Form,
    Depends,
    HTTPException,
    status,
    Request,
)
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from sqlalchemy import or_
from typing import Optional, Dict, Any

from modules.database import get_db
from modules.models import Content, Ecosystem, Agent, Task, ContentCategory, User, Summary, FileRecord
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_request_ecosystem_id
from modules.api.auth import current_active_user as get_current_active_user
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.content_vector_service import ContentVectorService
from modules.services.file_storage_service import FileStorageService
from modules.services.image_upload_service import ImageUploadService
from modules.utils.resource_reference import create_resource_reference, get_resource_display_name
from modules.utils import safe_image_url

# Where uploads live on disk
UPLOAD_DIR = os.getenv("CONTENT_DIR", "data/uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Set up logger
logger = logging.getLogger(__name__)


def _summary_hero_image_url(summary: Summary | None) -> Optional[str]:
    """Extract a public-safe hero image URL from Summary.extended_data."""
    if not summary:
        return None
    ext = getattr(summary, "extended_data", None) or {}
    if not isinstance(ext, dict):
        return None
    for key in (
        "hero_image_url",
        "cover_image_url",
        "image_url",
        "thumbnail_url",
        "og_image_url",
        "social_image_url",
    ):
        url = safe_image_url(ext.get(key))
        if url:
            return url
    return None


def _ensure_document_summary_for_presentation(
    db: Session,
    *,
    ecosystem_id: int,
    content: Content,
    user_id: int,
) -> Summary:
    """
    Ensure a Summary row exists so we can store presentation metadata (hero image URL).

    If no summary exists yet, we create a *draft* summary that public endpoints ignore.
    """
    # NOTE: The unique constraint is on (subject_type, subject_id) only, not ecosystem_id.
    # Query without ecosystem_id to properly find existing summaries.
    existing = db.query(Summary).filter(
        Summary.subject_type == "document",
        Summary.subject_id == content.id,
    ).first()
    if existing:
        return existing

    filename = (content.filename or "document").strip()
    title_guess = filename.rsplit(".", 1)[0].strip() if "." in filename else filename
    title_guess = title_guess or f"Document #{content.id}"

    draft = Summary(
        ecosystem_id=ecosystem_id,
        subject_type="document",
        subject_id=content.id,
        title=title_guess[:255],
        source_title=title_guess[:255],
        summary="Draft summary (created to store presentation settings).",
        key_points=[],
        sentiment="neutral",
        status="draft",
        category="general",
        tags=["draft"],
        extended_data={"source_filename": content.filename, "title_source": "filename"},
        confidence=0.0,
        generated_by_user_id=user_id,
        generation_method="manual",
        version=1,
    )
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return draft

def _enrich_content_response(content: Content, db: Session, ecosystem_slug: Optional[str] = None) -> Dict[str, Any]:
    """
    Enrich content response with resource references.
    
    Args:
        content: Content model instance
        db: Database session
        ecosystem_slug: Ecosystem slug (will be fetched if not provided)
        
    Returns:
        Dictionary with resource_refs and display_name
    """
    # Get ecosystem slug if not provided
    if not ecosystem_slug and content.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == content.ecosystem_id).first()
        if ecosystem:
            ecosystem_slug = ecosystem.slug
    
    # Get display name - Content model uses filename, not title
    display_name = content.filename or f"Content #{content.id}"
    
    # Create resource references
    content_ref = create_resource_reference(
        "content",
        content.id,
        db,
        ecosystem_slug=ecosystem_slug,
        display_name=display_name,
        summary=content.filename
    )
    
    agent_ref = None
    if content.agent_id:
        agent_ref = create_resource_reference(
            "agent",
            content.agent_id,
            db,
            ecosystem_slug=ecosystem_slug
        )

    created_by_agent_ref = None
    if getattr(content, "created_by_agent_id", None):
        created_by_agent_ref = create_resource_reference(
            "agent",
            int(content.created_by_agent_id),
            db,
            ecosystem_slug=ecosystem_slug,
        )

    created_by_user_ref = None
    if getattr(content, "created_by_user_id", None):
        created_by_user_ref = create_resource_reference(
            "user",
            int(content.created_by_user_id),
            db,
            ecosystem_slug=ecosystem_slug,
        )
    
    ecosystem_ref = None
    if content.ecosystem_id:
        ecosystem_ref = create_resource_reference(
            "ecosystem",
            content.ecosystem_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    
    # Build resource_refs dict
    resource_refs = {}
    if content_ref:
        resource_refs["content"] = content_ref.to_dict()
    if agent_ref:
        resource_refs["agent"] = agent_ref.to_dict()
    if created_by_agent_ref:
        resource_refs["created_by_agent"] = created_by_agent_ref.to_dict()
    if created_by_user_ref:
        resource_refs["created_by_user"] = created_by_user_ref.to_dict()
    if ecosystem_ref:
        resource_refs["ecosystem"] = ecosystem_ref.to_dict()
    
    return {
        "resource_refs": resource_refs,
        "display_name": display_name
    }


def _build_content_items(
    db: Session,
    ecosystem_id: int,
    contents: list[Content],
    file_size_by_key: Dict[str, int],
) -> list[ContentItem]:
    """
    Build enriched ContentItem objects for a batch of Content rows.

    This is performance-critical for large libraries, so it:
    - avoids per-row ecosystem queries
    - bulk loads vector document + collection rows
    - bulk loads document summaries
    """
    from modules.models import EcosystemDocument, EcosystemVectorCollection

    # Ecosystem slug for resource refs (one query)
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None

    # Bulk load related vector docs/collections (avoid N+1)
    vector_doc_ids = [
        c.vector_document_id
        for c in contents
        if c.vector_document_id and c.vector_processing_status == "completed"
    ]
    vector_docs_by_id: Dict[int, EcosystemDocument] = {}
    if vector_doc_ids:
        rows = db.query(EcosystemDocument).filter(EcosystemDocument.id.in_(vector_doc_ids)).all()
        vector_docs_by_id = {int(r.id): r for r in rows if r and r.id}

    collection_ids = [c.vector_collection_id for c in contents if c.vector_collection_id]
    collections_by_id: Dict[int, EcosystemVectorCollection] = {}
    if collection_ids:
        rows = db.query(EcosystemVectorCollection).filter(EcosystemVectorCollection.id.in_(collection_ids)).all()
        collections_by_id = {int(r.id): r for r in rows if r and r.id}

    # Bulk load summaries for these content IDs (polymorphic document summaries)
    content_ids = [c.id for c in contents if c and c.id]
    summaries_by_subject_id: Dict[int, Summary] = {}
    if content_ids:
        rows = (
            db.query(Summary)
            .filter(Summary.subject_type == "document")
            .filter(Summary.ecosystem_id == ecosystem_id)
            .filter(Summary.subject_id.in_(content_ids))
            .all()
        )
        summaries_by_subject_id = {int(s.subject_id): s for s in rows if s and s.subject_id}

    enhanced_content: list[ContentItem] = []
    for content in contents:
        content_dict: Dict[str, Any] = {
            "id": content.id,
            "agent_id": content.agent_id,
            "created_by_user_id": getattr(content, "created_by_user_id", None),
            "created_by_agent_id": getattr(content, "created_by_agent_id", None),
            "ecosystem_id": content.ecosystem_id,
            "filename": content.filename,
            "path": content.path,
            "category": content.category,
            "category_id": content.category_id,
            "uploaded_at": content.uploaded_at.isoformat() if content.uploaded_at else None,
            "vector_processing_status": content.vector_processing_status,
            "vector_document_id": content.vector_document_id,
            "vector_collection_id": content.vector_collection_id,
            "vector_processed_at": content.vector_processed_at.isoformat() if content.vector_processed_at else None,
            "vector_processing_error": content.vector_processing_error,
            "vector_document_details": None,
        }

        if content.vector_document_id and content.vector_processing_status == "completed":
            vector_doc = vector_docs_by_id.get(int(content.vector_document_id))
            collection = (
                collections_by_id.get(int(content.vector_collection_id))
                if content.vector_collection_id
                else None
            )
            if vector_doc:
                content_dict["vector_document_details"] = {
                    "chunk_count": vector_doc.chunk_count,
                    "total_tokens": vector_doc.total_tokens,
                    "embedding_model_used": vector_doc.embedding_model_used,
                    "processing_status": vector_doc.processing_status,
                    "collection_name": collection.collection_name if collection else None,
                    "embedding_dimension": collection.embedding_dimension if collection else None,
                    "file_size_bytes": vector_doc.file_size_bytes,
                }
        else:
            size_bytes = file_size_by_key.get(content.path) if isinstance(content.path, str) else None
            if size_bytes is not None:
                content_dict["vector_document_details"] = {
                    "chunk_count": 0,
                    "total_tokens": 0,
                    "embedding_model_used": None,
                    "processing_status": None,
                    "collection_name": None,
                    "embedding_dimension": None,
                    "file_size_bytes": size_bytes,
                }

        # Resource references
        enrichment = _enrich_content_response(content, db, ecosystem_slug)
        content_dict.update(enrichment)

        # Summary
        summary = summaries_by_subject_id.get(int(content.id))
        if summary:
            content_dict["summary"] = {
                "id": summary.id,
                "title": summary.title,
                "summary": summary.summary,
                "sentiment": summary.sentiment,
                "status": summary.status,
                "key_points": summary.key_points if summary.key_points else [],
                "category": summary.category,
                "tags": summary.tags if summary.tags else [],
            }
            content_dict["hero_image_url"] = _summary_hero_image_url(summary)
        else:
            content_dict["summary"] = None
            content_dict["hero_image_url"] = None

        enhanced_content.append(ContentItem(**content_dict))

    return enhanced_content

def detect_mime_type(filename: str, content_type: Optional[str] = None) -> str:
    """
    Detect MIME type using multiple methods with fallback chain.
    
    Priority:
    1. Use provided content_type if it's not generic
    2. Guess from filename extension
    3. Fallback to application/octet-stream
    """
    import mimetypes
    
    # If content_type is provided and not generic, use it
    if content_type and content_type not in ['application/octet-stream', 'application/x-octet-stream']:
        return content_type
    
    # Try to guess from filename
    guessed_type, _ = mimetypes.guess_type(filename)
    if guessed_type:
        logger.info(f"Detected MIME type from filename '{filename}': {guessed_type}")
        return guessed_type
    
    # Fallback to octet-stream
    logger.warning(f"Could not detect MIME type for '{filename}', using fallback: application/octet-stream")
    return "application/octet-stream"

router = APIRouter(
    prefix="/content",
    tags=["content"],
)


class ContentItem(BaseModel):
    id: int
    agent_id: int | None  # Make optional to support ecosystem-level uploads
    created_by_user_id: int | None = None
    created_by_agent_id: int | None = None
    ecosystem_id: int | None
    filename: str
    path: str
    category: str
    category_id: Optional[int] = None
    slug: Optional[str] = None
    uploaded_at: datetime
    
    # Vector processing fields
    vector_processing_status: str | None = None
    vector_document_id: int | None = None
    vector_collection_id: int | None = None
    vector_processed_at: str | None = None
    vector_processing_error: str | None = None
    
    # Enhanced vector document information
    vector_document_details: Dict[str, Any] | None = None
    
    # Summary data (from Summary system)
    summary: Dict[str, Any] | None = None

    # Presentation metadata (derived from Summary.extended_data)
    hero_image_url: Optional[str] = None
    
    # Resource references
    resource_refs: Optional[Dict[str, Any]] = Field(default_factory=dict)
    display_name: str  # Always present (aliased from title/filename)

    # allow reading directly from ORM attributes
    model_config = ConfigDict(from_attributes=True)

class ContentListResponse(BaseModel):
    """Paginated content list response."""
    items: list[ContentItem]
    total: int
    limit: int
    offset: int


class ContentUploadResponse(BaseModel):
    """Response model for content upload with RAG task information."""
    id: int
    agent_id: int | None = None  # Make optional to support ecosystem-level uploads
    ecosystem_id: int | None
    filename: str
    path: str
    category: str
    category_id: Optional[int] = None
    slug: Optional[str] = None
    uploaded_at: datetime
    vector_processing_status: str
    vector_processing_error: str | None = None
    rag_task_id: str | None = None
    message: str
    
    # allow reading directly from ORM attributes
    model_config = ConfigDict(from_attributes=True)


class ChatFileUploadResponse(BaseModel):
    """Response model for chat file uploads with immediate content extraction."""
    id: int
    filename: str
    extracted_content: str
    content_preview: str
    success: bool
    error: str | None = None
    file_size: int | None = None
    content_type: str | None = None
    
    # allow reading directly from ORM attributes
    model_config = ConfigDict(from_attributes=True)


@router.get("", response_model=ContentListResponse)
def list_content(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    category: Optional[str] = None,
    search: Optional[str] = None,
    include_deleted: bool = False,
    limit: int = 50,
    offset: int = 0,
    user: User = Depends(get_current_active_user),
):
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    if limit < 1 or limit > 200:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 200")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset must be >= 0")

    # List content for this ecosystem
    query = db.query(Content).filter(Content.ecosystem_id == ecosystem_id)
    # Soft-deleted rows are excluded by default. Admin/management surfaces
    # that need to see the full deletion picture (including grace-window
    # rows) pass ?include_deleted=true.
    if not include_deleted:
        query = query.filter(Content.deleted_at.is_(None))
    
    # Filter by category if provided
    if category:
        # Join with ContentCategory to filter by slug
        query = query.outerjoin(ContentCategory, Content.category_id == ContentCategory.id)
        query = query.filter(
            or_(
                Content.category == category,  # Legacy string match
                ContentCategory.slug == category # Dynamic category match
            )
        )
        
    # Search filter
    if search:
        query = query.filter(Content.filename.ilike(f"%{search}%"))

    total = query.count()
    content_items = (
        query.order_by(Content.uploaded_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    
    logger.info(
        "Content list: ecosystem_id=%s total=%s limit=%s offset=%s returned=%s",
        ecosystem_id,
        total,
        limit,
        offset,
        len(content_items),
    )

    # Preload stored file sizes from FileRecord (keyed by canonical_key == Content.path).
    # This lets the UI show actual stored size even when vectorization hasn't completed (or failed early).
    file_size_by_key: Dict[str, int] = {}
    try:
        keys = [c.path for c in content_items if isinstance(c.path, str) and c.path.strip()]
        if keys:
            rows = (
                db.query(FileRecord.canonical_key, FileRecord.size_bytes)
                .filter(FileRecord.ecosystem_id == ecosystem_id)
                .filter(FileRecord.canonical_key.in_(keys))
                .all()
            )
            file_size_by_key = {k: int(sz or 0) for (k, sz) in rows if k}
    except Exception as e:
        logger.debug("Could not preload FileRecord sizes for content list: %s", e)

    # Also load sizes for report content (virtual documents stored in report_generations)
    try:
        from sqlalchemy import func as sql_func
        report_content_ids = [c.id for c in content_items if c.category == "report"]
        if report_content_ids:
            from modules.models import ReportGeneration
            report_rows = (
                db.query(
                    ReportGeneration.content_id,
                    sql_func.length(ReportGeneration.markdown_content).label("content_length")
                )
                .filter(ReportGeneration.content_id.in_(report_content_ids))
                .all()
            )
            # Map content_id -> size, then convert to path -> size format
            content_id_to_size = {r.content_id: r.content_length or 0 for r in report_rows}
            for c in content_items:
                if c.id in content_id_to_size and c.path:
                    file_size_by_key[c.path] = content_id_to_size[c.id]
    except Exception as e:
        logger.debug("Could not preload report content sizes: %s", e)
    
    items = _build_content_items(db=db, ecosystem_id=ecosystem_id, contents=content_items, file_size_by_key=file_size_by_key)
    logger.info("Content list enriched: returned=%s", len(items))
    return ContentListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/{content_id}", response_model=ContentItem)
def get_content_item(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Fetch a single content item with the same enrichment as the list endpoint."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    content = db.query(Content).filter(
        Content.id == content_id,
        Content.ecosystem_id == ecosystem_id,
    ).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    file_size_by_key: Dict[str, int] = {}
    try:
        if isinstance(content.path, str) and content.path.strip():
            row = (
                db.query(FileRecord.canonical_key, FileRecord.size_bytes)
                .filter(FileRecord.ecosystem_id == ecosystem_id)
                .filter(FileRecord.canonical_key == content.path)
                .first()
            )
            if row and row[0]:
                file_size_by_key = {row[0]: int(row[1] or 0)}
    except Exception as e:
        logger.debug("Could not preload FileRecord size for content %s: %s", content_id, e)

    # Also check for report content size
    if content.category == "report" and content.path not in file_size_by_key:
        try:
            from sqlalchemy import func as sql_func
            from modules.models import ReportGeneration
            report_row = (
                db.query(sql_func.length(ReportGeneration.markdown_content))
                .filter(ReportGeneration.content_id == content.id)
                .first()
            )
            if report_row and report_row[0]:
                file_size_by_key[content.path] = report_row[0]
        except Exception as e:
            logger.debug("Could not preload report content size for content %s: %s", content_id, e)

    items = _build_content_items(db=db, ecosystem_id=ecosystem_id, contents=[content], file_size_by_key=file_size_by_key)
    return items[0]


@router.get("/{content_id}/view")
async def view_content_file(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """
    View the raw content file (authenticated).

    Used by the admin Content modal "Content Preview".
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    content = db.query(Content).filter(
        Content.id == content_id,
        Content.ecosystem_id == ecosystem_id,
    ).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    # Determine mime type
    ext = content.filename.rsplit(".", 1)[-1].lower() if "." in content.filename else ""
    mime_type = {
        "md": "text/markdown; charset=utf-8",
        "txt": "text/plain; charset=utf-8",
        "html": "text/html; charset=utf-8",
        "htm": "text/html; charset=utf-8",
        "pdf": "application/pdf",
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "gif": "image/gif",
        "webp": "image/webp",
        "svg": "image/svg+xml",
        "json": "application/json; charset=utf-8",
        "csv": "text/csv; charset=utf-8",
    }.get(ext, "application/octet-stream")

    from fastapi.responses import StreamingResponse

    # Handle report content (virtual documents stored in report_generations table)
    if content.category == "report":
        from modules.models import ReportGeneration
        report = db.query(ReportGeneration).filter(
            ReportGeneration.content_id == content.id
        ).first()
        if report and report.markdown_content:
            return Response(
                content=report.markdown_content,
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'inline; filename="{content.filename}"'},
            )
        raise HTTPException(status_code=404, detail="Report content not found")

    try:
        storage_service = FileStorageService(db, ecosystem_id)
        file_data = await storage_service.download_file_by_key(content.path)
        if not file_data:
            raise HTTPException(status_code=404, detail="File not found")

        # For text/json files, decode and return as text
        if mime_type.startswith("text/") or mime_type.startswith("application/json"):
            try:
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
                text_content = raw.decode("utf-8")
                return Response(content=text_content, media_type=mime_type)
            except UnicodeDecodeError:
                # fall back to binary
                pass

        if hasattr(file_data, "read") and not isinstance(file_data, (bytes, bytearray)):
            return StreamingResponse(
                file_data,
                media_type=mime_type,
                headers={"Content-Disposition": f'inline; filename="{content.filename}"'},
            )

        return Response(
            content=(bytes(file_data) if not isinstance(file_data, (bytes, bytearray)) else file_data),
            media_type=mime_type,
            headers={"Content-Disposition": f'inline; filename="{content.filename}"'},
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Failed to view content file: ecosystem_id=%s content_id=%s error=%s",
            ecosystem_id,
            content_id,
            e,
            exc_info=True,
        )
        raise HTTPException(status_code=500, detail="Failed to retrieve file")


@router.get("/{content_id}/download")
async def download_content_file(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Download content file (authenticated)."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    content = db.query(Content).filter(
        Content.id == content_id,
        Content.ecosystem_id == ecosystem_id,
    ).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    ext = content.filename.rsplit(".", 1)[-1].lower() if "." in content.filename else ""
    mime_type = {
        "md": "text/markdown",
        "txt": "text/plain",
        "html": "text/html",
        "htm": "text/html",
        "pdf": "application/pdf",
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "gif": "image/gif",
        "webp": "image/webp",
        "svg": "image/svg+xml",
        "json": "application/json",
        "csv": "text/csv",
    }.get(ext, "application/octet-stream")

    from fastapi.responses import StreamingResponse

    # Handle report content (virtual documents stored in report_generations table)
    if content.category == "report":
        from modules.models import ReportGeneration
        report = db.query(ReportGeneration).filter(
            ReportGeneration.content_id == content.id
        ).first()
        if report and report.markdown_content:
            return Response(
                content=report.markdown_content,
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{content.filename}"'},
            )
        raise HTTPException(status_code=404, detail="Report content not found")

    try:
        storage_service = FileStorageService(db, ecosystem_id)
        file_data = await storage_service.download_file_by_key(content.path)
        if not file_data:
            raise HTTPException(status_code=404, detail="File not found")

        if hasattr(file_data, "read") and not isinstance(file_data, (bytes, bytearray)):
            return StreamingResponse(
                file_data,
                media_type=mime_type,
                headers={"Content-Disposition": f'attachment; filename="{content.filename}"'},
            )

        return Response(
            content=(bytes(file_data) if not isinstance(file_data, (bytes, bytearray)) else file_data),
            media_type=mime_type,
            headers={"Content-Disposition": f'attachment; filename="{content.filename}"'},
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Failed to download content file: ecosystem_id=%s content_id=%s error=%s",
            ecosystem_id,
            content_id,
            e,
            exc_info=True,
        )
        raise HTTPException(status_code=500, detail="Failed to download file")


@router.post(
    "",
    # No response_model: this endpoint is polymorphic. Chat uploads (when
    # conversation_id is set) return a ChatFileUploadResponse via
    # handle_chat_upload; general uploads return a ContentUploadResponse. A single
    # response_model fails FastAPI response validation on whichever shape it
    # doesn't match — that was 500ing every chat file upload. Both handlers return
    # typed Pydantic models, so they serialize correctly without a declared model.
    status_code=status.HTTP_200_OK,
)
async def upload_content(
    agent_id: Optional[int] = Form(None),
    conversation_id: Optional[int] = Form(None),
    category: str = Form("general"),
    category_id: Optional[int] = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    logger.info("=== CONTENT UPLOAD START ===")
    logger.info(
        "File: %s, Size: %s, Agent: %s, Conversation: %s, Ecosystem: %s, User: %s",
        file.filename,
        getattr(file, "size", None),
        agent_id,
        conversation_id,
        ecosystem_id,
        user.id,
    )

    # SEC-016: Validate uploaded file (magic bytes, size, extension)
    from modules.security.file_validator import validate_upload, FileValidationError
    try:
        file_content = await file.read()
        await file.seek(0)  # Reset for downstream processing

        is_valid, error_msg, detected_mime = validate_upload(
            file_content=file_content,
            filename=file.filename,
            claimed_content_type=file.content_type,
            allowed_categories=["images", "documents", "data", "audio", "video"],
        )

        if not is_valid:
            logger.warning(f"File upload rejected: {file.filename} - {error_msg}")
            raise HTTPException(status_code=400, detail=error_msg)

        logger.info(f"File validated: {file.filename}, detected MIME: {detected_mime}")
    except FileValidationError as e:
        logger.warning(f"File validation error: {file.filename} - {e.message}")
        raise HTTPException(status_code=400, detail=e.message)
    
    # Debug: Log all form data received (no emoji; safe for Windows log consumers)
    logger.info(
        "DEBUG: Form data received - agent_id: %s, conversation_id: %s, category: %s, category_id: %s",
        agent_id,
        conversation_id,
        category,
        category_id,
    )
    logger.info("DEBUG: conversation_id type: %s, value: %s", type(conversation_id), conversation_id)
    
    # Resolve category slug to ID if category_id is not provided
    if not category_id and category:
        # Try to find local category first
        category_obj = db.query(ContentCategory).filter(
            ContentCategory.ecosystem_id == ecosystem_id,
            ContentCategory.slug == category
        ).first()
        
        # Fallback to system category
        if not category_obj:
            category_obj = db.query(ContentCategory).filter(
                ContentCategory.ecosystem_id == ADMIN_ECOSYSTEM_ID,  # System ecosystem
                ContentCategory.is_system == True,
                ContentCategory.slug == category
            ).first()
            
        if category_obj:
            category_id = category_obj.id
        else:
            logger.warning(f"Category '{category}' not found for ecosystem {ecosystem_id}. Content will be uploaded without a specific category_id.")

    # Context detection: Chat vs Library upload
    if conversation_id:
        logger.info("CHAT CONTEXT DETECTED - Processing for immediate agent discussion (no vectorization)")
        logger.info(f"   - File will be extracted and added to conversation context")
        logger.info(f"   - No RAG task will be created")
        logger.info(f"   - Content will be immediately available to agent")
        return await handle_chat_upload(file, conversation_id, agent_id, ecosystem_id, user, db, category, category_id)
    else:
        logger.info("LIBRARY CONTEXT DETECTED - Processing for vectorization and search")
        logger.info(f"   - File will be chunked and vectorized")
        logger.info(f"   - RAG task will be created for background processing")
        logger.info(f"   - Content will be searchable after processing completes")
        return await handle_library_upload(file, agent_id, ecosystem_id, user, db, category, category_id)


# Per-conversation chat upload limits.
# 50 attachments × ~25 MB each (security file_validator's DOCUMENT_MAX_FILE_SIZE)
# = ~1.25 GB ceiling per conversation, which is generous but bounded. Override
# via env if needed; the cap protects against DoS via attachment flooding and
# unbounded growth of the per-conversation vector collection.
import os as _os_for_limits
MAX_CHAT_UPLOADS_PER_CONVERSATION = int(
    _os_for_limits.getenv("MAX_CHAT_UPLOADS_PER_CONVERSATION", "50")
)
# Synchronous extraction in the request handler is bounded so a slow or
# malicious file can't hold the worker hostage. 30s is comfortable for
# legitimate PDFs/DOCX up to a few hundred pages on the existing extractors.
CHAT_UPLOAD_EXTRACTION_TIMEOUT_S = float(
    _os_for_limits.getenv("CHAT_UPLOAD_EXTRACTION_TIMEOUT_S", "30")
)


async def handle_chat_upload(
    file: UploadFile,
    conversation_id: int,
    agent_id: Optional[int],
    ecosystem_id: int,
    user: User,
    db: Session,
    category: str,
    category_id: Optional[int]
) -> ChatFileUploadResponse:
    """Handle file upload specifically for chat context with immediate content extraction.

    Security + scoping contract:
    - Ecosystem boundary is enforced by the caller (`require_ecosystem_membership_or_superuser`)
      and re-checked here via `Conversation.ecosystem_id == ecosystem_id`.
    - Content row is written with `conversation_id` + `search_tier='conversation'`,
      so the file is only retrievable in the originating conversation context
      (per-conversation vector collection already provides RAG-time scoping; the
      Content row metadata makes it filterable + cleanable).
    - Per-conversation attachment count is capped (`MAX_CHAT_UPLOADS_PER_CONVERSATION`)
      to bound storage growth and prevent attachment-flood DoS.
    - Synchronous content extraction is bounded by `CHAT_UPLOAD_EXTRACTION_TIMEOUT_S`;
      a stuck/malicious extractor cannot hang the request worker indefinitely.
    """

    logger.info(f"=== CHAT UPLOAD START ===")
    logger.info(f"File: {file.filename}, Conversation: {conversation_id}, Agent: {agent_id}")
    logger.info("CHAT UPLOAD: Processing for immediate agent discussion (no vectorization)")
    logger.info(f"   - File will be extracted and added to conversation context")
    logger.info(f"   - No RAG task will be created")
    logger.info(f"   - Content will be immediately available to agent")

    # Validate the conversation exists and the user may write to it.
    #
    # Look up by id (NOT by the request's ambient ecosystem): on the public
    # discover chat the conversation lives in the AGENT's ecosystem, which differs
    # from the discover surface's ambient ecosystem — a strict ecosystem filter
    # here made every discover-chat upload fail with "Conversation not found".
    # Authorization is the conversation write-gate (superuser / creator /
    # explicitly-granted), which is stricter and more correct than a blunt
    # ecosystem match; we then scope the upload to the conversation's ecosystem.
    from modules.models import Conversation
    from modules.api.access import can_user_continue_conversation
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id
    ).first()

    if not conversation:
        logger.error(f"Conversation {conversation_id} not found")
        return ChatFileUploadResponse(
            id=0,
            filename=file.filename,
            extracted_content="",
            content_preview="",
            success=False,
            error="Conversation not found"
        )

    if not can_user_continue_conversation(user, conversation):
        logger.warning(
            f"User {user.id} not authorized to upload to conversation {conversation_id}"
        )
        return ChatFileUploadResponse(
            id=0,
            filename=file.filename,
            extracted_content="",
            content_preview="",
            success=False,
            error="You don't have access to this conversation"
        )

    # Scope the rest of the upload (storage + Content row) to the conversation's
    # own ecosystem, which is authoritative for where the file belongs.
    ecosystem_id = conversation.ecosystem_id

    # Refuse uploads to archived conversations — the room is closed; new
    # attachments would be invisible to readers and confuse the audit trail.
    if getattr(conversation, "status", None) == "archived":
        logger.warning(
            "Refusing chat upload to archived conversation %s (ecosystem %s)",
            conversation_id, ecosystem_id,
        )
        return ChatFileUploadResponse(
            id=0,
            filename=file.filename,
            extracted_content="",
            content_preview="",
            success=False,
            error="Conversation is archived and no longer accepts attachments",
        )

    # Per-conversation attachment cap. Counting the conversation-scoped Content
    # rows directly (rather than FileRecord) gives us the true post-PR view
    # since search_tier='conversation' is the canonical marker.
    existing_attachment_count = (
        db.query(Content)
        .filter(
            Content.conversation_id == conversation_id,
            Content.search_tier == "conversation",
        )
        .count()
    )
    if existing_attachment_count >= MAX_CHAT_UPLOADS_PER_CONVERSATION:
        logger.warning(
            "Chat upload rejected: conversation %s already has %s attachments (cap=%s)",
            conversation_id, existing_attachment_count,
            MAX_CHAT_UPLOADS_PER_CONVERSATION,
        )
        return ChatFileUploadResponse(
            id=0,
            filename=file.filename,
            extracted_content="",
            content_preview="",
            success=False,
            error=(
                f"Conversation has reached the {MAX_CHAT_UPLOADS_PER_CONVERSATION}-attachment "
                "limit. Remove an existing attachment before adding more."
            ),
        )
    
    # Handle agent validation if agent_id is provided
    agent = None
    if agent_id:
        from modules.models import Agent
        agent = db.query(Agent).filter(Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id).first()
        if not agent:
            logger.error(f"Agent {agent_id} not found in ecosystem {ecosystem_id}")
            return ChatFileUploadResponse(
                id=0,
                filename=file.filename,
                extracted_content="",
                content_preview="",
                success=False,
                error="Agent not found in this ecosystem"
            )
        logger.info(f"Agent validation passed: {agent.name}")
    
    try:
        # Store file using existing storage service
        from modules.services.file_storage_service import FileStorageService
        storage_service = FileStorageService(db, ecosystem_id)

        timestamp = datetime.now(timezone.utc).isoformat()

        # kind="chat_attachment" puts these under the 90d retention sweep
        # (storage_lifecycle.retention.chat_attachment_days). Library uploads
        # use "vector_source" via handle_library_upload.
        upload_result = await storage_service.upload_file(
            file_data=file.file,
            filename=file.filename,
            content_type=file.content_type,
            agent_id=agent_id,
            user_id=user.id,
            kind="chat_attachment",
        )

        if not upload_result.get('success'):
            logger.error(f"File storage failed: {upload_result}")
            return ChatFileUploadResponse(
                id=0,
                filename=file.filename,
                extracted_content="",
                content_preview="",
                success=False,
                error=f"File storage failed: {upload_result.get('error_message', 'Unknown error')}"
            )
        
        logger.info(f"File stored successfully using {upload_result.get('storage_provider', 'storage provider')}")
        
        # Extract content immediately using ContentExtractionService
        from modules.services.content_extraction_service import ContentExtractionService
        extraction_service = ContentExtractionService(ecosystem_id)
        
        # Create temporary file for extraction
        import tempfile
        with tempfile.NamedTemporaryFile(delete=False, suffix=f"_{file.filename}") as temp_file:
            file.file.seek(0)  # Reset file pointer
            temp_file.write(file.file.read())
            temp_file_path = temp_file.name
        
        try:
            # Extract content with proper MIME type detection. Bounded so a
            # slow or hostile file cannot hold the worker hostage; the timeout
            # falls through to a placeholder text and the file is still saved.
            detected_mime_type = detect_mime_type(file.filename, file.content_type)
            try:
                extraction_result = await asyncio.wait_for(
                    extraction_service.extract_content(
                        file_path=temp_file_path,
                        mime_type=detected_mime_type,
                        metadata={"filename": file.filename, "conversation_id": conversation_id},
                    ),
                    timeout=CHAT_UPLOAD_EXTRACTION_TIMEOUT_S,
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "Chat upload extraction timed out after %.1fs for %s in conversation %s",
                    CHAT_UPLOAD_EXTRACTION_TIMEOUT_S, file.filename, conversation_id,
                )
                extraction_result = {
                    "success": False,
                    "error": (
                        f"Extraction exceeded {int(CHAT_UPLOAD_EXTRACTION_TIMEOUT_S)}s timeout. "
                        "File is saved but not parsed; ask an admin to re-extract async."
                    ),
                    "extracted_text": "",
                }

            # Clean up temp file
            import os
            os.unlink(temp_file_path)
            
            if not extraction_result.get('success'):
                logger.warning(f"Content extraction failed: {extraction_result.get('error')}")
                extracted_text = f"[Content extraction failed: {extraction_result.get('error')}]"
                content_preview = "Content extraction failed"
            else:
                extracted_text = extraction_result.get('extracted_text', '')
                # Create preview (first 500 characters)
                content_preview = extracted_text[:500] + "..." if len(extracted_text) > 500 else extracted_text
            
            # Create content record. The chat-upload row carries
            # `conversation_id` + `search_tier='conversation'` so the standard
            # RAG pipeline can scope retrieval to this conversation later;
            # immediate availability for the next agent turn comes from the
            # `extracted_text` already returned in this response (frontend
            # injects it into the next user message).
            #
            # Vector indexing is queued via RAGTaskService below — same path
            # library uploads use. The 2-tier vector architecture
            # (ecosystem / agent collections, with conversation_id stored as
            # document metadata) makes per-conversation retrieval a metadata
            # filter at search time rather than a separate collection.
            from modules.utils.content_slug import generate_unique_content_slug

            content = Content(
                agent_id=agent_id,
                created_by_user_id=user.id,
                # NOTE: This is an upload by a human user; do not treat agent_id as authorship.
                created_by_agent_id=None,
                ecosystem_id=ecosystem_id,
                conversation_id=conversation_id,
                filename=file.filename,
                path=upload_result['canonical_key'],
                slug=generate_unique_content_slug(db, ecosystem_id=ecosystem_id, desired_slug=file.filename),
                category=category,
                category_id=category_id,
                uploaded_at=timestamp,
                search_tier="conversation",
                # 'pending' so the standard background vectorizer picks this up.
                # When no embedding model is configured (or providers are
                # degraded), the RAGTaskService check below will leave this in
                # 'pending' / 'not_started' and the upload still succeeds with
                # extracted_text returned for immediate use.
                vector_processing_status="pending",
                # Chat attachments scoped to participants by design — never
                # federate by default. Operators can flip per-row later if a
                # doc warrants public surfacing.
                federated_access="none",
            )

            db.add(content)
            db.commit()
            db.refresh(content)
            logger.info(f"Chat content record created with ID: {content.id}")

            # Queue background vectorization via the same path library uploads
            # use. The Content row already carries conversation_id, which the
            # downstream EcosystemDocument inherits — so when this conversation
            # later searches for context, RAG can filter chunks by
            # conversation_id metadata even though they live in the agent-tier
            # collection.
            #
            # Best-effort: a missing embedding model / vector provider / current
            # degradation should NOT fail the upload. The user already has the
            # extracted text; vectorization can land later.
            try:
                from modules.services.rag_task_service import RAGTaskService

                rag_service = RAGTaskService(db, ecosystem_id)
                rag_service.create_document_processing_task(
                    content_id=content.id,
                    created_by_user_id=user.id,
                    created_by_agent_id=agent_id,
                    priority="normal",
                )
                logger.info(f"Queued RAG vectorization for chat upload {content.id}")
            except ValueError as e:
                # Common path: no embedding model configured, or no vector
                # provider. Log + leave Content as 'pending' — when the
                # ecosystem gets a model wired up, the next pass picks this up.
                logger.info(
                    "Skipping RAG vectorization for chat upload %s "
                    "(config gap, recoverable): %s",
                    content.id, e,
                )
                content.vector_processing_status = "not_started"
                db.commit()
            except Exception as e:
                # Truly unexpected — log as warning but don't fail the upload.
                # The user still gets extracted_text in the response.
                logger.warning(
                    "Failed to queue RAG vectorization for chat upload %s: %s",
                    content.id, e,
                )

            # Trigger post-processing for text content (asset localization, embeds, structure)
            LOCALIZABLE_TYPES = {'text/markdown', 'text/html', 'text/plain'}
            if file.content_type in LOCALIZABLE_TYPES:
                # Asset localization (external images)
                try:
                    external_urls = extraction_result.get("external_urls", [])
                    if external_urls:
                        from modules.tasks.asset_localization_tasks import localize_content_assets
                        logger.info(f"Found {len(external_urls)} external URLs in chat content {content.id}, triggering localization")
                        localize_content_assets.delay(
                            file_id=upload_result['file_id'],
                            ecosystem_id=ecosystem_id,
                            external_urls=external_urls,
                        )
                except Exception as e:
                    # Non-blocking: log but don't fail the upload
                    logger.warning(f"Failed to trigger asset localization for chat content {content.id}: {e}")

                # Content metadata post-processing (embeds, structure, reading time)
                try:
                    embed_urls = extraction_result.get("embed_urls", [])
                    content_structure = extraction_result.get("content_structure", {})
                    content_stats = extraction_result.get("content_stats", {})

                    if embed_urls or content_structure or content_stats:
                        from modules.tasks.content_post_processing_tasks import process_content_metadata
                        logger.info(
                            f"Triggering content metadata processing for chat content {content.id}: "
                            f"{len(embed_urls)} embeds, {content_structure.get('heading_count', 0)} headings"
                        )
                        process_content_metadata.delay(
                            file_id=upload_result['file_id'],
                            ecosystem_id=ecosystem_id,
                            embed_urls=embed_urls,
                            content_structure=content_structure,
                            content_stats=content_stats,
                        )
                except Exception as e:
                    # Non-blocking: log but don't fail the upload
                    logger.warning(f"Failed to trigger content metadata processing for chat content {content.id}: {e}")

            logger.info(f"=== CHAT UPLOAD SUCCESS ===")
            return ChatFileUploadResponse(
                id=content.id,
                filename=file.filename,
                extracted_content=extracted_text,
                content_preview=content_preview,
                success=True,
                file_size=file.size,
                content_type=file.content_type
            )
            
        except Exception as e:
            # Clean up temp file on error
            try:
                os.unlink(temp_file_path)
            except:
                pass
            raise e
            
    except Exception as e:
        logger.error(f"=== CHAT UPLOAD FAILED ===")
        logger.error(f"Error: {e}")
        return ChatFileUploadResponse(
            id=0,
            filename=file.filename,
            extracted_content="",
            content_preview="",
            success=False,
            error=str(e)
        )


async def handle_library_upload(
    file: UploadFile,
    agent_id: Optional[int],
    ecosystem_id: int,
    user: User,
    db: Session,
    category: str = "general",
    category_id: Optional[int] = None
) -> ContentUploadResponse:
    """Handle file upload for library context with full vectorization pipeline."""
    
    logger.info(f"=== LIBRARY UPLOAD START ===")
    logger.info(f"File: {file.filename}, Agent: {agent_id}, Ecosystem: {ecosystem_id}")
    
    # Handle agent validation if agent_id is provided
    agent = None
    if agent_id:
        # Only allow upload to agents in this ecosystem
        agent = db.query(Agent).filter(Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id).first()
        if not agent:
            logger.error(f"Agent {agent_id} not found in ecosystem {ecosystem_id}")
            raise HTTPException(status_code=404, detail="Agent not found in this ecosystem")
        logger.info(f"Agent validation passed: {agent.name}")
    else:
        logger.info("No agent specified - creating ecosystem-level content")
    
    # Use FileStorageService instead of hardcoded local filesystem
    logger.info(f"Uploading file using configured storage provider")
    from modules.services.file_storage_service import FileStorageService
    storage_service = FileStorageService(db, ecosystem_id)

    timestamp = datetime.now(timezone.utc).isoformat()

    # Library uploads are explicitly RAG-indexable sources; mark accordingly
    # so retention sweeps and quota tools can distinguish them from chat
    # attachments and avatars.
    upload_result = await storage_service.upload_file(
        file_data=file.file,
        filename=file.filename,
        content_type=file.content_type,
        agent_id=agent_id,
        user_id=user.id,
        kind="vector_source",
    )
    
    if not upload_result.get('success'):
        logger.error(f"File storage failed: {upload_result}")
        if upload_result.get('quota_exceeded'):
            raise HTTPException(
                status_code=413,
                detail={
                    "message": "Upload would exceed configured storage quota",
                    "quota": upload_result.get('quota_details', {}),
                },
            )
        raise HTTPException(status_code=500, detail=f"File storage failed: {upload_result.get('error_message', 'Unknown error')}")

    logger.info(f"File stored successfully using {upload_result.get('storage_provider', 'storage provider')}")

    # Create content record with storage provider path
    from modules.utils.content_slug import generate_unique_content_slug

    content = Content(
        agent_id=agent_id,  # This can be None for ecosystem-level uploads
        created_by_user_id=user.id,
        # NOTE: This is an upload by a human user; do not treat agent_id as authorship.
        created_by_agent_id=None,
        ecosystem_id=ecosystem_id,
        filename=file.filename,
        path=upload_result['canonical_key'],  # Use storage provider's canonical key
        slug=generate_unique_content_slug(db, ecosystem_id=ecosystem_id, desired_slug=file.filename),
        category=category,
        category_id=category_id,
        uploaded_at=timestamp,
        # Set initial vector processing status
        vector_processing_status="pending"
    )
    
    db.add(content)
    db.commit()
    db.refresh(content)
    logger.info(f"Content record created with ID: {content.id}")

    # Emit timeline event for content upload
    try:
        from modules.timeline.emitters import emit_content_event
        emit_content_event(db, content, event_type="content_uploaded", include_snapshot=False)
    except Exception as e:
        logger.debug("Could not emit timeline event for content upload: %s", e)

    # Trigger post-processing for text content (asset localization, embeds, structure)
    # This downloads external images, fetches embed metadata, and extracts document structure
    LOCALIZABLE_TYPES = {'text/markdown', 'text/html', 'text/plain'}
    if file.content_type in LOCALIZABLE_TYPES:
        try:
            from modules.services.content_extraction_service import ContentExtractionService
            from modules.tasks.asset_localization_tasks import localize_content_assets
            from modules.tasks.content_post_processing_tasks import process_content_metadata

            # Read file content to extract URLs and structure
            file.file.seek(0)  # Reset file pointer
            file_content = file.file.read()
            file.file.seek(0)  # Reset again for any future reads

            try:
                text_content = file_content.decode('utf-8')
            except UnicodeDecodeError:
                text_content = file_content.decode('latin-1', errors='ignore')

            # Extract all content metadata
            extraction_service = ContentExtractionService(ecosystem_id)
            external_urls = await extraction_service._extract_external_urls(text_content)
            embed_urls = await extraction_service._extract_embed_urls(text_content)
            content_structure = await extraction_service._extract_headings(text_content)
            content_stats = await extraction_service._calculate_content_stats(text_content)

            # Trigger asset localization for external images
            if external_urls:
                logger.info(f"Found {len(external_urls)} external URLs in content {content.id}, triggering localization")
                localize_content_assets.delay(
                    file_id=upload_result['file_id'],
                    ecosystem_id=ecosystem_id,
                    external_urls=external_urls,
                )
            else:
                logger.debug(f"No external URLs found in content {content.id}")

            # Trigger content metadata processing (embeds, structure, reading time)
            if embed_urls or content_structure.get('headings') or content_stats:
                logger.info(
                    f"Triggering content metadata processing for content {content.id}: "
                    f"{len(embed_urls)} embeds, {content_structure.get('heading_count', 0)} headings, "
                    f"{content_stats.get('word_count', 0)} words"
                )
                process_content_metadata.delay(
                    file_id=upload_result['file_id'],
                    ecosystem_id=ecosystem_id,
                    embed_urls=embed_urls,
                    content_structure=content_structure,
                    content_stats=content_stats,
                )

        except Exception as e:
            # Non-blocking: log but don't fail the upload
            logger.warning(f"Failed to trigger post-processing for content {content.id}: {e}")

    # Check if content is eligible for RAG processing before creating task
    from modules.services.content_rag_eligibility import ContentRAGEligibilityService
    eligibility_service = ContentRAGEligibilityService(ecosystem_id, db)
    
    is_eligible, reason = eligibility_service.is_eligible_for_rag(
        content_id=content.id,
        filename=file.filename,
        mime_type=file.content_type
    )
    
    if not is_eligible:
        logger.info(f"Content {content.id} ({file.filename}) is not eligible for RAG processing: {reason}")
        # Update content status to indicate it was skipped (not an error)
        content.vector_processing_status = "not_eligible"
        content.vector_processing_error = None  # Not an error, just not processable
        db.commit()
        
        # Return success response but indicate RAG was skipped
        return ContentUploadResponse(
            id=content.id,
            agent_id=content.agent_id,
            ecosystem_id=content.ecosystem_id,
            filename=content.filename,
            path=content.path,
            category=content.category,
            category_id=content.category_id,
            uploaded_at=content.uploaded_at,
            vector_processing_status="not_eligible",
            vector_processing_error=None,
            rag_task_id=None,
            message=f"Content uploaded successfully. RAG processing skipped: {reason}"
        )
    
    logger.info(f"Content {content.id} is eligible for RAG processing: {reason}")
    
    # If no embedding model is configured, do NOT treat this as an upload error.
    # Store the document and leave it unprocessed until configuration is added.
    try:
        from modules.cascading_config import CascadingConfigManager

        cfg = CascadingConfigManager(db)
        embedding_model = cfg.get_vector_setting(ecosystem_id, "default_embedding_model", None)
    except Exception as e:
        logger.debug("Could not resolve embedding model for ecosystem %s: %s", ecosystem_id, e)
        embedding_model = None

    if not embedding_model:
        logger.info(
            "No embedding model configured for ecosystem %s. Upload succeeded; skipping RAG task creation for content_id=%s",
            ecosystem_id,
            content.id,
        )
        content.vector_processing_status = "not_started"
        content.vector_processing_error = None
        db.commit()

        return ContentUploadResponse(
            id=content.id,
            agent_id=content.agent_id,
            ecosystem_id=content.ecosystem_id,
            filename=content.filename,
            path=content.path,
            category=content.category,
            category_id=content.category_id,
            uploaded_at=content.uploaded_at,
            vector_processing_status="not_started",
            vector_processing_error=None,
            rag_task_id=None,
            message="Content uploaded successfully. Vector processing is paused until an embedding model is configured.",
        )

    # Create background RAG task for vector processing
    try:
        logger.info(f"Creating RAG task for content {content.id}")
        from modules.services.rag_task_service import RAGTaskService
        
        rag_service = RAGTaskService(db, ecosystem_id)
        task = rag_service.create_document_processing_task(
            content_id=content.id,
            created_by_user_id=user.id,
            created_by_agent_id=agent_id,  # Pass agent_id (can be None for ecosystem-level)
            priority="normal"
        )
        
        logger.info(f"RAG task created successfully: {task.task_id}")
        
        # Update content with task reference and status
        content.vector_processing_status = "queued"
        content.vector_processing_error = None
        db.commit()
        
        # Return content with task information - card appears immediately
        response = ContentUploadResponse(
            id=content.id,
            agent_id=content.agent_id,
            ecosystem_id=content.ecosystem_id,
            filename=content.filename,
            path=content.path,
            category=content.category,
            category_id=content.category_id,
            uploaded_at=content.uploaded_at,
            vector_processing_status="queued",
            vector_processing_error=None,
            rag_task_id=task.task_id,
            message="Content uploaded successfully. Vector processing has been queued. Card will update as processing progresses."
        )
        
        logger.info(f"=== LIBRARY UPLOAD SUCCESS ===")
        logger.info(f"Content ID: {content.id}, RAG Task: {task.task_id}")
        return response
        
    except ValueError as e:
        # Check if this is a "not eligible" error (expected, not a failure)
        error_msg = str(e)
        if "not eligible for RAG processing" in error_msg:
            logger.info(f"=== LIBRARY UPLOAD RAG SKIPPED ===")
            logger.info(f"Content {content.id} is not eligible for RAG processing: {error_msg}")
            # Content status should already be set to "not_eligible" by the service
            # Just return success response indicating RAG was skipped
            response = ContentUploadResponse(
                id=content.id,
                agent_id=content.agent_id,
                ecosystem_id=content.ecosystem_id,
                filename=content.filename,
                path=content.path,
                category=content.category,
                category_id=content.category_id,
                uploaded_at=content.uploaded_at,
                vector_processing_status="not_eligible",
                vector_processing_error=None,
                rag_task_id=None,
                message=f"Content uploaded successfully. RAG processing skipped: {error_msg}"
            )
            logger.info(f"=== LIBRARY UPLOAD SUCCESS (RAG SKIPPED) ===")
            return response
        else:
            # Other ValueError (e.g., missing embedding model) - treat as error
            logger.error(f"=== LIBRARY UPLOAD RAG TASK FAILED ===")
            logger.error(f"Failed to create RAG task for content {content.id}: {e}")
            content.vector_processing_status = "failed"
            content.vector_processing_error = str(e)
            db.commit()
            response = ContentUploadResponse(
                id=content.id,
                agent_id=content.agent_id,
                ecosystem_id=content.ecosystem_id,
                filename=content.filename,
                path=content.path,
                category=content.category,
                category_id=content.category_id,
                uploaded_at=content.uploaded_at,
                vector_processing_status="failed",
                vector_processing_error=str(e),
                rag_task_id=None,
                message="Content uploaded successfully, but vector processing task creation failed."
            )
            logger.info(f"=== LIBRARY UPLOAD COMPLETED WITH ERRORS ===")
            return response
    except Exception as e:
        # Log error but don't fail the upload
        logger.error(f"=== LIBRARY UPLOAD RAG TASK FAILED ===")
        logger.error(f"Failed to create RAG task for content {content.id}: {e}")
        logger.error(f"Exception type: {type(e).__name__}")
        logger.error(f"Exception details: {str(e)}")
        
        content.vector_processing_status = "failed"
        content.vector_processing_error = str(e)
        db.commit()
        
        # Still return the content, but with error status
        response = ContentUploadResponse(
            id=content.id,
            agent_id=content.agent_id,
            ecosystem_id=content.ecosystem_id,
            filename=content.filename,
            path=content.path,
            category=content.category,
            category_id=content.category_id,
            uploaded_at=content.uploaded_at,
            vector_processing_status="failed",
            vector_processing_error=str(e),
            rag_task_id=None,
            message="Content uploaded successfully, but vector processing task creation failed."
        )
        
        logger.info(f"=== LIBRARY UPLOAD COMPLETED WITH ERRORS ===")
        return response


# =============================================================================
# Lifecycle helpers — soft-delete + hard-purge are split so the same cascade
# code is reused by `DELETE ?hard=true`, the `purge_soft_deleted_content`
# beat task, and `POST /admin/purge` (future GDPR endpoint).
# =============================================================================


def _content_associated_legal_hold(db: Session, content: Content) -> bool:
    """True if any FileRecord at content.path is under legal hold.

    The hold lives on FileRecord (storage compliance primitive); we honor
    it for any deletion path that would remove the underlying file.
    """
    from modules.models import FileRecord
    held = (
        db.query(FileRecord)
        .filter(
            FileRecord.ecosystem_id == content.ecosystem_id,
            FileRecord.canonical_key == content.path,
            FileRecord.lf_legal_hold == True,  # noqa: E712
        )
        .first()
    )
    return held is not None


async def _hard_purge_content_async(db: Session, content: Content, ecosystem_id: int) -> None:
    """Async wrapper that properly awaits storage deletion.

    Use this from request handlers; the sync `_hard_purge_content` is for
    background tasks where the file_storage_service call is awaited inside
    its own event loop.
    """
    logger.info(f"Hard-purge of content {content.id}: starting (async path)")

    # Steps 1–2: same as sync (no async needed)
    from modules.services.rag_task_service import RAGTaskService
    rag_service = RAGTaskService(db, ecosystem_id)
    for task in rag_service.get_rag_tasks(content_id=content.id):
        try:
            if task.status in ['scheduled', 'pending', 'processing']:
                rag_service.cancel_task(task.task_id)
            db.delete(task)
        except Exception as e:
            logger.warning(f"Failed to clean up RAG task {task.task_id}: {e}")

    if content.vector_document_id:
        try:
            from modules.models import (
                EcosystemDocument, EcosystemDocumentChunk, EcosystemVectorCollection,
            )
            for chunk in db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == content.vector_document_id
            ).all():
                db.delete(chunk)
            vector_doc = db.query(EcosystemDocument).filter(
                EcosystemDocument.id == content.vector_document_id
            ).first()
            if vector_doc:
                collection_id = vector_doc.collection_id
                db.delete(vector_doc)
                if db.query(EcosystemDocument).filter(
                    EcosystemDocument.collection_id == collection_id
                ).count() == 0:
                    collection = db.query(EcosystemVectorCollection).filter(
                        EcosystemVectorCollection.id == collection_id
                    ).first()
                    if collection:
                        db.delete(collection)
        except Exception as e:
            logger.warning(f"Failed to clean up vector data: {e}")

    # Step 3: storage delete (async)
    try:
        from modules.services.file_storage_service import FileStorageService
        storage_service = FileStorageService(db, ecosystem_id)
        await storage_service.delete_file_by_key(content.path)
    except Exception as e:
        logger.warning(f"Failed to delete file from storage: {e}")

    # Step 4: row delete
    content.purged_at = datetime.now(timezone.utc)
    db.delete(content)
    logger.info(f"Hard-purge of content {content.id}: complete")


@router.delete(
    "/{content_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Content not found"}, 423: {"description": "Content under legal hold"}},
)
async def delete_content(
    content_id: int,
    hard: bool = False,
    reason: Optional[str] = None,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Soft-delete content (default) or hard-purge with `?hard=true`.

    Soft-delete sets `deleted_at`/`deleted_by_user_id`/`deleted_reason` and
    returns 204. The file stays in storage and the row remains queryable
    via `?include_deleted=true` until the per-ecosystem grace window
    elapses, at which point `purge_soft_deleted_content` runs the same
    cascade `?hard=true` does.

    `?hard=true` runs the destructive cascade immediately (RAG tasks,
    vector chunks/docs/empty collections, storage file, Content row).
    Reserved for admin-initiated force-delete and GDPR purges. Caller
    is responsible for the consequences — the file cannot be recovered.

    Refused with 423 Locked if any FileRecord at this content's path
    has `lf_legal_hold=true`.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    content = db.query(Content).filter(
        Content.id == content_id,
        Content.ecosystem_id == ecosystem_id,
    ).first()

    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    if _content_associated_legal_hold(db, content):
        raise HTTPException(
            status_code=423,
            detail=(
                "Content is under legal hold (FileRecord.lf_legal_hold=true) "
                "and cannot be deleted. Lift the hold first."
            ),
        )

    # Soft-delete path (default)
    if not hard:
        # Idempotent: re-soft-deleting an already soft-deleted row just
        # refreshes the timestamp and reason. The grace window is measured
        # from the latest deleted_at, so this gives operators a way to
        # extend a deletion's life without restoring it.
        content.deleted_at = datetime.now(timezone.utc)
        content.deleted_by_user_id = user.id
        content.deleted_reason = reason or "user_request"
        # Mirror to ecosystem_documents so RAG retrieval can filter at
        # search time without joining back to Content.
        if content.vector_document_id:
            try:
                from modules.models import EcosystemDocument
                vector_doc = db.query(EcosystemDocument).filter(
                    EcosystemDocument.id == content.vector_document_id
                ).first()
                if vector_doc:
                    vector_doc.deleted_at = content.deleted_at
            except Exception as e:
                logger.warning("Failed to mirror deleted_at on EcosystemDocument: %s", e)
        db.commit()
        logger.info(
            "Soft-deleted content %s (ecosystem %s) by user %s, reason=%s",
            content_id, ecosystem_id, user.id, content.deleted_reason,
        )
        return

    # Hard-purge path (?hard=true)
    try:
        # Tag deletion fields BEFORE cascade so the audit trail survives
        # if the cascade fails partway.
        content.deleted_at = content.deleted_at or datetime.now(timezone.utc)
        content.deleted_by_user_id = content.deleted_by_user_id or user.id
        content.deleted_reason = content.deleted_reason or (reason or "admin_force")
        await _hard_purge_content_async(db, content, ecosystem_id)
        db.commit()
        logger.info(
            "Hard-purged content %s (ecosystem %s) by user %s, reason=%s",
            content_id, ecosystem_id, user.id, content.deleted_reason,
        )
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to hard-purge content {content_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to hard-purge content")


@router.post(
    "/{content_id}/restore",
    status_code=status.HTTP_200_OK,
    responses={404: {"description": "Content not found"}, 410: {"description": "Already hard-purged"}},
)
async def restore_content(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Restore a soft-deleted Content row.

    Resets `deleted_at`/`deleted_by_user_id`/`deleted_reason` to NULL and
    mirrors the same on the associated EcosystemDocument so RAG retrieval
    re-includes its chunks. Only works while the row exists in the DB —
    once `purge_soft_deleted_content` has run the hard cascade, the file
    is gone from storage and recovery requires a backup.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    content = db.query(Content).filter(
        Content.id == content_id,
        Content.ecosystem_id == ecosystem_id,
    ).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    if content.purged_at is not None:
        # purged_at is set at the start of hard-purge; if it's set, the
        # underlying file is gone or going. Restore is no longer possible.
        raise HTTPException(
            status_code=410,
            detail="Content has been hard-purged and cannot be restored from this row.",
        )

    if content.deleted_at is None:
        # Already live — return idempotent 200
        return {"id": content.id, "status": "already_live"}

    content.deleted_at = None
    content.deleted_by_user_id = None
    content.deleted_reason = None

    if content.vector_document_id:
        try:
            from modules.models import EcosystemDocument
            vector_doc = db.query(EcosystemDocument).filter(
                EcosystemDocument.id == content.vector_document_id
            ).first()
            if vector_doc:
                vector_doc.deleted_at = None
        except Exception as e:
            logger.warning("Failed to clear deleted_at on EcosystemDocument: %s", e)

    db.commit()
    logger.info("Restored content %s (ecosystem %s) by user %s", content_id, ecosystem_id, user.id)
    return {"id": content.id, "status": "restored"}


class HeroImageUrlRequest(BaseModel):
    hero_image_url: str


class HeroImageResponse(BaseModel):
    content_id: int
    summary_id: int | None = None
    summary_status: str | None = None
    hero_image_url: str | None = None
    source: str | None = None  # "uploaded" | "manual_url" | "cleared" | "existing"


class HeadingItem(BaseModel):
    """A single heading in the document structure."""
    level: int
    text: str
    slug: str
    position: int


class ContentStructureResponse(BaseModel):
    """Content structure including TOC, reading time, and stats."""
    content_id: int
    file_id: int | None = None
    # Document statistics
    word_count: int | None = None
    reading_time_minutes: int | None = None
    character_count: int | None = None
    paragraph_count: int | None = None
    sentence_count: int | None = None
    # Heading structure
    headings: list[HeadingItem] = []
    heading_count: int = 0
    max_heading_depth: int = 0
    # Link/image counts
    internal_link_count: int = 0
    external_link_count: int = 0
    image_count: int = 0


class EmbedItem(BaseModel):
    """A single embed in the content."""
    url: str
    provider: str | None = None
    embed_type: str | None = None
    title: str | None = None
    author_name: str | None = None
    thumbnail_url: str | None = None
    duration_seconds: int | None = None
    position: int | None = None
    status: str | None = None


class ContentEmbedsResponse(BaseModel):
    """Embed metadata for content."""
    content_id: int
    file_id: int | None = None
    embeds: list[EmbedItem] = []
    total_count: int = 0
    completed_count: int = 0
    pending_count: int = 0


@router.get("/{content_id}/hero-image", response_model=HeroImageResponse)
def get_content_hero_image(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Get current hero image URL for a content item (authenticated)."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    content = db.query(Content).filter(
        Content.id == content_id,
        Content.ecosystem_id == ecosystem_id,
    ).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    summary = db.query(Summary).filter(
        Summary.ecosystem_id == ecosystem_id,
        Summary.subject_type == "document",
        Summary.subject_id == content_id,
    ).first()

    hero_url = _summary_hero_image_url(summary)
    source = None
    try:
        ext = (summary.extended_data or {}) if summary else {}
        if isinstance(ext, dict):
            source = ext.get("hero_image_source")
    except Exception:
        source = None

    return HeroImageResponse(
        content_id=content_id,
        summary_id=summary.id if summary else None,
        summary_status=summary.status if summary else None,
        hero_image_url=hero_url,
        source=source or ("existing" if hero_url else None),
    )


@router.put("/{content_id}/hero-image", response_model=HeroImageResponse)
def set_content_hero_image_url(
    content_id: int,
    request: HeroImageUrlRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Set hero image URL for a content item (authenticated)."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    content = db.query(Content).filter(
        Content.id == content_id,
        Content.ecosystem_id == ecosystem_id,
    ).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    url = safe_image_url(request.hero_image_url)
    if not url:
        raise HTTPException(status_code=400, detail="Invalid hero_image_url (must be http(s) or site-relative '/...')")

    summary = _ensure_document_summary_for_presentation(
        db,
        ecosystem_id=ecosystem_id,
        content=content,
        user_id=user.id,
    )

    ext = (summary.extended_data or {}) if isinstance(summary.extended_data, dict) else {}
    ext = dict(ext)
    ext["hero_image_url"] = url
    ext["hero_image_source"] = "manual_url"
    summary.extended_data = ext
    db.commit()
    db.refresh(summary)

    return HeroImageResponse(
        content_id=content_id,
        summary_id=summary.id,
        summary_status=summary.status,
        hero_image_url=_summary_hero_image_url(summary),
        source="manual_url",
    )


@router.post("/{content_id}/hero-image/upload", response_model=HeroImageResponse)
async def upload_content_hero_image(
    content_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Upload a hero image for a content item (authenticated)."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # SEC-016: Validate image upload (magic bytes, size, extension)
    from modules.security.file_validator import validate_image_upload
    file_content = await file.read()
    await file.seek(0)

    is_valid, error_msg, detected_mime = validate_image_upload(
        file_content=file_content,
        filename=file.filename,
        claimed_content_type=file.content_type,
    )
    if not is_valid:
        logger.warning(f"Hero image upload rejected: {file.filename} - {error_msg}")
        raise HTTPException(status_code=400, detail=error_msg)

    content = db.query(Content).filter(
        Content.id == content_id,
        Content.ecosystem_id == ecosystem_id,
    ).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    summary = _ensure_document_summary_for_presentation(
        db,
        ecosystem_id=ecosystem_id,
        content=content,
        user_id=user.id,
    )

    image_service = ImageUploadService(db, ecosystem_id)
    upload_result = await image_service.upload_image(
        file=file,
        entity_type="content",
        entity_id=content_id,
        image_type="thumbnail",
        max_size_mb=10,
        user_id=user.id,
    )
    if not upload_result.get("success"):
        raise HTTPException(status_code=500, detail=upload_result.get("error") or "Image upload failed")

    hero_url = safe_image_url(upload_result.get("url"))
    if not hero_url:
        raise HTTPException(status_code=500, detail="Image upload succeeded but URL is invalid")

    ext = (summary.extended_data or {}) if isinstance(summary.extended_data, dict) else {}
    ext = dict(ext)
    ext["hero_image_url"] = hero_url
    ext["hero_image_source"] = "uploaded"
    ext["hero_image_file_id"] = upload_result.get("file_id")
    ext["hero_image_canonical_key"] = upload_result.get("canonical_key")
    summary.extended_data = ext
    db.commit()
    db.refresh(summary)

    return HeroImageResponse(
        content_id=content_id,
        summary_id=summary.id,
        summary_status=summary.status,
        hero_image_url=_summary_hero_image_url(summary),
        source="uploaded",
    )


@router.delete("/{content_id}/hero-image", response_model=HeroImageResponse)
def clear_content_hero_image(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Clear hero image URL for a content item (authenticated)."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    content = db.query(Content).filter(
        Content.id == content_id,
        Content.ecosystem_id == ecosystem_id,
    ).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    summary = db.query(Summary).filter(
        Summary.ecosystem_id == ecosystem_id,
        Summary.subject_type == "document",
        Summary.subject_id == content_id,
    ).first()
    if not summary:
        return HeroImageResponse(content_id=content_id, hero_image_url=None, source="cleared")

    ext = (summary.extended_data or {}) if isinstance(summary.extended_data, dict) else {}
    ext = dict(ext)
    for k in ("hero_image_url", "hero_image_source", "hero_image_file_id", "hero_image_canonical_key"):
        ext.pop(k, None)
    summary.extended_data = ext
    db.commit()
    db.refresh(summary)

    return HeroImageResponse(
        content_id=content_id,
        summary_id=summary.id,
        summary_status=summary.status,
        hero_image_url=_summary_hero_image_url(summary),
        source="cleared",
    )


@router.get("/{content_id}/rag-task-status")
def get_rag_task_status(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user)
):
    """Get the status of RAG processing task for a content item."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    
    # Get content
    content = db.query(Content).filter(
        Content.id == content_id,
        Content.ecosystem_id == ecosystem_id
    ).first()
    
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")
    
    # Get RAG task status
    try:
        from modules.services.rag_task_service import RAGTaskService
        
        rag_service = RAGTaskService(db, ecosystem_id)
        rag_tasks = rag_service.get_rag_tasks(content_id=content_id, limit=1)
        
        if not rag_tasks:
            return {
                "content_id": content_id,
                "vector_processing_status": content.vector_processing_status,
                "rag_task": None,
                "message": "No RAG task found for this content"
            }
        
        latest_task = rag_tasks[0]
        task_status = rag_service.get_task_status(latest_task.task_id)
        
        return {
            "content_id": content_id,
            "vector_processing_status": content.vector_processing_status,
            "rag_task": task_status,
            "message": "RAG task status retrieved successfully"
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail="Failed to get RAG task status"
        )


@router.post("/{content_id}/process-vector")
async def process_content_for_vector(
    content_id: int,
    chunking_strategy: str = Form("smart"),
    chunk_size: int = Form(1000),
    chunk_overlap: int = Form(200),
    agent_id: Optional[int] = Form(None),
    category: str = Form("general"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user)
):
    """Process a content item through the vector pipeline for RAG capabilities using background processing."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    
    try:
        # Validate content exists and user has access
        content = db.query(Content).filter(
            Content.id == content_id,
            Content.ecosystem_id == ecosystem_id
        ).first()
        
        if not content:
            raise HTTPException(status_code=404, detail="Content not found")
        
        # Check if content is already being processed
        if content.vector_processing_status in ['queued', 'processing']:
            raise HTTPException(
                status_code=400, 
                detail="Content is already being processed for vector search"
            )
        
        # Check if content is eligible for RAG processing
        from modules.services.content_rag_eligibility import ContentRAGEligibilityService
        eligibility_service = ContentRAGEligibilityService(ecosystem_id, db)
        
        is_eligible, reason = eligibility_service.is_eligible_for_rag(
            content_id=content_id,
            filename=content.filename,
            mime_type=getattr(content, 'content_type', None)
        )
        
        if not is_eligible:
            raise HTTPException(
                status_code=400,
                detail=f"Content is not eligible for RAG processing: {reason}"
            )
        
        # Update content status to indicate processing is starting
        content.vector_processing_status = "pending"
        content.vector_processing_error = None
        db.commit()
        
        # Create RAG task for background processing
        from modules.services.rag_task_service import RAGTaskService
        rag_service = RAGTaskService(db, ecosystem_id)
        
        task = rag_service.create_document_processing_task(
            content_id=content_id,
            chunking_strategy=chunking_strategy,
            chunk_size=chunk_size if chunking_strategy == "fixed_size" else None,
            chunk_overlap=chunk_overlap if chunking_strategy == "fixed_size" else None,
            created_by_user_id=user.id,
            created_by_agent_id=agent_id
        )
            
        # Update content with task reference and status
        content.vector_processing_status = "queued"
        content.vector_processing_error = None
        db.commit()
            
        # Return success with task information
        return {
            "success": True,
            "message": "Vector processing has been queued as a background task",
            "rag_task_id": task.task_id,
            "vector_processing_status": "queued",
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "agent_id": agent_id
        }
            
    except Exception as e:
        # If task creation fails, update content status
        content.vector_processing_status = "failed"
        content.vector_processing_error = str(e)
        db.commit()
            
        logger.error(f"Failed to create RAG task for content {content_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to queue vector processing task"
        )
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Vector processing error for content {content_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Vector processing error"
        )


@router.get("/{content_id}/vector-status")
async def get_content_vector_status(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user)
):
    """Get the vector processing status of a content item."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    
    try:
        # Validate content exists and user has access
        content = db.query(Content).filter(
            Content.id == content_id,
            Content.ecosystem_id == ecosystem_id
        ).first()
        
        if not content:
            raise HTTPException(status_code=404, detail="Content not found")
        
        # Get vector status
        service = ContentVectorService(db, ecosystem_id)
        status = service.get_vector_status(content_id)
        
        if 'error' in status:
            raise HTTPException(status_code=500, detail=status['error'])
        
        return status
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting vector status for content {content_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Error getting vector status"
        )


@router.get("/{content_id}/structure", response_model=ContentStructureResponse)
async def get_content_structure(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user)
):
    """
    Get content structure including table of contents, reading time, and statistics.

    Returns heading hierarchy, word count, reading time estimate, and link/image counts.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    try:
        # Validate content exists and user has access
        content = db.query(Content).filter(
            Content.id == content_id,
            Content.ecosystem_id == ecosystem_id
        ).first()

        if not content:
            raise HTTPException(status_code=404, detail="Content not found")

        # Get the file record for this content
        file_record = db.query(FileRecord).filter(
            FileRecord.canonical_key == content.path,
            FileRecord.ecosystem_id == ecosystem_id
        ).first()

        file_id = file_record.id if file_record else None

        # Get content structure from database
        from modules.models import ContentStructure

        structure = None
        if file_id:
            structure = db.query(ContentStructure).filter(
                ContentStructure.file_id == file_id
            ).first()

        if not structure:
            # No structure data available yet
            return ContentStructureResponse(
                content_id=content_id,
                file_id=file_id,
            )

        # Build heading items
        headings = []
        for h in (structure.headings or []):
            headings.append(HeadingItem(
                level=h.get('level', 1),
                text=h.get('text', ''),
                slug=h.get('slug', ''),
                position=h.get('position', 0),
            ))

        return ContentStructureResponse(
            content_id=content_id,
            file_id=file_id,
            word_count=structure.word_count,
            reading_time_minutes=structure.reading_time_minutes,
            character_count=structure.character_count,
            paragraph_count=structure.paragraph_count,
            sentence_count=structure.sentence_count,
            headings=headings,
            heading_count=structure.heading_count or 0,
            max_heading_depth=structure.max_heading_depth or 0,
            internal_link_count=structure.internal_link_count or 0,
            external_link_count=structure.external_link_count or 0,
            image_count=structure.image_count or 0,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting content structure for content {content_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Error getting content structure"
        )


@router.get("/{content_id}/embeds", response_model=ContentEmbedsResponse)
async def get_content_embeds(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user)
):
    """
    Get embed metadata for content (YouTube, Twitter, Spotify, etc.).

    Returns oEmbed data including titles, thumbnails, and durations for
    any embeddable media URLs found in the content.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    try:
        # Validate content exists and user has access
        content = db.query(Content).filter(
            Content.id == content_id,
            Content.ecosystem_id == ecosystem_id
        ).first()

        if not content:
            raise HTTPException(status_code=404, detail="Content not found")

        # Get the file record for this content
        file_record = db.query(FileRecord).filter(
            FileRecord.canonical_key == content.path,
            FileRecord.ecosystem_id == ecosystem_id
        ).first()

        file_id = file_record.id if file_record else None

        if not file_id:
            return ContentEmbedsResponse(
                content_id=content_id,
                file_id=None,
            )

        # Get embed references and metadata
        from modules.models import EmbedReference, EmbedMetadata

        references = db.query(EmbedReference).filter(
            EmbedReference.source_file_id == file_id
        ).all()

        embeds = []
        completed = 0
        pending = 0

        for ref in references:
            metadata = ref.embed
            if metadata:
                embed_item = EmbedItem(
                    url=metadata.external_url,
                    provider=metadata.provider_name,
                    embed_type=metadata.embed_type,
                    title=metadata.title,
                    author_name=metadata.author_name,
                    thumbnail_url=metadata.thumbnail_url,
                    duration_seconds=metadata.duration_seconds,
                    position=ref.position_in_content,
                    status=metadata.status,
                )
                embeds.append(embed_item)

                if metadata.status == "completed":
                    completed += 1
                elif metadata.status in ("pending", "fetching"):
                    pending += 1

        return ContentEmbedsResponse(
            content_id=content_id,
            file_id=file_id,
            embeds=embeds,
            total_count=len(embeds),
            completed_count=completed,
            pending_count=pending,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting content embeds for content {content_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Error getting content embeds"
        )


# =============================================================================
# EDITORIAL ENDPOINTS (Studio layer)
# =============================================================================
# Operator-facing endpoints for curating content editorially: feature/unfeature,
# set byline, set publication date. These are scoped to ecosystem members or
# superusers; authorised agents perform equivalent actions via the content MCP
# server tools (feature_content, set_byline, set_publication_date).


class ContentFeatureRequest(BaseModel):
    """Payload for PATCH /content/{id}/feature."""
    featured: bool = Field(
        ...,
        description="True to feature the content, false to unfeature.",
    )


class ContentBylineRequest(BaseModel):
    """Payload for PATCH /content/{id}/byline."""
    byline: Optional[str] = Field(
        None,
        max_length=500,
        description="Override display byline, or null/empty to clear.",
    )


class ContentPublicationDateRequest(BaseModel):
    """Payload for PATCH /content/{id}/publication-date."""
    publication_date: Optional[datetime] = Field(
        None,
        description="Editorial publication timestamp (ISO 8601), or null to clear.",
    )


class ContentEditorialResponse(BaseModel):
    """Summary response after an editorial patch."""
    id: int
    is_featured: bool
    featured_at: Optional[str]
    featured_by_agent_id: Optional[int]
    byline: Optional[str]
    publication_date: Optional[str]
    collection_id: Optional[int]
    collection_position: Optional[int]


def _editorial_response(item: Content) -> ContentEditorialResponse:
    return ContentEditorialResponse(
        id=item.id,
        is_featured=bool(item.is_featured),
        featured_at=item.featured_at.isoformat() if item.featured_at else None,
        featured_by_agent_id=item.featured_by_agent_id,
        byline=item.byline,
        publication_date=item.publication_date.isoformat() if item.publication_date else None,
        collection_id=item.collection_id,
        collection_position=item.collection_position,
    )


def _require_editorial_access(
    db: Session,
    content_id: int,
    ecosystem_id: int,
    user: User,
) -> Content:
    """Ecosystem-scoped editorial permission check for operator endpoints."""
    item = (
        db.query(Content)
        .filter(Content.id == content_id, Content.ecosystem_id == ecosystem_id)
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Content not found")
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    return item


@router.patch("/{content_id}/feature", response_model=ContentEditorialResponse)
async def set_content_featured(
    content_id: int,
    body: ContentFeatureRequest,
    request: Request,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Feature or unfeature a content item editorially. Requires ecosystem membership."""
    item = _require_editorial_access(db, content_id, ecosystem_id, user)
    item.is_featured = bool(body.featured)
    item.featured_at = datetime.now(timezone.utc) if body.featured else None
    # featured_by_agent_id left unset when operated by a human user; agent-originated
    # featuring goes through the content MCP server path which populates it.
    if not body.featured:
        item.featured_by_agent_id = None
    db.commit()
    db.refresh(item)
    return _editorial_response(item)


@router.patch("/{content_id}/byline", response_model=ContentEditorialResponse)
async def set_content_byline(
    content_id: int,
    body: ContentBylineRequest,
    request: Request,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Set or clear the byline override for a content item."""
    item = _require_editorial_access(db, content_id, ecosystem_id, user)
    byline = (body.byline or "").strip()
    item.byline = byline if byline else None
    db.commit()
    db.refresh(item)
    return _editorial_response(item)


@router.patch("/{content_id}/publication-date", response_model=ContentEditorialResponse)
async def set_content_publication_date(
    content_id: int,
    body: ContentPublicationDateRequest,
    request: Request,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Set or clear the editorial publication date for a content item."""
    item = _require_editorial_access(db, content_id, ecosystem_id, user)
    item.publication_date = body.publication_date
    db.commit()
    db.refresh(item)
    return _editorial_response(item)
