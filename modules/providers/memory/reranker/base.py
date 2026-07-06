"""
Base interface for the cross-encoder reranker layer.

A reranker takes a query and up to N candidate texts, and returns them reordered
by predicted relevance (often with a new score). Cross-encoders consistently
outperform bi-encoder cosine similarity on ranking quality at the cost of
per-pair scoring latency — hence this is a second stage over a smaller candidate
set, not a retrieval engine.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass(slots=True)
class RerankCandidate:
    """A candidate fed to the reranker. `doc_id` is opaque — can be memory_id."""
    doc_id: str
    text: str
    meta: Optional[Dict[str, Any]] = None


@dataclass(slots=True)
class RerankResult:
    """One scored-and-reordered candidate."""
    doc_id: str
    score: float  # implementation-defined, typically [0, 1] but compare only within one rerank call
    rank: int     # 0-based position after reranking
    text: str
    meta: Optional[Dict[str, Any]] = None


class BaseRerankProvider(abc.ABC):
    """
    Pluggable reranker. Implementations should be stateless (clients are fine).

    Error model:
      Raise RerankError on provider-side failures. The retrieval pipeline catches
      this, emits a DegradationEvent, and falls back to pre-rerank ordering.
      Never raise for "no candidates" — return an empty list.
    """

    name: str = "base"

    def __init__(
        self,
        *,
        ecosystem_id: int,
        model: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.ecosystem_id = ecosystem_id
        self.model = model
        self.config = config or {}

    def is_enabled(self) -> bool:
        """Should this provider actually rerank? Default: yes. None provider overrides."""
        return True

    @abc.abstractmethod
    def rerank(
        self,
        *,
        query: str,
        candidates: List[RerankCandidate],
        top_k: int,
    ) -> List[RerankResult]:
        """
        Score and reorder candidates. Return up to `top_k` results by descending
        score. If the model supports returning a score, include it; otherwise
        use `1.0 - rank/len` as a monotonic placeholder.
        """

    def health(self) -> Dict[str, Any]:
        """Quick probe. Override to actually hit the provider."""
        return {"status": "unknown", "name": self.name, "model": self.model}


class RerankError(RuntimeError):
    """Raised on reranker failures; callers fall back to pre-rerank ordering."""
