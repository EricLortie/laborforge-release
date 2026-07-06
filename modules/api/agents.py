# modules/api/agents.py

from typing import Any, List, Dict
from fastapi import APIRouter, Depends, HTTPException, status, Response
from pydantic import BaseModel, Field, ConfigDict, model_validator
from sqlalchemy.orm import Session
import sqlalchemy as sa
from datetime import datetime, timezone, timedelta
from croniter import croniter

from modules.database import Base, engine, get_db, get_db_session, SessionLocal
from modules.models import (
    Agent as AgentModel,
    AgentFork,
    User,
    UserEcosystemMembership,
    Ecosystem,
    AgentJobAssignment,
    JobInstall,
    JobRelease,
    JobTemplate,
)
from modules.api.auth import current_active_user, get_current_superuser
from modules.api.access import require_ecosystem_membership_or_superuser, require_ecosystem_membership
from modules.api.dependencies import build_rest_caller_context, get_current_ecosystem_id
from modules.constants import UserEcosystemRole
from modules.log_handlers_utils import get_logger, performance_logger, EventCategory
from modules.utils.resource_reference import create_resource_reference
from fastapi.encoders import jsonable_encoder
from modules.cache_manager import cache_manager
from modules.agents.voice_profile import normalize_settings_voice_profile
from modules.agents.lifecycle import (
    apply_archive_now,
    apply_cancel_archiving,
    apply_flag_archiving,
    default_lifecycle_restrictions,
)
import os

logger = get_logger(__name__)


def _is_production_environment() -> bool:
    """Check if running in production environment."""
    env = os.getenv("ENVIRONMENT", "development").strip().lower()
    return env not in ("development", "dev", "local", "test", "testing")

from fastapi import Request
from slugify import slugify
from typing import Optional, Dict, Any

router = APIRouter(prefix="/agents", tags=["agents"])


# ---------------------------------------------------------------------------
# Federation Identity (tier 3): did:web document for a federatable agent.
# Public, unauthenticated, resolves did:web:<host>:agents:<slug> at
# /agents/<slug>/did.json. Only listed + publicly-accessible agents are exposed
# (internal/private agents 404 — no leak). See
# docs/architecture/FEDERATION_IDENTITY_STANDARD.md.
# Declared before the authenticated /{agent_id}/* routes; the `/did.json`
# suffix makes the path distinct so there is no collision.
# ---------------------------------------------------------------------------
@router.get("/{slug}/did.json", include_in_schema=False)
async def agent_did_document(slug: str, db: Session = Depends(get_db)):
    from fastapi.responses import JSONResponse

    from modules.federation.identity.did_web import (
        agent_is_federatable,
        build_agent_did_document,
        federation_base_url,
    )

    agent = db.query(AgentModel).filter(AgentModel.slug == slug).first()
    if not agent or not agent_is_federatable(agent):
        raise HTTPException(status_code=404, detail="Agent DID not found")

    doc = build_agent_did_document(base_url=federation_base_url(), slug=slug)
    return JSONResponse(
        content=doc,
        media_type="application/did+json",
        headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "max-age=3600"},
    )


@router.get("/{slug}/credentials/provenance", include_in_schema=False)
async def agent_provenance_credential(slug: str, db: Session = Depends(get_db)):
    """
    LaborForgeAgentProvenanceCredential — the agent's provenance as a signed
    W3C VC (Federation Identity tier 3 / Phase 4): an in-toto statement plus the
    embedded platform-signed manifest as re-verifiable evidence. Public; gated
    to federatable agents. See docs/architecture/FEDERATION_IDENTITY_STANDARD.md.
    """
    from fastapi.responses import JSONResponse

    from modules.federation.identity.did_web import (
        agent_is_federatable,
        federation_base_url,
    )
    from modules.federation.vc.provenance_credential import build_provenance_credential

    agent = db.query(AgentModel).filter(AgentModel.slug == slug).first()
    if not agent or not agent_is_federatable(agent):
        raise HTTPException(status_code=404, detail="Agent provenance not found")

    # The agent's stable DB id is its statusListIndex (revocable via the
    # Bitstring Status List at /.well-known/laborforge/status/revocation).
    vc = build_provenance_credential(
        db, base_url=federation_base_url(), slug=slug, status_index=agent.id
    )
    if vc is None:
        raise HTTPException(status_code=404, detail="No canonical package for agent")
    return JSONResponse(
        content=vc,
        media_type="application/vc+ld+json",
        headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "max-age=600"},
    )


