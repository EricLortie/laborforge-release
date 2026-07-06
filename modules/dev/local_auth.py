"""
Dev-only local authentication bypass.

This module is intentionally:
- gated by ENVIRONMENT=development
- gated by explicit env var LABORFORGE_LOCAL_AUTH_BYPASS
- gated by a marker file (LABORFORGE_LOCAL_AUTH_BYPASS_MARKER)
- gated to local hosts only

It creates a cookie-based dev session that allows quick UI navigation + RBAC testing.
Production images must not ship `modules/dev/`.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Ecosystem, User, UserEcosystemMembership
from modules.constants import SYSTEM_USER_ID


router = APIRouter(prefix="/auth/local", tags=["auth"])


COOKIE_USER_ID = "lf_local_dev_user_id"
COOKIE_SESSION = "lf_local_dev_session"


def _env_is_dev() -> bool:
    return (os.getenv("ENVIRONMENT") or "").strip().lower() == "development"


def _expected_bypass_value() -> str:
    return "I_UNDERSTAND_LOCAL_AUTH_BYPASS"


def _marker_path() -> Path:
    p = (os.getenv("LABORFORGE_LOCAL_AUTH_BYPASS_MARKER") or "config/local_auth_bypass.flag").strip()
    return Path(p)


def _host_is_local(request: Request) -> bool:
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(":")[0].strip().lower()
    # Common dev hosts for this project
    # 'api' is the Docker service name used when frontend proxies to API
    return host in {"localhost", "127.0.0.1", "laborforge.localhost", "api"}


def _is_enabled(request: Request) -> tuple[bool, str]:
    # Explicit production deny first — belt-and-braces on top of the exact
    # "development" match below. Unset/empty ENVIRONMENT is production
    # (fail-closed); only a deployment that explicitly declares itself
    # development can pass the remaining gates.
    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    if not env or env in {"production", "prod", "live", "staging"}:
        return False, "Local auth bypass is disabled outside explicit development environments"
    if not _env_is_dev():
        return False, "ENVIRONMENT is not development"
    if not _host_is_local(request):
        return False, "Host is not local"
    if (os.getenv("LABORFORGE_LOCAL_AUTH_BYPASS") or "").strip() != _expected_bypass_value():
        return False, "LABORFORGE_LOCAL_AUTH_BYPASS not set"
    if not _marker_path().exists():
        return False, f"Marker file missing: {_marker_path()}"
    return True, "enabled"


def _cookie_secure_default() -> bool:
    """
    Match the main auth cookie behavior:
    - In development, default to non-secure to avoid silent cookie drops on http://
    - Allow explicit override via AUTH_COOKIE_SECURE=true|false
    """
    raw = os.getenv("AUTH_COOKIE_SECURE")
    if raw is not None:
        return raw.strip().lower() == "true"
    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    return env not in ("development", "dev", "local")


def _set_dev_cookies(response: Response, *, user_id: int) -> None:
    response.set_cookie(
        key=COOKIE_USER_ID,
        value=str(user_id),
        httponly=True,
        secure=_cookie_secure_default(),
        samesite="lax",
        max_age=60 * 60 * 24 * 7,
        path="/",
    )
    response.set_cookie(
        key=COOKIE_SESSION,
        value=secrets.token_urlsafe(24),
        httponly=True,
        secure=_cookie_secure_default(),
        samesite="lax",
        max_age=60 * 60 * 24 * 7,
        path="/",
    )


def _clear_dev_cookies(response: Response) -> None:
    response.delete_cookie(key=COOKIE_USER_ID, path="/")
    response.delete_cookie(key=COOKIE_SESSION, path="/")


def try_authenticate_request(request: Request) -> Optional[User]:
    """
    Called by modules/api/auth.py to allow cookie-based dev sessions without JWTs.

    Returns a User if a valid dev session cookie is present AND local auth bypass is enabled.
    """
    enabled, _reason = _is_enabled(request)
    if not enabled:
        return None

    if not request.cookies:
        return None

    user_id_raw = request.cookies.get(COOKIE_USER_ID)
    sess = request.cookies.get(COOKIE_SESSION)
    if not user_id_raw or not sess:
        return None

    try:
        user_id = int(user_id_raw)
    except Exception:
        return None

    db: Session = SessionLocal()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            return None
        # Preload memberships used by CustomJWTStrategy claims (and various UI checks)
        user.memberships = db.query(UserEcosystemMembership).filter_by(user_id=user.id).all()  # type: ignore[attr-defined]
        return user
    finally:
        db.close()


@router.get("/status")
async def status_endpoint(request: Request) -> Dict[str, Any]:
    enabled, reason = _is_enabled(request)
    return {"enabled": enabled, "reason": reason}


@router.get("/options")
async def options_endpoint(request: Request) -> Dict[str, Any]:
    enabled, reason = _is_enabled(request)
    if not enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Local auth bypass not enabled")

    db: Session = SessionLocal()
    try:
        ecosystems = (
            db.query(Ecosystem)
            .filter(Ecosystem.is_active == True)  # noqa: E712
            .order_by(Ecosystem.id.asc())
            .all()
        )
        return {
            "ecosystems": [{"id": e.id, "slug": e.slug, "name": e.name} for e in ecosystems],
            "roles": ["owner", "admin", "member", "viewer"],
        }
    finally:
        db.close()


class StartSessionRequest(BaseModel):
    mode: str  # 'superadmin' | 'new_user'
    ecosystem_id: Optional[int] = None
    role: Optional[str] = None  # 'admin' | 'user'


@router.post("/start")
async def start_endpoint(request: Request, response: Response, payload: StartSessionRequest) -> Dict[str, Any]:
    enabled, reason = _is_enabled(request)
    if not enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Local auth bypass not enabled")

    db: Session = SessionLocal()
    try:
        mode = (payload.mode or "").strip().lower()
        if mode not in {"superadmin", "new_user"}:
            raise HTTPException(status_code=400, detail="Invalid mode")

        if mode == "superadmin":
            user = db.query(User).filter(User.id == SYSTEM_USER_ID).first()
            if not user:
                raise HTTPException(status_code=404, detail=f"System user (id={SYSTEM_USER_ID}) not found")
        else:
            if not payload.ecosystem_id:
                raise HTTPException(status_code=400, detail="ecosystem_id required")
            role = (payload.role or "member").strip().lower()
            if role not in {"owner", "admin", "member", "viewer"}:
                raise HTTPException(status_code=400, detail="Invalid role")

            # Create a per-browser-session user (no password required; dev-only)
            email = f"local+{secrets.token_hex(6)}@local.dev"
            username = f"local_{secrets.token_hex(4)}"
            # Store a non-functional password hash placeholder (dev-only)
            user = User(
                email=email,
                username=username,
                hashed_password="local_auth_bypass",
                is_active=True,
                is_superuser=False,
            )
            db.add(user)
            db.commit()
            db.refresh(user)

            membership = UserEcosystemMembership(user_id=user.id, ecosystem_id=payload.ecosystem_id, role=role)
            db.add(membership)
            db.commit()

            try:
                from modules.services.follow_graph_service import FollowGraphService

                await FollowGraphService(db).ensure_default_user_membership_follow(
                    user_id=user.id,
                    ecosystem_id=payload.ecosystem_id,
                    requested_by_user_id=user.id,
                )
            except Exception:
                logger.warning(
                    "Failed to bootstrap default ecosystem follow for dev user_id=%s ecosystem_id=%s",
                    user.id,
                    payload.ecosystem_id,
                    exc_info=True,
                )

        # Set cookies on the FastAPI response
        _set_dev_cookies(response, user_id=user.id)
        return {"user_id": user.id}
    finally:
        db.close()


@router.post("/logout")
async def logout_endpoint(request: Request, response: Response) -> Dict[str, Any]:
    enabled, _reason = _is_enabled(request)
    # Even if not enabled, allow clearing cookies harmlessly.
    _clear_dev_cookies(response)
    return {"status": "ok", "enabled": enabled}


