"""Fail-closed memory visibility enforcement (audit finding V4).

Background
----------
``agent_memories.visibility`` (``private`` / ``ecosystem`` / ``public``) was
only enforced by a Python post-filter (``_filter_memories_for_context``), and
that filter ran **only** when a conversation access-level was supplied
(``visibility_ceiling is not None``). A recall path that arrived without
conversation context skipped the filter entirely and returned every visibility
level within the tenant — an *intra-tenant* disclosure: agent B in ecosystem E
could recall agent A's ``private`` memory.

Postgres RLS (migration 7a1e9c0b2d4f) enforces the *cross-tenant*
``ecosystem_id`` boundary but NOT visibility, so RLS was not a backstop for
this layer.

The fix makes enforcement unconditional and fail-closed:

  * No conversation access-level  -> default to the most-restrictive *safe*
    ceiling (``ecosystem``), which withholds other agents' ``private``
    memories while still returning ``ecosystem`` and ``public`` ones.
  * The memory's owner is exempted from that default ceiling so an agent
    recalling its OWN ``private`` memories still works.
  * An *explicit* conversation ceiling is never widened by the owner
    exemption — a public conversation must not surface even the viewer's own
    private memory.

These tests pin all of the above. They are pure-unit (no DB, no embeddings):
``_filter_memories_for_context`` is exercised against a fake session, and the
``_run_search*`` call sites are exercised with the retriever + metric sinks
mocked so the assertions land squarely on the visibility gate.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from modules.conversations import memory_store as ms
from modules.conversations.memory_store import (
    DEFAULT_RECALL_VISIBILITY_CEILING,
    LaborForgeMemoryStore,
    _filter_memories_for_context,
)
from modules.security.visibility_classifier import VISIBILITY_ECOSYSTEM


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class _FakeRows:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _FakeDB:
    """Minimal stand-in for a Session.

    The only query ``_filter_memories_for_context`` issues selects
    ``memory_id, visibility, creator_agent_id, entity_type, entity_id`` for a
    list of ids. We answer it from an in-memory registry keyed by memory_id;
    a row absent from the registry is simply not returned (the filter then
    treats it as ``private`` — the conservative default we want to verify).
    """

    def __init__(self, registry):
        self._registry = registry

    def execute(self, _stmt, params=None):
        ids = (params or {}).get("ids", []) or []
        rows = [self._registry[i] for i in ids if i in self._registry]
        return _FakeRows(rows)


def _row(memory_id, visibility, *, creator_agent_id=None,
         entity_type="agent", entity_id=None):
    """A fake ``agent_memories`` metadata row (attribute access, like SQLA)."""
    return SimpleNamespace(
        memory_id=memory_id,
        visibility=visibility,
        creator_agent_id=creator_agent_id,
        entity_type=entity_type,
        entity_id=entity_id,
    )


def _mem(memory_id):
    """A retriever output stand-in. The filter only reads ``.memory_id``."""
    return SimpleNamespace(memory_id=memory_id)


# ===========================================================================
# 1. _filter_memories_for_context — the visibility gate itself
# ===========================================================================

class TestFilterMemoriesForContext:
    def test_default_ceiling_strips_foreign_private_keeps_ecosystem_and_public(self):
        """No conversation context -> default ``ecosystem`` ceiling. Another
        agent's ``private`` memory is withheld; ``ecosystem`` and ``public``
        flow through. This is the core intra-tenant disclosure fix."""
        registry = {
            "priv": _row("priv", "private", creator_agent_id=99, entity_id=99),
            "eco": _row("eco", "ecosystem", creator_agent_id=99, entity_id=99),
            "pub": _row("pub", "public", creator_agent_id=99, entity_id=99),
        }
        db = _FakeDB(registry)
        mems = [_mem("priv"), _mem("eco"), _mem("pub")]

        # Viewer is agent 7 — NOT the creator (99) of any row.
        out = _filter_memories_for_context(
            db, mems, DEFAULT_RECALL_VISIBILITY_CEILING, 10,
            viewer_agent_id=7, owner_exempt=True,
        )
        ids = {m.memory_id for m in out}
        assert ids == {"eco", "pub"}
        assert "priv" not in ids

    def test_owner_exempt_keeps_viewers_own_private_by_creator(self):
        """Self-recall: the viewer's own ``private`` memory (matched by
        ``creator_agent_id``) survives the default ceiling."""
        registry = {
            "mine": _row("mine", "private", creator_agent_id=7, entity_id=7),
            "theirs": _row("theirs", "private", creator_agent_id=99, entity_id=99),
        }
        db = _FakeDB(registry)
        out = _filter_memories_for_context(
            db, [_mem("mine"), _mem("theirs")],
            DEFAULT_RECALL_VISIBILITY_CEILING, 10,
            viewer_agent_id=7, owner_exempt=True,
        )
        ids = {m.memory_id for m in out}
        assert ids == {"mine"}

    def test_owner_exempt_keeps_own_private_by_agent_namespace_when_creator_null(self):
        """Legacy rows: ``creator_agent_id`` is NULL but the memory is filed
        under the viewer's own agent namespace (``entity_type='agent'``,
        ``entity_id=viewer``). Still recognized as the viewer's own."""
        registry = {
            "legacy": _row(
                "legacy", "private",
                creator_agent_id=None, entity_type="agent", entity_id=7,
            ),
        }
        db = _FakeDB(registry)
        out = _filter_memories_for_context(
            db, [_mem("legacy")], DEFAULT_RECALL_VISIBILITY_CEILING, 10,
            viewer_agent_id=7, owner_exempt=True,
        )
        assert {m.memory_id for m in out} == {"legacy"}

    def test_explicit_public_ceiling_strips_even_own_private(self):
        """An explicit conversation ceiling is a statement about the surface
        audience and must NOT be widened: a public conversation must not
        surface the viewer's own private memory. ``owner_exempt=False`` here
        (the call sites pass ``owner_exempt=not has_context``)."""
        registry = {
            "mine_priv": _row("mine_priv", "private", creator_agent_id=7, entity_id=7),
            "mine_pub": _row("mine_pub", "public", creator_agent_id=7, entity_id=7),
        }
        db = _FakeDB(registry)
        out = _filter_memories_for_context(
            db, [_mem("mine_priv"), _mem("mine_pub")],
            "public", 10,
            viewer_agent_id=7, owner_exempt=False,
        )
        assert {m.memory_id for m in out} == {"mine_pub"}

    def test_missing_metadata_row_treated_as_private(self):
        """A memory with no metadata row (visibility unknown) is treated as
        ``private`` and withheld under the default ceiling — conservative."""
        db = _FakeDB({})  # no rows at all
        out = _filter_memories_for_context(
            db, [_mem("ghost")], DEFAULT_RECALL_VISIBILITY_CEILING, 10,
            viewer_agent_id=7, owner_exempt=True,
        )
        assert out == []

    def test_no_viewer_id_no_exemption(self):
        """``owner_exempt=True`` but no ``viewer_agent_id`` -> nobody is
        exempt; private is stripped. (Defends against a caller that forgets to
        thread the viewer; fail-closed.)"""
        registry = {"p": _row("p", "private", creator_agent_id=7, entity_id=7)}
        db = _FakeDB(registry)
        out = _filter_memories_for_context(
            db, [_mem("p")], DEFAULT_RECALL_VISIBILITY_CEILING, 10,
            viewer_agent_id=None, owner_exempt=True,
        )
        assert out == []

    def test_default_ceiling_value_is_ecosystem(self):
        """The fail-closed default must keep ecosystem/public and strip
        private — i.e. it is exactly ``ecosystem``."""
        assert DEFAULT_RECALL_VISIBILITY_CEILING == VISIBILITY_ECOSYSTEM


