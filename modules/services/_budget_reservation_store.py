"""Reservation store implementations for BudgetEnforcementService.

Two backends:

- ``InMemoryReservationStore``: process-local dict + RLock. Default
  when Redis is unavailable (dev stack without Redis, test fixtures,
  startup before Redis client is ready). Reservations are lost across
  worker restarts but the TTL janitor keeps the leak bounded.

- ``RedisReservationStore``: cross-worker shared state via a Redis
  SET of res_ids per ecosystem plus per-res_id JSON blobs with TTL.
  Required for accurate concurrency protection when workers fan out
  across multiple processes — without this, two workers can each
  reserve $5 against a $9 budget and both pass their checks, then
  both spend, resulting in a $10 overrun.

The service chooses at construction time: Redis if the sync client is
reachable, in-memory otherwise. Tests can inject either explicitly.

Sentinel reservation_ids (``ZERO``, ``DISABLED``, ``FAIL_OPEN``) and
``None`` are NOT stored — the service short-circuits on those before
hitting the store.

Key namespacing (Redis):
- ``lf:budget:res:{res_id}``                — JSON blob with TTL
- ``lf:budget:eco_reservations:{eco_id}``   — SET of active res_ids

Stale SET members (where the JSON blob TTL'd out) are filtered by
``get_reserved_total`` and opportunistically pruned. Worst case: an
ecosystem's SET accumulates ~N stale entries until the next
``get_reserved_total`` call, then they're removed.
"""

from __future__ import annotations

import json
import logging
import os
from modules.redis_url import resolve_redis_url
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Protocol, Tuple

logger = logging.getLogger(__name__)


@dataclass
class StoredReservation:
    """The on-disk shape of a reservation. Mirrors `BudgetReservation`
    but lives in this module to avoid a circular import (the store is
    imported by budget_enforcement_service)."""

    reservation_id: str
    ecosystem_id: int
    agent_id: Optional[int]
    amount_usd: Decimal
    expires_at: datetime


class ReservationStore(Protocol):
    """Backend interface for budget reservation persistence."""

    def add(self, reservation: StoredReservation) -> None: ...
    def get(self, reservation_id: str) -> Optional[StoredReservation]: ...
    def remove(self, reservation_id: str) -> Optional[StoredReservation]: ...
    def total_for_ecosystem(self, ecosystem_id: int) -> Decimal: ...
    def gc_expired(self) -> int: ...
    def reset(self) -> None:
        """Test helper. Clears all reservation state."""
        ...


# ---------------------------------------------------------------------------
# In-memory store (default, dev-friendly)
# ---------------------------------------------------------------------------


