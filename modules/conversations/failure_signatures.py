"""Failure-text signature detection at the conversation-message persistence boundary.

Background
----------
There are two ways a provider/LLM failure can reach the message-write path in
graph_executor:

1. **Explicit catch** — `AllProvidersFailedError` is raised, the executor calls
   `_format_streaming_error`, which returns a formatted text body, and the
   caller persists it as an error message. This path is already filtered for
   internal conversation types (journal, agent-task, agent-agent) by
   `actor_envelope.should_persist_error_messages`.

2. **Pass-through** — the wrapped LiteLLM client converts an exhausted-retries
   condition into a fake `chat.completion` whose `content` is the formatted
   error string. LangGraph's react agent treats it as the model's response
   and yields it through `astream_events`. The graph executor synthesizes
   `final_ai_message` from those chunks (graph_executor.py:5917), then
   persists it as a normal `assistant` Message — bypassing the explicit-catch
   filter entirely.

This module provides a *content-level* sniffer so the persistence layer can
recognize failure-text regardless of which path produced it. Used as a
defense-in-depth safety net at message-write boundaries.

Design notes
------------
- The signature set is intentionally narrow: only well-known sentinel prefixes
  the platform itself emits. We do NOT try to detect every conceivable error
  string from every provider. False negatives (real content that looks like
  an error) are far worse than false positives here.
- Prefer prefix matches over substring matches so we don't accidentally
  classify legitimate model output that *discusses* errors.
- This is independent of `should_persist_error_messages` (which routes by
  conversation_type) — the two filters compose.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


# Sentinel prefixes emitted by the platform's own error formatting code.
# Each must be a literal prefix; substring checks elsewhere risk false
# positives on real model output.
_FAILURE_PREFIXES: tuple[str, ...] = (
    "[ALL PROVIDERS FAILED]",
    "[Message generation failed",      # both ":" and "]" forms
    "[No response generated]",
    "[Tools used:",                    # the GRID-class empty-output pattern
    "[Provider error]",
    "[Generation aborted]",
)

# Embedded patterns that indicate the body is a serialized provider failure
# even when no sentinel prefix is present. Kept tight: match only platform-
# emitted phrasings, never generic words like "error" or "failed".
_FAILURE_BODY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*\[?\s*provider error\s*\]?\s*:", re.IGNORECASE),
    re.compile(
        # Matches both legacy "LLM provider '<name>' is temporarily rate
        # limited..." and the per-model variant
        # "LLM model '<provider>::<model>' is temporarily rate limited..."
        # introduced when cooldown granularity went from per-provider to
        # per-(provider, model). Keep both shapes here so existing classifier
        # rules continue to recognize the error.
        r"LLM (provider|model) '[^']+' is temporarily rate limited or unavailable\.",
        re.IGNORECASE,
    ),
    re.compile(
        r"LLM provider '[^']+' is temporarily disabled due to recent authentication failures\.",
        re.IGNORECASE,
    ),
)

# Retry-after extractor for messages that include "Retry after Ns."
_RETRY_AFTER_RE = re.compile(r"[Rr]etry after\s+(\d+(?:\.\d+)?)\s*s\b")


@dataclass(frozen=True)
class FailureSignature:
    """Structured classification of detected failure text.

    Attributes:
        failure_class: Coarse category. One of:
            - "all_providers_failed" — provider chain exhausted
            - "rate_limited"         — provider returned 429 or local cooldown active
            - "auth_failure"         — provider authentication failed
            - "no_response"          — model returned empty/null content
            - "tools_only"           — agent yielded a tool list but no body
            - "generation_failed"    — generic onboarding/exception fallback text
            - "unclassified"         — matched a prefix we know is a failure but
                                       can't subcategorize
        retry_after_s: Seconds the writer suggested before retry, when present.
        sentinel_prefix: The first prefix that matched (for telemetry).
    """

    failure_class: str
    retry_after_s: Optional[float] = None
    sentinel_prefix: Optional[str] = None


def is_failure_text(content: Optional[str]) -> bool:
    """True iff `content` looks like platform-emitted failure debris.

    Treats None, empty string, and whitespace-only content as failure
    (no agent thought to record). Does prefix matching first, then a small
    set of body-pattern fallbacks.
    """
    if content is None:
        return True
    if not isinstance(content, str):
        return False
    stripped = content.lstrip()
    if not stripped:
        return True
    for prefix in _FAILURE_PREFIXES:
        if stripped.startswith(prefix):
            return True
    for pattern in _FAILURE_BODY_PATTERNS:
        if pattern.search(stripped):
            return True
    return False


def classify_failure_text(content: Optional[str]) -> Optional[FailureSignature]:
    """Return a `FailureSignature` if content matches a known failure shape, else None.

    Callers should check `is_failure_text` first when they only need a boolean
    decision; this function is for cases that need the classification details.
    """
    if content is None or (isinstance(content, str) and not content.strip()):
        return FailureSignature(failure_class="no_response")
    if not isinstance(content, str):
        return None

    stripped = content.lstrip()
    retry_after = _extract_retry_after(stripped)

    for prefix in _FAILURE_PREFIXES:
        if stripped.startswith(prefix):
            return FailureSignature(
                failure_class=_class_for_prefix(prefix, stripped),
                retry_after_s=retry_after,
                sentinel_prefix=prefix,
            )

    for pattern in _FAILURE_BODY_PATTERNS:
        if pattern.search(stripped):
            return FailureSignature(
                failure_class=_class_for_body(stripped),
                retry_after_s=retry_after,
                sentinel_prefix=None,
            )

    return None


def _extract_retry_after(text: str) -> Optional[float]:
    match = _RETRY_AFTER_RE.search(text)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _class_for_prefix(prefix: str, body: str) -> str:
    if prefix == "[ALL PROVIDERS FAILED]":
        return "all_providers_failed"
    if prefix.startswith("[Message generation failed"):
        # The body usually contains the underlying exception class name.
        if "ratelimit" in body.lower() or "rate limited" in body.lower():
            return "rate_limited"
        if "authentication" in body.lower() or "api key" in body.lower():
            return "auth_failure"
        return "generation_failed"
    if prefix == "[No response generated]":
        return "no_response"
    if prefix == "[Tools used:":
        return "tools_only"
    if prefix == "[Provider error]":
        return "generation_failed"
    if prefix == "[Generation aborted]":
        return "generation_failed"
    return "unclassified"


def _class_for_body(body: str) -> str:
    lower = body.lower()
    if "rate limited" in lower or "rate-limited" in lower or "429" in lower:
        return "rate_limited"
    if "authentication" in lower or "api key" in lower:
        return "auth_failure"
    return "unclassified"