# ===========================================================================
# 2. _run_search* — enforcement is UNCONDITIONAL at the call sites
# ===========================================================================

def _make_store(registry):
    """A store with the constructor bypassed (it issues DB queries we don't
    want here) and a fake session wired in."""
    store = object.__new__(LaborForgeMemoryStore)
    store.db = _FakeDB(registry)
    store.ecosystem_id = 1
    store._get_embedding = lambda *a, **k: None
    return store


class _FakeRetriever:
    """Stand-in for HybridRetriever that returns preset memories regardless of
    the query, so the test isolates the visibility gate."""

    _memories = []

    def __init__(self, *a, **k):
        pass

    def retrieve(self, *a, **k):
        return SimpleNamespace(
            memories=list(self._memories),
            duration_ms=1,
            candidates_scanned=len(self._memories),
            top_similarity=0.9,
            rerank_uplift=None,
            mode="hybrid",
            reranker_used=None,
            degraded=False,
            degradation_reason=None,
        )


@pytest.fixture
def _patched_retrieval():
    """Patch the retriever + metric sinks so ``_run_search*`` runs without a
    real DB / embedding pipeline. The visibility filter still runs for real."""
    with patch("modules.memory.retrieval.HybridRetriever", _FakeRetriever), \
         patch("modules.memory.retrieval.record_retrieval_metric", lambda *a, **k: None), \
         patch.object(ms, "record_retrieval_metrics", lambda *a, **k: None), \
         patch.object(ms, "_resolve_hit_rate_threshold", lambda *a, **k: 0.0):
        yield


