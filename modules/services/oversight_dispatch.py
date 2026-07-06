"""Oversight dispatch adapter — AEP Phase 1 chokepoint wiring.

Bridges the pure :mod:`oversight_policy_service` resolver into the MCP
dispatcher (``modules/mcp/client_manager.call_tool``, SECTION 1C). That
single chokepoint covers BOTH internal agents and external (pull-model)
agents: the ``ExternalToolGateway`` executes through the same
``call_tool`` path, so deciding here avoids double-deciding per call.
(The gateway's in-process collaboration fallback bypasses MCP transport
and therefore this gate — those tools are autonomous-tier social
primitives; revisit if that set grows teeth.)

Responsibilities:

1. Map a *tool invocation* onto *capabilities* (the discovered tool's
   inferred capability tags) and resolve one
   :class:`OversightDecision` — the most cautious across the tool's
   capabilities wins.
2. Translate decision → dispatcher behavior:
   ``log_only`` never blocks (the soak telemetry IS the recursive
   self-test substrate — every autonomous action on the platform
   exercises the gate that governs it); ``enforced`` blocks the
   blocking levels with an **agent-legible** payload (AEP principle
   #2) that points the agent at the existing lifecycle affordances
   (``request_approval`` / ``contact_human`` / ``escalate_issue``)
   instead of a dead end.

NOT blocking, by ladder semantics:
  * ``autonomous`` / ``observed`` — proceed (observed is audited).
  * ``notify`` — proceed; the non-blocking human notification executor
    is wired separately (a human can intervene, not pre-approve).

Blocking under ``enforced``:
  * ``agent_review`` — a supervising agent (Judge / Ethicist / Guard —
    the platform's deliberate reviewer agents) must approve first.
  * ``human_approval`` / ``dual_control`` — human decision(s) required.
  * ``forbidden`` — capability disabled in this context.

Like :func:`OversightPolicyService.decide`, nothing here raises: an
internal failure collapses to a fail-closed ``human_approval`` decision
that still honors the platform's declared enforcement mode (so a helper
bug during the ``log_only`` soak cannot black out the platform, and
under ``enforced`` it blocks — same posture as the approval gate).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy.orm import Session

from modules.services.oversight_policy_service import (
    LEVEL_AGENT_REVIEW,
    LEVEL_DUAL_CONTROL,
    LEVEL_FORBIDDEN,
    LEVEL_HUMAN_APPROVAL,
    LEVEL_NOTIFY,
    OVERSIGHT_LEVEL_RANKS,
    ENFORCEMENT_ENFORCED,
    OversightDecision,
    OversightPolicyService,
)

logger = logging.getLogger(__name__)


# Levels that block the call under ``enforced``. ``notify`` (rank 3) is
# deliberately absent: it is non-blocking by definition — the human is
# informed and may intervene, not pre-approve.
BLOCKING_LEVELS: frozenset = frozenset(
    {LEVEL_AGENT_REVIEW, LEVEL_HUMAN_APPROVAL, LEVEL_DUAL_CONTROL, LEVEL_FORBIDDEN}
)

# Capability used when a discovered tool carries no capability tags.
# Matches no taxonomy pattern, so the policy document's ``defaults.level``
# applies — new/untagged tools are autonomous-but-audited, not ungoverned.
UNTAGGED_CAPABILITY = "uncategorized"

# Plain-language next steps per blocking level (agents read these
# verbatim — AEP agent-legibility principle).
_NEXT_STEPS: Dict[str, str] = {
    LEVEL_AGENT_REVIEW: (
        "This action needs review by a supervising agent before it can "
        "proceed. Request a review (for example via escalate_issue or "
        "delegate_to_role to a reviewer such as a Judge, Ethicist, or "
        "Guard agent), then retry once approved."
    ),
    LEVEL_HUMAN_APPROVAL: (
        "This action needs human approval before it can proceed. Use "
        "request_approval (or contact_human) to ask an operator, then "
        "retry once approved."
    ),
    LEVEL_DUAL_CONTROL: (
        "This action needs approval from multiple parties before it can "
        "proceed. Use request_approval to start the process; it will "
        "require more than one approver."
    ),
    LEVEL_FORBIDDEN: (
        "This capability is disabled in this context by oversight "
        "policy. Do not retry; if you believe this is wrong, raise it "
        "via escalate_issue or contact_human."
    ),
}


def resolve_tool_oversight(
    db: Session,
    *,
    ecosystem_id: int,
    agent_id: Optional[int],
    tool_name: str,
    server_name: Optional[str] = None,
    server_instance_id: Optional[int] = None,
    capabilities: Optional[Sequence[str]] = None,
) -> OversightDecision:
    """Resolve the oversight decision for one tool invocation.

    Maps the tool onto its capability tags (caller-supplied, else the
    ``mcp_discovered_tools`` row synced at discovery time, else
    :data:`UNTAGGED_CAPABILITY`) and returns the most cautious decision
    across them. Never raises.
    """
    try:
        caps: List[str] = [str(c) for c in (capabilities or []) if c]
        if not caps and server_instance_id is not None:
            from modules.models import MCPDiscoveredTool

            tool_record = (
                db.query(MCPDiscoveredTool)
                .filter(
                    MCPDiscoveredTool.server_instance_id == server_instance_id,
                    MCPDiscoveredTool.tool_name == tool_name,
                )
                .first()
            )
            if tool_record is not None:
                caps = [str(c) for c in (tool_record.capabilities or []) if c]
        if not caps:
            caps = [UNTAGGED_CAPABILITY]

        agent = None
        if agent_id:
            from modules.models import Agent

            agent = db.query(Agent).filter(Agent.id == agent_id).first()

        service = OversightPolicyService(db, ecosystem_id=ecosystem_id)
        decision: Optional[OversightDecision] = None
        for capability in caps:
            candidate = service.decide(capability, agent=agent)
            if decision is None or candidate.rank > decision.rank:
                decision = candidate
        assert decision is not None  # caps is never empty
        return decision
    except Exception as exc:
        logger.exception(
            "resolve_tool_oversight failed for tool %s (server %s, agent %s, "
            "ecosystem %s); failing closed to human_approval: %s",
            tool_name, server_name, agent_id, ecosystem_id, exc,
        )
        return OversightDecision(
            level=LEVEL_HUMAN_APPROVAL,
            rank=OVERSIGHT_LEVEL_RANKS[LEVEL_HUMAN_APPROVAL],
            enforcement=_safe_enforcement(),
            capability=UNTAGGED_CAPABILITY,
            source="dispatch_resolver_error",
            reason=(
                "The oversight resolver hit an internal error, so this "
                "action requires human approval as a safety default."
            ),
        )


def oversight_blocks_call(decision: OversightDecision) -> bool:
    """True when the dispatcher must refuse the call (enforced + blocking level)."""
    return (
        decision.enforcement == ENFORCEMENT_ENFORCED
        and decision.level in BLOCKING_LEVELS
    )


async def apply_oversight(
    db: Session,
    decision: OversightDecision,
    *,
    tool_name: str,
    server_name: Optional[str],
    agent_id: Optional[int],
    ecosystem_id: int,
    tool_args: Optional[Dict[str, Any]] = None,
    conversation_id: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Act on a resolved decision. Returns an error payload to send back
    to the agent, or ``None`` when the call may proceed.

    The one branch with real machinery is **enforced ``agent_review``**:
    instead of a flat refusal, the L2 executor runs — a reviewer agent
    (Guard / Ethicist / Auditor) judges the action via a single direct
    LLM call, the verdict lands on a ``ToolApprovalRequest`` row
    (``decision_source="agent:<slug>"``), and the call proceeds or is
    refused with the reviewer's reasoning. Review failures escalate
    upward to a human approval request; never downward to silent
    passage. Everything else keeps Phase-1 semantics: ``log_only``
    audits and proceeds; other blocking levels refuse with the
    agent-legible payload.
    """
    blocked = oversight_blocks_call(decision)

    if blocked and decision.level == LEVEL_AGENT_REVIEW and agent_id:
        from modules.services.oversight_review_service import run_agent_review

        outcome = await run_agent_review(
            db,
            ecosystem_id=ecosystem_id,
            acting_agent_id=agent_id,
            tool_name=tool_name,
            server_name=server_name,
            tool_args=tool_args,
            conversation_id=conversation_id,
            decision=decision,
        )
        log_oversight_outcome(
            decision,
            tool_name=tool_name,
            server_name=server_name,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            blocked=not outcome.allowed,
        )
        if outcome.allowed:
            return None
        payload = oversight_error_payload(decision, tool_name=tool_name)
        payload["oversight"]["review"] = {
            "status": outcome.status,
            "request_id": outcome.request_id,
            "reason": outcome.reason,
        }
        if outcome.status == "denied":
            payload["next_steps"] = (
                "A reviewer denied this action"
                + (f": {outcome.reason}" if outcome.reason else ".")
                + " Address the concern before retrying, or raise it via "
                "contact_human / escalate_issue if you believe the denial "
                "is mistaken."
            )
        return payload

    # L3 notify executor: the call proceeds, a human is informed and can
    # intervene/undo. Enforced mode only — log_only soaks must stay
    # side-effect-free so the telemetry never spams operators.
    if (
        decision.enforcement == ENFORCEMENT_ENFORCED
        and decision.level == LEVEL_NOTIFY
    ):
        _dispatch_notify(
            db,
            decision,
            tool_name=tool_name,
            server_name=server_name,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
        )

    log_oversight_outcome(
        decision,
        tool_name=tool_name,
        server_name=server_name,
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        blocked=blocked,
    )
    if blocked:
        return oversight_error_payload(decision, tool_name=tool_name)
    return None


