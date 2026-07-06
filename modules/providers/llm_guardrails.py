"""
Hard guardrails on LLM calls — pre-flight refusal of runaway requests.

Industry-standard primitives that turn cost/runtime *tracking* into cost/runtime
*enforcement*. Every LLM call passes through ``check_llm_request()`` at the
:mod:`modules.providers.litellm_unified` chokepoint. If any guard fires, a
typed :class:`GuardrailViolation` is raised BEFORE the request leaves the box.
Retries do not bypass the guard — it runs once per attempt.

Five guards, ordered cheapest-to-most-expensive:

    1. Hard input-token ceiling (default 500 k) — catches runaway context loads.
    2. Per-model context-window ceiling (default 90 % of declared window).
    3. Per-call dollar ceiling (default $2.00) — pre-flight cost estimate.
    4. Per-conversation cumulative cost (default $25) — catches feedback loops.
    5. Rolling per-agent cost rate (default $20 / 5 min) — catches retry storms.

Defaults are calibrated to **catch the catastrophe with headroom** — the
recursion bug that motivated this module produced an 11.4 M-token / $2.86
single call, with retry storms pushing total burn to ~$10. With these
limits:

    * The token guard fires at 500 k, well below 11.4 M.
    * The per-call $2 cap catches the $2.86 single call.
    * If retries somehow slip the per-call guard, the $20/5 min rolling
      rate catches the burst by attempt #11.

Token guards 1 and 2 always **enforce** — they are catastrophe-stoppers,
not policy levers. False positives on them indicate a real upstream bug.
Dollar guards 3-5 respect ``LLM_GUARD_DOLLAR_MODE``:

    * ``enforce`` (default) — raise :class:`GuardrailViolation` and refuse.
    * ``warn`` — log loudly but allow the call. Useful when first deploying
      to gather telemetry on what would fire before committing to refusal.

Tuning: every limit is overridable via env (``LLM_GUARD_*``, see below) and
per-ecosystem via cascading config under ``llm_guardrails``. The kill-switch
is ``LLM_GUARDS_ENABLED=0``.

Recovery if a limit fires on legitimate work:

    1. Read the violation log line — it includes the token count, model,
       agent, conversation, and which guard fired.
    2. If a token guard fired: there's almost certainly a real bug upstream.
       The 500 k ceiling is many multiples of any normal workload.
    3. If a dollar guard fired: bump the relevant env var and restart
       workers. ~30 seconds. No state corruption (the call never went out).

The companion :func:`record_llm_cost` is called after a successful LLM
call to increment the rolling counters with the actual (post-response)
cost, so guards #4 and #5 reflect reality.

Storage backend: Redis sorted sets for sliding windows, with an in-memory
per-process fallback if Redis is unreachable. The in-memory mode degrades
correctness gracefully across worker processes but keeps the guards alive.
"""

from __future__ import annotations

import json
import logging
import os
from modules.redis_url import resolve_redis_url
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ============================================================================
# Configuration (env-overridable; see also cascading config per ecosystem)
# ============================================================================

# A single call's input must never exceed this regardless of model context.
# 500 k is well above any legitimate single-turn use; calls that hit this are
# almost certainly recursive bugs (the kind that produced the 11.4 M-token
# call this module exists to prevent).
HARD_PER_CALL_INPUT_TOKEN_CEILING: int = int(
    os.getenv("LLM_GUARD_INPUT_TOKEN_CEIL", "500000")
)

# Don't fill more than this fraction of the model's declared context window.
# Leaves headroom for the model's own response.
MODEL_CONTEXT_UTILIZATION_LIMIT: float = float(
    os.getenv("LLM_GUARD_CONTEXT_UTIL", "0.90")
)

# A single call should not cost more than this in expectation. $2 catches
# the $2.86 single-call burn we observed in dev while leaving plenty of
# headroom for legitimate big calls (e.g. 100k-input + 8k-output Sonnet 4.5
# at ~$0.42, big GPT-5 turns at ~$1).
PER_CALL_USD_CEILING: float = float(os.getenv("LLM_GUARD_PER_CALL_USD", "2.0"))

