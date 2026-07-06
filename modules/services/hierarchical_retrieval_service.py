"""
Hierarchical Retrieval Service

Implements multi-level retrieval: document → section → chunk.
This allows efficient retrieval by first finding relevant documents,
then drilling down to the most relevant sections and chunks.

Key features:
1. Document-level embeddings for coarse retrieval
2. Section-level groupings for mid-level retrieval
3. Parent-child relationships between chunks
4. Intelligent aggregation of related chunks
"""

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy import func

logger = logging.getLogger(__name__)


# Fallback used only when cascading_config lookup fails (e.g., DB unavailable
# during a test). Authoritative value lives in
# rag_capabilities.hierarchical_retrieval.recall_similarity_threshold.
_DEFAULT_HIERARCHICAL_RECALL_THRESHOLD = 0.3


def _resolve_hierarchical_recall_threshold(db: Session, ecosystem_id: int) -> float:
    """Resolve the recall-stage similarity threshold from cascading_config."""
    from modules.runtime_tuning import resolve_path

    value = resolve_path(
        "rag_capabilities",
        "hierarchical_retrieval.recall_similarity_threshold",
        ecosystem_id,
        db,
        _DEFAULT_HIERARCHICAL_RECALL_THRESHOLD,
    )
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0.0 <= float(value) <= 1.0:
        return float(value)
    return _DEFAULT_HIERARCHICAL_RECALL_THRESHOLD


class RetrievalLevel(Enum):
    """Retrieval granularity levels."""
    DOCUMENT = "document"
    SECTION = "section"
    CHUNK = "chunk"


@dataclass
class HierarchicalResult:
    """Result from hierarchical retrieval."""
    document_id: int
    document_title: str
    document_score: float
    sections: List["SectionResult"] = field(default_factory=list)
    chunks: List["ChunkResult"] = field(default_factory=list)
    aggregated_content: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SectionResult:
    """Section-level result."""
    section_heading: str
    section_index: int
    section_score: float
    chunk_ids: List[int] = field(default_factory=list)
    content_preview: str = ""


@dataclass
class ChunkResult:
    """Chunk-level result with parent context."""
    chunk_id: int
    chunk_index: int
    content: str
    score: float
    parent_chunk_id: Optional[int] = None
    child_chunk_ids: List[int] = field(default_factory=list)
    section_heading: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


