"""
Write-classifier verdict paths.

Exercises the four verdicts that `modules.memory.write_classifier` produces
and verifies that `apply_classification` applies the correct side effects:

  duplicate   → target's occurrence_count incremented; new row retired
                (valid_to = NOW, supersedes_memory_id = target)
  supersedes  → target's valid_to = NOW + superseded_by = new; new.supersedes = target
  contradicts → both rows have requires_verification=True, both have target
                in contradicts_memory_ids, a `contradicts` memory_link exists
  independent → no side effects; new row is plain-inserted and currently valid

These tests use the deterministic `stub_classifier` fixture so the LLM is not
called. The candidate-finding half (pgvector similarity) runs for real.
"""
from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text as _sql_text

from modules.conversations.memory_store import LaborForgeMemoryStore
from modules.database_rls import rls_ecosystem_context
from modules.memory.write_classifier import WriteVerdict


def _save_memory(
    store: LaborForgeMemoryStore,
    *,
    ecosystem_id: int,
    agent_id: int,
    text: str,
    importance: float = 0.7,
    about_entity_type: str | None = None,
    about_entity_id: int | None = None,
) -> str:
    mid = str(uuid.uuid4())
    store.put(
        (ecosystem_id, "agent", agent_id, "facts"),
        mid,
        {"text": text, "importance": importance, "memory_type": "semantic_fact"},
        about_entity_type=about_entity_type,
        about_entity_id=about_entity_id,
    )
    return mid


def _row(admin_db, memory_id):
    return admin_db.execute(
        _sql_text(
            """
            SELECT memory_id, occurrence_count, valid_to, supersedes_memory_id,
                   superseded_by_memory_id, requires_verification,
                   contradicts_memory_ids::text AS cnt
            FROM agent_memories
            WHERE memory_id = :mid
            """
        ),
        {"mid": memory_id},
    ).fetchone()


class TestWriteClassifier:
    def test_independent_no_side_effects(
        self, admin_db, app_db, ecosystem, plain_agent, semantic_embedder, stub_classifier,
    ):
        """No-op verdict leaves everything untouched — the write just lands."""
        stub_classifier.next_verdict = WriteVerdict.INDEPENDENT

        with rls_ecosystem_context(ecosystem.id):
            store = LaborForgeMemoryStore(app_db, ecosystem_id=ecosystem.id)
            mid = _save_memory(store, ecosystem_id=ecosystem.id, agent_id=plain_agent.id,
                               text="Alice prefers video calls over audio-only")

        row = _row(admin_db, mid)
        assert row is not None
        assert row.occurrence_count == 1
        assert row.valid_to is None
        assert row.supersedes_memory_id is None
        assert row.superseded_by_memory_id is None
        assert row.requires_verification is False

    def test_duplicate_retires_new_and_bumps_target(
        self, admin_db, app_db, ecosystem, plain_agent, semantic_embedder, stub_classifier,
    ):
        """
        Duplicate verdict: target's occurrence_count is incremented, the new
        row gets valid_to = NOW() and points back to the target via
        supersedes_memory_id. We do NOT delete the new row (that path was
        removed to keep the MCP return payload valid).
        """
        with rls_ecosystem_context(ecosystem.id):
            store = LaborForgeMemoryStore(app_db, ecosystem_id=ecosystem.id)

            # First write: independent — becomes the canonical.
            stub_classifier.next_verdict = WriteVerdict.INDEPENDENT
            target_id = _save_memory(
                store, ecosystem_id=ecosystem.id, agent_id=plain_agent.id,
                text="Bob's favorite color is cerulean blue",
            )

            # Second write: classifier says duplicate.
            stub_classifier.next_verdict = WriteVerdict.DUPLICATE
            stub_classifier.next_target_id = target_id
            dup_id = _save_memory(
                store, ecosystem_id=ecosystem.id, agent_id=plain_agent.id,
                text="Bob's favorite color is cerulean blue (second save)",
            )

        target_row = _row(admin_db, target_id)
        dup_row = _row(admin_db, dup_id)

        assert target_row is not None and dup_row is not None
        assert target_row.occurrence_count == 2, "target bumped"
        assert target_row.valid_to is None, "target still current"
        assert dup_row.valid_to is not None, "duplicate retired"
        assert dup_row.supersedes_memory_id == target_id

    def test_supersedes_creates_chain(
        self, admin_db, app_db, ecosystem, plain_agent, semantic_embedder, stub_classifier,
    ):
        """
        Supersedes verdict: target's valid_to=NOW, superseded_by=new; new's
        supersedes_memory_id = target; a refines/supersedes link is recorded.
        """
        with rls_ecosystem_context(ecosystem.id):
            store = LaborForgeMemoryStore(app_db, ecosystem_id=ecosystem.id)

            stub_classifier.next_verdict = WriteVerdict.INDEPENDENT
            old_id = _save_memory(
                store, ecosystem_id=ecosystem.id, agent_id=plain_agent.id,
                text="Charlie works as a Senior Engineer",
                about_entity_type="user", about_entity_id=42,
            )

            stub_classifier.next_verdict = WriteVerdict.SUPERSEDES
            stub_classifier.next_target_id = old_id
            new_id = _save_memory(
                store, ecosystem_id=ecosystem.id, agent_id=plain_agent.id,
                text="Charlie was promoted to Staff Engineer",
                about_entity_type="user", about_entity_id=42,
            )

        old_row = _row(admin_db, old_id)
        new_row = _row(admin_db, new_id)
        assert old_row.valid_to is not None, "old memory retired"
        assert old_row.superseded_by_memory_id == new_id
        assert new_row.supersedes_memory_id == old_id
        assert new_row.valid_to is None, "new memory is current"

    def test_contradicts_flags_both_for_verification(
        self, admin_db, app_db, ecosystem, plain_agent, semantic_embedder, stub_classifier,
    ):
        """
        Contradicts verdict: both rows get requires_verification=True, both
        have the other ID in contradicts_memory_ids, and a bidirectional
        `contradicts` row lands in memory_links.
        """
        with rls_ecosystem_context(ecosystem.id):
            store = LaborForgeMemoryStore(app_db, ecosystem_id=ecosystem.id)

            stub_classifier.next_verdict = WriteVerdict.INDEPENDENT
            first_id = _save_memory(
                store, ecosystem_id=ecosystem.id, agent_id=plain_agent.id,
                text="Dana's shirt size is Medium",
                about_entity_type="user", about_entity_id=99,
            )

            stub_classifier.next_verdict = WriteVerdict.CONTRADICTS
            stub_classifier.next_target_id = first_id
            second_id = _save_memory(
                store, ecosystem_id=ecosystem.id, agent_id=plain_agent.id,
                text="Dana's shirt size is Large",
                about_entity_type="user", about_entity_id=99,
            )

        first_row = _row(admin_db, first_id)
        second_row = _row(admin_db, second_id)
        assert first_row.requires_verification is True
        assert second_row.requires_verification is True
        assert second_id in json.loads(first_row.cnt or "[]")
        assert first_id in json.loads(second_row.cnt or "[]")

        # memory_links row exists. Can be either direction.
        link_count = admin_db.execute(
            _sql_text(
                "SELECT count(*) AS n FROM memory_links "
                "WHERE link_type = 'contradicts' "
                "AND ((source_memory_id = :a AND target_memory_id = :b) "
                "  OR (source_memory_id = :b AND target_memory_id = :a))"
            ),
            {"a": first_id, "b": second_id},
        ).scalar()
        assert link_count >= 1, "expected a contradicts memory_link row"
