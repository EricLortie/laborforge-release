"""Provider Health Recovery Probe (Phase 2.1).

Breaks the chicken-and-egg recovery lock where:
- A provider hiccup during seed trips a circuit breaker
- The circuit opens → autonomous tasks blocked
- No agent activity → no fresh provider calls
- Circuit needs a successful call to close
- → Permanent block until manual intervention

Solution: a tiny periodic canary call per affected provider, attributed
to platform admin, fully bypassing all gates. Its success flows
through the normal `ProviderHealthService.record_call(success=True)`
path which closes the circuit and refreshes the
`ecosystem.llm_provider_health` metric.

Cost: <$0.001 per probe × N open circuits × 12 probes/hour. Negligible
even at scale because we only probe ACTIVELY-DEGRADED providers, not
every provider on every tick.

Attribution: probe spend lands in the admin ecosystem under operation
``provider_health_probe`` so it's pivotable separately from agent spend
in cost reports.

See: docs/architecture/RESOURCE_GOVERNANCE_PLAN.md Phase 2.1.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


# Probe call shape. Tiny by design — cheap enough to fire every 5 min
# against every degraded provider without measurable cost impact.
_PROBE_PROMPT = "ping"
_PROBE_MAX_TOKENS = 1

# Phase 6.5: belt-and-suspenders cap on cumulative probe spend per UTC day.
#
# The probe is exempt from internal budget gates (RECOVERY_ESSENTIAL_TASK_TYPES
# in modules/tasks/scheduled_tasks.py) because it IS the mechanism that
# closes stuck circuits — gating it on a halted admin budget would
# re-introduce the chicken-and-egg recovery lock Phase 2.1 fixed. But it
# still spends real $ upstream (OpenRouter), and a runaway-degraded
# provider with many tripped models could in principle 10-100x the
# normal bound.
#
# After Phase 6.3 (PR #350) probes actually close breakers, so
# steady-state probe spend drops to near-zero. This cap is the
# circuit-breaker for the pathological case: skip the tick once
# cumulative probe spend for today exceeds the floor. The
# `_PROBE_MAX_TOKENS = 1` ceiling on each call means even a
# pathologically misbehaving provider can't push a single tick over by
# more than a few cents.
#
# Why $0.10 and not configurable: at <$0.001/probe × 12 ticks/hr × 24 hr
# × max ~10 distinct degraded pairs, normal daily probe spend is well
# under $0.05. $0.10 is roughly 2x the worst legitimate case — if
# you're consistently hitting it, your provider has bigger issues than
# a probe budget cap. Not exposed as an operator env knob per project
# memory (no operator-facing env knobs for safety properties; cascading
# config is the right place for tenant-tunable values, but a recovery-
# infrastructure ceiling isn't tenant-tunable).
_DAILY_PROBE_ESSENTIAL_FLOOR_USD = Decimal("0.10")


def _find_degraded_provider_pairs(db) -> List[Tuple[str, Optional[str]]]:
    """Return the list of (provider, model) pairs that need a probe.

    A pair needs a probe iff:
    - It has a ProviderCircuitBreaker row with state in (open, half_open), OR
    - It has a DegradationState row with threshold_key matching
      llm_provider_health that hasn't been recovered.

    De-duplicates: each unique (provider, model) is probed at most once
    per tick even if it appears in multiple breakers (per-ecosystem
    rows with the same provider+model collapse to one probe).
    """
    from modules.models import DegradationState, ProviderCircuitBreaker

    pairs: Set[Tuple[str, Optional[str]]] = set()

    # Half-open circuits only (A4). Probing an OPEN circuit is wasted work:
    # record_probe_result only credits half_open/closed circuits, so a probe
    # against an OPEN circuit can never close it. The OPEN -> half_open
    # transition is owned independently by provider_health_tasks /
    # ProviderHealthService, gated on each circuit's recovery_timeout_seconds
    # (30 min for budget trips). Probing only half_open circuits therefore
    # preserves recovery behaviour exactly while backing the probe off to the
    # designed recovery cadence instead of firing every 5-min beat tick against
    # a dead provider for days. Recovery is still detected promptly via the
    # degradation-state sentinel path below for affected ecosystems.
    try:
        circuits = (
            db.query(ProviderCircuitBreaker)
            .filter(ProviderCircuitBreaker.state == "half_open")
            .all()
        )
        for c in circuits:
            if c.provider:
                pairs.add((c.provider, c.model))
    except Exception as e:
        logger.warning("probe: could not query circuit breakers: %s", e)

    # Active degradation states tied to provider health. We can't always
    # extract the (provider, model) pair from the state row directly,
    # but the threshold_key signal is strong enough to probe the default
    # provider for the affected ecosystem.
    try:
        states = (
            db.query(DegradationState)
            .filter(DegradationState.status != "healthy")
            .filter(DegradationState.recovered_at.is_(None))
            .filter(DegradationState.threshold_key.like("%llm_provider_health%"))
            .all()
        )
        for s in states:
            # The threshold_key is generic — we don't know the specific
            # provider/model. Add a sentinel that triggers the per-
            # ecosystem resolver below.
            pairs.add((f"_ecosystem:{s.entity_id}", None))
    except Exception as e:
        logger.warning("probe: could not query degradation states: %s", e)

    return sorted(pairs, key=lambda p: (p[0], p[1] or ""))


def _resolve_pair_to_concrete(db, provider_or_eco: str, model: Optional[str]):
    """If the pair is an ecosystem-sentinel, look up the ecosystem's
    text-generation model. Otherwise return as-is."""
    if not provider_or_eco.startswith("_ecosystem:"):
        return provider_or_eco, model

    try:
        eco_id = int(provider_or_eco.split(":", 1)[1])
        from modules.providers.unified_model_resolver import (
            ModelResolutionScope,
            UnifiedModelResolver,
        )

        spec = UnifiedModelResolver().resolve_model(
            ModelResolutionScope(ecosystem_id=eco_id, capability="text_generation")
        )
        if not spec or not spec.litellm_model:
            return None, None
        # litellm_model is like "openrouter/google/gemini-3.1-flash-image-preview"
        parts = spec.litellm_model.split("/", 1)
        if len(parts) == 2:
            return parts[0], parts[1]
        return spec.provider_key or "unknown", spec.litellm_model
    except Exception as e:
        logger.debug("probe: could not resolve ecosystem %s: %s", provider_or_eco, e)
        return None, None


def _is_embedding_model(model: Optional[str]) -> bool:
    """Heuristic: is this model id an embedding model rather than a
    chat-completion model?

    Why a heuristic, not capability lookup
    --------------------------------------
    The probe runs from every worker, can fire many times per minute,
    and must NOT cascade-fail when the model-capability DB is itself
    stuck behind a degraded provider. Hitting the capability table on
    every probe also widens the blast radius of any future schema
    drift. A name-pattern test is durable: every embedding model
    OpenRouter currently lists has ``embed`` somewhere in the id
    (qwen3-embedding-8b, text-embedding-3-small, embed-english-v3.0,
    voyage-3-large, etc.), and false positives are benign — we'd
    dispatch via the embeddings endpoint, which is the right call for
    anything truly embedding-shaped.

    The pre-fix probe unconditionally used ``litellm.acompletion``
    against every degraded model. Embedding models like
    ``qwen/qwen3-embedding-8b`` return a BadRequestError from the
    chat endpoint:

        "qwen/qwen3-embedding-8b is an embedding model and cannot be
        used with the chat/completions endpoint. Use the /embeddings
        endpoint in your request."

    The probe records this as ``probe_failure``, the breaker stays
    pinned at ``half_open`` forever (it never gets the success that
    would close it), and Phase 6.3's recovery loop loses its main
    closing mechanism for embedding-model circuits. Observed live on
    2026-05-23 for eco 6 and eco 7's qwen3-embedding-8b breakers.
    """
    if not model:
        return False
    return "embed" in model.lower()


def _compose_litellm_model_id(provider: str, model: Optional[str]) -> Optional[str]:
    """Build the model id LiteLLM expects from a (provider, model) pair.

    Live testing on 2026-05-18 caught two bugs in the naive composition:

    1. **Double-prefix**: ProviderCircuitBreaker rows sometimes store
       `model="openrouter/inclusionai/ling-2.6-flash"` — already
       prefixed with the provider — because some upstream code path
       passes the full LiteLLM model id to `record_call`. Naively
       prepending the provider produced `openrouter/openrouter/...`
       which LiteLLM rejects as "not a valid model ID".

    2. **Null-model platform-wide circuits**: a row like
       `provider="openrouter", model=None, ecosystem_id=None` is the
       platform-wide breaker for the whole openrouter integration. We
       have no concrete model to probe — passing just `"openrouter"`
       trips LiteLLM's "GetLLMProvider Exception - list index out of
       range" because there's no `/` in the string. Skip these
       gracefully (return None); the per-ecosystem fallback in
       `_find_degraded_provider_pairs` covers degraded-metric cases
       with concrete models.

    Returns the composed `<provider>/<model>` string, or None when the
    pair can't be probed (caller should skip with an explanatory error).
    """
    if not model:
        return None
    if not provider:
        # Bare model id with no provider — let LiteLLM route from the
        # model name alone (works for openai/gpt-*, anthropic/claude-*).
        return model
    # Already prefixed with this provider — don't double up.
    if model.startswith(f"{provider}/"):
        return model
    return f"{provider}/{model}"


def _canonical_litellm_model_id(db, provider: str, model: Optional[str]) -> Optional[str]:
    """Resolve a breaker's stored ``(provider, model)`` to the provider's
    CANONICAL litellm id using the synced catalog.

    Why this exists
    ---------------
    Breakers are keyed on whatever model string the recording call path
    passed — and the platform deliberately accepts SHORT model ids
    (``deepseek-v4-pro``) alongside the catalog's canonical vendor-prefixed
    id (``deepseek/deepseek-v4-pro``): save-time validation, the
    ``providers.agent_model_references`` integrity check, and call-time
    resolution all treat the short form as valid (see
    ``modules/lifecycle/validators/agent_model.py``).

    ``_compose_litellm_model_id`` only prepends the provider, so a breaker
    keyed on the short form composes to ``openrouter/deepseek-v4-pro`` —
    which OpenRouter rejects (it wants the vendor segment). The probe then
    can NEVER close that breaker, and
    ``providers.circuit_breakers_reference_valid_models`` flags it as a
    permanent zombie. Observed live 2026-06-12: eco 9 breaker
    ``openrouter/deepseek-v4-pro`` stuck ``half_open`` while the same
    agents' ``deepseek-v4-pro`` breakers closed via real agent calls.

    This resolves the stored model against ``ProviderModelSnapshot`` with
    the SAME vendor-prefix-insensitive matcher the validator uses, and
    returns the canonical provider-prefixed litellm id to probe instead.

    Fail-open: returns ``None`` on any miss or error so the caller falls
    back to ``_compose_litellm_model_id``. That preserves the genuinely-
    absent-model signal (e.g. ``inclusionai/ling-2.6-flash``) the integrity
    check relies on — a model the catalog can't resolve still composes
    naively, still fails the probe, and still surfaces as ``manual``.
    """
    if db is None or not provider or not model:
        return None
    try:
        from modules.models import ProviderModelSnapshot
        from modules.lifecycle.validators.agent_model import (
            provider_model_snapshot_match,
        )

        snap = (
            db.query(ProviderModelSnapshot)
            .filter(
                ProviderModelSnapshot.provider == provider,
                ProviderModelSnapshot.is_available.is_(True),
                provider_model_snapshot_match(model),
            )
            .first()
        )
        if snap is None:
            return None
        canonical = (snap.model_id or snap.model_name or "").strip()
        if not canonical:
            return None
        # Snapshot ids are vendor-prefixed (deepseek/...), not provider-
        # prefixed; guard against double-prefix anyway.
        if canonical.startswith(f"{provider}/"):
            return canonical
        return f"{provider}/{canonical}"
    except Exception as e:  # fail-open — resolution must never break the probe
        logger.debug(
            "probe: canonical model resolution failed for %s/%s (failing open): %s",
            provider,
            model,
            e,
        )
        return None


def _resolve_probe_api_key(provider: str) -> Optional[str]:
    """Resolve the api_key the recovery probe should use for ``provider``.

    The probe only fires against DEGRADED providers, and its whole job is to
    close a stuck circuit. When a donated pool key exists for openrouter (the
    platform / admin ecosystem), probe WITH it: that's the key the platform is
    already serving traffic on via failover, so a successful probe with it is
    what legitimately closes the breaker and lets the platform recover.

    Without this the probe used the primary ``OPENROUTER_API_KEY`` env var —
    which on a DB-credentialled deployment is unset (and is the degraded key
    anyway). The probe then failed every tick, the circuit stayed ``half_open``
    forever, and the donated key could serve on-demand traffic but never bring
    the platform back online. That deadlock is the bug this closes.

    Falls back to the resolved admin DB primary, then the env primary, when no
    funded donated key is pooled; returns ``None`` for non-openrouter providers
    (the prior default). Fail-open: any error drops to the env primary so the
    probe never crashes on the pool lookup.
    """
    import os

    if "openrouter" not in (provider or ""):
        return None
    try:
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.database import SessionLocal
        from modules.services.provider_key_pool_service import (
            ProviderKeyPoolService,
            has_pool_failover,
        )

        db = SessionLocal()
        try:
            # 1. A funded donated pool key — the platform is already serving on it,
            #    so a successful probe with it is what legitimately closes the breaker.
            if has_pool_failover("openrouter", ADMIN_ECOSYSTEM_ID):
                pk = ProviderKeyPoolService(db, ADMIN_ECOSYSTEM_ID).active_validated_key("openrouter")
                if pk and pk.api_key:
                    return pk.api_key
            # 2. The resolved admin PRIMARY key. On DB-credentialled deployments the
            #    real key lives in the DB, not the env var — so when the donated pool
            #    is *exhausted* and the operator restores the primary, the probe must
            #    use that DB key to recover. Without this it falls to the (unset) env
            #    var, fails every tick, and the circuits stay stuck half_open forever
            #    even though serving works again.
            from modules.services.credential_service import UnifiedCredentialService

            creds = UnifiedCredentialService(db, ADMIN_ECOSYSTEM_ID).get_provider_credentials("openrouter")
            ak = getattr(creds, "api_key", None)
            if ak:
                return ak
        finally:
            db.close()
    except Exception as e:  # fail-open to env primary — probe must never crash
        logger.debug("probe: key resolution failed (%s); using env primary", e)
    return os.environ.get("OPENROUTER_API_KEY")


async def _probe_pair(
    provider: str,
    model: Optional[str],
    call_model_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Fire one canary call for a single (provider, model) pair.

    Wraps in `call_context(operation="provider_health_probe", ...)` so
    the cost row is attributed and pivotable. After the call, explicitly
    feeds the result into `ProviderHealthService.record_probe_result()`
    to credit every matching breaker across all ecosystems — the global
    litellm cost callback only writes cost rows and does NOT touch
    breaker state, so without this explicit hop the probe was a no-op
    for recovery (the 20-hour stuck-breaker bug found 2026-05-18).

    Failure-tolerant: a probe failure is INFORMATION, not an error.
    The breaker stays open; we'll try again next tick.
    """
    from modules.providers.litellm_cost_callback import call_context
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.services.provider_health_service import ProviderHealthService

    started = datetime.now(timezone.utc)
    result: Dict[str, Any] = {
        "provider": provider,
        "model": model,
        "started_at": started.isoformat(),
        "success": False,
        "elapsed_ms": None,
        "error": None,
        # Populated by record_probe_result below.
        "breakers_matched": 0,
        "breakers_closed": 0,
    }

    # Prefer the catalog-canonical id (resolved by the caller) so a breaker
    # keyed on an accepted SHORT model id (e.g. 'deepseek-v4-pro') is probed
    # as the provider's real id ('openrouter/deepseek/deepseek-v4-pro')
    # instead of the naive 'openrouter/deepseek-v4-pro' the provider rejects.
    # Fall back to naive composition when the model didn't resolve in the
    # catalog — that preserves the genuinely-absent-model "won't recover"
    # signal. The breaker is still credited on the ORIGINAL (provider, model)
    # below, so crediting matches the row regardless of the probed id.
    litellm_model = call_model_override or _compose_litellm_model_id(provider, model)
    if litellm_model is None:
        # Can't probe a (provider, model=None) pair — see helper docstring.
        result["error"] = "skip_no_concrete_model: platform-wide circuit has no model id to probe"
        result["elapsed_ms"] = 0
        return result

    try:
        import litellm

        api_key = _resolve_probe_api_key(provider)
        use_embeddings = _is_embedding_model(model)

        with call_context(
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            agent_id=None,
            is_platform_agent_call=True,
            operation="provider_health_probe",
            extra_metadata={
                "probe_target": litellm_model,
                "probe_endpoint": "embeddings" if use_embeddings else "chat",
            },
        ):
            if use_embeddings:
                # Embedding models reject the chat endpoint with a
                # BadRequestError. See ``_is_embedding_model`` for the
                # bug context. ``aembedding`` is the right call shape —
                # ``input`` is a list of strings, ``dimensions`` is
                # provider-specific and we let the default ride for a
                # one-shot probe.
                resp = await litellm.aembedding(
                    model=litellm_model,
                    input=[_PROBE_PROMPT],
                    timeout=15,
                    api_key=api_key,
                )
            else:
                resp = await litellm.acompletion(
                    model=litellm_model,
                    messages=[{"role": "user", "content": _PROBE_PROMPT}],
                    max_tokens=_PROBE_MAX_TOKENS,
                    timeout=15,
                    api_key=api_key,
                )

        elapsed_ms = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
        if use_embeddings:
            # ``aembedding`` returns an object with a ``data`` list of
            # ``{"embedding": [...]}`` entries — any non-empty data
            # block means the upstream embeddings endpoint accepted
            # the call.
            result["success"] = bool(resp and getattr(resp, "data", None))
        else:
            result["success"] = bool(resp and getattr(resp, "choices", None))
        result["elapsed_ms"] = elapsed_ms
    except Exception as e:
        elapsed_ms = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
        result["elapsed_ms"] = elapsed_ms
        result["error"] = f"{type(e).__name__}: {str(e)[:200]}"

    # The actual point of the whole probe: credit (or fail) the breakers.
    # Best-effort — never let a recording bug surface as a probe failure.
    try:
        # Use the original (provider, model) pair as stored on the breaker
        # row, NOT the composed litellm_model id — breakers are keyed on
        # the raw pair, not the composed form.
        record_summary = ProviderHealthService().record_probe_result(
            provider=provider,
            model=model,
            success=result["success"],
            latency_ms=result["elapsed_ms"],
            error_type="probe_failure" if not result["success"] else None,
            error_message=result.get("error"),
        )
        result["breakers_matched"] = record_summary.get("matched", 0)
        result["breakers_closed"] = record_summary.get("closed", 0)
        if record_summary.get("recovered_providers"):
            result["recovered_providers"] = record_summary["recovered_providers"]
    except Exception as e:
        # Don't let a recording bug mask the probe's actual outcome.
        logger.warning(
            "probe: record_probe_result failed for %s/%s: %s",
            provider,
            model,
            e,
        )

    return result


