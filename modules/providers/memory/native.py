"""
Native Memory Provider

Wraps the existing LaborForgeMemoryStore for backward compatibility.
This is the default provider when no external memory service is configured.
"""

import logging
import time
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.providers.memory.base import (
    BaseMemoryProvider,
    MemoryItem,
    SearchResult,
    SearchDiagnostics,
)

logger = logging.getLogger(__name__)


class NativeMemoryProvider(BaseMemoryProvider):
    """
    Native PostgreSQL-backed memory provider.

    Wraps LaborForgeMemoryStore for full backward compatibility while
    providing the unified BaseMemoryProvider interface.

    Features:
    - Full feature parity with existing memory system
    - Supports memory tiers, links, and temporal context
    - Uses ecosystem embedding model configuration
    - Semantic search via cosine similarity
    """

    def _initialize_client(self) -> None:
        """Initialize the underlying LaborForgeMemoryStore."""
        from modules.conversations.memory_store import LaborForgeMemoryStore

        # Extract db session from connection config
        db = self.connection_config.get("db")
        if db is None:
            raise ValueError(
                "NativeMemoryProvider requires 'db' session in connection_config"
            )

        self._store = LaborForgeMemoryStore(db, ecosystem_id=self.ecosystem_id)
        self._db = db
        logger.debug(
            f"NativeMemoryProvider initialized for ecosystem {self.ecosystem_id}"
        )

    # -------------------------------------------------------------------------
    # Core CRUD Operations
    # -------------------------------------------------------------------------

    def put(
        self,
        namespace: Tuple[int, str, int, str],
        memory_id: str,
        value: Dict[str, Any],
        **kwargs
    ) -> None:
        """
        Save or update a memory using native store.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            memory_id: Unique memory identifier (UUID)
            value: Memory data dict with 'text' or 'content' field
            **kwargs: source_conversation_id, source_message_id, content_hash,
                plus performance kwargs that the underlying
                LaborForgeMemoryStore honors:
                  ``precomputed_embedding`` — reuse a vector the caller
                    already computed (typical: save_agent_memory needs an
                    embedding for the conflict check and reuses it here)
                  ``defer_embedding`` — skip the embed call; backfill
                    task fills the vector shortly after. Use for fast-path
                    low-importance writes.
                See LaborForgeMemoryStore.put for the full contract.
        """
        self._store.put(namespace, memory_id, value, **kwargs)

    def get(
        self,
        namespace: Tuple[int, str, int, str],
        memory_id: str
    ) -> Optional[MemoryItem]:
        """
        Retrieve a specific memory by ID.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            memory_id: Memory identifier

        Returns:
            MemoryItem if found, None otherwise
        """
        result = self._store.get(namespace, memory_id)

        if result is None:
            return None

        return MemoryItem(
            memory_id=result.get("id", memory_id),
            content=result.get("text", ""),
            category=namespace[3],
            importance=result.get("importance", 0.5),
            created_at=self._parse_datetime(result.get("created_at")),
            updated_at=self._parse_datetime(result.get("updated_at")),
            structured_data=result.get("data", {}),
            source_conversation_id=result.get("source_conversation_id"),
            source_message_id=result.get("source_message_id"),
            accessed_count=result.get("accessed_count", 0),
            last_accessed_at=self._parse_datetime(result.get("last_accessed_at")),
        )

    def delete(
        self,
        namespace: Tuple[int, str, int, str],
        memory_id: str
    ) -> bool:
        """
        Delete a specific memory.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            memory_id: Memory identifier

        Returns:
            True if deleted, False if not found
        """
        return self._store.delete(namespace, memory_id)

    def list(
        self,
        namespace: Tuple[int, str, int, str],
        limit: int = 100
    ) -> List[MemoryItem]:
        """
        List all memories in a namespace.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            limit: Maximum results

        Returns:
            List of MemoryItem ordered by creation date (newest first)
        """
        results = self._store.list(namespace, limit=limit)

        return [
            MemoryItem(
                memory_id=r.get("id", ""),
                content=r.get("text", ""),
                category=namespace[3],
                importance=r.get("importance", 0.5),
                created_at=self._parse_datetime(r.get("created_at")),
                updated_at=self._parse_datetime(r.get("updated_at")),
                structured_data=r.get("data", {}),
                source_conversation_id=r.get("source_conversation_id"),
                source_message_id=r.get("source_message_id"),
                accessed_count=r.get("accessed_count", 0),
                last_accessed_at=self._parse_datetime(r.get("last_accessed_at")),
            )
            for r in results
        ]

    # -------------------------------------------------------------------------
    # Search Operations
    # -------------------------------------------------------------------------

    def search(
        self,
        namespace: Tuple[int, str, int, str],
        query: str,
        limit: int = 5,
        cross_category: bool = False,
        filter: Optional[Dict[str, Any]] = None,
        viewer_agent_id: Optional[int] = None,
    ) -> List[SearchResult]:
        """
        Semantic search for memories using vector similarity.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            query: Natural language query
            limit: Maximum results
            cross_category: Search across all categories for this entity
            filter: Additional filters (not used in native provider)
            viewer_agent_id: Recalling agent — exempts the viewer's own memories
                from the fail-closed default visibility ceiling (audit V4).

        Returns:
            List of SearchResult sorted by relevance
        """
        results = self._store.search(
            namespace,
            query,
            limit=limit,
            cross_category=cross_category,
            viewer_agent_id=viewer_agent_id,
        )

        return [
            SearchResult(
                memory_id=r.get("id", r.get("memory_id", "")),
                content=r.get("text", ""),
                score=r.get("score", 0.0),
                category=r.get("category", namespace[3]),
                importance=r.get("importance", 0.5),
                created_at=r.get("created_at", ""),
                structured_data=r.get("data", {}),
                source_conversation_id=r.get("source_conversation_id"),
                source_message_id=r.get("source_message_id"),
                accessed_count=r.get("accessed_count", 0),
            )
            for r in results
        ]

    def search_with_diagnostics(
        self,
        namespace: Tuple[int, str, int, str],
        query: str,
        limit: int = 5,
        cross_category: bool = False,
        viewer_agent_id: Optional[int] = None,
    ) -> SearchDiagnostics:
        """Semantic search that threads the underlying store's degraded
        signal through (query-embedding failure → lexical-only fallback).

        See BaseMemoryProvider.search_with_diagnostics for the contract.
        The native store owns its embedding pipeline, so it can tell a
        genuine outage from an empty corpus — that's exactly the signal
        recall_agent_memory surfaces as status="degraded".

        ``viewer_agent_id`` identifies the recalling agent so its own private
        memories survive the fail-closed default visibility ceiling enforced by
        the underlying store (audit finding V4).
        """
        result = self._store.search_with_diagnostics(
            namespace,
            query,
            limit=limit,
            cross_category=cross_category,
            viewer_agent_id=viewer_agent_id,
        )
        results = [
            SearchResult(
                memory_id=r.get("id", r.get("memory_id", "")),
                content=r.get("text", ""),
                score=r.get("score", 0.0),
                category=r.get("category", namespace[3]),
                importance=r.get("importance", 0.5),
                created_at=r.get("created_at", ""),
                structured_data=r.get("data", {}),
                source_conversation_id=r.get("source_conversation_id"),
                source_message_id=r.get("source_message_id"),
                accessed_count=r.get("accessed_count", 0),
            )
            for r in (m.to_dict() for m in result.memories)
        ]
        return SearchDiagnostics(
            results=results,
            degraded=result.degraded,
            degradation_reason=result.degradation_reason,
            mode=result.mode,
        )

    def compute_embedding(self, text: str) -> Optional[List[float]]:
        """Delegate to the underlying LaborForgeMemoryStore's public
        ``compute_embedding`` helper. Returns the vector or None when
        the embedding service is degraded.

        See BaseMemoryProvider.compute_embedding for the full contract.
        Used by save_agent_memory's full-path branch to generate one
        embedding and reuse it across find_similar_memories + put.
        """
        return self._store.compute_embedding(text)

    def compute_embedding_result(self, text: str) -> Any:
        """Return the structured ``EmbeddingResult`` (vector + degraded +
        reason) for ``text``, not just the flattened vector.

        ``save_agent_memory`` uses this on the full path so it can report an
        honest ``embedding_status`` when the vector couldn't be generated
        (provider down / disabled) — without that signal a memory persisted
        during an embedding outage looks like a normal success even though
        semantic recall will never find it until a backfill runs. The base
        provider has no equivalent (external services own their embeddings),
        so callers must ``hasattr``-guard this native-only method.
        """
        return self._store._compute_embedding_result(text)

    def find_similar_memories(
        self,
        namespace: Tuple[int, str, int, str],
        content: str,
        similarity_threshold: Optional[float] = None,
        limit_days: Optional[int] = None,
        max_results: Optional[int] = None,
        precomputed_embedding: Optional[List[float]] = None,
    ) -> List[SearchResult]:
        """
        Find semantically similar memories for deduplication.

        When any param is None, resolution falls through to
        `LaborForgeMemoryStore.find_similar_memories` which reads from
        `agent_memory.limits.*` in cascading_config. Caller overrides win.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            content: Text content to find similarities for
            similarity_threshold: Minimum similarity score (None → config)
            limit_days: Only check memories from last N days (None → config)
            max_results: Maximum number of memories to check (None → config)
            precomputed_embedding: When provided, the underlying store
                reuses this vector instead of paying for a fresh
                embedding call. The caller typically already has one
                (e.g. save_agent_memory needs one for the storage write
                and reuses it here).

        Returns:
            List of similar memories with similarity scores
        """
        results = self._store.find_similar_memories(
            namespace,
            content,
            similarity_threshold=similarity_threshold,
            limit_days=limit_days,
            max_results=max_results,
            precomputed_embedding=precomputed_embedding,
        )

        return [
            SearchResult(
                memory_id=r.get("memory_id", ""),
                content=r.get("content", ""),
                score=r.get("similarity", 0.0),
                category=namespace[3],
                importance=r.get("importance", 0.5),
                created_at=r.get("created_at", ""),
                structured_data=r.get("structured_data", {}),
            )
            for r in results
        ]

    # -------------------------------------------------------------------------
    # Maintenance Operations
    # -------------------------------------------------------------------------

    def prune_low_importance(
        self,
        namespace: Tuple[int, str, int, str],
        importance_threshold: float = 0.3,
        age_days: int = 180
    ) -> int:
        """
        Remove old, low-importance memories.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            importance_threshold: Delete memories below this score
            age_days: Only delete memories older than this

        Returns:
            Number of memories deleted
        """
        return self._store.prune_low_importance(
            namespace,
            importance_threshold=importance_threshold,
            age_days=age_days
        )

    def health_check(self) -> Dict[str, Any]:
        """
        Check provider health.

        Returns:
            Health status dict
        """
        start_time = time.time()

        try:
            # Test database connectivity
            from modules.models import AgentMemory
            count = self._db.query(AgentMemory).filter(
                AgentMemory.ecosystem_id == self.ecosystem_id
            ).limit(1).count()

            latency_ms = int((time.time() - start_time) * 1000)

            return {
                "status": "healthy",
                "provider": "native",
                "latency_ms": latency_ms,
                "details": {
                    "ecosystem_id": self.ecosystem_id,
                    "embedding_model": self._store.embedding_model,
                    "database": "connected",
                },
            }

        except Exception as e:
            latency_ms = int((time.time() - start_time) * 1000)
            logger.error(f"Native memory provider health check failed: {e}")

            return {
                "status": "unhealthy",
                "provider": "native",
                "latency_ms": latency_ms,
                "error": str(e),
                "details": {
                    "ecosystem_id": self.ecosystem_id,
                },
            }

    # -------------------------------------------------------------------------
    # Capabilities
    # -------------------------------------------------------------------------

    def get_capabilities(self) -> Dict[str, bool]:
        """
        Native provider supports all features.

        Returns:
            Full capability dict
        """
        return {
            "memory_tiers": True,       # working/recent/archival/dormant
            "memory_links": True,       # MemoryLink relationships
            "temporal_context": True,   # Episodic memories with timestamps
            "content_hash_dedup": True, # Content deduplication via hash
            "cross_category_search": True,
            "importance_boost": True,   # Boost importance on access
            "embedding_ownership": True, # We generate embeddings
        }

    # -------------------------------------------------------------------------
    # Utility Methods
    # -------------------------------------------------------------------------

    def _parse_datetime(self, value: Any) -> Optional[datetime]:
        """Parse datetime from various formats."""
        if value is None:
            return None

        if isinstance(value, datetime):
            return value

        if isinstance(value, str):
            try:
                # Handle ISO format
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None

        return None
