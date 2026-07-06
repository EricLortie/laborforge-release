"""
Gating primitives for the generative work hopper.

Slow generative work (image/audio/video, bulk embeddings) runs as background
Celery tasks rather than blocking interactive/reset paths. These helpers are the
reusable gates that keep the hopper from becoming a firehose:

- `single_flight(resource_key)` — a best-effort distributed lock so one shared
  engine (e.g. a single local diffusion model) is never asked for two
  generations at once.
- `image_engine_available()` — cheap proxy for "an engine can serve image
  generation right now"; when False the hopper backs off instead of piling up
  failures (capability gated off, not silently failing).

See `docs/architecture/GENERATIVE_WORK_HOPPER.md`.
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import contextmanager
from typing import Iterator, Optional

logger = logging.getLogger(__name__)

# Safety expiry on the single-flight lock: if a holder dies mid-generation the
# lock auto-frees after this. Sized above the slowest expected single item.
DEFAULT_LOCK_TTL_SECONDS = 1800

LOCK_PREFIX = "genhopper:lock:"


@contextmanager
def single_flight(resource_key: str, ttl: int = DEFAULT_LOCK_TTL_SECONDS) -> Iterator[bool]:
    """Best-effort distributed single-flight lock keyed by `resource_key`.

    Yields True when the caller holds the lock (proceed), False when it's already
    held (caller should defer — e.g. re-enqueue with a countdown). Releases on
    exit. If Redis is unavailable the lock degrades open (yields True) — a single
    worker can't double-run anyway, and we never want the gate to *block* work
    just because the cache is down.
    """
    from modules.cache_manager import cache_manager

    client = getattr(cache_manager, "redis_client", None)
    if client is None:
        # No cache → can't coordinate; proceed (degrade open).
        yield True
        return

    lock_key = f"{LOCK_PREFIX}{resource_key}"
    token = f"{os.getpid()}:{time.time()}"
    acquired = False
    try:
        acquired = bool(client.set(lock_key, token, nx=True, ex=ttl))
        yield acquired
    finally:
        if acquired:
            try:
                # Best-effort release; the TTL is the backstop if this fails.
                client.delete(lock_key)
            except Exception:
                logger.debug("single_flight: lock release failed for %s", lock_key, exc_info=True)


def capability_engine_available(capability: str, ecosystem_id: int = 1) -> bool:
    """True when `capability` resolves to a usable (non-disabled) model/engine.

    Provider-agnostic: a cheap proxy for "an engine can serve this capability" —
    checks the capability resolves to a model (admin defaults cascade to every
    ecosystem) and isn't the disabled/none sentinel. When False, callers should
    not attempt the work and surfaces should not offer it (capability genuinely
    off). Does NOT probe live engine readiness — per-item failures + the hopper's
    "re-arm only on progress" rule handle a configured-but-down engine.

    Generic across model-backed capabilities (image_generation, audio_generation,
    video_generation, …) so the same gate serves every slow generator and every
    provider behind them.
    """
    try:
        from modules.providers.unified_model_resolver import (
            ModelResolutionScope,
            UnifiedModelResolver,
        )

        spec = UnifiedModelResolver().resolve_model(
            ModelResolutionScope(ecosystem_id=ecosystem_id, capability=capability)
        )
        if not spec:
            return False
        litellm_model = (getattr(spec, "litellm_model", None) or "").lower()
        provider_key = (getattr(spec, "provider_key", None) or "").lower()
        if not litellm_model:
            return False
        # The resolver returns a truthy "disabled/none" sentinel when the
        # capability is switched off (e.g. dropped in an overlay). Treat that as
        # unavailable.
        if provider_key in ("disabled", "none") or "disabled" in litellm_model or litellm_model.split("/")[-1] in ("none", ""):
            return False
        return True
    except Exception:
        # Resolver raises when nothing is configured → treat as unavailable.
        logger.debug("capability_engine_available(%s): not resolvable", capability, exc_info=True)
        return False


def image_engine_available(ecosystem_id: int = 1) -> bool:
    """Is an image-generation engine available? Thin alias over the generic check."""
    return capability_engine_available("image_generation", ecosystem_id)
