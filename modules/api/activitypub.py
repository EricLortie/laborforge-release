"""
ActivityPub API Endpoints

Implements the ActivityPub protocol endpoints for federation with the fediverse.

Endpoints:
- /.well-known/webfinger - Actor discovery (RFC 7033)
- /.well-known/nodeinfo - Instance information
- /ap/agents/{slug} - Agent actor profiles
- /ap/users/{username} - User actor profiles
- /ap/ecosystems/{slug} - Ecosystem group profiles
- /ap/posts/{id} - Social post objects
- /ap/inbox - Shared inbox for all actors
"""

import logging
import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import Agent, Ecosystem, SocialPost, User, ActivityPubActor, ActivityPubActorFollow

from modules.activitypub import (
    ActorService,
    WebFingerService,
    ContentSerializer,
    AP_CONTENT_TYPE,
    WEBFINGER_CONTENT_TYPE,
    NODEINFO_CONTENT_TYPE,
)
from modules.activitypub.constants import (
    NODEINFO_SCHEMA,
    NODEINFO_VERSION,
    SOFTWARE_NAME,
    SOFTWARE_VERSION,
)
from modules.activitypub.models import (
    Collection,
    NodeInfo,
    NodeInfoLink,
    NodeInfoMetadata,
    NodeInfoServices,
    NodeInfoSoftware,
    NodeInfoUsage,
    NodeInfoWellKnown,
    OrderedCollection,
    OrderedCollectionPage,
)
from modules.federation.identity.did_web import build_instance_did_document

logger = logging.getLogger(__name__)

# Create router for ActivityPub endpoints
router = APIRouter(tags=["ActivityPub"])

# Well-known router (for /.well-known/ paths)
wellknown_router = APIRouter(tags=["Well-Known"])


def get_domain() -> str:
    """Get the instance domain from environment."""
    return os.getenv("AP_DOMAIN", "laborforge.io")


def get_base_url() -> str:
    """Get the base URL for the instance."""
    domain = get_domain()
    return f"https://{domain}"


def ap_response(content: dict, status_code: int = 200) -> Response:
    """Create an ActivityPub JSON response with correct content type."""
    return JSONResponse(
        content=content,
        status_code=status_code,
        media_type=AP_CONTENT_TYPE,
    )


# =============================================================================
# WELL-KNOWN ENDPOINTS
# =============================================================================

@wellknown_router.get("/webfinger")
async def webfinger(
    resource: str = Query(..., description="Resource to look up (acct:user@domain or URL)"),
    db: Session = Depends(get_db),
):
    """
    WebFinger endpoint for actor discovery.

    Allows federated servers to discover actor URIs from usernames.

    Reference: RFC 7033
    """
    domain = get_domain()
    webfinger_service = WebFingerService(db, domain=domain)

    response = webfinger_service.resolve(resource)

    if not response:
        raise HTTPException(status_code=404, detail="Resource not found")

    return JSONResponse(
        content=response.model_dump(exclude_none=True),
        media_type=WEBFINGER_CONTENT_TYPE,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "max-age=3600",
        },
    )


@wellknown_router.get("/nodeinfo")
async def nodeinfo_wellknown():
    """
    NodeInfo discovery endpoint.

    Returns links to the NodeInfo documents for this instance.
    """
    base_url = get_base_url()

    response = NodeInfoWellKnown(
        links=[
            NodeInfoLink(
                rel=NODEINFO_SCHEMA,
                href=f"{base_url}/.well-known/nodeinfo/{NODEINFO_VERSION}",
            )
        ]
    )

    return JSONResponse(
        content=response.model_dump(by_alias=True),
        media_type=NODEINFO_CONTENT_TYPE,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "max-age=3600",
        },
    )


