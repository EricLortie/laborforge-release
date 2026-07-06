"""
Cohere rerank provider. Uses rerank-v3.5 (or the configured model) via the
Cohere REST API. Requires COHERE_API_KEY via UnifiedCredentialService — the
same credential plumbing every other external provider uses.

This implementation is HTTP-only (no cohere SDK dependency) to keep our install
light and to match LaborForge's existing pattern for external rerankers. The
Cohere rerank API is small and stable.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import requests

from modules.providers.memory.reranker.base import (
    BaseRerankProvider,
    RerankCandidate,
    RerankError,
    RerankResult,
)

logger = logging.getLogger(__name__)


COHERE_RERANK_ENDPOINT = "https://api.cohere.com/v2/rerank"
DEFAULT_MODEL = "rerank-v3.5"
DEFAULT_TIMEOUT_SECONDS = 8.0


class CohereReranker(BaseRerankProvider):
    name = "cohere"

    def __init__(
        self,
        *,
        ecosystem_id: int,
        model: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(ecosystem_id=ecosystem_id, model=model or DEFAULT_MODEL, config=config)
        self._api_key: Optional[str] = None

    # ------------------------------------------------------------------ helpers

    def _get_api_key(self) -> str:
        if self._api_key:
            return self._api_key
        try:
            # Lazy import — avoids circular imports at module load.
            from modules.services.unified_credential_service import UnifiedCredentialService
            key = UnifiedCredentialService.resolve_credential(
                provider="cohere",
                key_type="api_key",
                ecosystem_id=self.ecosystem_id,
            )
        except Exception as e:  # noqa: BLE001
            raise RerankError(f"Cohere API key not available: {e}") from e
        if not key:
            raise RerankError(
                f"Cohere API key not configured for ecosystem {self.ecosystem_id}"
            )
        self._api_key = key
        return key

    # ------------------------------------------------------------------ API

    def rerank(
        self,
        *,
        query: str,
        candidates: List[RerankCandidate],
        top_k: int,
    ) -> List[RerankResult]:
        if not candidates:
            return []

        api_key = self._get_api_key()
        documents = [c.text for c in candidates]

        payload = {
            "model": self.model,
            "query": query,
            "documents": documents,
            "top_n": min(top_k, len(documents)),
            "return_documents": False,  # We already have the docs; save bandwidth.
        }
        timeout = float(self.config.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS))

        try:
            resp = requests.post(
                COHERE_RERANK_ENDPOINT,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                json=payload,
                timeout=timeout,
            )
            if resp.status_code == 429:
                raise RerankError("Cohere rate-limited (429)")
            if resp.status_code >= 400:
                raise RerankError(
                    f"Cohere rerank returned {resp.status_code}: {resp.text[:200]}"
                )
            data = resp.json()
        except RerankError:
            raise
        except requests.Timeout as e:
            raise RerankError(f"Cohere rerank timed out: {e}") from e
        except Exception as e:  # noqa: BLE001
            raise RerankError(f"Cohere rerank failed: {e}") from e

        # Response shape: {"results": [{"index": <int>, "relevance_score": <float>}, ...]}
        results_field = data.get("results") or []
        out: List[RerankResult] = []
        for rank, item in enumerate(results_field):
            idx = item.get("index")
            score = float(item.get("relevance_score", 0.0))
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
            self._get_api_key()
            return {"status": "healthy", "name": self.name, "model": self.model}
        except RerankError as e:
            return {"status": "unhealthy", "name": self.name, "model": self.model, "error": str(e)}
