"""Unit tests for the CPU-pinned-embedding GPU-semaphore bypass.

A local Ollama embedding pinned to CPU (``num_gpu=0``) must NOT acquire the
GPU-bound priority semaphore (``LLM_SEMAPHORE_LIMIT``). Without the bypass,
LOW-priority RAG embeddings starve behind the constant stream of
CRITICAL/HIGH-priority chat completions under ``LLM_SEMAPHORE_LIMIT=1`` and
time out (``SoftTimeLimitExceeded`` → ``process_document_for_rag`` hits the
1860s hard limit → content never finishes embedding → retrieval hit rate 0%).

Observed live 2026-06-28 on a triad-local stack: every
``process_document_for_rag`` task timed out and 121/121 retrievals returned
zero results. The CPU-pin (PR #1316) put embeddings on the CPU; this bypass
keeps them off the GPU serialization queue they no longer belong in.
"""

from __future__ import annotations

from modules.providers.litellm_prefix_guard import _is_cpu_pinned_local_embedding


def test_cpu_pinned_ollama_embedding_bypasses(monkeypatch):
    assert _is_cpu_pinned_local_embedding(
        "embedding", {"model": "ollama_chat/bge-m3", "num_gpu": 0}
    ) is True


def test_legacy_ollama_prefix_bypasses():
    assert _is_cpu_pinned_local_embedding(
        "embedding", {"model": "ollama/bge-m3", "num_gpu": 0}
    ) is True


def test_async_embedding_target_bypasses():
    assert _is_cpu_pinned_local_embedding(
        "aembedding", {"model": "ollama_chat/bge-m3", "num_gpu": 0}
    ) is True


def test_gpu_embedding_keeps_semaphore():
    """Large-VRAM operators who route embeddings back onto the GPU (num_gpu>0)
    DO contend for the GPU — they must keep the semaphore."""
    assert _is_cpu_pinned_local_embedding(
        "embedding", {"model": "ollama_chat/bge-m3", "num_gpu": 99}
    ) is False


def test_no_num_gpu_keeps_semaphore():
    """Absent num_gpu = not provably CPU-pinned → keep the semaphore (safe default)."""
    assert _is_cpu_pinned_local_embedding(
        "embedding", {"model": "ollama_chat/bge-m3"}
    ) is False


def test_cloud_embedding_keeps_semaphore():
    assert _is_cpu_pinned_local_embedding(
        "embedding", {"model": "openai/text-embedding-3-small", "num_gpu": 0}
    ) is False


def test_chat_completion_never_bypasses():
    """The bypass is embedding-only — a chat completion (even ollama, even with
    a stray num_gpu=0) must keep the GPU semaphore."""
    assert _is_cpu_pinned_local_embedding(
        "completion", {"model": "ollama_chat/qwen3:8b", "num_gpu": 0}
    ) is False


def test_malformed_num_gpu_is_safe():
    assert _is_cpu_pinned_local_embedding(
        "embedding", {"model": "ollama_chat/bge-m3", "num_gpu": "nope"}
    ) is False


def test_missing_model_is_safe():
    assert _is_cpu_pinned_local_embedding("embedding", {}) is False
