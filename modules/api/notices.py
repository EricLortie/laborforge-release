"""
Sitewide Notices API endpoints.

Provides:
- GET /api/notices - List active notices for current user/ecosystem
- POST /api/notices - Create a notice (admin/agent only)
- PUT /api/notices/{id} - Update a notice
- DELETE /api/notices/{id} - Delete a notice
- POST /api/notices/{id}/dismiss - Dismiss a notice for current user
- GET /api/notices/all - List all notices (admin only, for management)
"""

import logging
from fastapi import APIRouter, Depends, HTTPException, Query, Header
from sqlalchemy.orm import Session
from sqlalchemy import or_
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from datetime import datetime, timezone

from modules.database import get_db
from modules.models import SitewideNotice, UserNoticeDismissal, User, Ecosystem
from modules.api.auth import current_active_user
from modules.api.public import get_current_user_optional
from modules.api.internal_auth import verify_internal_jwt

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/notices", tags=["notices"])


# ============================================================================
# Pydantic Models
# ============================================================================

class NoticeResponse(BaseModel):
    """Response model for a sitewide notice."""
    id: int
    ecosystem_id: Optional[int]
    title: str
    message: str
    severity: str
    priority: int
    is_dismissable: bool
    is_active: bool
    action_url: Optional[str]
    action_label: Optional[str]
    action_buttons: List[dict]
    notice_type: str
    metadata: dict
    starts_at: Optional[str]
    expires_at: Optional[str]
    created_at: str
    updated_at: Optional[str]
    created_by_user_id: Optional[int]
    created_by_agent_id: Optional[int]
    is_platform_wide: bool
    is_dismissed: bool = False  # Added by query logic
    
    class Config:
        from_attributes = True


class NoticeCreate(BaseModel):
    """Request model for creating a notice."""
    title: str = Field(..., max_length=255)
    message: str
    severity: str = Field(default="info", pattern="^(info|warning|error|critical)$")
    priority: int = Field(default=0, ge=0, le=100)
    is_dismissable: bool = True
    is_active: bool = True
    action_url: Optional[str] = Field(default=None, max_length=500)
    action_label: Optional[str] = Field(default=None, max_length=100)
    action_buttons: List[dict] = Field(default_factory=list)
    notice_type: str = Field(default="announcement", max_length=50)
    metadata: dict = Field(default_factory=dict)
    starts_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    ecosystem_id: Optional[int] = None  # None = platform-wide


class NoticeUpdate(BaseModel):
    """Request model for updating a notice."""
    title: Optional[str] = Field(default=None, max_length=255)
    message: Optional[str] = None
    severity: Optional[str] = Field(default=None, pattern="^(info|warning|error|critical)$")
    priority: Optional[int] = Field(default=None, ge=0, le=100)
    is_dismissable: Optional[bool] = None
    is_active: Optional[bool] = None
    action_url: Optional[str] = Field(default=None, max_length=500)
    action_label: Optional[str] = Field(default=None, max_length=100)
    action_buttons: Optional[List[dict]] = None
    notice_type: Optional[str] = Field(default=None, max_length=50)
    metadata: Optional[dict] = None
    starts_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


class CapabilityHintsResponse(BaseModel):
    active: bool
    impact_level: str
    capability_hints: List[str]
    states: List[dict]
    task_rules: dict
    gate_status: dict
    display: dict
    degradation: Dict[str, Any] = Field(default_factory=dict)


# ============================================================================
# Helper Functions
# ============================================================================

def get_active_notices_query(db: Session, ecosystem_id: Optional[int]):
    """
    Build query for active notices visible in the given ecosystem.
    
    Returns notices that are:
    - Active (is_active = True)
    - Not expired (expires_at is NULL or > now)
    - Started (starts_at is NULL or <= now)
    - Either platform-wide (ecosystem_id IS NULL) or for the specific ecosystem
    """
    now = datetime.now(timezone.utc)
    
    query = db.query(SitewideNotice).filter(
        SitewideNotice.is_active == True,
        or_(SitewideNotice.expires_at.is_(None), SitewideNotice.expires_at > now),
        or_(SitewideNotice.starts_at.is_(None), SitewideNotice.starts_at <= now)
    )
    
    # Platform-wide notices (ecosystem_id IS NULL) + ecosystem-specific notices
    if ecosystem_id is not None:
        query = query.filter(
            or_(
                SitewideNotice.ecosystem_id.is_(None),  # Platform-wide
                SitewideNotice.ecosystem_id == ecosystem_id  # Ecosystem-specific
            )
        )
    else:
        # Only platform-wide notices if no ecosystem specified
        query = query.filter(SitewideNotice.ecosystem_id.is_(None))
    
    return query


