"""
RAG Data Service

Provides analytics and statistics for RAG (Retrieval-Augmented Generation) system
including vector databases, documents, and embeddings.

This service consolidates all RAG-related queries and metrics without modifying
RAG behavior or vector operations.
"""

from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from sqlalchemy import func, desc
from datetime import datetime, timedelta, timezone

from modules.models import (
    EcosystemVectorProvider,
    EcosystemVectorCollection,
    EcosystemDocument,
    EcosystemDocumentChunk,
    Content,
    VectorDBAnalytics,
    VectorAuditLog
)
from modules.cascading_config import CascadingConfigManager
from modules.log_handlers_utils import get_logger

logger = get_logger("rag_data_service")


class RagDataService:
    """
    Analytics service for RAG system (vectors, documents, embeddings).
    
    Provides structured data for dashboards and reports without
    interfering with RAG operations or vector queries.
    
    Usage:
        # Platform-level (all ecosystems)
        service = RagDataService(db)
        stats = service.get_all_stats()
        
        # Ecosystem-level
        service = RagDataService(db, ecosystem_id=5)
        stats = service.get_all_stats()
    """
    
    def __init__(self, db: Session, ecosystem_id: Optional[int] = None, *, allow_unfiltered: bool = False):
        """
        Initialize service.

        Args:
            db: Database session (system database)
            ecosystem_id: Optional ecosystem ID for scoped queries
            allow_unfiltered: If True, suppresses warnings when ecosystem_id is None.
                              Use this for intentional platform-wide aggregation (e.g., dashboard snapshots).
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._allow_unfiltered = allow_unfiltered
        # Pass db to avoid connection leaks in long-running processes
        self.config_manager = CascadingConfigManager(self.db)
    
    def _filter_by_ecosystem(self, query, model, *, allow_unfiltered: Optional[bool] = None):
        """
        Apply ecosystem filter to query if ecosystem_id is set.

        Args:
            query: SQLAlchemy query to filter
            model: Model class with ecosystem_id field
            allow_unfiltered: Override for class-level _allow_unfiltered setting.
                              If None, uses the class-level setting from __init__.
                              Platform-wide aggregation should set allow_unfiltered=True at init.

        Returns:
            Filtered query (or unfiltered if ecosystem_id is None and allowed)
        """
        if self.ecosystem_id:
            return query.filter(model.ecosystem_id == self.ecosystem_id)

        # Use method-level override if provided, otherwise use class-level setting
        should_allow = allow_unfiltered if allow_unfiltered is not None else self._allow_unfiltered

        if not should_allow:
            logger.warning(
                "RAG data service query on %s without ecosystem_id filter - "
                "returning unfiltered results (potential cross-tenant data exposure)",
                model.__name__
            )
        return query
    
    def _filter_by_time_range(self, query, model, time_range: str = "7d", field_name: str = "created_at"):
        """Apply time range filter to query."""
        time_map = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "30d": timedelta(days=30),
            "90d": timedelta(days=90)
        }
        
        if time_range not in time_map:
            time_range = "7d"
        
        cutoff = datetime.now(timezone.utc) - time_map[time_range]
        field = getattr(model, field_name)
        return query.filter(field >= cutoff)
    
    def get_vector_provider_overview(self) -> Dict[str, Any]:
        """
        Get high-level vector provider statistics.
        
        Returns:
            Dictionary with provider counts and configurations
        """
        # Get vector providers
        provider_query = self.db.query(EcosystemVectorProvider)
        provider_query = self._filter_by_ecosystem(provider_query, EcosystemVectorProvider)
        
        total_providers = provider_query.count()
        
        # Count by provider type
        provider_types = {}
        for provider in provider_query.all():
            provider_name = provider.provider_name
            provider_types[provider_name] = provider_types.get(provider_name, 0) + 1
        
        # Get vector collections
        collection_query = self.db.query(EcosystemVectorCollection)
        collection_query = self._filter_by_ecosystem(collection_query, EcosystemVectorCollection)
        
        total_collections = collection_query.count()
        
        # Get total vectors from document chunks
        doc_query = self.db.query(func.sum(EcosystemDocument.chunk_count))
        doc_query = self._filter_by_ecosystem(doc_query, EcosystemDocument)
        total_vectors_result = float(doc_query.scalar() or 0)
        
        # Calculate average vectors per collection
        avg_vectors_result = total_vectors_result / total_collections if total_collections > 0 else 0
        
        return {
            "total_providers": total_providers,
            "active_providers": total_providers,  # Assume all are active for now
            "inactive_providers": 0,
            "providers_by_type": provider_types,  # Frontend expects this name
            "total_collections": total_collections,
            "total_vectors": int(total_vectors_result),
            "average_vectors_per_collection": round(avg_vectors_result, 2)
        }
    
    def get_document_statistics(self) -> Dict[str, Any]:
        """
        Get document processing statistics.

        Important:
        - "Documents" in the UI is user-facing and should reflect uploaded content that is eligible
          for RAG processing, not only vectorized/embedded records.
        - `EcosystemDocument` tracks vector-side processing and may be empty when uploads exist but
          background vectorization hasn't run (or is disabled/misconfigured).
        
        Returns:
            Dictionary with document counts, sizes, and processing status
        """
        # --------------------------------------------
        # 1) User-facing document counts (Content table)
        # --------------------------------------------
        content_q = self.db.query(Content)
        content_q = self._filter_by_ecosystem(content_q, Content)

        total_uploaded = content_q.count()

        # Content vector status values seen in the codebase:
        # - pending, queued, processing, completed, failed, not_eligible, ready_for_chat, not_started
        not_eligible = content_q.filter(Content.vector_processing_status == "not_eligible").count()
        eligible_q = content_q.filter(Content.vector_processing_status != "not_eligible")
        total_documents = eligible_q.count()

        completed_content = eligible_q.filter(Content.vector_processing_status.in_(["completed", "ready_for_chat"])).count()
        processing_content = eligible_q.filter(Content.vector_processing_status == "processing").count()
        queued_content = eligible_q.filter(Content.vector_processing_status == "queued").count()
        pending_content = eligible_q.filter(Content.vector_processing_status.in_(["pending", "not_started"])).count()
        failed_content = eligible_q.filter(Content.vector_processing_status == "failed").count()

        # --------------------------------------------
        # 2) Vector-side document counts (EcosystemDocument)
        # --------------------------------------------
        doc_query = self.db.query(EcosystemDocument)
        doc_query = self._filter_by_ecosystem(doc_query, EcosystemDocument)

        vector_documents_total = doc_query.count()
        vector_processing = doc_query.filter(EcosystemDocument.processing_status == "processing").count()
        vector_completed = doc_query.filter(EcosystemDocument.processing_status.in_(["completed", "stored"])).count()
        vector_failed = doc_query.filter(EcosystemDocument.processing_status == "failed").count()
        vector_pending = doc_query.filter(EcosystemDocument.processing_status == "pending").count()

        total_size = self.db.query(func.sum(EcosystemDocument.file_size_bytes))
        total_size = self._filter_by_ecosystem(total_size, EcosystemDocument)
        total_size_result = float(total_size.scalar() or 0)

        avg_size = self.db.query(func.avg(EcosystemDocument.file_size_bytes))
        avg_size = self._filter_by_ecosystem(avg_size, EcosystemDocument)
        avg_size_result = float(avg_size.scalar() or 0)

        chunk_query = self.db.query(EcosystemDocumentChunk)
        if self.ecosystem_id:
            chunk_query = chunk_query.join(
                EcosystemDocument,
                EcosystemDocumentChunk.document_id == EcosystemDocument.id
            ).filter(EcosystemDocument.ecosystem_id == self.ecosystem_id)
        total_chunks = chunk_query.count()

        avg_chunks = total_chunks / vector_documents_total if vector_documents_total > 0 else 0

        return {
            # Primary fields used by the dashboard UI
            "total_documents": total_documents,
            "completed_documents": completed_content,
            "processed_documents": completed_content,  # Backward compatibility (UI expects this in places)
            "processing_documents": processing_content,
            "pending_documents": pending_content + queued_content + processing_content,
            "failed_documents": failed_content,

            # Extra breakdowns (helps debug when counts look "off")
            "content_documents": {
                "total_uploaded": total_uploaded,
                "total_eligible": total_documents,
                "not_eligible": not_eligible,
                "by_status": {
                    "pending": pending_content,
                    "queued": queued_content,
                    "processing": processing_content,
                    "completed": completed_content,
                    "failed": failed_content,
                },
            },
            "vector_documents": {
                "total": vector_documents_total,
                "processing": vector_processing,
                "completed": vector_completed,
                "pending": vector_pending,
                "failed": vector_failed,
                "total_chunks": total_chunks,
                "average_chunks_per_document": round(avg_chunks, 2),
                "total_size_bytes": int(total_size_result),
                "total_size_mb": round(total_size_result / (1024 * 1024), 2),
                "average_size_bytes": round(avg_size_result, 2),
            },

            # Keep existing top-level fields for compatibility with any older callers
            "total_size_bytes": int(total_size_result),
            "total_size_mb": round(total_size_result / (1024 * 1024), 2),
            "average_size_bytes": round(avg_size_result, 2),
            "total_chunks": total_chunks,
            "average_chunks_per_document": round(avg_chunks, 2),
            "documents_by_status": {
                # Prefer content statuses (what users care about); vector-side lives under vector_documents
                "pending": pending_content,
                "queued": queued_content,
                "processing": processing_content,
                "completed": completed_content,
                "failed": failed_content,
                "not_eligible": not_eligible,
            },
            "documents_by_chunking_strategy": {"not_tracked": vector_documents_total},
        }
    
    def get_vector_analytics(self, time_range: str = "7d") -> Dict[str, Any]:
        """
        Get vector database operation analytics.
        
        Args:
            time_range: Time range for statistics
        
        Returns:
            Dictionary with query counts, latencies, costs
        """
        # Get vector analytics
        analytics_query = self.db.query(VectorDBAnalytics)
        analytics_query = self._filter_by_ecosystem(analytics_query, VectorDBAnalytics)
        analytics_query = self._filter_by_time_range(analytics_query, VectorDBAnalytics, time_range, "created_at")
        
        total_queries = analytics_query.count()
        
        # Average query latency - Note: VectorDBAnalytics doesn't have query_latency_ms, using avg_response_time_ms
        avg_latency = self.db.query(func.avg(VectorDBAnalytics.avg_response_time_ms))
        avg_latency = self._filter_by_ecosystem(avg_latency, VectorDBAnalytics)
        avg_latency = self._filter_by_time_range(avg_latency, VectorDBAnalytics, time_range, "created_at")
        avg_latency_result = avg_latency.scalar() or 0
        
        # Total cost - Note: VectorDBAnalytics has query_cost and embedding_cost
        total_query_cost = self.db.query(func.sum(VectorDBAnalytics.query_cost))
        total_query_cost = self._filter_by_ecosystem(total_query_cost, VectorDBAnalytics)
        total_query_cost = self._filter_by_time_range(total_query_cost, VectorDBAnalytics, time_range, "created_at")
        total_cost_result = float(total_query_cost.scalar() or 0)
        
        # Total results returned - Note: VectorDBAnalytics doesn't have results_count
        total_results_result = 0  # Not tracked in model
        
        # Average results per query
        avg_results = total_results_result / total_queries if total_queries > 0 else 0
        
        return {
            "total_queries": total_queries,
            "average_query_latency_ms": round(float(avg_latency_result), 2),
            "p95_query_latency_ms": round(float(avg_latency_result) * 1.5, 2),  # Estimate P95 as 1.5x avg
            "total_query_cost": float(total_cost_result),
            "error_rate": 0.0,  # Not tracked in current model
            "total_results_returned": int(total_results_result),
            "average_results_per_query": round(avg_results, 2),
            "time_range": time_range
        }
    
    def get_audit_log_summary(self, time_range: str = "7d") -> Dict[str, Any]:
        """
        Get vector audit log summary.
        
        Args:
            time_range: Time range for statistics
        
        Returns:
            Dictionary with operation counts by type
        """
        # Get audit logs
        audit_query = self.db.query(VectorAuditLog)
        audit_query = self._filter_by_ecosystem(audit_query, VectorAuditLog)
        audit_query = self._filter_by_time_range(audit_query, VectorAuditLog, time_range, "timestamp")
        
        total_operations = audit_query.count()
        
        # Count by operation type
        operations = {}
        for log in audit_query.all():
            op_type = log.operation_type
            operations[op_type] = operations.get(op_type, 0) + 1
        
        return {
            "total_operations": total_operations,
            "operations_by_type": operations,
            "time_range": time_range
        }
    
    def get_collection_details(self, limit: int = 20) -> List[Dict[str, Any]]:
        """
        Get detailed information about vector collections.
        
        Args:
            limit: Maximum number of collections to return
        
        Returns:
            List of collection details ordered by vector count
        """
        collection_query = self.db.query(EcosystemVectorCollection)
        collection_query = self._filter_by_ecosystem(collection_query, EcosystemVectorCollection)
        # Note: EcosystemVectorCollection doesn't have vector_count attribute
        # Order by created_at instead
        collection_query = collection_query.order_by(desc(EcosystemVectorCollection.created_at)).limit(limit)
        
        results = []
        for collection in collection_query.all():
            # Get vector provider name
            provider_name = "unknown"
            if collection.provider_id:
                provider = self.db.query(EcosystemVectorProvider).filter(
                    EcosystemVectorProvider.id == collection.provider_id
                ).first()
                if provider:
                    provider_name = provider.provider_name
            
            results.append({
                "collection_id": collection.id,
                "collection_name": collection.collection_name,
                "provider_name": provider_name,
                "vector_count": 0,  # Not tracked at collection level
                "dimension": collection.embedding_dimension,
                "distance_metric": collection.distance_metric or 'cosine',
                "embedding_model": collection.created_for_model or "unknown",
                "created_at": collection.created_at.isoformat() if collection.created_at else None,
                "last_updated_at": collection.updated_at.isoformat() if collection.updated_at else None
            })
        
        return results
    
    def get_document_leaderboard(
        self,
        limit: int = 10,
        order_by: str = "chunks"
    ) -> List[Dict[str, Any]]:
        """
        Get top documents by various metrics.
        
        Args:
            limit: Maximum number of documents to return
            order_by: "chunks", "size", or "recent"
        
        Returns:
            List of document details
        """
        # Build subquery for chunk counts
        chunk_counts = self.db.query(
            EcosystemDocumentChunk.document_id,
            func.count(EcosystemDocumentChunk.id).label("chunk_count")
        ).group_by(EcosystemDocumentChunk.document_id).subquery()
        
        # Get documents with chunk counts
        doc_query = self.db.query(
            EcosystemDocument,
            chunk_counts.c.chunk_count
        ).outerjoin(
            chunk_counts,
            EcosystemDocument.id == chunk_counts.c.document_id
        )
        
        doc_query = self._filter_by_ecosystem(doc_query, EcosystemDocument)
        
        # Order by requested metric
        if order_by == "chunks":
            doc_query = doc_query.order_by(desc(chunk_counts.c.chunk_count))
        elif order_by == "size":
            doc_query = doc_query.order_by(desc(EcosystemDocument.file_size_bytes))
        else:  # recent
            doc_query = doc_query.order_by(desc(EcosystemDocument.created_at))
        
        doc_query = doc_query.limit(limit)
        
        results = []
        for doc, chunk_count in doc_query.all():
            results.append({
                "document_id": doc.id,
                "document_name": doc.filename,  # Frontend expects document_name
                "file_type": doc.mime_type,
                "size_bytes": doc.file_size_bytes,  # Frontend expects size_bytes
                "chunk_count": chunk_count or 0,
                "processing_status": doc.processing_status,
                "chunking_strategy": "smart",  # Default - not stored on document
                "created_at": doc.created_at.isoformat() if doc.created_at else None
            })
        
        return results
    
    def get_embedding_model_info(self) -> Dict[str, Any]:
        """
        Get embedding model configuration for the ecosystem.
        
        Returns:
            Dictionary with embedding model info
        """
        if not self.ecosystem_id:
            return {"configured": False}
        
        # Get embedding model from cascading config
        try:
            settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            
            # Check model_config structure
            model_config = settings.get("model_config", {})
            embedding_config = model_config.get("embedding", {})
            
            if embedding_config.get("provider") and embedding_config.get("model"):
                return {
                    "configured": True,
                    "provider": embedding_config["provider"],
                    "model": embedding_config["model"],
                    "full_model_string": f"{embedding_config['provider']}:{embedding_config['model']}"
                }
            
            # Fallback to legacy field
            default_embedding = settings.get("default_embedding_model")
            if default_embedding:
                parts = default_embedding.split(":", 1)
                return {
                    "configured": True,
                    "provider": parts[0] if len(parts) == 2 else "unknown",
                    "model": parts[1] if len(parts) == 2 else default_embedding,
                    "full_model_string": default_embedding
                }
            
            return {"configured": False}
        except Exception as e:
            logger.warning(f"Error getting embedding model info: {e}")
            return {"configured": False, "error": str(e)}
    
    def get_all_stats(
        self,
        time_range: str = "7d",
        include_collections: bool = True,
        include_documents: bool = True,
        include_audit: bool = False,
        collection_limit: int = 20,
        document_limit: int = 10
    ) -> Dict[str, Any]:
        """
        Get comprehensive RAG statistics (all data in one call).
        
        This is the primary method for getting all RAG data at once.
        Used by dashboard endpoints and comprehensive agent tools.
        
        Args:
            time_range: Time range for statistics (1d, 7d, 30d, 90d)
            include_collections: Include collection details
            include_documents: Include document leaderboard
            include_audit: Include audit log summary
            collection_limit: Max collections to return
            document_limit: Max documents to return
        
        Returns:
            Comprehensive dictionary with all RAG statistics
        """
        stats = {
            "vector_overview": self.get_vector_provider_overview(),  # Frontend expects vector_overview
            "provider_overview": self.get_vector_provider_overview(),  # Keep for backward compatibility
            "document_statistics": self.get_document_statistics(),
            "vector_analytics": self.get_vector_analytics(time_range),
            "embedding_model_info": self.get_embedding_model_info(),
            "ecosystem_id": self.ecosystem_id,
            "time_range": time_range,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
        if include_collections:
            stats["collections"] = self.get_collection_details(collection_limit)
        
        if include_documents:
            stats["top_documents"] = self.get_document_leaderboard(document_limit, "chunks")
        
        if include_audit:
            stats["audit_summary"] = self.get_audit_log_summary(time_range)
        
        return stats

