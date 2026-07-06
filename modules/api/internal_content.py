"""
Internal Content API Endpoints

Internal endpoints for document and file management operations.
Called by Content MCP Server.

Requires JWT authentication with internal scopes.
"""

import logging
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime, timezone
import os

from fastapi import APIRouter, Depends, HTTPException, Header, status, UploadFile, File
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import Content, Agent, Ecosystem, Summary, FileStorageProvider, FileRecord, ContentCategory, EcosystemDocumentChunk, EcosystemDocument
from modules.api.internal_auth import verify_internal_jwt
from sqlalchemy import func
from modules.services.file_storage_service import FileStorageService
from modules.utils.content_slug import generate_unique_content_slug
from modules.utils.resource_reference import create_resource_reference
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/internal/content", tags=["internal-content"])


# ============================================================================
# Pydantic Models
# ============================================================================

class CreateDocumentFileRequest(BaseModel):
    """Request to create a document file."""
    filename: str
    content: str
    content_type: str = "text/plain"
    # Internal callers evolve; keep validation loose and map to Content.category downstream.
    kind: str = Field("agent_output", min_length=1, max_length=100)
    agent_id: Optional[int] = None
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict)


class CreateDocumentFileResponse(BaseModel):
    """Response after creating document file."""
    success: bool
    content_id: Optional[int] = None
    file_path: Optional[str] = None
    message: str


class SaveReportRequest(BaseModel):
    """Request to save a report."""
    title: str
    content: str
    # Internal callers may introduce new report types; keep validation loose.
    report_type: str = Field("analysis", min_length=1, max_length=100)
    agent_id: Optional[int] = None
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict)


class SaveReportResponse(BaseModel):
    """Response after saving report."""
    success: bool
    content_id: Optional[int] = None
    message: str


class GetFileInfoRequest(BaseModel):
    """Request to get file information."""
    content_id: int


class GetFileInfoResponse(BaseModel):
    """File information response."""
    success: bool
    content_id: int
    filename: str
    content_type: str
    kind: str
    size_bytes: Optional[int]
    file_path: Optional[str]
    created_at: str
    agent_id: Optional[int]
    metadata: Dict[str, Any]


class ListAgentFilesRequest(BaseModel):
    """Request to list agent's files."""
    agent_id: int
    kind_filter: Optional[str] = None
    limit: int = Field(50, ge=1, le=500)


class ListAgentFilesResponse(BaseModel):
    """List of agent files."""
    success: bool
    files: List[Dict[str, Any]]
    total_count: int


class ListAgentAuthoredItemsRequest(BaseModel):
    """
    List authored artifacts for an agent.

    - Content rows: agent-authored documents stored in `content` (created_by_agent_id)
    - File records: raw `files` table entries (covers agent-generated non-content artifacts too)
    """
    agent_id: int
    kind_filter: Optional[str] = None
    include_content: bool = True
    include_files: bool = True
    limit: int = Field(50, ge=1, le=500)


class ListAgentAuthoredItemsResponse(BaseModel):
    success: bool
    items: List[Dict[str, Any]]
    total_count: int


class ListEcosystemContentRequest(BaseModel):
    """
    List content items in an ecosystem (inventory/browsing, not RAG).

    This is intended for MCP agents to browse what exists without needing vectorization.
    """

    category: Optional[str] = None  # category slug (preferred) or legacy category string
    search: Optional[str] = None  # filename/title-ish search
    include_summary: bool = True
    include_unsummarized: bool = True
    limit: int = Field(50, ge=1, le=200)
    offset: int = Field(0, ge=0, le=10000)


class ListEcosystemContentResponse(BaseModel):
    success: bool
    total: int
    items: List[Dict[str, Any]]
    limit: int
    offset: int
    filters_applied: Dict[str, Any]


class ListEcosystemCategoriesRequest(BaseModel):
    """List categories for the ecosystem with document counts."""

    include_system_categories: bool = True


class ListEcosystemCategoriesResponse(BaseModel):
    success: bool
    categories: List[Dict[str, Any]]


# ============================================================================
# Helper Functions
# ============================================================================

def _update_conversation_summarization_metadata(
    db: Session, conversation_id: int, summary: "Summary"
) -> None:
    """
    Update conversation's summarization metadata after successful summary creation/update.

    This is CRITICAL to prevent infinite summarization loops. Without this update,
    the scheduler keeps seeing stale metadata and creates new summarization tasks
    every 15 minutes for the same conversation.
    """
    from modules.models import Conversation

    try:
        conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conv:
            logger.warning(f"Conversation {conversation_id} not found for metadata update")
            return

        meta = conv.conversation_metadata or {}
        smeta = meta.get("summarization", {})

        now_iso = datetime.now(timezone.utc).isoformat()
        smeta.update({
            "status": "completed",
            "summary_id": summary.id,
            "summary_version": summary.version,
            "summary_updated_at": summary.updated_at.isoformat() if summary.updated_at else now_iso,
            "message_count_at_summary": conv.message_count or 0,
            "last_success_at": now_iso,
        })

        meta["summarization"] = smeta
        conv.conversation_metadata = meta
        db.commit()

        logger.debug(
            f"Updated conversation {conversation_id} summarization metadata: "
            f"status=completed, summary_id={summary.id}"
        )
    except Exception as e:
        logger.warning(f"Failed to update conversation {conversation_id} metadata: {e}")


# ============================================================================
# Internal Endpoints (JWT Required)
# ============================================================================

