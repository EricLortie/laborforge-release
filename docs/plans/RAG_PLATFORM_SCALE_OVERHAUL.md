# RAG 2026 Feature Enablement Plan

## Executive Summary

Enable advanced RAG capabilities for agents without changing the secure per-ecosystem architecture. The backend services already exist - they just need to be exposed via MCP tools and tuned to 2026 best practices.

**What we're NOT changing:**
- Per-ecosystem vector provider isolation (BYOD architecture)
- Security model (tenants control their own storage)
- Collection-per-ecosystem ownership model

**What we're adding:**
- Agent tools for collection management within their ecosystem
- Enhanced RAG search with hybrid/reranking/expansion
- Content-type specific chunking
- Tuned defaults based on 2026 research

**Timeline:** 1-2 weeks
**Risk Level:** Low (additive changes only)

---

## Current State

### Backend Services (Already Implemented)

| Service | Status | Exposed to Agents |
|---------|--------|-------------------|
| `RAGEnhancementService` | ✅ Complete | ❌ Not exposed |
| `RerankerService` | ✅ Complete | ❌ Not exposed |
| `QueryExpansionService` | ✅ Complete | ❌ Not exposed |
| `QueryDecompositionService` | ✅ Complete | ❌ Not exposed |
| `BM25SearchService` | ✅ Complete | ❌ Not exposed |
| `RAGQueryCache` | ✅ Complete | ❌ Not exposed |
| `HierarchicalRetrievalService` | ✅ Complete | ❌ Not exposed |
| `VectorSearchService` | ✅ Complete | ✅ Basic only |

### Vector MCP Tools (Currently Available)

| Tool | Type | Description |
|------|------|-------------|
| `vector_search_documents` | Read | Basic vector search |
| `vector_list_collections` | Read | List collections |
| `vector_get_similar_documents` | Read | Find similar docs |
| `vector_get_collection_stats` | Read | Collection stats |
| `vector_list_documents` | Read | List documents |

### What's Missing

| Category | Missing Capability |
|----------|-------------------|
| **Search** | Enhanced search with hybrid/rerank/expansion |
| **Collections** | Create, update, delete collections |
| **Documents** | Move, reprocess, delete documents |
| **Chunking** | Per-collection and per-content-type settings |
| **Organization** | Workspaces/tags within collections |

---

## Phase 1: Chunking Optimization (Day 1-2)

### 1.1 Update Default Chunk Settings

**File:** `imports/packages/platform/ecosystems/admin/ecosystem.yaml`

```yaml
chunk_settings:
  # 2026 optimal: 256-384 for precision, up to 512 for narrative
  chunk_size: 384              # Down from 512
  chunk_overlap: 60            # ~15% overlap
  min_chunk_size: 200          # Allow smaller for fact-dense
  max_chunk_size: 768          # Reduced from 1024
  default_strategy: "smart"
  adaptive_thresholds: true
  force_major_heading_breaks: true
  break_threshold_ratio: 0.6

  # Content-type specific overrides
  content_type_chunking:
    faq:
      chunk_size: 128
      chunk_overlap: 20
      strategy: "paragraph"
    api_reference:
      chunk_size: 256
      chunk_overlap: 40
      strategy: "semantic"
    code:
      chunk_size: 512
      chunk_overlap: 80
      strategy: "code_aware"
    documentation:
      chunk_size: 384
      chunk_overlap: 60
      strategy: "semantic"
    narrative:
      chunk_size: 512
      chunk_overlap: 80
      strategy: "semantic"
    research_papers:
      chunk_size: 384
      chunk_overlap: 60
      strategy: "semantic"
```

### 1.2 Implement Content-Type Chunking Resolution

**File:** `modules/cascading_config.py`

Add method:

