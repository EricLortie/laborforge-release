"""
Internal Vector Search API Endpoints

Internal endpoints intended for MCP servers and other internal services.
These wrap the provider-agnostic vector stack (VectorProviderFactory + VectorSearchService)
so agent tools can do chunk-level retrieval with citations.

Requires internal JWT authentication with internal scopes.
"""

import logging
from typing import Any, Dict, Optional, List

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.internal_auth import verify_internal_jwt
from modules.models import Content, EcosystemVectorCollection, EcosystemDocumentChunk, Ecosystem
from modules.vector_search import VectorSearchService

logger = logging.getLogger(__name__)


def _get_publicly_searchable_ecosystem_ids(db: Session, exclude_ecosystem_id: int) -> List[int]:
    """
    Get ecosystem IDs that have content_publicly_searchable=true in settings.
    Excludes the requesting ecosystem to avoid duplicate results.
    """
    try:
        ecosystems = db.query(Ecosystem).filter(
            Ecosystem.is_active == True,
            Ecosystem.id != exclude_ecosystem_id,
        ).all()

        searchable_ids = []
        for eco in ecosystems:
            settings = eco.settings or {}
            if settings.get("content_publicly_searchable", False):
                searchable_ids.append(eco.id)

        return searchable_ids
    except Exception as e:
        logger.warning("Failed to get publicly searchable ecosystems: %s", e)
        return []

router = APIRouter(prefix="/internal/vector", tags=["internal-vector"])


class InternalVectorSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    top_k: int = Field(8, ge=1, le=50)
    # When null, resolved at the handler from
    # rag_capabilities.vector_search_threshold (cascading_config).
    similarity_threshold: Optional[float] = Field(None, ge=0.0, le=1.0)

    # Optional scoping
    content_id: Optional[int] = Field(None, ge=1)
    document_id: Optional[int] = Field(None, ge=1)
    collection_name: Optional[str] = Field(None, max_length=200)
    agent_id: Optional[int] = Field(None, ge=1)

    # 2-tier collection system: metadata-based scoping
    conversation_id: Optional[int] = Field(None, ge=1, description="Search within conversation context (includes agent/ecosystem content)")
    user_id: Optional[int] = Field(None, ge=1, description="Cross-conversation search for user's uploads")
    include_ecosystem: bool = Field(True, description="Include ecosystem-level content in results")

    # Cross-ecosystem search
    # When true, also searches ecosystems with content_publicly_searchable=true
    include_system_content: bool = Field(True, description="Include content from system ecosystems (admin docs, brand content)")

    # Output shaping
    max_chars_per_chunk: int = Field(800, ge=100, le=4000)
    include_neighbors: bool = False
    neighbor_max_chars: int = Field(300, ge=0, le=1500)


class InternalVectorSearchResponse(BaseModel):
    success: bool
    query: str
    total_results: int
    search_time_ms: float
    collection_name: str
    results: List[Dict[str, Any]]
    filters_applied: Dict[str, Any]
    message: Optional[str] = None


