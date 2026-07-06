"""DeepSeek provider client.

Scope: this client exists primarily to satisfy the **model discovery** path
(``ModelDiscoveryService._discover_models_via_provider_client``), so the
platform can fetch the live model list directly from DeepSeek's
``/v1/models`` endpoint instead of relying on stale YAML seed data or the
LiteLLM static ``model_cost`` map.

DeepSeek's HTTP API is OpenAI-compatible at
``https://api.deepseek.com/v1/``. The ``/models`` endpoint returns the
authoritative live list of model IDs (currently ``deepseek-chat``,
``deepseek-reasoner``, and the V4 lineup as it ships). It does NOT return
pricing — DeepSeek publishes prices on their pricing docs page, not via
the API. We therefore:

- Implement ``list_models()`` natively: gives the discovery flow live
  model availability and lets the catalog mark retired models as
  unavailable when they disappear from this list (the
  ``deepseek-chat`` / ``deepseek-reasoner`` retirement on 2026-07-24 is
  exactly this kind of event).
- Defer ``chat()`` / ``embeddings()`` to the LiteLLM unified dispatcher
  (provider="deepseek/<model>") — the rest of the platform was already
  routing chat that way before this client existed, and this client's
  job is discovery, not request execution.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import requests

from modules.providers.base import BaseLLMClient
from modules.providers.llm_errors import (
    LLMAuthenticationError,
    LLMTransientError,
)

logger = logging.getLogger(__name__)

DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"


class Client(BaseLLMClient):
    """DeepSeek HTTP client — discovery-focused.

    Construction matches the other provider clients' shape so the factory
    can instantiate it uniformly; chat/embeddings paths raise
    NotImplementedError so a misconfiguration that routes chat through
    this client (instead of LiteLLM) surfaces loudly rather than failing
    in a confusing way deep in a request.
    """

    def __init__(
        self,
        api_key: str,
        endpoint: str = DEEPSEEK_BASE_URL,
        chat_model: Optional[str] = None,
        embedding_model: Optional[str] = None,
        custom_config: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.endpoint = (endpoint or DEEPSEEK_BASE_URL).rstrip("/")
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self.custom_config = custom_config or {}
        self.request_timeout = self.custom_config.get("request_timeout", 30)
        logger.info("Initialized DeepSeek client with endpoint: %s", self.endpoint)

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------
    def list_models(self) -> List[Dict[str, Any]]:
        """Fetch the live DeepSeek model list.

        DeepSeek's response shape (mirroring OpenAI's ``/models``):
            {"object": "list", "data": [
                {"id": "deepseek-chat", "object": "model",
                 "owned_by": "deepseek", "created": <ts>},
                {"id": "deepseek-reasoner", ...},
                ...
            ]}

        Returns a list of normalized dicts in the same shape the rest of
        the discovery service expects (``id``, ``name``, capabilities,
        etc.). We do NOT invent pricing here — DeepSeek doesn't expose
        per-model pricing through the API, and inventing it would
        defeat the whole point of replacing the stale YAML seed.

        If the call fails (auth, network, rate limit) we return [] so
        the discovery service can fall back to the LiteLLM cost map and
        the YAML seed catalog; we never raise to the discovery loop.
        """
        if not self.api_key or self.api_key.startswith("placeholder"):
            logger.warning("DeepSeek list_models skipped: API key missing/placeholder")
            return []

        try:
            response = requests.get(
                f"{self.endpoint}/models",
                headers=self._headers(),
                timeout=self.request_timeout,
            )
        except requests.RequestException as e:
            logger.warning("DeepSeek /models network error: %s", e)
            return []

        if response.status_code == 401 or response.status_code == 403:
            logger.warning(
                "DeepSeek /models auth rejected (%s); will not retry until "
                "key is rotated",
                response.status_code,
            )
            return []
        if response.status_code in (429, 502, 503, 504):
            logger.warning(
                "DeepSeek /models transient failure (%s); discovery will "
                "retry on next sync tick",
                response.status_code,
            )
            return []
        if response.status_code != 200:
            logger.warning(
                "DeepSeek /models unexpected status %s: %s",
                response.status_code,
                response.text[:200],
            )
            return []

        try:
            payload = response.json()
        except ValueError as e:
            logger.warning("DeepSeek /models returned non-JSON: %s", e)
            return []

        raw_models = payload.get("data") or []
        if not isinstance(raw_models, list):
            logger.warning(
                "DeepSeek /models payload shape unexpected: %r", type(raw_models)
            )
            return []

        normalized: List[Dict[str, Any]] = []
        for m in raw_models:
            if not isinstance(m, dict):
                continue
            model_id = (m.get("id") or "").strip()
            if not model_id:
                continue

            # Capabilities are inferred from the model id family. The
            # `-reasoner`/`-r1` family emits thinking-tag output and is
            # *not* tool-call-friendly via the chat endpoint. The
            # `-chat`/`-flash` family is regular tool-call-capable chat.
            # We keep this minimal — provider_overrides.yaml is where
            # nuance like reasoning_max_tokens lives, this client just
            # needs to populate enough that discovery doesn't mark every
            # row as un-capable.
            is_reasoner = ("reasoner" in model_id) or ("-r1" in model_id) or ("-pro" in model_id)

            normalized.append(
                {
                    "id": model_id,
                    "name": model_id,
                    "display_name": m.get("display_name") or model_id,
                    "description": m.get("description"),
                    # No pricing here — DeepSeek doesn't expose it via API.
                    # ModelDiscoveryService will fall through to the LiteLLM
                    # cost map for pricing enrichment.
                    "pricing": None,
                    "supports_function_calling": not is_reasoner,
                    "supports_streaming": True,
                    "supports_vision": False,
                    "capabilities": {
                        "supports_function_calling": not is_reasoner,
                        "supports_streaming": True,
                        "supports_vision": False,
                        "is_reasoning_model": is_reasoner,
                    },
                    "context_window": m.get("context_length"),
                    "max_output_tokens": m.get("max_output_tokens"),
                    "owned_by": m.get("owned_by") or "deepseek",
                    "raw": m,
                }
            )

        logger.info("DeepSeek: listed %s models from /v1/models", len(normalized))
        return normalized

    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Return the matching entry from ``list_models``.

        DeepSeek doesn't have a per-model metadata endpoint analogous to
        OpenRouter's ``/models/:author/:slug/endpoints``, so we look up
        from the listing instead.
        """
        for m in self.list_models():
            if m.get("id") == model_name or m.get("name") == model_name:
                return {
                    "model": m,
                    "capabilities": m.get("capabilities") or {},
                }
        return {}

    # ------------------------------------------------------------------
    # Chat / embeddings — not implemented; LiteLLM handles these.
    # ------------------------------------------------------------------
    def chat(self, messages: List[Dict[str, str]]) -> str:
        raise NotImplementedError(
            "DeepSeek chat is routed through the LiteLLM unified dispatcher "
            "(provider='deepseek'); this client only implements discovery. "
            "If you reached here, the factory dispatch was probably bypassed."
        )

    def embeddings(self, text: str) -> List[float]:  # pragma: no cover - DeepSeek has no embeddings API
        raise NotImplementedError(
            "DeepSeek does not currently offer an embeddings API. Use an "
            "embedding-capable provider (openai, voyage, cohere) instead."
        )

    def to_langchain_model(self, **kwargs):  # pragma: no cover - routed via LiteLLM
        raise NotImplementedError(
            "DeepSeek LangChain integration is provided by the LiteLLM "
            "wrapper; this client is discovery-only."
        )
