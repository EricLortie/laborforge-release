"""Operating Modes API (Capability A / A9, read surface).

Read-only listing + detail for operating modes — the management UI's primary
view (operators see each mode and exactly what it scopes an agent to). Authoring
goes through the package / bulk-apply path (the entity-service write-spine); this
router is intentionally read-only for now.

Visibility: an ecosystem sees its own modes plus cascading system modes
(owner_ecosystem_id IS NULL).
"""

import logging
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.models import Agent, OperatingMode, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/operating-modes", tags=["operating-modes"])


def _serialize(m: OperatingMode) -> Dict[str, Any]:
    tool_policy = m.tool_policy or {}
    allowed = tool_policy.get("allowed_tools") or []
    return {
        "id": m.id,
        "slug": m.slug,
        "display_name": m.display_name,
        "description": m.description,
        "category": m.category,
        "enforcement": m.enforcement,
        "visibility": m.visibility,
        "assignability": m.assignability,
        "owner_ecosystem_id": m.owner_ecosystem_id,
        "is_system": m.owner_ecosystem_id is None,
        "is_published": m.is_published,
        "icon_url": m.icon_url,
        "prompt_addition": m.prompt_addition,
        "tool_policy": tool_policy,
        "capability_policy": m.capability_policy or {},
        "job_policy": m.job_policy or {},
        "workflow_policy": m.workflow_policy or {},
        "skill_slugs": m.skill_slugs or [],
        "model_tier": m.model_tier,
        "allowed_tool_count": len(allowed) if isinstance(allowed, list) else 0,
        "created_at": m.created_at.isoformat() if m.created_at else None,
        "updated_at": m.updated_at.isoformat() if m.updated_at else None,
    }


@router.get("")
def list_operating_modes(
    include_system: bool = Query(True, description="Include cascading system modes"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> Dict[str, Any]:
    """List operating modes visible to the current ecosystem: this ecosystem's
    own modes plus (by default) cascading system modes. System modes are listed
    first, then alphabetically by slug."""
    q = db.query(OperatingMode)
    if include_system:
        q = q.filter(
            or_(
                OperatingMode.owner_ecosystem_id == ecosystem_id,
                OperatingMode.owner_ecosystem_id.is_(None),
            )
        )
    else:
        q = q.filter(OperatingMode.owner_ecosystem_id == ecosystem_id)
    modes = q.order_by(
        OperatingMode.owner_ecosystem_id.is_(None).desc(), OperatingMode.slug
    ).all()
    return {"operating_modes": [_serialize(m) for m in modes], "total": len(modes)}


@router.get("/{slug}")
def get_operating_mode(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> Dict[str, Any]:
    """Get one operating mode by slug — the current ecosystem's override first,
    then the cascading system mode."""
    m = (
        db.query(OperatingMode)
        .filter(OperatingMode.slug == slug, OperatingMode.owner_ecosystem_id == ecosystem_id)
        .first()
        or db.query(OperatingMode)
        .filter(OperatingMode.slug == slug, OperatingMode.owner_ecosystem_id.is_(None))
        .first()
    )
    if not m:
        raise HTTPException(status_code=404, detail=f"Operating mode '{slug}' not found")
    return _serialize(m)


class AgentLockdownRequest(BaseModel):
    """Lock an agent to read-only investigate mode, or lift it (Capability A / C-3)."""
    agent_id: int = Field(..., description="The agent to lock down or lift.")
    action: str = Field(..., description="'lock' or 'lift'")
    reason: str = Field("", description="Why (recorded for audit). Used on 'lock'.")


@router.post("/agent-lockdown")
async def set_agent_mode_lockdown(
    body: AgentLockdownRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> Dict[str, Any]:
    """Lock an agent to a pinned read-only mode (incident lockdown), or lift it (C-3).

    Lockdown rewrites the agent's ``mode_policy`` so it boots into ``investigate`` and
    cannot leave it — read-only, but interactive chat still works (it does NOT disable
    the agent or pause ``activity_control``). The prior policy is snapshotted so a lift
    restores it. **Superuser-gated** (platform incident response). Applies from the
    agent's next turn.
    """
    if not getattr(user, "is_superuser", False):
        raise HTTPException(
            status_code=403,
            detail="Operating-mode lockdown requires a platform operator (superuser).",
        )
    action = (body.action or "").strip().lower()
    if action not in ("lock", "lift"):
        raise HTTPException(status_code=400, detail="action must be 'lock' or 'lift'")
    agent = db.query(Agent).filter(Agent.id == body.agent_id).first()
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")

    from modules.conversations.mode_lockdown import lockdown_agent_mode, lift_agent_lockdown

    if action == "lock":
        result = lockdown_agent_mode(db, agent, reason=body.reason or f"operator lockdown by user {user.id}")
    else:
        result = lift_agent_lockdown(db, agent)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error") or "Lockdown operation failed")

    try:  # durable monitoring event (best-effort; never blocks the response)
        from modules.monitoring import emit_agent_event, MonitoringEventType

        ev = (
            MonitoringEventType.AGENT_MODE_LOCKED
            if action == "lock"
            else MonitoringEventType.AGENT_MODE_LOCKDOWN_LIFTED
        )
        if getattr(agent, "ecosystem_id", None) is not None:
            await emit_agent_event(ev, agent_id=int(agent.id), ecosystem_id=int(agent.ecosystem_id))
    except Exception:
        logger.debug("mode-lockdown event emit failed (non-fatal)", exc_info=True)

    return {
        "success": True,
        "agent_id": agent.id,
        "action": action,
        "message": result.get("message", "Lockdown updated."),
    }