```python
def get_content_type_chunking_config(
    self,
    ecosystem_id: int,
    content_type: str
) -> Dict[str, Any]:
    """
    Get chunking config for a specific content type.

    Resolution order:
    1. Ecosystem content_type_chunking override
    2. Admin ecosystem content_type_chunking
    3. Ecosystem default chunk_settings
    4. System defaults
    """
    # Get base chunking config
    base = self.get_chunking_runtime_config(ecosystem_id)

    # Check for content-type override
    type_overrides = base.get('content_type_chunking', {})
    if content_type in type_overrides:
        override = type_overrides[content_type]
        return {
            'chunk_size': override.get('chunk_size', base.get('chunk_size', 384)),
            'chunk_overlap': override.get('chunk_overlap', base.get('chunk_overlap', 60)),
            'strategy': override.get('strategy', base.get('default_strategy', 'smart')),
            'min_chunk_size': override.get('min_chunk_size', base.get('min_chunk_size', 200)),
            'max_chunk_size': override.get('max_chunk_size', base.get('max_chunk_size', 768)),
        }

    return base
```

### 1.3 Update VectorEmbeddingService

**File:** `modules/services/vector_embedding_service.py`

Modify `process_file` to use content-type chunking:

```python
async def process_file(
    self,
    file_path: str,
    collection_id: int,
    content_type: str = None,
    chunking_override: Dict[str, Any] = None,
    **kwargs
) -> ProcessingResult:
    """Process a file with content-type aware chunking."""

    # Detect content type if not provided
    if not content_type:
        content_type = self._detect_content_type(file_path)

    # Get chunking config (override > content-type > default)
    if chunking_override:
        chunking_config = chunking_override
    else:
        config_manager = CascadingConfigManager(self.db)
        chunking_config = config_manager.get_content_type_chunking_config(
            self.ecosystem_id,
            content_type
        )

    # Process with resolved config
    return await self._process_with_config(file_path, collection_id, chunking_config, **kwargs)
```

---

## Phase 2: Enhanced RAG Search Tool (Day 3-4)

### 2.1 Add Enhanced Search MCP Tool

**File:** `modules/mcp_servers/vector/server.py`

```python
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
    annotations={"duration_estimate": DurationEstimate.MODERATE}
)
async def _enhanced_search(
    self,
    query: str,
    collection_name: Optional[str] = None,
    top_k: int = 5,
    # Feature toggles (all default to ecosystem settings)
    use_hybrid_search: Optional[bool] = None,
    use_query_expansion: Optional[bool] = None,
    use_reranking: Optional[bool] = None,
    use_multi_hop: Optional[bool] = None,
    # Advanced options
    similarity_threshold: float = 0.5,
    include_system_content: bool = True,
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
        include_system_content: Include platform documentation

    Returns:
        Enhanced search results with scoring details
    """
    if not query:
        return {"status": "error", "error": "Query is required"}

    if not ecosystem_id:
        return {"status": "error", "error": "ecosystem_id is required"}

    from modules.database import SessionLocal
    from modules.services.rag_enhancement_service import (
        RAGEnhancementService,
        RAGCapabilitiesConfig
    )

    db = SessionLocal()
    try:
        # Build config with overrides
        service = RAGEnhancementService(db, ecosystem_id)

        # Apply per-query overrides if specified
        if use_hybrid_search is not None:
            service.config.hybrid_search_enabled = use_hybrid_search
        if use_query_expansion is not None:
            service.config.expansion_enabled = use_query_expansion
        if use_reranking is not None:
            service.config.reranking_enabled = use_reranking
        if use_multi_hop is not None:
            service.config.multi_hop_enabled = use_multi_hop

        # Execute enhanced search
        result = await service.search(
            query=query,
            collection_name=collection_name,
            top_k=top_k,
            similarity_threshold=similarity_threshold,
            include_system_content=include_system_content,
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
    finally:
        db.close()
```

### 2.2 Ensure RAGEnhancementService Has Search Method

**File:** `modules/services/rag_enhancement_service.py`

Verify/add the main search method (may already exist):

