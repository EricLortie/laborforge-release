"""
Content Loader - Fetch document data for analysis workflows.

This module provides functions to load content/documents with all necessary context
for summarization and analysis workflows.
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import select

from modules.models import Content, User
from modules.database import SessionLocal, get_async_session_local

logger = logging.getLogger(__name__)


async def fetch_document_for_analysis(
    content_id: int,
    ecosystem_id: int,
    include_uploader: bool = True,
    include_rag_status: bool = True
) -> Dict[str, Any]:
    """
    Load document metadata from database.
    
    This function fetches a Content record and enriches it with:
    - File metadata (size, type, filename)
    - Uploader information
    - RAG processing status
    - Storage provider details
    
    Args:
        content_id: ID of content/document to load
        ecosystem_id: Ecosystem the document belongs to
        include_uploader: Whether to load uploader user details
        include_rag_status: Whether to include RAG processing metadata
    
    Returns:
        Dictionary containing:
        - content_id: ID of document
        - filename: Original filename
        - content_type: MIME type
        - size: File size in bytes
        - size_formatted: Human-readable size
        - uploader_id: User who uploaded
        - uploader_name: Uploader's display name (if include_uploader=True)
        - rag_status: RAG processing status (if include_rag_status=True)
        - uploaded_at: Upload timestamp
        - metadata: Additional file metadata
    
    Raises:
        ValueError: If content not found or belongs to different ecosystem
        SQLAlchemyError: On database errors
    
    Example:
        data = await fetch_document_for_analysis(
            content_id=42,
            ecosystem_id=1,
            include_uploader=True
        )
        # Returns: {
        #   "content_id": 42,
        #   "filename": "technical_spec.pdf",
        #   "size_formatted": "2.3 MB",
        #   ...
        # }
    """
    # Use async session
    async_session_factory = get_async_session_local()
    db = async_session_factory()
    
    try:
        logger.info(
            f"Fetching content {content_id} for analysis (ecosystem={ecosystem_id})"
        )
        
        # Load content with eager loading (async pattern)
        from sqlalchemy.orm import selectinload
        stmt = select(Content).filter(Content.id == content_id).options(
            selectinload(Content.ecosystem),
            selectinload(Content.vector_document)
        )
        
        result = await db.execute(stmt)
        content = result.scalar_one_or_none()
        
        # Validation
        if not content:
            raise ValueError(f"Content {content_id} not found")
        
        if content.ecosystem_id != ecosystem_id:
            raise ValueError(
                f"Content {content_id} belongs to ecosystem "
                f"{content.ecosystem_id}, not {ecosystem_id}"
            )
        
        # Get size from linked EcosystemDocument if available
        doc_size = 0
        content_type = "application/octet-stream"
        chunk_count = 0
        
        if content.vector_document:
            doc_size = content.vector_document.file_size_bytes or 0
            content_type = content.vector_document.mime_type or "application/octet-stream"
            chunk_count = content.vector_document.chunk_count or 0
        
        # Build result dictionary
        result: Dict[str, Any] = {
            "content_id": content.id,
            "filename": content.filename,
            "content_type": content_type,
            "size": doc_size,
            "size_formatted": _format_file_size(doc_size),
            "size_bytes": doc_size,
            "ecosystem_id": content.ecosystem_id,
            "uploader_id": content.agent_id,  # Content model has agent_id, not user_id
            "uploaded_at": content.uploaded_at.isoformat() if content.uploaded_at else None,
            "updated_at": None,  # Content model doesn't have updated_at
        }
        
        # Add uploader details - Content can be uploaded by agents
        if content.agent_id:
            from modules.models import Agent
            agent_result = await db.execute(select(Agent).filter(Agent.id == content.agent_id))
            agent = agent_result.scalar_one_or_none()
            if agent:
                result["uploader_name"] = f"Agent: {agent.name}"
                result["uploader_email"] = None
            else:
                result["uploader_name"] = "Unknown Agent"
                result["uploader_email"] = None
        else:
            result["uploader_name"] = "System"
            result["uploader_email"] = None
        
        # Add RAG status if requested
        if include_rag_status:
            result["rag_status"] = content.vector_processing_status or "not_started"
            result["rag_processed"] = content.vector_processing_status == "completed"
            result["chunk_count"] = chunk_count
            result["embedding_status"] = content.vector_processing_status
        
        # Add additional metadata
        result["storage_provider"] = "local"  # Content model doesn't track provider
        result["storage_path"] = content.path
        result["is_public"] = False  # Content model doesn't have is_public
        
        logger.info(
            f"Successfully loaded content {content_id}: {result['filename']} "
            f"({result['size_formatted']})"
        )
        
        return result
    
    except ValueError:
        # Re-raise validation errors
        raise
    
    except SQLAlchemyError as e:
        logger.error(
            f"Database error fetching content {content_id}: {e}",
            exc_info=True
        )
        raise
    
    except Exception as e:
        logger.error(
            f"Unexpected error fetching content {content_id}: {e}",
            exc_info=True
        )
        raise RuntimeError(f"Failed to fetch content: {str(e)}")
    
    finally:
        await db.close()


def _format_file_size(size_bytes: int) -> str:
    """
    Format file size in human-readable format.
    
    Args:
        size_bytes: File size in bytes
    
    Returns:
        Formatted string (e.g., "2.3 MB", "145 KB")
    """
    if size_bytes == 0:
        return "0 B"
    
    units = ["B", "KB", "MB", "GB", "TB"]
    unit_index = 0
    size = float(size_bytes)
    
    while size >= 1024 and unit_index < len(units) - 1:
        size /= 1024
        unit_index += 1
    
    if unit_index == 0:
        # Bytes - no decimal places
        return f"{int(size)} {units[unit_index]}"
    else:
        # Larger units - 1 decimal place
        return f"{size:.1f} {units[unit_index]}"

