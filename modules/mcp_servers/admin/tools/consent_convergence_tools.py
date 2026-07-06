"""Consent Convergence Tools Mixin.

Agent-facing surface over ``modules.services.consent_convergence_service``.
Two tools — one read, one write:

  - ``get_consent_convergence_state`` (read-only): returns the same
    breakdown the integrity check + RESET_SUMMARY use. Trivial cost.
    No approval gate.

  - ``trigger_consent_convergence`` (write, approval-required): runs
    the convergence service with caller-specified budgets. Real LLM
    spend (one full 7-stage onboarding per pending agent).

The pairing fits the ``resilience-engineer`` agent's stated job —
"Proactively tests system resilience, identifies failure modes" —
which previously could *observe* convergence drift via the integrity
check but couldn't *recover* from it. With these tools, the same
agent can do both.

Approval semantics: the write tool sets ``approval_required=True``
because triggering convergence on a many-agent platform compounds
real LLM provider cost. An autonomous agent deciding to "fix the
platform" on a weekly cadence without operator intent would burn
non-trivial budget. The platform's existing approval-gate decorator
(see modules.mcp_servers._framework.decorators) routes these through
the human-interaction surface.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class ConsentConvergenceToolsMixin:
    """Mixin providing consent convergence observation + recovery tools.

    Tools:
      - get_consent_convergence_state: read-only state breakdown
      - trigger_consent_convergence: drive pending records to terminal
        state (approval-gated)
    """

    @mcp_tool(
        title="Get Consent Convergence State",
        description=(
            "Return the current agent-consent state across the platform. "
            "Surfaces total agents, how many are active vs. inactive, the "
            "distribution across consent_status values (exempt / consented "
            "/ pending / in_progress / deferred / declined), and how many "
            "records have stalled (in_progress with no progress in over an "
            "hour). Use this to answer 'how converged is the platform "
            "right now?' before deciding whether to trigger a convergence "
            "run. Cheap — single DB query."
        ),
        read_only=True,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_consent_convergence_state(self) -> Dict[str, Any]:
        """Return the current consent-state breakdown.

        Returns:
            ``{
                "success": True,
                "total_agents": int,
                "active": int,             # enabled=True
                "inactive": int,           # enabled=False (for any reason)
                "by_consent_status": {     # consent record breakdown
                    "exempt": int, "consented": int,
                    "pending": int, "in_progress": int,
                    "deferred": int, "declined": int,
                },
                "outstanding": int,        # pending + in_progress
                "stalled": int,            # in_progress + updated_at > 1h ago
                "needs_attention": bool,   # outstanding > 0 OR stalled > 0
                "recommendation": str|None,
            }``
        """
        from datetime import datetime, timedelta, timezone

        from sqlalchemy import func
        from modules.database import SessionLocal
        from modules.models import Agent, AgentConsentRecord

        db = SessionLocal()
        try:
            total_agents = db.query(Agent).count()
            active = db.query(Agent).filter(Agent.enabled.is_(True)).count()
            inactive = total_agents - active

            by_status_rows = (
                db.query(
                    AgentConsentRecord.consent_status,
                    func.count(AgentConsentRecord.id),
                )
                .group_by(AgentConsentRecord.consent_status)
                .all()
            )
            by_consent_status: Dict[str, int] = {
                str(status): int(cnt) for status, cnt in by_status_rows
            }

            pending = by_consent_status.get("pending", 0)
            in_progress = by_consent_status.get("in_progress", 0)
            outstanding = pending + in_progress

            stall_cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
            stalled = (
                db.query(AgentConsentRecord)
                .filter(
                    AgentConsentRecord.consent_status == "in_progress",
                    AgentConsentRecord.updated_at < stall_cutoff,
                )
                .count()
            )

            needs_attention = outstanding > 0 or stalled > 0
            recommendation: Optional[str] = None
            if needs_attention:
                recommendation = (
                    f"{outstanding} consent records outstanding "
                    f"({pending} pending + {in_progress} in_progress, "
                    f"{stalled} stalled > 1h). Call "
                    f"``trigger_consent_convergence`` to drive them to a "
                    f"terminal state. Each pending record costs one full "
                    f"onboarding workflow run (~7 LLM calls); plan budget "
                    f"accordingly."
                )

            return {
                "success": True,
                "total_agents": int(total_agents),
                "active": int(active),
                "inactive": int(inactive),
                "by_consent_status": by_consent_status,
                "outstanding": int(outstanding),
                "stalled": int(stalled),
                "needs_attention": needs_attention,
                "recommendation": recommendation,
            }
        except Exception as e:
            logger.exception("get_consent_convergence_state failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Trigger Consent Convergence",
        description=(
            "Drive all pending + stalled consent records to a terminal "
            "state by running the full agent-onboarding workflow for each. "
            "Bounded by ``time_budget_seconds`` (total wall-clock ceiling) "
            "and ``per_record_budget_seconds`` (per-record ceiling so one "
            "slow LLM call doesn't block the queue). Returns a structured "
            "report with denormalised counters + per-record audit trail. "
            "REAL LLM SPEND: each pending record runs a 7-stage workflow "
            "with ~7 LLM calls. Call ``get_consent_convergence_state`` "
            "first to see how many records are outstanding."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.SLOW,
        approval_required=True,
        approval_context=(
            "About to trigger consent convergence — drives every pending "
            "agent through a 7-stage LLM-backed onboarding workflow with "
            "real provider cost. A 30-agent backlog at typical settings "
            "costs ~30 × 7 = ~210 LLM completions. Only confirm if the "
            "platform is in a state where bulk activation is the intended "
            "outcome (post-reset reconciliation, post-incident recovery, "
            "operator-driven catch-up)."
        ),
        approval_tags=("convergence", "bulk", "real_cost"),
    )
    async def _trigger_consent_convergence(
        self,
        max_concurrent: int = 5,
        time_budget_seconds: int = 1800,
        per_record_budget_seconds: int = 600,
        stall_threshold_seconds: int = 600,
    ) -> Dict[str, Any]:
        """Run the convergence service synchronously.

        Args:
            max_concurrent: How many records to process in parallel.
                LLM provider rate limits cap useful throughput; default 5
                is safe for OpenRouter at standard tier.
            time_budget_seconds: Total wall-clock ceiling. Default 1800
                (30 min) — higher than the reset CLI default because
                agent-driven runs aren't blocking a reset pipeline.
            per_record_budget_seconds: Per-record ceiling. Default 600
                (10 min) — accommodates a slow LLM stage without
                blocking the rest of the queue.
            stall_threshold_seconds: An ``in_progress`` record whose
                ``updated_at`` hasn't advanced in this many seconds is
                treated as stalled and re-driven.

        Returns:
            ``{"success": bool, "report": ConvergenceReport.to_dict()}``.

            The report contains: total_candidates, processed, consented,
            declined, deferred, stalled, failed, duration_seconds,
            time_budget_exhausted, success (bool), per_record (list).
        """
        from modules.services.consent_convergence_service import (
            converge_pending_consents,
        )

        try:
            report = await converge_pending_consents(
                max_concurrent=int(max_concurrent),
                stall_threshold_seconds=int(stall_threshold_seconds),
                time_budget_seconds=int(time_budget_seconds),
                per_record_budget_seconds=int(per_record_budget_seconds),
                progress_callback=None,  # MCP doesn't surface streaming yet
            )
        except Exception as e:
            logger.exception("trigger_consent_convergence failed: %s", e)
            return {
                "success": False,
                "error": str(e),
                "hint": (
                    "Convergence service itself crashed (not a per-record "
                    "failure). Inspect logs; the service has its own "
                    "error handling for per-record failures and would "
                    "have returned a partial report rather than raising."
                ),
            }

        report_dict = report.to_dict()
        return {
            "success": report.success,
            "report": report_dict,
        }
