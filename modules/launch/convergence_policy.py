"""
Launch convergence policy — sequences post-seed / create / import work.

Phases: seed -> vectorize -> onboard -> summarize -> active

State lives in ``LoadState.status_metadata.convergence_phase`` (platform scope
during full reset; per-ecosystem scope for API create / ZIP import). This
extends existing ``LoadStateService`` + seeding gate — it does not add a
parallel Redis phase namespace.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

from sqlalchemy.orm import Session

from modules.services.load_state_service import (
    ACTIVE_LOAD_STATE_STATUSES,
    LoadStateService,
)

logger = logging.getLogger(__name__)

WorkKind = Literal["infra", "rag", "onboard", "summarize", "autonomous"]
ConvergencePhase = Literal["seed", "vectorize", "onboard", "summarize", "active"]

CONVERGENCE_PHASES: tuple[str, ...] = (
    "seed",
    "vectorize",
    "onboard",
    "summarize",
    "active",
)
_PHASE_INDEX = {phase: idx for idx, phase in enumerate(CONVERGENCE_PHASES)}

_WORK_KIND_ALLOWED: Dict[str, frozenset[str]] = {
    "seed": frozenset({"infra"}),
    "vectorize": frozenset({"infra", "rag"}),
    "onboard": frozenset({"infra", "rag", "onboard"}),
    "summarize": frozenset({"infra", "rag", "onboard", "summarize"}),
    "active": frozenset({"infra", "rag", "onboard", "summarize", "autonomous"}),
}

DEFAULT_CONVERGENCE_CONFIG: Dict[str, Any] = {
    "vectorize_min_pct": 85,
    "vectorize_phase_max_minutes": 120,
    "onboard_phase_max_minutes": 180,
    "summarize_min_pct": 50,
    "summarize_phase_max_minutes": 240,
    "embedding_slot_wait_seconds": 120,
    "reserved_embedding_slots": 4,
    "defer_retry_seconds": 120,
}

# Local-mode phase-timeout floor. The prod defaults above are HOURS because the
# autonomous content work that drives the convergence pct gates (vectorize docs,
# summarize docs) is expected to complete. On a local/laptop stack that work is
# slow, and on a LEAN seed (skip_onboarding / consent-exempt agents) the
# summarizers never run at all — so `summary_pct` stalls below the gate and the
# phase sits on its multi-hour timeout, freezing ALL autonomy behind the
# convergence TASK_GUARD (observed 2026-06-30: a triad+local seed stuck in
# `summarize` at summary_pct=16% for hours). Shortening the timeouts in local
# mode lets a local stack converge via timeout in minutes. Operator config in
# `autonomy.load_state.convergence` still overrides these. Prod is untouched.
LOCAL_CONVERGENCE_TIMEOUTS: Dict[str, Any] = {
    "vectorize_phase_max_minutes": 10,
    "onboard_phase_max_minutes": 10,
    "summarize_phase_max_minutes": 10,
}


def _local_convergence_mode(db: Session) -> bool:
    """True when the stack runs local models — gates the short timeouts above.

    Prod-safe: production keeps the long, content-driven timeouts. Non-prod
    stacks (``LABORFORGE_ENV`` not ``prod``) also get the short local timeouts
    so a wiped overlay / minimal reset cannot freeze convergence for hours.
    """
    try:
        from modules.local_models_overlay import is_local_mode_active

        if is_local_mode_active(db):
            return True
    except Exception:  # pragma: no cover - defensive: never let detection break config
        pass
    env = os.getenv("LABORFORGE_ENV", "local").strip().lower()
    return env not in ("prod", "production")


_CLOUD_EMBED_PROVIDERS = frozenset(
    {"openrouter", "openai", "anthropic", "gemini", "mistral", "deepseek"}
)


def _can_timeout_advance_vectorization(metrics: Dict[str, Any]) -> bool:
    """Timeout escape hatch for vectorization phases.

    Do not advance on the clock alone when seeded docs exist but zero chunks
    ever vectorized — that pattern means embeddings are misconfigured, not slow.
    """
    seeded = int(metrics.get("seeded_docs") or 0)
    ready = int(metrics.get("vector_ready_docs") or 0)
    if seeded == 0:
        return True
    return ready > 0


def diagnose_vectorization_blocker(
    db: Session, *, ecosystem_id: Optional[int] = None
) -> Dict[str, Any]:
    """Surface why vector_pct is stalled (embed misconfig, backbone down, …)."""
    from modules.constants import ADMIN_ECOSYSTEM_ID

    metrics = _audit_metrics(db, ecosystem_id=ecosystem_id)
    seeded = int(metrics.get("seeded_docs") or 0)
    ready = int(metrics.get("vector_ready_docs") or 0)
    pending = int(metrics.get("vector_pending_docs") or 0)
    vector_pct = float(metrics.get("vector_pct") or 0)

    result: Dict[str, Any] = {
        "blocked": False,
        "reason": None,
        "vector_pct": vector_pct,
        "seeded_docs": seeded,
        "vector_pending_docs": pending,
        "vector_ready_docs": ready,
        "embedding_model": None,
        "local_mode_active": False,
    }

    try:
        from modules.local_models_overlay import is_local_mode_active

        result["local_mode_active"] = bool(is_local_mode_active(db))
    except Exception:
        pass

    eco_id = ecosystem_id if ecosystem_id is not None else ADMIN_ECOSYSTEM_ID
    try:
        from modules.models import Ecosystem

        eco = db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
        if eco and isinstance(eco.settings, dict):
            cap = eco.settings.get("capability_models") or {}
            if isinstance(cap, dict):
                result["embedding_model"] = cap.get("embedding")
    except Exception:
        pass

    if seeded == 0 or vector_pct >= 85:
        return result

    embed = str(result.get("embedding_model") or "")
    provider = embed.split(":", 1)[0].lower() if ":" in embed else ""

    try:
        from modules.tasks._llm_gate import llm_backbone_blocked

        backbone_blocked, backbone_reason = llm_backbone_blocked(db=db)
        if backbone_blocked:
            result["blocked"] = True
            result["reason"] = backbone_reason
            return result
    except Exception:
        pass

    # Stalled vectorization: seeded docs exist but almost none are ready.
    stalled = seeded > 0 and ready < seeded and vector_pct < 85
    if (
        stalled
        and not result["local_mode_active"]
        and provider in _CLOUD_EMBED_PROVIDERS
        and os.getenv("LABORFORGE_ENV", "local").strip().lower() not in ("prod", "production")
    ):
        result["blocked"] = True
        result["reason"] = (
            f"Embedding routes to {embed or provider} but local models overlay is "
            "not active — re-run reset with local_ollama or point embeddings at Ollama"
        )
    return result

_INFRA_TASK_PREFIXES = (
    "integrity_",
    "task_recovery",
    "email_",
    "flip_",
    "dashboard_",
    "cost_",
    "degradation_",
    "provider_health",
    "system_integrity",
    "mcp_",
    "oauth_",
)


@dataclass(frozen=True)
class ConvergenceResult:
    allowed: bool
    reason: Optional[str] = None
    message: Optional[str] = None
    deferred: bool = False
    resume_after_seconds: Optional[int] = None
    phase: Optional[str] = None
    scope: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "message": self.message,
            "deferred": self.deferred,
            "resume_after_seconds": self.resume_after_seconds,
            "phase": self.phase,
            "scope": self.scope,
        }


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _phase_at_least(current: str, required: str) -> bool:
    return _PHASE_INDEX.get(current, 0) >= _PHASE_INDEX.get(required, 0)


def _normalize_task_type(task_type: Optional[str]) -> str:
    return str(task_type or "").strip().lower().replace(" ", "_")


def task_type_to_work_kind(task_type: Optional[str]) -> Optional[WorkKind]:
    """Map scheduled / bootstrap task types to convergence work kinds."""
    normalized = _normalize_task_type(task_type)
    if not normalized:
        return None

    if normalized.startswith("rag_") or normalized in {
        "document_vectorization",
        "rag_document_processing",
    }:
        return "rag"
    if normalized.startswith("onboarding_") or normalized in {
        "initial_behavioral_interview",
        "agent_onboarding",
    }:
        return "onboard"
    if (
        "summarization" in normalized
        or normalized.startswith("document_summarization")
        or normalized.startswith("conversation_summarization")
        or normalized in {"required_summarization", "summarize_document", "summarize_conversation"}
    ):
        return "summarize"
    if any(normalized.startswith(prefix) for prefix in _INFRA_TASK_PREFIXES) or normalized in {
        "flip_ready_provisioning_ecosystems",
        "provider_health_probe",
        # Fan-out dispatcher only — creates Task rows, no provider/LLM calls.
        # Must run during vectorize/onboard/summarize or scheduled agent work
        # never starts (launch convergence defers ``autonomous`` until active).
        "job_schedule_runner",
    }:
        return "infra"
    if normalized in {
        "agent_check_in",
        "agent_autonomy_moment",
        "job_scheduled_work",
        "agent_social_response",
        "social_message",
        "social_post",
    } or normalized.startswith(("reflection_", "social_", "memory_", "ontology_", "custom_field")):
        return "autonomous"
    return "autonomous"


def get_convergence_config(db: Session, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
    service = LoadStateService(db)
    config, _, _ = service.config_manager.get_resource_management_config(ecosystem_id or 1)
    autonomy = config.get("autonomy") if isinstance(config, dict) else {}
    load_state_cfg = autonomy.get("load_state") if isinstance(autonomy, dict) else {}
    convergence_cfg = load_state_cfg.get("convergence") if isinstance(load_state_cfg, dict) else {}
    merged = dict(DEFAULT_CONVERGENCE_CONFIG)
    # Local mode shortens the phase timeouts (see LOCAL_CONVERGENCE_TIMEOUTS) so a
    # laptop/lean stack doesn't freeze for hours waiting on content gates it can't
    # meet. Applied UNDER explicit operator config so a deliberate override wins.
    if _local_convergence_mode(db):
        merged.update(LOCAL_CONVERGENCE_TIMEOUTS)
    if isinstance(convergence_cfg, dict):
        merged.update({k: v for k, v in convergence_cfg.items() if v is not None})
    return merged


def _phase_from_metadata(metadata: Optional[Dict[str, Any]]) -> Optional[str]:
    if not isinstance(metadata, dict):
        return None
    phase = str(metadata.get("convergence_phase") or "").strip().lower()
    if phase in CONVERGENCE_PHASES and phase != "active":
        return phase
    return None


def _get_platform_convergence_state(db: Session):
    from modules.models import LoadState

    states = (
        db.query(LoadState)
        .filter(
            LoadState.scope == "platform",
            LoadState.entity_id.is_(None),
            LoadState.status.in_(ACTIVE_LOAD_STATE_STATUSES),
        )
        .order_by(LoadState.started_at.desc())
        .all()
    )
    for state in states:
        if _phase_from_metadata(state.status_metadata):
            return state
    return None


def _get_ecosystem_convergence_state(db: Session, ecosystem_id: int):
    from modules.models import LoadState

    states = (
        db.query(LoadState)
        .filter(
            LoadState.scope == "ecosystem",
            LoadState.entity_id == ecosystem_id,
            LoadState.status.in_(ACTIVE_LOAD_STATE_STATUSES),
        )
        .order_by(LoadState.started_at.desc())
        .all()
    )
    for state in states:
        if _phase_from_metadata(state.status_metadata):
            return state
    return None


def get_platform_convergence_phase(db: Session) -> str:
    from modules.seeding_gate import is_seeding_in_progress

    if is_seeding_in_progress():
        return "seed"
    state = _get_platform_convergence_state(db)
    if state is None:
        return "active"
    return _phase_from_metadata(state.status_metadata) or "active"


def get_ecosystem_convergence_phase(db: Session, ecosystem_id: int) -> Optional[str]:
    state = _get_ecosystem_convergence_state(db, ecosystem_id)
    if state is None:
        return None
    return _phase_from_metadata(state.status_metadata)


def _work_kind_allowed_for_phase(phase: str, work_kind: WorkKind) -> bool:
    return work_kind in _WORK_KIND_ALLOWED.get(phase, _WORK_KIND_ALLOWED["active"])


def _defer_result(
    *,
    reason: str,
    phase: str,
    scope: str,
    resume_after_seconds: int,
    message: Optional[str] = None,
) -> ConvergenceResult:
    return ConvergenceResult(
        allowed=False,
        reason=reason,
        message=message or f"Launch convergence phase '{phase}' ({scope}) defers {reason}",
        deferred=True,
        resume_after_seconds=resume_after_seconds,
        phase=phase,
        scope=scope,
    )


def evaluate_launch_convergence(
    db: Session,
    work_kind: WorkKind,
    *,
    ecosystem_id: Optional[int] = None,
    task_type: Optional[str] = None,
    exempt: bool = False,
) -> ConvergenceResult:
    """
    Single chokepoint for launch sequencing.

    Decision order:
    1. seeding gate (non-infra blocked)
    2. platform convergence phase
    3. per-ecosystem convergence phase (when ecosystem_id set)
    4. existing load_state task_rules
    5. warmup (autonomous only)
    """
    if exempt:
        return ConvergenceResult(allowed=True)

    resolved_kind: WorkKind = work_kind
    if task_type:
        mapped = task_type_to_work_kind(task_type)
        if mapped:
            resolved_kind = mapped

    config = get_convergence_config(db, ecosystem_id)
    retry_seconds = int(config.get("defer_retry_seconds") or 120)

    try:
        from modules.seeding_gate import (
            get_warmup_remaining_seconds,
            is_in_warmup_period,
            is_seeding_in_progress,
        )

        if is_seeding_in_progress() and resolved_kind != "infra":
            return _defer_result(
                reason="seeding_in_progress",
                phase="seed",
                scope="platform",
                resume_after_seconds=60,
                message="Database seeding is in progress",
            )

        platform_phase = get_platform_convergence_phase(db)
        if platform_phase != "active" and not _work_kind_allowed_for_phase(platform_phase, resolved_kind):
            return _defer_result(
                reason=f"launch_convergence_{platform_phase}",
                phase=platform_phase,
                scope="platform",
                resume_after_seconds=retry_seconds,
            )

        if ecosystem_id is not None:
            eco_phase = get_ecosystem_convergence_phase(db, ecosystem_id)
            if eco_phase and not _work_kind_allowed_for_phase(eco_phase, resolved_kind):
                return _defer_result(
                    reason=f"ecosystem_convergence_{eco_phase}",
                    phase=eco_phase,
                    scope=f"ecosystem:{ecosystem_id}",
                    resume_after_seconds=retry_seconds,
                )

        if ecosystem_id and task_type:
            load_decision = LoadStateService(db).evaluate_task_policy(ecosystem_id, task_type)
            if not load_decision.get("allowed", True):
                return ConvergenceResult(
                    allowed=False,
                    reason=load_decision.get("reason", "load_state_deferred"),
                    message=load_decision.get("message"),
                    deferred=bool(load_decision.get("deferred", True)),
                    resume_after_seconds=int(
                        load_decision.get("resume_after_seconds") or retry_seconds
                    ),
                    scope=f"ecosystem:{ecosystem_id}",
                )

        if resolved_kind == "autonomous" and is_in_warmup_period():
            remaining = int(get_warmup_remaining_seconds() or 0)
            return _defer_result(
                reason="warmup_period",
                phase=platform_phase,
                scope="platform",
                resume_after_seconds=max(remaining, 60),
                message="Post-seed warmup is active",
            )

        if resolved_kind == "autonomous" and ecosystem_id is not None:
            from modules.services.activity_readiness import check_activity_allowed

            activity = check_activity_allowed(db, ecosystem_id)
            if not activity.get("allowed", True):
                eco_phase = get_ecosystem_convergence_phase(db, ecosystem_id)
                return ConvergenceResult(
                    allowed=False,
                    reason=activity.get("reason", "activity_not_ready"),
                    message=activity.get("message"),
                    deferred=bool(activity.get("deferred", True)),
                    resume_after_seconds=int(activity.get("retry_after_seconds") or retry_seconds),
                    phase=eco_phase or platform_phase,
                    scope=f"ecosystem:{ecosystem_id}",
                )
    except Exception as exc:
        logger.debug("Launch convergence evaluation failed open: %s", exc)

    return ConvergenceResult(allowed=True)


def start_platform_launch_convergence(
    db: Session,
    *,
    phase: str = "vectorize",
    source: str = "run_seed",
) -> Any:
    """Begin platform-wide post-reset convergence (after seeding gate clears)."""
    if phase not in CONVERGENCE_PHASES:
        phase = "vectorize"
    now = _utcnow().isoformat()
    service = LoadStateService(db)
    return service.start_load_state(
        scope="platform",
        entity_id=None,
        state_type="maintenance",
        title="Platform launch convergence",
        summary=f"Post-seed convergence phase: {phase}",
        status="running",
        impact_level="soft",
        capability_hints=["autonomy_deferred", "summarization_delayed", "search_partial"],
        source=source,
        metadata={
            "convergence_phase": phase,
            "convergence_started_at": now,
            f"{phase}_started_at": now,
        },
    )


def start_ecosystem_launch_convergence(
    db: Session,
    ecosystem_id: int,
    *,
    state_type: str = "onboarding_burst",
    phase: str = "vectorize",
    source: str = "create",
    slug: Optional[str] = None,
) -> Any:
    """Begin per-ecosystem convergence (API create / import)."""
    if phase not in CONVERGENCE_PHASES:
        phase = "vectorize"
    now = _utcnow().isoformat()
    label = slug or f"ecosystem {ecosystem_id}"
    service = LoadStateService(db)
    return service.start_load_state(
        scope="ecosystem",
        entity_id=ecosystem_id,
        state_type=state_type,
        title=f"Ecosystem launch convergence ({label})",
        summary=f"Convergence phase: {phase}",
        status="running",
        impact_level="soft",
        capability_hints=["onboarding_in_progress", "autonomy_deferred", "summarization_delayed"],
        source=source,
        metadata={
            "convergence_phase": phase,
            "convergence_started_at": now,
            f"{phase}_started_at": now,
        },
    )


def _set_convergence_phase(db: Session, state, new_phase: str) -> None:
    now = _utcnow().isoformat()
    metadata = dict(state.status_metadata or {})
    metadata["convergence_phase"] = new_phase
    metadata[f"{new_phase}_started_at"] = now
    LoadStateService(db).update_load_state(
        state.id,
        summary=f"Convergence phase: {new_phase}",
        metadata=metadata,
    )


def _complete_convergence_state(db: Session, state) -> None:
    LoadStateService(db).update_load_state(
        state.id,
        status="completed",
        metadata={**(state.status_metadata or {}), "convergence_phase": "active"},
    )


def _phase_started_at(state, phase: str) -> Optional[datetime]:
    metadata = state.status_metadata or {}
    raw = metadata.get(f"{phase}_started_at") or metadata.get("convergence_started_at")
    if not raw:
        return state.started_at
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except Exception:
        return state.started_at


def _audit_metrics(db: Session, *, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.models import Ecosystem
    from modules.seeding.post_seed_content_audit import collect_post_seed_content_audit

    slugs: Optional[List[str]] = None
    if ecosystem_id is not None:
        eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        slugs = [eco.slug] if eco and eco.slug else None
    else:
        slugs = [
            eco.slug
            for eco in db.query(Ecosystem)
            .filter(Ecosystem.id != ADMIN_ECOSYSTEM_ID, Ecosystem.is_active == True)  # noqa: E712
            .all()
            if eco.slug
        ]

    audit = collect_post_seed_content_audit(db, ecosystem_slugs=slugs)
    totals = audit.get("totals") if isinstance(audit.get("totals"), dict) else {}
    seeded = int(totals.get("seeded_docs", 0) or 0)
    pending = int(totals.get("vector_pending_docs", 0) or 0)
    ready = int(totals.get("vector_ready_docs", 0) or 0)
    eligible_summary = int(totals.get("eligible_for_summary_docs", 0) or 0)
    summarized = int(totals.get("summarized_docs", 0) or 0)
    vector_pct = (ready / seeded * 100.0) if seeded > 0 else 100.0
    summary_pct = (summarized / eligible_summary * 100.0) if eligible_summary > 0 else 100.0
    return {
        "seeded_docs": seeded,
        "vector_pending_docs": pending,
        "vector_ready_docs": ready,
        "vector_pct": vector_pct,
        "eligible_for_summary_docs": eligible_summary,
        "summarized_docs": summarized,
        "summary_pct": summary_pct,
    }


def _interview_dispatch_metrics(db: Session, *, ecosystem_id: Optional[int] = None) -> Dict[str, int]:
    from modules.models import Task

    query = db.query(Task).filter(Task.task_type == "initial_behavioral_interview")
    if ecosystem_id is not None:
        query = query.filter(Task.ecosystem_id == ecosystem_id)
    rows = query.all()
    attempted_statuses = {"queued", "running", "completed", "success", "failed"}
    counts = {"scheduled": 0, "attempted": 0, "dispatched": 0, "total": len(rows)}
    for row in rows:
        status = str(row.status or "").lower()
        if status == "scheduled":
            counts["scheduled"] += 1
        if status in attempted_statuses:
            counts["attempted"] += 1
        if status in {"queued", "running", "completed", "success"}:
            counts["dispatched"] += 1
    return counts


def _should_advance_phase(
    current: str,
    metrics: Dict[str, Any],
    interview_metrics: Dict[str, int],
    config: Dict[str, Any],
    started_at: Optional[datetime],
) -> Optional[str]:
    now = _utcnow()
    elapsed_min = 0.0
    if started_at:
        elapsed_min = (now - started_at).total_seconds() / 60.0

    vector_pct = float(metrics.get("vector_pct") or 0)
    summary_pct = float(metrics.get("summary_pct") or 0)
    vector_min = float(config.get("vectorize_min_pct") or 85)
    summary_min = float(config.get("summarize_min_pct") or 50)
    vector_max = float(config.get("vectorize_phase_max_minutes") or 120)
    onboard_max = float(config.get("onboard_phase_max_minutes") or 180)
    summarize_max = float(config.get("summarize_phase_max_minutes") or 240)

    if current == "vectorize":
        if vector_pct >= vector_min:
            return "onboard"
        if elapsed_min >= vector_max and _can_timeout_advance_vectorization(metrics):
            return "onboard"
        return None
    if current == "onboard":
        total_interviews = int(interview_metrics.get("total", 0) or 0)
        attempted_interviews = int(interview_metrics.get("attempted", 0) or 0)
        scheduled_interviews = int(interview_metrics.get("scheduled", 0) or 0)
        interviews_started = int(interview_metrics.get("dispatched", 0) or 0) > 0 or attempted_interviews > 0
        all_interviews_attempted = (
            total_interviews > 0
            and scheduled_interviews == 0
            and attempted_interviews >= total_interviews
        )
        no_interviews_required = total_interviews == 0
        interviews_ok = no_interviews_required or interviews_started or all_interviews_attempted
        if vector_pct >= vector_min and interviews_ok:
            return "summarize"
        if (
            elapsed_min >= onboard_max
            and _can_timeout_advance_vectorization(metrics)
            and interviews_ok
        ):
            return "summarize"
        return None
    if current == "summarize":
        if summary_pct >= summary_min or elapsed_min >= summarize_max:
            return "active"
        return None
    return None


def advance_launch_convergence(db: Session) -> Dict[str, Any]:
    """Promote platform and per-ecosystem convergence phases from DB metrics."""
    results: Dict[str, Any] = {"platform": None, "ecosystems": []}
    config = get_convergence_config(db)

    platform_state = _get_platform_convergence_state(db)
    if platform_state:
        current = _phase_from_metadata(platform_state.status_metadata) or "vectorize"
        metrics = _audit_metrics(db)
        interviews = _interview_dispatch_metrics(db)
        started = _phase_started_at(platform_state, current)
        next_phase = _should_advance_phase(current, metrics, interviews, config, started)
        if next_phase == "active":
            logger.info(
                "[LAUNCH_CONVERGENCE] Platform phase %s -> active (vector_pct=%.1f summary_pct=%.1f)",
                current,
                metrics.get("vector_pct", 0),
                metrics.get("summary_pct", 0),
            )
            _complete_convergence_state(db, platform_state)
            results["platform"] = {"from": current, "to": "active", "completed": True}
        elif next_phase:
            logger.info("[LAUNCH_CONVERGENCE] Platform phase %s -> %s", current, next_phase)
            _set_convergence_phase(db, platform_state, next_phase)
            results["platform"] = {"from": current, "to": next_phase, "completed": False}
        else:
            results["platform"] = {"phase": current, "advanced": False, "metrics": metrics}

    from modules.models import LoadState

    eco_states = (
        db.query(LoadState)
        .filter(
            LoadState.scope == "ecosystem",
            LoadState.status.in_(ACTIVE_LOAD_STATE_STATUSES),
        )
        .order_by(LoadState.started_at.desc())
        .all()
    )
    seen_ecos: set[int] = set()
    for state in eco_states:
        if state.entity_id is None or state.entity_id in seen_ecos:
            continue
        phase = _phase_from_metadata(state.status_metadata)
        if not phase:
            continue
        seen_ecos.add(int(state.entity_id))
        eco_config = get_convergence_config(db, int(state.entity_id))
        metrics = _audit_metrics(db, ecosystem_id=int(state.entity_id))
        interviews = _interview_dispatch_metrics(db, ecosystem_id=int(state.entity_id))
        started = _phase_started_at(state, phase)
        next_phase = _should_advance_phase(phase, metrics, interviews, eco_config, started)
        eco_result: Dict[str, Any] = {"ecosystem_id": int(state.entity_id), "from": phase}
        if next_phase == "active":
            _complete_convergence_state(db, state)
            eco_result.update({"to": "active", "completed": True})
        elif next_phase:
            _set_convergence_phase(db, state, next_phase)
            eco_result.update({"to": next_phase, "completed": False})
        else:
            eco_result.update({"advanced": False, "metrics": metrics})
        results["ecosystems"].append(eco_result)

    return results


def get_launch_convergence_status(db: Session) -> Dict[str, Any]:
    platform_state = _get_platform_convergence_state(db)
    platform_phase = get_platform_convergence_phase(db)
    metrics = _audit_metrics(db)
    vectorization = diagnose_vectorization_blocker(db)
    status: Dict[str, Any] = {
        "platform_phase": platform_phase,
        "platform_active": platform_state is not None,
        "config": get_convergence_config(db),
        "metrics": metrics,
        "vectorization": vectorization,
    }
    if platform_state:
        status["platform_load_state_id"] = platform_state.id
        status["platform_metadata"] = dict(platform_state.status_metadata or {})
    return status


def get_active_embedding_slot_wait_seconds(
    db: Session,
    ecosystem_id: Optional[int] = None,
) -> Optional[float]:
    """Return extended embed wait when platform/eco is in vectorize phase."""
    config = get_convergence_config(db, ecosystem_id)
    platform_phase = get_platform_convergence_phase(db)
    eco_phase = get_ecosystem_convergence_phase(db, ecosystem_id) if ecosystem_id else None
    if platform_phase == "vectorize" or eco_phase == "vectorize":
        return float(config.get("embedding_slot_wait_seconds") or 120)
    return None


def get_reserved_embedding_slots(db: Session, ecosystem_id: Optional[int] = None) -> int:
    config = get_convergence_config(db, ecosystem_id)
    platform_phase = get_platform_convergence_phase(db)
    eco_phase = get_ecosystem_convergence_phase(db, ecosystem_id) if ecosystem_id else None
    if platform_phase == "vectorize" or eco_phase == "vectorize":
        return int(config.get("reserved_embedding_slots") or 0)
    return 0


def summarize_allowed_for_audit(db: Session) -> bool:
    """Whether post-seed audit may kick summary bootstrap."""
    decision = evaluate_launch_convergence(db, "summarize")
    if not decision.allowed:
        return False
    metrics = _audit_metrics(db)
    return int(metrics.get("vector_pending_docs", 0) or 0) == 0