```python
async def search(
    self,
    query: str,
    collection_name: Optional[str] = None,
    top_k: int = 5,
    similarity_threshold: float = 0.5,
    include_system_content: bool = True,
    agent_id: Optional[int] = None,
) -> EnhancedSearchResponse:
    """
    Execute enhanced RAG search with all configured capabilities.
    """
    start_time = time.time()
    enhancements_applied = {}
    expanded_queries = []
    sub_queries = []

    # 1. Check cache
    if self.config.caching_enabled:
        cached = self.cache.get(query, collection_name)
        if cached:
            return self._cached_to_response(cached, query, collection_name)

    # 2. Multi-hop decomposition
    queries_to_search = [query]
    if self.config.multi_hop_enabled:
        decomposition = await self.decomposition_service.decompose(query)
        if decomposition.is_complex:
            queries_to_search = decomposition.sub_queries
            sub_queries = decomposition.sub_queries
            enhancements_applied["multi_hop"] = True

    # 3. Query expansion
    if self.config.expansion_enabled:
        expanded = []
        for q in queries_to_search:
            variants = await self.expansion_service.expand(q)
            expanded.extend(variants)
        if expanded:
            queries_to_search.extend(expanded)
            expanded_queries = expanded
            enhancements_applied["query_expansion"] = True

    # 4. Execute searches
    all_results = []
    for search_query in queries_to_search:
        # Vector search
        vector_results = await self._vector_search(
            search_query, collection_name, top_k * 2, similarity_threshold
        )

        # BM25 search (if hybrid enabled)
        if self.config.hybrid_search_enabled:
            bm25_results = self.bm25_service.search(
                search_query, collection_name, top_k * 2
            )
            # Fuse results
            fused = self._fuse_results(vector_results, bm25_results)
            all_results.extend(fused)
            enhancements_applied["hybrid_search"] = True
        else:
            all_results.extend(vector_results)

    # 5. Dedupe and limit
    unique_results = self._dedupe_results(all_results)

    # 6. Rerank
    if self.config.reranking_enabled and len(unique_results) > 0:
        reranked = await self.reranker_service.rerank(
            query=query,
            documents=[
                DocumentForReranking(
                    id=r.chunk_id,
                    content=r.content,
                    metadata=r.metadata
                )
                for r in unique_results[:top_k * self.config.candidate_multiplier]
            ]
        )
        unique_results = self._apply_rerank_scores(unique_results, reranked)
        enhancements_applied["reranking"] = True

    # 7. Final sort and limit
    final_results = sorted(
        unique_results, key=lambda x: x.final_score, reverse=True
    )[:top_k]

    # 8. Cache result
    if self.config.caching_enabled:
        self.cache.set(query, collection_name, final_results)

    search_time_ms = (time.time() - start_time) * 1000

    return EnhancedSearchResponse(
        query=query,
        results=final_results,
        total_results=len(final_results),
        search_time_ms=search_time_ms,
        collection_name=collection_name or "all",
        filters_applied={},
        enhancements_applied=enhancements_applied,
        cache_hit=False,
        sub_queries_executed=sub_queries,
        expanded_queries=expanded_queries,
    )
```

---

## Phase 3: Collection Management Tools (Day 5-7)

### 3.1 Add Collection CRUD Tools

**File:** `modules/mcp_servers/vector/server.py`

```python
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
    annotations={"duration_estimate": DurationEstimate.QUICK}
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
    if not name:
        return {"status": "error", "error": "Collection name is required"}

    if not ecosystem_id:
        return {"status": "error", "error": "ecosystem_id is required"}

    # Validate name format
    import re
    if not re.match(r'^[a-zA-Z0-9_-]+$', name):
        return {
            "status": "error",
            "error": "Collection name must contain only alphanumeric characters, underscores, and hyphens"
        }

    from modules.database import SessionLocal
    from modules.services.vector_provider_service import VectorProviderService

    db = SessionLocal()
    try:
        service = VectorProviderService(db, ecosystem_id)

        # Build collection settings
        settings = {
            "chunking_strategy": chunking_strategy,
            "created_by_agent_id": agent_id,
        }
        if chunk_size:
            settings["chunk_size"] = chunk_size
        if chunk_overlap:
            settings["chunk_overlap"] = chunk_overlap

        collection = service.create_collection_with_settings(
            collection_name=name,
            description=description,
            settings=settings,
            agent_id=agent_id
        )

        if not collection:
            return {"status": "error", "error": "Failed to create collection"}

        return {
            "status": "success",
            "collection": {
                "id": collection.id,
                "name": collection.collection_name,
                "description": collection.description,
                "settings": collection.settings,
                "created_at": collection.created_at.isoformat()
            },
            "message": f"Collection '{name}' created successfully"
        }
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
    annotations={"duration_estimate": DurationEstimate.MODERATE}
)
async def _delete_collection(
    self,
    collection_name: str,
    confirm: bool = False,
    ecosystem_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Delete a collection and all its contents.

    Args:
        collection_name: Name of collection to delete
        confirm: Must be True to proceed with deletion

    Returns:
        Deletion result with count of removed items
    """
    if not collection_name:
        return {"status": "error", "error": "collection_name is required"}

    if not ecosystem_id:
        return {"status": "error", "error": "ecosystem_id is required"}

    if not confirm:
        return {
            "status": "confirmation_required",
            "message": f"Set confirm=True to delete collection '{collection_name}' and all its contents"
        }

    from modules.database import SessionLocal
    from modules.models import (
        EcosystemVectorCollection,
        EcosystemDocument,
        EcosystemDocumentChunk
    )
    from modules.services.vector_provider_service import VectorProviderService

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

        # Delete from vector DB first
        service = VectorProviderService(db, ecosystem_id)
        provider = service.get_provider_instance(service.get_active_provider())
        if provider:
            try:
                provider.delete_collection(collection_name)
            except Exception as e:
                logger.warning(f"Failed to delete from vector DB: {e}")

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
    finally:
        db.close()
```