def _set_retriever_memories(*memory_ids):
    _FakeRetriever._memories = [_mem(mid) for mid in memory_ids]


@pytest.mark.usefixtures("_patched_retrieval")
class TestRunSearchUnconditionalEnforcement:
    def test_run_search_no_context_applies_default_ceiling(self):
        """``_run_search`` with NO ``conversation_access_level`` still filters:
        a foreign agent's private memory (surfaced via a foreign namespace, so
        the viewer does NOT own it) is dropped; ecosystem survives."""
        registry = {
            "foreign_priv": _row(
                "foreign_priv", "private",
                creator_agent_id=99, entity_type="user", entity_id=500,
            ),
            "eco": _row(
                "eco", "ecosystem",
                creator_agent_id=99, entity_type="user", entity_id=500,
            ),
        }
        store = _make_store(registry)
        _set_retriever_memories("foreign_priv", "eco")

        # Namespace entity is a USER (not the agent) so no namespace-derived
        # viewer ownership; viewer 7 owns neither row.
        result = store._run_search(
            (1, "user", 500, "general"),
            query="anything",
            limit=5,
            viewer_agent_id=7,
        )
        ids = {m.memory_id for m in result.memories}
        assert ids == {"eco"}
        assert "foreign_priv" not in ids

    def test_run_search_self_namespace_keeps_own_private(self):
        """Self-recall via the agent's own namespace ("agent", 7): the viewer
        is derived from the namespace and its own private memory is kept even
        with no conversation context."""
        registry = {
            "own_priv": _row(
                "own_priv", "private",
                creator_agent_id=7, entity_type="agent", entity_id=7,
            ),
        }
        store = _make_store(registry)
        _set_retriever_memories("own_priv")

        # No explicit viewer_agent_id -> derived from namespace entity ("agent", 7).
        result = store._run_search(
            (1, "agent", 7, "general"),
            query="anything",
            limit=5,
        )
        assert {m.memory_id for m in result.memories} == {"own_priv"}

    def test_run_search_about_entity_no_context_strips_foreign_private(self):
        """About-entity recall crosses creators by design; without context it
        must still withhold a foreign agent's private memory and keep the
        viewer's own + ecosystem."""
        registry = {
            "foreign_priv": _row("foreign_priv", "private", creator_agent_id=99, entity_id=99),
            "mine_priv": _row("mine_priv", "private", creator_agent_id=7, entity_id=7),
            "eco": _row("eco", "ecosystem", creator_agent_id=99, entity_id=99),
        }
        store = _make_store(registry)
        _set_retriever_memories("foreign_priv", "mine_priv", "eco")

        result = store._run_search_about_entity(
            ecosystem_id=1,
            about_entity_type="user",
            about_entity_id=500,
            query="anything",
            limit=5,
            viewer_agent_id=7,
        )
        ids = {m.memory_id for m in result.memories}
        assert ids == {"mine_priv", "eco"}
        assert "foreign_priv" not in ids

    def test_run_search_institutional_no_context_strips_foreign_private(self):
        """Institutional recall is ecosystem-wide; a foreign agent's private
        institutional row is withheld without context."""
        registry = {
            "foreign_priv": _row("foreign_priv", "private", creator_agent_id=99, entity_id=99),
            "eco": _row("eco", "ecosystem", creator_agent_id=99, entity_id=99),
            "pub": _row("pub", "public", creator_agent_id=99, entity_id=99),
        }
        store = _make_store(registry)
        _set_retriever_memories("foreign_priv", "eco", "pub")

        result = store._run_search_institutional(
            ecosystem_id=1,
            query="anything",
            limit=5,
            viewer_agent_id=7,
        )
        ids = {m.memory_id for m in result.memories}
        assert ids == {"eco", "pub"}

    def test_run_search_explicit_public_context_strips_own_private(self):
        """With an explicit ``public`` conversation access-level, the owner
        exemption is OFF (has_context=True) — the viewer's own private memory
        is NOT surfaced onto the public surface."""
        registry = {
            "own_priv": _row("own_priv", "private", creator_agent_id=7, entity_type="agent", entity_id=7),
            "own_pub": _row("own_pub", "public", creator_agent_id=7, entity_type="agent", entity_id=7),
        }
        store = _make_store(registry)
        _set_retriever_memories("own_priv", "own_pub")

        result = store._run_search(
            (1, "agent", 7, "general"),
            query="anything",
            limit=5,
            conversation_access_level="public",
            viewer_agent_id=7,
        )
        ids = {m.memory_id for m in result.memories}
        assert ids == {"own_pub"}
        assert "own_priv" not in ids