def notice_to_response(notice: SitewideNotice, is_dismissed: bool = False) -> dict:
    """Convert a notice to response dictionary."""
    result = notice.to_dict()
    result["is_dismissed"] = is_dismissed
    return result


def _normalize_dedupe_key(val: object) -> Optional[str]:
    if not isinstance(val, str):
        return None
    v = val.strip()
    return v or None


def _find_existing_notice_for_upsert(
    db: Session,
    *,
    ecosystem_id: Optional[int],
    title: str,
    notice_type: str,
    dedupe_key: Optional[str],
) -> Optional[SitewideNotice]:
    """
    Best-effort dedupe for notice creation.

    For internal/agent-created notices, we prefer:
    - explicit metadata.dedupe_key (if provided)
    - otherwise (notice_type + title + ecosystem scope)
    """
    now = datetime.now(timezone.utc)

    q = db.query(SitewideNotice).filter(
        SitewideNotice.is_active == True,
        SitewideNotice.notice_type == notice_type,
        or_(SitewideNotice.expires_at.is_(None), SitewideNotice.expires_at > now),
        or_(SitewideNotice.starts_at.is_(None), SitewideNotice.starts_at <= now),
    )

    if ecosystem_id is None:
        q = q.filter(SitewideNotice.ecosystem_id.is_(None))
    else:
        q = q.filter(SitewideNotice.ecosystem_id == ecosystem_id)

    # Prefer explicit dedupe_key (stored in notice_metadata JSONB) when available.
    if dedupe_key:
        try:
            q2 = q.filter(SitewideNotice.notice_metadata["dedupe_key"].astext == dedupe_key)  # type: ignore[attr-defined]
            existing = q2.order_by(SitewideNotice.updated_at.desc(), SitewideNotice.created_at.desc()).first()
            if existing:
                return existing
        except Exception:
            # If JSONB filtering isn't supported in this environment, fall back to title matching.
            pass

    # Fall back to title match for same type/scope.
    t = (title or "").strip()
    if t:
        return q.filter(SitewideNotice.title == t).order_by(SitewideNotice.updated_at.desc(), SitewideNotice.created_at.desc()).first()

    return None


# ============================================================================
# Public Endpoints (Authenticated users)
# ============================================================================

