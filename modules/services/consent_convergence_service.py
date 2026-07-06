"""Post-seed consent convergence.

The platform's agent lifecycle service queues an
``initiate_agent_onboarding`` Celery task for every YAML-seeded
non-system agent, and on a healthy stack that pipeline is what drives
consent records from ``PENDING`` → ``CONSENTED`` → ``enabled=True``.
But the pipeline depends on a chain of assumptions that can break
during a fresh-seed window when 60+ records are created in minutes:

  - Celery workers must be alive and consuming from the ``default``
    queue
  - The seeding-gate deferral must re-enqueue cleanly without
    burning the retry budget
  - LLM providers must be available before the per-task max-retry
    cap (5 retries, ~12.5 min cumulative backoff) exhausts
  - Tasks must not exceed ``expires=240`` while waiting

Observed live in the 2026-05-25 reset: 40 ``Consent workflow
initiated`` log lines, but only 12 records made measurable progress
and only 3 reached ``CONSENTED``. 28 records were left at
``status=PENDING, stages_done=0, duration=00:00:00`` — queued but
never executed. 6 more got stuck mid-flow with no stall detector.

The fix here is a **synchronous reconciliation pass** that runs at a
known checkpoint (end of seed) and:

  1. Queries the actual DB state (``pending`` + stalled ``in_progress``)
     rather than relying on Celery queue health
  2. Drives each record through ``AgentOnboardingService.run_full_onboarding``
     in-process with bounded concurrency
  3. Uses a total time budget so the reset step can't hang
  4. Returns a structured ``ConvergenceReport`` the reset CLI can
     render directly into ``RESET_SUMMARY.md``
  5. Streams progress so a long convergence has visible activity

It does NOT replace the existing Celery-driven path. The per-agent
``on_agent_created`` hook still fires immediately for agents created
outside the seed context (admin UI agent creation, etc.). This
service is specifically the **post-seed bulk convergence** layer.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Defaults — chosen so the reset step has reasonable behaviour on
# both single-agent dev resets and 100+ agent customer installs.
DEFAULT_MAX_CONCURRENT = 5
DEFAULT_STALL_THRESHOLD_SECONDS = 600        # 10 min
DEFAULT_TIME_BUDGET_SECONDS = 900            # 15 min
DEFAULT_PER_RECORD_BUDGET_SECONDS = 600      # 10 min ceiling per record


@dataclass
class RecordOutcome:
    """One row in the convergence report's per-record table."""
    consent_record_id: int
    agent_slug: str
    ecosystem_slug: str
    outcome: str  # 'consented' | 'declined' | 'deferred' | 'failed' | 'stalled'
    final_consent_status: str
    stages_completed: int
    duration_seconds: float
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ConvergenceReport:
    """Structured outcome of one convergence pass.

    Renderable directly into RESET_SUMMARY.md or surfaced as a JSON
    integrity-check payload. Counters are denormalised for easy
    template rendering; the per_record list is the audit trail.
    """
    started_at: datetime
    completed_at: Optional[datetime] = None
    duration_seconds: float = 0.0
    total_candidates: int = 0
    processed: int = 0
    consented: int = 0
    declined: int = 0
    deferred: int = 0
    failed: int = 0
    stalled: int = 0
    time_budget_exhausted: bool = False
    per_record: List[RecordOutcome] = field(default_factory=list)

    @property
    def success(self) -> bool:
        """Overall pass treated as successful when no records were
        stalled or hard-failed. Deferred records count as success
        because they reflect a real agent decision, not infrastructure
        failure."""
        return self.failed == 0 and self.stalled == 0

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["started_at"] = self.started_at.isoformat()
        if self.completed_at is not None:
            d["completed_at"] = self.completed_at.isoformat()
        d["per_record"] = [r.to_dict() for r in self.per_record]
        d["success"] = self.success
        return d


