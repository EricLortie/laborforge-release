"""
Detect *true* provider credit / payment-required signals in error text.

Avoid false positives that previously tripped the OpenRouter "credits exhausted"
circuit and sitewide notices:

- Substring "402" matches inside model IDs like ``claude-3-opus-20240229`` (contains 402).
- Bare substring "billing" matches unrelated prose ("reauthorization", docs, etc.).

Call sites should use :func:`error_message_indicates_provider_credit_exhaustion` instead of
ad-hoc ``"402" in msg`` or ``"billing" in msg`` checks.
"""

from __future__ import annotations

import re
from typing import Final, Optional

# Strong phrases that indicate the provider account needs payment / credits.
# NOTE: Do not add bare "credit balance" — it appears in help/docs copy and
# mixed-status responses and has false-positived into LLMBudgetError + circuit trips
# while the OpenRouter account still had credits. Use _credit_balance_exhausted()
# for balance-specific cases.
_PRIMARY_SIGNALS: Final[tuple[str, ...]] = (
    "insufficient credits",
    "not enough credits",
    "does not have enough credits",
    "out of credits",
    "payment required",
    # OpenRouter: "Add more using https://openrouter.ai/settings/credits"
    "add more using",
)


def _credit_balance_exhausted(message_lower: str) -> bool:
    """
    True when the message indicates balance is actually gone / unusable, not merely
    that the word 'credit' or 'balance' appears (e.g. in a URL or help text).
    """
    # Zero or empty balance (common in provider JSON bodies)
    if re.search(
        r"credit balance\s*(?:is|:|=)?\s*\$?\s*0+(?:\.0{1,2})?\b",
        message_lower,
    ):
        return True
    if re.search(r"balance(?:\s+is)?\s+\$?\s*0+(?:\.0{1,2})?\s*(?:usd|credits?)?", message_lower):
        return True
    # Explicit exhaustion near "credit balance"
    if "credit balance" in message_lower and re.search(
        r"(insufficient|depleted|exhausted|too low|negative|no credits|empty)",
        message_lower,
    ):
        return True
    return False

# "billing" only when clearly about payment (not a random substring).
_BILLING_PHRASES: Final[tuple[str, ...]] = (
    "billing error",
    "billing issue",
    "billing problem",
    "billing required",
)


def error_message_indicates_provider_credit_exhaustion(message: str) -> bool:
    """
    Return True if the message strongly suggests provider-side credit/payment exhaustion.

    Uses phrase checks plus **word-boundary** HTTP 402 detection so model slugs containing
    ``402`` (e.g. date suffixes) do not match.
    """
    if not message:
        return False
    m = message.lower()
    if any(s in m for s in _PRIMARY_SIGNALS):
        return True
    if _credit_balance_exhausted(m):
        return True
    if any(s in m for s in _BILLING_PHRASES):
        return True
    # Standalone HTTP 402 — not a digit sequence inside a longer number / model id.
    if re.search(r"\b402\b", m):
        return True
    return False


# OpenRouter (and similar) error pattern when the account has SOME balance
# left but not enough for the requested max_tokens:
#
#   "This request requires more credits, or fewer max_tokens. You requested
#    up to 4096 tokens, but can only afford 1580. To increase, visit ..."
#
# Observed live during the $10 OpenRouter reset: of 67 failed openrouter
# calls in 24h, 35 were this shape. Every agent request asked for
# max_tokens=4096 against a budget that fell below that, so every call
# pre-flight-rejected even though there was real spending headroom left.
#
# Parsing the "can only afford N tokens" hint lets the LLM wrapper retry
# once with ``max_tokens=N`` (minus a small safety margin) instead of
# bouncing straight to LLMBudgetError and tripping the circuit breaker.
_AFFORD_PATTERNS: Final[tuple[re.Pattern, ...]] = (
    # OpenRouter's exact phrasing
    re.compile(r"can\s+only\s+afford\s+(\d+)\s*(?:tokens?)?", re.IGNORECASE),
    # Alternates we've seen variants of
    re.compile(r"(?:max[_\s-]?tokens?|reduce)\s+(?:to|down\s+to)\s+(\d+)", re.IGNORECASE),
    re.compile(r"budget\s+allows?\s+(?:up\s+to\s+)?(\d+)\s*(?:tokens?)?", re.IGNORECASE),
)


