"""
Base interface for the pluggable vector index layer.

A VectorIndex is a thin abstraction over ANN (approximate-nearest-neighbor) search.
Its job is to take an embedding and return candidate memory IDs with similarity
scores. It does NOT load full memory rows, reranking, or business logic — that
belongs in the retrieval pipeline in memory_store.py.

Why this lives in its own layer:
- Swap pgvector-hnsw <-> pgvector-ivfflat via ecosystem config, no code change.
- Stub external stores (qdrant, pinecone, weaviate, chroma) now; implement later
  without changing any caller.
- Keep `LaborForgeMemoryStore` focused on domain logic; the vector index focuses
  on how to find K candidates fast.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass(slots=True)
class VectorHit:
    """Result of an ANN search — just enough to look up the full memory later."""
    memory_id: str
    score: float  # cosine similarity in [0.0, 1.0]; higher is better
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class VectorIndexCapabilities:
    """What a given index backend supports. Callers check before using a feature."""
    in_postgres: bool = False          # uses the same Postgres DB as metadata
    supports_metadata_filter: bool = False  # push-down filters (ecosystem, entity, etc.)
    supports_hybrid: bool = False      # returns tsvector/trigram hits alongside vector
    supports_reindex_online: bool = False
    max_dims: int = 1536
    cosine_native: bool = True


class BaseVectorIndex(abc.ABC):
    """
    Base class for vector index implementations.

    Implementations:
      - PgVectorHnsw       (default, in-Postgres, HNSW)
      - PgVectorIvfflat    (in-Postgres, IVFFlat, REINDEX-required)
      - QdrantVectorIndex  (stub)
      - PineconeVectorIndex (stub)
      - WeaviateVectorIndex (stub)
      - ChromaVectorIndex  (stub)

    Lifecycle:
      __init__(ecosystem_id, db, config) — cheap setup only
      ensure_ready() — lazy, idempotent; create index or external resources as needed
      search(...) — ANN call
      upsert(...) — add/update an embedding (no-op for in-Postgres — the main ORM
                    write already persists the vector column; external impls need it)
      delete(...) / batch_delete(...) — remove vectors
      reindex() — rebuild/optimize; may be expensive

    Error model:
      Raise VectorIndexError on provider-side failures. Callers will fall back to
      lexical-only retrieval (retrieval_mode='lexical') and log a degradation event.
    """

    name: str = "base"

    def __init__(
        self,
        *,
        ecosystem_id: int,
        db,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.ecosystem_id = ecosystem_id
        self.db = db
        self.config = config or {}

    @abc.abstractmethod
    def capabilities(self) -> VectorIndexCapabilities:
        """Declare what this index supports. Read before using advanced features."""

    def ensure_ready(self) -> None:
        """
        Lazy setup hook — called before first use. Default is no-op (suits Postgres
        index creation, which is a migration concern). External stubs override to
        validate client credentials.
        """
        return None

    @abc.abstractmethod
    def search(
        self,
        *,
        query_embedding: List[float],
        limit: int,
        filters: Optional[Dict[str, Any]] = None,
        as_of: Optional[Any] = None,
    ) -> List[VectorHit]:
        """
        ANN search. Returns up to `limit` hits sorted by descending similarity.

        Args:
            query_embedding: 1536-dim (or provider-native) vector
            limit: Max hits to return (pre-rerank cap)
            filters: Push-down filters interpreted by the backend. Recognized keys:
                - ecosystem_id (mandatory; RLS enforces but we also filter)
                - entity_type, entity_id
                - memory_category, memory_type
                - about_entity_type, about_entity_id
                - is_institutional
                - min_importance (float)
                - require_current (bool) — valid_to IS NULL only
            as_of: Optional timestamp for temporal queries. If set, only return
                memories where (valid_from IS NULL OR valid_from <= as_of)
                AND (valid_to IS NULL OR valid_to > as_of).

        Returns:
            List[VectorHit] sorted by score descending.
        """

    def upsert(
        self,
        *,
        memory_id: str,
        embedding: List[float],
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Upsert a vector. For in-Postgres backends this is a no-op — the ORM's
        INSERT/UPDATE on agent_memories already persists the vector column.
        External backends override to mirror the vector into their own store.
        """
        return None

    def delete(self, memory_id: str) -> None:
        """Remove one vector. No-op for in-Postgres (FK cascade handles it)."""
        return None

    def batch_delete(self, memory_ids: List[str]) -> int:
        """Bulk remove. Default sequential delete; overrides optimize."""
        count = 0
        for mid in memory_ids:
            self.delete(mid)
            count += 1
        return count

    def reindex(self) -> Dict[str, Any]:
        """Rebuild/optimize the index. Override per backend. Default is no-op."""
        return {"reindexed": False, "reason": "not implemented for this backend"}

    def health(self) -> Dict[str, Any]:
        """Quick health probe — override to actually hit the backend."""
        return {"status": "unknown", "name": self.name}


class VectorIndexError(RuntimeError):
    """Raised on backend failures; callers fall back to lexical retrieval."""
