"""
Ecosystem Onboarding API (Tier 1 - Runnable Chat)

Superuser-only flow:
1) Create a draft
2) Update draft across multiple steps
3) Validate draft readiness
4) Activate: create ecosystem + primary agent + tenant-owned LLM credentials

Tier 1 scope:
- Ecosystem basics
- Tenant LLM provider + credentials
- Primary agent config

Secrets policy:
- Draft secrets are stored via the secrets provider system as system-scoped secrets
  under ecosystem 1 (admin) keyed by draft ID.
- On activation, secrets are copied into the new ecosystem and removed from the draft store.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.database import get_db
from modules.models import (
    User,
    Ecosystem,
    Agent,
    UserEcosystemMembership,
    EcosystemOnboardingDraft,
)
from modules.api.auth import current_active_user
from modules.services.credential_service import UnifiedCredentialService
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


def require_superuser(user: User = Depends(current_active_user)) -> User:
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser access required")
    return user


# ============================================================================
# Pydantic models
# ============================================================================

class LLMProviderDraftInput(BaseModel):
    provider: str = Field(..., description="Provider identifier (data-driven; no hardcoding)")
    api_key: Optional[str] = Field(None, description="Stored as a secret; not persisted in draft payload")
    custom_endpoint: Optional[str] = Field(None, description="Optional custom base URL")
    custom_config: Optional[Dict[str, Any]] = Field(None, description="Optional provider custom config")
    # Model selection for Tier 1 runnable chat
    text_generation_model: Optional[str] = Field(
        None,
        description="Model route/name selected for text_generation capability (stored in ecosystem settings on activation)",
    )


class PrimaryAgentDraftInput(BaseModel):
    name: str
    slug: Optional[str] = None
    instructions: str
    persona: Optional[str] = None
    enabled: bool = True


class JobsDraftInput(BaseModel):
    """
    Optional Job Stack selection for the primary agent.

    Stored as JobTemplate IDs (stable identifiers) and resolved to latest releases on activation.
    """
    primary_agent_job_template_ids: List[int] = Field(default_factory=list)


class EcosystemBasicsDraftInput(BaseModel):
    name: str
    slug: str
    description: Optional[str] = None
    contact_email: Optional[str] = None
    website_url: Optional[str] = None
    logo_url: Optional[str] = None


class EcosystemOnboardingDraftCreate(BaseModel):
    ecosystem: EcosystemBasicsDraftInput
    llm: Optional[LLMProviderDraftInput] = None
    primary_agent: Optional[PrimaryAgentDraftInput] = None
    jobs: Optional[JobsDraftInput] = None


class EcosystemOnboardingDraftPatch(BaseModel):
    ecosystem: Optional[EcosystemBasicsDraftInput] = None
    llm: Optional[LLMProviderDraftInput] = None
    primary_agent: Optional[PrimaryAgentDraftInput] = None
    jobs: Optional[JobsDraftInput] = None
    status: Optional[str] = Field(None, description="Optional status update (draft/validated/cancelled)")


class DraftResponse(BaseModel):
    id: int
    status: str
    payload: Dict[str, Any]
    activated_ecosystem_id: Optional[int] = None


class ValidationIssue(BaseModel):
    code: str
    message: str
    field_path: Optional[str] = None


class ValidateResponse(BaseModel):
    is_ready: bool
    issues: List[ValidationIssue]

class DraftListResponse(BaseModel):
    drafts: List[DraftResponse]


# ============================================================================
# Internal helpers
# ============================================================================

def _draft_secret_component(draft_id: int) -> str:
    return f"onboarding_draft:{draft_id}"


def _store_llm_secret(
    db: Session,
    draft_id: int,
    provider: str,
    api_key: str,
    created_by_user_id: int,
):
    # Store under system-scoped secrets in admin ecosystem
    system_cs = UnifiedCredentialService(db, ecosystem_id=ADMIN_ECOSYSTEM_ID)
    component = _draft_secret_component(draft_id)
    system_cs.set_system_secret(
        component=component,
        secret_name=f"api:{provider}:api_key",
        value=api_key,
        created_by_user_id=created_by_user_id,
    )


def _get_llm_secret(db: Session, draft_id: int, provider: str) -> Optional[str]:
    system_cs = UnifiedCredentialService(db, ecosystem_id=ADMIN_ECOSYSTEM_ID)
    component = _draft_secret_component(draft_id)
    return system_cs.get_system_secret(component=component, secret_name=f"api:{provider}:api_key")


def _delete_llm_secret(db: Session, draft_id: int, provider: str) -> None:
    system_cs = UnifiedCredentialService(db, ecosystem_id=ADMIN_ECOSYSTEM_ID)
    component = _draft_secret_component(draft_id)
    # Delete directly using the secrets provider
    key = system_cs._system_key(component, f"api:{provider}:api_key")
    try:
        system_cs.provider.delete_secret(key)
    except Exception:
        # Best-effort cleanup; don't block activation
        pass


def _normalize_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    # Ensure consistent nested structure
    if not payload:
        return {"ecosystem": {}, "llm": {}, "primary_agent": {}, "jobs": {}}
    payload.setdefault("ecosystem", {})
    payload.setdefault("llm", {})
    payload.setdefault("primary_agent", {})
    payload.setdefault("jobs", {})
    return payload


def _unique_agent_slug(db: Session, ecosystem_id: int, base: str) -> str:
    """Generate a unique agent slug within the global namespace (Agent.slug is unique)."""
    from slugify import slugify

    base_slug = slugify(base) or "agent"
    candidate = base_slug
    counter = 1
    while db.query(Agent).filter(Agent.slug == candidate).first():
        counter += 1
        candidate = f"{base_slug}-{counter}"
    return candidate


def _validate_tier1(db: Session, draft: EcosystemOnboardingDraft) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    payload = _normalize_payload(draft.payload or {})

    eco = payload.get("ecosystem") or {}
    llm = payload.get("llm") or {}
    agent = payload.get("primary_agent") or {}

    # Ecosystem basics
    if not eco.get("name"):
        issues.append(ValidationIssue(code="missing_ecosystem_name", message="Ecosystem name is required", field_path="ecosystem.name"))
    if not eco.get("slug"):
        issues.append(ValidationIssue(code="missing_ecosystem_slug", message="Ecosystem slug is required", field_path="ecosystem.slug"))

    # LLM provider + credentials (Tier1)
    provider = llm.get("provider")
    if not provider:
        issues.append(ValidationIssue(code="missing_llm_provider", message="LLM provider selection is required", field_path="llm.provider"))
    else:
        # API key must exist in draft secrets store
        api_key = _get_llm_secret(db, draft.id, provider)
        if not api_key:
            issues.append(ValidationIssue(code="missing_llm_api_key", message="LLM API key is required", field_path="llm.api_key"))

    # Model selection for runnable chat
    if not llm.get("text_generation_model"):
        issues.append(
            ValidationIssue(
                code="missing_text_generation_model",
                message="Text generation model selection is required for Tier 1",
                field_path="llm.text_generation_model",
            )
        )

    # Primary agent
    if not agent.get("name"):
        issues.append(ValidationIssue(code="missing_primary_agent_name", message="Primary agent name is required", field_path="primary_agent.name"))
    if not agent.get("instructions"):
        issues.append(ValidationIssue(code="missing_primary_agent_instructions", message="Primary agent instructions are required", field_path="primary_agent.instructions"))

    return issues


def _apply_primary_agent_job_stack(
    db: Session,
    ecosystem_id: int,
    agent_id: int,
    requested_template_ids: List[int],
) -> Dict[str, Any]:
    """
    Install the selected jobs into the new ecosystem and assign them to the primary agent.

    If requested_template_ids is empty, we fall back to the minimal system job "runnable-chat"
    (best-effort; if it's not present, this becomes a no-op).
    """
    from modules.models import JobTemplate, JobRelease, JobInstall, AgentJobAssignment

    results: Dict[str, Any] = {"installed": 0, "assigned": 0, "skipped": 0}

    template_ids = list(requested_template_ids or [])
    if not template_ids:
        fallback = (
            db.query(JobTemplate)
            .filter(JobTemplate.owner_ecosystem_id.is_(None))
            .filter(JobTemplate.slug == "runnable-chat")
            .first()
        )
        if fallback:
            template_ids = [fallback.id]

    for idx, template_id in enumerate(template_ids):
        release = (
            db.query(JobRelease)
            .filter(JobRelease.template_id == template_id)
            .order_by(JobRelease.created_at.desc(), JobRelease.id.desc())
            .first()
        )
        if not release:
            results["skipped"] += 1
            continue

        install = (
            db.query(JobInstall)
            .filter_by(ecosystem_id=ecosystem_id, release_id=release.id)
            .first()
        )
        if not install:
            install = JobInstall(
                ecosystem_id=ecosystem_id,
                release_id=release.id,
                status="installed",
                install_config_overrides={},
            )
            db.add(install)
            db.flush()
            results["installed"] += 1

        assignment = (
            db.query(AgentJobAssignment)
            .filter_by(agent_id=agent_id, job_install_id=install.id)
            .first()
        )
        if not assignment:
            assignment = AgentJobAssignment(
                agent_id=agent_id,
                job_install_id=install.id,
                stack_order=idx,
                assignment_overrides={},
            )
            db.add(assignment)
            results["assigned"] += 1
        else:
            assignment.stack_order = idx

    return results


# ============================================================================
# Endpoints
# ============================================================================

@router.post("/ecosystems/draft", response_model=DraftResponse)
def create_ecosystem_draft(
    body: EcosystemOnboardingDraftCreate,
    user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
):
    payload: Dict[str, Any] = {
        "ecosystem": body.ecosystem.model_dump(),
        "llm": body.llm.model_dump(exclude_none=True) if body.llm else {},
        "primary_agent": body.primary_agent.model_dump(exclude_none=True) if body.primary_agent else {},
        "jobs": body.jobs.model_dump(exclude_none=True) if body.jobs else {},
    }

    # Persist secrets outside payload
    if body.llm and body.llm.api_key:
        # We'll create the draft row first so we have an ID, then store the secret
        llm_provider = body.llm.provider
    else:
        llm_provider = None

    draft = EcosystemOnboardingDraft(
        created_by_user_id=user.id,
        status="draft",
        payload=_normalize_payload(payload),
    )
    db.add(draft)
    db.commit()
    db.refresh(draft)

    if body.llm and body.llm.api_key and llm_provider:
        _store_llm_secret(db, draft.id, llm_provider, body.llm.api_key, created_by_user_id=user.id)
        # Ensure api_key is not stored in payload
        draft.payload["llm"].pop("api_key", None)
        flag_modified(draft, "payload")
        db.commit()

    return DraftResponse(
        id=draft.id,
        status=draft.status,
        payload=_normalize_payload(draft.payload or {}),
        activated_ecosystem_id=draft.activated_ecosystem_id,
    )


@router.get("/ecosystems/draft/{draft_id}", response_model=DraftResponse)
def get_ecosystem_draft(
    draft_id: int,
    user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
):
    draft = db.query(EcosystemOnboardingDraft).filter(EcosystemOnboardingDraft.id == draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    return DraftResponse(
        id=draft.id,
        status=draft.status,
        payload=_normalize_payload(draft.payload or {}),
        activated_ecosystem_id=draft.activated_ecosystem_id,
    )


@router.get("/ecosystems/draft", response_model=DraftListResponse)
def list_ecosystem_drafts(
    user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
    status: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
):
    q = db.query(EcosystemOnboardingDraft).order_by(EcosystemOnboardingDraft.created_at.desc())
    if status:
        q = q.filter(EcosystemOnboardingDraft.status == status)
    drafts = q.offset(offset).limit(limit).all()
    return DraftListResponse(
        drafts=[
            DraftResponse(
                id=d.id,
                status=d.status,
                payload=_normalize_payload(d.payload or {}),
                activated_ecosystem_id=d.activated_ecosystem_id,
            )
            for d in drafts
        ]
    )


@router.patch("/ecosystems/draft/{draft_id}", response_model=DraftResponse)
def patch_ecosystem_draft(
    draft_id: int,
    body: EcosystemOnboardingDraftPatch,
    user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
):
    draft = db.query(EcosystemOnboardingDraft).filter(EcosystemOnboardingDraft.id == draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")

    if draft.created_by_user_id != user.id and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Not allowed to edit this draft")

    payload = _normalize_payload(draft.payload or {})

    if body.ecosystem is not None:
        payload["ecosystem"] = body.ecosystem.model_dump()

    if body.primary_agent is not None:
        payload["primary_agent"] = body.primary_agent.model_dump(exclude_none=True)

    if body.llm is not None:
        llm_update = body.llm.model_dump(exclude_none=True)
        # Store secret if provided
        api_key = llm_update.pop("api_key", None)
        provider = llm_update.get("provider") or payload.get("llm", {}).get("provider")
        if api_key and provider:
            _store_llm_secret(db, draft_id, provider, api_key, created_by_user_id=user.id)
        # Merge non-secret fields
        payload["llm"] = {**(payload.get("llm") or {}), **llm_update}

    if body.jobs is not None:
        payload["jobs"] = body.jobs.model_dump(exclude_none=True)

    if body.status is not None:
        # Only allow safe status transitions
        if body.status not in {"draft", "validated", "cancelled"}:
            raise HTTPException(status_code=400, detail="Invalid status")
        draft.status = body.status

    draft.payload = payload
    flag_modified(draft, "payload")
    db.commit()
    db.refresh(draft)

    return DraftResponse(
        id=draft.id,
        status=draft.status,
        payload=_normalize_payload(draft.payload or {}),
        activated_ecosystem_id=draft.activated_ecosystem_id,
    )


@router.post("/ecosystems/draft/{draft_id}/validate", response_model=ValidateResponse)
def validate_ecosystem_draft(
    draft_id: int,
    user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
):
    draft = db.query(EcosystemOnboardingDraft).filter(EcosystemOnboardingDraft.id == draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")

    issues = _validate_tier1(db, draft)
    is_ready = len(issues) == 0

    if is_ready and draft.status == "draft":
        draft.status = "validated"
        db.commit()

    return ValidateResponse(is_ready=is_ready, issues=issues)


@router.post("/ecosystems/draft/{draft_id}/activate")
def activate_ecosystem_draft(
    draft_id: int,
    user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
):
    draft = db.query(EcosystemOnboardingDraft).filter(EcosystemOnboardingDraft.id == draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")

    if draft.status == "activated" and draft.activated_ecosystem_id:
        return {"status": "already_activated", "ecosystem_id": draft.activated_ecosystem_id}

    issues = _validate_tier1(db, draft)
    if issues:
        raise HTTPException(status_code=400, detail={"message": "Draft not ready", "issues": [i.model_dump() for i in issues]})

    payload = _normalize_payload(draft.payload or {})
    eco = payload["ecosystem"]
    llm = payload["llm"]
    agent_payload = payload["primary_agent"]
    jobs_payload = payload.get("jobs") or {}

    provider = llm["provider"]
    api_key = _get_llm_secret(db, draft.id, provider)
    if not api_key:
        raise HTTPException(status_code=400, detail="Missing LLM API key for activation")

    # Create ecosystem + primary agent atomically
    try:
        # Ensure slug uniqueness
        existing = db.query(Ecosystem).filter(Ecosystem.slug == eco["slug"]).first()
        if existing:
            raise HTTPException(status_code=400, detail=f"Ecosystem slug '{eco['slug']}' already exists")

        ecosystem = Ecosystem(
            name=eco["name"],
            slug=eco["slug"],
            description=eco.get("description"),
            contact_email=eco.get("contact_email"),
            website_url=eco.get("website_url"),
            logo_url=eco.get("logo_url"),
            settings={},
            is_active=True,
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)

        # Best-effort: enqueue SEO generation for the new ecosystem (public /discover page).
        try:
            from modules.seo.enqueue import enqueue_seo_generation

            enqueue_seo_generation(
                db,
                ecosystem_id=ecosystem.id,
                subject_type="ecosystem",
                subject_id=ecosystem.id,
                canonical_path=f"/discover/ecosystem/{ecosystem.slug}",
                requested_by_user_id=user.id,
            )
        except Exception:
            # Do not block onboarding on SEO generation
            pass

        # Best-effort: trigger auto-summarization for the new ecosystem
        try:
            from modules.services.summary_trigger_service import trigger_summary_if_needed
            trigger_summary_if_needed(
                db=db,
                subject_type="ecosystem",
                subject_id=ecosystem.id,
                ecosystem_id=ecosystem.id,
                user_id=user.id,
                event="create"
            )
        except Exception:
            # Do not block onboarding on summarization
            pass

        # Membership: creator becomes admin
        membership = UserEcosystemMembership(user_id=user.id, ecosystem_id=ecosystem.id, role="admin")
        db.add(membership)
        db.commit()

        try:
            from modules.services.follow_graph_service import FollowGraphService

            FollowGraphService(db).ensure_default_user_membership_follow_sync(
                user_id=user.id,
                ecosystem_id=ecosystem.id,
                requested_by_user_id=user.id,
            )
        except Exception:
            logger.warning(
                "Failed to bootstrap default ecosystem follow for user_id=%s ecosystem_id=%s",
                user.id,
                ecosystem.id,
                exc_info=True,
            )

        # Store provider config in ecosystem.settings (non-secret)
        provider_configs = ecosystem.settings.get("provider_configs", {}) if ecosystem.settings else {}
        provider_configs[provider] = {
            "is_enabled": True,
            "provider_type": "llm",
            "priority": 1,
            "config_data": {
                # Keep endpoint here; API key is stored via UnifiedCredentialService
                "base_url": llm.get("custom_endpoint"),
            },
        }

        # Capability model configuration (Tier 1: text_generation)
        capability_models = ecosystem.settings.get("capability_models", {}) if ecosystem.settings else {}
        capability_models["text_generation"] = llm.get("text_generation_model")

        default_providers = ecosystem.settings.get("default_providers", {}) if ecosystem.settings else {}
        default_providers["text_generation"] = provider

        ecosystem.settings = ecosystem.settings or {}
        ecosystem.settings["provider_configs"] = provider_configs
        ecosystem.settings["capability_models"] = capability_models
        ecosystem.settings["default_providers"] = default_providers
        flag_modified(ecosystem, "settings")

        # Create primary agent
        agent_slug = _unique_agent_slug(db, ecosystem.id, agent_payload.get("slug") or eco["slug"] or agent_payload["name"])
        agent = Agent(
            slug=agent_slug,
            name=agent_payload["name"],
            persona=agent_payload.get("persona"),
            instructions=agent_payload["instructions"],
            provider=provider,
            model=llm.get("text_generation_model"),
            enabled=bool(agent_payload.get("enabled", True)),
            ecosystem_id=ecosystem.id,
            is_platform_agent=False,
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

        # Trigger consent workflow for onboarding-activated agent
        try:
            from modules.services.agent_lifecycle_service import (
                AgentLifecycleService,
                CreationPathway,
            )
            lifecycle_service = AgentLifecycleService(db)
            lifecycle_service.on_agent_created(
                agent=agent,
                creation_pathway=CreationPathway.ONBOARDING_ACTIVATION,
                initiating_user_id=user.id,
            )
        except Exception as consent_err:
            # Non-fatal - don't block onboarding on consent
            pass

        # Best-effort: enqueue SEO generation for the new primary agent (public /discover page).
        try:
            from modules.seo.enqueue import enqueue_seo_generation

            enqueue_seo_generation(
                db,
                ecosystem_id=ecosystem.id,
                subject_type="agent",
                subject_id=agent.id,
                canonical_path=f"/discover/agent/{agent.slug}",
                requested_by_user_id=user.id,
            )
        except Exception:
            pass

        ecosystem.primary_agent_id = agent.id
        db.commit()

        try:
            from modules.services.follow_graph_service import FollowGraphService

            FollowGraphService(db).ensure_default_agent_follow_sync(
                agent_id=agent.id,
                requested_by_user_id=user.id,
            )
        except Exception:
            logger.warning(
                "Failed to bootstrap default ecosystem follow for onboarding agent_id=%s ecosystem_id=%s",
                agent.id,
                ecosystem.id,
                exc_info=True,
            )

        # Optional Job Stack selection (installs + assigns jobs to primary agent)
        try:
            requested_template_ids = jobs_payload.get("primary_agent_job_template_ids") or []
            if not isinstance(requested_template_ids, list):
                requested_template_ids = []
            job_results = _apply_primary_agent_job_stack(
                db=db,
                ecosystem_id=ecosystem.id,
                agent_id=agent.id,
                requested_template_ids=[int(x) for x in requested_template_ids if isinstance(x, (int, str))],
            )
            db.commit()
            logger.info(
                "Onboarding job stack applied: ecosystem_id=%s agent_id=%s installed=%s assigned=%s skipped=%s",
                ecosystem.id,
                agent.id,
                job_results.get("installed", 0),
                job_results.get("assigned", 0),
                job_results.get("skipped", 0),
            )
        except Exception as e:
            # Best-effort; do not block Tier 1 activation
            db.rollback()
            logger.warning("Failed to apply onboarding job stack for ecosystem_id=%s: %s", ecosystem.id, e)

        # Store tenant LLM credentials in new ecosystem
        tenant_cs = UnifiedCredentialService(db, ecosystem_id=ecosystem.id)
        tenant_cs.set_provider_api_key(provider=provider, api_key=api_key, custom_endpoint=llm.get("custom_endpoint"), custom_config=llm.get("custom_config"))

        # Cleanup draft secret
        _delete_llm_secret(db, draft.id, provider)

        # Mark draft activated
        draft.status = "activated"
        draft.activated_ecosystem_id = ecosystem.id
        db.commit()

        # Activation lifecycle hook — run every per-purpose ecosystem-bootstrap
        # seeder against the new ecosystem (and any others that aren't yet
        # bootstrapped). Idempotent (deterministic task_ids), so existing
        # ecosystems are no-ops. Best-effort: don't fail activation on
        # bootstrap errors.
        try:
            from modules.conversations.bootstrap_orchestrator import (
                bootstrap_active_ecosystems,
            )

            bootstrap_active_ecosystems(db)
        except Exception as boot_err:
            logger.warning(
                "Onboarding activation: bootstrap_active_ecosystems failed for "
                "ecosystem %s: %s — activation succeeded; new ecosystem may "
                "be missing bootstrap tasks until self-heal beat runs.",
                ecosystem.slug,
                boot_err,
                exc_info=True,
            )

        return {"status": "activated", "ecosystem_id": ecosystem.id, "ecosystem_slug": ecosystem.slug, "primary_agent_id": agent.id}

    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to activate ecosystem draft %s: %s", draft_id, e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to activate onboarding draft")


