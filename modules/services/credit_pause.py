"""Canonical credit-pause / graceful-pause response shape.

Surfaces a single ``{paused: True, retryable: True, reason: ...}`` shape
across every handler that needs to signal "the operator can resolve this
by topping up credits / lifting a halt" rather than "the platform is
broken."

History: the shape originated in the memory MCP server
(``modules/mcp_servers/memory/server.py``) so write handlers could tell a
hobby-project user "memory writes paused because credits exhausted" in a
machine-readable way. The integrity audit
(``evaluate_credit_pause_contracts`` in
``modules/services/integrity_audit_helpers.py``) pinned that shape across
three memory write handlers.

Phase 6.4 of the resource-governance plan moves the helpers here so the
chat handler (``modules/conversations/graph_executor.py``) and any other
surface — inbound email, async workflows, etc. — can adopt the same
vocabulary without importing from an MCP server (which would invert the
intended dependency direction).

See ``docs/architecture/RESOURCE_GOVERNANCE_PLAN.md`` Phase 6.4.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


# Patterns that map a raw provider / budget error string to "this is a
# pause situation, not a platform bug." Mirrors the original
# memory-server list verbatim; new entries should be added here, not in
# downstream copies.
WRITE_PAUSE_PATTERNS = (
    "insufficient credits",
    "payment required",
    "quota exceeded",
    "rate limit",
    "too many requests",
    "provider credits exhausted",
    "activity is paused",
    "workspace is temporarily unavailable",
    "ecosystem unavailable",
    # Budget-enforcement specific: BudgetEnforcementService surfaces
    # these phrasings when an ecosystem is halted or its daily / monthly
    # cap is exceeded. They were previously matched only in the chat
    # handler's generic "budget exceeded" path; adding them here means
    # any write surface checking ``is_credit_pause_error`` also
    # recognises a halted ecosystem as a pauseable condition.
    "budget halted",
    "budget exceeded",
    "daily budget exceeded",
    "monthly budget exceeded",
    # Phase 1.3 projection-rejection reasons from
    # BudgetEnforcementService.reserve(). Operationally the same case
    # as a halt for the hobby-project user: the call was rejected
    # because the cap is binding.
    "would_exceed_daily_budget",
    "would_exceed_monthly_budget",
)


def is_credit_pause_error(error_message: str) -> bool:
    """True when an error string matches the canonical pause vocabulary.

    Callers use this to decide whether to surface ``paused/retryable``
    vs a generic error. Case-insensitive substring match against
    ``WRITE_PAUSE_PATTERNS``.
    """
    details = (error_message or "").strip().lower()
    return any(pattern in details for pattern in WRITE_PAUSE_PATTERNS)


def summarize_pause_reason(error_message: str) -> str:
    """Normalise a raw provider / budget message to a short reason.

    The output is the ``reason`` field shipped to clients. Hobby-project
    UX hinges on this being concise and actionable: ``"Provider credits
    exhausted"`` tells a user "top up to resume", whereas the raw
    ``"litellm.BadRequestError: ... insufficient_quota ..."`` does not.
    """
    details = (error_message or "").strip()
    lower_details = details.lower()

    if any(
        token in lower_details
        for token in ("insufficient credits", "payment required", "quota exceeded")
    ):
        return "Provider credits exhausted"
    if "rate limit" in lower_details or "too many requests" in lower_details:
        return "Provider rate limit reached"
    if (
        "workspace is temporarily unavailable" in lower_details
        or "ecosystem unavailable" in lower_details
    ):
        return "Workspace is temporarily unavailable"
    if "activity is paused" in lower_details:
        if "reason:" in lower_details:
            return details.split("Reason:", 1)[1].strip() or "Activity is paused"
        return "Activity is paused"
    # Budget-enforcement phrasings normalise to a single user-facing
    # message — the daily-vs-monthly distinction is operator detail, not
    # something a hobby-project user needs in the chat pause chip.
    if (
        "budget halted" in lower_details
        or "budget exceeded" in lower_details
        or "daily budget exceeded" in lower_details
        or "monthly budget exceeded" in lower_details
        or "would_exceed_daily_budget" in lower_details
        or "would_exceed_monthly_budget" in lower_details
    ):
        return "Provider credits exhausted"
    return details or "Operation is temporarily unavailable"


def build_paused_write_response(
    operation_label: str, error_message: str
) -> Dict[str, Any]:
    """Canonical MCP / tool-call paused response.

    Returned by handlers whose contract is "tool call returns a dict" —
    notably the memory MCP write tools. The shape adds an
    ``operation_label`` prefix to the user-visible ``error`` /
    ``message`` so a tool consumer can attribute the pause back to which
    operation tried to run.
    """
    reason = summarize_pause_reason(error_message)
    message = f"{operation_label} temporarily paused: {reason}"
    return {
        "status": "error",
        "paused": True,
        "retryable": True,
        "reason": reason,
        "error": message,
        "message": message,
    }


def build_chat_pause_fields(error_message: str) -> Dict[str, Any]:
    """Pause-shape fields to splice into a chat SSE error event.

    Unlike ``build_paused_write_response``, this returns only the
    pause-marker fields (``paused``, ``retryable``, ``reason``) so the
    caller can merge them into its existing error envelope (which
    already carries ``type``, ``error``, ``conversation_id``,
    ``code``, etc.). Keeping the shape additive avoids breaking
    downstream consumers that key off the existing fields while letting
    a graceful-pause-aware client recognise the pause via the new
    fields.
    """
    return {
        "paused": True,
        "retryable": True,
        "reason": summarize_pause_reason(error_message),
    }


def enrich_chat_error_with_pause_shape(
    error_event: Dict[str, Any], error_message: Optional[str]
) -> Dict[str, Any]:
    """Mutate-and-return helper for chat error events.

    If ``error_message`` matches the canonical pause vocabulary, splice
    ``paused / retryable / reason`` into ``error_event`` so the chat
    handler returns the same structured shape the memory MCP server
    already returns. No-op when ``error_message`` is not a pause
    situation, so existing non-pause error paths keep their current
    shape verbatim.
    """
    if not error_message or not is_credit_pause_error(error_message):
        return error_event
    error_event.update(build_chat_pause_fields(error_message))
    return error_event