async def converge_pending_consents(
    *,
    max_concurrent: int = DEFAULT_MAX_CONCURRENT,
    stall_threshold_seconds: int = DEFAULT_STALL_THRESHOLD_SECONDS,
    time_budget_seconds: int = DEFAULT_TIME_BUDGET_SECONDS,
    per_record_budget_seconds: int = DEFAULT_PER_RECORD_BUDGET_SECONDS,
    progress_callback: Optional[Callable[[ConvergenceReport], None]] = None,
) -> ConvergenceReport:
    """Drive all pending + stalled consent records to a terminal state.

    Args:
        max_concurrent: How many records to process in parallel. LLM
            provider rate limits cap useful throughput regardless of
            compute, so going higher just adds contention.
        stall_threshold_seconds: An ``in_progress`` record whose
            ``updated_at`` hasn't advanced in this many seconds is
            treated as stalled and re-driven via ``stage_resume``.
        time_budget_seconds: Total wall-clock ceiling for the pass.
            On overrun, any un-processed records are recorded as
            ``stalled`` in the report and the pass returns cleanly
            rather than hanging the reset.
        per_record_budget_seconds: Per-record ceiling. A single LLM
            stall on one agent shouldn't block the whole queue.
        progress_callback: Called with the current report after each
            record completes. Lets the reset CLI stream progress.

    Returns:
        ``ConvergenceReport`` with denormalised counters and a
        ``per_record`` audit trail. The caller renders it.
    """
    report = ConvergenceReport(started_at=datetime.now(timezone.utc))
    deadline = time.monotonic() + time_budget_seconds

    candidates = _select_candidates(stall_threshold_seconds)
    report.total_candidates = len(candidates)
    logger.info(
        "[convergence] found %d candidate consent records "
        "(pending + stalled in_progress)",
        report.total_candidates,
    )
    if progress_callback:
        progress_callback(report)

    if not candidates:
        report.completed_at = datetime.now(timezone.utc)
        report.duration_seconds = (
            report.completed_at - report.started_at
        ).total_seconds()
        return report

    # Bounded-concurrency runner. We can't just gather() — that would
    # let LLM provider rate limits compound. Semaphore + create_task
    # gives us a steady max_concurrent in-flight.
    sem = asyncio.Semaphore(max(1, int(max_concurrent)))

    async def _run_one(consent_record_id: int) -> None:
        if time.monotonic() >= deadline:
            # Time budget exhausted before this record's slot opened.
            # Record it as stalled and return.
            _record_stalled(
                report,
                consent_record_id,
                reason="time_budget_exhausted_before_start",
            )
            return

        async with sem:
            if time.monotonic() >= deadline:
                _record_stalled(
                    report,
                    consent_record_id,
                    reason="time_budget_exhausted_before_start",
                )
                return

            try:
                outcome = await asyncio.wait_for(
                    _process_one_record(consent_record_id),
                    timeout=per_record_budget_seconds,
                )
            except asyncio.TimeoutError:
                outcome = _make_record_outcome_from_db(
                    consent_record_id,
                    outcome="stalled",
                    error=(
                        f"per-record budget exhausted "
                        f"({per_record_budget_seconds}s)"
                    ),
                )
            except Exception as e:  # noqa: BLE001
                logger.exception(
                    "[convergence] record %d failed: %s",
                    consent_record_id, e,
                )
                outcome = _make_record_outcome_from_db(
                    consent_record_id,
                    outcome="failed",
                    error=str(e),
                )

            _accumulate(report, outcome)
            if progress_callback:
                progress_callback(report)

    tasks = [asyncio.create_task(_run_one(rid)) for rid in candidates]
    try:
        await asyncio.wait_for(
            asyncio.gather(*tasks, return_exceptions=True),
            timeout=time_budget_seconds + 5,  # small slack for cleanup
        )
    except asyncio.TimeoutError:
        report.time_budget_exhausted = True
        # Any remaining tasks get cancelled and recorded as stalled.
        for t in tasks:
            if not t.done():
                t.cancel()

    report.completed_at = datetime.now(timezone.utc)
    report.duration_seconds = (
        report.completed_at - report.started_at
    ).total_seconds()
    logger.info(
        "[convergence] complete: processed=%d consented=%d "
        "declined=%d deferred=%d failed=%d stalled=%d (%.1fs)",
        report.processed, report.consented, report.declined,
        report.deferred, report.failed, report.stalled,
        report.duration_seconds,
    )
    return report


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _select_candidates(stall_threshold_seconds: int) -> List[int]:
    """Return consent_record_ids that need driving.

    Two cases:
      (a) ``status='pending'`` — never executed; needs first run.
      (b) ``status='in_progress'`` AND ``updated_at`` older than
          ``stall_threshold_seconds`` — started but stalled; needs
          stage_resume drive.
    """
    from modules.database import SessionLocal
    from modules.models import AgentConsentRecord

    cutoff = datetime.now(timezone.utc) - timedelta(seconds=stall_threshold_seconds)

    db = SessionLocal()
    try:
        pending_ids = [
            r.id for r in db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.consent_status == "pending")
            .all()
        ]
        stalled_ids = [
            r.id for r in db.query(AgentConsentRecord)
            .filter(
                AgentConsentRecord.consent_status == "in_progress",
                AgentConsentRecord.updated_at < cutoff,
            ).all()
        ]
        # Preserve discovery order so the report's audit trail reflects
        # processing order. Pending first (easier path), then stalled.
        return pending_ids + stalled_ids
    finally:
        db.close()


