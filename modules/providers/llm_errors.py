"""
LLM error types for provider-agnostic handling.

Goals:
- Provide a stable, code-queryable error surface for upstream callers (LangGraph, APIs, tasks)
- Avoid hardcoding provider-specific logic in higher layers
- Preserve actionable metadata (retry_after, provider, model) when available
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class LLMError(Exception):
    """
    Base LLM exception with structured metadata.
    """

    message: str
    provider: Optional[str] = None
    model: Optional[str] = None

    def __str__(self) -> str:
        return self.message


@dataclass
class LLMRateLimitedError(LLMError):
    """
    Rate limit / quota exhaustion error.

    retry_after_s:
      Suggested wait time before retrying (best-effort, may be None).
    """

    retry_after_s: Optional[float] = None


@dataclass
class LLMAuthenticationError(LLMError):
    """
    Authentication/authorization failure (do not retry automatically).
    """


@dataclass
class LLMTransientError(LLMError):
    """
    Retryable transient failures (timeouts, network errors, temporary 5xx).
    """

    retry_after_s: Optional[float] = None


@dataclass
class LLMBudgetError(LLMError):
    """
    Provider-side credit or billing exhaustion.

    This differs from platform quota exhaustion:
    - LLMBudgetError: external provider account needs credits/billing action
    - QuotaExhaustedError: internal LaborForge quota/policy enforcement
    """

    retry_after_s: Optional[float] = None


def is_transient_llm_error(exc: BaseException) -> bool:
    """Return True iff this exception is a *transient* LLM-side failure.

    Transient errors are network/timeout/temporary-server-error conditions
    that should trigger a retry — they are NOT signs of a fundamentally
    broken request. Callers that classify "LLM call failed" should use this
    to decide between:

      - Re-raising for an outer retry layer (transient: True)
      - Treating as fatal content-generation failure (transient: False)

    Without this distinction, every transient network blip (e.g. ollama
    restart, brief 5xx from a cloud provider) gets classified as
    "LLM cannot generate" and aborts whatever workflow is running. This
    was the bug behind 43 onboarding_aborted_no_output events observed
    during one ollama restart on 2026-05-12.

    Matching strategy
    -----------------
    1. **Platform-defined transient types** — `LLMTransientError`,
       `LLMRateLimitedError`. The provider layer (`litellm_unified.py`,
       `openrouter.py`) already classifies common cases and wraps them.
    2. **Standard-library transients** — `ConnectionError`, `TimeoutError`,
       and network-shaped `OSError`s. These show up when something bypasses
       the provider's classifier (e.g. a raw httpx call deep in litellm).
    3. **String-match fallback** — for third-party exceptions whose types
       we don't import here (`litellm.APIConnectionError`, `litellm.Timeout`,
       `httpx.ConnectError`, etc.). Matching by fully-qualified class name
       avoids hard-importing the entire litellm/httpx surface.
    4. **`__cause__` / `__context__` chain** — re-raised errors often wrap
       the original transient as `from e`; we walk the cause chain so a
       wrapper exception with a transient cause still returns True.

    Returns False for known-fatal cases (authentication, content policy,
    budget exhausted, malformed request) and for everything we don't
    recognize — fail-closed to "treat as fatal" preserves the prior
    behavior for the truly-broken paths while letting the obvious
    transients retry.
    """
    from modules.providers.credit_exhaustion_signals import (
        error_message_indicates_provider_credit_exhaustion,
    )

    # Walk the exception chain so wrapped causes are checked too.
    seen = set()
    current: Optional[BaseException] = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))

        # 0. Known-fatal: provider-side budget exhaustion is never transient.
        # Checked FIRST because the provider layer raises LLMBudgetError
        # *from* litellm.APIError / httpx errors whose class names match the
        # transient patterns below — without this, the cause-chain walk
        # reclassifies an exhausted account as retryable, and a 402 message
        # carried by a connection-shaped exception type would slip through
        # the isinstance checks. Retrying a 402 is a guaranteed failure that
        # only delays the caller's degraded path.
        if isinstance(current, LLMBudgetError):
            return False
        if error_message_indicates_provider_credit_exhaustion(str(current)):
            return False

        # 1. Platform-defined transient types.
        if isinstance(current, (LLMTransientError, LLMRateLimitedError)):
            return True

        # 2. Standard-library transients.
        if isinstance(current, (ConnectionError, TimeoutError)):
            return True
        # OSError covers BrokenPipeError, ConnectionResetError, etc.
        # Don't blanket-treat all OSErrors as transient (FileNotFoundError
        # is an OSError but not retryable) — only the network-shaped ones.
        if isinstance(current, OSError):
            errno = getattr(current, "errno", None)
            # ECONNREFUSED=111, ECONNRESET=104, ETIMEDOUT=110, EHOSTUNREACH=113
            # on Linux. Windows WSAE* variants land in the string-match
            # fallback below.
            if errno in (104, 110, 111, 113):
                return True

        # 3. String-match fallback for third-party exceptions we don't import.
        # Use the fully-qualified class name so we don't false-positive on
        # internal types that happen to share a short name.
        fq_name = f"{type(current).__module__}.{type(current).__name__}"
        if _is_transient_by_name(fq_name):
            return True

        # 4. Walk the cause chain (raised-from) and the context chain
        # (implicit during another except).
        next_ = getattr(current, "__cause__", None) or getattr(current, "__context__", None)
        if next_ is current:
            break
        current = next_

    return False


# Class-name patterns we treat as transient when matched against
# `type(exc).__module__ + "." + type(exc).__name__`. Suffix match so
# `litellm.exceptions.APIConnectionError` and `litellm.APIConnectionError`
# both catch.
_TRANSIENT_NAME_PATTERNS = (
    "litellm.APIConnectionError",
    "litellm.Timeout",
    "litellm.exceptions.APIConnectionError",
    "litellm.exceptions.Timeout",
    "litellm.exceptions.ServiceUnavailableError",
    "litellm.exceptions.InternalServerError",
    "litellm.exceptions.APIError",
    "litellm.llms.ollama_chat.OllamaError",  # ollama-specific wrapper
    "httpx.ConnectError",
    "httpx.ConnectTimeout",
    "httpx.ReadTimeout",
    "httpx.PoolTimeout",
    "httpx.RemoteProtocolError",
    "httpx.NetworkError",
    "aiohttp.ClientConnectionError",
    "aiohttp.ServerDisconnectedError",
    "aiohttp.ServerTimeoutError",
    "anyio.EndOfStream",  # observed during ollama restart mid-stream
    "ollama._types.ResponseError",
)


def _is_transient_by_name(fq_name: str) -> bool:
    return any(
        fq_name.endswith(p) or fq_name == p
        for p in _TRANSIENT_NAME_PATTERNS
    )


@dataclass
class QuotaExhaustedError(Exception):
    """
    Raised when an agent's quota (action points, rate limits) is exhausted.

    This is distinct from LLM rate limits (provider-side) - this is internal
    platform quota enforcement.

    Attributes:
        agent_id: ID of the agent that exceeded quota
        reason: Human-readable reason for quota exhaustion
        retry_after_s: Optional seconds until quota resets
        quota_type: Type of quota exceeded (action_points, rate_limit, budget)
    """

    agent_id: int
    reason: str
    retry_after_s: Optional[float] = None
    quota_type: str = "action_points"

    def __str__(self) -> str:
        return f"Quota exhausted for agent {self.agent_id}: {self.reason}"

    def to_user_message(self) -> str:
        """Return a user-friendly message."""
        if self.quota_type == "action_points":
            return "This agent has reached its action limit. Please try again later."
        elif self.quota_type == "rate_limit":
            if self.retry_after_s:
                return f"Rate limit reached. Please wait {int(self.retry_after_s)} seconds."
            return "Rate limit reached. Please try again shortly."
        elif self.quota_type == "budget":
            return "This agent has reached its budget limit for this period."
        return "This agent is temporarily unavailable due to resource limits."
