class InMemoryReservationStore:
    """Process-local reservation tracking.

    Used when Redis is unavailable. Loses state on worker restart but
    the TTL janitor keeps leaks bounded.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._reservations: Dict[str, StoredReservation] = {}
        self._totals_by_ecosystem: Dict[int, Decimal] = {}

    def add(self, reservation: StoredReservation) -> None:
        with self._lock:
            self._reservations[reservation.reservation_id] = reservation
            prev = self._totals_by_ecosystem.get(reservation.ecosystem_id, Decimal("0.00"))
            self._totals_by_ecosystem[reservation.ecosystem_id] = prev + reservation.amount_usd

    def get(self, reservation_id: str) -> Optional[StoredReservation]:
        with self._lock:
            return self._reservations.get(reservation_id)

    def remove(self, reservation_id: str) -> Optional[StoredReservation]:
        with self._lock:
            res = self._reservations.pop(reservation_id, None)
            if res is None:
                return None
            prev = self._totals_by_ecosystem.get(res.ecosystem_id, Decimal("0.00"))
            new_total = max(Decimal("0.00"), prev - res.amount_usd)
            if new_total > 0:
                self._totals_by_ecosystem[res.ecosystem_id] = new_total
            else:
                self._totals_by_ecosystem.pop(res.ecosystem_id, None)
            return res

    def total_for_ecosystem(self, ecosystem_id: int) -> Decimal:
        with self._lock:
            return self._totals_by_ecosystem.get(int(ecosystem_id), Decimal("0.00"))

    def gc_expired(self) -> int:
        now = datetime.now(timezone.utc)
        released = 0
        with self._lock:
            expired_ids = [
                rid for rid, res in self._reservations.items()
                if res.expires_at < now
            ]
            for rid in expired_ids:
                if self.remove(rid) is not None:
                    released += 1
        return released

    def reset(self) -> None:
        with self._lock:
            self._reservations.clear()
            self._totals_by_ecosystem.clear()

    def backend_name(self) -> str:
        return "in-memory"


# ---------------------------------------------------------------------------
# Redis-backed store (Phase 1.4 — multi-worker fairness)
# ---------------------------------------------------------------------------


class RedisReservationStore:
    """Cross-worker reservation tracking via Redis.

    Storage layout:
    - ``lf:budget:res:{res_id}``                JSON blob, EXPIRE = TTL
    - ``lf:budget:eco_reservations:{eco_id}``   SET of active res_ids

    ``add`` writes both atomically via pipeline. ``remove`` deletes
    both. ``total_for_ecosystem`` MGETs the JSON blobs of the SET's
    members and sums the amounts; missing values (TTL expired) are
    treated as 0 and opportunistically removed from the SET.

    Fails open on Redis errors: returns None / 0 rather than raising,
    so a Redis hiccup doesn't break the budget check pipeline. The
    in-memory shadow tracker (kept in sync) absorbs the call so the
    immediate request still succeeds.
    """

    _RES_KEY_PREFIX = "lf:budget:res:"
    _ECO_SET_PREFIX = "lf:budget:eco_reservations:"

    def __init__(self, redis_client) -> None:
        self._redis = redis_client
        # Shadow tracker — used as a fallback when Redis ops fail mid-
        # request so the caller still sees consistent state. Periodic
        # syncs are unnecessary because reservations are short-lived.
        self._shadow = InMemoryReservationStore()

    def _res_key(self, reservation_id: str) -> str:
        return f"{self._RES_KEY_PREFIX}{reservation_id}"

    def _eco_set_key(self, ecosystem_id: int) -> str:
        return f"{self._ECO_SET_PREFIX}{int(ecosystem_id)}"

    def _serialize(self, reservation: StoredReservation) -> str:
        return json.dumps({
            "reservation_id": reservation.reservation_id,
            "ecosystem_id": reservation.ecosystem_id,
            "agent_id": reservation.agent_id,
            "amount_usd": str(reservation.amount_usd),
            "expires_at": reservation.expires_at.isoformat(),
        })

    def _deserialize(self, raw: str) -> Optional[StoredReservation]:
        try:
            data = json.loads(raw)
            return StoredReservation(
                reservation_id=data["reservation_id"],
                ecosystem_id=int(data["ecosystem_id"]),
                agent_id=data.get("agent_id"),
                amount_usd=Decimal(str(data["amount_usd"])),
                expires_at=datetime.fromisoformat(data["expires_at"]),
            )
        except Exception as e:
            logger.warning("Failed to deserialize reservation blob: %s", e)
            return None

    def add(self, reservation: StoredReservation) -> None:
        ttl_seconds = max(
            1,
            int((reservation.expires_at - datetime.now(timezone.utc)).total_seconds()),
        )
        try:
            pipe = self._redis.pipeline()
            pipe.set(self._res_key(reservation.reservation_id),
                     self._serialize(reservation),
                     ex=ttl_seconds)
            pipe.sadd(self._eco_set_key(reservation.ecosystem_id),
                      reservation.reservation_id)
            # Bound the SET's lifetime so it doesn't grow unbounded if
            # an ecosystem suddenly stops creating reservations.
            pipe.expire(self._eco_set_key(reservation.ecosystem_id), 3600)
            pipe.execute()
            self._shadow.add(reservation)
        except Exception as e:
            logger.warning(
                "Redis reserve write failed for %s; falling back to in-memory only: %s",
                reservation.reservation_id, e,
            )
            self._shadow.add(reservation)

    def get(self, reservation_id: str) -> Optional[StoredReservation]:
        try:
            raw = self._redis.get(self._res_key(reservation_id))
            if raw is None:
                return self._shadow.get(reservation_id)
            return self._deserialize(raw)
        except Exception as e:
            logger.warning("Redis reserve read failed for %s: %s", reservation_id, e)
            return self._shadow.get(reservation_id)

    def remove(self, reservation_id: str) -> Optional[StoredReservation]:
        # Read first so we can return the original
        existing = self.get(reservation_id)
        if existing is None:
            return None
        try:
            pipe = self._redis.pipeline()
            pipe.delete(self._res_key(reservation_id))
            pipe.srem(self._eco_set_key(existing.ecosystem_id), reservation_id)
            pipe.execute()
        except Exception as e:
            logger.warning("Redis reserve delete failed for %s: %s", reservation_id, e)
        # Always update shadow so the in-memory total stays consistent
        self._shadow.remove(reservation_id)
        return existing

    def total_for_ecosystem(self, ecosystem_id: int) -> Decimal:
        try:
            set_key = self._eco_set_key(ecosystem_id)
            res_ids = self._redis.smembers(set_key) or []
            if isinstance(res_ids, set):
                res_ids = list(res_ids)
            if not res_ids:
                return self._shadow.total_for_ecosystem(ecosystem_id)

            keys = [self._res_key(r) for r in res_ids]
            raw_values = self._redis.mget(keys)
            total = Decimal("0.00")
            stale = []
            for res_id, raw in zip(res_ids, raw_values):
                if raw is None:
                    stale.append(res_id)
                    continue
                data = self._deserialize(raw)
                if data is None:
                    stale.append(res_id)
                    continue
                total += data.amount_usd

            # Opportunistic cleanup of SET members whose data has TTL'd
            if stale:
                try:
                    self._redis.srem(set_key, *stale)
                except Exception:
                    pass

            return total
        except Exception as e:
            logger.warning("Redis total_for_ecosystem failed for %s: %s", ecosystem_id, e)
            return self._shadow.total_for_ecosystem(ecosystem_id)

    def gc_expired(self) -> int:
        # TTLs handle Redis cleanup automatically; nothing to do beyond
        # the shadow tracker (which mirrors authoritative state but
        # could have stale entries if Redis adds succeeded but shadow
        # adds didn't, which doesn't happen in the current code).
        return self._shadow.gc_expired()

    def reset(self) -> None:
        # Scan + delete all keys with our prefixes. Used only in tests.
        try:
            for prefix in (self._RES_KEY_PREFIX, self._ECO_SET_PREFIX):
                cursor = 0
                while True:
                    cursor, batch = self._redis.scan(
                        cursor=cursor,
                        match=f"{prefix}*",
                        count=200,
                    )
                    if batch:
                        self._redis.delete(*batch)
                    if cursor == 0:
                        break
        except Exception as e:
            logger.warning("Redis reset failed (test-only path): %s", e)
        self._shadow.reset()

    def backend_name(self) -> str:
        return "redis"


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def build_reservation_store() -> ReservationStore:
    """Return a reservation store appropriate for the current environment.

    Order of preference:
      1. ``REDIS_URL`` env (or default ``redis://redis:6379``) reachable
         + sync redis client importable + ping succeeds → ``RedisReservationStore``
      2. Otherwise → ``InMemoryReservationStore``

    Default URL mirrors the quota_manager pattern
    (``modules/resource_management/quota_manager.py:_get_redis_url``) so
    the dev compose stack picks up Redis automatically without operator
    configuration. Workers without Redis (test fixtures, local sandboxes)
    fall through to the in-memory backend without crashing.
    """
    redis_url = resolve_redis_url()
    try:
        import redis as redis_sync  # type: ignore

        client = redis_sync.Redis.from_url(redis_url, decode_responses=True)
        client.ping()
        logger.info("Budget reservation store: using Redis backend at %s", redis_url)
        return RedisReservationStore(client)
    except Exception as e:
        logger.warning(
            "Redis unavailable for budget reservations (%s); falling back to in-memory backend",
            e,
        )
        return InMemoryReservationStore()


# Process-singleton accessor — most callers don't want to rebuild the
# store on every request, but tests want to inject a fresh one.
_singleton_lock = threading.Lock()
_singleton_store: Optional[ReservationStore] = None


def get_reservation_store() -> ReservationStore:
    global _singleton_store
    with _singleton_lock:
        if _singleton_store is None:
            _singleton_store = build_reservation_store()
        return _singleton_store


def set_reservation_store(store: ReservationStore) -> None:
    """Test helper: replace the singleton (e.g. inject a fresh
    InMemoryReservationStore for test isolation)."""
    global _singleton_store
    with _singleton_lock:
        _singleton_store = store
