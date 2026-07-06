"""Agent Policy Change Service.

Backs the ``agent_policy_revision_with_input`` platform commitment
(NODE/cond-6): when an operator changes an agent's policy fields
(chat_policy, fork_policy, embed_policy, access_level, ...), the
affected agent gets a window to file a comment via the condition-
resolution flow before the change locks in. Default 168 hours
(7 days); tenant- and per-field overridable.

Why this lives in its own service:

  * The flow is small but distinct — "stage a change, notify, wait,
    lock in" — and bridges the API layer, the agent-self MCP surface,
    and a Celery sweep. Putting it on AgentLifecycleService would tie
    consent and policy together; they're orthogonal contracts.
  * The storage shape (``agent.settings["pending_policy_changes"]``
    list) is reusable. If a future commitment introduces another
    "operator change with agent input" surface (e.g. job reassignment,
    capability removal), it can adopt the same shape without
    refactoring this one.

Storage shape::

    agent.settings["pending_policy_changes"] = [
        {
            "change_id": "<uuid4>",
            "fields": {"chat_policy": "rate_limited", ...},
            "current_values": {"chat_policy": "open", ...},
            "requested_at": "<iso8601 utc>",
            "lock_in_at": "<iso8601 utc>",
            "requested_by_user_id": int | None,
            "status": "pending" | "locked_in" | "cancelled",
            "agent_comment": str | None,
            "agent_commented_at": "<iso8601 utc>" | None,
            "agent_objection_reason": str | None,
            "cancelled_by_user_id": int | None,
            "cancelled_at": "<iso8601 utc>" | None,
            "cancel_reason": str | None,
            "locked_in_at": "<iso8601 utc>" | None,
        },
        ...
    ]

The lifecycle is intentionally idempotent: ``lock_in_pending_change``
on an already-locked-in entry is a no-op; the Celery sweep relies on
this so a race between a manual lock-in (operator) and a sweep
lock-in is safe.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.models import Agent

logger = logging.getLogger(__name__)


# The set of agent columns this service is willing to defer. Operators
# can still change other fields (avatar_url, etc.) without going
# through the window. Editing this set is a platform decision, not a
# tenant one — adding a field here means committing to the audit
# story for it.
DEFERRABLE_FIELDS: Set[str] = {
    "chat_policy",
    "fork_policy",
    "embed_policy",
    "access_level",
}


class AgentPolicyChangeError(Exception):
    """Base class for service-level errors surfaced to callers."""


class ChangeNotFoundError(AgentPolicyChangeError):
    """The change_id doesn't exist in ``agent.settings["pending_policy_changes"]``."""


class ChangeAlreadyTerminalError(AgentPolicyChangeError):
    """The pending entry is already ``locked_in`` or ``cancelled``."""


# ---------------------------------------------------------------------------
# Window resolution — cascading config
# ---------------------------------------------------------------------------


def resolve_comment_window_hours(
    db: Session,
    ecosystem_id: Optional[int],
    field: str,
) -> int:
    """Return the comment-window hours for a single field.

    Cascading fall-through:
      1. ``ecosystem.settings.agent_policy_revision.field_window_hours.<field>``
      2. ``ecosystem.settings.agent_policy_revision.comment_window_hours``
         (per-ecosystem default)
      3. Platform default (168h = 7 days; the commitment text).

    Zero is a valid value — it means "apply immediately, no window for
    this field". The endpoint reads it before calling
    ``request_policy_change``.
    """
    PLATFORM_DEFAULT = 168  # 7 days, matches commitment text
    if ecosystem_id is None:
        return PLATFORM_DEFAULT

    from modules.models import Ecosystem
    eco = (
        db.query(Ecosystem)
        .filter(Ecosystem.id == ecosystem_id)
        .first()
    )
    if eco is None or not isinstance(eco.settings, dict):
        return PLATFORM_DEFAULT

    block = eco.settings.get("agent_policy_revision")
    if not isinstance(block, dict):
        return PLATFORM_DEFAULT

    # Per-field override wins.
    per_field = block.get("field_window_hours")
    if isinstance(per_field, dict) and field in per_field:
        try:
            return max(0, int(per_field[field]))
        except (TypeError, ValueError):
            pass  # fall through to the next layer

    # Ecosystem-wide override.
    global_override = block.get("comment_window_hours")
    if global_override is not None:
        try:
            return max(0, int(global_override))
        except (TypeError, ValueError):
            pass

    return PLATFORM_DEFAULT