@router.get("/capability-hints", response_model=CapabilityHintsResponse)
async def get_capability_hints(
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
    ecosystem_id: Optional[int] = Query(None, description="Ecosystem ID (overrides header)"),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Return the current runtime load/capability summary for the platform or ecosystem.

    This is safe for both authenticated and public surfaces. It intentionally exposes
    high-level capability hints rather than internal maintenance details.
    """
    from modules.services.load_state_service import LoadStateService
    from modules.services.degradation_message_service import get_degradation_summary

    eco_id = ecosystem_id if ecosystem_id is not None else x_ecosystem_id
    if user and eco_id and not user.is_superuser:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
        if ecosystem and not ecosystem.is_public:
            require_membership = db.query(Ecosystem.id).filter(Ecosystem.id == eco_id).first()
            if require_membership:
                # Reuse the same membership semantics as notice visibility for private ecosystems.
                from modules.api.access import require_ecosystem_membership
                require_ecosystem_membership(db, user, eco_id)

    service = LoadStateService(db)
    summary = service.get_effective_summary(eco_id)
    summary["degradation"] = get_degradation_summary(db, ecosystem_id=eco_id)
    return CapabilityHintsResponse(**summary)

@router.get("", response_model=List[NoticeResponse])
async def list_notices(
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
    ecosystem_id: Optional[int] = Query(None, description="Ecosystem ID (overrides header)"),
    include_dismissed: bool = Query(False, description="Include dismissed notices"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user_optional)
):
    """
    List active sitewide notices for the current user/ecosystem.
    
    Returns all active notices that:
    - Are platform-wide (no ecosystem) OR for the specified ecosystem
    - Are not expired
    - Have started (if starts_at is set)
    - Have not been dismissed by the user (unless include_dismissed=True)
    
    Sorted by priority (highest first), then by created_at (newest first).
    """
    # Use query param if provided, otherwise header
    eco_id = ecosystem_id if ecosystem_id is not None else x_ecosystem_id
    user_id = user.id if user else None
    
    query = get_active_notices_query(db, eco_id)
    
    # Get dismissed notice IDs for this user
    dismissed_ids = set()
    if user_id and not include_dismissed:
        dismissed_notices = db.query(UserNoticeDismissal.notice_id).filter(
            UserNoticeDismissal.user_id == user_id
        ).all()
        dismissed_ids = {d.notice_id for d in dismissed_notices}
    
    # Get all active notices
    notices = query.order_by(
        SitewideNotice.priority.desc(),
        SitewideNotice.created_at.desc()
    ).all()
    
    # Filter out dismissed notices and mark is_dismissed
    result = []
    for notice in notices:
        is_dismissed = notice.id in dismissed_ids
        if include_dismissed or not is_dismissed:
            result.append(NoticeResponse(**notice_to_response(notice, is_dismissed)))
    
    return result


@router.post("/{notice_id}/dismiss")
async def dismiss_notice(
    notice_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Dismiss a notice for the current user.
    
    The notice will no longer appear for this user unless they explicitly
    request dismissed notices.
    """
    # Check if notice exists and is dismissable
    notice = db.query(SitewideNotice).filter(
        SitewideNotice.id == notice_id
    ).first()
    
    if not notice:
        raise HTTPException(status_code=404, detail="Notice not found")
    
    if not notice.is_dismissable:
        raise HTTPException(status_code=400, detail="This notice cannot be dismissed")
    
    # Check if already dismissed
    existing = db.query(UserNoticeDismissal).filter(
        UserNoticeDismissal.user_id == user.id,
        UserNoticeDismissal.notice_id == notice_id
    ).first()
    
    if existing:
        return {"success": True, "message": "Already dismissed"}
    
    # Create dismissal record
    dismissal = UserNoticeDismissal(
        user_id=user.id,
        notice_id=notice_id
    )
    db.add(dismissal)
    db.commit()
    
    logger.info(f"User {user.id} dismissed notice {notice_id}")
    return {"success": True, "message": "Notice dismissed"}


# ============================================================================
# Admin Endpoints (Ecosystem admin or superuser)
# ============================================================================

def check_admin_access(user: User, ecosystem_id: Optional[int], db: Session) -> bool:
    """Check if user has admin access for the given ecosystem or platform."""
    from modules.constants import UserEcosystemRole

    if user.is_superuser:
        return True

    if ecosystem_id is None:
        # Platform-wide notices require superuser
        return False

    # Check ecosystem membership with admin role
    from modules.models import UserEcosystemMembership
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
        UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
    ).first()

    return membership is not None


