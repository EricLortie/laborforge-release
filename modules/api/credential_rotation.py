"""
API endpoints for credential rotation management.

Provides endpoints for:
- Viewing rotation status across providers
- Setting rotation policies
- Manually rotating credentials
- Viewing rotation history
"""
from datetime import datetime
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.dependencies import get_current_ecosystem_id, get_db
from modules.api.auth import get_current_superuser, current_active_user
from modules.models import User

router = APIRouter(prefix="/credential-rotation", tags=["security", "credential-rotation"])


# =============================================================================
# Pydantic Models
# =============================================================================


class RotationConfigRequest(BaseModel):
    """Request to set rotation policy for a provider."""
    policy: str = Field(..., description="Rotation policy: manual, monthly, quarterly, biannual, annual, custom")
    custom_days: Optional[int] = Field(None, description="Custom rotation interval in days (if policy=custom)")
    grace_period_days: int = Field(7, description="Days to keep old key as backup")
    alert_days_before: int = Field(14, description="Days before rotation to send alerts")
    auto_rotate: bool = Field(False, description="Enable automatic rotation (requires approval)")
    require_approval: bool = Field(True, description="Require approval for auto-rotation")
    validate_before_commit: bool = Field(True, description="Validate new key before committing")


class RotationRequest(BaseModel):
    """Request to rotate a credential."""
    new_key: str = Field(..., description="The new API key")
    skip_validation: bool = Field(False, description="Skip key validation (use with caution)")


class RotationStatusResponse(BaseModel):
    """Response with rotation status for a provider."""
    provider: str
    ecosystem_id: int
    needs_rotation: bool
    alert_level: str
    days_until_rotation: Optional[int]
    last_rotated: Optional[str]
    last_rotated_by: Optional[str]
    message: str
    policy: str


class RotationSummaryResponse(BaseModel):
    """Summary of rotation status across all providers."""
    total_credentials: int
    needs_rotation: int
    warnings: int
    healthy: int
    providers: List[dict]


# =============================================================================
# Endpoints
# =============================================================================


@router.get("/summary", response_model=RotationSummaryResponse)
async def get_rotation_summary(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Get rotation status summary for all providers in the ecosystem.

    Requires superuser access.
    """
    from modules.services.credential_rotation_service import CredentialRotationService

    service = CredentialRotationService(db, ecosystem_id)
    return service.get_rotation_summary()


@router.get("/status/{provider}", response_model=RotationStatusResponse)
async def get_provider_status(
    provider: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Get rotation status for a specific provider.

    Requires superuser access.
    """
    from modules.services.credential_rotation_service import CredentialRotationService

    service = CredentialRotationService(db, ecosystem_id)
    status = service.check_rotation_needed(provider)

    return RotationStatusResponse(
        provider=status.provider,
        ecosystem_id=status.ecosystem_id,
        needs_rotation=status.needs_rotation,
        alert_level=status.alert_level.value,
        days_until_rotation=status.days_until_rotation,
        last_rotated=status.last_rotated.isoformat() if status.last_rotated else None,
        last_rotated_by=status.last_rotated_by,
        message=status.message,
        policy=status.rotation_config.policy.value,
    )


@router.get("/needs-rotation")
async def get_providers_needing_rotation(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Get all providers that need rotation or have warnings.

    Requires superuser access.
    """
    from modules.services.credential_rotation_service import CredentialRotationService

    service = CredentialRotationService(db, ecosystem_id)
    return service.get_providers_needing_rotation()


@router.put("/config/{provider}")
async def set_rotation_config(
    provider: str,
    config: RotationConfigRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Set rotation policy for a provider.

    Requires superuser access.
    """
    from modules.services.credential_rotation_service import (
        CredentialRotationService,
        RotationConfig,
        RotationPolicy,
    )

    try:
        policy = RotationPolicy(config.policy)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid policy: {config.policy}. Valid values: manual, monthly, quarterly, biannual, annual, custom",
        )

    rotation_config = RotationConfig(
        policy=policy,
        custom_days=config.custom_days,
        grace_period_days=config.grace_period_days,
        alert_days_before=config.alert_days_before,
        auto_rotate=config.auto_rotate,
        require_approval=config.require_approval,
        validate_before_commit=config.validate_before_commit,
    )

    service = CredentialRotationService(db, ecosystem_id)
    success = service.set_rotation_config(provider, rotation_config)

    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No credential found for provider: {provider}",
        )

    return {"status": "success", "provider": provider, "config": rotation_config.to_dict()}


@router.post("/rotate/{provider}")
async def rotate_credential(
    provider: str,
    rotation: RotationRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Rotate a credential for a provider.

    Steps:
    1. Validates the new key (unless skip_validation=True)
    2. Backs up the old key (for grace period)
    3. Updates to the new key
    4. Records the rotation in history

    Requires superuser access.
    """
    from modules.services.credential_rotation_service import (
        CredentialRotationService,
        RotationStatus as RotStatus,
    )

    service = CredentialRotationService(db, ecosystem_id)
    result = service.rotate_credential(
        provider=provider,
        new_key=rotation.new_key,
        rotated_by=str(user.id),
        skip_validation=rotation.skip_validation,
    )

    if result.status == RotStatus.FAILED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result.error or "Rotation failed",
        )

    return result.to_dict()


@router.get("/history/{provider}")
async def get_rotation_history(
    provider: str,
    limit: int = 10,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Get rotation history for a specific provider.

    Requires superuser access.
    """
    from modules.services.credential_rotation_service import CredentialRotationService

    service = CredentialRotationService(db, ecosystem_id)
    return service.get_rotation_history(provider=provider, limit=limit)


@router.get("/history")
async def get_all_rotation_history(
    limit: int = 50,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Get rotation history for all providers.

    Requires superuser access.
    """
    from modules.services.credential_rotation_service import CredentialRotationService

    service = CredentialRotationService(db, ecosystem_id)
    return service.get_rotation_history(limit=limit)


@router.post("/cleanup-backups")
async def cleanup_expired_backups(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Manually trigger cleanup of expired backup keys.

    Requires superuser access.
    """
    from modules.services.credential_rotation_service import CredentialRotationService

    service = CredentialRotationService(db, ecosystem_id)
    return service.cleanup_expired_backups()


# =============================================================================
# Platform-wide endpoints (admin ecosystem only)
# =============================================================================


@router.get("/platform/report")
async def get_platform_rotation_report(
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Get a comprehensive rotation report for all ecosystems.

    Requires superuser access. Runs synchronously for immediate results.
    """
    from modules.tasks.credential_rotation_tasks import get_rotation_report

    # Run synchronously since this is an admin endpoint
    return get_rotation_report()


@router.post("/platform/check")
async def trigger_rotation_check(
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Trigger an immediate rotation check across all ecosystems.

    Requires superuser access.
    """
    from modules.tasks.credential_rotation_tasks import check_credential_rotation

    # Queue the task
    task = check_credential_rotation.delay()

    return {
        "status": "queued",
        "task_id": task.id,
        "message": "Credential rotation check has been queued",
    }
