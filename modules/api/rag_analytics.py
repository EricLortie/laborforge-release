"""
RAG Analytics API Endpoints

Provides analytics and statistics for RAG system including vector databases,
documents, embeddings, and query performance.

Uses RagDataService for consistent, multi-database-aware data access.

New in v0.32.4
"""

import logging
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import User, Ecosystem
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership
from modules.services.rag_data_service import RagDataService
from modules.log_handlers_utils import get_logger
from modules.error_handler import create_safe_500_error

logger = get_logger("api.rag_analytics")
router = APIRouter(prefix="/api/rag", tags=["rag-analytics"])


@router.get("/stats")
async def get_rag_stats(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID. If not provided, returns platform-wide stats."),
    time_range: str = Query("7d", pattern="^(1d|7d|30d|90d)$"),
    include_collections: bool = Query(True, description="Include vector collection details"),
    include_documents: bool = Query(True, description="Include document leaderboard"),
    include_audit: bool = Query(False, description="Include audit log summary"),
    collection_limit: int = Query(20, ge=1, le=100, description="Max collections to return"),
    document_limit: int = Query(10, ge=1, le=50, description="Max documents to return"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get comprehensive RAG system statistics.
    
    **New in v0.32.4**: Unified endpoint for all RAG analytics.
    
    Returns:
    - Vector provider overview (provider counts, collection counts, vector counts)
    - Document statistics (counts, sizes, processing status, chunking strategies)
    - Vector analytics (query counts, latency, costs)
    - Embedding model configuration
    - Optional: Collection details (dimensions, distance metrics)
    - Optional: Document leaderboard (top documents by chunks/size)
    - Optional: Audit log summary (operation counts)
    
    **Multi-Database Aware**: Automatically routes to correct database.
    **Supports**: Platform-wide (superuser) and ecosystem-specific queries.
    
    **Performance**: Uses optimized queries for large document collections.
    """
    try:
        # Check ecosystem access if specified
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership(db, current_user, ecosystem_id)
        
        # Create service
        service = RagDataService(db, ecosystem_id=ecosystem_id)
        
        # Get comprehensive stats
        stats = service.get_all_stats(
            time_range=time_range,
            include_collections=include_collections,
            include_documents=include_documents,
            include_audit=include_audit,
            collection_limit=collection_limit,
            document_limit=document_limit
        )
        
        return {
            "success": True,
            "data": stats,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting RAG stats", logger)


@router.get("/collections")
async def get_vector_collections(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get detailed information about vector collections.
    
    Returns collections ordered by vector count with metadata.
    
    **New in v0.32.4**
    """
    try:
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership(db, current_user, ecosystem_id)
        
        service = RagDataService(db, ecosystem_id=ecosystem_id)
        collections = service.get_collection_details(limit)
        
        return {
            "success": True,
            "data": collections,
            "total": len(collections),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting vector collections", logger)


@router.get("/documents")
async def get_documents_leaderboard(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    order_by: str = Query("chunks", pattern="^(chunks|size|recent)$", description="Sort order"),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get top documents by various metrics.
    
    **New in v0.32.4**
    """
    try:
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership(db, current_user, ecosystem_id)
        
        service = RagDataService(db, ecosystem_id=ecosystem_id)
        documents = service.get_document_leaderboard(limit, order_by)
        
        return {
            "success": True,
            "data": documents,
            "total": len(documents),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting documents leaderboard", logger)

