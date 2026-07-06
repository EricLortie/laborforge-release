"""LLM-backbone gate for background Celery beat tasks.

Cheap, cached check so LLM/embedding-dependent *background* tasks no-op when
the shared LLM backbone is account-down — instead of generating doomed calls
that poll the rate limiter until timeout and then fail.

Post-mortem (June 2026 dev iteration): a dead OpenRouter account produced
~6,000 failed provider calls/day, overwhelmingly background ``memory_save`` /
embedding sweeps. ``sweep_orphan_memory_embeddings`` (every minute),
``extract_memories`` (15 min), ``bootstrap_pending_rag`` (5 min) etc. kept
firing, reached slot acquisition, waited out the rate-limiter timeout against
an already-OPEN provider circuit, and failed. The provider-level circuit was
OPEN the whole time — nothing consulted it before enqueuing the work.

This gate consults the provider-level circuit row
``(provider, model=NULL, ecosystem_id=NULL)``, which only trips on
account-wide faults (credit exhaustion, auth failure, multi-model collapse —
see ``ProviderHealthService._check_provider_escalation``). When it is OPEN the
backbone is down for everyone, so background work should skip its tick and try
again later.

Intentionally conservative: delaying an idempotent background sweep costs
nothing (the next tick re-runs it once the circuit closes); the retry storm is
what's expensive. It is deliberately NOT used for:
  * interactive / agent-initiated calls — those should still attempt and
    surface the real error to the user, and
  * the recovery probe (``modules.tasks.provider_health_probe``) and circuit
    recheck tasks — those MUST run to detect recovery.
"""

from __future__ import annotations

import logging
import time
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

# Short TTL: long enough to collapse a burst of beat tasks firing in the same
# window into one query, short enough that recovery is picked up promptly.
_CACHE_TTL_S = 15.0
_cache = {"ts": float("-inf"), "blocked": False, "reason": ""}


def llm_backbone_blocked(db=None) -> Tuple[bool, str]:
    """Return ``(blocked, reason)``.

    ``blocked`` is True when a provider-level circuit breaker
    (``model IS NULL AND ecosystem_id IS NULL``) is OPEN — i.e. the shared LLM
    backbone is account-down for everyone.

    Best-effort and fail-open: any error returns ``(False, "")`` so a flaky
    health check can never wedge legitimate background work. Result is cached
    for ~15s (process-local).

    Args:
        db: optional existing Session to reuse. If omitted, a short-lived
            ``SessionLocal`` is opened and closed. ``provider_circuit_breakers``
            is not RLS-forced and the provider-level row is tenant-agnostic, so
            the app role can read it without tenant context.
    """
    now = time.monotonic()
    if now - _cache["ts"] < _CACHE_TTL_S:
        return _cache["blocked"], _cache["reason"]

    blocked = False
    reason = ""
    own_session = db is None
    try:
        if own_session:
            from modules.database import SessionLocal

            db = SessionLocal()
        from modules.models import ProviderCircuitBreaker

        row = (
            db.query(
                ProviderCircuitBreaker.provider,
                ProviderCircuitBreaker.state,
                ProviderCircuitBreaker.trip_reason,
            )
            .filter(
                ProviderCircuitBreaker.model.is_(None),
                ProviderCircuitBreaker.ecosystem_id.is_(None),
                # OPEN = cooling down; HALF_OPEN = a single recovery probe is in
                # flight but the backbone is NOT confirmed healthy (with credits
                # still exhausted the probe fails and it re-opens). Treat BOTH as
                # down so background work defers/skips through the entire recovery
                # cycle and only resumes once the circuit fully CLOSES. Counting
                # only "open" let work slip through the recurring half_open
                # windows, where it then failed.
                ProviderCircuitBreaker.state.in_(("open", "half_open")),
            )
            .first()
        )
        if row is not None:
            blocked = True
            reason = (
                f"provider-level circuit {str(row[1]).upper()} for {row[0]}: "
                f"{(row[2] or 'unknown')[:120]}"
            )
            # Donated-key awareness: the provider-level circuit is correctly
            # open/half-open (the PRIMARY key is account-down), but if a donated
            # pool key is serving this provider via failover the backbone is NOT
            # down for everyone — background work serves past the open circuit via
            # the pool. Without this, a broke primary openrouter key keeps every
            # backbone-gated task (and the whole due-task scan at
            # scheduled_tasks.check_and_execute_due_tasks) skipping forever even
            # though the donated key is serving. The provider-level row is
            # tenant-agnostic, so resolve the pool against the platform/admin
            # ecosystem (ecosystem_id=None). openrouter-scoped + fail-closed in
            # the helper, so a non-openrouter backbone fault still blocks.
            try:
                from modules.services.provider_key_pool_service import (
                    provider_served_by_donated_pool,
                )

                if provider_served_by_donated_pool(row[0], None):
                    blocked = False
                    reason = ""
            except Exception:
                logger.debug("donated-pool backbone override failed", exc_info=True)

            # Local-backbone override: the provider-level circuit is correctly
            # open (the paid cloud PRIMARY is account-down), but if a healthy
            # *keyless local* text route (e.g. ollama) is configured for the
            # platform, the backbone is NOT down for everyone — background
            # LLM/embedding work can serve on the free local provider. Without
            # this, a broke openrouter key keeps every backbone-gated background
            # task skipping forever even though ollama is up and serving. Mirrors
            # the donated-pool override above; resolved against the platform
            # (admin) ecosystem and fail-CLOSED so a resolver hiccup can never
            # mask a genuinely-dead backbone as healthy.
            if blocked:
                try:
                    from modules.providers.unified_model_resolver import (
                        resolve_healthy_text_route,
                    )
                    from modules.providers.factory import is_keyless_local_provider
                    from modules.constants import ADMIN_ECOSYSTEM_ID

                    local_route = resolve_healthy_text_route(ADMIN_ECOSYSTEM_ID)
                    if local_route and is_keyless_local_provider(local_route[0]):
                        blocked = False
                        reason = ""
                except Exception:
                    logger.debug(
                        "local-backbone override failed", exc_info=True
                    )
    except Exception:  # noqa: BLE001 — never let the gate raise into a task
        logger.debug("llm_backbone_blocked check failed (fail-open)", exc_info=True)
        blocked, reason = False, ""
    finally:
        if own_session and db is not None:
            try:
                db.close()
            except Exception:
                pass

    _cache["ts"] = now
    _cache["blocked"] = blocked
    _cache["reason"] = reason
    return blocked, reason


def skip_if_backbone_down(task_label: str, db=None) -> Optional[dict]:
    """Convenience for beat tasks: returns a skip-result dict if the LLM
    backbone is down, else ``None``.

    Usage at the very top of an LLM/embedding-dependent task::

        gate = skip_if_backbone_down("extract_memories")
        if gate is not None:
            return gate
    """
    blocked, reason = llm_backbone_blocked(db=db)
    if not blocked:
        return None
    logger.info("[%s] skipped — LLM backbone unavailable (%s)", task_label, reason)
    return {"skipped": True, "reason": "llm_backbone_down", "detail": reason}