def _cumulative_probe_spend_today_usd(db) -> Decimal:
    """Sum cost_usd of every UnifiedCostRecord tagged with
    ``request_metadata->>'operation' = 'provider_health_probe'`` since
    UTC midnight.

    Used by ``_should_skip_for_probe_budget_cap`` to decide whether the
    probe has consumed more than the per-day essential floor. Reads
    only — never mutates anything.

    Returns ``Decimal("0")`` on any error (fail-open: an opaque cost-
    query failure must NOT block the probe, which is the only thing
    that breaks the chicken-and-egg recovery lock).
    """
    try:
        from sqlalchemy import cast, func
        from sqlalchemy.types import String
        from modules.models import UnifiedCostRecord

        # UTC day boundary — the probe's attribution period matches the
        # standard EcosystemBudget daily reset (UTC midnight, configurable
        # per-ecosystem via daily_reset_hour_utc but admin uses default 0).
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        # JSONB `->>` operator: `request_metadata->>'operation'`. Compare
        # as text. Cast through String so SQLAlchemy emits the right
        # operator for the Postgres dialect.
        total = (
            db.query(func.coalesce(func.sum(UnifiedCostRecord.cost_usd), 0))
            .filter(
                UnifiedCostRecord.created_at >= today_start,
                cast(UnifiedCostRecord.request_metadata["operation"], String)
                == '"provider_health_probe"',
            )
            .scalar()
        )
        if total is None:
            return Decimal("0")
        return Decimal(str(total))
    except Exception as e:
        logger.warning(
            "probe: could not query cumulative probe spend (failing open): %s",
            e,
        )
        return Decimal("0")


