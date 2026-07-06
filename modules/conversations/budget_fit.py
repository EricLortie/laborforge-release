"""
budget_fit — a standalone, chat-free helper to fit ad-hoc LLM prompts to a
model's context window.

Most LLM calls in the platform are NOT the agent chat turn: they are
evaluations, summarizers, classifiers, rerankers, extractors. These build a
small fixed template plus ONE large *variable* blob — a conversation history,
an ecosystem settings dump, a candidate-memory list, retrieved doc chunks — and
have historically sent it with **no window-fitting at all**. On a small local
window (e.g. qwen3:8b @ 16,384) that overflows, the guardrail
(``llm_guardrails.MODEL_CONTEXT_UTILIZATION_LIMIT``) refuses the call, and the
caller silently falls back to a non-LLM heuristic. The capability degrades
invisibly. See docs/architecture/PROMPT_BUDGET_UNIFICATION.md.

``fit_to_budget()`` is the shared primitive for those paths. It reuses
``PromptBudgetManager``'s context-window resolution + ``TokenCounter`` to
truncate the variable blob so

    fixed_overhead + variable + output_reserve  <=  the resolved window

while staying under the guardrail's utilization ceiling. It does NOT touch the
chat-turn assembly path (``UnifiedPromptBuilder``) — it is purely additive.

Design choices:
- **Fail-open.** If the window can't be resolved (DB hiccup, unknown model),
  return the text untouched (``fit=True, truncated=False, reason=
  "budget_unavailable"``) — never worse than today's no-fitting behaviour.
- **Capability signal, not silent empty.** When even the fixed overhead exceeds
  the window (``available <= 0``), return ``fit=False`` with a machine-readable
  ``reason`` so the caller can degrade *deliberately* (route to a bigger-window
  model, shrink the template) instead of sending an impossible prompt.
- **Observable.** A truncation is logged; the result flags ``truncated=True``
  so silent skips become visible.
- **No invented numbers.** ``output_reserve`` and the window come from the same
  cascading-config + resolution chain the chat path uses.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Mirror the guardrail's input utilization ceiling so the fitter targets just
# under what llm_guardrails would refuse. Same env knob, same default (0.90).
_GUARD_UTIL = float(os.getenv("LLM_GUARD_CONTEXT_UTIL", "0.90"))

# A few tokens of slack for the join/formatting between the fixed overhead and
# the variable blob, and for token-count estimation error on non-tiktoken
# providers (ollama uses a char/4 estimate).
_FORMAT_BUFFER_TOKENS = 64


@dataclass
class FitResult:
    """Outcome of fitting a variable text blob to a model's context window."""

    text: str                  # the (possibly truncated) variable text to use
    fit: bool                  # False only when even the fixed overhead won't fit
    truncated: bool            # True if the variable text was shortened
    available_tokens: int      # tokens that were available for the variable text
    original_tokens: int       # tokens in the variable text before fitting
    final_tokens: int          # tokens in the returned text
    context_window: int        # resolved model context window
    reason: Optional[str] = None  # "window_too_small" | "budget_unavailable" | None


def fit_to_budget(
    variable_text: str,
    *,
    model: str,
    provider: str,
    fixed_overhead_text: str = "",
    fixed_overhead_tokens: int = 0,
    output_reserve: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
    db: Optional["Session"] = None,
    operation: str = "ad_hoc_llm",
) -> FitResult:
    """Truncate ``variable_text`` so the assembled prompt fits the model window.

    Args:
        variable_text: the large, variable content to fit (history, settings
            dump, candidate list, doc chunks, …).
        model / provider: used to resolve the real context window (ollama →
            ``get_ollama_num_ctx``; cloud → admin-curated ``ProviderModel`` etc.)
        fixed_overhead_text: the static template/instructions that will wrap the
            variable text. Counted toward the budget. (Pass the text OR a
            precomputed token count via ``fixed_overhead_tokens``.)
        fixed_overhead_tokens: precomputed overhead token count, added to any
            counted ``fixed_overhead_text``.
        output_reserve: tokens to reserve for the model's response. Defaults to
            the same ``completion_reserve_tokens`` the chat path uses.
        ecosystem_id / db: for window resolution + cascading-config tunables.
        operation: label for logs (e.g. "ecosystem_eval", "memory_extract").

    Returns:
        FitResult — check ``.fit``; use ``.text`` (which equals the input when no
        truncation was needed). ``.truncated`` tells you whether content was cut.
    """
    # Resolve window + counter via the same machinery the chat path uses.
    # Fail-open: any resolution error → return the text untouched.
    try:
        from modules.conversations.prompt_budget import PromptBudgetManager

        mgr = PromptBudgetManager(
            provider=provider,
            model=model,
            ecosystem_id=ecosystem_id,
            db=db,
        )
        counter = mgr.token_counter
        window = int(mgr.context_window or 0)
        reserve = (
            int(output_reserve)
            if output_reserve is not None
            else int(mgr._runtime_tuning["completion_reserve_tokens"])
        )
    except Exception as exc:  # noqa: BLE001 — never make things worse than no-fit
        logger.warning(
            "fit_to_budget[%s]: could not resolve budget (%s); passing text "
            "through unfitted (no regression vs. prior behaviour).",
            operation, exc,
        )
        return FitResult(
            text=variable_text, fit=True, truncated=False,
            available_tokens=-1, original_tokens=-1, final_tokens=-1,
            context_window=-1, reason="budget_unavailable",
        )

    overhead = int(fixed_overhead_tokens)
    if fixed_overhead_text:
        overhead += counter.count_tokens(fixed_overhead_text)

    # Stay under BOTH the guardrail's input ceiling (0.90·window) AND leave
    # room for the model's output (window − reserve). Whichever is tighter.
    input_ceiling = min(int(window * _GUARD_UTIL), window - reserve)
    available = input_ceiling - overhead - _FORMAT_BUFFER_TOKENS

    original_tokens = counter.count_tokens(variable_text)

    if available <= 0:
        # The fixed template alone exceeds the window — a capability signal, not
        # a truncation. The caller should degrade deliberately.
        logger.warning(
            "fit_to_budget[%s]: fixed overhead (%d tok) + reserve (%d) leaves "
            "no room in a %d-tok window for model %s/%s. Returning fit=False.",
            operation, overhead, reserve, window, provider, model,
        )
        return FitResult(
            text="", fit=False, truncated=False,
            available_tokens=available, original_tokens=original_tokens,
            final_tokens=0, context_window=window, reason="window_too_small",
        )

    if original_tokens <= available:
        return FitResult(
            text=variable_text, fit=True, truncated=False,
            available_tokens=available, original_tokens=original_tokens,
            final_tokens=original_tokens, context_window=window,
        )

    fitted = counter.truncate_to_token_limit(variable_text, available)
    final_tokens = counter.count_tokens(fitted)
    logger.info(
        "fit_to_budget[%s]: truncated variable content %d -> %d tok to fit "
        "%d-tok window (overhead=%d, reserve=%d) for %s/%s.",
        operation, original_tokens, final_tokens, window, overhead, reserve,
        provider, model,
    )
    return FitResult(
        text=fitted, fit=True, truncated=True,
        available_tokens=available, original_tokens=original_tokens,
        final_tokens=final_tokens, context_window=window,
    )
