"""
BM25 Search Service

PostgreSQL full-text search using ts_rank_cd() for BM25-style scoring.
This provides keyword-based search to complement vector similarity search.
"""

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy import func, text
from sqlalchemy.orm import Session

from modules.models import (
    EcosystemDocumentChunk,
    EcosystemDocument,
    EcosystemVectorCollection,
)

logger = logging.getLogger(__name__)


@dataclass
class BM25SearchResult:
    """Result from BM25 full-text search."""
    chunk_id: int
    document_id: int
    content: str
    bm25_score: float
    collection_id: int
    collection_name: str
    chunk_index: int
    metadata: Dict[str, Any]


class BM25SearchService:
    """
    PostgreSQL full-text search service using ts_rank_cd() for BM25-style scoring.

    Uses PostgreSQL's built-in full-text search capabilities:
    - to_tsvector(): Converts text to searchable tokens
    - plainto_tsquery(): Converts query to search terms
    - ts_rank_cd(): Cover density ranking (BM25-like scoring)

    Note: PostgreSQL's ts_rank_cd uses cover density ranking which is similar
    to BM25 but not identical. For true BM25, you'd need pg_bm25 extension.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the BM25 search service.

        Args:
            db: SQLAlchemy database session
            ecosystem_id: The ecosystem ID to search within
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        # Reason the LAST search() call genuinely failed (backend down /
        # exception), or None on success. Lets a caller distinguish a real
        # outage from "no keyword matches" when search() returns [].
        self._last_search_error: Optional[str] = None

    def search(
        self,
        query: str,
        collection_ids: Optional[List[int]] = None,
        collection_name: Optional[str] = None,
        top_k: int = 10,
        language: str = "english",
    ) -> List[BM25SearchResult]:
        """
        Perform BM25-style full-text search using PostgreSQL.

        Args:
            query: The search query
            collection_ids: Optional list of collection IDs to search
            collection_name: Optional collection name to search
            top_k: Maximum number of results to return
            language: PostgreSQL text search configuration (default: english)

        Returns:
            List of BM25SearchResult ordered by relevance score
        """
        if not query or not query.strip():
            logger.warning("Empty query provided to BM25 search")
            return []

        try:
            # Build the base query with full-text search
            # Using ts_rank_cd for cover density ranking (BM25-like)
            search_query = self._build_search_query(
                query=query.strip(),
                collection_ids=collection_ids,
                collection_name=collection_name,
                top_k=top_k,
                language=language,
            )

            if search_query is None:
                return []

            results = search_query.all()

            # Convert to BM25SearchResult objects
            bm25_results = []
            for row in results:
                chunk, score, collection = row

                # Build metadata
                metadata = {
                    "chunk_index": chunk.chunk_index,
                    "chunk_type": chunk.chunk_type,
                    "tokens_used": chunk.tokens_used,
                    "start_token": chunk.start_token,
                    "end_token": chunk.end_token,
                }
                if chunk.chunk_metadata:
                    metadata.update(chunk.chunk_metadata)

                bm25_results.append(BM25SearchResult(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    content=chunk.content,
                    bm25_score=float(score) if score else 0.0,
                    collection_id=chunk.collection_id,
                    collection_name=collection.collection_name if collection else "unknown",
                    chunk_index=chunk.chunk_index,
                    metadata=metadata,
                ))

            logger.debug(
                "BM25 search: ecosystem=%s query=%r results=%s",
                self.ecosystem_id,
                query[:50],
                len(bm25_results)
            )

            self._last_search_error = None
            return bm25_results

        except Exception as e:
            # Distinguish a genuine backend failure from "no keyword matches":
            # record the reason (read via getattr(svc, "_last_search_error", None))
            # so a caller — e.g. hybrid search — can mark its result degraded
            # instead of treating [] as an empty corpus. Logged loudly as DEGRADED.
            self._last_search_error = str(e)
            logger.error("BM25 search failed (DEGRADED, not empty): %s", e, exc_info=True)
            return []

    def _build_search_query(
        self,
        query: str,
        collection_ids: Optional[List[int]],
        collection_name: Optional[str],
        top_k: int,
        language: str,
    ):
        """
        Build the SQLAlchemy query for full-text search.

        Uses PostgreSQL's to_tsvector and ts_rank_cd for ranking.
        """
        try:
            # Create the tsquery from the input
            # plainto_tsquery handles multiple words as AND query
            tsquery = func.plainto_tsquery(language, query)

            # Create tsvector from content
            tsvector = func.to_tsvector(language, EcosystemDocumentChunk.content)

            # ts_rank_cd provides cover density ranking (similar to BM25)
            # Normalization flag 32 = divide by document length + 1
            rank = func.ts_rank_cd(tsvector, tsquery, 32).label("rank")

            # Build base query joining chunks with collections
            base_query = (
                self.db.query(
                    EcosystemDocumentChunk,
                    rank,
                    EcosystemVectorCollection,
                )
                .join(
                    EcosystemVectorCollection,
                    EcosystemDocumentChunk.collection_id == EcosystemVectorCollection.id
                )
                .filter(
                    EcosystemVectorCollection.ecosystem_id == self.ecosystem_id
                )
                .filter(
                    tsvector.op("@@")(tsquery)  # Match documents
                )
            )

            # Apply collection filters
            if collection_ids:
                base_query = base_query.filter(
                    EcosystemDocumentChunk.collection_id.in_(collection_ids)
                )
            elif collection_name:
                base_query = base_query.filter(
                    EcosystemVectorCollection.collection_name == collection_name
                )

            # Order by rank and limit
            final_query = (
                base_query
                .order_by(rank.desc())
                .limit(top_k)
            )

            return final_query

        except Exception as e:
            logger.error("Failed to build BM25 search query: %s", e)
            return None

    def search_phrase(
        self,
        phrase: str,
        collection_ids: Optional[List[int]] = None,
        top_k: int = 10,
        language: str = "english",
    ) -> List[BM25SearchResult]:
        """
        Perform phrase search (exact phrase matching).

        Uses phraseto_tsquery for phrase search which requires
        words to appear consecutively.

        Args:
            phrase: The exact phrase to search for
            collection_ids: Optional list of collection IDs to search
            top_k: Maximum number of results to return
            language: PostgreSQL text search configuration

        Returns:
            List of BM25SearchResult
        """
        if not phrase or not phrase.strip():
            return []

        try:
            # Use phraseto_tsquery for phrase matching
            tsquery = func.phraseto_tsquery(language, phrase.strip())
            tsvector = func.to_tsvector(language, EcosystemDocumentChunk.content)
            rank = func.ts_rank_cd(tsvector, tsquery, 32).label("rank")

            query = (
                self.db.query(
                    EcosystemDocumentChunk,
                    rank,
                    EcosystemVectorCollection,
                )
                .join(
                    EcosystemVectorCollection,
                    EcosystemDocumentChunk.collection_id == EcosystemVectorCollection.id
                )
                .filter(
                    EcosystemVectorCollection.ecosystem_id == self.ecosystem_id
                )
                .filter(
                    tsvector.op("@@")(tsquery)
                )
            )

            if collection_ids:
                query = query.filter(
                    EcosystemDocumentChunk.collection_id.in_(collection_ids)
                )

            query = query.order_by(rank.desc()).limit(top_k)
            results = query.all()

            bm25_results = []
            for row in results:
                chunk, score, collection = row
                bm25_results.append(BM25SearchResult(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    content=chunk.content,
                    bm25_score=float(score) if score else 0.0,
                    collection_id=chunk.collection_id,
                    collection_name=collection.collection_name if collection else "unknown",
                    chunk_index=chunk.chunk_index,
                    metadata={
                        "chunk_index": chunk.chunk_index,
                        "chunk_type": chunk.chunk_type,
                    },
                ))

            return bm25_results

        except Exception as e:
            logger.error("BM25 phrase search failed: %s", e)
            return []

    def get_collection_ids_for_ecosystem(self) -> List[int]:
        """Get all collection IDs for the current ecosystem."""
        try:
            collections = self.db.query(EcosystemVectorCollection.id).filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id
            ).all()
            return [c.id for c in collections]
        except Exception as e:
            logger.error("Failed to get collection IDs: %s", e)
            return []

    def check_fts_support(self) -> Dict[str, Any]:
        """
        Check PostgreSQL full-text search support and configuration.

        Returns:
            Dict with FTS support information
        """
        try:
            # Check if FTS is available
            result = self.db.execute(
                text("SELECT to_tsvector('english', 'test') IS NOT NULL AS fts_supported")
            )
            row = result.fetchone()
            fts_supported = row[0] if row else False

            # Get available text search configurations
            configs_result = self.db.execute(
                text("SELECT cfgname FROM pg_ts_config LIMIT 10")
            )
            configs = [r[0] for r in configs_result.fetchall()]

            return {
                "fts_supported": fts_supported,
                "available_configs": configs,
                "default_config": "english",
            }

        except Exception as e:
            logger.error("Failed to check FTS support: %s", e)
            return {
                "fts_supported": False,
                "error": str(e),
            }