def _resolve_agent_for_read(
    db: Session, agent_id: int, ecosystem_id: int, user: User
) -> AgentModel:
    """Look up an agent for a read endpoint, scoped to the request ecosystem
    (system agents cascade; superusers bypass). 404s on miss to avoid leaking
    existence across tenants."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    agent = db.query(AgentModel).filter(AgentModel.id == agent_id).first()
    if not agent or (
        agent.ecosystem_id != ecosystem_id
        and not getattr(agent, "is_platform_agent", False)
        and not getattr(user, "is_superuser", False)
    ):
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


@router.get("/{agent_id}/modalities")
async def get_agent_modalities(
    agent_id: int,
    conversation_slug: Optional[str] = None,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> Dict[str, Any]:
    """The agent's effective user-facing modalities — declared capability ∩
    runnable tool surface ∩ (optional) active operating mode. Drives the radial
    composer controls and the conversation-start launchpad (chat UX Phase 3).

    Pass ``conversation_slug`` to narrow by that conversation's active mode.
    """
    agent = _resolve_agent_for_read(db, agent_id, ecosystem_id, user)

    conversation = None
    if conversation_slug:
        from modules.models import Conversation

        conversation = (
            db.query(Conversation).filter(Conversation.slug == conversation_slug).first()
        )

    from modules.agents.start_experience import get_agent_start_experience
    from modules.services.agent_modality_service import resolve_agent_modalities

    modalities = resolve_agent_modalities(
        db, agent, ecosystem_id=ecosystem_id, conversation=conversation
    )
    return {
        "agent_id": agent.id,
        "start_experience": get_agent_start_experience(db, agent),
        "modalities": modalities,
    }


@router.get("/{agent_id}/available-modes")
async def get_agent_available_modes(
    agent_id: int,
    include_system: bool = True,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> Dict[str, Any]:
    """Operating modes this agent is permitted to enter: the ecosystem's modes
    plus cascading system modes, filtered by the agent's ``mode_policy``. No
    such per-agent endpoint existed; the launcher needs it to offer modes
    (chat UX Phase 3)."""
    agent = _resolve_agent_for_read(db, agent_id, ecosystem_id, user)

    from sqlalchemy import or_ as _or

    from modules.api.operating_modes import _serialize as _serialize_mode
    from modules.conversations.operating_mode_resolver import (
        default_mode_for_agent,
        is_mode_allowed_for_agent,
    )
    from modules.models import OperatingMode

    q = db.query(OperatingMode)
    if include_system:
        q = q.filter(
            _or(
                OperatingMode.owner_ecosystem_id == ecosystem_id,
                OperatingMode.owner_ecosystem_id.is_(None),
            )
        )
    else:
        q = q.filter(OperatingMode.owner_ecosystem_id == ecosystem_id)
    modes = q.order_by(
        OperatingMode.owner_ecosystem_id.is_(None).desc(), OperatingMode.slug
    ).all()

    allowed = [m for m in modes if is_mode_allowed_for_agent(agent, m.slug)]
    try:
        default_slug = default_mode_for_agent(agent)
    except Exception:
        default_slug = None

    return {
        "agent_id": agent.id,
        "default_mode": default_slug,
        "modes": [_serialize_mode(m) for m in allowed],
        "total": len(allowed),
    }


def _normalize_agent_settings_payload(data: Dict[str, Any]) -> None:
    """Normalize nested agent settings that carry structured contracts."""
    if "settings" not in data or data.get("settings") is None:
        return
    try:
        data["settings"] = normalize_settings_voice_profile(data.get("settings"))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


#  Pydantic Schemas 
class AgentBase(BaseModel):
    name:          str
    email:         str | None     = None  # Agent's email for identity and correspondence
    persona:       str | None     = None
    instructions:  str | None     = None  # Renamed from system_prompt
    model:         str | None     = None
    provider:      str | None     = None
    tools:         Any            = Field(default_factory=list)
    confidence:    float          = 0.85
    memory_scope:  str            = "all"
    enabled:       bool           = True
    is_platform_agent: bool         = False
    ecosystem_id:  int | None     = None
    settings:      dict | None    = None  # Agent settings for UI customization


class AgentCreate(AgentBase):
    """All fields required to create an agent."""


class AgentUpdate(BaseModel):
    """Fields allowed in an update; all optional."""
    name:          str | None     = None
    email:         str | None     = None  # Agent's email for identity and correspondence
    persona:       str | None     = None
    instructions:  str | None     = None
    model:         str | None     = None
    provider:      str | None     = None
    tools:         Any    | None  = None
    confidence:    float  | None  = None
    memory_scope:  str    | None  = None
    enabled:       bool   | None  = None
    is_platform_agent: bool | None  = None
    # IMPORTANT: include nested JSON settings (voice, typing_indicator, etc.)
    settings:      Dict[str, Any] | None = None
    # Focus status - what the agent is currently working on (max 100 chars)
    focus_status:  str | None     = None
    # Response format: controls structured output mode.
    #   "json"  — agent MUST return JSON; native schema enforcement when
    #             the provider supports it (prose fallback otherwise)
    #   "text"  — agent always returns natural language (no JSON)
    #   "auto"  — check settings.use_structured_output (default: off)
    #   null    — same as "auto"
    response_format: str | None   = None


class AgentRead(AgentBase):
    """What we return to the client."""
    id: int
    slug: str
    resource_refs: Optional[Dict[str, Any]] = Field(default_factory=dict)
    display_name: str = Field(default="")  # Always present (aliased from name), default to empty string to avoid validation errors
    job_stack: List[Dict[str, Any]] = Field(default_factory=list)
    # Computed class discriminator: "instinct" (constrained-output reflex/
    # capable agent — see docs/architecture/INSTINCTS.md) or "standard".
    # Derived from settings.instinct so every endpoint that builds an
    # AgentRead gets it for free, regardless of which serialization path
    # constructed the dict.
    agent_class: str = Field(default="standard")

    # Lifecycle fields
    lifecycle_enabled: bool = False
    lifespan_days: Optional[int] = None
    created_at_lifespan: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    archived_flag_set_at: Optional[datetime] = None
    archived_at: Optional[datetime] = None
    lifecycle_status: str = "active"  # active|archiving|archived
    lifecycle_restrictions: Optional[Dict[str, Any]] = None
    days_until_expiration: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="after")
    def _derive_agent_class(self) -> "AgentRead":
        """Derive the class discriminator from settings.instinct.

        Centralised here so list / get / create / update / fork endpoints all
        report the same value without each having to compute it.
        """
        from modules.services.instinct_service import classify_from_fields

        self.agent_class = classify_from_fields(self.settings)
        return self


class FlagArchivingRequest(BaseModel):
    days_until_expiration: int = Field(..., gt=0, le=365)
    restrictions: Optional[Dict[str, Any]] = None  # If omitted, defaults are applied


class ExtendLifespanRequest(BaseModel):
    additional_days: int = Field(..., gt=0, le=365)


class AgentForkRequest(BaseModel):
    # Identity
    name: Optional[str] = None
    slug: Optional[str] = None
    email: Optional[str] = None

    # Core behavior
    persona: Optional[str] = None
    instructions: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    tools: Optional[Any] = None
    confidence: Optional[float] = None
    memory_scope: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None
    enabled: Optional[bool] = None

    # Access policy / discovery fields
    listed: Optional[bool] = None
    featured: Optional[bool] = None
    access_level: Optional[str] = None
    access_config: Optional[Dict[str, Any]] = None
    chat_policy: Optional[str] = None
    chat_rate_limits: Optional[Dict[str, int]] = None
    fork_policy: Optional[str] = None
    embed_policy: Optional[str] = None
    public_description: Optional[str] = None
    tags: Optional[List[str]] = None



def _compute_days_until_expiration(expires_at: Optional[datetime]) -> Optional[int]:
    if not expires_at:
        return None
    try:
        now = datetime.now(timezone.utc)
        delta = expires_at - now
        return int(delta.total_seconds() // 86400)
    except Exception:
        return None


def _lifecycle_fields_for_response(agent: AgentModel) -> Dict[str, Any]:
    expires_at = getattr(agent, "expires_at", None)
    return {
        "lifecycle_enabled": bool(getattr(agent, "lifecycle_enabled", False)),
        "lifespan_days": getattr(agent, "lifespan_days", None),
        "created_at_lifespan": getattr(agent, "created_at_lifespan", None),
        "expires_at": expires_at,
        "archived_flag_set_at": getattr(agent, "archived_flag_set_at", None),
        "archived_at": getattr(agent, "archived_at", None),
        "lifecycle_status": getattr(agent, "lifecycle_status", None) or "active",
        "lifecycle_restrictions": getattr(agent, "lifecycle_restrictions", None),
        "days_until_expiration": _compute_days_until_expiration(expires_at),
    }


def _load_job_stack_summaries_for_agents(db: Session, agent_ids: List[int]) -> Dict[int, List[Dict[str, Any]]]:
    """
    Load job stack summaries for a set of agents in one query (avoid N+1).
    Returns mapping agent_id -> list of stack items (ordered).
    """
    if not agent_ids:
        return {}

    def _merge_scheduled_tasks(base: Any, override: Any) -> List[Dict[str, Any]]:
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

        out_list: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for k in order:
            if k in seen:
                continue
            seen.add(k)
            v = by_key.get(k)
            if isinstance(v, dict):
                out_list.append(v)
        return out_list

    def _compute_next_run_at_iso(cadence: Any, *, now: datetime) -> Optional[str]:
        if not isinstance(cadence, dict):
            return None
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

    rows = (
        db.query(
            AgentJobAssignment.agent_id,
            AgentJobAssignment.stack_order,
            AgentJobAssignment.job_install_id,
            JobInstall.install_config_overrides,
            JobTemplate.slug.label("job_slug"),
            JobTemplate.display_name.label("job_display_name"),
            JobTemplate.description.label("job_description"),
            JobRelease.version.label("job_version"),
            JobRelease.manifest_json,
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
        .all()
    )

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)

    out: Dict[int, List[Dict[str, Any]]] = {}
    for r in rows:
        # Compute schedule summaries for this job install (counts + next run).
        total_sched = 0
        enabled_sched = 0
        next_run_at: Optional[str] = None
        try:
            manifest = r.manifest_json if isinstance(r.manifest_json, dict) else {}
            base_sched = manifest.get("scheduled_tasks") if isinstance(manifest.get("scheduled_tasks"), list) else []
            overrides = r.install_config_overrides if isinstance(r.install_config_overrides, dict) else {}
            override_sched = overrides.get("scheduled_tasks")
            merged = _merge_scheduled_tasks(base_sched, override_sched)
            total_sched = len([x for x in merged if isinstance(x, dict) and str(x.get("key") or "").strip()])
            for item in merged:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("key") or "").strip()
                if not key:
                    continue
                enabled = bool(item.get("enabled", True))
                if not enabled:
                    continue
                enabled_sched += 1
                cadence = item.get("cadence") if isinstance(item.get("cadence"), dict) else {}
                cand = _compute_next_run_at_iso(cadence, now=now)
                if isinstance(cand, str) and cand:
                    if next_run_at is None or cand < next_run_at:
                        next_run_at = cand
        except Exception:
            total_sched = 0
            enabled_sched = 0
            next_run_at = None

        out.setdefault(int(r.agent_id), []).append(
            {
                "job_install_id": int(r.job_install_id),
                "stack_order": int(r.stack_order or 0),
                "job_slug": str(r.job_slug),
                "job_display_name": str(r.job_display_name),
                "job_version": str(r.job_version) if r.job_version is not None else None,
                "job_description": str(r.job_description) if r.job_description is not None else None,
                "scheduled_tasks_total_count": int(total_sched),
                "scheduled_tasks_enabled_count": int(enabled_sched),
                "next_scheduled_run_at": next_run_at,
            }
        )
    return out


def _generate_unique_slug(db: Session, base: str) -> str:
    """Globally-unique agent slug using the name+hash model (see
    ``generate_agent_slug``). Replaces the old -1/-2 counter, which produced an
    ecosystem-local candidate that then collided against ``Agent.slug``'s GLOBAL
    unique constraint — silently blocking a second tenant from a shared name."""
    from modules.models import Agent as AgentModel
    from modules.utils.slug_generator import generate_unique_agent_slug
    return generate_unique_agent_slug(
        lambda s: db.query(AgentModel).filter(AgentModel.slug == s).first() is not None,
        base,
    )

def _enrich_agent_response(agent: AgentModel, db: Session, ecosystem_slug: Optional[str] = None) -> Dict[str, Any]:
    """
    Enrich agent response with resource references.
    
    Args:
        agent: Agent model instance
        db: Database session
        ecosystem_slug: Ecosystem slug (will be fetched if not provided)
        
    Returns:
        Dictionary with resource_refs and display_name
    """
    # Get ecosystem slug if not provided
    if not ecosystem_slug and agent.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
        if ecosystem:
            ecosystem_slug = ecosystem.slug
    
    # Create resource references
    agent_ref = create_resource_reference(
        "agent",
        agent.id,
        db,
        ecosystem_slug=ecosystem_slug,
        display_name=agent.name,
        slug=agent.slug
    )
    
    ecosystem_ref = None
    if agent.ecosystem_id:
        ecosystem_ref = create_resource_reference(
            "ecosystem",
            agent.ecosystem_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    
    # Build resource_refs dict
    resource_refs = {}
    if agent_ref:
        resource_refs["agent"] = agent_ref.to_dict()
    if ecosystem_ref:
        resource_refs["ecosystem"] = ecosystem_ref.to_dict()
    
    return {
        "resource_refs": resource_refs,
        "display_name": agent.name  # Always present
    }

def _serialize_agent_for_read(
    agent: AgentModel,
    db: Session,
    ecosystem_slug: Optional[str] = None,
    *,
    include_focus_status: bool = True,
    include_job_stack: bool = True,
) -> AgentRead:
    """Build an `AgentRead` response via `AgentSnapshot` + per-request enrichment.

    Replaces the hand-rolled `agent_dict = {...}` blocks that previously
    appeared at every single-agent endpoint. The snapshot supplies the
    canonical stored fields (slug, name, persona, instructions, model,
    provider, tools, confidence, memory_scope, enabled, is_platform_agent,
    ecosystem_id, settings); the caller-side enrichment here adds:

    - `id` (PK, from the Agent handle — not part of the snapshot schema)
    - `focus_status` (operational state)
    - `job_stack` (derived from job assignments, batched-aware loader)
    - `lifecycle_*` fields (from `_lifecycle_fields_for_response`)
    - `resource_refs` + `display_name` (from `_enrich_agent_response`)

    All four single-agent endpoints (`get` / `get_by_slug` / `create` /
    `update`) call this. The list endpoint and lifecycle/fork endpoints
    are tracked as Stage 2.5 follow-ups — the list endpoint's batched
    enrichment shape doesn't fit a per-agent helper without losing the
    N+1 protection, and that deserves its own design pass.
    """
    from modules.snapshots import AgentSnapshot

    snap = AgentSnapshot.build_minimal(db, agent)
    agent_dict = snap.to_authenticated_api()

    # ID is the PK; the snapshot deliberately doesn't carry it (PKs are
    # not part of the SNAPSHOT_FIELDS schema). Add it from the handle.
    agent_dict["id"] = agent.id

    # Lifecycle fields (lifecycle_enabled / expires_at / archived_at etc.)
    agent_dict.update(_lifecycle_fields_for_response(agent))

    # Resource refs + display_name (handles ecosystem_slug lookup if not provided)
    agent_dict.update(_enrich_agent_response(agent, db, ecosystem_slug))

    # Operational state (not stored on the snapshot)
    if include_focus_status:
        agent_dict["focus_status"] = (
            agent.focus_status if hasattr(agent, "focus_status") else None
        )

    # Job stack (derived from job assignments; uses the batched loader so
    # this stays efficient even when called per-agent because the loader
    # caches in the session)
    if include_job_stack:
        agent_dict["job_stack"] = _load_job_stack_summaries_for_agents(
            db, [agent.id]
        ).get(agent.id, [])

    # Display name fallback (always present)
    if not agent_dict.get("display_name"):
        agent_dict["display_name"] = agent.name

    return AgentRead(**agent_dict)


# --- Ecosystem-aware CRUD Endpoints ---
@router.get(
    "",
    response_model=List[AgentRead],
    summary="List all agents in the current ecosystem",
)
def list_agents(
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    include_archived: bool = False,
):
    # Check if user is superuser - they can access any ecosystem
    if user.is_superuser:
        # Superusers can access any ecosystem
        pass
    else:
        # Regular users need explicit membership
        require_ecosystem_membership(db, user, ecosystem_id)

    # Cached agent list with stampede prevention.
    cache_key = None
    lock_key = None
    lock_acquired = False
    try:
        cache_key = cache_manager.build_key(
            "api",
            "agents",
            "v1",
            "list",
            "eco",
            str(ecosystem_id),
            "archived",
            "1" if include_archived else "0",
        )
        cached = cache_manager.get_json(cache_key)
        if cached is not None:
            return cached

        # Prevent cache stampede with distributed lock
        lock_key = f"lock:{cache_key}"
        lock_acquired = cache_manager.redis_client.set(lock_key, "1", nx=True, ex=30)

        if not lock_acquired:
            # Another worker is building cache, wait briefly and retry
            import time
            time.sleep(0.1)
            cached = cache_manager.get_json(cache_key)
            if cached is not None:
                return cached
            # Fall through to rebuild if still missing
    except Exception:
        cache_key = None
        lock_key = None
    
    # Convergence: the system-agent cascade lives in AgentService now.
    # Tenant rosters get their own agents + admin's system agents (minus
    # the Admin Agent itself), with archived rows hidden by default.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md (read paths
    # converge alongside write paths to keep cascade rules in one place).
    from modules.services.entity_management import AgentService
    from modules.models import Ecosystem

    agent_service = AgentService(
        db=db,
        ecosystem_id=ecosystem_id,
        user_id=user.id,
        caller=build_rest_caller_context(user, ecosystem_id),
    )
    all_agents = agent_service.list_for_ecosystem(
        include_archived=include_archived,
    )

    # Get ecosystem slug for enrichment
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None
    
    # Load job stack summaries for all agents in a single query
    job_stack_by_agent_id = _load_job_stack_summaries_for_agents(db, [a.id for a in all_agents])

    # Enrich each agent with resource references
    enriched_agents = []
    for agent in all_agents:
        try:
            enrichment = _enrich_agent_response(agent, db, ecosystem_slug)
            # Convert to dict first, then add enrichment before validation
            # Use direct attribute access - Agent model has all these fields
            # Get focus status
            focus_status_text = agent.focus_status if hasattr(agent, 'focus_status') else None
            
            agent_dict = {
                "id": agent.id,
                "slug": agent.slug,
                "name": agent.name,
                "email": agent.email,
                "persona": agent.persona,
                "instructions": agent.instructions,
                "model": agent.model,
                "provider": agent.provider,
                "tools": agent.tools if agent.tools is not None else [],
                "confidence": agent.confidence,
                "memory_scope": agent.memory_scope,
                "enabled": agent.enabled,
                "is_platform_agent": agent.is_platform_agent,
                "ecosystem_id": agent.ecosystem_id,
                "settings": agent.settings if hasattr(agent, 'settings') else None,
                "focus_status": focus_status_text,
                "job_stack": job_stack_by_agent_id.get(agent.id, []),
            }
            agent_dict.update(_lifecycle_fields_for_response(agent))
            # Add enrichment (resource_refs and display_name)
            agent_dict.update(enrichment)
            # Ensure display_name is always present
            if "display_name" not in agent_dict or not agent_dict["display_name"]:
                agent_dict["display_name"] = agent.name
            enriched_agents.append(AgentRead(**agent_dict))
        except Exception as e:
            import traceback
            error_details = str(e)
            if hasattr(e, 'errors'):
                # Pydantic validation error
                error_details = f"ValidationError: {e.errors()}"
            logger.error(
                f"Error enriching agent {agent.id} ({agent.name}): {error_details}\n"
                f"Traceback: {traceback.format_exc()}"
            )
            # Skip this agent on error
            continue
    
    try:
        if cache_key:
            cache_manager.set_json(cache_key, jsonable_encoder(enriched_agents), ttl=300)  # 5 min (was 15s)
    except Exception:
        pass
    finally:
        # Release the lock if we acquired it
        if lock_acquired and lock_key:
            try:
                cache_manager.redis_client.delete(lock_key)
            except Exception:
                pass

    return enriched_agents

@router.post(
    "",
    response_model=AgentRead,
    status_code=status.HTTP_200_OK,
    summary="Create a new agent in the current ecosystem",
)
def create_agent(
    payload: AgentCreate,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Create a new agent in the ecosystem.

    LOGICAL SECTIONS (189 lines):
    1. Feature Flag Checks (lines ~561-593) - Validate creation enabled, limits
    2. Authorization (lines ~595-601) - Verify user permissions
    3. Model Normalization (lines ~603-659) - Provider detection, model cleanup
    4. Agent Creation & Persistence (lines ~661-669) - Create and commit
    5. SEO Generation (lines ~671-686) - Enqueue public agent SEO
    6. Cache Invalidation (lines ~688-692) - Clear agent list cache
    7. Check-in Task Sync (lines ~694-704) - Sync scheduled check-ins
    8. Response Building (lines ~706-740) - Build enriched response
    """
    # =============================================================
    # SECTION 1: FEATURE FLAG CHECKS
    # Validate agent creation is enabled and within limits
    # =============================================================
    from modules.cascading_config import CascadingConfigManager
    from sqlalchemy import func

    # Check feature flags for agent creation
    cfg = CascadingConfigManager(db)
    flags, _, _ = cfg.get_feature_flags(ecosystem_id)
    agent_flags = flags.get('agent_management', {})

    # Check if agent creation is enabled
    if not agent_flags.get('creation_enabled', True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Agent creation is currently disabled for this ecosystem."
        )

    # Check if membership is required
    require_membership = agent_flags.get('require_membership', True)
    if require_membership and not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    elif not user.is_superuser:
        # Even without require_membership, still check basic access
        require_ecosystem_membership(db, user, ecosystem_id)

    # Check max agents per ecosystem (feature flag)
    max_agents = agent_flags.get('max_agents_per_ecosystem', 0)
    if max_agents > 0:
        current_agent_count = db.query(func.count(AgentModel.id)).filter(
            AgentModel.ecosystem_id == ecosystem_id,
            AgentModel.archived_at.is_(None)  # Don't count archived agents
        ).scalar() or 0

        if current_agent_count >= max_agents:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This ecosystem has reached the maximum number of agents ({max_agents})."
            )

    # Check subscription-based agent limit
    try:
        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService
        enforcement = SubscriptionEnforcementService(db, ecosystem_id)
        allowed, reason = enforcement.check_can_create_agent()
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=f"Agent limit reached: {reason}"
            )
    except ImportError:
        # Subscription service not available, skip check
        pass

    # =============================================================
    # SECTION 2: AUTHORIZATION
    # Verify user has permission to create agents
    # =============================================================
    # Check if user is superuser - they can create agents in any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    data = payload.model_dump()
    # Ensure we don't pass duplicate ecosystem_id
    data.pop("ecosystem_id", None)
    _normalize_agent_settings_payload(data)

    # =============================================================
    # SECTION 3: MODEL NORMALIZATION
    # Detect provider and normalize model name format
    # =============================================================
    # Normalize model name (strip Gemini's models/ prefix)
    if 'model' in data and isinstance(data['model'], str) and data['model'].startswith('models/'):
        create_logger = get_logger(__name__)
        create_logger.info(f"GEMINI NORMALIZATION (CREATE): Stripping 'models/' prefix from: {data['model']}")
        data['model'] = data['model'][7:]
        create_logger.info(f"GEMINI NORMALIZATION (CREATE): Model is now: {data['model']}")
    
    # Debug logging for agent creation
    if 'model' in data:
        create_logger = get_logger(__name__)
        create_logger.info("AGENT CREATE DEBUG: Creating new agent")
        create_logger.info("AGENT CREATE DEBUG: Model value: '%s'", data.get("model"))
        create_logger.info("AGENT CREATE DEBUG: Provider: '%s'", data.get("provider", "not provided"))
        create_logger.info("AGENT CREATE DEBUG: Full data: %s", data)
    
    # Normalize provider/model using ProviderDetector if model is provided
    if 'model' in data and data.get('model'):
        try:
            from modules.providers.provider_detector import ProviderDetector
            from modules.services.model_name_parser import ModelNameParser
            from modules.cascading_config import CascadingConfigManager
            
            model_val = data.get('model') or ''
            provider_val = data.get('provider') or ''
            
            # Get ecosystem settings for provider detection
            config_manager = CascadingConfigManager()
            ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
            
            # Detect hosting provider and normalize model
            # For agents, we use "text_generation" as the capability (agents are primarily text-based)
            hosting_provider, normalized_model = ProviderDetector.detect_hosting_provider(
                model_val,
                ecosystem_settings,
                "text_generation"
            )
            
            if hosting_provider and normalized_model:
                # Use detected hosting provider and normalized model
                data['provider'] = provider_val or hosting_provider
                data['model'] = normalized_model.lstrip('/')
                if data['model'].startswith('models/'):
                    data['model'] = data['model'][7:]
                
                create_logger.info(
                    f"Detected hosting provider '{data['provider']}' for agent model '{model_val}'. "
                    f"Normalized to: {data['model']}"
                )
            else:
                # Fallback to simple parsing if detector fails
                parsed_provider, parsed_model = ModelNameParser.parse_provider_model(model_val)
                data['provider'] = provider_val or parsed_provider
                data['model'] = parsed_model.lstrip('/')
                if data['model'].startswith('models/'):
                    data['model'] = data['model'][7:]
        except Exception as e:
            create_logger.warning(f"Provider detection failed during agent creation: {e}, using provided values")

    # =============================================================
    # SECTION 4: AGENT CREATION & PERSISTENCE
    # Convergence: route through AgentService.create(). The service
    # validates uniqueness, normalizes model/provider, fires the consent
    # workflow with CreationPathway.API_CREATE, and runs the post-create
    # hooks (FollowGraph bootstrap, SEO enqueue, agent-list + A2A card
    # cache invalidation, check-in task sync). Upstream validation +
    # provider-detection still runs before we get here.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    # =============================================================
    from modules.services.agent_lifecycle_service import CreationPathway
    from modules.services.entity_management import AgentService

    # Ensure a slug exists so the service doesn't have to re-derive one
    # against ecosystem-scoped Agent.query (the API path historically
    # owned this; preserved for backwards compat of the response shape).
    provided_slug = data.get("slug")
    if not provided_slug or not isinstance(provided_slug, str):
        data["slug"] = _generate_unique_slug(db, data.get("name") or "agent")

    service = AgentService(
        db=db,
        ecosystem_id=ecosystem_id,
        user_id=user.id,
        caller=build_rest_caller_context(user, ecosystem_id),
    )
    create_result = service.create(
        creation_pathway=CreationPathway.API_CREATE,
        trigger_consent_workflow=True,
        **data,
    )
    if not create_result.success or create_result.entity is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=create_result.error or "Failed to create agent",
        )
    agent = create_result.entity

    # Note: AgentService._trigger_consent_workflow already enqueues
    # initiate_agent_onboarding.delay(...) when a consent record is
    # created. The API does not re-queue here.

    # =============================================================
    # SECTION 8: RESPONSE BUILDING
    # Build enriched response via the shared snapshot-backed serializer.
    # See `_serialize_agent_for_read` for the field shape contract.
    # =============================================================
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None

    # NOTE: this site historically did NOT load job_stack (the create flow
    # has no assignments yet); preserved by passing `include_job_stack=False`.
    return _serialize_agent_for_read(
        agent, db, ecosystem_slug,
        include_job_stack=False,
    )

