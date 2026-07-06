from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from croniter import croniter
from sqlalchemy.orm import Session

from modules.jobs.mcp_requirements import validate_required_mcp_surfaces
from modules.jobs.schedule_backlog import find_active_backlog_task
from modules.models import JobInstall, JobRelease, Task
from modules.tools.effective_tool_policy import get_effective_agent_ids_for_job_install
from modules.utils import safe_int

logger = logging.getLogger(__name__)

_DEFAULT_MAX_FANOUT_TASKS = 200
_LOCAL_CONCURRENCY_PROFILES = ("conservative", "balanced", "aggressive")


@dataclass(frozen=True)
class EffectiveScheduledTask:
    job_install_id: int
    job_slug: str
    schedule_key: str
    display_name: str
    description: str
    prompt: str
    enabled: bool
    cadence: Dict[str, Any]
    dedupe_window_minutes: int
    required_tools: List[str]
    outcome_contract: Dict[str, Any]
    blocker_policy: Dict[str, Any]
    # Optional per-schedule model tier (e.g. "background"/"economy") steering this
    # scheduled work to a cost tier. Resolved + policy-gated downstream in
    # graph_factory (resolve_tier_override); None => the agent's own model.
    model_tier: Optional[str] = None
    # Optional per-schedule operating mode (e.g. "investigate"/"audit") that scopes
    # this scheduled work's tool surface + injects a behavioral posture. Resolved +
    # mode_policy-gated downstream in graph_factory/prompt builder
    # (resolve_operating_mode); None => no mode (the agent's full surface).
    operating_mode: Optional[str] = None


def _normalize_schedule_key(v: Any) -> str:
    s = (str(v) if v is not None else "").strip()
    return s


def _configured_max_fanout_tasks() -> int:
    raw = os.getenv("JOB_SCHEDULE_RUNNER_MAX_FANOUT_TASKS", "").strip()
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            logger.warning("Invalid JOB_SCHEDULE_RUNNER_MAX_FANOUT_TASKS=%r; using profile default", raw)

    try:
        from modules.concurrency_config import get_concurrency_config

        config = get_concurrency_config()
        profile = str(config.profile_name or "").split("_", 1)[0]
        if profile in _LOCAL_CONCURRENCY_PROFILES:
            return max(1, int(config.scheduler_max_concurrent or 1))
    except Exception:
        logger.debug("Could not resolve concurrency config for job runner fan-out", exc_info=True)

    return _DEFAULT_MAX_FANOUT_TASKS


def _effective_max_fanout_tasks(requested: Optional[int]) -> int:
    profile_cap = _configured_max_fanout_tasks()
    try:
        requested_cap = int(requested) if requested is not None else profile_cap
    except (TypeError, ValueError):
        requested_cap = profile_cap
    if requested_cap <= 0:
        requested_cap = profile_cap
    if profile_cap < _DEFAULT_MAX_FANOUT_TASKS:
        return min(requested_cap, profile_cap)
    return requested_cap


def _merge_scheduled_tasks(
    *,
    base: List[Dict[str, Any]],
    override: Any,
) -> List[Dict[str, Any]]:
    """
    Merge template-level scheduled_tasks (base) with install overrides.

    Override format:
    - list of dicts, each with a stable 'key'
    - if key matches base, shallow-merge fields (override wins)
    - if key is new, append
    """
    out_by_key: Dict[str, Dict[str, Any]] = {}
    for item in base:
        if not isinstance(item, dict):
            continue
        k = _normalize_schedule_key(item.get("key"))
        if not k:
            continue
        out_by_key[k] = dict(item)

    if isinstance(override, list):
        for item in override:
            if not isinstance(item, dict):
                continue
            k = _normalize_schedule_key(item.get("key"))
            if not k:
                continue
            if k in out_by_key:
                out_by_key[k] = {**out_by_key[k], **item}
            else:
                out_by_key[k] = dict(item)

    # Deterministic order: keep base order, then new keys appended.
    ordered: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in base:
        if not isinstance(item, dict):
            continue
        k = _normalize_schedule_key(item.get("key"))
        if k and k in out_by_key and k not in seen:
            ordered.append(out_by_key[k])
            seen.add(k)
    for k in sorted(out_by_key.keys()):
        if k not in seen:
            ordered.append(out_by_key[k])
    return ordered


