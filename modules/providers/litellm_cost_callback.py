"""LiteLLM cost callback — captures every litellm.completion call as a cost row.

Why this exists
---------------
LangChain's ChatLiteLLM (which is what every LangGraph agent ends up using
via `LiteLLMUnifiedProvider.to_langchain_model()`) calls `litellm.completion`
directly. That bypasses `LiteLLMUnifiedProvider`'s in-class instrumentation,
so before this module existed the bulk of platform LLM spend never produced
a `UnifiedCostRecord`. The result was an order-of-magnitude under-recording
visible against OpenRouter's reported usage.

Registering a callback at the LiteLLM module level catches every code path
that flows through litellm — ChatLiteLLM, direct completion calls, future
adapters — with one install point.

Attribution
-----------
LiteLLM callbacks run with no implicit knowledge of *which* agent / message
is making the call. Callers set per-call attribution via `call_context(...)`
(an async-safe ContextVar wrapper) right before invoking the chat model;
the callback reads it. Calls without context still produce a cost row
attributed to the admin ecosystem so the row is never silently dropped.

Idempotency
-----------
Each LiteLLM response carries a `litellm_call_id` (or response `id`) that
uniquely identifies the underlying API call. We use that as the
`UsageRecord.idempotency_key`, so the unified cost service's dedup logic
correctly recognizes retries (same call_id) but treats every distinct LLM
round in a multi-step agent turn as its own row (different call_ids).
"""

from __future__ import annotations

import contextvars
import logging
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, Iterator, Optional, Tuple

logger = logging.getLogger(__name__)

_INSTALL_LOCK = threading.Lock()
_INSTALLED = False

_call_context: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar(
    "litellm_cost_call_context", default=None
)


@contextmanager
def call_context(
    *,
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    message_id: Optional[int] = None,
    workflow_execution_id: Optional[int] = None,
    skill_execution_id: Optional[int] = None,
    initiating_ecosystem_id: Optional[int] = None,
    is_platform_agent_call: bool = False,
    operation: Optional[str] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
    budget_reservation_id: Optional[str] = None,
) -> Iterator[None]:
    """Set per-call attribution for any LiteLLM completion run inside the block.

    Use right before invoking a LangChain chat model (or any other path that
    routes to `litellm.completion`/`litellm.acompletion`):

        with call_context(ecosystem_id=eco.id, agent_id=agent.id, conversation_id=conv.id):
            response = chat_model.invoke(messages)

    Nesting is supported — the outer context is restored on exit.

    Attribution requirement
    -----------------------
    ``UnifiedCostService`` flags a row as "unattributed" when none of
    {agent_id, conversation_id, workflow_execution_id, skill_execution_id,
    message_id, request_metadata.task_id} are set. Ambient background paths
    (RAG reranker, query expansion, ontology extraction, contextual
    embedding, memory distillation, hero-image gen, onboarding probes,
    admin connection-tests, dim probes) don't have agent/conversation
    context but should still be attributable to *what* they are.

    Pass ``operation="rag.reranker"`` / ``operation="memory.extract"`` etc.
    on those paths; the callback writes it into the row's
    ``request_metadata.task_id`` so the attribution-quality check passes
    and operators can pivot cost by operation in reporting.

    Pass ``extra_metadata={...}`` to add arbitrary per-call tags
    (e.g. ``{"batch_id": "abc"}``); merged into ``request_metadata``.
    """
    ctx = {
        "ecosystem_id": ecosystem_id,
        "agent_id": agent_id,
        "conversation_id": conversation_id,
        "message_id": message_id,
        "workflow_execution_id": workflow_execution_id,
        "skill_execution_id": skill_execution_id,
        "initiating_ecosystem_id": initiating_ecosystem_id,
        "is_platform_agent_call": is_platform_agent_call,
        "operation": operation,
        "extra_metadata": extra_metadata or None,
        # Budget reservation_id (Phase 1.4): when set, the cost
        # callback / UnifiedCostService.record_usage settles this
        # reservation with the actual cost instead of plain
        # record_cost. Lets a reservation be held across the LLM call
        # lifecycle so concurrent calls actually serialize on budget.
        # The dict is mutable while the context is active so callers
        # who reserve AFTER entering the context (e.g.,
        # graph_executor's _check_budget_enforcement which runs inside
        # the call_context block) can patch this field in. See
        # docs/architecture/RESOURCE_GOVERNANCE_PLAN.md Phase 1.4.
        "budget_reservation_id": budget_reservation_id,
    }
    token = _call_context.set(ctx)
    try:
        yield
    finally:
        try:
            _call_context.reset(token)
        except ValueError:
            # An async generator wrapped by this block can be finalized in a
            # different Context than the one that entered it — observed live
            # on the chat SSE path: execute_turn wraps its whole turn in
            # call_context, and after a fast no-LLM turn (pull external
            # agent) the server finalizes the generator from its own task,
            # so reset(token) raises "Token was created in a different
            # Context" and the turn surfaces a spurious stream error.
            # Restore the previous value explicitly instead — the same
            # tolerant-reset treatment llm_priority's context already has.
            old = token.old_value
            _call_context.set(None if old is contextvars.Token.MISSING else old)