class HierarchicalRetrievalService:
    """
    Multi-level retrieval service for improved RAG precision.

    Architecture:
    1. Document Level: Coarse retrieval to find relevant documents
    2. Section Level: Mid-level retrieval within relevant documents
    3. Chunk Level: Fine-grained retrieval with parent context

    This approach:
    - Reduces noise from irrelevant documents
    - Preserves document structure
    - Enables intelligent content aggregation
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        max_documents: int = 5,
        max_sections_per_doc: int = 3,
        max_chunks_per_section: int = 2,
    ):
        """
        Initialize the hierarchical retrieval service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID
            max_documents: Maximum documents to retrieve
            max_sections_per_doc: Maximum sections per document
            max_chunks_per_section: Maximum chunks per section
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.max_documents = max_documents
        self.max_sections_per_doc = max_sections_per_doc
        self.max_chunks_per_section = max_chunks_per_section

    async def hierarchical_search(
        self,
        query: str,
        top_k: int = 10,
        collection_name: Optional[str] = None,
        agent_id: Optional[int] = None,
        levels: Optional[List[RetrievalLevel]] = None,
        include_parent_context: bool = True,
        include_sibling_context: bool = False,
    ) -> List[HierarchicalResult]:
        """
        Perform hierarchical retrieval at multiple levels.

        Args:
            query: Search query
            top_k: Total chunks to return
            collection_name: Optional collection filter
            agent_id: Optional agent context
            levels: Which levels to search (default: all)
            include_parent_context: Include parent chunk context
            include_sibling_context: Include adjacent chunks

        Returns:
            List of HierarchicalResult with document→section→chunk structure
        """
        from modules.vector_search import VectorSearchService

        levels = levels or [RetrievalLevel.DOCUMENT, RetrievalLevel.SECTION, RetrievalLevel.CHUNK]

        # Step 1: Chunk-level search (always needed as base)
        vector_service = VectorSearchService(self.db, self.ecosystem_id)

        # Get more chunks than requested to allow for hierarchical grouping
        candidate_multiplier = 3
        # Recall-stage threshold for the fan-out: deliberately looser than the
        # final similarity cut because hierarchical grouping re-ranks by
        # document afterward. Sourced from
        # rag_capabilities.hierarchical_retrieval.recall_similarity_threshold.
        recall_threshold = _resolve_hierarchical_recall_threshold(
            self.db, self.ecosystem_id
        )
        search_response = vector_service.search(
            query=query,
            collection_name=collection_name,
            top_k=top_k * candidate_multiplier,
            similarity_threshold=recall_threshold,
            agent_id=agent_id,
        )

        if not search_response.results:
            return []

        # Step 2: Group results by document
        doc_groups = self._group_by_document(search_response.results)

        # Step 3: Build hierarchical results
        hierarchical_results = []

        for doc_id, doc_data in doc_groups.items():
            # Calculate document-level score (average of top chunks)
            chunk_scores = [r.similarity_score for r in doc_data['chunks']]
            doc_score = sum(chunk_scores[:3]) / min(3, len(chunk_scores))

            # Group chunks by section
            sections = self._group_by_section(doc_data['chunks'])

            # Build section results
            section_results = []
            for section_heading, section_chunks in sections.items():
                section_score = max(c.similarity_score for c in section_chunks)
                section_results.append(SectionResult(
                    section_heading=section_heading,
                    section_index=0,  # Will be determined from metadata
                    section_score=section_score,
                    chunk_ids=[c.chunk_id for c in section_chunks],
                    content_preview=section_chunks[0].content[:200] + "..."
                    if section_chunks else "",
                ))

            # Sort sections by score
            section_results.sort(key=lambda s: s.section_score, reverse=True)
            section_results = section_results[:self.max_sections_per_doc]

            # Build chunk results with parent/child relationships
            chunk_results = []
            for r in doc_data['chunks']:
                # Get parent and child context if requested
                parent_id = None
                child_ids = []

                if include_parent_context:
                    parent_id, child_ids = self._get_chunk_relationships(
                        r.chunk_id,
                        r.document_id,
                    )

                chunk_results.append(ChunkResult(
                    chunk_id=r.chunk_id,
                    chunk_index=r.metadata.get('chunk_index', 0),
                    content=r.content,
                    score=r.similarity_score,
                    parent_chunk_id=parent_id,
                    child_chunk_ids=child_ids,
                    section_heading=r.metadata.get('section_heading'),
                    metadata=r.metadata,
                ))

            # Aggregate content for the document
            aggregated = self._aggregate_content(
                chunk_results[:top_k // max(1, len(doc_groups))],
                include_sibling_context,
            )

            hierarchical_results.append(HierarchicalResult(
                document_id=doc_id,
                document_title=doc_data['title'],
                document_score=doc_score,
                sections=section_results,
                chunks=chunk_results,
                aggregated_content=aggregated,
                metadata={
                    'total_chunks': len(doc_data['chunks']),
                    'filename': doc_data.get('filename'),
                },
            ))

        # Sort by document score
        hierarchical_results.sort(key=lambda r: r.document_score, reverse=True)

        # Limit to max documents
        return hierarchical_results[:self.max_documents]

    def _group_by_document(
        self,
        results: List[Any],
    ) -> Dict[int, Dict[str, Any]]:
        """Group search results by document."""
        doc_groups: Dict[int, Dict[str, Any]] = {}

        for result in results:
            doc_id = result.document_id

            if doc_id not in doc_groups:
                # Get document metadata
                source_doc = result.source_document or {}
                doc_groups[doc_id] = {
                    'title': source_doc.get('title') or source_doc.get('filename', f'Document {doc_id}'),
                    'filename': source_doc.get('filename'),
                    'chunks': [],
                }

            doc_groups[doc_id]['chunks'].append(result)

        return doc_groups

    def _group_by_section(
        self,
        chunks: List[Any],
    ) -> Dict[str, List[Any]]:
        """Group chunks by section heading."""
        sections: Dict[str, List[Any]] = {}

        for chunk in chunks:
            section = chunk.metadata.get('section_heading', 'Main Content')
            if section not in sections:
                sections[section] = []
            sections[section].append(chunk)

        return sections

    def _get_chunk_relationships(
        self,
        chunk_id: int,
        document_id: int,
    ) -> Tuple[Optional[int], List[int]]:
        """
        Get parent and child chunk IDs for hierarchical context.

        Uses actual parent-child architecture if available (parent_chunk_id column),
        otherwise falls back to chunk index adjacency for backward compatibility.
        """
        from modules.models import EcosystemDocumentChunk

        try:
            # Get the chunk with relationships eagerly loaded
            chunk = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.id == chunk_id
            ).first()

            if not chunk:
                return None, []

            # Check if using parent-child architecture (has parent_chunk_id or chunk_level)
            if chunk.parent_chunk_id is not None or chunk.chunk_level in ('child', 'parent'):
                # Use actual parent-child relationships
                parent_id = chunk.parent_chunk_id

                # Get child chunks if this is a parent
                if chunk.chunk_level == 'parent':
                    children = self.db.query(EcosystemDocumentChunk).filter(
                        EcosystemDocumentChunk.parent_chunk_id == chunk.id
                    ).all()
                    child_ids = [c.id for c in children]
                else:
                    child_ids = []

                return parent_id, child_ids

            # Fallback: Use chunk index adjacency for legacy chunks
            parent = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document_id,
                EcosystemDocumentChunk.chunk_index == chunk.chunk_index - 1,
            ).first()

            children = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document_id,
                EcosystemDocumentChunk.chunk_index > chunk.chunk_index,
                EcosystemDocumentChunk.chunk_index <= chunk.chunk_index + 2,
            ).all()

            return (
                parent.id if parent else None,
                [c.id for c in children],
            )

        except Exception as e:
            logger.warning("Failed to get chunk relationships: %s", e)
            return None, []

    def get_parent_content(
        self,
        chunk_id: int,
    ) -> Optional[str]:
        """
        Get parent chunk content for context enrichment.

        For child chunks in parent-child architecture, returns the larger
        parent chunk content for richer context in RAG responses.
        """
        from modules.models import EcosystemDocumentChunk

        try:
            chunk = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.id == chunk_id
            ).first()

            if not chunk or not chunk.parent_chunk_id:
                return None

            parent = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.id == chunk.parent_chunk_id
            ).first()

            return parent.content if parent else None

        except Exception as e:
            logger.warning("Failed to get parent content: %s", e)
            return None

    def _aggregate_content(
        self,
        chunks: List[ChunkResult],
        include_siblings: bool = False,
    ) -> str:
        """
        Aggregate chunk content for document-level context.

        For parent-child architecture, uses parent content instead of child
        content to provide richer context. For legacy flat chunks, combines
        top chunks with optional sibling context.
        """
        if not chunks:
            return ""

        from modules.models import EcosystemDocumentChunk

        # Sort by chunk index for coherent reading order
        sorted_chunks = sorted(chunks, key=lambda c: c.chunk_index)

        parts = []
        seen_parent_ids = set()  # Avoid duplicating parent content

        for chunk in sorted_chunks:
            # Check if this is a child chunk with a parent
            if chunk.parent_chunk_id:
                # Use parent content instead (richer context)
                if chunk.parent_chunk_id not in seen_parent_ids:
                    parent_content = self.get_parent_content(chunk.chunk_id)
                    if parent_content:
                        parts.append(parent_content)
                        seen_parent_ids.add(chunk.parent_chunk_id)
                    else:
                        # Fallback to child content if parent not found
                        parts.append(chunk.content)
            else:
                # Use chunk content directly (parent or leaf chunk)
                parts.append(chunk.content)

            # Add sibling context if requested (for legacy flat chunks)
            if include_siblings and chunk.child_chunk_ids and not chunk.parent_chunk_id:
                child = self.db.query(EcosystemDocumentChunk).filter(
                    EcosystemDocumentChunk.id == chunk.child_chunk_ids[0]
                ).first()
                if child:
                    parts.append(f"\n[...continued...]\n{child.content[:200]}...")

        return "\n\n".join(parts)

    def get_document_summary_embedding(
        self,
        document_id: int,
    ) -> Optional[List[float]]:
        """
        Get or create document-level embedding.

        Document embeddings are stored in rag_metadata for quick
        document-level retrieval.
        """
        from modules.models import EcosystemDocument

        doc = self.db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id,
            EcosystemDocument.ecosystem_id == self.ecosystem_id,
        ).first()

        if not doc:
            return None

        # Check for cached document embedding
        rag_metadata = doc.rag_metadata or {}
        if 'document_embedding' in rag_metadata:
            return rag_metadata['document_embedding']

        return None

    async def create_document_embedding(
        self,
        document_id: int,
        summary_text: str,
    ) -> Optional[List[float]]:
        """
        Create and store document-level embedding from summary.

        Args:
            document_id: Document ID
            summary_text: Document summary text

        Returns:
            Embedding vector or None
        """
        from modules.models import EcosystemDocument
        from modules.services.vector_provider_service import VectorProviderService

        doc = self.db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id,
            EcosystemDocument.ecosystem_id == self.ecosystem_id,
        ).first()

        if not doc:
            return None

        try:
            # Get vector provider
            vector_service = VectorProviderService(self.db, self.ecosystem_id)
            provider = vector_service.get_active_provider()
            if not provider:
                return None

            vector_provider = vector_service.get_provider_instance(provider)
            if not vector_provider:
                return None

            # Generate embedding
            embedding = vector_provider.get_embedding(summary_text)

            if embedding:
                # Store in rag_metadata
                rag_metadata = doc.rag_metadata or {}
                rag_metadata['document_embedding'] = embedding
                rag_metadata['document_summary'] = summary_text[:500]
                doc.rag_metadata = rag_metadata
                self.db.commit()

                logger.info("Created document embedding for doc %d", document_id)
                return embedding

        except Exception as e:
            logger.warning("Failed to create document embedding: %s", e)

        return None


async def hierarchical_search(
    db: Session,
    ecosystem_id: int,
    query: str,
    top_k: int = 10,
    collection_name: Optional[str] = None,
    agent_id: Optional[int] = None,
) -> List[HierarchicalResult]:
    """
    Convenience function for hierarchical retrieval.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        query: Search query
        top_k: Number of results
        collection_name: Optional collection filter
        agent_id: Optional agent context

    Returns:
        List of HierarchicalResult
    """
    service = HierarchicalRetrievalService(db, ecosystem_id)
    return await service.hierarchical_search(
        query=query,
        top_k=top_k,
        collection_name=collection_name,
        agent_id=agent_id,
    )