def _should_skip_for_probe_budget_cap(db) -> Tuple[bool, Optional[str]]:
    """Phase 6.5 belt-and-suspenders cap.

    Returns ``(skip, reason)``. When ``skip=True``, the probe tick logs
    a warning and exits without firing any calls; existing breaker
    state is left untouched (they'll recover on the next tick once the
    UTC day rolls over, or after operator intervention).

    The cap is intentionally narrow:

    1. The probe MUST still run when admin is halted by the regular
       budget gate — that's the whole point of Phase 2.1's exemption
       from RECOVERY_ESSENTIAL_TASK_TYPES, and Phase 6.3 only makes
       sense if probes keep firing through a halt. So we deliberately
       do NOT consult ``BudgetEnforcementService.check_budget_allowed``
       as the gate; that would re-introduce the chicken-and-egg lock.
    2. Instead we check the cumulative probe-attributed spend for the
       UTC day. If it's already over the floor, the probe has either
       been busy enough to recover the system OR is hitting a
       pathological provider state where each probe burns money
       without crediting breakers. Either way, ratcheting off until
       midnight is safer than continuing.
    3. The ceiling is `_DAILY_PROBE_ESSENTIAL_FLOOR_USD` (currently
       $0.10) — see the constant's docstring for rationale.
    """
    spent_today = _cumulative_probe_spend_today_usd(db)
    if spent_today >= _DAILY_PROBE_ESSENTIAL_FLOOR_USD:
        return (
            True,
            (
                f"probe spend cap: cumulative probe cost today "
                f"${spent_today} >= floor ${_DAILY_PROBE_ESSENTIAL_FLOOR_USD} "
                f"(Phase 6.5 belt-and-suspenders cap; resets at UTC midnight)"
            ),
        )
    return False, None


