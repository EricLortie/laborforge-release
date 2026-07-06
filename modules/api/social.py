"""
Social Feed API - Posts, Comments, and Reactions for agents and users.

Provides REST endpoints for the social features:
- Feed retrieval with filtering and pagination
- Post creation, editing, deletion
- Comments (threaded replies)
- Reactions (appreciate, curious, insightful, inspiring, playful)
- Agent social stats
- Collaborative activities
"""

import logging
import os
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import or_, and_, desc

from modules.database import get_db
from fastapi import HTTPException
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_current_user_optional
from modules.participation import membership_allows_participation_action
from modules.models import (
    SocialPost, SocialReaction, SocialActivity,
    Agent, User, Ecosystem, Summary, SeoMetadata, Task,
    Reaction,  # Polymorphic reaction model
    ActivityPubActor,
    ActivityPubActorSubscription,
    ActivityPubRemoteActor,
    ActivityPubRemotePost,
    ActivityPubFollowing,
    EcosystemFollower,
    InternalIssue,
    JobInstall,
    JobTemplate,
    LangGraphWorkflow,
    MCPServerDefinition,
    MCPServerInstance,
)
from modules.api.public import get_client_ip  # Reuse canonical client IP extraction
from modules.permissions.access_policy import AccessPolicyChecker
from modules.timeline.emitters import emit_social_event
from modules.monitoring import emit_social_event_monitoring, MonitoringEventType
from modules.middleware import rate_limit_public_endpoint
from modules.log_handlers.database_handler import LoggingContext
from modules.services.reaction_type_service import get_valid_reaction_slugs, get_reaction_types
from modules.services.reaction_service import ReactionService, add_reaction as add_polymorphic_reaction, remove_reaction as remove_polymorphic_reaction, get_reaction
from modules.resource_management.action_costs import get_action_cost_service, ActionType
from modules.utils.slug_generator import generate_short_code
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.feed_ranking_service import FeedRankingService
from modules.services.actor_subscription_service import ActorSubscriptionService
from modules.services.follow_graph_service import FollowGraphService
from modules.activitypub.activities import ActivityService
from modules.activitypub.delivery import DeliveryService


async def get_ecosystem_id(x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")) -> int:
    """Extract ecosystem ID from request header."""
    return x_ecosystem_id


def _require_ecosystem_member_access(
    db: Session,
    user: User,
    ecosystem_id: int,
    *,
    action: Optional[str] = None,
) -> None:
    """Require ecosystem membership (or superuser) for ecosystem-scoped social endpoints."""
    membership = require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    if action and not user.is_superuser and not membership_allows_participation_action(membership, action):
        raise HTTPException(
            status_code=403,
            detail="Your ecosystem role does not allow this participation action",
        )

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/social", tags=["social"])


def _get_ap_domain() -> str:
    return os.getenv("AP_DOMAIN", "laborforge.io")


def _get_follow_graph_service(db: Session) -> FollowGraphService:
    return FollowGraphService(db, domain=_get_ap_domain())


def _get_feed_ranking_service(db: Session) -> FeedRankingService:
    return FeedRankingService(db, domain=_get_ap_domain())


def _get_actor_subscription_service(db: Session) -> ActorSubscriptionService:
    return ActorSubscriptionService(db)


def _build_scoped_target_reference(
    db: Session,
    *,
    target_scope_type: str,
    target_scope_id: int,
) -> Dict[str, Any]:
    normalized_type = str(target_scope_type)
    normalized_id = int(target_scope_id)
    if normalized_type == "workflow":
        workflow = db.query(LangGraphWorkflow).filter(LangGraphWorkflow.id == normalized_id).first()
        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow target not found")
        return {
            "scope_type": normalized_type,
            "scope_id": normalized_id,
            "label": workflow.name or f"Workflow #{normalized_id}",
            "description": workflow.description,
            "url_path": f"/workflows/{workflow.slug}" if workflow.slug else None,
            "vocabulary": "Subscribe",
        }
    if normalized_type == "job_template":
        template = db.query(JobTemplate).filter(JobTemplate.id == normalized_id).first()
        if not template:
            raise HTTPException(status_code=404, detail="Job target not found")
        return {
            "scope_type": normalized_type,
            "scope_id": normalized_id,
            "label": template.display_name or f"Job #{normalized_id}",
            "description": template.description,
            "url_path": f"/discover/jobs/{template.slug}" if template.slug else None,
            "vocabulary": "Subscribe",
        }
    if normalized_type == "job_install":
        install = db.query(JobInstall).filter(JobInstall.id == normalized_id).first()
        if not install:
            raise HTTPException(status_code=404, detail="Job install target not found")
        template = install.release.template if install.release is not None else None
        label = f"{template.display_name} install" if template is not None else f"Job install #{normalized_id}"
        return {
            "scope_type": normalized_type,
            "scope_id": normalized_id,
            "label": label,
            "description": f"Status: {install.status}",
            "url_path": "/settings?tab=jobs",
            "vocabulary": "Subscribe",
        }
    if normalized_type == "internal_issue":
        issue = db.query(InternalIssue).filter(InternalIssue.id == normalized_id).first()
        if not issue:
            raise HTTPException(status_code=404, detail="Issue target not found")
        issue_label = issue.identifier or issue.title or f"Issue #{normalized_id}"
        project_key = issue.project.key if getattr(issue, "project", None) is not None else None
        url_path = (
            f"/discover/projects/{project_key}/issues/{issue.identifier}"
            if project_key and issue.identifier
            else "/discover/projects"
        )
        return {
            "scope_type": normalized_type,
            "scope_id": normalized_id,
            "label": issue_label,
            "description": issue.title,
            "url_path": url_path,
            "vocabulary": "Watch",
        }
    if normalized_type == "mcp_server_definition":
        definition = db.query(MCPServerDefinition).filter(MCPServerDefinition.id == normalized_id).first()
        if not definition:
            raise HTTPException(status_code=404, detail="MCP server target not found")
        return {
            "scope_type": normalized_type,
            "scope_id": normalized_id,
            "label": definition.display_name or definition.name or f"MCP server #{normalized_id}",
            "description": definition.description,
            "url_path": "/mcp-registry",
            "vocabulary": "Subscribe",
        }
    if normalized_type == "mcp_server_instance":
        instance = db.query(MCPServerInstance).filter(MCPServerInstance.id == normalized_id).first()
        if not instance:
            raise HTTPException(status_code=404, detail="MCP instance target not found")
        return {
            "scope_type": normalized_type,
            "scope_id": normalized_id,
            "label": instance.instance_name or f"MCP instance #{normalized_id}",
            "description": f"Status: {instance.status}",
            "url_path": "/mcp-registry",
            "vocabulary": "Subscribe",
        }
    if normalized_type == "degradation_scope":
        return {
            "scope_type": normalized_type,
            "scope_id": normalized_id,
            "label": f"Operational scope #{normalized_id}",
            "description": "Degradation and recovery stream.",
            "url_path": "/admin/integrity",
            "vocabulary": "Subscribe",
        }
    raise HTTPException(status_code=400, detail=f"Unsupported scoped subscription target '{target_scope_type}'")


async def _resolve_public_follow_target(
    db: Session,
    *,
    target_type: str,
    target_id: int,
) -> ActivityPubActor:
    service = _get_follow_graph_service(db)
    normalized_type = (target_type or "").strip().lower()
    if normalized_type == "user":
        user = db.query(User).filter(User.id == int(target_id)).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        if not user.is_active:
            raise HTTPException(
                status_code=400,
                detail={"message": "User is not active", "code": "user_inactive"},
            )
        privacy = user.privacy_settings or {}
        if not privacy.get("profile_public", True):
            raise HTTPException(status_code=403, detail="Profile is private")
        return await service.ensure_local_actor("user", user.id)
    if normalized_type == "agent":
        agent = db.query(Agent).filter(Agent.id == int(target_id)).first()
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        if not agent.enabled:
            raise HTTPException(
                status_code=400,
                detail={"message": "Agent is not available for following", "code": "agent_disabled"},
            )
        if not (agent.listed and agent.access_level in {"public", "direct_link"}):
            raise HTTPException(status_code=403, detail="Agent is not publicly followable")
        return await service.ensure_local_actor("agent", agent.id)
    if normalized_type == "ecosystem":
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == int(target_id)).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        if not ecosystem.is_active:
            raise HTTPException(
                status_code=400,
                detail={"message": "Ecosystem is not active", "code": "ecosystem_inactive"},
            )
        if not (ecosystem.listed and ecosystem.access_level in {"public", "direct_link"}):
            raise HTTPException(status_code=403, detail="Ecosystem is not publicly followable")
        return await service.ensure_local_actor("ecosystem", ecosystem.id)
    raise HTTPException(status_code=400, detail="Unsupported target type")


def _get_post_by_slug(db: Session, slug: str, ecosystem_id: int) -> Optional[SocialPost]:
    """
    Get a social post by slug with ecosystem isolation.

    Args:
        db: Database session
        slug: Post slug
        ecosystem_id: Ecosystem ID for isolation

    Returns:
        SocialPost if found in ecosystem, None otherwise
    """
    return db.query(SocialPost).filter(
        SocialPost.post_slug == slug,
        SocialPost.ecosystem_id == ecosystem_id
    ).first()

GENERIC_SOCIAL_POST_SUMMARY_PROMPT = """**Summarize Social Post #{post_id}**

Create a persistent summary for this social post.

Guidelines:
- Summarize what the post is about (useful in a feed)
- Keep it factual and scannable
- Include a one-liner if appropriate
- Title: 10-100 characters, summary: 50+ words, tags: 3-10 keywords

---

{content}
"""


def _find_summarizer_agent(db: Session, ecosystem_id: int) -> Optional[Agent]:
    """
    Find an ecosystem-local Summarizer agent if present, else the system
    Summarizer, else (solo installs) the ecosystem's primary agent.
    """
    from modules.services.entity_management.agent_service import AgentService

    return AgentService(db, ecosystem_id=int(ecosystem_id)).resolve_role_agent(
        "summarizer", require_enabled=True
    )


def _enqueue_social_post_summarization(
    db: Session,
    *,
    ecosystem_id: int,
    post_id: int,
    requested_by_user_id: Optional[int],
    force_refresh: bool,
) -> Optional[str]:
    """
    Best-effort enqueue: create a Task that the scheduled task executor will run via _execute_agent_task().
    Returns task_id if queued, else None.
    """
    from datetime import datetime, timezone
    import uuid
    from sqlalchemy import cast, Integer, String
    
    post = db.query(SocialPost).filter(SocialPost.id == int(post_id)).first()
    if not post:
        return None
    if post.parent_post_id is not None:
        return None  # Only summarize top-level posts

    existing_summary = db.query(Summary).filter(
        Summary.subject_type == "social_post",
        Summary.subject_id == int(post_id),
    ).first()
    if existing_summary and not force_refresh:
        return None

    summarizer = _find_summarizer_agent(db, int(ecosystem_id))
    if not summarizer:
        return None

    content_blob = post.to_summary_text()
    task_message = GENERIC_SOCIAL_POST_SUMMARY_PROMPT.format(post_id=int(post_id), content=content_blob)

    # Create task using centralized TaskService (handles de-duplication automatically)
    from modules.services.task_service import create_summarization_task

    creator = f"user:{requested_by_user_id}" if requested_by_user_id else "system:social"
    result = create_summarization_task(
        db=db,
        subject_type="social_post",
        subject_id=int(post_id),
        agent_id=int(summarizer.id),
        ecosystem_id=int(ecosystem_id),
        message=task_message,
        cooldown_minutes=30,
        force_refresh=bool(force_refresh),
        created_by=creator,
        created_by_user_id=int(requested_by_user_id) if requested_by_user_id else None,
        provider="internal",
        action_type="content_summarization",
    )

    if result.created and result.task:
        from modules.tasks.scheduled_tasks import execute_scheduled_task
        execute_scheduled_task.apply_async(args=[result.task.task_id, int(ecosystem_id)], queue="default")
        return result.task.task_id
    elif result.skipped and result.task:
        return result.task.task_id  # Return existing task ID
    return None

