"""
Notification API endpoints.

Provides:
- GET /api/notifications - List notifications
- GET /api/notifications/unread-count - Get unread count
- POST /api/notifications/{id}/read - Mark as read
- POST /api/notifications/read-all - Mark all as read
- DELETE /api/notifications/{id} - Archive notification
- GET /api/notifications/preferences - Get preferences
- PUT /api/notifications/preferences - Update preferences
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Dict, List, Optional
from pydantic import BaseModel
from datetime import datetime

from modules.database import get_db
from modules.models import Ecosystem, Notification, NotificationPreference, User
from modules.api.auth import current_active_user
from modules.services.notification_service import NotificationService
from modules.utils.resource_reference import create_resource_reference

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


# ============================================================================
# Pydantic Models
# ============================================================================

class NotificationResponse(BaseModel):
    """Notification response model."""
    id: int
    user_id: Optional[int] = None
    agent_id: Optional[int] = None
    ecosystem_id: Optional[int] = None
    type: str
    category: str
    priority: str
    title: str
    message: str
    data: dict
    resource_refs: dict = {}
    action_url: Optional[str]
    action_buttons: List[dict]
    is_read: bool
    read_at: Optional[str]
    is_archived: bool
    created_at: str
    updated_at: Optional[str] = None
    group_key: Optional[str] = None
    group_count: Optional[int] = None
    
    class Config:
        from_attributes = True


class UnreadCountResponse(BaseModel):
    """Unread notification count."""
    count: int
    by_category: dict


class NotificationPreferenceInput(BaseModel):
    """Notification preference input."""
    in_app_enabled: bool = True
    email_enabled: bool = True
    push_enabled: bool = False
    sms_enabled: bool = False
    digest_mode: str = "immediate"  # immediate, hourly, daily


class NotificationPreferenceResponse(BaseModel):
    """Notification preference response."""
    category: str
    in_app_enabled: bool
    email_enabled: bool
    push_enabled: bool
    sms_enabled: bool
    digest_mode: str

    class Config:
        from_attributes = True


# Which notification channels the dispatcher (modules/services/notification_service.py)
# can actually DELIVER today. Kept in sync with that service:
#   in_app -> websocket (_deliver_in_app)              -- real sender
#   email  -> EmailService (_deliver_email / digest)   -- real sender
#   sms    -> phone_providers/Twilio (_deliver_sms)     -- real sender
#   push   -> NO transport yet (no WebPush/FCM/APNs)    -- dead toggle
# push_enabled is retained on the model for forward-compat, but surfaced as
# unavailable so the UI can disable/label it instead of implying working delivery.
DELIVERABLE_CHANNELS: Dict[str, bool] = {
    "in_app": True,
    "email": True,
    "sms": True,
    "push": False,
}


# ============================================================================
# Notification Endpoints
# ============================================================================

@router.get("", response_model=List[NotificationResponse])
async def list_notifications(
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    unread_only: bool = Query(False),
    category: Optional[str] = None,
    limit: int = Query(50, le=100),
    offset: int = Query(0),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    List notifications for current user.
    
    Filters:
    - unread_only: Only show unread notifications
    - category: Filter by category (system, agent, task, workflow, etc.)
    
    Pagination:
    - limit: Max 100 notifications (default 50)
    - offset: Skip N notifications
    """
    query = db.query(Notification).filter(
        Notification.user_id == user.id,
        Notification.ecosystem_id == ecosystem_id,
        Notification.is_archived == False  # Don't show archived
    )
    
    if unread_only:
        query = query.filter(Notification.is_read == False)
    
    if category:
        query = query.filter(Notification.category == category)
    
    notifications = query.order_by(
        Notification.updated_at.desc()
    ).offset(offset).limit(limit).all()

    # Resolve ecosystem slug once (used for resource reference urlPath generation)
    ecosystem_slug: Optional[str] = None
    try:
        eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if eco:
            ecosystem_slug = eco.slug
    except Exception:
        ecosystem_slug = None

    def _extract_context_ids(payload: dict) -> dict:
        """
        Extract related resource IDs from both the top-level data payload and grouped event snapshots.
        Returns a mapping like: {"conversation": 123, "task": "abc", "workflow": 9, "content": 55, ...}
        """
        data = payload.get("data") or {}
        ids: dict = {}

        # Top-level keys (common)
        key_map = {
            "conversation_id": "conversation",
            "task_id": "task",
            "workflow_id": "workflow",
            "content_id": "content",
            "memory_id": "memory",
            "requesting_agent_id": "requesting_agent",
            "agent_id": "agent",
            "user_id": "user",
        }
        for k, rt in key_map.items():
            if k in data and data.get(k) is not None:
                ids[rt] = data.get(k)

        # Grouped snapshots embed a small context bag at ev.context
        maybe_events = data.get("_group_events")
        if isinstance(maybe_events, list):
            # Prefer most recent context values
            for ev in reversed(maybe_events[-25:]):
                ctx = (ev or {}).get("context") or {}
                if not isinstance(ctx, dict):
                    continue
                for k, rt in key_map.items():
                    if rt in ids:
                        continue
                    if k in ctx and ctx.get(k) is not None:
                        ids[rt] = ctx.get(k)

        return ids

    enriched: List[NotificationResponse] = []
    for n in notifications:
        base = n.to_dict()

        # Start with deterministic IDs we already have
        refs: dict = {}

        # Add agent recipient as a resource ref (when present)
        if n.agent_id:
            agent_ref = create_resource_reference("agent", n.agent_id, db, ecosystem_slug=ecosystem_slug)
            if agent_ref:
                refs["agent"] = agent_ref.to_dict()

        # Extract additional contextual IDs and attach references
        ctx_ids = _extract_context_ids(base)
        for rt, rid in ctx_ids.items():
            if rt == "requesting_agent":
                # Use a dedicated ref key but same underlying type
                agent_ref = create_resource_reference("agent", rid, db, ecosystem_slug=ecosystem_slug)
                if agent_ref:
                    refs["requesting_agent"] = agent_ref.to_dict()
                continue

            if rt == "agent":
                agent_ref = create_resource_reference("agent", rid, db, ecosystem_slug=ecosystem_slug)
                if agent_ref:
                    refs["agent"] = agent_ref.to_dict()
                continue

            if rt in {"conversation", "task", "workflow", "content", "memory", "user"}:
                ref = create_resource_reference(rt, rid, db, ecosystem_slug=ecosystem_slug)
                if ref:
                    refs[rt] = ref.to_dict()

        # Ensure the API response includes resource_refs and grouping fields
        base["resource_refs"] = refs
        enriched.append(NotificationResponse(**base))

    return enriched


