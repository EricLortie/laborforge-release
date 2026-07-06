"""Tests for the memory degraded-recall honesty contract.

Bug class (mirrors the RAG SearchResponse.degraded fix, PR #741): when the
embedding provider is down/exhausted (live repro: openrouter 402), a
semantic memory recall silently dropped its dense leg to lexical-only and
returned ``status=success, memories=[], count=0`` — indistinguishable from
"the agent has no such memory" to agents, smoke tests, and operators. The
save side had the twin: a memory persisted during the outage reported a
clean success even though it landed WITHOUT a vector and would never be
found by semantic recall until a backfill ran.

These tests pin the honesty contract end to end:

  1. EmbeddingUnavailableError carries the structured reason (and stays a
     RuntimeError so legacy handlers keep catching it).
  2. HybridRetriever flags RetrievalResult.degraded ONLY for genuine
     embedding failures — not for an administratively-disabled pipeline
     (lexical-only by design) and not for a legitimately-empty corpus.
  3. NativeMemoryProvider.search_with_diagnostics threads the signal into a
     SearchDiagnostics.
  4. recall_agent_memory surfaces status="degraded" + a message instead of
     a misleading empty success.
  5. save_agent_memory reports embedding_status="stored_without_embedding"
     and queues a backfill when the full-path embed fails.

The same contract is pinned for the three TWIN surfaces that previously
still returned success-with-zero (or save-without-signal) during an
embedding outage:

  6. recall_about_entity / recall_institutional surface status="degraded"
     via the new *_with_diagnostics store methods.
  7. save_institutional_knowledge reports stored_without_embedding + queues
     a backfill, with the disabled/unconfigured note distinct from an outage.
  8. The about-entity / institutional store wrappers keep the legacy
     dict-list shape while the *_with_diagnostics variants return the full
     RetrievalResult.

All unit-level — no DB, no live embedding provider.
"""

from __future__ import annotations

import asyncio
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# 1. EmbeddingUnavailableError — the structured signal the retriever reads
# ---------------------------------------------------------------------------


class TestEmbeddingUnavailableError:
    def test_is_runtime_error_subclass(self):
        """Legacy callers catch RuntimeError/Exception around _get_embedding;
        the typed exception must stay catchable by them."""
        from modules.services.embedding_service import EmbeddingUnavailableError

        err = EmbeddingUnavailableError(reason="call_failed", error_detail="402")
        assert isinstance(err, RuntimeError)

    def test_carries_reason_and_detail(self):
        from modules.services.embedding_service import EmbeddingUnavailableError

        err = EmbeddingUnavailableError(reason="call_failed", error_detail="openrouter 402")
        assert err.reason == "call_failed"
        assert err.error_detail == "openrouter 402"
        assert "call_failed" in str(err)

    def test_disabled_preserves_legacy_message_shape(self):
        """The pre-refactor contract raised RuntimeError('Embeddings disabled')
        for the disabled case; keep that message so any string-matching
        handler still works."""
        from modules.services.embedding_service import EmbeddingUnavailableError

        err = EmbeddingUnavailableError(reason="disabled", error_detail=None)
        assert str(err) == "Embeddings disabled"


# ---------------------------------------------------------------------------
# 2. HybridRetriever — degraded classification
# ---------------------------------------------------------------------------