### 3.2 Add VectorProviderService Method

**File:** `modules/services/vector_provider_service.py`

Add method for creating collections with custom settings:

```python
def create_collection_with_settings(
    self,
    collection_name: str,
    description: str = "",
    settings: Dict[str, Any] = None,
    agent_id: Optional[int] = None,
) -> Optional[EcosystemVectorCollection]:
    """
    Create a collection with custom settings.

    Args:
        collection_name: Unique name within ecosystem
        description: Human-readable description
        settings: Chunking and other settings
        agent_id: Creating agent (for tracking)

    Returns:
        Created collection or None on failure
    """
    try:
        # Check for existing collection
        existing = self.db.query(EcosystemVectorCollection).filter(
            EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
            EcosystemVectorCollection.collection_name == collection_name
        ).first()

        if existing:
            logger.warning(f"Collection '{collection_name}' already exists in ecosystem {self.ecosystem_id}")
            return None

        # Get provider and embedding info
        provider = self.get_active_provider()
        if not provider:
            logger.error(f"No active vector provider for ecosystem {self.ecosystem_id}")
            return None

        embedding_model = self._get_default_embedding_model()
        dimension = self._get_embedding_dimension(embedding_model)

        # Create collection record
        collection = EcosystemVectorCollection(
            ecosystem_id=self.ecosystem_id,
            provider_id=provider.id,
            collection_name=collection_name,
            description=description,
            embedding_dimension=dimension,
            embedding_model=embedding_model,
            settings=settings or {},
            agent_id=agent_id,
            is_agent_specific=agent_id is not None,
            auto_created=False,
        )

        self.db.add(collection)
        self.db.flush()

        # Create in vector DB
        vector_provider = self.get_provider_instance(provider)
        if vector_provider:
            vector_provider.create_collection(collection_name, dimension)

        self.db.commit()
        self.db.refresh(collection)

        logger.info(f"Created collection '{collection_name}' in ecosystem {self.ecosystem_id}")
        return collection

    except Exception as e:
        logger.error(f"Error creating collection: {e}")
        self.db.rollback()
        return None
```

---

## Phase 4: Document Management Tools (Day 8-9)

### 4.1 Add Document Management Tools

**File:** `modules/mcp_servers/vector/server.py`

