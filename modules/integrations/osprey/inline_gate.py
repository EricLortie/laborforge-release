"""
Osprey pre-dispatch inline policy gate.

This gate is invoked at the tool execution boundary BEFORE a tool's
side-effecting function runs. It evaluates the resolved mode for the
ecosystem and, when enforcement is active for the given action type,
consults persisted policy verdicts to allow/reject the operation.

Design constraints:
- Must return within a hard timeout (default 2s) to avoid blocking agents.
- Respects fail_open/fail_closed per ecosystem config.
- Emits structured audit events for every gate decision.
- Does NOT make synchronous calls to an external Osprey service in the
  hot path; it reads from locally persisted verdicts/config only.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.integrations.osprey.mode_service import ModeService

logger = logging.getLogger(__name__)

GATE_TIMEOUT_SECONDS = 2.0


class GateDecision(str, Enum):
    ALLOW = "allow"
    REJECT = "reject"
    CHALLENGE = "challenge"
    TIMEOUT = "timeout"
    DISABLED = "disabled"
    OBSERVE = "observe"


@dataclass
class GateResult:
    decision: GateDecision
    reason: str = ""
    latency_ms: float = 0.0
    fail_policy_applied: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)


class InlineGate:
    """Pre-dispatch policy check for tool execution."""

    def __init__(self, db: Session, timeout: float = GATE_TIMEOUT_SECONDS):
        self.db = db
        self.timeout = timeout
        self._mode_service = ModeService(db)

    async def check(
        self,
        *,
        ecosystem_id: int,
        action_type: str,
        tool_name: Optional[str] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        tool_input: Optional[Dict[str, Any]] = None,
    ) -> GateResult:
        """Evaluate policy gate for a pending tool invocation.

        Returns a GateResult indicating whether the tool should proceed.
        """
        start = time.monotonic()

        try:
            result = await asyncio.wait_for(
                self._evaluate(
                    ecosystem_id=ecosystem_id,
                    action_type=action_type,
                    tool_name=tool_name,
                    agent_id=agent_id,
                    conversation_id=conversation_id,
                    tool_input=tool_input,
                ),
                timeout=self.timeout,
            )
        except asyncio.TimeoutError:
            elapsed_ms = (time.monotonic() - start) * 1000
            resolved = self._mode_service.resolve(ecosystem_id)
            if resolved.fail_open:
                result = GateResult(
                    decision=GateDecision.ALLOW,
                    reason="Gate timeout, fail_open applied",
                    fail_policy_applied=True,
                )
            else:
                result = GateResult(
                    decision=GateDecision.REJECT,
                    reason="Gate timeout, fail_closed applied",
                    fail_policy_applied=True,
                )
            result.latency_ms = elapsed_ms
            logger.warning(
                "Osprey inline gate timeout for ecosystem %d action %s (%.1fms)",
                ecosystem_id, action_type, elapsed_ms,
            )
            return result
        except Exception as e:
            elapsed_ms = (time.monotonic() - start) * 1000
            resolved = self._mode_service.resolve(ecosystem_id)
            if resolved.fail_open:
                return GateResult(
                    decision=GateDecision.ALLOW,
                    reason=f"Gate error, fail_open applied: {e}",
                    latency_ms=elapsed_ms,
                    fail_policy_applied=True,
                )
            return GateResult(
                decision=GateDecision.REJECT,
                reason=f"Gate error, fail_closed applied: {e}",
                latency_ms=elapsed_ms,
                fail_policy_applied=True,
            )

        result.latency_ms = (time.monotonic() - start) * 1000
        return result

    async def _evaluate(
        self,
        *,
        ecosystem_id: int,
        action_type: str,
        tool_name: Optional[str] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        tool_input: Optional[Dict[str, Any]] = None,
    ) -> GateResult:
        resolved = self._mode_service.resolve(ecosystem_id)

        if resolved.is_disabled:
            return GateResult(decision=GateDecision.DISABLED, reason="Osprey disabled for ecosystem")

        if resolved.is_observing:
            self._emit_observe_event(
                ecosystem_id,
                action_type,
                tool_name,
                agent_id,
                conversation_id=conversation_id,
                tool_input=tool_input,
            )
            return GateResult(decision=GateDecision.OBSERVE, reason="Observe mode, allowing")

        if not resolved.should_enforce_action(action_type):
            return GateResult(decision=GateDecision.ALLOW, reason="Action type not in enforcement scope")

        verdict = self._check_pending_verdict(ecosystem_id, action_type, tool_name, agent_id)
        if verdict is None:
            return GateResult(decision=GateDecision.ALLOW, reason="No pending verdict, default allow")

        if verdict.get("outcome") == "reject":
            return GateResult(
                decision=GateDecision.REJECT,
                reason=f"Verdict reject: {verdict.get('reason', 'policy')}",
                metadata=verdict,
            )
        if verdict.get("outcome") == "challenge":
            return GateResult(
                decision=GateDecision.CHALLENGE,
                reason=f"Verdict challenge: {verdict.get('reason', 'review required')}",
                metadata=verdict,
            )

        return GateResult(decision=GateDecision.ALLOW, reason="Verdict allows")

    def _check_pending_verdict(
        self,
        ecosystem_id: int,
        action_type: str,
        tool_name: Optional[str],
        agent_id: Optional[int],
    ) -> Optional[Dict[str, Any]]:
        """Check for a pre-existing verdict that applies to this action.

        For the inline gate, we look at the most recent unapplied verdicts
        with reject/challenge outcomes that match the action scope.
        """
        from modules.models import OspreyVerdict
        from sqlalchemy import desc

        recent = (
            self.db.query(OspreyVerdict)
            .filter(
                OspreyVerdict.ecosystem_id == ecosystem_id,
                OspreyVerdict.applied == False,
                OspreyVerdict.outcome.in_(["reject", "challenge"]),
            )
            .order_by(desc(OspreyVerdict.created_at))
            .limit(10)
            .all()
        )

        for v in recent:
            effects = v.effects or []
            for effect in effects:
                if effect.get("target_type") == "tool" and (
                    effect.get("target_id") == tool_name or effect.get("target_id") == action_type
                ):
                    return {
                        "verdict_id": v.verdict_id,
                        "outcome": v.outcome,
                        "reason": (v.explanations or {}).get("reason", ""),
                    }
        return None

    def _emit_observe_event(
        self,
        ecosystem_id: int,
        action_type: str,
        tool_name: Optional[str],
        agent_id: Optional[int],
        conversation_id: Optional[int] = None,
        tool_input: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Fire-and-forget observe-mode telemetry."""
        try:
            from modules.integrations.osprey.event_mapper import map_tool_event
            from modules.integrations.osprey.outbox_service import OutboxService

            correlation_id: Optional[str] = None
            if isinstance(tool_input, dict):
                raw = tool_input.get("correlation_id") or tool_input.get("tool_call_id")
                if raw:
                    correlation_id = str(raw)

            event = map_tool_event(
                event_type=f"observe.{action_type}",
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                tool_name=tool_name,
                conversation_id=conversation_id,
                payload={"action_type": action_type},
                correlation_id=correlation_id,
            )
            outbox = OutboxService(self.db)
            outbox.enqueue(event)
        except Exception as e:
            logger.debug("Failed to emit observe event: %s", e)
