# modules/api/public/utils.py
"""Shared helpers for the public API (no FastAPI routes)."""

import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from croniter import croniter
from fastapi import Request
from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    AgentJobAssignment,
    Content,
    Ecosystem,
    JobInstall,
    JobRelease,
    JobTemplate,
    PublicInteraction,
    User,
)

GENERIC_PUBLIC_ERROR = "Request failed. Please try again."
logger = logging.getLogger(__name__)


def _build_safe_public_error(message: str, error_id: str) -> str:
    return f"{message} (ref: {error_id})"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _with_group_meta(
    payload: Dict[str, Any],
    *,
    available: bool = True,
    error: Optional[str] = None,
    source: Optional[str] = None,
    scope: Optional[str] = None,
) -> Dict[str, Any]:
    """Attach normalized metadata for a structured metric group."""
    enriched = dict(payload)
    enriched["available"] = available
    enriched["error"] = error
    if source is not None:
        enriched["source"] = source
    if scope is not None:
        enriched["scope"] = scope
    return enriched


def _allow_admin_setup_guest_access(agent: Optional[Agent], viewer: Optional[User]) -> bool:
    """
    Allow unauthenticated access to the admin agent during local development.

    This is intended for local setup/testing flows where the Admin Agent guides
    onboarding without requiring authentication.
    """
    if viewer is not None or not agent:
        return False
    if getattr(agent, "slug", "") != "admin":
        return False
    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    return env in ("development", "dev", "local")


# ---------------------------------------------------------------------------
# Jobs + scheduled task display helpers (public-safe)
# ---------------------------------------------------------------------------

def _merge_scheduled_tasks_for_display(
    base: Any,
    override: Any,
) -> List[Dict[str, Any]]:
    """
    Merge template scheduled_tasks with install overrides (best-effort).

    Format:
    - both are lists of dicts
    - match by stable 'key'
    - shallow merge (override wins)
    - deterministic output order (base order, then new keys)
    """
    base_list = base if isinstance(base, list) else []
    override_list = override if isinstance(override, list) else []

    by_key: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []

    for item in base_list:
        if not isinstance(item, dict):
            continue
        k = str(item.get("key") or "").strip()
        if not k:
            continue
        by_key[k] = dict(item)
        order.append(k)

    for item in override_list:
        if not isinstance(item, dict):
            continue
        k = str(item.get("key") or "").strip()
        if not k:
            continue
        if k in by_key:
            by_key[k] = {**by_key[k], **dict(item)}
        else:
            by_key[k] = dict(item)
            order.append(k)

    # Stable unique order
    seen: set[str] = set()
    out: List[Dict[str, Any]] = []
    for k in order:
        if k in seen:
            continue
        seen.add(k)
        v = by_key.get(k)
        if isinstance(v, dict):
            out.append(v)
    return out


def _compute_next_run_at_iso(cadence: Any) -> Optional[str]:
    """
    Compute a best-effort next run time (UTC ISO) for display purposes.
    """
    if not isinstance(cadence, dict):
        return None
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)

    cron_expr = cadence.get("cron")
    if isinstance(cron_expr, str) and cron_expr.strip():
        try:
            it = croniter(cron_expr.strip(), now)
            nxt = it.get_next(datetime)
            if isinstance(nxt, datetime):
                # croniter may return naive; normalize to UTC
                if nxt.tzinfo is None:
                    nxt = nxt.replace(tzinfo=timezone.utc)
                return nxt.isoformat()
        except Exception:
            return None

    interval_minutes = cadence.get("interval_minutes")
    try:
        if interval_minutes is not None:
            minutes = int(interval_minutes)
            if minutes > 0:
                return (now + timedelta(minutes=minutes)).isoformat()
    except Exception:
        return None

    return None


def _public_safe_scheduled_task_summary(item: Any) -> Optional[Dict[str, Any]]:
    """
    Strip prompt and return only high-level schedule metadata.
    """
    if not isinstance(item, dict):
        return None
    key = str(item.get("key") or "").strip()
    if not key:
        return None
    cadence = item.get("cadence") if isinstance(item.get("cadence"), dict) else {}
    enabled = bool(item.get("enabled", True))

    return {
        "key": key,
        "display_name": str(item.get("display_name") or key).strip(),
        "description": str(item.get("description") or "").strip(),
        "enabled": enabled,
        "cadence": cadence,
        "next_run_at": _compute_next_run_at_iso(cadence) if enabled else None,
    }