def _dispatch_notify(
    db: Session,
    decision: OversightDecision,
    *,
    tool_name: str,
    server_name: Optional[str],
    agent_id: Optional[int],
    ecosystem_id: int,
) -> bool:
    """Non-blocking human notification for an enforced ``notify`` action.

    Targeting mirrors the approval gate's default dispatcher (ecosystem
    superadmin, falling back to a global superuser). Failure NEVER blocks
    the call — notify sits below human_approval on the ladder by design —
    but it is logged loudly: a silently-failing notification would quietly
    degrade the "a human can intervene" property this level promises.
    """
    try:
        from modules.models import User, UserEcosystemMembership
        from modules.services.notification_service import NotificationService

        recipient = (
            db.query(User)
            .join(
                UserEcosystemMembership,
                UserEcosystemMembership.user_id == User.id,
            )
            .filter(
                UserEcosystemMembership.ecosystem_id == ecosystem_id,
                User.is_superuser == True,  # noqa: E712
            )
            .first()
        )
        if recipient is None:
            recipient = (
                db.query(User).filter(User.is_superuser == True).first()  # noqa: E712
            )
        if recipient is None:
            logger.warning(
                "oversight.notify: no superuser available to inform for "
                "tool=%s ecosystem=%s — notify level is degraded to "
                "observed for this call",
                tool_name, ecosystem_id,
            )
            return False

        NotificationService(db).send_notification(
            user_id=recipient.id,
            ecosystem_id=ecosystem_id,
            subject=f"Oversight notice: {tool_name}",
            message=(
                f"Agent {agent_id} performed '{tool_name}' on "
                f"'{server_name or '?'}' under oversight level 'notify' "
                f"(capability '{decision.capability}'). The action has "
                f"already proceeded; you may review and intervene.\n\n"
                f"Policy reason: {decision.reason or '(none)'}"
            ),
            priority="normal",
            metadata={
                "kind": "oversight_notify",
                "capability": decision.capability,
                "tool_name": tool_name,
                "agent_id": agent_id,
                "oversight_source": decision.source,
            },
        )
        return True
    except Exception as exc:
        logger.warning(
            "oversight.notify: failed to send notification for tool=%s "
            "ecosystem=%s (call proceeded; the human-intervention property "
            "is degraded for this call): %s",
            tool_name, ecosystem_id, exc,
        )
        return False