def _compute_due_window(
    now: datetime,
    *,
    cadence: Dict[str, Any],
    dedupe_window_minutes: int,
) -> Tuple[bool, Optional[str]]:
    """
    Determine if a schedule is due *at this runner tick*.

    Returns:
      (is_due, window_id)

    window_id is used for deterministic dedupe. It should change once per cadence window.
    """
    if not isinstance(cadence, dict):
        return False, None

    cron_expr = cadence.get("cron")
    if isinstance(cron_expr, str) and cron_expr.strip():
        expr = cron_expr.strip()
        # Cron expressions are minute hour day month day_of_week (5-field).
        # Treat due if the most recent scheduled time is within a safety window.
        # This allows the runner to execute at (say) 16:07 for a 16:00 schedule,
        # without needing to tick exactly on the minute.
        try:
            base = now.replace(second=0, microsecond=0)
            it = croniter(expr, base)
            last_scheduled = it.get_prev(datetime)
            # If the schedule fires at this exact minute, croniter(prev) may skip back one tick.
            # Use croniter(match) check by asking for next from last_scheduled and comparing.
            # We keep window_id based on the scheduled time, not runner time.
            safety_minutes = max(1, int(dedupe_window_minutes or 1))
            if base - last_scheduled <= timedelta(minutes=safety_minutes):
                window_id = f"cron:{expr}:{last_scheduled.replace(second=0, microsecond=0).isoformat()}"
                return True, window_id
            return False, None
        except Exception:
            return False, None

    interval_minutes = cadence.get("interval_minutes")
    if interval_minutes is not None:
        minutes = safe_int(interval_minutes, 0)
        if minutes <= 0:
            return False, None
        # Bucket by epoch minutes
        epoch_min = int(now.timestamp() // 60)
        bucket = epoch_min // minutes
        window_start_epoch_min = bucket * minutes
        window_start = datetime.fromtimestamp(window_start_epoch_min * 60, tz=timezone.utc)
        # Due if we're within the first runner tick of this bucket (minute-granularity).
        # We use a stable window_id per bucket; dedupe prevents duplicates if runner repeats.
        window_id = f"interval:{minutes}:{window_start.isoformat()}"
        # Always consider the bucket "due"; dedupe will avoid duplicates.
        return True, window_id

    return False, None


def _parse_iso_deadline(ts: Any) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp (accepting a trailing 'Z'); None if absent
    or unparseable. Naive timestamps are treated as UTC."""
    if not isinstance(ts, str) or not ts.strip():
        return None
    try:
        dt = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _schedule_retirement_reason(
    now: datetime, cadence: Dict[str, Any], run_count: Optional[int]
) -> Optional[str]:
    """Return a retirement reason if a *temporary* schedule has hit a bound,
    else None.

    Supports `until` / `expires_at` (absolute ISO deadlines) and `max_runs`
    (a cap on the number of task instances the schedule creates). `run_count`
    may be None when `max_runs` isn't configured — the caller skips the count
    in that case, so unbounded schedules pay nothing.
    """
    if not isinstance(cadence, dict):
        return None
    for field in ("until", "expires_at"):
        deadline = _parse_iso_deadline(cadence.get(field))
        if deadline is not None and now >= deadline:
            return f"{field}_passed"
    max_runs = cadence.get("max_runs")
    if max_runs is not None and run_count is not None:
        try:
            if run_count >= int(max_runs):
                return "max_runs_exceeded"
        except (TypeError, ValueError):
            return None
    return None


def _retire_schedule(
    db: Session, install: JobInstall, schedule_key: str, now: datetime, reason: str
) -> None:
    """Record per-schedule retirement in the install's config overrides.

    Manifests (and their `scheduled_tasks`) are immutable per release, so
    retirement state for a single schedule lives in the mutable
    `JobInstall.install_config_overrides` JSONB. Reassigned (not mutated in
    place) so SQLAlchemy flushes the change on the runner's commit.
    """
    overrides = dict(install.install_config_overrides or {})
    retired = dict(overrides.get("retired_schedules") or {})
    retired[schedule_key] = {"retired_at": now.isoformat(), "reason": reason}
    overrides["retired_schedules"] = retired
    install.install_config_overrides = overrides
    db.add(install)


def _build_agent_task_message(
    *,
    ecosystem_id: int,
    job_slug: str,
    schedule: EffectiveScheduledTask,
) -> str:
    # Keep it human-readable and job-centric; do not enumerate tools.
    header = f"Scheduled job work: {job_slug} — {schedule.display_name}".strip()
    lines = [header, ""]
    if schedule.description:
        lines.append(schedule.description.strip())
        lines.append("")
    if schedule.prompt:
        lines.append(schedule.prompt.strip())
        lines.append("")
    if schedule.required_tools:
        lines.append("Required tool preflight:")
        lines.append("- Before acting, confirm these tools are visible and usable in this run:")
        lines.append("  " + ", ".join(schedule.required_tools))
        lines.append("- If a required tool is missing or denied, stop after one structured blocker record.")
        lines.append("")
    if schedule.outcome_contract:
        durable = schedule.outcome_contract.get("durable_outcomes") or []
        if durable:
            lines.append("Acceptable durable outcomes:")
            lines.append("  " + ", ".join(str(item) for item in durable))
        if schedule.outcome_contract.get("public_artifact_expected") is not None:
            lines.append(
                "Public artifact expected: "
                + str(bool(schedule.outcome_contract.get("public_artifact_expected"))).lower()
            )
        lines.append("")
    lines.append(
        "Stay in your voice the whole way through. The structured fields "
        "below are platform telemetry; *how* you say things is what makes "
        "the output yours rather than generic LLM check-in prose."
    )
    lines.append(
        "When you finish, respond with `Voice` (1-3 sentences in character), "
        "`Outcome`, `Artifact or blocker`, and `Verification`. "
        "Do not count blocker journaling as a successful artifact."
    )
    return "\n".join([l for l in lines if l is not None])


def _effective_tasks_for_install(
    *,
    install: JobInstall,
    release: JobRelease,
) -> List[EffectiveScheduledTask]:
    manifest = release.manifest_json if isinstance(release.manifest_json, dict) else {}
    base = manifest.get("scheduled_tasks") if isinstance(manifest.get("scheduled_tasks"), list) else []
    overrides = install.install_config_overrides if isinstance(install.install_config_overrides, dict) else {}
    override_list = overrides.get("scheduled_tasks")
    default_contract = manifest.get("job_contract") if isinstance(manifest.get("job_contract"), dict) else {}
    default_required_tools = (
        default_contract.get("required_tools")
        if isinstance(default_contract.get("required_tools"), list)
        else []
    )
    default_outcome_contract = (
        default_contract.get("outcome_contract")
        if isinstance(default_contract.get("outcome_contract"), dict)
        else {}
    )
    default_blocker_policy = (
        default_contract.get("blocker_policy")
        if isinstance(default_contract.get("blocker_policy"), dict)
        else {}
    )
    default_model_tier = default_contract.get("model_tier")
    if not isinstance(default_model_tier, str) or not default_model_tier.strip():
        default_model_tier = None
    default_operating_mode = default_contract.get("operating_mode")
    if not isinstance(default_operating_mode, str) or not default_operating_mode.strip():
        default_operating_mode = None

    merged = _merge_scheduled_tasks(base=base, override=override_list)

    job_slug = ""
    try:
        tmpl = manifest.get("template") if isinstance(manifest.get("template"), dict) else {}
        job_slug = str(tmpl.get("slug") or "").strip()
    except Exception:
        job_slug = ""

    out: List[EffectiveScheduledTask] = []
    for item in merged:
        if not isinstance(item, dict):
            continue
        key = _normalize_schedule_key(item.get("key"))
        if not key:
            continue
        enabled = bool(item.get("enabled", True))
        cadence = item.get("cadence") if isinstance(item.get("cadence"), dict) else {}
        delivery = item.get("delivery") if isinstance(item.get("delivery"), dict) else {}
        dedupe_window_minutes = safe_int(delivery.get("dedupe_window_minutes"), 120)
        display_name = str(item.get("display_name") or key).strip()
        desc = str(item.get("description") or "").strip()
        prompt = str(item.get("prompt") or "").strip()
        required_tools = item.get("required_tools")
        if not isinstance(required_tools, list):
            required_tools = default_required_tools
        outcome_contract = item.get("outcome_contract")
        if not isinstance(outcome_contract, dict):
            outcome_contract = default_outcome_contract
        blocker_policy = item.get("blocker_policy")
        if not isinstance(blocker_policy, dict):
            blocker_policy = default_blocker_policy
        model_tier = item.get("model_tier")
        if not isinstance(model_tier, str) or not model_tier.strip():
            model_tier = default_model_tier
        operating_mode = item.get("operating_mode")
        if not isinstance(operating_mode, str) or not operating_mode.strip():
            operating_mode = default_operating_mode

        out.append(
            EffectiveScheduledTask(
                job_install_id=int(install.id),
                job_slug=job_slug,
                schedule_key=key,
                display_name=display_name,
                description=desc,
                prompt=prompt,
                enabled=enabled,
                cadence=cadence,
                dedupe_window_minutes=dedupe_window_minutes,
                required_tools=[str(t) for t in required_tools if str(t).strip()],
                outcome_contract=dict(outcome_contract),
                blocker_policy=dict(blocker_policy),
                model_tier=(
                    model_tier.strip().lower()
                    if isinstance(model_tier, str) and model_tier.strip()
                    else None
                ),
                operating_mode=(
                    operating_mode.strip().lower()
                    if isinstance(operating_mode, str) and operating_mode.strip()
                    else None
                ),
            )
        )
    return out


def run_job_schedule_runner(
    db: Session,
    *,
    ecosystem_id: int,
    now: Optional[datetime] = None,
    max_fanout_tasks: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Compute due job schedules for an ecosystem and fan out per-agent Task instances.

    Idempotency:
    - Uses deterministic Task.task_id derived from (ecosystem_id, job_install_id, schedule_key, window_id, agent_id)
    - Skips creating tasks if a task_id already exists.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    max_fanout_tasks = _effective_max_fanout_tasks(max_fanout_tasks)

    results: Dict[str, Any] = {
        "ecosystem_id": int(ecosystem_id),
        "now": now.isoformat(),
        "max_fanout_tasks": max_fanout_tasks,
        "installs_scanned": 0,
        "schedules_scanned": 0,
        "due_schedules": 0,
        "agents_targeted": 0,
        "tasks_created": 0,
        "tasks_skipped_existing": 0,
        "tasks_skipped_backlog": 0,
        "schedules_retired": 0,
        "skipped_missing_mcp": 0,
        "skipped_missing_required_tools": 0,
        "skipped_over_limit": 0,
        "errors": [],
    }

    installs: List[JobInstall] = (
        db.query(JobInstall)
        .filter(JobInstall.ecosystem_id == int(ecosystem_id))
        .filter(JobInstall.status == "installed")
        .all()
    )

    results["installs_scanned"] = len(installs)

    created = 0

    for install in installs:
        if created >= max_fanout_tasks:
            results["skipped_over_limit"] += 1
            continue

        release = db.query(JobRelease).filter(JobRelease.id == install.release_id).first()
        if not release:
            continue

        manifest = release.manifest_json if isinstance(release.manifest_json, dict) else {}
        missing_required_mcp = validate_required_mcp_surfaces(
            db,
            ecosystem_id=int(ecosystem_id),
            mcp_requirements=manifest.get("mcp_requirements", {}) if isinstance(manifest, dict) else {},
        )
        if missing_required_mcp:
            results["skipped_missing_mcp"] += 1
            logger.info(
                "Skipping scheduled job fan-out for install %s in ecosystem %s due to missing MCP surfaces: %s",
                install.id,
                ecosystem_id,
                missing_required_mcp,
            )
            continue

        effective = _effective_tasks_for_install(install=install, release=release)
        for sched in effective:
            results["schedules_scanned"] += 1
            if not sched.enabled:
                continue

            # Temporary / self-retiring schedules: honor until / expires_at /
            # max_runs bounds and retire the schedule once a bound is hit, so a
            # bounded job doesn't recur forever. Zero added cost for the common
            # (unbounded) case — the count query only runs when max_runs is set.
            cadence = sched.cadence if isinstance(sched.cadence, dict) else {}
            if any(cadence.get(k) is not None for k in ("until", "expires_at", "max_runs")):
                overrides = (
                    install.install_config_overrides
                    if isinstance(install.install_config_overrides, dict)
                    else {}
                )
                if sched.schedule_key in (overrides.get("retired_schedules") or {}):
                    continue
                run_count = None
                if cadence.get("max_runs") is not None:
                    run_count = (
                        db.query(Task)
                        .filter(
                            Task.task_id.startswith(
                                f"job_sched:{int(ecosystem_id)}:install:"
                                f"{sched.job_install_id}:{sched.schedule_key}:",
                                autoescape=True,
                            )
                        )
                        .count()
                    )
                retirement_reason = _schedule_retirement_reason(now, cadence, run_count)
                if retirement_reason:
                    _retire_schedule(db, install, sched.schedule_key, now, retirement_reason)
                    results["schedules_retired"] += 1
                    logger.info(
                        "job schedule retired: install=%s schedule=%s reason=%s (eco=%s)",
                        sched.job_install_id,
                        sched.schedule_key,
                        retirement_reason,
                        ecosystem_id,
                    )
                    continue

            due, window_id = _compute_due_window(
                now,
                cadence=sched.cadence,
                dedupe_window_minutes=sched.dedupe_window_minutes,
            )
            if not due or not window_id:
                continue

            results["due_schedules"] += 1

            # Eligible agents: direct assignments plus role/team inherited assignments.
            agent_ids = get_effective_agent_ids_for_job_install(
                db,
                job_install_id=int(install.id),
            )
            results["agents_targeted"] += len(agent_ids)

            for agent_id in agent_ids:
                if created >= max_fanout_tasks:
                    results["skipped_over_limit"] += 1
                    break

                deterministic_task_id = (
                    f"job_sched:{ecosystem_id}:"
                    f"install:{sched.job_install_id}:"
                    f"{sched.schedule_key}:"
                    f"{window_id}:"
                    f"agent:{agent_id}"
                )

                exists = db.query(Task).filter(Task.task_id == deterministic_task_id).first() is not None
                if exists:
                    results["tasks_skipped_existing"] += 1
                    continue

                if find_active_backlog_task(
                    db,
                    ecosystem_id=int(ecosystem_id),
                    job_install_id=int(sched.job_install_id),
                    schedule_key=sched.schedule_key,
                    agent_id=int(agent_id),
                ):
                    results["tasks_skipped_backlog"] += 1
                    continue

                msg = _build_agent_task_message(
                    ecosystem_id=int(ecosystem_id),
                    job_slug=sched.job_slug or f"job_install_{sched.job_install_id}",
                    schedule=sched,
                )

                # Get tool names from job manifest if available (for prompt building)
                tool_names = []
                try:
                    if manifest and isinstance(manifest, dict):
                        tool_policy = manifest.get("tool_policy", {})
                        always_include = tool_policy.get("always_include", [])
                        if isinstance(always_include, list):
                            tool_names = [str(t) for t in always_include if t]
                except Exception:
                    pass
                missing_required_tools = [
                    tool for tool in sched.required_tools if tool not in set(tool_names)
                ]
                if missing_required_tools:
                    results["skipped_missing_required_tools"] += 1
                    logger.warning(
                        "Skipping scheduled job %s/%s for agent %s due to undeclared required tool grants: %s",
                        sched.job_slug,
                        sched.schedule_key,
                        agent_id,
                        missing_required_tools,
                    )
                    continue

                # Build input_data
                # Note: Activity limits are checked at tool-execution time (MCP server),
                # not at job scheduling time. This allows jobs to be scheduled normally
                # while per-agent spam prevention happens when agents actually post.
                task_input_data = {
                    "agent_id": int(agent_id),
                    "target_agent_id": int(agent_id),
                    "conversation_type": "agent-task",
                    # Use journal mode for recurring scheduled work.
                    # The scheduler will determine journal_type based on schedule_key
                    # to isolate different scheduled tasks.
                    "conversation_mode": "journal",
                    "job_install_id": int(sched.job_install_id),
                    "job_slug": sched.job_slug,
                    "schedule_key": sched.schedule_key,
                    "schedule_display_name": sched.display_name or sched.schedule_key,
                    "schedule_window_id": window_id,
                    "scheduled_job_work": True,
                    # Optional per-schedule model tier (e.g. "background") so this
                    # job's agent work runs at a chosen cost tier. Flows through to
                    # conversation_metadata and is resolved + policy-gated in
                    # graph_factory (resolve_tier_override). Absent => agent's model.
                    "model_tier": sched.model_tier,
                    # Optional per-schedule operating mode (e.g. "investigate") so
                    # this job's agent work runs scoped to a mode's tool subset +
                    # posture. Rides the same generic input_data -> conversation_metadata
                    # passthrough as model_tier; resolved + mode_policy-gated in
                    # graph_factory/prompt builder (resolve_operating_mode). Absent
                    # => no mode (the agent's full tool surface).
                    "operating_mode": sched.operating_mode,
                    # Raw task prompt for structured prompt building
                    # The scheduler will wrap this with execution rules
                    "message": sched.prompt.strip() if sched.prompt else None,
                    # Tool names for structured prompt building
                    "tool_names": tool_names,
                    "required_tools": sched.required_tools,
                    "outcome_contract": sched.outcome_contract,
                    "blocker_policy": sched.blocker_policy,
                }

                t = Task(
                    task_id=deterministic_task_id,
                    ecosystem_id=int(ecosystem_id),
                    created_by="system",
                    provider="system",
                    action_type="agent_conversation",
                    description=msg,
                    input_data=task_input_data,
                    scheduled_for=now,
                    status="scheduled",  # Must be 'scheduled' for task checker to pick up
                    requires_approval=False,
                    priority="normal",
                    task_type="job_scheduled_work",
                    task_category="workflow",
                    target_agent_id=int(agent_id),
                    function_name="execute_agent_task",
                    function_params={
                        "target_agent_id": int(agent_id),
                        "task_type": "job_scheduled_work",
                    },
                    max_retries=1,
                    retry_delay=120,
                    execution_timeout=900,
                )
                db.add(t)
                created += 1
                results["tasks_created"] += 1

    try:
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error("Job schedule runner commit failed: %s", e, exc_info=True)
        results["errors"].append(str(e))

    return results


