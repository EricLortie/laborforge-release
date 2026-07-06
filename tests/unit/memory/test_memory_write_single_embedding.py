"""Tests for the single-embedding optimisation on the save_agent_memory full path.

PR #336 added the wiring (precomputed_embedding kwarg on find_similar +
put, defer_embedding for the fast path). This is the follow-up that
actually uses precomputed_embedding to halve the latency of
high-importance writes.

The hot path is now:

    if not fast_path:                           # high-importance write
        shared_embedding = store.compute_embedding(content)   # ← 1 round-trip
        store.find_similar_memories(..., precomputed_embedding=shared_embedding)
        store.put(..., precomputed_embedding=shared_embedding)
                                                # ← reuses, no 2nd round-trip

Net effect: high-importance memory writes drop from ~10s to ~5s
(eliminates the redundant second embedding call) while keeping the full
conflict check + write classifier behaviour. Quality unchanged.

These tests pin the contract:

  1. LaborForgeMemoryStore.compute_embedding returns the vector for
     healthy embedding service, None for degraded
  2. BaseMemoryProvider.compute_embedding defaults to None
     (don't-precompute) so providers that don't expose embeddings stay
     compatible
  3. NativeMemoryProvider.compute_embedding delegates to the wrapped
     store
  4. LaborForgeMemoryStore.put honors precomputed_embedding (uses it
     instead of generating a fresh one)
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# 1. LaborForgeMemoryStore.compute_embedding
# ---------------------------------------------------------------------------


class TestStoreComputeEmbedding:
    """Public compute_embedding wraps _compute_embedding_result and
    flattens to Optional[List[float]] for the common single-vector case."""

    def test_returns_vector_when_healthy(self):
        from modules.conversations import memory_store as mod
        from modules.services.embedding_service import EmbeddingResult

        store = MagicMock(spec=mod.LaborForgeMemoryStore)
        healthy = EmbeddingResult(
            vector=[0.1, 0.2, 0.3] * 341 + [0.0],  # length doesn't matter for the test
            dim=1024,
            model="qwen3-embedding-8b",
            provider="openrouter",
            degraded=False,
            reason=None,
        )
        store._compute_embedding_result.return_value = healthy

        result = mod.LaborForgeMemoryStore.compute_embedding(store, "memorable content")
        assert result is not None
        assert len(result) == 1024
        store._compute_embedding_result.assert_called_once_with("memorable content")

    def test_returns_none_when_degraded(self):
        from modules.conversations import memory_store as mod
        from modules.services.embedding_service import EmbeddingResult

        store = MagicMock(spec=mod.LaborForgeMemoryStore)
        degraded = EmbeddingResult(
            vector=None,
            dim=None,
            model=None,
            provider=None,
            degraded=True,
            reason="call_failed",
            error_detail="provider returned 503",
        )
        store._compute_embedding_result.return_value = degraded

        result = mod.LaborForgeMemoryStore.compute_embedding(store, "content")
        assert result is None

    def test_returns_none_for_empty_text(self):
        """Empty / whitespace content shouldn't even call the embedding
        service — pure pre-check to avoid wasted round-trips."""
        from modules.conversations import memory_store as mod

        store = MagicMock(spec=mod.LaborForgeMemoryStore)

        assert mod.LaborForgeMemoryStore.compute_embedding(store, "") is None
        assert mod.LaborForgeMemoryStore.compute_embedding(store, "   \n\t") is None
        store._compute_embedding_result.assert_not_called()


# ---------------------------------------------------------------------------
# 2. BaseMemoryProvider.compute_embedding default
# ---------------------------------------------------------------------------


class TestBaseProviderDefault:
    """Default compute_embedding returns None, signaling 'I can't pre-
    compute'. save_agent_memory must treat None as 'fall back to inline'."""

    def test_default_returns_none(self):
        """Implementations that don't override get the None default —
        used by mem0 and any future provider where the embedding isn't
        directly accessible."""
        from modules.providers.memory.base import BaseMemoryProvider

        # Create a minimal concrete subclass that implements all the OTHER
        # abstract methods but doesn't override compute_embedding. Keep
        # this list in sync with `@abstractmethod` markers in
        # modules/providers/memory/base.py — when a new abstract method
        # is added there, instantiation fails with
        # "Can't instantiate abstract class StubProvider with abstract
        # method <name>" and you add it here as another no-op stub.
        class StubProvider(BaseMemoryProvider):
            def _initialize_client(self): pass
            def put(self, *args, **kwargs): pass
            def get(self, *args, **kwargs): pass
            def delete(self, *args, **kwargs): pass
            def list(self, *args, **kwargs): pass
            def search(self, *args, **kwargs): pass
            def find_similar_memories(self, *args, **kwargs): pass
            def prune_low_importance(self, *args, **kwargs): pass
            def get_statistics(self, *args, **kwargs): pass
            def health_check(self): return {"status": "ok"}

        # Patch _initialize_client at construction so we can instantiate
        with patch.object(StubProvider, "_initialize_client"):
            provider = StubProvider(ecosystem_id=1, connection_config={})

        assert provider.compute_embedding("any content") is None


# ---------------------------------------------------------------------------
# 3. NativeMemoryProvider.compute_embedding delegates to store
# ---------------------------------------------------------------------------


class TestNativeProviderDelegation:
    """NativeMemoryProvider.compute_embedding must call through to
    LaborForgeMemoryStore.compute_embedding — verifying the chain so the
    save_agent_memory hot path actually gets the vector."""

    def test_delegates_to_store(self):
        from modules.providers.memory.native import NativeMemoryProvider

        # Skip __init__ so we don't need a real DB session for this unit test
        provider = NativeMemoryProvider.__new__(NativeMemoryProvider)
        provider._store = MagicMock()
        provider._store.compute_embedding.return_value = [0.5] * 1024

        result = provider.compute_embedding("content")
        assert result == [0.5] * 1024
        provider._store.compute_embedding.assert_called_once_with("content")

    def test_passes_through_none(self):
        from modules.providers.memory.native import NativeMemoryProvider

        provider = NativeMemoryProvider.__new__(NativeMemoryProvider)
        provider._store = MagicMock()
        provider._store.compute_embedding.return_value = None

        result = provider.compute_embedding("content")
        assert result is None


# ---------------------------------------------------------------------------
# 4. put() honors precomputed_embedding — confirms no second embed
# ---------------------------------------------------------------------------


class TestPutPrecomputedEmbedding:
    """When the caller passes precomputed_embedding to put(), the store
    must reuse it instead of paying for a fresh _compute_embedding_result
    call. This is the load-bearing assertion for the latency win."""

    def test_precomputed_skips_compute_embedding_result(self):
        from modules.conversations import memory_store as mod

        store = MagicMock(spec=mod.LaborForgeMemoryStore)
        store._is_admin_session = True
        store._current_db_user = "laborforge_admin"
        store.db = MagicMock()
        store.db.query.return_value.filter.return_value.first.return_value = None
        store.embedding_model = "qwen3-embedding-8b"

        precomputed = [0.42] * 1024

        with patch.object(mod, "AgentMemory"):
            mod.LaborForgeMemoryStore.put(
                store,
                (1, "agent", 42, "general"),
                "mem-shared-1",
                {"text": "Important fact", "importance": 0.8},
                precomputed_embedding=precomputed,
            )

        # Critical: the store did NOT compute a fresh embedding because
        # the caller already provided one.
        store._compute_embedding_result.assert_not_called()
