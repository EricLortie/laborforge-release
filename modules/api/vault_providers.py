from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_admin_or_superuser
from modules.api.agents import get_current_ecosystem_id
from modules.api.auth import current_active_user
from modules.cascading_config import CascadingConfigManager
from modules.database import get_db
from modules.models import User
from modules.providers.vault import list_available_vault_providers
from modules.services.vault_sync_service import VaultSyncService


router = APIRouter(prefix="/vault-providers", tags=["vault_providers"])


class KnowledgeVaultConfigUpdate(BaseModel):
    value: Dict[str, Any]


class VaultSyncRequest(BaseModel):
    limit: Optional[int] = Field(default=None, ge=1, le=1000)


class VaultProviderType(BaseModel):
    type: str
    display_name: str
    description: str
    provider_type: str
    supported_connection_modes: List[str]
    capabilities: Dict[str, Any]
    available: bool


def _require_admin(user: User, ecosystem_id: int, db: Session) -> None:
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)


@router.get("/available/types")
async def available_vault_provider_types(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    _require_admin(user, ecosystem_id, db)
    providers = list_available_vault_providers()
    return {
        "providers": [
            VaultProviderType(type=name, **metadata).model_dump()
            for name, metadata in providers.items()
        ]
    }


@router.get("/config")
async def get_vault_provider_config(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    _require_admin(user, ecosystem_id, db)
    service = VaultSyncService(db, ecosystem_id, initiated_by_user_id=user.id)
    response = service.describe_config()
    response["recent_runs"] = VaultSyncService.get_recent_runs(db, ecosystem_id)
    return response


@router.put("/config", status_code=status.HTTP_200_OK)
async def update_vault_provider_config(
    payload: KnowledgeVaultConfigUpdate,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    _require_admin(user, ecosystem_id, db)
    with CascadingConfigManager(db) as config_manager:
        result = config_manager.set_ecosystem_override(ecosystem_id, "knowledge_vault", payload.value)
        if "error" in result:
            raise HTTPException(status_code=400, detail=result["error"])
    service = VaultSyncService(db, ecosystem_id, initiated_by_user_id=user.id)
    response = service.describe_config()
    response["recent_runs"] = VaultSyncService.get_recent_runs(db, ecosystem_id)
    return response


@router.post("/test")
async def test_vault_provider_connection(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    _require_admin(user, ecosystem_id, db)
    service = VaultSyncService(db, ecosystem_id, initiated_by_user_id=user.id)
    return await service.test_connection()


@router.post("/sync/dry-run")
async def dry_run_vault_sync(
    payload: VaultSyncRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    _require_admin(user, ecosystem_id, db)
    service = VaultSyncService(db, ecosystem_id, initiated_by_user_id=user.id)
    try:
        return await service.dry_run_sync(limit=payload.limit)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/sync")
async def run_vault_sync(
    payload: VaultSyncRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    _require_admin(user, ecosystem_id, db)
    service = VaultSyncService(db, ecosystem_id, initiated_by_user_id=user.id)
    try:
        return await service.sync_now(limit=payload.limit)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/sync/background")
async def queue_vault_sync(
    payload: VaultSyncRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    _require_admin(user, ecosystem_id, db)
    service = VaultSyncService(db, ecosystem_id, initiated_by_user_id=user.id)
    try:
        service.require_enabled("queueing a background vault sync")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    from modules.tasks.vault_sync_tasks import run_ecosystem_vault_sync

    task = run_ecosystem_vault_sync.delay(
        ecosystem_id=ecosystem_id,
        initiated_by_user_id=user.id,
        limit=payload.limit,
    )
    return {"task_id": task.id, "status": "queued"}


@router.get("/runs")
async def list_vault_sync_runs(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    _require_admin(user, ecosystem_id, db)
    return {"runs": VaultSyncService.get_recent_runs(db, ecosystem_id, limit=20)}
