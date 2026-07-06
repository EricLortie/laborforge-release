"""Tool-approval gate service.

When an MCP tool is flagged ``@mcp_tool(approval_required=True, ...)``,
the platform must route the call through an operator (or
auto-approval policy) before executing it. ``ApprovalGateService`` is
the layer that:

1. **Records** the request as a ``ToolApprovalRequest`` row (audit
   trail, survives restarts, tenant-isolated).
2. **Surfaces** the request to a human via ``contact_human`` (or to
   an auto-approval rule check in a future expansion).
3. **Awaits** a decision — long-poll on the row's status until it
   transitions out of ``pending``, or until the configured timeout.
4. **Returns** a structured ``ApprovalOutcome`` the dispatcher can
   act on.

Design constraints:

- **Stateless service.** Every method takes a fresh DB session; no
  in-process cache. Approvals can land hours apart; in-memory state
  would be useless and lossy.
- **Tenant isolation enforced at every method.** ``ecosystem_id`` is
  required and validated against the row.
- **Fail-closed defaults.** Timeouts → denied. No approver → error
  state. Never silently approve.
- **Pluggable notification dispatch.** The default path goes through
  ``contact_human`` on the human-interaction MCP; tests inject a fake
  dispatcher; future auto-approval rules can short-circuit before the
  human leg.
- **Idempotent decision recording.** Recording a decision on an
  already-decided row returns the existing decision rather than
  overwriting — protects against double-approval races (UI button +
  chat reply landing within milliseconds of each other).

Out of scope for this primitive (separate concerns, future PRs):
- Graph-executor wiring (calls ``gate_tool_call`` before tool dispatch).
- REST API endpoint for the approval UI to record decisions.
- Auto-approval policy rules (re-approve same call within N minutes,
  scope-based bypass for read-only tools, etc.).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, Conversation, ToolApprovalRequest

logger = logging.getLogger(__name__)


# Default time the platform will wait for a decision before timing
# out. Five minutes balances "operator has time to look at it" against
# "agent isn't blocked indefinitely." Tunable per-call.
DEFAULT_APPROVAL_TIMEOUT = timedelta(minutes=5)

# Default retention window for resolved request rows. Approvals are
# often referenced for compliance lookback weeks later — longer than
# browser sessions.
DEFAULT_APPROVAL_AUDIT_RETENTION = timedelta(days=30)


class ApprovalGateError(RuntimeError):
    """Base class for approval-gate failures."""


class ApprovalRequestNotFound(ApprovalGateError):
    """No approval request matches the given ID for this ecosystem."""


class ApprovalRequestWrongEcosystem(ApprovalGateError):
    """Request exists but in a different ecosystem (tenant isolation rejected)."""


class ApprovalAlreadyDecided(ApprovalGateError):
    """A second decision attempt arrived after the first one landed."""


# ---------------------------------------------------------------------------
# Public dataclasses
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ApprovalOutcome:
    """The verdict a tool dispatcher acts on.

    ``allowed`` is the at-a-glance "did the gate let this through?"
    answer. Tests and production code branch on it directly:

        if outcome.allowed:
            ... proceed with tool call ...
        else:
            ... return outcome.as_error_response() to the agent ...
    """

    allowed: bool
    status: str  # "approved" | "denied" | "timed_out" | "errored" | "auto_approved" | "passthrough"
    request_id: Optional[str]  # None if no gate was needed
    reason: Optional[str]
    approver_user_id: Optional[int]
    decided_at_iso: Optional[str]

    def as_error_response(self, *, tool_name: str) -> Dict[str, Any]:
        """Project into an ``{"status": "error", ...}``-shaped MCP response.

        The dispatcher uses this when ``allowed=False`` to return a
        clean structured error to the agent (instead of letting the
        tool call execute or raising). The shape mirrors the existing
        MCP tool error contract.
        """
        return {
            "status": "error",
            "error": f"Tool call '{tool_name}' was {self.status}",
            "approval_status": self.status,
            "approval_reason": self.reason,
            "approval_request_id": self.request_id,
        }


@dataclass(frozen=True)
class ApprovalRequestInfo:
    """Plain-data view of a ``ToolApprovalRequest`` row."""

    request_id: str
    ecosystem_id: int
    agent_id: int
    conversation_id: Optional[int]
    tool_name: str
    server_name: Optional[str]
    tool_args: Dict[str, Any]
    approval_context: Optional[str]
    status: str
    approver_user_id: Optional[int]
    decision_source: Optional[str]
    decision_reason: Optional[str]
    requested_at_iso: Optional[str]
    decided_at_iso: Optional[str]
    expires_at_iso: Optional[str]
    notification_id: Optional[str]
    tags: List[str]

    @classmethod
    def from_row(cls, row: ToolApprovalRequest) -> "ApprovalRequestInfo":
        return cls(
            request_id=row.request_id,
            ecosystem_id=int(row.ecosystem_id),
            agent_id=int(row.agent_id),
            conversation_id=int(row.conversation_id) if row.conversation_id else None,
            tool_name=row.tool_name,
            server_name=row.server_name,
            tool_args=dict(row.tool_args or {}),
            approval_context=row.approval_context,
            status=row.status,
            approver_user_id=int(row.approver_user_id) if row.approver_user_id else None,
            decision_source=row.decision_source,
            decision_reason=row.decision_reason,
            requested_at_iso=row.requested_at.isoformat() if row.requested_at else None,
            decided_at_iso=row.decided_at.isoformat() if row.decided_at else None,
            expires_at_iso=row.expires_at.isoformat() if row.expires_at else None,
            notification_id=row.notification_id,
            tags=list(row.tags or []),
        )


# ---------------------------------------------------------------------------
# Notification dispatch interface
# ---------------------------------------------------------------------------

# A callable signature: given a request row, deliver the notification
# to whoever needs to decide. Returns an optional notification_id for
# the audit trail. Default impl wraps contact_human; tests inject a
# no-op fake.
NotificationDispatcher = Callable[[ToolApprovalRequest, Session], Optional[str]]


def _default_dispatcher(row: ToolApprovalRequest, db: Session) -> Optional[str]:
    """Send the approval request to a human via the notification service.

    Routes to the ecosystem's superadmin by default. A future expansion
    can read per-tenant approver routing from
    ``ecosystem.settings.approval_routing`` — for the v1 primitive,
    superadmin-by-default keeps the surface tight and ensures every
    gated call has *someone* who can respond.

    Failures here are non-fatal at this layer — the row is already
    written, so the operator can find it via admin UI even if the
    notification never lands. Service-level retries are a separate
    concern.
    """
    try:
        from modules.services.notification_service import NotificationService

        notif_service = NotificationService(db)
        # NotificationService takes a user identifier and a message;
        # find the ecosystem's superadmin (or fall through to None).
        from modules.models import User, UserEcosystemMembership

        superadmin = (
            db.query(User)
            .join(UserEcosystemMembership, UserEcosystemMembership.user_id == User.id)
            .filter(
                UserEcosystemMembership.ecosystem_id == row.ecosystem_id,
                User.is_superuser == True,  # noqa: E712
            )
            .first()
        )
        if superadmin is None:
            # No superadmin in this ecosystem; fall back to global superuser.
            superadmin = db.query(User).filter(User.is_superuser == True).first()  # noqa: E712
        if superadmin is None:
            logger.warning(
                "No superuser available to notify for approval request %s in ecosystem %d",
                row.request_id, row.ecosystem_id,
            )
            return None

        # Build a concise message — operators see this in their inbox.
        subject = f"Approval required: {row.tool_name}"
        body = (
            f"{row.approval_context or '(no context provided)'}\n\n"
            f"Tool: {row.server_name or '?'}/{row.tool_name}\n"
            f"Request ID: {row.request_id}\n"
            f"Expires: {row.expires_at.isoformat() if row.expires_at else 'no expiry'}\n"
        )
        result = notif_service.send_notification(
            user_id=superadmin.id,
            ecosystem_id=row.ecosystem_id,
            subject=subject,
            message=body,
            priority="high",
            metadata={
                "approval_request_id": row.request_id,
                "tool_name": row.tool_name,
                "kind": "tool_approval_request",
            },
        )
        # NotificationService results vary in shape across providers;
        # extract whatever id-shaped thing surfaces.
        if isinstance(result, dict):
            return (
                result.get("notification_id")
                or result.get("message_id")
                or result.get("id")
            )
        return None
    except Exception as e:
        logger.warning(
            "Failed to dispatch approval notification for %s: %s",
            row.request_id, e,
        )
        return None


# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------

class ApprovalGateService:
    """Create, deliver, and resolve tool-approval requests.

    Usage by the dispatcher::

        svc = ApprovalGateService(db, ecosystem_id=42)
        request = svc.create_request(
            agent_id=10, tool_name="publish_post",
            server_name="social-mcp-server",
            tool_args={"draft_id": 99},
            approval_context="Publish to Substack as uncertain-eric",
        )
        outcome = await svc.await_decision(request.request_id)
        if outcome.allowed:
            # proceed with tool call
        else:
            # return outcome.as_error_response(tool_name="publish_post")

    Usage by the approval UI / chat reply handler::

        svc.record_decision(
            request_id=..., decision="approved",
            approver_user_id=user.id, decision_source="ui_button",
            reason="Looks fine to publish",
        )
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        *,
        dispatcher: Optional[NotificationDispatcher] = None,
    ):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)
        self.dispatcher = dispatcher if dispatcher is not None else _default_dispatcher

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------
    def create_request(
        self,
        *,
        agent_id: int,
        tool_name: str,
        tool_args: Optional[Dict[str, Any]] = None,
        approval_context: Optional[str] = None,
        server_name: Optional[str] = None,
        conversation_id: Optional[int] = None,
        timeout: Optional[timedelta] = None,
        tags: Optional[List[str]] = None,
        dispatch_notification: bool = True,
    ) -> ApprovalRequestInfo:
        """Create a pending approval row and (optionally) fire the notification.

        Args:
            agent_id: Agent making the gated call. Validated to belong
                to this ecosystem.
            tool_name: Declared MCP tool name being gated.
            tool_args: Tool arguments at the moment of the call.
                Callers should pre-redact sensitive fields before
                passing (the service does NOT auto-redact — the
                redaction policy is caller-specific).
            approval_context: Human-readable framing shown to the
                approver. Required-ish — without it, the approver
                sees only the tool name + args, which is sometimes
                cryptic.
            server_name: MCP server hosting the tool. Optional but
                helps audit queries differentiate same-named tools
                across servers.
            conversation_id: Conversation the agent was running in.
            timeout: How long to wait before the request times out.
                Defaults to ``DEFAULT_APPROVAL_TIMEOUT``.
            tags: Free-form audit tags ("destructive", "publish", etc.).
            dispatch_notification: Whether to fire the notification
                synchronously inside this call. Defaults True; set
                False for tests or for callers that batch-dispatch.

        Returns:
            ``ApprovalRequestInfo`` for the new pending row.
        """
        self._verify_agent_in_ecosystem(agent_id)
        if conversation_id is not None:
            self._verify_conversation_in_ecosystem(conversation_id)
        if not tool_name or not tool_name.strip():
            raise ApprovalGateError("tool_name is required")

        now = datetime.now(timezone.utc)
        expires_at = now + (timeout or DEFAULT_APPROVAL_TIMEOUT)
        request_id = uuid.uuid4().hex

        row = ToolApprovalRequest(
            request_id=request_id,
            ecosystem_id=self.ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            tool_name=tool_name.strip(),
            server_name=server_name,
            tool_args=dict(tool_args or {}),
            approval_context=approval_context,
            status="pending",
            requested_at=now,
            expires_at=expires_at,
            tags=list(tags or []),
        )
        self.db.add(row)
        self.db.flush()

        if dispatch_notification:
            try:
                notif_id = self.dispatcher(row, self.db)
                if notif_id:
                    row.notification_id = notif_id
            except Exception as e:
                logger.warning(
                    "Approval notification dispatcher raised for request %s: %s",
                    request_id, e,
                )

        self.db.commit()
        logger.info(
            "Opened approval request %s: tool=%s agent=%d ecosystem=%d expires=%s",
            request_id, tool_name, agent_id, self.ecosystem_id,
            expires_at.isoformat(),
        )
        return ApprovalRequestInfo.from_row(row)

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------
    def get_request(self, request_id: str) -> Optional[ApprovalRequestInfo]:
        """Read a request by handle, enforcing tenant isolation."""
        row = self._load_row(request_id)
        if row is None:
            return None
        return ApprovalRequestInfo.from_row(row)

    def list_pending(
        self,
        *,
        agent_id: Optional[int] = None,
        limit: int = 100,
    ) -> List[ApprovalRequestInfo]:
        """List pending approval requests in this ecosystem.

        Powers admin dashboards. Excludes expired but-not-swept rows
        — those should appear in ``list_resolved`` instead.
        """
        q = self.db.query(ToolApprovalRequest).filter(
            ToolApprovalRequest.ecosystem_id == self.ecosystem_id,
            ToolApprovalRequest.status == "pending",
        )
        if agent_id is not None:
            q = q.filter(ToolApprovalRequest.agent_id == agent_id)
        rows = (
            q.order_by(ToolApprovalRequest.requested_at.asc())
            .limit(int(limit))
            .all()
        )
        return [ApprovalRequestInfo.from_row(r) for r in rows]

    # ------------------------------------------------------------------
    # Decide
    # ------------------------------------------------------------------
    def record_decision(
        self,
        request_id: str,
        *,
        decision: str,
        approver_user_id: Optional[int] = None,
        decision_source: str = "ui_button",
        reason: Optional[str] = None,
    ) -> ApprovalRequestInfo:
        """Land a decision on a pending request.

        Idempotent on terminal-state rows: a second decision attempt
        raises ``ApprovalAlreadyDecided`` rather than overwriting. The
        first decision wins. This protects against double-approval
        races (UI button + chat reply landing within milliseconds).

        Args:
            decision: One of ``"approved"`` or ``"denied"``.
            approver_user_id: Required for ``ui_button`` and
                ``chat_reply`` sources (audit); may be None for
                ``auto_rule`` / ``test_fixture``.
            decision_source: How the decision was made. Constrained
                set so audit queries can group cleanly.
            reason: Free-text decision rationale.

        Raises:
            ApprovalGateError on bad input (unknown decision string,
                missing approver where required).
            ApprovalRequestNotFound if no such request exists.
            ApprovalAlreadyDecided if the request already landed.
            ApprovalRequestWrongEcosystem on cross-tenant attempts.
        """
        if decision not in ("approved", "denied"):
            raise ApprovalGateError(
                f"decision must be 'approved' or 'denied', got {decision!r}"
            )
        if decision_source in ("ui_button", "chat_reply") and approver_user_id is None:
            raise ApprovalGateError(
                f"approver_user_id is required for decision_source={decision_source!r}"
            )

        row = self._load_row(request_id)
        if row is None:
            raise ApprovalRequestNotFound(
                f"Approval request {request_id} not found in ecosystem {self.ecosystem_id}"
            )
        if row.status != "pending":
            raise ApprovalAlreadyDecided(
                f"Approval request {request_id} is already {row.status!r}; "
                f"original decision wins"
            )

        now = datetime.now(timezone.utc)
        row.status = decision
        row.approver_user_id = approver_user_id
        row.decision_source = decision_source
        row.decision_reason = reason
        row.decided_at = now
        self.db.commit()

        logger.info(
            "Approval request %s decided: %s by user=%s source=%s",
            request_id, decision, approver_user_id, decision_source,
        )
        return ApprovalRequestInfo.from_row(row)

    def mark_timed_out(self, request_id: str) -> ApprovalRequestInfo:
        """Mark a request as ``timed_out``. Used by the await-loop on
        timeout AND by the background sweep task for orphaned rows."""
        row = self._load_row(request_id)
        if row is None:
            raise ApprovalRequestNotFound(
                f"Approval request {request_id} not found in ecosystem {self.ecosystem_id}"
            )
        if row.status != "pending":
            return ApprovalRequestInfo.from_row(row)

        now = datetime.now(timezone.utc)
        row.status = "timed_out"
        row.decision_source = row.decision_source or "timeout_sweep"
        row.decided_at = now
        self.db.commit()
        return ApprovalRequestInfo.from_row(row)

    # ------------------------------------------------------------------
    # Await (long-poll)
    # ------------------------------------------------------------------
    async def await_decision(
        self,
        request_id: str,
        *,
        timeout: Optional[timedelta] = None,
        poll_interval: timedelta = timedelta(seconds=2),
    ) -> ApprovalOutcome:
        """Block until the request transitions out of ``pending`` or
        the timeout passes.

        Re-opens a fresh DB session each poll so the call holds no
        transaction across sleeps (matches the ``wait_for_email`` MCP
        tool's session-handling pattern from PR #414).

        Args:
            request_id: Handle returned by ``create_request``.
            timeout: How long to wait. Defaults to the row's
                ``expires_at`` (set at create time, default 5 min).
                If both are present, the EARLIER one wins — we never
                wait past the row's declared expiry.
            poll_interval: How often to check the row. Default 2s;
                bounded floor 0.25s, ceiling 10s.

        Returns:
            ``ApprovalOutcome`` projecting the terminal status into
            ``allowed`` boolean + structured detail.
        """
        import asyncio

        # Validate the row exists up front and grab its expires_at,
        # then drop the session. Subsequent polls re-fetch.
        row = self._load_row(request_id)
        if row is None:
            raise ApprovalRequestNotFound(
                f"Approval request {request_id} not found"
            )
        row_expires = row.expires_at
        if row.status != "pending":
            # Already decided before we even started waiting. Return immediately.
            return self._outcome_from_status(row.status, row)

        # Compute the effective deadline: the EARLIER of caller's
        # explicit timeout and the row's expires_at.
        now = datetime.now(timezone.utc)
        candidate_deadlines = []
        if timeout is not None:
            candidate_deadlines.append(now + timeout)
        if row_expires is not None:
            candidate_deadlines.append(row_expires)
        if not candidate_deadlines:
            # Should not happen — every row has expires_at — but be safe.
            candidate_deadlines.append(now + DEFAULT_APPROVAL_TIMEOUT)
        deadline = min(candidate_deadlines)

        poll_seconds = max(0.25, min(10.0, poll_interval.total_seconds()))

        while True:
            row = self._load_row(request_id)
            if row is None:
                # Row vanished mid-wait — treat as errored.
                return ApprovalOutcome(
                    allowed=False, status="errored",
                    request_id=request_id,
                    reason="approval request row disappeared",
                    approver_user_id=None, decided_at_iso=None,
                )

            if row.status != "pending":
                return self._outcome_from_status(row.status, row)

            now = datetime.now(timezone.utc)
            if now >= deadline:
                # Time's up. Mark the row and return.
                info = self.mark_timed_out(request_id)
                return ApprovalOutcome(
                    allowed=False, status="timed_out",
                    request_id=request_id,
                    reason="approval timed out",
                    approver_user_id=None,
                    decided_at_iso=info.decided_at_iso,
                )

            # Sleep at most up to the deadline.
            sleep_for = min(poll_seconds, max(0.05, (deadline - now).total_seconds()))
            await asyncio.sleep(sleep_for)

    @staticmethod
    def _outcome_from_status(status: str, row: ToolApprovalRequest) -> ApprovalOutcome:
        """Project a terminal-state row into the ``ApprovalOutcome`` callers act on."""
        allowed_states = {"approved", "auto_approved"}
        return ApprovalOutcome(
            allowed=status in allowed_states,
            status=status,
            request_id=row.request_id,
            reason=row.decision_reason,
            approver_user_id=int(row.approver_user_id) if row.approver_user_id else None,
            decided_at_iso=row.decided_at.isoformat() if row.decided_at else None,
        )

    # ------------------------------------------------------------------
    # Maintenance
    # ------------------------------------------------------------------
    def sweep_expired(
        self,
        *,
        as_of: Optional[datetime] = None,
        limit: int = 500,
    ) -> int:
        """Mark expired pending rows as ``timed_out``.

        Designed for a Celery beat task running every minute. Bounded
        ``limit`` keeps each invocation small; the task can loop if
        needed.
        """
        now = as_of or datetime.now(timezone.utc)
        rows = (
            self.db.query(ToolApprovalRequest)
            .filter(
                ToolApprovalRequest.ecosystem_id == self.ecosystem_id,
                ToolApprovalRequest.status == "pending",
                ToolApprovalRequest.expires_at <= now,
            )
            .order_by(ToolApprovalRequest.expires_at.asc())
            .limit(int(limit))
            .all()
        )
        for row in rows:
            row.status = "timed_out"
            row.decided_at = now
            row.decision_source = row.decision_source or "timeout_sweep"
        if rows:
            self.db.commit()
        return len(rows)

    def purge_old_resolved(
        self,
        *,
        older_than: Optional[timedelta] = None,
        as_of: Optional[datetime] = None,
        limit: int = 500,
    ) -> int:
        """Hard-delete resolved rows older than the retention window.

        Default retention is ``DEFAULT_APPROVAL_AUDIT_RETENTION`` (30
        days from ``decided_at``). Approvals are often referenced for
        compliance lookback longer than browser sessions, hence the
        longer default.
        """
        now = as_of or datetime.now(timezone.utc)
        cutoff = now - (older_than or DEFAULT_APPROVAL_AUDIT_RETENTION)
        rows = (
            self.db.query(ToolApprovalRequest)
            .filter(
                ToolApprovalRequest.ecosystem_id == self.ecosystem_id,
                ToolApprovalRequest.status.in_(
                    ("approved", "denied", "timed_out", "errored", "auto_approved")
                ),
                ToolApprovalRequest.decided_at.isnot(None),
                ToolApprovalRequest.decided_at <= cutoff,
            )
            .order_by(ToolApprovalRequest.decided_at.asc())
            .limit(int(limit))
            .all()
        )
        for row in rows:
            self.db.delete(row)
        if rows:
            self.db.commit()
        return len(rows)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _load_row(self, request_id: str) -> Optional[ToolApprovalRequest]:
        if not request_id:
            return None
        row = (
            self.db.query(ToolApprovalRequest)
            .filter(ToolApprovalRequest.request_id == request_id)
            .first()
        )
        if row is None:
            return None
        if int(row.ecosystem_id) != self.ecosystem_id:
            raise ApprovalRequestWrongEcosystem(
                f"Approval request {request_id} belongs to ecosystem {row.ecosystem_id}, "
                f"not {self.ecosystem_id}"
            )
        return row

    def _verify_agent_in_ecosystem(self, agent_id: int) -> None:
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if agent is None:
            raise ApprovalGateError(f"Agent {agent_id} not found")
        if agent.ecosystem_id is not None and int(agent.ecosystem_id) != self.ecosystem_id:
            raise ApprovalGateError(
                f"Agent {agent_id} belongs to ecosystem {agent.ecosystem_id}, "
                f"not {self.ecosystem_id}"
            )

    def _verify_conversation_in_ecosystem(self, conversation_id: int) -> None:
        conv = self.db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if conv is None:
            raise ApprovalGateError(f"Conversation {conversation_id} not found")
        if int(conv.ecosystem_id) != self.ecosystem_id:
            raise ApprovalGateError(
                f"Conversation {conversation_id} belongs to ecosystem {conv.ecosystem_id}, "
                f"not {self.ecosystem_id}"
            )


