"""
Shared reservation gate for summarization work.

The Summary table already has the strongest invariant we need: one row per
``(subject_type, subject_id)``. We use a draft Summary row as a durable
pre-queue reservation so independent triggers cannot all enqueue expensive
Summarizer workflows before the final summary is written.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


ACTIVE_RESERVATION_STATES = {"queued", "running", "processing"}


@dataclass(frozen=True)
class SummaryReservation:
    """Outcome from attempting to reserve summarization work."""

    status: str
    summary_id: Optional[int] = None
    message: str = ""

    @property
    def should_queue(self) -> bool:
        return self.status in {"reserved", "refresh_reserved"}


def canonical_summary_subject_type(subject_type: str) -> str:
    """Normalize legacy aliases before checking the unique summary key."""

    normalized = (subject_type or "").strip().lower()
    if normalized == "content":
        return "document"
    return normalized


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _reservation_payload(
    *,
    trigger_source: str,
    force_refresh: bool,
    extra: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "state": "queued",
        "reserved_at": _now_iso(),
        "trigger_source": trigger_source,
        "force_refresh": bool(force_refresh),
    }
    if extra:
        payload["extra"] = extra
    return payload


def _parse_reservation_timestamp(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except Exception:
        return None


def _has_active_reservation(summary) -> bool:
    """Return True iff the reservation is in an active state and hasn't blown its TTL.

    Two different TTLs apply depending on which lifecycle stage we're in:

    - ``state="queued"`` uses ``SUMMARY_RESERVATION_TTL_SECONDS`` (default 2h) —
      the long window covers Celery backlogs / worker startup / rate-limit
      backoffs between reservation and worker claim.

    - ``state="running"`` / ``"processing"`` uses ``SUMMARY_RUNNING_TTL_SECONDS``
      (default 15 min, measured from ``started_at``). A running summarization
      that hasn't reached ``mark_summary_generation_completed`` in 15 minutes
      is treated as dead: the worker crashed, the workflow node failed to
      transition the row, the litellm call timed out without exception, etc.
      Letting the long queue TTL govern this case meant stuck drafts blocked
      retries for the full 2-hour window — and ``post_seed_content_audit``
      reports them as ``missing_summary`` the whole time. Observed live on
      2026-05-23 reset: 8 of 9 reported gaps had ``state="running"``,
      ``started_at`` 5–15 minutes old, and the unaltered 75-char placeholder
      ``"Summarization has been reserved and is waiting for the Summarizer
      workflow."`` Same data, no recovery path.
    """
    data = summary.extended_data if isinstance(summary.extended_data, dict) else {}
    reservation = data.get("summarization_reservation")
    if not isinstance(reservation, dict):
        return False
    state = str(reservation.get("state") or "").strip().lower()
    if state not in ACTIVE_RESERVATION_STATES:
        return False

    # Running/processing: short TTL from ``started_at``.
    if state in {"running", "processing"}:
        started_dt = _parse_reservation_timestamp(reservation.get("started_at"))
        if started_dt is None:
            # No ``started_at`` recorded — fall through to the queued window;
            # better than declaring it stale on a missing field.
            started_dt = _parse_reservation_timestamp(reservation.get("reserved_at"))
        if started_dt is None:
            return True
        running_ttl = int(os.getenv("SUMMARY_RUNNING_TTL_SECONDS", "900") or "900")
        return (datetime.now(timezone.utc) - started_dt).total_seconds() < max(60, running_ttl)

    # Queued: long TTL from ``reserved_at``.
    reserved_dt = _parse_reservation_timestamp(reservation.get("reserved_at"))
    if reserved_dt is None:
        return True
    queued_ttl = int(os.getenv("SUMMARY_RESERVATION_TTL_SECONDS", "7200") or "7200")
    return (datetime.now(timezone.utc) - reserved_dt).total_seconds() < max(60, queued_ttl)


def is_summary_reservation_stale(summary) -> bool:
    """Public predicate: True iff this Summary has a non-terminal reservation
    that's past its TTL.

    Used by the bootstrap doctor to distinguish "draft because a workflow is
    legitimately running right now" (skip, don't double-queue) from "draft
    because the workflow died and nothing released the reservation" (re-queue
    with ``force_refresh=True``).

    Note: this is NOT the inverse of ``_has_active_reservation``. A summary
    with no reservation metadata at all is not "stale" — it's never been
    reserved. We only return True when there IS a reservation record and it's
    in an active state but past its TTL.
    """
    data = summary.extended_data if isinstance(summary.extended_data, dict) else {}
    reservation = data.get("summarization_reservation")
    if not isinstance(reservation, dict):
        return False
    state = str(reservation.get("state") or "").strip().lower()
    if state not in ACTIVE_RESERVATION_STATES:
        # Already terminal (completed/failed) — not stale, just done.
        return False
    return not _has_active_reservation(summary)


def reserve_summarization_work(
    db: Session,
    *,
    subject_type: str,
    subject_id: int,
    ecosystem_id: int,
    trigger_source: str,
    force_refresh: bool = False,
    generation_method: str = "automatic",
    extra: Optional[Dict[str, Any]] = None,
) -> SummaryReservation:
    """
    Reserve summarization before queuing Celery/workflow work.

    For normal runs, any existing non-archived row blocks duplicate queueing.
    For force refresh, a completed row stays public while recording an active
    reservation in ``extended_data`` so concurrent force requests collapse.
    """

    from modules.models import Summary

    canonical_type = canonical_summary_subject_type(subject_type)
    subject_id = int(subject_id)
    ecosystem_id = int(ecosystem_id)

    existing = (
        db.query(Summary)
        .filter(
            Summary.subject_type == canonical_type,
            Summary.subject_id == subject_id,
        )
        .first()
    )

    if existing:
        status = str(existing.status or "").strip().lower()
        if _has_active_reservation(existing):
            return SummaryReservation(
                status="already_queued",
                summary_id=int(existing.id),
                message=f"Summarization already reserved for {canonical_type} #{subject_id}",
            )

        if not force_refresh and status != "archived":
            return SummaryReservation(
                status="already_summarized" if status != "draft" else "already_queued",
                summary_id=int(existing.id),
                message=f"Summary already exists for {canonical_type} #{subject_id}",
            )

        data = dict(existing.extended_data) if isinstance(existing.extended_data, dict) else {}
        existing.extended_data = {
            **data,
            "summarization_reservation": _reservation_payload(
                trigger_source=trigger_source,
                force_refresh=force_refresh,
                extra=extra,
            ),
        }
        if status in {"draft", "archived"}:
            existing.status = "draft"
            existing.requires_review = True
        db.flush()
        return SummaryReservation(
            status="refresh_reserved",
            summary_id=int(existing.id),
            message=f"Reserved refresh for {canonical_type} #{subject_id}",
        )

    placeholder = Summary(
        ecosystem_id=ecosystem_id,
        subject_type=canonical_type,
        subject_id=subject_id,
        title=f"Summarization pending for {canonical_type} #{subject_id}",
        summary="Summarization has been reserved and is waiting for the Summarizer workflow.",
        key_points=[],
        sentiment="neutral",
        status="draft",
        category=canonical_type,
        tags=["summarization-reserved"],
        generation_method=generation_method,
        confidence=0.0,
        requires_review=True,
        extended_data={
            "summarization_reservation": _reservation_payload(
                trigger_source=trigger_source,
                force_refresh=force_refresh,
                extra=extra,
            )
        },
    )
    db.add(placeholder)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing_after_race = (
            db.query(Summary)
            .filter(
                Summary.subject_type == canonical_type,
                Summary.subject_id == subject_id,
            )
            .first()
        )
        return SummaryReservation(
            status="already_queued" if existing_after_race else "race_lost",
            summary_id=int(existing_after_race.id) if existing_after_race else None,
            message=f"Summarization was reserved concurrently for {canonical_type} #{subject_id}",
        )

    return SummaryReservation(
        status="reserved",
        summary_id=int(placeholder.id),
        message=f"Reserved summarization for {canonical_type} #{subject_id}",
    )


def begin_summarization_work(
    db: Session,
    *,
    subject_type: str,
    subject_id: int,
    ecosystem_id: int,
    trigger_source: str,
    generation_method: str = "automatic",
    extra: Optional[Dict[str, Any]] = None,
) -> SummaryReservation:
    """
    Claim an existing queued reservation at worker start.

    This catches direct Celery calls too: if no reservation exists, the worker
    creates one and marks it running; if another worker already claimed it, this
    call skips before any provider/workflow work happens.
    """

    from modules.models import Summary

    canonical_type = canonical_summary_subject_type(subject_type)
    subject_id = int(subject_id)
    existing = (
        db.query(Summary)
        .filter(
            Summary.subject_type == canonical_type,
            Summary.subject_id == subject_id,
        )
        .with_for_update()
        .first()
    )

    if existing:
        status = str(existing.status or "").strip().lower()
        data = dict(existing.extended_data) if isinstance(existing.extended_data, dict) else {}
        reservation = data.get("summarization_reservation")
        reservation_state = (
            str(reservation.get("state") or "").strip().lower()
            if isinstance(reservation, dict)
            else ""
        )
        if reservation_state in {"running", "processing"} and _has_active_reservation(existing):
            return SummaryReservation(
                status="already_queued",
                summary_id=int(existing.id),
                message=f"Summarization already running for {canonical_type} #{subject_id}",
            )
        if status not in {"draft", "archived"} and not _has_active_reservation(existing):
            return SummaryReservation(
                status="already_summarized",
                summary_id=int(existing.id),
                message=f"Summary already exists for {canonical_type} #{subject_id}",
            )

        data["summarization_reservation"] = {
            **(reservation if isinstance(reservation, dict) else {}),
            **_reservation_payload(
                trigger_source=trigger_source,
                force_refresh=False,
                extra=extra,
            ),
            "state": "running",
            "started_at": _now_iso(),
        }
        existing.extended_data = data
        existing.status = "draft" if status in {"", "archived"} else existing.status
        db.flush()
        return SummaryReservation(
            status="reserved",
            summary_id=int(existing.id),
            message=f"Claimed summarization for {canonical_type} #{subject_id}",
        )

    reservation = reserve_summarization_work(
        db,
        subject_type=canonical_type,
        subject_id=subject_id,
        ecosystem_id=ecosystem_id,
        trigger_source=trigger_source,
        generation_method=generation_method,
        extra=extra,
    )
    if reservation.should_queue:
        summary = (
            db.query(Summary)
            .filter(Summary.id == reservation.summary_id)
            .with_for_update()
            .first()
        )
        if summary:
            data = dict(summary.extended_data) if isinstance(summary.extended_data, dict) else {}
            reservation_data = data.get("summarization_reservation")
            data["summarization_reservation"] = {
                **(reservation_data if isinstance(reservation_data, dict) else {}),
                "state": "running",
                "started_at": _now_iso(),
            }
            summary.extended_data = data
            db.flush()
    return reservation


def mark_summary_generation_completed(summary, *, extra: Optional[Dict[str, Any]] = None) -> None:
    """Clear/complete reservation metadata when final summary content is saved."""

    data = dict(summary.extended_data) if isinstance(summary.extended_data, dict) else {}
    reservation = data.get("summarization_reservation")
    if isinstance(reservation, dict):
        reservation = {
            **reservation,
            "state": "completed",
            "completed_at": _now_iso(),
        }
        data["summarization_reservation"] = reservation
    if extra:
        data.update(extra)
    summary.extended_data = data


def release_summarization_reservation(
    db: Session,
    *,
    subject_type: str,
    subject_id: int,
    reason: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> bool:
    """Mark a summarization reservation as failed so a future retry can re-acquire.

    Called from workflow-trigger / scheduler paths when the workflow that
    holds an active reservation fails or times out mid-flight. Without this,
    the reservation stays in ``state=running`` for up to the TTL (default
    7200s) and blocks every retry attempt during that window, even when the
    original run is provably dead.

    Setting ``state="failed"`` is sufficient because the
    ``_has_active_reservation`` check + ``begin_summarization_work`` only
    treat ``ACTIVE_RESERVATION_STATES`` (``queued|running|processing``) as
    blocking. Any other terminal state (including ``failed``) lets a fresh
    ``begin_summarization_work`` re-claim the slot via the
    ``existing.status in {"draft", "archived"}`` re-entry branch.

    Returns True when a reservation was released, False when no eligible
    row exists (already-completed summaries are left alone; circuit-breaker
    rows on the Summary row are unrelated and untouched).
    """
    from modules.models import Summary

    canonical_type = canonical_summary_subject_type(subject_type)
    subject_id = int(subject_id)
    summary = (
        db.query(Summary)
        .filter(
            Summary.subject_type == canonical_type,
            Summary.subject_id == subject_id,
        )
        .with_for_update()
        .first()
    )
    if not summary:
        return False

    data = dict(summary.extended_data) if isinstance(summary.extended_data, dict) else {}
    reservation = data.get("summarization_reservation")
    if not isinstance(reservation, dict):
        return False
    current_state = str(reservation.get("state") or "").strip().lower()
    if current_state not in ACTIVE_RESERVATION_STATES:
        # Already terminal — nothing to release.
        return False

    reservation = {
        **reservation,
        "state": "failed",
        "failed_at": _now_iso(),
    }
    if reason:
        reservation["failure_reason"] = str(reason)[:500]
    data["summarization_reservation"] = reservation
    if extra:
        data.update(extra)
    summary.extended_data = data
    db.flush()
    return True
