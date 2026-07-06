from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Header, status
from pydantic import BaseModel, Field, ConfigDict
import sqlalchemy as sa
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user, get_current_superuser
from modules.api.dependencies import build_rest_caller_context
from modules.database import get_db
from modules.api.access import require_ecosystem_membership_or_superuser, require_ecosystem_admin_or_superuser
from modules.models import (
    Agent,
    Ecosystem,
    JobTemplate,
    JobRelease,
    JobInstall,
    AgentJobAssignment,
    User,
    UserEcosystemMembership,
    MCPServerInstance,
    MCPServerDefinition,
    Summary,
)
from modules.timeline.emitters import emit_scoped_timeline_event_sync
from modules.constants import ADMIN_ECOSYSTEM_ID
from slugify import slugify
from datetime import datetime, timezone, timedelta
from croniter import croniter

logger = logging.getLogger(__name__)
router = APIRouter(tags=["jobs"])


def _emit_job_subscription_event(
    db: Session,
    *,
    event_type: str,
    ecosystem_id: int,
    title: str,
    summary: Optional[str],
    source_type: str,
    source_id: int,
    target_scope_type: str,
    target_scope_id: int,
    acting_user_id: Optional[int] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
) -> None:
    emit_scoped_timeline_event_sync(
        db,
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=None,
        title=title,
        summary=summary,
        source_type=source_type,
        source_id=source_id,
        target_scope_type=target_scope_type,
        target_scope_id=target_scope_id,
        metadata={
            "actor_user_id": acting_user_id,
            **(extra_metadata or {}),
        },
    )


# ---------------------------------------------------------------------------
# Job Summarization Auto-Trigger
# ---------------------------------------------------------------------------

def _trigger_job_summarization_background(
    template_id: int,
    ecosystem_id: int,
    user_id: int,
    force_refresh: bool = False,
):
    """
    Background task to trigger job template summarization.

    Called after job create/update to generate layperson-friendly summaries.
    Uses Celery task for actual execution.
    """
    from modules.database import SessionLocal
    from modules.models import Task, Agent
    from modules.tasks.scheduled_tasks import execute_scheduled_task
    import uuid

    db = SessionLocal()
    try:
        # Check if summary already exists (skip if not forcing refresh)
        if not force_refresh:
            existing = db.query(Summary).filter(
                Summary.subject_type == "job_template",
                Summary.subject_id == template_id,
                Summary.status.notin_(["draft", "archived"]),
            ).first()
            if existing:
                logger.debug(
                    "Publishable summary already exists for job_template %s, skipping auto-summarization",
                    template_id,
                )
                return

        # Summarizer: admin-ecosystem system agent, falling back to the admin
        # ecosystem's primary agent on solo installs (same contract as
        # SummaryTriggerService).
        from modules.services.entity_management.agent_service import AgentService

        summarizer = AgentService(db, ecosystem_id=ADMIN_ECOSYSTEM_ID).resolve_role_agent(
            "summarizer", require_enabled=True
        )

        if not summarizer:
            logger.warning("Summarizer agent not found, skipping job auto-summarization")
            return

        # Get job template for context
        template = db.query(JobTemplate).filter(JobTemplate.id == template_id).first()
        if not template:
            logger.warning(f"Job template {template_id} not found for summarization")
            return

        # Build summarization prompt
        content_blob = template.to_summary_text()

        from modules.api.summaries_trigger import JOB_TEMPLATE_SUMMARY_PROMPT
        task_message = JOB_TEMPLATE_SUMMARY_PROMPT.format(
            subject_id=template_id,
            content=content_blob
        )

        # Create task for summarizer using centralized TaskService
        from modules.services.task_service import create_summarization_task

        result = create_summarization_task(
            db=db,
            subject_type="job_template",
            subject_id=template_id,
            agent_id=summarizer.id,
            ecosystem_id=ecosystem_id,
            message=task_message,
            cooldown_minutes=30,
            created_by_user_id=user_id,
            provider="internal",
            action_type="content_summarization",
        )
        if not result.created:
            logger.info(f"Skipped auto-summarization for job_template {template_id}: {result.skip_reason}")
            return
        task = result.task

        # Queue for execution
        execute_scheduled_task.apply_async(
            args=[task.task_id, ecosystem_id],
            queue='default'
        )

        logger.info(f"Queued auto-summarization task {task.task_id} for job_template {template_id}")

    except Exception as e:
        logger.error(f"Failed to trigger job auto-summarization for {template_id}: {e}", exc_info=True)
    finally:
        db.close()


def _merge_scheduled_tasks_for_display(base: Any, override: Any) -> List[Dict[str, Any]]:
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

    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for k in order:
        if k in seen:
            continue
        seen.add(k)
        v = by_key.get(k)
        if isinstance(v, dict):
            out.append(v)
    return out


def _compute_next_run_at_iso(cadence: Any) -> Optional[str]:
    if not isinstance(cadence, dict):
        return None
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    cron_expr = cadence.get("cron")
    if isinstance(cron_expr, str) and cron_expr.strip():
        try:
            it = croniter(cron_expr.strip(), now)
            nxt = it.get_next(datetime)
            if isinstance(nxt, datetime):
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