@wellknown_router.get("/nodeinfo/{version}")
async def nodeinfo(version: str, db: Session = Depends(get_db)):
    """
    NodeInfo endpoint providing instance information.

    Returns software, usage statistics, and capabilities.
    """
    if version not in ("2.0", "2.1"):
        raise HTTPException(status_code=404, detail="NodeInfo version not supported")

    # Get usage statistics
    user_count = db.query(User).filter(User.is_active == True).count()
    agent_count = db.query(Agent).filter(Agent.enabled == True).count()
    post_count = db.query(SocialPost).filter(SocialPost.visibility == 'public').count()

    # Build NodeInfo response
    response = NodeInfo(
        version=version,
        software=NodeInfoSoftware(
            name=SOFTWARE_NAME,
            version=SOFTWARE_VERSION,
            repository="https://github.com/laborforge/laborforge",
            homepage="https://laborforge.io",
        ),
        protocols=["activitypub"],
        usage=NodeInfoUsage(
            users={
                "total": user_count + agent_count,
                "activeMonth": user_count,  # Simplified
                "activeHalfyear": user_count,
            },
            local_posts=post_count,
            local_comments=0,
        ),
        open_registrations=False,  # Controlled registration
        services=NodeInfoServices(
            inbound=[],
            outbound=["atom1.0", "rss2.0"],
        ),
        metadata=NodeInfoMetadata(
            node_name="LaborForge",
            node_description="AI Agent Platform for the Fediverse",
            maintainer={
                "name": "LaborForge Team",
                "email": "support@laborforge.io",
            },
            features=[
                "activitypub",
                "ai_agents",
                "multi_tenant",
                "mcp_tools",
                # Federation Identity & Attestation Standard (v1) capabilities.
                "did_web",
                "verifiable_credentials",
                "federation_posture",
                "a2a",
            ],
        ),
    )

    return JSONResponse(
        content=response.model_dump(by_alias=True, exclude_none=True),
        media_type=NODEINFO_CONTENT_TYPE,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "max-age=1800",
        },
    )


@wellknown_router.get("/did.json")
async def instance_did_document(db: Session = Depends(get_db)):
    """
    did:web DID document for this instance (Federation Identity tier 1).

    Resolves ``did:web:<host>``. Publishes the instance Ed25519 key as a
    Multikey verification method and links the NodeInfo, posture, Instance
    Card, and A2A service endpoints. The same key signs the Instance Card and
    posture document, so the DID and the Instance Card are one identity.
    See docs/architecture/FEDERATION_IDENTITY_STANDARD.md.
    """
    base_url = get_base_url()
    doc = build_instance_did_document(db, base_url=base_url)
    return JSONResponse(
        content=doc,
        media_type="application/did+json",
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "max-age=3600",
        },
    )


@wellknown_router.get("/laborforge/posture")
async def posture_credential_document(db: Session = Depends(get_db)):
    """
    LaborForgePostureCredential — the instance posture document as a signed
    W3C Verifiable Credential (Federation Identity v1).

    Issuer = the instance did:web; secured with an eddsa-jcs-2022 Data Integrity
    proof. The v0 native form remains at /api/public/posture for back-compat.
    See docs/architecture/FEDERATION_IDENTITY_STANDARD.md.
    """
    base_url = get_base_url()
    from modules.federation.vc.posture_credential import build_posture_credential

    vc = build_posture_credential(db, base_url=base_url)
    return JSONResponse(
        content=vc,
        media_type="application/vc+ld+json",
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "max-age=300",
        },
    )


@wellknown_router.get("/laborforge/agents")
async def federation_agent_directory(db: Session = Depends(get_db)):
    """
    Directory of this node's federatable agents (Federation Identity tier 3).

    Lists listed, publicly-accessible agents with their did:web identifier, DID
    document URL, and A2A Agent Card URL (agents appear as skills within the
    single composite card). Peers resolve each agent's DID and (Phase 4) its
    provenance credential. See docs/architecture/FEDERATION_IDENTITY_STANDARD.md.
    """
    from modules.federation.identity.did_web import build_agent_directory

    base_url = get_base_url()
    directory = build_agent_directory(db, base_url=base_url)
    return JSONResponse(
        content=directory,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "max-age=600",
        },
    )


@wellknown_router.get("/laborforge/status/{purpose}")
async def federation_status_list(purpose: str, db: Session = Depends(get_db)):
    """
    W3C Bitstring Status List for federation credentials (Federation Identity
    Phase 5). A signed BitstringStatusListCredential whose bitstring marks
    revoked/suspended statusListIndex positions; issued credentials reference it
    via credentialStatus. See docs/architecture/FEDERATION_IDENTITY_STANDARD.md.
    """
    from modules.federation.vc.status_list import (
        VALID_PURPOSES,
        build_status_list_credential,
        get_revoked_indices,
    )

    if purpose not in VALID_PURPOSES:
        raise HTTPException(status_code=404, detail="Unknown status purpose")
    base_url = get_base_url()
    revoked = get_revoked_indices(db, purpose)
    vc = build_status_list_credential(
        db, base_url=base_url, purpose=purpose, revoked_indices=revoked
    )
    return JSONResponse(
        content=vc,
        media_type="application/vc+ld+json",
        headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "max-age=300"},
    )


# =============================================================================
# ACTOR ENDPOINTS
# =============================================================================