# A single conversation should not accumulate more than this. $25 lets long
# autonomous sessions run while still catching feedback loops.
PER_CONVERSATION_USD_CEILING: float = float(
    os.getenv("LLM_GUARD_PER_CONV_USD", "25.0")
)

# Rolling window for per-agent cost rate. $20 / 5 min lets multi-agent bursts
# of real work run; a retry storm hitting one agent trips it by attempt ~10.
ROLLING_AGENT_USD_CEILING: float = float(
    os.getenv("LLM_GUARD_AGENT_USD_PER_5M", "20.0")
)
ROLLING_AGENT_WINDOW_S: int = int(os.getenv("LLM_GUARD_AGENT_WINDOW_S", "300"))

# Mode for dollar guards (#3 per-call, #4 per-conv, #5 rolling-rate). Token
# guards (#1 input-cap, #2 context-window) always enforce — they are
# catastrophe-stoppers, not policy levers. Dollar guards default to enforce
# but can be set to ``warn`` for telemetry-only mode during initial tuning.
DOLLAR_GUARD_MODE: str = os.getenv("LLM_GUARD_DOLLAR_MODE", "enforce").strip().lower()
if DOLLAR_GUARD_MODE not in ("enforce", "warn"):
    DOLLAR_GUARD_MODE = "enforce"

# Master kill-switch for the entire guard layer (set "0" to disable).
GUARDS_ENABLED: bool = os.getenv("LLM_GUARDS_ENABLED", "1") not in ("0", "false", "no")

# Default output-token estimate when caller doesn't specify max_tokens.
# Used in the per-call cost-ceiling calculation; kept generous.
DEFAULT_OUTPUT_TOKEN_ESTIMATE: int = 1024


# ============================================================================
# Exception hierarchy
# ============================================================================

class GuardrailViolation(Exception):
    """Base for any pre-flight LLM-call guardrail rejection.

    These are deliberately distinct from upstream provider errors so retry
    logic can choose to NOT retry guard violations (a retry would just hit
    the same guard again).
    """


class OversizedPromptError(GuardrailViolation):
    """Input tokens exceed the hard absolute ceiling."""


class ContextWindowExceeded(GuardrailViolation):
    """Input tokens exceed the configured fraction of the model's context."""


class CostCeilingExceeded(GuardrailViolation):
    """Estimated single-call cost exceeds the per-call dollar ceiling."""


class ConversationCostExceeded(GuardrailViolation):
    """Cumulative spend on this conversation has hit its ceiling."""


class CostRateExceeded(GuardrailViolation):
    """Rolling per-agent cost rate has exceeded its ceiling (retry-storm guard)."""


# ============================================================================
# Module-private state
# ============================================================================

_redis_client = None  # set lazily; None means use in-mem fallback
_redis_attempted = False  # to avoid retrying connect on every call

# In-memory fallback storage (per-process, best-effort).
_inmem_agent_costs: Dict[int, List[Tuple[float, float]]] = {}  # id -> [(ts, usd)]
_inmem_conv_costs: Dict[int, float] = {}  # id -> cumulative usd

# Cache of model metadata so we don't query DB on every call.
_pricing_cache: Dict[str, Dict[str, Any]] = {}


# ============================================================================
# Internal helpers
# ============================================================================

def _get_redis():
    """Return a Redis client, lazily, or None if unreachable."""
    global _redis_client, _redis_attempted
    if _redis_client is not None:
        return _redis_client
    if _redis_attempted:
        return None
    _redis_attempted = True
    try:
        import redis  # type: ignore[import-not-found]
        url = resolve_redis_url()
        client = redis.from_url(url, decode_responses=True, socket_timeout=2.0)
        client.ping()
        _redis_client = client
        return _redis_client
    except Exception as e:
        logger.warning(
            "[LLM_GUARD] Redis unavailable; rolling/cumulative counters degraded "
            "to in-memory per-process fallback: %s",
            e,
        )
        return None


