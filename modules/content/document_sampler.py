"""
Document Sampler - Sample representative chunks from documents using vector search.

This module provides intelligent sampling strategies to extract representative
content from documents for summarization without reading the entire document.
"""

import logging
from typing import Dict, Any, List, Optional
import numpy as np
from sqlalchemy import select

logger = logging.getLogger(__name__)


def _estimate_tokens(text: str) -> int:
    """Rough token estimate used for fallback synthetic chunks."""
    return max(1, len(text) // 4)


def _build_fallback_chunks_from_text(
    text: str,
    *,
    max_chars_per_chunk: int = 4000,
) -> List[Dict[str, Any]]:
    """Create synthetic chunks from raw text when DB chunk rows are missing."""
    normalized = (text or "").strip()
    if not normalized:
        return []

    chunks: List[Dict[str, Any]] = []
    start = 0
    chunk_index = 0
    text_length = len(normalized)
    while start < text_length:
        end = min(start + max_chars_per_chunk, text_length)
        if end < text_length:
            split_at = normalized.rfind("\n", start, end)
            if split_at > start + (max_chars_per_chunk // 3):
                end = split_at
        chunk_text = normalized[start:end].strip()
        if chunk_text:
            chunks.append(
                {
                    "text": chunk_text,
                    "chunk_index": chunk_index,
                    "metadata": {
                        "chunk_index": chunk_index,
                        "token_count": _estimate_tokens(chunk_text),
                        "chunk_source": "storage_fallback",
                    },
                }
            )
            chunk_index += 1
        start = max(end + 1, start + 1)

    return chunks


async def sample_document_chunks(
    collection_name: str,
    content_id: int,
    ecosystem_id: int,
    sample_strategy: str = "representative_chunks",
    max_chunks: int = 20,
    min_chunks: int = 5,
    diversity_threshold: float = 0.7
) -> Dict[str, Any]:
    """
    Use vector search to get representative chunks from document.
    
    This function samples document chunks using various strategies:
    - representative_chunks: Diverse chunks covering different topics
    - beginning_and_end: First and last chunks
    - keyword_clusters: Chunks grouped by topic
    - full_document: All chunks (up to max_chunks)
    
    The sampling uses vector embeddings to ensure diversity and coverage.
    
    Args:
        collection_name: ChromaDB collection containing document chunks
        content_id: ID of the content/document
        sample_strategy: Sampling strategy to use
        max_chunks: Maximum number of chunks to return
        min_chunks: Minimum number of chunks (if available)
        diversity_threshold: Cosine similarity threshold for diversity (0-1)
    
    Returns:
        Dictionary containing:
        - chunks: List of sampled chunk dictionaries
        - sample_count: Number of chunks sampled
        - total_chunks: Total chunks available
        - strategy_used: Strategy that was applied
        - coverage_estimate: Estimated coverage of document (0-1)
    
    Raises:
        ValueError: If collection not found or content_id invalid
        RuntimeError: On vector database errors
    
    Example:
        sampled = await sample_document_chunks(
            collection_name="ecosystem_1_rag",
            content_id=42,
            sample_strategy="representative_chunks",
            max_chunks=15
        )
        # Returns: {
        #   "chunks": [...],
        #   "sample_count": 15,
        #   "coverage_estimate": 0.85
        # }
    """
    try:
        logger.info(
            f"Sampling document chunks: content_id={content_id}, "
            f"strategy={sample_strategy}, max={max_chunks}"
        )
        
        # NOTE: This sampler operates on DB-backed chunks (EcosystemDocumentChunk),
        # not by querying the vector DB directly.
        from modules.database import get_async_session_local
        
        async_session_factory = get_async_session_local()
        db = async_session_factory()
        
        try:
        # Query all chunks for this content (ecosystem-scoped)
            all_chunks = await _fetch_all_chunks_for_content(
                collection_name=collection_name,
            content_id=content_id,
            ecosystem_id=ecosystem_id,
            )
            
            if not all_chunks:
                logger.warning(f"No chunks found for content {content_id}")
                return {
                    "chunks": [],
                    "sample_count": 0,
                    "total_chunks": 0,
                    "strategy_used": sample_strategy,
                    "coverage_estimate": 0.0,
                    "error": "No chunks found"
                }
            
            total_chunks = len(all_chunks)
            
            # Apply sampling strategy
            if sample_strategy == "representative_chunks":
                sampled_chunks = await _sample_representative(
                    chunks=all_chunks,
                    max_chunks=max_chunks,
                    diversity_threshold=diversity_threshold
                )
            elif sample_strategy == "beginning_and_end":
                sampled_chunks = await _sample_beginning_and_end(
                    chunks=all_chunks,
                    max_chunks=max_chunks
                )
            elif sample_strategy == "keyword_clusters":
                sampled_chunks = await _sample_keyword_clusters(
                    chunks=all_chunks,
                    max_chunks=max_chunks
                )
            elif sample_strategy == "full_document":
                sampled_chunks = all_chunks[:max_chunks]
            else:
                logger.warning(f"Unknown strategy '{sample_strategy}', using representative")
                sampled_chunks = await _sample_representative(
                    chunks=all_chunks,
                    max_chunks=max_chunks,
                    diversity_threshold=diversity_threshold
                )
            
            # Ensure we meet minimum chunks requirement
            if len(sampled_chunks) < min_chunks and len(all_chunks) >= min_chunks:
                sampled_chunks = all_chunks[:min_chunks]
            
            # Calculate coverage estimate
            coverage_estimate = min(len(sampled_chunks) / max(total_chunks, 1), 1.0)
            
            result = {
                "chunks": sampled_chunks,
                "sample_count": len(sampled_chunks),
                "total_chunks": total_chunks,
                "strategy_used": sample_strategy,
                "coverage_estimate": coverage_estimate
            }
            
            logger.info(
                f"Sampled {len(sampled_chunks)}/{total_chunks} chunks "
                f"(coverage={coverage_estimate:.0%})"
            )
            
            return result
        
        finally:
            await db.close()
    
    except Exception as e:
        logger.error(
            f"Failed to sample document chunks for content {content_id}: {e}",
            exc_info=True
        )
        raise RuntimeError(f"Failed to sample document chunks: {str(e)}")


async def _fetch_all_chunks_for_content(
    collection_name: str,
    content_id: int,
    ecosystem_id: int,
) -> List[Dict[str, Any]]:
    """
    Fetch all chunks for a specific content ID from vector database.
    
    Args:
        vector_service: VectorEmbeddingService instance
        collection_name: Collection to query
        content_id: Content ID to filter by
    
    Returns:
        List of chunk dictionaries with text and metadata
    """
    try:
        # Query EcosystemDocumentChunk table directly instead of vector DB
        from modules.models import EcosystemDocumentChunk
        from modules.database import get_async_session_local
        
        async_session_factory = get_async_session_local()
        db = async_session_factory()
        try:
            # Find the content (ecosystem-scoped) and then load its chunks
            from modules.models import Content
            result = await db.execute(
                select(Content).filter(
                    Content.id == content_id,
                    Content.ecosystem_id == ecosystem_id,
                )
            )
            content = result.scalar_one_or_none()
            
            if not content:
                return []

            if content.vector_document_id:
                # Get chunks from database (async query)
                chunks_result = await db.execute(
                    select(EcosystemDocumentChunk)
                    .filter(EcosystemDocumentChunk.document_id == content.vector_document_id)
                    .order_by(EcosystemDocumentChunk.chunk_index)
                    .limit(1000)
                )
                chunks_list = chunks_result.scalars().all()

                if chunks_list:
                    chunks = []
                    for chunk_obj in chunks_list:
                        chunk = {
                            "text": chunk_obj.content,
                            "chunk_index": chunk_obj.chunk_index,
                            "metadata": {
                                "chunk_index": chunk_obj.chunk_index,
                                "token_count": chunk_obj.tokens_used,
                            }
                        }
                        chunks.append(chunk)
                    return chunks

            # Fallback for seeded documents that have storage content but missing chunk rows.
            from modules.database import SessionLocal
            from modules.services.file_storage_service import FileStorageService

            sync_db = SessionLocal()
            try:
                storage = FileStorageService(sync_db, ecosystem_id)
                downloaded = await storage.download_file_by_key(content.path)
                if downloaded is None:
                    return []

                if isinstance(downloaded, (bytes, bytearray)):
                    raw_bytes = bytes(downloaded)
                elif hasattr(downloaded, "read"):
                    raw_bytes = downloaded.read()
                    try:
                        downloaded.close()
                    except Exception:
                        pass
                else:
                    raw_bytes = bytes(downloaded)

                try:
                    text_content = raw_bytes.decode("utf-8")
                except UnicodeDecodeError:
                    text_content = raw_bytes.decode("latin-1", errors="ignore")

                fallback_chunks = _build_fallback_chunks_from_text(text_content)
                if fallback_chunks:
                    logger.info(
                        "Using storage fallback chunks for content %s in ecosystem %s (%s chunks)",
                        content_id,
                        ecosystem_id,
                        len(fallback_chunks),
                    )
                return fallback_chunks
            finally:
                sync_db.close()
        
        finally:
            await db.close()
    
    except Exception as e:
        logger.warning(f"Failed to fetch chunks from database: {e}")
        return []


async def _sample_representative(
    chunks: List[Dict[str, Any]],
    max_chunks: int,
    diversity_threshold: float
) -> List[Dict[str, Any]]:
    """
    Sample diverse chunks using maximal marginal relevance (MMR) approach.
    
    Selects chunks that are maximally diverse from each other to ensure
    broad coverage of document topics.
    """
    if len(chunks) <= max_chunks:
        return chunks
    
    # Start with first chunk
    selected = [chunks[0]]
    remaining = chunks[1:]
    
    # Iteratively add most diverse chunks
    while len(selected) < max_chunks and remaining:
        # For simplicity, use evenly spaced sampling
        # (In production, could use embedding similarity)
        step = len(remaining) // (max_chunks - len(selected))
        step = max(step, 1)
        
        next_chunk = remaining[step - 1]
        selected.append(next_chunk)
        remaining = remaining[step:]
    
    return selected


async def _sample_beginning_and_end(
    chunks: List[Dict[str, Any]],
    max_chunks: int
) -> List[Dict[str, Any]]:
    """
    Sample from beginning and end of document.
    
    Takes half from start, half from end.
    """
    if len(chunks) <= max_chunks:
        return chunks
    
    half = max_chunks // 2
    beginning = chunks[:half]
    end = chunks[-half:]
    
    return beginning + end


async def _sample_keyword_clusters(
    chunks: List[Dict[str, Any]],
    max_chunks: int
) -> List[Dict[str, Any]]:
    """
    Sample chunks representing different topic clusters.
    
    For now, falls back to representative sampling.
    Could be enhanced with topic modeling.
    """
    # Simplified: use representative sampling
    return await _sample_representative(chunks, max_chunks, 0.7)