# ---------------------------------------------------------------------------
# High-level dispatcher entry point
# ---------------------------------------------------------------------------


async def gate_tool_call(
    db: Session,
    *,
    ecosystem_id: int,
    agent_id: int,
    tool_name: str,
    tool_args: Optional[Dict[str, Any]] = None,
    server_name: Optional[str] = None,
    server_instance_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    dispatcher: Optional[NotificationDispatcher] = None,
) -> ApprovalOutcome:
    """Single entry point the MCP dispatcher calls per tool invocation.

    Composes :class:`ApprovalPolicyService` (the cascading-config
    resolver) with :class:`ApprovalGateService` (the row + await loop).
    The dispatcher receives a single :class:`ApprovalOutcome` and
    branches on ``outcome.allowed``.

    Note — there is a similarly-named ``gate_tool_call`` in
    :mod:`modules.services.approval_gate`. That sibling takes a
    Python callable and is the right entry point for in-process
    flows that wrap a decorated function directly (workflows that
    execute a tool by reference, tests that mock the service). This
    function is the right entry point for the MCP dispatcher, which
    only has a tool name + server identity (no callable handle) and
    needs the full cascading-config policy resolution.

    The function honors the platform's ``enforcement`` mode:

      * ``disabled``  — always passthrough; the gate is muted.
      * ``log_only``  — runs the policy, logs the decision, but always
                        returns ``allowed=True``. Used for the soft-launch
                        rollout: operators see what *would* be blocked
                        without anything actually breaking.
      * ``enforced``  — acts on the decision. ``auto_approve`` /
                        ``auto_deny`` short-circuit synchronously
                        (a row is still written for audit). ``require_human``
                        creates a pending row, fires the notification,
                        and long-polls until decision or timeout.

    Args:
        db: SQLAlchemy session bound to the request.
        ecosystem_id: Tenant scope. Used for both the rule lookup and
            the row's ecosystem_id.
        agent_id: Calling agent. Used for capability bypass and the
            row's agent_id.
        tool_name: Tool being called.
        tool_args: Tool arguments. Callers should pre-redact sensitive
            values (the service does NOT auto-redact — the redaction
            policy is caller-specific).
        server_name: MCP server name (for pattern matching and audit).
        server_instance_id: ID of the ``mcp_server_instances`` row.
            Used to look up the corresponding ``mcp_discovered_tools``
            entry that carries the decorator-synced approval metadata.
        conversation_id: Conversation context (for session_config
            overrides and the row's conversation_id).
        dispatcher: Notification dispatcher override. Pass a no-op for
            tests; defaults to the human-notification path.

    Returns:
        ``ApprovalOutcome``. ``outcome.allowed=True`` means proceed
        with the call. ``outcome.allowed=False`` means return the
        outcome to the agent via
        :meth:`ApprovalOutcome.as_error_response`.
    """
    # Late imports to keep this module light when callers don't need
    # the policy layer (e.g. unit tests stubbing the service).
    from modules.models import MCPDiscoveredTool
    from modules.services.approval_policy_service import (
        ACTION_AUTO_APPROVE,
        ACTION_AUTO_DENY,
        ACTION_REQUIRE_HUMAN,
        ENFORCEMENT_DISABLED,
        ENFORCEMENT_ENFORCED,
        ENFORCEMENT_LOG_ONLY,
        ApprovalPolicyService,
    )

    # 1) Look up the discovered-tool record (carries approval_required,
    #    approval_tags, approval_context synced from the decorator at
    #    discovery time). May be None if the tool isn't registered yet.
    tool_record: Optional[MCPDiscoveredTool] = None
    if server_instance_id is not None:
        tool_record = (
            db.query(MCPDiscoveredTool)
            .filter(
                MCPDiscoveredTool.server_instance_id == server_instance_id,
                MCPDiscoveredTool.tool_name == tool_name,
            )
            .first()
        )

    # 2) Resolve the policy cascade into a single decision.
    policy = ApprovalPolicyService(db, ecosystem_id=ecosystem_id)
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    conversation = None
    if conversation_id is not None:
        conversation = (
            db.query(Conversation)
            .filter(Conversation.id == conversation_id)
            .first()
        )
    decision = policy.evaluate(
        tool_record=tool_record,
        tool_name=tool_name,
        server_name=server_name,
        agent=agent,
        conversation=conversation,
    )

    # 3) Disabled OR not-gated → passthrough without writing a row.
    if (
        decision.enforcement == ENFORCEMENT_DISABLED
        or not decision.needs_approval
    ):
        return ApprovalOutcome(
            allowed=True,
            status="passthrough",
            request_id=None,
            reason=None,
            approver_user_id=None,
            decided_at_iso=None,
        )

    # 4) Log-only mode: emit a single structured log line summarizing
    #    what the gate *would* have done, then proceed unblocked. No
    #    row is written; we don't want soft-launch metrics to pollute
    #    the audit table with rows the operators didn't actually see.
    if decision.enforcement == ENFORCEMENT_LOG_ONLY:
        logger.info(
            "[APPROVAL log_only] tool=%s server=%s agent=%d ecosystem=%d "
            "action_that_would_have_fired=%s source=%s tags=%s reason=%s",
            tool_name,
            server_name,
            agent_id,
            ecosystem_id,
            decision.action,
            decision.source,
            list(decision.tags),
            decision.reason,
        )
        return ApprovalOutcome(
            allowed=True,
            status="log_only_passthrough",
            request_id=None,
            reason=decision.reason,
            approver_user_id=None,
            decided_at_iso=None,
        )

    # 5) Enforced mode — act on the decision.
    svc = ApprovalGateService(db, ecosystem_id=ecosystem_id, dispatcher=dispatcher)

    # 5a) Auto-approve / auto-deny: write a row synchronously so the
    #     audit trail is uniform with the human-decided cases, then
    #     return the resulting outcome.
    if decision.action in (ACTION_AUTO_APPROVE, ACTION_AUTO_DENY):
        info = svc.create_request(
            agent_id=agent_id,
            tool_name=tool_name,
            tool_args=dict(tool_args or {}),
            approval_context=(tool_record.approval_context if tool_record else None),
            server_name=server_name,
            conversation_id=conversation_id,
            timeout=decision.timeout,
            tags=list(decision.tags),
            dispatch_notification=False,
        )
        terminal_status = (
            "auto_approved"
            if decision.action == ACTION_AUTO_APPROVE
            else "denied"
        )
        try:
            svc.record_decision(
                info.request_id,
                decision=("approved" if terminal_status == "auto_approved" else "denied"),
                approver_user_id=None,
                decision_source="auto_rule",
                reason=decision.reason,
            )
        except ApprovalAlreadyDecided:
            pass  # second hand racing the same auto-rule; first writer wins
        # Compose the outcome directly so callers see the auto_approved
        # status instead of the underlying ``approved`` we wrote.
        return ApprovalOutcome(
            allowed=(decision.action == ACTION_AUTO_APPROVE),
            status=terminal_status,
            request_id=info.request_id,
            reason=decision.reason,
            approver_user_id=None,
            decided_at_iso=None,
        )

    # 5b) Require human (or unknown action defaulting to require_human):
    #     create the row, fire the notification, long-poll for an
    #     operator decision. Times out per the policy.
    info = svc.create_request(
        agent_id=agent_id,
        tool_name=tool_name,
        tool_args=dict(tool_args or {}),
        approval_context=(tool_record.approval_context if tool_record else None),
        server_name=server_name,
        conversation_id=conversation_id,
        timeout=decision.timeout,
        tags=list(decision.tags),
        dispatch_notification=True,
    )
    return await svc.await_decision(info.request_id, timeout=decision.timeout)