def probe_provider_health_sync(db) -> Dict[str, Any]:
    """Synchronous wrapper for the Celery task entrypoint.

    Iterates degraded provider pairs, fires probes serially (small N,
    serial is fine + avoids hammering an already-struggling provider),
    aggregates results, returns structured summary for the worker log.

    Phase 6.5: before iterating pairs, consults
    ``_should_skip_for_probe_budget_cap`` — if cumulative probe spend
    today has exceeded the essential floor, the tick is a no-op (the
    probe is exempt from the regular admin budget halt, but we still
    cap its own attributed spend as a runaway guard).
    """
    import asyncio

    # Phase 6.5 cap. Honors the cumulative probe-attributed spend, not
    # the regular admin budget — see helper docstring for why.
    skip, reason = _should_skip_for_probe_budget_cap(db)
    if skip:
        logger.warning("provider_health_probe: skipping tick — %s", reason)
        return {
            "probed": 0,
            "successes": 0,
            "failures": 0,
            "skipped": 0,
            "breakers_credited": 0,
            "breakers_closed": 0,
            "results": [],
            "skipped_reason": reason,
        }

    pairs = _find_degraded_provider_pairs(db)
    if not pairs:
        return {"probed": 0, "successes": 0, "failures": 0, "results": []}

    async def _run_all() -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for provider_or_eco, model in pairs:
            concrete_provider, concrete_model = _resolve_pair_to_concrete(
                db, provider_or_eco, model
            )
            if not concrete_provider:
                continue
            # Probe the catalog-canonical id when the stored model resolves
            # there (heals breakers keyed on accepted short forms); the
            # original (provider, model) is still used to credit the breaker.
            call_override = _canonical_litellm_model_id(
                db, concrete_provider, concrete_model
            )
            res = await _probe_pair(
                concrete_provider, concrete_model, call_model_override=call_override
            )
            out.append(res)
        return out

    results = asyncio.run(_run_all())
    successes = sum(1 for r in results if r["success"])
    # Skipped (no concrete model) results don't count as failures —
    # they're "we deliberately can't probe this." Failures are
    # genuine LLM call errors.
    skipped = sum(
        1 for r in results
        if not r["success"] and (r.get("error") or "").startswith("skip_")
    )
    failures = sum(1 for r in results if not r["success"]) - skipped
    # Phase 6.3: surface the actual recovery outcome (breakers credited
    # / closed) in the task summary so operators can see whether probes
    # are healing the system, not just running.
    breakers_credited = sum(r.get("breakers_matched", 0) for r in results)
    breakers_closed = sum(r.get("breakers_closed", 0) for r in results)

    return {
        "probed": len(results),
        "successes": successes,
        "failures": failures,
        "skipped": skipped,
        "breakers_credited": breakers_credited,
        "breakers_closed": breakers_closed,
        "results": results,
    }


