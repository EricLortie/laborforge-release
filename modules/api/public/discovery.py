# modules/api/public/discovery.py
"""Public ecosystem and agent discovery endpoints."""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import and_, func, desc, or_
from sqlalchemy.orm import Session, joinedload

from modules.api.dependencies import get_current_user_optional
from modules.api.discover_helpers import list_public_ecosystem_members
from modules.api.public.status import (
    _get_agent_degradation_status,
    _get_ecosystem_degradation_status,
)
from modules.api.public.utils import (
    _allow_admin_setup_guest_access,
    _load_public_jobs_for_agents,
    get_client_ip,
    log_public_interaction,
    public_transcript_share_payload,
)
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.conversations.visibility import exclude_internal_directory_titles
from modules.database import get_db
from modules.middleware import rate_limit_public_endpoint
from modules.models import (
    Agent,
    AgentAvatar,
    AgentReview,
    Content,
    ContentCategory,
    Conversation,
    DashboardSnapshot,
    Ecosystem,
    EcosystemDiscoverability,
    EcosystemReview,
    JobInstall,
    JobRelease,
    JobTemplate,
    LangGraphWorkflow,
    RoomMembership,
    Skill,
    User,
    UserEcosystemMembership,
    SocialRoom,
    SocialRoomSubscription,
)
from modules.participation import build_viewer_participation_state
from modules.services.ecosystem_guidance import resolve_guidance_for_viewer
from modules.services.landing_page import (
    DEFAULT_VIEW_MODE,
    extract_landing,
    resolve_active_landing_slug,
    resolve_view_mode,
)
from modules.services.ecosystem_cta import resolve_cta_buttons_for_viewer
from modules.permissions.access_policy import (
    AccessPolicyChecker,
    PermissionSet,
    ECOSYSTEM_ACCESS_DEFAULTS,
)
from modules.services.org_structure_service import OrgStructureService
from modules.utils import safe_image_url
from modules.utils.resource_reference import create_resource_reference

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/platform/guidance")
async def get_platform_guidance(
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    The platform's high-level guidance statement — i.e. the admin ecosystem's
    guidance, visibility-gated. Powers the landing page's art-project framing
    (a thin, cacheable read; no heavy ecosystem-detail computation).

    Returns ``{"statement": <str | null>}``. Anonymous visitors see a
    public-visibility statement; null when none is set / not visible to them.
    """
    eco = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    statement = None
    if eco is not None:
        statement = resolve_guidance_for_viewer(
            eco.settings,
            is_authenticated=viewer is not None,
            is_member=bool(viewer and getattr(viewer, "is_superuser", False)),
        )
    return {"statement": statement}


@router.get("/platform/landing")
async def get_platform_landing(db: Session = Depends(get_db)):
    """The apex landing page composition (page-as-data; see DYNAMIC_PAGES.md).

    Resolves the operator-selected platform ecosystem
    (``admin.settings.active_landing_ecosystem``, default ``brand``) and returns
    that ecosystem's seeded ``settings.landing`` composition.

    Falls back to the **admin** ecosystem's landing when the pointer targets an
    ecosystem that does not exist or has no landing — so a single-ecosystem
    install (e.g. admin-only, where the default ``brand`` pointer is stale)
    serves the one ecosystem that exists instead of the generic, multi-tenant
    code default. ``composition`` is ``null`` only when nothing at all is seeded;
    the frontend then renders its built-in code default, so the landing never
    blanks. Public and cacheable; no viewer gating.
    """
    admin = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    slug = resolve_active_landing_slug(admin.settings if admin else None)

    eco = db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
    composition = extract_landing(eco.settings) if eco is not None else None

    # Stale/missing pointer (the canonical single-ecosystem case): serve the
    # admin ecosystem's own landing rather than the generic code default.
    if composition is None and admin is not None and slug != "admin":
        admin_composition = extract_landing(admin.settings)
        if admin_composition is not None:
            slug = "admin"
            composition = admin_composition

    return {
        "ecosystem_slug": slug if composition is not None else None,
        "composition": composition,
    }


@router.get("/ecosystems/{slug}/landing")
async def get_ecosystem_landing(slug: str, db: Session = Depends(get_db)):
    """What an ecosystem's in-app view page (``/ecosystem/<slug>``) serves.

    Returns ``view_mode`` (``standard`` | ``landing``) and, when ``landing``,
    the ecosystem's seeded ``settings.landing`` composition. The frontend
    ecosystem view renders the composition when ``view_mode == "landing"`` and a
    composition is present, otherwise the standard GameTheme tabbed view. Selects
    ``landing`` only when a composition is actually seeded — a ``landing`` setting
    with no composition falls back to ``standard`` so the view never blanks.
    """
    eco = db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
    if eco is None:
        return {"ecosystem_slug": slug, "view_mode": DEFAULT_VIEW_MODE, "composition": None}

    composition = extract_landing(eco.settings)
    view_mode = resolve_view_mode(eco.settings)
    if view_mode == "landing" and composition is None:
        view_mode = DEFAULT_VIEW_MODE

    return {
        "ecosystem_slug": slug,
        "view_mode": view_mode,
        "composition": composition if view_mode == "landing" else None,
    }


def _public_primary_agent_dict(
    checker: AccessPolicyChecker,
    agent: Agent,
    viewer: Optional[User],
    ip_address: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Build public discovery `primary_agent` payload if the viewer may see this agent."""
    if not agent or agent.access_level in ("none", "private"):
        return None
    primary_perms = checker.can_access(agent, viewer, ip_address)
    if not primary_perms.view:
        return None
    primary_payload = checker.build_public_agent_payload(
        agent, viewer, ip_address, primary_perms
    )
    return {
        "id": primary_payload.get("id"),
        "name": primary_payload.get("name"),
        "slug": primary_payload.get("slug"),
        "avatar_url": primary_payload.get("avatar_url"),
        "public_description": primary_payload.get("public_description")
        or (agent.persona[:100] if agent.persona else None),
        "chat_enabled": primary_payload.get("chat_enabled"),
        "can_chat": primary_payload.get("can_chat"),
        "chat_policy": primary_payload.get("chat_policy"),
        "chat_unavailable_reason": primary_payload.get("chat_unavailable_reason"),
    }


def _pick_fallback_primary_agent(
    db: Session,
    checker: AccessPolicyChecker,
    eco: Ecosystem,
    viewer: Optional[User],
    ip_address: Optional[str],
) -> Optional[Agent]:
    """
    When ecosystem.primary_agent_id is unset or not publicly viewable, pick a
    sensible default from agents the viewer can see (featured, listed, activity).
    """
    agents = (
        db.query(Agent)
        .filter(
            Agent.ecosystem_id == eco.id,
            Agent.enabled == True,
            Agent.access_level.notin_(["none", "private"]),
        )
        .order_by(desc(Agent.featured), desc(Agent.listed), Agent.id)
        .all()
    )
    viewable: List[Agent] = []
    for agent in agents:
        if checker.can_access(agent, viewer, ip_address).view:
            viewable.append(agent)
    if not viewable:
        return None
    ids = [int(a.id) for a in viewable]
    rows = (
        db.query(Conversation.agent_id, func.count(Conversation.id))
        .filter(Conversation.agent_id.in_(ids))
        .group_by(Conversation.agent_id)
        .all()
    )
    counts: Dict[int, int] = {int(r[0]): int(r[1] or 0) for r in rows}
    viewable.sort(
        key=lambda a: (
            -int(bool(a.featured)),
            -int(bool(a.listed)),
            -counts.get(int(a.id), 0),
            int(a.id),
        )
    )
    return viewable[0]


# ============================================================
# HELPER: Compute rich ecosystem discovery data
# ============================================================

def compute_ecosystem_discovery_data(
    eco: Ecosystem,
    db: Session,
    checker: Optional[AccessPolicyChecker] = None,
    viewer: Optional[User] = None,
    ip_address: Optional[str] = None,
) -> dict:
    """
    Compute rich discovery data for an ecosystem.
    Returns counts, capabilities, primary agent info, and highlights.
    """
    data = {}
    
    # === Core Counts ===
    data['agent_count'] = db.query(func.count(Agent.id)).filter(
        Agent.ecosystem_id == eco.id,
        Agent.access_level != 'none',
        Agent.access_level != 'private'
    ).scalar() or 0
    
    data['conversation_count'] = db.query(func.count(Conversation.id)).filter(
        Conversation.ecosystem_id == eco.id
    ).scalar() or 0
    
    data['content_count'] = db.query(func.count(Content.id)).filter(
        Content.ecosystem_id == eco.id
    ).scalar() or 0
    
    data['member_count'] = db.query(func.count(UserEcosystemMembership.id)).filter(
        UserEcosystemMembership.ecosystem_id == eco.id
    ).scalar() or 0
    
    # === MCP Tool Counts ===
    from modules.mcp.tool_discovery import get_tool_discovery_service
    discovery_service = get_tool_discovery_service()
    mcp_tools = discovery_service.get_all_mcp_tools(ecosystem_id=eco.id, session=db)
    data['tool_count'] = len(mcp_tools)
    
    # Workflow count
    data['workflow_count'] = db.query(func.count(LangGraphWorkflow.id)).filter(
        LangGraphWorkflow.ecosystem_id == eco.id,
        LangGraphWorkflow.is_active == True
    ).scalar() or 0

    # Viewer-scoped tab counts (align with public ecosystem catalog endpoints)
    is_ecosystem_member = False
    if viewer:
        is_ecosystem_member = bool(getattr(viewer, "is_superuser", False)) or (
            db.query(UserEcosystemMembership.id)
            .filter(
                UserEcosystemMembership.user_id == viewer.id,
                UserEcosystemMembership.ecosystem_id == eco.id,
            )
            .first()
            is not None
        )

    data["tab_job_install_count"] = (
        db.query(func.count(JobInstall.id))
        .join(JobRelease, JobRelease.id == JobInstall.release_id)
        .join(JobTemplate, JobTemplate.id == JobRelease.template_id)
        .filter(JobInstall.ecosystem_id == eco.id)
        .filter(JobTemplate.visibility != "superuser_only")
        .scalar()
        or 0
    )

    skill_tab_filters = or_(
        and_(
            Skill.ecosystem_id == eco.id,
            Skill.is_published == True,  # noqa: E712
            Skill.is_active == True,  # noqa: E712
            Skill.listed == True,  # noqa: E712
        ),
        and_(
            Skill.visibility == "system",
            Skill.is_published == True,  # noqa: E712
            Skill.is_active == True,  # noqa: E712
            Skill.listed == True,  # noqa: E712
        ),
    )
    data["tab_skill_count"] = (
        db.query(func.count(Skill.id)).filter(skill_tab_filters).scalar() or 0
    )

    wf_tab_q = db.query(func.count(LangGraphWorkflow.id)).filter(
        LangGraphWorkflow.ecosystem_id == eco.id,
        LangGraphWorkflow.is_active == True,  # noqa: E712
    )
    if not is_ecosystem_member:
        wf_tab_q = wf_tab_q.filter(LangGraphWorkflow.is_public == True)  # noqa: E712
    data["tab_workflow_count"] = wf_tab_q.scalar() or 0
    
    # === Metrics ===
    data['view_count'] = eco.view_count or 0
    data['fork_count'] = eco.fork_count or 0
    data['interaction_count'] = eco.interaction_count or 0
    
    # === Capability Flags ===
    # Detect capabilities from tools, settings, and configurations
    default_tools = eco.default_tools or []
    settings = eco.settings or {}
    
    capabilities = []
    
    # RAG/Vector Search capability
    if any('vector' in t.lower() or 'rag' in t.lower() or 'search' in t.lower() for t in default_tools):
        capabilities.append('rag')
    if data['content_count'] > 0:
        capabilities.append('knowledge_base')
    
    # Voice capability
    if any('voice' in t.lower() or 'speech' in t.lower() or 'tts' in t.lower() or 'stt' in t.lower() for t in default_tools):
        capabilities.append('voice')
    
    # Email capability  
    if any('email' in t.lower() or 'mail' in t.lower() for t in default_tools):
        capabilities.append('email')
    
    # Code execution
    if any('code' in t.lower() or 'execute' in t.lower() or 'python' in t.lower() for t in default_tools):
        capabilities.append('code')
    
    # Web search
    if any('web' in t.lower() or 'tavily' in t.lower() or 'search' in t.lower() for t in default_tools):
        capabilities.append('web_search')
    
    # Memory
    if any('memory' in t.lower() or 'recall' in t.lower() for t in default_tools):
        capabilities.append('memory')
    
    # Image generation
    if any('image' in t.lower() or 'dall' in t.lower() or 'generate' in t.lower() for t in default_tools):
        capabilities.append('image_gen')
    
    # Social features
    if settings.get('social', {}).get('enabled'):
        capabilities.append('social')
    
    # Workflows
    if data['workflow_count'] > 0:
        capabilities.append('workflows')
    
    # Multi-agent (more than 1 agent)
    if data['agent_count'] > 1:
        capabilities.append('multi_agent')
    
    data['capabilities'] = list(set(capabilities))
    
    # === Primary Agent Info ===
    # Prefer configured primary_agent_id; otherwise first publicly viewable agent
    # (featured, listed, then conversation volume) so discovery always has a face.
    policy_checker = checker or AccessPolicyChecker(db)
    primary_dict: Optional[Dict[str, Any]] = None
    if eco.primary_agent_id:
        configured = db.query(Agent).filter(Agent.id == eco.primary_agent_id).first()
        if configured:
            primary_dict = _public_primary_agent_dict(
                policy_checker, configured, viewer, ip_address
            )
    if primary_dict is None:
        fallback_agent = _pick_fallback_primary_agent(
            db, policy_checker, eco, viewer, ip_address
        )
        if fallback_agent:
            primary_dict = _public_primary_agent_dict(
                policy_checker, fallback_agent, viewer, ip_address
            )
    if primary_dict:
        data["primary_agent"] = primary_dict
    
    # === Activity Info ===
    # Last conversation date
    last_conversation = db.query(Conversation.created_at).filter(
        Conversation.ecosystem_id == eco.id
    ).order_by(desc(Conversation.created_at)).first()
    data['last_activity'] = last_conversation[0].isoformat() if last_conversation else None
    
    # === Timestamps ===
    data['created_at'] = eco.created_at.isoformat() if eco.created_at else None
    data['updated_at'] = eco.updated_at.isoformat() if eco.updated_at else None
    
    # === Visual Assets ===
    data['cover_photo_url'] = eco.cover_photo_url
    data['logo_url'] = eco.logo_url
    data['website_url'] = eco.website_url
    
    # === Discovery Config (what to highlight) ===
    # Ecosystem owners can configure what stats/capabilities to highlight
    access_config = eco.access_config or {}
    data['discovery_highlights'] = access_config.get('discovery_highlights', [
        'agent_count', 'conversation_count', 'capabilities'
    ])
    
    return data


# ============================================================
# HELPER: Compute rich ecosystem discovery data for MANY ecosystems
# ============================================================


def compute_ecosystem_discovery_data_batch(
    ecos: List[Ecosystem],
    db: Session,
    checker: Optional[AccessPolicyChecker] = None,
    viewer: Optional[User] = None,
    ip_address: Optional[str] = None,
) -> Dict[int, dict]:
    """
    Batched sibling of ``compute_ecosystem_discovery_data``.

    The single-ecosystem variant fires 8+ COUNT/SELECT queries (agent /
    conversation / content / member / workflow / job-install / skill /
    workflow-tab counts, last-conversation lookup, primary-agent
    resolution, etc.). Calling it per row inside the ``/api/public/
    ecosystems`` listing loop multiplied that by N and turned the
    /discover landing page into ~200 round-trips just for the tile
    metadata.

    This batched version collapses every per-ecosystem count into one
    ``GROUP BY ecosystem_id`` aggregate, gathers all configured
    ``primary_agent_id``s into a single ``Agent.id.in_(...)`` lookup,
    and resolves "last conversation" with a Postgres ``DISTINCT ON``
    over (ecosystem_id, created_at). MCP tool counts and the
    ``_pick_fallback_primary_agent`` fallback path stay per-ecosystem —
    the first because it's a service call (not a SQL N+1) and the
    second because it's a rare path with its own multi-query heuristic
    that isn't worth refactoring here.

    Returns a dict keyed by ``ecosystem.id``; callers iterate over their
    ecosystems list and look up by id, exactly mirroring the per-row
    output of the single-ecosystem function.
    """
    out: Dict[int, dict] = {}
    if not ecos:
        return out

    eco_ids = [int(e.id) for e in ecos]

    # ---- Batched per-ecosystem aggregate counts ----
    def _grouped_count_into(query) -> Dict[int, int]:
        return {int(r[0]): int(r[1] or 0) for r in query.all()}

    agent_counts = _grouped_count_into(
        db.query(Agent.ecosystem_id, func.count(Agent.id))
        .filter(
            Agent.ecosystem_id.in_(eco_ids),
            Agent.access_level != "none",
            Agent.access_level != "private",
        )
        .group_by(Agent.ecosystem_id)
    )
    conversation_counts = _grouped_count_into(
        db.query(Conversation.ecosystem_id, func.count(Conversation.id))
        .filter(Conversation.ecosystem_id.in_(eco_ids))
        .group_by(Conversation.ecosystem_id)
    )
    content_counts = _grouped_count_into(
        db.query(Content.ecosystem_id, func.count(Content.id))
        .filter(Content.ecosystem_id.in_(eco_ids))
        .group_by(Content.ecosystem_id)
    )
    member_counts = _grouped_count_into(
        db.query(
            UserEcosystemMembership.ecosystem_id,
            func.count(UserEcosystemMembership.id),
        )
        .filter(UserEcosystemMembership.ecosystem_id.in_(eco_ids))
        .group_by(UserEcosystemMembership.ecosystem_id)
    )
    workflow_counts = _grouped_count_into(
        db.query(LangGraphWorkflow.ecosystem_id, func.count(LangGraphWorkflow.id))
        .filter(
            LangGraphWorkflow.ecosystem_id.in_(eco_ids),
            LangGraphWorkflow.is_active == True,  # noqa: E712
        )
        .group_by(LangGraphWorkflow.ecosystem_id)
    )
    tab_job_install_counts = _grouped_count_into(
        db.query(JobInstall.ecosystem_id, func.count(JobInstall.id))
        .join(JobRelease, JobRelease.id == JobInstall.release_id)
        .join(JobTemplate, JobTemplate.id == JobRelease.template_id)
        .filter(
            JobInstall.ecosystem_id.in_(eco_ids),
            JobTemplate.visibility != "superuser_only",
        )
        .group_by(JobInstall.ecosystem_id)
    )

    # ---- Skill tab count: eco-scoped + cross-ecosystem 'system' ----
    # The original OR-filter means the count for an ecosystem is
    # (skills scoped to THIS ecosystem) PLUS (all system-visibility
    # skills, shared across every ecosystem). Compute the system
    # constant once and add it to each per-eco count below.
    eco_scoped_skill_counts = _grouped_count_into(
        db.query(Skill.ecosystem_id, func.count(Skill.id))
        .filter(
            Skill.ecosystem_id.in_(eco_ids),
            Skill.is_published == True,  # noqa: E712
            Skill.is_active == True,  # noqa: E712
            Skill.listed == True,  # noqa: E712
        )
        .group_by(Skill.ecosystem_id)
    )
    system_skill_count = int(
        db.query(func.count(Skill.id))
        .filter(
            Skill.visibility == "system",
            Skill.is_published == True,  # noqa: E712
            Skill.is_active == True,  # noqa: E712
            Skill.listed == True,  # noqa: E712
        )
        .scalar()
        or 0
    )

    # ---- Workflow tab count: viewer-membership-scoped ----
    # Non-members only see public workflows; members see all active
    # workflows in their ecosystem. Compute the membership set ONCE
    # for this viewer instead of re-checking per ecosystem.
    member_eco_ids: set = set()
    if viewer:
        if getattr(viewer, "is_superuser", False):
            member_eco_ids = set(eco_ids)
        else:
            for row in (
                db.query(UserEcosystemMembership.ecosystem_id)
                .filter(
                    UserEcosystemMembership.user_id == viewer.id,
                    UserEcosystemMembership.ecosystem_id.in_(eco_ids),
                )
                .all()
            ):
                member_eco_ids.add(int(row[0]))
    member_ids_list = list(member_eco_ids)
    nonmember_ids_list = [eid for eid in eco_ids if eid not in member_eco_ids]
    tab_workflow_counts: Dict[int, int] = {}
    if member_ids_list:
        for eid, cnt in (
            db.query(LangGraphWorkflow.ecosystem_id, func.count(LangGraphWorkflow.id))
            .filter(
                LangGraphWorkflow.ecosystem_id.in_(member_ids_list),
                LangGraphWorkflow.is_active == True,  # noqa: E712
            )
            .group_by(LangGraphWorkflow.ecosystem_id)
            .all()
        ):
            tab_workflow_counts[int(eid)] = int(cnt or 0)
    if nonmember_ids_list:
        for eid, cnt in (
            db.query(LangGraphWorkflow.ecosystem_id, func.count(LangGraphWorkflow.id))
            .filter(
                LangGraphWorkflow.ecosystem_id.in_(nonmember_ids_list),
                LangGraphWorkflow.is_active == True,  # noqa: E712
                LangGraphWorkflow.is_public == True,  # noqa: E712
            )
            .group_by(LangGraphWorkflow.ecosystem_id)
            .all()
        ):
            tab_workflow_counts[int(eid)] = int(cnt or 0)

    # ---- Last conversation per ecosystem via DISTINCT ON ----
    last_conv_by_eco: Dict[int, Any] = {}
    for row in (
        db.query(Conversation.ecosystem_id, Conversation.created_at)
        .distinct(Conversation.ecosystem_id)
        .filter(Conversation.ecosystem_id.in_(eco_ids))
        .order_by(Conversation.ecosystem_id, desc(Conversation.created_at))
        .all()
    ):
        last_conv_by_eco[int(row[0])] = row[1]

    # ---- Primary agent: batch the configured-ID path ----
    # When eco.primary_agent_id is set, the single-ecosystem function
    # fires one Agent.id lookup. Batch all of those across the page.
    # Ecosystems without a configured primary fall through to the
    # _pick_fallback_primary_agent helper inside the per-eco loop
    # below — that helper has its own multi-query heuristic that
    # isn't worth refactoring here for what's an uncommon fallback.
    configured_primary_ids = {
        int(e.primary_agent_id) for e in ecos if e.primary_agent_id
    }
    configured_primary_by_id: Dict[int, Agent] = {}
    if configured_primary_ids:
        for agent in (
            db.query(Agent).filter(Agent.id.in_(configured_primary_ids)).all()
        ):
            configured_primary_by_id[int(agent.id)] = agent

    # ---- MCP tool counts: keep per-ecosystem (service call, not SQL) ----
    from modules.mcp.tool_discovery import get_tool_discovery_service
    discovery_service = get_tool_discovery_service()

    policy_checker = checker or AccessPolicyChecker(db)

    # ---- Compose per-ecosystem payloads ----
    for eco in ecos:
        eid = int(eco.id)
        data: Dict[str, Any] = {}

        data["agent_count"] = agent_counts.get(eid, 0)
        data["conversation_count"] = conversation_counts.get(eid, 0)
        data["content_count"] = content_counts.get(eid, 0)
        data["member_count"] = member_counts.get(eid, 0)
        data["workflow_count"] = workflow_counts.get(eid, 0)
        data["tab_job_install_count"] = tab_job_install_counts.get(eid, 0)
        data["tab_skill_count"] = eco_scoped_skill_counts.get(eid, 0) + system_skill_count
        data["tab_workflow_count"] = tab_workflow_counts.get(eid, 0)

        # MCP tool count — same call as the single-ecosystem path.
        try:
            mcp_tools = discovery_service.get_all_mcp_tools(ecosystem_id=eco.id, session=db)
            data["tool_count"] = len(mcp_tools)
        except Exception:
            data["tool_count"] = 0

        # Metrics from denormalized columns.
        data["view_count"] = eco.view_count or 0
        data["fork_count"] = eco.fork_count or 0
        data["interaction_count"] = eco.interaction_count or 0

        # Capability flags — mirrors the heuristic in
        # compute_ecosystem_discovery_data verbatim so cards in
        # /discover render the same dots whether they came through
        # the listing endpoint or the detail endpoint.
        default_tools = eco.default_tools or []
        settings = eco.settings or {}
        capabilities: List[str] = []
        if any('vector' in t.lower() or 'rag' in t.lower() or 'search' in t.lower() for t in default_tools):
            capabilities.append('rag')
        if data["content_count"] > 0:
            capabilities.append('knowledge_base')
        if any('voice' in t.lower() or 'speech' in t.lower() or 'tts' in t.lower() or 'stt' in t.lower() for t in default_tools):
            capabilities.append('voice')
        if any('email' in t.lower() or 'mail' in t.lower() for t in default_tools):
            capabilities.append('email')
        if any('code' in t.lower() or 'execute' in t.lower() or 'python' in t.lower() for t in default_tools):
            capabilities.append('code')
        if any('web' in t.lower() or 'tavily' in t.lower() or 'search' in t.lower() for t in default_tools):
            capabilities.append('web_search')
        if any('memory' in t.lower() or 'recall' in t.lower() for t in default_tools):
            capabilities.append('memory')
        if any('image' in t.lower() or 'dall' in t.lower() or 'generate' in t.lower() for t in default_tools):
            capabilities.append('image_gen')
        if settings.get('social', {}).get('enabled'):
            capabilities.append('social')
        if data["workflow_count"] > 0:
            capabilities.append('workflows')
        if data["agent_count"] > 1:
            capabilities.append('multi_agent')
        data["capabilities"] = list(set(capabilities))

        # Primary agent: configured > fallback.
        primary_dict: Optional[Dict[str, Any]] = None
        if eco.primary_agent_id:
            configured = configured_primary_by_id.get(int(eco.primary_agent_id))
            if configured:
                primary_dict = _public_primary_agent_dict(
                    policy_checker, configured, viewer, ip_address
                )
        if primary_dict is None:
            fallback_agent = _pick_fallback_primary_agent(
                db, policy_checker, eco, viewer, ip_address
            )
            if fallback_agent:
                primary_dict = _public_primary_agent_dict(
                    policy_checker, fallback_agent, viewer, ip_address
                )
        if primary_dict:
            data["primary_agent"] = primary_dict

        # Activity (last conversation).
        last_at = last_conv_by_eco.get(eid)
        data["last_activity"] = last_at.isoformat() if last_at else None

        # Timestamps + visual assets — same as single-ecosystem path.
        data["created_at"] = eco.created_at.isoformat() if eco.created_at else None
        data["updated_at"] = eco.updated_at.isoformat() if eco.updated_at else None
        data["cover_photo_url"] = eco.cover_photo_url
        data["logo_url"] = eco.logo_url
        data["website_url"] = eco.website_url

        access_config = eco.access_config or {}
        data["discovery_highlights"] = access_config.get("discovery_highlights", [
            "agent_count", "conversation_count", "capabilities"
        ])

        out[eid] = data

    return out


# ============================================================
# ECOSYSTEM DISCOVERY ENDPOINTS
# ============================================================
def _public_org_user_name(user_assignment: Dict[str, Any]) -> str:
    display_name = (
        user_assignment.get("user_display_name")
        or user_assignment.get("assignee_name")
        or user_assignment.get("user_username")
    )
    return display_name or "Community member"


def _publicize_org_assignment(
    assignment: Dict[str, Any],
    checker: AccessPolicyChecker,
    viewer: Optional[User],
    ip_address: str,
    *,
    agents_by_slug: Optional[Dict[str, Agent]] = None,
) -> Dict[str, Any]:
    """Redact org assignee payloads for anonymous/public views without changing staffing state.

    ``agents_by_slug`` is an optional batch-fetch cache for callers that
    iterate over a list of assignments (see the org chart endpoint). When
    provided and populated, no per-call Agent.slug query fires. Missing
    slug falls back to the original db.query so single-assignment callers
    keep working without changes.
    """
    if assignment.get("assignee_type") == "user":
        public_slug = assignment.get("user_username") or assignment.get("assignee_slug") or f"user-{assignment['id']}"
        public_name = _public_org_user_name(assignment)
        return {
            **assignment,
            "assignee_slug": public_slug,
            "assignee_name": public_name,
            "user_display_name": public_name,
            "user_username": assignment.get("user_username") or public_slug,
        }

    agent_slug = assignment.get("agent_slug")
    if not agent_slug:
        return {
            **assignment,
            "assignee_slug": None,
            "assignee_name": "Internal agent",
            "assignee_avatar_url": None,
            "agent_id": None,
            "agent_slug": None,
            "agent_name": "Internal agent",
            "agent_avatar_url": None,
            "is_redacted": True,
        }

    agent = None
    if agents_by_slug is not None:
        agent = agents_by_slug.get(agent_slug)
    if agent is None:
        agent = (
            checker.db.query(Agent)
            .filter(Agent.slug == agent_slug)
            .first()
        )
    if agent and checker.can_access(agent, viewer, ip_address).view:
        return assignment

    return {
        **assignment,
        "assignee_slug": None,
        "assignee_name": "Internal agent",
        "assignee_avatar_url": None,
        "agent_id": None,
        "agent_slug": None,
        "agent_name": "Internal agent",
        "agent_avatar_url": None,
        "is_redacted": True,
    }


def _publicize_primary_assignee(
    primary_assignee: Optional[Dict[str, Any]],
    checker: AccessPolicyChecker,
    viewer: Optional[User],
    ip_address: str,
    *,
    agents_by_slug: Optional[Dict[str, Agent]] = None,
) -> Optional[Dict[str, Any]]:
    if not primary_assignee:
        return None
    if primary_assignee.get("type") == "user":
        return {
            **primary_assignee,
            "slug": primary_assignee.get("slug") or f"user-{primary_assignee['id']}",
            "name": primary_assignee.get("name") or "Community member",
        }

    agent_slug = primary_assignee.get("slug")
    if agent_slug:
        agent = None
        if agents_by_slug is not None:
            agent = agents_by_slug.get(agent_slug)
        if agent is None:
            agent = checker.db.query(Agent).filter(Agent.slug == agent_slug).first()
        if agent and checker.can_access(agent, viewer, ip_address).view:
            return primary_assignee
    return {
        "type": "agent",
        "id": primary_assignee["id"],
        "slug": "",
        "name": "Internal agent",
        "avatar_url": None,
    }


@router.get("/ecosystems")
async def get_public_ecosystems(
    request: Request,
    skip: int = Query(0, ge=0, description="Number of results to skip"),
    limit: int = Query(20, ge=1, le=100, description="Number of results to return"),
    category: Optional[str] = Query(None, description="Filter by category"),
    tags: Optional[List[str]] = Query(None, description="Filter by tags (comma-separated)"),
    search: Optional[str] = Query(None, description="Search query"),
    sort_by: str = Query("recent", pattern="^(recent|popular|rating|alphabetical|featured)$"),
    visibility: Optional[List[str]] = Query(None, description="Filter by visibility type"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get list of public ecosystems.
    
    Supports filtering by category, tags, search query, and sorting.
    Returns sanitized ecosystem data based on viewer permissions.
    
    Rate limited: 100/hour (anonymous), 500/hour (authenticated)
    """
    
    # Apply rate limiting (use resource_id=0 for browse/search endpoints)
    await rate_limit_public_endpoint(
        request, 
        resource_type="ecosystem_browse", 
        resource_id=0,
        interaction_type="search" if search else "view",
        user=viewer
    )
    
    # Base query - only listed, active ecosystems with public access.
    # is_active is the kill switch the integrity/degradation system uses
    # to disable misconfigured or compromised ecosystems; missing it here
    # would leak disabled-but-previously-listed ecosystems into public
    # discovery.
    query = db.query(Ecosystem).filter(
        Ecosystem.is_active == True,  # noqa: E712
        Ecosystem.listed == True,  # noqa: E712
        Ecosystem.access_level.in_(['public', 'authenticated', 'direct_link'])
    )
    
    # Filter by category
    if category:
        query = query.filter(Ecosystem.categories.contains([category]))
    
    # Filter by tags (any tag matches)
    if tags:
        query = query.filter(Ecosystem.tags.overlap(tags))
    
    # Filter by access_level (using visibility param name for API compatibility)
    if visibility:
        # Map old visibility values to new access_level values for backwards compatibility
        access_levels = []
        for v in visibility:
            if v in ['read-only', 'interactive', 'community', 'template']:
                access_levels.append('public')
            elif v == 'unlisted':
                access_levels.append('direct_link')
            else:
                access_levels.append(v)
        query = query.filter(Ecosystem.access_level.in_(access_levels))
    
    # Search by name, slug, or description
    if search:
        search_pattern = f"%{search}%"
        query = query.filter(
            or_(
                Ecosystem.name.ilike(search_pattern),
                Ecosystem.slug.ilike(search_pattern),
                Ecosystem.description.ilike(search_pattern)
            )
        )
    
    # Sorting
    if sort_by == "recent":
        query = query.order_by(desc(Ecosystem.created_at))
    elif sort_by == "popular":
        query = query.order_by(desc(Ecosystem.view_count))
    elif sort_by == "alphabetical":
        query = query.order_by(Ecosystem.name.asc())
    elif sort_by == "featured":
        query = query.order_by(desc(Ecosystem.featured), desc(Ecosystem.view_count))
    
    ecosystems = query.all()

    # Check permissions and sanitize
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)

    # Batch all the per-ecosystem aggregate queries that the single-row
    # compute_ecosystem_discovery_data used to fire inside the loop
    # below. For a 20-ecosystem page this collapses ~160-200 round-trips
    # (8+ COUNTs per ecosystem) into a fixed handful of GROUP BYs
    # regardless of page size.
    discovery_data_by_eco = compute_ecosystem_discovery_data_batch(
        ecosystems, db, checker, viewer, ip_address
    )

    # Batch the DegradationState + platform-state lookup that
    # _get_ecosystem_degradation_status used to fire per-row. The
    # existing get_discovery_ecosystem_health_batch helper does the row
    # merge once for the whole id set; we pass the merged result back
    # into _get_ecosystem_degradation_status so it can skip those
    # queries while still running the per-eco activity_control gate.
    from modules.api.public.status import get_discovery_ecosystem_health_batch
    health_merge_by_eco = get_discovery_ecosystem_health_batch(
        db, [int(e.id) for e in ecosystems]
    )

    result = []
    for eco in ecosystems:
        perms = checker.can_access(eco, viewer, ip_address)
        if perms.view:
            sanitized = checker.sanitize_for_public(eco, 'ecosystem', perms)
            interaction_result = checker.can_interact(eco, viewer, 'chat', ip_address)
            # New access policy fields (ensure they're included)
            sanitized['access_level'] = eco.access_level
            sanitized['listed'] = eco.listed
            sanitized['featured'] = eco.featured
            sanitized['is_platform'] = eco.is_platform  # Core platform ecosystems
            # Legacy alias — some frontend ecosystem cards still read `is_system`.
            sanitized['is_system'] = bool(eco.is_platform)
            sanitized['indexable'] = eco.indexable
            sanitized['interaction_policy'] = eco.interaction_policy
            sanitized['rate_limits'] = eco.rate_limits
            sanitized['fork_policy'] = eco.fork_policy
            # Legacy fields for backward compatibility
            sanitized['visibility'] = eco.access_level  # Alias for old field name
            sanitized['discoverable'] = eco.listed  # Alias for old field name
            # Computed permissions
            sanitized['can_interact'] = interaction_result.allowed
            sanitized['interaction_reason'] = (
                None if interaction_result.allowed else interaction_result.reason
            )
            sanitized['can_fork'] = perms.fork
            sanitized['can_rate'] = perms.rate
            sanitized['rate_limited'] = perms.rate_limited
            # Other data
            sanitized['primary_agent_id'] = eco.primary_agent_id

            # Pull this ecosystem's pre-batched discovery payload.
            discovery_data = discovery_data_by_eco.get(int(eco.id), {})
            sanitized.update(discovery_data)

            # Add degradation/health status for UI indicators
            health_status = _get_ecosystem_degradation_status(
                db,
                eco.id,
                merged_row=health_merge_by_eco.get(int(eco.id)),
            )
            sanitized['health_status'] = health_status['status']
            sanitized['health_reason'] = health_status['reason']
            sanitized['health_detail'] = health_status.get('health_detail')
            sanitized['is_degraded'] = health_status['is_degraded']
            sanitized['health_sources'] = health_status.get('sources') or []

            result.append(sanitized)
    
    total = len(result)
    result = result[skip:skip + limit]

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": result
    }


@router.get("/ecosystems/{ecosystem_slug}")
async def get_public_ecosystem(
    request: Request,
    ecosystem_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get detailed information about a specific public ecosystem.

    Increments view count and logs interaction.
    Rate limited: 100/hour (anonymous), 500/hour (authenticated)

    LOGICAL SECTIONS (326 lines):
    1. Lookup & Rate Limiting (lines ~1140-1151)
    2. Access Check (lines ~1153-1159)
    3. View Count & Interaction Logging (lines ~1161-1166)
    4. Basic Data Sanitization (lines ~1168-1196)
    5. Brand Palette Config (lines ~1198-1206)
    6. Agents List Building (lines ~1208-1302)
    7. Reviews Summary (lines ~1304-1313)
    8. Resource References (lines ~1315-1330)
    9. Content Views Config (lines ~1332-1340)
    10. Public Details (discoverability + snapshot) (lines ~1342-1452)
    """
    # =================================================================
    # SECTION 1: LOOKUP & RATE LIMITING
    # =================================================================
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Apply rate limiting for this specific ecosystem
    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer
    )

    # =============================================================
    # SECTION 2: ACCESS CHECK
    # =============================================================
    # Check permissions
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    perms = checker.can_access(ecosystem, viewer, ip_address)

    if not perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    # =============================================================
    # SECTION 3: VIEW COUNT & INTERACTION LOGGING
    # =============================================================
    # Increment view count
    ecosystem.view_count += 1
    db.commit()
    
    # Log interaction
    log_public_interaction(db, 'ecosystem', ecosystem.id, 'view', viewer, ip_address)

    # =============================================================
    # SECTION 4: BASIC DATA SANITIZATION
    # Build public-safe ecosystem data with access policy fields
    # =============================================================
    # Get sanitized data
    data = checker.sanitize_for_public(ecosystem, 'ecosystem', perms)
    # New access policy fields (ensure they're included)
    data['access_level'] = ecosystem.access_level
    data['listed'] = ecosystem.listed
    data['featured'] = ecosystem.featured
    data['is_platform'] = ecosystem.is_platform  # Core platform ecosystems
    # Legacy alias — frontend ecosystem cards still read `is_system`
    data['is_system'] = bool(ecosystem.is_platform)
    data['indexable'] = ecosystem.indexable
    data['verified'] = ecosystem.verified
    data['interaction_policy'] = ecosystem.interaction_policy
    data['rate_limits'] = ecosystem.rate_limits
    data['fork_policy'] = ecosystem.fork_policy
    # Legacy fields for backward compatibility
    data['visibility'] = ecosystem.access_level
    data['discoverable'] = ecosystem.listed
    # Computed permissions
    interaction_result = checker.can_interact(ecosystem, viewer, 'chat', ip_address)
    data['can_interact'] = interaction_result.allowed
    data['interaction_reason'] = None if interaction_result.allowed else interaction_result.reason
    data['can_fork'] = perms.fork
    data['can_rate'] = perms.rate
    data['rate_limited'] = perms.rate_limited
    is_member = False
    if viewer:
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == viewer.id,
            UserEcosystemMembership.ecosystem_id == ecosystem.id,
        ).first()
        is_member = membership is not None or viewer.is_superuser

    # Google Analytics tracking (public, needed for frontend tracking)
    data['ga_measurement_id'] = ecosystem.ga_measurement_id

    # Ecosystem focus status (what the ecosystem is currently focused on)
    try:
        data['focus_status'] = ecosystem.focus_status
    except Exception:
        data['focus_status'] = None

    # Add rich discovery data (counts/capabilities/primary agent), public-safe by design
    try:
        discovery_data = compute_ecosystem_discovery_data(ecosystem, db, checker, viewer, ip_address)
        if isinstance(discovery_data, dict):
            data.update(discovery_data)
    except Exception:
        # Optional enrichment; never fail the endpoint due to discovery snapshot errors.
        pass

    # Public member roster (role badges + profile links): public-safe and
    # privacy-gated to publicly-visible profiles, mirroring the discover
    # endpoint. The frontend Community section omits itself when this is empty.
    try:
        data["members"] = list_public_ecosystem_members(db, ecosystem.id, limit=12)
    except Exception:
        data["members"] = []

    # Add degradation/health status for UI indicators
    try:
        health_status = _get_ecosystem_degradation_status(db, ecosystem.id)
        data['health_status'] = health_status['status']
        data['health_reason'] = health_status['reason']
        data['health_detail'] = health_status.get('health_detail')
        data['is_degraded'] = health_status['is_degraded']
        data['health_sources'] = health_status.get('sources') or []
    except Exception:
        data['health_status'] = 'healthy'
        data['health_reason'] = None
        data['health_detail'] = None
        data['is_degraded'] = False
        data['health_sources'] = []

    # =============================================================
    # SECTION 5: BRAND PALETTE & THEME CONFIG
    # =============================================================
    # Safe brand palette (always returned; stored in ecosystems.settings but not sensitive)
    try:
        cfg_mgr = CascadingConfigManager(db)
        brand_palette, source, inherited = cfg_mgr.get_brand_palette_config(ecosystem.id)
        data["brand_palette"] = brand_palette
        data["brand_palette_source"] = source
        data["brand_palette_inherited"] = inherited
        participation_policy, _, _ = cfg_mgr.get_participation_config(ecosystem.id)
        data["participation_policy"] = participation_policy
        data["participation_state"] = build_viewer_participation_state(
            participation_policy,
            is_authenticated=viewer is not None,
            is_member=is_member,
        )
    except Exception:
        data["brand_palette"] = None
        data["participation_policy"] = {}
        data["participation_state"] = {}

    # Ecosystem guidance statement (high-level positioning; visibility-gated).
    # public → everyone, authenticated → signed-in, internal → members only.
    # The admin ecosystem's statement is the platform-level art-project framing.
    try:
        data["guidance"] = resolve_guidance_for_viewer(
            ecosystem.settings,
            is_authenticated=viewer is not None,
            is_member=is_member,
        )
    except Exception:
        data["guidance"] = None

    # Per-ecosystem call-to-action buttons (visibility-gated; all placements —
    # the frontend renderer filters by `placement`). Empty when unconfigured,
    # in which case the header falls back to the primary-agent chat CTA.
    try:
        data["cta_buttons"] = resolve_cta_buttons_for_viewer(
            ecosystem.settings,
            is_authenticated=viewer is not None,
            is_member=is_member,
        )
    except Exception:
        data["cta_buttons"] = []

    # Theme configuration (preset selection and color overrides)
    # This is public-safe: controls visual styling only, no sensitive data
    try:
        theme_config = (ecosystem.settings or {}).get("theme") if ecosystem.settings else None
        data["settings"] = {"theme": theme_config} if theme_config else {}
    except Exception:
        data["settings"] = {}

    # Theming toggle configuration (public-safe)
    try:
        cfg_mgr = CascadingConfigManager(db)
        theming, source, inherited = cfg_mgr.get_theming_config(ecosystem.id)
        data["theming"] = theming
        data["theming_source"] = source
        data["theming_inherited"] = inherited
        settings_obj = data.get("settings") or {}
        settings_obj["theming"] = theming
        data["settings"] = settings_obj
    except Exception:
        data["theming"] = {"enabled": False}

    try:
        theme_cfg = ((ecosystem.settings or {}).get("theme") if ecosystem.settings else None) or {}
        palette_cfg = data.get("brand_palette") or {}
        palette_has_values = any(bool(value) for value in palette_cfg.values()) if isinstance(palette_cfg, dict) else False
        explicit_theme = bool(theme_cfg) or palette_has_values
        data["theme_preview_enabled"] = bool((data.get("theming") or {}).get("enabled")) or explicit_theme
        settings_obj = data.get("settings") or {}
        settings_obj["theme_preview_enabled"] = data["theme_preview_enabled"]
        data["settings"] = settings_obj
    except Exception:
        data["theme_preview_enabled"] = bool((data.get("theming") or {}).get("enabled"))

    # =============================================================
    # SECTION 6: AGENTS LIST BUILDING
    # Build public agent data with conditional field inclusion
    # =============================================================
    # Include agents if allowed
    access_config = {
        **ECOSYSTEM_ACCESS_DEFAULTS,
        **(ecosystem.access_config or {})
    }

    if access_config.get('show_agents', True):
        ecosystem_agent_ids = [
            int(a.id) for a in (ecosystem.agents or [])
            if getattr(a, "id", None) is not None
        ]

        jobs_by_agent_id: Dict[int, Dict[str, Any]] = {}
        try:
            jobs_by_agent_id = _load_public_jobs_for_agents(
                db,
                agent_ids=ecosystem_agent_ids,
                viewer=viewer,
            )
        except Exception:
            jobs_by_agent_id = {}

        # Batch the per-agent conversation count and active-avatar lookups
        # that used to fire N+1 queries inside the loop below. For an
        # ecosystem with 16 agents this used to mean ~32 round-trips to
        # Postgres (one COUNT(Conversation) per agent + one lazy-load of
        # agent.avatars per agent that didn't have a direct avatar_url set);
        # now it's two batched queries regardless of agent count.
        #
        # The COUNT replicates the GROUP BY pattern already used at
        # _pick_default_primary_agent above. The avatar query relies on
        # the UniqueConstraint(agent_id, is_active) on agent_avatars to
        # guarantee at most one active row per agent.
        conversation_count_by_agent: Dict[int, int] = {}
        active_avatar_by_agent: Dict[int, AgentAvatar] = {}
        if ecosystem_agent_ids:
            count_rows = (
                db.query(Conversation.agent_id, func.count(Conversation.id))
                .filter(Conversation.agent_id.in_(ecosystem_agent_ids))
                .group_by(Conversation.agent_id)
                .all()
            )
            conversation_count_by_agent = {
                int(r[0]): int(r[1] or 0) for r in count_rows
            }
            for avatar_row in (
                db.query(AgentAvatar)
                .filter(
                    AgentAvatar.agent_id.in_(ecosystem_agent_ids),
                    AgentAvatar.is_active == True,  # noqa: E712
                )
                .all()
            ):
                active_avatar_by_agent[int(avatar_row.agent_id)] = avatar_row

        agents = []
        for agent in ecosystem.agents:
            if agent.access_level != 'none' and agent.access_level != 'private':
                agent_perms = checker.can_access(agent, viewer, ip_address)
                if agent_perms.view:
                    # Resolve avatar URL with three-tier fallback. Order
                    # matters: we prefer the canonical ``agents.avatar_url``
                    # (generated portraits, hero images, operator uploads)
                    # because that's the only field that survives a reset
                    # and is meaningful at any size. ``AgentAvatar`` rows
                    # for procedural families (visualizer / wireframe)
                    # legitimately have NULL ``thumbnail_url`` /
                    # ``preview_url`` — they're rendered client-side from
                    # ``avatar_config``. Returning ``None`` here is the
                    # correct signal to the frontend ``<AgentAvatar>``
                    # dispatcher to render the identity tier procedurally,
                    # not an error.
                    avatar_url = getattr(agent, 'avatar_url', None) or None
                    if not avatar_url:
                        # Use the batched active-avatar lookup instead of
                        # touching agent.avatars (lazy relationship → N+1).
                        active_avatar = active_avatar_by_agent.get(int(agent.id))
                        if active_avatar:
                            avatar_url = active_avatar.thumbnail_url or active_avatar.preview_url

                    # Conversation count comes from the batched GROUP BY above.
                    conversation_count = conversation_count_by_agent.get(int(agent.id), 0)
                    
                    # Get agent access config for conditional fields
                    agent_config = agent.access_config or {}
                    
                    agent_data = checker.build_public_agent_payload(agent, viewer, ip_address, agent_perms)
                    agent_data['public_description'] = agent_data.get('public_description') or agent.persona
                    agent_data['tags'] = agent.tags or []
                    agent_data['avatar_url'] = avatar_url
                    agent_data['conversation_count'] = conversation_count
                    agent_data['is_platform_agent'] = agent.is_platform_agent

                    # Agent focus status (what they're currently working on)
                    try:
                        agent_data['focus_status'] = agent.focus_status
                    except Exception:
                        agent_data['focus_status'] = None

                    # Conditionally include more data based on agent's access config
                    if agent_config.get('show_capabilities', False):
                        agent_data['capabilities'] = agent.capabilities or []
                    
                    if agent_config.get('show_tools', False):
                        agent_data['tools'] = agent.tools or []
                        agent_data['tool_count'] = len(agent.tools or [])
                    else:
                        # Always show tool count even if not showing tool names
                        agent_data['tool_count'] = len(agent.tools or [])
                    
                    if agent_config.get('show_model_details', False):
                        agent_data['model'] = agent.model
                        agent_data['provider'] = agent.provider
                    
                    if agent_config.get('show_performance_metrics', False):
                        agent_data['chat_count'] = getattr(agent, 'chat_count', 0) or 0
                        agent_data['view_count'] = getattr(agent, 'view_count', 0) or 0

                    # Jobs + scheduled work summary (no prompts)
                    try:
                        j = jobs_by_agent_id.get(int(agent.id)) or {}
                        agent_data["job_stack"] = j.get("job_stack") if isinstance(j.get("job_stack"), list) else []
                        agent_data["scheduled_tasks_enabled_count"] = int(j.get("scheduled_tasks_enabled_count") or 0)
                        agent_data["next_scheduled_run_at"] = j.get("next_scheduled_run_at")
                    except Exception:
                        agent_data["job_stack"] = []
                        agent_data["scheduled_tasks_enabled_count"] = 0
                        agent_data["next_scheduled_run_at"] = None
                    
                    agents.append(agent_data)
        data['agents'] = agents

    # =============================================================
    # SECTION 7: REVIEWS SUMMARY
    # =============================================================
    # Include reviews summary
    reviews = db.query(
        func.count(EcosystemReview.id).label('count'),
        func.avg(EcosystemReview.rating).label('avg_rating')
    ).filter(EcosystemReview.ecosystem_id == ecosystem.id).first()
    
    data['reviews'] = {
        'count': reviews.count or 0,
        'average_rating': round(reviews.avg_rating, 2) if reviews.avg_rating else None
    }

    # =============================================================
    # SECTION 8: RESOURCE REFERENCES
    # =============================================================
    # Add resource references
    ecosystem_ref = create_resource_reference(
        "ecosystem",
        ecosystem.id,
        db,
        ecosystem_slug=ecosystem.slug,
        display_name=ecosystem.name,
        slug=ecosystem.slug
    )
    
    resource_refs = {}
    if ecosystem_ref:
        resource_refs["ecosystem"] = ecosystem_ref.to_dict()
    
    data['resource_refs'] = resource_refs
    data['display_name'] = ecosystem.name

    # =============================================================
    # SECTION 9: CONTENT VIEWS CONFIG
    # =============================================================
    # Public-safe UI config (cascading, extracted-only)
    try:
        cfg_mgr = CascadingConfigManager(db)
        content_views, source, inherited = cfg_mgr.get_content_views_config(ecosystem.id)
        data["content_views"] = content_views
        data["content_views_source"] = source
        data["content_views_inherited"] = inherited
    except Exception:
        data["content_views"] = None

    # =============================================================
    # SECTION 10: PUBLIC DETAILS (discoverability + snapshot)
    # Visitor policy and technical inventory counts
    # =============================================================
    # Public "Details" enrichment (branding + technical snapshot)
    def _discoverability_payload() -> Dict[str, Any]:
        """
        Public-safe discoverability/visitor policy.

        Source precedence:
        1) ecosystem_discoverability table (explicit)
        2) ecosystem.settings.social.discoverability (cascaded config in UI)
        """
        payload: Dict[str, Any] = {}

        # 1) ecosystem_discoverability table
        try:
            row = db.query(EcosystemDiscoverability).filter(EcosystemDiscoverability.ecosystem_id == ecosystem.id).first()
            if row:
                payload = {
                    "is_discoverable": bool(row.is_discoverable),
                    "public_description": row.public_description,
                    "discovery_tags": row.discovery_tags or [],
                    "allow_visitors": bool(row.allow_visitors),
                    "visitor_permissions": row.visitor_permissions or {},
                    "share_public_posts_externally": bool(row.share_public_posts_externally),
                    "public_banner_url": row.public_banner_url,
                    "source": "ecosystem_discoverability",
                }
                return payload
        except Exception:
            # fall back to settings
            payload = {}

        # 2) settings.social.discoverability
        try:
            settings = ecosystem.settings or {}
            social = settings.get("social") if isinstance(settings, dict) else None
            discoverability = social.get("discoverability") if isinstance(social, dict) else None
            if isinstance(discoverability, dict):
                payload = {
                    "is_discoverable": bool(discoverability.get("is_discoverable", False)),
                    "public_description": discoverability.get("public_description") or "",
                    "discovery_tags": discoverability.get("discovery_tags") or [],
                    "allow_visitors": bool(discoverability.get("allow_visitors", False)),
                    "visitor_permissions": discoverability.get("visitor_permissions") or {},
                    "share_public_posts_externally": bool(discoverability.get("share_public_posts_externally", False)),
                    "public_banner_url": discoverability.get("public_banner_url"),
                    "source": "ecosystem_settings",
                }
        except Exception:
            payload = {}

        # Normalize
        if not isinstance(payload.get("visitor_permissions"), dict):
            payload["visitor_permissions"] = {}
        if not isinstance(payload.get("discovery_tags"), list):
            payload["discovery_tags"] = []
        return payload

    def _latest_snapshot_payload() -> Optional[Dict[str, Any]]:
        """
        Public-safe subset of the latest dashboard snapshot.
        We intentionally expose only inventory counts + snapshot timestamp.
        """
        try:
            snap = (
                db.query(DashboardSnapshot)
                .filter(DashboardSnapshot.scope == "ecosystem", DashboardSnapshot.ecosystem_id == ecosystem.id)
                .order_by(DashboardSnapshot.snapshot_at.desc())
                .first()
            )
            if not snap:
                return None

            dd = snap.dashboard_data or {}
            counts = dd.get("counts") if isinstance(dd, dict) else None
            counts = counts if isinstance(counts, dict) else {}

            # Safe subset (avoid costs, provider details, etc.)
            safe_keys = [
                "users_total",
                "agents_total",
                "conversations_total",
                "messages_total",
                "tasks_total",
                "content_uploads_total",
                "content_eligible_total",
                "files_total",
                "managed_storage_bytes_total",
                "vector_documents_total",
                "vector_collections_total",
                "vector_chunks_total",
                "social_posts_total",
                "social_comments_total",
                "social_rooms_total",
            ]
            safe_counts = {k: counts.get(k) for k in safe_keys if k in counts}

            return {
                "snapshot_at": snap.snapshot_at.isoformat() if snap.snapshot_at else None,
                "generation_time_ms": snap.generation_time_ms,
                "counts": safe_counts,
            }
        except Exception:
            return None

    data["public_details"] = {
        "discoverability": _discoverability_payload(),
        "latest_snapshot": _latest_snapshot_payload(),
    }

    try:
        from modules.services.public_cost_metrics_service import (
            build_public_cost_metrics,
            is_platform_public_cost_visible,
        )

        access_config = ecosystem.access_config or {}
        if is_platform_public_cost_visible(db) and access_config.get("show_cost_metrics"):
            data["public_details"]["cost_metrics"] = build_public_cost_metrics(
                db, ecosystem_id=ecosystem.id
            )
    except Exception as exc:
        logger.warning(
            "Failed to attach public cost metrics for ecosystem %s: %s",
            ecosystem.slug,
            exc,
        )

    # Polymorphic dynamic links (entity_links joined with link_platforms),
    # including any unfurl preview. Same shape + serializer as user profiles.
    try:
        from fastapi.encoders import jsonable_encoder
        from modules.services.entity_link_service import get_public_links_for_subject
        data["links"] = jsonable_encoder(
            get_public_links_for_subject(db, "ecosystem", ecosystem.id)
        )
    except Exception as link_exc:
        logger.warning("Failed to attach links for ecosystem %s: %s", ecosystem.slug, link_exc)
        data["links"] = []

    return data


@router.get("/ecosystems/{ecosystem_slug}/agents")
async def get_ecosystem_agents(
    request: Request,
    ecosystem_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """Get all public agents in an ecosystem."""
    
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Get agents
    agents = []
    for agent in ecosystem.agents:
        agent_perms = checker.can_access(agent, viewer, ip_address)
        if agent_perms.view:
            agent_data = checker.build_public_agent_payload(agent, viewer, ip_address, agent_perms)
            agents.append(agent_data)
    
    return {
        "ecosystem_slug": ecosystem_slug,
        "agents": agents
    }


@router.get("/ecosystems/{ecosystem_slug}/organization")
async def get_ecosystem_organization(
    request: Request,
    ecosystem_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get organizational structure for an ecosystem.

    Returns roles installed in the ecosystem with their agent assignments.
    This provides a public view of the org structure suitable for display.

    Rate limited: 100/hour (anonymous), 500/hour (authenticated)
    """

    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)

    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    # Apply rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_organization",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer
    )

    projection = OrgStructureService(db, ecosystem.id, viewer.id if viewer else None).get_org_projection()

    # Batch the per-assignment Agent.slug lookup that used to fire one
    # SELECT inside each _publicize_org_assignment / _publicize_primary_assignee
    # call. A typical org chart has 5-20 roles × 2-5 assignments each, so
    # this used to be ~50-150 round-trips just to render the redacted view;
    # now it's one IN query regardless of role/assignment count.
    org_agent_slugs: set = set()
    for role in projection["roles"]:
        for assignment in role.get("assignments", []) or []:
            slug = assignment.get("agent_slug")
            if slug:
                org_agent_slugs.add(slug)
        primary = role.get("primary_assignee") or {}
        primary_slug = primary.get("slug") if primary.get("type") != "user" else None
        if primary_slug:
            org_agent_slugs.add(primary_slug)

    agents_by_slug: Dict[str, Agent] = {}
    if org_agent_slugs:
        for agent_row in db.query(Agent).filter(Agent.slug.in_(org_agent_slugs)).all():
            agents_by_slug[agent_row.slug] = agent_row

    public_roles = []
    for role in projection["roles"]:
        public_role = dict(role)
        public_role["assignments"] = [
            _publicize_org_assignment(
                assignment, checker, viewer, ip_address,
                agents_by_slug=agents_by_slug,
            )
            for assignment in role.get("assignments", [])
        ]
        public_role["primary_assignee"] = _publicize_primary_assignee(
            role.get("primary_assignee"),
            checker,
            viewer,
            ip_address,
            agents_by_slug=agents_by_slug,
        )
        public_roles.append(public_role)

    return {
        "ecosystem_slug": ecosystem_slug,
        "ecosystem_id": ecosystem.id,
        "roles": public_roles,
        "stats": projection["stats"],
        "timestamp": projection["timestamp"].isoformat() if projection.get("timestamp") else None,
    }


@router.get("/ecosystems/{ecosystem_slug}/organization/coverage")
async def get_ecosystem_organization_coverage(
    request: Request,
    ecosystem_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """Get public-safe org coverage for an ecosystem using the shared projection layer."""
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_organization_coverage",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer
    )

    report = OrgStructureService(db, ecosystem.id, viewer.id if viewer else None).get_role_coverage()
    roles = []
    for role in report.roles:
        role_dict = role.model_dump()
        role_dict["primary_assignee"] = _publicize_primary_assignee(
            role_dict.get("primary_assignee"),
            checker,
            viewer,
            ip_address,
        )
        roles.append(role_dict)

    response = report.model_dump()
    response["ecosystem_slug"] = ecosystem.slug
    response["roles"] = roles
    response["timestamp"] = report.timestamp.isoformat() if report.timestamp else None
    return response


@router.get("/ecosystems/{ecosystem_slug}/categories")
async def get_ecosystem_categories(
    request: Request,
    ecosystem_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get public content categories for an ecosystem.
    
    Only returns categories that:
    1. Are marked as public (is_public=True)
    2. Have at least one content item
    
    Rate limited: 100/hour (anonymous), 500/hour (authenticated)
    """
    
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    # Apply rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_categories",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer
    )
    
    # Query categories that are public AND have content
    # Subquery to count content per category
    content_counts = db.query(
        Content.category_id,
        func.count(Content.id).label('content_count')
    ).filter(
        Content.ecosystem_id == ecosystem.id
    ).group_by(Content.category_id).subquery()
    
    # Query categories with content counts
    categories = db.query(
        ContentCategory,
        content_counts.c.content_count
    ).outerjoin(
        content_counts,
        ContentCategory.id == content_counts.c.category_id
    ).filter(
        ContentCategory.ecosystem_id == ecosystem.id,
        ContentCategory.is_public == True,
        content_counts.c.content_count > 0  # Only categories with content
    ).order_by(
        ContentCategory.display_order,
        ContentCategory.name
    ).all()

    # Add category view styles from cascading config (ecosystem -> admin -> defaults)
    try:
        cfg_mgr = CascadingConfigManager(db)
        content_views, _, _ = cfg_mgr.get_content_views_config(ecosystem.id)
        by_category = content_views.get("by_category") if isinstance(content_views, dict) else None
        by_category = by_category if isinstance(by_category, dict) else {}
    except Exception:
        by_category = {}
    
    return [
        {
            "id": cat.id,
            "slug": cat.slug,
            "name": cat.name,
            "description": cat.description,
            "icon": cat.icon,  # MUI icon name
            "icon_name": cat.icon,  # Alias for backward compatibility
            "default_view_style": (by_category.get(cat.slug) or {}).get("style") if cat.slug else None,
            "content_count": count or 0
        }
        for cat, count in categories
    ]


@router.get("/ecosystems/{ecosystem_slug}/summary")
async def get_ecosystem_summary(
    request: Request,
    ecosystem_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get the AI-generated summary for an ecosystem.

    Returns the ecosystem's summary if one exists, or triggers generation if not.
    The summary provides a visitor-friendly overview of what the ecosystem offers.

    Rate limited: 100/hour (anonymous), 500/hour (authenticated)
    """
    from modules.models import Summary

    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)

    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    # Apply rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_summary",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer
    )

    # Look for existing summary
    summary = db.query(Summary).filter(
        Summary.subject_type == "ecosystem",
        Summary.subject_id == ecosystem.id,
    ).order_by(Summary.version.desc()).first()

    if summary:
        # Return summary data
        extended = summary.extended_data or {}
        return {
            "has_summary": True,
            "summary_id": summary.id,
            "title": summary.title,
            "summary": summary.summary,
            "key_points": summary.key_points or [],
            "tags": summary.tags or [],
            "category": summary.category,
            "sentiment": summary.sentiment,
            "visitor_highlights": extended.get("visitor_highlights", []),
            "best_for": extended.get("best_for", []),
            "confidence": summary.confidence,
            "version": summary.version,
            "created_at": summary.created_at.isoformat() if summary.created_at else None,
            "updated_at": summary.updated_at.isoformat() if summary.updated_at else None,
        }

    # No summary exists - return a flag indicating it needs generation
    # Optionally trigger async generation (fire-and-forget)
    try:
        from modules.services.summary_trigger_service import SummaryTriggerService
        service = SummaryTriggerService(db)
        # Non-blocking trigger - don't wait for completion
        result = service.trigger_summarization(
            subject_type="ecosystem",
            subject_id=ecosystem.id,
            ecosystem_id=ecosystem.id,
            user_id=viewer.id if viewer else None,
            force_refresh=False,
            check_existing=True,
        )
        pending_task_id = result.get("task_id") if result.get("status") == "queued" else None
    except Exception as e:
        logger.warning(f"Failed to trigger ecosystem summary generation: {e}")
        pending_task_id = None

    return {
        "has_summary": False,
        "summary_id": None,
        "title": None,
        "summary": None,
        "key_points": [],
        "tags": [],
        "category": None,
        "sentiment": None,
        "visitor_highlights": [],
        "best_for": [],
        "confidence": None,
        "version": None,
        "created_at": None,
        "updated_at": None,
        "generation_pending": pending_task_id is not None,
        "pending_task_id": pending_task_id,
    }


@router.get("/ecosystems/{ecosystem_slug}/rooms")
async def get_public_ecosystem_rooms(
    request: Request,
    ecosystem_slug: str,
    q: Optional[str] = Query(None, description="Search rooms by slug/name/description/tags"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get public social rooms for an ecosystem.

    Chat-shape rooms are backed by a Conversation; forum-shape rooms
    (room_format='forum') have conversation_id=NULL by design. Both must
    surface here when their visibility_policy makes them public.
    Only rooms with room.is_public == True are returned.
    """
    from modules.conversations.social_rooms import (
        build_room_metadata_from_social_room,
        get_room_metadata,
        is_public_room,
        matches_room_query,
    )

    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_rooms",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer,
    )

    matched: List[Dict[str, Any]] = []
    seen_conversation_ids = set()

    # Deliberately NOT inner-joined to Conversation: forum-shape rooms have
    # conversation_id=NULL by design (engagement runs off social_room_events,
    # not a conversation message stream), and a join silently hides them
    # from public discovery.
    social_rooms = (
        db.query(SocialRoom)
        .options(joinedload(SocialRoom.conversation))
        .filter(SocialRoom.owner_ecosystem_id == ecosystem.id)
        .order_by(SocialRoom.featured.desc(), SocialRoom.created_at.asc())
        .limit(200)
        .all()
    )
    for social_room in social_rooms:
        conv = social_room.conversation  # None for forum-shape rooms
        room = build_room_metadata_from_social_room(social_room)
        if not room.get("is_public"):
            continue
        if q and not matches_room_query({"room": room}, q):
            continue
        if conv:
            seen_conversation_ids.add(conv.id)

        row = {
            "conversation_id": conv.id if conv else None,
            "conversation_slug": conv.slug if conv else None,
            "title": (conv.title if conv else None) or social_room.display_name or f"Room #{social_room.id}",
            "conversation_type": conv.conversation_type if conv else None,
            "message_count": int(conv.message_count or 0) if conv else 0,
            "room": room,
            "social_room_id": social_room.id,
            "visibility_policy": social_room.visibility_policy or {},
        }
        if conv:
            row.update(public_transcript_share_payload(conv, allow_slug_for_public_room=True))
        matched.append(row)

    # Backward-compatible adapter for room conversations that do not yet have a
    # first-class SocialRoom row.
    conversations = (
        db.query(Conversation)
        .filter(Conversation.ecosystem_id == ecosystem.id)
        .order_by(Conversation.created_at.asc())
        .limit(200)
        .all()
    )
    for conv in conversations:
        if conv.id in seen_conversation_ids:
            continue
        meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
        room = get_room_metadata(meta)
        if not room:
            continue
        if not is_public_room(meta):
            continue
        if q and not matches_room_query(meta, q):
            continue

        row = {
            "conversation_id": conv.id,
            "conversation_slug": conv.slug,
            "title": conv.title or f"Room #{conv.id}",
            "conversation_type": conv.conversation_type,
            "message_count": int(conv.message_count or 0),
            "room": room,
        }
        row.update(public_transcript_share_payload(conv, allow_slug_for_public_room=True))
        matched.append(row)

    total = len(matched)
    paged = matched[skip : skip + limit]
    return {"total": total, "skip": skip, "limit": limit, "results": paged}


@router.get("/agents/{agent_slug}/rooms")
async def get_public_agent_rooms(
    request: Request,
    agent_slug: str,
    q: Optional[str] = Query(None, description="Search rooms by slug/name/description/tags"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get public social rooms associated with an agent.

    Chat-shape rooms associate via Conversation.agent_id (scales best);
    forum-shape rooms have no Conversation and associate via RoomMembership.
    Only rooms with room.is_public == True are returned.
    """
    from modules.conversations.social_rooms import (
        build_room_metadata_from_social_room,
        get_room_metadata,
        is_public_room,
        matches_room_query,
    )

    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    agent_perms = checker.can_access(agent, viewer, ip_address)
    if not agent_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="agent_rooms",
        resource_id=agent.id,
        interaction_type="view",
        user=viewer,
    )

    matched: List[Dict[str, Any]] = []
    seen_conversation_ids = set()

    # Eager-load the SocialRoom.conversation relationship — the existing
    # .join() filters in SQL but doesn't populate the relationship attribute,
    # so the `social_room.conversation` access in the loop below used to
    # fire a per-row SELECT (up to 200 with the limit here).
    social_rooms = (
        db.query(SocialRoom)
        .options(joinedload(SocialRoom.conversation))
        .join(Conversation, Conversation.id == SocialRoom.conversation_id)
        .filter(Conversation.agent_id == agent.id)
        .order_by(SocialRoom.featured.desc(), Conversation.created_at.asc())
        .limit(200)
        .all()
    )
    for social_room in social_rooms:
        conv = social_room.conversation
        if not conv:
            continue
        room = build_room_metadata_from_social_room(social_room)
        if not room.get("is_public"):
            continue
        if q and not matches_room_query({"room": room}, q):
            continue
        seen_conversation_ids.add(conv.id)

        row = {
            "conversation_id": conv.id,
            "conversation_slug": conv.slug,
            "title": conv.title or f"Room #{conv.id}",
            "conversation_type": conv.conversation_type,
            "message_count": int(conv.message_count or 0),
            "room": room,
            "social_room_id": social_room.id,
            "visibility_policy": social_room.visibility_policy or {},
        }
        row.update(public_transcript_share_payload(conv, allow_slug_for_public_room=True))
        matched.append(row)

    # Forum-shape rooms have no backing Conversation, so the join above can
    # never surface them; their agent association is RoomMembership.
    member_forum_rooms = (
        db.query(SocialRoom)
        .join(RoomMembership, RoomMembership.room_id == SocialRoom.id)
        .filter(
            RoomMembership.agent_id == agent.id,
            SocialRoom.conversation_id.is_(None),
        )
        .order_by(SocialRoom.featured.desc(), SocialRoom.created_at.asc())
        .limit(200)
        .all()
    )
    for social_room in member_forum_rooms:
        room = build_room_metadata_from_social_room(social_room)
        if not room.get("is_public"):
            continue
        if q and not matches_room_query({"room": room}, q):
            continue
        matched.append({
            "conversation_id": None,
            "conversation_slug": None,
            "title": social_room.display_name or f"Room #{social_room.id}",
            "conversation_type": None,
            "message_count": 0,
            "room": room,
            "social_room_id": social_room.id,
            "visibility_policy": social_room.visibility_policy or {},
        })

    conversations = (
        db.query(Conversation)
        .filter(Conversation.agent_id == agent.id)
        .order_by(Conversation.created_at.asc())
        .limit(200)
        .all()
    )
    for conv in conversations:
        if conv.id in seen_conversation_ids:
            continue
        meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
        room = get_room_metadata(meta)
        if not room:
            continue
        if not is_public_room(meta):
            continue
        if q and not matches_room_query(meta, q):
            continue

        row = {
            "conversation_id": conv.id,
            "conversation_slug": conv.slug,
            "title": conv.title or f"Room #{conv.id}",
            "conversation_type": conv.conversation_type,
            "message_count": int(conv.message_count or 0),
            "room": room,
        }
        row.update(public_transcript_share_payload(conv, allow_slug_for_public_room=True))
        matched.append(row)

    total = len(matched)
    paged = matched[skip : skip + limit]
    return {"total": total, "skip": skip, "limit": limit, "results": paged}


@router.get("/ecosystems/{ecosystem_slug}/conversations")
async def get_public_ecosystem_shareable_conversations(
    request: Request,
    ecosystem_slug: str,
    q: Optional[str] = Query(None, description="Search by conversation title"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get shareable conversations for an ecosystem.

    Only conversations with a minted share-link hash are returned. Access is
    still enforced via :class:`AccessPolicyChecker`, so authenticated-only
    share links won't leak to anonymous viewers. Listed entries link to slug
    URLs because raw share-link tokens are never persisted post-hash.
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_conversations",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer,
    )

    # `message_count` counts real messages only (the model's auto-sync
    # trigger uses modules.conversations.visibility.real_message_filter), so
    # `message_count > 0` is the natural test for "has anything to show".
    # No per-page message walk required.
    query = db.query(Conversation).filter(
        Conversation.ecosystem_id == ecosystem.id,
        Conversation.share_link_token_hash.isnot(None),
        Conversation.access_level != "private",
        Conversation.public_directory_listed == True,  # noqa: E712
        Conversation.message_count > 0,
        # Exclude the platform's own integration/dogfood transcripts ("[ext-int] …").
        exclude_internal_directory_titles(),
    )

    if q:
        search_pattern = f"%{q}%"
        query = query.filter(Conversation.title.ilike(search_pattern))

    query = query.order_by(desc(Conversation.updated_at))
    total = query.count()
    convs = query.offset(skip).limit(limit).all()

    results: List[Dict[str, Any]] = []
    for conv in convs:
        perms = checker.can_access(conv, viewer, ip_address)
        if not perms.view:
            continue

        slug_for_url = getattr(conv, "slug", None) or str(conv.id)
        results.append(
            {
                "conversation_id": conv.id,
                "title": conv.title or f"Conversation #{conv.id}",
                "conversation_type": conv.conversation_type,
                "access_level": conv.access_level,
                "share_url": f"/share/conversation/{slug_for_url}",
                "agent_name": conv.agent.name if getattr(conv, "agent", None) else None,
                "message_count": int(conv.message_count or 0),
                "created_at": conv.created_at.isoformat() if conv.created_at else None,
                "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
            }
        )

    return {"total": total, "skip": skip, "limit": limit, "results": results}


@router.get("/agents/{agent_slug}/conversations")
async def get_public_agent_shareable_conversations(
    request: Request,
    agent_slug: str,
    q: Optional[str] = Query(None, description="Search by conversation title"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get shareable conversations for an agent (directory-listed, link-backed).

    Same rules as GET /ecosystems/{slug}/conversations, filtered by Conversation.agent_id.
    """
    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    agent_perms = checker.can_access(agent, viewer, ip_address)
    if not agent_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="agent_conversations",
        resource_id=agent.id,
        interaction_type="view",
        user=viewer,
    )

    # See ecosystem variant for rationale: `message_count > 0` is the
    # canonical "has anything to show" test (counter is auto-synced to
    # real messages only by the model trigger).
    query = db.query(Conversation).filter(
        Conversation.agent_id == agent.id,
        Conversation.share_link_token_hash.isnot(None),
        Conversation.access_level != "private",
        Conversation.public_directory_listed == True,  # noqa: E712
        Conversation.message_count > 0,
        # Exclude the platform's own integration/dogfood transcripts ("[ext-int] …").
        exclude_internal_directory_titles(),
    )

    if q:
        search_pattern = f"%{q}%"
        query = query.filter(Conversation.title.ilike(search_pattern))

    query = query.order_by(desc(Conversation.updated_at))
    total = query.count()
    convs = query.offset(skip).limit(limit).all()

    results: List[Dict[str, Any]] = []
    for conv in convs:
        perms = checker.can_access(conv, viewer, ip_address)
        if not perms.view:
            continue

        slug_for_url = getattr(conv, "slug", None) or str(conv.id)
        results.append(
            {
                "conversation_id": conv.id,
                "title": conv.title or f"Conversation #{conv.id}",
                "conversation_type": conv.conversation_type,
                "access_level": conv.access_level,
                "share_url": f"/share/conversation/{slug_for_url}",
                "agent_name": conv.agent.name if getattr(conv, "agent", None) else None,
                "message_count": int(conv.message_count or 0),
                "created_at": conv.created_at.isoformat() if conv.created_at else None,
                "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
            }
        )

    return {"total": total, "skip": skip, "limit": limit, "results": results}


@router.get("/agents")
async def get_public_agents(
    request: Request,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    search: Optional[str] = Query(None),
    tags: Optional[List[str]] = Query(None),
    chat_enabled: Optional[bool] = Query(None, description="Filter by chat availability"),
    sort_by: str = Query("recent", pattern="^(recent|popular|rating)$"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get list of public agents across all ecosystems.
    
    Supports filtering and searching.
    Rate limited: 100/hour (anonymous), 500/hour (authenticated)
    """
    
    # Apply rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="agent_browse",
        resource_id=0,
        interaction_type="search" if search else "view",
        user=viewer
    )
    
    # Base query - agents with public/accessible access_level. enabled
    # is the kill switch the degradation/integrity system uses to disable
    # misconfigured or compromised agents; missing it would leak disabled-
    # but-previously-listed agents into public discovery.
    query = db.query(Agent).filter(
        Agent.enabled == True,  # noqa: E712
        Agent.listed == True,  # noqa: E712
        Agent.access_level.in_(['public', 'authenticated', 'direct_link', 'inherit'])
    )
    
    # Filter by tags
    if tags:
        query = query.filter(Agent.tags.overlap(tags))
    
    # Search
    if search:
        search_pattern = f"%{search}%"
        query = query.filter(
            or_(
                Agent.name.ilike(search_pattern),
                Agent.public_description.ilike(search_pattern),
                Agent.persona.ilike(search_pattern)
            )
        )
    
    # Sorting
    if sort_by == "recent":
        query = query.order_by(desc(Agent.created_at))
    elif sort_by == "popular":
        query = query.order_by(desc(Agent.chat_count))
    
    agents_list = query.all()

    # Check permissions
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)

    # Jobs + scheduled work (public-safe) for cards/listing
    jobs_by_agent_id: Dict[int, Dict[str, Any]] = {}
    try:
        jobs_by_agent_id = _load_public_jobs_for_agents(db, agent_ids=[a.id for a in agents_list], viewer=viewer)
    except Exception:
        jobs_by_agent_id = {}

    # Content authored count per agent (high-signal metric)
    content_counts_by_agent: Dict[int, int] = {}
    try:
        agent_ids = [a.id for a in agents_list]
        if agent_ids:
            content_counts = (
                db.query(Content.created_by_agent_id, func.count(Content.id))
                .filter(Content.created_by_agent_id.in_(agent_ids))
                .group_by(Content.created_by_agent_id)
                .all()
            )
            content_counts_by_agent = {agent_id: count for agent_id, count in content_counts}
    except Exception:
        content_counts_by_agent = {}
    
    result = []
    for agent in agents_list:
        perms = checker.can_access(agent, viewer, ip_address)
        if perms.view:
            agent_data = checker.build_public_agent_payload(agent, viewer, ip_address, perms)
            can_chat = bool(agent_data.get('can_chat'))
            agent_data['is_platform_agent'] = bool(getattr(agent, "is_platform_agent", False))

            # Include ecosystem info
            if agent.ecosystem:
                agent_data['ecosystem'] = {
                    'id': agent.ecosystem.id,
                    'slug': agent.ecosystem.slug,
                    'name': agent.ecosystem.name,
                    'access_level': agent.ecosystem.access_level
                }
                try:
                    agent_data["is_primary_agent"] = bool(agent.ecosystem.primary_agent_id == agent.id)
                except Exception:
                    agent_data["is_primary_agent"] = False

            # Agent focus status (what they're currently working on)
            try:
                agent_data["focus_status"] = agent.focus_status
            except Exception:
                agent_data["focus_status"] = None

            # Jobs + scheduled work summary (no prompts)
            try:
                j = jobs_by_agent_id.get(int(agent.id)) or {}
                agent_data["job_stack"] = j.get("job_stack") if isinstance(j.get("job_stack"), list) else []
                agent_data["scheduled_tasks_enabled_count"] = int(j.get("scheduled_tasks_enabled_count") or 0)
                agent_data["next_scheduled_run_at"] = j.get("next_scheduled_run_at")
            except Exception:
                agent_data["job_stack"] = []
                agent_data["scheduled_tasks_enabled_count"] = 0
                agent_data["next_scheduled_run_at"] = None

            # Add degradation/health status for UI indicators
            try:
                health_status = _get_agent_degradation_status(db, agent.id, agent.ecosystem_id)
                agent_data['health_status'] = health_status['status']
                agent_data['health_reason'] = health_status['reason']
                agent_data['health_detail'] = health_status.get('health_detail')
                agent_data['is_degraded'] = health_status['is_degraded']
            except Exception:
                agent_data['health_status'] = 'healthy'
                agent_data['health_reason'] = None
                agent_data['health_detail'] = None
                agent_data['is_degraded'] = False

            # Content authored count (high-signal engagement metric)
            agent_data['content_authored_count'] = content_counts_by_agent.get(agent.id, 0)

            result.append(agent_data)

    if chat_enabled is not None:
        result = [a for a in result if bool(a.get("can_chat")) is chat_enabled]

    total = len(result)
    result = result[skip:skip + limit]

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": result
    }


@router.get("/agents/{agent_slug}")
async def get_public_agent(
    request: Request,
    agent_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get detailed information about a specific public agent.
    
    Rate limited: 100/hour (anonymous), 500/hour (authenticated)
    """
    
    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Apply rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="agent",
        resource_id=agent.id,
        interaction_type="view",
        user=viewer
    )
    
    # Check permissions
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    if _allow_admin_setup_guest_access(agent, viewer):
        perms = PermissionSet(discover=True, view=True, interact=True)
    else:
        perms = checker.can_access(agent, viewer, ip_address)
    
    if not perms.view:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Increment view count
    agent.view_count += 1
    db.commit()
    
    # Log interaction
    log_public_interaction(db, 'agent', agent.id, 'view', viewer, ip_address)
    
    # Get sanitized data
    data = checker.build_public_agent_payload(agent, viewer, ip_address, perms)
    data['is_platform_agent'] = bool(getattr(agent, "is_platform_agent", False))
    
    # Include ecosystem info
    if agent.ecosystem:
        data['ecosystem'] = {
            'id': agent.ecosystem.id,
            'slug': agent.ecosystem.slug,
            'name': agent.ecosystem.name,
            'logo_url': agent.ecosystem.logo_url,
            'access_level': agent.ecosystem.access_level
        }
        try:
            data["is_primary_agent"] = bool(agent.ecosystem.primary_agent_id == agent.id)
        except Exception:
            data["is_primary_agent"] = False

    # Agent focus status (what they're currently working on)
    try:
        data["focus_status"] = agent.focus_status
    except Exception:
        data["focus_status"] = None

    # Include reviews summary
    reviews = db.query(
        func.count(AgentReview.id).label('count'),
        func.avg(AgentReview.rating).label('avg_rating'),
        func.avg(AgentReview.performance_rating).label('avg_performance'),
        func.avg(AgentReview.ease_of_use_rating).label('avg_ease')
    ).filter(AgentReview.agent_id == agent.id).first()
    
    data['reviews'] = {
        'count': reviews.count or 0,
        'average_rating': round(reviews.avg_rating, 2) if reviews.avg_rating else None,
        'average_performance': round(reviews.avg_performance, 2) if reviews.avg_performance else None,
        'average_ease_of_use': round(reviews.avg_ease, 2) if reviews.avg_ease else None
    }

    # Include what this agent has chosen to expose publicly (for graceful UI messaging)
    try:
        data["display_config"] = checker.get_display_config(agent, viewer)
    except Exception:
        data["display_config"] = {}
    
    # Add resource references
    ecosystem_slug = agent.ecosystem.slug if agent.ecosystem else None
    agent_ref = create_resource_reference(
        "agent",
        agent.id,
        db,
        ecosystem_slug=ecosystem_slug,
        display_name=agent.name,
        slug=agent.slug
    )
    ecosystem_ref = None
    if agent.ecosystem:
        ecosystem_ref = create_resource_reference(
            "ecosystem",
            agent.ecosystem_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    
    resource_refs = {}
    if agent_ref:
        resource_refs["agent"] = agent_ref.to_dict()
    if ecosystem_ref:
        resource_refs["ecosystem"] = ecosystem_ref.to_dict()
    
    data['resource_refs'] = resource_refs
    data['display_name'] = getattr(agent, "display_name", None) or agent.name

    # Jobs + scheduled work (public-safe, no prompts)
    try:
        j = _load_public_jobs_for_agents(db, agent_ids=[int(agent.id)], viewer=viewer).get(int(agent.id)) or {}
        data["job_stack"] = j.get("job_stack") if isinstance(j.get("job_stack"), list) else []
        data["scheduled_tasks_enabled_count"] = int(j.get("scheduled_tasks_enabled_count") or 0)
        data["next_scheduled_run_at"] = j.get("next_scheduled_run_at")
        data["jobs"] = j.get("jobs") if isinstance(j.get("jobs"), list) else []
    except Exception:
        data["job_stack"] = []
        data["scheduled_tasks_enabled_count"] = 0
        data["next_scheduled_run_at"] = None
        data["jobs"] = []

    # Add degradation/health status for UI indicators
    try:
        health_status = _get_agent_degradation_status(db, agent.id, agent.ecosystem_id)
        data['health_status'] = health_status['status']
        data['health_reason'] = health_status['reason']
        data['health_detail'] = health_status.get('health_detail')
        data['is_degraded'] = health_status['is_degraded']
    except Exception:
        data['health_status'] = 'healthy'
        data['health_reason'] = None
        data['health_detail'] = None
        data['is_degraded'] = False

    # Content authored count (high-signal engagement metric)
    try:
        content_count = db.query(func.count(Content.id)).filter(
            Content.created_by_agent_id == agent.id
        ).scalar() or 0
        data['content_authored_count'] = content_count
    except Exception:
        data['content_authored_count'] = 0

    # Synthesized "what this agent can actually do" card, built from the public
    # payload already assembled above (no extra queries). Single source shared
    # with the A2A skill descriptor so humans and agents see one description.
    try:
        from modules.services.agent_capability_card import build_capability_card
        data['capability_card'] = build_capability_card(data)
    except Exception:
        data['capability_card'] = None

    # Polymorphic dynamic links (entity_links joined with link_platforms),
    # including any unfurl preview. Same shape + serializer as user profiles.
    try:
        from fastapi.encoders import jsonable_encoder
        from modules.services.entity_link_service import get_public_links_for_subject
        data['links'] = jsonable_encoder(
            get_public_links_for_subject(db, "agent", agent.id)
        )
    except Exception:
        data['links'] = []

    return data


# ============================================================
# PUBLIC VISION CAPABILITY
# ============================================================

# Vision-related MCP tools from the vision server
_VISION_MCP_TOOLS = [
    "analyze_image",
    "extract_text_from_image",
    "describe_image",
    "analyze_document",
    "analyze_chart",
]

# Supported image formats
_SUPPORTED_IMAGE_FORMATS = [
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/bmp",
]


def _check_public_agent_vision_capability(agent: Agent, db: Session) -> Dict[str, Any]:
    """
    Check if a public agent has vision capability.

    Vision capability is determined by:
    1. Having the image-analyst job installed
    2. Having access to vision MCP tools

    Returns dict with:
    - has_vision: bool
    - vision_tools: list of available vision tools
    - supported_formats: list of supported image formats
    """
    from modules.models import (
        AgentJobAssignment,
        JobInstall,
        JobRelease,
        JobTemplate,
    )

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
    except Exception:
        pass

    # Check if agent has vision MCP tools available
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
            available_tools = [t for t in _VISION_MCP_TOOLS if t in tool_names]
            mcp_tools_available = len(available_tools) > 0
    except Exception:
        # Fallback: if image-analyst job is installed, assume tools are available
        if has_image_analyst_job:
            available_tools = _VISION_MCP_TOOLS.copy()
            mcp_tools_available = True

    # Vision is available if we have the job OR MCP tools are accessible
    has_vision = has_image_analyst_job or mcp_tools_available

    return {
        "has_vision": has_vision,
        "vision_tools": available_tools if has_vision else [],
        "supported_formats": _SUPPORTED_IMAGE_FORMATS if has_vision else [],
    }


@router.get("/agents/{agent_slug}/memories")
async def get_public_agent_memories(
    request: Request,
    agent_slug: str,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    category: Optional[str] = Query(None, description="Filter by memory_category"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """Public-facing list of memories an agent has chosen to surface on
    its profile.

    Returns only memories with ``visibility='public'``. Authenticated
    ecosystem members additionally see ``visibility='ecosystem'``
    memories for agents in their own ecosystem. Private memories
    (errors, performance failures, internal reflection) are never
    returned by this endpoint.

    The query runs through ``AdminSessionLocal`` because cross-tenant
    viewers (anonymous visitors, users from other ecosystems) must be
    able to read a public-marked memory regardless of their RLS
    context. Application-level filtering on ``visibility`` enforces
    the privacy boundary instead.

    Shape:
        {
          "agent": {"id", "slug", "name", "ecosystem_slug"},
          "memories": [
            {
              "id", "memory_id", "category", "content",
              "importance_score", "created_at", "visibility",
              "source_conversation_id"  # null when private
            },
            ...
          ],
          "total": N,
          "has_more": bool,
        }
    """
    from modules.database import AdminSessionLocal
    from modules.models import AgentMemory

    # Resolve agent (anon-safe tenant-filtered db lookup).
    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Rate limit — memories are lightweight but still worth capping.
    await rate_limit_public_endpoint(
        request,
        resource_type="agent",
        resource_id=agent.id,
        interaction_type="view",
        user=viewer,
    )

    # Access-policy gate mirrors the main agent endpoint.
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    if _allow_admin_setup_guest_access(agent, viewer):
        perms = PermissionSet(discover=True, view=True, interact=True)
    else:
        perms = checker.can_access(agent, viewer, ip_address)
    if not perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    # Decide visibility scope.
    #   - public:          visibility='public'
    #   - ecosystem+:      visibility IN ('public','ecosystem') — requires
    #                      the viewer to be a member of this agent's ecosystem
    visibility_levels: List[str] = ["public"]
    if viewer is not None and agent.ecosystem_id is not None:
        from modules.models import UserEcosystemMembership
        is_member = (
            db.query(UserEcosystemMembership)
            .filter(
                UserEcosystemMembership.user_id == viewer.id,
                UserEcosystemMembership.ecosystem_id == agent.ecosystem_id,
            )
            .first()
            is not None
        )
        if is_member or getattr(viewer, "is_superuser", False):
            visibility_levels.append("ecosystem")

    admin_db = AdminSessionLocal()
    try:
        q = admin_db.query(AgentMemory).filter(
            AgentMemory.entity_type == "agent",
            AgentMemory.entity_id == agent.id,
            AgentMemory.ecosystem_id == agent.ecosystem_id,
            AgentMemory.visibility.in_(visibility_levels),
            # Exclude superseded memories (valid_to IS NULL is the "currently valid" marker).
            AgentMemory.valid_to.is_(None),
        )
        if category:
            q = q.filter(AgentMemory.memory_category == category)

        total = q.count()
        rows = (
            q.order_by(AgentMemory.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

        memories = [
            {
                "id": m.id,
                "memory_id": m.memory_id,
                "category": m.memory_category,
                "memory_type": m.memory_type,
                "content": m.content,
                "importance_score": m.importance_score,
                "created_at": m.created_at.isoformat() if m.created_at else None,
                "visibility": m.visibility,
                "source_conversation_id": m.source_conversation_id,
            }
            for m in rows
        ]
    finally:
        admin_db.close()

    log_public_interaction(db, "agent", agent.id, "view_memories", viewer, ip_address)

    return {
        "agent": {
            "id": agent.id,
            "slug": agent.slug,
            "name": agent.name,
            "ecosystem_slug": agent.ecosystem.slug if agent.ecosystem else None,
        },
        "memories": memories,
        "total": total,
        "has_more": (offset + len(memories)) < total,
        "visibility_scope": visibility_levels,
    }


@router.get("/agents/{agent_slug}/performance")
async def get_public_agent_performance(
    request: Request,
    agent_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """Aggregate "performance history" surface for one agent.

    Combines signals that already exist in the platform but aren't
    currently propagated to any user-visible view:

      - Degradation history: scope=agent rows for this agent, most
        recent first. Shows when the agent was degraded/disabled and
        the threshold that triggered it.
      - Eval results: any EvalDataset targeting this agent slug,
        with its current baseline run's score + latest run's delta.
      - Memory counts: quick tally of public vs ecosystem vs private
        (counts only — content is at /memories).

    Open to anonymous viewers. All fields are aggregate / non-
    sensitive; the per-memory content gate stays at /memories.
    """
    from modules.database import AdminSessionLocal
    from modules.models import (
        AgentMemory, DegradationState, EvalDataset, EvalRun,
    )

    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    await rate_limit_public_endpoint(
        request,
        resource_type="agent",
        resource_id=agent.id,
        interaction_type="view",
        user=viewer,
    )

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    if _allow_admin_setup_guest_access(agent, viewer):
        perms = PermissionSet(discover=True, view=True, interact=True)
    else:
        perms = checker.can_access(agent, viewer, ip_address)
    if not perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    admin_db = AdminSessionLocal()
    try:
        # --- Degradation history ---
        deg_rows = (
            admin_db.query(DegradationState)
            .filter(
                DegradationState.scope == "agent",
                DegradationState.entity_id == agent.id,
            )
            .order_by(DegradationState.created_at.desc())
            .limit(20)
            .all()
        )
        degradation_history = [
            {
                "status": d.status,
                "reason": d.reason,
                "triggered_by": d.triggered_by,
                "threshold_key": d.threshold_key,
                "threshold_value": d.threshold_value,
                "actual_value": d.actual_value,
                "degraded_at": d.degraded_at.isoformat() if d.degraded_at else None,
                "recovered_at": d.recovered_at.isoformat() if d.recovered_at else None,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in deg_rows
        ]

        # --- Eval datasets targeting this agent ---
        datasets = (
            admin_db.query(EvalDataset)
            .filter(EvalDataset.agent_slug == agent.slug)
            .all()
        )
        eval_entries: List[Dict[str, Any]] = []
        for ds in datasets:
            baseline = None
            if ds.baseline_run_id:
                baseline = (
                    admin_db.query(EvalRun)
                    .filter(EvalRun.id == ds.baseline_run_id)
                    .first()
                )
            latest = (
                admin_db.query(EvalRun)
                .filter(
                    EvalRun.dataset_id == ds.id,
                    EvalRun.status == "completed",
                )
                .order_by(EvalRun.created_at.desc())
                .first()
            )
            eval_entries.append({
                "dataset_slug": ds.slug,
                "dataset_name": ds.name,
                "baseline_score": baseline.overall_score if baseline else None,
                "latest_score": latest.overall_score if latest else None,
                "latest_regression_severity": latest.regression_severity if latest else None,
                "latest_baseline_delta": latest.baseline_delta if latest else None,
                "latest_run_at": latest.created_at.isoformat() if latest and latest.created_at else None,
            })

        # --- Memory counts (no content — just the shape of what the
        #     agent has persisted) ---
        mem_q = admin_db.query(AgentMemory).filter(
            AgentMemory.entity_type == "agent",
            AgentMemory.entity_id == agent.id,
            AgentMemory.valid_to.is_(None),
        )
        memory_counts = {
            "total": mem_q.count(),
            "public": mem_q.filter(AgentMemory.visibility == "public").count(),
            "ecosystem": mem_q.filter(AgentMemory.visibility == "ecosystem").count(),
            "private": mem_q.filter(AgentMemory.visibility == "private").count(),
        }

        # --- Current status summary ---
        current_status = "healthy"
        for d in deg_rows:
            if d.recovered_at is None:
                if d.status in ("degraded", "disabled", "maintenance"):
                    current_status = d.status
                    break
    finally:
        admin_db.close()

    log_public_interaction(
        db, "agent", agent.id, "view_performance", viewer, ip_address,
    )

    return {
        "agent": {
            "id": agent.id,
            "slug": agent.slug,
            "name": agent.name,
            "ecosystem_slug": agent.ecosystem.slug if agent.ecosystem else None,
            "enabled": bool(agent.enabled),
        },
        "current_status": current_status,
        "degradation_history": degradation_history,
        "eval_datasets": eval_entries,
        "memory_counts": memory_counts,
    }


@router.get("/agents/{agent_slug}/vision-capability")
async def get_public_agent_vision_capability(
    request: Request,
    agent_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Check if a public agent has vision (image analysis) capability.

    Returns information about:
    - Whether vision is available
    - Which vision tools are accessible
    - Supported image formats

    Rate limited: 100/hour (anonymous), 500/hour (authenticated)
    """
    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Apply rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="agent",
        resource_id=agent.id,
        interaction_type="view",
        user=viewer
    )

    # Check permissions - need at least view access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    if _allow_admin_setup_guest_access(agent, viewer):
        perms = PermissionSet(discover=True, view=True, interact=True)
    else:
        perms = checker.can_access(agent, viewer, ip_address)

    if not perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    capability = _check_public_agent_vision_capability(agent, db)
    return capability

