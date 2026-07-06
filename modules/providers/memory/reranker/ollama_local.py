"""
Local cross-encoder reranker via Ollama.

Uses an Ollama-served cross-encoder model (e.g., `bge-reranker-v2-m3`) over the
same Ollama endpoint LaborForge already uses for local embeddings. This provider
is attractive when:
- You want no external API dependency.
- Your latency budget permits ~50-100ms per rerank call for a local model.
- Your ecosystem is configured to use Ollama for other capabilities.

This is a lightweight implementation: we call Ollama's /api/embeddings endpoint
with each (query, document) pair formatted as a cross-encoder input and derive
a relevance score from the similarity or from a dedicated cross-encoder head if
the model exposes one. For production, consider switching to a dedicated
cross-encoder server (e.g., Xinference) and registering that as a new provider.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

import requests

from modules.providers.memory.reranker.base import (
    BaseRerankProvider,
    RerankCandidate,
    RerankError,
    RerankResult,
)

logger = logging.getLogger(__name__)


DEFAULT_MODEL = "bge-reranker-v2-m3"
DEFAULT_TIMEOUT_SECONDS = 15.0


class OllamaLocalReranker(BaseRerankProvider):
    name = "ollama-local"

    def __init__(
        self,
        *,
        ecosystem_id: int,
        model: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(ecosystem_id=ecosystem_id, model=model or DEFAULT_MODEL, config=config)

    def _endpoint(self) -> str:
        base = (
            self.config.get("base_url")
            or os.getenv("OLLAMA_BASE_URL")
            or "http://ollama:11434"
        )
        return base.rstrip("/")

    def rerank(
        self,
        *,
        query: str,
        candidates: List[RerankCandidate],
        top_k: int,
    ) -> List[RerankResult]:
        if not candidates:
            return []

        base = self._endpoint()
        timeout = float(self.config.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS))

        # Prefer Ollama's cross-encoder endpoint when available. At launch, Ollama
        # exposes cross-encoder models through the /api/rerank endpoint for some
        # models. We try that first; on failure (model not supported or older
        # Ollama version), the retrieval pipeline will catch RerankError and
        # fall through to pre-rerank ordering.
        try:
            payload = {
                "model": self.model,
                "query": query,
                "documents": [c.text for c in candidates],
                "top_n": min(top_k, len(candidates)),
            }
            resp = requests.post(
                f"{base}/api/rerank",
                json=payload,
                timeout=timeout,
            )
            if resp.status_code == 404:
                raise RerankError(
                    f"Ollama model '{self.model}' does not expose /api/rerank; "
                    f"install a cross-encoder-capable model or switch reranker provider."
                )
            if resp.status_code >= 400:
                raise RerankError(
                    f"Ollama rerank returned {resp.status_code}: {resp.text[:200]}"
                )
            data = resp.json()
        except RerankError:
            raise
        except requests.Timeout as e:
            raise RerankError(f"Ollama rerank timed out: {e}") from e
        except Exception as e:  # noqa: BLE001
            raise RerankError(f"Ollama rerank failed: {e}") from e

        results_field = data.get("results") or data.get("data") or []
        out: List[RerankResult] = []
        for rank, item in enumerate(results_field):
            idx = item.get("index")
            score = float(
                item.get("relevance_score")
                or item.get("score")
                or (1.0 - rank / max(1, len(results_field)))
            )
            if idx is None or idx >= len(candidates):
                continue
            src = candidates[idx]
            out.append(RerankResult(
                doc_id=src.doc_id,
                score=score,
                rank=rank,
                text=src.text,
                meta=src.meta,
            ))
        return out

    def health(self) -> Dict[str, Any]:
        try:
            resp = requests.get(f"{self._endpoint()}/api/tags", timeout=3.0)
            ok = resp.status_code == 200
            return {
                "status": "healthy" if ok else "degraded",
                "name": self.name,
                "model": self.model,
                "ollama_reachable": ok,
            }
        except Exception as e:  # noqa: BLE001
            return {
                "status": "unhealthy",
                "name": self.name,
                "model": self.model,
                "error": str(e),
            }