@router.post("", response_model=NoticeResponse)
async def create_notice(
    notice_data: NoticeCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Create a new sitewide notice.
    
    Requires:
    - Superuser for platform-wide notices (ecosystem_id = null)
    - Ecosystem admin for ecosystem-scoped notices
    """
    if not check_admin_access(user, notice_data.ecosystem_id, db):
        raise HTTPException(
            status_code=403, 
            detail="Insufficient permissions. Platform-wide notices require superuser. "
                   "Ecosystem notices require ecosystem admin role."
        )
    
    # Admin create: keep behavior as "create new" (not upsert) to preserve operator intent.
    notice = SitewideNotice(
        ecosystem_id=notice_data.ecosystem_id,
        title=notice_data.title,
        message=notice_data.message,
        severity=notice_data.severity,
        priority=notice_data.priority,
        is_dismissable=notice_data.is_dismissable,
        is_active=notice_data.is_active,
        action_url=notice_data.action_url,
        action_label=notice_data.action_label,
        action_buttons=notice_data.action_buttons,
        notice_type=notice_data.notice_type,
        notice_metadata=notice_data.metadata,
        starts_at=notice_data.starts_at,
        expires_at=notice_data.expires_at,
        created_by_user_id=user.id
    )

    db.add(notice)
    db.commit()
    db.refresh(notice)

    logger.info("Created notice %s by user %s: %s", notice.id, user.id, notice.title)
    return NoticeResponse(**notice_to_response(notice))


@router.put("/{notice_id}", response_model=NoticeResponse)
async def update_notice(
    notice_id: int,
    notice_data: NoticeUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Update an existing notice.
    
    Requires same permissions as creating:
    - Superuser for platform-wide notices
    - Ecosystem admin for ecosystem-scoped notices
    """
    notice = db.query(SitewideNotice).filter(
        SitewideNotice.id == notice_id
    ).first()
    
    if not notice:
        raise HTTPException(status_code=404, detail="Notice not found")
    
    if not check_admin_access(user, notice.ecosystem_id, db):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    
    # Update fields that were provided (map API field `metadata` to model field `notice_metadata`)
    update_data = notice_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        if value is None:
            continue
        if field == "metadata":
            notice.notice_metadata = value
            continue
        setattr(notice, field, value)
    
    db.commit()
    db.refresh(notice)
    
    logger.info(f"Updated notice {notice_id} by user {user.id}")
    return NoticeResponse(**notice_to_response(notice))


@router.delete("/{notice_id}")
async def delete_notice(
    notice_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Delete a notice.
    
    Requires same permissions as creating:
    - Superuser for platform-wide notices
    - Ecosystem admin for ecosystem-scoped notices
    """
    notice = db.query(SitewideNotice).filter(
        SitewideNotice.id == notice_id
    ).first()
    
    if not notice:
        raise HTTPException(status_code=404, detail="Notice not found")
    
    if not check_admin_access(user, notice.ecosystem_id, db):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    
    db.delete(notice)
    db.commit()
    
    logger.info(f"Deleted notice {notice_id} by user {user.id}")
    return {"success": True, "message": "Notice deleted"}


@router.get("/all", response_model=List[NoticeResponse])
async def list_all_notices(
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    include_inactive: bool = Query(False, description="Include inactive notices"),
    platform_only: bool = Query(False, description="Only platform-wide notices"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    List all notices for management purposes.
    
    Requires admin access to view:
    - Superuser can see all notices
    - Ecosystem admin can see their ecosystem's notices + platform notices
    """
    eco_id = ecosystem_id if ecosystem_id is not None else x_ecosystem_id
    
    # Build base query
    query = db.query(SitewideNotice)
    
    if not user.is_superuser:
        # Non-superusers can only see their ecosystem's notices
        if eco_id is None:
            raise HTTPException(
                status_code=400, 
                detail="Ecosystem ID required for non-superusers"
            )
        
        if not check_admin_access(user, eco_id, db):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        
        # Show ecosystem-specific + platform-wide notices
        query = query.filter(
            or_(
                SitewideNotice.ecosystem_id.is_(None),
                SitewideNotice.ecosystem_id == eco_id
            )
        )
    else:
        # Superuser filters
        if platform_only:
            query = query.filter(SitewideNotice.ecosystem_id.is_(None))
        elif eco_id is not None:
            query = query.filter(
                or_(
                    SitewideNotice.ecosystem_id.is_(None),
                    SitewideNotice.ecosystem_id == eco_id
                )
            )
    
    if not include_inactive:
        query = query.filter(SitewideNotice.is_active == True)
    
    notices = query.order_by(
        SitewideNotice.priority.desc(),
        SitewideNotice.created_at.desc()
    ).all()
    
    return [NoticeResponse(**notice_to_response(notice)) for notice in notices]


# ============================================================================
# Internal Endpoints (For agent/system use)
# ============================================================================

@router.post("/internal/create", response_model=NoticeResponse)
async def create_notice_internal(
    notice_data: NoticeCreate,
    agent_id: Optional[int] = Query(None, description="Creating agent ID"),
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db)
):
    """
    Internal endpoint for creating notices from agents or system.
    
    This endpoint is for internal use only and should be protected
    by network policies or internal auth.
    """
    ecosystem_id = notice_data.ecosystem_id or claims.get("ecosystem_id") or x_ecosystem_id
    dedupe_key = _normalize_dedupe_key((notice_data.metadata or {}).get("dedupe_key") if isinstance(notice_data.metadata, dict) else None)

    # Internal/agent create is upsert-ish to avoid redundant banners.
    existing = _find_existing_notice_for_upsert(
        db,
        ecosystem_id=ecosystem_id,
        title=notice_data.title,
        notice_type=notice_data.notice_type,
        dedupe_key=dedupe_key,
    )

    if existing:
        existing.title = notice_data.title
        existing.message = notice_data.message
        existing.severity = notice_data.severity
        existing.priority = notice_data.priority
        existing.is_dismissable = notice_data.is_dismissable
        existing.is_active = notice_data.is_active
        existing.action_url = notice_data.action_url
        existing.action_label = notice_data.action_label
        existing.action_buttons = notice_data.action_buttons
        existing.notice_type = notice_data.notice_type
        existing.starts_at = notice_data.starts_at
        existing.expires_at = notice_data.expires_at

        base = existing.notice_metadata if isinstance(existing.notice_metadata, dict) else {}
        incoming = notice_data.metadata if isinstance(notice_data.metadata, dict) else {}
        base.update(incoming)
        existing.notice_metadata = base

        if existing.created_by_agent_id is None and agent_id is not None:
            existing.created_by_agent_id = agent_id

        db.commit()
        db.refresh(existing)
        logger.info("Upserted notice %s by agent %s: %s", existing.id, agent_id, existing.title)
        return NoticeResponse(**notice_to_response(existing))

    notice = SitewideNotice(
        ecosystem_id=ecosystem_id,
        title=notice_data.title,
        message=notice_data.message,
        severity=notice_data.severity,
        priority=notice_data.priority,
        is_dismissable=notice_data.is_dismissable,
        is_active=notice_data.is_active,
        action_url=notice_data.action_url,
        action_label=notice_data.action_label,
        action_buttons=notice_data.action_buttons,
        notice_type=notice_data.notice_type,
        notice_metadata=notice_data.metadata,
        starts_at=notice_data.starts_at,
        expires_at=notice_data.expires_at,
        created_by_agent_id=agent_id
    )

    db.add(notice)
    db.commit()
    db.refresh(notice)

    logger.info("Created notice %s by agent %s: %s", notice.id, agent_id, notice.title)
    return NoticeResponse(**notice_to_response(notice))


@router.get("/internal/list", response_model=List[NoticeResponse])
async def list_notices_internal(
    include_inactive: bool = False,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
):
    """
    Internal endpoint for listing notices using internal JWT auth.
    """
    # Internal callers should see the same "visible notices" surface as the UI:
    # platform-wide (ecosystem_id is NULL) + ecosystem-specific.
    eco_id = claims.get("ecosystem_id") or x_ecosystem_id
    if eco_id is None:
        raise HTTPException(status_code=400, detail="ecosystem_id required")

    if include_inactive:
        query = db.query(SitewideNotice).filter(
            or_(
                SitewideNotice.ecosystem_id.is_(None),
                SitewideNotice.ecosystem_id == eco_id,
            )
        )
    else:
        query = get_active_notices_query(db, eco_id)

    notices = query.order_by(SitewideNotice.priority.desc(), SitewideNotice.created_at.desc()).all()
    return [NoticeResponse(**notice_to_response(n)) for n in notices]


class NoticeInternalUpdate(BaseModel):
    is_active: Optional[bool] = None
    metadata: Optional[dict] = None
    expires_at: Optional[datetime] = None


@router.put("/internal/{notice_id}", response_model=NoticeResponse)
async def update_notice_internal(
    notice_id: int,
    payload: NoticeInternalUpdate,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
):
    """
    Internal endpoint for updating notices using internal JWT auth.
    Primarily used by MCP servers.
    """
    eco_id = claims.get("ecosystem_id") or x_ecosystem_id
    if eco_id is None:
        raise HTTPException(status_code=400, detail="ecosystem_id required")

    notice = db.query(SitewideNotice).filter(SitewideNotice.id == notice_id).first()
    if not notice:
        raise HTTPException(status_code=404, detail="Notice not found")
    # Default: ecosystem-scoped modification only.
    # Exception: admin ecosystem (ID 1) may modify platform-wide notices (ecosystem_id is NULL).
    if notice.ecosystem_id != eco_id:
        if not (eco_id == 1 and notice.ecosystem_id is None):
            raise HTTPException(status_code=403, detail="Cannot modify notice from another ecosystem")

    if payload.is_active is not None:
        notice.is_active = bool(payload.is_active)
    if payload.expires_at is not None:
        notice.expires_at = payload.expires_at
    if payload.metadata is not None:
        base = notice.metadata if isinstance(notice.metadata, dict) else {}
        base.update(payload.metadata)
        notice.metadata = base

    db.commit()
    db.refresh(notice)
    logger.info("Internal notice update: notice_id=%s ecosystem_id=%s is_active=%s", notice_id, eco_id, notice.is_active)
    return NoticeResponse(**notice_to_response(notice))