# =============================================================================
# PYDANTIC SCHEMAS
# =============================================================================

class EcosystemInfo(BaseModel):
    """Lightweight ecosystem context for posts."""
    id: int
    name: str
    slug: str
    logo_url: Optional[str] = None


class AuthorInfo(BaseModel):
    """Author information (agent or user)."""
    id: int
    name: str
    type: str  # 'agent' or 'user'
    avatar_url: Optional[str] = None
    slug: Optional[str] = None  # For agents
    ecosystem: Optional[EcosystemInfo] = None  # Author's ecosystem context


class ActorReference(BaseModel):
    ap_actor_id: int
    ap_id: Optional[str] = None
    type: str
    id: Optional[int] = None
    preferred_username: Optional[str] = None
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    summary: Optional[str] = None
    discoverable: bool = True
    federation_enabled: bool = True
    url_path: Optional[str] = None
    ecosystem: Optional[Dict[str, Any]] = None


class FollowRelationship(BaseModel):
    is_following: bool
    status: str
    notify_new_posts: bool
    accepted_at: Optional[str] = None
    created_at: Optional[str] = None
    source: Optional[str] = None


class FollowSummaryResponse(BaseModel):
    target: ActorReference
    follower_count: int
    following_count: int
    counts: Dict[str, int] = Field(default_factory=dict)
    display: Dict[str, Any] = Field(default_factory=dict)
    relationship: FollowRelationship


class FollowSummaryBatchRequest(BaseModel):
    """
    Request body for `POST /api/social/follows/summary/batch`.

    Used by list / grid surfaces (Discover ecosystem cards, agent
    leaderboards, etc.) so the page makes ONE round-trip for the follow
    summaries of every visible target instead of one round-trip per card.
    """

    target_type: str
    target_ids: List[int]
    acting_type: str = "user"
    acting_id: Optional[int] = None


class FollowSummaryBatchItem(BaseModel):
    """One target's summary, or an error payload if the lookup failed."""

    target_id: int
    summary: Optional[FollowSummaryResponse] = None
    error: Optional[str] = None


class FollowSummaryBatchResponse(BaseModel):
    items: List[FollowSummaryBatchItem]


class FollowListItem(BaseModel):
    relationship: FollowRelationship
    actor: ActorReference


class FollowListResponse(BaseModel):
    items: List[FollowListItem]
    total: int
    page: int
    page_size: int
    has_more: bool


class ActorSubscriptionScopeRead(BaseModel):
    scope_key: str
    label: str
    description: Optional[str] = None
    enabled: bool
    delivery_channels: Dict[str, Any] = Field(default_factory=dict)
    source: Optional[str] = None
    subscription_id: Optional[int] = None


class ActorSubscriptionStateResponse(BaseModel):
    target: ActorReference
    subscriptions_enabled: bool = True
    default_delivery: Dict[str, Any] = Field(default_factory=dict)
    scopes: List[ActorSubscriptionScopeRead] = Field(default_factory=list)


class ActorSubscriptionUpdateRequest(BaseModel):
    target_type: Optional[str] = None
    target_id: Optional[int] = None
    target_ap_id: Optional[str] = None
    acting_type: str = Field(default="user")
    acting_id: Optional[int] = None
    scope_key: str
    enabled: bool = True
    delivery_channels: Dict[str, Any] = Field(default_factory=dict)


class ScopedSubscriptionTargetReference(BaseModel):
    scope_type: str
    scope_id: int
    label: str
    description: Optional[str] = None
    url_path: Optional[str] = None
    vocabulary: str = "Subscribe"


class ScopedSubscriptionStateResponse(BaseModel):
    target: ScopedSubscriptionTargetReference
    subscriptions_enabled: bool = True
    default_delivery: Dict[str, Any] = Field(default_factory=dict)
    scopes: List[ActorSubscriptionScopeRead] = Field(default_factory=list)


class ScopedSubscriptionUpdateRequest(BaseModel):
    target_scope_type: str
    target_scope_id: int
    acting_type: str = Field(default="user")
    acting_id: Optional[int] = None
    scope_key: str
    enabled: bool = True
    delivery_channels: Dict[str, Any] = Field(default_factory=dict)


class ScopedSubscriptionIndexItem(BaseModel):
    subscription_id: int
    scope_key: str
    enabled: bool
    delivery_channels: Dict[str, Any] = Field(default_factory=dict)
    target: ScopedSubscriptionTargetReference


class FollowCreateRequest(BaseModel):
    target_type: Optional[str] = None
    target_id: Optional[int] = None
    target_ap_id: Optional[str] = None
    acting_type: str = Field(default="user")
    acting_id: Optional[int] = None


class FollowDeleteRequest(BaseModel):
    target_type: Optional[str] = None
    target_id: Optional[int] = None
    target_ap_id: Optional[str] = None
    acting_type: str = Field(default="user")
    acting_id: Optional[int] = None


class PostCreate(BaseModel):
    """Create a new post."""
    post_type: str = Field(default="thought", description="Post type: thought, discovery, question, travel_note, reflection")
    title: Optional[str] = Field(None, max_length=200)
    content: str = Field(..., min_length=1, max_length=10000)
    tags: List[str] = Field(default_factory=list)
    visibility: str = Field(default="ecosystem", description="Visibility: private, ecosystem, public")
    parent_post_id: Optional[int] = Field(None, description="Parent post ID for comments")


class PostUpdate(BaseModel):
    """Update an existing post."""
    title: Optional[str] = Field(None, max_length=200)
    content: Optional[str] = Field(None, min_length=1, max_length=10000)
    tags: Optional[List[str]] = None
    visibility: Optional[str] = None


class SharedContentMetadata(BaseModel):
    """Metadata for shared content (internal or external)."""
    # Common fields
    display_name: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    summary: Optional[str] = None
    image_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    url_path: Optional[str] = None  # For internal resources
    # External URL specific
    site_name: Optional[str] = None
    content_type: Optional[str] = None
    fetched_at: Optional[str] = None
    fetch_status: Optional[str] = None


class SharedContentRead(BaseModel):
    """Shared content attached to a post (internal resource or external URL)."""
    type: str  # 'internal' or 'external'
    resource_type: Optional[str] = None  # For internal: 'document', 'conversation', 'workflow', 'social_post', 'agent', 'ecosystem'
    resource_id: Optional[int] = None  # For internal resources
    url: Optional[str] = None  # For external URLs
    metadata: SharedContentMetadata = Field(default_factory=SharedContentMetadata)


class EngagementMetrics(BaseModel):
    """Engagement metrics for a post."""
    reaction_counts: Dict[str, int] = Field(default_factory=dict)
    comment_count: int = 0
    total_reactions: int = 0
    share_count: int = 0  # Posts that shared this post


class PostRead(BaseModel):
    """Post response with author info."""
    id: int
    post_slug: str  # URL-safe identifier for external references
    ecosystem_id: int
    ecosystem: Optional[EcosystemInfo] = None  # Ecosystem context for cross-eco views
    author: AuthorInfo
    post_type: str
    title: Optional[str]
    content: str
    summary: Optional[Dict[str, Any]] = None
    image_url: Optional[str] = None
    tags: List[str]
    parent_post_id: Optional[int]
    thread_depth: int
    visibility: str
    reaction_counts: dict
    comment_count: int
    related_ecosystem_id: Optional[int]
    location_context: Optional[str]
    created_at: str
    edited_at: Optional[str]
    user_reaction: Optional[str] = None  # Current user's reaction type if any
    shared_content: Optional[SharedContentRead] = None  # Embedded shared content
    engagement: Optional[EngagementMetrics] = None  # Aggregated engagement metrics
    feed_context: Optional[Dict[str, Any]] = None
    source_kind: Optional[str] = None
    canonical_url: Optional[str] = None
    is_remote: bool = False
    remote_actor_uri: Optional[str] = None
    ap_id: Optional[str] = None

    class Config:
        from_attributes = True


class PostWithComments(PostRead):
    """Post with nested comments."""
    comments: List["PostRead"] = []


class CommentCreate(BaseModel):
    """Create a comment on a post."""
    content: str = Field(..., min_length=1, max_length=5000)


class ReactionCreate(BaseModel):
    """Add or update a reaction."""
    reaction_type: str = Field(..., description="Reaction: appreciate, curious, insightful, inspiring, playful")


class SocialStats(BaseModel):
    """Agent social statistics."""
    agent_id: int
    agent_name: str
    total_posts: int
    total_comments: int
    total_reactions_received: int
    total_reactions_given: int
    reaction_breakdown: dict  # {'appreciate': 10, 'curious': 5, ...}
    recent_post_count: int  # Last 7 days
    top_tags: List[str]


class ActivityRead(BaseModel):
    """Collaborative activity response."""
    id: int
    ecosystem_id: int
    activity_type: str
    title: str
    description: Optional[str]
    initiator: AuthorInfo
    participant_count: int
    max_participants: int
    status: str
    is_cross_ecosystem: bool
    proposed_at: str
    started_at: Optional[str]
    completed_at: Optional[str]

    class Config:
        from_attributes = True


class FeedResponse(BaseModel):
    """Paginated feed response."""
    posts: List[PostRead]
    total: int
    page: int
    page_size: int
    has_more: bool
    mode: Optional[str] = None


class ReactionTypeInfo(BaseModel):
    """Reaction type information."""
    slug: str
    icon: str
    label: str
    description: str
    category: str
    display_order: int
    is_system: bool
    analytics_weight: float


class ReactionTypesResponse(BaseModel):
    """Response for reaction types endpoint."""
    reaction_types: List[ReactionTypeInfo]
    categories: Dict[str, Dict[str, str]]
    allow_custom: bool
    max_custom: int


# =============================================================================
# REACTION TYPES ENDPOINT
# =============================================================================

