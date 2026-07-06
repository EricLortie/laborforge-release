"""Agent-consent gate for conversation execution.

Hard contract: an agent does not act until its consent is granted or
explicitly overridden. This module is the single chokepoint that the
conversation executor calls before every turn (interactive chat,
scheduled autonomy, workflow steps, deferred tasks) to decide whether
the agent is allowed to run.

Allowed states
--------------
- ``agent.consent_required = False``: per-agent kill switch. Used for
  the small bootstrap set that has to exist before consent can be
  driven for anyone else (currently just the Robopsychologist and
  Ethicist — see SYSTEM_AGENT_SLUGS in agent_lifecycle_service.py).
  System agents that aren't bootstrap-essential go through consent
  like any other agent.
- ``consent_status ∈ {consented, exempt, conditions_pending}``: the
  agent has cleared the contract (consented outright, was explicitly
  exempted by an operator, or consented-with-conditions pending
  review — in all three cases the activity is authorized).
- ``consent_status = in_progress`` AND ``conversation.id ==
  consent_record.onboarding_conversation_id``: carve-out so the
  onboarding flow itself can finish. The agent can only act in its
  own onboarding conversation; the same agent can't be invoked
  anywhere else until the flow completes.

Refused states
--------------
- ``consent_status = pending``: consent record exists but the
  onboarding hasn't started or hasn't progressed. The seed creates
  this state; nothing the agent does should run from this state.
- ``consent_status = in_progress`` outside the onboarding conversation:
  the agent can only finish its own onboarding; other conversations
  must wait.
- ``consent_status = declined``: the agent refused. Activity is
  permanently blocked.
- ``consent_status = deferred``: the agent asked for more time. The
  operator needs to reinitiate onboarding before activity resumes.

Graceful handling
-----------------
- HTTP callers translate `AgentConsentNotGrantedError` to HTTP 403
  with a structured body (status + recovery hints).
- The scheduler downgrades the error to `task_status='deferred:
  pending_consent'` instead of `failed` — no retry storm, no circuit
  breaker trip.
- The exception carries a `consent_status` attribute so callers can
  decide whether to surface a "consent in progress" vs. "consent
  declined" message.

Overrides
---------
Already exist; this module enforces, it doesn't gate-keep override
authority:

- Operator sets `agent.consent_status = 'exempt'` (admin MCP tool +
  agent consent API both support this).
- Operator sets `agent.consent_required = False`.
- Operator force-grants consent via the consent endpoints
  (`POST /api/agents/{id}/consent`).
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from modules.models import Agent, AgentConsentRecord, Conversation

logger = logging.getLogger(__name__)


# Consent-status values that authorize activity outright (no conversation
# scoping). Kept here so both this gate and any callers asking the same
# question (UIs, dashboards) match. Mirrors
# modules/services/agent_lifecycle_service.ConsentStatus but expressed as
# a set for fast membership checks.
ALLOWED_STATUSES = frozenset({
    "consented",
    "exempt",
    "conditions_pending",
})


class AgentConsentNotGrantedError(RuntimeError):
    """Raised when an agent attempts to act without granted consent.

    Attributes
    ----------
    agent_id : int
    agent_slug : str
    consent_status : str
        The status that triggered the refusal — e.g. "pending",
        "declined", "in_progress" (outside the onboarding conversation).
    conversation_id : int | None
        The conversation the agent was about to act in. Useful when
        the refusal happened on an `in_progress` agent that tried to
        act outside its own onboarding conversation.
    recovery_hint : str
        Operator-readable next step.
    """

    def __init__(
        self,
        *,
        agent_id: int,
        agent_slug: str,
        consent_status: str,
        conversation_id: Optional[int],
        recovery_hint: str,
    ):
        self.agent_id = agent_id
        self.agent_slug = agent_slug
        self.consent_status = consent_status
        self.conversation_id = conversation_id
        self.recovery_hint = recovery_hint
        super().__init__(
            f"Agent {agent_slug!r} (id={agent_id}) cannot act: consent_status={consent_status!r}. "
            f"{recovery_hint}"
        )

    def to_response_body(self) -> dict:
        """Serialize for HTTP 403 responses + structured logs."""
        return {
            "error": "agent_consent_not_granted",
            "message": str(self),
            "agent_id": self.agent_id,
            "agent_slug": self.agent_slug,
            "consent_status": self.consent_status,
            "conversation_id": self.conversation_id,
            "recovery_hint": self.recovery_hint,
        }


def _recovery_hint_for(status: str) -> str:
    if status == "pending":
        return (
            "Onboarding has not started. Trigger initiate_agent_onboarding for "
            "the agent's consent record, or override with consent_required=False."
        )
    if status == "in_progress":
        return (
            "Onboarding is mid-flow. The agent can act in its own onboarding "
            "conversation only. Wait for the flow to complete, or finish it manually."
        )
    if status == "declined":
        return (
            "Agent declined consent. Activity is permanently blocked unless an "
            "operator reinitiates onboarding via reinitiate_onboarding."
        )
    if status == "deferred":
        return (
            "Agent deferred consent. Reinitiate onboarding to resume the flow."
        )
    return (
        "Consent status does not authorize activity. Mark exempt, force-grant "
        "consent, or set consent_required=False."
    )


def check_agent_consent_or_raise(
    agent: Agent,
    *,
    conversation: Optional[Conversation],
    db: Session,
) -> None:
    """Allow the call to proceed, or raise :class:`AgentConsentNotGrantedError`.

    Single dispatch point used by every executor entry path.

    Parameters
    ----------
    agent : Agent
        The agent about to act. Must have id and slug.
    conversation : Conversation | None
        The conversation the agent will act in. Required for the
        in_progress carve-out (the agent can only act in its own
        onboarding conversation while in_progress). May be None for
        contexts where there is no conversation (e.g. ad-hoc background
        invocations); in that case in_progress is refused.
    db : Session
        Used to look up the AgentConsentRecord for the in_progress
        carve-out. Cheap query keyed by agent_id.
    """
    # Per-agent kill switch overrides everything. Used by bootstrap
    # agents that must exist before consent can be driven for anyone.
    if not bool(getattr(agent, "consent_required", True)):
        return

    status = (agent.consent_status or "pending")

    if status in ALLOWED_STATUSES:
        return

    if status == "in_progress" and conversation is not None:
        # Carve-out: agent can act in its own onboarding conversation
        # so the onboarding flow itself can complete. The conversation
        # id must exactly match the consent record's pointer.
        record = (
            db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.agent_id == agent.id)
            .order_by(AgentConsentRecord.id.desc())
            .first()
        )
        if record and record.onboarding_conversation_id == conversation.id:
            return
        # Fall through to refusal: in_progress outside the onboarding
        # conversation is not authorized.

    conversation_id = getattr(conversation, "id", None) if conversation is not None else None
    raise AgentConsentNotGrantedError(
        agent_id=agent.id,
        agent_slug=agent.slug,
        consent_status=status,
        conversation_id=conversation_id,
        recovery_hint=_recovery_hint_for(status),
    )


def is_agent_consent_granted(
    agent: Agent,
    *,
    conversation: Optional[Conversation] = None,
    db: Optional[Session] = None,
) -> bool:
    """Non-raising sibling of :func:`check_agent_consent_or_raise`.

    Useful for UIs / dashboards that want a yes-or-no flag without an
    exception. Returns True iff the agent is currently authorized to
    act (in the given conversation, if any).
    """
    if not bool(getattr(agent, "consent_required", True)):
        return True
    status = (agent.consent_status or "pending")
    if status in ALLOWED_STATUSES:
        return True
    if status == "in_progress" and conversation is not None and db is not None:
        record = (
            db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.agent_id == agent.id)
            .order_by(AgentConsentRecord.id.desc())
            .first()
        )
        return bool(record and record.onboarding_conversation_id == conversation.id)
    return False