@router.get(
    "/{agent_id}",
    response_model=AgentRead,
    summary="Get a single agent by ID (ecosystem-aware)",
)
def get_agent(
    agent_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    agent = db.get(AgentModel, agent_id)
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found",
        )
    
    # For non-superusers, check ecosystem membership
    if not user.is_superuser and agent.ecosystem_id != ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in this ecosystem",
        )
    
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None

    return _serialize_agent_for_read(agent, db, ecosystem_slug)

@router.get(
    "/slug/{agent_slug}",
    response_model=AgentRead,
    summary="Get a single agent by slug (ecosystem-aware)",
)
def get_agent_by_slug(
    agent_slug: str,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Convergence: cascade lookup (current ecosystem -> admin's system
    # agents) lives in AgentService.find_by_slug_with_system_cascade.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    from modules.services.entity_management import AgentService

    agent_service = AgentService(
        db=db,
        ecosystem_id=ecosystem_id,
        user_id=user.id,
        caller=build_rest_caller_context(user, ecosystem_id),
    )
    agent = agent_service.find_by_slug_with_system_cascade(
        agent_slug,
        include_system=not user.is_superuser,
    )

    # Superuser-only fallback: search across ALL ecosystems. This is
    # an escape hatch for cross-tenant admin work and stays at the API
    # because it's an authn-scoped privilege (the service exposes
    # cascade-only semantics, not "ignore tenancy").
    if not agent and user.is_superuser:
        agent = db.query(AgentModel).filter(AgentModel.slug == agent_slug).first()

    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent with slug '{agent_slug}' not found",
        )

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None

    return _serialize_agent_for_read(agent, db, ecosystem_slug)

@router.put(
    "/id/{agent_id}",
    response_model=AgentRead,
    summary="Update an existing agent (ecosystem-aware)",
)
def update_agent(
    agent_id: int,
    payload: AgentUpdate,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Update an agent by ID.

    LOGICAL SECTIONS (417 lines):
    1. Authorization & Agent Lookup (lines ~898-936) - Verify permissions, find agent
    2. Provider/Model Normalization - Pass 1 (lines ~940-1027) - Detect hosting provider
    3. Settings Merge - Pass 1 (lines ~1029-1038) - Shallow merge with existing
    4. Provider/Model Normalization - Pass 2 (lines ~1040-1133) - Secondary normalization
    5. Settings Merge - Pass 2 (lines ~1135-1143) - Secondary merge
    6. Update Data Logging (lines ~1145-1177) - Debug logging for update payload
    7. Apply Updates to Agent (lines ~1178-1206) - Set attributes on model
    8. Pre-Commit State Logging (lines ~1208-1213) - Log state before commit
    9. Commit & Verification (lines ~1215-1285) - Transaction commit and verify
    10. Error Handling & Rollback (lines ~1288-1301) - Rollback on failure
    """
    # =============================================================
    # SECTION 1: AUTHORIZATION & AGENT LOOKUP
    # Verify user permissions and find the target agent
    # =============================================================
    # MANDATORY: Log function entry
    logger = get_logger(__name__)

    logger.info("AGENT UPDATE ENTRY: update_agent called", {
        "agent_id": agent_id,
        "ecosystem_id": ecosystem_id,
        "user_id": user.id,
        "is_superuser": user.is_superuser,
        "function": "update_agent"
    }, category=EventCategory.SYSTEM)

    # Check if user is superuser - they can update agents in any ecosystem
    if not user.is_superuser:
        logger.debug("Checking ecosystem membership for user %s in ecosystem %s", user.id, ecosystem_id)
        require_ecosystem_membership(db, user, ecosystem_id)

    logger.info("AGENT LOOKUP: Looking up agent by ID %s", agent_id)
    agent = db.get(AgentModel, agent_id)
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found",
        )
    
    # For non-superusers, check ecosystem membership
    if not user.is_superuser and agent.ecosystem_id != ecosystem_id:
        logger.error("AGENT ACCESS DENIED: Agent not in user's ecosystem", {
            "agent_id": agent_id,
            "agent_ecosystem_id": agent.ecosystem_id,
            "user_ecosystem_id": ecosystem_id,
            "user_id": user.id,
            "is_superuser": user.is_superuser
        })
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in this ecosystem",
        )

    logger.info(f"AGENT FOUND: Found agent '{agent.name}' (ID: {agent.id}) for update")

    update_data = payload.model_dump(exclude_unset=True)
    _normalize_agent_settings_payload(update_data)

    # =============================================================
    # SECTIONS 2-5 -> AgentService.update
    # Provider/model normalization (was 2 redundant passes), voice
    # normalization (also 2 passes), and the shallow settings merge
    # all live inside AgentService.update now. Every door (REST / MCP /
    # Seeder / Importer) shares the same normalization spine.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    # =============================================================

    # =============================================================
    # SECTION 6: UPDATE DATA LOGGING
    # Debug logging for update payload inspection
    # =============================================================
    # MANDATORY: Log what data we're actually trying to update
    logger.info("AGENT UPDATE DATA: Received update_data from payload", {
        "agent_id": agent_id,
        "agent_name": agent.name,
        "ecosystem_id": ecosystem_id,
        "update_data_keys": list(update_data.keys()),
        "update_data": update_data,
        "function": "update_agent"
    })

    # Log settings field specifically if present
    if 'settings' in update_data:
        logger.info("AGENT UPDATE DATA: Settings field in update_data: %s", update_data.get("settings"))
        typing_indicator = update_data['settings'].get('typing_indicator', {}).get('style', 'NOT FOUND')
        logger.info("AGENT UPDATE DATA: Typing indicator in settings: %s", typing_indicator)

        # Log voice settings specifically
        if 'voice' in update_data['settings']:
            voice_settings = update_data['settings']['voice']
            logger.info("AGENT UPDATE DATA: Voice settings: %s", voice_settings)
            if isinstance(voice_settings, dict):
                logger.info("AGENT UPDATE DATA: Voice provider: %s", voice_settings.get("provider", "NOT FOUND"))
                logger.info("AGENT UPDATE DATA: Voice model: %s", voice_settings.get("model", "NOT FOUND"))
                logger.info("AGENT UPDATE DATA: Voice ID: %s", voice_settings.get("voice_id", "NOT FOUND"))

    # Model-specific logging (but do not gate saving on model presence)
    if 'model' in update_data:
        model_logger = get_logger(__name__)
        model_logger.info("AGENT SAVE DEBUG: Agent %s model update", agent_id)
        model_logger.info("AGENT SAVE DEBUG: Original model value: '%s'", update_data.get("model"))
        model_logger.info("AGENT SAVE DEBUG: Provider: '%s'", update_data.get("provider", "not provided"))
        model_logger.info("AGENT SAVE DEBUG: Full update_data: %s", update_data)

    # =============================================================
    # SECTION 7: APPLY UPDATES TO AGENT
    # Set attributes on agent model and flag modified fields
    # =============================================================
    # Handle focus_status separately - it's stored in FocusStatus table, not Agent model
    if 'focus_status' in update_data:
        focus_status_text = update_data.pop('focus_status')
        if focus_status_text is not None:
            from modules.models import FocusStatus
            try:
                if isinstance(focus_status_text, str) and focus_status_text.strip():
                    status_text = focus_status_text.strip()[:100]
                    existing_focus = (
                        db.query(FocusStatus)
                        .filter(
                            FocusStatus.entity_type == "agent",
                            FocusStatus.entity_id == agent.id,
                        )
                        .first()
                    )
                    if existing_focus:
                        existing_focus.status_text = status_text
                        logger.info(f"Updated focus status for agent {agent.name}: {status_text}")
                    else:
                        db.add(
                            FocusStatus(
                                entity_type="agent",
                                entity_id=agent.id,
                                status_text=status_text,
                            )
                        )
                        logger.info(f"Created focus status for agent {agent.name}: {status_text}")
                elif focus_status_text == '' or focus_status_text is None:
                    # Clear focus status if empty string or None
                    existing_focus = (
                        db.query(FocusStatus)
                        .filter(
                            FocusStatus.entity_type == "agent",
                            FocusStatus.entity_id == agent.id,
                        )
                        .first()
                    )
                    if existing_focus:
                        db.delete(existing_focus)
                        logger.info(f"Cleared focus status for agent {agent.name}")
            except Exception as focus_err:
                logger.warning(f"Failed to update focus status for agent {agent.name}: {focus_err}")

    # =============================================================
    # SECTIONS 7-9 -> AgentService.update
    # The apply-updates loop, commit, refresh, and version snapshot
    # all live inside AgentService.update. The service runs with the
    # caller's ecosystem context, so the agent.ecosystem_id check
    # there mirrors the 404 contract enforced at line 966 above.
    #
    # Side effects that stay at the API (they need actor/HTTP context
    # or coordinate other entities the service doesn't own):
    #   * old_settings capture + settings-change audit logging
    #   * focus_status side-table write (handled above)
    #   * sync_checkin_tasks_for_agent (scheduler resync)
    #   * agent-list cache + A2A card cache invalidation
    # =============================================================
    old_settings = (
        dict(agent.settings) if isinstance(agent.settings, dict) else None
    )

    from modules.services.entity_management import AgentService

    agent_service = AgentService(
        db=db,
        ecosystem_id=agent.ecosystem_id,
        user_id=user.id,
        caller=build_rest_caller_context(user, ecosystem_id),
    )
    update_result = agent_service.update(agent_id=agent.id, **update_data)
    if not update_result.success:
        logger.error("AGENT UPDATE FAILED: %s", update_result.error)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=update_result.error or "Failed to update agent",
        )

    # The service committed and refreshed; pick up the refreshed row.
    agent = update_result.entity

    # Settings-change audit logging stays at the API. The service does
    # version snapshots; this is the per-key delta log on top of it.
    try:
        from modules.services.auto_versioning import log_settings_changes
        from modules.services.entity_management.base import run_async_safe

        if 'settings' in update_data and old_settings is not None:
            new_settings = agent.settings if isinstance(agent.settings, dict) else {}
            run_async_safe(
                log_settings_changes(
                    db=db,
                    entity_type="agent",
                    entity_id=agent.id,
                    old_settings=old_settings,
                    new_settings=new_settings,
                    user_id=user.id,
                )
            )
    except Exception as audit_err:
        logger.warning(f"Settings-change audit logging skipped for agent {agent.id}: {audit_err}")

    # Sync check-in task if agent enabled status or checkin_enabled setting changed
    try:
        from modules.scheduler.agent_checkin_manager import sync_checkin_tasks_for_agent
        sync_result = sync_checkin_tasks_for_agent(agent.id, db)
        if sync_result.get("success"):
            logger.debug(f"Synced check-in task for agent {agent.id}: {sync_result.get('action')}")
    except Exception as e:
        # Don't fail agent update if check-in sync fails
        logger.warning(f"Failed to sync check-in task for agent {agent.id}: {e}")

    # Invalidate ecosystem agent list cache (best-effort)
    try:
        cache_manager.delete(cache_manager.build_key("api", "agents", "v1", "list", "eco", str(ecosystem_id)))
    except Exception:
        pass

    # Invalidate A2A Agent Card cache (async task for non-blocking)
    try:
        from modules.tasks.a2a_tasks import invalidate_agent_card_cache
        invalidate_agent_card_cache.delay(ecosystem_id=ecosystem_id)
    except Exception:
        pass

    return agent

@router.put(
    "/slug/{agent_slug}",
    response_model=AgentRead,
    summary="Update an existing agent by slug (ecosystem-aware)",
)
def update_agent_by_slug(
    agent_slug: str,
    payload: AgentUpdate,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # MANDATORY: Log function entry
    logger = get_logger(__name__)
    
    # CRITICAL: This should ALWAYS appear if the route is called
    print("=" * 80)
    print("🔵 CRITICAL: update_agent_by_slug FUNCTION CALLED!")
    print(f"🔵 CRITICAL: agent_slug = {agent_slug}")
    print(f"🔵 CRITICAL: ecosystem_id = {ecosystem_id}")
    print(f"🔵 CRITICAL: user_id = {user.id}")
    print("=" * 80)
    import sys
    sys.stdout.flush()

    # Add basic logging that will definitely show up
    print(f"🔵 AGENT UPDATE ENTRY: update_agent_by_slug called with slug={agent_slug}, ecosystem_id={ecosystem_id}, user_id={user.id}")
    print(f"🔵 VOICE DEBUG: This is the slug-based update function that should handle voice settings")
    print(f"🔵 VOICE DEBUG: PUT request received at /api/agents/slug/{agent_slug}")
    
    # Force flush to ensure logs appear immediately
    import sys
    sys.stdout.flush()
    logger.info(f"🔵 AGENT UPDATE ENTRY: update_agent_by_slug called with slug={agent_slug}, ecosystem_id={ecosystem_id}, user_id={user.id}", {
        "agent_slug": agent_slug,
        "ecosystem_id": ecosystem_id,
        "user_id": user.id,
        "is_superuser": user.is_superuser,
        "function": "update_agent_by_slug"
    }, category=EventCategory.SYSTEM)

    # Check if user is superuser - they can update agents in any ecosystem
    if not user.is_superuser:
        logger.debug(f"🔍 Checking ecosystem membership for user {user.id} in ecosystem {ecosystem_id}")
        require_ecosystem_membership(db, user, ecosystem_id)

    # Convergence: cascade lookup (current ecosystem -> admin's system
    # agents) lives in AgentService.find_by_slug_with_system_cascade.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    logger.info(f"🔍 AGENT LOOKUP: Searching for agent '{agent_slug}' in ecosystem {ecosystem_id}")
    from modules.services.entity_management import AgentService

    lookup_service = AgentService(
        db=db,
        ecosystem_id=ecosystem_id,
        user_id=user.id,
        caller=build_rest_caller_context(user, ecosystem_id),
    )
    agent = lookup_service.find_by_slug_with_system_cascade(
        agent_slug,
        include_system=not user.is_superuser,
    )

    # Superuser-only escape hatch: search across ALL ecosystems. Stays
    # at the API because it's an authn-scoped privilege the service
    # deliberately doesn't expose.
    if not agent and user.is_superuser:
        logger.info(f"🔍 AGENT LOOKUP: Superuser searching across all ecosystems")
        agent = db.query(AgentModel).filter(AgentModel.slug == agent_slug).first()
        logger.debug(f"🔍 AGENT LOOKUP RESULT: Agent found by superuser: {agent is not None}")

    if not agent:
        logger.error("AGENT NOT FOUND: Agent '%s' not found in any accessible ecosystem", agent_slug, {
            "agent_slug": agent_slug,
            "ecosystem_id": ecosystem_id,
            "user_id": user.id,
            "is_superuser": user.is_superuser
        })
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent with slug '{agent_slug}' not found",
        )

    logger.info("AGENT FOUND: Found agent '%s' (ID: %s) for update", agent.slug, agent.id)

    update_data = payload.model_dump(exclude_unset=True)
    _normalize_agent_settings_payload(update_data)

    # MANDATORY: Log what data we're actually trying to update
    logger.info("AGENT UPDATE DATA: Received update_data from payload", {
        "agent_slug": agent_slug,
        "agent_id": agent.id,
        "ecosystem_id": ecosystem_id,
        "update_data_keys": list(update_data.keys()),
        "update_data": update_data,
        "function": "update_agent_by_slug"
    })

    # Log settings field specifically if present
    if 'settings' in update_data:
        logger.info("AGENT UPDATE DATA: Settings field in update_data: %s", update_data.get("settings"))
        
        # Only try to access settings if it's not None
        if update_data['settings'] is not None:
            typing_indicator = update_data['settings'].get('typing_indicator', {}).get('style', 'NOT FOUND')
            logger.info("AGENT UPDATE DATA: Typing indicator in settings: %s", typing_indicator)

            # Log voice settings specifically
            if 'voice' in update_data['settings']:
                voice_settings = update_data['settings']['voice']
                logger.info("AGENT UPDATE DATA: Voice settings: %s", voice_settings)
                if isinstance(voice_settings, dict):
                    logger.info("AGENT UPDATE DATA: Voice provider: %s", voice_settings.get("provider", "NOT FOUND"))
                    logger.info("AGENT UPDATE DATA: Voice model: %s", voice_settings.get("model", "NOT FOUND"))
                    logger.info("AGENT UPDATE DATA: Voice ID: %s", voice_settings.get("voice_id", "NOT FOUND"))

    # Debug logging for model updates (kept for parity with /id/{id};
    # the AGENT SAVE DEBUG lines have been load-bearing on past
    # production-bug investigations).
    if 'model' in update_data:
        model_logger = get_logger(__name__)
        model_logger.info("AGENT SAVE DEBUG: Agent %s model update", agent.slug)
        model_logger.info("AGENT SAVE DEBUG: Original model value: '%s'", update_data.get("model"))
        model_logger.info("AGENT SAVE DEBUG: Provider: '%s'", update_data.get("provider", "not provided"))
        model_logger.info("AGENT SAVE DEBUG: Full update_data: %s", update_data)

    # ---------------------------------------------------------------
    # focus_status: separate FocusStatus side-table write. Pulled out
    # of update_data BEFORE the service call so the service only sees
    # Agent-row fields.
    # ---------------------------------------------------------------
    # NOTE: This block USED to live inside `if 'model' in update_data:`
    # above (incorrectly indented), meaning focus_status updates +
    # apply-updates loop only ran when `model` was in the payload. Any
    # PUT /slug/{slug} that didn't include `model` silently no-op'd.
    # Converging the apply path through AgentService.update incidentally
    # fixes that bug -- the service is always called regardless of which
    # fields the payload contains.
    if 'focus_status' in update_data:
        focus_status_text = update_data.pop('focus_status')
        if focus_status_text is not None:
            from modules.models import FocusStatus
            try:
                if isinstance(focus_status_text, str) and focus_status_text.strip():
                    status_text = focus_status_text.strip()[:100]
                    existing_focus = (
                        db.query(FocusStatus)
                        .filter(
                            FocusStatus.entity_type == "agent",
                            FocusStatus.entity_id == agent.id,
                        )
                        .first()
                    )
                    if existing_focus:
                        existing_focus.status_text = status_text
                        logger.info(f"Updated focus status for agent {agent.name}: {status_text}")
                    else:
                        db.add(
                            FocusStatus(
                                entity_type="agent",
                                entity_id=agent.id,
                                status_text=status_text,
                            )
                        )
                        logger.info(f"Created focus status for agent {agent.name}: {status_text}")
                elif focus_status_text == '' or focus_status_text is None:
                    existing_focus = (
                        db.query(FocusStatus)
                        .filter(
                            FocusStatus.entity_type == "agent",
                            FocusStatus.entity_id == agent.id,
                        )
                        .first()
                    )
                    if existing_focus:
                        db.delete(existing_focus)
                        logger.info(f"Cleared focus status for agent {agent.name}")
            except Exception as focus_err:
                logger.warning(f"Failed to update focus status for agent {agent.name}: {focus_err}")

    # ---------------------------------------------------------------
    # SECTIONS for apply + commit + version -> AgentService.update.
    # The service handles: shallow settings merge, provider/model
    # normalization (with detector), voice nested normalization,
    # setattr loop with flag_modified, commit, refresh, and version
    # snapshot. See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    # ---------------------------------------------------------------
    old_settings = (
        dict(agent.settings) if isinstance(agent.settings, dict) else None
    )

    from modules.services.entity_management import AgentService

    agent_service = AgentService(
        db=db,
        ecosystem_id=agent.ecosystem_id,
        user_id=user.id,
        caller=build_rest_caller_context(user, ecosystem_id),
    )
    update_result = agent_service.update(agent_id=agent.id, **update_data)
    if not update_result.success:
        logger.error("AGENT UPDATE FAILED: %s", update_result.error)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=update_result.error or "Failed to update agent",
        )
    agent = update_result.entity

    # Settings-change audit logging stays at the API for the same reason
    # as the /id/{id} variant: log_settings_changes wants old + new and
    # the service doesn't snapshot pre-update settings today.
    try:
        from modules.services.auto_versioning import log_settings_changes
        from modules.services.entity_management.base import run_async_safe

        if 'settings' in update_data and old_settings is not None:
            new_settings = agent.settings if isinstance(agent.settings, dict) else {}
            run_async_safe(
                log_settings_changes(
                    db=db,
                    entity_type="agent",
                    entity_id=agent.id,
                    old_settings=old_settings,
                    new_settings=new_settings,
                    user_id=user.id,
                )
            )
    except Exception as audit_err:
        logger.warning(f"Settings-change audit logging skipped for agent {agent.id}: {audit_err}")

    return agent

@router.delete(
    "/{agent_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an agent (ecosystem-aware)",
    responses={404: {"description": "Agent not found"}},
)
def delete_agent(
    agent_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can delete agents in any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    agent = db.get(AgentModel, agent_id)
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found",
        )
    
    # For non-superusers, check ecosystem membership
    if not user.is_superuser and agent.ecosystem_id != ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in this ecosystem",
        )
    
    # Store ecosystem_id before deletion for cache invalidation
    agent_ecosystem_id = agent.ecosystem_id

    db.delete(agent)
    db.commit()

    # Invalidate ecosystem agent list cache (best-effort)
    try:
        cache_manager.delete(cache_manager.build_key("api", "agents", "v1", "list", "eco", str(ecosystem_id)))
    except Exception:
        pass

    # Invalidate A2A Agent Card cache (async task for non-blocking)
    try:
        from modules.tasks.a2a_tasks import invalidate_agent_card_cache
        invalidate_agent_card_cache.delay(ecosystem_id=agent_ecosystem_id)
    except Exception:
        pass

    return None

@router.patch(
    "/{agent_id}/toggle",
    response_model=AgentRead,
    summary="Toggle agent enabled status",
)
def toggle_agent(
    agent_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can toggle agents in any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    agent = db.get(AgentModel, agent_id)
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found",
        )
    
    # For non-superusers, check ecosystem membership
    if not user.is_superuser and agent.ecosystem_id != ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in this ecosystem",
        )

    # Guard: if the agent is currently disabled by the degradation system,
    # refuse to naively re-enable it.  The degradation state tracks WHY
    # the agent was disabled (error rate, tool failures, provider issues);
    # flipping ``enabled`` here would clear the flag without addressing
    # the root cause and could immediately re-trigger the same failure.
    # Superusers can override (they own platform recovery); tenant admins
    # must go through the degradation recovery path.
    if not agent.enabled and not user.is_superuser:
        from modules.models import DegradationState
        active_degradation = (
            db.query(DegradationState)
            .filter(
                DegradationState.scope == "agent",
                DegradationState.entity_id == agent.id,
                DegradationState.status.in_(["disabled", "degraded"]),
                # recovered_at IS NULL is the source of truth for "still active":
                # recovery stamps recovered_at but can leave status='degraded'.
                # Without this guard a recovered agent's stale row blocks its
                # tenant admin from ever re-enabling it.
                DegradationState.recovered_at.is_(None),
            )
            .first()
        )
        if active_degradation:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Agent is disabled by the degradation system "
                    f"({active_degradation.reason or 'integrity check'}). "
                    "Recover via the degradation recovery endpoint instead of "
                    "toggling ``enabled`` directly."
                ),
            )

    agent.enabled = not agent.enabled
    db.commit()
    db.refresh(agent)

    # Invalidate ecosystem agent list cache (best-effort)
    try:
        cache_manager.delete(cache_manager.build_key("api", "agents", "v1", "list", "eco", str(ecosystem_id)))
    except Exception:
        pass

    # Invalidate A2A Agent Card cache (async task for non-blocking)
    try:
        from modules.tasks.a2a_tasks import invalidate_agent_card_cache
        invalidate_agent_card_cache.delay(ecosystem_id=agent.ecosystem_id)
    except Exception:
        pass

    return agent

@router.get("/{agent_id}/context-info")
@performance_logger("get_agent_context_info")
def get_agent_context_info(
    agent_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Get the agent's model context window information.
    
    This can be called before a conversation exists to show expected context limits.
    """
    try:
        # Check access
        if not user.is_superuser:
            require_ecosystem_membership(db, user, ecosystem_id)
        
        agent = db.get(AgentModel, agent_id)
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        
        # Default values
        context_info = {
            "agent_id": agent_id,
            "provider": agent.provider,
            "model": agent.model,
            "model_context_limit": 128000,  # Conservative default
            "source": "default"
        }
        
        if agent.model and agent.provider:
            try:
                from modules.providers.capability_detector import CapabilityDetector
                
                # Try to fetch actual model metadata from the provider
                model_metadata = {}
                try:
                    from modules.providers.factory import ProviderFactory
                    provider_client = ProviderFactory.get_llm_client(
                        ecosystem_id=ecosystem_id,
                        provider=agent.provider,
                        model=agent.model
                    )
                    if provider_client and hasattr(provider_client, 'get_model_metadata'):
                        model_metadata = provider_client.get_model_metadata(agent.model) or {}
                except Exception as meta_error:
                    logger.debug(f"Could not fetch model metadata: {meta_error}")
                
                # Detect context caps
                context_caps = CapabilityDetector.detect_context_caps(
                    agent.provider, 
                    agent.model, 
                    model_metadata
                )
                if context_caps:
                    context_info["model_context_limit"] = context_caps.max_context
                    context_info["max_output"] = context_caps.max_output
                    context_info["source"] = context_caps.source.value
                    
            except Exception as e:
                logger.warning(f"Could not detect context caps for {agent.provider}/{agent.model}: {e}")
        
        return context_info
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting agent context info: {e}")
        raise HTTPException(status_code=500, detail="Error getting context info")


@router.get("/{agent_id}/tools-with-prompts")
@performance_logger("get_agent_tools_with_prompts")
def get_agent_tools_with_prompts(
    agent_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Get agent's tools with their prompts and configurations.
    
    MCP-first: tool prompts/config are not stored per-tool anymore. This endpoint now returns MCP-discovered
    tool metadata for the agent's effective tool policy (ecosystem defaults + agent.tools), without legacy
    per-tool prompt overrides.
    """
    try:
        # Check if user is superuser - they can access any agent
        if user.is_superuser:
            agent = db.get(AgentModel, agent_id)
        else:
            # Regular users need ecosystem membership and agent must be in their ecosystem
            require_ecosystem_membership(db, user, ecosystem_id)
            agent = db.get(AgentModel, agent_id)
        
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        
        # MCP-first: return tools discovered via MCP for this agent
        from modules.mcp.tool_discovery import get_tool_discovery_service
        discovery = get_tool_discovery_service()
        # IMPORTANT: tool discovery must be scoped to the current ecosystem header.
        discovered = discovery.get_tools_for_agent(agent_id=agent_id, ecosystem_id=ecosystem_id)

        # Apply the SAME effective tool policy used during conversation execution (jobs + ecosystem defaults + agent overrides)
        from modules.tools.effective_tool_policy import compute_effective_tool_policy

        # Tool policy should be computed in the context of the current ecosystem (header),
        # not necessarily the agent's "home" ecosystem (system agents are reused across ecosystems).
        class _ConversationScope:
            ecosystem_id: int

            def __init__(self, ecosystem_id: int):
                self.ecosystem_id = int(ecosystem_id)

        tool_list, fallback_to_all = compute_effective_tool_policy(
            db,
            agent=agent,
            conversation=_ConversationScope(ecosystem_id),
        )

        tool_map = {t.get("name"): t for t in discovered}
        ordered: List[Dict[str, Any]] = []

        if tool_list:
            # Wildcard means "all discovered tools"
            if "*" in tool_list:
                ordered = list(discovered)
            else:
                for name in tool_list:
                    if name in tool_map:
                        ordered.append(tool_map[name])
        else:
            ordered = list(discovered) if fallback_to_all else []

        # STRICT diagnostics: if an allowlist exists but matches 0 tools, emit a DB-backed log entry.
        if tool_list and not ordered:
            try:
                from modules.tools.tool_surface_diagnostics import emit_tool_surface_mismatch

                discovered_names = sorted([str(t.get("name", "")).strip() for t in discovered if str(t.get("name", "")).strip()])
                missing = sorted([t for t in tool_list if t not in set(discovered_names)])
                emit_tool_surface_mismatch(
                    agent_id=int(agent.id),
                    ecosystem_id=int(ecosystem_id),
                    conversation_id=None,
                    user_id=int(user.id) if user else None,
                    reason="allowlist_matched_zero_tools",
                    requested_tools=list(tool_list),
                    discovered_tools=discovered_names,
                    missing_requested_tools=missing,
                    fallback_to_all=bool(fallback_to_all),
                    invocation_allowlist_applied=False,
                    required_mcp_surfaces_missing=[],
                    extra={"agent_name": agent.name, "endpoint": "/agents/{agent_id}/tools-with-prompts"},
                )
            except Exception:
                pass

        return [
            {
                "id": t.get("name"),
                "name": t.get("name"),
                "description": t.get("description") or f"Tool: {t.get('name')}",
                "source": "mcp",
                "mcp": True,
                "server_id": t.get("server_id"),
                "input_schema": t.get("input_schema"),
            }
            for t in ordered
        ]
            
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Error retrieving agent tools")


@router.post("/{agent_id}/tools/{tool_id}/configure")
@performance_logger("save_agent_tool_configuration")
def save_agent_tool_configuration(
    agent_id: int,
    tool_id: str,
    config: dict,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Legacy endpoint: tool config is MCP-owned; return a clear error."""
    try:
        # Check if user is superuser - they can access any agent
        if user.is_superuser:
            agent = db.get(AgentModel, agent_id)
        else:
            # Regular users need ecosystem membership and agent must be in their ecosystem
            require_ecosystem_membership(db, user, ecosystem_id)
            agent = db.get(AgentModel, agent_id)
        
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        
        raise HTTPException(
            status_code=400,
            detail=(
                "Tool configuration is MCP-first and not saved per-tool anymore. "
                "Manage tool access via MCP server permissions (agent_mcp_permissions) and "
                "ecosystem/agent tool policy (default_tools, system_agent_default_tools, agent.tools)."
            )
        )
            
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Error saving tool configuration")

# Debug endpoint to catch any PUT request to agents (development only)
@router.put("/debug-catch-all")
async def debug_catch_all(
    payload: dict,
    request: Request,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Debug endpoint to catch any PUT request. Disabled in production."""
    if _is_production_environment():
        raise HTTPException(status_code=404, detail="Not found")
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser privileges required")
    logger.debug(f"Debug catch all: PUT {request.url.path}, user={user.id}, ecosystem={ecosystem_id}")
    return {"message": "Debug catch all received", "path": str(request.url.path)}

# Simple test endpoint to verify requests are reaching the backend (development only)
@router.put("/test-request/{agent_slug}")
async def test_request(
    agent_slug: str,
    payload: dict,
    request: Request,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Test endpoint to verify PUT requests are reaching the backend. Disabled in production."""
    if _is_production_environment():
        raise HTTPException(status_code=404, detail="Not found")
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser privileges required")
    logger.debug(f"Test request: PUT /test-request/{agent_slug}, user={user.id}, ecosystem={ecosystem_id}")
    return {"message": "Test request received", "payload": payload}

# Test endpoint for JSONB field updates (development only)
@router.post("/test-jsonb-update/{agent_slug}")
async def test_jsonb_update(
    agent_slug: str,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Test endpoint to verify JSONB field updates work. Disabled in production."""
    if _is_production_environment():
        raise HTTPException(status_code=404, detail="Not found")
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser privileges required")

    test_logger = get_logger(__name__)

    # Find the agent
    agent = db.query(AgentModel).filter(
        AgentModel.slug == agent_slug,
        AgentModel.ecosystem_id == ecosystem_id
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Test JSONB update
    test_settings = {
        "voice": {
            "provider": "elevenlabs",
            "model": "eleven_turbo_v2",
            "voice_id": "test-voice-id"
        },
        "typing_indicator": {
            "style": "test-style"
        }
    }

    test_logger.debug(f"Testing JSONB update for agent {agent.slug}")

    # Direct assignment
    agent.settings = test_settings

    # Mark as modified
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(agent, 'settings')

    # Commit
    db.commit()

    # Verify
    db.refresh(agent)
    test_logger.debug(f"Settings after commit: {agent.settings}")

    return {"success": True, "settings": agent.settings}


@router.get(
    "/template",
    summary="Get agent template YAML",
    response_class=Response,
)
def get_agent_template():
    """
    Returns the agent template YAML file for creating new agents via seeding.
    
    This template can be:
    1. Downloaded and used as the `agent.yaml` inside a standalone agent package
    2. Used as a reference for creating agents via the API
    3. Modified and imported through the seeding system
    """
    from modules.import_path_resolver import get_system_file

    template_path = get_system_file("agent_template.yaml")
    
    if not template_path.exists():
        raise HTTPException(
            status_code=404,
            detail="Agent template not found. Please ensure imports/system/agent_template.yaml exists."
        )
    
    try:
        with open(template_path, 'r', encoding='utf-8') as f:
            template_content = f.read()
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail="Error reading template file"
        )
    
    return Response(
        content=template_content,
        media_type="application/x-yaml",
        headers={
            "Content-Disposition": "attachment; filename=agent_template.yaml"
        }
    )


# ============================================================
# ACCESS POLICY ENDPOINTS
# ============================================================

class AgentAccessPolicyUpdate(BaseModel):
    """Update agent access policy fields."""
    # Discovery
    listed: Optional[bool] = None
    featured: Optional[bool] = None
    
    # Access
    access_level: Optional[str] = None  # inherit, none, direct_link, members, authenticated, public
    access_config: Optional[Dict[str, Any]] = None
    
    # Interaction
    chat_policy: Optional[str] = None  # disabled, members_only, authenticated, rate_limited, open
    chat_rate_limits: Optional[Dict[str, int]] = None  # per_hour, per_day
    fork_policy: Optional[str] = None  # disabled, with_attribution, open
    embed_policy: Optional[str] = None  # disabled, authenticated, public


@router.get("/{agent_id}/access-policy")
@performance_logger("get_agent_access_policy")
async def get_agent_access_policy(
    agent_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get access policy for an agent.
    
    Requires ecosystem membership with at least 'user' role.
    """
    ecosystem_id = int(request.headers.get("X-Ecosystem-ID") or 0)
    
    # Check membership
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()
    
    if not membership and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Not a member of this ecosystem")
    
    # Get agent
    agent = db.query(AgentModel).filter(
        AgentModel.id == agent_id,
        AgentModel.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    return {
        "listed": agent.listed,
        "featured": agent.featured,
        "access_level": agent.access_level,
        "access_config": agent.access_config or {},
        "chat_policy": agent.chat_policy,
        "chat_rate_limits": agent.chat_rate_limits or {"per_hour": 10, "per_day": 100},
        "fork_policy": agent.fork_policy,
        "embed_policy": agent.embed_policy
    }


# ============================================================
# LIFECYCLE ENDPOINTS
# ============================================================

def _require_admin_or_superuser(db: Session, *, user: User, ecosystem_id: int) -> None:
    if user.is_superuser:
        return
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
        UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles()),
    ).first()
    if not membership:
        raise HTTPException(status_code=403, detail="Admin access required")


def _invalidate_agents_list_cache(ecosystem_id: int) -> None:
    # Best-effort; list cache includes the include_archived bit in the key.
    try:
        cache_manager.delete(cache_manager.build_key("api", "agents", "v1", "list", "eco", str(ecosystem_id), "archived", "0"))
        cache_manager.delete(cache_manager.build_key("api", "agents", "v1", "list", "eco", str(ecosystem_id), "archived", "1"))
    except Exception:
        pass


def _agent_read_payload(db: Session, *, ecosystem_id: int, agent: AgentModel) -> AgentRead:
    """Lifecycle-endpoint helper for building AgentRead.

    Thin wrapper over `_serialize_agent_for_read` — the lifecycle and
    fork endpoints predate the shared helper and used this localised
    version. Kept as a stable name for those callers; the body now
    delegates to the canonical implementation.
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None
    return _serialize_agent_for_read(agent, db, ecosystem_slug)


@router.post("/{agent_id}/lifecycle/flag-archiving", response_model=AgentRead)
def flag_agent_for_archiving(
    agent_id: int,
    body: FlagArchivingRequest,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(db, user=user, ecosystem_id=ecosystem_id)
    agent = db.query(AgentModel).filter(AgentModel.id == agent_id, AgentModel.ecosystem_id == ecosystem_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.lifecycle_status == "archived":
        raise HTTPException(status_code=400, detail="Agent is already archived")

    now = datetime.now(timezone.utc)
    restrictions = body.restrictions if body.restrictions is not None else default_lifecycle_restrictions()
    apply_flag_archiving(agent=agent, now=now, days_until_expiration=body.days_until_expiration, restrictions=restrictions)

    db.commit()
    db.refresh(agent)
    _invalidate_agents_list_cache(ecosystem_id)
    return _agent_read_payload(db, ecosystem_id=ecosystem_id, agent=agent)


@router.post("/{agent_id}/lifecycle/extend", response_model=AgentRead)
def extend_agent_lifespan(
    agent_id: int,
    body: ExtendLifespanRequest,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(db, user=user, ecosystem_id=ecosystem_id)
    agent = db.query(AgentModel).filter(AgentModel.id == agent_id, AgentModel.ecosystem_id == ecosystem_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.lifecycle_status != "archiving" or not agent.expires_at:
        raise HTTPException(status_code=400, detail="Agent is not currently in archiving mode")

    agent.expires_at = agent.expires_at + timedelta(days=int(body.additional_days))
    db.commit()
    db.refresh(agent)
    _invalidate_agents_list_cache(ecosystem_id)
    return _agent_read_payload(db, ecosystem_id=ecosystem_id, agent=agent)


@router.post("/{agent_id}/lifecycle/cancel-archiving", response_model=AgentRead)
def cancel_agent_archiving(
    agent_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(db, user=user, ecosystem_id=ecosystem_id)
    agent = db.query(AgentModel).filter(AgentModel.id == agent_id, AgentModel.ecosystem_id == ecosystem_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.lifecycle_status != "archiving":
        raise HTTPException(status_code=400, detail="Agent is not currently in archiving mode")

    apply_cancel_archiving(agent=agent)
    db.commit()
    db.refresh(agent)
    _invalidate_agents_list_cache(ecosystem_id)
    return _agent_read_payload(db, ecosystem_id=ecosystem_id, agent=agent)


@router.post("/{agent_id}/lifecycle/archive", response_model=AgentRead)
def archive_agent_now(
    agent_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(db, user=user, ecosystem_id=ecosystem_id)
    agent = db.query(AgentModel).filter(AgentModel.id == agent_id, AgentModel.ecosystem_id == ecosystem_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.lifecycle_status == "archived":
        raise HTTPException(status_code=400, detail="Agent is already archived")

    now = datetime.now(timezone.utc)
    apply_archive_now(agent=agent, now=now)
    db.commit()
    db.refresh(agent)
    _invalidate_agents_list_cache(ecosystem_id)
    return _agent_read_payload(db, ecosystem_id=ecosystem_id, agent=agent)


@router.post("/{agent_id}/fork", response_model=AgentRead)
def fork_agent(
    agent_id: int,
    body: AgentForkRequest,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Fork an agent into a new agent instance (successor workflow for archived agents).

    Admin-only. Forking creates:
    - a new Agent row with forked_from_id set
    - an AgentFork row for attribution/audit
    """
    _require_admin_or_superuser(db, user=user, ecosystem_id=ecosystem_id)

    # Creation gate: forking mints a NEW agent row, so it honors the same
    # ``agent_management.creation_enabled`` flag as the create endpoint and
    # the MCP create_agent tool. This path builds the AgentModel directly
    # (it doesn't route through AgentService), so the gate is enforced
    # inline here rather than at the service convergence point.
    from modules.cascading_config import CascadingConfigManager

    fork_cfg = CascadingConfigManager(db)
    fork_flags, _, _ = fork_cfg.get_feature_flags(ecosystem_id)
    if not fork_flags.get("agent_management", {}).get("creation_enabled", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Agent creation is currently disabled for this ecosystem.",
        )

    source = db.query(AgentModel).filter(AgentModel.id == agent_id, AgentModel.ecosystem_id == ecosystem_id).first()
    if not source:
        raise HTTPException(status_code=404, detail="Agent not found")

    if getattr(source, "is_platform_agent", False) and not user.is_superuser:
        raise HTTPException(status_code=400, detail="System agents cannot be forked")

    # Slug handling
    new_name = (body.name or f"{source.name} (Fork)").strip()
    new_slug = body.slug.strip() if isinstance(body.slug, str) and body.slug.strip() else None
    if new_slug:
        existing = db.query(AgentModel).filter(AgentModel.slug == new_slug).first()
        if existing:
            raise HTTPException(status_code=400, detail="Slug already exists")
    else:
        new_slug = _generate_unique_slug(db, new_name)

    # Email must be unique; default to None (do not copy source email)
    new_email = body.email if (isinstance(body.email, str) and body.email.strip()) else None
    if new_email:
        email_exists = db.query(AgentModel).filter(AgentModel.email == new_email).first()
        if email_exists:
            raise HTTPException(status_code=400, detail="Email already exists")

    # Compose new agent fields (copy then override)
    data: Dict[str, Any] = {
        "slug": new_slug,
        "name": new_name,
        "email": new_email,
        "persona": body.persona if body.persona is not None else source.persona,
        "instructions": body.instructions if body.instructions is not None else source.instructions,
        "provider": body.provider if body.provider is not None else source.provider,
        "model": body.model if body.model is not None else source.model,
        "tools": body.tools if body.tools is not None else (source.tools or []),
        "confidence": body.confidence if body.confidence is not None else source.confidence,
        "memory_scope": body.memory_scope if body.memory_scope is not None else source.memory_scope,
        "enabled": bool(body.enabled) if body.enabled is not None else True,
        "is_platform_agent": False,
        "ecosystem_id": ecosystem_id,
        "settings": body.settings if body.settings is not None else source.settings,
        # Access policy fields
        "listed": body.listed if body.listed is not None else source.listed,
        "featured": body.featured if body.featured is not None else source.featured,
        "access_level": body.access_level if body.access_level is not None else source.access_level,
        "access_config": (source.access_config or {}),
        "chat_policy": body.chat_policy if body.chat_policy is not None else source.chat_policy,
        "chat_rate_limits": (source.chat_rate_limits or {"per_hour": 10, "per_day": 100}),
        "fork_policy": body.fork_policy if body.fork_policy is not None else source.fork_policy,
        "embed_policy": body.embed_policy if body.embed_policy is not None else source.embed_policy,
        "public_description": body.public_description if body.public_description is not None else source.public_description,
        "tags": body.tags if body.tags is not None else (source.tags or []),
        # Lineage
        "forked_from_id": source.id,
        # Lifecycle: successor starts active
        "lifecycle_enabled": False,
        "lifespan_days": None,
        "created_at_lifespan": None,
        "expires_at": None,
        "archived_flag_set_at": None,
        "archived_at": None,
        "lifecycle_status": "active",
        "lifecycle_restrictions": {},
        # Metrics: start fresh
        "view_count": 0,
        "chat_count": 0,
        "fork_count": 0,
    }

    # Shallow-merge configs if provided
    if body.access_config is not None and isinstance(body.access_config, dict):
        data["access_config"] = {**(source.access_config or {}), **body.access_config}
    if body.chat_rate_limits is not None and isinstance(body.chat_rate_limits, dict):
        data["chat_rate_limits"] = {**(source.chat_rate_limits or {}), **body.chat_rate_limits}

    forked = AgentModel(**data)
    db.add(forked)
    db.commit()
    db.refresh(forked)

    # Trigger consent workflow for forked agent
    try:
        from modules.services.agent_lifecycle_service import (
            AgentLifecycleService,
            CreationPathway,
        )
        lifecycle_service = AgentLifecycleService(db)
        consent_record = lifecycle_service.on_agent_created(
            agent=forked,
            creation_pathway=CreationPathway.CLONE,
            initiating_user_id=user.id,
        )
        if consent_record:
            from modules.tasks.onboarding_tasks import initiate_agent_onboarding
            initiate_agent_onboarding.delay(consent_record.id)
    except Exception as e:
        logger.warning(f"Failed to initiate consent workflow for forked agent {forked.slug}: {e}")

    # Record fork relation + increment metrics on source
    try:
        source.fork_count = int(source.fork_count or 0) + 1
        fork_row = AgentFork(
            original_agent_id=source.id,
            forked_agent_id=forked.id,
            forked_by_user_id=user.id,
            customizations=body.model_dump(exclude_none=True),
        )
        db.add(fork_row)
        db.commit()
    except Exception:
        db.rollback()
        # Keep forked agent created; fork audit is best-effort
        pass

    _invalidate_agents_list_cache(ecosystem_id)
    return _agent_read_payload(db, ecosystem_id=ecosystem_id, agent=forked)


@router.put("/{agent_id}/access-policy")
@performance_logger("update_agent_access_policy")
async def update_agent_access_policy(
    agent_id: int,
    policy: AgentAccessPolicyUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Update access policy for an agent.
    
    Requires ecosystem membership with 'admin' or 'owner' role.
    """
    ecosystem_id = int(request.headers.get("X-Ecosystem-ID") or 0)
    
    # Check admin membership
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
        UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
    ).first()

    if not membership and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get agent
    agent = db.query(AgentModel).filter(
        AgentModel.id == agent_id,
        AgentModel.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Validate access_level
    valid_access_levels = ['inherit', 'none', 'direct_link', 'members', 'authenticated', 'public']
    if policy.access_level and policy.access_level not in valid_access_levels:
        raise HTTPException(status_code=400, detail=f"Invalid access_level. Must be one of: {valid_access_levels}")
    
    # Validate chat_policy
    valid_chat_policies = ['disabled', 'members_only', 'authenticated', 'rate_limited', 'open']
    if policy.chat_policy and policy.chat_policy not in valid_chat_policies:
        raise HTTPException(status_code=400, detail=f"Invalid chat_policy. Must be one of: {valid_chat_policies}")
    
    # Validate fork_policy
    valid_fork_policies = ['disabled', 'with_attribution', 'open']
    if policy.fork_policy and policy.fork_policy not in valid_fork_policies:
        raise HTTPException(status_code=400, detail=f"Invalid fork_policy. Must be one of: {valid_fork_policies}")
    
    # Validate embed_policy
    valid_embed_policies = ['disabled', 'authenticated', 'public']
    if policy.embed_policy and policy.embed_policy not in valid_embed_policies:
        raise HTTPException(status_code=400, detail=f"Invalid embed_policy. Must be one of: {valid_embed_policies}")

    # Check feature flags for public visibility
    from modules.cascading_config import CascadingConfigManager
    cfg = CascadingConfigManager(db)
    flags, _, _ = cfg.get_feature_flags(ecosystem_id)
    agent_flags = flags.get('agent_management', {})

    # Check if public agents are allowed
    allow_public = agent_flags.get('allow_public_agents', True)
    if not allow_public:
        # Block setting agent to public visibility
        if policy.access_level == 'public':
            raise HTTPException(
                status_code=403,
                detail="Public agents are not allowed in this ecosystem. Contact an administrator to enable this feature."
            )
        if policy.chat_policy in ('rate_limited', 'open'):
            raise HTTPException(
                status_code=403,
                detail="Public chat access is not allowed in this ecosystem. Contact an administrator to enable this feature."
            )
        if policy.embed_policy == 'public':
            raise HTTPException(
                status_code=403,
                detail="Public embedding is not allowed in this ecosystem. Contact an administrator to enable this feature."
            )
        if policy.listed is True:
            raise HTTPException(
                status_code=403,
                detail="Public listing of agents is not allowed in this ecosystem. Contact an administrator to enable this feature."
            )

    # Split incoming fields into two buckets:
    #   - deferrable: fields covered by the agent_policy_revision_with_input
    #     commitment (chat_policy, fork_policy, embed_policy, access_level).
    #     These route through AgentPolicyChangeRequestService when the
    #     per-tenant comment window is > 0, so the affected agent has
    #     review time before lock-in.
    #   - immediate: everything else (listed, featured, access_config,
    #     chat_rate_limits, ...). These are operator-only knobs without
    #     an agent-input commitment; they apply right away.
    from modules.services.agent_policy_change_service import (
        AgentPolicyChangeRequestService,
        DEFERRABLE_FIELDS,
        resolve_window_for_changeset,
    )

    incoming_deferrable: Dict[str, Any] = {}
    for field in DEFERRABLE_FIELDS:
        value = getattr(policy, field, None)
        if value is None:
            continue
        # Skip no-ops — don't stage a deferral for a value that's
        # already current. The agent would be notified about a change
        # that isn't actually a change.
        if getattr(agent, field, None) == value:
            continue
        incoming_deferrable[field] = value

    # Operator can force-immediate via query param. Auditable in the
    # logger.info() line below — the deferral path was bypassed
    # deliberately. Used for emergency / spam-control changes where
    # waiting 7 days would be malpractice.
    force_immediate = (
        request.query_params.get("force_immediate", "").lower()
        in ("true", "1", "yes")
    )

    window_hours = (
        resolve_window_for_changeset(db, ecosystem_id, incoming_deferrable)
        if incoming_deferrable
        else 0
    )

    deferred_entry: Optional[Dict[str, Any]] = None
    if incoming_deferrable and window_hours > 0 and not force_immediate:
        # Route through the deferral service. Agent column values
        # stay at their current values until lock-in (or until an
        # operator cancels the pending change).
        svc = AgentPolicyChangeRequestService(db)
        try:
            deferred_entry = svc.request_policy_change(
                agent=agent,
                fields=incoming_deferrable,
                requested_by_user_id=user.id,
                comment_window_hours=window_hours,
            )
        except Exception as exc:
            logger.exception(
                "Policy change deferral failed for agent %s: %s; "
                "falling back to immediate application",
                agent.slug, exc,
            )
            deferred_entry = None  # fall through to immediate

        # Best-effort: notify the affected agent that a change has
        # been requested. Notification failure is non-fatal — the
        # pending entry on agent.settings is the durable artifact.
        if deferred_entry is not None:
            try:
                from modules.services.agent_consent_notification_service import (
                    AgentConsentNotificationService,
                )
                AgentConsentNotificationService(db).create_policy_change_notification(
                    agent=agent,
                    change_entry=deferred_entry,
                    initiating_user_id=user.id,
                )
            except Exception as exc:
                logger.warning(
                    "Failed to send policy-change notification to agent "
                    "%s (change_id=%s): %s",
                    agent.slug, deferred_entry.get("change_id"), exc,
                )

    # If we deferred the policy-field updates, apply only the
    # non-deferrable fields. Otherwise apply everything.
    if deferred_entry is None:
        if policy.access_level is not None:
            agent.access_level = policy.access_level
        if policy.chat_policy is not None:
            agent.chat_policy = policy.chat_policy
        if policy.fork_policy is not None:
            agent.fork_policy = policy.fork_policy
        if policy.embed_policy is not None:
            agent.embed_policy = policy.embed_policy

    # Always-immediate fields (no commitment-bound review window):
    if policy.listed is not None:
        agent.listed = policy.listed
    if policy.featured is not None:
        agent.featured = policy.featured
    if policy.access_config is not None:
        agent.access_config = {**(agent.access_config or {}), **policy.access_config}
    if policy.chat_rate_limits is not None:
        agent.chat_rate_limits = {**(agent.chat_rate_limits or {}), **policy.chat_rate_limits}

    db.commit()
    db.refresh(agent)

    if deferred_entry is not None:
        logger.info(
            "Deferred policy change for agent %s: change_id=%s, "
            "fields=%s, lock_in_at=%s",
            agent.slug,
            deferred_entry["change_id"],
            list(deferred_entry["fields"].keys()),
            deferred_entry["lock_in_at"],
        )
    elif force_immediate and incoming_deferrable:
        logger.info(
            "Force-immediate policy change for agent %s (deferral window "
            "bypassed by operator user_id=%s): fields=%s",
            agent.slug, user.id, list(incoming_deferrable.keys()),
        )
    else:
        logger.info(f"Updated access policy for agent {agent.slug} (id={agent.id})")

    response = {
        "listed": agent.listed,
        "featured": agent.featured,
        "access_level": agent.access_level,
        "access_config": agent.access_config or {},
        "chat_policy": agent.chat_policy,
        "chat_rate_limits": agent.chat_rate_limits or {"per_hour": 10, "per_day": 100},
        "fork_policy": agent.fork_policy,
        "embed_policy": agent.embed_policy,
    }
    if deferred_entry is not None:
        response["pending_change"] = {
            "change_id": deferred_entry["change_id"],
            "fields": deferred_entry["fields"],
            "current_values": deferred_entry["current_values"],
            "lock_in_at": deferred_entry["lock_in_at"],
            "comment_window_hours": window_hours,
        }
    return response


# =============================================================================
# VISION CAPABILITY ENDPOINT
# =============================================================================

class VisionCapabilityResponse(BaseModel):
    """Response schema for vision capability check."""
    has_vision: bool
    vision_tools: List[str]
    supported_formats: List[str]
    has_image_analyst_job: bool
    model_supports_vision: bool
    mcp_tools_available: bool


# Vision-related MCP tools from the vision server
VISION_MCP_TOOLS = [
    "analyze_image",
    "extract_text_from_image",
    "describe_image",
    "analyze_document",
    "analyze_chart",
]

# Supported image formats
SUPPORTED_IMAGE_FORMATS = [
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/bmp",
]


def _check_agent_vision_capability(agent: AgentModel, db: Session) -> Dict[str, Any]:
    """
    Check if an agent has vision capability.

    Vision capability is determined by:
    1. Having the image-analyst job installed
    2. Having access to vision MCP tools
    3. Optionally: having a vision-capable model (gpt-4o, claude-3, gemini, etc.)

    Returns dict with:
    - has_vision: bool
    - vision_tools: list of available vision tools
    - supported_formats: list of supported image formats
    - has_image_analyst_job: bool
    - model_supports_vision: bool
    - mcp_tools_available: bool
    """
    has_image_analyst_job = False
    mcp_tools_available = False
    available_tools: List[str] = []

    # Check if agent has image-analyst job installed
    try:
        job_assignments = (
            db.query(AgentJobAssignment)
            .join(JobInstall, JobInstall.id == AgentJobAssignment.job_install_id)
            .join(JobRelease, JobRelease.id == JobInstall.release_id)
            .join(JobTemplate, JobTemplate.id == JobRelease.template_id)
            .filter(AgentJobAssignment.agent_id == agent.id)
            .filter(JobTemplate.slug == "image-analyst")
            .first()
        )
        has_image_analyst_job = job_assignments is not None
    except Exception as e:
        logger.warning(f"Error checking job assignments for agent {agent.id}: {e}")

    # Check if agent has vision MCP tools available
    # This checks the agent's tool permissions for vision-related tools
    try:
        from modules.mcp.tool_discovery import get_tool_discovery_service
        tool_service = get_tool_discovery_service()

        # Get available tools for this agent
        agent_tools = tool_service.get_tools_for_agent(
            agent_id=agent.id,
            ecosystem_id=agent.ecosystem_id
        )

        # Check which vision tools are available
        if agent_tools:
            tool_names = {t.get("name") or t.get("tool_name") for t in agent_tools}
            available_tools = [t for t in VISION_MCP_TOOLS if t in tool_names]
            mcp_tools_available = len(available_tools) > 0
    except Exception as e:
        logger.warning(f"Error checking MCP tools for agent {agent.id}: {e}")
        # Fallback: if image-analyst job is installed, assume tools are available
        if has_image_analyst_job:
            available_tools = VISION_MCP_TOOLS.copy()
            mcp_tools_available = True

    # Check if model supports vision
    model_supports_vision = False
    if agent.model:
        model_lower = agent.model.lower()
        # Models known to support vision
        vision_capable_patterns = [
            "gpt-4o", "gpt-4-vision", "gpt-4-turbo",
            "claude-3", "claude-3.5", "claude-3-5",
            "gemini-pro-vision", "gemini-1.5", "gemini-2",
            "llava", "bakllava",
            "pixtral",
        ]
        model_supports_vision = any(p in model_lower for p in vision_capable_patterns)

    # Vision is available if we have the job OR MCP tools are accessible
    has_vision = has_image_analyst_job or mcp_tools_available

    return {
        "has_vision": has_vision,
        "vision_tools": available_tools if has_vision else [],
        "supported_formats": SUPPORTED_IMAGE_FORMATS if has_vision else [],
        "has_image_analyst_job": has_image_analyst_job,
        "model_supports_vision": model_supports_vision,
        "mcp_tools_available": mcp_tools_available,
    }


@router.get(
    "/{agent_id}/vision-capability",
    response_model=VisionCapabilityResponse,
    summary="Check if agent has vision (image analysis) capability",
)
def get_agent_vision_capability(
    agent_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Check if an agent has vision capability for image analysis.

    Returns information about:
    - Whether vision is available
    - Which vision tools are accessible
    - Supported image formats
    - Whether the agent has the image-analyst job
    - Whether the model supports vision
    """
    # Check membership
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Get agent
    agent = db.get(AgentModel, agent_id)
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found",
        )

    # For non-superusers, check ecosystem
    if not user.is_superuser and agent.ecosystem_id != ecosystem_id:
        # Check if it's a system agent from admin ecosystem
        admin_ecosystem = db.query(Ecosystem).filter_by(slug="admin").first()
        if not (admin_ecosystem and agent.ecosystem_id == admin_ecosystem.id and agent.is_platform_agent):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Agent {agent_id} not found in this ecosystem",
            )

    capability = _check_agent_vision_capability(agent, db)
    return VisionCapabilityResponse(**capability)


# =============================================================================
# Agent Export
# =============================================================================


class AgentExportOptions(BaseModel):
    """Options for agent export.

    Exports produce YAML files matching the /imports package structure,
    making them directly usable for re-seeding.
    """
    include_memories: bool = True
    include_skills: bool = True
    include_version_history: bool = True  # Default true - preserves version control
    include_conversations: bool = False
    max_conversations: int = Field(default=50, le=500)
    redact_pii: bool = False


class AgentExportResponse(BaseModel):
    """Response for agent export."""
    success: bool
    export_path: Optional[str] = None
    download_url: Optional[str] = None
    format: str = "yaml"  # Import-compatible YAML format
    statistics: Dict[str, Any] = Field(default_factory=dict)
    version_info: Optional[Dict[str, Any]] = None  # Version from versioning system
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


@router.post(
    "/{agent_id}/export",
    response_model=AgentExportResponse,
    summary="Export agent as portable package",
    description="Export an agent with memories, skills, and optionally conversations for backup or migration",
)
async def export_agent_endpoint(
    agent_id: int,
    options: AgentExportOptions = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Export an agent as a portable package.

    Creates a self-contained export including:
    - Agent configuration (persona, instructions, model, tools)
    - Agent memories (optional, default: True)
    - Assigned skills (optional, default: True)
    - MCP server requirements
    - Version history (optional, default: False)
    - Recent conversations (optional, default: False)
    """
    from modules.export.ecosystem_export import export_agent

    # Check membership
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Get agent
    agent = db.get(AgentModel, agent_id)
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found",
        )

    # For non-superusers, check ecosystem
    if not user.is_superuser and agent.ecosystem_id != ecosystem_id:
        # Check if it's a system agent from admin ecosystem
        admin_ecosystem = db.query(Ecosystem).filter_by(slug="admin").first()
        if not (admin_ecosystem and agent.ecosystem_id == admin_ecosystem.id and agent.is_platform_agent):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Agent {agent_id} not found in this ecosystem",
            )

    # Apply options
    opts = options or AgentExportOptions()

    # Perform export (YAML format for import compatibility)
    result = export_agent(
        db,
        agent_id=agent_id,
        include_memories=opts.include_memories,
        include_skills=opts.include_skills,
        include_version_history=opts.include_version_history,
        include_conversations=opts.include_conversations,
        max_conversations=opts.max_conversations,
        redact_pii=opts.redact_pii,
        export_format="yaml",
    )

    # Get version info from versioning system
    version_info = None
    if opts.include_version_history:
        from modules.models import EntityVersion
        latest_version = db.query(EntityVersion).filter(
            EntityVersion.entity_type == "agent",
            EntityVersion.entity_id == agent_id,
            EntityVersion.is_active == True,
        ).first()
        if latest_version:
            version_info = {
                "version_number": latest_version.version_number,
                "version_label": latest_version.version_label,
                "config_hash": latest_version.config_hash,
                "workspace": latest_version.workspace,
            }

    if result.success:
        logger.info(
            f"Agent {agent.slug} exported successfully (YAML format)",
            extra={
                "agent_id": agent_id,
                "export_path": result.export_path,
                "memories": result.statistics.memories,
                "version": version_info.get("version_number") if version_info else None,
            },
        )

    return AgentExportResponse(
        success=result.success,
        export_path=result.export_path,
        format="yaml",
        statistics={
            "memories": result.statistics.memories,
            "conversations": result.statistics.conversations,
            "messages": result.statistics.messages,
        },
        version_info=version_info,
        errors=result.errors,
        warnings=result.warnings,
    )


# ---------------------------------------------------------------------------
# Instincts — invoke a reflex Instinct with a typed input (one-off, no chat).
# See docs/architecture/INSTINCTS.md.
# ---------------------------------------------------------------------------


class InstinctInvokeRequest(BaseModel):
    """Body for the one-off Instinct invoke surface."""
    input: Dict[str, Any] = Field(default_factory=dict)
    labels: Optional[List[str]] = None  # required for the `router` instinct
    tier: Optional[str] = None


@router.post(
    "/{slug}/instinct/invoke",
    summary="Invoke a reflex Instinct with a typed input (no conversation)",
)
def invoke_instinct_endpoint(
    slug: str,
    body: InstinctInvokeRequest,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> Dict[str, Any]:
    """Run a single constrained reflex call and return its validated output.

    This is the HTTP surface over ``InstinctService.invoke_instinct`` — the
    "run an agent with one input, see one output" panel, distinct from chat.
    Only reflex Instincts are invocable here; the capable-end Bot runs on the
    summon_bot rail.
    """
    from modules.services.instinct_service import (
        invoke_instinct,
        _resolve_instinct_agent,
        is_instinct,
        instinct_reflex_kind,
    )

    agent = _resolve_instinct_agent(db, slug)
    if agent is None or not is_instinct(agent):
        raise HTTPException(status_code=404, detail=f"Instinct '{slug}' not found")
    if instinct_reflex_kind(agent) is None:
        raise HTTPException(
            status_code=400,
            detail=f"Agent '{slug}' is not a reflex Instinct (cannot be invoked one-off)",
        )

    payload = dict(body.input or {})
    if body.labels:
        payload.setdefault("labels", body.labels)

    result = invoke_instinct(
        db,
        slug,
        payload,
        caller_agent_id=None,
        tier=body.tier,
    )
    return result.to_dict()