@router.post("/search", response_model=InternalVectorSearchResponse)
async def internal_vector_search(
    request: InternalVectorSearchRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Provider-agnostic vector search for internal services (MCP servers).

    Important properties:
    - Uses `VectorSearchService`, which uses `VectorProviderFactory` under the hood.
    - Returns chunk-level snippets with citation-ready metadata.
    - Supports scoping to a specific Content row (via content_id) by deriving its collection/document.
    """
    ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
    agent_id = request.agent_id or jwt_payload.get("agent_id")

    # Resolve similarity threshold: caller override wins, else cascading_config
    # (rag_capabilities.vector_search_threshold), else a conservative fallback.
    resolved_threshold = request.similarity_threshold
    if resolved_threshold is None:
        from modules.runtime_tuning import resolve_path

        _v = resolve_path(
            "rag_capabilities", "vector_search_threshold", ecosystem_id, db, None
        )
        if isinstance(_v, (int, float)) and not isinstance(_v, bool) and 0.0 <= float(_v) <= 1.0:
            resolved_threshold = float(_v)
        if resolved_threshold is None:
            resolved_threshold = 0.65  # matches platform default if config unavailable

    # Resolve content_id → collection_name/document_id (preferred scoping mechanism).
    derived_collection_name: Optional[str] = None
    derived_document_id: Optional[int] = None
    if request.content_id:
        content = db.query(Content).filter(
            Content.id == request.content_id,
            Content.ecosystem_id == ecosystem_id,
        ).first()
        if not content:
            return InternalVectorSearchResponse(
                success=True,
                query=request.query,
                total_results=0,
                search_time_ms=0,
                collection_name="unknown",
                results=[],
                filters_applied={},
                message=f"Content {request.content_id} not found in ecosystem {ecosystem_id}",
            )

        # Safety: do not run a broad vector search when the user explicitly scoped to a content item
        # but it is not yet indexed. Return a clear, non-leaky response instead.
        status_val = (getattr(content, "vector_processing_status", None) or "").strip().lower()
        if status_val != "completed":
            return InternalVectorSearchResponse(
                success=True,
                query=request.query,
                total_results=0,
                search_time_ms=0,
                collection_name="unknown",
                results=[],
                filters_applied={"ecosystem_id": ecosystem_id, "content_id": request.content_id},
                message=(
                    f"Content {request.content_id} is not indexed yet (vector_processing_status={status_val or 'unknown'}). "
                    "Try again after vector processing completes."
                ),
            )

        derived_document_id = getattr(content, "vector_document_id", None) or None
        col_id = getattr(content, "vector_collection_id", None)
        if col_id:
            col = db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.id == col_id,
                EcosystemVectorCollection.ecosystem_id == ecosystem_id,
            ).first()
            if col:
                derived_collection_name = col.collection_name

        if not derived_document_id or not derived_collection_name:
            return InternalVectorSearchResponse(
                success=True,
                query=request.query,
                total_results=0,
                search_time_ms=0,
                collection_name=derived_collection_name or "unknown",
                results=[],
                filters_applied={"ecosystem_id": ecosystem_id, "content_id": request.content_id},
                message=(
                    f"Content {request.content_id} is marked completed but is missing vector links "
                    "(vector_document_id/vector_collection)."
                ),
            )

    collection_name = request.collection_name or derived_collection_name
    document_id = request.document_id or derived_document_id

    # Hard security gate: if caller provided document_id, ensure it belongs to this ecosystem.
    # (Prevents cross-ecosystem probing through internal APIs even with a valid internal JWT header mixup.)
    if request.document_id:
        # Only validate when explicitly provided (derived_document_id already came from ecosystem-scoped Content).
        # We validate via collection join to enforce ecosystem_id.
        doc_chunk = (
            db.query(EcosystemDocumentChunk.id)
            .join(EcosystemVectorCollection, EcosystemVectorCollection.id == EcosystemDocumentChunk.collection_id)
            .filter(EcosystemDocumentChunk.document_id == request.document_id)
            .filter(EcosystemVectorCollection.ecosystem_id == ecosystem_id)
            .first()
        )
        if not doc_chunk:
            return InternalVectorSearchResponse(
                success=True,
                query=request.query,
                total_results=0,
                search_time_ms=0,
                collection_name=collection_name or "unknown",
                results=[],
                filters_applied={},
                message=f"document_id {request.document_id} not found in ecosystem {ecosystem_id}",
            )

    # Perform provider-agnostic vector search.
    service = VectorSearchService(db, ecosystem_id)

    # If we have a document_id, push it down as a provider filter when possible.
    # This is more efficient and reduces risk of cross-document leakage within shared collections.
    provider_filters: Optional[Dict[str, Any]] = None
    if document_id:
        provider_filters = {"document_id": int(document_id)}

    # Determine if we should include system ecosystem content.
    # Only when: include_system_content=True AND not doing a scoped search (content_id/document_id)
    include_system = (
        request.include_system_content
        and not request.content_id
        and not request.document_id
    )

    # Search the requesting ecosystem
    response = service.search(
        query=request.query,
        collection_name=collection_name,
        # Overfetch a bit to allow similarity thresholding + sorting, then cap.
        top_k=min(50, max(1, request.top_k * 4)) if document_id else request.top_k,
        similarity_threshold=resolved_threshold,
        filters=provider_filters,
        agent_id=agent_id,
        # 2-tier collection system: metadata-based scoping
        conversation_id=request.conversation_id,
        user_id=request.user_id,
        include_ecosystem=request.include_ecosystem,
    )

    results = response.results or []

    # Add source_ecosystem to results from requesting ecosystem
    for r in results:
        if not hasattr(r, 'metadata') or r.metadata is None:
            r.metadata = {}
        r.metadata["source_ecosystem_id"] = ecosystem_id

    # Search publicly searchable system ecosystems if requested
    system_ecosystem_ids_searched: List[int] = []
    if include_system:
        system_eco_ids = _get_publicly_searchable_ecosystem_ids(db, ecosystem_id)
        for sys_eco_id in system_eco_ids:
            try:
                sys_service = VectorSearchService(db, sys_eco_id)
                sys_response = sys_service.search(
                    query=request.query,
                    collection_name=None,  # Search all collections in that ecosystem
                    top_k=request.top_k,
                    similarity_threshold=resolved_threshold,
                    filters=None,
                    agent_id=None,
                )
                if sys_response.results:
                    # Tag results with source ecosystem
                    for r in sys_response.results:
                        if not hasattr(r, 'metadata') or r.metadata is None:
                            r.metadata = {}
                        r.metadata["source_ecosystem_id"] = sys_eco_id
                    results.extend(sys_response.results)
                    system_ecosystem_ids_searched.append(sys_eco_id)
            except Exception as e:
                logger.debug("System ecosystem %s search failed: %s", sys_eco_id, e)

        # Re-sort all results by similarity and cap to top_k
        results.sort(key=lambda r: float(r.similarity_score or 0), reverse=True)
        results = results[: request.top_k]

    # Optionally post-filter to a single document (only for scoped searches)
    if document_id:
        # Defensive: still enforce document_id at the app layer even if provider filtering was applied.
        results = [r for r in results if int(r.document_id) == int(document_id)]
        results = results[: request.top_k]

    # Neighbor enrichment (optional; compact)
    neighbors_by_chunk_id: Dict[int, Dict[str, Any]] = {}
    if request.include_neighbors and request.neighbor_max_chars > 0:
        try:
            neighbor_ids: set[int] = set()
            for r in results[: min(12, len(results))]:
                meta = r.metadata or {}
                prev_id = meta.get("previous_chunk_id")
                next_id = meta.get("next_chunk_id")
                if isinstance(prev_id, int):
                    neighbor_ids.add(prev_id)
                if isinstance(next_id, int):
                    neighbor_ids.add(next_id)

            if neighbor_ids:
                rows = (
                    db.query(EcosystemDocumentChunk)
                    .filter(EcosystemDocumentChunk.id.in_(list(neighbor_ids)))
                    .all()
                )
                for ch in rows:
                    text = (ch.content or "")[: request.neighbor_max_chars]
                    neighbors_by_chunk_id[int(ch.id)] = {"chunk_id": int(ch.id), "content": text}
        except Exception as e:
            logger.debug("Neighbor enrichment failed: %s", e)

    # Shape output for agent tool consumption
    out_results: List[Dict[str, Any]] = []
    for r in results:
        content = r.content or ""
        if request.max_chars_per_chunk and len(content) > request.max_chars_per_chunk:
            content = content[: request.max_chars_per_chunk].rstrip() + "\n...[truncated]..."

        meta = r.metadata or {}
        prev_id = meta.get("previous_chunk_id")
        next_id = meta.get("next_chunk_id")

        out_results.append(
            {
                "document_id": int(r.document_id),
                "chunk_id": int(r.chunk_id),
                "similarity_score": float(r.similarity_score or 0.0),
                "content": content,
                "citation": {
                    "document_title": meta.get("document_title"),
                    "document_source": meta.get("document_source"),
                    "chunk_index": meta.get("chunk_index"),
                    "chunk_position": meta.get("chunk_position"),
                    "collection_name": meta.get("collection_name"),
                    "source_ecosystem_id": meta.get("source_ecosystem_id"),
                },
                "neighbors": (
                    {
                        "previous": neighbors_by_chunk_id.get(int(prev_id)) if isinstance(prev_id, int) else None,
                        "next": neighbors_by_chunk_id.get(int(next_id)) if isinstance(next_id, int) else None,
                    }
                    if request.include_neighbors
                    else None
                ),
            }
        )

    return InternalVectorSearchResponse(
        success=True,
        query=response.query,
        total_results=len(out_results),
        search_time_ms=float(response.search_time_ms or 0.0),
        collection_name=response.collection_name,
        results=out_results,
        filters_applied={
            "ecosystem_id": ecosystem_id,
            "agent_id": agent_id,
            "content_id": request.content_id,
            "document_id": document_id,
            "collection_name": collection_name,
            "similarity_threshold": resolved_threshold,
            "include_system_content": include_system,
            "system_ecosystems_searched": system_ecosystem_ids_searched if include_system else [],
        },
    )