def get_request_ecosystem_id(x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")) -> int:
    return x_ecosystem_id


def require_ecosystem_membership(db: Session, user: User, ecosystem_id: int) -> UserEcosystemMembership:
    membership = require_ecosystem_membership_or_superuser(
        db,
        user,
        ecosystem_id,
        detail="Not a member of this ecosystem",
    )
    if user.is_superuser:
        # Some call sites expect a membership-like object (role) even for superusers.
        return UserEcosystemMembership(user_id=user.id, ecosystem_id=ecosystem_id, role="admin")
    return membership


def require_ecosystem_admin(db: Session, user: User, ecosystem_id: int) -> UserEcosystemMembership:
    _ = require_ecosystem_admin_or_superuser(
        db,
        user,
        ecosystem_id,
        detail="Ecosystem admin required",
    )
    if user.is_superuser:
        return UserEcosystemMembership(user_id=user.id, ecosystem_id=ecosystem_id, role="admin")
    return require_ecosystem_membership(db, user, ecosystem_id)


def _require_slug_matches_header(
    db: Session,
    user: User,
    ecosystem_slug: str,
    ecosystem_id_from_header: int,
) -> Ecosystem:
    ecosystem = db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    if not user.is_superuser and ecosystem.id != ecosystem_id_from_header:
        raise HTTPException(status_code=403, detail="Ecosystem mismatch")

    # Membership required for non-superusers
    require_ecosystem_membership(db, user, ecosystem.id)
    return ecosystem


class JobReleaseRead(BaseModel):
    id: int
    version: str
    model_config = ConfigDict(from_attributes=True)


class JobTemplateRead(BaseModel):
    id: int
    owner_ecosystem_id: Optional[int] = None
    slug: str
    display_name: str
    description: Optional[str] = None
    category: Optional[str] = None
    visibility: str
    assignability: str
    mcp_requirements: Dict[str, Any] = Field(default_factory=dict)
    tool_policy: Dict[str, Any] = Field(default_factory=dict)
    scheduled_tasks: List[Dict[str, Any]] = Field(default_factory=list)
    is_published: bool
    latest_release: Optional[JobReleaseRead] = None
    installed: bool = False
    model_config = ConfigDict(from_attributes=True)


class JobTemplateCreate(BaseModel):
    slug: Optional[str] = None
    display_name: str
    description: Optional[str] = None
    category: Optional[str] = None
    visibility: str = "ecosystem_only"
    assignability: str = "any_agent"
    mcp_requirements: Dict[str, Any] = Field(default_factory=dict)
    tool_policy: Dict[str, Any] = Field(default_factory=dict)
    scheduled_tasks: List[Dict[str, Any]] = Field(default_factory=list)


class JobTemplateCreateResponse(BaseModel):
    template: JobTemplateRead
    release: JobReleaseRead


class JobTemplateUpdate(BaseModel):
    display_name: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    visibility: Optional[str] = None
    assignability: Optional[str] = None
    mcp_requirements: Optional[Dict[str, Any]] = None
    tool_policy: Optional[Dict[str, Any]] = None
    scheduled_tasks: Optional[List[Dict[str, Any]]] = None


class JobPublishRequest(BaseModel):
    visibility: str = "public"  # superuser-only for now


class JobEditorOptionsRead(BaseModel):
    categories: List[str] = Field(default_factory=list)


class JobTaxonomyRead(BaseModel):
    categories: List[str] = Field(default_factory=list)
    suggested_categories: List[str] = Field(default_factory=list)
    is_override: bool = False
    inherited_from_ecosystem_id: Optional[int] = None


class JobTaxonomyUpdate(BaseModel):
    categories: List[str] = Field(default_factory=list)


class JobInstallRequest(BaseModel):
    template_id: Optional[int] = None
    release_id: Optional[int] = None
    version: Optional[str] = None
    install_config_overrides: Dict[str, Any] = Field(default_factory=dict)


class JobInstallRead(BaseModel):
    id: int
    ecosystem_id: int
    release_id: int
    status: str
    install_config_overrides: Dict[str, Any] = Field(default_factory=dict)
    template: JobTemplateRead
    release: JobReleaseRead
    model_config = ConfigDict(from_attributes=True)


class JobInstallUpdate(BaseModel):
    status: Optional[str] = None
    install_config_overrides: Optional[Dict[str, Any]] = None


class AgentJobAssignmentRead(BaseModel):
    id: int
    agent_id: int
    job_install_id: int
    stack_order: int
    assignment_overrides: Dict[str, Any] = Field(default_factory=dict)
    job_install: JobInstallRead
    model_config = ConfigDict(from_attributes=True)


class AgentJobAssignmentUpsert(BaseModel):
    job_install_id: int
    stack_order: int = 0
    assignment_overrides: Dict[str, Any] = Field(default_factory=dict)


class AgentJobStackUpdateRequest(BaseModel):
    assignments: List[AgentJobAssignmentUpsert]


def _get_latest_release(db: Session, template_id: int) -> Optional[JobRelease]:
    return (
        db.query(JobRelease)
        .filter_by(template_id=template_id)
        .order_by(JobRelease.created_at.desc(), JobRelease.id.desc())
        .first()
    )


def _to_template_read(
    db: Session,
    template: JobTemplate,
    ecosystem_id: int,
) -> JobTemplateRead:
    latest = _get_latest_release(db, template.id)
    manifest: Dict[str, Any] = {}
    try:
        manifest = latest.manifest_json if (latest and isinstance(latest.manifest_json, dict)) else {}
    except Exception:
        manifest = {}
    scheduled_tasks = manifest.get("scheduled_tasks") if isinstance(manifest, dict) else None
    if not isinstance(scheduled_tasks, list):
        scheduled_tasks = []
    installed = (
        db.query(JobInstall)
        .join(JobRelease, JobInstall.release_id == JobRelease.id)
        .filter(JobInstall.ecosystem_id == ecosystem_id)
        .filter(JobRelease.template_id == template.id)
        .first()
        is not None
    )
    return JobTemplateRead(
        id=template.id,
        owner_ecosystem_id=template.owner_ecosystem_id,
        slug=template.slug,
        display_name=template.display_name,
        description=template.description,
        category=template.category,
        visibility=template.visibility,
        assignability=template.assignability,
        mcp_requirements=template.mcp_requirements or {},
        tool_policy=template.tool_policy or {},
        scheduled_tasks=scheduled_tasks,
        is_published=bool(template.is_published),
        latest_release=JobReleaseRead.model_validate(latest) if latest else None,
        installed=installed,
    )


def _merge_mcp_requirements(base: Any, override: Any) -> Dict[str, Any]:
    """
    Merge MCP requirements dictionaries (best-effort).

    Current merge rule:
    - requirements lists are concatenated (base then override) when both are lists
    - otherwise override wins if it's a dict
    """
    base_dict = base if isinstance(base, dict) else {}
    override_dict = override if isinstance(override, dict) else {}

    base_reqs = base_dict.get("requirements") if isinstance(base_dict.get("requirements"), list) else []
    override_reqs = override_dict.get("requirements") if isinstance(override_dict.get("requirements"), list) else []

    merged: Dict[str, Any] = {**base_dict, **override_dict}
    merged["requirements"] = list(base_reqs) + list(override_reqs)
    return merged


def _validate_required_mcp_surfaces(
    db: Session,
    *,
    ecosystem_id: int,
    mcp_requirements: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    Validate required MCP capability surfaces for an ecosystem at install-time.

    Returns a list of missing requirement descriptors (empty => OK).
    """
    from modules.jobs.mcp_requirements import validate_required_mcp_surfaces

    return validate_required_mcp_surfaces(db, ecosystem_id=ecosystem_id, mcp_requirements=mcp_requirements)


@router.get("/jobs/catalog", response_model=List[JobTemplateRead])
def get_jobs_catalog(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Catalog for the current ecosystem:
    - system jobs (visibility=system)
    - ecosystem-owned jobs (owner_ecosystem_id=current ecosystem)
    - public jobs only for superusers (UI is superuser-gated for now)
    """
    require_ecosystem_membership(db, user, ecosystem_id)

    q = db.query(JobTemplate)

    predicates = [
        JobTemplate.visibility == "system",
        JobTemplate.owner_ecosystem_id == ecosystem_id,
    ]
    if user.is_superuser:
        predicates.append((JobTemplate.visibility == "public") & (JobTemplate.is_published == True))
        predicates.append(JobTemplate.visibility == "superuser_only")

    templates = q.filter(sa.or_(*predicates)).order_by(JobTemplate.category.asc().nullslast(), JobTemplate.display_name.asc()).all()  # type: ignore
    return [_to_template_read(db, t, ecosystem_id) for t in templates]


def _derive_taxonomy_from_visible_templates(
    db: Session, *, ecosystem_id: int, user: User
) -> List[str]:
    predicates = [
        JobTemplate.visibility == "system",
        JobTemplate.owner_ecosystem_id == ecosystem_id,
    ]
    if user.is_superuser:
        predicates.append((JobTemplate.visibility == "public") & (JobTemplate.is_published == True))
        predicates.append(JobTemplate.visibility == "superuser_only")

    rows = db.query(JobTemplate.category).filter(sa.or_(*predicates)).all()
    categories_set = {c.strip() for (c,) in rows if isinstance(c, str) and c.strip()}
    return sorted(categories_set, key=lambda x: x.lower())


def _get_taxonomy_override(ecosystem: Optional[Ecosystem]) -> Optional[Dict[str, Any]]:
    if not ecosystem or not ecosystem.settings or not isinstance(ecosystem.settings, dict):
        return None
    jobs_settings = ecosystem.settings.get("jobs") if isinstance(ecosystem.settings.get("jobs"), dict) else {}
    taxonomy = jobs_settings.get("taxonomy") if isinstance(jobs_settings.get("taxonomy"), dict) else None
    return taxonomy if isinstance(taxonomy, dict) else None


def _normalize_taxonomy_lists(taxonomy: Dict[str, Any]) -> List[str]:
    categories_raw = taxonomy.get("categories") if isinstance(taxonomy.get("categories"), list) else []
    categories = sorted(
        {str(x).strip() for x in categories_raw if str(x).strip()},
        key=lambda x: x.lower(),
    )
    return categories


def _get_effective_jobs_taxonomy(
    db: Session, *, ecosystem_id: int, user: User
) -> tuple[List[str], bool, Optional[int]]:
    """
    Effective taxonomy with cascading fallback:
    1) Ecosystem override: ecosystem.settings.jobs.taxonomy
    2) System default: admin ecosystem (id=1).settings.jobs.taxonomy
    3) Derived: from existing visible job templates (last resort)
    """
    current = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
    current_override = _get_taxonomy_override(current)
    if current_override:
        categories = _normalize_taxonomy_lists(current_override)
        if categories:
            return categories, True, None

    # Use admin ecosystem for system-wide taxonomy (not hardcoded ID)
    admin_ecosystem = db.query(Ecosystem).filter_by(slug="admin").first()
    admin_override = _get_taxonomy_override(admin_ecosystem)
    if admin_override:
        categories = _normalize_taxonomy_lists(admin_override)
        if categories:
            return categories, False, admin_ecosystem.id if admin_ecosystem else None

    derived_categories = _derive_taxonomy_from_visible_templates(db, ecosystem_id=ecosystem_id, user=user)
    return derived_categories, False, None


@router.get("/jobs/options", response_model=JobEditorOptionsRead)
def get_job_editor_options(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Option lists for the Jobs editor UI. These are intentionally data-driven:
    - prefer taxonomy configured in ecosystem settings (cascades from admin ecosystem)
    - fall back to deriving from templates visible to the ecosystem
    - UI can still allow "Custom..." to keep the system extensible
    """
    require_ecosystem_membership(db, user, ecosystem_id)

    categories, _, _ = _get_effective_jobs_taxonomy(db, ecosystem_id=ecosystem_id, user=user)
    return JobEditorOptionsRead(
        categories=categories,
    )

@router.get("/jobs/taxonomy", response_model=JobTaxonomyRead)
def get_jobs_taxonomy(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Return effective taxonomy + suggestions for a first-class settings UI."""
    require_ecosystem_membership(db, user, ecosystem_id)

    effective_categories, is_override, inherited_from = _get_effective_jobs_taxonomy(db, ecosystem_id=ecosystem_id, user=user)
    suggested_categories = _derive_taxonomy_from_visible_templates(db, ecosystem_id=ecosystem_id, user=user)
    suggested_categories = [c for c in suggested_categories if c not in set(effective_categories)]

    return JobTaxonomyRead(
        categories=effective_categories,
        suggested_categories=suggested_categories,
        is_override=is_override,
        inherited_from_ecosystem_id=inherited_from,
    )


@router.put("/jobs/taxonomy", response_model=JobTaxonomyRead)
def update_jobs_taxonomy(
    payload: JobTaxonomyUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Save taxonomy override into ecosystem.settings.jobs.taxonomy for the current ecosystem."""
    require_ecosystem_admin(db, user, ecosystem_id)
    ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    categories = sorted({str(x).strip() for x in payload.categories if str(x).strip()}, key=lambda x: x.lower())

    settings: Dict[str, Any] = ecosystem.settings if isinstance(ecosystem.settings, dict) else {}
    jobs_settings: Dict[str, Any] = settings.get("jobs") if isinstance(settings.get("jobs"), dict) else {}

    if categories:
        jobs_settings["taxonomy"] = {"categories": categories}
    else:
        if isinstance(jobs_settings.get("taxonomy"), dict):
            jobs_settings.pop("taxonomy", None)

    settings["jobs"] = jobs_settings
    ecosystem.settings = settings
    db.commit()

    return get_jobs_taxonomy(db=db, ecosystem_id=ecosystem_id, user=user)


@router.delete("/jobs/taxonomy", response_model=JobTaxonomyRead)
def clear_jobs_taxonomy_override(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Clear taxonomy override for the current ecosystem."""
    require_ecosystem_admin(db, user, ecosystem_id)
    ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    settings: Dict[str, Any] = ecosystem.settings if isinstance(ecosystem.settings, dict) else {}
    jobs_settings: Dict[str, Any] = settings.get("jobs") if isinstance(settings.get("jobs"), dict) else {}
    if isinstance(jobs_settings.get("taxonomy"), dict):
        jobs_settings.pop("taxonomy", None)
    settings["jobs"] = jobs_settings
    ecosystem.settings = settings
    db.commit()

    return get_jobs_taxonomy(db=db, ecosystem_id=ecosystem_id, user=user)


@router.post("/jobs", response_model=JobTemplateCreateResponse, status_code=status.HTTP_201_CREATED)
def create_job_template(
    payload: JobTemplateCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Create a local (ecosystem-owned) JobTemplate and an initial JobRelease (version 1.0.0)."""
    require_ecosystem_admin(db, user, ecosystem_id)

    # Convergence: route through JobService. The service does the
    # JobTemplate + JobRelease as a coordinated pair so all four
    # doors (Import, Seed, REST API, MCP) build the same row shape.
    # The 409 here matches the previous tool contract; the service
    # also rejects duplicates but with a generic failure shape.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    from modules.services.entity_management import JobService

    slug = payload.slug or slugify(payload.display_name) or "job"
    existing = (
        db.query(JobTemplate)
        .filter_by(owner_ecosystem_id=ecosystem_id, slug=slug)
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail="Job with this slug already exists in the ecosystem",
        )

    service = JobService(
        db=db,
        user_id=user.id,
        caller=build_rest_caller_context(user, ecosystem_id),
    )
    result = service.create_template_with_initial_release(
        owner_ecosystem_id=ecosystem_id,
        slug=slug,
        display_name=payload.display_name,
        description=payload.description,
        category=payload.category,
        visibility=payload.visibility,
        assignability=payload.assignability,
        mcp_requirements=payload.mcp_requirements or {},
        tool_policy=payload.tool_policy or {},
        scheduled_tasks=payload.scheduled_tasks or [],
    )
    if not result.success or result.entity is None:
        raise HTTPException(
            status_code=400,
            detail=result.error or "Failed to create job template",
        )
    template = result.entity
    release = result.raw.get("release") if result.raw else None
    if release is None:
        release = (
            db.query(JobRelease)
            .filter(JobRelease.template_id == template.id)
            .order_by(JobRelease.created_at.desc())
            .first()
        )

    # Trigger auto-summarization in background
    background_tasks.add_task(
        _trigger_job_summarization_background,
        template_id=template.id,
        ecosystem_id=ecosystem_id,
        user_id=user.id,
        force_refresh=False,
    )
    _emit_job_subscription_event(
        db,
        event_type="job_template_created",
        ecosystem_id=ecosystem_id,
        title=f"Job created: {template.display_name}",
        summary=template.description,
        source_type="job_template",
        source_id=int(template.id),
        target_scope_type="job_template",
        target_scope_id=int(template.id),
        acting_user_id=user.id,
        extra_metadata={
            "template_id": int(template.id),
            "template_slug": template.slug,
            "subscription_target_label": template.display_name,
            "action_url": f"/discover/jobs/{template.slug}" if template.slug else None,
        },
    )

    return JobTemplateCreateResponse(
        template=_to_template_read(db, template, ecosystem_id),
        release=JobReleaseRead.model_validate(release),
    )


@router.post("/jobs/{template_id}/publish")
def publish_job_template(
    template_id: int,
    payload: JobPublishRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """Superuser-only: publish a job template (public store UI is gated to superusers for now)."""
    template = db.query(JobTemplate).filter_by(id=template_id).first()
    if not template:
        raise HTTPException(status_code=404, detail="Job template not found")

    template.visibility = payload.visibility
    template.is_published = True
    # published_at is set/updated in the seeder for seeded jobs; keep it optional here.
    db.commit()
    background_tasks.add_task(
        _trigger_job_summarization_background,
        template_id=int(template.id),
        ecosystem_id=int(template.owner_ecosystem_id or ADMIN_ECOSYSTEM_ID),
        user_id=int(user.id),
        force_refresh=False,
    )
    _emit_job_subscription_event(
        db,
        event_type="job_template_published",
        ecosystem_id=int(template.owner_ecosystem_id or ADMIN_ECOSYSTEM_ID),
        title=f"Job published: {template.display_name}",
        summary=f"Visibility changed to {template.visibility}",
        source_type="job_template",
        source_id=int(template.id),
        target_scope_type="job_template",
        target_scope_id=int(template.id),
        acting_user_id=user.id,
        extra_metadata={
            "template_id": int(template.id),
            "template_slug": template.slug,
            "subscription_target_label": template.display_name,
            "action_url": f"/discover/jobs/{template.slug}" if template.slug else None,
            "visibility": template.visibility,
        },
    )
    return {"success": True}


@router.put("/jobs/{template_id}", response_model=JobTemplateRead)
def update_job_template(
    template_id: int,
    payload: JobTemplateUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Update a JobTemplate.

    Permissions:
    - System-owned templates (owner_ecosystem_id is NULL): superuser only
    - Ecosystem-owned templates: ecosystem admin (of owning ecosystem) or superuser
    """
    require_ecosystem_membership(db, user, ecosystem_id)

    template = db.query(JobTemplate).filter_by(id=template_id).first()
    if not template:
        raise HTTPException(status_code=404, detail="Job template not found")

    if template.owner_ecosystem_id is None:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Superuser required to edit system jobs")
    else:
        if not user.is_superuser:
            # Must be admin of the owning ecosystem
            require_ecosystem_admin(db, user, template.owner_ecosystem_id)

    # Track if summary-relevant fields changed
    summary_relevant_changed = False

    if payload.display_name is not None:
        template.display_name = payload.display_name
        summary_relevant_changed = True
    if payload.description is not None:
        template.description = payload.description
        summary_relevant_changed = True
    if payload.category is not None:
        template.category = payload.category
    if payload.visibility is not None:
        template.visibility = payload.visibility
    if payload.assignability is not None:
        template.assignability = payload.assignability
    if payload.mcp_requirements is not None:
        template.mcp_requirements = payload.mcp_requirements
        summary_relevant_changed = True
    if payload.tool_policy is not None:
        template.tool_policy = payload.tool_policy
        summary_relevant_changed = True

    # Scheduled tasks live in the JobRelease manifest (JSON) to avoid DB schema changes.
    # MVP behavior: update the latest release manifest in-place for template edits.
    if payload.scheduled_tasks is not None:
        latest = _get_latest_release(db, template.id)
        if latest:
            manifest = latest.manifest_json if isinstance(latest.manifest_json, dict) else {}
            manifest = dict(manifest)
            manifest["scheduled_tasks"] = payload.scheduled_tasks or []
            latest.manifest_json = manifest
        summary_relevant_changed = True

    db.commit()
    db.refresh(template)

    # Re-summarize if significant fields changed
    if summary_relevant_changed:
        background_tasks.add_task(
            _trigger_job_summarization_background,
            template_id=template.id,
            ecosystem_id=ecosystem_id,
            user_id=user.id,
            force_refresh=True,  # Force refresh since content changed
        )
    _emit_job_subscription_event(
        db,
        event_type="job_template_updated",
        ecosystem_id=int(template.owner_ecosystem_id or ecosystem_id),
        title=f"Job updated: {template.display_name}",
        summary=template.description,
        source_type="job_template",
        source_id=int(template.id),
        target_scope_type="job_template",
        target_scope_id=int(template.id),
        acting_user_id=user.id,
        extra_metadata={
            "template_id": int(template.id),
            "template_slug": template.slug,
            "subscription_target_label": template.display_name,
            "action_url": f"/discover/jobs/{template.slug}" if template.slug else None,
        },
    )
    return _to_template_read(db, template, ecosystem_id)


@router.delete("/jobs/{template_id}")
def delete_job_template(
    template_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Delete a JobTemplate.

    MVP rules:
    - Cannot delete a template if any installs exist for any release of it.
    - System-owned templates: superuser only
    - Ecosystem-owned templates: ecosystem admin of owning ecosystem or superuser
    """
    require_ecosystem_membership(db, user, ecosystem_id)

    template = db.query(JobTemplate).filter_by(id=template_id).first()
    if not template:
        raise HTTPException(status_code=404, detail="Job template not found")

    if template.owner_ecosystem_id is None:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Superuser required to delete system jobs")
    else:
        if not user.is_superuser:
            require_ecosystem_admin(db, user, template.owner_ecosystem_id)

    release_ids = [r.id for r in db.query(JobRelease).filter_by(template_id=template.id).all()]
    if release_ids:
        installs_exist = db.query(JobInstall).filter(JobInstall.release_id.in_(release_ids)).first() is not None
        if installs_exist:
            raise HTTPException(status_code=409, detail="Cannot delete job template with installs")

    template_label = template.display_name
    template_slug = template.slug
    template_ecosystem_id = int(template.owner_ecosystem_id or ecosystem_id)
    # Delete releases first, then template
    db.query(JobRelease).filter_by(template_id=template.id).delete()
    db.delete(template)
    db.commit()
    _emit_job_subscription_event(
        db,
        event_type="job_template_deleted",
        ecosystem_id=template_ecosystem_id,
        title=f"Job deleted: {template_label}",
        summary="The job template was removed.",
        source_type="job_template",
        source_id=int(template_id),
        target_scope_type="job_template",
        target_scope_id=int(template_id),
        acting_user_id=user.id,
        extra_metadata={
            "template_id": int(template_id),
            "template_slug": template_slug,
            "subscription_target_label": template_label,
            "action_url": "/discover/jobs",
        },
    )
    return {"success": True}


@router.get("/ecosystems/{ecosystem_slug}/jobs", response_model=List[JobInstallRead])
def list_ecosystem_job_installs(
    ecosystem_slug: str,
    db: Session = Depends(get_db),
    ecosystem_id_from_header: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    ecosystem = _require_slug_matches_header(db, user, ecosystem_slug, ecosystem_id_from_header)

    installs = (
        db.query(JobInstall)
        .filter_by(ecosystem_id=ecosystem.id)
        .order_by(JobInstall.created_at.desc(), JobInstall.id.desc())
        .all()
    )

    # Batch load releases and templates to avoid N+1 queries
    release_ids = [i.release_id for i in installs if i.release_id]
    releases = db.query(JobRelease).filter(JobRelease.id.in_(release_ids)).all() if release_ids else []
    release_by_id = {r.id: r for r in releases}

    template_ids = list(set(r.template_id for r in releases if r.template_id))
    templates = db.query(JobTemplate).filter(JobTemplate.id.in_(template_ids)).all() if template_ids else []
    template_by_id = {t.id: t for t in templates}

    out: List[JobInstallRead] = []
    for install in installs:
        release = release_by_id.get(install.release_id)
        template = template_by_id.get(release.template_id) if release else None
        if not release or not template:
            continue
        out.append(
            JobInstallRead(
                id=install.id,
                ecosystem_id=install.ecosystem_id,
                release_id=install.release_id,
                status=install.status,
                install_config_overrides=install.install_config_overrides or {},
                template=_to_template_read(db, template, ecosystem.id),
                release=JobReleaseRead.model_validate(release),
            )
        )
    return out


@router.post("/ecosystems/{ecosystem_slug}/jobs/install", response_model=JobInstallRead, status_code=status.HTTP_201_CREATED)
def install_job_release(
    ecosystem_slug: str,
    payload: JobInstallRequest,
    db: Session = Depends(get_db),
    ecosystem_id_from_header: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    ecosystem = _require_slug_matches_header(db, user, ecosystem_slug, ecosystem_id_from_header)
    require_ecosystem_admin(db, user, ecosystem.id)

    release: Optional[JobRelease] = None
    if payload.release_id is not None:
        release = db.query(JobRelease).filter_by(id=payload.release_id).first()
    elif payload.template_id is not None:
        template = db.query(JobTemplate).filter_by(id=payload.template_id).first()
        if not template:
            raise HTTPException(status_code=404, detail="Job template not found")
        if payload.version:
            release = (
                db.query(JobRelease)
                .filter_by(template_id=template.id, version=payload.version)
                .first()
            )
        else:
            release = _get_latest_release(db, template.id)
    else:
        raise HTTPException(status_code=400, detail="template_id or release_id required")

    if not release:
        raise HTTPException(status_code=404, detail="Job release not found")

    existing = db.query(JobInstall).filter_by(ecosystem_id=ecosystem.id, release_id=release.id).first()
    if existing:
        raise HTTPException(status_code=409, detail="Job release already installed in this ecosystem")

    # Install-time validation: required MCP surfaces must exist and be enabled
    manifest = release.manifest_json or {}
    manifest_requirements = (manifest.get("mcp_requirements") or {}) if isinstance(manifest, dict) else {}
    override_requirements = (payload.install_config_overrides or {}).get("mcp_requirements") if isinstance(payload.install_config_overrides, dict) else None
    effective_requirements = _merge_mcp_requirements(manifest_requirements, override_requirements)

    missing = _validate_required_mcp_surfaces(db, ecosystem_id=ecosystem.id, mcp_requirements=effective_requirements)
    if missing:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Cannot install job: required MCP capability surfaces are missing or mis-scoped",
                "missing_requirements": missing,
            },
        )

    # Convergence: route the JobInstall write through JobService so the
    # row is bit-identical to seed / import / MCP installs. The 409 above
    # is the REST contract (explicit user intent against an already-present
    # install); the service's own no-change branch is defence in depth for
    # other doors. See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    from modules.services.entity_management import JobService

    job_service = JobService(
        db=db,
        user_id=user.id,
        caller=build_rest_caller_context(user, ecosystem.id),
    )
    result = job_service.install_release_to_ecosystem(
        ecosystem_id=ecosystem.id,
        release_id=release.id,
        install_config_overrides=payload.install_config_overrides or {},
    )
    if not result.success or result.entity is None:
        raise HTTPException(status_code=400, detail=result.error or "Failed to install job release")
    install = result.entity

    template = db.query(JobTemplate).filter_by(id=release.template_id).first()
    if not template:
        raise HTTPException(status_code=500, detail="Installed release template not found")
    _emit_job_subscription_event(
        db,
        event_type="job_install_created",
        ecosystem_id=int(ecosystem.id),
        title=f"Job installed: {template.display_name}",
        summary=f"Installed into {ecosystem.name}",
        source_type="job_install",
        source_id=int(install.id),
        target_scope_type="job_install",
        target_scope_id=int(install.id),
        acting_user_id=user.id,
        extra_metadata={
            "install_id": int(install.id),
            "template_id": int(template.id),
            "template_slug": template.slug,
            "subscription_target_label": f"{template.display_name} install",
            "action_url": "/settings?tab=jobs",
            "ecosystem_slug": ecosystem.slug,
        },
    )

    return JobInstallRead(
        id=install.id,
        ecosystem_id=install.ecosystem_id,
        release_id=install.release_id,
        status=install.status,
        install_config_overrides=install.install_config_overrides or {},
        template=_to_template_read(db, template, ecosystem.id),
        release=JobReleaseRead.model_validate(release),
    )


@router.put("/ecosystems/{ecosystem_slug}/jobs/{install_id}", response_model=JobInstallRead)
def update_job_install(
    ecosystem_slug: str,
    install_id: int,
    payload: JobInstallUpdate,
    db: Session = Depends(get_db),
    ecosystem_id_from_header: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    ecosystem = _require_slug_matches_header(db, user, ecosystem_slug, ecosystem_id_from_header)
    require_ecosystem_admin(db, user, ecosystem.id)

    install = db.query(JobInstall).filter_by(id=install_id).first()
    if not install:
        raise HTTPException(status_code=404, detail="Job install not found")
    if install.ecosystem_id != ecosystem.id:
        raise HTTPException(status_code=403, detail="Job install not in this ecosystem")

    if payload.status is not None:
        install.status = payload.status
    if payload.install_config_overrides is not None:
        # Validate required MCP surfaces if overrides change requirements
        release = db.query(JobRelease).filter_by(id=install.release_id).first()
        manifest = release.manifest_json if release else {}
        manifest_requirements = (manifest.get("mcp_requirements") or {}) if isinstance(manifest, dict) else {}
        override_requirements = (payload.install_config_overrides or {}).get("mcp_requirements") if isinstance(payload.install_config_overrides, dict) else None
        effective_requirements = _merge_mcp_requirements(manifest_requirements, override_requirements)

        missing = _validate_required_mcp_surfaces(db, ecosystem_id=ecosystem.id, mcp_requirements=effective_requirements)
        if missing:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Cannot update install: required MCP capability surfaces are missing or mis-scoped",
                    "missing_requirements": missing,
                },
            )

        install.install_config_overrides = payload.install_config_overrides

    db.commit()
    db.refresh(install)

    release = db.query(JobRelease).filter_by(id=install.release_id).first()
    template = db.query(JobTemplate).filter_by(id=release.template_id).first() if release else None
    if not release or not template:
        raise HTTPException(status_code=500, detail="Job install release/template not found")
    _emit_job_subscription_event(
        db,
        event_type="job_install_updated",
        ecosystem_id=int(ecosystem.id),
        title=f"Job install updated: {template.display_name}",
        summary=f"Install status is {install.status}",
        source_type="job_install",
        source_id=int(install.id),
        target_scope_type="job_install",
        target_scope_id=int(install.id),
        acting_user_id=user.id,
        extra_metadata={
            "install_id": int(install.id),
            "template_id": int(template.id),
            "template_slug": template.slug,
            "subscription_target_label": f"{template.display_name} install",
            "action_url": "/settings?tab=jobs",
            "install_status": install.status,
        },
    )

    return JobInstallRead(
        id=install.id,
        ecosystem_id=install.ecosystem_id,
        release_id=install.release_id,
        status=install.status,
        install_config_overrides=install.install_config_overrides or {},
        template=_to_template_read(db, template, ecosystem.id),
        release=JobReleaseRead.model_validate(release),
    )


@router.delete("/ecosystems/{ecosystem_slug}/jobs/{install_id}")
def uninstall_job(
    ecosystem_slug: str,
    install_id: int,
    db: Session = Depends(get_db),
    ecosystem_id_from_header: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    ecosystem = _require_slug_matches_header(db, user, ecosystem_slug, ecosystem_id_from_header)
    require_ecosystem_admin(db, user, ecosystem.id)

    install = db.query(JobInstall).filter_by(id=install_id).first()
    if not install:
        raise HTTPException(status_code=404, detail="Job install not found")
    if install.ecosystem_id != ecosystem.id:
        raise HTTPException(status_code=403, detail="Job install not in this ecosystem")

    template = install.release.template if install.release is not None else None
    install_label = f"{template.display_name} install" if template is not None else f"Job install #{install.id}"
    # Remove agent assignments first (avoid FK violations)
    db.query(AgentJobAssignment).filter_by(job_install_id=install.id).delete()
    db.delete(install)
    db.commit()
    _emit_job_subscription_event(
        db,
        event_type="job_install_deleted",
        ecosystem_id=int(ecosystem.id),
        title=f"Job uninstalled: {install_label}",
        summary="The job install was removed from the ecosystem.",
        source_type="job_install",
        source_id=int(install_id),
        target_scope_type="job_install",
        target_scope_id=int(install_id),
        acting_user_id=user.id,
        extra_metadata={
            "install_id": int(install_id),
            "subscription_target_label": install_label,
            "action_url": "/settings?tab=jobs",
        },
    )
    return {"success": True}


@router.get("/agents/{agent_id}/jobs", response_model=List[AgentJobAssignmentRead])
def get_agent_job_stack(
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    require_ecosystem_membership(db, user, ecosystem_id)

    agent = db.query(Agent).filter_by(id=agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if not user.is_superuser and agent.ecosystem_id != ecosystem_id:
        raise HTTPException(status_code=403, detail="Agent not in this ecosystem")

    assignments = (
        db.query(AgentJobAssignment)
        .filter_by(agent_id=agent.id)
        .order_by(AgentJobAssignment.stack_order.asc(), AgentJobAssignment.id.asc())
        .all()
    )

    out: List[AgentJobAssignmentRead] = []
    for a in assignments:
        install = db.query(JobInstall).filter_by(id=a.job_install_id).first()
        if not install:
            continue
        release = db.query(JobRelease).filter_by(id=install.release_id).first()
        template = db.query(JobTemplate).filter_by(id=release.template_id).first() if release else None
        if not release or not template:
            continue

        template_read = _to_template_read(db, template, install.ecosystem_id)
        # Enrich scheduled_tasks for display:
        # - apply install overrides
        # - add next_run_at (UTC ISO)
        # - keep prompt field (UI may choose to hide it)
        try:
            manifest = release.manifest_json if isinstance(release.manifest_json, dict) else {}
            base_sched = manifest.get("scheduled_tasks") if isinstance(manifest.get("scheduled_tasks"), list) else []
            overrides = install.install_config_overrides if isinstance(install.install_config_overrides, dict) else {}
            override_sched = overrides.get("scheduled_tasks")
            merged = _merge_scheduled_tasks_for_display(base_sched, override_sched)
            enriched: List[Dict[str, Any]] = []
            for item in merged:
                if not isinstance(item, dict):
                    continue
                cadence = item.get("cadence") if isinstance(item.get("cadence"), dict) else {}
                enriched_item = dict(item)
                # Only add; do not remove prompt so editors can still use it.
                enriched_item["next_run_at"] = _compute_next_run_at_iso(cadence) if bool(item.get("enabled", True)) else None
                enriched.append(enriched_item)
            template_read.scheduled_tasks = enriched
        except Exception:
            pass

        out.append(
            AgentJobAssignmentRead(
                id=a.id,
                agent_id=a.agent_id,
                job_install_id=a.job_install_id,
                stack_order=a.stack_order,
                assignment_overrides=a.assignment_overrides or {},
                job_install=JobInstallRead(
                    id=install.id,
                    ecosystem_id=install.ecosystem_id,
                    release_id=install.release_id,
                    status=install.status,
                    install_config_overrides=install.install_config_overrides or {},
                    template=template_read,
                    release=JobReleaseRead.model_validate(release),
                ),
            )
        )
    return out


@router.put("/agents/{agent_id}/jobs", response_model=List[AgentJobAssignmentRead])
def replace_agent_job_stack(
    agent_id: int,
    payload: AgentJobStackUpdateRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(current_active_user),
):
    require_ecosystem_admin(db, user, ecosystem_id)

    agent = db.query(Agent).filter_by(id=agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if not user.is_superuser and agent.ecosystem_id != ecosystem_id:
        raise HTTPException(status_code=403, detail="Agent not in this ecosystem")

    # Lifecycle enforcement: prevent assigning restricted job categories while archiving.
    try:
        if getattr(agent, "lifecycle_status", None) == "archiving" and isinstance(getattr(agent, "lifecycle_restrictions", None), dict):
            restrictions = agent.lifecycle_restrictions or {}
            allowed_categories = restrictions.get("allowed_job_categories") or []
            if isinstance(allowed_categories, list) and allowed_categories:
                requested_install_ids = [a.job_install_id for a in payload.assignments]
                rows = (
                    db.query(JobInstall.id, JobTemplate.category)
                    .join(JobRelease, JobRelease.id == JobInstall.release_id)
                    .join(JobTemplate, JobTemplate.id == JobRelease.template_id)
                    .filter(JobInstall.id.in_(requested_install_ids))
                    .all()
                )
                cat_by_install = {int(r[0]): str(r[1] or "") for r in rows}
                disallowed = []
                for install_id in requested_install_ids:
                    cat = cat_by_install.get(int(install_id)) or ""
                    if cat and cat not in allowed_categories:
                        disallowed.append({"job_install_id": int(install_id), "category": cat})
                if disallowed:
                    raise HTTPException(
                        status_code=400,
                        detail={
                            "error": "job_category_restricted",
                            "message": "Agent is in archiving mode and cannot be assigned jobs outside allowed categories",
                            "allowed_job_categories": allowed_categories,
                            "disallowed": disallowed,
                        },
                    )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Lifecycle job restriction validation failed")

    # Validate all installs belong to the agent ecosystem
    requested_install_ids = [a.job_install_id for a in payload.assignments]
    installs = db.query(JobInstall).filter(JobInstall.id.in_(requested_install_ids)).all()
    installs_by_id = {i.id: i for i in installs}

    for install_id in requested_install_ids:
        install = installs_by_id.get(install_id)
        if not install:
            raise HTTPException(status_code=404, detail=f"Job install not found: {install_id}")
        if install.ecosystem_id != agent.ecosystem_id:
            raise HTTPException(status_code=400, detail="All job installs must belong to the agent's ecosystem")

    # Replace stack (upsert + delete missing). NEW rows go through
    # JobService.assign_install_to_agent so a row created via this REST
    # endpoint is bit-identical to one created via import/seed/MCP doors.
    # In-place updates and deletes stay here -- they are a bulk replace
    # semantic unique to this endpoint and not a "create" path. The
    # service runs with auto_commit=False so we still get one atomic
    # commit at the end. See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    from modules.services.entity_management import JobService

    job_service = JobService(
        db=db,
        user_id=user.id,
        auto_commit=False,
        caller=build_rest_caller_context(user, ecosystem_id),
    )
    existing = db.query(AgentJobAssignment).filter_by(agent_id=agent.id).all()
    existing_by_install = {e.job_install_id: e for e in existing}
    changed_install_ids = set()

    keep_install_ids = set()
    for a in payload.assignments:
        keep_install_ids.add(a.job_install_id)
        row = existing_by_install.get(a.job_install_id)
        if not row:
            result = job_service.assign_install_to_agent(
                job_install_id=a.job_install_id,
                agent_id=agent.id,
                stack_order=a.stack_order,
                assignment_overrides=a.assignment_overrides or {},
            )
            if not result.success:
                raise HTTPException(status_code=400, detail=result.error or "Failed to create job assignment")
            changed_install_ids.add(a.job_install_id)
        else:
            if row.stack_order != a.stack_order or (row.assignment_overrides or {}) != (a.assignment_overrides or {}):
                changed_install_ids.add(a.job_install_id)
            row.stack_order = a.stack_order
            row.assignment_overrides = a.assignment_overrides or {}

    for row in existing:
        if row.job_install_id not in keep_install_ids:
            changed_install_ids.add(row.job_install_id)
            db.delete(row)

    db.commit()
    if changed_install_ids:
        installs_for_events = db.query(JobInstall).filter(JobInstall.id.in_(list(changed_install_ids))).all()
        for install in installs_for_events:
            template = install.release.template if install.release is not None else None
            _emit_job_subscription_event(
                db,
                event_type="job_assignment_updated",
                ecosystem_id=int(install.ecosystem_id),
                title=f"Job assignment updated: {template.display_name if template is not None else install.id}",
                summary=f"Agent stack changed for {agent.name}",
                source_type="job_install",
                source_id=int(install.id),
                target_scope_type="job_install",
                target_scope_id=int(install.id),
                acting_user_id=user.id,
                extra_metadata={
                    "install_id": int(install.id),
                    "agent_id": int(agent.id),
                    "agent_name": agent.name,
                    "subscription_target_label": (
                        f"{template.display_name} install" if template is not None else f"Job install #{install.id}"
                    ),
                    "action_url": "/settings?tab=jobs",
                },
            )

    return get_agent_job_stack(agent_id=agent.id, db=db, ecosystem_id=ecosystem_id, user=user)


