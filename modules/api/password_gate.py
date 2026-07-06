"""
Password Gate API

Public endpoints for password verification and status checking.
"""

from __future__ import annotations

import os
import logging
from typing import Optional, Literal

from fastapi import APIRouter, Depends, Request, Response, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import Ecosystem
from modules.services.password_gate_service import PasswordGateService
from modules.auth.rate_limiter import RateLimit, enforce_rate_limit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/password-gate", tags=["password-gate"])

# Rate limit for password verification (10 attempts per 10 minutes per IP)
RL_VERIFY = RateLimit(limit=10, window_seconds=600)


# -------------------------------------------------------------------------
# Schemas
# -------------------------------------------------------------------------

class PasswordVerifyRequest(BaseModel):
    """Request to verify a password."""
    password: str
    scope: Literal["site", "ecosystem"] = "site"
    ecosystem_id: Optional[int] = None


class PasswordVerifyResponse(BaseModel):
    """Response from password verification."""
    success: bool
    expires_at: Optional[str] = None
    error: Optional[str] = None


class PasswordGateStatusResponse(BaseModel):
    """Current password protection status."""
    site_protected: bool
    site_unlocked: bool
    ecosystem_protected: bool = False
    ecosystem_unlocked: bool = False
    protection_mode: str = "view_only"
    message: Optional[str] = None
    expected_launch_date: Optional[str] = None


# -------------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------------

from modules.api.client_ip import get_client_ip as _get_client_ip


def _default_cookie_secure() -> bool:
    """Check if cookies should be secure (HTTPS only)."""
    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    return env == "production"


# -------------------------------------------------------------------------
# Endpoints
# -------------------------------------------------------------------------

@router.post("/verify", response_model=PasswordVerifyResponse)
async def verify_password(
    request: Request,
    response: Response,
    body: PasswordVerifyRequest,
    db: Session = Depends(get_db),
):
    """
    Verify a password and create an unlock session.

    For site-wide protection, use scope="site".
    For ecosystem protection, use scope="ecosystem" with ecosystem_id.
    """
    # Rate limiting by IP
    client_ip = _get_client_ip(request)
    if not enforce_rate_limit(RL_VERIFY, f"password_verify:{client_ip}"):
        raise HTTPException(
            status_code=429,
            detail="Too many password attempts. Please wait before trying again.",
        )

    service = PasswordGateService(db)
    user_agent = request.headers.get("user-agent")

    if body.scope == "site":
        result = service.verify_site_password(
            password=body.password,
            ip_address=client_ip,
            user_agent=user_agent,
        )
        cookie_name = PasswordGateService.COOKIE_NAME_SITE
    else:
        if not body.ecosystem_id:
            raise HTTPException(status_code=400, detail="ecosystem_id required for ecosystem scope")

        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == body.ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        result = service.verify_ecosystem_password(
            ecosystem=ecosystem,
            password=body.password,
            ip_address=client_ip,
            user_agent=user_agent,
        )
        cookie_name = f"{PasswordGateService.COOKIE_NAME_ECOSYSTEM}_{body.ecosystem_id}"

    if result["success"] and result["token"]:
        # Set HttpOnly cookie with the unlock token
        response.set_cookie(
            key=cookie_name,
            value=result["token"],
            httponly=True,
            secure=_default_cookie_secure(),
            samesite="lax",
            max_age=86400,  # 24 hours
            path="/",
        )
        logger.info(f"Password unlock granted for {body.scope} from {client_ip}")
    else:
        logger.warning(f"Password verification failed for {body.scope} from {client_ip}: {result.get('error')}")

    return PasswordVerifyResponse(
        success=result["success"],
        expires_at=result.get("expires_at"),
        error=result.get("error"),
    )


@router.get("/status", response_model=PasswordGateStatusResponse)
async def get_status(
    request: Request,
    ecosystem_id: Optional[int] = None,
    db: Session = Depends(get_db),
):
    """
    Check current password protection status.

    Returns whether site/ecosystem protection is enabled and if the current
    request has a valid unlock session.
    """
    service = PasswordGateService(db)

    # Get site unlock token from cookie
    site_token = request.cookies.get(PasswordGateService.COOKIE_NAME_SITE)

    # Get ecosystem if specified
    ecosystem = None
    ecosystem_token = None
    if ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem:
            ecosystem_token = request.cookies.get(
                f"{PasswordGateService.COOKIE_NAME_ECOSYSTEM}_{ecosystem_id}"
            )

    status = service.get_status(
        site_unlock_token=site_token,
        ecosystem=ecosystem,
        ecosystem_unlock_token=ecosystem_token,
    )

    return PasswordGateStatusResponse(**status)


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    scope: Literal["site", "ecosystem"] = "site",
    ecosystem_id: Optional[int] = None,
    db: Session = Depends(get_db),
):
    """
    Clear an unlock session.

    This invalidates the unlock token and clears the cookie.
    """
    service = PasswordGateService(db)

    if scope == "site":
        cookie_name = PasswordGateService.COOKIE_NAME_SITE
    else:
        if not ecosystem_id:
            raise HTTPException(status_code=400, detail="ecosystem_id required for ecosystem scope")
        cookie_name = f"{PasswordGateService.COOKIE_NAME_ECOSYSTEM}_{ecosystem_id}"

    # Get and invalidate the token
    token = request.cookies.get(cookie_name)
    if token:
        service.invalidate_session(token)

    # Clear the cookie
    response.delete_cookie(key=cookie_name, path="/")

    return {"success": True, "message": "Unlock session cleared"}