class TestRetrieverDegradedClassification:
    """The retriever distinguishes three empty-result causes:
    genuine embedding failure (degraded), intentional disable (not degraded,
    lexical-only by config), and an empty corpus on a healthy embed."""

    @staticmethod
    def _retriever(embedder):
        from modules.memory.retrieval import HybridRetriever

        return HybridRetriever(db=MagicMock(), ecosystem_id=1, embedder=embedder)

    _FILTERS = {"entity_type": "agent", "entity_id": 42}

    def test_genuine_failure_marks_degraded(self):
        from modules.services.embedding_service import EmbeddingUnavailableError

        def boom(_q):
            raise EmbeddingUnavailableError(reason="call_failed", error_detail="openrouter 402")

        r = self._retriever(boom)
        with patch.object(r, "_lexical_search", return_value=[]):
            result = r.retrieve(query="what is my favorite food?", filters=self._FILTERS)

        assert result.degraded is True
        assert result.degradation_reason and "call_failed" in result.degradation_reason
        assert result.memories == []

    def test_empty_response_marks_degraded(self):
        from modules.services.embedding_service import EmbeddingUnavailableError

        def boom(_q):
            raise EmbeddingUnavailableError(reason="empty_response", error_detail="falsy vector")

        r = self._retriever(boom)
        with patch.object(r, "_lexical_search", return_value=[]):
            result = r.retrieve(query="x", filters=self._FILTERS)
        assert result.degraded is True

    def test_unrecognized_error_defaults_to_degraded(self):
        """A non-typed exception has no reason → treat as a genuine failure
        (the honest default), not a silent lexical fallback."""
        def boom(_q):
            raise ValueError("something unexpected in the embedder")

        r = self._retriever(boom)
        with patch.object(r, "_lexical_search", return_value=[]):
            result = r.retrieve(query="x", filters=self._FILTERS)
        assert result.degraded is True

    def test_disabled_is_not_degraded(self):
        """Administratively disabled embeddings → lexical-only is the
        intended steady state, not an outage. Don't cry wolf."""
        from modules.services.embedding_service import EmbeddingUnavailableError

        def disabled(_q):
            raise EmbeddingUnavailableError(reason="disabled", error_detail="off")

        r = self._retriever(disabled)
        with patch.object(r, "_lexical_search", return_value=[]):
            result = r.retrieve(query="x", filters=self._FILTERS)
        assert result.degraded is False
        assert result.degradation_reason is None

    def test_no_model_is_not_degraded(self):
        from modules.services.embedding_service import EmbeddingUnavailableError

        def no_model(_q):
            raise EmbeddingUnavailableError(reason="no_model", error_detail="unset")

        r = self._retriever(no_model)
        with patch.object(r, "_lexical_search", return_value=[]):
            result = r.retrieve(query="x", filters=self._FILTERS)
        assert result.degraded is False

    def test_healthy_embed_empty_corpus_not_degraded(self):
        """The key non-regression: a healthy embed that simply finds nothing
        must NOT be flagged degraded — that's a real 'no such memory'."""
        r = self._retriever(lambda _q: [0.1] * 1536)
        idx = MagicMock()
        idx.name = "test-index"
        idx.search.return_value = []
        with patch.object(r, "_get_vector_index", return_value=idx), \
             patch.object(r, "_lexical_search", return_value=[]):
            result = r.retrieve(query="x", filters=self._FILTERS)
        assert result.degraded is False
        assert result.degradation_reason is None
        assert result.memories == []


# ---------------------------------------------------------------------------
# 3. NativeMemoryProvider.search_with_diagnostics — threads the signal
# ---------------------------------------------------------------------------


class TestNativeProviderDiagnostics:
    def test_threads_degraded_signal_and_maps_results(self):
        from modules.providers.memory.native import NativeMemoryProvider
        from modules.providers.memory.base import SearchDiagnostics

        prov = MagicMock(spec=NativeMemoryProvider)
        mem = MagicMock()
        mem.to_dict.return_value = {
            "id": "m1", "text": "I like ramen", "score": 0.91,
            "category": "preferences", "importance": 0.6, "created_at": "",
            "data": {},
        }
        prov._store = MagicMock()
        prov._store.search_with_diagnostics.return_value = SimpleNamespace(
            memories=[mem],
            degraded=True,
            degradation_reason="query embedding failed (reason=call_failed): 402",
            mode="lexical",
        )

        diag = NativeMemoryProvider.search_with_diagnostics(
            prov, (1, "agent", 42, "preferences"), "favorite food"
        )

        assert isinstance(diag, SearchDiagnostics)
        assert diag.degraded is True
        assert diag.mode == "lexical"
        assert "call_failed" in diag.degradation_reason
        assert len(diag.results) == 1
        assert diag.results[0].memory_id == "m1"
        assert diag.results[0].content == "I like ramen"

    def test_base_default_never_degraded(self):
        """Providers that don't observe embedding health (Mem0 etc.) fall back
        to the graceful wrapper: real results, degraded=False."""
        from modules.providers.memory.base import BaseMemoryProvider, SearchResult

        prov = MagicMock(spec=BaseMemoryProvider)
        prov.search.return_value = [
            SearchResult(memory_id="x", content="c", score=0.5,
                         category="general", importance=0.5, created_at="")
        ]
        diag = BaseMemoryProvider.search_with_diagnostics(
            prov, (1, "agent", 1, "general"), "q"
        )
        assert diag.degraded is False
        assert len(diag.results) == 1


# ---------------------------------------------------------------------------
# 4. recall_agent_memory — surfaces status="degraded"
# ---------------------------------------------------------------------------