def parse_affordable_max_tokens(message: str) -> Optional[int]:
    """Extract the affordable max_tokens hint from a provider's budget error.

    Returns the int when the provider clearly tells us the cap, or None
    when the message doesn't carry a parseable hint.

    Recognised shapes (case-insensitive):

      - ``can only afford 1580``  / ``can only afford 1580 tokens``
      - ``reduce max_tokens to 1024``
      - ``budget allows up to 2048 tokens``

    The returned value is the RAW provider-reported number. Callers
    should still apply a safety margin (e.g. 90% of the hint) before
    retrying, because the next call's prompt may have changed length
    between the rejected and retried request.
    """
    if not message:
        return None
    for pattern in _AFFORD_PATTERNS:
        m = pattern.search(message)
        if m:
            try:
                value = int(m.group(1))
            except (TypeError, ValueError):
                continue
            if value > 0:
                return value
    return None


# Safety margin applied to the provider-reported affordable hint before
# retrying. The next call's prompt may have changed length between the
# rejected and retried call, so we leave ~10% headroom.
_BUDGET_CLAMP_SAFETY_FRACTION: Final[float] = 0.9
# Minimum sensible clamp — below this, the retry isn't worth burning a
# request budget on (the response would be too short to matter for an
# agent turn) and the call is more likely to keep failing.
_BUDGET_CLAMP_MIN_TOKENS: Final[int] = 200


def compute_budget_clamp(
    error_message: str,
    *,
    current_max_tokens: Optional[int],
) -> Optional[int]:
    """Return the max_tokens to retry with, or None if no retry is warranted.

    Centralizes the "should we retry with smaller max_tokens, and if so
    what value?" decision used by both the sync ``chat()`` / async
    ``acompletion()`` paths in :mod:`modules.providers.litellm_unified`
    and the LangChain chat wrapper in :mod:`modules.conversations.graph_factory`.

    The presence of a parseable affordable-tokens hint is itself the
    signal that this is a clamp-eligible budget error — we don't gate
    on :func:`error_message_indicates_provider_credit_exhaustion`
    because OpenRouter's full "requires more credits, or fewer
    max_tokens" message doesn't include any of the strong primary
    signals (e.g. "insufficient credits") in the truncated forms some
    paths see. The hint parser is intentionally narrow: it only fires
    on real provider phrasing, so a stray "can only afford 1580" in
    an unrelated error couldn't accidentally trigger a retry that
    bypasses other failure handling.

    Guards (return None when ANY fails):

      1. The message must carry a parseable affordable-tokens hint.
      2. The clamped value must be ``>= _BUDGET_CLAMP_MIN_TOKENS``.
      3. The clamped value must be strictly less than the currently
         requested ``max_tokens`` (no point retrying with a LARGER cap).
         A ``None`` ``current_max_tokens`` means "no cap known" — we
         can't tell whether the clamp is meaningful, so we don't retry.

    Args:
        error_message: The exception message captured from the provider.
        current_max_tokens: The ``max_tokens`` the call was originally
            made with. Pass ``None`` when the caller can't determine it.

    Returns:
        The integer ``max_tokens`` to retry with, or ``None`` when no
        retry is warranted.
    """
    affordable = parse_affordable_max_tokens(error_message)
    if not affordable:
        return None
    clamped = int(affordable * _BUDGET_CLAMP_SAFETY_FRACTION)
    if clamped < _BUDGET_CLAMP_MIN_TOKENS:
        return None
    if current_max_tokens is None:
        # No cap to compare against — without a known requested ceiling
        # we can't tell whether the clamp is meaningful (LiteLLM may
        # have routed the call with no max_tokens and a smaller ceiling
        # wouldn't change anything).
        return None
    if clamped >= current_max_tokens:
        return None
    return clamped
