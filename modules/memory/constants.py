"""
Memory system constants + dimension reconciliation.

The canonical embedding dimensionality for memory at launch is 1536. This
matches OpenAI text-embedding-3-small (the default embedding model configured
on every seeded ecosystem), OpenAI ada-002, and the 1536-dim variants of
text-embedding-3-large.

The pgvector column `agent_memories.embedding` is typed `vector(1536)`; writes
of a different dimensionality would fail with a cryptic Postgres error. This
module provides:

  1. `MEMORY_EMBEDDING_DIM` — the single source of truth.
  2. `assert_embedding_dim(embedding, *, context)` — validate at write time
     with a clear, actionable error message that names the likely misconfig.
  3. `validate_embedding_model_for_memory(model, *, db, ecosystem_id)` — a
     startup/seed-time check suitable for seeding scripts and admin UI tests.

When/if the platform supports multi-dim memory later (per-ecosystem column
types, or an off-Postgres provider like Qdrant that handles any dim), this
constant and its validators are the only code to adjust.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# The canonical memory embedding dim. Change this ONLY in lockstep with a
# migration that alters `agent_memories.embedding` to `vector(<new_dim>)` and
# rebuilds the HNSW index with the new dim. For launch we do NOT support
# multi-dim memory — ecosystems that need a different dim must either:
#   - configure a non-Postgres memory provider (mem0, qdrant-backed custom, etc.)
#   - use an embedding model that produces 1536-dim vectors (the majority do)
MEMORY_EMBEDDING_DIM: int = 1536


# Known dims for common embedding models. This table is advisory — used to
# produce human-friendly error messages when a misconfig is detected. Keep
# extending as new models are seeded.
KNOWN_MODEL_DIMS: Dict[str, int] = {
    # OpenAI family (stable)
    "openai:text-embedding-3-small": 1536,
    "openai:text-embedding-3-large": 3072,
    "openai:text-embedding-ada-002": 1536,
    # OpenRouter (same upstream models)
    "openrouter:openai/text-embedding-3-small": 1536,
    "openrouter:openai/text-embedding-3-large": 3072,
    "openrouter:openai/text-embedding-ada-002": 1536,
    # Voyage
    "voyage:voyage-3": 1024,
    "voyage:voyage-3-large": 1024,
    # Cohere
    "cohere:embed-english-v3.0": 1024,
    "cohere:embed-multilingual-v3.0": 1024,
    # Ollama (local)
    "ollama:bge-m3": 1024,
    "ollama:bge-m3:latest": 1024,
    "ollama:nomic-embed-text": 768,
    "ollama:mxbai-embed-large": 1024,
    "ollama:snowflake-arctic-embed": 1024,
    # HuggingFace
    "huggingface:sentence-transformers/all-MiniLM-L6-v2": 384,
    "huggingface:sentence-transformers/all-mpnet-base-v2": 768,
    "huggingface:BAAI/bge-large-en-v1.5": 1024,
}


class MemoryEmbeddingDimError(ValueError):
    """Raised when an embedding doesn't match the canonical memory dim."""


def assert_embedding_dim(
    embedding: List[float],
    *,
    context: str = "",
    expected: int = MEMORY_EMBEDDING_DIM,
) -> None:
    """
    Validate that a newly-generated embedding matches the memory column's dim.

    Raises:
        MemoryEmbeddingDimError with a message that names the likely cause and
        points to the admin knob that fixes it.

    Args:
        embedding: the vector we're about to write to agent_memories.embedding
        context: optional short string appended to the error (e.g. ecosystem slug)
        expected: override for tests; production always uses MEMORY_EMBEDDING_DIM
    """
    if not isinstance(embedding, list):
        raise MemoryEmbeddingDimError(
            f"Embedding is not a list (got {type(embedding).__name__})."
            + (f" Context: {context}" if context else "")
        )
    got = len(embedding)
    if got == expected:
        return
    raise MemoryEmbeddingDimError(
        f"Embedding dimensionality mismatch: memory column expects "
        f"vector({expected}) but the ecosystem's embedding model produced a "
        f"{got}-dim vector. This typically means the ecosystem is configured "
        f"with a non-1536-dim model. Fix: set "
        f"ecosystem.settings.model_config.embedding to a native 1536-dim model "
        f"or configure a provider-supported 1536-dim projection with "
        f"dimensions=1536. "
        f"See docs/architecture/MEMORY.md section 11."
        + (f" Context: {context}" if context else "")
    )