@router.post("/create-document-file", response_model=CreateDocumentFileResponse)
async def create_document_file(
    request: CreateDocumentFileRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Create and save a document file using the configured storage provider.
    
    Internal endpoint for MCP Content Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Upload via FileStorageService (creates FileRecord + canonical key)
        import io
        storage_service = FileStorageService(db, ecosystem_id)

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        base, ext = os.path.splitext(request.filename)
        ext = ext or ".txt"
        unique_filename = f"{base}_{timestamp}{ext}"

        file_data = io.BytesIO(request.content.encode("utf-8"))
        upload_result = await storage_service.upload_file(
            file_data=file_data,
            filename=unique_filename,
            content_type=request.content_type,
            agent_id=request.agent_id,
            user_id=None,
            kind=request.kind or "agent_output",
        )

        if not upload_result.get("success", False):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Storage upload failed: {upload_result.get('error_message', 'Unknown error')}",
            )

        file_path = upload_result.get("canonical_key")
        
        # Create content record in database
        # Note: Content model uses 'path' not 'file_path', 'category' not 'kind/content_type'
        # and 'agent_id' not 'created_by_agent_id'. It has no size, metadata fields.
        content = Content(
            ecosystem_id=ecosystem_id,
            filename=unique_filename,
            path=file_path,
            slug=generate_unique_content_slug(db, ecosystem_id=ecosystem_id, desired_slug=unique_filename),
            category=request.kind or "document",  # Use kind as category
            agent_id=request.agent_id,
            created_by_user_id=None,
            created_by_agent_id=request.agent_id,
            vector_processing_status="pending",
            # Note: uploaded_at is auto-set by server_default
        )
        
        db.add(content)
        db.commit()
        db.refresh(content)
        
        logger.info(
            f"Created document file {unique_filename} (content_id: {content.id}, "
            f"agent: {request.agent_id}, ecosystem: {ecosystem_id})"
        )

        # Emit timeline event for content upload
        try:
            from modules.timeline.emitters import emit_content_event
            emit_content_event(db, content, event_type="content_uploaded", include_snapshot=False)
        except Exception as e:
            logger.debug("Could not emit timeline event for internal content upload: %s", e)
        
        # Queue for RAG processing if eligible
        rag_task_id = None
        try:
            from modules.services.content_rag_eligibility import ContentRAGEligibilityService
            from modules.services.rag_task_service import RAGTaskService
            from modules.cascading_config import CascadingConfigManager
            
            eligibility_service = ContentRAGEligibilityService(ecosystem_id, db)
            is_eligible, reason = eligibility_service.is_eligible_for_rag(
                content_id=content.id,
                filename=unique_filename,
                mime_type=request.content_type
            )
            
            if is_eligible:
                cfg = CascadingConfigManager(db)
                embedding_model = cfg.get_vector_setting(ecosystem_id, "default_embedding_model", None)
                if not embedding_model:
                    logger.info(
                        "No embedding model configured for ecosystem %s. Skipping RAG queue for internal content_id=%s",
                        ecosystem_id,
                        content.id,
                    )
                    content.vector_processing_status = "not_started"
                    db.commit()
                    embedding_model = None
                else:
                    rag_service = RAGTaskService(db, ecosystem_id)
                    task = rag_service.create_document_processing_task(
                        content_id=content.id,
                        created_by_user_id=None,  # Agent-created
                        created_by_agent_id=request.agent_id,
                        priority="normal"
                    )
                    content.vector_processing_status = "queued"
                    db.commit()
                    rag_task_id = task.task_id
                    logger.info(f"RAG task created for agent document: {task.task_id}")
            else:
                content.vector_processing_status = "not_eligible"
                db.commit()
                logger.info(f"Document not eligible for RAG: {reason}")
        except Exception as e:
            logger.warning(f"Failed to queue RAG processing for document {content.id}: {e}")
            # Don't fail the document creation, just skip RAG

        # Trigger content post-processing for text content (embeds, structure, reading time)
        PROCESSABLE_TYPES = {'text/markdown', 'text/html', 'text/plain'}
        if request.content_type in PROCESSABLE_TYPES:
            try:
                from modules.services.content_extraction_service import ContentExtractionService
                from modules.tasks.asset_localization_tasks import localize_content_assets
                from modules.tasks.content_post_processing_tasks import process_content_metadata

                # Extract content metadata
                extraction_service = ContentExtractionService(ecosystem_id)
                external_urls = await extraction_service._extract_external_urls(request.content)
                embed_urls = await extraction_service._extract_embed_urls(request.content)
                content_structure = await extraction_service._extract_headings(request.content)
                content_stats = await extraction_service._calculate_content_stats(request.content)

                # Trigger asset localization for external images
                if external_urls:
                    logger.info(f"Found {len(external_urls)} external URLs in agent document {content.id}")
                    localize_content_assets.delay(
                        file_id=upload_result['file_id'],
                        ecosystem_id=ecosystem_id,
                        external_urls=external_urls,
                    )

                # Trigger content metadata processing (embeds, structure, reading time)
                if embed_urls or content_structure.get('headings') or content_stats:
                    logger.info(
                        f"Processing content metadata for agent document {content.id}: "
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
                logger.warning(f"Failed to trigger post-processing for agent document {content.id}: {e}")
                # Don't fail the document creation

        return CreateDocumentFileResponse(
            success=True,
            content_id=content.id,
            file_path=file_path,
            message=f"Document '{unique_filename}' created successfully (ID: {content.id})" +
                    (f" - RAG queued: {rag_task_id}" if rag_task_id else "")
        )
        
    except Exception as e:
        logger.error(f"Failed to create document file: {e}", exc_info=True)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create document"
        )


@router.post("/save-report", response_model=SaveReportResponse)
async def save_report(
    request: SaveReportRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Save a report document.
    
    Internal endpoint for MCP Content Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        import io
        storage_service = FileStorageService(db, ecosystem_id)

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        safe_title = "".join(c if c.isalnum() or c in (" ", "-", "_") else "_" for c in request.title)
        filename = f"report_{safe_title}_{timestamp}.md"

        file_data = io.BytesIO(request.content.encode("utf-8"))
        upload_result = await storage_service.upload_file(
            file_data=file_data,
            filename=filename,
            content_type="text/markdown",
            agent_id=request.agent_id,
            user_id=None,
            kind="report",
        )

        if not upload_result.get("success", False):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Storage upload failed: {upload_result.get('error_message', 'Unknown error')}",
            )

        file_path = upload_result.get("canonical_key")
        
        # Create content record
        # Note: Content model uses 'path' not 'file_path', 'category' not 'kind/content_type'
        # and 'agent_id' not 'created_by_agent_id'. It has no size, metadata, title fields.
        content = Content(
            ecosystem_id=ecosystem_id,
            filename=filename,
            path=file_path,
            slug=generate_unique_content_slug(db, ecosystem_id=ecosystem_id, desired_slug=request.title or filename),
            category="report",  # Use category for report type
            agent_id=request.agent_id,
            vector_processing_status="pending",
            # Note: uploaded_at is auto-set by server_default
        )
        
        db.add(content)
        db.commit()
        db.refresh(content)
        
        logger.info(
            f"Saved report '{request.title}' (content_id: {content.id}, "
            f"type: {request.report_type}, agent: {request.agent_id})"
        )
        
        # Queue for RAG processing if eligible
        rag_task_id = None
        try:
            from modules.services.content_rag_eligibility import ContentRAGEligibilityService
            from modules.services.rag_task_service import RAGTaskService
            from modules.cascading_config import CascadingConfigManager
            
            eligibility_service = ContentRAGEligibilityService(ecosystem_id, db)
            is_eligible, reason = eligibility_service.is_eligible_for_rag(
                content_id=content.id,
                filename=filename,
                mime_type="text/markdown"
            )
            
            if is_eligible:
                cfg = CascadingConfigManager(db)
                embedding_model = cfg.get_vector_setting(ecosystem_id, "default_embedding_model", None)
                if not embedding_model:
                    logger.info(
                        "No embedding model configured for ecosystem %s. Skipping RAG queue for report content_id=%s",
                        ecosystem_id,
                        content.id,
                    )
                    content.vector_processing_status = "not_started"
                    db.commit()
                    embedding_model = None
                else:
                    rag_service = RAGTaskService(db, ecosystem_id)
                    task = rag_service.create_document_processing_task(
                        content_id=content.id,
                        created_by_user_id=None,  # Agent-created
                        created_by_agent_id=request.agent_id,
                        priority="normal"
                    )
                    content.vector_processing_status = "queued"
                    db.commit()
                    rag_task_id = task.task_id
                    logger.info(f"RAG task created for report: {task.task_id}")
            else:
                content.vector_processing_status = "not_eligible"
                db.commit()
                logger.info(f"Report not eligible for RAG: {reason}")
        except Exception as e:
            logger.warning(f"Failed to queue RAG processing for report {content.id}: {e}")
            # Don't fail the report creation, just skip RAG

        # Trigger content post-processing (embeds, structure, reading time)
        # Reports are always markdown
        try:
            from modules.services.content_extraction_service import ContentExtractionService
            from modules.tasks.asset_localization_tasks import localize_content_assets
            from modules.tasks.content_post_processing_tasks import process_content_metadata

            # Extract content metadata
            extraction_service = ContentExtractionService(ecosystem_id)
            external_urls = await extraction_service._extract_external_urls(request.content)
            embed_urls = await extraction_service._extract_embed_urls(request.content)
            content_structure = await extraction_service._extract_headings(request.content)
            content_stats = await extraction_service._calculate_content_stats(request.content)

            # Trigger asset localization for external images
            if external_urls:
                logger.info(f"Found {len(external_urls)} external URLs in report {content.id}")
                localize_content_assets.delay(
                    file_id=upload_result['file_id'],
                    ecosystem_id=ecosystem_id,
                    external_urls=external_urls,
                )

            # Trigger content metadata processing (embeds, structure, reading time)
            if embed_urls or content_structure.get('headings') or content_stats:
                logger.info(
                    f"Processing content metadata for report {content.id}: "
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
            logger.warning(f"Failed to trigger post-processing for report {content.id}: {e}")
            # Don't fail the report creation

        return SaveReportResponse(
            success=True,
            content_id=content.id,
            message=f"Report '{request.title}' saved successfully (ID: {content.id})" +
                    (f" - RAG queued: {rag_task_id}" if rag_task_id else "")
        )
        
    except Exception as e:
        logger.error(f"Failed to save report: {e}", exc_info=True)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save report"
        )


