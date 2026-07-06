"""
External vector-store stubs: Qdrant, Pinecone, Weaviate, Chroma.

These are intentionally not implemented for launch — they are here so that:
- Ecosystem config can reference them without raising a registry error.
- Docs and UI selectors show them as "configured but not yet installed".
- The first real implementation is a focused, small change: fill in one class.

When you implement any of these:
  1. Replace the NotImplementedError with real client setup in __init__.
  2. Implement search(), upsert(), delete(), batch_delete(), reindex(), health().
  3. Ensure multi-tenancy: one collection/namespace/class per ecosystem_id. Never
     share a collection across ecosystems — it's the single easiest way to leak
     data in a multi-tenant system.
  4. Mirror metadata filters (ecosystem_id, entity_type, entity_id, about_entity,
     is_institutional, min_importance, require_current, as_of).
  5. Add a requirements entry + an integration test that can be skipped when the
     backend is unreachable (the test fixture decides).

The stubs raise on ensure_ready(), not on construction, so `search_type='stub'`
configs don't break app startup; they only fail when actually used.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from modules.providers.memory.vector_index.base import (
    BaseVectorIndex,
    VectorHit,
    VectorIndexCapabilities,
    VectorIndexError,
)


class _NotImplementedVectorIndex(BaseVectorIndex):
    """Shared skeleton for all external stubs — fail loudly on first real use."""

    vendor: str = "external"
    package_hint: str = ""

    def capabilities(self) -> VectorIndexCapabilities:
        return VectorIndexCapabilities(
            in_postgres=False,
            supports_metadata_filter=True,
            supports_hybrid=False,
            supports_reindex_online=True,
            max_dims=1536,
            cosine_native=True,
        )

    def ensure_ready(self) -> None:
        raise VectorIndexError(
            f"{self.name} is configured for ecosystem {self.ecosystem_id} but not "
            f"implemented yet. Install dependency and implement "
            f"modules/providers/memory/vector_index/{self.name}.py. "
            f"Hint: {self.package_hint or 'see vendor docs'}"
        )

    def search(
        self,
        *,
        query_embedding: List[float],
        limit: int,
        filters: Optional[Dict[str, Any]] = None,
        as_of: Optional[Any] = None,
    ) -> List[VectorHit]:
        self.ensure_ready()
        return []

    def health(self) -> Dict[str, Any]:
        return {
            "status": "unimplemented",
            "name": self.name,
            "vendor": self.vendor,
            "package_hint": self.package_hint,
        }


class QdrantVectorIndex(_NotImplementedVectorIndex):
    name = "qdrant"
    vendor = "Qdrant"
    package_hint = "pip install qdrant-client; set QDRANT_URL + QDRANT_API_KEY"


class PineconeVectorIndex(_NotImplementedVectorIndex):
    name = "pinecone"
    vendor = "Pinecone"
    package_hint = "pip install pinecone-client; set PINECONE_API_KEY + PINECONE_ENVIRONMENT"


class WeaviateVectorIndex(_NotImplementedVectorIndex):
    name = "weaviate"
    vendor = "Weaviate"
    package_hint = "pip install weaviate-client; set WEAVIATE_URL + WEAVIATE_API_KEY"


class ChromaVectorIndex(_NotImplementedVectorIndex):
    name = "chroma"
    vendor = "Chroma"
    package_hint = "pip install chromadb; set CHROMA_HOST + CHROMA_PORT"
