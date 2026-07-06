"""
Pluggable cross-encoder reranker layer.

Reranking is the optional second stage of hybrid retrieval. First-stage retrieval
(dense + lexical) over-fetches ~20–50 candidates; a cross-encoder then scores the
query against each candidate and returns the top-K with better relevance than
raw cosine can deliver.

Providers:
  - none            — skip reranking (default at platform level)
  - cohere          — Cohere rerank-v3 API
  - voyage          — Voyage rerank-2 API
  - ollama-local    — local cross-encoder via Ollama
  - passthrough     — defer to the embedding provider's native rerank (e.g. OpenAI
                      text-embedding-3 + judge model), implementation-defined

Cascade: platform → admin → ecosystem → per-agent-capability override.
Agents declared with `memory.rerank` in their manifest may bump the default.
"""
from modules.providers.memory.reranker.base import (
    BaseRerankProvider,
    RerankCandidate,
    RerankResult,
    RerankError,
)
from modules.providers.memory.reranker.factory import (
    RerankProviderFactory,
    get_reranker,
)

__all__ = [
    "BaseRerankProvider",
    "RerankCandidate",
    "RerankResult",
    "RerankError",
    "RerankProviderFactory",
    "get_reranker",
]
