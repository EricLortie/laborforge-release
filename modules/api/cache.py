"""
Cache Management API Endpoints

Provides endpoints for:
- Viewing cache configuration per ecosystem
- Triggering cache invalidation
- Webhook endpoint for external invalidation triggers
"""

import logging
import os
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Header, BackgroundTasks
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.dependencies import get_current_ecosystem_id
from modules.api.auth import get_current_user
from modules.models import User, UserEcosystemMembership
from modules.constants import UserEcosystemRole, ADMIN_ECOSYSTEM_ID
from modules.services.content_cache_service import ContentCacheService, ContentType

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/cache", tags=["cache"])


# =============================================================================
# Request/Response Models
# =============================================================================

class CacheInvalidationRequest(BaseModel):
    """Request to invalidate cache for specific content."""
    entity_type: Optional[str] = None  # ecosystem, agent, content, social_post
    entity_id: Optional[int] = None
    surrogate_keys: Optional[List[str]] = None
    invalidate_all: bool = False  # Invalidate all ecosystem cache


class CacheInvalidationResponse(BaseModel):
    """Response from cache invalidation."""
    status: str
    provider: str
    keys: List[str]
    message: Optional[str] = None


class CacheConfigResponse(BaseModel):
    """Response with ecosystem cache configuration."""
    ecosystem_id: int
    enabled: bool
    cdn_provider: str
    ttl_config: dict
    surrogate_keys: dict
    vary_headers: List[str]


class WebhookInvalidationRequest(BaseModel):
    """Request from external webhook to invalidate cache."""
    type: str  # "tag" or "path"
    identifier: str  # Tag name or path
    ecosystem_slug: Optional[str] = None


# =============================================================================
# Authenticated Endpoints (require ecosystem membership)
# =============================================================================

@router.get("/config", response_model=CacheConfigResponse)
async def get_cache_config(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get cache configuration for the current ecosystem.

    Returns TTL settings, CDN provider, and surrogate key configuration.
    """
    service = ContentCacheService(db)
    stats = service.get_cache_stats(ecosystem_id)
    return CacheConfigResponse(**stats)


@router.post("/invalidate", response_model=CacheInvalidationResponse)
async def invalidate_cache(
    request: CacheInvalidationRequest,
    background_tasks: BackgroundTasks,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Invalidate cache for specific content in the ecosystem.

    Requires ecosystem membership. For external CDNs (Cloudflare, Fastly),
    triggers API calls to purge the cache. For platform CDN, logs the request
    and relies on TTL expiration.

    Args:
        request: Invalidation request with entity or surrogate keys
        background_tasks: FastAPI background tasks for async purge

    Returns:
        Invalidation result with status and affected keys
    """
    # Check if user has permission (must be admin or ecosystem owner)
    if not current_user.is_superuser:
        # Check if user is an admin of this ecosystem
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == current_user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
            UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
        ).first()

        if not membership:
            raise HTTPException(
                status_code=403,
                detail="Only ecosystem administrators can invalidate cache"
            )

    service = ContentCacheService(db)

    # Build surrogate keys to invalidate
    keys = list(request.surrogate_keys) if request.surrogate_keys else []

    if request.invalidate_all:
        # Invalidate entire ecosystem
        config = service.get_cache_config(ecosystem_id)
        keys.append(f"{config.surrogate_key_prefix}:eco:{ecosystem_id}")

    # Perform invalidation
    result = await service.invalidate_cache(
        ecosystem_id=ecosystem_id,
        surrogate_keys=keys if keys else None,
        entity_type=request.entity_type,
        entity_id=request.entity_id,
    )

    return CacheInvalidationResponse(
        status=result.get("status", "unknown"),
        provider=result.get("provider", "platform"),
        keys=result.get("keys", []),
        message=result.get("message"),
    )