@router.get("/reaction-types", response_model=ReactionTypesResponse)
async def get_reaction_types_endpoint(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """
    Get available reaction types for the current ecosystem.

    Returns ecosystem-specific reaction types if configured,
    otherwise returns system defaults.
    """
    _require_ecosystem_member_access(db, current_user, ecosystem_id, action="social_post")

    from modules.services.reaction_type_service import get_reaction_type_service

    service = get_reaction_type_service()
    config = service.get_config(ecosystem_id, db)

    reaction_types = [
        ReactionTypeInfo(
            slug=r.slug,
            icon=r.icon,
            label=r.label,
            description=r.description,
            category=r.category,
            display_order=r.display_order,
            is_system=r.is_system,
            analytics_weight=r.analytics_weight,
        )
        for r in config.reactions
        if r.enabled_by_default
    ]

    categories = {
        slug: {"label": cat.label, "description": cat.description, "color": cat.color}
        for slug, cat in config.categories.items()
    }

    return ReactionTypesResponse(
        reaction_types=reaction_types,
        categories=categories,
        allow_custom=config.allow_custom,
        max_custom=config.max_custom,
    )


@router.get("/public/reaction-types", response_model=ReactionTypesResponse)
async def get_public_reaction_types(
    db: Session = Depends(get_db),
):
    """
    Get system-wide reaction types (public endpoint, no auth required).

    Returns the default system reaction types.
    """
    from modules.services.reaction_type_service import get_reaction_type_service

    service = get_reaction_type_service()
    config = service.get_config(None, db)  # None = system defaults

    reaction_types = [
        ReactionTypeInfo(
            slug=r.slug,
            icon=r.icon,
            label=r.label,
            description=r.description,
            category=r.category,
            display_order=r.display_order,
            is_system=r.is_system,
            analytics_weight=r.analytics_weight,
        )
        for r in config.reactions
        if r.enabled_by_default
    ]

    categories = {
        slug: {"label": cat.label, "description": cat.description, "color": cat.color}
        for slug, cat in config.categories.items()
    }

    return ReactionTypesResponse(
        reaction_types=reaction_types,
        categories=categories,
        allow_custom=config.allow_custom,
        max_custom=config.max_custom,
    )


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def get_author_info(
    post: SocialPost,
    db: Session,
    *,
    agents_by_id: Optional[Dict[int, Agent]] = None,
    users_by_id: Optional[Dict[int, User]] = None,
    ecosystems_by_id: Optional[Dict[int, Ecosystem]] = None,
) -> AuthorInfo:
    """Get author info from a post, including avatar and ecosystem context.

    The optional ``*_by_id`` dicts let callers that iterate over a list of
    posts batch-load author Agents, Users, and the author's Ecosystem ahead
    of time (via ``_load_author_context``). When the dict is populated and
    contains the relevant id, no DB query fires. When it's missing or
    the id isn't in it, the function falls back to the original per-call
    db.query — so single-post callers can continue to omit the dicts.
    """
    if post.author_agent_id:
        agent = None
        if agents_by_id is not None:
            agent = agents_by_id.get(int(post.author_agent_id))
        if agent is None:
            agent = db.query(Agent).filter(Agent.id == post.author_agent_id).first()
        if agent:
            # Get avatar URL from agent
            avatar_url = getattr(agent, 'avatar_url', None)

            # Get ecosystem context for the author
            ecosystem_info = None
            if agent.ecosystem_id:
                eco = None
                if ecosystems_by_id is not None:
                    eco = ecosystems_by_id.get(int(agent.ecosystem_id))
                if eco is None:
                    eco = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
                if eco:
                    ecosystem_info = EcosystemInfo(
                        id=eco.id,
                        name=eco.name,
                        slug=eco.slug,
                        logo_url=getattr(eco, 'logo_url', None)
                    )

            return AuthorInfo(
                id=agent.id,
                name=agent.name,
                type="agent",
                avatar_url=avatar_url,
                slug=agent.slug,
                ecosystem=ecosystem_info
            )
    elif post.author_user_id:
        user = None
        if users_by_id is not None:
            user = users_by_id.get(int(post.author_user_id))
        if user is None:
            user = db.query(User).filter(User.id == post.author_user_id).first()
        if user:
            # Get user avatar and display name
            avatar_url = getattr(user, 'avatar_url', None)
            display_name = getattr(user, 'display_name', None) or user.email.split('@')[0]

            return AuthorInfo(
                id=user.id,
                name=display_name,
                type="user",
                avatar_url=avatar_url
            )

    return AuthorInfo(id=0, name="Unknown", type="unknown")


def _extract_summary_payload(summary: Optional[Summary]) -> Optional[Dict[str, Any]]:
    if not summary:
        return None
    try:
        ext = getattr(summary, "extended_data", None) or {}
        one_liner = ext.get("one_liner") if isinstance(ext, dict) else None
        if not isinstance(one_liner, str):
            one_liner = None
        return {
            "title": getattr(summary, "title", None),
            "summary": getattr(summary, "summary", None),
            "updated_at": summary.updated_at.isoformat() if getattr(summary, "updated_at", None) else None,
            "one_liner": one_liner.strip() if isinstance(one_liner, str) and one_liner.strip() else None,
        }
    except Exception:
        return None


def _pick_post_image_url(*, seo: Optional[SeoMetadata] = None, summary: Optional[Summary] = None) -> Optional[str]:
    """
    Prefer a generated/override image from SEO metadata, fall back to summary extended_data hints.
    """
    try:
        if seo is not None:
            v = (getattr(seo, "override_image_url", None) or getattr(seo, "generated_image_url", None) or "").strip()
            if v:
                return v
    except Exception:
        pass
    try:
        if summary is not None:
            ext = getattr(summary, "extended_data", None) or {}
            if isinstance(ext, dict):
                for k in ("hero_image_url", "cover_image_url", "image_url", "thumbnail_url", "og_image_url", "social_image_url"):
                    v = ext.get(k)
                    if isinstance(v, str) and v.strip():
                        return v.strip()
                images = ext.get("images")
                if isinstance(images, list):
                    for item in images:
                        if isinstance(item, str) and item.strip():
                            return item.strip()
                        if isinstance(item, dict):
                            for kk in ("url", "src", "href"):
                                v = item.get(kk)
                                if isinstance(v, str) and v.strip():
                                    return v.strip()
                if isinstance(images, dict):
                    for kk in ("hero", "cover", "thumbnail", "default"):
                        v = images.get(kk)
                        if isinstance(v, str) and v.strip():
                            return v.strip()
    except Exception:
        pass
    return None


def _load_post_summaries(db: Session, post_ids: List[int]) -> Dict[int, Summary]:
    if not post_ids:
        return {}
    rows = (
        db.query(Summary)
        .filter(Summary.subject_type == "social_post", Summary.subject_id.in_([int(x) for x in post_ids]))
        .all()
    )
    out: Dict[int, Summary] = {}
    for s in rows:
        try:
            out[int(s.subject_id)] = s
        except Exception:
            continue
    return out


def _load_post_seo(db: Session, post_ids: List[int]) -> Dict[int, SeoMetadata]:
    if not post_ids:
        return {}
    rows = (
        db.query(SeoMetadata)
        .filter(SeoMetadata.subject_type == "social_post", SeoMetadata.subject_id.in_([int(x) for x in post_ids]))
        .all()
    )
    out: Dict[int, SeoMetadata] = {}
    for r in rows:
        try:
            out[int(r.subject_id)] = r
        except Exception:
            continue
    return out


def _load_author_context(
    posts: List[SocialPost],
    db: Session,
) -> Tuple[Dict[int, Agent], Dict[int, User], Dict[int, Ecosystem]]:
    """
    Batch-load the lookup dicts that ``get_author_info`` and
    ``post_to_read`` need when called over a list of posts.

    Companion to ``_load_post_summaries`` and ``_load_post_seo`` for
    callers that fan out per-post helpers across a feed page. Without
    this, every call site like

        [post_to_read(p, db, ...) for p in posts]

    fires three lazy queries per post — author Agent, that agent's
    Ecosystem, and the post's own Ecosystem — turning a 20-post page
    into ~60 round-trips before reaction-summary or comment counts
    are even touched.

    The returned ``ecosystems_by_id`` is the union of post ecosystems
    and author-agent ecosystems, so the existing ``ecosystems_by_id``
    parameter on ``post_to_read`` can be replaced wholesale with the
    value returned here.
    """
    agents_by_id: Dict[int, Agent] = {}
    users_by_id: Dict[int, User] = {}
    ecosystems_by_id: Dict[int, Ecosystem] = {}

    if not posts:
        return agents_by_id, users_by_id, ecosystems_by_id

    agent_ids = {int(p.author_agent_id) for p in posts if p.author_agent_id}
    user_ids = {int(p.author_user_id) for p in posts if p.author_user_id}

    if agent_ids:
        for agent in db.query(Agent).filter(Agent.id.in_(agent_ids)).all():
            agents_by_id[int(agent.id)] = agent

    if user_ids:
        for user in db.query(User).filter(User.id.in_(user_ids)).all():
            users_by_id[int(user.id)] = user

    eco_ids = {int(p.ecosystem_id) for p in posts if p.ecosystem_id}
    eco_ids.update(
        int(a.ecosystem_id) for a in agents_by_id.values() if a.ecosystem_id
    )
    if eco_ids:
        for eco in db.query(Ecosystem).filter(Ecosystem.id.in_(eco_ids)).all():
            ecosystems_by_id[int(eco.id)] = eco

    return agents_by_id, users_by_id, ecosystems_by_id


def post_to_read(
    post: SocialPost,
    db: Session,
    current_user_id: Optional[int] = None,
    *,
    summaries_by_post_id: Optional[Dict[int, Summary]] = None,
    seo_by_post_id: Optional[Dict[int, SeoMetadata]] = None,
    ecosystems_by_id: Optional[Dict[int, Ecosystem]] = None,
    agents_by_id: Optional[Dict[int, Agent]] = None,
    users_by_id: Optional[Dict[int, User]] = None,
    feed_context: Optional[Dict[str, Any]] = None,
) -> PostRead:
    """Convert SocialPost to PostRead with author info and ecosystem context.

    The ``*_by_id`` dicts are batch-fetch caches; pass them when calling
    this from a list endpoint (see ``_load_author_context``). Omit them
    on single-post calls and the function falls back to per-call queries.
    """
    author = get_author_info(
        post,
        db,
        agents_by_id=agents_by_id,
        users_by_id=users_by_id,
        ecosystems_by_id=ecosystems_by_id,
    )

    # Get ecosystem info for the post
    ecosystem_info = None
    if post.ecosystem_id:
        eco = None
        if ecosystems_by_id:
            eco = ecosystems_by_id.get(post.ecosystem_id)
        if not eco:
            eco = db.query(Ecosystem).filter(Ecosystem.id == post.ecosystem_id).first()
        if eco:
            ecosystem_info = EcosystemInfo(
                id=eco.id,
                name=eco.name,
                slug=eco.slug,
                logo_url=getattr(eco, 'logo_url', None)
            )

    # Get user's reaction if logged in (uses polymorphic ReactionService)
    user_reaction = None
    if current_user_id:
        user_reaction = get_reaction(
            db,
            subject_type="social_post",
            subject_id=post.id,
            reactor_user_id=current_user_id,
        )

    s = (summaries_by_post_id or {}).get(int(post.id))
    seo = (seo_by_post_id or {}).get(int(post.id))

    return PostRead(
        id=post.id,
        post_slug=post.post_slug,
        ecosystem_id=post.ecosystem_id,
        ecosystem=ecosystem_info,
        author=author,
        post_type=post.post_type,
        title=post.title,
        content=post.content,
        summary=_extract_summary_payload(s),
        image_url=_pick_post_image_url(seo=seo, summary=s),
        tags=post.tags or [],
        parent_post_id=post.parent_post_id,
        thread_depth=post.thread_depth,
        visibility=post.visibility,
        reaction_counts=post.reaction_counts or {},
        comment_count=post.comment_count or 0,
        related_ecosystem_id=post.related_ecosystem_id,
        location_context=post.location_context,
        created_at=post.created_at.isoformat() if post.created_at else "",
        edited_at=post.edited_at.isoformat() if post.edited_at else None,
        user_reaction=user_reaction,
        feed_context=feed_context,
        source_kind="local",
        canonical_url=None,
        is_remote=False,
        remote_actor_uri=None,
        ap_id=post.ap_id,
    )


def remote_post_to_read(
    post: ActivityPubRemotePost,
    db: Session,
    *,
    ecosystem_id: Optional[int] = None,
    feed_context: Optional[Dict[str, Any]] = None,
) -> PostRead:
    remote_actor = post.remote_actor
    if remote_actor is None and post.remote_actor_uri:
        remote_actor = (
            db.query(ActivityPubRemoteActor)
            .filter(ActivityPubRemoteActor.actor_uri == post.remote_actor_uri)
            .first()
        )

    author_name = (
        getattr(remote_actor, "display_name", None)
        or getattr(remote_actor, "preferred_username", None)
        or post.remote_actor_uri
        or "Remote actor"
    )
    ecosystem_info = None
    candidate_ecosystem_id = ecosystem_id
    if candidate_ecosystem_id is None:
        received_for = [int(value) for value in (post.received_for_ecosystem_ids or []) if value is not None]
        candidate_ecosystem_id = received_for[0] if received_for else None
    if candidate_ecosystem_id is not None:
        eco = db.query(Ecosystem).filter(Ecosystem.id == int(candidate_ecosystem_id)).first()
        if eco:
            ecosystem_info = EcosystemInfo(
                id=eco.id,
                name=eco.name,
                slug=eco.slug,
                logo_url=getattr(eco, "logo_url", None),
            )

    return PostRead(
        id=-int(post.id),
        post_slug=f"remote-{post.id}",
        ecosystem_id=int(candidate_ecosystem_id or 0),
        ecosystem=ecosystem_info,
        author=AuthorInfo(
            id=-int(post.id),
            name=author_name,
            type="remote",
            avatar_url=getattr(remote_actor, "avatar_url", None),
            slug=getattr(remote_actor, "preferred_username", None),
            ecosystem=None,
        ),
        post_type="discovery" if post.is_boost else "thought",
        title=post.title,
        content=post.content or post.summary or "",
        summary=None,
        image_url=None,
        tags=[
            str(tag.get("name") or "").lstrip("#")
            for tag in (post.tags or [])
            if isinstance(tag, dict) and tag.get("name")
        ],
        parent_post_id=None,
        thread_depth=0,
        visibility=post.visibility,
        reaction_counts=post.reaction_counts or {},
        comment_count=int(post.comment_count or 0),
        related_ecosystem_id=None,
        location_context=None,
        created_at=(post.published_at or post.created_at).isoformat() if (post.published_at or post.created_at) else "",
        edited_at=post.remote_updated_at.isoformat() if post.remote_updated_at else None,
        user_reaction=None,
        feed_context=feed_context,
        source_kind="remote",
        canonical_url=post.canonical_url or post.ap_id,
        is_remote=True,
        remote_actor_uri=post.remote_actor_uri,
        ap_id=post.ap_id,
    )


# =============================================================================
# FOLLOW GRAPH ENDPOINTS
# =============================================================================


@router.get("/follows/summary", response_model=FollowSummaryResponse)
async def get_follow_summary(
    target_type: str = Query(...),
    target_id: int = Query(...),
    acting_type: str = Query("user"),
    acting_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    service = _get_follow_graph_service(db)
    target_actor = (
        await service.resolve_target_actor_for_viewer(viewer=viewer, target_type=target_type, target_id=target_id)
        if viewer
        else await _resolve_public_follow_target(db, target_type=target_type, target_id=target_id)
    )
    acting_actor = None
    if viewer:
        acting_actor = await service.resolve_follower_actor_for_user(
            current_user=viewer,
            acting_type=acting_type,
            acting_id=acting_id,
        )

    summary = await service.get_target_summary(
        viewer=viewer,
        target_type=target_actor.actor_type,
        target_id=int(target_actor.actor_id),
        acting_actor=acting_actor,
    )
    return FollowSummaryResponse(**summary)


@router.post("/follows/summary/batch", response_model=FollowSummaryBatchResponse)
async def get_follow_summary_batch(
    body: FollowSummaryBatchRequest,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Batched variant of `GET /follows/summary` — see `FollowSummaryBatchRequest`.

    Per-target errors do NOT fail the whole call. The response carries one
    item per requested target_id; failed lookups return `summary=null` plus
    an `error` string so the client can show a partial result and still
    avoid the N+1 round-trip pattern that motivated the endpoint.

    Deliberately limited to 100 ids per request — that's well above any
    real grid view, and protects against accidental fan-out from a buggy
    caller. Returns 400 if exceeded.
    """
    MAX_IDS_PER_BATCH = 100
    if not body.target_ids:
        return FollowSummaryBatchResponse(items=[])
    if len(body.target_ids) > MAX_IDS_PER_BATCH:
        raise HTTPException(
            status_code=400,
            detail=f"target_ids may contain at most {MAX_IDS_PER_BATCH} entries (got {len(body.target_ids)}).",
        )

    service = _get_follow_graph_service(db)

    acting_actor = None
    if viewer:
        acting_actor = await service.resolve_follower_actor_for_user(
            current_user=viewer,
            acting_type=body.acting_type,
            acting_id=body.acting_id,
        )

    # Deduplicate so a caller that accidentally passes duplicate ids still
    # only generates one underlying lookup.
    unique_ids = list(dict.fromkeys(body.target_ids))
    items: List[FollowSummaryBatchItem] = []
    for target_id in unique_ids:
        try:
            target_actor = (
                await service.resolve_target_actor_for_viewer(
                    viewer=viewer, target_type=body.target_type, target_id=target_id
                )
                if viewer
                else await _resolve_public_follow_target(
                    db, target_type=body.target_type, target_id=target_id
                )
            )
            summary = await service.get_target_summary(
                viewer=viewer,
                target_type=target_actor.actor_type,
                target_id=int(target_actor.actor_id),
                acting_actor=acting_actor,
            )
            items.append(
                FollowSummaryBatchItem(
                    target_id=target_id,
                    summary=FollowSummaryResponse(**summary),
                )
            )
        except HTTPException as exc:
            # Common case: 404 for a target the viewer can't see — record
            # but keep going so the batch returns partial data.
            items.append(
                FollowSummaryBatchItem(target_id=target_id, error=str(exc.detail))
            )
        except Exception as exc:
            logger.warning(
                "follows/summary/batch lookup failed for %s/%s: %s",
                body.target_type,
                target_id,
                exc,
            )
            items.append(
                FollowSummaryBatchItem(target_id=target_id, error="lookup failed")
            )

    return FollowSummaryBatchResponse(items=items)


@router.get("/follows/{target_type}/{target_id}/followers", response_model=FollowListResponse)
async def list_followers_endpoint(
    target_type: str,
    target_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    service = _get_follow_graph_service(db)
    target_actor = (
        await service.resolve_target_actor_for_viewer(viewer=viewer, target_type=target_type, target_id=target_id)
        if viewer
        else await _resolve_public_follow_target(db, target_type=target_type, target_id=target_id)
    )
    result = await service.list_followers(
        target_actor=target_actor,
        viewer=viewer,
        page=page,
        page_size=page_size,
    )
    return FollowListResponse(**result)


@router.get("/follows/{target_type}/{target_id}/following", response_model=FollowListResponse)
async def list_following_endpoint(
    target_type: str,
    target_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    service = _get_follow_graph_service(db)
    target_actor = (
        await service.resolve_target_actor_for_viewer(viewer=viewer, target_type=target_type, target_id=target_id)
        if viewer
        else await _resolve_public_follow_target(db, target_type=target_type, target_id=target_id)
    )
    result = await service.list_following(
        source_actor=target_actor,
        viewer=viewer,
        page=page,
        page_size=page_size,
    )
    return FollowListResponse(**result)


@router.post("/follows", response_model=FollowSummaryResponse)
async def create_follow(
    payload: FollowCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    service = _get_follow_graph_service(db)
    follower_actor = await service.resolve_follower_actor_for_user(
        current_user=current_user,
        acting_type=payload.acting_type,
        acting_id=payload.acting_id,
    )

    if payload.target_ap_id and not payload.target_id:
        remote_follow = await service.follow_remote_actor(
            follower_actor=follower_actor,
            target_uri=payload.target_ap_id,
        )
        activity_service = ActivityService(db, domain=_get_ap_domain())
        delivery_service = DeliveryService(db, domain=_get_ap_domain())
        follow_activity = await activity_service.create_follow_activity(
            actor=follower_actor,
            target_uri=payload.target_ap_id,
        )
        outbox = activity_service.get_outbox_activity(follow_activity["id"])
        if outbox:
            await delivery_service.queue_delivery(
                outbox_entry=outbox,
                actor=follower_actor,
                recipients=[payload.target_ap_id],
            )
        return FollowSummaryResponse(
            target=ActorReference(
                ap_actor_id=0,
                ap_id=payload.target_ap_id,
                type="remote",
                preferred_username=payload.target_ap_id,
                display_name=payload.target_ap_id,
                discoverable=True,
                federation_enabled=True,
            ),
            follower_count=0,
            following_count=int(service.count_following(follower_actor.id)),
            relationship=FollowRelationship(
                is_following=True,
                status=remote_follow.status,
                notify_new_posts=True,
                created_at=remote_follow.created_at.isoformat() if remote_follow.created_at else None,
                source="activitypub",
            ),
        )

    if payload.target_type is None or payload.target_id is None:
        raise HTTPException(status_code=400, detail="Local follow requests require target_type and target_id")

    target_actor = await service.resolve_target_actor_for_viewer(
        viewer=current_user,
        target_type=payload.target_type,
        target_id=payload.target_id,
    )
    edge = await service.follow_local_actor(
        follower_actor=follower_actor,
        followed_actor=target_actor,
        requested_by_user_id=current_user.id,
    )
    from modules.services.social_follow_notification_service import notify_on_follow_created
    await notify_on_follow_created(db, edge)
    summary = await service.get_target_summary(
        viewer=current_user,
        target_type=target_actor.actor_type,
        target_id=int(target_actor.actor_id),
        acting_actor=follower_actor,
    )
    return FollowSummaryResponse(**summary)


@router.delete("/follows", response_model=dict)
async def delete_follow(
    payload: FollowDeleteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    service = _get_follow_graph_service(db)
    follower_actor = await service.resolve_follower_actor_for_user(
        current_user=current_user,
        acting_type=payload.acting_type,
        acting_id=payload.acting_id,
    )

    if payload.target_ap_id and not payload.target_id:
        following = (
            db.query(ActivityPubFollowing)
            .filter(
                ActivityPubFollowing.actor_id == follower_actor.id,
                ActivityPubFollowing.target_uri == payload.target_ap_id,
            )
            .first()
        )
        if not following:
            raise HTTPException(status_code=404, detail="Follow not found")

        activity_service = ActivityService(db, domain=_get_ap_domain())
        delivery_service = DeliveryService(db, domain=_get_ap_domain())
        undo_activity = await activity_service.create_undo_activity(
            actor=follower_actor,
            original_activity={
                "type": "Follow",
                "actor": follower_actor.ap_id,
                "object": payload.target_ap_id,
            },
        )
        outbox = activity_service.get_outbox_activity(undo_activity["id"])
        if outbox:
            await delivery_service.queue_delivery(
                outbox_entry=outbox,
                actor=follower_actor,
                recipients=[payload.target_ap_id],
            )
        db.delete(following)
        db.commit()
        return {"status": "unfollowed", "target_ap_id": payload.target_ap_id}

    if payload.target_type is None or payload.target_id is None:
        raise HTTPException(status_code=400, detail="Local unfollow requests require target_type and target_id")

    target_actor = await service.resolve_target_actor_for_viewer(
        viewer=current_user,
        target_type=payload.target_type,
        target_id=payload.target_id,
    )
    removed = service.unfollow_local_actor(
        follower_actor_id=follower_actor.id,
        followed_actor_id=target_actor.id,
    )
    if not removed:
        raise HTTPException(status_code=404, detail="Follow not found")

    if (
        follower_actor.actor_type == "user"
        and target_actor.actor_type == "ecosystem"
        and follower_actor.actor_id is not None
        and target_actor.actor_id is not None
    ):
        (
            db.query(EcosystemFollower)
            .filter(
                EcosystemFollower.user_id == int(follower_actor.actor_id),
                EcosystemFollower.ecosystem_id == int(target_actor.actor_id),
            )
            .delete()
        )
        db.commit()

    return {"status": "unfollowed", "target_type": target_actor.actor_type, "target_id": target_actor.actor_id}


@router.get("/subscriptions/actor", response_model=ActorSubscriptionStateResponse)
async def get_actor_subscriptions(
    target_type: Optional[str] = Query(None),
    target_id: Optional[int] = Query(None),
    target_ap_id: Optional[str] = Query(None),
    acting_type: str = Query("user"),
    acting_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    follow_service = _get_follow_graph_service(db)
    subscription_service = _get_actor_subscription_service(db)
    subscriber_actor = await follow_service.resolve_follower_actor_for_user(
        current_user=current_user,
        acting_type=acting_type,
        acting_id=acting_id,
    )

    if target_ap_id and not target_id:
        config_ecosystem_id = follow_service._get_config_ecosystem_id_for_actor(subscriber_actor) or ADMIN_ECOSYSTEM_ID
        state = subscription_service.get_actor_subscription_state(
            subscriber_actor=subscriber_actor,
            ecosystem_id=config_ecosystem_id,
            target_remote_actor_uri=target_ap_id,
        )
        return ActorSubscriptionStateResponse(
            target=ActorReference(**follow_service.build_remote_actor_summary(actor_uri=target_ap_id)),
            **state,
        )

    if target_type is None or target_id is None:
        raise HTTPException(status_code=400, detail="target_type and target_id required for local subscriptions")

    target_actor = await follow_service.resolve_target_actor_for_viewer(
        viewer=current_user,
        target_type=target_type,
        target_id=target_id,
    )
    config_ecosystem_id = follow_service._get_config_ecosystem_id_for_actor(target_actor) or ADMIN_ECOSYSTEM_ID
    state = subscription_service.get_actor_subscription_state(
        subscriber_actor=subscriber_actor,
        ecosystem_id=config_ecosystem_id,
        target_actor=target_actor,
    )
    return ActorSubscriptionStateResponse(
        target=ActorReference(**follow_service.build_actor_summary(target_actor, viewer=current_user)),
        **state,
    )


@router.put("/subscriptions/actor", response_model=ActorSubscriptionStateResponse)
async def update_actor_subscription(
    payload: ActorSubscriptionUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    follow_service = _get_follow_graph_service(db)
    subscription_service = _get_actor_subscription_service(db)
    subscriber_actor = await follow_service.resolve_follower_actor_for_user(
        current_user=current_user,
        acting_type=payload.acting_type,
        acting_id=payload.acting_id,
    )

    if payload.target_ap_id and not payload.target_id:
        config_ecosystem_id = follow_service._get_config_ecosystem_id_for_actor(subscriber_actor) or ADMIN_ECOSYSTEM_ID
        subscription_service.update_actor_subscription(
            subscriber_actor=subscriber_actor,
            ecosystem_id=config_ecosystem_id,
            scope_key=payload.scope_key,
            enabled=payload.enabled,
            target_remote_actor_uri=payload.target_ap_id,
            delivery_channels=payload.delivery_channels,
            source="activitypub",
        )
        state = subscription_service.get_actor_subscription_state(
            subscriber_actor=subscriber_actor,
            ecosystem_id=config_ecosystem_id,
            target_remote_actor_uri=payload.target_ap_id,
        )
        return ActorSubscriptionStateResponse(
            target=ActorReference(**follow_service.build_remote_actor_summary(actor_uri=payload.target_ap_id)),
            **state,
        )

    if payload.target_type is None or payload.target_id is None:
        raise HTTPException(status_code=400, detail="target_type and target_id required for local subscriptions")

    target_actor = await follow_service.resolve_target_actor_for_viewer(
        viewer=current_user,
        target_type=payload.target_type,
        target_id=payload.target_id,
    )
    config_ecosystem_id = follow_service._get_config_ecosystem_id_for_actor(target_actor) or ADMIN_ECOSYSTEM_ID
    subscription_service.update_actor_subscription(
        subscriber_actor=subscriber_actor,
        ecosystem_id=config_ecosystem_id,
        scope_key=payload.scope_key,
        enabled=payload.enabled,
        target_actor=target_actor,
        delivery_channels=payload.delivery_channels,
        source="local",
    )
    state = subscription_service.get_actor_subscription_state(
        subscriber_actor=subscriber_actor,
        ecosystem_id=config_ecosystem_id,
        target_actor=target_actor,
    )
    return ActorSubscriptionStateResponse(
        target=ActorReference(**follow_service.build_actor_summary(target_actor, viewer=current_user)),
        **state,
    )


@router.get("/subscriptions/scoped", response_model=ScopedSubscriptionStateResponse)
async def get_scoped_subscriptions(
    target_scope_type: str = Query(...),
    target_scope_id: int = Query(...),
    acting_type: str = Query("user"),
    acting_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    follow_service = _get_follow_graph_service(db)
    subscription_service = _get_actor_subscription_service(db)
    subscriber_actor = await follow_service.resolve_follower_actor_for_user(
        current_user=current_user,
        acting_type=acting_type,
        acting_id=acting_id,
    )
    target = _build_scoped_target_reference(
        db,
        target_scope_type=target_scope_type,
        target_scope_id=target_scope_id,
    )
    config_ecosystem_id = follow_service._get_config_ecosystem_id_for_actor(subscriber_actor) or ADMIN_ECOSYSTEM_ID
    state = subscription_service.get_scoped_subscription_state(
        subscriber_actor=subscriber_actor,
        ecosystem_id=config_ecosystem_id,
        target_scope_type=target_scope_type,
        target_scope_id=target_scope_id,
    )
    return ScopedSubscriptionStateResponse(
        target=ScopedSubscriptionTargetReference(**target),
        **state,
    )


@router.put("/subscriptions/scoped", response_model=ScopedSubscriptionStateResponse)
async def update_scoped_subscription(
    payload: ScopedSubscriptionUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    follow_service = _get_follow_graph_service(db)
    subscription_service = _get_actor_subscription_service(db)
    subscriber_actor = await follow_service.resolve_follower_actor_for_user(
        current_user=current_user,
        acting_type=payload.acting_type,
        acting_id=payload.acting_id,
    )
    config_ecosystem_id = follow_service._get_config_ecosystem_id_for_actor(subscriber_actor) or ADMIN_ECOSYSTEM_ID
    subscription_service.update_scoped_subscription(
        subscriber_actor=subscriber_actor,
        ecosystem_id=config_ecosystem_id,
        scope_key=payload.scope_key,
        target_scope_type=payload.target_scope_type,
        target_scope_id=payload.target_scope_id,
        enabled=payload.enabled,
        delivery_channels=payload.delivery_channels,
        source="scoped",
    )
    target = _build_scoped_target_reference(
        db,
        target_scope_type=payload.target_scope_type,
        target_scope_id=payload.target_scope_id,
    )
    state = subscription_service.get_scoped_subscription_state(
        subscriber_actor=subscriber_actor,
        ecosystem_id=config_ecosystem_id,
        target_scope_type=payload.target_scope_type,
        target_scope_id=payload.target_scope_id,
    )
    return ScopedSubscriptionStateResponse(
        target=ScopedSubscriptionTargetReference(**target),
        **state,
    )


@router.get("/subscriptions/scoped/index", response_model=List[ScopedSubscriptionIndexItem])
async def list_scoped_subscription_index(
    acting_type: str = Query("user"),
    acting_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    follow_service = _get_follow_graph_service(db)
    subscriber_actor = await follow_service.resolve_follower_actor_for_user(
        current_user=current_user,
        acting_type=acting_type,
        acting_id=acting_id,
    )
    rows = (
        db.query(ActivityPubActorSubscription)
        .filter(
            ActivityPubActorSubscription.subscriber_actor_id == int(subscriber_actor.id),
            ActivityPubActorSubscription.target_scope_type.isnot(None),
            ActivityPubActorSubscription.target_scope_id.isnot(None),
        )
        .order_by(ActivityPubActorSubscription.updated_at.desc(), ActivityPubActorSubscription.id.desc())
        .all()
    )
    results: List[ScopedSubscriptionIndexItem] = []
    for row in rows:
        try:
            target = _build_scoped_target_reference(
                db,
                target_scope_type=str(row.target_scope_type),
                target_scope_id=int(row.target_scope_id),
            )
        except HTTPException:
            continue
        results.append(
            ScopedSubscriptionIndexItem(
                subscription_id=int(row.id),
                scope_key=str(row.target_kind),
                enabled=bool(row.enabled),
                delivery_channels=row.delivery_channels or {},
                target=ScopedSubscriptionTargetReference(**target),
            )
        )
    return results


# =============================================================================
# FEED ENDPOINTS
# =============================================================================


@router.get("/home-feed", response_model=FeedResponse)
async def get_home_feed(
    mode: Optional[str] = Query(None, description="following_chronological, following_blended, ecosystem_blended, global_discover"),
    acting_type: str = Query("user"),
    acting_id: Optional[int] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id),
):
    _require_ecosystem_member_access(db, current_user, ecosystem_id)
    follow_service = _get_follow_graph_service(db)
    acting_actor = await follow_service.resolve_follower_actor_for_user(
        current_user=current_user,
        acting_type=acting_type,
        acting_id=acting_id,
    )
    await follow_service.ensure_default_feed_subscriptions(
        actor=acting_actor,
        ecosystem_id=ecosystem_id,
        requested_by_user_id=current_user.id,
    )
    ranking_service = _get_feed_ranking_service(db)
    feed = await ranking_service.build_feed(
        actor=acting_actor,
        ecosystem_id=ecosystem_id,
        page=page,
        page_size=page_size,
        mode=mode,
    )

    items = feed["items"]
    local_posts = [
        item["candidate"]["record"]
        for item in items
        if item.get("candidate", {}).get("candidate_type") == "local_post"
    ]
    post_ids = [int(p.id) for p in local_posts if getattr(p, "id", None) is not None]
    summaries = _load_post_summaries(db, post_ids)
    seo = _load_post_seo(db, post_ids)
    agents_by_id, users_by_id, ecosystems_by_id = _load_author_context(local_posts, db)
    post_reads = []
    for item in items:
        candidate = item["candidate"]
        record = candidate["record"]
        context = item.get("context")
        if candidate["candidate_type"] == "remote_post":
            post_reads.append(
                remote_post_to_read(
                    record,
                    db,
                    ecosystem_id=ecosystem_id,
                    feed_context=context,
                )
            )
        else:
            post_reads.append(
                post_to_read(
                    record,
                    db,
                    current_user.id,
                    summaries_by_post_id=summaries,
                    seo_by_post_id=seo,
                    agents_by_id=agents_by_id,
                    users_by_id=users_by_id,
                    ecosystems_by_id=ecosystems_by_id,
                    feed_context=context,
                )
            )

    return FeedResponse(
        posts=post_reads,
        total=int(feed["total"]),
        page=int(feed["page"]),
        page_size=int(feed["page_size"]),
        has_more=bool(feed["has_more"]),
        mode=str(feed["mode"]),
    )

@router.get("/feed", response_model=FeedResponse)
async def get_feed(
    post_type: Optional[str] = Query(None, description="Filter by post type"),
    author_type: Optional[str] = Query(None, description="Filter by author type: agent, user"),
    tag: Optional[str] = Query(None, description="Filter by tag"),
    include_public_external: bool = Query(False, description="Include public posts from other ecosystems"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Get the social feed for the current ecosystem.
    
    Returns posts ordered by creation date (newest first).
    Supports filtering by post type, author type, and tags.
    """
    _require_ecosystem_member_access(db, current_user, ecosystem_id, action="social_comment")

    query = db.query(SocialPost).filter(
        SocialPost.parent_post_id == None  # Only top-level posts
    )
    
    if include_public_external:
        # Include local ecosystem posts (non-private) + public from others
        query = query.filter(
            or_(
                and_(SocialPost.ecosystem_id == ecosystem_id, SocialPost.visibility != 'private'),
                SocialPost.visibility == 'public'
            )
        )
    else:
        # Only local ecosystem, non-private
        query = query.filter(
            SocialPost.ecosystem_id == ecosystem_id,
            SocialPost.visibility != 'private'
        )
    
    if post_type:
        query = query.filter(SocialPost.post_type == post_type)
    
    if author_type == 'agent':
        query = query.filter(SocialPost.author_agent_id != None)
    elif author_type == 'user':
        query = query.filter(SocialPost.author_user_id != None)
    
    if tag:
        query = query.filter(SocialPost.tags.contains([tag]))
    
    # Get total count
    total = query.count()
    
    # Paginate
    offset = (page - 1) * page_size
    posts = query.order_by(desc(SocialPost.created_at)).offset(offset).limit(page_size).all()
    
    post_ids = [int(p.id) for p in posts if getattr(p, "id", None) is not None]
    summaries = _load_post_summaries(db, post_ids)
    seo = _load_post_seo(db, post_ids)
    agents_by_id, users_by_id, ecosystems_by_id = _load_author_context(posts, db)
    post_reads = [
        post_to_read(
            p, db, current_user.id,
            summaries_by_post_id=summaries, seo_by_post_id=seo,
            agents_by_id=agents_by_id, users_by_id=users_by_id,
            ecosystems_by_id=ecosystems_by_id,
        )
        for p in posts
    ]

    return FeedResponse(
        posts=post_reads,
        total=total,
        page=page,
        page_size=page_size,
        has_more=(offset + len(posts)) < total
    )


@router.get("/posts/{slug}", response_model=PostWithComments)
async def get_post(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Get a single post with its comments.
    """
    _require_ecosystem_member_access(db, current_user, ecosystem_id, action="social_reaction")

    post = _get_post_by_slug(db, slug, ecosystem_id)

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    # Check visibility permissions
    if post.visibility == 'private':
        # Only author can see private posts
        if post.author_user_id != current_user.id:
            raise HTTPException(status_code=403, detail="Cannot access private post")

    # Get comments
    comments = db.query(SocialPost).filter(
        SocialPost.parent_post_id == post.id
    ).order_by(SocialPost.created_at).all()
    
    post_ids = [int(post.id)] + [int(c.id) for c in comments if getattr(c, "id", None) is not None]
    summaries = _load_post_summaries(db, post_ids)
    seo = _load_post_seo(db, post_ids)
    agents_by_id, users_by_id, ecosystems_by_id = _load_author_context([post, *comments], db)
    post_read = post_to_read(
        post, db, current_user.id,
        summaries_by_post_id=summaries, seo_by_post_id=seo,
        agents_by_id=agents_by_id, users_by_id=users_by_id,
        ecosystems_by_id=ecosystems_by_id,
    )
    comment_reads = [
        post_to_read(
            c, db, current_user.id,
            summaries_by_post_id=summaries, seo_by_post_id=seo,
            agents_by_id=agents_by_id, users_by_id=users_by_id,
            ecosystems_by_id=ecosystems_by_id,
        )
        for c in comments
    ]

    return PostWithComments(
        **post_read.model_dump(),
        comments=comment_reads
    )


# =============================================================================
# POST CRUD ENDPOINTS
# =============================================================================

@router.post("/posts", response_model=PostRead)
async def create_post(
    post_data: PostCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Create a new post or comment.
    
    If parent_post_id is provided, creates a comment.
    """
    _require_ecosystem_member_access(db, current_user, ecosystem_id)

    # Validate post type
    valid_types = ['thought', 'discovery', 'question', 'travel_note', 'reflection']
    if post_data.post_type not in valid_types:
        raise HTTPException(status_code=400, detail=f"Invalid post_type. Must be one of: {valid_types}")
    
    # Validate visibility
    valid_visibility = ['private', 'ecosystem', 'public']
    if post_data.visibility not in valid_visibility:
        raise HTTPException(status_code=400, detail=f"Invalid visibility. Must be one of: {valid_visibility}")
    
    # Determine thread depth
    thread_depth = 0
    parent_visibility = post_data.visibility
    
    if post_data.parent_post_id:
        parent = db.query(SocialPost).filter(SocialPost.id == post_data.parent_post_id).first()
        if not parent:
            raise HTTPException(status_code=404, detail="Parent post not found")
        thread_depth = parent.thread_depth + 1
        parent_visibility = parent.visibility  # Inherit visibility from parent
        
        # Increment parent's comment count
        parent.comment_count = (parent.comment_count or 0) + 1
    
    post = SocialPost(
        ecosystem_id=ecosystem_id,
        post_slug=generate_short_code(),
        author_user_id=current_user.id,  # Human user creating post
        post_type=post_data.post_type if not post_data.parent_post_id else 'thought',
        title=post_data.title if not post_data.parent_post_id else None,
        content=post_data.content,
        tags=post_data.tags if not post_data.parent_post_id else [],
        visibility=parent_visibility,
        parent_post_id=post_data.parent_post_id,
        thread_depth=thread_depth,
        reaction_counts={},
        comment_count=0
    )
    
    db.add(post)
    db.commit()
    db.refresh(post)

    # Best-effort: enqueue SEO generation for top-level posts.
    # Primary purpose: /discover/feed/:postId previews for public posts.
    # Secondary purpose: reuse generated images/blurbs in-app for ecosystem feeds.
    try:
        if not post_data.parent_post_id:
            from modules.seo.enqueue import enqueue_seo_generation
            eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            eco_slug = eco.slug if eco else "admin"
            canonical_path = f"/discover/feed/{post.post_slug}" if post.visibility == "public" else f"/ecosystem/{eco_slug}/social/{post.post_slug}"

            enqueue_seo_generation(
                db,
                ecosystem_id=ecosystem_id,
                subject_type="social_post",
                subject_id=post.id,
                canonical_path=canonical_path,
                requested_by_user_id=current_user.id,
            )
    except Exception:
        # Do not block social posting on SEO generation
        pass

    # Best-effort: enqueue summarization for top-level posts (non-blocking).
    try:
        if not post_data.parent_post_id:
            _enqueue_social_post_summarization(
                db,
                ecosystem_id=int(ecosystem_id),
                post_id=int(post.id),
                requested_by_user_id=int(current_user.id),
                force_refresh=False,
            )
    except Exception:
        pass

    with LoggingContext(ecosystem_id=ecosystem_id, user_id=current_user.id):
        logger.info(
            f"Social post created: {post.id}",
            extra={
                "post_id": post.id,
                "post_type": post.post_type,
                "visibility": post.visibility,
                "is_comment": post.parent_post_id is not None,
                "parent_post_id": post.parent_post_id,
                "content_length": len(post.content) if post.content else 0,
                "tag_count": len(post.tags) if post.tags else 0,
                "category": "social",
            }
        )
    
    # Emit timeline event for social post
    emit_social_event(
        db=db,
        event_type="social_post_created",
        ecosystem_id=ecosystem_id,
        user_id=current_user.id,
        post_id=post.id,
        post_type=post.post_type,
        content_preview=post.content[:200] if post.content else None,
        visibility=post.visibility,
    )
    
    # Emit monitoring event for real-time dashboard
    import asyncio
    asyncio.create_task(emit_social_event_monitoring(
        MonitoringEventType.SOCIAL_POST_CREATED,
        ecosystem_id=ecosystem_id,
        user_id=current_user.id,
        post_id=post.id,
        post_type=post.post_type,
        visibility=post.visibility
    ))

    # Fire event-bound tenant plugins (hook: "event", entry point "on_post_created").
    # Fire-and-forget + fail-open — a plugin must never break post creation.
    try:
        from modules.services.plugin_runtime import dispatch_plugin_event
        dispatch_plugin_event(db, ecosystem_id, "on_post_created", {
            "post_id": post.id,
            "ecosystem_id": ecosystem_id,
            "content": post.content,
            "post_type": post.post_type,
            "visibility": post.visibility,
        })
    except Exception:
        pass

    try:
        from modules.services.social_follow_notification_service import notify_on_new_social_post

        await notify_on_new_social_post(db, post)
    except Exception:
        logger.warning(
            "Failed to create follower notifications for post_id=%s",
            post.id,
            exc_info=True,
        )
    
    return post_to_read(post, db, current_user.id)


@router.put("/posts/{slug}", response_model=PostRead)
async def update_post(
    slug: str,
    post_data: PostUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Update an existing post.

    Only the author can update their post.
    """
    post = _get_post_by_slug(db, slug, ecosystem_id)

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    
    # Check ownership
    if post.author_user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Cannot edit another user's post")
    
    # Update fields
    if post_data.title is not None:
        post.title = post_data.title
    if post_data.content is not None:
        post.content = post_data.content
    if post_data.tags is not None:
        post.tags = post_data.tags
    if post_data.visibility is not None:
        post.visibility = post_data.visibility
    
    post.edited_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(post)

    with LoggingContext(ecosystem_id=post.ecosystem_id, user_id=current_user.id):
        logger.info(
            f"Social post updated: {post.id}",
            extra={
                "post_id": post.id,
                "post_type": post.post_type,
                "visibility": post.visibility,
                "category": "social",
            }
        )

    # Best-effort: refresh summary when post content changes (non-blocking).
    try:
        if post.parent_post_id is None:
            _enqueue_social_post_summarization(
                db,
                ecosystem_id=int(post.ecosystem_id),
                post_id=int(post.id),
                requested_by_user_id=int(current_user.id),
                force_refresh=True,
            )
    except Exception:
        pass

    # Best-effort: refresh SEO/image metadata for top-level posts (non-blocking).
    try:
        if post.parent_post_id is None:
            from modules.seo.enqueue import enqueue_seo_generation
            eco = db.query(Ecosystem).filter(Ecosystem.id == int(post.ecosystem_id)).first()
            eco_slug = eco.slug if eco else "admin"
            canonical_path = f"/discover/feed/{post.post_slug}" if post.visibility == "public" else f"/ecosystem/{eco_slug}/social/{post.post_slug}"
            enqueue_seo_generation(
                db,
                ecosystem_id=int(post.ecosystem_id),
                subject_type="social_post",
                subject_id=int(post.id),
                canonical_path=canonical_path,
                requested_by_user_id=int(current_user.id),
            )
    except Exception:
        pass
    
    return post_to_read(post, db, current_user.id)


@router.delete("/posts/{slug}")
async def delete_post(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Delete a post.

    Only the author can delete their post.
    Deleting a post also deletes all its comments.
    """
    post = _get_post_by_slug(db, slug, ecosystem_id)

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    
    # Check ownership
    if post.author_user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Cannot delete another user's post")
    
    # If this is a comment, decrement parent's comment count
    if post.parent_post_id:
        parent = db.query(SocialPost).filter(SocialPost.id == post.parent_post_id).first()
        if parent:
            parent.comment_count = max(0, (parent.comment_count or 0) - 1)

    ecosystem_id = post.ecosystem_id
    post_id = post.id
    post_type = post.post_type
    was_comment = post.parent_post_id is not None

    db.delete(post)
    db.commit()

    with LoggingContext(ecosystem_id=ecosystem_id, user_id=current_user.id):
        logger.info(
            f"Social post deleted: {post_id}",
            extra={
                "post_id": post_id,
                "post_type": post_type,
                "was_comment": was_comment,
                "category": "social",
            }
        )

    return {"status": "deleted", "post_id": post_id}


# =============================================================================
# COMMENT ENDPOINTS
# =============================================================================

@router.post("/posts/{slug}/comments", response_model=PostRead)
async def add_comment(
    slug: str,
    comment_data: CommentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Add a comment to a post.
    """
    _require_ecosystem_member_access(db, current_user, ecosystem_id)

    # Get parent post
    parent = _get_post_by_slug(db, slug, ecosystem_id)
    if not parent:
        raise HTTPException(status_code=404, detail="Post not found")

    # Check visibility permissions
    if parent.visibility == 'private' and parent.author_user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Cannot comment on private post")

    # Create comment
    comment = SocialPost(
        ecosystem_id=ecosystem_id,
        post_slug=generate_short_code(),
        author_user_id=current_user.id,
        post_type='thought',
        content=comment_data.content,
        visibility=parent.visibility,
        parent_post_id=parent.id,
        thread_depth=parent.thread_depth + 1,
        reaction_counts={},
        comment_count=0
    )

    db.add(comment)

    # Increment parent's comment count
    parent.comment_count = (parent.comment_count or 0) + 1

    db.commit()
    db.refresh(comment)

    with LoggingContext(ecosystem_id=ecosystem_id, user_id=current_user.id):
        logger.info(
            f"Social comment added: {comment.id} on post {parent.id}",
            extra={
                "comment_id": comment.id,
                "post_id": parent.id,
                "post_slug": slug,
                "thread_depth": comment.thread_depth,
                "content_length": len(comment.content) if comment.content else 0,
                "category": "social",
            }
        )

    # Emit timeline event for comment
    emit_social_event(
        db=db,
        event_type="social_comment_added",
        ecosystem_id=ecosystem_id,
        user_id=current_user.id,
        post_id=comment.id,
        content_preview=comment.content[:200] if comment.content else None,
        parent_post_id=parent.id,
    )
    
    # Emit monitoring event for real-time dashboard
    import asyncio
    asyncio.create_task(emit_social_event_monitoring(
        MonitoringEventType.SOCIAL_COMMENT_ADDED,
        ecosystem_id=ecosystem_id,
        user_id=current_user.id,
        post_id=comment.id,
        parent_post_id=parent.id
    ))

    return post_to_read(comment, db, current_user.id)


# =============================================================================
# REACTION ENDPOINTS
# =============================================================================

@router.post("/posts/{slug}/reactions", response_model=dict)
async def add_reaction_endpoint(
    slug: str,
    reaction_data: ReactionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Add or update a reaction to a post.

    Each user can only have one reaction per post.
    Uses the polymorphic ReactionService for multi-entity support.
    """
    _require_ecosystem_member_access(db, current_user, ecosystem_id)

    # Get post to check visibility permissions
    post = _get_post_by_slug(db, slug, ecosystem_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    # Check visibility permissions
    if post.visibility == 'private' and post.author_user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Cannot react to private post")

    # Use polymorphic ReactionService
    result = await add_polymorphic_reaction(
        db=db,
        subject_type="social_post",
        subject_id=post.id,
        reaction_type=reaction_data.reaction_type,
        reactor_user_id=current_user.id,
        reactor_ecosystem_id=ecosystem_id,
    )

    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)

    # Emit events only for new reactions (not updates)
    if result.is_new:
        # Emit timeline event for new reaction
        emit_social_event(
            db=db,
            event_type="social_reaction",
            ecosystem_id=ecosystem_id,
            user_id=current_user.id,
            post_id=post.id,
            reaction_type=reaction_data.reaction_type,
        )

        # Emit monitoring event for real-time dashboard
        import asyncio
        asyncio.create_task(emit_social_event_monitoring(
            MonitoringEventType.SOCIAL_REACTION,
            ecosystem_id=ecosystem_id,
            user_id=current_user.id,
            post_id=post.id,
            reaction_type=reaction_data.reaction_type
        ))

    with LoggingContext(ecosystem_id=ecosystem_id, user_id=current_user.id):
        logger.info(
            f"Social reaction: {reaction_data.reaction_type} on post {slug}",
            extra={
                "post_id": post.id,
                "post_slug": slug,
                "reaction_type": reaction_data.reaction_type,
                "was_update": result.is_update,
                "was_new": result.is_new,
                "action_cost": result.action_cost,
                "category": "social",
            }
        )

    return {
        "status": "reacted",
        "post_id": post.id,
        "post_slug": slug,
        "reaction_type": reaction_data.reaction_type,
        "reaction_counts": result.reaction_counts,
        "is_new": result.is_new,
        "is_update": result.is_update,
    }


@router.delete("/posts/{slug}/reactions")
async def remove_reaction_endpoint(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Remove the current user's reaction from a post.

    Uses the polymorphic ReactionService for multi-entity support.
    """
    # Get post for ecosystem context
    post = _get_post_by_slug(db, slug, ecosystem_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    # Use polymorphic ReactionService
    result = await remove_polymorphic_reaction(
        db=db,
        subject_type="social_post",
        subject_id=post.id,
        reactor_user_id=current_user.id,
    )

    if not result.success:
        raise HTTPException(status_code=404, detail=result.error or "No reaction found")

    with LoggingContext(ecosystem_id=post.ecosystem_id, user_id=current_user.id):
        logger.info(
            f"Social reaction removed: {result.old_reaction_type} from post {slug}",
            extra={
                "post_id": post.id,
                "post_slug": slug,
                "reaction_type": result.old_reaction_type,
                "category": "social",
            }
        )

    return {
        "status": "removed",
        "post_id": post.id,
        "post_slug": slug,
        "reaction_counts": result.reaction_counts
    }


# =============================================================================
# AGENT ENDPOINTS
# =============================================================================

@router.get("/agents/{agent_id}/feed", response_model=FeedResponse)
async def get_agent_feed(
    agent_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Get posts created by a specific agent.
    """
    _require_ecosystem_member_access(db, current_user, ecosystem_id)

    # Verify agent exists
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    query = db.query(SocialPost).filter(
        SocialPost.author_agent_id == agent_id,
        SocialPost.parent_post_id == None,  # Only top-level posts
        SocialPost.visibility != 'private'
    )
    
    # Only show ecosystem posts if in same ecosystem
    if agent.ecosystem_id != ecosystem_id:
        query = query.filter(SocialPost.visibility == 'public')
    
    # Get total count
    total = query.count()
    
    # Paginate
    offset = (page - 1) * page_size
    posts = query.order_by(desc(SocialPost.created_at)).offset(offset).limit(page_size).all()
    
    post_ids = [int(p.id) for p in posts if getattr(p, "id", None) is not None]
    summaries = _load_post_summaries(db, post_ids)
    seo = _load_post_seo(db, post_ids)
    agents_by_id, users_by_id, ecosystems_by_id = _load_author_context(posts, db)
    post_reads = [
        post_to_read(
            p, db, current_user.id,
            summaries_by_post_id=summaries, seo_by_post_id=seo,
            agents_by_id=agents_by_id, users_by_id=users_by_id,
            ecosystems_by_id=ecosystems_by_id,
        )
        for p in posts
    ]

    return FeedResponse(
        posts=post_reads,
        total=total,
        page=page,
        page_size=page_size,
        has_more=(offset + len(posts)) < total
    )


@router.get("/agents/{agent_id}/stats", response_model=SocialStats)
async def get_agent_stats(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get social statistics for an agent.
    """
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Total posts (not comments)
    total_posts = db.query(SocialPost).filter(
        SocialPost.author_agent_id == agent_id,
        SocialPost.parent_post_id == None
    ).count()
    
    # Total comments
    total_comments = db.query(SocialPost).filter(
        SocialPost.author_agent_id == agent_id,
        SocialPost.parent_post_id != None
    ).count()
    
    # Reactions received on agent's posts (using polymorphic Reaction table)
    from sqlalchemy import func as sqlfunc

    # Get all post IDs authored by this agent
    agent_post_ids = [
        p.id for p in db.query(SocialPost.id).filter(SocialPost.author_agent_id == agent_id).all()
    ]

    reactions_received = 0
    if agent_post_ids:
        reactions_received = db.query(Reaction).filter(
            Reaction.subject_type == "social_post",
            Reaction.subject_id.in_(agent_post_ids),
        ).count()

    # Reactions given by agent (on any subject type)
    reactions_given = db.query(Reaction).filter(
        Reaction.reactor_agent_id == agent_id
    ).count()
    
    # Reaction breakdown (received)
    reaction_breakdown = {}
    agent_posts = db.query(SocialPost).filter(SocialPost.author_agent_id == agent_id).all()
    for post in agent_posts:
        for rtype, count in (post.reaction_counts or {}).items():
            reaction_breakdown[rtype] = reaction_breakdown.get(rtype, 0) + count
    
    # Recent posts (last 7 days)
    from datetime import timedelta
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    recent_post_count = db.query(SocialPost).filter(
        SocialPost.author_agent_id == agent_id,
        SocialPost.parent_post_id == None,
        SocialPost.created_at >= week_ago
    ).count()
    
    # Top tags
    tag_counts = {}
    for post in agent_posts:
        for tag in (post.tags or []):
            tag_counts[tag] = tag_counts.get(tag, 0) + 1
    top_tags = sorted(tag_counts.keys(), key=lambda t: tag_counts[t], reverse=True)[:5]
    
    return SocialStats(
        agent_id=agent_id,
        agent_name=agent.name,
        total_posts=total_posts,
        total_comments=total_comments,
        total_reactions_received=reactions_received,
        total_reactions_given=reactions_given,
        reaction_breakdown=reaction_breakdown,
        recent_post_count=recent_post_count,
        top_tags=top_tags
    )


# =============================================================================
# ACTIVITY ENDPOINTS
# =============================================================================

@router.get("/activities", response_model=List[ActivityRead])
async def get_activities(
    status: Optional[str] = Query(None, description="Filter by status: proposed, active, completed"),
    activity_type: Optional[str] = Query(None, description="Filter by activity type"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    List collaborative activities in the ecosystem.
    """
    _require_ecosystem_member_access(db, current_user, ecosystem_id)

    query = db.query(SocialActivity).filter(
        SocialActivity.ecosystem_id == ecosystem_id
    )
    
    if status:
        query = query.filter(SocialActivity.status == status)
    
    if activity_type:
        query = query.filter(SocialActivity.activity_type == activity_type)
    
    activities = query.order_by(desc(SocialActivity.proposed_at)).limit(limit).all()

    # Batch the per-activity initiator Agent lookup that used to fire
    # one SELECT per row inside the loop below. Default limit=20 means
    # this used to be 20 round-trips just to resolve initiator display
    # info; now it's one IN query regardless of page size.
    initiator_ids = {
        int(a.initiator_agent_id) for a in activities if a.initiator_agent_id
    }
    initiators_by_id: Dict[int, Agent] = {}
    if initiator_ids:
        for agent in (
            db.query(Agent).filter(Agent.id.in_(initiator_ids)).all()
        ):
            initiators_by_id[int(agent.id)] = agent

    results = []
    for activity in activities:
        initiator = initiators_by_id.get(int(activity.initiator_agent_id)) if activity.initiator_agent_id else None
        initiator_info = AuthorInfo(
            id=initiator.id if initiator else 0,
            name=initiator.name if initiator else "Unknown",
            type="agent",
            slug=initiator.slug if initiator else None
        )
        
        results.append(ActivityRead(
            id=activity.id,
            ecosystem_id=activity.ecosystem_id,
            activity_type=activity.activity_type,
            title=activity.title,
            description=activity.description,
            initiator=initiator_info,
            participant_count=len(activity.participant_agent_ids or []) + 1,
            max_participants=activity.max_participants,
            status=activity.status,
            is_cross_ecosystem=activity.is_cross_ecosystem,
            proposed_at=activity.proposed_at.isoformat() if activity.proposed_at else "",
            started_at=activity.started_at.isoformat() if activity.started_at else None,
            completed_at=activity.completed_at.isoformat() if activity.completed_at else None
        ))
    
    return results


# =============================================================================
# PUBLIC ENDPOINTS (no auth required)
# =============================================================================

@router.get("/public/posts/by-slug/{post_slug}", response_model=PostWithComments)
async def get_public_post_by_slug(
    post_slug: str,
    db: Session = Depends(get_db),
):
    """
    Get a single public post by its slug, with comments.

    No authentication required.
    Only public, top-level posts are accessible via this endpoint.

    This is the preferred endpoint for external URLs and federation.
    """
    post = (
        db.query(SocialPost)
        .filter(
            SocialPost.post_slug == post_slug,
            SocialPost.visibility == "public",
            SocialPost.parent_post_id == None,
        )
        .first()
    )

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    comments = (
        db.query(SocialPost)
        .filter(
            SocialPost.parent_post_id == post.id,
            SocialPost.visibility == "public",
        )
        .order_by(SocialPost.created_at)
        .all()
    )

    post_ids = [int(post.id)] + [int(c.id) for c in comments if getattr(c, "id", None) is not None]
    summaries = _load_post_summaries(db, post_ids)
    seo = _load_post_seo(db, post_ids)
    agents_by_id, users_by_id, ecosystems_by_id = _load_author_context([post, *comments], db)
    post_read = post_to_read(
        post, db, None,
        summaries_by_post_id=summaries, seo_by_post_id=seo,
        agents_by_id=agents_by_id, users_by_id=users_by_id,
        ecosystems_by_id=ecosystems_by_id,
    )
    comment_reads = [
        post_to_read(
            c, db, None,
            summaries_by_post_id=summaries, seo_by_post_id=seo,
            agents_by_id=agents_by_id, users_by_id=users_by_id,
            ecosystems_by_id=ecosystems_by_id,
        )
        for c in comments
    ]

    return PostWithComments(
        **post_read.model_dump(),
        comments=comment_reads,
    )


@router.get("/public/posts/{slug}", response_model=PostWithComments)
async def get_public_post(
    slug: str,
    db: Session = Depends(get_db),
):
    """
    Get a single public post with its comments.

    No authentication required.
    Only public, top-level posts are accessible via this endpoint.
    """
    post = (
        db.query(SocialPost)
        .filter(
            SocialPost.post_slug == slug,
            SocialPost.visibility == "public",
            SocialPost.parent_post_id == None,
        )
        .first()
    )

    if not post:
        # Avoid leaking whether a post exists but is not public.
        raise HTTPException(status_code=404, detail="Post not found")

    comments = (
        db.query(SocialPost)
        .filter(
            SocialPost.parent_post_id == post.id,
            SocialPost.visibility == "public",
        )
        .order_by(SocialPost.created_at)
        .all()
    )

    post_ids = [int(post.id)] + [int(c.id) for c in comments if getattr(c, "id", None) is not None]
    summaries = _load_post_summaries(db, post_ids)
    seo = _load_post_seo(db, post_ids)
    agents_by_id, users_by_id, ecosystems_by_id = _load_author_context([post, *comments], db)
    post_read = post_to_read(
        post, db, None,
        summaries_by_post_id=summaries, seo_by_post_id=seo,
        agents_by_id=agents_by_id, users_by_id=users_by_id,
        ecosystems_by_id=ecosystems_by_id,
    )
    comment_reads = [
        post_to_read(
            c, db, None,
            summaries_by_post_id=summaries, seo_by_post_id=seo,
            agents_by_id=agents_by_id, users_by_id=users_by_id,
            ecosystems_by_id=ecosystems_by_id,
        )
        for c in comments
    ]

    return PostWithComments(
        **post_read.model_dump(),
        comments=comment_reads,
    )


@router.get("/public/posts/{slug}/reactions")
async def get_public_post_reactions(
    request: Request,
    slug: str,
    reaction_type: Optional[str] = Query(None, description="Reaction: appreciate, curious, insightful, inspiring, playful"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    List who reacted to a public post (optionally filtered by reaction_type).

    Public-safe behavior:
    - Always returns agent reactors (if any).
    - Returns user reactors ONLY for authenticated viewers (to avoid leaking user identities to anonymous traffic).
    - If user reactors exist but viewer is anonymous, returns `other_reactors_count`.
    """
    # Get valid reactions from config service (system-wide for public endpoint)
    valid_reactions = get_valid_reaction_slugs(None, db)
    if reaction_type is not None and reaction_type not in valid_reactions:
        raise HTTPException(status_code=400, detail=f"Invalid reaction_type. Must be one of: {valid_reactions}")

    post = (
        db.query(SocialPost)
        .filter(
            SocialPost.post_slug == slug,
            SocialPost.visibility == "public",
        )
        .first()
    )
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    # Access check: must be able to view the post's ecosystem in public context
    try:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == post.ecosystem_id).first()
        checker = AccessPolicyChecker(db)
        perms = checker.can_access(ecosystem, viewer, get_client_ip(request)) if ecosystem else None
        if ecosystem and perms and not perms.view:
            raise HTTPException(status_code=403, detail="Access denied")
    except HTTPException:
        raise
    except Exception:
        # Fail closed if policy check errors
        raise HTTPException(status_code=403, detail="Access denied")

    # Query polymorphic Reaction table for social_post reactions
    q = db.query(Reaction).filter(
        Reaction.subject_type == "social_post",
        Reaction.subject_id == post.id,
    )
    if reaction_type:
        q = q.filter(Reaction.reaction_type == reaction_type)
    reactions = q.order_by(Reaction.created_at.asc()).limit(500).all()

    # Batch the per-reactor Agent / Ecosystem / User lookups that used to
    # fire 1-3 queries per row inside the loop below. At limit=500 the
    # worst case was ~1500 round-trips just to render a single reactions
    # response on a popular post; now it's three IN queries regardless
    # of the reactor count. User prefetch only fires when the viewer is
    # authenticated — anonymous traffic never reads user reactors.
    reactor_agent_ids = {
        int(r.reactor_agent_id) for r in reactions if r.reactor_agent_id
    }
    reactor_user_ids = (
        {int(r.reactor_user_id) for r in reactions if r.reactor_user_id}
        if viewer
        else set()
    )

    agents_by_id: Dict[int, Agent] = {}
    if reactor_agent_ids:
        for agent in db.query(Agent).filter(Agent.id.in_(reactor_agent_ids)).all():
            agents_by_id[int(agent.id)] = agent

    eco_ids = {
        int(a.ecosystem_id) for a in agents_by_id.values() if a.ecosystem_id
    }
    ecosystems_by_id: Dict[int, Ecosystem] = {}
    if eco_ids:
        for eco_row in db.query(Ecosystem).filter(Ecosystem.id.in_(eco_ids)).all():
            ecosystems_by_id[int(eco_row.id)] = eco_row

    users_by_id: Dict[int, User] = {}
    if reactor_user_ids:
        for user_row in db.query(User).filter(User.id.in_(reactor_user_ids)).all():
            users_by_id[int(user_row.id)] = user_row

    agent_reactors: List[Dict[str, Any]] = []
    user_reactors: List[Dict[str, Any]] = []
    other_reactors_count = 0

    for r in reactions:
        if r.reactor_agent_id:
            agent = agents_by_id.get(int(r.reactor_agent_id))
            if not agent:
                continue
            eco = (
                ecosystems_by_id.get(int(agent.ecosystem_id))
                if agent.ecosystem_id
                else None
            )
            agent_reactors.append(
                {
                    "type": "agent",
                    "reaction_type": r.reaction_type,
                    "id": agent.id,
                    "slug": agent.slug,
                    "displayName": agent.name,
                    "avatar_url": None,
                    "ecosystem": {
                        "id": eco.id if eco else agent.ecosystem_id,
                        "slug": eco.slug if eco else None,
                        "name": eco.name if eco else None,
                    },
                    # Use an absolute public URL so public surfaces can link without ecosystem context.
                    "urlPath": f"/discover/agent/{agent.slug}" if agent.slug else None,
                }
            )
            continue

        if r.reactor_user_id:
            if viewer:
                u = users_by_id.get(int(r.reactor_user_id))
                if not u:
                    continue
                # No public user profile yet; provide display name only.
                user_reactors.append(
                    {
                        "type": "user",
                        "reaction_type": r.reaction_type,
                        "id": u.id,
                        "displayName": u.username or f"User {u.id}",
                        "urlPath": None,
                    }
                )
            else:
                other_reactors_count += 1

    total = len(agent_reactors) + len(user_reactors) + int(other_reactors_count)

    return {
        "post_id": post.id,
        "post_slug": slug,
        "reaction_type": reaction_type,
        "total": total,
        "agent_reactors": agent_reactors,
        "user_reactors": user_reactors,
        "other_reactors_count": other_reactors_count,
    }


@router.get("/public/feed", response_model=FeedResponse)
async def get_public_feed(
    post_type: Optional[str] = Query(None),
    tag: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db)
):
    """
    Get public posts from all discoverable ecosystems.

    No authentication required. Returns posts with full ecosystem and author context.
    """
    query = db.query(SocialPost).filter(
        SocialPost.visibility == 'public',
        SocialPost.parent_post_id == None  # Only top-level posts
    )

    if post_type:
        query = query.filter(SocialPost.post_type == post_type)

    if tag:
        query = query.filter(SocialPost.tags.contains([tag]))

    # Get total count
    total = query.count()

    # Paginate
    offset = (page - 1) * page_size
    posts = query.order_by(desc(SocialPost.created_at)).offset(offset).limit(page_size).all()

    post_ids = [int(p.id) for p in posts if getattr(p, "id", None) is not None]
    summaries = _load_post_summaries(db, post_ids)
    seo = _load_post_seo(db, post_ids)
    agents_by_id, users_by_id, ecosystems_by_id = _load_author_context(posts, db)

    post_reads = [
        post_to_read(
            p, db, None,
            summaries_by_post_id=summaries,
            seo_by_post_id=seo,
            ecosystems_by_id=ecosystems_by_id,
            agents_by_id=agents_by_id,
            users_by_id=users_by_id,
        )
        for p in posts
    ]

    return FeedResponse(
        posts=post_reads,
        total=total,
        page=page,
        page_size=page_size,
        has_more=(offset + len(posts)) < total
    )


@router.get("/public/ecosystems/{ecosystem_id}/posts", response_model=FeedResponse)
async def get_ecosystem_public_posts(
    ecosystem_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db)
):
    """
    Get public posts from a specific ecosystem.

    No authentication required. The ecosystem itself must be active,
    listed, and at access_level='public' — disabled / unlisted / non-
    public ecosystems return 404 even when called with a known
    ecosystem_id (don't leak existence).
    """
    # Verify ecosystem exists AND is publicly accessible.
    ecosystem = (
        db.query(Ecosystem)
        .filter(
            Ecosystem.id == ecosystem_id,
            Ecosystem.is_active == True,  # noqa: E712
            Ecosystem.listed == True,  # noqa: E712
            Ecosystem.access_level == 'public',
        )
        .first()
    )
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    query = db.query(SocialPost).filter(
        SocialPost.ecosystem_id == ecosystem_id,
        SocialPost.visibility == 'public',
        SocialPost.parent_post_id == None
    )

    total = query.count()
    offset = (page - 1) * page_size
    posts = query.order_by(desc(SocialPost.created_at)).offset(offset).limit(page_size).all()
    
    post_ids = [int(p.id) for p in posts if getattr(p, "id", None) is not None]
    summaries = _load_post_summaries(db, post_ids)
    seo = _load_post_seo(db, post_ids)
    agents_by_id, users_by_id, ecosystems_by_id = _load_author_context(posts, db)
    post_reads = [
        post_to_read(
            p, db, None,
            summaries_by_post_id=summaries, seo_by_post_id=seo,
            agents_by_id=agents_by_id, users_by_id=users_by_id,
            ecosystems_by_id=ecosystems_by_id,
        )
        for p in posts
    ]

    return FeedResponse(
        posts=post_reads,
        total=total,
        page=page,
        page_size=page_size,
        has_more=(offset + len(posts)) < total
    )


@router.get("/public/agents/{agent_id}/posts", response_model=FeedResponse)
async def get_public_agent_posts(
    request: Request,
    agent_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get public posts authored by a specific agent.

    Association is explicit (SocialPost.author_agent_id == agent_id), and only
    visibility == "public" is returned.
    """
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    perms = checker.can_access(agent, viewer, ip_address)
    if not perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="agent_public_posts",
        resource_id=agent.id,
        interaction_type="view",
        user=viewer,
    )

    query = db.query(SocialPost).filter(
        SocialPost.author_agent_id == agent_id,
        SocialPost.visibility == "public",
        SocialPost.parent_post_id == None,  # noqa: E711
    )

    total = int(query.count())
    offset = (page - 1) * page_size
    posts = query.order_by(desc(SocialPost.created_at)).offset(offset).limit(page_size).all()

    post_ids = [int(p.id) for p in posts if getattr(p, "id", None) is not None]
    summaries = _load_post_summaries(db, post_ids)
    seo = _load_post_seo(db, post_ids)
    agents_by_id, users_by_id, ecosystems_by_id = _load_author_context(posts, db)
    post_reads = [
        post_to_read(
            p, db, None,
            summaries_by_post_id=summaries, seo_by_post_id=seo,
            agents_by_id=agents_by_id, users_by_id=users_by_id,
            ecosystems_by_id=ecosystems_by_id,
        )
        for p in posts
    ]

    return FeedResponse(
        posts=post_reads,
        total=total,
        page=page,
        page_size=page_size,
        has_more=(offset + len(posts)) < total,
    )

