from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_, func, asc, desc

from modules.api.auth import current_active_user
from modules.cascading_config import CascadingConfigManager
from modules.database import get_db
from modules.models import Ecosystem, User, UserEcosystemMembership, EcosystemMembershipRole

router = APIRouter(prefix="/ecosystems", tags=["ecosystems"])

logger = logging.getLogger(__name__)


def _get_membership_role(db: Session, user_id: int, ecosystem_id: int) -> str | None:
    """Get simple role string for backward compatibility."""
    membership = (
        db.query(UserEcosystemMembership)
        .filter_by(user_id=user_id, ecosystem_id=ecosystem_id)
        .first()
    )
    return membership.role if membership else None


def _get_membership_role_info(db: Session, user_id: int, ecosystem_id: int) -> dict | None:
    """Get rich role info including display properties."""
    membership = (
        db.query(UserEcosystemMembership)
        .filter_by(user_id=user_id, ecosystem_id=ecosystem_id)
        .first()
    )
    if not membership:
        return None

    return {
        "role": membership.display_role,
        "display_name": membership.display_role_name,
        "access_tier": membership.effective_access_tier,
        "badge_color": membership.membership_role.badge_color if membership.membership_role else "default",
        "badge_icon": membership.membership_role.badge_icon if membership.membership_role else None,
    }


@router.get("")
def list_user_ecosystems(
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
    q: str | None = Query(None, description="Search by name or slug"),
    role: str | None = Query(None, description="Filter by membership role (non-superusers only)"),
    include_inactive: bool = Query(False, description="Include inactive ecosystems (superusers only)"),
    sort_by: str = Query("id", description="Sort by: id, name, updated_at"),
    sort_dir: str = Query("asc", description="Sort direction: asc, desc"),
    limit: int = Query(50, ge=1, le=200),
    skip: int = Query(0, ge=0),
):
    """
    List ecosystems the current user can access (for platform-scope UX).

    - Superusers: all active ecosystems (role=admin)
    - Normal users: ecosystems where they have an explicit membership

    Intentionally returns a minimal, non-sensitive payload.
    """
    sort_key = (sort_by or "id").strip().lower()
    sort_direction = (sort_dir or "asc").strip().lower()
    if sort_key not in ("id", "name", "updated_at"):
        raise HTTPException(status_code=400, detail="sort_by must be one of: id, name, updated_at")
    if sort_direction not in ("asc", "desc"):
        raise HTTPException(status_code=400, detail="sort_dir must be 'asc' or 'desc'")

    sort_column = {
        "id": Ecosystem.id,
        "name": Ecosystem.name,
        "updated_at": Ecosystem.updated_at,
    }[sort_key]
    sort_expr = asc(sort_column) if sort_direction == "asc" else desc(sort_column)

    search = (q or "").strip()
    if user.is_superuser:
        # Superusers always see inactive ecosystems (they can filter with include_inactive=False if needed)
        query = db.query(Ecosystem)
        if search:
            like = f"%{search}%"
            query = query.filter(or_(Ecosystem.name.ilike(like), Ecosystem.slug.ilike(like)))

        total = query.with_entities(func.count(Ecosystem.id)).scalar() or 0
        ecosystems = query.order_by(sort_expr, Ecosystem.id.asc()).offset(skip).limit(limit).all()

        return {
            "total": total,
            "skip": skip,
            "limit": limit,
            "results": [
                {
                    "id": eco.id,
                    "slug": eco.slug,
                    "name": eco.name,
                    "description": eco.description,
                    "access_level": getattr(eco, "access_level", None),
                    "listed": getattr(eco, "listed", None),
                    "is_platform": bool(eco.is_platform),
                    "is_active": eco.is_active,
                    "logo_url": eco.logo_url,
                    "cover_photo_url": eco.cover_photo_url,
                    "primary_agent_id": eco.primary_agent_id,
                    "updated_at": eco.updated_at.isoformat() if getattr(eco, "updated_at", None) else None,
                    "role": "admin",
                }
                for eco in ecosystems
            ],
        }

    query = (
        db.query(Ecosystem, UserEcosystemMembership.role)
        .join(UserEcosystemMembership, UserEcosystemMembership.ecosystem_id == Ecosystem.id)
        .filter(UserEcosystemMembership.user_id == user.id)
        .filter(Ecosystem.is_active == True)  # noqa: E712
    )
    if search:
        like = f"%{search}%"
        query = query.filter(or_(Ecosystem.name.ilike(like), Ecosystem.slug.ilike(like)))
    if role:
        query = query.filter(UserEcosystemMembership.role == role)

    total = query.with_entities(func.count(Ecosystem.id)).scalar() or 0
    rows = query.order_by(sort_expr, Ecosystem.id.asc()).offset(skip).limit(limit).all()
    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": [
            {
                "id": eco.id,
                "slug": eco.slug,
                "name": eco.name,
                "description": eco.description,
                "access_level": getattr(eco, "access_level", None),
                "listed": getattr(eco, "listed", None),
                "is_platform": bool(eco.is_platform),
                "is_active": eco.is_active,
                "logo_url": eco.logo_url,
                "cover_photo_url": eco.cover_photo_url,
                "primary_agent_id": eco.primary_agent_id,
                "updated_at": eco.updated_at.isoformat() if getattr(eco, "updated_at", None) else None,
                "role": membership_role,
            }
            for (eco, membership_role) in rows
        ],
    }


