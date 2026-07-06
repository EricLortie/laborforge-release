"""
Vector Search Service
Handles semantic search and retrieval from vector databases.
"""

import logging
import os
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from sqlalchemy import func, tuple_
from sqlalchemy.orm import Session
from pydantic import BaseModel

from modules.models import (
    EcosystemVectorCollection, EcosystemVectorProvider,
    EcosystemDocument, EcosystemDocumentChunk
)
from modules.providers.vector_factory import VectorProviderFactory
from modules.services.vector_provider_service import VectorProviderService

logger = logging.getLogger(__name__)

class SearchResult(BaseModel):
    """Individual search result."""
    document_id: int
    chunk_id: int
    content: str
    similarity_score: float
    metadata: Dict[str, Any]
    source_document: Optional[Dict[str, Any]] = None

class SearchResponse(BaseModel):
    """Complete search response.

    ``degraded``/``errors``: a vector search that hits infrastructure
    failures (embedding provider down, collection backend unreachable)
    must say so instead of returning an empty-but-"successful" response.
    Observed live: an exhausted embedding provider made every RAG search
    return 0 results with no indication anything was wrong, which reads
    as "the corpus has nothing" to agents and smoke tests alike.
    ``degraded=True`` means at least one searched collection failed and
    results may be incomplete; ``errors`` carries the failure summaries.
    """
    query: str
    results: List[SearchResult]
    total_results: int
    search_time_ms: float
    collection_name: str
    filters_applied: Dict[str, Any]
    degraded: bool = False
    errors: List[str] = []

