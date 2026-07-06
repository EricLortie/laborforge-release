"""
pgvector-ivfflat — alternate in-Postgres ANN backend.

IVFFlat has faster build times and smaller memory footprint than HNSW, at the
cost of query latency and periodic REINDEX as data grows. Use this when:
- Your ecosystem has very large memory volume (>1M vectors) and you can accept
  occasional REINDEX downtime windows.
- Your pgvector build predates HNSW (< 0.5).

Identical query shape to HNSW — the index type differs, the query does not.
So this class inherits search/upsert/delete and only overrides the index-build
step in reindex().
"""
from __future__ import annotations

import logging
from typing import Any, Dict

from sqlalchemy import text

from modules.providers.memory.vector_index.pgvector_hnsw import PgVectorHnsw

logger = logging.getLogger(__name__)


class PgVectorIvfflat(PgVectorHnsw):
    """In-Postgres ANN via pgvector's IVFFlat index + cosine distance."""

    name = "pgvector-ivfflat"

    # IVFFlat quality knob — number of cluster probes per search.
    DEFAULT_PROBES = 10

    def reindex(self) -> Dict[str, Any]:
        """Rebuild IVFFlat. Sized roughly as sqrt(rowcount) lists."""
        try:
            rowcount = self.db.execute(text(
                "SELECT count(*) FROM agent_memories WHERE embedding IS NOT NULL"
            )).scalar() or 0
            import math
            lists = max(10, int(math.sqrt(rowcount)))

            self.db.execute(text("DROP INDEX IF EXISTS ix_agent_memories_embedding_hnsw"))
            self.db.execute(text("DROP INDEX IF EXISTS ix_agent_memories_embedding_ivfflat"))
            self.db.execute(text(f"""
                CREATE INDEX CONCURRENTLY ix_agent_memories_embedding_ivfflat
                ON agent_memories
                USING ivfflat (embedding vector_cosine_ops)
                WITH (lists = {lists})
            """))
            return {"reindexed": True, "backend": self.name, "lists": lists, "rows": rowcount}
        except Exception as e:  # noqa: BLE001
            logger.error("PgVectorIvfflat reindex failed: %s", e)
            return {"reindexed": False, "error": str(e)}

    def search(self, **kwargs):  # type: ignore[override]
        # Set ivfflat.probes for this transaction (analog to hnsw.ef_search).
        probes = int(self.config.get("probes", self.DEFAULT_PROBES))
        try:
            self.db.execute(text(f"SET LOCAL ivfflat.probes = {probes}"))
        except Exception as e:  # noqa: BLE001
            logger.debug("Failed to set ivfflat.probes (non-fatal): %s", e)
        return super().search(**kwargs)
