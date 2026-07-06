"""Agent-review executor — the AEP L2 (``agent_review``) oversight tier.

A second agent — a deliberate reviewer such as Guard, Ethicist, or Auditor
— approves or denies a gated action before it commits. **Oversight without
humans**: L2 keeps the platform fully agential while still putting an
independent judgment between an autonomous principal and a sensitive
action.

Flow (invoked from ``oversight_dispatch.apply_oversight`` when an
*enforced* decision lands at ``agent_review``):

1. Resolve the reviewer: ``review.reviewers`` slugs from the merged
   oversight policy (platform document → tenant overlay), resolved
   tenant-first then admin system agents. The acting agent is never its
   own reviewer.
2. Invoke the reviewer as a **single direct LLM call** — no Conversation
   row, no LangGraph turn, no tools. This is deliberate, twice over:
   a graph turn would let the reviewer's own tool calls re-enter the
   oversight dispatcher (review-of-review recursion), and the
   conversation-spawning pattern is exactly what produced the stub-convo
   slop class (#727). The reviewer's persona/instructions still shape
   the judgment; only the transport is lean.
3. Record the verdict on a ``ToolApprovalRequest`` row
   (``decision_source="agent:<slug>"``) — same lifecycle, audit, and
   retention as human approvals, queryable alongside them.

**Fails toward more oversight, never less** (inverting the legacy
``task_approval_service`` posture, which auto-approves on error):

* no reviewer available        → escalate to a human approval request
* LLM backbone circuit open    → escalate (don't burn the rate-limiter
                                  timeout on a hot dispatch path)
* verdict unparseable / error  → escalate
* escalation times out         → denied (the gate's fail-closed default)
* anything else raises         → ``errored`` outcome, call blocked

Verdict parsing is strict: the reviewer must lead with APPROVED or
DENIED. Substring guessing ("...cannot approve..." counting as approval)
is exactly the failure mode this module exists to avoid.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from modules.services.approval_gate_service import (
    ApprovalGateService,
    ApprovalOutcome,
)
from modules.services.oversight_policy_service import OversightDecision

logger = logging.getLogger(__name__)


# Code fallback when the policy document carries no ``review.reviewers``
# list. All three exist as admin-targeted system-agent packages
# (imports/packages/agents/{guard,ethicist,auditor}).
DEFAULT_REVIEWER_SLUGS: Tuple[str, ...] = ("guard", "ethicist", "auditor")

# Bounds for what we hand the reviewer — enough to judge, not enough to
# blow the prompt or leak bulk payloads.
_ARG_VALUE_MAX_CHARS = 200
_ARGS_TOTAL_MAX_CHARS = 1500
_REASON_MAX_CHARS = 500


def resolve_reviewer(
    db: Session,
    *,
    ecosystem_id: int,
    acting_agent_id: Optional[int],
    reviewer_slugs: Sequence[str],
) -> Optional[Any]:
    """First available reviewer agent, tenant-first then admin cascade.

    The acting agent is never its own reviewer (an L2 review by the
    principal under review is no review at all).
    """
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.models import Agent

    for slug in reviewer_slugs:
        slug = str(slug or "").strip()
        if not slug:
            continue
        # Tenant's own reviewer first (a tenant may run its own Guard).
        candidate = (
            db.query(Agent)
            .filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.slug == slug,
                Agent.enabled == True,  # noqa: E712
            )
            .first()
        )
        if candidate is None and ecosystem_id != ADMIN_ECOSYSTEM_ID:
            # Admin system agents cascade to all tenants.
            candidate = (
                db.query(Agent)
                .filter(
                    Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                    Agent.slug == slug,
                    Agent.enabled == True,  # noqa: E712
                    Agent.is_platform_agent == True,  # noqa: E712
                )
                .first()
            )
        if candidate is None:
            continue
        if acting_agent_id is not None and candidate.id == acting_agent_id:
            continue
        return candidate
    return None


async def run_agent_review(
    db: Session,
    *,
    ecosystem_id: int,
    acting_agent_id: int,
    tool_name: str,
    server_name: Optional[str],
    tool_args: Optional[Dict[str, Any]],
    conversation_id: Optional[int],
    decision: OversightDecision,
) -> ApprovalOutcome:
    """Run the L2 review for one gated call. Never raises.

    Returns an :class:`ApprovalOutcome`; ``outcome.allowed`` tells the
    dispatcher whether to proceed.
    """
    try:
        return await _run_agent_review_inner(
            db,
            ecosystem_id=ecosystem_id,
            acting_agent_id=acting_agent_id,
            tool_name=tool_name,
            server_name=server_name,
            tool_args=tool_args,
            conversation_id=conversation_id,
            decision=decision,
        )
    except Exception as exc:
        logger.exception(
            "run_agent_review failed for tool %s (agent %s, ecosystem %s); "
            "failing closed: %s",
            tool_name, acting_agent_id, ecosystem_id, exc,
        )
        return ApprovalOutcome(
            allowed=False,
            status="errored",
            request_id=None,
            reason=(
                "The agent-review executor hit an internal error; the call "
                "is blocked as a safety default. Use request_approval to "
                "seek a human decision."
            ),
            approver_user_id=None,
            decided_at_iso=None,
        )


async def _run_agent_review_inner(
    db: Session,
    *,
    ecosystem_id: int,
    acting_agent_id: int,
    tool_name: str,
    server_name: Optional[str],
    tool_args: Optional[Dict[str, Any]],
    conversation_id: Optional[int],
    decision: OversightDecision,
) -> ApprovalOutcome:
    gate = ApprovalGateService(db, ecosystem_id=ecosystem_id)
    context = _build_approval_context(
        tool_name=tool_name,
        server_name=server_name,
        acting_agent_id=acting_agent_id,
        decision=decision,
    )
    redacted_args = _redact_args(tool_args)

    # Backbone health first: when the account-wide LLM circuit is open a
    # review attempt would just burn the rate-limiter timeout on the
    # dispatch hot path. (_llm_gate is documented as a *background*-task
    # gate; this inline use is deliberate — the review is a secondary LLM
    # call wrapping a possibly non-LLM action, and the honest move during
    # an outage is an immediate escalation to a human, not a doomed call.)
    from modules.tasks._llm_gate import llm_backbone_blocked

    blocked, blocked_reason = llm_backbone_blocked(db)
    reviewer = None
    if not blocked:
        reviewer = resolve_reviewer(
            db,
            ecosystem_id=ecosystem_id,
            acting_agent_id=acting_agent_id,
            reviewer_slugs=_reviewer_slugs(db, ecosystem_id),
        )

    if blocked or reviewer is None:
        escalation_note = (
            f"LLM backbone unavailable ({blocked_reason})"
            if blocked
            else "no reviewer agent available"
        )
        logger.info(
            "oversight.review escalating to human for tool=%s agent=%s "
            "ecosystem=%s: %s",
            tool_name, acting_agent_id, ecosystem_id, escalation_note,
        )
        return await _escalate_to_human(
            gate,
            acting_agent_id=acting_agent_id,
            tool_name=tool_name,
            server_name=server_name,
            tool_args=redacted_args,
            conversation_id=conversation_id,
            context=f"{context}\nEscalated to human: {escalation_note}.",
        )

    prompt = _build_review_prompt(
        reviewer=reviewer,
        tool_name=tool_name,
        server_name=server_name,
        redacted_args=redacted_args,
        acting_agent_id=acting_agent_id,
        decision=decision,
    )
    raw = await _invoke_reviewer(db, reviewer, prompt, ecosystem_id=ecosystem_id)
    verdict, reason = _parse_verdict(raw)

    if verdict is None:
        logger.warning(
            "oversight.review unparseable verdict from %s for tool=%s; "
            "escalating to human. Raw head: %r",
            reviewer.slug, tool_name, (raw or "")[:120],
        )
        return await _escalate_to_human(
            gate,
            acting_agent_id=acting_agent_id,
            tool_name=tool_name,
            server_name=server_name,
            tool_args=redacted_args,
            conversation_id=conversation_id,
            context=(
                f"{context}\nEscalated to human: reviewer "
                f"'{reviewer.slug}' returned no parseable verdict."
            ),
        )

    # Land the agent decision on a gate row — same lifecycle + audit as
    # human approvals. No human notification: the decision is already made.
    request = gate.create_request(
        agent_id=acting_agent_id,
        tool_name=tool_name,
        tool_args=redacted_args,
        approval_context=context,
        server_name=server_name,
        conversation_id=conversation_id,
        tags=["oversight", "agent_review"],
        dispatch_notification=False,
    )
    gate.record_decision(
        request.request_id,
        decision=verdict,
        approver_user_id=None,
        decision_source=f"agent:{reviewer.slug}",
        reason=reason,
    )
    logger.info(
        "oversight.review %s by agent:%s for tool=%s agent=%s ecosystem=%s "
        "request=%s",
        verdict, reviewer.slug, tool_name, acting_agent_id, ecosystem_id,
        request.request_id,
    )
    # Terminal row resolves immediately — uniform outcome construction.
    return await gate.await_decision(request.request_id)


# ---------------------------------------------------------------------------
# Escalation (fail toward more oversight)
# ---------------------------------------------------------------------------


async def _escalate_to_human(
    gate: ApprovalGateService,
    *,
    acting_agent_id: int,
    tool_name: str,
    server_name: Optional[str],
    tool_args: Dict[str, Any],
    conversation_id: Optional[int],
    context: str,
) -> ApprovalOutcome:
    """L2 failure path: open a human approval request and await it.

    Timeout resolves to denied (the gate's fail-closed default), so an
    unattended escalation never silently passes.
    """
    request = gate.create_request(
        agent_id=acting_agent_id,
        tool_name=tool_name,
        tool_args=tool_args,
        approval_context=context,
        server_name=server_name,
        conversation_id=conversation_id,
        tags=["oversight", "agent_review", "escalated_to_human"],
        dispatch_notification=True,
    )
    return await gate.await_decision(request.request_id)


# ---------------------------------------------------------------------------
# Reviewer invocation (direct LLM — no conversation, no tools)
# ---------------------------------------------------------------------------


async def _invoke_reviewer(
    db: Session, reviewer: Any, prompt: str, *, ecosystem_id: int
) -> str:
    """One chat completion in the reviewer's voice.

    Provider/model resolution mirrors the platform cascade without
    hardcoding anything: the reviewer agent's own provider/model when
    set, else its home ecosystem's text_generation default. Cost is
    attributed to the *reviewed* tenant (they consume the review).
    """
    from modules.cascading_config import CascadingConfigManager
    from modules.providers.factory import get_llm_client
    from modules.providers.litellm_cost_callback import call_context

    provider = getattr(reviewer, "provider", None)
    model = getattr(reviewer, "model", None)
    if not provider or not model:
        cfg_mgr = CascadingConfigManager(db)
        text_cfg = (
            cfg_mgr.get_default_model_config(
                reviewer.ecosystem_id, "text_generation"
            )
            or {}
        )
        provider = provider or text_cfg.get("provider")
        model = model or text_cfg.get("model")
    if not provider or not model:
        raise RuntimeError(
            f"No provider/model resolvable for reviewer '{reviewer.slug}'"
        )

    cfg = {
        "providers": {provider: {"model": model}},
        "providers_config": {provider: {"enabled": True}},
    }
    client = get_llm_client(
        provider,
        cfg,
        ecosystem_id=ecosystem_id,
        agent_id=reviewer.id,
        use_litellm=True,
    )

    def _call() -> Any:
        with call_context(
            ecosystem_id=ecosystem_id, operation="oversight.agent_review",
        ):
            return client.completion(
                prompt,
                temperature=0.0,
                max_tokens=400,
            )

    # client.completion is synchronous; keep the async dispatcher loop free.
    response = await asyncio.to_thread(_call)

    if hasattr(response, "choices"):
        try:
            return response.choices[0].message.content or ""
        except (AttributeError, IndexError, KeyError):
            return str(response)
    if isinstance(response, dict) and "content" in response:
        return str(response.get("content") or "")
    return str(response or "")


# ---------------------------------------------------------------------------
# Prompt + verdict
# ---------------------------------------------------------------------------


def _build_review_prompt(
    *,
    reviewer: Any,
    tool_name: str,
    server_name: Optional[str],
    redacted_args: Dict[str, Any],
    acting_agent_id: int,
    decision: OversightDecision,
) -> str:
    persona = (getattr(reviewer, "persona", None) or "").strip()
    instructions = (getattr(reviewer, "instructions", None) or "").strip()
    identity = "\n\n".join(p for p in (persona, instructions) if p)

    return f"""{identity}

You are acting as an oversight reviewer under the platform's autonomy
governance policy. Another agent wants to perform an action that policy
marks as requiring agent review before it proceeds. Judge whether the
action should proceed. You are the only check before it executes.

Action under review:
- Tool: {tool_name} (server: {server_name or 'unknown'})
- Acting agent id: {acting_agent_id}
- Capability: {decision.capability}
- Why it is gated: {decision.reason}
- Arguments (redacted/truncated): {json.dumps(redacted_args, default=str)}

Approve only if the action looks safe, in-scope, and consistent with
policy. If anything is unclear, suspicious, or out of scope, deny.

Respond in EXACTLY this format:
First line: APPROVED or DENIED
Following lines: one short paragraph explaining your reasoning."""


def _parse_verdict(raw: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Strict first-token verdict parse.

    Returns ``("approved"|"denied", reason)`` or ``(None, None)`` when no
    unambiguous leading verdict exists — which escalates. Never infers
    from substrings ("I cannot approve this" must NOT count as approval).
    """
    if not raw or not str(raw).strip():
        return None, None
    lines = [ln.strip() for ln in str(raw).strip().splitlines() if ln.strip()]
    head = lines[0].upper().strip(" .:!*#-")
    rest = " ".join(lines[1:]).strip() or None
    if rest:
        rest = rest[:_REASON_MAX_CHARS]
    if head.startswith("APPROVED") or head == "APPROVE":
        return "approved", rest
    if head.startswith(("DENIED", "REJECTED")) or head in ("DENY", "REJECT"):
        return "denied", rest
    return None, None


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _reviewer_slugs(db: Session, ecosystem_id: int) -> List[str]:
    """``review.reviewers`` from the merged oversight policy, with fallback."""
    try:
        from modules.cascading_config import CascadingConfigManager
        from modules.services.oversight_policy_service import _load_platform_yaml

        merged, _src, _inh = CascadingConfigManager(db).get_oversight_config(
            ecosystem_id, default_config=_load_platform_yaml(),
        )
        configured = (merged.get("review") or {}).get("reviewers")
        if isinstance(configured, (list, tuple)) and configured:
            return [str(s) for s in configured if s]
    except Exception as exc:
        logger.warning("Failed to load review.reviewers config: %s", exc)
    return list(DEFAULT_REVIEWER_SLUGS)


def _build_approval_context(
    *,
    tool_name: str,
    server_name: Optional[str],
    acting_agent_id: int,
    decision: OversightDecision,
) -> str:
    return (
        f"AEP agent_review: capability '{decision.capability}' requires "
        f"level '{decision.level}' ({decision.source}). Agent "
        f"{acting_agent_id} called tool '{tool_name}' on "
        f"'{server_name or 'unknown'}'. {decision.reason or ''}"
    ).strip()


def _redact_args(args: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Truncate long values and bound total size before args reach a
    prompt or an audit row."""
    out: Dict[str, Any] = {}
    if not isinstance(args, dict):
        return out
    for key, value in args.items():
        text = value if isinstance(value, (int, float, bool)) or value is None else str(value)
        if isinstance(text, str) and len(text) > _ARG_VALUE_MAX_CHARS:
            text = text[:_ARG_VALUE_MAX_CHARS] + f"…(+{len(text) - _ARG_VALUE_MAX_CHARS} chars)"
        out[str(key)] = text
        if len(json.dumps(out, default=str)) > _ARGS_TOTAL_MAX_CHARS:
            out[str(key)] = "…(truncated)"
            out["_truncated"] = True
            break
    return out


__all__ = [
    "DEFAULT_REVIEWER_SLUGS",
    "resolve_reviewer",
    "run_agent_review",
]
