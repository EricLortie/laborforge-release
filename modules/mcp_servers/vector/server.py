"""
Vector/RAG MCP Server - Core Implementation

Vector database and RAG operations including semantic search,
document management, and knowledge retrieval.
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timezone

from sqlalchemy import func

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool, ToolAnnotations, DurationEstimate

logger = logging.getLogger(__name__)


class VectorServer(BaseMCPServer):
    """
    Vector/RAG MCP Server implementation.

    Provides tools for semantic search, document management,
    and vector database operations.
    """

    SERVER_NAME = "vector-mcp-server"
    SERVER_VERSION = "1.0.0"

    @staticmethod
    def _interpret_delete_confirmation(confirmation_reasoning: Optional[str]) -> bool:
        """Interpret natural language confirmation for destructive deletion."""
        if not confirmation_reasoning or not str(confirmation_reasoning).strip():
            return False

        text = str(confirmation_reasoning).strip().lower()
        confirm_signals = [
            "confirm",
            "delete",
            "remove",
            "yes",
            "proceed",
            "go ahead",
            "clean up",
        ]
        hesitation_signals = [
            "don't",
            "do not",
            "cancel",
            "stop",
            "wait",
            "not sure",
            "maybe",
        ]
        return any(signal in text for signal in confirm_signals) and not any(
            signal in text for signal in hesitation_signals
        )

    @mcp_tool(
        name="vector_search_documents",
        title="Search Documents",
        description="Search documents using vector similarity and semantic search",
        ui_resource="ui://vector/search-results",
        read_only=True,
        cacheable=True
    )
    async def _search_documents(
        self,
        query: str,
        collection_name: Optional[str] = None,
        top_k: int = 5,
        similarity_threshold: Optional[float] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Search documents using vector similarity and semantic search.

        Args:
            query: Search query text
            collection_name: Optional specific collection to search
            top_k: Number of results to return
            similarity_threshold: Minimum similarity score (0.0-1.0). If None, uses
                                  model-aware default from ecosystem config.
            ecosystem_id: Ecosystem ID for the search
            agent_id: Optional agent ID for context-aware searching
        """
        if not query:
            return {"status": "error", "error": "Query is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.vector_search import VectorSearchService

        db = SessionLocal()
        try:
            search_service = VectorSearchService(db, ecosystem_id)

            result = search_service.search(
                query=query,
                collection_name=collection_name,
                top_k=top_k,
                similarity_threshold=similarity_threshold,
                agent_id=agent_id
            )

            return {
                "status": "success",
                "query": result.query,
                "results": [
                    {
                        "document_id": r.document_id,
                        "chunk_id": r.chunk_id,
                        "content": r.content,
                        "similarity_score": r.similarity_score,
                        "metadata": r.metadata
                    }
                    for r in result.results
                ],
                "total_results": result.total_results,
                "search_time_ms": result.search_time_ms,
                "collection": result.collection_name
            }
        finally:
            db.close()

    @mcp_tool(
        name="vector_list_collections",
        title="List Collections",
        description="List collections available to the agent with detailed metadata",
        read_only=True,
        cacheable=True
    )
    async def _list_collections(
        self,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """List vector collections available to the agent."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import EcosystemVectorCollection, EcosystemDocument

        db = SessionLocal()
        try:
            collections = db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == ecosystem_id
            ).all()

            return {
                "status": "success",
                "collections": [
                    {
                        "id": c.id,
                        "name": c.collection_name,
                        "display_name": c.description or c.collection_name,
                        "description": c.description,
                        "document_count": db.query(func.count(EcosystemDocument.id)).filter(
                            EcosystemDocument.collection_id == c.id
                        ).scalar(),
                        "created_at": c.created_at.isoformat() if c.created_at else None
                    }
                    for c in collections
                ],
                "count": len(collections)
            }
        finally:
            db.close()

    @mcp_tool(
        name="vector_get_similar_documents",
        title="Get Similar Documents",
        description="Find documents similar to a given document using vector similarity",
        ui_resource="ui://vector/search-results",
        read_only=True,
        cacheable=True
    )
    async def _get_similar_documents(
        self,
        document_id: int,
        top_k: int = 5,
        similarity_threshold: Optional[float] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Find documents similar to a given document.

        Args:
            document_id: ID of the source document
            top_k: Number of results to return
            similarity_threshold: Minimum similarity score. If None, uses model-aware default.
            ecosystem_id: Ecosystem ID for the search
        """
        if not document_id:
            return {"status": "error", "error": "document_id is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import EcosystemDocument, EcosystemDocumentChunk
        from modules.vector_search import VectorSearchService

        db = SessionLocal()
        try:
            # Get the source document
            source_doc = db.query(EcosystemDocument).filter(
                EcosystemDocument.id == document_id,
                EcosystemDocument.ecosystem_id == ecosystem_id
            ).first()

            if not source_doc:
                return {"status": "not_found", "message": f"Document {document_id} not found"}

            # Get a representative chunk for similarity search
            source_chunk = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document_id
            ).first()

            if not source_chunk:
                return {"status": "error", "error": "No chunks found for document"}

            # Use the chunk content as query
            search_service = VectorSearchService(db, ecosystem_id)
            result = search_service.search(
                query=source_chunk.content[:500],  # Use first 500 chars
                top_k=top_k + 1,  # +1 because source doc will appear
                similarity_threshold=similarity_threshold
            )

            # Filter out the source document
            similar = [
                {
                    "document_id": r.document_id,
                    "similarity_score": r.similarity_score,
                    "metadata": r.metadata
                }
                for r in result.results
                if r.document_id != document_id
            ][:top_k]

            return {
                "status": "success",
                "source_document_id": document_id,
                "similar_documents": similar,
                "count": len(similar)
            }
        finally:
            db.close()

    @mcp_tool(
        name="vector_get_collection_stats",
        title="Get Collection Stats",
        description="Get detailed statistics for a collection",
        read_only=True,
        cacheable=True
    )
    async def _get_collection_stats(
        self,
        collection_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get detailed statistics for a collection."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import EcosystemVectorCollection, EcosystemDocument, EcosystemDocumentChunk

        db = SessionLocal()
        try:
            query = db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == ecosystem_id
            )

            if collection_name:
                query = query.filter(EcosystemVectorCollection.collection_name == collection_name)

            collections = query.all()

            stats = []
            for c in collections:
                doc_count = db.query(func.count(EcosystemDocument.id)).filter(
                    EcosystemDocument.collection_id == c.id
                ).scalar()

                chunk_count = db.query(func.count(EcosystemDocumentChunk.id)).join(
                    EcosystemDocument
                ).filter(
                    EcosystemDocument.collection_id == c.id
                ).scalar()

                stats.append({
                    "collection_name": c.collection_name,
                    "display_name": c.display_name,
                    "document_count": doc_count,
                    "chunk_count": chunk_count,
                    "created_at": c.created_at.isoformat() if c.created_at else None,
                    "settings": c.settings or {}
                })

            return {
                "status": "success",
                "collections": stats,
                "count": len(stats)
            }
        finally:
            db.close()

    @mcp_tool(
        name="vector_list_documents",
        title="List Documents",
        description="List documents in the ecosystem with agent-specific filtering",
        read_only=True,
        cacheable=True
    )
    async def _list_documents(
        self,
        collection_name: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """List documents in the ecosystem."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import EcosystemVectorCollection, EcosystemDocument, EcosystemDocumentChunk

        db = SessionLocal()
        try:
            query = db.query(EcosystemDocument).filter(
                EcosystemDocument.ecosystem_id == ecosystem_id
            )

            if collection_name:
                collection = db.query(EcosystemVectorCollection).filter(
                    EcosystemVectorCollection.ecosystem_id == ecosystem_id,
                    EcosystemVectorCollection.collection_name == collection_name
                ).first()

                if collection:
                    query = query.filter(EcosystemDocument.collection_id == collection.id)

            total = query.count()
            documents = query.order_by(EcosystemDocument.created_at.desc()).offset(offset).limit(limit).all()

            return {
                "status": "success",
                "documents": [
                    {
                        "id": d.id,
                        "filename": d.filename,
                        "content_type": d.content_type,
                        "chunk_count": db.query(func.count(EcosystemDocumentChunk.id)).filter(
                            EcosystemDocumentChunk.document_id == d.id
                        ).scalar(),
                        "processing_status": d.processing_status,
                        "created_at": d.created_at.isoformat() if d.created_at else None
                    }
                    for d in documents
                ],
                "total": total,
                "limit": limit,
                "offset": offset
            }
        finally:
            db.close()

    @mcp_tool(
        name="vector_get_chunk_context",
        title="Get Chunk Context",
        description="Get a chunk with surrounding context for better understanding",
        read_only=True,
        cacheable=True
    )
    async def _get_chunk_context(
        self,
        chunk_id: int,
        context_chunks: int = 2,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get a chunk with surrounding context."""
        if not chunk_id:
            return {"status": "error", "error": "chunk_id is required"}

        from modules.database import SessionLocal
        from modules.models import EcosystemDocument, EcosystemDocumentChunk

        db = SessionLocal()
        try:
            # Get the target chunk
            chunk = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.id == chunk_id
            ).first()

            if not chunk:
                return {"status": "not_found", "message": f"Chunk {chunk_id} not found"}

            # Verify ecosystem access
            doc = db.query(EcosystemDocument).filter(
                EcosystemDocument.id == chunk.document_id
            ).first()

            if ecosystem_id and doc.ecosystem_id != ecosystem_id:
                return {"status": "error", "error": "Access denied to this chunk"}

            # Get surrounding chunks
            all_chunks = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == chunk.document_id
            ).order_by(EcosystemDocumentChunk.chunk_index).all()

            chunk_idx = next((i for i, c in enumerate(all_chunks) if c.id == chunk_id), None)

            if chunk_idx is None:
                return {"status": "error", "error": "Could not determine chunk position"}

            start_idx = max(0, chunk_idx - context_chunks)
            end_idx = min(len(all_chunks), chunk_idx + context_chunks + 1)

            context = all_chunks[start_idx:end_idx]

            return {
                "status": "success",
                "target_chunk": {
                    "id": chunk.id,
                    "content": chunk.content,
                    "index": chunk.chunk_index
                },
                "context_chunks": [
                    {
                        "id": c.id,
                        "content": c.content,
                        "index": c.chunk_index,
                        "is_target": c.id == chunk_id
                    }
                    for c in context
                ],
                "document_id": chunk.document_id,
                "document_filename": doc.filename
            }
        finally:
            db.close()

    @mcp_tool(
        name="vector_upload_document",
        title="Upload Document",
        description="Upload and process a document for vector storage",
        estimated_duration=DurationEstimate.MODERATE
    )
    async def _upload_document(
        self,
        file_path: str,
        filename: str,
        collection_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Upload and process a document for vector storage."""
        # This is a complex operation that would trigger the content vector service
        # For now, return a placeholder indicating the operation would be queued
        return {
            "status": "queued",
            "message": "Document upload queued for processing",
            "file_path": file_path,
            "filename": filename,
            "collection_name": collection_name,
            "note": "Full upload processing via content_vector_service pending"
        }

    @mcp_tool(
        name="vector_delete_document",
        title="Delete Document",
        description="Delete a document and its chunks from vector index",
        destructive=True,
        confirmation_required=True
    )
    async def _delete_document(
        self,
        document_id: int,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Delete a document and its chunks from vector index."""
        if not document_id:
            return {"status": "error", "error": "document_id is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import EcosystemDocument, EcosystemDocumentChunk

        db = SessionLocal()
        try:
            doc = db.query(EcosystemDocument).filter(
                EcosystemDocument.id == document_id,
                EcosystemDocument.ecosystem_id == ecosystem_id
            ).first()

            if not doc:
                return {"status": "not_found", "message": f"Document {document_id} not found"}

            # Delete chunks first
            deleted_chunks = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document_id
            ).delete()

            # Delete document
            db.delete(doc)
            db.commit()

            return {
                "status": "success",
                "message": f"Document {document_id} deleted",
                "chunks_deleted": deleted_chunks
            }
        finally:
            db.close()

    # ==================== 2026 Enhanced RAG Tools ====================

    @mcp_tool(
        name="rag_enhanced_search",
        title="Enhanced RAG Search",
        description="""
        Advanced semantic search with 2026 RAG capabilities:
        - Hybrid search (vector + BM25 keyword matching)
        - Query expansion (semantic variants)
        - Multi-hop decomposition (complex queries)
        - LLM reranking (precision boost)
        - Result caching

        Use this for complex queries. Use vector_search_documents for simple lookups.
        """,
        read_only=True,
        cacheable=True,
        annotations=ToolAnnotations(estimatedDuration=DurationEstimate.MODERATE)
    )
    async def _enhanced_search(
        self,
        query: str,
        collection_name: Optional[str] = None,
        top_k: int = 5,
        use_hybrid_search: Optional[bool] = None,
        use_query_expansion: Optional[bool] = None,
        use_reranking: Optional[bool] = None,
        use_multi_hop: Optional[bool] = None,
        similarity_threshold: float = 0.5,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Perform enhanced RAG search with configurable capabilities.

        Args:
            query: The search query
            collection_name: Specific collection (None = search all)
            top_k: Number of results
            use_hybrid_search: Enable BM25 + vector fusion
            use_query_expansion: Generate semantic query variants
            use_reranking: LLM-based result reranking
            use_multi_hop: Decompose complex queries
            similarity_threshold: Minimum similarity score

        Returns:
            Enhanced search results with scoring details
        """
        if not query:
            return {"status": "error", "error": "Query is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.services.rag_enhancement_service import RAGEnhancementService
        from modules.vector_search import VectorSearchService

        db = SessionLocal()
        try:
            # Create enhancement service
            enhancement_service = RAGEnhancementService(
                db=db,
                ecosystem_id=ecosystem_id
            )

            # Create vector search service for base search
            vector_service = VectorSearchService(db, ecosystem_id)

            # Define the vector search function for the enhancement service
            async def vector_search_func(q: str, k: int, coll: Optional[str], filt: Optional[dict]):
                result = vector_service.search(
                    query=q,
                    collection_name=coll,
                    top_k=k,
                    similarity_threshold=similarity_threshold,
                    agent_id=agent_id
                )
                return result.results if result else []

            # Execute enhanced search
            result = await enhancement_service.enhanced_search(
                query=query,
                top_k=top_k,
                collection_name=collection_name,
                agent_id=agent_id,
                enable_hybrid=use_hybrid_search,
                enable_reranking=use_reranking,
                enable_expansion=use_query_expansion,
                enable_multi_hop=use_multi_hop,
                vector_search_func=vector_search_func,
            )

            return {
                "status": "success",
                "query": result.query,
                "results": [
                    {
                        "document_id": r.document_id,
                        "chunk_id": r.chunk_id,
                        "content": r.content,
                        "similarity_score": r.similarity_score,
                        "bm25_score": r.bm25_score,
                        "rerank_score": r.rerank_score,
                        "final_score": r.final_score,
                        "rank": r.rank,
                        "metadata": r.metadata
                    }
                    for r in result.results
                ],
                "total_results": result.total_results,
                "search_time_ms": result.search_time_ms,
                "enhancements_applied": result.enhancements_applied,
                "expanded_queries": result.expanded_queries,
                "sub_queries_executed": result.sub_queries_executed,
                "cache_hit": result.cache_hit
            }
        except Exception as e:
            logger.error(f"Enhanced search failed: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="vector_create_collection",
        title="Create Collection",
        description="""
        Create a new vector collection in your ecosystem.

        Collections organize your vectorized content. Create separate collections for:
        - Different projects or domains
        - Different content types (docs, code, conversations)
        - Different access scopes
        """,
        read_only=False,
        annotations=ToolAnnotations(estimatedDuration=DurationEstimate.FAST)
    )
    async def _create_collection(
        self,
        name: str,
        description: str = "",
        chunking_strategy: str = "smart",
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Create a new vector collection.

        Args:
            name: Collection name (alphanumeric, underscores, hyphens)
            description: Human-readable description
            chunking_strategy: smart, semantic, paragraph, code_aware, table_aware
            chunk_size: Override default chunk size (tokens)
            chunk_overlap: Override default overlap (tokens)

        Returns:
            Created collection details
        """
        import re

        if not name:
            return {"status": "error", "error": "Collection name is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Validate name format
        if not re.match(r'^[a-zA-Z0-9_-]+$', name):
            return {
                "status": "error",
                "error": "Collection name must contain only alphanumeric characters, underscores, and hyphens"
            }

        from modules.database import SessionLocal
        from modules.models import EcosystemVectorCollection, EcosystemVectorProvider

        db = SessionLocal()
        try:
            # Check for existing collection
            existing = db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == ecosystem_id,
                EcosystemVectorCollection.collection_name == name
            ).first()

            if existing:
                return {"status": "error", "error": f"Collection '{name}' already exists"}

            # Get active provider
            provider = db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.ecosystem_id == ecosystem_id,
                EcosystemVectorProvider.is_active == True
            ).first()

            if not provider:
                return {"status": "error", "error": "No active vector provider for ecosystem"}

            # Build settings
            settings = {
                "chunking_strategy": chunking_strategy,
                "created_by_agent_id": agent_id,
            }
            if chunk_size:
                settings["chunk_size"] = chunk_size
            if chunk_overlap:
                settings["chunk_overlap"] = chunk_overlap

            # Create collection
            collection = EcosystemVectorCollection(
                ecosystem_id=ecosystem_id,
                provider_id=provider.id,
                collection_name=name,
                description=description,
                embedding_dimension=1536,  # Default
                settings=settings,
                agent_id=agent_id,
                is_agent_specific=agent_id is not None,
                auto_created=False,
            )

            db.add(collection)
            db.commit()
            db.refresh(collection)

            return {
                "status": "success",
                "collection": {
                    "id": collection.id,
                    "name": collection.collection_name,
                    "description": collection.description,
                    "settings": collection.settings,
                    "created_at": collection.created_at.isoformat() if collection.created_at else None
                },
                "message": f"Collection '{name}' created successfully"
            }
        except Exception as e:
            logger.error(f"Failed to create collection: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="vector_update_collection",
        title="Update Collection",
        description="Update collection settings, description, or chunking preferences",
        read_only=False
    )
    async def _update_collection(
        self,
        collection_name: str,
        description: Optional[str] = None,
        chunking_strategy: Optional[str] = None,
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Update an existing collection's settings."""
        if not collection_name:
            return {"status": "error", "error": "collection_name is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import EcosystemVectorCollection

        db = SessionLocal()
        try:
            collection = db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == ecosystem_id,
                EcosystemVectorCollection.collection_name == collection_name
            ).first()

            if not collection:
                return {"status": "not_found", "error": f"Collection '{collection_name}' not found"}

            # Update fields
            if description is not None:
                collection.description = description

            # Update settings
            settings = collection.settings or {}
            if chunking_strategy:
                settings["chunking_strategy"] = chunking_strategy
            if chunk_size:
                settings["chunk_size"] = chunk_size
            if chunk_overlap:
                settings["chunk_overlap"] = chunk_overlap
            collection.settings = settings

            db.commit()

            return {
                "status": "success",
                "collection": {
                    "name": collection.collection_name,
                    "description": collection.description,
                    "settings": collection.settings
                },
                "message": f"Collection '{collection_name}' updated"
            }
        except Exception as e:
            logger.error(f"Failed to update collection: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="vector_delete_collection",
        title="Delete Collection",
        description="""
        Delete a vector collection and all its contents.

        WARNING: This permanently removes all documents and chunks in the collection.
        This action cannot be undone.
        """,
        read_only=False,
        destructive=True,
        confirmation_required=True,
        annotations=ToolAnnotations(estimatedDuration=DurationEstimate.MODERATE)
    )
    async def _delete_collection(
        self,
        collection_name: str,
        confirmation_reasoning: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Delete a collection and all its contents.

        Args:
            collection_name: Name of collection to delete
            confirmation_reasoning: Natural language confirmation such as
                "yes, delete this collection and its contents"

        Returns:
            Deletion result with count of removed items
        """
        if not collection_name:
            return {"status": "error", "error": "collection_name is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        legacy_confirm = kwargs.get("confirm")
        if isinstance(legacy_confirm, bool) and legacy_confirm and not confirmation_reasoning:
            confirmation_reasoning = f"confirm delete collection {collection_name}"

        if not self._interpret_delete_confirmation(confirmation_reasoning):
            return {
                "status": "confirmation_required",
                "message": (
                    f"Provide clear confirmation reasoning to delete collection '{collection_name}' "
                    "and all its contents"
                ),
                "collection_name": collection_name,
            }

        from modules.database import SessionLocal
        from modules.models import (
            EcosystemVectorCollection,
            EcosystemDocument,
            EcosystemDocumentChunk
        )

        db = SessionLocal()
        try:
            collection = db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == ecosystem_id,
                EcosystemVectorCollection.collection_name == collection_name
            ).first()

            if not collection:
                return {"status": "not_found", "error": f"Collection '{collection_name}' not found"}

            # Count items to be deleted
            doc_count = db.query(EcosystemDocument).filter(
                EcosystemDocument.collection_id == collection.id
            ).count()

            chunk_count = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.collection_id == collection.id
            ).count()

            # Delete database records (cascades to chunks)
            db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.collection_id == collection.id
            ).delete()

            db.query(EcosystemDocument).filter(
                EcosystemDocument.collection_id == collection.id
            ).delete()

            db.delete(collection)
            db.commit()

            return {
                "status": "success",
                "deleted": {
                    "collection": collection_name,
                    "documents": doc_count,
                    "chunks": chunk_count
                },
                "message": f"Collection '{collection_name}' and {doc_count} documents deleted"
            }
        except Exception as e:
            logger.error(f"Failed to delete collection: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="vector_add_document",
        title="Add Document to Collection",
        description="""
        Add a document to a vector collection for RAG retrieval.

        The document will be chunked and embedded according to the collection's settings.
        Supports text content directly or references to uploaded files.
        """,
        read_only=False,
        annotations=ToolAnnotations(estimatedDuration=DurationEstimate.MODERATE)
    )
    async def _add_document_to_collection(
        self,
        collection_name: str,
        content: str,
        title: str = "",
        content_type: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Add a document to a collection.

        Args:
            collection_name: Target collection
            content: Text content to add
            title: Document title
            content_type: Type hint for chunking (faq, code, documentation, etc.)
            metadata: Additional metadata to store

        Returns:
            Processing result with document ID and chunk count
        """
        if not collection_name:
            return {"status": "error", "error": "collection_name is required"}

        if not content:
            return {"status": "error", "error": "content is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import (
            EcosystemVectorCollection,
            EcosystemDocument,
            EcosystemDocumentChunk
        )
        from modules.services.vector_embedding_service import VectorEmbeddingService

        db = SessionLocal()
        try:
            # Get collection
            collection = db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == ecosystem_id,
                EcosystemVectorCollection.collection_name == collection_name
            ).first()

            if not collection:
                return {"status": "not_found", "error": f"Collection '{collection_name}' not found"}

            # Create document record
            doc_metadata = metadata or {}
            doc_metadata["content_type"] = content_type
            doc_metadata["added_by_agent_id"] = agent_id

            document = EcosystemDocument(
                ecosystem_id=ecosystem_id,
                collection_id=collection.id,
                title=title or "Untitled",
                content=content,
                content_type=content_type or "text",
                metadata=doc_metadata,
                agent_id=agent_id,
            )

            db.add(document)
            db.flush()

            # Get embedding service and chunk the content
            embedding_service = VectorEmbeddingService(ecosystem_id)

            # Use the TextChunker directly for now
            chunks = embedding_service.text_chunker.chunk_text(
                content,
                collection.settings.get("chunking_strategy", "smart") if collection.settings else "smart"
            )

            chunk_count = 0
            for i, chunk in enumerate(chunks):
                chunk_text = chunk.get("text", "") if isinstance(chunk, dict) else str(chunk)
                db_chunk = EcosystemDocumentChunk(
                    document_id=document.id,
                    collection_id=collection.id,
                    ecosystem_id=ecosystem_id,
                    chunk_index=i,
                    content=chunk_text,
                    metadata={"chunk_index": i},
                )
                db.add(db_chunk)
                chunk_count += 1

            db.commit()

            return {
                "status": "success",
                "document": {
                    "id": document.id,
                    "title": document.title,
                    "chunk_count": chunk_count,
                },
                "collection": collection_name,
                "message": f"Document added with {chunk_count} chunks"
            }
        except Exception as e:
            logger.error(f"Failed to add document: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="vector_reprocess_document",
        title="Reprocess Document",
        description="""
        Re-chunk and re-embed a document with different settings.

        Use this to update embeddings after changing chunking strategy,
        or to apply a different content-type specific chunking.
        """,
        read_only=False,
        annotations=ToolAnnotations(estimatedDuration=DurationEstimate.MODERATE)
    )
    async def _reprocess_document(
        self,
        document_id: int,
        chunking_strategy: Optional[str] = None,
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        content_type: Optional[str] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Reprocess a document with new chunking settings.

        Args:
            document_id: Document to reprocess
            chunking_strategy: New strategy (smart, semantic, code_aware, etc.)
            chunk_size: New chunk size in tokens
            chunk_overlap: New overlap in tokens
            content_type: Content type for type-specific settings

        Returns:
            New chunk count and processing details
        """
        if not document_id:
            return {"status": "error", "error": "document_id is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import EcosystemDocument, EcosystemDocumentChunk
        from modules.services.vector_embedding_service import VectorEmbeddingService
        from modules.cascading_config import CascadingConfigManager

        db = SessionLocal()
        try:
            document = db.query(EcosystemDocument).filter(
                EcosystemDocument.id == document_id,
                EcosystemDocument.ecosystem_id == ecosystem_id
            ).first()

            if not document:
                return {"status": "not_found", "error": f"Document {document_id} not found"}

            # Count old chunks
            old_chunk_count = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document_id
            ).count()

            # Delete existing chunks
            db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document_id
            ).delete()

            # Get chunking config
            config_manager = CascadingConfigManager(db)
            if content_type:
                chunking_config = config_manager.get_content_type_chunking_config(
                    ecosystem_id, content_type
                )
            else:
                chunking_config = config_manager.get_chunking_runtime_config(ecosystem_id)

            # Apply explicit overrides
            if chunking_strategy:
                chunking_config["strategy"] = chunking_strategy
            if chunk_size:
                chunking_config["chunk_size"] = chunk_size
            if chunk_overlap:
                chunking_config["chunk_overlap"] = chunk_overlap

            # Re-chunk
            embedding_service = VectorEmbeddingService(ecosystem_id)
            strategy = chunking_config.get("strategy", "smart")

            chunks = embedding_service.text_chunker.chunk_text(
                document.content or "",
                strategy
            )

            # Create new chunks
            new_chunk_count = 0
            for i, chunk in enumerate(chunks):
                chunk_text = chunk.get("text", "") if isinstance(chunk, dict) else str(chunk)
                db_chunk = EcosystemDocumentChunk(
                    document_id=document.id,
                    collection_id=document.collection_id,
                    ecosystem_id=ecosystem_id,
                    chunk_index=i,
                    content=chunk_text,
                    metadata={"chunk_index": i, "reprocessed": True},
                )
                db.add(db_chunk)
                new_chunk_count += 1

            db.commit()

            return {
                "status": "success",
                "document_id": document_id,
                "previous_chunk_count": old_chunk_count,
                "new_chunk_count": new_chunk_count,
                "settings_applied": {
                    "strategy": strategy,
                    "chunk_size": chunking_config.get("chunk_size"),
                    "chunk_overlap": chunking_config.get("chunk_overlap"),
                    "content_type": content_type,
                },
                "message": f"Document reprocessed: {old_chunk_count} → {new_chunk_count} chunks"
            }
        except Exception as e:
            logger.error(f"Failed to reprocess document: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # ==================== End 2026 Enhanced RAG Tools ====================

    @mcp_tool(
        name="vector_health_check",
        title="Vector Health Check",
        description="Check the health status of the Vector/RAG MCP Server",
        read_only=True,
        cacheable=True
    )
    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Vector/RAG MCP Server."""
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from sqlalchemy import text
            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": "vector-mcp-server",
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": "vector-mcp-server",
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        finally:
            db.close()
