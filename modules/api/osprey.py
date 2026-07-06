"""
Osprey policy integration API.

Admin/superuser endpoints for configuration, bundles, verdicts, actions, replay, and health.
Internal service endpoint for verdict ingest bridge.
"""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_admin_or_superuser
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.api.internal_auth import verify_internal_jwt_with_scope
from modules.database import get_db
from modules.models import (
    MCPDiscoveredTool,
    OspreyActionExecution,
    OspreyIntegrationConfig,
    OspreyPolicyBundle,
    OspreyVerdict,
    User,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/osprey", tags=["osprey"])
internal_router = APIRouter(prefix="/api/osprey/internal", tags=["osprey-internal"])


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------

class ConfigResponse(BaseModel):
    id: Optional[int] = None
    ecosystem_id: int
    enabled: bool = False
    mode: str = "disabled"
    inline_action_types: List[str] = []
    fail_open: bool = True
    policy_bundle_id: Optional[int] = None


class ConfigUpdateRequest(BaseModel):
    enabled: Optional[bool] = None
    mode: Optional[str] = None
    inline_action_types: Optional[List[str]] = None
    fail_open: Optional[bool] = None


class VerdictIngestRequest(BaseModel):
    payload: Dict[str, Any]


class HealthResponse(BaseModel):
    transport_healthy: bool
    outbox_pending: int
    verdict_count_24h: int


# ---------------------------------------------------------------------------
# Admin endpoints
# ---------------------------------------------------------------------------

@router.get("/config", response_model=ConfigResponse)
async def get_config(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    row = db.query(OspreyIntegrationConfig).filter(OspreyIntegrationConfig.ecosystem_id == ecosystem_id).first()
    if not row:
        return ConfigResponse(ecosystem_id=ecosystem_id)
    return ConfigResponse(
        id=row.id,
        ecosystem_id=row.ecosystem_id,
        enabled=row.enabled,
        mode=row.mode,
        inline_action_types=row.inline_action_types or [],
        fail_open=row.fail_open,
        policy_bundle_id=row.policy_bundle_id,
    )


@router.put("/config", response_model=ConfigResponse)
async def update_config(
    body: ConfigUpdateRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    valid_modes = {"disabled", "observe", "enforce_selected", "enforce_full"}
    if body.mode and body.mode not in valid_modes:
        raise HTTPException(status_code=400, detail=f"Invalid mode. Must be one of: {sorted(valid_modes)}")

    row = db.query(OspreyIntegrationConfig).filter(OspreyIntegrationConfig.ecosystem_id == ecosystem_id).first()
    if not row:
        row = OspreyIntegrationConfig(ecosystem_id=ecosystem_id)
        db.add(row)

    if body.enabled is not None:
        row.enabled = body.enabled
    if body.mode is not None:
        row.mode = body.mode
    if body.inline_action_types is not None:
        row.inline_action_types = body.inline_action_types
    if body.fail_open is not None:
        row.fail_open = body.fail_open

    db.commit()
    db.refresh(row)
    return ConfigResponse(
        id=row.id,
        ecosystem_id=row.ecosystem_id,
        enabled=row.enabled,
        mode=row.mode,
        inline_action_types=row.inline_action_types or [],
        fail_open=row.fail_open,
        policy_bundle_id=row.policy_bundle_id,
    )


@router.get("/policy-bundles")
async def list_policy_bundles(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    bundles = (
        db.query(OspreyPolicyBundle)
        .filter(OspreyPolicyBundle.ecosystem_id == ecosystem_id)
        .order_by(OspreyPolicyBundle.created_at.desc())
        .all()
    )
    return [
        {
            "id": b.id,
            "bundle_version": b.bundle_version,
            "status": b.status,
            "checksum": b.checksum,
            "activated_at": b.activated_at.isoformat() if b.activated_at else None,
            "created_at": b.created_at.isoformat() if b.created_at else None,
        }
        for b in bundles
    ]


@router.post("/policy-bundles/activate")
async def activate_policy_bundle(
    bundle_id: int = Query(...),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    bundle = db.query(OspreyPolicyBundle).filter(
        OspreyPolicyBundle.id == bundle_id,
        OspreyPolicyBundle.ecosystem_id == ecosystem_id,
    ).first()
    if not bundle:
        raise HTTPException(status_code=404, detail="Policy bundle not found")

    from datetime import datetime, timezone
    old_active = db.query(OspreyPolicyBundle).filter(
        OspreyPolicyBundle.ecosystem_id == ecosystem_id,
        OspreyPolicyBundle.status == "active",
    ).all()
    for ob in old_active:
        ob.status = "deprecated"

    bundle.status = "active"
    bundle.activated_at = datetime.now(timezone.utc)
    bundle.activated_by = user.id

    config = db.query(OspreyIntegrationConfig).filter(OspreyIntegrationConfig.ecosystem_id == ecosystem_id).first()
    if config:
        config.policy_bundle_id = bundle.id

    db.commit()
    return {"success": True, "bundle_id": bundle.id, "status": "active"}


@router.get("/verdicts")
async def list_verdicts(
    limit: int = Query(50, ge=1, le=200),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    rows = (
        db.query(OspreyVerdict)
        .filter(OspreyVerdict.ecosystem_id == ecosystem_id)
        .order_by(OspreyVerdict.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "verdict_id": r.verdict_id,
            "event_id": r.event_id,
            "outcome": r.outcome,
            "severity": r.severity,
            "applied": r.applied,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.get("/action-executions")
async def list_action_executions(
    limit: int = Query(50, ge=1, le=200),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    rows = (
        db.query(OspreyActionExecution)
        .filter(OspreyActionExecution.ecosystem_id == ecosystem_id)
        .order_by(OspreyActionExecution.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "verdict_id": r.verdict_id,
            "action_type": r.action_type,
            "target_type": r.target_type,
            "target_id": r.target_id,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/replay")
async def trigger_replay(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    from modules.tasks.osprey_tasks import replay_events
    result = replay_events.apply_async(args=[ecosystem_id], queue="low_priority")
    return {"success": True, "celery_task_id": result.id}


@router.get("/health", response_model=HealthResponse)
async def get_health(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    from modules.integrations.osprey.health_service import HealthService
    svc = HealthService(db)
    return svc.get_health(ecosystem_id)


@router.get("/tool-risk-map")
async def get_tool_risk_map(
    limit: int = Query(200, ge=1, le=1000),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Return Osprey risk classification for MCP-discovered tools.

    This endpoint helps platform agents/operators validate which tools are in
    high-risk classes before switching mode to enforce_selected.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    from modules.integrations.osprey.tool_risk_registry import classify_tool_for_osprey, to_action_classification

    discovered = (
        db.query(MCPDiscoveredTool.tool_name)
        .filter(MCPDiscoveredTool.enabled == True)
        .order_by(MCPDiscoveredTool.tool_name.asc())
        .limit(limit)
        .all()
    )
    tool_names = [row[0] for row in discovered if row and row[0]]

    classified = []
    for name in tool_names:
        risk = classify_tool_for_osprey(db, ecosystem_id, name)
        classified.append(
            {
                "tool_name": name,
                "risk_level": risk.risk_level,
                "side_effecting": risk.is_side_effecting,
                "action_type": to_action_classification(risk),
                "source": risk.source,
            }
        )

    high_risk = [item for item in classified if item["risk_level"] in {"high", "critical"}]
    return {
        "ecosystem_id": ecosystem_id,
        "count": len(classified),
        "high_risk_count": len(high_risk),
        "tools": classified,
    }


# ---------------------------------------------------------------------------
# Internal verdict bridge
# ---------------------------------------------------------------------------

@internal_router.post("/verdicts")
async def ingest_verdict(
    body: VerdictIngestRequest,
    db: Session = Depends(get_db),
    _auth=Depends(verify_internal_jwt_with_scope("osprey:verdict:write")),
):
    from modules.integrations.osprey.consumer import Consumer
    consumer = Consumer(db)
    row, error = consumer.ingest(body.payload)
    if error:
        raise HTTPException(status_code=422, detail=error)
    db.commit()
    return {"success": True, "verdict_id": row.verdict_id if row else None}