def get_call_context() -> Dict[str, Any]:
    """Read current attribution context, or {} if none is set."""
    return _call_context.get() or {}


def langchain_chat_via_litellm(provider: str, **lc_kwargs: Any) -> Any:
    """Build a LangChain chat model that routes through LiteLLM.

    This is the canonical way for any provider client to expose a chat
    model. Going through `LiteLLMUnifiedProvider.to_langchain_model()`
    guarantees that:

    - `litellm.completion` is the underlying call, so the global
      success/failure callback fires and writes a UnifiedCostRecord.
    - `ecosystem_id` / `agent_id` are pulled from the active
      `call_context` (falling back to admin) so the cost row is
      attributed to the right tenant.

    Returning a raw `ChatOpenAI` / `ChatAnthropic` / etc. here would
    bypass both — silently losing cost capture for any caller that
    instantiated a direct provider Client outside the factory. That's
    the failure mode this helper exists to prevent.
    """
    # Local imports to avoid a cycle at module import time. The
    # LiteLLM provider transitively imports parts of this module's
    # runtime path during install_cost_callback.
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.providers.litellm_unified import LiteLLMUnifiedProvider

    ctx = get_call_context()
    delegate = LiteLLMUnifiedProvider(
        provider=provider,
        ecosystem_id=int(ctx.get("ecosystem_id") or ADMIN_ECOSYSTEM_ID),
        agent_id=ctx.get("agent_id"),
    )
    return delegate.to_langchain_model(**lc_kwargs)