def validate_embedding_model_for_memory(
    model: Optional[str],
    *,
    strict: bool = True,
) -> Dict[str, Any]:
    """
    Pre-flight check for embedding model compatibility with the memory schema.

    Returns a dict describing the verdict. In strict mode, an unknown model is
    treated as a non-fatal warning (we don't know the dim until we ask the
    provider). In non-strict mode, unknown models pass silently.

    Phase 0 of the embedding-launch architecture (alembic e7d4c1a8b2f3)
    added per-dim columns to ``agent_memories`` so multiple embedding
    dims coexist in the same table. ``SUPPORTED_EMBEDDING_DIMS`` (from
    ``modules.memory.embedding_columns``) is the canonical set of dims
    we have columns + HNSW indexes for. A model is "compatible" iff its
    known dim is in that set — not just 1536. The ``expected_dim`` field
    in the response is the default suggestion for legacy callers that
    only support a single value; new code should consult the full set.

    Usage:
        r = validate_embedding_model_for_memory("openai:text-embedding-3-small")
        assert r["compatible"], r["reason"]
    """
    # Lazy import to avoid a circular dependency between memory.constants
    # and memory.embedding_columns.
    from modules.memory.embedding_columns import SUPPORTED_EMBEDDING_DIMS

    if not model:
        return {
            "compatible": False,
            "model": model,
            "known_dim": None,
            "expected_dim": MEMORY_EMBEDDING_DIM,
            "supported_dims": sorted(SUPPORTED_EMBEDDING_DIMS),
            "reason": "No embedding model configured.",
        }

    key = str(model).lower().strip()
    known = KNOWN_MODEL_DIMS.get(key)
    if known is None:
        # Try a prefix match — e.g. "openai:text-embedding-3-small-custom"
        for k, v in KNOWN_MODEL_DIMS.items():
            if key.startswith(k):
                known = v
                break

    if known is None:
        if not strict:
            return {
                "compatible": True,
                "model": model,
                "known_dim": None,
                "expected_dim": MEMORY_EMBEDDING_DIM,
                "supported_dims": sorted(SUPPORTED_EMBEDDING_DIMS),
                "reason": (
                    f"Embedding model {model!r} is not in the known-dims table; "
                    "non-strict validation allows runtime dimension checking."
                ),
            }

        return {
            "compatible": None,  # unknown
            "model": model,
            "known_dim": None,
            "expected_dim": MEMORY_EMBEDDING_DIM,
            "supported_dims": sorted(SUPPORTED_EMBEDDING_DIMS),
            "reason": (
                f"Embedding model {model!r} is not in the known-dims table. "
                f"Memory writes will runtime-validate against "
                f"{sorted(SUPPORTED_EMBEDDING_DIMS)}. Consider adding it "
                f"to KNOWN_MODEL_DIMS in modules/memory/constants.py."
            ),
        }

    compatible = known in SUPPORTED_EMBEDDING_DIMS
    return {
        "compatible": compatible,
        "model": model,
        "known_dim": known,
        "expected_dim": MEMORY_EMBEDDING_DIM,
        "supported_dims": sorted(SUPPORTED_EMBEDDING_DIMS),
        "reason": (
            f"Model {model!r} produces {known}-dim embeddings — "
            f"{'supported by' if compatible else 'NOT in'} "
            f"memory schema ({sorted(SUPPORTED_EMBEDDING_DIMS)})."
        ),
    }