def _load_public_jobs_for_agents(
    db: Session,
    *,
    agent_ids: List[int],
    viewer: Optional[User],
) -> Dict[int, Dict[str, Any]]:
    """
    Return mapping:
      agent_id -> {
        job_stack: [...],
        scheduled_tasks_enabled_count: int,
        next_scheduled_run_at: Optional[str],
        jobs: [...],  # full job objects (public-safe)
      }
    """
    if not agent_ids:
        return {}

    # Query assignments in one pass (avoid N+1).
    q = (
        db.query(
            AgentJobAssignment.agent_id,
            AgentJobAssignment.stack_order,
            AgentJobAssignment.job_install_id,
            JobInstall.install_config_overrides,
            JobRelease.manifest_json,
            JobRelease.version.label("job_version"),
            JobTemplate.slug.label("job_slug"),
            JobTemplate.display_name.label("job_display_name"),
            JobTemplate.description.label("job_description"),
            JobTemplate.category.label("job_category"),
            JobTemplate.visibility.label("job_visibility"),
        )
        .join(JobInstall, JobInstall.id == AgentJobAssignment.job_install_id)
        .join(JobRelease, JobRelease.id == JobInstall.release_id)
        .join(JobTemplate, JobTemplate.id == JobRelease.template_id)
        .filter(AgentJobAssignment.agent_id.in_(agent_ids))
        .order_by(
            AgentJobAssignment.agent_id.asc(),
            AgentJobAssignment.stack_order.asc(),
            AgentJobAssignment.id.asc(),
        )
    )

    rows = q.all()

    out: Dict[int, Dict[str, Any]] = {int(aid): {"job_stack": [], "jobs": [], "scheduled_tasks_enabled_count": 0, "next_scheduled_run_at": None} for aid in agent_ids}

    allow_superuser_only = bool(viewer and getattr(viewer, "is_superuser", False))

    for r in rows:
        agent_id = int(r.agent_id)
        if agent_id not in out:
            out[agent_id] = {"job_stack": [], "jobs": [], "scheduled_tasks_enabled_count": 0, "next_scheduled_run_at": None}

        job_visibility = str(r.job_visibility or "").strip()
        if job_visibility == "superuser_only" and not allow_superuser_only:
            continue

        manifest = r.manifest_json if isinstance(r.manifest_json, dict) else {}
        tmpl = manifest.get("template") if isinstance(manifest.get("template"), dict) else {}
        base_schedules = manifest.get("scheduled_tasks") if isinstance(manifest.get("scheduled_tasks"), list) else []
        overrides = r.install_config_overrides if isinstance(r.install_config_overrides, dict) else {}
        override_sched = overrides.get("scheduled_tasks")

        merged_sched = _merge_scheduled_tasks_for_display(base_schedules, override_sched)
        sched_summaries = [x for x in (_public_safe_scheduled_task_summary(s) for s in merged_sched) if x]

        enabled_summaries = [s for s in sched_summaries if bool(s.get("enabled"))]
        enabled_count = len(enabled_summaries)
        next_run_candidates = [s.get("next_run_at") for s in enabled_summaries if isinstance(s.get("next_run_at"), str)]
        next_run_at = min(next_run_candidates) if next_run_candidates else None

        out[agent_id]["scheduled_tasks_enabled_count"] = int(out[agent_id]["scheduled_tasks_enabled_count"] or 0) + enabled_count
        prev_next = out[agent_id].get("next_scheduled_run_at")
        if isinstance(next_run_at, str):
            if not isinstance(prev_next, str) or next_run_at < prev_next:
                out[agent_id]["next_scheduled_run_at"] = next_run_at

        # Minimal job stack entry (for cards / list pages)
        out[agent_id]["job_stack"].append(
            {
                "job_install_id": int(r.job_install_id),
                "stack_order": int(r.stack_order or 0),
                "job_slug": str(r.job_slug),
                "job_display_name": str(r.job_display_name),
                "job_version": str(r.job_version) if r.job_version is not None else None,
                "scheduled_tasks_enabled_count": enabled_count,
                "next_scheduled_run_at": next_run_at,
            }
        )

        # Full job detail (public-safe)
        out[agent_id]["jobs"].append(
            {
                "job_install_id": int(r.job_install_id),
                "job_slug": str(r.job_slug),
                "display_name": str(r.job_display_name),
                "description": str(r.job_description or ""),
                "category": str(r.job_category or ""),
                "version": str(r.job_version) if r.job_version is not None else None,
                "scheduled_tasks": sched_summaries,
                # Public-safe: show a compact view of what tools are enabled without listing exact tools.
                "tool_surface": {
                    "fallback_to_all": bool(((tmpl.get("tool_policy") or {}) if isinstance(tmpl, dict) else {}).get("fallback_to_all", False)),
                },
            }
        )

    return out