@router.post("/get-file-info", response_model=GetFileInfoResponse)
async def get_file_info(
    request: GetFileInfoRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Get information about a specific file.
    
    Internal endpoint for MCP Content Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        content = db.query(Content).filter(
            Content.id == request.content_id,
            Content.ecosystem_id == ecosystem_id
        ).first()
        
        if not content:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Content {request.content_id} not found"
            )
        
        # Get file size from storage if possible
        file_size = None
        try:
            provider_config = db.query(FileStorageProvider).filter(
                FileStorageProvider.ecosystem_id == ecosystem_id,
                FileStorageProvider.is_default == True,
                FileStorageProvider.is_active == True
            ).first()
            if provider_config and content.path:
                storage_provider = StorageProviderFactory.get_provider(
                    provider_config.provider_name,
                    provider_config.provider_config
                )
                file_info = await storage_provider.get_file_info(content.path)
                if file_info and file_info.get("size"):
                    file_size = file_info.get("size")
        except Exception as e:
            logger.debug(f"Could not get file size for content {content.id}: {e}")
        
        return GetFileInfoResponse(
            success=True,
            content_id=content.id,
            filename=content.filename,
            content_type="text/plain",  # Content model doesn't track this
            kind=content.category or "document",  # Use category as kind
            size_bytes=file_size,
            file_path=content.path,
            created_at=content.uploaded_at.isoformat() if content.uploaded_at else datetime.now(timezone.utc).isoformat(),
            agent_id=content.agent_id,
            metadata={}  # Content model doesn't have metadata field
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get file info: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get file info"
        )


