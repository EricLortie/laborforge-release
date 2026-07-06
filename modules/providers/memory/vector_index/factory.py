"""
VectorIndex factory — resolves cascade config (platform → admin → ecosystem)
and hands back a ready-to-use index instance.

Resolution order for `vector_index`:
  1. explicit `provider_name` argument (tests / admin override)
  2. env var MEMORY_VECTOR_INDEX_DEFAULT (ops escape hatch)
  3. ecosystem.settings.processing.memory.vector_index.provider
  4. admin ecosystem fallback (same path)
  5. platform default: "pgvector-hnsw"

Index-specific config (search_ef, probes, etc.) is read from the same cascade
under `vector_index.config`. Callers never need to reach into settings —
`get_vector_index(db, ecosystem_id)` Just Works.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional, Type

from sqlalchemy.orm import Session

from modules.providers.memory.vector_index.base import BaseVectorIndex
from modules.providers.memory.vector_index.pgvector_hnsw import PgVectorHnsw
from modules.providers.memory.vector_index.pgvector_ivfflat import PgVectorIvfflat
from modules.providers.memory.vector_index._external_stubs import (
    QdrantVectorIndex,
    PineconeVectorIndex,
    WeaviateVectorIndex,
    ChromaVectorIndex,
)

logger = logging.getLogger(__name__)


PLATFORM_DEFAULT = "pgvector-hnsw"


class VectorIndexFactory:
    """Static registry + builder for vector index backends."""

    _registry: Dict[str, Type[BaseVectorIndex]] = {
        "pgvector-hnsw": PgVectorHnsw,
        "pgvector-ivfflat": PgVectorIvfflat,
        "qdrant": QdrantVectorIndex,
        "pinecone": PineconeVectorIndex,
        "weaviate": WeaviateVectorIndex,
        "chroma": ChromaVectorIndex,
    }

    @classmethod
    def register(cls, name: str, impl: Type[BaseVectorIndex]) -> None:
        cls._registry[name] = impl
        logger.info("Registered vector index backend: %s -> %s", name, impl.__name__)

    @classmethod
    def available(cls) -> list[str]:
        return sorted(cls._registry.keys())

    @classmethod
    def build(
        cls,
        *,
        provider_name: str,
        ecosystem_id: int,
        db: Session,
        config: Optional[Dict[str, Any]] = None,
    ) -> BaseVectorIndex:
        if provider_name not in cls._registry:
            raise ValueError(
                f"Unknown vector index backend '{provider_name}'. "
                f"Available: {', '.join(cls.available())}"
            )
        impl = cls._registry[provider_name]
        return impl(ecosystem_id=ecosystem_id, db=db, config=config or {})


def _resolve_vector_index_config(db: Session, ecosystem_id: int) -> Dict[str, Any]:
    """
    Read vector_index config from the cascade. Isolated so we can swap to a
    different config backend later without touching callers.

    Returns:
        {
            "provider": "pgvector-hnsw",
            "config": {"search_ef": 64},
        }
    """
    provider = PLATFORM_DEFAULT
    index_config: Dict[str, Any] = {}

    try:
        from modules.cascading_config import CascadingConfigManager
        mgr = CascadingConfigManager(db)
        mem_cfg = mgr.get_memory_provider_config(ecosystem_id) or {}
        vi = (mem_cfg or {}).get("vector_index") or {}
        if isinstance(vi, dict):
            provider = vi.get("provider") or provider
            cfg = vi.get("config")
            if isinstance(cfg, dict):
                index_config = dict(cfg)
    except Exception as e:  # noqa: BLE001
        # Non-fatal — fall through to platform default.
        logger.debug(
            "Could not resolve vector_index cascade config (using default %s): %s",
            PLATFORM_DEFAULT, e,
        )

    # Env override (ops escape hatch).
    env_provider = os.getenv("MEMORY_VECTOR_INDEX_DEFAULT")
    if env_provider:
        provider = env_provider

    return {"provider": provider, "config": index_config}


def get_vector_index(
    db: Session,
    ecosystem_id: int,
    provider_name: Optional[str] = None,
) -> BaseVectorIndex:
    """
    Convenience builder. Resolves cascade config unless `provider_name` is passed.

    Args:
        db: SQLAlchemy session.
        ecosystem_id: tenant.
        provider_name: optional override (tests / admin).

    Returns:
        A ready BaseVectorIndex. Call `.ensure_ready()` before first use when in
        doubt — it's idempotent and cheap for in-Postgres backends.
    """
    if provider_name is None:
        resolved = _resolve_vector_index_config(db, ecosystem_id)
    else:
        resolved = {"provider": provider_name, "config": {}}

    return VectorIndexFactory.build(
        provider_name=resolved["provider"],
        ecosystem_id=ecosystem_id,
        db=db,
        config=resolved["config"],
    )
