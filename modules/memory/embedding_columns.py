"""
Helpers for per-dim embedding column routing.

After alembic e7d4c1a8b2f3, embedding-storing tables (agent_memories,
ontology_entities, mcp_discovered_tools) have per-dim vector columns
(``embedding_1536``, ``embedding_1024``) rather than a single dim-locked
column. Retrieval queries pick the right column based on the dim of the
query embedding.

This module owns the dim→column-name mapping so every retrieval site
agrees on which columns exist. Adding a new dim is one edit here plus
the corresponding ALTER TABLE + CREATE INDEX migration.
"""

from __future__ import annotations

from typing import FrozenSet, List


# Dims provisioned in the schema. Keep in lockstep with:
# - alembic/versions/e7d4c1a8b2f3_embedding_per_dim_columns.py
# - The per-dim columns declared on AgentMemory, OntologyEntity,
#   MCPDiscoveredTool model classes.
#
# Adding a new dim (e.g. 3072 for text-embedding-3-large): write a
# migration that adds `embedding_<dim> vector(<dim>)` + an HNSW index
# on each affected table, then add the dim here.
SUPPORTED_EMBEDDING_DIMS: FrozenSet[int] = frozenset({1536, 1024})


class UnsupportedEmbeddingDim(ValueError):
    """Raised when a query embedding's dim has no matching column."""


def column_for_dim(dim: int) -> str:
    """
    Return the column name that holds vectors of ``dim`` dimensions.

    Same naming convention across all embedding-storing tables —
    ``agent_memories.embedding_1024``,
    ``ontology_entities.embedding_1024``,
    ``mcp_discovered_tools.embedding_1024``, etc. Callers do their own
    table prefixing.

    Raises ``UnsupportedEmbeddingDim`` with an actionable message when
    the dim isn't provisioned. Silent return-empty would be worse — a
    real call site that produced an unexpected dim wants to know.
    """
    if dim not in SUPPORTED_EMBEDDING_DIMS:
        raise UnsupportedEmbeddingDim(
            f"Embedding dim {dim} is not provisioned in the schema. "
            f"Provisioned: {sorted(SUPPORTED_EMBEDDING_DIMS)}. To add a new dim, "
            f"write an alembic migration that adds embedding_{dim} vector({dim}) "
            f"+ HNSW index on each embedding-storing table, then update "
            f"modules.memory.embedding_columns.SUPPORTED_EMBEDDING_DIMS."
        )
    return f"embedding_{dim}"


def column_for_vector(vec: List[float]) -> str:
    """
    Shortcut: derive the column name from a vector's actual length.

    Useful at query construction time where you have the embedding in
    hand and just need to know which column to read from.
    """
    return column_for_dim(len(vec))
