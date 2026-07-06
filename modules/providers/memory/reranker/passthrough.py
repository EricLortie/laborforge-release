"""
Passthrough reranker — defers to whatever reranker the ecosystem's embedding
provider family exposes natively.

Rationale: some provider families ship their own rerank (OpenAI via an LLM judge
call, HuggingFace TEI, etc.). Rather than forcing every ecosystem to pick one of
our fixed provider names, they can declare `reranker.provider = "passthrough"`
and we delegate to whatever matches their embedding_model's vendor.

Mapping (extend as new vendors are added):
  embedding starts with 'openai:'  -> cohere (Anthropic-recommended pairing is
                                              voyage, but cohere is more common
                                              in the OpenAI stack)
  embedding starts with 'voyage:'  -> voyage
  embedding starts with 'cohere:'  -> cohere
  embedding starts with 'ollama:'  -> ollama-local
  anything else                    -> none (no-op)

This provider is therefore a convenience wrapper that instantiates the mapped
provider at construction time and forwards every call.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from modules.providers.memory.reranker.base import (
    BaseRerankProvider,
    RerankCandidate,
    RerankResult,
)

logger = logging.getLogger(__name__)


def _map_embedding_to_reranker(embedding_model: Optional[str]) -> str:
    if not embedding_model:
        return "none"
    em = str(embedding_model).lower()
    if em.startswith("voyage:"):
        return "voyage"
    if em.startswith("cohere:"):
        return "cohere"
    if em.startswith("openai:"):
        # OpenAI ships no first-party rerank; pair with cohere by default.
        return "cohere"
    if em.startswith("ollama:"):
        return "ollama-local"
    return "none"


class PassthroughReranker(BaseRerankProvider):
    name = "passthrough"

    def __init__(
        self,
        *,
        ecosystem_id: int,
        model: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(ecosystem_id=ecosystem_id, model=model, config=config)
        # The embedding_model hint lets us pick the right delegate. Callers pass
        # it as config={"embedding_model": "..."} from the factory.
        embedding_model = (self.config or {}).get("embedding_model")
        target = _map_embedding_to_reranker(embedding_model)

        # Build the delegate. We import here to avoid circular imports at module
        # load. The factory itself uses this mapping path, so we must not call
        # back into the factory — instantiate providers directly.
        if target == "voyage":
            from modules.providers.memory.reranker.voyage import VoyageReranker
            self._delegate: BaseRerankProvider = VoyageReranker(
                ecosystem_id=ecosystem_id, model=model, config=config,
            )
        elif target == "cohere":
            from modules.providers.memory.reranker.cohere import CohereReranker
            self._delegate = CohereReranker(
                ecosystem_id=ecosystem_id, model=model, config=config,
            )
        elif target == "ollama-local":
            from modules.providers.memory.reranker.ollama_local import OllamaLocalReranker
            self._delegate = OllamaLocalReranker(
                ecosystem_id=ecosystem_id, model=model, config=config,
            )
        else:
            from modules.providers.memory.reranker._none import NoopReranker
            self._delegate = NoopReranker(
                ecosystem_id=ecosystem_id, model=model, config=config,
            )

        logger.debug(
            "PassthroughReranker for ecosystem %s: delegating to %s (from embedding=%s)",
            ecosystem_id, self._delegate.name, embedding_model,
        )

    def is_enabled(self) -> bool:
        return self._delegate.is_enabled()

    def rerank(
        self,
        *,
        query: str,
        candidates: List[RerankCandidate],
        top_k: int,
    ) -> List[RerankResult]:
        return self._delegate.rerank(query=query, candidates=candidates, top_k=top_k)

    def health(self) -> Dict[str, Any]:
        h = self._delegate.health()
        h["name"] = f"passthrough->{self._delegate.name}"
        return h
