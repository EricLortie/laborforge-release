# modules/api/public/catalogs.py
"""Public catalogs: categories, tags, conversations directory, jobs, skills, workflows, rooms, bug reports."""

import hashlib
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import and_, case, desc, func, or_
from sqlalchemy.orm import Session

from modules.api.dependencies import get_current_user_optional
from modules.api.public.status import _summary_one_liner
from modules.api.public.utils import (
    GENERIC_PUBLIC_ERROR,
    get_client_ip,
    log_public_interaction,
    logger,
    public_transcript_share_payload,
)
from modules.database import get_db
from modules.middleware import rate_limit_public_endpoint
from modules.models import (
    Agent,
    AgentJobAssignment,
    BugReport,
    Content,
    Conversation,
    Ecosystem,
    JobInstall,
    JobRelease,
    JobTemplate,
    LangGraphWorkflow,
    UserEcosystemMembership,
    Message,
    Skill,
    SocialRoom,
    SocialRoomSubscription,
    Summary,
    User,
)
from modules.permissions.access_policy import CONVERSATION_ACCESS_DEFAULTS, AccessPolicyChecker
from modules.utils.resource_reference import create_resource_reference
from modules.api.public.shared_conversation_serialize import (
    batch_agent_map_for_messages,
    build_public_message_payload,
    collect_tool_names,
    enrich_public_conversation_envelope,
    resolve_sender_label,
)
from modules.conversations.visibility import exclude_internal_directory_titles, is_real_message

router = APIRouter()


def _is_publicly_listed_social_room(db: Session, conversation: Conversation) -> bool:
    """Whether a social-room conversation is intentionally visible in public indexes."""
    if not bool(getattr(conversation, "is_social_room", False)):
        return False

    social_room = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation.id).first()
    policy = social_room.visibility_policy if social_room and isinstance(social_room.visibility_policy, dict) else {}
    if policy.get("discover") == "public":
        return True

    meta = conversation.conversation_metadata if isinstance(conversation.conversation_metadata, dict) else {}
    room = meta.get("room") if isinstance(meta.get("room"), dict) else {}
    return bool(room.get("is_public"))


def _is_public_directory_listed_share(conversation: Conversation) -> bool:
    """Whether a conversation is indexed in the public directory via slug-based URLs."""
    if getattr(conversation, "access_level", None) != "public":
        return False
    if not bool(getattr(conversation, "public_directory_listed", False)):
        return False
    return bool(getattr(conversation, "share_link_token_hash", None))


@router.get("/categories")
async def get_categories(db: Session = Depends(get_db)):
    """Get all available ecosystem categories."""
    
    # Get unique categories from public ecosystems (listed + public access)
    result = db.query(func.unnest(Ecosystem.categories).label('category')).filter(
        Ecosystem.listed == True,
        Ecosystem.access_level == 'public'
    ).distinct().all()
    
    categories = [r.category for r in result if r.category]
    return {"categories": sorted(categories)}


@router.get("/tags")
async def get_tags(
    resource_type: str = Query("ecosystem", pattern="^(ecosystem|agent)$"),
    db: Session = Depends(get_db)
):
    """Get all available tags for ecosystems or agents."""
    
    if resource_type == "ecosystem":
        result = db.query(func.unnest(Ecosystem.tags).label('tag')).filter(
            Ecosystem.listed == True
        ).distinct().all()
    else:  # agent
        result = db.query(func.unnest(Agent.tags).label('tag')).filter(
            Agent.listed == True,
            Agent.access_level.in_(['public', 'authenticated', 'inherit'])
        ).distinct().all()
    
    tags = [r.tag for r in result if r.tag]
    return {"tags": sorted(tags)}


# ============================================================
# SHARED CONVERSATIONS
# ============================================================

