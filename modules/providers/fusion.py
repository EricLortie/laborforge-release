"""OpenRouter Fusion — multi-model deliberation.

Fusion is OpenRouter's multi-model deliberation engine: a *panel* of models
answers a prompt in parallel (with web search/fetch), a *judge* model compares
them and returns structured analysis (consensus / contradictions / coverage
gaps / unique insights / blind spots), and a final answer is synthesized from
that. OpenRouter exposes it three ways — a Router (`openrouter/fusion` alias),
a request Plugin, and a Server Tool.

**Phase 1 (this module) exposes only the Router**, as an OPT-IN catalog model.
It is registered so an agent *can* be pointed at it; nothing uses it unless an
operator explicitly selects it for an agent. No other provider, model, or agent
is affected, and ambient/background tiers can never resolve to it (it carries a
distinct ``deliberation`` capability/tag, not ``text_generation``).

Phase 2 will add the per-agent Server-Tool path (``{"type": "openrouter:fusion"}``
injected into ``tools`` for OpenRouter agents that hold the grant), mirroring
``LiteLLMUnifiedProvider._apply_reasoning_metadata_request_defaults``.

This module is the single source of truth for the canonical identifiers so the
curated catalog YAML, the seeder, the tests, and the future Phase-2 injector all
agree on one string. See ``docs/architecture/OPENROUTER_FUSION.md``.
"""

from __future__ import annotations

from typing import Any, Optional

#: OpenRouter's router alias. Sent to OpenRouter as model ``openrouter/fusion``;
#: through LiteLLM the provider-prefixed form is ``openrouter/openrouter/fusion``.
FUSION_ROUTER_MODEL = "openrouter/fusion"

#: Provider that owns Fusion. Fusion is OpenRouter-only by construction.
FUSION_PROVIDER = "openrouter"

#: Tag stamped on the ``ProviderModel`` catalog row (mirrors the ``embedding``
#: tag convention) so deliberation models are queryable and are never treated as
#: a generic text/background default.
FUSION_DELIBERATION_TAG = "deliberation"

#: Why we do NOT statically price Fusion: it runs N panel calls + 1 judge on top
#: of the request (~4–5× a single completion at the default panel, scaling with
#: panel size + web search). OpenRouter returns the true per-call usage cost,
#: which ``UnifiedCostService`` records as ``provider_reported`` — a static
#: catalog number would be wrong, so none is invented.
FUSION_COST_NOTE = (
    "multi-completion (~4-5x a single completion: N panel + 1 judge); billed "
    "from OpenRouter provider-reported usage, not static catalog pricing"
)


def is_fusion_model(provider: Optional[str], model_name: Optional[str]) -> bool:
    """Return True iff ``(provider, model_name)`` is the OpenRouter Fusion router.

    Tolerant of the forms the model string takes across the stack: the catalog
    value ``openrouter/fusion``, the LiteLLM double-prefixed
    ``openrouter/openrouter/fusion``, and a bare ``fusion`` under the
    ``openrouter`` provider.
    """
    if (provider or "").strip().lower() != FUSION_PROVIDER:
        return False
    name = (model_name or "").strip().lower()
    return name in {
        FUSION_ROUTER_MODEL,
        "openrouter/openrouter/fusion",
        "fusion",
    }


# --------------------------------------------------------------------------- #
# Phase 2 — per-agent server tool
#
# Instead of making an agent's WHOLE model the fusion router (Phase 1, always
# deliberates), Phase 2 keeps the agent's normal model and exposes Fusion as a
# server-side TOOL the model may call when a turn genuinely warrants multi-model
# deliberation — cost-aware, opt-in per agent.
# --------------------------------------------------------------------------- #

#: The tool entry OpenRouter expects in the request ``tools`` array. It is a
#: non-function "server tool" (executed inside OpenRouter), so it cannot go
#: through LangChain ``bind_tools`` (which only marshals function tools).
FUSION_SERVER_TOOL_TYPE = "openrouter:fusion"

#: Per-agent grant. Lives migration-free in ``agent.capabilities`` (a JSONB
#: list): add one of these tokens to opt an agent in. The canonical value
#: equals ``Capability.DELIBERATION.value``; friendly aliases are accepted so
#: operators don't have to remember the verbose form.
FUSION_AGENT_CAPABILITY = "multi_model_deliberation"  # == Capability.DELIBERATION.value
_FUSION_GRANT_TOKENS = frozenset(
    {FUSION_AGENT_CAPABILITY, "fusion", FUSION_SERVER_TOOL_TYPE}
)


def fusion_server_tool() -> dict:
    """The OpenRouter Fusion server-tool entry for the request ``tools`` array.

    With no ``parameters``, OpenRouter uses its default Quality panel + judge.
    """
    return {"type": FUSION_SERVER_TOOL_TYPE}


def agent_has_fusion_grant(agent: object) -> bool:
    """True if ``agent`` opted in to Fusion via its ``capabilities`` list.

    Migration-free: ``agent.capabilities`` is a JSONB list of tokens; add one of
    ``_FUSION_GRANT_TOKENS`` to grant it. Tolerant of case/whitespace and a few
    aliases; anything else (None, non-list, unrelated tokens) is not a grant.
    """
    caps = getattr(agent, "capabilities", None)
    if not isinstance(caps, (list, tuple, set)):
        return False
    return any(
        isinstance(c, str) and c.strip().lower() in _FUSION_GRANT_TOKENS for c in caps
    )


def maybe_attach_fusion_tool(runnable: Any, *, provider: Optional[str], agent: object) -> Any:
    """Append the Fusion server-tool to a bound LangChain runnable's ``tools``,
    for OpenRouter agents holding the grant. Returns ``runnable`` unchanged for
    any other provider or a non-granted agent.

    Graph chat runs through ``ChatLiteLLM`` (see
    ``LiteLLMUnifiedProvider.to_langchain_model``), so by the time tools are
    bound they live in the runnable's ``.kwargs['tools']``. We read that list,
    append the raw server-tool dict (which ``bind_tools`` cannot carry), and
    re-``.bind`` the full list. Works whether the runnable already has tools
    (append), only a ``response_format`` (add ``tools``), or nothing (the
    server tool becomes the sole tool).

    FAIL-SAFE: any error returns the ORIGINAL runnable, so a normal chat turn
    can never break because of Fusion. The wire-level delivery (ChatLiteLLM →
    litellm → OpenRouter forwarding a non-function tool entry) is confirmed in
    the full-stack test, not here.
    """
    try:
        if (provider or "").strip().lower() != FUSION_PROVIDER:
            return runnable
        if not agent_has_fusion_grant(agent):
            return runnable

        existing: list = []
        kwargs = getattr(runnable, "kwargs", None)
        if isinstance(kwargs, dict):
            existing = list(kwargs.get("tools") or [])

        # Idempotent — never double-add.
        if any(
            isinstance(t, dict) and t.get("type") == FUSION_SERVER_TOOL_TYPE
            for t in existing
        ):
            return runnable

        bind = getattr(runnable, "bind", None)
        if not callable(bind):
            return runnable

        return bind(tools=[*existing, fusion_server_tool()])
    except Exception:  # pragma: no cover - defensive; Fusion must never break chat
        import logging

        logging.getLogger(__name__).warning(
            "OpenRouter Fusion tool injection skipped (non-fatal)", exc_info=True
        )
        return runnable
