"""Consent convergence auto-recovery (May 2026).

Periodic janitor that drives any ``agent_consent_records`` rows stuck
in ``pending`` or stalled ``in_progress`` state through to a terminal
``consented`` / ``deferred`` / ``declined`` state. Wraps
``modules.services.consent_convergence_service.converge_pending_consents``
on a Celery beat schedule so the platform self-heals from:

  - Provider rate-limits during a fresh seed (the original failure
    that motivated PR #441; the synchronous reset-stage convergence
    handled the fresh-seed window but couldn't help if a tenant
    onboarded an agent later and the LLM provider was down)
  - Worker crashes during ``initiate_agent_onboarding``
  - Per-record budget exhaustion (a single stage timed out, the rest
    of the record sat at ``in_progress, ethical_assessment``)
  - Operator-driven mid-flight adds — a new agent's row is queued
    via Celery but the worker drops the message; the next janitor
    pass picks it up from the DB state directly

Cadence: every 15 minutes. Budget: 5 min total wall-clock, 2 min per
record, max 3 in-flight. Idempotent: no-op when nothing is stuck.

This complements rather than replaces:
  - ``on_agent_created`` immediate Celery task (low-latency happy path)
  - The reset-stage convergence in the ``lf`` CLI (post-seed bulk pass)
  - The ``trigger_consent_convergence`` MCP tool (operator-driven, with
    custom budgets, approval-gated)

The beat task is the lowest-priority safety net — runs whether or not
anyone is watching, recovers automatically when credits are topped up
or the provider comes back online. See
``docs/architecture/CONSENT_CONVERGENCE.md`` for the full state machine.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict

logger = logging.getLogger(__name__)


# Budgets for the periodic case — much tighter than the reset-stage
# convergence (which has 30 min / 10 min per-record). The janitor is
# called on a 15-minute beat and shouldn't dominate a worker, so:
#   - 5 min total: leaves 10 min idle before the next firing
#   - 2 min per record: typical 7-stage onboarding ~60-90s on V4-pro
#   - 3 concurrent: gentle on the LLM provider; OpenRouter standard
#     tier is comfortable at this
PERIODIC_TIME_BUDGET_SECONDS = 300
PERIODIC_PER_RECORD_BUDGET_SECONDS = 120
PERIODIC_MAX_CONCURRENT = 3
PERIODIC_STALL_THRESHOLD_SECONDS = 600  # 10 min — matches service default


def converge_stuck_consents_sync() -> Dict[str, Any]:
    """Synchronous entrypoint for the Celery beat task.

    Wraps ``converge_pending_consents`` via ``asyncio.run`` because the
    underlying service is async (multi-record concurrency uses
    ``asyncio.Semaphore``) but Celery workers are sync.

    Returns the structured report as a plain dict suitable for the
    worker log + Flower view. On crash, returns an error dict with
    ``success=False`` rather than raising — the beat schedule should
    keep firing even if one pass fails (e.g. transient LLM 5xx).
    """
    # Skip while the shared LLM backbone is account-down: convergence drives
    # initiate_agent_onboarding (LLM calls) for every stuck record, which just
    # fails into an OPEN provider circuit every 15 min (each call waiting out
    # its rate-limit slot) without making progress. Cheap, cached, fail-open;
    # the next pass re-runs once the circuit closes. Matches the gate on the
    # onboarding recovery drivers (recover_stuck_onboarding /
    # recover_stalled_onboarding) and the seed-time auto-skip.
    from modules.tasks._llm_gate import skip_if_backbone_down
    _backbone_gate = skip_if_backbone_down("consent_convergence_auto")
    if _backbone_gate is not None:
        return _backbone_gate

    from modules.services.consent_convergence_service import (
        converge_pending_consents,
    )

    try:
        report = asyncio.run(
            converge_pending_consents(
                max_concurrent=PERIODIC_MAX_CONCURRENT,
                stall_threshold_seconds=PERIODIC_STALL_THRESHOLD_SECONDS,
                time_budget_seconds=PERIODIC_TIME_BUDGET_SECONDS,
                per_record_budget_seconds=PERIODIC_PER_RECORD_BUDGET_SECONDS,
                progress_callback=None,
            )
        )
    except Exception as e:
        logger.exception(
            "consent_convergence_auto: convergence service crashed: %s", e
        )
        return {
            "success": False,
            "error": str(e),
            "total_candidates": 0,
            "processed": 0,
        }

    report_dict = report.to_dict()

    # Quiet on the boring no-op case (nothing stuck), informative
    # otherwise. The platform self-healing on a Tuesday afternoon
    # shouldn't be log spam, but a 14-agent rescue should be visible.
    if report.total_candidates == 0:
        logger.debug(
            "consent_convergence_auto: no stuck records found — no-op"
        )
    elif report.total_candidates > 0 and report.consented + report.deferred == report.total_candidates:
        logger.info(
            "consent_convergence_auto: drove %d stuck record(s) to "
            "terminal state (%d consented, %d deferred) in %.1fs",
            report.total_candidates,
            report.consented,
            report.deferred,
            report.duration_seconds or 0.0,
        )
    else:
        # Partial run — some records still stuck after our budget. Log
        # at WARNING so the operator notices; the next 15-min firing
        # will retry them.
        logger.warning(
            "consent_convergence_auto: partial run — %d candidate(s), "
            "%d consented, %d deferred, %d stalled, %d failed in %.1fs; "
            "remaining records will retry on next 15-min beat",
            report.total_candidates,
            report.consented,
            report.deferred,
            report.stalled,
            report.failed,
            report.duration_seconds or 0.0,
        )

    return report_dict


# ---------------------------------------------------------------------------
# Celery task wrapper
# ---------------------------------------------------------------------------


try:
    from modules.celery_app import celery_app
except Exception:
    celery_app = None  # type: ignore[assignment]


if celery_app is not None:

    @celery_app.task(
        name="modules.tasks.consent_convergence_tasks.converge_stuck_consents",
        bind=True,
        max_retries=0,
        # Soft limit slightly above the service's own time_budget so we
        # don't kill a clean pass that's just finishing up. Hard limit
        # is +60s on top to give the asyncio runner time to unwind.
        soft_time_limit=PERIODIC_TIME_BUDGET_SECONDS + 30,
        time_limit=PERIODIC_TIME_BUDGET_SECONDS + 90,
    )
    def converge_stuck_consents(self) -> Dict[str, Any]:  # noqa: D401
        """15-min janitor: drive stuck consent records to a terminal state.

        See module docstring for full behaviour. The task itself is a
        thin wrapper — all the work happens in
        ``converge_pending_consents`` via ``converge_stuck_consents_sync``.
        """
        return converge_stuck_consents_sync()