def oversight_error_payload(
    decision: OversightDecision, *, tool_name: str
) -> Dict[str, Any]:
    """Agent-legible refusal payload for a blocked call.

    Conventional tool-result shape (``success`` / ``error``) plus a
    structured ``oversight`` block and a ``next_steps`` affordance, so a
    model that has never seen AEP still knows exactly what happened and
    what to do about it.
    """
    return {
        "success": False,
        "error": (
            f"Tool call '{tool_name}' was not executed: oversight policy "
            f"requires level '{decision.level}' for capability "
            f"'{decision.capability}'."
        ),
        "oversight_status": "blocked",
        "oversight": {
            "level": decision.level,
            "capability": decision.capability,
            "source": decision.source,
            "floors_applied": list(decision.floors_applied),
            "reason": decision.reason,
        },
        "next_steps": _NEXT_STEPS.get(decision.level, _NEXT_STEPS[LEVEL_HUMAN_APPROVAL]),
    }


def log_oversight_outcome(
    decision: OversightDecision,
    *,
    tool_name: str,
    server_name: Optional[str],
    agent_id: Optional[int],
    ecosystem_id: int,
    blocked: bool,
) -> None:
    """One structured soak/audit line per dispatch-gated call.

    Complements the per-capability ``oversight.decision`` lines from the
    resolver with the dispatch-level outcome (the max across the tool's
    capabilities, and whether the call was actually blocked).
    """
    logger.info(
        "[OVERSIGHT %s] tool=%s server=%s agent=%s ecosystem=%s level=%s "
        "capability=%s source=%s floors=%s blocked=%s",
        decision.enforcement,
        tool_name,
        server_name,
        agent_id,
        ecosystem_id,
        decision.level,
        decision.capability,
        decision.source,
        list(decision.floors_applied) or "-",
        blocked,
    )


def _safe_enforcement() -> str:
    """Platform enforcement mode for fail-closed decisions; never raises."""
    try:
        from modules.services.oversight_policy_service import (
            ENFORCEMENT_LOG_ONLY,
            _load_platform_yaml,
        )

        mode = str((_load_platform_yaml() or {}).get("enforcement") or "").strip()
        return mode if mode in ("disabled", "log_only", "enforced") else ENFORCEMENT_LOG_ONLY
    except Exception:
        from modules.services.oversight_policy_service import ENFORCEMENT_LOG_ONLY

        return ENFORCEMENT_LOG_ONLY


__all__ = [
    "BLOCKING_LEVELS",
    "UNTAGGED_CAPABILITY",
    "apply_oversight",
    "resolve_tool_oversight",
    "oversight_blocks_call",
    "oversight_error_payload",
    "log_oversight_outcome",
]
