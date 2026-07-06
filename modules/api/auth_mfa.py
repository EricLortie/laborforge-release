"""
MFA (Multi-Factor Authentication) API Endpoints

Provides endpoints for:
- MFA setup (generate secret, show QR code)
- MFA enable (verify initial code)
- MFA verify (during login)
- MFA disable
- Backup codes management
"""

from fastapi import APIRouter, Depends, HTTPException, status, Request
from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime, timezone

from modules.database import SessionLocal
from modules.api.auth import current_active_user
from modules.security.mfa_service import (
    setup_mfa,
    enable_mfa,
    verify_mfa,
    disable_mfa,
    regenerate_backup_codes,
    MFAService,
)
from modules.security.passwords import verify_password
from modules.log_handlers_utils import StructuredLogger

logger = StructuredLogger("auth_mfa")

router = APIRouter(prefix="/api/auth/mfa", tags=["auth", "mfa"])


# Request/Response models
class MFASetupResponse(BaseModel):
    """Response from MFA setup - contains QR URI and backup codes."""
    secret: str = Field(..., description="Base32 TOTP secret (for manual entry)")
    qr_uri: str = Field(..., description="otpauth:// URI for QR code generation")
    backup_codes: List[str] = Field(..., description="One-time backup codes")


class MFAEnableRequest(BaseModel):
    """Request to enable MFA after verifying initial code."""
    code: str = Field(..., min_length=6, max_length=6, description="6-digit TOTP code")


class MFAVerifyRequest(BaseModel):
    """Request to verify MFA code (TOTP or backup)."""
    code: str = Field(..., min_length=6, max_length=12, description="TOTP code or backup code")


class MFADisableRequest(BaseModel):
    """Request to disable MFA (requires password confirmation)."""
    password: str = Field(..., min_length=1, description="Current password for confirmation")


class MFAStatusResponse(BaseModel):
    """Response with MFA status for current user."""
    enabled: bool
    enabled_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    backup_codes_remaining: int = 0


class MFAVerifyResponse(BaseModel):
    """Response from MFA verification."""
    success: bool
    code_type: str = Field(..., description="Type of code used: 'totp' or 'backup'")
    backup_codes_remaining: Optional[int] = None


class BackupCodesResponse(BaseModel):
    """Response with new backup codes."""
    backup_codes: List[str]
    remaining_count: int


@router.get("/status", response_model=MFAStatusResponse)
async def get_mfa_status(user=Depends(current_active_user)):
    """Get MFA status for current user."""
    db = SessionLocal()
    try:
        service = MFAService()
        backup_remaining = service.count_remaining_backup_codes(user.mfa_backup_codes or [])

        return MFAStatusResponse(
            enabled=user.mfa_enabled,
            enabled_at=user.mfa_enabled_at,
            last_used_at=user.mfa_last_used_at,
            backup_codes_remaining=backup_remaining,
        )
    finally:
        db.close()


@router.post("/setup", response_model=MFASetupResponse)
async def setup_mfa_endpoint(user=Depends(current_active_user)):
    """
    Initialize MFA setup for current user.

    Returns:
        - secret: Base32 secret for manual entry
        - qr_uri: otpauth:// URI for QR code
        - backup_codes: 10 one-time backup codes (SAVE THESE!)

    Note: MFA is not enabled until /enable is called with a valid code.
    """
    if user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA is already enabled. Disable it first to reconfigure.",
        )

    db = SessionLocal()
    try:
        # Refresh user from DB
        from modules.models import User
        db_user = db.query(User).filter(User.id == user.id).first()

        secret, qr_uri, backup_codes = setup_mfa(db_user, db)

        logger.info(
            "mfa.setup.initiated",
            {"user_id": user.id},
            str(user.id),
            None,
        )

        return MFASetupResponse(
            secret=secret,
            qr_uri=qr_uri,
            backup_codes=backup_codes,
        )
    finally:
        db.close()


