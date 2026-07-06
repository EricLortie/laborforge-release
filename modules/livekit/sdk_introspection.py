"""
livekit-agents SDK introspection — published from the livekit-agents
container so the platform integrity check (which runs in the API
container, where the SDK isn't installed) can verify our agent_worker
code targets the SDK surface that's actually present.

Background:
    The agent_worker module was migrated against livekit-agents 1.5.x
    based on documented signatures + best-effort introspection. Several
    spots are marked ``TODO(1.5-verify)`` — surface choices we made
    without being able to confirm against the live SDK. Rather than
    leave those unverified forever, the worker publishes the actual
    SDK surface to Redis on startup, and the platform integrity check
    reads that and reports drift.

    Both the worker (which has the SDK) and the integrity check (which
    doesn't) agree on the Redis key + JSON shape defined here.

Lifecycle:
    - Called once from ``agent_worker.main()`` at process startup.
    - Re-publishes on every worker restart (overwrites the key).
    - 24h TTL — if the worker stops, the key expires and the integrity
      check warns instead of silently passing on stale data.

The integrity check side lives in
``modules.services.platform_integrity_service._check_livekit_agents_sdk``.
"""

from __future__ import annotations

import inspect
import json
import logging
import os
from modules.redis_url import resolve_redis_url
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


# Redis key + shape contract. Keep in sync with the integrity check.
REDIS_KEY = "livekit:sdk_introspection"
REDIS_TTL_SECONDS = 24 * 60 * 60  # 24h — re-published on every worker restart
SCHEMA_VERSION = 1

# The introspection lives on db=0 regardless of which container is
# publishing or reading it. Each container has its own ``REDIS_URL``
# pointed at a different db (the livekit-agents worker uses /4 for its
# own caching, API defaults to /0, Celery uses /1+, etc.). The
# introspection signal is platform-wide observability — it needs a
# fixed location both sides agree on. Forcing /0 is the simplest
# convention; nothing else writes ``livekit:*`` keys there.
INTROSPECTION_REDIS_DB = 0


def coerce_redis_url_to_introspection_db(url: str) -> str:
    """Rewrite ``redis://host:port/<n>`` to point at the introspection db.

    Used by both the publisher (livekit-agents worker) and the reader
    (API integrity check) so they land on the same key in the same db
    regardless of what each container's ``REDIS_URL`` defaults to.
    """
    from urllib.parse import urlparse, urlunparse

    parsed = urlparse(url)
    return urlunparse(parsed._replace(path=f"/{INTROSPECTION_REDIS_DB}"))


def collect_sdk_introspection() -> Dict[str, Any]:
    """Inspect the installed livekit-agents SDK surface.

    Returns a JSON-serializable dict matching the shape the integrity
    check expects. Raises ImportError if livekit-agents isn't
    installed (caller should treat this as "don't publish").
    """
    # Imports are inside the function so this module is harmless to
    # load in containers that don't have the SDK (e.g. unit tests).
    from livekit.agents import Agent, AgentSession  # type: ignore
    from livekit.agents.llm import (  # type: ignore
        LLM,
        LLMStream,
        ChatChunk,
        ChoiceDelta,
        ChatContext,
    )

    try:
        import livekit.agents as _la_mod  # type: ignore
        sdk_version = getattr(_la_mod, "__version__", "unknown")
    except Exception:
        sdk_version = "unknown"

    def _safe_signature(callable_obj) -> Optional[str]:
        try:
            return str(inspect.signature(callable_obj))
        except (TypeError, ValueError):
            return None

    def _model_fields(cls) -> list:
        # Prefer pydantic v2 ``model_fields``; fall back to dataclass
        # ``__dataclass_fields__``; last resort: public attribute names.
        if hasattr(cls, "model_fields"):
            return sorted(cls.model_fields.keys())
        if hasattr(cls, "__dataclass_fields__"):
            return sorted(cls.__dataclass_fields__.keys())
        return sorted(a for a in dir(cls) if not a.startswith("_"))

    return {
        "schema_version": SCHEMA_VERSION,
        "published_at": datetime.now(timezone.utc).isoformat(),
        "sdk_version": sdk_version,
        # Signatures (strings — easy to compare/diff in the check)
        "signatures": {
            "LLM.chat": _safe_signature(LLM.chat),
            "LLMStream.__init__": _safe_signature(LLMStream.__init__),
            "AgentSession.__init__": _safe_signature(AgentSession.__init__),
            "AgentSession.say": _safe_signature(getattr(AgentSession, "say", None)),
            "AgentSession.start": _safe_signature(getattr(AgentSession, "start", None)),
            "Agent.__init__": _safe_signature(Agent.__init__),
        },
        # Field/attribute lists (so the check can verify e.g. ``id`` vs
        # ``request_id`` on ChatChunk).
        "fields": {
            "ChatChunk": _model_fields(ChatChunk),
            "ChoiceDelta": _model_fields(ChoiceDelta),
            "ChatContext_attrs": sorted(
                a for a in dir(ChatContext) if not a.startswith("_")
            ),
        },
        # Boolean assertions for things our worker depends on existing
        # in some shape. The check uses these for the simpler asserts.
        "has": {
            "AgentSession.aclose": callable(getattr(AgentSession, "aclose", None)),
            "AgentSession.close": callable(getattr(AgentSession, "close", None)),
            "AgentSession.say": callable(getattr(AgentSession, "say", None)),
            "ChatContext.items": hasattr(ChatContext, "items"),
            "ChatContext.messages": hasattr(ChatContext, "messages"),
        },
    }


def publish_sdk_introspection(redis_url: Optional[str] = None) -> bool:
    """Collect SDK introspection and publish to Redis.

    Returns True on success, False on any failure (including missing
    SDK or unreachable Redis). Failures are logged but never raised —
    the worker should boot even if introspection publication fails.
    """
    try:
        payload = collect_sdk_introspection()
    except ImportError as exc:
        logger.warning(
            "[LIVEKIT] Cannot publish SDK introspection — livekit-agents "
            "not importable: %s", exc,
        )
        return False
    except Exception as exc:
        logger.warning(
            "[LIVEKIT] SDK introspection collection failed: %s", exc,
            exc_info=True,
        )
        return False

    redis_url = redis_url or resolve_redis_url(default=None)
    if not redis_url:
        logger.warning(
            "[LIVEKIT] REDIS_URL not set; skipping SDK introspection publish."
        )
        return False

    # Force the introspection key onto a well-known db so the API
    # container's integrity check can read it regardless of what the
    # worker's REDIS_URL is set to (workers usually point at /4).
    introspection_url = coerce_redis_url_to_introspection_db(redis_url)

    try:
        import redis  # type: ignore
        client = redis.from_url(introspection_url, socket_timeout=5)
        client.set(REDIS_KEY, json.dumps(payload), ex=REDIS_TTL_SECONDS)
        logger.info(
            "[LIVEKIT] Published SDK introspection (sdk_version=%s) to Redis "
            "key=%s db=%s ttl=%ds",
            payload.get("sdk_version"), REDIS_KEY,
            INTROSPECTION_REDIS_DB, REDIS_TTL_SECONDS,
        )
        return True
    except Exception as exc:
        logger.warning(
            "[LIVEKIT] Could not publish SDK introspection to Redis: %s", exc,
        )
        return False