def _split_provider_model(
    kwargs: Dict[str, Any],
    response_obj: Any,
    hidden_params: Dict[str, Any],
) -> Tuple[str, str]:
    """Pull `provider`, `native_model` from a LiteLLM call/response.

    Source-of-truth priority (most authoritative first):
    1. `_hidden_params.custom_llm_provider` — LiteLLM sets this on every
       response after dispatching the call. Covers every provider LiteLLM
       knows about (openai, anthropic, openrouter, gemini, bedrock, …),
       so it's the only attribution that's correct for direct provider
       calls without the `<provider>/<model>` prefix.
    2. `kwargs.custom_llm_provider` — same field, populated when the
       caller explicitly passed it.
    3. The "<provider>/<model>" prefix on the model string.
    4. "unknown" — preferred over a biased default (e.g. assuming
       "openrouter") because mis-attribution corrupts billing analytics
       silently, while "unknown" is a loud signal that the call needs
       investigation.
    """
    raw_model = (
        kwargs.get("model")
        or getattr(response_obj, "model", None)
        or ""
    )
    if not isinstance(raw_model, str):
        raw_model = str(raw_model)

    # 1 & 2: trust LiteLLM's own attribution first.
    from modules.providers.normalize_decision import canonical_provider_name

    provider = (
        hidden_params.get("custom_llm_provider")
        or kwargs.get("custom_llm_provider")
    )
    if provider:
        # Canonicalize routing variants (e.g. `ollama_chat` → `ollama`)
        # BEFORE the value becomes a storage / lookup key. Without this,
        # cost records ended up with `provider='ollama_chat'` while the
        # ProviderModel pricing catalog stored `provider='ollama'` — every
        # tools-capable ollama call landed as pricing_status='unknown'.
        # Observed live on 2026-05-12: 101 unknown vs 90 priced.
        prov_raw = str(provider).strip().lower()
        prov = canonical_provider_name(prov_raw)
        # Strip the leading prefix ONLY when it matches either the raw or
        # canonical provider — i.e. the model string was written as
        # "<provider>/<native>". For OpenRouter (and similar proxies) the
        # model is conventionally "<sub-vendor>/<sub-model>" (e.g.
        # "deepseek/deepseek-v4-flash") where the entire string IS the
        # catalog key; stripping the leading "deepseek/" segment under
        # custom_llm_provider="openrouter" turns the lookup key into
        # "deepseek-v4-flash" and breaks pricing resolution.
        if "/" in raw_model:
            prefix, _, rest = raw_model.partition("/")
            prefix_lower = prefix.strip().lower()
            if prefix_lower == prov_raw or prefix_lower == prov:
                return prov, rest.strip()
        return prov, raw_model.strip()

    # 3: fall back to the "<provider>/<model>" prefix convention.
    if "/" in raw_model:
        provider, _, native = raw_model.partition("/")
        return canonical_provider_name(provider), native.strip()

    # 4: honest unknown. Don't bias toward any particular provider.
    return "unknown", raw_model.strip()