class TestRecallSurfacesDegraded:
    @staticmethod
    def _recall(**kwargs):
        from modules.mcp_servers.memory.server import MemoryServer

        return MemoryServer._recall_agent_memory.__wrapped__(**kwargs)

    def _mock_self(self):
        mock_self = MagicMock()
        mock_self.DEFAULT_CATEGORY = "general"
        mock_self._get_db_session.return_value = MagicMock()
        return mock_self

    def test_degraded_recall_reports_degraded_status(self):
        from modules.providers.memory.base import SearchDiagnostics

        diag = SearchDiagnostics(
            results=[],
            degraded=True,
            degradation_reason="query embedding failed (reason=call_failed): 402",
            mode="lexical",
        )
        store = MagicMock()
        store.search_with_diagnostics.return_value = diag

        with patch("modules.providers.memory.get_memory_provider", return_value=store):
            out = asyncio.run(self._recall(
                self=self._mock_self(),
                query="favorite food",
                ecosystem_id=1,
                agent_id=42,
            ))

        assert out["status"] == "degraded"
        assert out["count"] == 0
        assert out["retrieval_mode"] == "lexical"
        assert "call_failed" in out["degradation_reason"]
        assert "search_errors" in out and out["search_errors"]
        # The message must tell the agent NOT to read empty as "absent".
        assert "message" in out and "does NOT mean" in out["message"]

    def test_healthy_recall_reports_success(self):
        from modules.providers.memory.base import SearchDiagnostics, SearchResult

        diag = SearchDiagnostics(
            results=[
                SearchResult(memory_id="m1", content="I like ramen", score=0.9,
                             category="preferences", importance=0.6, created_at="")
            ],
            degraded=False,
            degradation_reason=None,
            mode="hybrid",
        )
        store = MagicMock()
        store.search_with_diagnostics.return_value = diag

        with patch("modules.providers.memory.get_memory_provider", return_value=store):
            out = asyncio.run(self._recall(
                self=self._mock_self(),
                query="favorite food",
                ecosystem_id=1,
                agent_id=42,
            ))

        assert out["status"] == "success"
        assert out["count"] == 1
        assert out["retrieval_mode"] == "hybrid"
        assert "degradation_reason" not in out
        assert "message" not in out


# ---------------------------------------------------------------------------
# 5. save_agent_memory — embedding_status honesty on full-path embed failure
# ---------------------------------------------------------------------------


class TestSaveEmbeddingStatus:
    @staticmethod
    def _save(**kwargs):
        from modules.mcp_servers.memory.server import MemoryServer

        return MemoryServer._save_agent_memory.__wrapped__(**kwargs)

    def _run_save(self, embedding_result, *, importance=0.8, category="facts"):
        """Drive the full save path with a controllable embedding result.

        Returns (response_dict, backfill_mock) so callers can assert on both
        the reported embedding_status and whether a backfill was queued.
        importance >= 0.5 forces the full (non-fast) path where the bug lived.
        """
        from modules.services.embedding_service import EmbeddingResult  # noqa: F401

        mock_self = MagicMock()
        mock_self.DEFAULT_CATEGORY = "general"
        mock_self._get_admin_db_session.return_value = MagicMock()

        store = MagicMock()
        store.compute_embedding_result.return_value = embedding_result
        store.find_similar_memories.return_value = []
        store.put.return_value = None

        category_config = SimpleNamespace(
            requires_verification=False,
            default_ttl=None,
            default_importance=0.5,
            verification_prompt_template=None,
        )
        backfill = MagicMock()

        with ExitStack() as stack:
            stack.enter_context(
                patch("modules.providers.memory.get_memory_provider", return_value=store)
            )
            stack.enter_context(
                patch("modules.memory.capability_gate.enforce_write_capability",
                      return_value=None)
            )
            stack.enter_context(
                patch("modules.memory.capability_gate.infer_requested_capability",
                      return_value="write_own")
            )
            stack.enter_context(
                patch("modules.memory_categories.get_category_config",
                      return_value=category_config)
            )
            stack.enter_context(
                patch("modules.memory_categories.detect_error_category",
                      return_value=None)
            )
            stack.enter_context(
                patch("modules.tasks.memory_tasks.backfill_memory_embedding", backfill)
            )
            out = asyncio.run(self._save(
                self=mock_self,
                content="The Q3 board meeting is on the 14th",
                category=category,
                importance=importance,
                ecosystem_id=1,
                agent_id=42,
                conversation_id=None,
            ))
        return out, backfill

    def test_embed_failure_reports_stored_without_embedding(self):
        from modules.services.embedding_service import EmbeddingResult

        degraded = EmbeddingResult(degraded=True, reason="call_failed",
                                   error_detail="openrouter 402")
        out, backfill = self._run_save(degraded)

        # The memory WAS persisted — status is still success...
        assert out["status"] == "success"
        # ...but the honesty signal must say recall won't find it yet.
        assert out["embedding_status"] == "stored_without_embedding"
        assert "embedding_note" in out
        assert "semantic recall" in out["embedding_note"]
        # And a backfill must be queued so it self-heals on recovery.
        backfill.apply_async.assert_called_once()

    def test_disabled_embed_has_distinct_note(self):
        from modules.services.embedding_service import EmbeddingResult

        disabled = EmbeddingResult(degraded=True, reason="disabled",
                                   error_detail="off")
        out, _ = self._run_save(disabled)
        assert out["embedding_status"] == "stored_without_embedding"
        assert "disabled or unconfigured" in out["embedding_note"]

    def test_healthy_embed_has_no_embedding_status(self):
        """A normal full-path save with a usable vector must not carry the
        stored_without_embedding signal — that would be a false alarm."""
        from modules.services.embedding_service import EmbeddingResult

        ok = EmbeddingResult(vector=[0.1] * 1536, dim=1536,
                             model="openai:text-embedding-3-small", provider="openai")
        out, backfill = self._run_save(ok)

        assert out["status"] == "success"
        assert "embedding_status" not in out
        assert "embedding_note" not in out
        backfill.apply_async.assert_not_called()


