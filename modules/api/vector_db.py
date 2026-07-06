"""
Vector DB API Router
Handles vector database operations and management.
"""

from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Form, Query, Request
from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import or_
from pydantic import BaseModel
import logging
import os
import shutil
from datetime import datetime, timezone



from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.agents import get_current_ecosystem_id
from modules.models import User, Ecosystem, EcosystemVectorProvider, EcosystemVectorCollection, EcosystemDocument, Content as ContentModel
from modules.providers.vector_factory import VectorProviderFactory
from modules.document_processor import DocumentProcessor
from modules.vector_search import VectorSearchService, SearchResponse
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

# Where uploads live on disk
UPLOAD_DIR = os.getenv("CONTENT_DIR", "data/uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

router = APIRouter(prefix="/vector-db", tags=["vector-db"])

# Pydantic models
class VectorProviderConfig(BaseModel):
    provider_name: str
    connection_config: Dict[str, Any]
    embedding_model: str = None  # Optional - will use ecosystem default if not provided
    chunk_size: int = 1000
    chunk_overlap: int = 200
    is_default: bool = False
    is_public: bool = False  # NEW: Allow Ecosystem 1 to share providers

class VectorSearchRequest(BaseModel):
    query: str
    collection_name: Optional[str] = None
    top_k: int = 5
    similarity_threshold: Optional[float] = None  # None = use model-aware default
    filters: Optional[Dict[str, Any]] = None
    agent_id: Optional[int] = None  # Agent to filter collections for

class VectorSearchResponse(BaseModel):
    results: List[Dict[str, Any]]
    total_count: int
    query_time_ms: float

class DocumentUploadResponse(BaseModel):
    success: bool
    message: str
    document_id: Optional[int] = None
    chunk_count: Optional[int] = None

@router.get("/providers")
async def list_available_providers(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """List available vector providers."""
    try:
        from modules.providers.vector_factory import VectorProviderFactory
        providers = VectorProviderFactory.get_available_providers()
        
        return {"providers": providers}
        
    except Exception as e:
        logger.error(f"Error listing available providers: {e}")
        raise HTTPException(status_code=500, detail="Error listing providers")

@router.get("/providers/configured")
async def list_configured_providers(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """List configured providers for ecosystem."""
    try:
        from modules.services.vector_provider_service import VectorProviderService
        vector_service = VectorProviderService(db, ecosystem_id)
        
        providers = vector_service.list_providers()
        
        return {"providers": providers}
        
    except Exception as e:
        logger.error(f"Error listing configured providers: {e}")
        raise HTTPException(status_code=500, detail="Error listing providers")

@router.post("/providers")
async def configure_provider(
    config: VectorProviderConfig,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Configure a vector provider for the ecosystem."""
    try:
        # 1. Validate that ecosystem has default embedding model configured
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Check for embedding model via cascading config (model_config.embedding preferred).
        try:
            from modules.cascading_config import CascadingConfigManager

            cfg_mgr = CascadingConfigManager(db)
            has_embedding_model = bool(cfg_mgr.get_vector_setting(ecosystem_id, "default_embedding_model", None))
        except Exception:
            has_embedding_model = False

        if not has_embedding_model:
            raise HTTPException(
                status_code=400, 
                detail=f"Ecosystem {ecosystem_id} must have a default embedding model configured before setting up vector providers. Please configure it in Settings → Model Configuration → Embedding."
            )
        
        # 2. Validate provider-specific connection requirements
        if not config.connection_config:
            raise HTTPException(
                status_code=400,
                detail="Provider connection configuration is required"
            )
        
        # Provider-specific validation
        if config.provider_name == "chroma":
            if "persist_directory" not in config.connection_config:
                raise HTTPException(
                    status_code=400,
                    detail="ChromaDB requires 'persist_directory' in connection_config"
                )
        elif config.provider_name == "qdrant":
            if "host" not in config.connection_config or "port" not in config.connection_config:
                raise HTTPException(
                    status_code=400,
                    detail="Qdrant requires 'host' and 'port' in connection_config"
                )
        elif config.provider_name == "pgvector":
            required_fields = ["host", "port", "database", "user", "password"]
            missing_fields = [field for field in required_fields if field not in config.connection_config]
            if missing_fields:
                raise HTTPException(
                    status_code=400,
                    detail=f"PGVector requires {', '.join(missing_fields)} in connection_config"
                )
        
        # 3. Check if provider already exists
        existing = db.query(EcosystemVectorProvider).filter(
            EcosystemVectorProvider.ecosystem_id == ecosystem_id,
            EcosystemVectorProvider.provider_name == config.provider_name
        ).first()
        
        if existing:
            # Update existing provider
            existing.connection_config = config.connection_config
            existing.embedding_model = config.embedding_model
            existing.chunk_size = config.chunk_size
            existing.chunk_overlap = config.chunk_overlap
            
            # Handle default status changes
            if config.is_default and not existing.is_default:
                # Use centralized service to set as default
                from modules.services.vector_provider_service import VectorProviderService
                vector_service = VectorProviderService(db, ecosystem_id)
                vector_service.set_default_provider(existing.id)
            elif not config.is_default and existing.is_default:
                # Remove default status
                existing.is_default = False
            
            # Handle public status changes (only for Ecosystem 1)
            if ecosystem_id == ADMIN_ECOSYSTEM_ID:
                existing.is_public = config.is_public
        else:
            # Create new provider
            provider = EcosystemVectorProvider(
                ecosystem_id=ecosystem_id,
                provider_name=config.provider_name,
                connection_config=config.connection_config,
                embedding_model=config.embedding_model,
                chunk_size=config.chunk_size,
                chunk_overlap=config.chunk_overlap,
                is_default=config.is_default,
                is_public=config.is_public if ecosystem_id == ADMIN_ECOSYSTEM_ID else False  # Only Ecosystem 1 can be public
            )
            db.add(provider)
            
            # If this is the first provider or explicitly set as default, make it default
            if config.is_default:
                from modules.services.vector_provider_service import VectorProviderService
                vector_service = VectorProviderService(db, ecosystem_id)
                # We need to get the ID after adding, so we'll handle this after commit
                db.flush()  # Get the ID without committing
                vector_service.set_default_provider(provider.id)
        
        db.commit()
        return {"success": True, "message": "Provider configured successfully"}
        
    except Exception as e:
        logger.error(f"Error configuring provider: {e}")
        db.rollback()
        raise HTTPException(status_code=500, detail="Error configuring provider")


@router.put("/providers/{provider_id}/set-default")
async def set_provider_as_default(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Set a provider as the default for the ecosystem."""
    try:
        # Use centralized service for setting default provider
        from modules.services.vector_provider_service import VectorProviderService
        vector_service = VectorProviderService(db, ecosystem_id)
        
        success = vector_service.set_default_provider(provider_id)
        
        if success:
            return {"success": True, "message": f"Provider set as default"}
        else:
            raise HTTPException(status_code=400, detail="Failed to set provider as default")
            
    except Exception as e:
        logger.error(f"Error setting default provider: {e}")
        raise HTTPException(status_code=500, detail="Error setting default provider")


@router.put("/providers/{provider_id}/toggle-active")
async def toggle_provider_active(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Toggle the active status of a provider."""
    try:
        provider = db.query(EcosystemVectorProvider).filter(
            EcosystemVectorProvider.id == provider_id,
            EcosystemVectorProvider.ecosystem_id == ecosystem_id
        ).first()
        
        if not provider:
            raise HTTPException(status_code=404, detail="Provider not found")
        
        # Toggle active status
        provider.is_active = not provider.is_active
        
        # If deactivating the default provider, we need to handle this
        if not provider.is_active and provider.is_default:
            # Find another active provider to make default
            other_provider = db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.ecosystem_id == ecosystem_id,
                EcosystemVectorProvider.id != provider_id,
                EcosystemVectorProvider.is_active == True
            ).first()
            
            if other_provider:
                other_provider.is_default = True
            else:
                # No other active providers, remove default flag
                provider.is_default = False
        
        db.commit()
        
        status = "activated" if provider.is_active else "deactivated"
        return {"success": True, "message": f"{provider.provider_name} {status}"}
        
    except Exception as e:
        logger.error(f"Error toggling provider active status: {e}")
        raise HTTPException(status_code=500, detail="Error toggling provider")


@router.put("/providers/{provider_id}/toggle-public")
async def toggle_provider_public(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Toggle the public status of a provider (only for admin ecosystem)."""
    try:
        if ecosystem_id != ADMIN_ECOSYSTEM_ID:
            raise HTTPException(
                status_code=403, 
                detail="Only Ecosystem 1 can manage public provider status"
            )
        
        provider = db.query(EcosystemVectorProvider).filter(
            EcosystemVectorProvider.id == provider_id,
            EcosystemVectorProvider.is_active == True
        ).first()
        
        if not provider:
            raise HTTPException(status_code=404, detail="Provider not found")
        
        provider.is_public = not provider.is_public
        db.commit()
        
        status = "public" if provider.is_public else "private"
        return {"success": True, "message": f"Provider set as {status}"}
        
    except Exception as e:
        logger.error(f"Error toggling provider public status: {e}")
        raise HTTPException(status_code=500, detail="Error toggling provider")


@router.put("/providers/{provider_id}")
async def update_provider_config(
    provider_id: int,
    config: VectorProviderConfig,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Update provider configuration."""
    try:
        provider = db.query(EcosystemVectorProvider).filter(
            EcosystemVectorProvider.id == provider_id,
            EcosystemVectorProvider.ecosystem_id == ecosystem_id
        ).first()
        
        if not provider:
            raise HTTPException(status_code=404, detail="Provider not found")
        
        # Update provider configuration
        provider.connection_config = config.connection_config
        provider.embedding_model = config.embedding_model
        provider.chunk_size = config.chunk_size
        provider.chunk_overlap = config.chunk_overlap
        
        # Handle default status changes
        if config.is_default and not provider.is_default:
            # Use centralized service to set as default
            from modules.services.vector_provider_service import VectorProviderService
            vector_service = VectorProviderService(db, ecosystem_id)
            vector_service.set_default_provider(provider_id)
        elif not config.is_default and provider.is_default:
            # Remove default status
            provider.is_default = False
        
        db.commit()
        
        return {"success": True, "message": "Provider configuration updated successfully"}
        
    except Exception as e:
        logger.error(f"Error updating provider configuration: {e}")
        raise HTTPException(status_code=500, detail="Error updating provider")


@router.delete("/providers/{provider_id}")
async def delete_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Delete a vector provider."""
    try:
        provider = db.query(EcosystemVectorProvider).filter(
            EcosystemVectorProvider.id == provider_id,
            EcosystemVectorProvider.ecosystem_id == ecosystem_id
        ).first()
        
        if not provider:
            raise HTTPException(status_code=404, detail="Provider not found")
        
        # Check if this is the default provider
        if provider.is_default:
            # Find another active provider to make default
            other_provider = db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.ecosystem_id == ecosystem_id,
                EcosystemVectorProvider.id != provider_id,
                EcosystemVectorProvider.is_active == True
            ).first()
            
            if other_provider:
                # Use centralized service to set as default
                from modules.services.vector_provider_service import VectorProviderService
                vector_service = VectorProviderService(db, ecosystem_id)
                vector_service.set_default_provider(other_provider.id)
            else:
                # No other providers, this will be the last one
                logger.warning(f"Deleting the last vector provider for ecosystem {ecosystem_id}")
        
        # Delete the provider
        db.delete(provider)
        db.commit()
        
        return {"success": True, "message": f"{provider.provider_name} deleted successfully"}
        
    except Exception as e:
        logger.error(f"Error deleting provider: {e}")
        db.rollback()
        raise HTTPException(status_code=500, detail="Error deleting provider")

@router.get("/collections")
async def list_collections(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """List vector collections for ecosystem."""
    collections = db.query(EcosystemVectorCollection).filter(
        EcosystemVectorCollection.ecosystem_id == ecosystem_id
    ).all()
    
    return {
        "collections": [
            {
                "id": c.id,
                "name": c.collection_name,
                "description": c.description,
                "document_count": c.document_count,
                "total_tokens": c.total_tokens,
                "storage_size_bytes": c.storage_size_bytes,
                # NEW FIELDS for dynamic collection management
                "embedding_dimension": c.embedding_dimension,
                "auto_created": c.auto_created,
                "created_for_model": c.created_for_model,
                "created_for_provider": c.created_for_provider,
                "collection_metadata": c.collection_metadata
            }
            for c in collections
        ]
    }

@router.post("/collections/{collection_id}/refresh-statistics")
async def refresh_collection_statistics(
    collection_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Refresh collection statistics based on actual data."""
    try:
        from modules.services.content_vector_service import ContentVectorService
        
        # Create service instance
        service = ContentVectorService(db, ecosystem_id)
        
        # Update collection statistics
        service._update_collection_statistics(collection_id)
        
        return {"success": True, "message": "Collection statistics refreshed successfully"}
        
    except Exception as e:
        logger.error(f"Error refreshing collection statistics: {e}")
        raise HTTPException(status_code=500, detail="Error refreshing collection statistics")

# Manual collection creation removed - collections are now auto-created based on embedding models

@router.get("/documents")
async def list_documents(
    collection_name: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    limit: int = Query(50),
    offset: int = Query(0),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """List documents in ecosystem."""
    logger.info(f"List documents called with: collection_name={collection_name}, status={status}, limit={limit}, offset={offset}")
    
    query = db.query(EcosystemDocument).filter(
        EcosystemDocument.ecosystem_id == ecosystem_id
    )
    
    if collection_name:
        query = query.join(EcosystemVectorCollection).filter(
            EcosystemVectorCollection.collection_name == collection_name
        )
        logger.info(f"Filtered by collection: {collection_name}")
    
    if status and status != 'all':
        # Define valid statuses for each field to prevent invalid queries
        valid_processing_statuses = ['pending', 'processing', 'completed', 'failed']
        valid_vector_statuses = ['pending', 'queued', 'processing', 'completed', 'failed']
        valid_file_statuses = ['uploaded', 'extracted', 'vector_processed', 'failed']
        
        # Check if the status is valid for any of the fields
        if status not in valid_processing_statuses + valid_vector_statuses + valid_file_statuses:
            logger.warning(f"Invalid status '{status}' provided, ignoring status filter")
        else:
            # Filter by status - check both processing_status and vector_processing_status
            query = query.filter(
                or_(
                    EcosystemDocument.processing_status == status,
                    EcosystemDocument.vector_processing_status == status
                )
            )
            logger.info(f"Filtered by status: {status}")
    
    documents = query.order_by(EcosystemDocument.uploaded_at.desc()).offset(offset).limit(limit).all()
    logger.info(f"Found {len(documents)} documents after filtering")
    
    # Log actual status values found for debugging
    if documents:
        processing_statuses = set()
        vector_statuses = set()
        for doc in documents:
            if doc.processing_status:
                processing_statuses.add(doc.processing_status)
            if doc.vector_processing_status:
                vector_statuses.add(doc.vector_processing_status)
        logger.info(f"Actual processing_status values found: {list(processing_statuses)}")
        logger.info(f"Actual vector_processing_status values found: {list(vector_statuses)}")
    
    # Get summaries for all documents (if they exist)
    from modules.models import Summary
    summaries = {}
    if documents:
        document_ids = [d.id for d in documents]
        summary_query = db.query(Summary).filter(
            Summary.ecosystem_id == ecosystem_id,
            Summary.subject_type == "document",
            Summary.subject_id.in_(document_ids)
        ).all()
        summaries = {s.subject_id: s for s in summary_query}
        logger.info(f"Found {len(summaries)} summaries for {len(document_ids)} documents")
    
    return {
        "documents": [
            {
                "id": d.id,
                "filename": d.filename,
                "title": d.title,
                "author": d.author,
                "file_size_bytes": d.file_size_bytes,
                "processing_status": d.processing_status,
                "chunk_count": d.chunk_count,
                "total_tokens": d.total_tokens,
                "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
                "processed_at": d.processed_at.isoformat() if d.processed_at else None,
                "rag_metadata": getattr(d, 'rag_metadata', None),
                # Include collection information
                "collection_name": d.collection.collection_name if d.collection else None,
                "collection_id": d.collection_id,
                "embedding_model_used": d.embedding_model_used,
                "embedding_dimension": d.collection.embedding_dimension if d.collection else None,
                # Include agent information from collection
                "agent_id": d.collection.agent_id if d.collection else None,
                "is_agent_specific": d.collection.is_agent_specific if d.collection else False,
                # SUMMARY DATA (if exists) - provides human-readable context
                "summary": {
                    "id": summaries[d.id].id,
                    "title": summaries[d.id].title,
                    "summary": summaries[d.id].summary,
                    "key_points": summaries[d.id].key_points,
                    "category": summaries[d.id].category,
                    "tags": summaries[d.id].tags,
                    "sentiment": summaries[d.id].sentiment,
                    "status": summaries[d.id].status,
                    "confidence": summaries[d.id].confidence,
                    "updated_at": summaries[d.id].updated_at.isoformat() if summaries[d.id].updated_at else None
                } if d.id in summaries else None
            }
            for d in documents
        ],
        "total_count": query.count()
    }

@router.post("/documents/upload")
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    collection_name: str = Form("default"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Upload and process a document for vector storage."""
    
    logger.info(f"=== VECTOR DB UPLOAD START ===")
    logger.info(f"File: {file.filename}, Size: {file.size}, Collection: {collection_name}")
    logger.info(f"User: {user.id} (superuser: {user.is_superuser}), Ecosystem: {ecosystem_id}")
    
    # Do not log raw headers to avoid leaking tokens/cookies.
    logger.info(
        "Upload request metadata: content_type=%s origin=%s user_agent=%s",
        request.headers.get("content-type"),
        request.headers.get("origin"),
        request.headers.get("user-agent"),
    )
    
    try:
        # Validate file
        if not file.filename:
            raise HTTPException(status_code=400, detail="No file provided")
        
        # Check file size (max 50MB)
        if file.size and file.size > 50 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="File too large (max 50MB)")
        
        # Validate ecosystem access - user must be member, superuser, or agent of ecosystem
        from modules.models import UserEcosystemMembership, Agent
        from modules.api.agents import require_ecosystem_membership
        
        # Check if user is superuser - they can access any ecosystem
        if user.is_superuser:
            logger.info(f"Superuser {user.id} accessing ecosystem {ecosystem_id}")
        else:
            # Check if user is a member of this ecosystem
            try:
                require_ecosystem_membership(user, ecosystem_id)
                logger.info(f"User {user.id} validated as member of ecosystem {ecosystem_id}")
            except HTTPException:
                # If not a direct member, check if user is an agent of this ecosystem
                agent = db.query(Agent).filter(
                    Agent.user_id == user.id,
                    Agent.ecosystem_id == ecosystem_id
                ).first()
                
                if not agent:
                    logger.error(f"User {user.id} not authorized for ecosystem {ecosystem_id}")
                    raise HTTPException(
                        status_code=403, 
                        detail="Access denied. You must be a member of this ecosystem, an agent of this ecosystem, or a superuser."
                    )
                logger.info(f"User {user.id} validated as agent of ecosystem {ecosystem_id}")
        
        # Use the content upload flow instead of direct processing
        # This ensures the card appears immediately and processing happens in background
        timestamp = datetime.now(timezone.utc).isoformat()
        safe_timestamp = timestamp.replace(":", "-")
        safe_name = f"{safe_timestamp}_{file.filename}"
        dest_path = os.path.join(UPLOAD_DIR, safe_name)
        
        logger.info(f"Saving file to: {dest_path}")
        with open(dest_path, "wb") as out_f:
            shutil.copyfileobj(file.file, out_f)
        
        logger.info(f"File saved successfully, creating content record")
        content = ContentModel(
            agent_id=None,  # No specific agent for ecosystem-level uploads
            ecosystem_id=ecosystem_id,
            filename=file.filename,
            path=dest_path,
            uploaded_at=timestamp,
            # Set initial vector processing status
            vector_processing_status="pending"
        )
        
        db.add(content)
        db.commit()
        db.refresh(content)
        logger.info(f"Content record created with ID: {content.id}")

        # Emit timeline event for document upload (mapped to the created Content record)
        try:
            from modules.timeline.event_aggregator import emit_timeline_event
            emit_timeline_event(
                event_type="document_uploaded",
                ecosystem_id=ecosystem_id,
                agent_id=None,
                title=f"Document uploaded: {content.filename}",
                summary="Upload stored; vector processing queued",
                source_type="content",
                source_id=content.id,
                metadata={
                    "content_id": content.id,
                    "filename": content.filename,
                    "vector_processing_status": getattr(content, "vector_processing_status", None),
                },
                status="completed",
                include_snapshot=False,
                db=db,
            )
            emit_timeline_event(
                event_type="content_uploaded",
                ecosystem_id=ecosystem_id,
                agent_id=None,
                title=f"Content uploaded: {content.filename}",
                summary="Upload stored; pending vector processing",
                source_type="content",
                source_id=content.id,
                metadata={
                    "content_id": content.id,
                    "filename": content.filename,
                    "vector_processing_status": getattr(content, "vector_processing_status", None),
                },
                status="completed",
                include_snapshot=False,
                db=db,
            )
        except Exception as e:
            logger.debug("Could not emit timeline event for document upload: %s", e)
        
        # Create background RAG task for vector processing
        try:
            logger.info(f"Creating RAG task for content {content.id}")
            from modules.services.rag_task_service import RAGTaskService
            
            rag_service = RAGTaskService(db, ecosystem_id)
            task = rag_service.create_document_processing_task(
                content_id=content.id,
                created_by_user_id=user.id,
                created_by_agent_id=None,  # No specific agent for ecosystem-level uploads
                priority="normal"
            )
            
            logger.info(f"RAG task created successfully: {task.task_id}")
            
            # Update content with task reference and status
            content.vector_processing_status = "queued"
            content.vector_processing_error = None
            db.commit()
            
            # Return success response - card will appear immediately
            return DocumentUploadResponse(
                success=True,
                message="Document uploaded successfully. Vector processing has been queued. Card will update as processing progresses.",
                document_id=content.id,
                chunk_count=None  # Will be populated after processing
            )
            
        except ValueError as e:
            # Check if this is a "not eligible" error (expected, not a failure)
            error_msg = str(e)
            if "not eligible for RAG processing" in error_msg:
                logger.info(f"=== VECTOR DB UPLOAD RAG SKIPPED ===")
                logger.info(f"Content {content.id} is not eligible for RAG processing: {error_msg}")
                # Content status should already be set to "not_eligible" by the service
                return DocumentUploadResponse(
                    success=True,
                    message=f"Document uploaded successfully. RAG processing skipped: {error_msg}",
                    document_id=content.id,
                    chunk_count=None
                )
            else:
                # Other ValueError (e.g., missing embedding model) - treat as error
                logger.error(f"=== VECTOR DB UPLOAD RAG TASK FAILED ===")
                logger.error(f"Failed to create RAG task for content {content.id}: {e}")
                content.vector_processing_status = "failed"
                content.vector_processing_error = str(e)
                db.commit()
                return DocumentUploadResponse(
                    success=True,
                    message="Document uploaded successfully, but vector processing task creation failed.",
                    document_id=content.id,
                    chunk_count=None
                )
        except Exception as e:
            # Log error but don't fail the upload
            logger.error(f"=== VECTOR DB UPLOAD RAG TASK FAILED ===")
            logger.error(f"Failed to create RAG task for content {content.id}: {e}")
            logger.error(f"Exception type: {type(e).__name__}")
            logger.error(f"Exception details: {str(e)}")
            
            content.vector_processing_status = "failed"
            content.vector_processing_error = str(e)
            db.commit()
            
            # Still return success for the upload, but with error status
            return DocumentUploadResponse(
                success=True,
                message="Document uploaded successfully, but vector processing task creation failed.",
                document_id=content.id,
                chunk_count=None
            )
                
    except Exception as e:
        logger.error("Document upload failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Upload failed due to an internal error")

@router.post("/search")
async def search_documents(
    request: VectorSearchRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Search documents using vector similarity."""
    
    try:
        search_service = VectorSearchService(db, ecosystem_id)
        
        response = search_service.search(
            query=request.query,
            collection_name=request.collection_name,
            top_k=request.top_k,
            similarity_threshold=request.similarity_threshold,
            filters=request.filters,
            agent_id=request.agent_id
        )
        
        return {
            "query": response.query,
            "results": [
                {
                    "document_id": result.document_id,
                    "chunk_id": result.chunk_id,
                    "content": result.content,
                    "similarity_score": result.similarity_score,
                    "metadata": result.metadata,
                    "source_document": result.source_document
                }
                for result in response.results
            ],
            "total_results": response.total_results,
            "search_time_ms": response.search_time_ms,
            "collection_name": response.collection_name,
            "filters_applied": response.filters_applied
        }
        
    except Exception as e:
        logger.error(f"Search failed: {e}")
        raise HTTPException(status_code=500, detail="Search failed")

@router.get("/search/guidance")
async def get_search_guidance(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """
    Get search guidance including similarity thresholds and collection info.
    Helps users understand how to interpret similarity scores.
    """
    try:
        from modules.services.vector_provider_service import VectorProviderService
        vector_service = VectorProviderService(db, ecosystem_id)
        
        # Get active provider info
        provider = vector_service.get_active_provider()
        
        # Get collections count
        collections = db.query(EcosystemVectorCollection).filter(
            EcosystemVectorCollection.ecosystem_id == ecosystem_id
        ).all()
        
        # Get most recent collection as "primary"
        primary_collection = db.query(EcosystemVectorCollection).filter(
            EcosystemVectorCollection.ecosystem_id == ecosystem_id
        ).order_by(EcosystemVectorCollection.created_at.desc()).first()
        
        # Return guidance with similarity score interpretation
        return {
            "excellent": 0.9,  # 90%+ similarity
            "good": 0.75,      # 75-90% similarity
            "fair": 0.6,       # 60-75% similarity
            "poor": 0.5,       # 50-60% similarity
            "description": "Similarity scores above 0.9 indicate very high relevance. Scores between 0.75-0.9 are good matches. Below 0.6 may not be relevant.",
            "collections_searched": len(collections),
            "primary_collection": primary_collection.collection_name if primary_collection else "N/A",
            "distance_metric": primary_collection.distance_metric if primary_collection else "cosine",
            "provider": provider.provider_name if provider else "N/A"
        }
        
    except Exception as e:
        logger.error(f"Failed to get search guidance: {e}")
        raise HTTPException(status_code=500, detail="Failed to get search guidance")

@router.post("/search/multi-collection")
async def search_multiple_collections(
    request: VectorSearchRequest,
    collection_names: Optional[List[str]] = Query(None),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Search across multiple collections."""
    
    try:
        search_service = VectorSearchService(db, ecosystem_id)
        
        responses = search_service.search_across_collections(
            query=request.query,
            collection_names=collection_names,
            top_k=request.top_k,
            similarity_threshold=request.similarity_threshold,
            filters=request.filters,
            agent_id=request.agent_id
        )
        
        return {
            "query": request.query,
            "results": [
                {
                    "collection_name": response.collection_name,
                    "results": [
                        {
                            "document_id": result.document_id,
                            "chunk_id": result.chunk_id,
                            "content": result.content,
                            "similarity_score": result.similarity_score,
                            "metadata": result.metadata,
                            "source_document": result.source_document
                        }
                        for result in response.results
                    ],
                    "total_results": response.total_results,
                    "search_time_ms": response.search_time_ms
                }
                for response in responses
            ]
        }
        
    except Exception as e:
        logger.error(f"Multi-collection search failed: {e}")
        raise HTTPException(status_code=500, detail="Search failed")

@router.get("/documents/{document_id}/similar")
async def get_similar_documents(
    document_id: int,
    top_k: int = Query(5),
    similarity_threshold: Optional[float] = Query(None, description="Minimum similarity score. If not provided, uses model-aware default."),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Find documents similar to a given document."""
    
    try:
        search_service = VectorSearchService(db, ecosystem_id)
        
        results = search_service.get_similar_documents(
            document_id=document_id,
            top_k=top_k,
            similarity_threshold=similarity_threshold
        )
        
        return {
            "document_id": document_id,
            "similar_documents": [
                {
                    "document_id": result.document_id,
                    "chunk_id": result.chunk_id,
                    "content": result.content,
                    "similarity_score": result.similarity_score,
                    "metadata": result.metadata,
                    "source_document": result.source_document
                }
                for result in results
            ],
            "total_results": len(results)
        }
        
    except Exception as e:
        logger.error(f"Similar documents search failed: {e}")
        raise HTTPException(status_code=500, detail="Search failed")

@router.get("/collections/{collection_name}/stats")
async def get_collection_stats(
    collection_name: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get detailed statistics for a collection."""
    
    try:
        search_service = VectorSearchService(db, ecosystem_id)
        
        stats = search_service.get_collection_stats(collection_name)
        
        if not stats:
            raise HTTPException(status_code=404, detail="Collection not found")
        
        return stats
        
    except Exception as e:
        logger.error(f"Collection stats failed: {e}")
        raise HTTPException(status_code=500, detail="Stats failed")

@router.delete("/documents/{document_id}")
async def delete_document(
    document_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Delete document and its chunks from vector index."""
    
    try:
        search_service = VectorSearchService(db, ecosystem_id)
        
        success = search_service.delete_document_from_index(document_id)
        
        if success:
            return {"success": True, "message": "Document deleted successfully"}
        else:
            raise HTTPException(status_code=404, detail="Document not found or deletion failed")
            
    except Exception as e:
        logger.error(f"Document deletion failed: {e}")
        raise HTTPException(status_code=500, detail="Deletion failed")

@router.delete("/documents/{document_id}/complete")
async def delete_document_and_content(
    document_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Delete both vector document AND original content file."""
    
    try:
        search_service = VectorSearchService(db, ecosystem_id)
        
        success = search_service.delete_document_and_content(document_id)
        
        if success:
            return {"success": True, "message": "Document and original content completely deleted."}
        else:
            raise HTTPException(status_code=500, detail="Document not found or deletion failed")
            
    except Exception as e:
        logger.error(f"Complete document deletion failed: {e}")
        raise HTTPException(status_code=500, detail="Deletion failed: {str(e)}")

@router.post("/documents/{document_id}/reprocess")
async def reprocess_document(
    document_id: int,
    collection_name: str = Form("default"),
    chunk_size: int = Form(1000),
    chunk_overlap: int = Form(200),
    agent_id: Optional[int] = Form(None),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Re-process a vector document with new settings."""
    
    try:
        # Get the vector document
        document = db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id,
            EcosystemDocument.ecosystem_id == ecosystem_id
        ).first()
        
        if not document:
            raise HTTPException(status_code=404, detail="Document not found")
        
        # Find the associated Content record
        from modules.models import Content
        content = db.query(Content).filter(
            Content.vector_document_id == document_id,
            Content.ecosystem_id == ecosystem_id
        ).first()
        
        if not content:
            raise HTTPException(
                status_code=404, 
                detail="Associated content record not found. Cannot re-process."
            )
        
        # Check if content is already being processed
        if content.vector_processing_status in ['queued', 'processing']:
            raise HTTPException(
                status_code=400, 
                detail="Content is already being processed for vector search"
            )
        
        # IMPORTANT: Delete the OLD vector document first to prevent duplicates
        # This ensures we're replacing the existing vectorization, not creating a new one
        logger.info(f"Deleting old vector document {document_id} before re-processing")
        from modules.vector_search import VectorSearchService
        search_service = VectorSearchService(db, ecosystem_id)
        
        # Delete the old vector document (this will also clean up chunks and vector DB)
        if not search_service.delete_document_from_index(document_id):
            logger.warning(f"Failed to delete old vector document {document_id}, but continuing with re-processing")
        
        # Update content status to indicate reprocessing is starting
        content.vector_processing_status = "pending"
        content.vector_processing_error = None
        # Clear the old vector document reference
        content.vector_document_id = None
        content.vector_collection_id = None
        content.vector_processed_at = None
        db.commit()
        
        # Create background RAG task for vector processing
        try:
            from modules.services.rag_task_service import RAGTaskService
            
            rag_service = RAGTaskService(db, ecosystem_id)
            task = rag_service.create_document_processing_task(
                content_id=content.id,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                created_by_user_id=user.id,
                created_by_agent_id=agent_id,
                priority="normal"
            )
            
            # Update content with task reference and status
            content.vector_processing_status = "queued"
            content.vector_processing_error = None
            db.commit()
            
            # Return success with task information
            return {
                "success": True,
                "message": "Document re-processing has been queued as a background task",
                "rag_task_id": task.task_id,
                "vector_processing_status": "queued",
                "collection_name": collection_name,
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
                "agent_id": agent_id
            }
            
        except Exception as e:
            # If task creation fails, update content status
            content.vector_processing_status = "failed"
            content.vector_processing_error = str(e)
            db.commit()
            
            logger.error(f"Failed to create RAG task for document {document_id}: {e}")
            raise HTTPException(
                status_code=500,
                detail="Failed to queue re-processing task"
            )
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Document re-processing error for document {document_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Document re-processing error"
        )

@router.get("/documents/{document_id}/chunks")
async def get_document_chunks(
    document_id: int,
    limit: int = Query(50),
    offset: int = Query(0),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get chunks for a specific document."""
    
    try:
        from modules.models import EcosystemDocumentChunk
        
        # Verify document belongs to ecosystem
        document = db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id,
            EcosystemDocument.ecosystem_id == ecosystem_id
        ).first()
        
        if not document:
            raise HTTPException(status_code=404, detail="Document not found")
        
        # Get chunks
        chunks = db.query(EcosystemDocumentChunk).filter(
            EcosystemDocumentChunk.document_id == document_id
        ).offset(offset).limit(limit).all()
        
        return {
            "document_id": document_id,
            "chunks": [
                {
                    "id": chunk.id,
                    "chunk_index": chunk.chunk_index,
                    "content": chunk.content,
                    "content_hash": chunk.content_hash,
                    "vector_id": chunk.vector_id,
                    "embedding_dimension": chunk.embedding_dimension,
                    "start_token": chunk.start_token,
                    "end_token": chunk.end_token,
                    "chunk_type": chunk.chunk_type,
                    "tokens_used": chunk.tokens_used,
                    "embedding_cost": float(chunk.embedding_cost) if chunk.embedding_cost else 0.0,
                    "created_at": chunk.created_at.isoformat() if chunk.created_at else None
                }
                for chunk in chunks
            ],
            "total_count": db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document_id
            ).count()
        }
        
    except Exception as e:
        logger.error(f"Get document chunks failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to get chunks")

@router.get("/processing/status")
async def get_processing_status(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get document processing status for ecosystem."""
    
    try:
        # Get documents by processing status
        pending_docs = db.query(EcosystemDocument).filter(
            EcosystemDocument.ecosystem_id == ecosystem_id,
            EcosystemDocument.processing_status == "pending"
        ).count()
        
        processing_docs = db.query(EcosystemDocument).filter(
            EcosystemDocument.ecosystem_id == ecosystem_id,
            EcosystemDocument.processing_status == "processing"
        ).count()
        
        completed_docs = db.query(EcosystemDocument).filter(
            EcosystemDocument.ecosystem_id == ecosystem_id,
            EcosystemDocument.processing_status == "completed"
        ).count()
        
        failed_docs = db.query(EcosystemDocument).filter(
            EcosystemDocument.ecosystem_id == ecosystem_id,
            EcosystemDocument.processing_status == "failed"
        ).count()
        
        return {
            "pending": pending_docs,
            "processing": processing_docs,
            "completed": completed_docs,
            "failed": failed_docs,
            "total": pending_docs + processing_docs + completed_docs + failed_docs
        }
        
    except Exception as e:
        logger.error(f"Processing status failed: {e}")
        raise HTTPException(status_code=500, detail="Status failed")

@router.get("/health")
async def health_check(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Check health of vector DB providers."""
    
    # Only check implemented providers - others are not yet available
    IMPLEMENTED_PROVIDERS = {"chroma", "qdrant"}
    
    providers = db.query(EcosystemVectorProvider).filter(
        EcosystemVectorProvider.ecosystem_id == ecosystem_id,
        EcosystemVectorProvider.is_active == True,
        EcosystemVectorProvider.provider_name.in_(IMPLEMENTED_PROVIDERS)
    ).all()
    
    health_status = {}
    for provider in providers:
        try:
            vector_provider = VectorProviderFactory.get_provider(
                provider.provider_name,
                ecosystem_id,
                provider.connection_config
            )
            
            health = vector_provider.health_check()
            health_status[provider.provider_name] = health
            
        except Exception as e:
            health_status[provider.provider_name] = {
                "status": "error",
                "error": str(e)
            }
    
    return {"providers": health_status}

@router.get("/analytics")
async def get_analytics(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get vector DB analytics for ecosystem."""
    from modules.models import VectorDBAnalytics
    from datetime import datetime, timedelta
    
    # Get analytics for last 30 days
    start_date = datetime.now().date() - timedelta(days=30)
    
    analytics = db.query(VectorDBAnalytics).filter(
        VectorDBAnalytics.ecosystem_id == ecosystem_id,
        VectorDBAnalytics.date >= start_date
    ).all()
    
    total_queries = sum(a.query_count for a in analytics)
    total_documents = db.query(EcosystemDocument).filter(
        EcosystemDocument.ecosystem_id == ecosystem_id
    ).count()
    
    total_tokens = sum(a.total_tokens_processed for a in analytics)
    total_cost = sum(a.embedding_cost + a.query_cost for a in analytics)
    
    avg_response_time = sum(a.avg_response_time_ms for a in analytics) / len(analytics) if analytics else 0
    
    return {
        "total_queries": total_queries,
        "total_documents": total_documents,
        "total_tokens": total_tokens,
        "total_cost": total_cost,
        "avg_response_time_ms": avg_response_time,
        "daily_stats": [
            {
                "date": a.date.isoformat(),
                "queries": a.query_count,
                "tokens": a.total_tokens_processed,
                "cost": a.embedding_cost + a.query_cost
            }
            for a in analytics
        ]
    } 