@router.post("/invalidate/entity/{entity_type}/{entity_id}")
async def invalidate_entity_cache(
    entity_type: str,
    entity_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Convenience endpoint to invalidate cache for a specific entity.

    Args:
        entity_type: Type of entity (ecosystem, agent, content, social_post)
        entity_id: ID of the entity

    Returns:
        Invalidation result
    """
    service = ContentCacheService(db)

    result = await service.invalidate_cache(
        ecosystem_id=ecosystem_id,
        entity_type=entity_type,
        entity_id=entity_id,
    )

    return result


# =============================================================================
# Webhook Endpoint (for external triggers)
# =============================================================================

@router.post("/webhook/invalidate")
async def webhook_invalidate(
    request: WebhookInvalidationRequest,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """
    Webhook endpoint for external cache invalidation triggers.

    This endpoint can be called by:
    - CI/CD pipelines when content is deployed
    - CMS systems when content is published
    - External services that need to trigger cache refresh

    Authentication is via Bearer token (CACHE_INVALIDATION_SECRET env var).

    Args:
        request: Invalidation request with type and identifier
        authorization: Bearer token for authentication

    Returns:
        Invalidation result
    """
    # Verify authorization
    expected_secret = os.getenv("CACHE_INVALIDATION_SECRET")
    if not expected_secret:
        raise HTTPException(
            status_code=503,
            detail="Cache invalidation webhook not configured"
        )

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid authorization")

    token = authorization.replace("Bearer ", "")
    if token != expected_secret:
        raise HTTPException(status_code=401, detail="Invalid authorization token")

    # Resolve ecosystem if slug provided (default to admin if not specified)
    ecosystem_id = ADMIN_ECOSYSTEM_ID
    if request.ecosystem_slug:
        from modules.models import Ecosystem
        eco = db.query(Ecosystem).filter(
            Ecosystem.slug == request.ecosystem_slug
        ).first()
        if eco:
            ecosystem_id = eco.id

    service = ContentCacheService(db)

    if request.type == "tag":
        # Invalidate by surrogate key/tag
        result = await service.invalidate_cache(
            ecosystem_id=ecosystem_id,
            surrogate_keys=[request.identifier],
        )
    elif request.type == "path":
        # Parse path to determine entity type and ID
        # Example: /discover/ecosystem/laborforge -> ecosystem, laborforge
        parts = request.identifier.strip("/").split("/")
        entity_type = None
        entity_id = None

        if len(parts) >= 2 and parts[0] == "discover":
            entity_type = parts[1]  # ecosystem, agents, content, etc.
            # Additional parsing could extract entity ID

        result = await service.invalidate_cache(
            ecosystem_id=ecosystem_id,
            entity_type=entity_type,
            entity_id=entity_id,
        )
    else:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid invalidation type: {request.type}"
        )

    return {
        "status": "accepted",
        "type": request.type,
        "identifier": request.identifier,
        "result": result,
    }


# =============================================================================
# Content Type TTL Endpoint
# =============================================================================

@router.get("/ttl/{content_type}")
async def get_content_type_ttl(
    content_type: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
):
    """
    Get TTL configuration for a specific content type.

    Args:
        content_type: Type of content (ecosystem_page, agent_page, etc.)

    Returns:
        TTL configuration for the content type
    """
    try:
        ct = ContentType(content_type)
    except ValueError:
        ct = ContentType.DEFAULT

    service = ContentCacheService(db)
    config = service.get_cache_config(ecosystem_id, ct)

    return {
        "content_type": content_type,
        "browser_ttl": config.browser_ttl,
        "cdn_ttl": config.cdn_ttl,
        "stale_while_revalidate": config.stale_while_revalidate,
    }


# =============================================================================
# Credential Cache Endpoints
# =============================================================================

@router.get("/credentials/health")
async def get_credential_cache_health(
    current_user: User = Depends(get_current_user),
):
    """
    Get health status of the three-tier credential cache.

    Returns cache tier status, connection health, and statistics.
    Requires authentication (any logged-in user).
    """
    try:
        from modules.services.credential_preloader import get_cache_health
        return get_cache_health()
    except Exception as e:
        logger.error(f"Failed to get credential cache health: {e}")
        return {
            "status": "error",
            "error": str(e),
        }


@router.get("/credentials/stats")
async def get_credential_cache_stats(
    current_user: User = Depends(get_current_user),
):
    """
    Get statistics for the credential cache.

    Returns hit ratios, request counts, and cache sizes.
    Requires authentication (any logged-in user).
    """
    try:
        from modules.services.credential_preloader import get_cache_stats
        return get_cache_stats()
    except Exception as e:
        logger.error(f"Failed to get credential cache stats: {e}")
        return {
            "status": "error",
            "error": str(e),
        }


@router.post("/credentials/invalidate/{ecosystem_id}")
async def invalidate_ecosystem_credentials(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Invalidate all cached credentials for an ecosystem.

    Requires superuser or ecosystem admin role.

    Args:
        ecosystem_id: Ecosystem to invalidate credentials for

    Returns:
        Number of entries invalidated
    """
    # Check permissions
    if not current_user.is_superuser:
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == current_user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
            UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
        ).first()

        if not membership:
            raise HTTPException(
                status_code=403,
                detail="Only ecosystem administrators can invalidate credential cache"
            )

    try:
        from modules.services.credential_preloader import invalidate_ecosystem_credentials
        count = invalidate_ecosystem_credentials(ecosystem_id)
        return {
            "status": "success",
            "ecosystem_id": ecosystem_id,
            "entries_invalidated": count,
        }
    except Exception as e:
        logger.error(f"Failed to invalidate ecosystem credentials: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to invalidate credential cache: {str(e)}"
        )


@router.post("/credentials/preload/{ecosystem_id}")
async def preload_ecosystem_credentials(
    ecosystem_id: int,
    force: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Preload credentials for an ecosystem into the cache.

    Useful for warming the cache after a deployment or reset.
    Requires superuser or ecosystem admin role.

    Args:
        ecosystem_id: Ecosystem to preload credentials for
        force: Skip warm check and force reload

    Returns:
        Number of credentials loaded
    """
    # Check permissions
    if not current_user.is_superuser:
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == current_user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
            UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
        ).first()

        if not membership:
            raise HTTPException(
                status_code=403,
                detail="Only ecosystem administrators can preload credential cache"
            )

    try:
        from modules.services.credential_preloader import preload_ecosystem_sync
        count = preload_ecosystem_sync(ecosystem_id, force=force)
        return {
            "status": "success",
            "ecosystem_id": ecosystem_id,
            "credentials_loaded": count,
            "forced": force,
        }
    except Exception as e:
        logger.error(f"Failed to preload ecosystem credentials: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to preload credential cache: {str(e)}"
        )