```python
@mcp_tool(
    name="vector_add_document",
    title="Add Document to Collection",
    description="""
    Add a document to a vector collection for RAG retrieval.

    The document will be chunked and embedded according to the collection's settings.
    Supports text content or references to uploaded files.
    """,
    read_only=False,
    annotations={"duration_estimate": DurationEstimate.MODERATE}
)
async def _add_document(
    self,
    collection_name: str,
    content: Optional[str] = None,
    file_path: Optional[str] = None,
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
        content: Raw text content (mutually exclusive with file_path)
        file_path: Path to file to process (mutually exclusive with content)
        title: Document title
        content_type: Type hint for chunking (faq, code, documentation, etc.)
        metadata: Additional metadata to store

    Returns:
        Processing result with chunk count
    """
    if not collection_name:
        return {"status": "error", "error": "collection_name is required"}

    if not content and not file_path:
        return {"status": "error", "error": "Either content or file_path is required"}

    if content and file_path:
        return {"status": "error", "error": "Provide either content or file_path, not both"}

    if not ecosystem_id:
        return {"status": "error", "error": "ecosystem_id is required"}

    from modules.database import SessionLocal
    from modules.services.vector_embedding_service import VectorEmbeddingService
    from modules.models import EcosystemVectorCollection

    db = SessionLocal()
    try:
        # Get collection
        collection = db.query(EcosystemVectorCollection).filter(
            EcosystemVectorCollection.ecosystem_id == ecosystem_id,
            EcosystemVectorCollection.collection_name == collection_name
        ).first()

        if not collection:
            return {"status": "not_found", "error": f"Collection '{collection_name}' not found"}

        # Process document
        service = VectorEmbeddingService(db, ecosystem_id)

        if content:
            result = await service.process_text(
                text=content,
                collection_id=collection.id,
                title=title,
                content_type=content_type,
                metadata=metadata or {}
            )
        else:
            result = await service.process_file(
                file_path=file_path,
                collection_id=collection.id,
                content_type=content_type,
                metadata=metadata or {}
            )

        return {
            "status": "success",
            "document": {
                "id": result.document_id,
                "title": title or result.filename,
                "chunk_count": result.chunk_count,
                "total_tokens": result.total_tokens,
            },
            "collection": collection_name,
            "message": f"Document processed into {result.chunk_count} chunks"
        }
    finally:
        db.close()


@mcp_tool(
    name="vector_delete_document",
    title="Delete Document",
    description="Remove a document and its chunks from a collection",
    read_only=False
)
async def _delete_document(
    self,
    document_id: int,
    confirm: bool = False,
    ecosystem_id: Optional[int] = None
) -> Dict[str, Any]:
    """Delete a document and its vector embeddings."""
    if not document_id:
        return {"status": "error", "error": "document_id is required"}

    if not ecosystem_id:
        return {"status": "error", "error": "ecosystem_id is required"}

    if not confirm:
        return {
            "status": "confirmation_required",
            "message": f"Set confirm=True to delete document {document_id}"
        }

    from modules.database import SessionLocal
    from modules.models import EcosystemDocument, EcosystemDocumentChunk
    from modules.services.vector_provider_service import VectorProviderService

    db = SessionLocal()
    try:
        document = db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id,
            EcosystemDocument.ecosystem_id == ecosystem_id
        ).first()

        if not document:
            return {"status": "not_found", "error": f"Document {document_id} not found"}

        # Get chunk IDs for vector DB deletion
        chunks = db.query(EcosystemDocumentChunk).filter(
            EcosystemDocumentChunk.document_id == document_id
        ).all()

        chunk_count = len(chunks)
        vector_ids = [c.vector_id for c in chunks if c.vector_id]

        # Delete from vector DB
        if vector_ids:
            service = VectorProviderService(db, ecosystem_id)
            provider = service.get_provider_instance(service.get_active_provider())
            if provider:
                try:
                    collection = db.query(EcosystemVectorCollection).get(document.collection_id)
                    provider.delete_vectors(collection.collection_name, vector_ids)
                except Exception as e:
                    logger.warning(f"Failed to delete vectors: {e}")

        # Delete database records
        db.query(EcosystemDocumentChunk).filter(
            EcosystemDocumentChunk.document_id == document_id
        ).delete()

        db.delete(document)
        db.commit()

        return {
            "status": "success",
            "deleted": {
                "document_id": document_id,
                "chunks_removed": chunk_count
            },
            "message": f"Document and {chunk_count} chunks deleted"
        }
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
    annotations={"duration_estimate": DurationEstimate.MODERATE}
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

    db = SessionLocal()
    try:
        document = db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id,
            EcosystemDocument.ecosystem_id == ecosystem_id
        ).first()

        if not document:
            return {"status": "not_found", "error": f"Document {document_id} not found"}

        old_chunk_count = db.query(EcosystemDocumentChunk).filter(
            EcosystemDocumentChunk.document_id == document_id
        ).count()

        # Build chunking override
        chunking_override = {}
        if chunking_strategy:
            chunking_override["strategy"] = chunking_strategy
        if chunk_size:
            chunking_override["chunk_size"] = chunk_size
        if chunk_overlap:
            chunking_override["chunk_overlap"] = chunk_overlap

        # Reprocess
        service = VectorEmbeddingService(db, ecosystem_id)
        result = await service.reprocess_document(
            document_id=document_id,
            chunking_override=chunking_override if chunking_override else None,
            content_type=content_type
        )

        return {
            "status": "success",
            "document_id": document_id,
            "previous_chunk_count": old_chunk_count,
            "new_chunk_count": result.chunk_count,
            "settings_applied": chunking_override or "ecosystem defaults",
            "message": f"Document reprocessed: {old_chunk_count} → {result.chunk_count} chunks"
        }
    finally:
        db.close()
```