# ---------------------------------------------------------------------------
# Celery task wrapper
# ---------------------------------------------------------------------------


try:
    from modules.celery_app import celery_app
except Exception:
    celery_app = None  # type: ignore[assignment]


if celery_app is not None:

    @celery_app.task(
        name="modules.tasks.provider_health_probe.probe_provider_health",
        bind=True,
        max_retries=0,  # Probes are idempotent; no need to retry
    )
    def probe_provider_health(self) -> Dict[str, Any]:  # noqa: D401
        """Periodic provider canary probe (every 5 min).

        Walks open/half-open circuits and degraded llm_provider_health
        metric rows, fires one tiny completion per affected (provider,
        model) pair, and feeds the outcome into
        ``ProviderHealthService.record_probe_result()`` so the breaker
        state machine actually transitions (Phase 6.3 — the original
        Phase 2.1 wiring quietly missed this link, leaving 3 breakers
        stuck in half_open for 20 hours despite ~240 successful probes).

        Never raises — probe failures are signal, not bugs.
        """
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            summary = probe_provider_health_sync(db)
            logger.info(
                "provider_health_probe: probed=%s successes=%s failures=%s "
                "breakers_credited=%s breakers_closed=%s skipped_reason=%s",
                summary["probed"],
                summary["successes"],
                summary["failures"],
                summary.get("breakers_credited", 0),
                summary.get("breakers_closed", 0),
                summary.get("skipped_reason", ""),
            )
            return summary
        except Exception as e:
            logger.exception("provider_health_probe outer error: %s", e)
            return {"error": str(e), "probed": 0}
        finally:
            db.close()