@router.get("/conversations")
async def list_public_shareable_conversations(
    request: Request,
    q: Optional[str] = Query(None, description="Search by conversation title"),
    ecosystem_slug: Optional[str] = Query(None, description="Filter by ecosystem slug"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Platform-wide directory of shareable conversations.

    Only conversations whose owner has minted a share-link hash are considered
    (i.e. they explicitly opted into being shared). Access is still enforced
    via :class:`AccessPolicyChecker`, so authenticated-only share links won't
    leak to anonymous viewers. Listed entries link to slug-based URLs because
    raw share-link tokens are never persisted post-hash.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="conversations",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)

    eco_slug = (ecosystem_slug or "").strip() or None
    eco_id: Optional[int] = None
    if eco_slug:
        eco = db.query(Ecosystem).filter(Ecosystem.slug == eco_slug).first()
        if not eco:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        eco_perms = checker.can_access(eco, viewer, ip_address)
        if not eco_perms.view:
            raise HTTPException(status_code=403, detail="Access denied")
        eco_id = eco.id

    query = db.query(Conversation).filter(
        Conversation.share_link_token_hash.isnot(None),
        # Public directory should only list conversations that are readable without auth.
        # Authenticated-only share links should remain accessible via direct token + sign-in,
        # but should never appear in the public index.
        Conversation.access_level == "public",
        # Curated directory only (prevents random one-off guest chats from becoming "slop" in /discover).
        Conversation.public_directory_listed == True,  # noqa: E712
        # Keep the platform's own integration/dogfood transcripts ("[ext-int] …")
        # out of the curated directory; they remain reachable by direct share link.
        exclude_internal_directory_titles(),
    )

    if eco_id is not None:
        query = query.filter(Conversation.ecosystem_id == eco_id)

    if q:
        search_pattern = f"%{q}%"
        query = query.filter(Conversation.title.ilike(search_pattern))

    # Bound scan so we can compute a correct "total" after permission filtering.
    candidates = query.order_by(desc(Conversation.updated_at)).limit(4000).all()

    # Cache ecosystem permission checks (many conversations share the same ecosystem).
    eco_cache: Dict[int, bool] = {}
    eligible: List[Conversation] = []
    for conv in candidates:
        try:
            if conv.ecosystem_id is None:
                continue

            can_view_eco = eco_cache.get(int(conv.ecosystem_id))
            if can_view_eco is None:
                eco_obj = db.query(Ecosystem).filter(Ecosystem.id == conv.ecosystem_id).first()
                if not eco_obj:
                    eco_cache[int(conv.ecosystem_id)] = False
                    continue
                eco_cache[int(conv.ecosystem_id)] = bool(checker.can_access(eco_obj, viewer, ip_address).view)
                can_view_eco = eco_cache[int(conv.ecosystem_id)]
            if not can_view_eco:
                continue

            perms = checker.can_access(conv, viewer, ip_address)
            if not perms.view:
                continue

            if not getattr(conv, "share_link_token_hash", None):
                continue

            eligible.append(conv)
        except Exception:
            # Never fail the directory due to a single bad row; just skip.
            continue

    total = len(eligible)
    paged_convs = eligible[skip : skip + limit]

    # Batch load ecosystems for paged results
    eco_ids = sorted({int(c.ecosystem_id) for c in paged_convs if c.ecosystem_id is not None})
    eco_map: Dict[int, Ecosystem] = {}
    if eco_ids:
        for eco_obj in db.query(Ecosystem).filter(Ecosystem.id.in_(eco_ids)).all():
            eco_map[int(eco_obj.id)] = eco_obj

    # Batch load agent participants for paged results
    agent_ids: List[int] = []
    for c in paged_convs:
        try:
            agent_ids.append(int(c.agent_id))
        except Exception:
            pass
        try:
            parts = c.participants or []
            if isinstance(parts, list):
                for p in parts:
                    if isinstance(p, dict) and p.get("type") == "agent" and p.get("id") is not None:
                        try:
                            agent_ids.append(int(p.get("id")))
                        except Exception:
                            continue
        except Exception:
            continue
    agent_ids = sorted(set([a for a in agent_ids if isinstance(a, int)]))
    agent_map: Dict[int, Agent] = {}
    if agent_ids:
        for a in db.query(Agent).filter(Agent.id.in_(agent_ids)).all():
            agent_map[int(a.id)] = a

    # Batch load summaries for paged results (if present)
    conv_ids = [int(c.id) for c in paged_convs]
    summary_map: Dict[int, Summary] = {}
    if conv_ids:
        for s in db.query(Summary).filter(
            Summary.subject_type == "conversation",
            Summary.subject_id.in_(conv_ids),
        ).all():
            try:
                summary_map[int(s.subject_id)] = s
            except Exception:
                continue

    results: List[Dict[str, Any]] = []
    for conv in paged_convs:
        # The directory uses slug-based URLs; raw share tokens don't outlive issuance.
        if not getattr(conv, "share_link_token_hash", None):
            continue
        slug_for_url = getattr(conv, "slug", None) or str(conv.id)

        eco_obj = eco_map.get(int(conv.ecosystem_id)) if conv.ecosystem_id is not None else None

        # Resolve agent participants (agent-only; user participants remain private)
        participant_agent_ids: List[int] = []
        try:
            participant_agent_ids.append(int(conv.agent_id))
        except Exception:
            pass
        try:
            parts = conv.participants or []
            if isinstance(parts, list):
                for p in parts:
                    if isinstance(p, dict) and p.get("type") == "agent" and p.get("id") is not None:
                        try:
                            participant_agent_ids.append(int(p.get("id")))
                        except Exception:
                            continue
        except Exception:
            pass
        participant_agent_ids = list(dict.fromkeys([a for a in participant_agent_ids if isinstance(a, int)]).keys())

        agent_participants: List[Dict[str, Any]] = []
        for aid in participant_agent_ids[:12]:
            a = agent_map.get(int(aid))
            if not a:
                continue
            agent_participants.append({"id": a.id, "slug": a.slug, "name": a.name})

        s = summary_map.get(int(conv.id))
        summary_payload = None
        if s:
            summary_payload = {
                "found": True,
                "summary_id": s.id,
                "title": s.title,
                "summary": s.summary,
                "one_liner": _summary_one_liner(s),
                "status": s.status,
                "sentiment": s.sentiment,
                "category": s.category,
                "tags": s.tags,
                "updated_at": s.updated_at.isoformat() if s.updated_at else None,
            }

        results.append(
            {
                "conversation_id": conv.id,
                "title": conv.title or f"Conversation #{conv.id}",
                "conversation_type": conv.conversation_type,
                "message_count": int(conv.message_count or 0),
                "updated_at": conv.updated_at,
                "created_at": conv.created_at,
                "access_level": getattr(conv, "access_level", None),
                "share_url": f"/share/conversation/{slug_for_url}",
                "agent_participants": agent_participants,
                "summary": summary_payload,
                "ecosystem": {
                    "id": eco_obj.id if eco_obj else None,
                    "slug": eco_obj.slug if eco_obj else None,
                    "name": eco_obj.name if eco_obj else None,
                    "logo_url": getattr(eco_obj, "logo_url", None) if eco_obj else None,
                    "access_level": getattr(eco_obj, "access_level", None) if eco_obj else None,
                },
            }
        )

    return {"total": total, "skip": skip, "limit": limit, "results": results}

@router.get("/conversations/{share_token}")
async def get_shared_conversation(
    request: Request,
    share_token: str,
    password: Optional[str] = Query(
        None,
        description="Optional password for protected share links"
    ),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """Fetch a conversation shared by token or a public social room by slug."""

    # Treat the path segment as a raw share token first (hash + lookup),
    # then fall back to slug-based public-directory access below.
    from modules.security.token_security import hash_token as _hash_share_token
    try:
        share_token_hash = _hash_share_token(share_token) if share_token else None
    except ValueError:
        share_token_hash = None
    conversation = None
    if share_token_hash:
        conversation = db.query(Conversation).filter(
            Conversation.share_link_token_hash == share_token_hash
        ).first()
    resolved_by_share_token = conversation is not None

    if conversation is None:
        conversation = db.query(Conversation).filter(
            Conversation.slug == share_token
        ).first()

    if not conversation or conversation.access_level == 'private':
        raise HTTPException(status_code=404, detail="Shared conversation not found")

    if not resolved_by_share_token and not (
        _is_publicly_listed_social_room(db, conversation)
        or _is_public_directory_listed_share(conversation)
    ):
        raise HTTPException(status_code=404, detail="Shared conversation not found")

    if resolved_by_share_token and conversation.share_link_expires_at and datetime.now(timezone.utc) > conversation.share_link_expires_at:
        raise HTTPException(status_code=410, detail="Share link expired")

    if conversation.access_level == 'authenticated' and viewer is None:
        raise HTTPException(status_code=401, detail="Authentication required to view this conversation")

    if resolved_by_share_token and conversation.share_link_password_hash:
        if not password or hashlib.sha256(password.encode('utf-8')).hexdigest() != conversation.share_link_password_hash:
            raise HTTPException(status_code=401, detail="Password required for this conversation")

    await rate_limit_public_endpoint(
        request,
        resource_type="conversation_share",
        resource_id=conversation.id,
        interaction_type="view",
        user=viewer
    )

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    perms = checker.can_access(conversation, viewer, ip_address)

    if not perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    sanitized = checker.sanitize_for_public(conversation, 'conversation', perms)
    sanitized['can_interact'] = perms.interact
    sanitized = enrich_public_conversation_envelope(sanitized, conversation)

    conversation_config = checker._merge_config(
        conversation.access_config,
        CONVERSATION_ACCESS_DEFAULTS
    )

    # Read-time defense in depth. The conversation counter trigger
    # already keeps `message_count` honest (real messages only), but if
    # any debris row exists in the DB we don't want to render it as an
    # empty bubble in the transcript view — `is_real_message` is the
    # same check used by the counter trigger.
    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conversation.id)
        .order_by(Message.created_at.asc())
        .all()
    )
    messages = [m for m in messages if is_real_message(m)]

    agent_by_id = batch_agent_map_for_messages(db, messages)

    sanitized_messages = []
    for msg in messages:
        sender_label = resolve_sender_label(
            msg,
            conversation=conversation,
            conversation_config=conversation_config,
            agent_by_id=agent_by_id,
        )
        tool_names = collect_tool_names(msg)
        tool_names = [t for t in (dict.fromkeys(tool_names).keys()) if t]  # de-dupe, preserve order

        sanitized_messages.append(
            build_public_message_payload(
                msg,
                sender_label=sender_label,
                tool_names=tool_names,
            )
        )

    conversation.view_count += 1
    db.commit()

    log_public_interaction(db, 'conversation', conversation.id, 'view', viewer, ip_address)

    return {
        "conversation": sanitized,
        "messages": sanitized_messages,
        # Keep both keys for backward/forward compatibility:
        # - frontend originally expected "visibility"
        # - backend uses "access_level" as the canonical name
        "access_level": conversation.access_level,
        "visibility": conversation.access_level,
        # Agent identity for shared views (safe: user identity still governed by access_config).
        "agent": {
            "id": conversation.agent.id if conversation.agent else None,
            "slug": conversation.agent.slug if conversation.agent else None,
            "name": conversation.agent.name if conversation.agent else None,
        } if conversation.agent else None,
        "requires_password": bool(conversation.share_link_password_hash)
    }


