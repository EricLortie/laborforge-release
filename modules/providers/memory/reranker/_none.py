"""
No-op reranker. Platform default. Returns candidates in their original order,
truncated to top_k. Useful as a feature flag — ecosystems that don't want (or
can't afford) external rerank API calls stay on this.
"""
from __future__ import annotations

from typing import List

from modules.providers.memory.reranker.base import (
    BaseRerankProvider,
    RerankCandidate,
    RerankResult,
)


class NoopReranker(BaseRerankProvider):
    name = "none"

    def is_enabled(self) -> bool:
        return False  # So the pipeline can short-circuit and skip the call.

    def rerank(
        self,
        *,
        query: str,
        candidates: List[RerankCandidate],
        top_k: int,
    ) -> List[RerankResult]:
        out: List[RerankResult] = []
        for i, c in enumerate(candidates[:top_k]):
            out.append(RerankResult(
                doc_id=c.doc_id,
                score=1.0 - (i / max(1, len(candidates))),
                rank=i,
                text=c.text,
                meta=c.meta,
            ))
        return out

    def health(self):
        return {"status": "healthy", "name": self.name, "note": "no-op reranker"}