# ---------------------------------------------------------------------------
# 6. Store wrappers — search() shape preserved, diagnostics return result
# ---------------------------------------------------------------------------


class TestStoreSearchWrappers:
    def test_search_returns_dict_list_diagnostics_returns_result(self):
        from modules.conversations import memory_store as mod

        store = MagicMock(spec=mod.LaborForgeMemoryStore)
        mem = MagicMock()
        mem.to_dict.return_value = {"id": "m1", "text": "hi"}
        fake_result = SimpleNamespace(memories=[mem], degraded=True,
                                      degradation_reason="x", mode="lexical")
        store._run_search.return_value = fake_result

        # Legacy search() keeps the dict-list shape (no behaviour change).
        dict_list = mod.LaborForgeMemoryStore.search(
            store, (1, "agent", 42, "general"), "q"
        )
        assert dict_list == [{"id": "m1", "text": "hi"}]

        # Diagnostic variant exposes the full result incl. degraded.
        result = mod.LaborForgeMemoryStore.search_with_diagnostics(
            store, (1, "agent", 42, "general"), "q"
        )
        assert result.degraded is True
        assert result.mode == "lexical"


# ---------------------------------------------------------------------------
# 6. recall_about_entity / recall_institutional — surface status="degraded"
# ---------------------------------------------------------------------------


def _fake_retrieval_result(memories, *, degraded, reason, mode):
    """A RetrievalResult stand-in (only the fields the recall tools read)."""
    return SimpleNamespace(
        memories=memories,
        degraded=degraded,
        degradation_reason=reason,
        mode=mode,
    )


def _read_self():
    mock_self = MagicMock()
    mock_self.DEFAULT_CATEGORY = "general"
    mock_self._get_db_session.return_value = MagicMock()
    return mock_self