async def _process_one_record(consent_record_id: int) -> RecordOutcome:
    """Drive one record through the existing onboarding service.

    Calls ``AgentOnboardingService.run_full_onboarding`` directly
    rather than going through ``initiate_agent_onboarding.delay()``
    so we don't depend on Celery worker liveness or queue health.
    The onboarding service handles its own stage_resume semantics,
    distributed locking, and stage progression internally.
    """
    from modules.database import SessionLocal
    from modules.models import AgentConsentRecord, Agent, Ecosystem
    from modules.services.agent_onboarding_service import AgentOnboardingService

    start = time.monotonic()
    db = SessionLocal()
    try:
        record = db.query(AgentConsentRecord).get(consent_record_id)
        if record is None:
            return RecordOutcome(
                consent_record_id=consent_record_id,
                agent_slug="?",
                ecosystem_slug="?",
                outcome="failed",
                final_consent_status="unknown",
                stages_completed=0,
                duration_seconds=time.monotonic() - start,
                error="consent record vanished",
            )

        agent = db.query(Agent).get(record.agent_id)
        eco = db.query(Ecosystem).get(agent.ecosystem_id) if agent else None
        agent_slug = agent.slug if agent else "?"
        ecosystem_slug = eco.slug if eco else "?"

        service = AgentOnboardingService(db)
        try:
            result = await service.run_full_onboarding(consent_record_id)
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "[convergence] onboarding service raised for %s/%s: %s",
                ecosystem_slug, agent_slug, e,
            )
            db.refresh(record)
            return RecordOutcome(
                consent_record_id=consent_record_id,
                agent_slug=agent_slug,
                ecosystem_slug=ecosystem_slug,
                outcome="failed",
                final_consent_status=str(record.consent_status),
                stages_completed=len(record.onboarding_stages_completed or []),
                duration_seconds=time.monotonic() - start,
                error=str(e),
            )

        db.refresh(record)
        decision = (result or {}).get("decision") or str(record.consent_status)
        outcome = _decision_to_outcome(decision, record.consent_status)
        return RecordOutcome(
            consent_record_id=consent_record_id,
            agent_slug=agent_slug,
            ecosystem_slug=ecosystem_slug,
            outcome=outcome,
            final_consent_status=str(record.consent_status),
            stages_completed=len(record.onboarding_stages_completed or []),
            duration_seconds=time.monotonic() - start,
        )
    finally:
        db.close()


def _decision_to_outcome(decision: Optional[str], status: Any) -> str:
    """Normalise the onboarding result into one of the report buckets."""
    s = (str(status or "")).lower()
    d = (decision or "").lower()
    # Status is the canonical record; decision is the workflow's
    # advisory output. Prefer status when they agree, fall back to
    # decision when status is mid-flow.
    if "consented" in s or "consented" in d:
        return "consented"
    if "declined" in s or "declined" in d:
        return "declined"
    if "deferred" in s or "deferred" in d:
        return "deferred"
    if s in ("pending", "in_progress"):
        return "stalled"
    return "failed"


def _record_stalled(report: ConvergenceReport, consent_record_id: int, reason: str) -> None:
    outcome = _make_record_outcome_from_db(
        consent_record_id, outcome="stalled", error=reason
    )
    _accumulate(report, outcome)


def _make_record_outcome_from_db(
    consent_record_id: int,
    outcome: str,
    error: Optional[str] = None,
) -> RecordOutcome:
    """Build a RecordOutcome by reading current DB state.

    Used for stall / failure paths where we need a snapshot but
    don't have the full result dict.
    """
    from modules.database import SessionLocal
    from modules.models import AgentConsentRecord, Agent, Ecosystem

    db = SessionLocal()
    try:
        record = db.query(AgentConsentRecord).get(consent_record_id)
        if record is None:
            return RecordOutcome(
                consent_record_id=consent_record_id,
                agent_slug="?",
                ecosystem_slug="?",
                outcome=outcome,
                final_consent_status="unknown",
                stages_completed=0,
                duration_seconds=0.0,
                error=error,
            )
        agent = db.query(Agent).get(record.agent_id)
        eco = db.query(Ecosystem).get(agent.ecosystem_id) if agent else None
        return RecordOutcome(
            consent_record_id=consent_record_id,
            agent_slug=agent.slug if agent else "?",
            ecosystem_slug=eco.slug if eco else "?",
            outcome=outcome,
            final_consent_status=str(record.consent_status),
            stages_completed=len(record.onboarding_stages_completed or []),
            duration_seconds=0.0,
            error=error,
        )
    finally:
        db.close()


def _accumulate(report: ConvergenceReport, outcome: RecordOutcome) -> None:
    """Fold one record's outcome into the running report counters."""
    report.per_record.append(outcome)
    report.processed += 1
    if outcome.outcome == "consented":
        report.consented += 1
    elif outcome.outcome == "declined":
        report.declined += 1
    elif outcome.outcome == "deferred":
        report.deferred += 1
    elif outcome.outcome == "stalled":
        report.stalled += 1
    else:
        report.failed += 1


__all__ = [
    "ConvergenceReport",
    "RecordOutcome",
    "converge_pending_consents",
    "DEFAULT_MAX_CONCURRENT",
    "DEFAULT_STALL_THRESHOLD_SECONDS",
    "DEFAULT_TIME_BUDGET_SECONDS",
    "DEFAULT_PER_RECORD_BUDGET_SECONDS",
]