def _resolve_public_content_visible_levels(
    ecosystem: Ecosystem,
    viewer: Optional[User],
) -> List[str]:
    visible_levels = ["public"]
    inherited_public_levels = ["public"]
    if viewer is not None:
        inherited_public_levels.append("authenticated")
    ecosystem_access = str(getattr(ecosystem, "access_level", "") or "").strip().lower()
    if ecosystem_access in inherited_public_levels:
        visible_levels.append("inherit")
    if viewer is not None and ecosystem_access == "authenticated":
        visible_levels.append("authenticated")
    return visible_levels


def _is_content_visible_on_public_surface(
    content: Content,
    ecosystem: Ecosystem,
    viewer: Optional[User],
) -> bool:
    if bool(getattr(content, "is_private", False)):
        return False

    category = getattr(content, "category_rel", None)
    if category is not None and not bool(getattr(category, "is_public", False)):
        return False

    access_level = str(getattr(content, "access_level", "") or "inherit").strip().lower()
    return access_level in _resolve_public_content_visible_levels(ecosystem, viewer)

from modules.api.client_ip import get_client_ip


def log_public_interaction(
    db: Session,
    resource_type: str,
    resource_id: int,
    interaction_type: str,
    user: Optional[User] = None,
    ip_address: str = None
):
    """Log a public interaction for analytics."""
    interaction = PublicInteraction(
        resource_type=resource_type,
        resource_id=resource_id,
        interaction_type=interaction_type,
        user_id=user.id if user else None,
        identifier=ip_address or (str(user.id) if user else None),
        interaction_metadata={}
    )
    db.add(interaction)
    db.commit()


def public_transcript_share_payload(
    conversation: Any,
    *,
    allow_slug_for_public_room: bool = False,
) -> Dict[str, Any]:
    """
    Public-safe transcript link fields for discover and room catalog payloads.

    Once a conversation has a hashed share link, we can't surface the raw
    token (it lives only in the URL we issued at creation), so the transcript
    link in the directory is slug-based. Public social rooms also expose
    their URL-safe conversation slug as a read-only public transcript view.
    """
    has_share_link = bool(getattr(conversation, "share_link_token_hash", None))
    if getattr(conversation, "access_level", None) == "private":
        return {}

    if has_share_link:
        exp = getattr(conversation, "share_link_expires_at", None)
        if exp is not None:
            now = datetime.now(timezone.utc)
            exp_at = exp if getattr(exp, "tzinfo", None) is not None else exp.replace(tzinfo=timezone.utc)
            if now > exp_at:
                return {}
        # Without the raw token, the directory falls back to the conversation slug.
        share_identifier = getattr(conversation, "slug", None) or str(getattr(conversation, "id", ""))
        if not share_identifier:
            return {}
    elif allow_slug_for_public_room and getattr(conversation, "is_social_room", False):
        share_identifier = getattr(conversation, "slug", None)
        if not share_identifier:
            return {}
    else:
        return {}

    return {
        "transcript_share_url": f"/share/conversation/{share_identifier}",
        "transcript_access_level": getattr(conversation, "access_level", None),
    }