def _count_tokens(provider: str, native_model: str, messages: Any) -> int:
    """Count input tokens for a messages payload.

    Uses the platform's existing TokenCounter (tiktoken-backed for OpenAI,
    char-based fallback otherwise). On failure, falls back to a
    char/4 heuristic so a counting bug can't open a bypass.
    """
    try:
        from modules.conversations.prompt_budget import TokenCounter

        counter = TokenCounter(provider or "", native_model or "")
        text = (
            messages if isinstance(messages, str) else json.dumps(messages)
        )
        return int(counter.count_tokens(text))
    except Exception as e:
        logger.warning("[LLM_GUARD] token count failed; using char/4 fallback: %s", e)
        try:
            text = (
                messages if isinstance(messages, str) else json.dumps(messages)
            )
            return max(1, len(text) // 4)
        except Exception:
            return 0


def _get_model_metadata(provider: str, native_model: str) -> Dict[str, Any]:
    """Look up pricing + context window for a model. Cached."""
    key = f"{provider}::{native_model}"
    if key in _pricing_cache:
        return _pricing_cache[key]

    meta: Dict[str, Any] = {}
    # Try the platform's pricing manager (DB-backed against ProviderModel).
    try:
        from modules.pricing_manager import PricingManager

        pricing = PricingManager().get_pricing_for_model(provider, native_model) or {}
        if isinstance(pricing, dict):
            meta.update(pricing)
    except Exception as e:
        logger.debug("[LLM_GUARD] pricing lookup failed for %s: %s", key, e)

    # Normalize the keys we actually use.
    meta["context_window"] = (
        meta.get("context_window")
        or meta.get("max_input_tokens")
        or meta.get("context_length")
    )
    meta["input_price_per_1k"] = (
        meta.get("input_price_1k")
        or meta.get("input_price_per_1k_tokens")
        or meta.get("input_price_per_1k")
        or 0.0
    )
    meta["output_price_per_1k"] = (
        meta.get("output_price_1k")
        or meta.get("output_price_per_1k_tokens")
        or meta.get("output_price_per_1k")
        or 0.0
    )

    _pricing_cache[key] = meta
    return meta


def _get_conversation_cost(conversation_id: int) -> float:
    """Total recorded cost for this conversation (Redis or in-mem)."""
    client = _get_redis()
    if client is not None:
        try:
            v = client.get(f"llmguard:conv_cost:{conversation_id}")
            return float(v) if v else 0.0
        except Exception as e:
            logger.debug("[LLM_GUARD] conv-cost read failed: %s", e)
    return _inmem_conv_costs.get(conversation_id, 0.0)


def _get_agent_recent_cost(agent_id: int) -> float:
    """Sum of recorded costs for this agent in the last ROLLING_AGENT_WINDOW_S."""
    client = _get_redis()
    now = time.time()
    cutoff = now - ROLLING_AGENT_WINDOW_S

    if client is not None:
        key = f"llmguard:agent_cost:{agent_id}"
        try:
            client.zremrangebyscore(key, 0, cutoff)
            entries = client.zrange(key, 0, -1) or []
            total = 0.0
            for entry in entries:
                # Entry format: "<usd>:<uuid>"
                try:
                    total += float(entry.split(":", 1)[0])
                except (ValueError, IndexError):
                    continue
            return total
        except Exception as e:
            logger.debug("[LLM_GUARD] agent-cost read failed: %s", e)

    # In-mem fallback (and GC).
    bucket = _inmem_agent_costs.get(agent_id) or []
    bucket = [(ts, c) for ts, c in bucket if ts >= cutoff]
    _inmem_agent_costs[agent_id] = bucket
    return sum(c for _, c in bucket)


# ============================================================================
# Public API
# ============================================================================

@dataclass
class CheckResult:
    """What ``check_llm_request`` saw before approving the call."""
    input_tokens: int
    estimated_input_cost_usd: float
    estimated_output_cost_usd: float
    estimated_total_cost_usd: float
    model_context_window: Optional[int]


def _emit_violation_event(
    *,
    guard_name: str,
    detail: str,
    ecosystem_id: Optional[int],
    agent_id: Optional[int],
    conversation_id: Optional[int],
    litellm_model: str,
) -> None:
    """Best-effort emit a MonitoringEventBus event when a guard fires.

    Uses ``QUOTA_EXCEEDED`` since that's the closest existing semantic
    in the platform's monitoring vocabulary — a guard refusal IS a
    pre-flight quota refusal. Failures here NEVER block the guard
    itself from raising; telemetry must not become its own bug source.
    """
    try:
        import asyncio as _asyncio
        from modules.monitoring.event_bus import (
            event_bus as _event_bus,
            MonitoringEvent as _MonitoringEvent,
            MonitoringEventType as _MonitoringEventType,
        )
        evt = _MonitoringEvent(
            event_type=_MonitoringEventType.QUOTA_EXCEEDED,
            ecosystem_id=ecosystem_id or 0,
            agent_id=agent_id,
            data={
                "source": "llm_guardrails",
                "guard": guard_name,
                "detail": detail[:500],
                "model": litellm_model,
                "conversation_id": conversation_id,
            },
        )
        try:
            loop = _asyncio.get_running_loop()
            loop.create_task(_event_bus.publish(evt))
        except RuntimeError:
            # No running loop (sync context). Skip emit; the log line
            # from the caller is the durable signal.
            pass
    except Exception:
        # Telemetry is best-effort; never let it break the guard.
        pass


def check_llm_request(
    *,
    provider: str,
    native_model: str,
    litellm_model: str,
    messages: Any,
    max_output_tokens: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    explicit_override: bool = False,
) -> CheckResult:
    """Run all pre-flight guards.

    Raises a :class:`GuardrailViolation` subclass on failure. Returns a
    :class:`CheckResult` describing what was checked on success — callers
    may use it for logging/metrics.

    Args:
        provider: e.g. ``"openrouter"`` or ``"anthropic"``.
        native_model: model name without provider prefix (e.g. ``"openai/gpt-5-mini"``).
        litellm_model: full litellm-format string (e.g. ``"openrouter/openai/gpt-5-mini"``).
            Used only for log messages; pricing lookup uses ``provider``+``native_model``.
        messages: the messages list as it will be sent to LiteLLM.
        max_output_tokens: caller-provided ``max_tokens`` if any.
        ecosystem_id, agent_id, conversation_id: scope identifiers for
            counter-backed guards. May be None — guards that need them
            silently skip if absent (token+cost-ceiling guards still fire).
        explicit_override: workflow-level escape hatch for legitimate
            large requests (e.g. document distillation). Bypasses guards
            #1 and #2 (size-based) but NEVER bypasses guards #3-5 (cost-based).

    Raises:
        OversizedPromptError: input > HARD_PER_CALL_INPUT_TOKEN_CEILING.
        ContextWindowExceeded: input > 90% of model context window.
        CostCeilingExceeded: estimated cost > PER_CALL_USD_CEILING.
        ConversationCostExceeded: conversation cumulative > ceiling.
        CostRateExceeded: agent rolling-window cost > ceiling.
    """
    # Master kill-switch (intended for break-glass debugging only).
    if not GUARDS_ENABLED:
        return CheckResult(
            input_tokens=0,
            estimated_input_cost_usd=0.0,
            estimated_output_cost_usd=0.0,
            estimated_total_cost_usd=0.0,
            model_context_window=None,
        )

    input_tokens = _count_tokens(provider, native_model, messages)
    meta = _get_model_metadata(provider, native_model)
    ctx_window = meta.get("context_window")
    in_price = float(meta.get("input_price_per_1k") or 0.0)
    out_price = float(meta.get("output_price_per_1k") or 0.0)

    # 1. Hard input-token ceiling (absolute, model-independent).
    if not explicit_override and input_tokens > HARD_PER_CALL_INPUT_TOKEN_CEILING:
        msg = (
            f"Refusing call: input is {input_tokens:,} tokens — exceeds hard "
            f"ceiling {HARD_PER_CALL_INPUT_TOKEN_CEILING:,}. This is almost "
            f"certainly a context-bloat bug. "
            f"model={litellm_model} agent={agent_id} conv={conversation_id}"
        )
        logger.warning("[LLM_GUARD] OversizedPromptError: %s", msg)
        _emit_violation_event(
            guard_name="oversized_prompt",
            detail=msg,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            litellm_model=litellm_model,
        )
        raise OversizedPromptError(msg)

    # 2. Per-model context-window ceiling.
    if ctx_window and not explicit_override:
        ceiling = int(int(ctx_window) * MODEL_CONTEXT_UTILIZATION_LIMIT)
        if input_tokens > ceiling:
            msg = (
                f"Refusing call: input is {input_tokens:,} tokens — exceeds "
                f"{int(MODEL_CONTEXT_UTILIZATION_LIMIT * 100)}% of "
                f"{litellm_model}'s {int(ctx_window):,}-token context window. "
                f"agent={agent_id} conv={conversation_id}"
            )
            logger.warning("[LLM_GUARD] ContextWindowExceeded: %s", msg)
            _emit_violation_event(
                guard_name="context_window",
                detail=msg, ecosystem_id=ecosystem_id, agent_id=agent_id,
                conversation_id=conversation_id, litellm_model=litellm_model,
            )
            raise ContextWindowExceeded(msg)

    # 3. Per-call dollar ceiling (uses price-per-1k from pricing manager).
    out_tokens = max_output_tokens or DEFAULT_OUTPUT_TOKEN_ESTIMATE
    est_in = (input_tokens / 1000.0) * in_price
    est_out = (out_tokens / 1000.0) * out_price
    est_total = est_in + est_out
    if est_total > PER_CALL_USD_CEILING:
        msg = (
            f"per-call ceiling: estimated ${est_total:.2f} "
            f"(= ${est_in:.4f} input + ${est_out:.4f} output) exceeds "
            f"${PER_CALL_USD_CEILING:.2f}. "
            f"({input_tokens:,} input tokens × ${in_price}/1k + "
            f"{out_tokens} output × ${out_price}/1k). "
            f"model={litellm_model} agent={agent_id} conv={conversation_id}"
        )
        logger.warning("[LLM_GUARD] CostCeilingExceeded: %s", msg)
        _emit_violation_event(
            guard_name="per_call_cost",
            detail=msg, ecosystem_id=ecosystem_id, agent_id=agent_id,
            conversation_id=conversation_id, litellm_model=litellm_model,
        )
        if DOLLAR_GUARD_MODE == "enforce":
            raise CostCeilingExceeded(f"Refusing call: {msg}")
        # warn-only mode: violation already logged + emitted; allow the call.

    # 4. Per-conversation cumulative cost.
    if conversation_id is not None:
        cumulative = _get_conversation_cost(conversation_id)
        if cumulative + est_total > PER_CONVERSATION_USD_CEILING:
            msg = (
                f"conversation cumulative ceiling: conversation "
                f"{conversation_id} has accumulated ${cumulative:.2f}; "
                f"this call (est ${est_total:.2f}) would push it over the "
                f"${PER_CONVERSATION_USD_CEILING:.2f} ceiling. agent={agent_id}"
            )
            logger.warning("[LLM_GUARD] ConversationCostExceeded: %s", msg)
            _emit_violation_event(
                guard_name="per_conversation_cost",
                detail=msg, ecosystem_id=ecosystem_id, agent_id=agent_id,
                conversation_id=conversation_id, litellm_model=litellm_model,
            )
            if DOLLAR_GUARD_MODE == "enforce":
                raise ConversationCostExceeded(f"Refusing call: {msg}")
            # warn-only mode: violation already logged + emitted; allow the call.

    # 5. Rolling per-agent cost rate (retry-storm protection).
    if agent_id is not None:
        recent = _get_agent_recent_cost(agent_id)
        if recent + est_total > ROLLING_AGENT_USD_CEILING:
            msg = (
                f"rolling-rate ceiling: agent {agent_id} has spent "
                f"${recent:.2f} in the last {ROLLING_AGENT_WINDOW_S}s; "
                f"this call (est ${est_total:.2f}) would push it over the "
                f"${ROLLING_AGENT_USD_CEILING:.2f} rolling ceiling "
                f"(retry-storm protection). conv={conversation_id}"
            )
            logger.warning("[LLM_GUARD] CostRateExceeded: %s", msg)
            _emit_violation_event(
                guard_name="rolling_agent_rate",
                detail=msg, ecosystem_id=ecosystem_id, agent_id=agent_id,
                conversation_id=conversation_id, litellm_model=litellm_model,
            )
            if DOLLAR_GUARD_MODE == "enforce":
                raise CostRateExceeded(f"Refusing call: {msg}")
            # warn-only mode: violation already logged + emitted; allow the call.

    return CheckResult(
        input_tokens=input_tokens,
        estimated_input_cost_usd=est_in,
        estimated_output_cost_usd=est_out,
        estimated_total_cost_usd=est_total,
        model_context_window=int(ctx_window) if ctx_window else None,
    )


def record_llm_cost(
    *,
    agent_id: Optional[int],
    conversation_id: Optional[int],
    actual_cost_usd: float,
) -> None:
    """Record an LLM call's actual (post-response) cost.

    Increments the per-agent rolling-window counter and the per-conversation
    cumulative counter so guards #4 and #5 see real spend on the next call.
    Safe to call with ``actual_cost_usd <= 0`` (no-op) or with ``None``
    identifiers (the corresponding counter is skipped).
    """
    if not GUARDS_ENABLED:
        return
    try:
        cost = float(actual_cost_usd or 0.0)
    except (TypeError, ValueError):
        return
    if cost <= 0:
        return

    client = _get_redis()
    now = time.time()

    # Per-conversation cumulative.
    if conversation_id is not None:
        if client is not None:
            try:
                key = f"llmguard:conv_cost:{conversation_id}"
                client.incrbyfloat(key, cost)
                client.expire(key, 7 * 24 * 3600)  # 7-day TTL
            except Exception as e:
                logger.debug("[LLM_GUARD] conv-cost incr failed: %s", e)
                _inmem_conv_costs[conversation_id] = (
                    _inmem_conv_costs.get(conversation_id, 0.0) + cost
                )
        else:
            _inmem_conv_costs[conversation_id] = (
                _inmem_conv_costs.get(conversation_id, 0.0) + cost
            )

    # Per-agent rolling window.
    if agent_id is not None:
        if client is not None:
            try:
                key = f"llmguard:agent_cost:{agent_id}"
                # Sorted-set entry: "<cost>:<unique>" with timestamp as score.
                entry = f"{cost}:{uuid.uuid4().hex[:8]}"
                client.zadd(key, {entry: now})
                # Opportunistic GC of expired entries.
                client.zremrangebyscore(key, 0, now - ROLLING_AGENT_WINDOW_S)
                client.expire(key, ROLLING_AGENT_WINDOW_S * 2)
            except Exception as e:
                logger.debug("[LLM_GUARD] agent-cost zadd failed: %s", e)
                _inmem_agent_costs.setdefault(agent_id, []).append((now, cost))
        else:
            bucket = _inmem_agent_costs.setdefault(agent_id, [])
            bucket.append((now, cost))
            # Trim to window.
            cutoff = now - ROLLING_AGENT_WINDOW_S
            _inmem_agent_costs[agent_id] = [
                (ts, c) for ts, c in bucket if ts >= cutoff
            ]


# ============================================================================
# Test seam: reset module state between unit tests.
# ============================================================================

def _reset_state_for_tests() -> None:  # pragma: no cover
    """Wipe in-memory counters and pricing cache. Tests only."""
    global _redis_client, _redis_attempted
    _redis_client = None
    _redis_attempted = False
    _inmem_agent_costs.clear()
    _inmem_conv_costs.clear()
    _pricing_cache.clear()