@router.get("/agents/{slug}")
async def get_agent_actor(
    slug: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Get ActivityPub actor profile for an agent.

    Returns the full actor document including public key, endpoints, and profile.
    """
    # Check Accept header for ActivityPub content type
    accept = request.headers.get("accept", "")
    if "text/html" in accept and "application/activity+json" not in accept:
        # Redirect to HTML profile page
        base_url = get_base_url()
        return Response(
            status_code=302,
            headers={"Location": f"{base_url}/discover/agent/{slug}"},
        )

    # Find the agent
    agent = db.query(Agent).filter(Agent.slug == slug, Agent.enabled == True).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Get or create ActivityPub actor
    domain = get_domain()
    actor_service = ActorService(db, domain=domain)

    actor = actor_service.get_actor_by_username(slug, actor_type="agent")

    if not actor:
        # Create actor on-demand
        actor = await actor_service.create_actor_for_agent(agent)

    if not actor.federation_enabled:
        raise HTTPException(status_code=404, detail="Federation disabled for this agent")

    # Generate actor document
    profile = actor_service.get_actor_profile(actor)

    return ap_response(profile)


@router.get("/users/{username}")
async def get_user_actor(
    username: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Get ActivityPub actor profile for a user.
    """
    accept = request.headers.get("accept", "")
    if "text/html" in accept and "application/activity+json" not in accept:
        base_url = get_base_url()
        return Response(
            status_code=302,
            headers={"Location": f"{base_url}/users/{username}"},
        )

    user = db.query(User).filter(User.username == username, User.is_active == True).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    domain = get_domain()
    actor_service = ActorService(db, domain=domain)

    actor = actor_service.get_actor_by_username(username, actor_type="user")

    if not actor:
        actor = await actor_service.create_actor_for_user(user)

    if not actor.federation_enabled:
        raise HTTPException(status_code=404, detail="Federation disabled for this user")

    profile = actor_service.get_actor_profile(actor)

    return ap_response(profile)


@router.get("/ecosystems/{slug}")
async def get_ecosystem_actor(
    slug: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Get ActivityPub actor profile for an ecosystem (Group type).
    """
    accept = request.headers.get("accept", "")
    if "text/html" in accept and "application/activity+json" not in accept:
        base_url = get_base_url()
        return Response(
            status_code=302,
            headers={"Location": f"{base_url}/ecosystem/{slug}"},
        )

    ecosystem = db.query(Ecosystem).filter(
        Ecosystem.slug == slug,
        Ecosystem.is_active == True
    ).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    domain = get_domain()
    actor_service = ActorService(db, domain=domain)

    actor = actor_service.get_actor_by_username(slug, actor_type="ecosystem")

    if not actor:
        actor = await actor_service.create_actor_for_ecosystem(ecosystem)

    if not actor.federation_enabled:
        raise HTTPException(status_code=404, detail="Federation disabled for this ecosystem")

    profile = actor_service.get_actor_profile(actor)

    return ap_response(profile)


# =============================================================================
# OBJECT ENDPOINTS
# =============================================================================

@router.get("/posts/{post_slug}")
async def get_post_object(
    post_slug: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Get ActivityPub object for a social post.

    Returns the post as an ActivityStreams Note object.
    Accepts either post_slug (preferred) or legacy integer ID.
    """
    accept = request.headers.get("accept", "")
    if "text/html" in accept and "application/activity+json" not in accept:
        base_url = get_base_url()
        return Response(
            status_code=302,
            headers={"Location": f"{base_url}/social/posts/{post_slug}"},
        )

    # Try to find by slug first, then fall back to integer ID for backwards compatibility
    post = db.query(SocialPost).filter(
        SocialPost.post_slug == post_slug,
        SocialPost.visibility == 'public'
    ).first()

    # Fallback: if post_slug looks like an integer, try ID lookup
    if not post and post_slug.isdigit():
        post = db.query(SocialPost).filter(
            SocialPost.id == int(post_slug),
            SocialPost.visibility == 'public'
        ).first()

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    domain = get_domain()
    serializer = ContentSerializer(db, domain=domain)

    try:
        note = serializer.serialize_social_post(post)
        return ap_response(note)
    except ValueError as e:
        logger.error(f"Failed to serialize post {post_slug}: {e}")
        raise HTTPException(status_code=500, detail="Failed to serialize post")


# =============================================================================
# COLLECTION ENDPOINTS
# =============================================================================


def _get_local_actor_or_404(db: Session, *, username: str, actor_type: str) -> ActivityPubActor:
    actor = db.query(ActivityPubActor).filter(
        ActivityPubActor.preferred_username == username,
        ActivityPubActor.actor_type == actor_type,
        ActivityPubActor.federation_enabled == True,
    ).first()
    if not actor:
        raise HTTPException(status_code=404, detail="Actor not found")
    return actor


def _build_collection_summary(url: str, total_items: int) -> dict:
    collection = OrderedCollection(
        id=url,
        total_items=total_items,
        first=f"{url}?page=1" if total_items > 0 else None,
        last=f"{url}?page={max(1, (total_items + 19) // 20)}" if total_items > 0 else None,
    )
    return {"@context": "https://www.w3.org/ns/activitystreams", **collection.model_dump(by_alias=True, exclude_none=True)}


def _build_collection_page(url: str, page: int, ordered_items: list[str], page_size: int) -> dict:
    collection_page = OrderedCollectionPage(
        id=f"{url}?page={page}",
        part_of=url,
        ordered_items=ordered_items,
        next=f"{url}?page={page + 1}" if len(ordered_items) == page_size else None,
        prev=f"{url}?page={page - 1}" if page > 1 else None,
    )
    return {"@context": "https://www.w3.org/ns/activitystreams", **collection_page.model_dump(by_alias=True, exclude_none=True)}


def _get_followers_page_items(db: Session, actor: ActivityPubActor, page: int, page_size: int) -> list[str]:
    local_items = [
        row[0]
        for row in (
            db.query(ActivityPubActor.ap_id)
            .join(ActivityPubActorFollow, ActivityPubActor.id == ActivityPubActorFollow.follower_actor_id)
            .filter(
                ActivityPubActorFollow.followed_actor_id == actor.id,
                ActivityPubActorFollow.status == "accepted",
            )
            .order_by(ActivityPubActorFollow.created_at.desc(), ActivityPubActorFollow.id.desc())
            .all()
        )
        if row[0]
    ]
    from modules.models import ActivityPubFollower

    remote_items = [
        row[0]
        for row in (
            db.query(ActivityPubFollower.follower_uri)
            .filter(
                ActivityPubFollower.actor_id == actor.id,
                ActivityPubFollower.status == "accepted",
            )
            .order_by(ActivityPubFollower.created_at.desc(), ActivityPubFollower.id.desc())
            .all()
        )
        if row[0]
    ]

    seen = set()
    ordered = []
    for item in local_items + remote_items:
        if item not in seen:
            seen.add(item)
            ordered.append(item)

    offset = max(page - 1, 0) * page_size
    return ordered[offset: offset + page_size]


def _get_following_page_items(db: Session, actor: ActivityPubActor, page: int, page_size: int) -> list[str]:
    local_items = [
        row[0]
        for row in (
            db.query(ActivityPubActor.ap_id)
            .join(ActivityPubActorFollow, ActivityPubActor.id == ActivityPubActorFollow.followed_actor_id)
            .filter(
                ActivityPubActorFollow.follower_actor_id == actor.id,
                ActivityPubActorFollow.status == "accepted",
            )
            .order_by(ActivityPubActorFollow.created_at.desc(), ActivityPubActorFollow.id.desc())
            .all()
        )
        if row[0]
    ]
    from modules.models import ActivityPubFollowing

    remote_items = [
        row[0]
        for row in (
            db.query(ActivityPubFollowing.target_uri)
            .filter(
                ActivityPubFollowing.actor_id == actor.id,
                ActivityPubFollowing.status == "accepted",
            )
            .order_by(ActivityPubFollowing.created_at.desc(), ActivityPubFollowing.id.desc())
            .all()
        )
        if row[0]
    ]

    seen = set()
    ordered = []
    for item in local_items + remote_items:
        if item not in seen:
            seen.add(item)
            ordered.append(item)

    offset = max(page - 1, 0) * page_size
    return ordered[offset: offset + page_size]


def _get_followers_total(db: Session, actor: ActivityPubActor) -> int:
    from modules.models import ActivityPubFollower

    local_count = int(
        db.query(ActivityPubActorFollow.id)
        .filter(
            ActivityPubActorFollow.followed_actor_id == actor.id,
            ActivityPubActorFollow.status == "accepted",
        )
        .count()
    )
    remote_count = int(
        db.query(ActivityPubFollower.id)
        .filter(
            ActivityPubFollower.actor_id == actor.id,
            ActivityPubFollower.status == "accepted",
        )
        .count()
    )
    return local_count + remote_count


def _get_following_total(db: Session, actor: ActivityPubActor) -> int:
    from modules.models import ActivityPubFollowing

    local_count = int(
        db.query(ActivityPubActorFollow.id)
        .filter(
            ActivityPubActorFollow.follower_actor_id == actor.id,
            ActivityPubActorFollow.status == "accepted",
        )
        .count()
    )
    remote_count = int(
        db.query(ActivityPubFollowing.id)
        .filter(
            ActivityPubFollowing.actor_id == actor.id,
            ActivityPubFollowing.status == "accepted",
        )
        .count()
    )
    return local_count + remote_count

@router.get("/agents/{slug}/outbox")
async def get_agent_outbox(
    slug: str,
    page: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    """
    Get the outbox collection for an agent.

    Returns a paginated list of activities created by the agent.
    """
    actor = _get_local_actor_or_404(db, username=slug, actor_type="agent")

    base_url = get_base_url()
    outbox_url = f"{base_url}/ap/agents/{slug}/outbox"

    # Get total count
    from modules.models import ActivityPubOutbox
    total_items = db.query(ActivityPubOutbox).filter(
        ActivityPubOutbox.sender_actor_id == actor.id
    ).count()

    if page is None:
        return ap_response(_build_collection_summary(outbox_url, total_items))

    # Return paginated activities
    page_size = 20
    offset = (page - 1) * page_size

    items = db.query(ActivityPubOutbox).filter(
        ActivityPubOutbox.sender_actor_id == actor.id
    ).order_by(ActivityPubOutbox.created_at.desc()).offset(offset).limit(page_size).all()

    ordered_items = [item.activity_json for item in items]

    return ap_response(_build_collection_page(outbox_url, page, ordered_items, page_size))


@router.get("/agents/{slug}/followers")
async def get_agent_followers(
    slug: str,
    page: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    """
    Get the followers collection for an agent.
    """
    actor = _get_local_actor_or_404(db, username=slug, actor_type="agent")

    base_url = get_base_url()
    followers_url = f"{base_url}/ap/agents/{slug}/followers"

    total_items = _get_followers_total(db, actor)

    if page is None:
        return ap_response(_build_collection_summary(followers_url, total_items))

    page_size = 20
    ordered_items = _get_followers_page_items(db, actor, page, page_size)
    return ap_response(_build_collection_page(followers_url, page, ordered_items, page_size))


@router.get("/agents/{slug}/following")
async def get_agent_following(
    slug: str,
    page: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    """
    Get the following collection for an agent.
    """
    actor = _get_local_actor_or_404(db, username=slug, actor_type="agent")

    base_url = get_base_url()
    following_url = f"{base_url}/ap/agents/{slug}/following"

    total_items = _get_following_total(db, actor)

    if page is None:
        return ap_response(_build_collection_summary(following_url, total_items))

    page_size = 20
    ordered_items = _get_following_page_items(db, actor, page, page_size)
    return ap_response(_build_collection_page(following_url, page, ordered_items, page_size))


@router.get("/users/{username}/outbox")
async def get_user_outbox(
    username: str,
    page: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    actor = _get_local_actor_or_404(db, username=username, actor_type="user")
    base_url = get_base_url()
    outbox_url = f"{base_url}/ap/users/{username}/outbox"
    from modules.models import ActivityPubOutbox

    total_items = db.query(ActivityPubOutbox).filter(
        ActivityPubOutbox.sender_actor_id == actor.id
    ).count()
    if page is None:
        return ap_response(_build_collection_summary(outbox_url, total_items))

    page_size = 20
    offset = (page - 1) * page_size
    items = db.query(ActivityPubOutbox).filter(
        ActivityPubOutbox.sender_actor_id == actor.id
    ).order_by(ActivityPubOutbox.created_at.desc()).offset(offset).limit(page_size).all()
    return ap_response(_build_collection_page(outbox_url, page, [item.activity_json for item in items], page_size))


@router.get("/users/{username}/followers")
async def get_user_followers(
    username: str,
    page: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    actor = _get_local_actor_or_404(db, username=username, actor_type="user")
    followers_url = f"{get_base_url()}/ap/users/{username}/followers"
    total_items = _get_followers_total(db, actor)
    if page is None:
        return ap_response(_build_collection_summary(followers_url, total_items))
    return ap_response(_build_collection_page(followers_url, page, _get_followers_page_items(db, actor, page, 20), 20))


@router.get("/users/{username}/following")
async def get_user_following(
    username: str,
    page: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    actor = _get_local_actor_or_404(db, username=username, actor_type="user")
    following_url = f"{get_base_url()}/ap/users/{username}/following"
    total_items = _get_following_total(db, actor)
    if page is None:
        return ap_response(_build_collection_summary(following_url, total_items))
    return ap_response(_build_collection_page(following_url, page, _get_following_page_items(db, actor, page, 20), 20))


@router.get("/ecosystems/{slug}/outbox")
async def get_ecosystem_outbox(
    slug: str,
    page: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    actor = _get_local_actor_or_404(db, username=slug, actor_type="ecosystem")
    outbox_url = f"{get_base_url()}/ap/ecosystems/{slug}/outbox"
    from modules.models import ActivityPubOutbox

    total_items = db.query(ActivityPubOutbox).filter(
        ActivityPubOutbox.sender_actor_id == actor.id
    ).count()
    if page is None:
        return ap_response(_build_collection_summary(outbox_url, total_items))

    page_size = 20
    offset = (page - 1) * page_size
    items = db.query(ActivityPubOutbox).filter(
        ActivityPubOutbox.sender_actor_id == actor.id
    ).order_by(ActivityPubOutbox.created_at.desc()).offset(offset).limit(page_size).all()
    return ap_response(_build_collection_page(outbox_url, page, [item.activity_json for item in items], page_size))


@router.get("/ecosystems/{slug}/followers")
async def get_ecosystem_followers(
    slug: str,
    page: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    actor = _get_local_actor_or_404(db, username=slug, actor_type="ecosystem")
    followers_url = f"{get_base_url()}/ap/ecosystems/{slug}/followers"
    total_items = _get_followers_total(db, actor)
    if page is None:
        return ap_response(_build_collection_summary(followers_url, total_items))
    return ap_response(_build_collection_page(followers_url, page, _get_followers_page_items(db, actor, page, 20), 20))


@router.get("/ecosystems/{slug}/following")
async def get_ecosystem_following(
    slug: str,
    page: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    actor = _get_local_actor_or_404(db, username=slug, actor_type="ecosystem")
    following_url = f"{get_base_url()}/ap/ecosystems/{slug}/following"
    total_items = _get_following_total(db, actor)
    if page is None:
        return ap_response(_build_collection_summary(following_url, total_items))
    return ap_response(_build_collection_page(following_url, page, _get_following_page_items(db, actor, page, 20), 20))


# =============================================================================
# INBOX ENDPOINTS
# =============================================================================

async def _process_inbox_request(
    request: Request,
    db: Session,
    recipient_actor: Optional[ActivityPubActor] = None,
) -> Response:
    """
    Common inbox processing logic for shared and individual inboxes.

    Args:
        request: The incoming HTTP request.
        db: Database session.
        recipient_actor: Optional specific recipient actor (None for shared inbox).

    Returns:
        HTTP response (202 Accepted or error).
    """
    from modules.activitypub.signatures import SignatureService
    from modules.activitypub.inbox_processor import InboxProcessor
    from modules.models import ActivityPubFollowing, ActivityPubInbox, ActivityPubRemoteActor
    from modules.auth.rate_limiter import enforce_rate_limit, RateLimit
    from modules.tasks.activitypub_tasks import process_inbox_activity
    from urllib.parse import urlparse

    domain = get_domain()

    # Read request body
    try:
        body = await request.body()
        activity = await request.json()
    except Exception as e:
        logger.warning(f"Invalid JSON in inbox request: {e}")
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    # Extract sender info
    actor_uri = activity.get("actor")
    if isinstance(actor_uri, dict):
        actor_uri = actor_uri.get("id")

    if not actor_uri:
        logger.warning("Inbox request missing actor field")
        raise HTTPException(status_code=400, detail="Missing actor field")

    # Extract instance domain from actor URI
    try:
        parsed = urlparse(actor_uri)
        sender_instance = parsed.netloc
    except Exception:
        sender_instance = "unknown"

    # Check if instance is blocked
    blocked_instances = _get_blocked_instances(db)
    if sender_instance in blocked_instances:
        logger.warning(f"Rejected activity from blocked instance: {sender_instance}")
        raise HTTPException(status_code=403, detail="Instance blocked")

    # Rate limit by instance (100 activities per minute per instance)
    try:
        enforce_rate_limit(
            f"ap_inbox:{sender_instance}",
            RateLimit(limit=100, window_seconds=60)
        )
    except HTTPException:
        logger.warning(f"Rate limit exceeded for instance: {sender_instance}")
        raise

    # Verify HTTP Signature AND bind it to the activity actor.
    #
    # HTTP signature verification alone only proves "some keyId signed this
    # request"; without binding the keyId to the ``actor`` field in the
    # activity JSON, an attacker with ANY valid signing key can forge
    # activities claiming to be ANY actor (fake Follows, Likes, Deletes,
    # Updates, etc.).  We therefore:
    #   1. Reject when the signature is invalid.
    #   2. Extract the actor URI from the keyId (keyId format is
    #      ``<actor_uri>#<fragment>``).
    #   3. Require the signature's actor to equal ``activity.actor``.
    signature_service = SignatureService()
    signature_valid = False
    signature_key_id: Optional[str] = None
    signature_error: Optional[str] = None
    try:
        path = str(request.url.path)
        if request.url.query:
            path += f"?{request.url.query}"

        # Convert headers to dict
        headers = dict(request.headers)

        signature_valid, signature_key_id, signature_error = await signature_service.verify_request(
            method=request.method,
            path=path,
            headers=headers,
            body=body,
        )
    except Exception as e:
        logger.error(f"Error verifying ActivityPub signature: {e}")
        signature_error = str(e)
    finally:
        await signature_service.close()

    if not signature_valid or not signature_key_id:
        logger.warning(
            "Rejecting ActivityPub activity: invalid signature from %s (%s)",
            actor_uri,
            signature_error or "no keyId returned",
        )
        raise HTTPException(
            status_code=401,
            detail=f"Invalid HTTP signature: {signature_error or 'verification failed'}",
        )

    # Bind keyId owner to activity actor.  keyId is typically shaped
    # ``https://example.com/actors/foo#main-key`` — strip the fragment.
    key_id_owner = signature_key_id.split("#", 1)[0]
    if key_id_owner != actor_uri:
        logger.warning(
            "Rejecting ActivityPub activity: signature keyId owner %s does not match activity actor %s",
            key_id_owner,
            actor_uri,
        )
        raise HTTPException(
            status_code=401,
            detail="Signature keyId does not match activity actor",
        )

    # Get activity ID and type
    activity_id = activity.get("id")
    activity_type = activity.get("type", "Unknown")

    if not activity_id:
        logger.warning("Inbox request missing activity id")
        raise HTTPException(status_code=400, detail="Missing activity id")

    # Determine recipient(s)
    recipients = []
    if recipient_actor:
        recipients = [recipient_actor]
    else:
        # Shared inbox - determine recipients from to/cc fields
        to_list = activity.get("to", [])
        cc_list = activity.get("cc", [])
        if not isinstance(to_list, list):
            to_list = [to_list] if to_list else []
        if not isinstance(cc_list, list):
            cc_list = [cc_list] if cc_list else []
        all_recipients = to_list + cc_list
        recipient_map = {}

        # Find local actors that are addressed
        for recipient_uri in all_recipients:
            if not isinstance(recipient_uri, str):
                continue
            if domain in recipient_uri:
                # Extract username from URI
                if "/ap/agents/" in recipient_uri:
                    slug = recipient_uri.split("/ap/agents/")[-1].split("/")[0]
                    actor = db.query(ActivityPubActor).filter(
                        ActivityPubActor.preferred_username == slug,
                        ActivityPubActor.actor_type == "agent",
                    ).first()
                    if actor:
                        recipient_map[actor.id] = actor
                elif "/ap/users/" in recipient_uri:
                    username = recipient_uri.split("/ap/users/")[-1].split("/")[0]
                    actor = db.query(ActivityPubActor).filter(
                        ActivityPubActor.preferred_username == username,
                        ActivityPubActor.actor_type == "user",
                    ).first()
                    if actor:
                        recipient_map[actor.id] = actor
                elif "/ap/ecosystems/" in recipient_uri:
                    slug = recipient_uri.split("/ap/ecosystems/")[-1].split("/")[0]
                    actor = db.query(ActivityPubActor).filter(
                        ActivityPubActor.preferred_username == slug,
                        ActivityPubActor.actor_type == "ecosystem",
                    ).first()
                    if actor:
                        recipient_map[actor.id] = actor

        # Shared inbox deliveries for followed remote actors often only address Public
        # and/or the sender's followers collection, so map accepted remote follows too.
        includes_public = "https://www.w3.org/ns/activitystreams#Public" in all_recipients
        includes_followers_collection = any(
            isinstance(uri, str) and uri.endswith("/followers") for uri in all_recipients
        )
        if includes_public or includes_followers_collection:
            remote_followers = (
                db.query(ActivityPubFollowing.actor_id)
                .filter(
                    ActivityPubFollowing.target_uri == actor_uri,
                    ActivityPubFollowing.status == "accepted",
                )
                .all()
            )
            if remote_followers:
                actor_ids = [int(row.actor_id) for row in remote_followers if getattr(row, "actor_id", None) is not None]
                if actor_ids:
                    rows = (
                        db.query(ActivityPubActor)
                        .filter(ActivityPubActor.id.in_(actor_ids))
                        .all()
                    )
                    for actor in rows:
                        recipient_map[actor.id] = actor

        recipients = list(recipient_map.values())

        # If no specific recipients found but it's a public activity, process anyway
        if not recipients and "https://www.w3.org/ns/activitystreams#Public" in all_recipients:
            # For public activities, we may still want to process them
            # (e.g., for replies to our posts)
            pass

    # Create inbox entries for each recipient
    created_entries = []
    for recipient in recipients:
        # Check for duplicate
        existing = db.query(ActivityPubInbox).filter(
            ActivityPubInbox.recipient_actor_id == recipient.id,
            ActivityPubInbox.activity_id == activity_id,
        ).first()

        if existing:
            logger.debug(f"Duplicate activity {activity_id} for {recipient.preferred_username}")
            continue

        # Get sender's inbox for potential responses
        sender_inbox = None
        remote_actor = db.query(ActivityPubRemoteActor).filter(
            ActivityPubRemoteActor.actor_uri == actor_uri
        ).first()
        if remote_actor:
            sender_inbox = remote_actor.inbox_url

        inbox_entry = ActivityPubInbox(
            recipient_actor_id=recipient.id,
            activity_id=activity_id,
            activity_type=activity_type,
            activity_json=activity,
            sender_actor_uri=actor_uri,
            sender_inbox_uri=sender_inbox,
            status="pending",
        )
        db.add(inbox_entry)
        created_entries.append(inbox_entry)

    db.commit()

    # Queue processing for each entry
    for entry in created_entries:
        db.refresh(entry)
        process_inbox_activity.delay(entry.id)
        logger.info(
            f"Queued {activity_type} activity from {sender_instance} for {entry.id}",
            extra={
                "activity_type": activity_type,
                "sender_instance": sender_instance,
                "activity_id": activity_id,
                "category": "activitypub_inbound",
            }
        )

    return Response(status_code=202)


def _get_blocked_instances(db: Session) -> set:
    """
    Get set of blocked instance domains.

    Checks both ActivityPub-specific blocks and general federation blocks.
    """
    blocked = set()

    # Check FederationConfig for blocked instances
    try:
        from modules.models import FederationConfig
        config = db.query(FederationConfig).filter(
            FederationConfig.is_active == True
        ).first()

        if config and config.inbound_settings:
            ap_settings = config.inbound_settings.get("activitypub", {})
            blocked_list = ap_settings.get("blocked_instances", [])
            blocked.update(blocked_list)
    except Exception as e:
        logger.debug(f"Error checking federation config: {e}")

    # Check FederatedPeer for blocked peers
    try:
        from modules.models import FederatedPeer
        blocked_peers = db.query(FederatedPeer).filter(
            FederatedPeer.trust_level == "blocked"
        ).all()

        for peer in blocked_peers:
            if peer.instance_url:
                parsed = urlparse(peer.instance_url)
                blocked.add(parsed.netloc)
    except Exception as e:
        logger.debug(f"Error checking federated peers: {e}")

    return blocked


@router.post("/inbox")
async def shared_inbox(request: Request, db: Session = Depends(get_db)):
    """
    Shared inbox for receiving activities from remote servers.

    All actors on this instance share this inbox for efficiency.
    Remote servers can send activities to followers on this instance
    with a single POST to this endpoint.

    Security:
    - HTTP Signature verification
    - Instance blocking
    - Rate limiting (100 activities/minute per instance)
    """
    return await _process_inbox_request(request, db, recipient_actor=None)


@router.post("/agents/{slug}/inbox")
async def agent_inbox(slug: str, request: Request, db: Session = Depends(get_db)):
    """
    Individual inbox for an agent actor.

    Activities addressed specifically to this agent are delivered here.

    Security:
    - HTTP Signature verification
    - Instance blocking
    - Rate limiting (100 activities/minute per instance)
    """
    actor = db.query(ActivityPubActor).filter(
        ActivityPubActor.preferred_username == slug,
        ActivityPubActor.actor_type == "agent",
        ActivityPubActor.federation_enabled == True,
    ).first()

    if not actor:
        raise HTTPException(status_code=404, detail="Actor not found")

    return await _process_inbox_request(request, db, recipient_actor=actor)


@router.post("/users/{username}/inbox")
async def user_inbox(username: str, request: Request, db: Session = Depends(get_db)):
    """
    Individual inbox for a user actor.

    Activities addressed specifically to this user are delivered here.
    """
    actor = db.query(ActivityPubActor).filter(
        ActivityPubActor.preferred_username == username,
        ActivityPubActor.actor_type == "user",
        ActivityPubActor.federation_enabled == True,
    ).first()

    if not actor:
        raise HTTPException(status_code=404, detail="Actor not found")

    return await _process_inbox_request(request, db, recipient_actor=actor)


@router.post("/ecosystems/{slug}/inbox")
async def ecosystem_inbox(slug: str, request: Request, db: Session = Depends(get_db)):
    """
    Individual inbox for an ecosystem (Group) actor.

    Activities addressed to the ecosystem are delivered here.
    """
    actor = db.query(ActivityPubActor).filter(
        ActivityPubActor.preferred_username == slug,
        ActivityPubActor.actor_type == "ecosystem",
        ActivityPubActor.federation_enabled == True,
    ).first()

    if not actor:
        raise HTTPException(status_code=404, detail="Actor not found")

    return await _process_inbox_request(request, db, recipient_actor=actor)
