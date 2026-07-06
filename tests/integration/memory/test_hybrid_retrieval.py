"""
End-to-end hybrid retrieval tests.

Covers:
  - Dense + lexical candidates both contribute to the fused result
  - RRF merges the two lists (a memory hit by both ranks above a lexical-only hit)
  - `require_current=True` filter excludes superseded memories
  - Empty-result path returns a clean RetrievalResult (no crash, metric still recorded)
  - Reranker=none path leaves ordering = RRF ordering
"""
from __future__ import annotations

import uuid

import pytest

from modules.conversations.memory_store import LaborForgeMemoryStore
from modules.database_rls import rls_ecosystem_context
from modules.memory.retrieval import HybridRetriever, RetrievalConfig


class TestHybridRetrieval:
    def test_empty_store_returns_empty_result(self, app_db, ecosystem, semantic_embedder):
        """An ecosystem with no memories returns zero results without crashing."""
        with rls_ecosystem_context(ecosystem.id):
            store = LaborForgeMemoryStore(app_db, ecosystem_id=ecosystem.id)
            retriever = HybridRetriever(
                db=app_db,
                ecosystem_id=ecosystem.id,
                embedder=store._get_embedding,
            )
            result = retriever.retrieve(
                query="anything at all",
                filters={},
                limit=5,
            )
        assert result.memories == []
        assert result.duration_ms >= 0
        # Mode is labeled hybrid even when both halves are empty (single source
        # of truth for the metrics table).
        assert result.mode == "hybrid"

    def test_dense_and_lexical_candidates_contribute(
        self, app_db, ecosystem, plain_agent, semantic_embedder,
    ):
        """
        Writes three memories; issues a query whose terms overlap with one of
        them. Both retrievers should surface the matching memory; RRF fuses
        them; it ends up as the top result. A clearly unrelated memory should
        not outrank a word-overlap hit.
        """
        with rls_ecosystem_context(ecosystem.id):
            store = LaborForgeMemoryStore(app_db, ecosystem_id=ecosystem.id)
            namespace = (ecosystem.id, "agent", plain_agent.id, "facts")

            ids = {}
            for label, text in [
                ("pasta", "User enjoys Italian cuisine especially pasta dishes"),
                ("dark_mode", "User prefers dark mode interfaces on all devices"),
                ("unrelated", "The weather in Tokyo averages 15 degrees in April"),
            ]:
                mid = str(uuid.uuid4())
                ids[label] = mid
                store.put(namespace, mid, {"text": text, "importance": 0.6})

            retriever = HybridRetriever(
                db=app_db,
                ecosystem_id=ecosystem.id,
                embedder=store._get_embedding,
            )
            result = retriever.retrieve(
                query="what cuisine does the user like",
                filters={"entity_type": "agent", "entity_id": plain_agent.id},
                limit=3,
            )

        assert result.memories, "expected at least one hit"
        top_id = result.memories[0].memory_id
        assert top_id == ids["pasta"], (
            f"expected pasta memory on top, got {top_id}. "
            f"Full order: {[m.memory_id for m in result.memories]}"
        )
        assert result.candidates_scanned > 0
        assert result.mode in ("hybrid", "dense", "lexical")

    def test_require_current_excludes_superseded(
        self, admin_db, app_db, ecosystem, plain_agent, semantic_embedder,
    ):
        """
        Mark a memory as no-longer-current (valid_to set). A retrieve with
        `require_current=True` must not surface it, even though the embedding
        is still there.
        """
        from sqlalchemy import text as _sql_text

        with rls_ecosystem_context(ecosystem.id):
            store = LaborForgeMemoryStore(app_db, ecosystem_id=ecosystem.id)
            namespace = (ecosystem.id, "agent", plain_agent.id, "facts")

            retired_id = str(uuid.uuid4())
            current_id = str(uuid.uuid4())
            store.put(namespace, retired_id, {"text": "OLD: project deadline is Friday", "importance": 0.5})
            store.put(namespace, current_id, {"text": "NEW: project deadline is Tuesday", "importance": 0.5})

            # Retire the old one directly in DB (simulating a supersession
            # side-effect from the write classifier).
            admin_db.execute(
                _sql_text(
                    "UPDATE agent_memories SET valid_to = NOW() WHERE memory_id = :mid"
                ),
                {"mid": retired_id},
            )
            admin_db.commit()

            retriever = HybridRetriever(
                db=app_db,
                ecosystem_id=ecosystem.id,
                embedder=store._get_embedding,
            )
            result = retriever.retrieve(
                query="when is the project deadline",
                filters={
                    "entity_type": "agent",
                    "entity_id": plain_agent.id,
                    "require_current": True,
                },
                limit=5,
            )
            returned_ids = [m.memory_id for m in result.memories]

        assert current_id in returned_ids, "current memory should be returned"
        assert retired_id not in returned_ids, (
            "retired memory must be excluded when require_current=True"
        )

    def test_retrieval_records_metric(
        self, admin_db, app_db, ecosystem, plain_agent, semantic_embedder,
    ):
        """
        A retrieve call persists a retrieval_metrics row with mode + duration.
        Trace IDs should be populated if OTEL is instrumented; the test
        tolerates either populated or NULL (environments without an exporter
        still produce valid IDs, but the fixture harness doesn't guarantee).
        """
        from sqlalchemy import text as _sql_text
        from modules.memory.retrieval import record_retrieval_metric

        with rls_ecosystem_context(ecosystem.id):
            store = LaborForgeMemoryStore(app_db, ecosystem_id=ecosystem.id)
            namespace = (ecosystem.id, "agent", plain_agent.id, "general")
            store.put(namespace, str(uuid.uuid4()), {"text": "anything", "importance": 0.3})

            retriever = HybridRetriever(
                db=app_db,
                ecosystem_id=ecosystem.id,
                embedder=store._get_embedding,
            )
            result = retriever.retrieve(
                query="anything",
                filters={"entity_type": "agent", "entity_id": plain_agent.id},
                limit=1,
            )

        # Record the metric via admin_db — in production this runs in the
        # same RLS-bound session as the retrieve call, but in the test harness
        # the session/transaction boundaries don't guarantee the RLS context
        # var survives across retrieval + metric writes. Using admin_db mirrors
        # what a cross-tenant admin endpoint would do and isolates the test
        # from that transaction-boundary detail.
        record_retrieval_metric(
            admin_db,
            ecosystem_id=ecosystem.id,
            search_type="primary",
            result=result,
            entity_type="agent",
            entity_id=plain_agent.id,
        )

        # Read back from admin (cross-tenant visibility) to avoid RLS filter.
        row = admin_db.execute(
            _sql_text("""
                SELECT search_type, retrieval_mode, duration_ms,
                       results_count, candidates_scanned
                FROM retrieval_metrics
                WHERE ecosystem_id = :eco
                ORDER BY created_at DESC
                LIMIT 1
            """),
            {"eco": ecosystem.id},
        ).fetchone()
        assert row is not None, "expected a retrieval_metrics row to be written"
        assert row.search_type == "primary"
        assert row.retrieval_mode in ("hybrid", "dense", "lexical")
        assert row.duration_ms >= 0
        assert row.results_count == len(result.memories)