@router.get("/unread-count", response_model=UnreadCountResponse)
async def get_unread_count(
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get unread notification count for current user.
    
    Returns:
    - Total unread count
    - Breakdown by category
    """
    from sqlalchemy import func
    
    # Total unread count
    total_count = db.query(func.count(Notification.id)).filter(
        Notification.user_id == user.id,
        Notification.ecosystem_id == ecosystem_id,
        Notification.is_read == False,
        Notification.is_archived == False
    ).scalar()
    
    # Count by category
    category_counts = db.query(
        Notification.category,
        func.count(Notification.id).label('count')
    ).filter(
        Notification.user_id == user.id,
        Notification.ecosystem_id == ecosystem_id,
        Notification.is_read == False,
        Notification.is_archived == False
    ).group_by(Notification.category).all()
    
    by_category = {cat: count for cat, count in category_counts}
    
    return UnreadCountResponse(
        count=total_count or 0,
        by_category=by_category
    )


# ============================================================================
# Cross-ecosystem views (Sidebar "All my ecosystems" mode)
# ============================================================================
#
# The baseline /api/notifications endpoint is single-ecosystem — it's called
# by the per-tenant sidebar panel and reflects the ecosystem the user is
# currently in. These endpoints let the sidebar show a grouped view across
# every ecosystem the user is a member of, so "required decisions" and
# "reported feedback" surfaces don't get stranded inside the one ecosystem
# the user happens to be viewing.
#
# Design notes:
# - "Required decisions" / "Reported feedback" aren't separate tables; they
#   are preset filters layered over notification category + priority + type.
#   The presets live on the frontend and are passed in as the `preset` query
#   param here so the shape stays flexible.
# - Output is shape-compatible with the single-ecosystem NotificationResponse
#   but nested under per-ecosystem groups with counts, so the frontend can
#   render section headers + totals without extra round-trips.


class CrossEcosystemNotificationItem(BaseModel):
    """Compact per-notification payload inside an ecosystem group."""
    id: int
    ecosystem_id: int
    type: str
    category: str
    priority: str
    title: str
    message: str
    data: dict = {}
    resource_refs: dict = {}
    action_url: Optional[str] = None
    is_read: bool
    created_at: str
    updated_at: Optional[str] = None
    group_key: Optional[str] = None
    group_count: Optional[int] = 1


class CrossEcosystemGroup(BaseModel):
    """Per-ecosystem group payload."""
    ecosystem_id: int
    ecosystem_slug: str
    ecosystem_name: str
    brand_palette: Optional[dict] = None
    unread_count: int
    total_count: int
    items: List[CrossEcosystemNotificationItem]


class CrossEcosystemNotificationsResponse(BaseModel):
    """Grouped-by-ecosystem notifications response."""
    total_unread: int
    total_items: int
    ecosystem_count: int
    groups: List[CrossEcosystemGroup]


class EcosystemUnreadCountItem(BaseModel):
    ecosystem_id: int
    ecosystem_slug: str
    ecosystem_name: str
    unread_count: int
    by_category: dict


class CrossEcosystemUnreadCountResponse(BaseModel):
    total: int
    ecosystems: List[EcosystemUnreadCountItem]


# Presets translate user-facing intents into Notification filter predicates.
# Keys match the `preset` query param; values are applied as additional
# SQL conditions on top of user_id + is_archived=false scoping.
#
# The mapping is deliberately conservative — presets are additive rather
# than exclusive, so a notification can be both "required-decisions" and
# "reported-feedback" if it happens to meet both sets of criteria.
_NOTIFICATION_PRESETS: dict = {
    # Decisions the user is expected to make: approval requests, high/critical
    # priority task events, and explicit approval-category notifications.
    "required-decisions": {
        "categories": {"task", "collaboration", "workflow"},
        "priorities": {"high", "critical"},
        "type_prefixes": ("approval_", "decision_", "escalation_"),
    },
    # Items the user has reported or has been asked to respond to:
    # content-category notifications, feedback-shaped types.
    "reported-feedback": {
        "categories": {"content", "system", "conversation"},
        "priorities": None,  # no priority filter
        "type_prefixes": ("feedback_", "bug_", "report_"),
    },
}


def _apply_preset(query, preset: Optional[str]):
    """Layer a preset's filters onto a Notification query."""
    if not preset or preset not in _NOTIFICATION_PRESETS:
        return query

    from sqlalchemy import or_ as _or

    p = _NOTIFICATION_PRESETS[preset]
    conds = []
    if p["categories"]:
        conds.append(Notification.category.in_(list(p["categories"])))
    if p["priorities"]:
        conds.append(Notification.priority.in_(list(p["priorities"])))
    if p["type_prefixes"]:
        type_conds = [Notification.type.like(f"{prefix}%") for prefix in p["type_prefixes"]]
        if type_conds:
            conds.append(_or(*type_conds))
    if not conds:
        return query
    # OR across conds — any of the preset's matchers makes the notification qualify.
    return query.filter(_or(*conds))


@router.get("/cross-ecosystem", response_model=CrossEcosystemNotificationsResponse)
async def list_cross_ecosystem_notifications(
    unread_only: bool = Query(False, description="Only unread notifications"),
    category: Optional[str] = Query(None, description="Filter by category"),
    priority: Optional[str] = Query(None, description="Filter by priority"),
    preset: Optional[str] = Query(
        None,
        description="Named preset filter: required-decisions | reported-feedback",
    ),
    since_hours: Optional[int] = Query(
        None, ge=1, le=24 * 30,
        description="Only notifications updated within the last N hours",
    ),
    per_ecosystem_limit: int = Query(
        20, ge=1, le=100,
        description="Max notifications returned per ecosystem group",
    ),
    ecosystem_ids: Optional[str] = Query(
        None,
        description="Comma-separated list of ecosystem IDs to include. Defaults to all user ecosystems.",
    ),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    List notifications grouped by ecosystem, across every ecosystem the user
    is a member of. Designed for the sidebar's "All my ecosystems" mode.
    """
    from sqlalchemy import func as _func
    from modules.api.discover_helpers import get_user_ecosystem_ids

    # Resolve candidate ecosystem IDs
    all_user_eco_ids = get_user_ecosystem_ids(db, user.id)
    if ecosystem_ids:
        try:
            requested = {int(x.strip()) for x in ecosystem_ids.split(",") if x.strip()}
        except ValueError:
            raise HTTPException(status_code=400, detail="ecosystem_ids must be comma-separated integers")
        eco_ids = [eid for eid in all_user_eco_ids if eid in requested]
    else:
        eco_ids = list(all_user_eco_ids)

    if not eco_ids:
        return CrossEcosystemNotificationsResponse(
            total_unread=0, total_items=0, ecosystem_count=0, groups=[]
        )

    # Base query scoped to user + their ecosystems + not-archived
    base_query = db.query(Notification).filter(
        Notification.user_id == user.id,
        Notification.ecosystem_id.in_(eco_ids),
        Notification.is_archived == False,  # noqa: E712
    )
    if unread_only:
        base_query = base_query.filter(Notification.is_read == False)  # noqa: E712
    if category:
        base_query = base_query.filter(Notification.category == category)
    if priority:
        base_query = base_query.filter(Notification.priority == priority)
    if since_hours:
        cutoff = datetime.utcnow()
        from datetime import timedelta as _td
        cutoff = cutoff - _td(hours=since_hours)
        base_query = base_query.filter(Notification.updated_at >= cutoff)
    base_query = _apply_preset(base_query, preset)

    # Fetch per-ecosystem slices. Running N small queries (one per ecosystem)
    # is fine here because users are typically members of a small number of
    # ecosystems. Switching to a window function can come later if needed.
    ecosystems_by_id = {
        e.id: e
        for e in db.query(Ecosystem)
        .filter(Ecosystem.id.in_(eco_ids))
        .all()
    }

    groups: List[CrossEcosystemGroup] = []
    total_items = 0
    total_unread = 0

    for eco_id in eco_ids:
        eco = ecosystems_by_id.get(eco_id)
        if eco is None:
            continue

        eco_query = base_query.filter(Notification.ecosystem_id == eco_id)
        total_in_eco = eco_query.count()
        if total_in_eco == 0:
            continue

        unread_in_eco = eco_query.filter(Notification.is_read == False).count()  # noqa: E712
        items_rows = (
            eco_query.order_by(Notification.updated_at.desc())
            .limit(per_ecosystem_limit)
            .all()
        )

        # Build lightweight items (no resource_refs enrichment here — keep the
        # cross-ecosystem view fast; consumers can call the single-ecosystem
        # endpoint for full enrichment when drilling in).
        items: List[CrossEcosystemNotificationItem] = []
        for n in items_rows:
            d = n.to_dict()
            items.append(CrossEcosystemNotificationItem(
                id=d["id"],
                ecosystem_id=eco_id,
                type=d["type"],
                category=d["category"],
                priority=d["priority"],
                title=d["title"],
                message=d["message"],
                data=d.get("data") or {},
                resource_refs={},  # intentionally empty in grouped view
                action_url=d.get("action_url"),
                is_read=d["is_read"],
                created_at=d["created_at"],
                updated_at=d.get("updated_at"),
                group_key=d.get("group_key"),
                group_count=d.get("group_count") or 1,
            ))

        # Brand palette — pull from ecosystem.settings if present
        brand_palette = None
        try:
            settings = getattr(eco, "settings", None) or {}
            if isinstance(settings, dict):
                brand_palette = settings.get("brand_palette")
        except Exception:
            brand_palette = None

        groups.append(CrossEcosystemGroup(
            ecosystem_id=eco_id,
            ecosystem_slug=eco.slug,
            ecosystem_name=eco.name,
            brand_palette=brand_palette,
            unread_count=unread_in_eco,
            total_count=total_in_eco,
            items=items,
        ))

        total_items += len(items)
        total_unread += unread_in_eco

    # Sort groups: ecosystems with unread first (desc by unread), then by total
    groups.sort(key=lambda g: (-g.unread_count, -g.total_count, g.ecosystem_slug))

    return CrossEcosystemNotificationsResponse(
        total_unread=total_unread,
        total_items=total_items,
        ecosystem_count=len(groups),
        groups=groups,
    )


@router.get("/unread-count/cross-ecosystem", response_model=CrossEcosystemUnreadCountResponse)
async def get_cross_ecosystem_unread_count(
    preset: Optional[str] = Query(None, description="Named preset filter"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Per-ecosystem unread count across all of the user's ecosystems.
    Cheap query — suitable for the sidebar bell dot and count badges.
    """
    from sqlalchemy import func as _func
    from modules.api.discover_helpers import get_user_ecosystem_ids

    eco_ids = get_user_ecosystem_ids(db, user.id)
    if not eco_ids:
        return CrossEcosystemUnreadCountResponse(total=0, ecosystems=[])

    base_query = db.query(
        Notification.ecosystem_id,
        Notification.category,
        _func.count(Notification.id).label("count"),
    ).filter(
        Notification.user_id == user.id,
        Notification.ecosystem_id.in_(eco_ids),
        Notification.is_read == False,  # noqa: E712
        Notification.is_archived == False,  # noqa: E712
    )
    base_query = _apply_preset(base_query, preset)
    rows = base_query.group_by(Notification.ecosystem_id, Notification.category).all()

    # Aggregate per ecosystem
    per_eco: dict = {}
    total = 0
    for eco_id, cat, cnt in rows:
        entry = per_eco.setdefault(eco_id, {"total": 0, "by_category": {}})
        entry["total"] += cnt
        entry["by_category"][cat] = entry["by_category"].get(cat, 0) + cnt
        total += cnt

    # Hydrate ecosystem slug/name
    ecosystems = db.query(Ecosystem).filter(Ecosystem.id.in_(list(per_eco.keys()))).all()
    items: List[EcosystemUnreadCountItem] = []
    for e in ecosystems:
        agg = per_eco.get(e.id, {"total": 0, "by_category": {}})
        items.append(EcosystemUnreadCountItem(
            ecosystem_id=e.id,
            ecosystem_slug=e.slug,
            ecosystem_name=e.name,
            unread_count=agg["total"],
            by_category=agg["by_category"],
        ))
    items.sort(key=lambda i: (-i.unread_count, i.ecosystem_slug))
    return CrossEcosystemUnreadCountResponse(total=total, ecosystems=items)


@router.post("/{notification_id}/read")
async def mark_as_read(
    notification_id: int,
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """Mark notification as read."""
    service = NotificationService(db, ecosystem_id)
    await service.mark_as_read(notification_id, user.id)
    return {"status": "read", "notification_id": notification_id}


@router.post("/read-all")
async def mark_all_as_read(
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """Mark all notifications as read for current user."""
    service = NotificationService(db, ecosystem_id)
    await service.mark_all_as_read(user.id, ecosystem_id)
    return {"status": "all_read"}


@router.delete("/{notification_id}")
async def archive_notification(
    notification_id: int,
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Archive notification (soft delete).
    Archived notifications don't appear in normal queries.
    """
    service = NotificationService(db, ecosystem_id)
    await service.archive_notification(notification_id, user.id)
    return {"status": "archived", "notification_id": notification_id}


# ============================================================================
# Preference Endpoints
# ============================================================================

@router.get("/preferences")
async def get_preferences(
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get notification preferences for all categories.
    
    Returns:
    - Dictionary mapping category to preferences
    - Categories: system, agent, task, workflow, conversation, content, collaboration
    """
    prefs = db.query(NotificationPreference).filter(
        NotificationPreference.user_id == user.id,
        NotificationPreference.ecosystem_id == ecosystem_id
    ).all()
    
    result = {}
    for pref in prefs:
        result[pref.category] = NotificationPreferenceResponse(
            category=pref.category,
            in_app_enabled=pref.in_app_enabled,
            email_enabled=pref.email_enabled,
            push_enabled=pref.push_enabled,
            sms_enabled=pref.sms_enabled,
            digest_mode=pref.digest_mode
        )
    
    return result


@router.get("/preferences/capabilities")
async def get_channel_capabilities(
    user: User = Depends(current_active_user),
):
    """Which delivery channels the platform can actually send today.

    Lets the preferences UI disable/label toggles whose transport isn't wired
    (currently: push) instead of presenting an on-switch that silently drops.
    """
    return {"deliverable_channels": DELIVERABLE_CHANNELS}


@router.put("/preferences/{category}")
async def update_preferences(
    category: str,
    preferences: NotificationPreferenceInput,
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Update notification preferences for a specific category.
    
    Categories:
    - system: System notifications (quota warnings, maintenance)
    - agent: Agent notifications (escalations, mentions)
    - task: Task notifications (completion, failure)
    - workflow: Workflow notifications (execution lifecycle)
    - conversation: Conversation notifications (new messages, mentions)
    - content: Content notifications (processing, sharing)
    - collaboration: Collaboration notifications (invites, role changes)
    """
    # Validate category
    valid_categories = [
        "system", "agent", "task", "workflow", 
        "conversation", "content", "collaboration"
    ]
    if category not in valid_categories:
        raise HTTPException(
            status_code=400, 
            detail=f"Invalid category. Must be one of: {', '.join(valid_categories)}"
        )
    
    # Validate digest_mode
    valid_digest_modes = ["immediate", "hourly", "daily"]
    if preferences.digest_mode not in valid_digest_modes:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid digest_mode. Must be one of: {', '.join(valid_digest_modes)}"
        )
    
    # Find or create preference
    pref = db.query(NotificationPreference).filter(
        NotificationPreference.user_id == user.id,
        NotificationPreference.ecosystem_id == ecosystem_id,
        NotificationPreference.category == category
    ).first()
    
    if not pref:
        pref = NotificationPreference(
            user_id=user.id,
            ecosystem_id=ecosystem_id,
            category=category
        )
        db.add(pref)
    
    # Update preferences
    pref.in_app_enabled = preferences.in_app_enabled
    pref.email_enabled = preferences.email_enabled
    pref.push_enabled = preferences.push_enabled
    pref.sms_enabled = preferences.sms_enabled
    pref.digest_mode = preferences.digest_mode
    
    db.commit()
    db.refresh(pref)
    
    return NotificationPreferenceResponse(
        category=pref.category,
        in_app_enabled=pref.in_app_enabled,
        email_enabled=pref.email_enabled,
        push_enabled=pref.push_enabled,
        sms_enabled=pref.sms_enabled,
        digest_mode=pref.digest_mode
    )


@router.post("/preferences/reset")
async def reset_preferences(
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Reset all notification preferences to defaults.
    
    Defaults:
    - in_app_enabled: True
    - email_enabled: True
    - push_enabled: False
    - sms_enabled: False
    - digest_mode: immediate
    """
    # Delete all existing preferences for this user/ecosystem
    db.query(NotificationPreference).filter(
        NotificationPreference.user_id == user.id,
        NotificationPreference.ecosystem_id == ecosystem_id
    ).delete()
    
    db.commit()
    
    return {"status": "reset", "message": "All preferences reset to defaults"}


# ============================================================================
# Approval Preferences Endpoints
# ============================================================================

class ApprovalPreferenceInput(BaseModel):
    """Input model for approval preferences."""
    toast_enabled: bool = True
    toast_urgency_threshold: str = "high"  # all, high, critical, none
    toast_max_visible: int = 4
    toast_position: str = "top-right"  # top-right, top-left, bottom-right, bottom-left
    auto_dismiss_low_seconds: Optional[int] = 30
    auto_dismiss_normal_seconds: Optional[int] = 60
    auto_dismiss_high_seconds: Optional[int] = None
    auto_dismiss_critical_seconds: Optional[int] = None
    sound_enabled: bool = False
    sound_urgency_threshold: str = "critical"  # all, high, critical, none
    show_in_chat_artifact: bool = True


class ApprovalPreferenceResponse(BaseModel):
    """Response model for approval preferences."""
    id: int
    user_id: int
    ecosystem_id: int
    toast_enabled: bool
    toast_urgency_threshold: str
    toast_max_visible: int
    toast_position: str
    auto_dismiss_low_seconds: Optional[int]
    auto_dismiss_normal_seconds: Optional[int]
    auto_dismiss_high_seconds: Optional[int]
    auto_dismiss_critical_seconds: Optional[int]
    sound_enabled: bool
    sound_urgency_threshold: str
    show_in_chat_artifact: bool
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    class Config:
        from_attributes = True


# Default approval preferences (used when no record exists)
DEFAULT_APPROVAL_PREFERENCES = {
    "toast_enabled": True,
    "toast_urgency_threshold": "high",
    "toast_max_visible": 4,
    "toast_position": "top-right",
    "auto_dismiss_low_seconds": 30,
    "auto_dismiss_normal_seconds": 60,
    "auto_dismiss_high_seconds": None,
    "auto_dismiss_critical_seconds": None,
    "sound_enabled": False,
    "sound_urgency_threshold": "critical",
    "show_in_chat_artifact": True,
}


@router.get("/approval-preferences", response_model=ApprovalPreferenceResponse)
async def get_approval_preferences(
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get approval notification preferences for current user.

    Returns cascaded defaults if no user preferences have been set.
    Cascading order: User preferences → Ecosystem settings → Admin ecosystem → Hardcoded defaults.

    Settings control:
    - Toast display (enabled, urgency threshold, position, max visible)
    - Auto-dismiss timing per urgency level
    - Sound alerts
    - In-chat artifact display
    """
    from modules.models import ApprovalPreference
    from modules.cascading_config import CascadingConfigManager

    pref = db.query(ApprovalPreference).filter(
        ApprovalPreference.user_id == user.id,
        ApprovalPreference.ecosystem_id == ecosystem_id
    ).first()

    if pref:
        return ApprovalPreferenceResponse(
            id=pref.id,
            user_id=pref.user_id,
            ecosystem_id=pref.ecosystem_id,
            toast_enabled=pref.toast_enabled,
            toast_urgency_threshold=pref.toast_urgency_threshold,
            toast_max_visible=pref.toast_max_visible,
            toast_position=pref.toast_position,
            auto_dismiss_low_seconds=pref.auto_dismiss_low_seconds,
            auto_dismiss_normal_seconds=pref.auto_dismiss_normal_seconds,
            auto_dismiss_high_seconds=pref.auto_dismiss_high_seconds,
            auto_dismiss_critical_seconds=pref.auto_dismiss_critical_seconds,
            sound_enabled=pref.sound_enabled,
            sound_urgency_threshold=pref.sound_urgency_threshold,
            show_in_chat_artifact=pref.show_in_chat_artifact,
            created_at=pref.created_at.isoformat() if pref.created_at else None,
            updated_at=pref.updated_at.isoformat() if pref.updated_at else None,
        )

    # Get cascaded defaults from ecosystem → admin → hardcoded
    try:
        config_manager = CascadingConfigManager(db)
        defaults, source, _ = config_manager.get_approval_preferences_config(ecosystem_id)
    except Exception:
        # Fallback to hardcoded defaults if cascading fails
        defaults = DEFAULT_APPROVAL_PREFERENCES

    return ApprovalPreferenceResponse(
        id=0,
        user_id=user.id,
        ecosystem_id=ecosystem_id,
        **defaults,
    )


@router.put("/approval-preferences", response_model=ApprovalPreferenceResponse)
async def update_approval_preferences(
    preferences: ApprovalPreferenceInput,
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Update approval notification preferences.

    Creates new record if none exists, otherwise updates existing.

    Validation:
    - toast_urgency_threshold: all, high, critical, none
    - toast_position: top-right, top-left, bottom-right, bottom-left
    - sound_urgency_threshold: all, high, critical, none
    - auto_dismiss_*_seconds: null for no auto-dismiss, or positive integer
    """
    from modules.models import ApprovalPreference

    # Validate urgency threshold values
    valid_thresholds = ["all", "high", "critical", "none"]
    if preferences.toast_urgency_threshold not in valid_thresholds:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid toast_urgency_threshold. Must be one of: {', '.join(valid_thresholds)}"
        )
    if preferences.sound_urgency_threshold not in valid_thresholds:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid sound_urgency_threshold. Must be one of: {', '.join(valid_thresholds)}"
        )

    # Validate position
    valid_positions = ["top-right", "top-left", "bottom-right", "bottom-left"]
    if preferences.toast_position not in valid_positions:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid toast_position. Must be one of: {', '.join(valid_positions)}"
        )

    # Validate max visible
    if preferences.toast_max_visible < 1 or preferences.toast_max_visible > 10:
        raise HTTPException(
            status_code=400,
            detail="toast_max_visible must be between 1 and 10"
        )

    # Validate auto-dismiss values
    for field in ['auto_dismiss_low_seconds', 'auto_dismiss_normal_seconds',
                  'auto_dismiss_high_seconds', 'auto_dismiss_critical_seconds']:
        value = getattr(preferences, field)
        if value is not None and (value < 5 or value > 600):
            raise HTTPException(
                status_code=400,
                detail=f"{field} must be between 5 and 600 seconds, or null for no auto-dismiss"
            )

    # Find or create preference
    pref = db.query(ApprovalPreference).filter(
        ApprovalPreference.user_id == user.id,
        ApprovalPreference.ecosystem_id == ecosystem_id
    ).first()

    if not pref:
        pref = ApprovalPreference(
            user_id=user.id,
            ecosystem_id=ecosystem_id
        )
        db.add(pref)

    # Update all fields
    pref.toast_enabled = preferences.toast_enabled
    pref.toast_urgency_threshold = preferences.toast_urgency_threshold
    pref.toast_max_visible = preferences.toast_max_visible
    pref.toast_position = preferences.toast_position
    pref.auto_dismiss_low_seconds = preferences.auto_dismiss_low_seconds
    pref.auto_dismiss_normal_seconds = preferences.auto_dismiss_normal_seconds
    pref.auto_dismiss_high_seconds = preferences.auto_dismiss_high_seconds
    pref.auto_dismiss_critical_seconds = preferences.auto_dismiss_critical_seconds
    pref.sound_enabled = preferences.sound_enabled
    pref.sound_urgency_threshold = preferences.sound_urgency_threshold
    pref.show_in_chat_artifact = preferences.show_in_chat_artifact

    db.commit()
    db.refresh(pref)

    return ApprovalPreferenceResponse(
        id=pref.id,
        user_id=pref.user_id,
        ecosystem_id=pref.ecosystem_id,
        toast_enabled=pref.toast_enabled,
        toast_urgency_threshold=pref.toast_urgency_threshold,
        toast_max_visible=pref.toast_max_visible,
        toast_position=pref.toast_position,
        auto_dismiss_low_seconds=pref.auto_dismiss_low_seconds,
        auto_dismiss_normal_seconds=pref.auto_dismiss_normal_seconds,
        auto_dismiss_high_seconds=pref.auto_dismiss_high_seconds,
        auto_dismiss_critical_seconds=pref.auto_dismiss_critical_seconds,
        sound_enabled=pref.sound_enabled,
        sound_urgency_threshold=pref.sound_urgency_threshold,
        show_in_chat_artifact=pref.show_in_chat_artifact,
        created_at=pref.created_at.isoformat() if pref.created_at else None,
        updated_at=pref.updated_at.isoformat() if pref.updated_at else None,
    )


@router.post("/approval-preferences/reset")
async def reset_approval_preferences(
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Reset approval preferences to defaults.

    Deletes the user's custom preferences, causing the system to use defaults.
    """
    from modules.models import ApprovalPreference

    db.query(ApprovalPreference).filter(
        ApprovalPreference.user_id == user.id,
        ApprovalPreference.ecosystem_id == ecosystem_id
    ).delete()

    db.commit()

    return {"status": "reset", "message": "Approval preferences reset to defaults"}


# ============================================================================
# Test Endpoint (Development Only)
# ============================================================================

class TestApprovalRequest(BaseModel):
    """Request model for test approval notification."""
    urgency: str = "critical"  # low, normal, high, critical
    user_id: Optional[int] = None  # Target user, defaults to current user


@router.post("/test/approval")
async def create_test_approval(
    request: TestApprovalRequest,
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Create a test approval notification for UI testing.

    This endpoint runs in the API server process, so it uses the correct
    WebSocket manager instance with active browser connections.

    Development only - should be disabled in production.
    """
    from datetime import timedelta, timezone
    from modules.models import Agent

    target_user_id = request.user_id or user.id

    # Find an agent to be the requester
    agent = db.query(Agent).filter(
        Agent.ecosystem_id == ecosystem_id,
        Agent.enabled == True
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="No active agent found in ecosystem")

    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)

    notification_service = NotificationService(db, ecosystem_id)

    notification = await notification_service.create_notification(
        user_id=target_user_id,
        agent_id=agent.id,
        notification_type="approval_request",
        title=f"[TEST] Approval Required: {agent.name}",
        message=f"Test approval request with {request.urgency} urgency. Created at {datetime.now().strftime('%H:%M:%S')}.",
        priority=request.urgency,
        data={
            "from_agent_id": agent.id,
            "from_agent_name": agent.name,
            "requires_response": True,
            "approval_status": "pending",
            "expires_at": expires_at.isoformat(),
            "urgency": request.urgency,
            "context_summary": "This is a test approval request for UI testing.",
            "thread_id": f"test-thread-{datetime.now().timestamp()}",
            "conversation_id": None,
        },
        action_buttons=[
            {"label": "Approve", "action": "approve", "value": "test-thread", "style": "primary"},
            {"label": "Deny", "action": "deny", "value": "test-thread", "style": "danger"},
        ],
    )

    db.commit()

    return {
        "status": "created",
        "notification_id": notification.id,
        "target_user_id": target_user_id,
        "urgency": request.urgency,
        "message": "Notification created and sent via WebSocket"
    }

