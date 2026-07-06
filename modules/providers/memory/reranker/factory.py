"""
Reranker factory — resolves cascade config (platform → admin → ecosystem → agent)
and hands back a ready provider.

Ecosystems set a baseline reranker in `memory.reranker.provider`. Individual
agents can override via the manifest `memory.rerank` block (Phase 6). This
factory honors the cascade without knowing about agents directly — callers pass
an optional `agent_override` dict from the manifest.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional, Type

from sqlalchemy.orm import Session

from modules.providers.memory.reranker.base import BaseRerankProvider

logger = logging.getLogger(__name__)


PLATFORM_DEFAULT = "none"


class RerankProviderFactory:
    """Static registry + builder for reranker providers."""

    _registry: Dict[str, str] = {
        # Lazy import via fully-qualified path; keeps the factory cheap to import.
        "none": "modules.providers.memory.reranker._none:NoopReranker",
        "cohere": "modules.providers.memory.reranker.cohere:CohereReranker",
        "voyage": "modules.providers.memory.reranker.voyage:VoyageReranker",
        "ollama-local": "modules.providers.memory.reranker.ollama_local:OllamaLocalReranker",
        "passthrough": "modules.providers.memory.reranker.passthrough:PassthroughReranker",
    }

    _classes: Dict[str, Type[BaseRerankProvider]] = {}

    @classmethod
    def register(cls, name: str, class_path: str) -> None:
        cls._registry[name] = class_path

    @classmethod
    def available(cls) -> list[str]:
        return sorted(cls._registry.keys())

    @classmethod
    def _load(cls, name: str) -> Type[BaseRerankProvider]:
        if name in cls._classes:
            return cls._classes[name]
        if name not in cls._registry:
            raise ValueError(
                f"Unknown reranker provider '{name}'. Available: {', '.join(cls.available())}"
            )
        module_path, class_name = cls._registry[name].rsplit(":", 1)
        import importlib
        mod = importlib.import_module(module_path)
        klass = getattr(mod, class_name)
        if not issubclass(klass, BaseRerankProvider):
            raise TypeError(f"{class_name} must inherit BaseRerankProvider")
        cls._classes[name] = klass
        return klass

    @classmethod
    def build(
        cls,
        *,
        provider_name: str,
        ecosystem_id: int,
        model: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> BaseRerankProvider:
        klass = cls._load(provider_name)
        return klass(ecosystem_id=ecosystem_id, model=model, config=config or {})


def _resolve_reranker_config(
    db: Session,
    ecosystem_id: int,
    agent_override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Resolve the reranker config for this (ecosystem, agent) pair.

    agent_override, if provided, comes from an agent manifest's `memory.rerank`
    block and takes priority over ecosystem settings. Expected shape:
        {"provider": "cohere", "model": "rerank-v3.5", "config": {...}}

    Ecosystem settings come from memory.reranker in the cascade.
    """
    provider = PLATFORM_DEFAULT
    model: Optional[str] = None
    config: Dict[str, Any] = {}
    embedding_model: Optional[str] = None

    try:
        from modules.cascading_config import CascadingConfigManager
        mgr = CascadingConfigManager(db)
        mem_cfg = mgr.get_memory_provider_config(ecosystem_id) or {}
        embedding_model = mem_cfg.get("embedding_model")

        rr = mem_cfg.get("reranker") or {}
        if isinstance(rr, dict):
            provider = rr.get("provider") or provider
            model = rr.get("model")
            cfg = rr.get("config")
            if isinstance(cfg, dict):
                config = dict(cfg)
    except Exception as e:  # noqa: BLE001
        logger.debug("Could not resolve reranker cascade config: %s", e)

    # Agent-level override wins.
    if agent_override and isinstance(agent_override, dict):
        if agent_override.get("provider"):
            provider = agent_override["provider"]
        if agent_override.get("model"):
            model = agent_override["model"]
        acfg = agent_override.get("config")
        if isinstance(acfg, dict):
            config = {**config, **acfg}

    # Env override (ops escape hatch).
    env_provider = os.getenv("MEMORY_RERANKER_DEFAULT")
    if env_provider:
        provider = env_provider

    # Passthrough needs to know the embedding model to pick its delegate.
    if provider == "passthrough" and "embedding_model" not in config:
        config["embedding_model"] = embedding_model

    return {"provider": provider, "model": model, "config": config}


def get_reranker(
    db: Session,
    ecosystem_id: int,
    agent_override: Optional[Dict[str, Any]] = None,
) -> BaseRerankProvider:
    """
    Convenience builder. Resolves cascade config, returns a ready reranker.
    """
    resolved = _resolve_reranker_config(db, ecosystem_id, agent_override)
    return RerankProviderFactory.build(
        provider_name=resolved["provider"],
        ecosystem_id=ecosystem_id,
        model=resolved["model"],
        config=resolved["config"],
    )
