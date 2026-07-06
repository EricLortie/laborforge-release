"""
Temporal `as_of` retrieval tests.

Exercise the `valid_from` / `valid_to` columns added in migration
7a1e9c0b2d4f. A memory is visible to a query if:

    (valid_from IS NULL OR valid_from <= :as_of)
AND (valid_to   IS NULL OR valid_to   >  :as_of)

so retrieve(as_of=T) reconstructs "what was true at timestamp T" — the core
move that lets the platform answer questions like "who was on the team in
March?" even though the roster has since changed.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text as _sql_text

from modules.conversations.memory_store import LaborForgeMemoryStore
from modules.database_rls import rls_ecosystem_context
from modules.memory.retrieval import HybridRetriever


class TestTemporalQueries:
    def test_as_of_before_valid_from_excludes_memory(
        self, admin_db, app_db, ecosystem, plain_agent, semantic_embedder,
    ):
        """A memory with valid_from=T1 is not visible at T0 < T1."""
        with rls_ecosystem_context(ecosystem.id):
            store = LaborForgeMemoryStore(app_db, ecosystem_id=ecosystem.id)
            mid = str(uuid.uuid4())
            store.put(
                (ecosystem.id, "agent", plain_agent.id, "facts"),
                mid,
                {"text": "Project X launched in production", "importance": 0.8},
            )

            now = datetime.now(timezone.utc)
            admin_db.execute(
                _sql_text(
                    "UPDATE agent_memories SET valid_from = :vf WHERE memory_id = :mid"
                ),
                {"vf": now, "mid": mid},
            )
            admin_db.commit()

            retriever = HybridRetriever(
                db=app_db,
                ecosystem_id=ecosystem.id,
                embedder=store._get_embedding,
            )
            result_before = retriever.retrieve(
                query="project status",
                filters={"entity_type": "agent", "entity_id": plain_agent.id},
                limit=5,
                as_of=now - timedelta(days=7),  # before valid_from
            )
            result_after = retriever.retrieve(
                query="project status",
                filters={"entity_type": "agent", "entity_id": plain_agent.id},
                limit=5,
                as_of=now + timedelta(days=7),  # after valid_from
            )

        before_ids = [m.memory_id for m in result_before.memories]
        after_ids = [m.memory_id for m in result_after.memories]
        assert mid not in before_ids, "memory should not be visible before valid_from"
        assert mid in after_ids, "memory should be visible after valid_from"
        assert result_before.used_as_of is True

    def test_as_of_after_valid_to_excludes_memory(
        self, admin_db, app_db, ecosystem, plain_agent, semantic_embedder,
    ):
        """A memory with valid_to=T1 is not visible at T2 > T1 (superseded)."""
        with rls_ecosystem_context(ecosystem.id):
            store = LaborForgeMemoryStore(app_db, ecosystem_id=ecosystem.id)
            mid = str(uuid.uuid4())
            store.put(
                (ecosystem.id, "agent", plain_agent.id, "facts"),
                mid,
                {"text": "Alex works on the Platform team", "importance": 0.7},
            )

            now = datetime.now(timezone.utc)
            admin_db.execute(
                _sql_text(
                    "UPDATE agent_memories SET valid_to = :vt WHERE memory_id = :mid"
                ),
                {"vt": now, "mid": mid},
            )
            admin_db.commit()

            retriever = HybridRetriever(
                db=app_db,
                ecosystem_id=ecosystem.id,
                embedder=store._get_embedding,
            )
            result_past = retriever.retrieve(
                query="alex team membership",
                filters={"entity_type": "agent", "entity_id": plain_agent.id},
                limit=5,
                as_of=now - timedelta(days=7),  # when it was still valid
            )
            result_future = retriever.retrieve(
                query="alex team membership",
                filters={"entity_type": "agent", "entity_id": plain_agent.id},
                limit=5,
                as_of=now + timedelta(days=7),  # after it was retired
            )

        past_ids = [m.memory_id for m in result_past.memories]
        future_ids = [m.memory_id for m in result_future.memories]
        assert mid in past_ids, "memory should be visible while still valid"
        assert mid not in future_ids, "memory should be excluded after valid_to"

    def test_supersession_chain_reconstructs_past(
        self, admin_db, app_db, ecosystem, plain_agent, semantic_embedder,
    ):
        """
        Two memories on the same subject: OLD with valid_to=T1,
        NEW with valid_from=T1. Querying as_of T0 < T1 returns OLD;
        as_of T2 > T1 returns NEW. This is the useful end state for the
        write-classifier supersedes path.
        """
        from modules.models import AgentMemory

        t1 = datetime.now(timezone.utc)

        with rls_ecosystem_context(ecosystem.id):
            store = LaborForgeMemoryStore(app_db, ecosystem_id=ecosystem.id)
            ns = (ecosystem.id, "agent", plain_agent.id, "facts")
            old_id = str(uuid.uuid4())
            new_id = str(uuid.uuid4())
            store.put(ns, old_id, {"text": "Team size is 5 engineers", "importance": 0.6})
            store.put(ns, new_id, {"text": "Team size is 8 engineers", "importance": 0.6})

            # Wire up the supersession chain as the classifier would.
            admin_db.execute(
                _sql_text(
                    """
                    UPDATE agent_memories SET
                        valid_to = :t1,
                        superseded_by_memory_id = :new_id
                    WHERE memory_id = :old_id
                    """
                ),
                {"t1": t1, "new_id": new_id, "old_id": old_id},
            )
            admin_db.execute(
                _sql_text(
                    """
                    UPDATE agent_memories SET
                        valid_from = :t1,
                        supersedes_memory_id = :old_id
                    WHERE memory_id = :new_id
                    """
                ),
                {"t1": t1, "old_id": old_id, "new_id": new_id},
            )
            admin_db.commit()

            retriever = HybridRetriever(
                db=app_db,
                ecosystem_id=ecosystem.id,
                embedder=store._get_embedding,
            )
            past = retriever.retrieve(
                query="team size",
                filters={"entity_type": "agent", "entity_id": plain_agent.id},
                limit=5,
                as_of=t1 - timedelta(hours=1),
            )
            future = retriever.retrieve(
                query="team size",
                filters={"entity_type": "agent", "entity_id": plain_agent.id},
                limit=5,
                as_of=t1 + timedelta(hours=1),
            )

        past_ids = [m.memory_id for m in past.memories]
        future_ids = [m.memory_id for m in future.memories]
        assert old_id in past_ids and new_id not in past_ids, (
            "past query should see only OLD"
        )
        assert new_id in future_ids and old_id not in future_ids, (
            "future query should see only NEW"
        )