def _coerce_to_dict(obj: Any) -> Dict[str, Any]:
    """Best-effort dict coercion for LiteLLM's mixed pydantic/dict objects."""
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    for method in ("model_dump", "dict"):
        fn = getattr(obj, method, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                pass
    # Last resort: walk attributes that don't start with _
    out: Dict[str, Any] = {}
    for k in dir(obj):
        if k.startswith("_"):
            continue
        try:
            v = getattr(obj, k)
        except Exception:
            continue
        if callable(v):
            continue
        out[k] = v
    return out


def _modality_for_call(
    kwargs: Dict[str, Any],
    response_obj: Any,
    usage: Dict[str, Any],
) -> str:
    """Distinguish completion calls from embedding calls so the cost row
    lands in the right bucket.

    Discriminators in priority order:

    1. ``kwargs["call_type"]`` — LiteLLM's own canonical tag. Set on
       every call by the Logging machinery to one of "completion",
       "acompletion", "embedding", "aembedding", "image_generation",
       "aimage_generation", … This is the definitive answer; any
       heuristic on shape is a fallback. Note: ``kwargs`` for embedding
       calls ALSO contains a (defaulted) ``messages`` key, so checking
       ``messages`` alone mis-classifies embeddings as chat.
    2. usage has ``completion_tokens`` > 0 → chat (embeddings and image
       generations never have completion tokens).
    3. Model name contains ``embedding`` → embedding (last-resort
       heuristic for paths that don't pass call_type).
    4. Default to ``llm`` so unknown shapes don't get silently lost.

    Returns one of "embedding", "image_gen", or "llm". Image calls must be
    checked before the completion/chat check below — some backends invoke
    ``litellm.aimage_generation`` directly (bypassing the wrapped provider
    class's own instrumentation) to sidestep the paid-call pricing
    guardrail for free local generation, so this callback is the only
    place that ever sees those calls' true modality.
    """
    call_type = kwargs.get("call_type")
    if isinstance(call_type, str):
        ct = call_type.strip().lower()
        if "embedding" in ct:
            return "embedding"
        if "image" in ct:
            return "image_gen"
        if "completion" in ct or ct in ("chat", "achat"):
            return "llm"

    if usage and usage.get("completion_tokens"):
        return "llm"
    raw_model = (
        kwargs.get("model")
        or getattr(response_obj, "model", None)
        or ""
    )
    if isinstance(raw_model, str) and "embedding" in raw_model.lower():
        return "embedding"
    return "llm"


def _unified_modality_constant(modality: str) -> str:
    """Map ``_modality_for_call``'s return value onto a ``UnifiedCostService``
    ``MODALITY_*`` constant. Single source of truth for the three call sites
    below so a new modality only needs to be taught here once.
    """
    from modules.services.unified_cost_service import (
        MODALITY_EMBEDDING,
        MODALITY_IMAGE_GEN,
        MODALITY_LLM,
    )

    if modality == "embedding":
        return MODALITY_EMBEDDING
    if modality == "image_gen":
        return MODALITY_IMAGE_GEN
    return MODALITY_LLM


def _record_success(kwargs: Any, response_obj: Any, start_time: Any, end_time: Any) -> None:
    """litellm.success_callback target. Writes one UnifiedCostRecord per call."""
    try:
        # Imports are local so the module is importable even if other parts
        # of the system aren't fully initialized.
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.database import SessionLocal
        from modules.services.unified_cost_service import UnifiedCostService, UsageRecord

        kwargs = kwargs or {}
        if not isinstance(kwargs, dict):
            kwargs = _coerce_to_dict(kwargs)

        hidden = _coerce_to_dict(getattr(response_obj, "_hidden_params", None))
        provider, native_model = _split_provider_model(kwargs, response_obj, hidden)

        usage = _coerce_to_dict(getattr(response_obj, "usage", None))
        prompt_tokens = usage.get("prompt_tokens") or usage.get("input_tokens")
        completion_tokens = usage.get("completion_tokens") or usage.get("output_tokens")
        total_tokens = usage.get("total_tokens")

        modality = _modality_for_call(kwargs, response_obj, usage)

        prompt_details = _coerce_to_dict(usage.get("prompt_tokens_details"))
        completion_details = _coerce_to_dict(usage.get("completion_tokens_details"))
        cache_read_tokens = prompt_details.get("cached_tokens")
        reasoning_tokens = completion_details.get("reasoning_tokens")

        # Provider-authoritative cost. With OpenRouter usage-accounting enabled
        # (unified_model_resolver adds ``usage: {include: true}``), the ACTUAL
        # billed amount rides the response usage block as ``usage.cost`` (USD) —
        # the number that reconciles with the OpenRouter invoice. Prefer it over
        # litellm's locally-computed ``response_cost`` (an estimate that's absent
        # for models litellm has no pricing for — ~98% of our calls). Providers
        # that don't report a cost leave both None → catalog fallback downstream.
        provider_reported_cost = usage.get("cost")
        if provider_reported_cost is None:
            provider_reported_cost = hidden.get("response_cost")
        litellm_call_id = (
            hidden.get("litellm_call_id")
            or getattr(response_obj, "id", None)
        )

        # OpenRouter's generation id (``gen-…``) rides the response as
        # ``response.id`` on BOTH non-streamed and streamed (aggregated)
        # completions — verified live: a streamed turn's aggregated response
        # still carries the ``gen-`` id even though ``usage.cost`` does not
        # (litellm's stream_chunk_builder drops the non-standard cost field).
        # It's distinct from litellm's internal ``litellm_call_id`` UUID, which
        # we keep as the idempotency key. Capturing it lets the provider-
        # reported cost reconcile fetch the authoritative billed cost from
        # ``GET /api/v1/generation?id=`` for the ~85% of (streamed) calls where
        # ``usage.cost`` never reaches the callback. Only store the OpenRouter
        # ``gen-`` form so the reconcile never queries it for another provider.
        response_id = getattr(response_obj, "id", None)
        generation_id = (
            str(response_id)
            if isinstance(response_id, str) and response_id.startswith("gen-")
            else None
        )

        latency_ms: Optional[float] = None
        try:
            if isinstance(start_time, datetime) and isinstance(end_time, datetime):
                latency_ms = (end_time - start_time).total_seconds() * 1000.0
        except Exception:
            latency_ms = None

        ctx = get_call_context()
        ecosystem_id = ctx.get("ecosystem_id") or ADMIN_ECOSYSTEM_ID

        # Synthetic idempotency key when LiteLLM didn't surface a call id
        # (rare). The combination is unique enough to dedup retries from the
        # exact same call.
        if not litellm_call_id:
            litellm_call_id = (
                f"synthetic|{provider}|{native_model}|"
                f"{int(prompt_tokens or 0)}|{int(completion_tokens or 0)}|"
                f"{(start_time.isoformat() if isinstance(start_time, datetime) else start_time)}"
            )

        # Float-coerce the provider-reported cost. LiteLLM may return it as
        # Decimal or str depending on provider; UsageRecord wants a float.
        provider_reported_cost_f: Optional[float] = None
        if provider_reported_cost is not None:
            try:
                provider_reported_cost_f = float(provider_reported_cost)
            except (TypeError, ValueError):
                provider_reported_cost_f = None

        # Build the row's request_metadata. The callback's own breadcrumbs
        # (litellm_call_id, latency, model identity) always land. On top of
        # that, merge any caller-supplied `operation` and `extra_metadata`
        # so ambient background paths (RAG, memory, dim probes, etc.) get
        # a `task_id` tag that the attribution-quality check accepts as
        # primary attribution.
        operation = ctx.get("operation")
        extra_metadata = ctx.get("extra_metadata") or {}
        request_metadata: Dict[str, Any] = {
            "authoritative_source": "litellm_callback",
            "litellm_call_id": litellm_call_id,
            "latency_ms": latency_ms,
            "litellm_model": kwargs.get("model"),
            "litellm_custom_provider": (
                hidden.get("custom_llm_provider") or kwargs.get("custom_llm_provider")
            ),
        }
        if generation_id:
            # Authoritative-cost backfill key — see reconcile_provider_reported_costs.
            request_metadata["generation_id"] = generation_id
        if operation:
            request_metadata["operation"] = operation
            # `task_id` is the field the attribution predicate accepts as
            # primary attribution when no agent/conversation context is
            # available. Setting it here makes the operation-tag-based
            # attribution path work end-to-end.
            request_metadata.setdefault("task_id", operation)
        if isinstance(extra_metadata, dict) and extra_metadata:
            for k, v in extra_metadata.items():
                # Don't let callers stomp the callback's authoritative
                # breadcrumbs.
                if k not in request_metadata:
                    request_metadata[k] = v

        # Guard-rail: warn loudly when a cost row is about to be written
        # with no primary attribution at all. Without this, future
        # subsystems that forget to set `operation`/`agent_id` regress
        # the attribution-quality integrity check silently (the way RAG
        # reranker, memory distillation, and dim probes did before this
        # change). The warning is throttled by Python's logging facility
        # and never blocks the cost write.
        has_primary_attribution = bool(
            ctx.get("agent_id")
            or ctx.get("conversation_id")
            or ctx.get("workflow_execution_id")
            or ctx.get("skill_execution_id")
            or ctx.get("message_id")
            or operation
            or (isinstance(extra_metadata, dict) and any(
                extra_metadata.get(k) for k in (
                    "task_id", "task_execution_id", "celery_task_id",
                    "content_job_id", "vectorization_job_id",
                )
            ))
        )
        if not has_primary_attribution:
            logger.warning(
                "[LITELLM_COST_CB] Cost row missing primary attribution — "
                "no agent_id/conversation_id/workflow_execution_id/"
                "skill_execution_id/operation. Provider=%s model=%s "
                "ecosystem=%s. Caller should set operation='<task>' or "
                "agent_id in call_context(...).",
                provider, native_model, ecosystem_id,
            )

        record = UsageRecord(
            provider=provider,
            model_name=native_model,
            modality=_unified_modality_constant(modality),
            ecosystem_id=int(ecosystem_id),
            input_tokens=int(prompt_tokens) if prompt_tokens is not None else None,
            output_tokens=int(completion_tokens) if completion_tokens is not None else None,
            total_tokens=int(total_tokens) if total_tokens is not None else None,
            reasoning_tokens=int(reasoning_tokens) if reasoning_tokens is not None else None,
            cache_read_tokens=int(cache_read_tokens) if cache_read_tokens is not None else None,
            agent_id=ctx.get("agent_id"),
            conversation_id=ctx.get("conversation_id"),
            message_id=ctx.get("message_id"),
            workflow_execution_id=ctx.get("workflow_execution_id"),
            skill_execution_id=ctx.get("skill_execution_id"),
            initiating_ecosystem_id=ctx.get("initiating_ecosystem_id"),
            is_platform_agent_call=bool(ctx.get("is_platform_agent_call") or False),
            # Provider-authoritative cost preferred over local catalog
            # multiplication. UnifiedCostService.calculate_cost will use
            # this when present and log catalog drift if the local
            # pricing row diverges by >10%.
            provider_reported_cost_usd=provider_reported_cost_f,
            request_metadata=request_metadata,
            idempotency_key=str(litellm_call_id),
        )

        db = SessionLocal()
        cost_record_id: Optional[int] = None
        try:
            cost_record_id = UnifiedCostService(db).record_usage(record)
            db.commit()
            if cost_record_id is not None:
                # The assistant Message doesn't exist yet (it's saved after the
                # LLM call returns), so this row has conversation_id but no
                # message_id. Advertise the id on the shared call context so the
                # turn can backfill message_id once the message is persisted —
                # makes per-message cost authoritative. Best-effort; ctx is the
                # same mutable dict the executor reads.
                try:
                    ctx.setdefault("emitted_cost_record_ids", []).append(int(cost_record_id))
                except Exception:
                    pass
            _link_provider_attempt_from_callback(
                db=db,
                kwargs=kwargs,
                response_obj=response_obj,
                start_time=start_time,
                end_time=end_time,
                provider=provider,
                native_model=native_model,
                modality=modality,
                ecosystem_id=int(ecosystem_id),
                ctx=ctx,
                litellm_call_id=litellm_call_id,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
                cost_record_id=cost_record_id,
                success=True,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    except Exception:
        # Cost recording must never break a live LLM call.
        logger.exception("[LITELLM_COST_CB] Failed to record cost from LiteLLM success callback")


def _link_provider_attempt_from_callback(
    *,
    db,
    kwargs: Dict[str, Any],
    response_obj: Any,
    start_time: Any,
    end_time: Any,
    provider: str,
    native_model: str,
    modality: str,
    ecosystem_id: int,
    ctx: Dict[str, Any],
    litellm_call_id: Any,
    prompt_tokens: Any,
    completion_tokens: Any,
    total_tokens: Any,
    latency_ms: Optional[float],
    cost_record_id: Optional[int],
    success: bool,
    error: Optional[Exception] = None,
) -> None:
    """Write provider_call_attempts row linked to UCR for LangChain/LiteLLM paths."""
    try:
        from modules.services.unified_cost_service import ProviderAttemptRecord, UnifiedCostService

        operation = ctx.get("operation")
        attempt_modality = _unified_modality_constant(modality)
        attempt_id = UnifiedCostService(db).record_provider_attempt_start(
            ProviderAttemptRecord(
                provider=provider,
                model_name=native_model,
                modality=attempt_modality,
                ecosystem_id=ecosystem_id,
                operation=operation,
                agent_id=ctx.get("agent_id"),
                conversation_id=ctx.get("conversation_id"),
                workflow_execution_id=ctx.get("workflow_execution_id"),
                message_id=ctx.get("message_id"),
                skill_execution_id=ctx.get("skill_execution_id"),
                idempotency_key=str(litellm_call_id) if litellm_call_id else None,
                request_id=str(litellm_call_id) if litellm_call_id else None,
                request_metadata={"source": "litellm_cost_callback"},
            )
        )
        UnifiedCostService(db).record_provider_attempt_finish(
            attempt_id,
            status="succeeded" if success else "failed",
            latency_ms=latency_ms,
            input_tokens=int(prompt_tokens) if prompt_tokens is not None else None,
            output_tokens=int(completion_tokens) if completion_tokens is not None else None,
            total_tokens=int(total_tokens) if total_tokens is not None else None,
            cost_record_id=cost_record_id,
            error=error,
        )
    except Exception:
        logger.debug("[LITELLM_COST_CB] Provider attempt linkage failed", exc_info=True)


def _record_failure(kwargs: Any, response_obj: Any, start_time: Any, end_time: Any) -> None:
    """litellm.failure_callback target.

    Writes a provider_call_attempts row always. When LiteLLM surfaces token
    usage on a failed/partial call, also writes a UnifiedCostRecord so
    billed partial streams are not silently dropped from the ledger.
    """
    try:
        kwargs = kwargs or {}
        if not isinstance(kwargs, dict):
            kwargs = _coerce_to_dict(kwargs)
        hidden = _coerce_to_dict(getattr(response_obj, "_hidden_params", None))
        provider, native_model = _split_provider_model(kwargs, response_obj, hidden)
        ctx = get_call_context()
        from modules.constants import ADMIN_ECOSYSTEM_ID

        ecosystem_id = int(ctx.get("ecosystem_id") or ADMIN_ECOSYSTEM_ID)
        usage = _coerce_to_dict(getattr(response_obj, "usage", None))
        modality = _modality_for_call(kwargs, response_obj, usage)
        prompt_tokens = usage.get("prompt_tokens") or usage.get("input_tokens")
        completion_tokens = usage.get("completion_tokens") or usage.get("output_tokens")
        total_tokens = usage.get("total_tokens")
        litellm_call_id = hidden.get("litellm_call_id") or getattr(response_obj, "id", None)
        latency_ms: Optional[float] = None
        try:
            if isinstance(start_time, datetime) and isinstance(end_time, datetime):
                latency_ms = (end_time - start_time).total_seconds() * 1000.0
        except Exception:
            latency_ms = None

        from modules.database import SessionLocal

        db = SessionLocal()
        cost_record_id: Optional[int] = None
        try:
            has_usage = any(
                int(v or 0) > 0
                for v in (prompt_tokens, completion_tokens, total_tokens)
            )
            if has_usage:
                from modules.services.unified_cost_service import UnifiedCostService, UsageRecord

                if not litellm_call_id:
                    litellm_call_id = (
                        f"synthetic-fail|{provider}|{native_model}|"
                        f"{int(prompt_tokens or 0)}|{int(completion_tokens or 0)}|"
                        f"{(start_time.isoformat() if isinstance(start_time, datetime) else start_time)}"
                    )

                provider_reported_cost = usage.get("cost") or hidden.get("response_cost")
                provider_reported_cost_f: Optional[float] = None
                if provider_reported_cost is not None:
                    try:
                        provider_reported_cost_f = float(provider_reported_cost)
                    except (TypeError, ValueError):
                        provider_reported_cost_f = None

                operation = ctx.get("operation")
                extra_metadata = ctx.get("extra_metadata") or {}
                request_metadata: Dict[str, Any] = {
                    "authoritative_source": "litellm_failure_callback",
                    "litellm_call_id": litellm_call_id,
                    "latency_ms": latency_ms,
                    "failed": True,
                }
                if operation:
                    request_metadata["operation"] = operation
                    request_metadata.setdefault("task_id", operation)
                if isinstance(extra_metadata, dict) and extra_metadata:
                    for k, v in extra_metadata.items():
                        if k not in request_metadata:
                            request_metadata[k] = v

                record = UsageRecord(
                    provider=provider,
                    model_name=native_model,
                    modality=_unified_modality_constant(modality),
                    ecosystem_id=ecosystem_id,
                    input_tokens=int(prompt_tokens) if prompt_tokens is not None else None,
                    output_tokens=int(completion_tokens) if completion_tokens is not None else None,
                    total_tokens=int(total_tokens) if total_tokens is not None else None,
                    agent_id=ctx.get("agent_id"),
                    conversation_id=ctx.get("conversation_id"),
                    message_id=ctx.get("message_id"),
                    workflow_execution_id=ctx.get("workflow_execution_id"),
                    skill_execution_id=ctx.get("skill_execution_id"),
                    provider_reported_cost_usd=provider_reported_cost_f,
                    request_metadata=request_metadata,
                    idempotency_key=f"fail|{litellm_call_id}",
                )
                cost_record_id = UnifiedCostService(db).record_usage(record)

            _link_provider_attempt_from_callback(
                db=db,
                kwargs=kwargs,
                response_obj=response_obj,
                start_time=start_time,
                end_time=end_time,
                provider=provider,
                native_model=native_model,
                modality=modality,
                ecosystem_id=ecosystem_id,
                ctx=ctx,
                litellm_call_id=litellm_call_id,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
                cost_record_id=cost_record_id,
                success=False,
                error=Exception(str(response_obj)),
            )
            db.commit()
        finally:
            db.close()

        logger.warning(
            "[LITELLM_COST_CB] LiteLLM call failed: provider=%s model=%s",
            provider, native_model,
        )
    except Exception:
        logger.exception("[LITELLM_COST_CB] Failure callback errored")


def install_cost_callback() -> bool:
    """Idempotently register the success/failure callbacks with LiteLLM.

    Returns True if newly installed, False if already installed or if
    LiteLLM isn't importable.
    """
    global _INSTALLED
    with _INSTALL_LOCK:
        if _INSTALLED:
            return False
        try:
            import litellm
        except ImportError:
            logger.warning(
                "[LITELLM_COST_CB] LiteLLM not importable; skipping cost callback registration"
            )
            return False

        try:
            # LiteLLM (1.81+) iterates DIFFERENT internal lists for sync
            # vs async dispatch:
            #
            #   sync   litellm.completion  / embedding   →  litellm.success_callback
            #   sync   litellm.completion  / embedding   →  litellm.failure_callback
            #   async  litellm.acompletion / aembedding  →  litellm._async_success_callback
            #   async  litellm.acompletion / aembedding  →  litellm._async_failure_callback
            #
            # The async ones are leading-underscore — LiteLLM's
            # `Logging.async_success_handler` reads `litellm._async_success_callback`
            # via `get_combined_callback_list(global_callbacks=...)`.
            # Setting the public `async_success_callback` attribute (no
            # underscore) is a silent no-op: the attribute exists on the
            # module but nothing reads it. Without registering on the
            # underscore-prefixed names, async chat (ChatLiteLLM.ainvoke
            # → litellm.acompletion) generates zero cost rows.
            installed_on: list[str] = []
            for attr_name, target_func in (
                ("success_callback", _record_success),
                ("_async_success_callback", _record_success),
                ("failure_callback", _record_failure),
                ("_async_failure_callback", _record_failure),
            ):
                cb_list = list(getattr(litellm, attr_name, None) or [])
                if target_func not in cb_list:
                    cb_list.append(target_func)
                setattr(litellm, attr_name, cb_list)
                installed_on.append(attr_name)
            _INSTALLED = True
            logger.info(
                "[LITELLM_COST_CB] Installed cost callbacks on: %s",
                ", ".join(installed_on),
            )
            return True
        except Exception:
            logger.exception("[LITELLM_COST_CB] Failed to install cost callbacks")
            return False


def is_installed() -> bool:
    return _INSTALLED


def _uninstall_for_tests() -> None:
    """Test seam — remove our callbacks so subsequent install() reinstalls."""
    global _INSTALLED
    try:
        import litellm
        for attr in (
            "success_callback",
            "_async_success_callback",
            "failure_callback",
            "_async_failure_callback",
        ):
            cur = list(getattr(litellm, attr, None) or [])
            cur = [c for c in cur if c not in (_record_success, _record_failure)]
            setattr(litellm, attr, cur)
    except Exception:
        pass
    _INSTALLED = False
