"""
Conversation-level retrieval cache.

Caches the set of retrieved memories for a (conversation_id, last_user_message_hash)
tuple so that re-running the same query (e.g., on streaming retries or rapid
follow-up turns) doesn't re-embed and re-query Postgres.

Invalidation: on every save_memory call that targets this conversation's
(ecosystem_id, entity_id) pair. The writer uses `invalidate_for_entity(...)`.

Storage: Redis (already wired in docker-compose for Celery). If Redis is
unavailable, the cache silently no-ops — callers don't need to care. This keeps
the hot path simple and the unit tests deterministic (tests run without Redis
return cache miss for everything).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


_REDIS_URL = os.getenv(
    "CELERY_BROKER_URL", "redis://redis:6379/1"
).replace("/1", "/3")  # use DB 3 for memory cache (0=celery, 1=broker, 2=results, 3=memory)

# Environment-scoped namespace to match the rest of the cache layer
# (cache_manager.py / credential_cache_manager.py both use `lf:{env}:...`).
# Without this, a dev and prod instance that happened to share a Redis
# database would collide on retrieval cache keys.
_ENV = (os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "development").strip().lower()
_NAMESPACE = f"lf:{_ENV}:memory:retrieval:"
_ENTITY_INDEX_NS = f"lf:{_ENV}:memory:conv-by-entity:"
_DEFAULT_TTL_SECONDS = 15 * 60  # 15 min; conversations rarely outlive this


_redis_client = None


def _get_redis():
    """Lazy, best-effort Redis client. Returns None if unreachable."""
    global _redis_client
    if _redis_client is not None:
        return _redis_client
    try:
        import redis  # type: ignore
        _redis_client = redis.Redis.from_url(_REDIS_URL, decode_responses=True)
        # Cheap ping — if this throws we fall back to disabled cache.
        _redis_client.ping()
        return _redis_client
    except Exception as e:  # noqa: BLE001
        logger.debug("Retrieval cache disabled (no Redis): %s", e)
        _redis_client = False  # sentinel — don't keep retrying every call
        return None


def _key(conversation_id: int, message_hash: str) -> str:
    return f"{_NAMESPACE}{conversation_id}:{message_hash}"


def _entity_index_key(ecosystem_id: int, entity_type: str, entity_id: int) -> str:
    return f"{_ENTITY_INDEX_NS}{ecosystem_id}:{entity_type}:{entity_id}"


def hash_message(message: str) -> str:
    """Stable hash for cache keying — content of the last user message."""
    return hashlib.sha256((message or "").encode("utf-8")).hexdigest()[:16]


# -----------------------------------------------------------------------------
# Public API
# -----------------------------------------------------------------------------

def get_cached_retrieval(
    conversation_id: int,
    message_hash: str,
) -> Optional[List[Dict[str, Any]]]:
    """Return cached memory list or None. Never raises."""
    r = _get_redis()
    if r is None or r is False:
        return None
    try:
        blob = r.get(_key(conversation_id, message_hash))
        if not blob:
            return None
        data = json.loads(blob)
        if not isinstance(data, list):
            return None
        return data
    except Exception as e:  # noqa: BLE001
        logger.debug("Retrieval cache read failed (non-fatal): %s", e)
        return None


def set_cached_retrieval(
    conversation_id: int,
    message_hash: str,
    memories: List[Dict[str, Any]],
    *,
    ecosystem_id: int,
    entity_bindings: List[tuple],
    ttl_seconds: int = _DEFAULT_TTL_SECONDS,
) -> None:
    """
    Store the retrieved memory list.

    Args:
        conversation_id: Conversation scope.
        message_hash: Hash of the last user message.
        memories: List of memory dicts (already in the legacy shape).
        ecosystem_id: Tenant.
        entity_bindings: Entities whose writes should invalidate this cache entry.
            List of (entity_type, entity_id) tuples. We record the cache key
            against each binding so `invalidate_for_entity` can find and drop it.
        ttl_seconds: Expiry window. Default 15 minutes.
    """
    r = _get_redis()
    if r is None or r is False:
        return
    try:
        k = _key(conversation_id, message_hash)
        pipe = r.pipeline()
        pipe.set(k, json.dumps(memories), ex=ttl_seconds)
        for entity_type, entity_id in entity_bindings:
            idx_key = _entity_index_key(ecosystem_id, entity_type, entity_id)
            pipe.sadd(idx_key, k)
            pipe.expire(idx_key, ttl_seconds + 60)
        pipe.execute()
    except Exception as e:  # noqa: BLE001
        logger.debug("Retrieval cache write failed (non-fatal): %s", e)


def invalidate_for_entity(
    ecosystem_id: int,
    entity_type: str,
    entity_id: int,
) -> int:
    """
    Drop any cached retrieval entries that depend on this (ecosystem, entity).
    Called from memory write paths (save_memory, extractor). Returns count.
    """
    r = _get_redis()
    if r is None or r is False:
        return 0
    try:
        idx = _entity_index_key(ecosystem_id, entity_type, entity_id)
        keys = r.smembers(idx) or set()
        if not keys:
            return 0
        pipe = r.pipeline()
        for k in keys:
            pipe.delete(k)
        pipe.delete(idx)
        pipe.execute()
        return len(keys)
    except Exception as e:  # noqa: BLE001
        logger.debug("Retrieval cache invalidation failed (non-fatal): %s", e)
        return 0


def invalidate_conversation(conversation_id: int) -> int:
    """
    Drop all cached retrievals for a conversation (e.g., on session reset).
    Uses SCAN so we don't block Redis with KEYS on large deployments.
    """
    r = _get_redis()
    if r is None or r is False:
        return 0
    pattern = f"{_NAMESPACE}{conversation_id}:*"
    try:
        count = 0
        for key in r.scan_iter(match=pattern, count=200):
            r.delete(key)
            count += 1
        return count
    except Exception as e:  # noqa: BLE001
        logger.debug("Retrieval cache scan-invalidate failed (non-fatal): %s", e)
        return 0