@router.get("/preview/{ecosystem_slug}")
def preview_ecosystem_by_slug(
    ecosystem_slug: str,
    db: Session = Depends(get_db),
):
    """
    Minimal ecosystem lookup by slug for auth/onboarding pages.

    Intentionally returns a small, non-sensitive payload and does NOT include `settings`.
    This endpoint exists so login/invite flows can render a stable ecosystem name without
    requiring admin endpoints.
    """
    eco = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not eco or not eco.is_active:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    payload = {
        "id": eco.id,
        "slug": eco.slug,
        "name": eco.name,
        "is_active": eco.is_active,
        "logo_url": eco.logo_url,
        "cover_photo_url": eco.cover_photo_url,
    }

    # Safe brand palette (always returned; stored in ecosystems.settings but not sensitive)
    try:
        cfg_mgr = CascadingConfigManager(db)
        brand_palette, source, inherited = cfg_mgr.get_brand_palette_config(eco.id)
        payload["brand_palette"] = brand_palette
        payload["brand_palette_source"] = source
        payload["brand_palette_inherited"] = inherited
    except Exception:
        payload["brand_palette"] = None

    # Safe theming toggle (always returned; controls whether ecosystem visual overrides apply)
    try:
        cfg_mgr = CascadingConfigManager(db)
        theming, source, inherited = cfg_mgr.get_theming_config(eco.id)
        payload["theming"] = theming
        payload["theming_source"] = source
        payload["theming_inherited"] = inherited
    except Exception:
        payload["theming"] = {"enabled": False}

    try:
        theme_cfg = (eco.settings or {}).get("theme") if isinstance(eco.settings, dict) else None
        palette_cfg = payload.get("brand_palette") or {}
        palette_has_values = any(bool(value) for value in palette_cfg.values()) if isinstance(palette_cfg, dict) else False
        payload["theme_preview_enabled"] = bool((payload.get("theming") or {}).get("enabled")) or bool(theme_cfg) or palette_has_values
    except Exception:
        payload["theme_preview_enabled"] = bool((payload.get("theming") or {}).get("enabled"))
    return payload