# ============================================================
# STATISTICS
# ============================================================

@router.get("/jobs")
async def get_public_jobs_catalog(
    request: Request,
    search: Optional[str] = Query(None, description="Search by name or description"),
    category: Optional[str] = Query(None, description="Filter by category"),
    exclude_categories: Optional[List[str]] = Query(
        None,
        description="Drop these categories from the catalog (case-insensitive); "
        "lets curated surfaces skip foundational tiers like 'baseline'",
    ),
    sort_by: str = Query("popular", pattern="^(popular|recent|alphabetical)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get public job template catalog.

    Returns job templates that are published and visible to the public
    (excludes superuser_only visibility).
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="jobs_catalog",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    # Base query - exclude superuser_only jobs
    query = (
        db.query(JobTemplate)
        .filter(JobTemplate.visibility != "superuser_only")
        .filter(JobTemplate.is_published == True)  # noqa: E712
    )

    # Search filter
    if search:
        search_term = f"%{search}%"
        query = query.filter(
            or_(
                JobTemplate.display_name.ilike(search_term),
                JobTemplate.description.ilike(search_term),
                JobTemplate.slug.ilike(search_term),
            )
        )

    # Category filter
    if category:
        query = query.filter(JobTemplate.category == category)

    if exclude_categories:
        excluded = [c.strip().lower() for c in exclude_categories if c and c.strip()]
        if excluded:
            query = query.filter(
                or_(
                    JobTemplate.category.is_(None),
                    func.lower(JobTemplate.category).notin_(excluded),
                )
            )

    # Get total count before pagination
    total = query.count()

    # Sorting
    if sort_by == "alphabetical":
        query = query.order_by(JobTemplate.display_name.asc())
    elif sort_by == "recent":
        query = query.order_by(JobTemplate.created_at.desc())
    else:  # popular - by install count
        # Subquery to count installs per template
        install_count_subq = (
            db.query(
                JobRelease.template_id,
                func.count(JobInstall.id).label("install_count"),
            )
            .join(JobInstall, JobInstall.release_id == JobRelease.id)
            .group_by(JobRelease.template_id)
            .subquery()
        )
        query = (
            query.outerjoin(install_count_subq, JobTemplate.id == install_count_subq.c.template_id)
            .order_by(func.coalesce(install_count_subq.c.install_count, 0).desc(), JobTemplate.display_name.asc())
        )

    # Apply pagination
    templates = query.offset(skip).limit(limit).all()

    # Batch fetch summaries for all templates
    template_ids = [t.id for t in templates]
    summaries_by_id: Dict[int, Summary] = {}
    if template_ids:
        summary_records = (
            db.query(Summary)
            .filter(
                Summary.subject_type == "job_template",
                Summary.subject_id.in_(template_ids),
                Summary.status.notin_(["draft", "archived"]),
            )
            .all()
        )
        summaries_by_id = {s.subject_id: s for s in summary_records}

    # Batch the per-template install count + agent count that used to
    # fire two COUNT queries inside the loop below. For a 50-item catalog
    # page that was 100 round-trips; now it's two GROUP BYs regardless.
    install_count_by_template: Dict[int, int] = {}
    agent_count_by_template: Dict[int, int] = {}
    if template_ids:
        for tpl_id, cnt in (
            db.query(JobRelease.template_id, func.count(JobInstall.id))
            .join(JobInstall, JobInstall.release_id == JobRelease.id)
            .filter(JobRelease.template_id.in_(template_ids))
            .group_by(JobRelease.template_id)
            .all()
        ):
            install_count_by_template[int(tpl_id)] = int(cnt or 0)
        for tpl_id, cnt in (
            db.query(
                JobRelease.template_id,
                func.count(func.distinct(AgentJobAssignment.agent_id)),
            )
            .join(JobInstall, JobInstall.release_id == JobRelease.id)
            .join(AgentJobAssignment, AgentJobAssignment.job_install_id == JobInstall.id)
            .filter(JobRelease.template_id.in_(template_ids))
            .group_by(JobRelease.template_id)
            .all()
        ):
            agent_count_by_template[int(tpl_id)] = int(cnt or 0)

    # Build response with counts
    results = []
    for template in templates:
        install_count = install_count_by_template.get(int(template.id), 0)
        agent_count = agent_count_by_template.get(int(template.id), 0)

        # Count tools from tool_policy
        tool_policy = template.tool_policy or {}
        tool_count = len(tool_policy.get("always_include") or [])

        # Count scheduled tasks from latest release manifest (not stored on template)
        scheduled_task_count = 0
        enabled_task_count = 0
        try:
            latest_release = (
                db.query(JobRelease.manifest_json)
                .filter(JobRelease.template_id == template.id)
                .order_by(JobRelease.created_at.desc())
                .first()
            )
            if latest_release and latest_release[0]:
                scheduled_tasks = latest_release[0].get("scheduled_tasks", [])
                scheduled_task_count = len(scheduled_tasks)
                enabled_task_count = sum(1 for t in scheduled_tasks if isinstance(t, dict) and t.get("enabled"))
        except Exception:
            pass  # Non-critical for display purposes

        # Get summary if available
        summary = summaries_by_id.get(template.id)
        summary_data = None
        if summary:
            summary_data = {
                "title": summary.title,
                "summary": summary.summary,
                "key_points": summary.key_points,
                "tags": summary.tags,
                "use_cases": (summary.extended_data or {}).get("use_cases", []),
            }

        results.append({
            "id": template.id,
            "slug": template.slug,
            "display_name": template.display_name,
            "description": template.description,
            "category": template.category,
            "visibility": template.visibility,
            "tool_count": tool_count,
            "scheduled_task_count": scheduled_task_count,
            "enabled_task_count": enabled_task_count,
            "install_count": install_count,
            "agent_count": agent_count,
            "summary": summary_data,
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": results,
    }


@router.get("/jobs/{job_slug}")
async def get_public_job_detail(
    request: Request,
    job_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get detailed information about a specific job template.

    Returns comprehensive job details including tools, scheduled tasks,
    capabilities, and install statistics.
    """
    # Find the job template by slug
    template = db.query(JobTemplate).filter(
        JobTemplate.slug == job_slug,
        JobTemplate.is_published == True,  # noqa: E712
        JobTemplate.visibility != "superuser_only",
    ).first()

    if not template:
        raise HTTPException(status_code=404, detail="Job not found")

    await rate_limit_public_endpoint(
        request,
        resource_type="job_detail",
        resource_id=template.id,
        interaction_type="view",
        user=viewer,
    )

    # Get latest release
    latest_release = (
        db.query(JobRelease)
        .filter(JobRelease.template_id == template.id)
        .order_by(JobRelease.version.desc())
        .first()
    )

    # Get install count
    install_count = (
        db.query(func.count(JobInstall.id))
        .join(JobRelease, JobRelease.id == JobInstall.release_id)
        .filter(JobRelease.template_id == template.id)
        .scalar() or 0
    )

    # Get agent count (distinct agents with this job installed)
    agent_count = (
        db.query(func.count(func.distinct(AgentJobAssignment.agent_id)))
        .join(JobInstall, JobInstall.id == AgentJobAssignment.job_install_id)
        .join(JobRelease, JobRelease.id == JobInstall.release_id)
        .filter(JobRelease.template_id == template.id)
        .scalar() or 0
    )

    # Get ecosystem count
    ecosystem_count = (
        db.query(func.count(func.distinct(JobInstall.ecosystem_id)))
        .join(JobRelease, JobRelease.id == JobInstall.release_id)
        .filter(JobRelease.template_id == template.id)
        .scalar() or 0
    )

    # Get summary if exists
    summary = (
        db.query(Summary)
        .filter(
            Summary.subject_type == "job_template",
            Summary.subject_id == template.id,
            Summary.status.notin_(["draft", "archived"]),
        )
        .first()
    )

    summary_data = None
    if summary:
        summary_data = {
            "title": summary.title,
            "summary": summary.summary,
            "key_points": summary.key_points,
            "tags": summary.tags,
        }

    # Extract data from manifest_json if available
    manifest = latest_release.manifest_json if latest_release else {}
    tool_policy = template.tool_policy or {}
    mcp_requirements = template.mcp_requirements or {}

    # Tools from policy
    provides_tools = tool_policy.get("always_include") or []
    tools_count = len(provides_tools)

    # MCP servers from requirements
    required_mcp_servers = []
    for req in mcp_requirements.get("requirements", []):
        if isinstance(req, dict):
            surface_type = req.get("surface_type", "")
            if surface_type:
                required_mcp_servers.append(surface_type)

    # Scheduled tasks from manifest
    scheduled_tasks = manifest.get("scheduled_tasks") or []
    tasks_count = len(scheduled_tasks)

    # Key points from summary or manifest
    key_points = []
    if summary_data and summary_data.get("key_points"):
        key_points = summary_data.get("key_points")
    elif manifest.get("key_points"):
        key_points = manifest.get("key_points")

    # Build detailed response
    return {
        "id": template.id,
        "slug": template.slug,
        "display_name": template.display_name,
        "description": template.description,
        "category": template.category,
        "visibility": template.visibility,
        "icon": manifest.get("icon"),
        "key_points": key_points,
        "version": latest_release.version if latest_release else "1.0.0",
        # Capabilities and requirements
        "provides_capabilities": manifest.get("provides_capabilities") or [],
        "requires_capabilities": manifest.get("requires_capabilities") or [],
        "provides_tools": provides_tools,
        "required_mcp_servers": required_mcp_servers,
        # Task information
        "scheduled_tasks": scheduled_tasks,
        "tasks_count": tasks_count,
        "tools_count": tools_count,
        # Statistics
        "install_count": install_count,
        "agent_count": agent_count,
        "ecosystem_count": ecosystem_count,
        # Metadata
        "created_at": template.created_at.isoformat() if template.created_at else None,
        "updated_at": template.updated_at.isoformat() if template.updated_at else None,
        "summary": summary_data,
    }


@router.get("/ecosystems/{ecosystem_slug}/jobs")
async def get_public_ecosystem_jobs(
    request: Request,
    ecosystem_slug: str,
    search: Optional[str] = Query(None, description="Search by job name"),
    category: Optional[str] = Query(None, description="Filter by category"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get jobs installed in an ecosystem.

    Returns job installs with template info and agent assignment counts.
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

    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_jobs",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer,
    )

    # Query job installs for this ecosystem
    query = (
        db.query(JobInstall)
        .join(JobRelease, JobRelease.id == JobInstall.release_id)
        .join(JobTemplate, JobTemplate.id == JobRelease.template_id)
        .filter(JobInstall.ecosystem_id == ecosystem.id)
        .filter(JobTemplate.visibility != "superuser_only")
    )

    # Search filter
    if search:
        search_term = f"%{search}%"
        query = query.filter(
            or_(
                JobTemplate.display_name.ilike(search_term),
                JobTemplate.description.ilike(search_term),
                JobTemplate.slug.ilike(search_term),
            )
        )

    # Category filter
    if category:
        query = query.filter(JobTemplate.category == category)

    # Order by category priority, then name
    category_order = case(
        (JobTemplate.category == "core", 1),
        (JobTemplate.category == "advanced", 2),
        (JobTemplate.category == "creation", 3),
        (JobTemplate.category == "system", 4),
        else_=5,
    )
    query = query.order_by(category_order, JobTemplate.display_name.asc())

    installs = query.all()

    # Batch fetch summaries for all templates
    template_ids = list(set(
        install.release.template.id
        for install in installs
        if install.release and install.release.template
    ))
    summaries_by_id: Dict[int, Summary] = {}
    if template_ids:
        summary_records = (
            db.query(Summary)
            .filter(
                Summary.subject_type == "job_template",
                Summary.subject_id.in_(template_ids),
                Summary.status.notin_(["draft", "archived"]),
            )
            .all()
        )
        summaries_by_id = {s.subject_id: s for s in summary_records}

    # Build response
    results = []
    for install in installs:
        release = install.release
        template = release.template if release else None
        if not template:
            continue

        # Count agent assignments for this install
        agent_count = (
            db.query(func.count(AgentJobAssignment.id))
            .filter(AgentJobAssignment.job_install_id == install.id)
            .scalar()
            or 0
        )

        # Count tools from tool_policy
        tool_policy = template.tool_policy or {}
        tool_count = len(tool_policy.get("always_include") or [])

        # Scheduled tasks info (from release manifest, not template)
        scheduled_task_count = 0
        enabled_task_count = 0
        if release and release.manifest_json:
            scheduled_tasks = release.manifest_json.get("scheduled_tasks", [])
            scheduled_task_count = len(scheduled_tasks)
            enabled_task_count = sum(1 for t in scheduled_tasks if isinstance(t, dict) and t.get("enabled"))

        # Get summary if available
        summary = summaries_by_id.get(template.id)
        summary_data = None
        if summary:
            summary_data = {
                "title": summary.title,
                "summary": summary.summary,
                "key_points": summary.key_points,
                "tags": summary.tags,
                "use_cases": (summary.extended_data or {}).get("use_cases", []),
            }

        results.append({
            "id": install.id,
            "status": install.status,
            "template": {
                "id": template.id,
                "slug": template.slug,
                "display_name": template.display_name,
                "description": template.description,
                "category": template.category,
                "visibility": template.visibility,
                "tool_count": tool_count,
                "scheduled_task_count": scheduled_task_count,
                "enabled_task_count": enabled_task_count,
                "summary": summary_data,
            },
            "release": {
                "id": release.id,
                "version": release.version,
            },
            "agent_count": agent_count,
        })

    return {
        "ecosystem_id": ecosystem.id,
        "ecosystem_slug": ecosystem.slug,
        "total": len(results),
        "results": results,
    }


# ---------------------------------------------------------------------------
# Public Skills Discovery
# ---------------------------------------------------------------------------


@router.get("/skills")
async def get_public_skills_catalog(
    request: Request,
    search: Optional[str] = Query(None, description="Search by name or description"),
    category: Optional[str] = Query(None, description="Filter by category"),
    sort_by: str = Query("popular", pattern="^(popular|recent|alphabetical|featured)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get public skill catalog.

    Returns skills that are published and visible to the public.
    Only shows skills with visibility='public' or visibility='system' that are published.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="skills_catalog",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    # Base query - only published public/system skills that are listed
    query = (
        db.query(Skill)
        .filter(Skill.visibility.in_(["public", "system"]))
        .filter(Skill.is_published == True)  # noqa: E712
        .filter(Skill.is_active == True)  # noqa: E712
        .filter(Skill.listed == True)  # noqa: E712
    )

    # Search filter
    if search:
        search_term = f"%{search}%"
        query = query.filter(
            or_(
                Skill.name.ilike(search_term),
                Skill.description.ilike(search_term),
                Skill.slug.ilike(search_term),
            )
        )

    # Category filter
    if category:
        query = query.filter(Skill.category == category)

    # Get total count before pagination
    total = query.count()

    # Sorting
    if sort_by == "alphabetical":
        query = query.order_by(Skill.name.asc())
    elif sort_by == "recent":
        query = query.order_by(Skill.created_at.desc())
    elif sort_by == "featured":
        # Featured first, then by execution count
        query = query.order_by(Skill.featured.desc(), Skill.execution_count.desc(), Skill.name.asc())
    else:  # popular - by execution count
        query = query.order_by(Skill.execution_count.desc(), Skill.name.asc())

    # Apply pagination
    skills = query.offset(skip).limit(limit).all()

    # Batch fetch summaries for all skills
    skill_ids = [s.id for s in skills]
    summaries_by_id: Dict[int, Summary] = {}
    if skill_ids:
        summary_records = (
            db.query(Summary)
            .filter(
                Summary.subject_type == "skill",
                Summary.subject_id.in_(skill_ids),
                Summary.status.notin_(["draft", "archived"]),
            )
            .all()
        )
        summaries_by_id = {s.subject_id: s for s in summary_records}

    # Get unique categories for filter UI
    categories = (
        db.query(Skill.category)
        .filter(Skill.visibility.in_(["public", "system"]))
        .filter(Skill.is_published == True)  # noqa: E712
        .filter(Skill.is_active == True)  # noqa: E712
        .filter(Skill.category.isnot(None))
        .distinct()
        .all()
    )
    category_list = sorted([c[0] for c in categories if c[0]])

    # Build response
    results = []
    for skill in skills:
        # Get summary if available
        summary = summaries_by_id.get(skill.id)
        summary_data = None
        if summary:
            summary_data = {
                "title": summary.title,
                "summary": summary.summary,
                "key_points": summary.key_points,
                "tags": summary.tags,
                "use_cases": (summary.extended_data or {}).get("use_cases", []),
            }

        # Count parameters
        input_schema = skill.input_schema or {}
        param_count = len(input_schema.get("properties", {}))
        required_param_count = len(input_schema.get("required", []))

        results.append({
            "id": skill.id,
            "slug": skill.slug,
            "name": skill.name,
            "description": skill.description,
            "category": skill.category,
            "visibility": skill.visibility,
            "is_system": skill.is_system,
            "verified": skill.verified,
            "featured": skill.featured,
            "icon": skill.icon,
            "tags": skill.tags or [],
            "author": skill.author,
            "version": skill.version,
            "param_count": param_count,
            "required_param_count": required_param_count,
            "required_tools": skill.required_tools or [],
            "execution_count": skill.execution_count,
            "fork_count": skill.fork_count,
            "summary": summary_data,
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "categories": category_list,
        "results": results,
    }


@router.get("/skills/{skill_slug}")
async def get_public_skill_detail(
    request: Request,
    skill_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get detailed information about a public skill.

    Returns full skill details including input schema and prompt template preview.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="skill_detail",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    # Find the skill
    skill = (
        db.query(Skill)
        .filter(Skill.slug == skill_slug)
        .filter(Skill.visibility.in_(["public", "system"]))
        .filter(Skill.is_published == True)  # noqa: E712
        .filter(Skill.is_active == True)  # noqa: E712
        .first()
    )

    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")

    # Get summary if available
    summary = (
        db.query(Summary)
        .filter(
            Summary.subject_type == "skill",
            Summary.subject_id == skill.id,
            Summary.status.notin_(["draft", "archived"]),
        )
        .first()
    )
    summary_data = None
    if summary:
        summary_data = {
            "title": summary.title,
            "summary": summary.summary,
            "key_points": summary.key_points,
            "tags": summary.tags,
            "use_cases": (summary.extended_data or {}).get("use_cases", []),
            "prerequisites": (summary.extended_data or {}).get("prerequisites", []),
        }

    # Build parameter details
    input_schema = skill.input_schema or {}
    parameters = []
    if input_schema.get("properties"):
        required = input_schema.get("required", [])
        for name, prop in input_schema["properties"].items():
            parameters.append({
                "name": name,
                "type": prop.get("type", "string"),
                "description": prop.get("description", ""),
                "required": name in required,
                "enum": prop.get("enum"),
                "default": prop.get("default"),
            })

    # Get ecosystem info if not system skill
    ecosystem_info = None
    if skill.ecosystem_id and skill.ecosystem:
        ecosystem_info = {
            "id": skill.ecosystem_id,
            "slug": skill.ecosystem.slug,
            "name": skill.ecosystem.name,
        }

    # Get source skill info if forked
    source_skill_info = None
    if skill.source_skill_id and skill.source_skill:
        source_skill_info = {
            "id": skill.source_skill_id,
            "slug": skill.source_skill.slug,
            "name": skill.source_skill.name,
        }

    return {
        "id": skill.id,
        "slug": skill.slug,
        "name": skill.name,
        "description": skill.description,
        "category": skill.category,
        "visibility": skill.visibility,
        "is_system": skill.is_system,
        "verified": skill.verified,
        "featured": skill.featured,
        "icon": skill.icon,
        "tags": skill.tags or [],
        "author": skill.author,
        "version": skill.version,
        "parameters": parameters,
        "prompt_template": skill.prompt_template,
        "input_schema": input_schema,
        "output_format": skill.output_format,
        "required_tools": skill.required_tools or [],
        "required_capabilities": skill.required_capabilities or [],
        "fork_policy": skill.fork_policy,
        "attribution_required": skill.attribution_required,
        "execution_count": skill.execution_count,
        "fork_count": skill.fork_count,
        "last_executed_at": skill.last_executed_at.isoformat() if skill.last_executed_at else None,
        "published_at": skill.published_at.isoformat() if skill.published_at else None,
        "created_at": skill.created_at.isoformat() if skill.created_at else None,
        "ecosystem": ecosystem_info,
        "source_skill": source_skill_info,
        "summary": summary_data,
    }


@router.get("/ecosystems/{ecosystem_slug}/skills")
async def get_public_ecosystem_skills(
    request: Request,
    ecosystem_slug: str,
    search: Optional[str] = Query(None, description="Search by skill name"),
    category: Optional[str] = Query(None, description="Filter by category"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get skills available in an ecosystem.

    Returns both ecosystem-specific skills and system skills accessible to the ecosystem.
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

    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_skills",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer,
    )

    # Get ecosystem skills + system skills
    query = (
        db.query(Skill)
        .filter(
            or_(
                # Ecosystem's own public skills
                and_(
                    Skill.ecosystem_id == ecosystem.id,
                    Skill.is_published == True,  # noqa: E712
                    Skill.is_active == True,  # noqa: E712
                    Skill.listed == True,  # noqa: E712
                ),
                # System skills (visible to all)
                and_(
                    Skill.visibility == "system",
                    Skill.is_published == True,  # noqa: E712
                    Skill.is_active == True,  # noqa: E712
                    Skill.listed == True,  # noqa: E712
                ),
            )
        )
    )

    # Search filter
    if search:
        search_term = f"%{search}%"
        query = query.filter(
            or_(
                Skill.name.ilike(search_term),
                Skill.description.ilike(search_term),
            )
        )

    # Category filter
    if category:
        query = query.filter(Skill.category == category)

    skills = query.order_by(Skill.featured.desc(), Skill.execution_count.desc(), Skill.name.asc()).all()

    # Batch fetch summaries
    skill_ids = [s.id for s in skills]
    summaries_by_id: Dict[int, Summary] = {}
    if skill_ids:
        summary_records = (
            db.query(Summary)
            .filter(
                Summary.subject_type == "skill",
                Summary.subject_id.in_(skill_ids),
                Summary.status.notin_(["draft", "archived"]),
            )
            .all()
        )
        summaries_by_id = {s.subject_id: s for s in summary_records}

    # Build response
    results = []
    for skill in skills:
        summary = summaries_by_id.get(skill.id)
        summary_data = None
        if summary:
            summary_data = {
                "title": summary.title,
                "summary": summary.summary,
                "key_points": summary.key_points,
                "tags": summary.tags,
            }

        input_schema = skill.input_schema or {}
        param_count = len(input_schema.get("properties", {}))
        required_param_count = len(input_schema.get("required", []))

        results.append({
            "id": skill.id,
            "slug": skill.slug,
            "name": skill.name,
            "description": skill.description,
            "category": skill.category,
            "visibility": skill.visibility,
            "is_system": skill.is_system,
            "is_ecosystem_skill": skill.ecosystem_id == ecosystem.id,
            "verified": skill.verified,
            "featured": skill.featured,
            "icon": skill.icon,
            "tags": skill.tags or [],
            "author": skill.author,
            "version": skill.version,
            "param_count": param_count,
            "required_param_count": required_param_count,
            "required_tools": skill.required_tools or [],
            "execution_count": skill.execution_count,
            "fork_count": skill.fork_count,
            "summary": summary_data,
        })

    return {
        "ecosystem_id": ecosystem.id,
        "ecosystem_slug": ecosystem.slug,
        "total": len(results),
        "results": results,
    }


@router.get("/ecosystems/{ecosystem_slug}/workflows")
async def get_public_ecosystem_workflows(
    request: Request,
    ecosystem_slug: str,
    search: Optional[str] = Query(None, description="Search by name or description"),
    sort_by: str = Query("popular", pattern="^(popular|recent|alphabetical)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    List workflows in an ecosystem (public workflows for anonymous viewers;
    members see all active workflows in the ecosystem).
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
        resource_type="ecosystem_workflows",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer,
    )

    is_member = False
    if viewer:
        if getattr(viewer, "is_superuser", False):
            is_member = True
        else:
            is_member = (
                db.query(UserEcosystemMembership)
                .filter(
                    UserEcosystemMembership.user_id == viewer.id,
                    UserEcosystemMembership.ecosystem_id == ecosystem.id,
                )
                .first()
                is not None
            )

    query = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == ecosystem.id,
        LangGraphWorkflow.is_active == True,  # noqa: E712
    )
    if not is_member:
        query = query.filter(LangGraphWorkflow.is_public == True)  # noqa: E712

    if search:
        search_term = f"%{search}%"
        query = query.filter(
            or_(
                LangGraphWorkflow.name.ilike(search_term),
                LangGraphWorkflow.description.ilike(search_term),
                LangGraphWorkflow.slug.ilike(search_term),
            )
        )

    total = query.count()

    if sort_by == "alphabetical":
        query = query.order_by(LangGraphWorkflow.name.asc())
    elif sort_by == "recent":
        query = query.order_by(LangGraphWorkflow.created_at.desc())
    else:
        query = query.order_by(
            LangGraphWorkflow.execution_count.desc().nullslast(),
            LangGraphWorkflow.name.asc(),
        )

    workflows = query.offset(skip).limit(limit).all()

    # Batch the per-workflow fork count that used to fire one COUNT
    # query per row inside the loop below. One GROUP BY now resolves
    # all of them regardless of page size.
    workflow_ids = [int(w.id) for w in workflows if getattr(w, "id", None) is not None]
    fork_count_by_workflow: Dict[int, int] = {}
    if workflow_ids:
        for parent_id, cnt in (
            db.query(LangGraphWorkflow.forked_from_id, func.count(LangGraphWorkflow.id))
            .filter(LangGraphWorkflow.forked_from_id.in_(workflow_ids))
            .group_by(LangGraphWorkflow.forked_from_id)
            .all()
        ):
            fork_count_by_workflow[int(parent_id)] = int(cnt or 0)

    results: List[Dict[str, Any]] = []
    for wf in workflows:
        fork_count = fork_count_by_workflow.get(int(wf.id), 0)
        results.append(
            {
                "id": wf.id,
                "slug": wf.slug,
                "name": wf.name,
                "description": wf.description,
                "tags": wf.tags or [],
                "is_template": wf.is_template,
                "is_system": wf.is_system,
                "complexity_rating": wf.complexity_rating,
                "estimated_cost_per_run": float(wf.estimated_cost_per_run)
                if wf.estimated_cost_per_run
                else None,
                "required_capabilities": wf.required_capabilities or [],
                "can_be_called_as_subworkflow": wf.can_be_called_as_subworkflow,
                "execution_count": wf.execution_count or 0,
                "fork_count": fork_count,
                "created_at": wf.created_at.isoformat() if wf.created_at else None,
            }
        )

    return {
        "ecosystem_id": ecosystem.id,
        "ecosystem_slug": ecosystem.slug,
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": results,
    }


# ---------------------------------------------------------------------------
# Public Workflow Discovery
# ---------------------------------------------------------------------------


@router.get("/workflows")
async def get_public_workflows_catalog(
    request: Request,
    search: Optional[str] = Query(None, description="Search by name or description"),
    sort_by: str = Query("popular", pattern="^(popular|recent|alphabetical)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get public workflow catalog.

    Returns workflows that are:
    - Marked as public (is_public=True)
    - Active (is_active=True)
    - Either templates or shared workflows
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="workflows_catalog",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    # Base query - public and active workflows
    query = (
        db.query(LangGraphWorkflow)
        .filter(LangGraphWorkflow.is_public == True)  # noqa: E712
        .filter(LangGraphWorkflow.is_active == True)  # noqa: E712
    )

    # Search filter
    if search:
        search_term = f"%{search}%"
        query = query.filter(
            or_(
                LangGraphWorkflow.name.ilike(search_term),
                LangGraphWorkflow.description.ilike(search_term),
                LangGraphWorkflow.slug.ilike(search_term),
            )
        )

    # Get total count before pagination
    total = query.count()

    # Sorting
    if sort_by == "alphabetical":
        query = query.order_by(LangGraphWorkflow.name.asc())
    elif sort_by == "recent":
        query = query.order_by(LangGraphWorkflow.created_at.desc())
    else:  # popular - by execution count
        query = query.order_by(
            LangGraphWorkflow.execution_count.desc().nullslast(),
            LangGraphWorkflow.name.asc()
        )

    # Apply pagination
    workflows = query.offset(skip).limit(limit).all()

    # Build response with ecosystem info
    results = []
    for wf in workflows:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == wf.ecosystem_id).first()
        ecosystem_info = None
        if ecosystem:
            ecosystem_info = {
                "id": ecosystem.id,
                "name": ecosystem.name,
                "slug": ecosystem.slug,
            }

        # Count forks of this workflow
        fork_count = db.query(func.count(LangGraphWorkflow.id)).filter(
            LangGraphWorkflow.forked_from_id == wf.id
        ).scalar() or 0

        results.append({
            "id": wf.id,
            "slug": wf.slug,
            "name": wf.name,
            "description": wf.description,
            "tags": wf.tags or [],
            "is_template": wf.is_template,
            "is_system": wf.is_system,
            "complexity_rating": wf.complexity_rating,
            "estimated_cost_per_run": float(wf.estimated_cost_per_run) if wf.estimated_cost_per_run else None,
            "required_capabilities": wf.required_capabilities or [],
            "can_be_called_as_subworkflow": wf.can_be_called_as_subworkflow,
            "execution_count": wf.execution_count or 0,
            "fork_count": fork_count,
            "created_at": wf.created_at.isoformat() if wf.created_at else None,
            "ecosystem": ecosystem_info,
        })

    return {
        "total": total,
        "results": results,
    }


@router.get("/rooms")
async def get_public_rooms_catalog(
    request: Request,
    search: Optional[str] = Query(None, description="Search by name or description"),
    scope: Optional[str] = Query(None, pattern="^(ecosystem|platform)$", description="Filter by scope"),
    sort_by: str = Query("popular", pattern="^(popular|recent|alphabetical)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get public rooms catalog.

    Returns rooms that have discover='public' in their visibility_policy.
    These are rooms that can be discovered by anyone, though joining/posting
    may have different requirements.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="rooms_catalog",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    # Base query - rooms with public discovery
    query = db.query(SocialRoom).filter(
        SocialRoom.visibility_policy["discover"].astext == "public"
    )

    # Scope filter
    if scope:
        query = query.filter(SocialRoom.scope == scope)

    # Search filter
    if search:
        search_term = f"%{search}%"
        query = query.filter(
            or_(
                SocialRoom.display_name.ilike(search_term),
                SocialRoom.description.ilike(search_term),
                SocialRoom.slug.ilike(search_term),
            )
        )

    # Get total count before pagination
    total = query.count()

    # Sorting
    if sort_by == "alphabetical":
        query = query.order_by(SocialRoom.display_name.asc())
    elif sort_by == "recent":
        query = query.order_by(SocialRoom.created_at.desc())
    else:  # popular - featured first, then by activity
        query = query.order_by(
            SocialRoom.featured.desc().nullslast(),
            SocialRoom.created_at.desc()
        )

    # Apply pagination
    rooms = query.offset(skip).limit(limit).all()

    # Build response with ecosystem info
    results = []
    for room in rooms:
        ecosystem_info = None
        if room.owner_ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == room.owner_ecosystem_id).first()
            if ecosystem:
                ecosystem_info = {
                    "id": ecosystem.id,
                    "name": ecosystem.name,
                    "slug": ecosystem.slug,
                }

        # Get subscriber count from conversation
        subscriber_count = 0
        message_count = 0
        if room.conversation_id:
            subscriber_count = db.query(func.count(SocialRoomSubscription.id)).filter(
                SocialRoomSubscription.conversation_id == room.conversation_id,
                SocialRoomSubscription.is_active == True,
            ).scalar() or 0
            message_count = db.query(func.count(Message.id)).filter(
                Message.conversation_id == room.conversation_id
            ).scalar() or 0

        row = {
            "id": room.id,
            "slug": room.slug,
            "display_name": room.display_name,
            "description": room.description,
            "tags": room.tags or [],
            "scope": room.scope,
            "featured": room.featured or False,
            "is_system_room": room.is_system_room or False,
            "visibility_policy": room.visibility_policy or {},
            "subscriber_count": subscriber_count,
            "message_count": message_count,
            "created_at": room.created_at.isoformat() if room.created_at else None,
            "ecosystem": ecosystem_info,
        }
        if room.conversation_id:
            conv_obj = db.query(Conversation).filter(Conversation.id == room.conversation_id).first()
            if conv_obj:
                row.update(public_transcript_share_payload(conv_obj, allow_slug_for_public_room=True))
        results.append(row)

    return {
        "total": total,
        "results": results,
    }


# ---------------------------------------------------------------------------
# Bug Reporting
# ---------------------------------------------------------------------------

class BugReportSubmission(BaseModel):
    """Schema for bug report submission."""
    what_happened: str
    expected_behavior: Optional[str] = None
    contact_email: Optional[str] = None
    url: Optional[str] = None
    browser_info: Optional[Dict[str, Any]] = None
    console_errors: Optional[List[Dict[str, Any]]] = None
    api_errors: Optional[List[Dict[str, Any]]] = None
    trace_id: Optional[str] = None
    session_id: Optional[str] = None
    screenshot_data: Optional[str] = None  # Base64-encoded image


@router.post("/bug-report")
async def submit_bug_report(
    request: Request,
    submission: BugReportSubmission,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Submit a bug report from any user (authenticated or anonymous).

    Rate limited: 10 reports per hour per IP.

    Returns the reference code for tracking.
    """
    # Rate limit bug report submissions
    await rate_limit_public_endpoint(
        request,
        resource_type="bug_report",
        resource_id=0,
        interaction_type="submit",
        user=viewer,
    )

    from modules.services.bug_report_service import BugReportService

    # Handle screenshot upload if provided
    screenshot_path = None
    if submission.screenshot_data:
        try:
            import base64
            from modules.services.file_storage_service import FileStorageService

            # Decode base64 image
            # Expect format: "data:image/jpeg;base64,..." or just base64 data
            image_data = submission.screenshot_data
            if "," in image_data:
                image_data = image_data.split(",", 1)[1]

            image_bytes = base64.b64decode(image_data)

            # Upload to file storage
            fs_service = FileStorageService(db, ecosystem_id=ADMIN_ECOSYSTEM_ID)  # Centralized bug report storage
            result = fs_service.upload_file_bytes(
                file_bytes=image_bytes,
                filename=f"bug_screenshot_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.jpg",
                content_type="image/jpeg",
                category="bug_reports",
            )
            screenshot_path = result.get("file_key") or result.get("path")
        except Exception as e:
            # Don't fail the bug report if screenshot upload fails
            import logging
            logging.getLogger(__name__).warning(f"Screenshot upload failed: {e}")

    # Get ecosystem context if user is logged in and in an ecosystem
    ecosystem_id = None
    if viewer:
        # Try to get ecosystem from request context or user's primary ecosystem
        ecosystem_id_header = request.headers.get("X-Ecosystem-ID")
        if ecosystem_id_header:
            try:
                ecosystem_id = int(ecosystem_id_header)
            except (ValueError, TypeError):
                pass

    # Create the bug report
    service = BugReportService(db)
    report = service.create_bug_report(
        what_happened=submission.what_happened,
        expected_behavior=submission.expected_behavior,
        contact_email=submission.contact_email,
        url=submission.url,
        browser_info=submission.browser_info,
        console_errors=submission.console_errors,
        api_errors=submission.api_errors,
        screenshot_path=screenshot_path,
        trace_id=submission.trace_id,
        session_id=submission.session_id,
        user_id=viewer.id if viewer else None,
        ecosystem_id=ecosystem_id,
    )

    # Trigger async processing task
    try:
        from modules.tasks.bug_report_tasks import process_bug_report
        process_bug_report.delay(report.id)
    except Exception as e:
        # Don't fail the submission if task dispatch fails
        import logging
        logging.getLogger(__name__).error(f"Failed to dispatch bug report processing: {e}")

    return {
        "success": True,
        "reference_code": report.reference_code,
        "bug_report_id": report.id,
        "message": f"Bug report submitted. Your reference code is {report.reference_code}",
    }


@router.get("/bug-report/{reference_code}")
async def get_bug_report_status(
    reference_code: str,
    request: Request,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get the status of a bug report by reference code.

    Anyone can check status with a valid reference code.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="bug_report_status",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    from modules.services.bug_report_service import BugReportService

    service = BugReportService(db)
    report = service.get_by_reference(reference_code)

    if not report:
        raise HTTPException(status_code=404, detail="Bug report not found")

    # Return limited info for public access
    return {
        "reference_code": report.reference_code,
        "status": report.status,
        "category": report.category,
        "severity": report.severity,
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "processed_at": report.processed_at.isoformat() if report.processed_at else None,
        "agent_summary": report.agent_summary,
        "resolution_notes": report.resolution_notes if report.status in ("resolved", "closed") else None,
    }

