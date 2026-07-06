"""
pgvector-hnsw — default in-Postgres ANN backend.

HNSW is the recommended pgvector index for read-heavy workloads with frequent
updates. Build is slower than IVFFlat but query latency is lower and no periodic
REINDEX is required as data grows.

This implementation is SQL-only — no external service, no network hop, and no
separate metadata store. The vector column and the HNSW index were both created
by the Phase 1 migration; we just query them.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy import text

from modules.providers.memory.vector_index.base import (
    BaseVectorIndex,
    VectorHit,
    VectorIndexCapabilities,
    VectorIndexError,
)

logger = logging.getLogger(__name__)


class PgVectorHnsw(BaseVectorIndex):
    """In-Postgres ANN via pgvector's HNSW index + cosine distance."""

    name = "pgvector-hnsw"

    # HNSW search quality knob. Higher = better recall, more work per query.
    # Per-ecosystem override via config.search_ef; platform default here.
    DEFAULT_SEARCH_EF = 64

    def capabilities(self) -> VectorIndexCapabilities:
        return VectorIndexCapabilities(
            in_postgres=True,
            supports_metadata_filter=True,
            supports_hybrid=True,       # same Postgres, hybrid is a JOIN
            supports_reindex_online=True,  # CREATE INDEX CONCURRENTLY
            max_dims=1536,
            cosine_native=True,
        )

    def search(
        self,
        *,
        query_embedding: List[float],
        limit: int,
        filters: Optional[Dict[str, Any]] = None,
        as_of: Optional[Any] = None,
    ) -> List[VectorHit]:
        filters = filters or {}

        # HNSW ef_search — per-connection, applies only to the current transaction
        # when set with SET LOCAL. We use a session-level SET here; pgvector reads
        # this before the index probe.
        ef = int(self.config.get("search_ef", self.DEFAULT_SEARCH_EF))

        # Build WHERE clause from recognized filters. We deliberately parameterize
        # everything; no string interpolation of user data.
        where_parts: List[str] = []
        params: Dict[str, Any] = {}

        # Always carry ecosystem_id even though RLS enforces it — push-down helps
        # the planner trim the partial index.
        if "ecosystem_id" in filters:
            where_parts.append("ecosystem_id = :ecosystem_id")
            params["ecosystem_id"] = filters["ecosystem_id"]

        if filters.get("entity_type") is not None:
            where_parts.append("entity_type = :entity_type")
            params["entity_type"] = filters["entity_type"]
        if filters.get("entity_id") is not None:
            where_parts.append("entity_id = :entity_id")
            params["entity_id"] = filters["entity_id"]

        if filters.get("memory_category") is not None:
            where_parts.append("memory_category = :memory_category")
            params["memory_category"] = filters["memory_category"]
        if filters.get("memory_type") is not None:
            where_parts.append("memory_type = :memory_type")
            params["memory_type"] = filters["memory_type"]

        if filters.get("about_entity_type") is not None:
            where_parts.append("about_entity_type = :about_entity_type")
            params["about_entity_type"] = filters["about_entity_type"]
        if filters.get("about_entity_id") is not None:
            where_parts.append("about_entity_id = :about_entity_id")
            params["about_entity_id"] = filters["about_entity_id"]

        if "is_institutional" in filters and filters["is_institutional"] is not None:
            where_parts.append("is_institutional = :is_institutional")
            params["is_institutional"] = bool(filters["is_institutional"])

        # Conversation-scoped breadcrumbs + creator provenance (multi-agent
        # authoring initiative). NULL filter means "any" — preserves legacy
        # cross-conversation visibility for unscoped searches.
        if filters.get("conversation_id") is not None:
            where_parts.append("conversation_id = :conversation_id")
            params["conversation_id"] = int(filters["conversation_id"])
        if filters.get("creator_agent_id") is not None:
            where_parts.append("creator_agent_id = :creator_agent_id")
            params["creator_agent_id"] = int(filters["creator_agent_id"])

        if filters.get("min_importance") is not None:
            where_parts.append("importance_score >= :min_importance")
            params["min_importance"] = float(filters["min_importance"])

        # Temporal filter: require_current prunes superseded facts.
        if filters.get("require_current"):
            where_parts.append("valid_to IS NULL")

        # Point-in-time query: reconstruct what was "true" at `as_of`.
        if as_of is not None:
            where_parts.append(
                "(valid_from IS NULL OR valid_from <= :as_of) "
                "AND (valid_to IS NULL OR valid_to > :as_of)"
            )
            params["as_of"] = as_of

        # Per-dim routing: pick the column matching the query vector's
        # dim. The embedding_dim filter is redundant with the column
        # being non-null (only one per-dim column has data per row), but
        # it lets the planner use ix_<table>_embedding_dim instead of
        # scanning rows of the wrong dim.
        from modules.memory.embedding_columns import column_for_vector
        emb_col = column_for_vector(query_embedding)
        emb_dim = len(query_embedding)
        where_parts.append(f"{emb_col} IS NOT NULL")
        where_parts.append("embedding_dim = :emb_dim")
        params["emb_dim"] = emb_dim

        where_sql = " AND ".join(where_parts) if where_parts else "TRUE"

        # pgvector cosine distance: operator <=> returns 1 - cosine_similarity.
        # We convert back to a [0, 1] similarity in the result. The
        # column name is interpolated from `column_for_vector` which only
        # returns names from the known SUPPORTED_EMBEDDING_DIMS set, so
        # this isn't an injection vector.
        query_sql = text(f"""
            SELECT
                memory_id,
                1.0 - ({emb_col} <=> (:qvec)::vector) AS score
            FROM agent_memories
            WHERE {where_sql}
            ORDER BY {emb_col} <=> (:qvec)::vector
            LIMIT :lim
        """)

        params["qvec"] = _format_vector(query_embedding)
        params["lim"] = int(limit)

        try:
            # HNSW ef_search is a planner hint — set it on the connection for this
            # query. SET LOCAL scopes it to the current transaction.
            self.db.execute(text(f"SET LOCAL hnsw.ef_search = {ef}"))
            rows = self.db.execute(query_sql, params).fetchall()
        except Exception as e:  # noqa: BLE001
            logger.error(
                "PgVectorHnsw search failed: %s",
                e,
                extra={"category": "vector_index", "index": self.name},
            )
            raise VectorIndexError(str(e)) from e

        return [
            VectorHit(
                memory_id=row.memory_id,
                score=float(row.score),
            )
            for row in rows
        ]

    def reindex(self) -> Dict[str, Any]:
        """Rebuild HNSW concurrently. Safe in production."""
        try:
            self.db.execute(text("DROP INDEX IF EXISTS ix_agent_memories_embedding_hnsw"))
            self.db.execute(text("""
                CREATE INDEX CONCURRENTLY ix_agent_memories_embedding_hnsw
                ON agent_memories
                USING hnsw (embedding vector_cosine_ops)
                WITH (m = 16, ef_construction = 64)
            """))
            return {"reindexed": True, "backend": self.name}
        except Exception as e:  # noqa: BLE001
            logger.error("PgVectorHnsw reindex failed: %s", e)
            return {"reindexed": False, "error": str(e)}

    def health(self) -> Dict[str, Any]:
        try:
            row = self.db.execute(text(
                "SELECT count(*) FROM pg_indexes "
                "WHERE tablename='agent_memories' AND indexname='ix_agent_memories_embedding_hnsw'"
            )).scalar() or 0
            return {
                "status": "healthy" if row > 0 else "degraded",
                "name": self.name,
                "index_exists": bool(row),
            }
        except Exception as e:  # noqa: BLE001
            return {"status": "unhealthy", "name": self.name, "error": str(e)}


def _format_vector(embedding: List[float]) -> str:
    """
    pgvector's literal format is '[x,y,z,...]'. psycopg/asyncpg can bind a Python
    list directly when pgvector.psycopg is registered, but we keep the formatter
    local so this file has no dependency surface beyond SQLAlchemy.
    """
    return "[" + ",".join(f"{float(x):.6g}" for x in embedding) + "]"