@router.post("/list-agent-files", response_model=ListAgentFilesResponse)
async def list_agent_files(
    request: ListAgentFilesRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    List files created by a specific agent.
    
    Internal endpoint for MCP Content Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Build query - use agent_id not created_by_agent_id
        query = db.query(Content).filter(
            Content.agent_id == request.agent_id,
            Content.ecosystem_id == ecosystem_id
        )
        
        # Apply kind filter if provided - use category not kind
        if request.kind_filter:
            query = query.filter(Content.category == request.kind_filter)
        
        # Order by creation date (newest first) and limit - use uploaded_at not created_at
        query = query.order_by(Content.uploaded_at.desc()).limit(request.limit)
        
        files = query.all()
        
        # Convert to dict format - map to actual Content model fields
        file_list = [
            {
                "content_id": file.id,
                "filename": file.filename,
                "content_type": "text/plain",  # Content model doesn't track this
                "kind": file.category or "document",  # Use category as kind
                "size_bytes": None,  # Content model doesn't track size
                "file_path": file.path,  # Use path not file_path
                "created_at": file.uploaded_at.isoformat() if file.uploaded_at else datetime.now(timezone.utc).isoformat(),
                "title": file.filename,  # Use filename as title (no title field)
                "metadata": {}  # Content model doesn't have metadata
            }
            for file in files
        ]
        
        return ListAgentFilesResponse(
            success=True,
            files=file_list,
            total_count=len(file_list)
        )
        
    except Exception as e:
        logger.error(f"Failed to list agent files: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list files"
        )


@router.post("/list-agent-authored-items", response_model=ListAgentAuthoredItemsResponse)
async def list_agent_authored_items(
    request: ListAgentAuthoredItemsRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    List authored artifacts for a specific agent.

    This is the “agent can look up what I made” endpoint, used by MCP.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        items: List[Dict[str, Any]] = []

        # 1) Agent-authored Content (documents created by the agent via internal tools/workflows)
        if request.include_content:
            q = db.query(Content).filter(
                Content.ecosystem_id == ecosystem_id,
                Content.created_by_agent_id == request.agent_id,
            )

            # Back-compat: include older internal-created content rows that predate created_by_* fields.
            q = q.union_all(
                db.query(Content).filter(
                    Content.ecosystem_id == ecosystem_id,
                    Content.agent_id == request.agent_id,
                    Content.created_by_agent_id.is_(None),
                    Content.created_by_user_id.is_(None),
                )
            )

            if request.kind_filter:
                q = q.filter(Content.category == request.kind_filter)

            rows = q.order_by(Content.uploaded_at.desc()).limit(request.limit).all()

            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            ecosystem_slug = ecosystem.slug if ecosystem else None

            for c in rows:
                ref = create_resource_reference(
                    "content",
                    c.id,
                    db,
                    ecosystem_slug=ecosystem_slug,
                    display_name=c.filename or f"Content #{c.id}",
                    summary=c.filename,
                )
                items.append(
                    {
                        "item_type": "content",
                        "content_id": c.id,
                        "filename": c.filename,
                        "kind": c.category,
                        "created_at": c.uploaded_at.isoformat() if c.uploaded_at else None,
                        "resource_ref": ref.to_dict() if ref else None,
                        "source": "content",
                    }
                )

        # 2) Agent-authored FileRecord (raw files table; includes non-content artifacts)
        if request.include_files:
            fq = db.query(FileRecord).filter(
                FileRecord.ecosystem_id == ecosystem_id,
                FileRecord.agent_id == request.agent_id,
            )
            if request.kind_filter:
                fq = fq.filter(FileRecord.lf_kind == request.kind_filter)
            frows = fq.order_by(FileRecord.created_at.desc()).limit(request.limit).all()

            for f in frows:
                items.append(
                    {
                        "item_type": "file",
                        "file_id": f.id,
                        "filename": f.original_filename,
                        "kind": f.lf_kind,
                        "created_at": f.created_at.isoformat() if f.created_at else None,
                        "canonical_key": f.canonical_key,
                        "content_type": f.content_type,
                        "size_bytes": f.size_bytes,
                        "sha256": f.sha256_hash,
                        "source": "files",
                    }
                )

        # Sort merged items newest-first (created_at ISO strings)
        def _sort_key(it: Dict[str, Any]) -> str:
            return (it.get("created_at") or "")

        items_sorted = sorted(items, key=_sort_key, reverse=True)[: request.limit]

        return ListAgentAuthoredItemsResponse(success=True, items=items_sorted, total_count=len(items_sorted))

    except Exception as e:
        logger.error("Failed to list authored items: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list authored items",
        )


@router.post("/list-ecosystem-content", response_model=ListEcosystemContentResponse)
async def list_ecosystem_content(
    request: ListEcosystemContentRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    List content items in an ecosystem for internal callers (MCP).

    - Does not require vectorization (inventory browsing)
    - Optionally includes Summary snippets when available
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        q = db.query(Content).filter(Content.ecosystem_id == ecosystem_id)

        # Optional category filter: match either category slug (via join) or legacy Content.category string.
        if request.category:
            q = q.outerjoin(ContentCategory, Content.category_id == ContentCategory.id)
            q = q.filter(
                (Content.category == request.category) | (ContentCategory.slug == request.category)
            )

        if request.search:
            s = request.search.strip()
            if s:
                q = q.filter(Content.filename.ilike(f"%{s}%"))

        # Optional summarization gating
        # NOTE: Do NOT filter Summary by ecosystem_id. The unique constraint is on
        # (subject_type, subject_id) alone. Summaries may be created with a different
        # ecosystem_id than the Content's ecosystem.
        if not request.include_unsummarized:
            q = q.join(
                Summary,
                (Summary.subject_type == "document") & (Summary.subject_id == Content.id),
            ).filter(Summary.status == "completed")

        total = q.count()
        rows = (
            q.order_by(Content.uploaded_at.desc())
            .offset(request.offset)
            .limit(request.limit)
            .all()
        )

        # Category lookup for display
        cat_ids = [int(c.category_id) for c in rows if getattr(c, "category_id", None)]
        cats_by_id: Dict[int, ContentCategory] = {}
        if cat_ids:
            cat_rows = db.query(ContentCategory).filter(ContentCategory.id.in_(cat_ids)).all()
            cats_by_id = {int(cc.id): cc for cc in cat_rows if cc and cc.id}

        # Summaries (optional, best-effort)
        summaries_by_subject_id: Dict[int, Summary] = {}
        if request.include_summary and rows:
            ids = [int(c.id) for c in rows if c and c.id]
            if ids:
                srows = (
                    db.query(Summary)
                    .filter(Summary.ecosystem_id == ecosystem_id)
                    .filter(Summary.subject_type == "document")
                    .filter(Summary.subject_id.in_(ids))
                    .order_by(Summary.updated_at.desc())
                    .all()
                )
                for sr in srows:
                    sid = int(getattr(sr, "subject_id", 0) or 0)
                    if sid and sid not in summaries_by_subject_id:
                        summaries_by_subject_id[sid] = sr

        # Resource refs for UI-linked browsing
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        ecosystem_slug = ecosystem.slug if ecosystem else None

        items: List[Dict[str, Any]] = []
        for c in rows:
            cat = cats_by_id.get(int(c.category_id)) if getattr(c, "category_id", None) else None
            summ = summaries_by_subject_id.get(int(c.id)) if request.include_summary else None

            summary_text = (getattr(summ, "summary", None) or "").strip() if summ else ""
            if summary_text and len(summary_text) > 600:
                summary_text = summary_text[:600].rstrip() + "\n...[truncated]..."

            ref = create_resource_reference(
                "content",
                int(c.id),
                db,
                ecosystem_slug=ecosystem_slug,
                display_name=c.filename or f"Content #{c.id}",
                summary=c.filename,
            )

            items.append(
                {
                    "content_id": int(c.id),
                    "filename": c.filename,
                    "slug": getattr(c, "slug", None),
                    "uploaded_at": c.uploaded_at.isoformat() if c.uploaded_at else None,
                    "vector_processing_status": getattr(c, "vector_processing_status", None),
                    "category": {
                        "id": int(cat.id) if cat else None,
                        "slug": getattr(cat, "slug", None) if cat else None,
                        "name": getattr(cat, "name", None) if cat else None,
                        "is_public": bool(getattr(cat, "is_public", True)) if cat else None,
                    },
                    "created_by": {
                        "agent_id": int(getattr(c, "created_by_agent_id", 0) or 0) or None,
                        "user_id": int(getattr(c, "created_by_user_id", 0) or 0) or None,
                    },
                    "summary": (
                        {
                            "status": getattr(summ, "status", None),
                            "title": getattr(summ, "title", None),
                            "summary": summary_text or None,
                            "updated_at": getattr(summ, "updated_at", None).isoformat() if getattr(summ, "updated_at", None) else None,
                        }
                        if summ
                        else None
                    ),
                    "resource_ref": ref.to_dict() if ref else None,
                }
            )

        return ListEcosystemContentResponse(
            success=True,
            total=int(total),
            items=items,
            limit=int(request.limit),
            offset=int(request.offset),
            filters_applied={
                "ecosystem_id": ecosystem_id,
                "category": request.category,
                "search": request.search,
                "include_summary": request.include_summary,
                "include_unsummarized": request.include_unsummarized,
            },
        )

    except Exception as e:
        logger.error("Failed to list ecosystem content: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list ecosystem content",
        )


@router.post("/list-ecosystem-categories", response_model=ListEcosystemCategoriesResponse)
async def list_ecosystem_categories_internal(
    request: ListEcosystemCategoriesRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """List categories for an ecosystem (internal, MCP-friendly)."""
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        categories: List[ContentCategory] = []

        # System categories from Admin (id=1) + local overrides (same merge behavior as frontend categories route)
        merged: Dict[str, ContentCategory] = {}
        if request.include_system_categories:
            sys_cats = (
                db.query(ContentCategory)
                .filter(ContentCategory.ecosystem_id == ADMIN_ECOSYSTEM_ID)
                .filter(ContentCategory.is_system == True)
                .all()
            )
            for cat in sys_cats:
                merged[cat.slug] = cat

        local = db.query(ContentCategory).filter(ContentCategory.ecosystem_id == ecosystem_id).all()
        for cat in local:
            merged[cat.slug] = cat

        categories = list(merged.values())
        categories.sort(key=lambda x: (x.display_order, x.name))

        out: List[Dict[str, Any]] = []
        for cat in categories:
            # Count documents for *this* ecosystem in this category (by category_id)
            doc_count = (
                db.query(Content)
                .filter(Content.ecosystem_id == ecosystem_id)
                .filter(Content.category_id == cat.id)
                .count()
            )
            out.append(
                {
                    "id": int(cat.id),
                    "slug": cat.slug,
                    "name": cat.name,
                    "description": cat.description,
                    "icon": cat.icon,
                    "is_public": bool(cat.is_public),
                    "is_system": bool(cat.is_system),
                    "display_order": int(cat.display_order or 0),
                    "document_count": int(doc_count),
                }
            )

        return ListEcosystemCategoriesResponse(success=True, categories=out)

    except Exception as e:
        logger.error("Failed to list ecosystem categories: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list ecosystem categories",
        )


# ============================================================================
# Summary Operations
# ============================================================================

class CreateSummaryRequest(BaseModel):
    """Request to create or update a summary."""
    subject_type: str = Field(..., pattern="^(conversation|workflow|task|agent|document|content|ecosystem|user|message_thread|debate|group_chat)$")
    subject_id: int
    title: str = Field(..., min_length=10, max_length=200)
    source_title: Optional[str] = Field(None, max_length=255)
    summary: str = Field(..., min_length=50)
    # key_points is useful but should not be required for all workflows (e.g., document summarization).
    # Keep it optional to avoid tool validation loops that can trigger LangGraph recursion limit errors.
    key_points: List[str] = Field(default_factory=list)
    sentiment: str = Field("neutral", pattern="^(positive|negative|neutral|mixed|escalation_needed)$")
    status: str = Field("ongoing", pattern="^(ongoing|completed|failed|escalated|requires_action|archived|draft)$")
    category: Optional[str] = Field(None, pattern="^(support|feature_request|bug_report|brainstorm|research|decision|escalation|performance_review|technical_documentation|technical_reference|general|other|analysis|summary|report|task|workflow|conversation|onboarding|training)$")
    tags: List[str] = Field(..., min_length=1)
    extended_data: Dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(0.8, ge=0.0, le=1.0)
    expires_in_days: Optional[int] = None
    agent_id: Optional[int] = None

    @field_validator("tags", mode="before")
    @classmethod
    def _normalize_tags(cls, v):
        """
        Accept tags as list or string, normalize to a de-duped list.
        (Tags remain required; empty results will fail List[min_length=1].)
        """
        if v is None:
            return []
        if isinstance(v, list):
            raw = v
        elif isinstance(v, str):
            # Accept JSON list string or comma-separated
            vv = v.strip()
            if not vv:
                return []
            try:
                import json
                parsed = json.loads(vv)
                raw = parsed if isinstance(parsed, list) else [vv]
            except Exception:
                raw = [t.strip() for t in vv.split(",")] if "," in vv else [vv]
        else:
            raw = [str(v)]

        normalized = [str(t).strip() for t in raw if t and str(t).strip()]
        seen = set()
        out: List[str] = []
        for t in normalized:
            if t not in seen:
                seen.add(t)
                out.append(t)
        return out


class CreateSummaryResponse(BaseModel):
    """Response after creating/updating summary."""
    success: bool
    summary_id: int
    action: str  # "created" or "updated"
    version: int
    subject_type: str
    subject_id: int
    title: str
    message: str


class GetSummaryRequest(BaseModel):
    """Request to get a summary."""
    subject_type: str
    subject_id: int


class GetSummaryResponse(BaseModel):
    """Summary details."""
    success: bool
    found: bool
    summary_id: Optional[int] = None
    subject_type: str
    subject_id: int
    title: Optional[str] = None
    summary: Optional[str] = None
    key_points: Optional[List[str]] = None
    sentiment: Optional[str] = None
    status: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[List[str]] = None
    confidence: Optional[float] = None
    version: Optional[int] = None
    view_count: Optional[int] = None
    helpful_count: Optional[int] = None
    unhelpful_count: Optional[int] = None
    is_stale: Optional[bool] = None
    extended_data: Optional[Dict[str, Any]] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    message: str


class ListSummariesRequest(BaseModel):
    """Request to list summaries."""
    subject_type: Optional[str] = None
    status: Optional[str] = None
    category: Optional[str] = None
    sentiment: Optional[str] = None
    requires_review: Optional[bool] = None
    only_stale: bool = False
    limit: int = Field(20, ge=1, le=100)


class ListSummariesResponse(BaseModel):
    """List of summaries."""
    success: bool
    count: int
    summaries: List[Dict[str, Any]]
    filters_applied: Dict[str, Any]


class UpdateSummaryFeedbackRequest(BaseModel):
    """Request to update summary feedback."""
    summary_id: int
    feedback: str = Field(..., pattern="^(helpful|unhelpful)$")


class UpdateSummaryFeedbackResponse(BaseModel):
    """Response after updating feedback."""
    success: bool
    summary_id: int
    feedback: str
    helpful_count: int
    unhelpful_count: int
    message: str


@router.post("/create-summary", response_model=CreateSummaryResponse)
async def create_summary(
    request: CreateSummaryRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Create or update a summary for any entity in the system.
    
    If a summary already exists for this subject, it will be updated
    with an incremented version number.
    
    Internal endpoint for MCP Content Server.
    """
    try:
        from datetime import timezone, timedelta
        
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        agent_id = request.agent_id
        
        # Check if summary already exists
        # NOTE: The unique constraint is on (subject_type, subject_id) only, not ecosystem_id.
        # Query without ecosystem_id to properly find and update existing summaries.
        existing_summary = db.query(Summary).filter(
            Summary.subject_type == request.subject_type,
            Summary.subject_id == request.subject_id,
        ).first()
        
        if existing_summary:
            # Update existing summary
            existing_summary.title = request.title
            existing_summary.source_title = request.source_title
            existing_summary.summary = request.summary
            existing_summary.key_points = request.key_points
            existing_summary.sentiment = request.sentiment
            existing_summary.status = request.status
            existing_summary.category = request.category
            existing_summary.tags = request.tags
            existing_summary.extended_data = request.extended_data
            existing_summary.confidence = request.confidence
            existing_summary.generated_by_agent_id = agent_id
            existing_summary.generation_method = "mcp"
            existing_summary.version += 1
            existing_summary.updated_at = datetime.now(timezone.utc)

            if request.expires_in_days:
                existing_summary.expires_at = datetime.now(timezone.utc) + timedelta(days=request.expires_in_days)

            # Source -> derivative visibility ceiling. Stamps audit metadata
            # under extended_data.audit so the visibility decision is durable
            # and read-side surfaces (e.g. /discover) can honor it without a
            # schema migration. Best-effort: a derivation failure does not
            # block the summary update.
            try:
                from modules.security.visibility_classifier import (
                    apply_summary_visibility,
                )
                apply_summary_visibility(db, existing_summary)
            except Exception as _vis_err:
                logger.debug(
                    "Summary visibility derivation skipped (non-fatal): %s",
                    _vis_err,
                )

            db.commit()
            db.refresh(existing_summary)

            logger.info(
                f"Updated summary {existing_summary.id} for {request.subject_type}/{request.subject_id} "
                f"(version {existing_summary.version}, agent: {agent_id})"
            )

            # Emit timeline event (best-effort)
            try:
                from modules.timeline.emitters import emit_summary_event
                emit_summary_event(db, existing_summary, event_type="summary_updated", include_snapshot=False)
            except Exception as e:
                logger.debug("Could not emit timeline event for summary update: %s", e)

            # Update conversation metadata if this is a conversation summary
            # This is CRITICAL for preventing infinite summarization loops
            if request.subject_type == "conversation":
                _update_conversation_summarization_metadata(
                    db, request.subject_id, existing_summary
                )

            return CreateSummaryResponse(
                success=True,
                summary_id=existing_summary.id,
                action="updated",
                version=existing_summary.version,
                subject_type=request.subject_type,
                subject_id=request.subject_id,
                title=request.title,
                message=f"Summary updated successfully (version {existing_summary.version})"
            )
        
        else:
            # Create new summary
            new_summary = Summary(
                ecosystem_id=ecosystem_id,
                subject_type=request.subject_type,
                subject_id=request.subject_id,
                title=request.title,
                source_title=request.source_title,
                summary=request.summary,
                key_points=request.key_points,
                sentiment=request.sentiment,
                status=request.status,
                category=request.category,
                tags=request.tags,
                generated_by_agent_id=agent_id,
                generation_method="mcp",
                confidence=request.confidence,
                requires_review=request.confidence < 0.7,
                version=1,
                view_count=0,
                helpful_count=0,
                unhelpful_count=0,
                extended_data=request.extended_data
            )
            
            if request.expires_in_days:
                new_summary.expires_at = datetime.now(timezone.utc) + timedelta(days=request.expires_in_days)

            db.add(new_summary)
            # Source -> derivative visibility ceiling, applied before commit so
            # the stamped extended_data lands with the initial INSERT. Same
            # best-effort discipline as the update path.
            try:
                from modules.security.visibility_classifier import (
                    apply_summary_visibility,
                )
                apply_summary_visibility(db, new_summary)
            except Exception as _vis_err:
                logger.debug(
                    "Summary visibility derivation skipped (non-fatal): %s",
                    _vis_err,
                )

            db.commit()
            db.refresh(new_summary)

            logger.info(
                f"Created summary {new_summary.id} for {request.subject_type}/{request.subject_id} "
                f"with title '{request.title[:50]}...' (agent: {agent_id})"
            )

            # Emit timeline event (best-effort)
            try:
                from modules.timeline.emitters import emit_summary_event
                emit_summary_event(db, new_summary, event_type="summary_generated", include_snapshot=False)
            except Exception as e:
                logger.debug("Could not emit timeline event for summary create: %s", e)

            # Update conversation metadata if this is a conversation summary
            # This is CRITICAL for preventing infinite summarization loops
            if request.subject_type == "conversation":
                _update_conversation_summarization_metadata(
                    db, request.subject_id, new_summary
                )

            # Queue ActivityPub Article publishing (best-effort)
            # Agent must have ap_auto_publish_summaries=True for this to actually publish
            if new_summary.generated_by_agent_id:
                try:
                    from modules.tasks.activitypub_tasks import publish_summary_to_activitypub
                    publish_summary_to_activitypub.delay(new_summary.id)
                    logger.debug(f"Queued ActivityPub Article for summary {new_summary.id}")
                except Exception as e:
                    logger.debug(f"Could not queue AP Article for summary: {e}")

            return CreateSummaryResponse(
                success=True,
                summary_id=new_summary.id,
                action="created",
                version=1,
                subject_type=request.subject_type,
                subject_id=request.subject_id,
                title=request.title,
                message="Summary created successfully"
            )
    
    except Exception as e:
        logger.error(f"Failed to create summary for {request.subject_type}/{request.subject_id}: {e}", exc_info=True)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create summary"
        )


@router.post("/get-summary", response_model=GetSummaryResponse)
async def get_summary(
    request: GetSummaryRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Retrieve a summary by subject type and ID.
    
    Internal endpoint for MCP Content Server.
    """
    try:
        from datetime import timezone
        
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        summary = db.query(Summary).filter(
            Summary.subject_type == request.subject_type,
            Summary.subject_id == request.subject_id,
            Summary.ecosystem_id == ecosystem_id
        ).first()
        
        if not summary:
            return GetSummaryResponse(
                success=True,
                found=False,
                subject_type=request.subject_type,
                subject_id=request.subject_id,
                message="No summary exists for this entity"
            )
        
        # Increment view count
        summary.view_count += 1
        summary.last_viewed_at = datetime.now(timezone.utc)
        db.commit()
        
        return GetSummaryResponse(
            success=True,
            found=True,
            summary_id=summary.id,
            subject_type=summary.subject_type,
            subject_id=summary.subject_id,
            title=summary.title,
            summary=summary.summary,
            key_points=summary.key_points,
            sentiment=summary.sentiment,
            status=summary.status,
            category=summary.category,
            tags=summary.tags,
            confidence=summary.confidence,
            version=summary.version,
            view_count=summary.view_count,
            helpful_count=summary.helpful_count,
            unhelpful_count=summary.unhelpful_count,
            is_stale=summary.is_stale,
            extended_data=summary.extended_data,
            created_at=summary.created_at.isoformat() if summary.created_at else None,
            updated_at=summary.updated_at.isoformat() if summary.updated_at else None,
            message="Summary retrieved successfully"
        )
    
    except Exception as e:
        logger.error(f"Failed to get summary for {request.subject_type}/{request.subject_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve summary"
        )


@router.post("/list-summaries", response_model=ListSummariesResponse)
async def list_summaries(
    request: ListSummariesRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    List summaries with optional filtering.
    
    Internal endpoint for MCP Content Server.
    """
    try:
        from datetime import timezone, timedelta
        from sqlalchemy import and_, or_
        
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Build query
        query = db.query(Summary).filter(Summary.ecosystem_id == ecosystem_id)
        
        if request.subject_type:
            query = query.filter(Summary.subject_type == request.subject_type)
        
        if request.status:
            query = query.filter(Summary.status == request.status)
        
        if request.category:
            query = query.filter(Summary.category == request.category)
        
        if request.sentiment:
            query = query.filter(Summary.sentiment == request.sentiment)
        
        if request.requires_review is not None:
            query = query.filter(Summary.requires_review == request.requires_review)
        
        if request.only_stale:
            # Find stale summaries (expired or not updated in 7+ days for ongoing)
            now = datetime.now(timezone.utc)
            seven_days_ago = now - timedelta(days=7)
            query = query.filter(
                or_(
                    Summary.expires_at < now,
                    and_(
                        Summary.status == "ongoing",
                        Summary.updated_at < seven_days_ago
                    )
                )
            )
        
        # Order by updated_at descending
        query = query.order_by(Summary.updated_at.desc()).limit(request.limit)
        
        summaries = query.all()
        
        results = []
        for s in summaries:
            results.append({
                "summary_id": s.id,
                "subject_type": s.subject_type,
                "subject_id": s.subject_id,
                "title": s.title,
                "sentiment": s.sentiment,
                "status": s.status,
                "category": s.category,
                "confidence": s.confidence,
                "version": s.version,
                "is_stale": s.is_stale,
                "updated_at": s.updated_at.isoformat() if s.updated_at else None
            })
        
        return ListSummariesResponse(
            success=True,
            count=len(results),
            summaries=results,
            filters_applied={
                "subject_type": request.subject_type,
                "status": request.status,
                "category": request.category,
                "sentiment": request.sentiment,
                "requires_review": request.requires_review,
                "only_stale": request.only_stale
            }
        )
    
    except Exception as e:
        logger.error(f"Failed to list summaries: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list summaries"
        )


@router.post("/update-summary-feedback", response_model=UpdateSummaryFeedbackResponse)
async def update_summary_feedback(
    request: UpdateSummaryFeedbackRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Record user feedback on summary quality (helpful/unhelpful).
    
    Internal endpoint for MCP Content Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        summary = db.query(Summary).filter(
            Summary.id == request.summary_id,
            Summary.ecosystem_id == ecosystem_id
        ).first()
        
        if not summary:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Summary {request.summary_id} not found"
            )
        
        if request.feedback == "helpful":
            summary.helpful_count += 1
        else:  # unhelpful
            summary.unhelpful_count += 1
        
        db.commit()
        db.refresh(summary)
        
        logger.info(f"Updated feedback for summary {request.summary_id}: {request.feedback}")
        
        return UpdateSummaryFeedbackResponse(
            success=True,
            summary_id=request.summary_id,
            feedback=request.feedback,
            helpful_count=summary.helpful_count,
            unhelpful_count=summary.unhelpful_count,
            message=f"Feedback recorded: {request.feedback}"
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update feedback for summary {request.summary_id}: {e}", exc_info=True)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update feedback"
        )


# ============================================================================
# Document Reading Operations (for agent document review)
# ============================================================================

class GetDocumentInfoRequest(BaseModel):
    """Request to get document metadata and structure."""
    content_id: int


class DocumentSection(BaseModel):
    """A section/heading detected in the document."""
    title: str
    start_chunk: int
    end_chunk: Optional[int] = None
    level: int = 1  # Heading level (1=H1, 2=H2, etc.)


class DocumentInfoResponse(BaseModel):
    """Document metadata and structure."""
    success: bool
    content_id: int
    title: Optional[str] = None
    filename: Optional[str] = None
    mime_type: Optional[str] = None

    # Size metrics
    total_chunks: int = 0
    total_tokens: int = 0
    estimated_pages: int = 0  # Rough estimate: tokens / 500
    file_size_bytes: Optional[int] = None

    # Structure (if extractable)
    sections: List[DocumentSection] = []
    has_structure: bool = False

    # Status
    processing_status: Optional[str] = None
    has_summary: bool = False
    summary_id: Optional[int] = None

    # Recommendations
    recommended_approach: str = "direct"  # direct, sequential, hierarchical
    message: str = ""


class ReadDocumentChunksRequest(BaseModel):
    """Request to read document chunks sequentially."""
    content_id: int
    start_chunk: int = Field(0, ge=0)
    chunk_count: int = Field(10, ge=1, le=50)
    max_tokens: int = Field(8000, ge=1000, le=32000)


class ChunkData(BaseModel):
    """A single chunk's data."""
    index: int
    content: str
    tokens: int


class ReadDocumentChunksResponse(BaseModel):
    """Response with document chunks."""
    success: bool
    content_id: int
    chunks: List[ChunkData]

    # Pagination info
    start_chunk: int
    end_chunk: int
    total_chunks: int
    tokens_returned: int
    has_more: bool
    next_chunk_index: Optional[int] = None

    # Context
    document_title: Optional[str] = None
    message: str = ""


class ReadDocumentSectionRequest(BaseModel):
    """Request to read chunks matching a section."""
    content_id: int
    section_query: str = Field(..., min_length=1, max_length=500)
    max_chunks: int = Field(10, ge=1, le=30)
    max_tokens: int = Field(8000, ge=1000, le=32000)


class ReadDocumentSectionResponse(BaseModel):
    """Response with section chunks."""
    success: bool
    content_id: int
    section_query: str
    chunks: List[ChunkData]

    tokens_returned: int
    matched_section: Optional[str] = None
    message: str = ""


def _get_content_with_vector_info(
    db: Session,
    content_id: int,
    ecosystem_id: int
) -> Tuple[Optional[Content], Optional[int]]:
    """
    Get content and its vector document ID.
    Returns (content, vector_document_id) or (None, None) if not found.
    """
    content = db.query(Content).filter(
        Content.id == content_id,
        Content.ecosystem_id == ecosystem_id,
    ).first()

    if not content:
        return None, None

    vector_doc_id = getattr(content, "vector_document_id", None)
    if vector_doc_id and isinstance(vector_doc_id, str):
        try:
            vector_doc_id = int(vector_doc_id)
        except (ValueError, TypeError):
            vector_doc_id = None

    return content, vector_doc_id


def _extract_sections_from_chunks(chunks: List[EcosystemDocumentChunk]) -> List[DocumentSection]:
    """
    Extract section structure from chunks by detecting markdown headings.
    """
    sections = []
    heading_patterns = ["# ", "## ", "### ", "#### "]

    for chunk in chunks:
        content = chunk.content or ""
        lines = content.split("\n")

        for line in lines[:5]:  # Check first few lines of each chunk
            line_stripped = line.strip()
            for level, pattern in enumerate(heading_patterns, 1):
                if line_stripped.startswith(pattern):
                    title = line_stripped[len(pattern):].strip()
                    if title and len(title) > 2:
                        sections.append(DocumentSection(
                            title=title[:100],
                            start_chunk=chunk.chunk_index,
                            level=level,
                        ))
                    break

    # Set end_chunk for each section
    for i, section in enumerate(sections[:-1]):
        section.end_chunk = sections[i + 1].start_chunk - 1

    return sections


def _estimate_tokens(text: str) -> int:
    """Rough token estimate: ~4 chars per token."""
    return len(text) // 4


@router.post("/get-document-info", response_model=DocumentInfoResponse)
async def get_document_info(
    request: GetDocumentInfoRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Get document metadata, structure, and size information.

    Use this before reading a document to understand its scope and
    choose the appropriate processing strategy.

    Returns:
    - Total chunks and tokens
    - Detected sections/headings
    - Recommended approach (direct/sequential/hierarchical)
    - Whether a summary already exists
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        content, vector_doc_id = _get_content_with_vector_info(
            db, request.content_id, ecosystem_id
        )

        if not content:
            return DocumentInfoResponse(
                success=False,
                content_id=request.content_id,
                message=f"Content {request.content_id} not found in ecosystem {ecosystem_id}"
            )

        # Get chunk statistics
        total_chunks = 0
        total_tokens = 0
        chunks_for_structure = []

        if vector_doc_id:
            # Count chunks
            chunk_stats = db.query(
                func.count(EcosystemDocumentChunk.id).label("count"),
                func.sum(EcosystemDocumentChunk.tokens_used).label("tokens")
            ).filter(
                EcosystemDocumentChunk.document_id == vector_doc_id
            ).first()

            total_chunks = chunk_stats.count or 0
            total_tokens = int(chunk_stats.tokens or 0)

            # Get first N chunks for structure extraction
            chunks_for_structure = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == vector_doc_id
            ).order_by(
                EcosystemDocumentChunk.chunk_index
            ).limit(100).all()

        # Extract sections
        sections = _extract_sections_from_chunks(chunks_for_structure)

        # Check for existing summary
        summary = db.query(Summary).filter(
            Summary.subject_type == "document",
            Summary.subject_id == request.content_id,
        ).first()

        # Determine recommended approach
        if total_chunks <= 20:
            recommended = "direct"
            rec_message = "Document is small enough to read directly with read_document_chunks"
        elif total_chunks <= 100:
            recommended = "sequential"
            rec_message = "Read in batches using read_document_chunks with pagination"
        else:
            recommended = "hierarchical"
            rec_message = "Use hierarchical-document-summarization workflow for comprehensive coverage"

        # Get file info from EcosystemDocument if available
        file_size = None
        if vector_doc_id:
            doc = db.query(EcosystemDocument).filter(
                EcosystemDocument.id == vector_doc_id
            ).first()
            if doc:
                file_size = doc.file_size_bytes

        return DocumentInfoResponse(
            success=True,
            content_id=request.content_id,
            title=content.title if hasattr(content, 'title') else content.filename,
            filename=content.filename,
            mime_type=content.content_type if hasattr(content, 'content_type') else None,
            total_chunks=total_chunks,
            total_tokens=total_tokens,
            estimated_pages=max(1, total_tokens // 500),
            file_size_bytes=file_size,
            sections=sections,
            has_structure=len(sections) > 0,
            processing_status=getattr(content, "vector_processing_status", None),
            has_summary=summary is not None,
            summary_id=summary.id if summary else None,
            recommended_approach=recommended,
            message=rec_message,
        )

    except Exception as e:
        logger.error("Failed to get document info: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get document info"
        )


@router.post("/read-document-chunks", response_model=ReadDocumentChunksResponse)
async def read_document_chunks(
    request: ReadDocumentChunksRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Read document chunks sequentially with token budget awareness.

    Returns chunks in document order (by chunk_index), respecting
    the max_tokens limit. Use this to read through a document
    systematically rather than relying only on semantic search.

    Pagination:
    - has_more indicates if more chunks exist
    - next_chunk_index tells you where to continue
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        content, vector_doc_id = _get_content_with_vector_info(
            db, request.content_id, ecosystem_id
        )

        if not content:
            return ReadDocumentChunksResponse(
                success=False,
                content_id=request.content_id,
                chunks=[],
                start_chunk=request.start_chunk,
                end_chunk=request.start_chunk,
                total_chunks=0,
                tokens_returned=0,
                has_more=False,
                message=f"Content {request.content_id} not found"
            )

        if not vector_doc_id:
            return ReadDocumentChunksResponse(
                success=False,
                content_id=request.content_id,
                chunks=[],
                start_chunk=request.start_chunk,
                end_chunk=request.start_chunk,
                total_chunks=0,
                tokens_returned=0,
                has_more=False,
                message="Document has not been processed for vector search yet"
            )

        # Get total chunk count
        total_chunks = db.query(func.count(EcosystemDocumentChunk.id)).filter(
            EcosystemDocumentChunk.document_id == vector_doc_id
        ).scalar() or 0

        # Fetch requested chunks
        db_chunks = db.query(EcosystemDocumentChunk).filter(
            EcosystemDocumentChunk.document_id == vector_doc_id,
            EcosystemDocumentChunk.chunk_index >= request.start_chunk,
        ).order_by(
            EcosystemDocumentChunk.chunk_index
        ).limit(request.chunk_count + 1).all()  # +1 to check has_more

        # Build response respecting token budget
        chunks = []
        tokens_returned = 0
        last_chunk_index = request.start_chunk

        for db_chunk in db_chunks[:request.chunk_count]:
            chunk_tokens = db_chunk.tokens_used or _estimate_tokens(db_chunk.content or "")

            # Check if adding this chunk exceeds budget
            if tokens_returned + chunk_tokens > request.max_tokens and chunks:
                break

            chunks.append(ChunkData(
                index=db_chunk.chunk_index,
                content=db_chunk.content or "",
                tokens=chunk_tokens,
            ))
            tokens_returned += chunk_tokens
            last_chunk_index = db_chunk.chunk_index

        has_more = last_chunk_index < total_chunks - 1
        next_chunk = last_chunk_index + 1 if has_more else None

        return ReadDocumentChunksResponse(
            success=True,
            content_id=request.content_id,
            chunks=chunks,
            start_chunk=request.start_chunk,
            end_chunk=last_chunk_index,
            total_chunks=total_chunks,
            tokens_returned=tokens_returned,
            has_more=has_more,
            next_chunk_index=next_chunk,
            document_title=content.title if hasattr(content, 'title') else content.filename,
            message=f"Read {len(chunks)} chunks ({tokens_returned} tokens)"
        )

    except Exception as e:
        logger.error("Failed to read document chunks: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to read document chunks"
        )


@router.post("/read-document-section", response_model=ReadDocumentSectionResponse)
async def read_document_section(
    request: ReadDocumentSectionRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Read chunks matching a section heading or topic.

    Searches for chunks containing the section query in headings
    or content, then returns sequential chunks from that location.
    Useful for jumping to specific parts of a document.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        content, vector_doc_id = _get_content_with_vector_info(
            db, request.content_id, ecosystem_id
        )

        if not content or not vector_doc_id:
            return ReadDocumentSectionResponse(
                success=False,
                content_id=request.content_id,
                section_query=request.section_query,
                chunks=[],
                tokens_returned=0,
                message="Content not found or not processed"
            )

        # Find chunks containing the section query (case-insensitive)
        query_lower = request.section_query.lower()

        # First, try to find in heading patterns
        matching_chunks = db.query(EcosystemDocumentChunk).filter(
            EcosystemDocumentChunk.document_id == vector_doc_id,
            EcosystemDocumentChunk.content.ilike(f"%# %{query_lower}%")
        ).order_by(
            EcosystemDocumentChunk.chunk_index
        ).limit(5).all()

        # If no heading match, search content
        if not matching_chunks:
            matching_chunks = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == vector_doc_id,
                EcosystemDocumentChunk.content.ilike(f"%{query_lower}%")
            ).order_by(
                EcosystemDocumentChunk.chunk_index
            ).limit(5).all()

        if not matching_chunks:
            return ReadDocumentSectionResponse(
                success=True,
                content_id=request.content_id,
                section_query=request.section_query,
                chunks=[],
                tokens_returned=0,
                message=f"No sections matching '{request.section_query}' found"
            )

        # Get the first match and read sequential chunks from there
        start_chunk_index = matching_chunks[0].chunk_index

        db_chunks = db.query(EcosystemDocumentChunk).filter(
            EcosystemDocumentChunk.document_id == vector_doc_id,
            EcosystemDocumentChunk.chunk_index >= start_chunk_index,
        ).order_by(
            EcosystemDocumentChunk.chunk_index
        ).limit(request.max_chunks).all()

        # Build response respecting token budget
        chunks = []
        tokens_returned = 0
        matched_section = None

        for db_chunk in db_chunks:
            chunk_tokens = db_chunk.tokens_used or _estimate_tokens(db_chunk.content or "")

            if tokens_returned + chunk_tokens > request.max_tokens and chunks:
                break

            chunk_content = db_chunk.content or ""

            # Extract matched heading if present
            if not matched_section:
                for line in chunk_content.split("\n")[:3]:
                    if query_lower in line.lower() and line.strip().startswith("#"):
                        matched_section = line.strip()
                        break

            chunks.append(ChunkData(
                index=db_chunk.chunk_index,
                content=chunk_content,
                tokens=chunk_tokens,
            ))
            tokens_returned += chunk_tokens

        return ReadDocumentSectionResponse(
            success=True,
            content_id=request.content_id,
            section_query=request.section_query,
            chunks=chunks,
            tokens_returned=tokens_returned,
            matched_section=matched_section,
            message=f"Found section starting at chunk {start_chunk_index}"
        )

    except Exception as e:
        logger.error("Failed to read document section: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to read document section"
        )