---

## Phase 5: Agent Capabilities & Permissions (Day 10)

### 5.1 Add Vector Capabilities to Taxonomy

**File:** `imports/packages/platform/system/capability_taxonomy.yaml`

```yaml
vectors:
  description: "Vector database and RAG operations"
  actions:
    search:
      description: "Search vectorized content"
      tools:
        - vector_search_documents
        - vector_get_similar_documents
    enhanced_search:
      description: "Advanced RAG search with hybrid/reranking"
      tools:
        - rag_enhanced_search
    collection_read:
      description: "View collections and statistics"
      tools:
        - vector_list_collections
        - vector_get_collection_stats
        - vector_list_documents
    collection_manage:
      description: "Create, update, delete collections"
      tools:
        - vector_create_collection
        - vector_update_collection
        - vector_delete_collection
    document_manage:
      description: "Add, delete, reprocess documents"
      tools:
        - vector_add_document
        - vector_delete_document
        - vector_reprocess_document
```

### 5.2 Update Agent Defaults

**File:** `imports/packages/platform/ecosystems/admin/ecosystem.yaml`

```yaml
default_tools:
  # Existing tools...
  - vector_search_documents
  - rag_enhanced_search
  - vector_list_collections

# System agents get full vector management
system_agent_default_tools:
  # Existing tools...
  - vector_create_collection
  - vector_update_collection
  - vector_delete_collection
  - vector_add_document
  - vector_delete_document
  - vector_reprocess_document
```

---

## Phase 6: Testing & Validation (Day 11-12)

### 6.1 Test Cases

**File:** `tests/integration/vector/test_agent_collection_management.py`

```python
"""Tests for agent collection management capabilities."""

import pytest


class TestCollectionManagement:
    """Test agent collection CRUD operations."""

    async def test_create_collection(self, db, test_ecosystem, test_agent):
        """Agent can create a collection in their ecosystem."""
        from modules.mcp_servers.vector.server import VectorServer

        server = VectorServer()
        result = await server._create_collection(
            name="test-collection",
            description="Test collection",
            chunking_strategy="semantic",
            ecosystem_id=test_ecosystem.id,
            agent_id=test_agent.id
        )

        assert result["status"] == "success"
        assert result["collection"]["name"] == "test-collection"

    async def test_cannot_create_duplicate_collection(self, db, test_ecosystem):
        """Duplicate collection names are rejected."""
        # Create first
        # Try to create duplicate
        # Assert error

    async def test_delete_collection_requires_confirmation(self, db, test_ecosystem):
        """Delete without confirm=True is rejected."""
        # Create collection
        # Try delete without confirm
        # Assert confirmation_required


class TestEnhancedSearch:
    """Test enhanced RAG search capabilities."""

    async def test_enhanced_search_uses_hybrid(self, db, test_ecosystem):
        """Enhanced search applies hybrid search when enabled."""
        # Add test documents
        # Search with use_hybrid_search=True
        # Assert enhancements_applied includes hybrid_search

    async def test_enhanced_search_respects_overrides(self, db, test_ecosystem):
        """Per-query feature toggles are respected."""
        # Search with specific features disabled
        # Assert those features not in enhancements_applied


class TestContentTypeChunking:
    """Test content-type specific chunking."""

    @pytest.mark.parametrize("content_type,expected_size", [
        ("faq", 128),
        ("code", 512),
        ("documentation", 384),
    ])
    async def test_content_type_chunk_sizes(
        self, db, test_ecosystem, content_type, expected_size
    ):
        """Documents are chunked according to content type."""
        # Process document with content_type
        # Assert chunks are approximately expected_size
```