class TestRecallAboutEntitySurfacesDegraded:
    @staticmethod
    def _recall(**kwargs):
        from modules.mcp_servers.memory.server import MemoryServer

        return MemoryServer._recall_about_entity.__wrapped__(**kwargs)

    def test_degraded_about_entity_reports_degraded_status(self):
        # A MagicMock store satisfies hasattr(store,
        # "search_about_entity_with_diagnostics") so _get_advanced_memory_store
        # returns it directly — the diagnostic variant is what gets called.
        store = MagicMock()
        store.search_about_entity_with_diagnostics.return_value = _fake_retrieval_result(
            [], degraded=True,
            reason="query embedding failed (reason=call_failed): openrouter 402",
            mode="lexical",
        )

        with patch("modules.providers.memory.get_memory_provider", return_value=store):
            out = asyncio.run(self._recall(
                self=_read_self(),
                query="what is known about this user",
                about_entity_type="user",
                about_entity_id=7,
                ecosystem_id=1,
                agent_id=42,
            ))

        assert out["status"] == "degraded"
        assert out["count"] == 0
        assert out["retrieval_mode"] == "lexical"
        assert "call_failed" in out["degradation_reason"]
        assert out["search_errors"]
        # The empty result must not be read as "nothing is known".
        assert "does NOT mean" in out["message"]
        store.search_about_entity_with_diagnostics.assert_called_once()

    def test_healthy_about_entity_reports_success(self):
        mem = MagicMock()
        mem.to_dict.return_value = {"id": "m1", "text": "user prefers async comms"}
        store = MagicMock()
        store.search_about_entity_with_diagnostics.return_value = _fake_retrieval_result(
            [mem], degraded=False, reason=None, mode="hybrid",
        )

        with patch("modules.providers.memory.get_memory_provider", return_value=store):
            out = asyncio.run(self._recall(
                self=_read_self(),
                query="prefs",
                about_entity_type="user",
                about_entity_id=7,
                ecosystem_id=1,
                agent_id=42,
            ))

        assert out["status"] == "success"
        assert out["count"] == 1
        assert out["retrieval_mode"] == "hybrid"
        assert out["memories"][0]["text"] == "user prefers async comms"
        assert "degradation_reason" not in out
        assert "message" not in out


class TestRecallInstitutionalSurfacesDegraded:
    @staticmethod
    def _recall(**kwargs):
        from modules.mcp_servers.memory.server import MemoryServer

        return MemoryServer._recall_institutional.__wrapped__(**kwargs)

    def test_degraded_institutional_reports_degraded_status(self):
        store = MagicMock()
        store.search_institutional_with_diagnostics.return_value = _fake_retrieval_result(
            [], degraded=True,
            reason="query embedding failed (reason=empty_response): falsy vector",
            mode="lexical",
        )

        with patch("modules.providers.memory.get_memory_provider", return_value=store):
            out = asyncio.run(self._recall(
                self=_read_self(),
                query="what is our deployment policy",
                ecosystem_id=1,
                agent_id=42,
            ))

        assert out["status"] == "degraded"
        assert out["count"] == 0
        assert out["retrieval_mode"] == "lexical"
        assert "empty_response" in out["degradation_reason"]
        assert out["search_errors"]
        assert "does NOT mean" in out["message"]
        assert out["is_institutional"] is True
        store.search_institutional_with_diagnostics.assert_called_once()

    def test_healthy_institutional_reports_success(self):
        mem = MagicMock()
        mem.to_dict.return_value = {"id": "k1", "text": "we deploy via compose-on-VM"}
        store = MagicMock()
        store.search_institutional_with_diagnostics.return_value = _fake_retrieval_result(
            [mem], degraded=False, reason=None, mode="hybrid",
        )

        with patch("modules.providers.memory.get_memory_provider", return_value=store):
            out = asyncio.run(self._recall(
                self=_read_self(),
                query="deployment",
                ecosystem_id=1,
                agent_id=42,
            ))

        assert out["status"] == "success"
        assert out["count"] == 1
        assert out["retrieval_mode"] == "hybrid"
        assert out["is_institutional"] is True
        assert "degradation_reason" not in out
        assert "message" not in out


# ---------------------------------------------------------------------------
# 7. save_institutional_knowledge — embedding_status honesty on embed failure
# ---------------------------------------------------------------------------


