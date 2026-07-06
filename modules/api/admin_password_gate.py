"""
Admin Password Gate API

Administrative endpoints for configuring password protection.
Requires superuser access for site-wide settings, ecosystem admin for per-ecosystem settings.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import User, Ecosystem
from modules.services.password_gate_service import PasswordGateService
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_admin_or_superuser

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/password-gate", tags=["admin", "password-gate"])


# -------------------------------------------------------------------------
# Schemas
# -------------------------------------------------------------------------

class SitePasswordConfig(BaseModel):
    """Configuration for site-wide password protection."""
    enabled: bool = Field(..., description="Whether site-wide protection is enabled")
    password: Optional[str] = Field(None, description="New password (leave blank to keep current)")
    protection_mode: str = Field("view_only", description="Protection mode: view_only or full_access")
    bypass_authenticated: bool = Field(True, description="Allow logged-in users to bypass")
    bypass_superuser: bool = Field(True, description="Allow superusers to bypass")
    allowed_paths: Optional[List[str]] = Field(None, description="Paths that bypass protection")
    message: Optional[str] = Field(None, description="Message to display on password page")
    expected_launch_date: Optional[datetime] = Field(None, description="Expected launch date")
    unlock_duration_hours: int = Field(24, description="How long an unlock session lasts")


class SitePasswordConfigResponse(BaseModel):
    """Response showing current site protection config."""
    enabled: bool
    protection_mode: str
    bypass_authenticated: bool
    bypass_superuser: bool
    allowed_paths: List[str]
    message: Optional[str]
    expected_launch_date: Optional[str]
    unlock_duration_hours: int
    has_password: bool


class EcosystemPasswordConfig(BaseModel):
    """Configuration for ecosystem password protection."""
    enabled: bool = Field(..., description="Whether ecosystem protection is enabled")
    password: Optional[str] = Field(None, description="New password (leave blank to keep current)")
    mode: str = Field("view_only", description="Protection mode: view_only or full_access")
    bypass_authenticated: bool = Field(True, description="Allow logged-in users to bypass")
    bypass_members: bool = Field(True, description="Allow ecosystem members to bypass")
    message: Optional[str] = Field(None, description="Message to display on password page")


class EcosystemPasswordConfigResponse(BaseModel):
    """Response showing current ecosystem protection config."""
    ecosystem_id: int
    ecosystem_name: str
    enabled: bool
    mode: str
    bypass_authenticated: bool
    bypass_members: bool
    message: Optional[str]
    has_password: bool


# -------------------------------------------------------------------------
# Helper: Require Superuser
# -------------------------------------------------------------------------

def require_superuser(user: User = Depends(current_active_user)) -> User:
    """Dependency that requires the current user to be a superuser."""
    if not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Superuser access required",
        )
    return user


# -------------------------------------------------------------------------
# Site-Wide Endpoints
# -------------------------------------------------------------------------

@router.get("/site", response_model=SitePasswordConfigResponse)
async def get_site_config(
    user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
):
    """Get current site-wide password protection configuration."""
    service = PasswordGateService(db)
    config = service.get_site_protection()

    if not config:
        return SitePasswordConfigResponse(
            enabled=False,
            protection_mode="view_only",
            bypass_authenticated=True,
            bypass_superuser=True,
            allowed_paths=[],
            message=None,
            expected_launch_date=None,
            unlock_duration_hours=24,
            has_password=False,
        )

    return SitePasswordConfigResponse(
        enabled=config.enabled,
        protection_mode=config.protection_mode,
        bypass_authenticated=config.bypass_authenticated,
        bypass_superuser=config.bypass_superuser,
        allowed_paths=config.allowed_paths or [],
        message=config.message,
        expected_launch_date=config.expected_launch_date.isoformat() if config.expected_launch_date else None,
        unlock_duration_hours=config.unlock_duration_hours,
        has_password=config.password_hash is not None,
    )


@router.put("/site", response_model=SitePasswordConfigResponse)
async def configure_site_protection(
    config: SitePasswordConfig,
    user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
):
    """Configure site-wide password protection."""
    service = PasswordGateService(db)

    # Validate: if enabling, must have a password set
    if config.enabled and not config.password:
        existing = service.get_site_protection()
        if not existing or not existing.password_hash:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password required when enabling protection",
            )

    result = service.configure_site_protection(
        enabled=config.enabled,
        password=config.password,
        protection_mode=config.protection_mode,
        bypass_authenticated=config.bypass_authenticated,
        bypass_superuser=config.bypass_superuser,
        allowed_paths=config.allowed_paths,
        message=config.message,
        expected_launch_date=config.expected_launch_date,
        unlock_duration_hours=config.unlock_duration_hours,
    )

    action = "enabled" if config.enabled else "disabled"
    logger.info(f"Site password protection {action} by user {user.id}")

    return SitePasswordConfigResponse(
        enabled=result.enabled,
        protection_mode=result.protection_mode,
        bypass_authenticated=result.bypass_authenticated,
        bypass_superuser=result.bypass_superuser,
        allowed_paths=result.allowed_paths or [],
        message=result.message,
        expected_launch_date=result.expected_launch_date.isoformat() if result.expected_launch_date else None,
        unlock_duration_hours=result.unlock_duration_hours,
        has_password=result.password_hash is not None,
    )


@router.delete("/site/sessions")
async def clear_site_sessions(
    user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
):
    """
    Clear all site unlock sessions.

    This forces all users to re-enter the password.
    """
    from modules.models import PasswordUnlockSession

    count = db.query(PasswordUnlockSession).filter(
        PasswordUnlockSession.scope == "site",
    ).delete()
    db.commit()

    logger.info(f"Cleared {count} site unlock sessions by user {user.id}")
    return {"success": True, "sessions_cleared": count}


# -------------------------------------------------------------------------
# Ecosystem Endpoints
# -------------------------------------------------------------------------

@router.get("/ecosystem/{ecosystem_id}", response_model=EcosystemPasswordConfigResponse)
async def get_ecosystem_config(
    ecosystem_id: int,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """Get password protection configuration for an ecosystem."""
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # Require ecosystem admin or superuser
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = PasswordGateService(db)
    settings = service.get_ecosystem_protection_settings(ecosystem)

    return EcosystemPasswordConfigResponse(
        ecosystem_id=ecosystem.id,
        ecosystem_name=ecosystem.name,
        enabled=settings.get("enabled", False),
        mode=settings.get("mode", "view_only"),
        bypass_authenticated=settings.get("bypass_authenticated", True),
        bypass_members=settings.get("bypass_members", True),
        message=settings.get("message"),
        has_password=ecosystem.password_protection_hash is not None,
    )


@router.put("/ecosystem/{ecosystem_id}", response_model=EcosystemPasswordConfigResponse)
async def configure_ecosystem_protection(
    ecosystem_id: int,
    config: EcosystemPasswordConfig,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """Configure password protection for an ecosystem."""
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # Require ecosystem admin or superuser
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = PasswordGateService(db)

    # Validate: if enabling, must have a password set
    if config.enabled and not config.password:
        if not ecosystem.password_protection_hash:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password required when enabling protection",
            )

    result = service.configure_ecosystem_protection(
        ecosystem=ecosystem,
        enabled=config.enabled,
        password=config.password,
        mode=config.mode,
        bypass_authenticated=config.bypass_authenticated,
        bypass_members=config.bypass_members,
        message=config.message,
    )

    action = "enabled" if config.enabled else "disabled"
    logger.info(f"Ecosystem {ecosystem_id} password protection {action} by user {user.id}")

    settings = service.get_ecosystem_protection_settings(result)
    return EcosystemPasswordConfigResponse(
        ecosystem_id=result.id,
        ecosystem_name=result.name,
        enabled=settings.get("enabled", False),
        mode=settings.get("mode", "view_only"),
        bypass_authenticated=settings.get("bypass_authenticated", True),
        bypass_members=settings.get("bypass_members", True),
        message=settings.get("message"),
        has_password=result.password_protection_hash is not None,
    )


@router.delete("/ecosystem/{ecosystem_id}/sessions")
async def clear_ecosystem_sessions(
    ecosystem_id: int,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Clear all unlock sessions for an ecosystem.

    This forces all users to re-enter the password for this ecosystem.
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # Require ecosystem admin or superuser
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    from modules.models import PasswordUnlockSession

    count = db.query(PasswordUnlockSession).filter(
        PasswordUnlockSession.scope == "ecosystem",
        PasswordUnlockSession.ecosystem_id == ecosystem_id,
    ).delete()
    db.commit()

    logger.info(f"Cleared {count} ecosystem {ecosystem_id} unlock sessions by user {user.id}")
    return {"success": True, "sessions_cleared": count}
