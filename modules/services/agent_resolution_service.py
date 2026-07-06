"""Agent lookup with structured availability response.

Wraps a basic ``Agent.id`` / ``Agent.slug`` lookup with the
lifecycle-aware availability check in ``modules.agents.availability``
so MCP tool responses can give callers (notably the robopsychologist
running the consent-resolution protocol) a meaningful reason —
``consent_pending``, ``consent_declined``, ``archived`` — instead of
a flat ``"Agent X not found or disabled"`` that lumps every failure
mode under the same string.

This was prompted by an audit on 2026-06-02 where the robopsychologist
called ``send_message_to_agent`` against an agent that was in
``awaiting_onboarding`` and got back ``"Agent 5 not found or
disabled"``. That message doesn't tell the robopsychologist whether
the peer is gone forever (skip permanently) or just hasn't finished
onboarding yet (retry later). Returning a structured reason lets
callers route correctly.

Design notes:

- This is a thin layer on top of ``availability.get_availability_state``.
  All the lifecycle logic — consent gates, lifecycle status, the
  in_progress-during-onboarding carve-out — lives there. This module
  only handles the *not-found* branch (no DB row at all) and the
  *not-found-or-unavailable* → structured-response mapping.
- ``error_response`` is shaped to drop into MCP tool returns as-is
  (it includes ``status="error"`` so existing handlers that pattern-
  match on the top-level ``status`` field keep working). Tools that
  want a different envelope (e.g. ``raise HTTPException``) can read
  the fields off the resolution dataclass and reformat.
- ``retry_after`` is populated only for transient reasons (consent
  flow in progress). Callers like the robopsychologist can use it to
  decide between skip-permanently vs skip-and-retry-later. Default
  value of 300 (5 minutes) is conservative — real onboarding usually
  finishes faster than that.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.agents.availability import (
    Reason,
    get_availability_state,
)
from modules.models import Agent, Conversation


# Reasons that callers can productively retry — the underlying state
# is expected to resolve on its own as the consent flow progresses.
# Non-transient reasons (DISABLED, ARCHIVED, EXPIRED, CONSENT_DECLINED)
# require operator action and shouldn't trigger a retry.
_TRANSIENT_REASONS = frozenset({
    Reason.CONSENT_PENDING,
    Reason.CONSENT_IN_PROGRESS,
    Reason.CONSENT_DEFERRED,
})

# Default retry hint for transient unavailability (seconds). Tuned for
# onboarding cadence — the consent workflow's stage handlers run on a
# few-minute beat, so this is roughly "one or two beats from now".
_DEFAULT_RETRY_AFTER_SECONDS = 300


@dataclass(frozen=True)
class AgentResolution:
    """Outcome of an availability-aware agent lookup.

    Exactly one of ``agent`` / ``error_response`` is populated:

    - On success: ``agent`` holds the live ORM object, ``error_response``
      is ``None``. Callers can use ``agent`` directly.
    - On failure: ``error_response`` is a dict ready to return to an
      MCP client; ``agent`` may still be populated when the row was
      found but is unavailable (so the caller can introspect for
      logging without re-querying).
    """

    is_available: bool
    agent: Optional[Agent]
    error_response: Optional[Dict[str, Any]]


def _human_message(agent: Optional[Agent], agent_id: int, reason: str) -> str:
    """Render a short, caller-friendly explanation for the reason."""
    slug = agent.slug if agent is not None else None
    label = f"'{slug}'" if slug else f"id={agent_id}"

    if reason == Reason.CONSENT_PENDING:
        return (
            f"Agent {label} hasn't finished onboarding consent yet. "
            "Try again once their consent workflow completes."
        )
    if reason == Reason.CONSENT_IN_PROGRESS:
        return (
            f"Agent {label} is mid-onboarding. Try again in a few "
            "minutes — the consent stage handlers run on a short beat."
        )
    if reason == Reason.CONSENT_DECLINED:
        return f"Agent {label} declined consent and is not available."
    if reason == Reason.CONSENT_DEFERRED:
        return (
            f"Agent {label} deferred consent and is temporarily paused. "
            "Try again later."
        )
    if reason == Reason.DISABLED:
        return (
            f"Agent {label} is disabled. The operator or integrity "
            "system disabled this agent; do not retry without a "
            "configuration fix."
        )
    if reason == Reason.ARCHIVED:
        return f"Agent {label} has been archived and is no longer active."
    if reason == Reason.EXPIRED:
        return f"Agent {label} reached lifecycle expiry and is no longer active."
    # not_found
    return f"Agent {label} does not exist in this instance."


def resolve_agent_for_action(
    db: Session,
    *,
    agent_id: Optional[int] = None,
    agent_slug: Optional[str] = None,
    conversation: Optional[Conversation] = None,
) -> AgentResolution:
    """Look up an agent by id or slug and check availability.

    Exactly one of ``agent_id`` or ``agent_slug`` must be supplied;
    if both are present the id wins (slug is treated as a hint that
    callers can use for logging). The returned ``AgentResolution`` is
    either:

    - ``is_available=True`` with ``agent`` populated — caller proceeds.
    - ``is_available=False`` with ``error_response`` populated and a
      structured ``reason`` field — caller returns the response and
      uses ``reason`` / ``retry_after`` to decide its routing.

    The DB row is loaded WITHOUT the historical ``enabled == True``
    filter; the availability check in
    ``modules.agents.availability.get_availability_state`` handles the
    enabled / lifecycle / consent semantics centrally. This is the
    point: when a caller used to get back ``"Agent X not found or
    disabled"``, that lumped genuine ``not_found`` with several
    different ``unavailable`` cases. Splitting them here lets the
    caller branch on the real reason.
    """
    if agent_id is None and not agent_slug:
        raise ValueError("resolve_agent_for_action requires agent_id or agent_slug")

    query = db.query(Agent)
    if agent_id is not None:
        agent = query.filter(Agent.id == agent_id).first()
    else:
        agent = query.filter(Agent.slug == agent_slug).first()

    if agent is None:
        # not_found is permanent — no retry_after.
        resolved_label = agent_id if agent_id is not None else agent_slug
        return AgentResolution(
            is_available=False,
            agent=None,
            error_response={
                "status": "error",
                "error_code": "agent_not_found",
                "reason": "not_found",
                "agent_id": agent_id,
                "agent_slug": agent_slug,
                "retry_after": None,
                "error": _human_message(None, agent_id or 0, "not_found"),
            },
        )

    state = get_availability_state(agent, conversation=conversation, db=db)
    if state.is_available:
        return AgentResolution(
            is_available=True,
            agent=agent,
            error_response=None,
        )

    retry_after = (
        _DEFAULT_RETRY_AFTER_SECONDS if state.reason in _TRANSIENT_REASONS else None
    )
    return AgentResolution(
        is_available=False,
        agent=agent,
        error_response={
            "status": "error",
            "error_code": "agent_unavailable",
            "reason": state.reason,
            "agent_id": agent.id,
            "agent_slug": agent.slug,
            "retry_after": retry_after,
            "error": _human_message(agent, agent.id, state.reason),
        },
    )
