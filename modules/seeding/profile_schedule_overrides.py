"""Apply seed-contract scheduling posture after jobs/platform tasks are seeded.

Profiles declare a ``scheduling`` block in ``seed_contracts.yaml``:

- ``job_schedule_runner_interval``: per-ecosystem job schedule runner cadence
- ``platform_task_overrides``: merged onto ecosystem ``task_schedule_overrides``
- ``job_scheduled_task_overrides``: shallow-merged into JobInstall overrides
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Set

from sqlalchemy.orm import Session

from modules.models import Ecosystem, JobInstall, JobRelease, JobTemplate
from modules.seeding.seed_contracts import SeedContract, get_active_seed_contract

logger = logging.getLogger(__name__)

_DEFAULT_RUNNER_INTERVAL = "interval:10m"

# ---------------------------------------------------------------------------
# Cadence multiplier — the single "tempo" knob for the configurable seed.
#
# `scheduling.cadence_multiplier` (float, default 1.0) scales the FREQUENCY of
# seeded scheduled work without enumerating every (job, task) cron by hand:
#   >1.0 = run LESS often (e.g. 4.0 on a laptop → quarter the autonomous load)
#   <1.0 = run MORE often (e.g. 0.5 on a demo box → twice as lively)
#
# It only touches frequency-BEARING cadences — cron `*/N` steps and
# `interval:Nunit` forms — and leaves ABSOLUTE schedules untouched: scaling a
# "daily at 07:00" report (`0 7 * * *`) into "every 28 hours" is nonsense, so a
# fixed clock cron passes through. This keeps the knob predictable for OSS
# operators: it dials the ambient/cyclic tempo, not when the fixed reports fire.
# ---------------------------------------------------------------------------
_DEFAULT_CADENCE_MULTIPLIER = 1.0
_DEFAULT_RUNNER_MAX_FANOUT_TASKS = 200

# Per-field ceiling for cron step values, so a large multiplier can't emit a
# step that exceeds the field's range (e.g. `*/90` minutes). Index = cron field
# position (minute, hour, day-of-month, month, day-of-week).
_CRON_STEP_FIELD_CEILING = {0: 59, 1: 23, 2: 31, 3: 12, 4: 6}
_CRON_STEP_RE = re.compile(r"^\*/(\d+)$")
_INTERVAL_RE = re.compile(r"^interval:(\d+)([smhd])$")


def resolve_cadence_multiplier(contract: Optional[SeedContract] = None) -> float:
    """Resolve the active `scheduling.cadence_multiplier` (default 1.0)."""
    active = contract or get_active_seed_contract()
    raw = _scheduling_block(active).get("cadence_multiplier")
    try:
        mult = float(raw)
    except (TypeError, ValueError):
        return _DEFAULT_CADENCE_MULTIPLIER
    # Guard against zero/negative (would invert or stall scheduling).
    return mult if mult > 0 else _DEFAULT_CADENCE_MULTIPLIER


def resolve_keep_runtime_autonomy(contract: Optional[SeedContract] = None) -> bool:
    """Resolve `scheduling.keep_runtime_autonomy` (default False).

    A reduced-autonomy reset (SKIP_SCHEDULED_TASKS) normally writes a persistent
    operator activity pause so the stack boots quiet — cleared only by
    `lf autonomy resume`. An explicitly AUTONOMOUS local profile (e.g.
    `local_active`) sets this True so it SKIPS that pause and chugs along on its
    own once launch convergence reaches `active` — no manual resume needed.
    Static / bare profiles (oss_minimal, plain local_ollama) leave it False and
    stay operator-gated until resumed.
    """
    active = contract or get_active_seed_contract()
    return bool(_scheduling_block(active).get("keep_runtime_autonomy", False))


def resolve_job_schedule_runner_max_fanout(contract: Optional[SeedContract] = None) -> int:
    """Resolve `scheduling.job_schedule_runner_max_fanout_tasks`.

    This cap is persisted into each seeded job-schedule-runner task. Runtime
    still applies environment/concurrency clamps, but the seed contract should
    express the intended local burst size so a reset starts from sane data.
    """
    active = contract or get_active_seed_contract()
    raw = _scheduling_block(active).get("job_schedule_runner_max_fanout_tasks")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return _DEFAULT_RUNNER_MAX_FANOUT_TASKS
    return value if value > 0 else _DEFAULT_RUNNER_MAX_FANOUT_TASKS


def _scale_cron_expression(expr: str, mult: float) -> str:
    """Scale `*/N` step fields of a 5-field cron; leave fixed fields untouched."""
    parts = expr.split()
    if len(parts) != 5:
        return expr
    changed = False
    out: List[str] = []
    for idx, field in enumerate(parts):
        m = _CRON_STEP_RE.match(field)
        if not m:
            out.append(field)
            continue
        scaled = max(1, round(int(m.group(1)) * mult))
        ceiling = _CRON_STEP_FIELD_CEILING.get(idx)
        if ceiling and scaled > ceiling:
            scaled = ceiling
        out.append(f"*/{scaled}")
        changed = True
    return " ".join(out) if changed else expr


def scale_cadence_expression(expr: Any, mult: float) -> Any:
    """Scale a single cadence string (`interval:Nunit` or cron). No-op otherwise.

    Frequency-bearing forms scale; absolute clock crons (`0 7 * * *`) pass
    through unchanged. Non-strings and unparseable values are returned as-is.
    """
    if mult == 1.0 or not isinstance(expr, str):
        return expr
    s = expr.strip()
    if not s:
        return expr
    iv = _INTERVAL_RE.match(s)
    if iv:
        return f"interval:{max(1, round(int(iv.group(1)) * mult))}{iv.group(2)}"
    return _scale_cron_expression(s, mult)


def scale_cadence_value(value: Any, mult: float) -> Any:
    """Scale a cadence carrier — a bare string or a `{cron|interval|schedule_override}` dict."""
    if mult == 1.0:
        return value
    if isinstance(value, str):
        return scale_cadence_expression(value, mult)
    if isinstance(value, dict):
        out = dict(value)
        for k in ("cron", "interval", "schedule_override"):
            if isinstance(out.get(k), str):
                out[k] = scale_cadence_expression(out[k], mult)
        return out
    return value


def _scheduling_block(contract: SeedContract) -> Dict[str, Any]:
    block = contract.raw.get("scheduling")
    return block if isinstance(block, dict) else {}


def resolve_job_schedule_runner_interval(contract: Optional[SeedContract] = None) -> str:
    active = contract or get_active_seed_contract()
    interval = str(_scheduling_block(active).get("job_schedule_runner_interval") or "").strip()
    interval = interval or _DEFAULT_RUNNER_INTERVAL
    # The runner cadence is itself frequency-bearing — scale it with the tempo.
    return scale_cadence_expression(interval, resolve_cadence_multiplier(active))


def merge_profile_platform_task_overrides(
    ecosystem_slug: str,
    yaml_overrides: Optional[Dict[str, Any]],
    contract: Optional[SeedContract] = None,
) -> Optional[Dict[str, Any]]:
    active = contract or get_active_seed_contract()
    profile_overrides = _scheduling_block(active).get("platform_task_overrides")
    if not isinstance(profile_overrides, dict) or not profile_overrides:
        return yaml_overrides
    if ecosystem_slug not in set(active.ecosystem_slugs):
        return yaml_overrides

    merged = dict(yaml_overrides or {})
    for task_name, override in profile_overrides.items():
        if not isinstance(override, dict):
            continue
        base = dict(merged.get(task_name) or {})
        base.update(override)
        merged[task_name] = base
    return merged if merged else None


def _merge_schedule_item(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for key, value in patch.items():
        if key in {"cadence", "delivery"} and isinstance(value, dict):
            nested = out.get(key)
            out[key] = {**(nested if isinstance(nested, dict) else {}), **value}
        else:
            out[key] = value
    return out


def apply_profile_job_schedule_overrides(
    db: Session,
    contract: Optional[SeedContract] = None,
) -> Dict[str, Any]:
    """Patch JobInstall scheduled-task cadences from the active seed contract.

    Two layers, applied per install:
      1. `cadence_multiplier` (tempo): scales every job task's BASE manifest
         cadence — frequency-bearing forms only (cron `*/N`, `interval:Nunit`);
         absolute clock crons pass through.
      2. `job_scheduled_task_overrides` (precision): explicit per-(job, task)
         cadences, applied ON TOP, UNSCALED — operator intent always wins.
    """
    active = contract or get_active_seed_contract()
    block = _scheduling_block(active)
    job_overrides = block.get("job_scheduled_task_overrides")
    job_overrides = job_overrides if isinstance(job_overrides, dict) else {}
    multiplier = resolve_cadence_multiplier(active)

    if not job_overrides and multiplier == 1.0:
        return {"applied": 0, "skipped": True, "reason": "no_overrides_and_unit_multiplier"}

    eco_slugs: Set[str] = set(active.ecosystem_slugs)
    if not eco_slugs:
        return {"applied": 0, "skipped": True, "reason": "no_ecosystems"}

    ecosystem_ids = [
        row[0]
        for row in db.query(Ecosystem.id)
        .filter(Ecosystem.slug.in_(sorted(eco_slugs)))
        .all()
    ]
    if not ecosystem_ids:
        return {"applied": 0, "skipped": True, "reason": "ecosystems_not_seeded"}

    # All in-scope installs at once, with their job slug + release manifest so we
    # can scale BASE cadences (manifest) — not just the explicitly-overridden ones.
    rows = (
        db.query(JobInstall, JobTemplate.slug, JobRelease.manifest_json)
        .join(JobRelease, JobInstall.release_id == JobRelease.id)
        .join(JobTemplate, JobRelease.template_id == JobTemplate.id)
        .filter(JobInstall.ecosystem_id.in_(ecosystem_ids))
        .all()
    )

    applied = 0
    scaled_tasks = 0
    errors: List[Dict[str, str]] = []

    for install, job_slug, manifest in rows:
        try:
            overrides = dict(install.install_config_overrides or {})
            by_key: Dict[str, Dict[str, Any]] = {}
            existing_list = overrides.get("scheduled_tasks")
            if isinstance(existing_list, list):
                for item in existing_list:
                    if isinstance(item, dict) and item.get("key"):
                        by_key[str(item["key"])] = dict(item)

            dirty = False

            # Layer 1: tempo-scale the base manifest cadences.
            if multiplier != 1.0 and isinstance(manifest, dict):
                for mt in manifest.get("scheduled_tasks") or []:
                    if not isinstance(mt, dict) or not mt.get("key"):
                        continue
                    base_cadence = mt.get("cadence")
                    scaled = scale_cadence_value(base_cadence, multiplier)
                    if scaled != base_cadence:
                        key = str(mt["key"])
                        by_key[key] = _merge_schedule_item(
                            by_key.get(key, {"key": key}), {"cadence": scaled}
                        )
                        scaled_tasks += 1
                        dirty = True

            # Layer 2: explicit per-task overrides win, unscaled.
            for item in job_overrides.get(str(job_slug)) or []:
                if not isinstance(item, dict) or not item.get("key"):
                    continue
                key = str(item["key"])
                by_key[key] = _merge_schedule_item(by_key.get(key, {"key": key}), item)
                dirty = True

            if dirty:
                overrides["scheduled_tasks"] = list(by_key.values())
                install.install_config_overrides = overrides
                applied += 1
        except Exception as exc:
            logger.error(
                "Failed profile schedule override for install %s job %s: %s",
                install.id, job_slug, exc, exc_info=True,
            )
            errors.append({"job_slug": str(job_slug), "install_id": str(install.id), "error": str(exc)})

    if applied:
        db.commit()

    return {"applied": applied, "scaled_tasks": scaled_tasks, "multiplier": multiplier, "errors": errors}