@router.post("/enable")
async def enable_mfa_endpoint(
    request_data: MFAEnableRequest,
    user=Depends(current_active_user),
):
    """
    Enable MFA by verifying the initial TOTP code.

    This confirms the user has correctly configured their authenticator app.
    """
    db = SessionLocal()
    try:
        from modules.models import User
        db_user = db.query(User).filter(User.id == user.id).first()

        if db_user.mfa_enabled:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="MFA is already enabled",
            )

        if not db_user.mfa_secret:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="MFA setup not initiated. Call /setup first.",
            )

        success = enable_mfa(db_user, request_data.code, db)

        if not success:
            logger.warning(
                "mfa.enable.failed",
                {"user_id": user.id, "reason": "invalid_code"},
                str(user.id),
                None,
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid verification code. Please try again.",
            )

        logger.info(
            "mfa.enabled",
            {"user_id": user.id},
            str(user.id),
            None,
        )

        return {"message": "MFA enabled successfully", "enabled": True}
    finally:
        db.close()


@router.post("/verify", response_model=MFAVerifyResponse)
async def verify_mfa_endpoint(
    request_data: MFAVerifyRequest,
    user=Depends(current_active_user),
):
    """
    Verify MFA code (for step-up authentication or sensitive actions).

    Accepts either:
    - 6-digit TOTP code from authenticator
    - Backup code (format: xxxx-xxxx)
    """
    if not user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA is not enabled for this account",
        )

    db = SessionLocal()
    try:
        from modules.models import User
        db_user = db.query(User).filter(User.id == user.id).first()

        success, code_type = verify_mfa(db_user, request_data.code, db)

        if not success:
            logger.warning(
                "mfa.verify.failed",
                {"user_id": user.id},
                str(user.id),
                None,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid MFA code",
            )

        service = MFAService()
        backup_remaining = service.count_remaining_backup_codes(db_user.mfa_backup_codes or [])

        logger.info(
            "mfa.verify.success",
            {"user_id": user.id, "code_type": code_type},
            str(user.id),
            None,
        )

        return MFAVerifyResponse(
            success=True,
            code_type=code_type,
            backup_codes_remaining=backup_remaining if code_type == "backup" else None,
        )
    finally:
        db.close()


@router.post("/disable")
async def disable_mfa_endpoint(
    request_data: MFADisableRequest,
    user=Depends(current_active_user),
):
    """
    Disable MFA for current user.

    Requires password confirmation for security.
    """
    if not user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA is not enabled",
        )

    # Verify password
    if not user.hashed_password or not verify_password(
        request_data.password, user.hashed_password
    ):
        logger.warning(
            "mfa.disable.failed",
            {"user_id": user.id, "reason": "bad_password"},
            str(user.id),
            None,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid password",
        )

    db = SessionLocal()
    try:
        from modules.models import User
        db_user = db.query(User).filter(User.id == user.id).first()

        disable_mfa(db_user, db)

        logger.info(
            "mfa.disabled",
            {"user_id": user.id},
            str(user.id),
            None,
        )

        return {"message": "MFA disabled successfully", "enabled": False}
    finally:
        db.close()


@router.post("/backup-codes/regenerate", response_model=BackupCodesResponse)
async def regenerate_backup_codes_endpoint(
    request_data: MFAVerifyRequest,
    user=Depends(current_active_user),
):
    """
    Regenerate backup codes.

    Requires MFA verification (TOTP or existing backup code).
    Old backup codes are invalidated.
    """
    if not user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA is not enabled",
        )

    db = SessionLocal()
    try:
        from modules.models import User
        db_user = db.query(User).filter(User.id == user.id).first()

        # Verify MFA first
        success, _ = verify_mfa(db_user, request_data.code, db)
        if not success:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid MFA code",
            )

        # Regenerate codes
        new_codes = regenerate_backup_codes(db_user, db)

        logger.info(
            "mfa.backup_codes.regenerated",
            {"user_id": user.id},
            str(user.id),
            None,
        )

        return BackupCodesResponse(
            backup_codes=new_codes,
            remaining_count=len(new_codes),
        )
    finally:
        db.close()


@router.get("/backup-codes/count")
async def get_backup_codes_count(user=Depends(current_active_user)):
    """Get count of remaining backup codes."""
    if not user.mfa_enabled:
        return {"remaining": 0, "enabled": False}

    service = MFAService()
    remaining = service.count_remaining_backup_codes(user.mfa_backup_codes or [])

    return {"remaining": remaining, "enabled": True}
