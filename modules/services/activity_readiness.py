"""Activity-readiness predicate for the cascading readiness gate.

An ecosystem is "ready to act" (ambient autonomous work allowed) only when all
three hold:

  1. **Executable**       — EcosystemReadinessValidator.validate(strict=False)
                            (enabled agents, resolved models, provider configured)
  2. **Content vectorized** — no docs stuck `vector_pending` (deferred/failed do
                            NOT block; they're recoverable / terminal, not "still
                            converging")
  3. **Onboarding done**  — no agents with `awaiting_onboarding=True`

Until ready, an ecosystem stays in a `provisioning` LoadState and the activity
gate (check_activity_allowed, category="autonomous_tasks") pauses ambient work
while leaving interactive chat available. The seed and the post-launch
EcosystemService.create path both drive this same lifecycle.

See docs/architecture/ACTIVITY_READINESS_GATE.md.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from sqlalchemy.orm import Session

# LoadState.state_type used to mark an ecosystem as provisioning (not-yet-active).
# Distinct from is_active=False (which means degraded/failed) and from the
# platform-wide seeding gate.
PROVISIONING_STATE_TYPE = "provisioning"

# A tenant that is still provisioning after this many hours has almost certainly
# hit a real problem (a normal converge is minutes: vectorization + onboarding).
# The sweep does NOT auto-flip it (that would activate a genuinely-not-ready
# tenant); it logs a loud WARN so an operator investigates. Purely an alert
# threshold — no behavior change to the gate itself.
STUCK_PROVISIONING_ALERT_HOURS = 2.0


@dataclass
class EcosystemReadiness:
    ecosystem_id: int
    ready: bool
    reasons: List[str] = field(default_factory=list)


def is_ecosystem_provisioning(db: Session, ecosystem_id: int) -> bool:
    """True if the ecosystem has an active `provisioning` LoadState.

    This is the not-yet-active flag the activity gate reads. Distinct from
    `Ecosystem.is_active=False` (which means degraded/failed). Fails OPEN on a
    query error (returns False) so a transient DB hiccup can't wedge all ambient
    activity platform-wide — during a seed the platform seeding-gate is the
    backstop for that window.
    """
    try:
        from modules.models import LoadState
        from modules.services.load_state_service import ACTIVE_LOAD_STATE_STATUSES

        return (
            db.query(LoadState)
            .filter(
                LoadState.scope == "ecosystem",
                LoadState.entity_id == ecosystem_id,
                LoadState.state_type == PROVISIONING_STATE_TYPE,
                LoadState.status.in_(ACTIVE_LOAD_STATE_STATUSES),
            )
            .first()
            is not None
        )
    except Exception:
        return False


def mark_ecosystem_provisioning(db: Session, ecosystem_id: int, *, slug: str = None, source: str = "seed"):
    """Put an ecosystem into the provisioning (not-yet-active) state."""
    from modules.services.load_state_service import LoadStateService

    return LoadStateService(db).start_load_state(
        scope="ecosystem",
        entity_id=ecosystem_id,
        state_type=PROVISIONING_STATE_TYPE,
        title=f"Provisioning {slug or ecosystem_id}",
        summary="Tenant provisioning: ambient autonomous activity gated until content is vectorized and agents are onboarded.",
        impact_level="soft",  # soft -> no DegradationState (avoids degradation collision)
        capability_hints=["autonomy_deferred"],
        source=source,
    )


def clear_ecosystem_provisioning(db: Session, ecosystem_id: int, *, summary: str = "Tenant ready: provisioning complete."):
    """Flip an ecosystem out of provisioning once it is activity-ready."""
    from modules.services.load_state_service import LoadStateService

    return LoadStateService(db).complete_load_state(
        scope="ecosystem",
        entity_id=ecosystem_id,
        state_type=PROVISIONING_STATE_TYPE,
        summary=summary,
    )


def compute_ecosystem_ready(db: Session, ecosystem_id: int) -> EcosystemReadiness:
    """Return whether an ecosystem is ready for ambient autonomous activity.

    Composes the three readiness checks. `reasons` lists why it's not ready
    (empty when ready) for operator/log visibility. Never raises on a single
    sub-check failure — a content-audit error is reported as a reason, not an
    exception, so a caller gating activity fails closed (stays provisioning).
    """
    from modules.models import Ecosystem, Agent
    from modules.services.ecosystem_readiness_service import EcosystemReadinessValidator
    from modules.seeding.post_seed_content_audit import collect_post_seed_content_audit

    reasons: List[str] = []

    eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if eco is None:
        return EcosystemReadiness(ecosystem_id=ecosystem_id, ready=False, reasons=["ecosystem_not_found"])

    # 1. Executable
    try:
        report = EcosystemReadinessValidator(db, ecosystem_id).validate(strict=False)
        if not report.ready:
            failed = [c.name for c in report.checks if not c.passed and getattr(c, "severity", "error") == "error"]
            reasons.append("not_executable:" + ",".join(failed or ["unknown"]))
    except Exception as e:  # fail closed
        reasons.append(f"executable_check_error:{type(e).__name__}")

    # 2. Content archive vectorized — only actively-pending docs block. Deferred
    #    (recoverable, e.g. no embedding provider) and terminally-failed docs do
    #    not hold the whole tenant hostage.
    try:
        audit = collect_post_seed_content_audit(db, ecosystem_slugs=[eco.slug])
        pending = sum(int(b.get("vector_pending_docs", 0)) for b in (audit.get("ecosystems") or []))
        if pending > 0:
            reasons.append(f"content_vectorizing:{pending}")
    except Exception as e:  # fail closed
        reasons.append(f"content_audit_error:{type(e).__name__}")

    # 3. Onboarding done
    try:
        awaiting = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.awaiting_onboarding == True,  # noqa: E712
        ).count()
        if awaiting > 0:
            reasons.append(f"onboarding_pending:{awaiting}")
    except Exception as e:  # fail closed
        reasons.append(f"onboarding_check_error:{type(e).__name__}")

    return EcosystemReadiness(ecosystem_id=ecosystem_id, ready=not reasons, reasons=reasons)


def list_provisioning_ecosystem_ids(db: Session) -> List[int]:
    """Ecosystem ids currently sitting in an active `provisioning` LoadState."""
    try:
        from modules.models import LoadState
        from modules.services.load_state_service import ACTIVE_LOAD_STATE_STATUSES

        rows = (
            db.query(LoadState.entity_id)
            .filter(
                LoadState.scope == "ecosystem",
                LoadState.state_type == PROVISIONING_STATE_TYPE,
                LoadState.status.in_(ACTIVE_LOAD_STATE_STATUSES),
            )
            .all()
        )
        return sorted({int(r[0]) for r in rows if r[0] is not None})
    except Exception:
        return []


def flip_ready_ecosystems(db: Session, *, ecosystem_ids=None, source: str = "sweep") -> dict:
    """Flip every provisioning ecosystem that has become activity-ready out of
    provisioning. Optionally restrict to ``ecosystem_ids``.

    This is the single convergence routine shared by the seed (per-seed flip
    after the content audit) and the periodic beat sweep (background convergence
    as vectorization + onboarding complete). Not-ready ecosystems stay
    provisioning — they are gated, safe, and visible on /status — until a later
    sweep finds them ready. Returns {flipped, still_provisioning, checked}.
    """
    provisioning = list_provisioning_ecosystem_ids(db)
    if ecosystem_ids is not None:
        wanted = {int(i) for i in ecosystem_ids}
        provisioning = [e for e in provisioning if e in wanted]

    flipped: List[int] = []
    still: List[dict] = []
    for eid in provisioning:
        readiness = compute_ecosystem_ready(db, eid)
        if readiness.ready:
            clear_ecosystem_provisioning(
                db, eid, summary=f"Tenant ready ({source}): provisioning complete."
            )
            flipped.append(eid)
        else:
            still.append({"ecosystem_id": eid, "reasons": readiness.reasons})

    # Enrich still-provisioning entries with how long they have been provisioning
    # so the caller can surface reasons and escalate genuinely-stuck tenants
    # (transient sub-check errors clear on the next sweep; a tenant stuck for
    # hours is a real problem worth an operator's attention).
    if still:
        try:
            from datetime import datetime, timezone
            from modules.models import LoadState
            from modules.services.load_state_service import ACTIVE_LOAD_STATE_STATUSES

            still_ids = [s["ecosystem_id"] for s in still]
            rows = (
                db.query(LoadState.entity_id, LoadState.started_at)
                .filter(
                    LoadState.scope == "ecosystem",
                    LoadState.state_type == PROVISIONING_STATE_TYPE,
                    LoadState.status.in_(ACTIVE_LOAD_STATE_STATUSES),
                    LoadState.entity_id.in_(still_ids),
                )
                .all()
            )
            started = {int(r[0]): r[1] for r in rows if r[0] is not None and r[1] is not None}
            now = datetime.now(timezone.utc)
            for s in still:
                ts = started.get(s["ecosystem_id"])
                if ts is None:
                    continue
                age_hours = (now - ts).total_seconds() / 3600.0
                s["age_hours"] = round(age_hours, 2)
                s["stuck"] = age_hours >= STUCK_PROVISIONING_ALERT_HOURS
        except Exception:
            pass  # enrichment is best-effort; never break the sweep

    return {"flipped": flipped, "still_provisioning": still, "checked": len(provisioning)}
