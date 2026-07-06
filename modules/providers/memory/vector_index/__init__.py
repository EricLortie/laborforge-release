"""
Pluggable vector index layer for the native memory provider.

The vector index is a sub-component of the memory provider: it handles how
embeddings are stored and how ANN search is executed. The memory provider
(native / mem0 / zep) is the end-to-end store; the vector index is the
specific substrate the native provider uses.

For launch we ship two in-Postgres implementations (pgvector-hnsw, -ivfflat)
and stubs for qdrant, pinecone, weaviate, chroma. External stubs raise a clear
error on init so failed configuration is loud, not silent.

Usage:
    from modules.providers.memory.vector_index import get_vector_index

    idx = get_vector_index(db, ecosystem_id)
    results = idx.search(query_embedding, limit=20, filters={...})
"""
from modules.providers.memory.vector_index.base import BaseVectorIndex, VectorHit
from modules.providers.memory.vector_index.factory import (
    VectorIndexFactory,
    get_vector_index,
)

__all__ = [
    "BaseVectorIndex",
    "VectorHit",
    "VectorIndexFactory",
    "get_vector_index",
]
