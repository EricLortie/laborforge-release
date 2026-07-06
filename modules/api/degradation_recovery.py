"""
Manual degradation recovery API.

After a root cause is fixed (e.g. summarization bug), the rolling metric window can
still keep ecosystems/platform marked degraded. Superusers can clear **stale**
degradation state here so capability gates match reality.

This does not fabricate successful workflow runs; it only resets DegradationState
rows via the same DegradationActionService path used for normal recovery.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.database import get_db
from modules.models import DegradationState, User
from modules.services.degradation_action_service import DegradationActionService
from modules.services.degradation_thresholds import DegradationScope

logger = logging.getLogger(__name__)

router = APIRouter(tags=["degradation-recovery"])


class ManualRecoverRequest(BaseModel):
    """Request to clear degradation state after incident resolution."""

    reason: str = Field(
        ...,
        min_length=3,
        max_length=2000,
        description="Why recovery is safe now (e.g. bug fix deployed, provider credits restored).",
    )
    ecosystem_ids: Optional[List[int]] = Field(
        default=None,
        description="Specific ecosystem IDs to recover. Ignored if recover_all_degraded_ecosystems is true.",
    )
    recover_all_degraded_ecosystems: bool = Field(
        default=False,
        description="Recover every ecosystem with status degraded or disabled.",
    )
    recover_platform: bool = Field(
        default=True,
        description="Also recover platform-scope degradation (entity_id null), if present.",
    )


class RecoverItemResult(BaseModel):
    scope: str
    entity_id: Optional[int]
    ok: bool
    detail: Optional[str] = None


class ManualRecoverResponse(BaseModel):
    results: List[RecoverItemResult]
    message: str


def _require_superuser(user: User) -> None:
    if not getattr(user, "is_superuser", False):
        raise HTTPException(
            status_code=403,
            detail="Superuser access required for manual degradation recovery",
        )


@router.post("/manual-recover", response_model=ManualRecoverResponse)
async def manual_recover_degradation(
    body: ManualRecoverRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Clear stale degradation state after the underlying issue is resolved.

    Typical use: code fix shipped but rolling workflow-failure metrics have not yet
    aged out; platform stays degraded and blocks capabilities. This applies the
    canonical recovery path (DegradationActionService.manual_recover).

    **Superuser only.**
    """
    _require_superuser(user)

    service = DegradationActionService(db)
    results: List[RecoverItemResult] = []

    target_ecosystem_ids: List[int] = []
    if body.recover_all_degraded_ecosystems:
        rows = (
            db.query(DegradationState.entity_id)
            .filter(
                DegradationState.scope == DegradationScope.ECOSYSTEM.value,
                DegradationState.status.in_(["degraded", "disabled"]),
                DegradationState.entity_id.isnot(None),
            )
            .distinct()
            .all()
        )
        target_ecosystem_ids = sorted({int(r[0]) for r in rows if r[0] is not None})
    elif body.ecosystem_ids is not None:
        target_ecosystem_ids = sorted({int(x) for x in body.ecosystem_ids})
    elif not body.recover_platform:
        raise HTTPException(
            status_code=400,
            detail="Specify ecosystem_ids, set recover_all_degraded_ecosystems=true, or recover_platform=true",
        )

    for eid in target_ecosystem_ids:
        try:
            res = await service.manual_recover(
                scope=DegradationScope.ECOSYSTEM,
                entity_id=eid,
                actor_id=user.id,
            )
            if res.success and res.state:
                results.append(
                    RecoverItemResult(
                        scope="ecosystem",
                        entity_id=eid,
                        ok=True,
                        detail="recovered",
                    )
                )
            else:
                results.append(
                    RecoverItemResult(
                        scope="ecosystem",
                        entity_id=eid,
                        ok=False,
                        detail=res.error or "no degradation state or recovery failed",
                    )
                )
        except Exception as e:
            logger.exception("manual_recover ecosystem %s", eid)
            results.append(
                RecoverItemResult(
                    scope="ecosystem",
                    entity_id=eid,
                    ok=False,
                    detail=str(e)[:500],
                )
            )

    if body.recover_platform:
        try:
            res = await service.manual_recover(
                scope=DegradationScope.PLATFORM,
                entity_id=None,
                actor_id=user.id,
            )
            if res.success and res.state:
                results.append(
                    RecoverItemResult(
                        scope="platform",
                        entity_id=None,
                        ok=True,
                        detail="recovered",
                    )
                )
            else:
                results.append(
                    RecoverItemResult(
                        scope="platform",
                        entity_id=None,
                        ok=False,
                        detail=res.error or "no platform degradation state",
                    )
                )
        except Exception as e:
            logger.exception("manual_recover platform")
            results.append(
                RecoverItemResult(
                    scope="platform",
                    entity_id=None,
                    ok=False,
                    detail=str(e)[:500],
                )
            )

    ok_n = sum(1 for r in results if r.ok)
    msg = f"Processed {len(results)} recovery attempt(s), {ok_n} succeeded."
    return ManualRecoverResponse(results=results, message=msg)