class VectorSearchService:
    """Handles vector search operations."""
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
    
    def search(
        self,
        query: str,
        collection_name: Optional[str] = None,
        top_k: int = 5,
        similarity_threshold: Optional[float] = None,
        filters: Optional[Dict[str, Any]] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
        include_ecosystem: bool = True
    ) -> SearchResponse:
        """Perform vector similarity search with metadata-based scoping.

        Args:
            query: Search query text
            collection_name: Optional specific collection to search
            top_k: Number of results to return
            similarity_threshold: Minimum similarity score. If None, uses model-aware default
                                  from ecosystem provider config or ProviderModel catalog.
            filters: Optional metadata filters
            agent_id: Optional agent ID for context-aware searching
            conversation_id: Optional conversation ID for scoping to specific conversation
                             (2-tier architecture: filters by document.conversation_id)
            user_id: Optional user ID for cross-conversation search
            include_ecosystem: Whether to include ecosystem-level content in results
        """
        # Resolve effective threshold if not provided
        if similarity_threshold is None:
            provider_service = VectorProviderService(self.db, self.ecosystem_id)
            similarity_threshold = provider_service.get_effective_similarity_threshold()
            logger.debug(f"Using model-aware threshold: {similarity_threshold}")

        logger.info(
            "Vector search start: ecosystem_id=%s query=%r collection=%s top_k=%s threshold=%s",
            self.ecosystem_id,
            query,
            collection_name,
            top_k,
            similarity_threshold,
        )
        start_t = time.perf_counter()
        
        try:
            # Get vector provider
            provider_result = self._get_vector_provider()
            if not provider_result:
                logger.error("No vector provider found")
                return SearchResponse(
                    query=query,
                    results=[],
                    total_results=0,
                    search_time_ms=0,
                    collection_name=collection_name or "unknown",
                    filters_applied=filters or {},
                    degraded=True,
                    errors=[f"No vector provider configured for ecosystem {self.ecosystem_id}"],
                )
            
            # Unpack provider instance and name
            provider, provider_name = provider_result
            
            # Get collections to search
            collections = self._get_collections_to_search(collection_name, agent_id)
            
            if not collections:
                logger.error(f"No vector collections found for ecosystem {self.ecosystem_id}")
                return SearchResponse(
                    query=query,
                    results=[],
                    total_results=0,
                    search_time_ms=0,
                    collection_name=collection_name or "all",
                    filters_applied=filters or {}
                )
            
            logger.debug(
                "Vector search: provider=%s collections=%s",
                provider_name,
                [c.collection_name for c in collections],
            )

            # Perform vector search across collections in parallel (provider.search is sync)
            max_workers_env = os.getenv("VECTOR_SEARCH_MAX_PARALLEL_COLLECTIONS")
            try:
                max_workers = int(max_workers_env) if max_workers_env else 4
            except Exception:
                max_workers = 4
            max_workers = max(1, min(max_workers, len(collections)))

            per_collection_k = max(1, top_k)
            all_vector_results: list[dict] = []
            collection_errors: list[str] = []

            # Build metadata filter for 2-tier collection system
            metadata_filter = self._build_scoping_filter(
                conversation_id=conversation_id,
                user_id=user_id,
                include_ecosystem=include_ecosystem
            )

            def _search_one(col):
                # Providers historically swallow failures into an empty
                # result list (logging only) so other callers don't break.
                # They record the failure on instance.last_error instead —
                # clear it before the call and read it after so this layer
                # can tell "no matches" from "search infrastructure failed".
                # The provider instance is shared across worker threads, so
                # this set/read is best-effort: attribution can race under
                # concurrency, and another thread's clear can blank an error
                # before its owner reads it. The post-pool sweep below
                # backstops the degraded signal for the common all-failed
                # case (e.g. embedding provider down).
                try:
                    provider.last_error = None
                except Exception:
                    pass
                search_results = provider.search(
                    collection_name=col.collection_name,
                    query=query,
                    top_k=per_collection_k,
                    filters=filters,
                    metadata_filter=metadata_filter
                )
                provider_error = getattr(provider, "last_error", None)
                return col, search_results, provider_error

            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {pool.submit(_search_one, c): c for c in collections}
                for fut in as_completed(futures):
                    col = futures[fut]
                    try:
                        _col, collection_results, provider_error = fut.result()
                        if provider_error:
                            collection_errors.append(f"{col.collection_name}: {provider_error}")
                        for result in collection_results:
                            result["collection_name"] = col.collection_name
                            result["collection_id"] = col.id
                        all_vector_results.extend(collection_results)
                    except Exception as e:
                        logger.warning("Vector search failed for collection %s: %s", col.collection_name, e)
                        # Don't let infrastructure failures masquerade as
                        # "no matches" — record them so the response can
                        # mark itself degraded for callers.
                        collection_errors.append(f"{col.collection_name}: {e}")

            # Backstop for the set/read race above: if every per-call read
            # missed but the provider still holds a failure after the pool
            # drained, the search was degraded.
            lingering_error = getattr(provider, "last_error", None)
            if lingering_error and not collection_errors:
                collection_errors.append(str(lingering_error))

            vector_results = all_vector_results

            logger.info(
                "Vector search raw results: ecosystem_id=%s provider=%s collections=%s results=%s",
                self.ecosystem_id,
                provider_name,
                len(collections),
                len(vector_results),
            )

            # Enrich results with database information
            enriched_results = self._enrich_search_results(vector_results)
            
            # Apply similarity threshold filtering (no per-result info logs)
            if similarity_threshold > 0:
                filtered_results = [
                    result for result in enriched_results
                    if result.similarity_score >= similarity_threshold
                ]
            else:
                filtered_results = enriched_results

            # Sort + cap to requested top_k (across all collections)
            filtered_results = sorted(filtered_results, key=lambda r: float(r.similarity_score or 0), reverse=True)
            final_results = filtered_results[:top_k]

            duration_ms = (time.perf_counter() - start_t) * 1000
            logger.info(
                "Vector search done: ecosystem_id=%s results=%s duration_ms=%.1f",
                self.ecosystem_id,
                len(final_results),
                duration_ms,
            )
            
            # Determine collection name for response
            if collection_name:
                response_collection_name = collection_name
            elif len(collections) == 1:
                response_collection_name = collections[0].collection_name
            else:
                response_collection_name = f"all ({len(collections)} collections)"

            # Emit timeline event for vector query (best-effort)
            try:
                from modules.timeline.emitters import emit_vector_event
                duration_ms = int((time.perf_counter() - start_t) * 1000)
                emit_vector_event(
                    db=self.db,
                    ecosystem_id=self.ecosystem_id,
                    agent_id=agent_id,
                    operation_type="vector_query_executed",
                    metadata={
                        "ecosystem_id": self.ecosystem_id,
                        "agent_id": agent_id,
                        "query": query,
                        "collection_name": response_collection_name,
                        "collection_ids": [c.id for c in collections],
                        "top_k": top_k,
                        "similarity_threshold": similarity_threshold,
                        "filters": filters or {},
                        "result_count": len(final_results),
                        "status": "completed",
                    },
                    duration_ms=duration_ms,
                    include_snapshot=False,
                )
            except Exception as e:
                logger.debug("Could not emit timeline event for vector query: %s", e)
            
            return SearchResponse(
                query=query,
                results=final_results,
                total_results=len(final_results),
                search_time_ms=duration_ms,
                collection_name=response_collection_name,
                filters_applied=filters or {},
                degraded=bool(collection_errors),
                errors=collection_errors[:5],
            )

        except Exception as e:
            logger.error("Vector search failed: %s", e, exc_info=True)
            return SearchResponse(
                query=query,
                results=[],
                total_results=0,
                search_time_ms=0,
                collection_name=collection_name or "unknown",
                filters_applied=filters or {},
                degraded=True,
                errors=[str(e)[:500]],
            )
    
    @staticmethod
    def _parse_vector_id(vector_id: str) -> Tuple[Optional[int], Optional[int]]:
        """Parse a provider vector id into ``(document_id, chunk_index)``.

        Supports both id formats in use:
        1. ``doc_{document_id}_chunk_{chunk_index}`` (expected format)
        2. ``chunk_{document_id}_{chunk_index}`` (actual format in use)

        Returns ``(None, None)`` when the id matches neither shape. A
        structurally-matching but non-numeric id raises (ValueError); callers
        handle that exactly as the per-result loop always has -- skip and log.
        """
        document_id = None
        chunk_index = None

        if "_chunk_" in vector_id:
            # Format 1: doc_{document_id}_chunk_{chunk_index}
            parts = vector_id.split("_chunk_")
            if len(parts) == 2:
                document_id = int(parts[0].replace("doc_", ""))
                chunk_index = int(parts[1])
        elif vector_id.startswith("chunk_") and vector_id.count("_") >= 2:
            # Format 2: chunk_{document_id}_{chunk_index}
            parts = vector_id.split("_")
            if len(parts) >= 3:
                document_id = int(parts[1])
                chunk_index = int(parts[2])

        return document_id, chunk_index

    def _batch_load_enrichment_data(
        self,
        parsed: List[Tuple[int, Dict[str, Any], int, int]],
    ) -> Tuple[
        Dict[Tuple[int, int], EcosystemDocumentChunk],
        Dict[int, EcosystemDocument],
        Dict[int, EcosystemVectorCollection],
        Dict[int, int],
    ]:
        """Batch-load everything ``_enrich_search_results`` needs per result.

        Replaces the per-result N+1 (primary chunk + document + collection +
        previous/next neighbour chunk + a per-document COUNT, once per result)
        with a fixed handful of ``IN (...)`` queries, independent of the number
        of results. This is the hot path behind ``rag_search_content``; under
        the ~724-doc convergence load the per-result lookups ran synchronously
        on the mcp-content event loop (2026-06-13/14 forensics).

        Returns four lookups keyed for O(1) access during assembly:
        - chunks by ``(document_id, chunk_index)`` (primary chunks + neighbours)
        - documents by id
        - collections by id
        - total chunk count by document id
        """
        chunk_by_key: Dict[Tuple[int, int], EcosystemDocumentChunk] = {}
        doc_by_id: Dict[int, EcosystemDocument] = {}
        coll_by_id: Dict[int, EcosystemVectorCollection] = {}
        total_chunks_by_doc: Dict[int, int] = {}

        if not parsed:
            return chunk_by_key, doc_by_id, coll_by_id, total_chunks_by_doc

        document_ids = set()
        # Each result needs its primary chunk plus the two neighbours, keyed on
        # (document_id, chunk_index) so neighbours never bleed across documents
        # that both number their chunks from 0.
        chunk_keys = set()
        for _i, _result, document_id, chunk_index in parsed:
            document_ids.add(document_id)
            chunk_keys.add((document_id, chunk_index))
            chunk_keys.add((document_id, chunk_index - 1))
            chunk_keys.add((document_id, chunk_index + 1))

        # One query for every primary + neighbour chunk.
        chunk_rows = self.db.query(EcosystemDocumentChunk).filter(
            tuple_(
                EcosystemDocumentChunk.document_id,
                EcosystemDocumentChunk.chunk_index,
            ).in_(list(chunk_keys))
        ).order_by(
            EcosystemDocumentChunk.document_id,
            EcosystemDocumentChunk.chunk_index,
            EcosystemDocumentChunk.id,
        ).all()
        for chunk in chunk_rows:
            key = (chunk.document_id, chunk.chunk_index)
            # Keep the first row per key (lowest id) to mirror ``.first()``.
            if key not in chunk_by_key:
                chunk_by_key[key] = chunk

        # One grouped query for the per-document chunk totals (replaces the
        # per-result COUNT). count(id) == count(*) since id is a non-null PK.
        count_rows = self.db.query(
            EcosystemDocumentChunk.document_id,
            func.count(EcosystemDocumentChunk.id),
        ).filter(
            EcosystemDocumentChunk.document_id.in_(document_ids)
        ).group_by(EcosystemDocumentChunk.document_id).all()
        for doc_id, chunk_count in count_rows:
            total_chunks_by_doc[doc_id] = chunk_count

        # One query for the documents.
        doc_rows = self.db.query(EcosystemDocument).filter(
            EcosystemDocument.id.in_(document_ids)
        ).all()
        for document in doc_rows:
            if document.id not in doc_by_id:
                doc_by_id[document.id] = document

        # One query for the collections referenced by the primary chunks.
        collection_ids = set()
        for _i, _result, document_id, chunk_index in parsed:
            chunk = chunk_by_key.get((document_id, chunk_index))
            if chunk is not None and chunk.collection_id is not None:
                collection_ids.add(chunk.collection_id)
        if collection_ids:
            coll_rows = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.id.in_(collection_ids)
            ).all()
            for collection in coll_rows:
                if collection.id not in coll_by_id:
                    coll_by_id[collection.id] = collection

        return chunk_by_key, doc_by_id, coll_by_id, total_chunks_by_doc

    def _enrich_search_results(self, vector_results: List[Dict[str, Any]]) -> List[SearchResult]:
        """Enrich vector search results with comprehensive metadata for LLMs.

        Hot path behind ``rag_search_content``. The per-result chunk / document
        / collection / neighbour-chunk lookups are batched into a fixed handful
        of ``IN (...)`` queries up front (see ``_batch_load_enrichment_data``);
        the per-result assembly below only reads from the pre-loaded maps. Output
        is identical to the prior per-result implementation -- same SearchResult
        objects, ordering, neighbour expansion, and skip behaviour.
        """
        enriched_results = []

        logger.info(f"Enriching {len(vector_results)} vector search results")

        # Pass 1: parse every vector id (no DB). Mirrors the prior loop's skips
        # exactly -- a structurally-unparseable id is a clean WARN+skip, and a
        # non-numeric id raises and is caught as an enrichment error.
        parsed: List[Tuple[int, Dict[str, Any], int, int]] = []
        for i, result in enumerate(vector_results):
            try:
                vector_id = result.get("id", "")
                document_id, chunk_index = self._parse_vector_id(vector_id)
                if document_id is None or chunk_index is None:
                    logger.warning(f"Could not parse vector_id: {vector_id} - skipping result")
                    continue
                parsed.append((i, result, document_id, chunk_index))
            except Exception as e:
                logger.error(f"Error enriching search result {i}: {e}")
                continue

        # Pass 2: batch-load all chunk / document / collection / count data.
        chunk_by_key, doc_by_id, coll_by_id, total_chunks_by_doc = (
            self._batch_load_enrichment_data(parsed)
        )

        # Pass 3: assemble results in original order. The body below is identical
        # to the prior per-result version; only the DB lookups became map reads.
        for i, result, document_id, chunk_index in parsed:
            try:
                # Get chunk from the pre-loaded batch
                chunk = chunk_by_key.get((document_id, chunk_index))

                if chunk:
                    # Get document information with enhanced metadata
                    document = doc_by_id.get(document_id)

                    # Get collection information for context
                    collection = coll_by_id.get(chunk.collection_id)

                    # Get surrounding chunks for context (previous and next)
                    previous_chunk = chunk_by_key.get((document_id, chunk_index - 1))

                    next_chunk = chunk_by_key.get((document_id, chunk_index + 1))

                    # Get total chunk count for this document (batched per doc)
                    total_chunks = total_chunks_by_doc.get(document_id, 0)

                    # Use the similarity score calculated by the provider
                    similarity_score = result.get("similarity_score", 0.5)
                    distance_metric = result.get("distance_metric", "unknown")
                    raw_distance = result.get("distance", 0.0)

                    # Create comprehensive metadata for LLMs
                    enhanced_metadata = {
                        # Basic chunk info
                        "chunk_id": chunk.id,
                        "chunk_index": chunk.chunk_index,
                        "total_chunks_in_document": total_chunks,
                        "chunk_position": f"{chunk_index + 1} of {total_chunks}",
                        
                        # Content positioning
                        "start_token": chunk.start_token,
                        "end_token": chunk.end_token,
                        "tokens_used": chunk.tokens_used,
                        "chunk_type": chunk.chunk_type,
                        
                        # Document context
                        "document_id": document_id,
                        "document_title": document.title or document.filename,
                        "document_author": document.author,
                        "document_source": document.source_url,
                        "document_mime_type": document.mime_type,
                        "document_file_size_bytes": document.file_size_bytes,
                        "document_uploaded_at": document.uploaded_at.isoformat() if document.uploaded_at else None,
                        "document_processed_at": document.processed_at.isoformat() if document.processed_at else None,
                        
                        # Collection context
                        "collection_id": collection.id if collection else None,
                        "collection_name": collection.collection_name if collection else None,
                        "collection_embedding_dimension": collection.embedding_dimension if collection else None,
                        "collection_distance_metric": collection.distance_metric if collection else None,
                        "collection_is_agent_specific": collection.is_agent_specific if collection else None,
                        "collection_agent_id": collection.agent_id if collection else None,
                        
                        # Ecosystem context
                        "ecosystem_id": document.ecosystem_id if document else None,
                        
                        # Chunk relationships
                        "previous_chunk_index": previous_chunk.chunk_index if previous_chunk else None,
                        "previous_chunk_id": previous_chunk.id if previous_chunk else None,
                        "next_chunk_index": next_chunk.chunk_index if next_chunk else None,
                        "next_chunk_id": next_chunk.id if next_chunk else None,
                        
                        # Search context
                        "search_similarity_score": similarity_score,
                        "search_distance_metric": distance_metric,
                        "search_raw_distance": raw_distance,
                        
                        # Quality metrics
                        "chunk_quality_score": chunk.chunk_quality_score,
                        "chunk_semantic_hash": chunk.semantic_hash,
                        
                        # Additional document metadata
                        "document_language": getattr(document, 'language', None),
                        "document_reading_level": getattr(document, 'reading_level', None),
                        "document_content_type": getattr(document, 'content_type', None),
                        "document_tags": getattr(document, 'tags', []),
                        
                        # Navigation helpers for LLMs
                        "can_navigate_previous": previous_chunk is not None,
                        "can_navigate_next": next_chunk is not None,
                        "chunk_percentage": (chunk_index + 1) / total_chunks if total_chunks > 0 else 0,
                        
                        # LLM tool use helpers
                        "llm_tool_suggestions": [
                            "get_document_content",
                            "get_adjacent_chunks", 
                            "get_document_metadata",
                            "search_similar_chunks",
                            "get_collection_info"
                        ]
                    }
                    
                    # Create search result with comprehensive metadata
                    search_result = SearchResult(
                        document_id=document_id,
                        chunk_id=chunk.id,
                        content=result.get("content", ""),
                        similarity_score=similarity_score,
                        metadata=enhanced_metadata,
                        source_document={
                            "id": document.id if document else None,
                            "filename": document.filename if document else None,
                            "title": document.title if document else None,
                            "author": document.author if document.author else None,
                            "uploaded_at": document.uploaded_at.isoformat() if document and document.uploaded_at else None,
                            "source_url": document.source_url if document else None,
                            "mime_type": document.mime_type if document else None,
                            "file_size_bytes": document.file_size_bytes if document else None,
                            "total_chunks": total_chunks,
                            "total_tokens": document.total_tokens if document else None,
                            "embedding_model": document.embedding_model_used if document else None,
                            "language": getattr(document, 'language', None),
                            "reading_level": getattr(document, 'reading_level', None),
                            "content_type": getattr(document, 'content_type', None),
                            "tags": getattr(document, 'tags', [])
                        } if document else None
                    )
                    
                    enriched_results.append(search_result)
                else:
                    logger.warning(f"Chunk not found in database: document_id={document_id}, chunk_index={chunk_index}")
            except Exception as e:
                logger.error(f"Error enriching search result {i}: {e}")
                continue

        logger.info(f"Successfully enriched {len(enriched_results)} out of {len(vector_results)} search results")

        # Log all similarity scores for debugging
        if enriched_results:
            scores = [result.similarity_score for result in enriched_results]
            logger.info(f"All similarity scores: {scores}")
            logger.info(f"Score range: min={min(scores)}, max={max(scores)}, avg={sum(scores)/len(scores):.3f}")

        return enriched_results
    
    def search_across_collections(
        self,
        query: str,
        collection_names: Optional[List[str]] = None,
        top_k: int = 5,
        similarity_threshold: Optional[float] = None,
        filters: Optional[Dict[str, Any]] = None,
        agent_id: Optional[int] = None
    ) -> List[SearchResponse]:
        """Search across multiple collections."""
        
        if not collection_names:
            # Get all collections for ecosystem
            collections = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id
            ).all()
            collection_names = [col.collection_name for col in collections]
        
        results = []
        for collection_name in collection_names:
            try:
                result = self.search(
                    query=query,
                    collection_name=collection_name,
                    top_k=top_k,
                    similarity_threshold=similarity_threshold,
                    filters=filters,
                    agent_id=agent_id
                )
                results.append(result)
            except Exception as e:
                logger.error(f"Search failed for collection {collection_name}: {e}")
                continue
        
        return results
    
    def get_similar_documents(
        self,
        document_id: int,
        top_k: int = 5,
        similarity_threshold: Optional[float] = None
    ) -> List[SearchResult]:
        """Find documents similar to a given document."""
        
        try:
            # Get document chunks
            chunks = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document_id
            ).all()
            
            if not chunks:
                return []
            
            # Use the first chunk as query
            query_chunk = chunks[0]
            
            # Get collection
            collection = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.id == query_chunk.collection_id
            ).first()
            
            if not collection:
                return []
            
            # Get provider
            provider = self.db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.id == collection.provider_id
            ).first()
            
            if not provider:
                return []
            
            # Search using chunk content
            vector_provider = VectorProviderFactory.get_provider(
                provider.provider_name,
                self.ecosystem_id,
                provider.connection_config
            )
            
            vector_results = vector_provider.search(
                collection_name=collection.collection_name,
                query=query_chunk.content,
                top_k=top_k * 2,  # Get more results to filter
                filters={"document_id": {"$ne": document_id}}  # Exclude same document
            )
            
            # Enrich and filter results
            enriched_results = self._enrich_search_results(vector_results)
            filtered_results = [
                result for result in enriched_results
                if result.similarity_score >= similarity_threshold
            ]
            
            return filtered_results[:top_k]
            
        except Exception as e:
            logger.error(f"Error finding similar documents: {e}")
            return []
    
    def get_similar_chunks(
        self,
        chunk_id: int,
        top_k: int = 5,
        similarity_threshold: float = 0.3
    ) -> List[SearchResult]:
        """Find chunks similar to a specific chunk for LLM exploration."""
        try:
            # Get the target chunk
            chunk = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.id == chunk_id
            ).first()
            
            if not chunk:
                logger.warning(f"Chunk {chunk_id} not found")
                return []
            
            # Get the document and collection
            document = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.id == chunk.document_id
            ).first()
            
            if not document:
                logger.warning(f"Document {chunk.document_id} not found for chunk {chunk_id}")
                return []
            
            # Get the collection
            collection = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.id == chunk.collection_id
            ).first()
            
            if not collection:
                logger.warning(f"Collection {chunk.collection_id} not found for chunk {chunk_id}")
                return []
            
            # Get the vector provider
            provider_result = self._get_vector_provider()
            if not provider_result:
                logger.error("No vector provider found for similar chunks search")
                return []
            
            provider, provider_name = provider_result
            
            # Search for similar chunks using the chunk's content as query
            logger.info(f"Searching for chunks similar to chunk {chunk_id} in collection {collection.collection_name}")
            
            vector_results = provider.search(
                collection_name=collection.collection_name,
                query=chunk.content,
                top_k=top_k * 2,  # Get more results to filter
                filters={"chunk_id": {"$ne": chunk_id}}  # Exclude the query chunk itself
            )
            
            # Enrich the results
            enriched_results = self._enrich_search_results(vector_results)
            
            # Apply similarity threshold and limit results
            filtered_results = [
                result for result in enriched_results
                if result.similarity_score >= similarity_threshold
            ]
            
            # Sort by similarity score and limit to top_k
            filtered_results.sort(key=lambda x: x.similarity_score, reverse=True)
            final_results = filtered_results[:top_k]
            
            logger.info(f"Found {len(final_results)} similar chunks for chunk {chunk_id}")
            return final_results
            
        except Exception as e:
            logger.error(f"Error finding similar chunks: {e}")
            return []
    
    def get_collection_stats(self, collection_name: str = "default") -> Dict[str, Any]:
        """Get statistics for a collection."""
        try:
            collection = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
                EcosystemVectorCollection.collection_name == collection_name
            ).first()
            
            if not collection:
                return {}
            
            # Get document count
            document_count = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.collection_id == collection.id
            ).count()
            
            # Get chunk count
            chunk_count = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.collection_id == collection.id
            ).count()
            
            # Get total tokens
            total_tokens = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.collection_id == collection.id
            ).with_entities(
                EcosystemDocument.total_tokens
            ).scalar() or 0
            
            return {
                "collection_name": collection_name,
                "document_count": document_count,
                "chunk_count": chunk_count,
                "total_tokens": total_tokens,
                "storage_size_bytes": collection.storage_size_bytes,
                "embedding_dimension": collection.embedding_dimension,
                "distance_metric": collection.distance_metric,
                "index_type": collection.index_type
            }
            
        except Exception as e:
            logger.error(f"Error getting collection stats: {e}")
            return {}
    
    def delete_document_from_index(self, document_id: int) -> bool:
        """Delete a document and its chunks from vector index."""
        try:
            # Get document
            document = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.id == document_id,
                EcosystemDocument.ecosystem_id == self.ecosystem_id
            ).first()
            
            if not document:
                return False
            
            # IMPORTANT: First, update any Content records that reference this document
            # This prevents foreign key constraint violations
            from modules.models import Content
            content_records = self.db.query(Content).filter(
                Content.vector_document_id == document_id
            ).all()
            
            for content in content_records:
                # Reset vector processing status and remove references
                content.vector_processing_status = 'not_started'
                content.vector_document_id = None
                content.vector_collection_id = None
                content.vector_processed_at = None
                content.vector_processing_error = None
                logger.info(f"Updated Content record {content.id} to remove vector document reference")
            
            # Get chunks
            chunks = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document_id
            ).all()
            
            if not chunks:
                logger.info(f"No chunks found for document {document_id}")
            else:
                # Get collection
                collection = self.db.query(EcosystemVectorCollection).filter(
                    EcosystemVectorCollection.id == document.collection_id
                ).first()
                
                if not collection:
                    logger.warning(f"Collection {document.collection_id} not found for document {document_id}")
                else:
                    # Get provider
                    provider = self.db.query(EcosystemVectorProvider).filter(
                        EcosystemVectorProvider.id == collection.provider_id
                    ).first()
                    
                    if not provider:
                        logger.warning(f"Provider {collection.provider_id} not found for collection {collection.id}")
                    else:
                        # Delete from vector database
                        vector_provider = VectorProviderFactory.get_provider(
                            provider.provider_name,
                            self.ecosystem_id,
                            provider.connection_config
                        )
                        
                        # Prepare vector IDs for deletion
                        vector_ids = []
                        for chunk in chunks:
                            if chunk.vector_id:
                                vector_ids.append(chunk.vector_id)
                        
                        if vector_ids:
                            success = vector_provider.delete_documents(
                                collection_name=collection.collection_name,
                                document_ids=vector_ids
                            )
                            
                            if not success:
                                logger.error("Failed to delete from vector database")
                                return False
                            else:
                                logger.info(f"Deleted {len(vector_ids)} vectors from collection {collection.collection_name}")
                
                # Delete chunks from database
                for chunk in chunks:
                    self.db.delete(chunk)
                logger.info(f"Deleted {len(chunks)} chunks from database")
            
            # Delete document
            self.db.delete(document)
            self.db.commit()
            
            logger.info(f"Successfully deleted document {document_id} from index")
            return True
            
        except Exception as e:
            logger.error(f"Error deleting document from index: {e}")
            self.db.rollback()
            return False
    
    async def delete_document_and_content(self, document_id: int) -> bool:
        """Delete both the vector document AND the original content file."""
        try:
            # Get document
            document = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.id == document_id,
                EcosystemDocument.ecosystem_id == self.ecosystem_id
            ).first()
            
            if not document:
                return False
            
            # Get associated content records
            from modules.models import Content
            content_records = self.db.query(Content).filter(
                Content.vector_document_id == document_id
            ).all()
            
            # Delete content records (this will also delete the actual files from storage)
            for content in content_records:
                try:
                    # Remove the actual file from storage provider
                    from modules.services.file_storage_service import FileStorageService
                    storage_service = FileStorageService(self.db, self.ecosystem_id)
                    
                    # Delete file from storage (content.path is now a storage key)
                    if await storage_service.delete_file_by_key(content.path):
                        logger.info(f"Deleted file from storage: {content.path}")
                    else:
                        logger.warning(f"Failed to delete file from storage: {content.path}")
                    
                    # Delete the content record
                    self.db.delete(content)
                    logger.info(f"Deleted content record {content.id}")
                except Exception as e:
                    logger.warning(f"Failed to delete content {content.id}: {e}")
            
            # Now delete the vector document (this will handle chunks and vector DB cleanup)
            return self.delete_document_from_index(document_id)
            
        except Exception as e:
            logger.error(f"Error deleting document and content: {e}")
            self.db.rollback()
            return False
    
    def _get_collections_to_search(
        self,
        collection_name: Optional[str] = None,
        agent_id: Optional[int] = None,
        include_partner_ecosystems: bool = True
    ) -> List[EcosystemVectorCollection]:
        """Get collections to search based on parameters.

        2-tier architecture: Only two collection types exist:
        - Ecosystem collections: is_agent_specific=False
        - Agent collections: is_agent_specific=True, agent_id=<id>

        Conversation-specific filtering now happens via metadata_filter on document.conversation_id.

        Cross-ecosystem content partnerships:
        If include_partner_ecosystems=True, also searches ecosystem-wide collections
        from ecosystems listed in the current ecosystem's content_partner_ecosystems field.
        """
        from modules.models import Ecosystem

        try:
            # Get ecosystem IDs to search (current + partners)
            ecosystem_ids_to_search = [self.ecosystem_id]

            if include_partner_ecosystems:
                # Look up current ecosystem's content partners
                current_ecosystem = self.db.query(Ecosystem).filter(
                    Ecosystem.id == self.ecosystem_id
                ).first()

                if current_ecosystem and current_ecosystem.content_partner_ecosystems:
                    # Resolve partner ecosystem slugs to IDs
                    partner_ecosystems = self.db.query(Ecosystem).filter(
                        Ecosystem.slug.in_(current_ecosystem.content_partner_ecosystems)
                    ).all()

                    partner_ids = [e.id for e in partner_ecosystems]
                    ecosystem_ids_to_search.extend(partner_ids)

                    if partner_ids:
                        partner_slugs = [e.slug for e in partner_ecosystems]
                        logger.info(f"Including content from partner ecosystems: {partner_slugs}")

            # Build base query for all relevant ecosystems
            query = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id.in_(ecosystem_ids_to_search)
            )

            # Filter by specific collection name if provided
            if collection_name:
                query = query.filter(EcosystemVectorCollection.collection_name == collection_name)
            elif agent_id:
                # Agent context: search agent-specific (only current ecosystem) + ecosystem-wide collections (all partners)
                query = query.filter(
                    ((EcosystemVectorCollection.agent_id == agent_id) &
                     (EcosystemVectorCollection.ecosystem_id == self.ecosystem_id)) |
                    (EcosystemVectorCollection.is_agent_specific == False)
                )
                logger.debug(f"Agent context: searching agent-specific (agent_id={agent_id}) + ecosystem-wide collections from {len(ecosystem_ids_to_search)} ecosystems")
            else:
                # No agent context: search ONLY ecosystem-wide collections (from all ecosystems)
                query = query.filter(EcosystemVectorCollection.is_agent_specific == False)
                logger.info(f"No agent context provided, searching ecosystem-wide collections from {len(ecosystem_ids_to_search)} ecosystems")

            collections = query.all()

            if collections:
                collection_names = [c.collection_name for c in collections]
                logger.info(f"Found {len(collections)} collections to search: {collection_names}")
                return collections
            else:
                logger.warning(f"No collections found for ecosystem {self.ecosystem_id} (including {len(ecosystem_ids_to_search) - 1} partners)")
                return []

        except Exception as e:
            logger.error(f"Error getting collections to search: {e}")
            return []

    def _build_scoping_filter(
        self,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
        include_ecosystem: bool = True
    ) -> Optional[Dict[str, Any]]:
        """Build metadata filter for 2-tier collection scoping.

        Args:
            conversation_id: If provided, includes documents from this conversation
                             plus agent/ecosystem-visible content
            user_id: If provided, includes all documents uploaded by this user
                     (cross-conversation search)
            include_ecosystem: Whether to include ecosystem-level content

        Returns:
            Metadata filter dict compatible with ChromaDB/PGVector, or None
        """
        if not conversation_id and not user_id:
            # No scoping needed - return None to search all
            return None

        if user_id and not conversation_id:
            # Cross-conversation search: all user's uploads
            return {"user_id": user_id}

        if conversation_id:
            # Conversation context: this conversation's uploads + agent/ecosystem content
            if include_ecosystem:
                return {
                    "$or": [
                        {"conversation_id": conversation_id},
                        {"visibility": {"$in": ["agent", "ecosystem"]}}
                    ]
                }
            else:
                # Only conversation-specific content
                return {"conversation_id": conversation_id}

        return None
    
    def _get_collection_by_name(self, collection_name: str) -> Optional[EcosystemVectorCollection]:
        """Get a collection by name for the current ecosystem."""
        try:
            collection = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
                EcosystemVectorCollection.collection_name == collection_name
            ).first()
            
            if collection:
                logger.info(f"Found collection '{collection_name}' (ID: {collection.id})")
                return collection
            else:
                logger.warning(f"Collection '{collection_name}' not found for ecosystem {self.ecosystem_id}")
                return None
                
        except Exception as e:
            logger.error(f"Error getting collection by name '{collection_name}': {e}")
            return None
    
    def _get_or_create_collection(self) -> Optional[EcosystemVectorCollection]:
        """Get the first available collection for the ecosystem."""
        try:
            # Get the first available collection
            collection = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id
            ).first()
            
            if collection:
                logger.info(f"Using collection '{collection.collection_name}' (ID: {collection.id})")
                return collection
            
            logger.warning(f"No collections found for ecosystem {self.ecosystem_id}")
            return None
            
        except Exception as e:
            logger.error(f"Error getting collection: {e}")
            return None
    
    def _get_vector_provider(self) -> Optional[Tuple[Any, str]]:
        """Get the vector provider for the current ecosystem and return (provider_instance, provider_name)."""
        try:
            from modules.services.vector_provider_service import VectorProviderService
            
            # Use centralized service for provider lookup
            vector_service = VectorProviderService(self.db, self.ecosystem_id)
            provider_record = vector_service.get_active_provider()
            
            if not provider_record:
                logger.error(f"No vector provider found for ecosystem {self.ecosystem_id}")
                return None
            
            # Create provider instance
            vector_provider = vector_service.get_provider_instance(provider_record)
            
            # Return both the provider instance and the provider name from the database record
            return (vector_provider, provider_record.provider_name)
            
        except Exception as e:
            logger.error(f"Error getting vector provider: {e}")
            return None 

    def get_similarity_threshold_guidance(self) -> Dict[str, Any]:
        """Get guidance on appropriate similarity thresholds for the collections being searched."""
        try:
            collections = self._get_collections_to_search()
            if not collections:
                return {"error": "No collections found"}
            
            # Get the primary distance metric (use the first collection's metric)
            primary_collection = collections[0]
            distance_metric = primary_collection.distance_metric or "cosine"
            
            # Get provider to access threshold guidance
            provider_result = self._get_vector_provider()
            if not provider_result:
                return {"error": "No vector provider found"}
            
            provider, provider_name = provider_result
            
            # Get threshold guidance from provider
            guidance = provider.get_similarity_threshold_guidance(distance_metric)
            
            # Add collection-specific information
            guidance.update({
                "collections_searched": len(collections),
                "primary_collection": primary_collection.collection_name,
                "distance_metric": distance_metric,
                "provider": provider_name
            })
            
            return guidance
            
        except Exception as e:
            logger.error(f"Error getting similarity threshold guidance: {e}")
            return {"error": f"Failed to get guidance: {str(e)}"}

    async def enhanced_search(
        self,
        query: str,
        collection_name: Optional[str] = None,
        top_k: int = 5,
        similarity_threshold: Optional[float] = None,
        filters: Optional[Dict[str, Any]] = None,
        agent_id: Optional[int] = None,
        enable_enhancements: bool = True,
        enable_hybrid: Optional[bool] = None,
        enable_reranking: Optional[bool] = None,
        enable_expansion: Optional[bool] = None,
        enable_multi_hop: Optional[bool] = None,
        skip_cache: bool = False,
    ) -> SearchResponse:
        """
        Perform enhanced RAG search with optional advanced capabilities.

        This method delegates to RAGEnhancementService when enhancements are enabled,
        providing hybrid search, reranking, query expansion, and multi-hop decomposition.

        Falls back to standard search() on any error (graceful degradation).

        Args:
            query: Search query text
            collection_name: Optional specific collection to search
            top_k: Number of results to return
            similarity_threshold: Minimum similarity score threshold
            filters: Optional metadata filters
            agent_id: Optional agent ID for context
            enable_enhancements: Master toggle for all enhancements
            enable_hybrid: Override for hybrid search (BM25 + vector)
            enable_reranking: Override for LLM-based reranking
            enable_expansion: Override for query expansion
            enable_multi_hop: Override for multi-hop decomposition
            skip_cache: Skip cache lookup

        Returns:
            SearchResponse with results
        """
        if not enable_enhancements:
            # Use standard search
            return self.search(
                query=query,
                collection_name=collection_name,
                top_k=top_k,
                similarity_threshold=similarity_threshold,
                filters=filters,
                agent_id=agent_id,
            )

        try:
            from modules.services.rag_enhancement_service import RAGEnhancementService

            # Create enhancement service
            enhancement_service = RAGEnhancementService(
                db=self.db,
                ecosystem_id=self.ecosystem_id,
            )

            # Create a search function to pass to the enhancement service
            def vector_search_func(
                query: str,
                collection_name: Optional[str],
                top_k: int,
                similarity_threshold: float,
                filters: Optional[Dict[str, Any]],
                agent_id: Optional[int],
            ):
                return self.search(
                    query=query,
                    collection_name=collection_name,
                    top_k=top_k,
                    similarity_threshold=similarity_threshold,
                    filters=filters,
                    agent_id=agent_id,
                )

            # Perform enhanced search
            enhanced_response = await enhancement_service.enhanced_search(
                query=query,
                top_k=top_k,
                collection_name=collection_name,
                filters=filters,
                agent_id=agent_id,
                enable_hybrid=enable_hybrid,
                enable_reranking=enable_reranking,
                enable_expansion=enable_expansion,
                enable_multi_hop=enable_multi_hop,
                skip_cache=skip_cache,
                vector_search_func=vector_search_func,
            )

            # Convert enhanced response to SearchResponse
            results = []
            for r in enhanced_response.results:
                results.append(SearchResult(
                    document_id=r.document_id,
                    chunk_id=r.chunk_id,
                    content=r.content,
                    similarity_score=r.final_score,
                    metadata={
                        **r.metadata,
                        "original_similarity_score": r.similarity_score,
                        "bm25_score": r.bm25_score,
                        "rerank_score": r.rerank_score,
                        "rank": r.rank,
                    },
                ))

            return SearchResponse(
                query=query,
                results=results,
                total_results=enhanced_response.total_results,
                search_time_ms=enhanced_response.search_time_ms,
                collection_name=enhanced_response.collection_name,
                filters_applied={
                    **(enhanced_response.filters_applied or {}),
                    "enhancements_applied": enhanced_response.enhancements_applied,
                    "cache_hit": enhanced_response.cache_hit,
                    "sub_queries_executed": enhanced_response.sub_queries_executed,
                    "expanded_queries": enhanced_response.expanded_queries,
                },
            )

        except Exception as e:
            logger.warning(
                "Enhanced search failed, falling back to standard search: %s",
                e
            )
            # Graceful fallback to standard search
            return self.search(
                query=query,
                collection_name=collection_name,
                top_k=top_k,
                similarity_threshold=similarity_threshold,
                filters=filters,
                agent_id=agent_id,
            ) 