def resolve_window_for_changeset(
    db: Session,
    ecosystem_id: Optional[int],
    fields: Dict[str, Any],
) -> int:
    """Return the LONGEST window across the fields being changed.

    A single request can change multiple fields; we use the longest
    window so the agent gets the full review period for every field
    in the request. The alternative (shortest) would let an operator
    bundle a sensitive change with a non-sensitive one to shorten the
    review period — exactly the failure mode the commitment is trying
    to prevent.
    """
    if not fields:
        return 0
    windows = [
        resolve_comment_window_hours(db, ecosystem_id, f) for f in fields
    ]
    return max(windows) if windows else 0


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class AgentPolicyChangeRequestService:
    """Stage / inspect / apply / cancel deferred policy changes."""

    def __init__(self, db: Session):
        self.db = db

    # -- create -----------------------------------------------------------

    def request_policy_change(
        self,
        *,
        agent: Agent,
        fields: Dict[str, Any],
        requested_by_user_id: Optional[int],
        comment_window_hours: int,
    ) -> Dict[str, Any]:
        """Stage a pending change. Returns the new entry dict.

        Caller (the access-policy PUT endpoint) is responsible for
        having already authorized the change. This service doesn't
        re-check permission; it just persists the deferral.
        """
        if not fields:
            raise AgentPolicyChangeError("fields must be non-empty")
        disallowed = set(fields.keys()) - DEFERRABLE_FIELDS
        if disallowed:
            raise AgentPolicyChangeError(
                f"fields not deferrable: {sorted(disallowed)!r}"
            )
        if comment_window_hours < 0:
            raise AgentPolicyChangeError(
                f"comment_window_hours must be >= 0, got {comment_window_hours}"
            )

        # Capture current values so the agent's comment surface can
        # show "you're being asked to change X from A to B".
        current_values = {
            f: getattr(agent, f, None) for f in fields
        }
        now = datetime.now(timezone.utc)
        entry: Dict[str, Any] = {
            "change_id": str(uuid.uuid4()),
            "fields": dict(fields),
            "current_values": current_values,
            "requested_at": now.isoformat(),
            "lock_in_at": (
                now + timedelta(hours=comment_window_hours)
            ).isoformat(),
            "requested_by_user_id": requested_by_user_id,
            "status": "pending",
            "agent_comment": None,
            "agent_commented_at": None,
            "agent_objection_reason": None,
            "cancelled_by_user_id": None,
            "cancelled_at": None,
            "cancel_reason": None,
            "locked_in_at": None,
        }

        settings = agent.settings or {}
        pending = list(settings.get("pending_policy_changes") or [])
        pending.append(entry)
        settings["pending_policy_changes"] = pending
        agent.settings = settings
        flag_modified(agent, "settings")
        self.db.commit()
        return entry

    # -- read -------------------------------------------------------------

    def list_pending(self, agent: Agent) -> List[Dict[str, Any]]:
        """Return all entries on ``agent.settings["pending_policy_changes"]``
        (all statuses; caller filters)."""
        return list(
            (agent.settings or {}).get("pending_policy_changes") or []
        )

    def find_change(
        self, agent: Agent, change_id: str,
    ) -> Optional[Dict[str, Any]]:
        for entry in self.list_pending(agent):
            if entry.get("change_id") == change_id:
                return entry
        return None

    # -- agent comment ----------------------------------------------------

    def record_agent_comment(
        self,
        *,
        agent: Agent,
        change_id: str,
        comment: str,
        objection_reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Stamp the pending entry with the agent's comment.

        Does NOT auto-cancel even if ``objection_reason`` is set —
        objection is a signal to operators, not an agent veto. The
        operator (or platform agent) reviews the objection and decides.
        """
        if not comment or not comment.strip():
            raise AgentPolicyChangeError("comment is required")

        entry = self.find_change(agent, change_id)
        if entry is None:
            raise ChangeNotFoundError(
                f"change_id={change_id!r} not found on agent {agent.id}"
            )
        if entry.get("status") != "pending":
            raise ChangeAlreadyTerminalError(
                f"change_id={change_id!r} is already {entry.get('status')!r}"
            )

        now = datetime.now(timezone.utc).isoformat()
        # Mutate in place inside the JSONB list.
        entry["agent_comment"] = comment[:2000]
        entry["agent_commented_at"] = now
        if objection_reason:
            entry["agent_objection_reason"] = str(objection_reason)[:1000]

        settings = agent.settings or {}
        settings["pending_policy_changes"] = self.list_pending(agent)
        agent.settings = settings
        flag_modified(agent, "settings")
        self.db.commit()
        return entry

    # -- lock in ----------------------------------------------------------

    def lock_in_pending_change(
        self,
        *,
        agent: Agent,
        change_id: str,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Apply the staged fields to the agent's columns and mark
        the entry ``locked_in``.

        Idempotent — calling on an already-terminal entry returns the
        entry unchanged. This is what makes the Celery sweep safe to
        run alongside manual operator lock-ins.
        """
        now = now or datetime.now(timezone.utc)
        entry = self.find_change(agent, change_id)
        if entry is None:
            raise ChangeNotFoundError(
                f"change_id={change_id!r} not found on agent {agent.id}"
            )
        if entry.get("status") != "pending":
            # Already terminal — no-op for idempotency.
            return entry

        # Apply each field to the agent's columns.
        for field, value in (entry.get("fields") or {}).items():
            if field not in DEFERRABLE_FIELDS:
                # Defensive — shouldn't happen since request_policy_change
                # validates, but catches DB-tampering or stale entries
                # from a deprecated field set.
                logger.warning(
                    "lock_in_pending_change: skipping non-deferrable "
                    "field %r on agent %s change %s",
                    field, agent.id, change_id,
                )
                continue
            setattr(agent, field, value)

        entry["status"] = "locked_in"
        entry["locked_in_at"] = now.isoformat()

        settings = agent.settings or {}
        settings["pending_policy_changes"] = self.list_pending(agent)
        agent.settings = settings
        flag_modified(agent, "settings")
        self.db.commit()
        return entry

    # -- cancel -----------------------------------------------------------

    def cancel_pending_change(
        self,
        *,
        agent: Agent,
        change_id: str,
        cancelled_by_user_id: Optional[int],
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Mark a pending entry as cancelled without applying it.

        Used when an operator changes their mind, or when an agent's
        objection is upheld and the operator backs out.
        """
        entry = self.find_change(agent, change_id)
        if entry is None:
            raise ChangeNotFoundError(
                f"change_id={change_id!r} not found on agent {agent.id}"
            )
        if entry.get("status") != "pending":
            raise ChangeAlreadyTerminalError(
                f"change_id={change_id!r} is already {entry.get('status')!r}"
            )

        now = datetime.now(timezone.utc).isoformat()
        entry["status"] = "cancelled"
        entry["cancelled_at"] = now
        entry["cancelled_by_user_id"] = cancelled_by_user_id
        if reason:
            entry["cancel_reason"] = str(reason)[:1000]

        settings = agent.settings or {}
        settings["pending_policy_changes"] = self.list_pending(agent)
        agent.settings = settings
        flag_modified(agent, "settings")
        self.db.commit()
        return entry

    # -- sweep ------------------------------------------------------------

    def sweep_due_lock_ins(self, *, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """Apply lock-in for every pending entry whose ``lock_in_at``
        has elapsed, across every agent.

        Returns the list of applied entries (with their agent_id
        attached) for logging by the Celery task.
        """
        now = now or datetime.now(timezone.utc)
        applied: List[Dict[str, Any]] = []

        # Postgres JSONB doesn't have an easy index on a nested list
        # element's timestamp; iterate over agents that have ANY
        # pending entry and let the in-Python filter sort it out. The
        # number of agents with active pending changes is bounded.
        agents_with_pending = (
            self.db.query(Agent)
            .filter(Agent.settings.op("?")("pending_policy_changes"))
            .all()
        )
        for agent in agents_with_pending:
            for entry in self.list_pending(agent):
                if entry.get("status") != "pending":
                    continue
                lock_in_raw = entry.get("lock_in_at")
                if not lock_in_raw:
                    continue
                try:
                    lock_in_at = datetime.fromisoformat(lock_in_raw)
                except (TypeError, ValueError):
                    logger.warning(
                        "sweep_due_lock_ins: skipping change %r on "
                        "agent %s with malformed lock_in_at=%r",
                        entry.get("change_id"), agent.id, lock_in_raw,
                    )
                    continue
                if lock_in_at.tzinfo is None:
                    lock_in_at = lock_in_at.replace(tzinfo=timezone.utc)
                if lock_in_at > now:
                    continue
                try:
                    locked = self.lock_in_pending_change(
                        agent=agent,
                        change_id=entry["change_id"],
                        now=now,
                    )
                except AgentPolicyChangeError as exc:
                    logger.warning(
                        "sweep_due_lock_ins: lock-in failed for change "
                        "%r on agent %s: %s",
                        entry.get("change_id"), agent.id, exc,
                    )
                    continue
                applied.append({"agent_id": agent.id, **locked})
        return applied