@router.get("/{ecosystem_slug}")
def get_ecosystem_by_slug(
    ecosystem_slug: str,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Authenticated ecosystem lookup by slug for members.

    - Superusers can access any ecosystem (including inactive ones).
    - Non-superusers must be members of an active ecosystem.
    - `settings` is only returned to ecosystem admins or superusers.
    """
    # Superusers can access inactive ecosystems; others cannot
    if user.is_superuser:
        eco = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    else:
        eco = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug, Ecosystem.is_active == True).first()
    if not eco:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    role = "admin" if user.is_superuser else _get_membership_role(db, user.id, eco.id)
    if not role:
        membership_count = None
        try:
            membership_count = (
                db.query(UserEcosystemMembership)
                .filter(UserEcosystemMembership.user_id == user.id)
                .count()
            )
        except Exception:
            membership_count = None
        logger.warning(
            "Ecosystem access denied: user_id=%s email=%s is_superuser=%s membership_count=%s ecosystem_slug=%s ecosystem_id=%s",
            getattr(user, "id", None),
            getattr(user, "email", None),
            bool(getattr(user, "is_superuser", False)),
            membership_count,
            ecosystem_slug,
            getattr(eco, "id", None),
        )
        raise HTTPException(status_code=403, detail="Not a member of this ecosystem")

    can_view_settings = user.is_superuser or role == "admin"

    payload = {
        "id": eco.id,
        "slug": eco.slug,
        "name": eco.name,
        "description": eco.description,
        "system_prompt": eco.system_prompt,
        "ecosystem_prompt": eco.ecosystem_prompt,
        "logo_url": eco.logo_url,
        "cover_photo_url": eco.cover_photo_url,
        "website_url": eco.website_url,
        "contact_email": eco.contact_email,
        "is_active": eco.is_active,
        "primary_agent_id": eco.primary_agent_id,
        "default_tools": eco.default_tools or [],
        "system_agent_default_tools": eco.system_agent_default_tools or [],
        "role": role,
    }

    # Vector processing defaults (safe to expose; required for UI banners and upload gating)
    try:
        cfg_mgr = CascadingConfigManager(db)
        payload["default_embedding_model"] = cfg_mgr.get_vector_setting(eco.id, "default_embedding_model", None)
        payload["default_chunk_size"] = cfg_mgr.get_vector_setting(eco.id, "default_chunk_size", 512)
        payload["default_chunk_overlap"] = cfg_mgr.get_vector_setting(eco.id, "default_chunk_overlap", 100)
        payload["default_vector_collection"] = cfg_mgr.get_vector_setting(eco.id, "default_vector_collection", "default")
    except Exception:
        payload["default_embedding_model"] = None
        payload["default_chunk_size"] = None
        payload["default_chunk_overlap"] = None
        payload["default_vector_collection"] = None

    # Safe UI config (always returned, even if `settings` is restricted)
    try:
        cfg_mgr = CascadingConfigManager(db)
        content_views, source, inherited = cfg_mgr.get_content_views_config(eco.id)
        payload["content_views"] = content_views
        payload["content_views_source"] = source
        payload["content_views_inherited"] = inherited
    except Exception:
        # optional enrichment; never fail the endpoint
        payload["content_views"] = None

    # Safe brand palette (always returned; stored in ecosystems.settings but not sensitive)
    try:
        cfg_mgr = CascadingConfigManager(db)
        brand_palette, source, inherited = cfg_mgr.get_brand_palette_config(eco.id)
        payload["brand_palette"] = brand_palette
        payload["brand_palette_source"] = source
        payload["brand_palette_inherited"] = inherited
    except Exception:
        payload["brand_palette"] = None

    # Safe theming toggle (always returned; controls whether ecosystem visual overrides apply)
    try:
        cfg_mgr = CascadingConfigManager(db)
        theming, source, inherited = cfg_mgr.get_theming_config(eco.id)
        payload["theming"] = theming
        payload["theming_source"] = source
        payload["theming_inherited"] = inherited
    except Exception:
        payload["theming"] = {"enabled": False}

    try:
        theme_cfg = (eco.settings or {}).get("theme") if isinstance(eco.settings, dict) else None
        palette_cfg = payload.get("brand_palette") or {}
        palette_has_values = any(bool(value) for value in palette_cfg.values()) if isinstance(palette_cfg, dict) else False
        payload["theme_preview_enabled"] = bool((payload.get("theming") or {}).get("enabled")) or bool(theme_cfg) or palette_has_values
    except Exception:
        payload["theme_preview_enabled"] = bool((payload.get("theming") or {}).get("enabled"))

    if can_view_settings:
        payload["settings"] = eco.settings or {}

    # Google Analytics tracking ID (public, needed for frontend)
    payload["ga_measurement_id"] = eco.ga_measurement_id

    return payload


@router.get("/membership-roles")
def list_membership_roles(
    ecosystem_id: int | None = Query(None, description="Include ecosystem-specific roles for this ecosystem"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    List available membership roles.

    Returns system roles (available in all ecosystems) and optionally
    ecosystem-specific roles if ecosystem_id is provided.

    Used by frontend to render dynamic role badges.
    """
    from modules.seed_membership_roles import get_available_roles

    roles = get_available_roles(db, ecosystem_id)

    return {
        "roles": [
            {
                "slug": r.slug,
                "display_name": r.display_name,
                "description": r.description,
                "access_tier": r.access_tier,
                "badge_color": r.badge_color,
                "badge_icon": r.badge_icon,
                "is_system": r.is_system,
                "ecosystem_id": r.ecosystem_id,
            }
            for r in roles
        ]
    }


@router.get("/{ecosystem_slug}/my-membership")
def get_my_membership(
    ecosystem_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Get current user's membership details for an ecosystem.

    Returns rich role information including display properties.
    """
    eco = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not eco:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    role_info = _get_membership_role_info(db, user.id, eco.id)

    if not role_info and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Not a member of this ecosystem")

    # Superusers without explicit membership get admin access
    if not role_info and user.is_superuser:
        role_info = {
            "role": "superuser",
            "display_name": "Superuser",
            "access_tier": "admin",
            "badge_color": "error",
            "badge_icon": "SupervisorAccount",
        }

    return {
        "ecosystem_id": eco.id,
        "ecosystem_slug": eco.slug,
        "user_id": user.id,
        **role_info,
    }


