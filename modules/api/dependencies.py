"""
FastAPI Dependencies for Request Context

This module provides reusable dependencies for extracting context from requests,
including ecosystem identification, user authentication, and request metadata.
"""

import os
from typing import Optional
from fastapi import Request, Depends, HTTPException, status
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import Ecosystem, User
from modules.api.auth import current_active_user


def _extract_slug_from_path(path: str) -> Optional[str]:
    """
    Extract ecosystem slug from URL path (legacy path-based routing).

    Supports:
    - /ecosystem/{slug}/... -> slug
    - /ecosystem/{slug} -> slug

    Args:
        path: URL path string

    Returns:
        slug if found in path, None otherwise
    """
    path_parts = [p for p in path.split('/') if p]
    if len(path_parts) >= 2 and path_parts[0] == 'ecosystem':
        return path_parts[1]
    return None


async def get_request_ecosystem_id(
    request: Request,
    db: Session = Depends(get_db)
) -> Optional[int]:
    """
    Extract ecosystem_id from subdomain, custom domain, path, or header.

    This dependency checks multiple sources in order of priority for
    subdomain-based multi-tenancy:

    1. X-Ecosystem-Slug header (nginx extracts from subdomain: admin.laborforge.io -> "admin")
    2. X-Custom-Domain header (for custom domains: app.acme.com -> lookup by custom_domain)
    3. X-Ecosystem-ID header (direct API calls, development)
    4. URL path: /ecosystem/{slug}/... (fallback for development mode)

    Args:
        request: FastAPI Request object
        db: Database session

    Returns:
        ecosystem_id if found, None otherwise

    Examples:
        Subdomain routing (production):
        - admin.laborforge.io/dashboard -> X-Ecosystem-Slug: admin -> ecosystem_id for 'admin'
        - acme.laborforge.io/agents -> X-Ecosystem-Slug: acme -> ecosystem_id for 'acme'

        Custom domain:
        - app.acme.com/dashboard -> X-Custom-Domain: app.acme.com -> ecosystem_id via custom_domain

        Path routing (development):
        - localhost:3000/ecosystem/admin/dashboard -> ecosystem_id for 'admin' slug
        - Header X-Ecosystem-ID: 1 -> ecosystem_id = 1
    """
    # 1. X-Ecosystem-Slug header (from nginx subdomain extraction)
    slug = request.headers.get("X-Ecosystem-Slug")
    if slug:
        ecosystem = db.query(Ecosystem).filter_by(slug=slug.lower(), is_active=True).first()
        if ecosystem:
            return ecosystem.id

    # 2. X-Custom-Domain header (for custom domains)
    custom_domain = request.headers.get("X-Custom-Domain")
    if custom_domain:
        ecosystem = db.query(Ecosystem).filter_by(
            custom_domain=custom_domain.lower(),
            custom_domain_verified=True,
            is_active=True
        ).first()
        if ecosystem:
            return ecosystem.id

    # 3. X-Ecosystem-ID header (for development / direct API calls)
    ecosystem_id_header = request.headers.get("X-Ecosystem-ID")
    if ecosystem_id_header:
        try:
            return int(ecosystem_id_header)
        except (ValueError, TypeError):
            pass

    # 4. Path extraction (development mode or legacy routing)
    # In production, subdomain routing is primary; path routing is fallback for dev
    env = os.getenv("ENVIRONMENT", "development").lower()
    if env in ("development", "dev", "local"):
        path_slug = _extract_slug_from_path(request.url.path)
        if path_slug:
            ecosystem = db.query(Ecosystem).filter_by(slug=path_slug, is_active=True).first()
            if ecosystem:
                return ecosystem.id

    # No ecosystem context found
    return None


async def get_current_ecosystem_id(
    request: Request,
    db: Session = Depends(get_db),
) -> int:
    """
    Required ecosystem_id dependency (compat).

    Some routers expect a strict ecosystem_id dependency named `get_current_ecosystem_id`.
    This wraps `get_request_ecosystem_id` and fails fast when no ecosystem context is present.

    Ecosystem context can be provided via:
    - Subdomain: {slug}.laborforge.io (production)
    - Custom domain: app.acme.com (verified custom domains)
    - X-Ecosystem-ID header (direct API calls)
    - /ecosystem/{slug}/* path (development mode)
    """
    ecosystem_id = await get_request_ecosystem_id(request=request, db=db)
    if ecosystem_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ecosystem context required. Use subdomain routing (slug.laborforge.io), "
                   "X-Ecosystem-ID header, or /ecosystem/{slug} path in development.",
        )
    return int(ecosystem_id)


def get_ecosystem_id_from_header(request: Request) -> int:
    """
    Extract ecosystem_id from X-Ecosystem-ID header (sync version).

    Use this for direct calls in sync functions. For FastAPI dependency injection,
    prefer `get_current_ecosystem_id` which also supports URL path extraction.

    Args:
        request: FastAPI Request object

    Returns:
        ecosystem_id as integer

    Raises:
        HTTPException: If header is missing or invalid
    """
    ecosystem_id = request.headers.get("X-Ecosystem-ID")
    if not ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Ecosystem-ID header required"
        )
    try:
        return int(ecosystem_id)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Ecosystem-ID must be a valid integer"
        )


async def get_request_metadata(request: Request) -> dict:
    """
    Extract common request metadata for logging and tracing.
    
    Args:
        request: FastAPI Request object
        
    Returns:
        Dictionary containing request metadata
    """
    return {
        "method": request.method,
        "url": str(request.url),
        "path": request.url.path,
        "query_params": dict(request.query_params),
        "client_ip": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent"),
        "referer": request.headers.get("referer"),
    }


async def get_current_user_optional(request: Request) -> Optional[User]:
    """
    Return the authenticated user if present; otherwise None (public-safe).

    Use this dependency for endpoints that work for both authenticated and
    anonymous users, where authentication is optional but provides enhanced
    functionality when present.

    Args:
        request: FastAPI Request object

    Returns:
        User if authenticated, None otherwise
    """
    try:
        return await current_active_user(request)
    except HTTPException:
        return None
    except Exception:
        return None


def build_rest_caller_context(
    user: User,
    ecosystem_id: Optional[int],
):
    """
    Construct a ``CallerContext`` for a REST handler.

    The ``user_id`` and ``ecosystem_id`` come from the authenticated request
    surface (`current_active_user` + ``get_request_ecosystem_id``). The
    ``is_superuser`` field is read from the user row -- platform operators
    keep their cross-tenant capability when they write via REST.

    Pass the result to entity services so the tenant-scope guard runs:

        from modules.services.entity_management import AgentService
        from modules.api.dependencies import build_rest_caller_context

        caller = build_rest_caller_context(current_user, ecosystem_id)
        service = AgentService(db=db, ecosystem_id=ecosystem_id, caller=caller)

    Returns ``None`` when the user is None (anonymous request) -- the
    service treats that as a trusted internal path. Most write endpoints
    require an authenticated user via the auth dependency anyway, so a
    ``None`` user reaching this helper is rare; treat the lack of caller
    context as deliberate.
    """
    from modules.services.entity_management import CallerContext

    if user is None:
        return None
    return CallerContext(
        user_id=user.id,
        ecosystem_id=ecosystem_id,
        is_superuser=bool(getattr(user, "is_superuser", False)),
    )