---

## Phase 7: Documentation (Day 13-14)

### 7.1 Update Module Documentation

**Files to update:**
- `modules/CLAUDE.md` - Add vector management section
- `modules/mcp_servers/vector/README.md` - Tool documentation
- `docs/architecture/RAG_SYSTEM.md` - Architecture overview

### 7.2 Add Agent Usage Guide

**File:** `docs/guides/AGENT_VECTOR_MANAGEMENT.md`

```markdown
# Agent Vector Management Guide

## Overview

Agents can manage vector collections within their ecosystem for organizing
and retrieving knowledge.

## Collections

### Creating a Collection

Use `vector_create_collection` to create a new collection:

```
Create a collection for my research project with semantic chunking
```

### Chunking Strategies

| Strategy | Best For | Chunk Size |
|----------|----------|------------|
| `smart` | Auto-detect | Varies |
| `semantic` | Documents | 384 |
| `paragraph` | FAQs, Q&A | 128 |
| `code_aware` | Source code | 512 |

### Adding Documents

Use `vector_add_document` to add content:

```
Add this documentation to my research-docs collection
```

## Enhanced Search

Use `rag_enhanced_search` for complex queries:

```
Search for authentication implementation details using enhanced search
with reranking enabled
```

### Feature Toggles

- `use_hybrid_search`: Combine vector + keyword search
- `use_query_expansion`: Generate semantic variants
- `use_reranking`: LLM-based result reranking
- `use_multi_hop`: Decompose complex queries
```

---

## Summary

| Phase | Description | Days | Changes |
|-------|-------------|------|---------|
| 1 | Chunking optimization | 2 | Config + implementation |
| 2 | Enhanced RAG search tool | 2 | New MCP tool |
| 3 | Collection management tools | 3 | New MCP tools |
| 4 | Document management tools | 2 | New MCP tools |
| 5 | Capabilities & permissions | 1 | Config updates |
| 6 | Testing | 2 | Test coverage |
| 7 | Documentation | 2 | Guides + docs |

**Total: 14 days (2 weeks)**

---

## What's NOT Changing

- Per-ecosystem vector provider isolation ✓
- BYOD (Bring Your Own Database) capability ✓
- Security model (tenants control their storage) ✓
- Existing search functionality ✓

## What's Being Added

- Agent collection CRUD within their ecosystem ✓
- Enhanced RAG search with all 2026 features ✓
- Content-type specific chunking ✓
- Document management (add, delete, reprocess) ✓
- Tuned defaults based on current research ✓

## Success Criteria

- [x] Agents can create/manage collections in their ecosystem
- [x] Enhanced search exposes hybrid/rerank/expansion features
- [x] Content-type chunking produces appropriate chunk sizes
- [x] All existing RAG functionality preserved
- [x] No changes to ecosystem isolation model

## Implementation Status (Completed 2026-02-24)

### Files Modified:
1. `imports/packages/platform/ecosystems/admin/ecosystem.yaml` - Updated chunk_settings with 2026 best practices and content-type specific chunking
2. `modules/cascading_config.py` - Added `get_content_type_chunking_config()` method
3. `modules/services/vector_embedding_service.py` - Added `_detect_content_type()` helper and updated `process_file_for_embeddings()` to use content-type aware chunking
4. `modules/mcp_servers/vector/server.py` - Added 7 new MCP tools:
   - `rag_enhanced_search` - Advanced RAG with hybrid search, reranking, query expansion, multi-hop
   - `vector_create_collection` - Create collections with custom settings
   - `vector_update_collection` - Update collection settings
   - `vector_delete_collection` - Delete collection and contents
   - `vector_add_document` - Add documents to collections
   - `vector_reprocess_document` - Re-chunk documents with new settings
5. `imports/packages/platform/system/capability_taxonomy.yaml` - Added `vectors` capability category

### Requires Database Reseed:
The new default chunk sizes (384 tokens) and content-type chunking settings will take effect after the next database reseed (`python -m modules.seed_complete_database`).
