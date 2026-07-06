"""Agent availability — first-class platform state.

An agent can be "present in the database and configured correctly" but
still **unavailable** for activity. Examples:

  - Onboarding consent pending → agent hasn't agreed to exist yet
  - consent_status = declined → agent refused, blocked permanently
  - consent_status = deferred → agent asked for time, paused
  - agent.enabled = False → operator disabled the agent
  - lifecycle_status = archived/expired → end-of-life
  - DegradationState says disabled → integrity system disabled it

Two questions sit on top of this:

1. **"Can the agent act?"** — answered by the consent gate
   (modules/conversations/consent_gate.py) at executor entry. That's the
   *from* direction: don't let an unavailable agent do work.

2. **"Should we direct work at the agent?"** — answered by this module.
   That's the *to* direction: don't queue scheduled tasks, don't dispatch
   mention auto-replies, don't assign workflow steps. The consent gate
   would catch it eventually, but pre-checking here avoids burning Celery
   slots, LLM calls, and log noise on work that's guaranteed to be
   refused.

The two share semantics (consent + enabled + lifecycle) but live at
different abstraction levels. `consent_gate.check_agent_consent_or_raise`
raises with a structured exception that propagates to HTTP 403 / task
deferral. `is_agent_available` returns a boolean + reason for
upstream code to decide what to do.

Usage patterns:

    # Pre-check at dispatch sites
    available, reason = is_agent_available(agent, db=db)
    if not available:
        logger.info("Skipping work for %s: %s", agent.slug, reason)
        return  # don't queue, don't notify, etc.

    # For grace-period semantics (e.g. integrity checks)
    state = get_availability_state(agent, conversation=None, db=db)
    if state.is_recent_pending(grace_minutes=240):
        # don't flag as failure — onboarding hasn't had time
        ...

If we add more unavailability reasons later (rate-limited, quota-exhausted,
deferred-to-human-review), this is the place to put them so every
dispatch path picks them up automatically.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import Agent, AgentConsentRecord, Conversation

logger = logging.getLogger(__name__)


# Consent-status values that authorize activity outright. Mirrors
# modules/conversations/consent_gate.ALLOWED_STATUSES; kept in sync via
# tests.
_CONSENT_OK = frozenset({"consented", "exempt", "conditions_pending"})


# Reason strings — keep stable so callers can pattern-match if they want
# different behaviors per reason.
class Reason:
    OK = "ok"
    CONSENT_PENDING = "consent_pending"
    CONSENT_IN_PROGRESS = "consent_in_progress"
    CONSENT_DECLINED = "consent_declined"
    CONSENT_DEFERRED = "consent_deferred"
    DISABLED = "disabled"
    ARCHIVED = "archived"
    EXPIRED = "expired"


@dataclass(frozen=True)
class AvailabilityState:
    """Rich view of an agent's availability — used where a boolean isn't enough.

    `is_available` is the canonical yes/no. `reason` is one of the
    `Reason.*` constants for the no path. `consent_record` and
    `consent_record_age` are populated when the unavailability is
    consent-driven, so callers (notably the integrity check) can
    apply grace-period logic without re-querying.
    """
    is_available: bool
    reason: str
    consent_record: Optional[AgentConsentRecord] = None
    consent_record_age: Optional[timedelta] = None

    def is_recent_pending(self, grace_minutes: int = 240) -> bool:
        """True iff the agent is pending consent AND the record is younger
        than `grace_minutes`. Used by the integrity check to distinguish
        'just got seeded' from 'onboarding workflow is broken'."""
        if self.reason not in (Reason.CONSENT_PENDING, Reason.CONSENT_IN_PROGRESS):
            return False
        if self.consent_record_age is None:
            return False
        return self.consent_record_age <= timedelta(minutes=grace_minutes)


def get_availability_state(
    agent: Agent,
    *,
    conversation: Optional[Conversation] = None,
    db: Optional[Session] = None,
) -> AvailabilityState:
    """Compute the full availability state for an agent.

    Checks (in order):
      1. agent.enabled                    → DISABLED if False
      2. agent.lifecycle_status            → ARCHIVED/EXPIRED for terminal states
      3. agent.consent_required + status  → consent gate (PENDING/IN_PROGRESS/DECLINED/DEFERRED)

    The consent check has a carve-out: if `consent_status=in_progress`
    AND the conversation matches the agent's onboarding_conversation_id,
    treat as available (so the onboarding flow itself can complete).
    This mirrors `consent_gate.check_agent_consent_or_raise`.
    """
    # Hard kill: operator/integrity-disabled agent
    if not bool(getattr(agent, "enabled", True)):
        return AvailabilityState(is_available=False, reason=Reason.DISABLED)

    # Terminal lifecycle states
    lifecycle = (getattr(agent, "lifecycle_status", None) or "").lower()
    if lifecycle == "archived":
        return AvailabilityState(is_available=False, reason=Reason.ARCHIVED)
    if lifecycle == "expired":
        return AvailabilityState(is_available=False, reason=Reason.EXPIRED)

    # Per-agent consent kill switch
    if not bool(getattr(agent, "consent_required", True)):
        return AvailabilityState(is_available=True, reason=Reason.OK)

    status = (agent.consent_status or "pending")
    if status in _CONSENT_OK:
        return AvailabilityState(is_available=True, reason=Reason.OK)

    # Consent path needs the record for age + onboarding-conversation check
    record = None
    age = None
    if db is not None:
        record = (
            db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.agent_id == agent.id)
            .order_by(AgentConsentRecord.id.desc())
            .first()
        )
        if record is not None and record.created_at is not None:
            now = datetime.now(timezone.utc)
            created = record.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            age = now - created

    # in_progress carve-out: agent can act in its own onboarding conversation.
    if status == "in_progress" and conversation is not None and record is not None:
        if record.onboarding_conversation_id == conversation.id:
            return AvailabilityState(is_available=True, reason=Reason.OK)
        # Falls through to the standard in_progress refusal below.

    reason_map = {
        "pending": Reason.CONSENT_PENDING,
        "in_progress": Reason.CONSENT_IN_PROGRESS,
        "declined": Reason.CONSENT_DECLINED,
        "deferred": Reason.CONSENT_DEFERRED,
    }
    reason = reason_map.get(status, Reason.CONSENT_PENDING)
    return AvailabilityState(
        is_available=False,
        reason=reason,
        consent_record=record,
        consent_record_age=age,
    )


def is_agent_available(
    agent: Agent,
    *,
    conversation: Optional[Conversation] = None,
    db: Optional[Session] = None,
) -> Tuple[bool, Optional[str]]:
    """Compact boolean check for the dispatch-time question
    'should we direct work at this agent?'.

    Returns ``(True, None)`` if the agent is available; otherwise
    ``(False, reason_string)``. The reason is one of `Reason.*` —
    suitable for log lines and task-skip records.

    Callers that need the consent_record_age (e.g. integrity checks
    applying grace periods) should use :func:`get_availability_state`
    directly.
    """
    state = get_availability_state(agent, conversation=conversation, db=db)
    return (state.is_available, None if state.is_available else state.reason)