class TestSaveInstitutionalEmbeddingStatus:
    @staticmethod
    def _save(**kwargs):
        from modules.mcp_servers.memory.server import MemoryServer

        return MemoryServer._save_institutional_knowledge.__wrapped__(**kwargs)

    def _run_save(self, embedding_result):
        """Drive the institutional save path with a controllable embedding
        result. Returns (response_dict, backfill_mock).

        Unlike save_agent_memory, the institutional tool has no capability
        gate / category-config / fast-path — so the mock surface is smaller.
        """
        from modules.services.embedding_service import EmbeddingResult  # noqa: F401

        mock_self = MagicMock()
        mock_self.DEFAULT_CATEGORY = "general"
        mock_self._get_admin_db_session.return_value = MagicMock()

        store = MagicMock()
        store.compute_embedding_result.return_value = embedding_result
        store.put.return_value = None

        backfill = MagicMock()

        with ExitStack() as stack:
            stack.enter_context(
                patch("modules.providers.memory.get_memory_provider", return_value=store)
            )
            stack.enter_context(
                patch("modules.tasks.memory_tasks.backfill_memory_embedding", backfill)
            )
            out = asyncio.run(self._save(
                self=mock_self,
                content="The company standardized on PostgreSQL + pgvector",
                category=None,
                importance=None,
                ecosystem_id=1,
                agent_id=42,
                conversation_id=None,
            ))
        return out, backfill, store

    def test_embed_failure_reports_stored_without_embedding(self):
        from modules.services.embedding_service import EmbeddingResult

        degraded = EmbeddingResult(degraded=True, reason="call_failed",
                                   error_detail="openrouter 402")
        out, backfill, store = self._run_save(degraded)

        # The knowledge WAS persisted — status is still success...
        assert out["status"] == "success"
        assert out["is_institutional"] is True
        # ...but the honesty signal must say recall won't find it yet.
        assert out["embedding_status"] == "stored_without_embedding"
        assert "embedding_note" in out
        assert "semantic recall" in out["embedding_note"]
        # And a backfill must be queued so it self-heals on recovery.
        backfill.apply_async.assert_called_once()
        # The failed embed must NOT be passed to put as a precomputed vector.
        _, put_kwargs = store.put.call_args
        assert "precomputed_embedding" not in put_kwargs

    def test_disabled_embed_has_distinct_note(self):
        from modules.services.embedding_service import EmbeddingResult

        disabled = EmbeddingResult(degraded=True, reason="disabled",
                                   error_detail="off")
        out, _, _ = self._run_save(disabled)
        assert out["embedding_status"] == "stored_without_embedding"
        assert "disabled or unconfigured" in out["embedding_note"]

    def test_healthy_embed_has_no_embedding_status(self):
        """A normal save with a usable vector must not carry the
        stored_without_embedding signal — that would be a false alarm — and
        should reuse the precomputed vector on the put()."""
        from modules.services.embedding_service import EmbeddingResult

        ok = EmbeddingResult(vector=[0.1] * 1536, dim=1536,
                             model="openai:text-embedding-3-small", provider="openai")
        out, backfill, store = self._run_save(ok)

        assert out["status"] == "success"
        assert "embedding_status" not in out
        assert "embedding_note" not in out
        backfill.apply_async.assert_not_called()
        # The healthy vector is reused — no second embed round-trip in put().
        _, put_kwargs = store.put.call_args
        assert put_kwargs.get("precomputed_embedding") == [0.1] * 1536


# ---------------------------------------------------------------------------
# 8. Store wrappers — about_entity / institutional shape + diagnostics
# ---------------------------------------------------------------------------


class TestStoreAboutEntityInstitutionalWrappers:
    def test_about_entity_search_shape_and_diagnostics(self):
        from modules.conversations import memory_store as mod

        store = MagicMock(spec=mod.LaborForgeMemoryStore)
        mem = MagicMock()
        mem.to_dict.return_value = {"id": "m1", "text": "about user"}
        fake = SimpleNamespace(memories=[mem], degraded=True,
                               degradation_reason="x", mode="lexical")
        store._run_search_about_entity.return_value = fake

        # Legacy search_about_entity() keeps the dict-list shape.
        dict_list = mod.LaborForgeMemoryStore.search_about_entity(
            store, 1, "user", 7, "q"
        )
        assert dict_list == [{"id": "m1", "text": "about user"}]

        # Diagnostic variant exposes the full result incl. degraded.
        result = mod.LaborForgeMemoryStore.search_about_entity_with_diagnostics(
            store, 1, "user", 7, "q"
        )
        assert result.degraded is True
        assert result.mode == "lexical"

    def test_institutional_search_shape_and_diagnostics(self):
        from modules.conversations import memory_store as mod

        store = MagicMock(spec=mod.LaborForgeMemoryStore)
        mem = MagicMock()
        mem.to_dict.return_value = {"id": "k1", "text": "policy"}
        fake = SimpleNamespace(memories=[mem], degraded=True,
                               degradation_reason="x", mode="lexical")
        store._run_search_institutional.return_value = fake

        dict_list = mod.LaborForgeMemoryStore.search_institutional(
            store, 1, "q"
        )
        assert dict_list == [{"id": "k1", "text": "policy"}]

        result = mod.LaborForgeMemoryStore.search_institutional_with_diagnostics(
            store, 1, "q"
        )
        assert result.degraded is True
        assert result.mode == "lexical"
