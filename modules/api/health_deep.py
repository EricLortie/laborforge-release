"""
Deep, active health probe — the honest counterpart to the activity-derived
platform-health summary.

`platform_health.py` reports what it can *measure* and says 'unknown' when it
can't. This endpoint goes further: on every call it actively *exercises* each
critical dependency and rolls the results up with AND semantics — overall
status is 'healthy' only when every critical sub-check passes. It never reports
healthy on failure, and it returns HTTP 503 when a critical dependency is down
so load balancers and uptime checks see the truth.

Sub-checks
----------
Critical (a failure => overall 'unhealthy' + HTTP 503):
  - postgres : SELECT 1 round-trip
  - redis    : PING

Best-effort (reported; a failure => overall 'degraded', not 'unhealthy'):
  - chromadb : heartbeat (the standalone vector store only; pgvector data
               lives inside postgres and is already covered above)

Intentionally NOT included: a live LLM canary. That costs money on every poll;
provider health lives at /api/llm-health (DB-backed, free). Keep this probe
cheap enough to hit frequently.

This path operation is a plain ``def`` (not ``async``) on purpose: the probes
are blocking I/O, so FastAPI runs the whole handler in its threadpool instead
of stalling the event loop — see the platform's documented sync-in-async
concurrency hazard.
"""
import logging
import os
from modules.redis_url import resolve_redis_url
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Tuple

from fastapi import APIRouter, Response
from sqlalchemy import text

from modules.database import engine

logger = logging.getLogger(__name__)

router = APIRouter()


def _timed(probe: Callable[[], None]) -> Tuple[bool, str, int]:
    """Run a probe, returning (ok, error_or_empty, latency_ms). Never raises."""
    start = time.monotonic()
    try:
        probe()
        return True, "", int((time.monotonic() - start) * 1000)
    except Exception as e:  # noqa: BLE001 — every failure must be reported, not raised
        return False, str(e), int((time.monotonic() - start) * 1000)


def _result(ok: bool, err: str, ms: int) -> Dict[str, Any]:
    return {"status": "healthy" if ok else "unhealthy", "latency_ms": ms, "error": err or None}


def _check_postgres() -> Dict[str, Any]:
    def probe() -> None:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1")).fetchone()
    return _result(*_timed(probe))


def _check_redis() -> Dict[str, Any]:
    def probe() -> None:
        import redis
        redis_url = resolve_redis_url()
        client = redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
    return _result(*_timed(probe))


def _check_chroma() -> Dict[str, Any]:
    def probe() -> None:
        import chromadb
        from chromadb.config import Settings as _ChromaSettings
        host = os.environ.get("CHROMA_HOST", "chroma")
        port = int(os.environ.get("CHROMA_PORT", "8000"))
        # anonymized_telemetry=False — matches the rest of the codebase; without
        # it chromadb's client posthog spams the API logs (see import_data.py).
        client = chromadb.HttpClient(
            host=host, port=port,
            settings=_ChromaSettings(anonymized_telemetry=False),
        )
        client.heartbeat()
    return _result(*_timed(probe))


# Which sub-checks gate the overall verdict vs. merely degrade it.
_CRITICAL = ("postgres", "redis")
_BEST_EFFORT = ("chromadb",)


@router.get("/health/deep")
def health_deep(response: Response) -> Dict[str, Any]:
    """Active, fail-closed deep health probe across critical dependencies."""
    checks: Dict[str, Dict[str, Any]] = {
        "postgres": _check_postgres(),
        "redis": _check_redis(),
        "chromadb": _check_chroma(),
    }

    critical_failed = [k for k in _CRITICAL if checks[k]["status"] != "healthy"]
    best_effort_failed = [k for k in _BEST_EFFORT if checks[k]["status"] != "healthy"]

    if critical_failed:
        overall = "unhealthy"
        response.status_code = 503  # tell LBs / uptime checks the truth
        logger.warning("Deep health probe UNHEALTHY — critical down: %s", critical_failed)
    elif best_effort_failed:
        overall = "degraded"
        logger.warning("Deep health probe DEGRADED — best-effort down: %s", best_effort_failed)
    else:
        overall = "healthy"

    return {
        "status": overall,
        "checks": checks,
        "failed": critical_failed + best_effort_failed,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
