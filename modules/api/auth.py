from fastapi import APIRouter, Depends, Request, Response, HTTPException, status, Form, Header
from fastapi_users import FastAPIUsers, BaseUserManager, IntegerIDMixin
from fastapi_users.authentication import CookieTransport, AuthenticationBackend, JWTStrategy
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from sqlalchemy.ext.asyncio import AsyncSession
from modules.models import User, UserEcosystemMembership, Ecosystem, PendingInvite, UserSession
from modules.database import get_async_db_session, SessionLocal, get_db
import os
import jwt
from datetime import datetime, timedelta, timezone
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
import uuid
from typing import Optional
from slugify import slugify
from modules.security.passwords import hash_password, verify_password
from pydantic import BaseModel
from modules.models import Agent
from modules.api.models import ToolConfigRequest
import logging
import hashlib
import re
import secrets
from modules.api.access import require_ecosystem_admin_or_superuser
from modules.auth.ecosystem_context import require_ecosystem_id
from modules.auth.rate_limiter import RateLimit, enforce_rate_limit
from modules.constants import UserEcosystemRole
from modules.security.secret_config import get_required_secret
from modules.security.account_lockout import (
    check_account_locked,
    record_failed_login,
    record_successful_login,
)
from modules.security.password_policy import (
    validate_password,
    add_to_password_history,
    get_password_history_hashes,
)
from modules.security.audit_service import SecurityAudit, SecurityEventType

logger = logging.getLogger(__name__)

# Fail-closed: unset/unknown ENVIRONMENT classifies as production, so the
# dev-fallback secrets below can only activate in an explicit dev environment.
from modules.security.environment import get_effective_environment

_ENVIRONMENT = get_effective_environment()
SECRET = get_required_secret(
    env_name="AUTH_SECRET",
    environment=_ENVIRONMENT,
    disallowed_values={"CHANGE_ME", "your-secret-key", "your-secret-key-change-in-production"},
    dev_fallback="dev-auth-secret-change-in-production",
    min_length=16,
)
# REFRESH_SECRET falls back to AUTH_SECRET when unset — matching the compose
# default `${REFRESH_SECRET:-${AUTH_SECRET}}`. Non-api components (workers,
# celery-beat) import this module (e.g. via the in-app notification websocket)
# but their compose blocks set AUTH_SECRET without a distinct REFRESH_SECRET;
# without this fallback, get_required_secret raised at IMPORT time in those
# prod-classified processes, which surfaced as 7,239 "Failed to deliver in-app
# notification" errors. An explicitly-set REFRESH_SECRET is still validated (a
# bad value is rejected); only the unset case falls back to the
# already-validated AUTH_SECRET.
if os.environ.get("REFRESH_SECRET"):
    REFRESH_SECRET = get_required_secret(
        env_name="REFRESH_SECRET",
        environment=_ENVIRONMENT,
        disallowed_values={"CHANGE_ME_REFRESH", "your-refresh-secret"},
        dev_fallback="dev-refresh-secret-change-in-production",
        min_length=16,
    )
else:
    REFRESH_SECRET = SECRET
REFRESH_TOKEN_EXPIRE_SECONDS = 60 * 60 * 24 * 7  # 7 days

# Rate limits (MVP defaults)
RL_LOGIN = RateLimit(limit=20, window_seconds=60)  # 20/min per IP+email
RL_REFRESH = RateLimit(limit=30, window_seconds=60)  # 30/min per IP
RL_INVITE = RateLimit(limit=10, window_seconds=60)  # 10/min per IP+ecosystem
RL_ACCEPT_INVITE = RateLimit(limit=10, window_seconds=60)  # 10/min per IP
RL_ROLE_CHANGE = RateLimit(limit=10, window_seconds=60)  # 10/min per IP+ecosystem
RL_MAGIC_LINK_REQUEST = RateLimit(limit=5, window_seconds=60)  # 5/min per IP+email
RL_MAGIC_LINK_VERIFY = RateLimit(limit=10, window_seconds=60)  # 10/min per IP

try:
    # Dev-only module. Production images should not include `modules/dev/`.
    from modules.dev import local_auth as local_dev_auth  # type: ignore
except Exception:
    local_dev_auth = None

# --- Custom JWT Strategy with custom claims ---
class CustomJWTStrategy(JWTStrategy):
    async def write_token(self, user):
        data = {
            "sub": str(user.id),
            "email": user.email,
            "roles": [m.role for m in getattr(user, "memberships", [])],
            "ecosystems": [m.ecosystem_id for m in getattr(user, "memberships", [])],
            "exp": datetime.now(timezone.utc) + timedelta(seconds=self.lifetime_seconds),
        }
        return jwt.encode(data, self.secret, algorithm="HS256")

    async def read_token(self, token):
        data = jwt.decode(token, self.secret, algorithms=["HS256"])
        # Optionally validate custom claims here
        return data

# --- User DB adapter ---
def get_user_db(session: AsyncSession = Depends(get_async_db_session)):
    yield SQLAlchemyUserDatabase(session, User)

class UserManager(IntegerIDMixin, BaseUserManager[User, int]):
    reset_password_token_secret = SECRET
    verification_token_secret = SECRET

async def get_user_manager(user_db=Depends(get_user_db)):
    yield UserManager(user_db)

# --- Secure CookieTransport settings ---
def _default_cookie_secure() -> bool:
    """
    In production, cookies should be Secure by default.
    In development, default to non-secure to avoid silent cookie drops on http:// during local testing.
    Can be overridden explicitly via AUTH_COOKIE_SECURE=true|false.
    """
    raw = os.getenv("AUTH_COOKIE_SECURE")
    if raw is not None:
        return raw.strip().lower() == "true"
    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    return env not in ("development", "dev", "local")


def _default_cookie_samesite() -> str:
    """
    Allow overriding SameSite for cross-origin setups (e.g., separate frontend/api origins).
    Defaults to 'lax'.
    """
    val = (os.getenv("AUTH_COOKIE_SAMESITE") or "lax").strip().lower()
    if val not in ("lax", "strict", "none"):
        return "lax"
    return val


def _get_cookie_domain() -> str | None:
    """
    Get the cookie domain for subdomain-based multi-tenancy.

    In production (subdomain routing):
    - Set domain to ".laborforge.io" so cookies work across all subdomains
    - admin.laborforge.io, acme.laborforge.io, etc. all share the same auth cookie

    In development:
    - Return None (localhost doesn't support cookie domain)
    - Can be overridden via COOKIE_DOMAIN env var

    Returns:
        Cookie domain string (e.g., ".laborforge.io") or None for no domain restriction
    """
    # Allow explicit override
    explicit_domain = os.getenv("COOKIE_DOMAIN")
    if explicit_domain:
        return explicit_domain if explicit_domain.lower() != "none" else None

    env = (os.getenv("ENVIRONMENT") or "development").strip().lower()
    if env in ("development", "dev", "local"):
        # localhost doesn't support cookie domain
        return None

    # Production: use .laborforge.io for subdomain sharing
    return os.getenv("COOKIE_DOMAIN", ".laborforge.io")


# Store cookie domain for use in cookie functions
_COOKIE_DOMAIN = _get_cookie_domain()


cookie_transport = CookieTransport(
    cookie_name="auth",
    cookie_max_age=3600,
    cookie_secure=_default_cookie_secure(),
    cookie_httponly=True,    # Not accessible via JS
    cookie_samesite=_default_cookie_samesite(),
    # Note: CookieTransport doesn't support domain parameter
    # We handle domain in our custom _set_auth_cookie function
)


def _set_auth_cookie(response: Response, access_token: str) -> None:
    """
    Set the HttpOnly cookie that stores the access token used by current_active_user().
    Mirrors CookieTransport settings so both the FastAPI-Users router and our custom endpoints behave consistently.

    For subdomain-based multi-tenancy:
    - In production, sets domain=".laborforge.io" so cookies work across all subdomains
    - In development, no domain is set (localhost doesn't support cookie domain)
    """
    # Build cookie kwargs, only including domain if set
    cookie_kwargs = {
        "key": cookie_transport.cookie_name,
        "value": access_token,
        "httponly": True,
        "secure": cookie_transport.cookie_secure,
        "samesite": cookie_transport.cookie_samesite,
        "max_age": cookie_transport.cookie_max_age,
        "path": "/",
    }
    if _COOKIE_DOMAIN:
        cookie_kwargs["domain"] = _COOKIE_DOMAIN

    response.set_cookie(**cookie_kwargs)


def _clear_auth_cookie(response: Response) -> None:
    """Clear auth and refresh cookies, respecting the cookie domain for subdomain routing."""
    # Build delete kwargs, only including domain if set
    delete_kwargs = {"path": "/"}
    if _COOKIE_DOMAIN:
        delete_kwargs["domain"] = _COOKIE_DOMAIN

    response.delete_cookie(key=cookie_transport.cookie_name, **delete_kwargs)
    response.delete_cookie(key="refresh_token", **delete_kwargs)

def get_jwt_strategy() -> CustomJWTStrategy:
    return CustomJWTStrategy(secret=SECRET, lifetime_seconds=3600)

auth_backend = AuthenticationBackend(
    name="jwt",
    transport=cookie_transport,
    get_strategy=get_jwt_strategy,
)

fastapi_users = FastAPIUsers[User, int](
    get_user_manager,
    [auth_backend],
)

router = APIRouter()

# Pydantic models for request validation
class LoginRequest(BaseModel):
    email: str
    password: str

class RegisterRequest(BaseModel):
    email: str
    password: str
    ecosystem_slug: Optional[str] = None


class JoinEcosystemRequest(BaseModel):
    ecosystem_slug: Optional[str] = None

# Only include the auth router for now - we'll implement custom endpoints
router.include_router(
    fastapi_users.get_auth_router(auth_backend),
    prefix="/auth/jwt",
    tags=["auth"],
)

# Helper function to parse user agent and extract device info
def parse_user_agent(user_agent: str) -> dict:
    """Extract browser, OS, and device type from user agent string."""
    if not user_agent:
        return {"browser": "Unknown", "os": "Unknown", "device_type": "desktop"}
    
    # Detect browser
    browser = "Unknown"
    if "Chrome" in user_agent and "Edg" not in user_agent:
        browser = "Chrome"
    elif "Firefox" in user_agent:
        browser = "Firefox"
    elif "Safari" in user_agent and "Chrome" not in user_agent:
        browser = "Safari"
    elif "Edg" in user_agent:
        browser = "Edge"
    elif "MSIE" in user_agent or "Trident" in user_agent:
        browser = "Internet Explorer"
    
    # Detect OS
    os_name = "Unknown"
    if "Windows" in user_agent:
        os_name = "Windows"
    elif "Mac OS X" in user_agent or "Macintosh" in user_agent:
        os_name = "macOS"
    elif "Linux" in user_agent:
        os_name = "Linux"
    elif "Android" in user_agent:
        os_name = "Android"
    elif "iOS" in user_agent or "iPhone" in user_agent or "iPad" in user_agent:
        os_name = "iOS"
    
    # Detect device type
    device_type = "desktop"
    if "Mobile" in user_agent or "Android" in user_agent or "iPhone" in user_agent:
        device_type = "mobile"
    elif "Tablet" in user_agent or "iPad" in user_agent:
        device_type = "tablet"
    
    return {
        "browser": browser,
        "os": os_name,
        "device_type": device_type
    }


from modules.api.client_ip import get_client_ip as _get_client_ip


def _hash_email(email: str) -> str:
    try:
        return hashlib.sha256((email or "").strip().lower().encode("utf-8")).hexdigest()
    except Exception:
        return "unknown"


# MFA session token configuration
MFA_SESSION_TOKEN_EXPIRE_SECONDS = 300  # 5 minutes to complete MFA


def _generate_mfa_session_token(user_id: int) -> str:
    """
    Generate a short-lived token for MFA verification step.

    This token proves password was verified and allows completing login with MFA.
    """
    payload = {
        "sub": str(user_id),
        "type": "mfa_session",
        "exp": datetime.now(timezone.utc) + timedelta(seconds=MFA_SESSION_TOKEN_EXPIRE_SECONDS),
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, SECRET, algorithm="HS256")


def _verify_mfa_session_token(token: str) -> int:
    """
    Verify MFA session token and return user_id.

    Raises HTTPException if invalid/expired.
    """
    try:
        payload = jwt.decode(
            token,
            SECRET,
            algorithms=["HS256"],
            options={"require": ["exp"]},
        )
        if payload.get("type") != "mfa_session":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid MFA session")
        return int(payload["sub"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="MFA session expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid MFA session")


def create_user_session(db: Session, user: User, request: Request, refresh_token: str) -> UserSession:
    """
    Create a new user session record.

    IMPORTANT:
    - We store a hash of the *refresh token* (not the access token) so sessions can be
      revoked/rotated server-side.
    - Access tokens remain stateless and short-lived.
    """
    # Hash the token for storage (don't store raw tokens)
    token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()
    
    # Get client IP (handle proxy headers)
    client_ip = request.client.host if request.client else "Unknown"
    if "x-forwarded-for" in request.headers:
        client_ip = request.headers["x-forwarded-for"].split(",")[0].strip()
    elif "x-real-ip" in request.headers:
        client_ip = request.headers["x-real-ip"]
    
    # Parse user agent
    user_agent = request.headers.get("user-agent", "")
    device_info = parse_user_agent(user_agent)

    # Calculate expiration (match refresh token expiration)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=REFRESH_TOKEN_EXPIRE_SECONDS)

    # Session idle timeout (default 30 minutes)
    from modules.security.session_security import SESSION_IDLE_TIMEOUT_MINUTES
    idle_timeout_at = now + timedelta(minutes=SESSION_IDLE_TIMEOUT_MINUTES)

    # Enforce concurrent session limit (SEC-013)
    # Default: 10 sessions per user, configurable via env var
    max_concurrent_sessions = int(os.getenv("MAX_CONCURRENT_SESSIONS", "10"))
    active_sessions = (
        db.query(UserSession)
        .filter(
            UserSession.user_id == user.id,
            UserSession.is_active == True,
            UserSession.expires_at > now
        )
        .order_by(UserSession.last_activity.desc())
        .all()
    )

    # If at limit, invalidate oldest sessions
    if len(active_sessions) >= max_concurrent_sessions:
        # Keep the most recent (max_concurrent_sessions - 1) sessions, invalidate the rest
        sessions_to_keep = max_concurrent_sessions - 1
        sessions_to_invalidate = active_sessions[sessions_to_keep:]
        for old_session in sessions_to_invalidate:
            old_session.is_active = False
            logger.info(
                f"Invalidated old session {old_session.id} for user {user.id} due to concurrent session limit"
            )

    # Create session record
    session = UserSession(
        user_id=user.id,
        session_token_hash=token_hash,
        device_info=device_info,
        ip_address=client_ip,
        user_agent=user_agent,
        last_activity=now,
        created_at=now,
        expires_at=expires_at,
        idle_timeout_at=idle_timeout_at,
        is_active=True
    )
    
    db.add(session)
    db.commit()
    db.refresh(session)
    
    return session


def _load_user_memberships_for_token(db: Session, user: User) -> None:
    """
    Ensure `user.memberships` is populated so CustomJWTStrategy can embed ecosystem claims.
    SQLAlchemy relationships may not be loaded if accessed outside of request/async contexts.
    """
    try:
        memberships = db.query(UserEcosystemMembership).filter_by(user_id=user.id).all()
        # Attach for token generation
        user.memberships = memberships  # type: ignore[attr-defined]
    except Exception:
        # Token will still be valid; it may just omit membership claims.
        pass


def _get_access_token_from_request(request: Request) -> str | None:
    """
    Unified token retrieval for browser + API clients.
    - Prefer Authorization Bearer header
    - Fallback to cookie 'auth' (FastAPI-Users cookie transport)
    """
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        return auth_header.split(" ", 1)[1].strip()

    # Cookie transport uses cookie_name="auth"
    cookie_token = request.cookies.get(cookie_transport.cookie_name) if request.cookies else None
    if cookie_token:
        return cookie_token

    return None


def _get_refresh_token_hash(refresh_token: str) -> str:
    return hashlib.sha256(refresh_token.encode()).hexdigest()


def _require_active_refresh_session(db: Session, user_id: int, refresh_token: str) -> UserSession:
    """
    Enforce server-side refresh token validity using UserSession records.
    """
    token_hash = _get_refresh_token_hash(refresh_token)
    session = (
        db.query(UserSession)
        .filter_by(user_id=user_id, session_token_hash=token_hash, is_active=True)
        .first()
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

    if session.expires_at and session.expires_at < datetime.now(timezone.utc):
        session.is_active = False
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token expired")

    # Update last activity (best-effort)
    try:
        session.last_activity = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        db.rollback()
    
    return session


# Custom login endpoint that returns JSON tokens
@router.post("/auth/login", tags=["auth"])
async def custom_login(
    login_data: LoginRequest,
    request: Request,
):
    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"auth:login:{client_ip}:{_hash_email(login_data.email)}", RL_LOGIN)

    # Direct database authentication
    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=login_data.email).first()

        if not user:
            logger.info(
                "auth_login_failed",
                extra={"event_type": "auth.login.failed", "reason": "no_user", "ip": client_ip, "email_hash": _hash_email(login_data.email)},
            )
            # SEC-018: Security audit for failed login (unknown user)
            await SecurityAudit.log(
                event_type=SecurityEventType.AUTH_LOGIN_FAILURE,
                request=request,
                details={"reason": "unknown_user", "email_hash": _hash_email(login_data.email)},
                outcome="failure",
            )
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

        # Check if account is locked
        is_locked, remaining_seconds = check_account_locked(user)
        if is_locked:
            logger.info(
                "auth_login_failed",
                extra={"event_type": "auth.login.failed", "reason": "account_locked", "ip": client_ip, "user_id": user.id},
            )
            # SEC-018: Security audit for locked account attempt
            await SecurityAudit.log(
                event_type=SecurityEventType.AUTH_LOGIN_FAILURE,
                user_id=user.id,
                request=request,
                details={"reason": "account_locked", "remaining_seconds": remaining_seconds},
                outcome="failure",
            )
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail={
                    "error": "Account temporarily locked",
                    "code": "account_locked",
                    "retry_after_seconds": remaining_seconds,
                    "message": f"Too many failed login attempts. Try again in {remaining_seconds // 60 + 1} minutes.",
                },
            )

        # Verify password
        if not pwd_context.verify(login_data.password, user.hashed_password):
            # Record failed attempt (may trigger lockout)
            now_locked, lockout_seconds = record_failed_login(user, db, client_ip)
            logger.info(
                "auth_login_failed",
                extra={"event_type": "auth.login.failed", "reason": "bad_password", "ip": client_ip, "user_id": user.id},
            )
            # SEC-018: Security audit for bad password
            await SecurityAudit.log(
                event_type=SecurityEventType.AUTH_LOGIN_FAILURE,
                user_id=user.id,
                request=request,
                details={"reason": "invalid_password", "triggered_lockout": now_locked},
                outcome="failure",
            )
            if now_locked:
                raise HTTPException(
                    status_code=status.HTTP_423_LOCKED,
                    detail={
                        "error": "Account temporarily locked",
                        "code": "account_locked",
                        "retry_after_seconds": lockout_seconds,
                        "message": f"Too many failed login attempts. Try again in {lockout_seconds // 60 + 1} minutes.",
                    },
                )
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

        # Check if user is active
        if not user.is_active:
            logger.info(
                "auth_login_failed",
                extra={"event_type": "auth.login.failed", "reason": "inactive", "ip": client_ip, "user_id": user.id},
            )
            # SEC-018: Security audit for disabled account
            await SecurityAudit.log(
                event_type=SecurityEventType.AUTH_LOGIN_FAILURE,
                user_id=user.id,
                request=request,
                details={"reason": "account_disabled"},
                outcome="failure",
            )
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account is disabled")

        # Check if MFA is required
        if user.mfa_enabled:
            # Return partial auth - client must verify MFA to get tokens
            logger.info(
                "auth_login_mfa_required",
                extra={"event_type": "auth.login.mfa_required", "ip": client_ip, "user_id": user.id},
            )
            return {
                "mfa_required": True,
                "mfa_token": _generate_mfa_session_token(user.id),
                "user": {
                    "id": user.id,
                    "email": user.email,
                },
            }

        # Clear failed login attempts on success
        record_successful_login(user, db)

        refresh_token = issue_refresh_token(user)

        # Ensure token claims include current memberships
        _load_user_memberships_for_token(db, user)
        access_token = await get_jwt_strategy().write_token(user)

        # Create session record for tracking
        try:
            create_user_session(db, user, request, refresh_token)
        except Exception as e:
            logger.error(f"Failed to create session for user {user.id}: {str(e)}")
            # Don't fail login if session creation fails

        # Update last login timestamp
        user.last_login_at = datetime.now(timezone.utc)
        user.login_count = (user.login_count or 0) + 1
        db.commit()

        logger.info(
            "auth_login_success",
            extra={"event_type": "auth.login.success", "ip": client_ip, "user_id": user.id},
        )

        # SEC-018: Security audit for successful login
        await SecurityAudit.log(
            event_type=SecurityEventType.AUTH_LOGIN_SUCCESS,
            user_id=user.id,
            username=user.email,
            request=request,
            details={"method": "password", "mfa_used": False},
            outcome="success",
        )

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "mfa_required": False,
            "user": {
                "id": user.id,
                "email": user.email,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "is_superuser": user.is_superuser,
                "is_active": user.is_active
            }
        }
    finally:
        db.close()


class MFALoginRequest(BaseModel):
    """Request to complete login with MFA code."""
    mfa_token: str
    code: str  # TOTP code or backup code


@router.post("/auth/login/mfa", tags=["auth"])
async def complete_mfa_login(
    mfa_data: MFALoginRequest,
    request: Request,
):
    """
    Complete login with MFA verification.

    After initial login returns mfa_required=True, use this endpoint
    with the mfa_token and a valid TOTP or backup code.
    """
    from modules.security.mfa_service import verify_mfa

    client_ip = _get_client_ip(request)

    # Verify MFA session token
    user_id = _verify_mfa_session_token(mfa_data.mfa_token)

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(id=user_id).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session")

        if not user.mfa_enabled:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="MFA not enabled")

        # Verify MFA code
        success, code_type = verify_mfa(user, mfa_data.code, db)
        if not success:
            logger.info(
                "auth_mfa_failed",
                extra={"event_type": "auth.mfa.failed", "ip": client_ip, "user_id": user.id},
            )
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid MFA code")

        # Clear failed login attempts on successful MFA
        record_successful_login(user, db)

        # Issue tokens
        refresh_token = issue_refresh_token(user)
        _load_user_memberships_for_token(db, user)
        access_token = await get_jwt_strategy().write_token(user)

        # Create session
        try:
            create_user_session(db, user, request, refresh_token)
        except Exception as e:
            logger.error(f"Failed to create session for user {user.id}: {str(e)}")

        # Update login stats
        user.last_login_at = datetime.now(timezone.utc)
        user.login_count = (user.login_count or 0) + 1
        db.commit()

        logger.info(
            "auth_mfa_success",
            extra={"event_type": "auth.mfa.success", "ip": client_ip, "user_id": user.id, "code_type": code_type},
        )

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "user": {
                "id": user.id,
                "email": user.email,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "is_superuser": user.is_superuser,
                "is_active": user.is_active,
            },
        }
    finally:
        db.close()


# Custom registration endpoint
@router.post("/auth/register", tags=["auth"])
async def custom_register(
    register_data: RegisterRequest,
    request: Request,
    x_ecosystem_id: Optional[int] = Header(default=None, alias="X-Ecosystem-ID"),
):
    from modules.cascading_config import CascadingConfigManager
    from sqlalchemy import func
    from modules.participation import ensure_user_membership

    db = SessionLocal()
    try:
        target_ecosystem = _resolve_target_ecosystem(
            db,
            ecosystem_slug=register_data.ecosystem_slug,
            ecosystem_id=x_ecosystem_id,
        )
        target_ecosystem_id = target_ecosystem.id if target_ecosystem else 1

        cfg = CascadingConfigManager(db)
        participation_policy, _, _ = cfg.get_participation_config(target_ecosystem_id)
        human_policy = participation_policy.get("human", {})

        # Legacy env var fallback (for backward compatibility)
        allow_open_env = (os.getenv("ALLOW_OPEN_REGISTRATION", "false") or "").strip().lower() == "true"

        if not target_ecosystem and not allow_open_env:
            raise HTTPException(
                status_code=403,
                detail="Registration requires ecosystem context. Start from an ecosystem join page or invite link.",
            )

        if target_ecosystem and not human_policy.get("self_signup_enabled", False) and not allow_open_env:
            raise HTTPException(
                status_code=403,
                detail="Registration is disabled. Use an invite link to join an ecosystem."
            )

        if target_ecosystem and human_policy.get("invite_required", True) and not allow_open_env:
            raise HTTPException(
                status_code=403,
                detail="Registration requires an invitation. Use an invite link to join an ecosystem."
            )

        _validate_human_participation_email_policy(register_data.email, human_policy)

        # Check daily registration limit
        daily_limit = human_policy.get('daily_limit', 100)
        if daily_limit > 0:
            today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            registrations_today = db.query(func.count(User.id)).filter(
                User.created_at >= today_start
            ).scalar() or 0

            if registrations_today >= daily_limit:
                raise HTTPException(
                    status_code=429,
                    detail="Daily registration limit reached. Please try again tomorrow."
                )

        # Check if user already exists
        existing_user = db.query(User).filter_by(email=register_data.email).first()
        if existing_user:
            raise HTTPException(status_code=400, detail="User with this email already exists")

        if target_ecosystem:
            _enforce_ecosystem_member_limit(db, target_ecosystem.id, human_policy)

        # Create new user
        hashed_password = pwd_context.hash(register_data.password)

        # Generate username from email if not provided
        username = register_data.email.split('@')[0]
        # Ensure username uniqueness
        counter = 1
        original_username = username
        while db.query(User).filter_by(username=username).first():
            username = f"{original_username}{counter}"
            counter += 1

        user = User(
            email=register_data.email,
            username=username,
            hashed_password=hashed_password,
            is_active=True,
            is_superuser=False,
            timezone="UTC",
            language_preference="en",
            ui_theme="light",
            notification_preferences={
                "email_notifications": True,
                "push_notifications": True,
                "task_updates": True
            },
            privacy_settings={
                "profile_public": False,
                "show_online_status": False,
                "activity_visible": False,
                "data_analytics": True
            },
            login_count=0
        )
        db.add(user)
        db.flush()

        membership = None
        if target_ecosystem:
            membership = ensure_user_membership(
                db,
                user_id=user.id,
                ecosystem_id=target_ecosystem.id,
                role_slug=participation_policy.get("roles", {}).get("default_human_role_slug")
                or human_policy.get("default_role_slug"),
                fallback_role="member",
            )

        db.commit()
        db.refresh(user)
        if membership:
            db.refresh(membership)

        # Create ActivityPub actor for user if federation is enabled
        if user.ap_federation_enabled:
            try:
                from modules.activitypub.actors import ActorService
                actor_service = ActorService(db)
                import asyncio
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    asyncio.create_task(actor_service.create_actor_for_user(user))
                else:
                    asyncio.run(actor_service.create_actor_for_user(user))
            except Exception as e:
                # Don't fail registration if AP actor creation fails
                logger.warning(f"Failed to create ActivityPub actor for user {user.id}: {e}")

        logger.info(
            "auth_registration_success",
            extra={
                "event_type": "auth.register.success",
                "ip": _get_client_ip(request),
                "user_id": user.id,
            },
        )

        return {
            "message": (
                f"User registered and joined {target_ecosystem.slug}"
                if target_ecosystem
                else "User registered successfully"
            ),
            "user": {
                "id": user.id,
                "email": user.email,
                "is_active": user.is_active
            },
            "ecosystem": (
                {
                    "id": target_ecosystem.id,
                    "slug": target_ecosystem.slug,
                    "role": membership.display_role if membership else None,
                }
                if target_ecosystem
                else None
            ),
        }
    finally:
        db.close()

# Custom current_active_user that works with our JWT tokens
def _stamp_authenticated_actor(request: Request, user: "User") -> None:
    """
    Record the *validated* principal on ``request.state`` so request/traffic
    logging can attribute the actor without trusting the spoofable
    ``X-User-ID`` header.

    The header is unauthenticated at the middleware layer (it is set only by
    internal service-to-service callers — see ``modules/mcp/client_manager.py``)
    and is therefore forgeable by any external client. ``modules/middleware.py``
    reads ``request.state.auth_user_id`` back after the route runs, which is the
    one point where a signature-verified user is known. Best-effort: this must
    never raise into the auth path.
    """
    try:
        request.state.auth_user_id = int(user.id)
        request.state.auth_is_superuser = bool(getattr(user, "is_superuser", False))
    except Exception:
        pass


async def current_active_user(request: Request) -> User:
    """Get the current active user from JWT token"""
    # Dev-only local auth (cookie-based). Production images should not include the module.
    if local_dev_auth:
        user = local_dev_auth.try_authenticate_request(request)
        if user is not None:
            logger.debug(f"[AUTH] Local dev auth succeeded for user {user.id} on {request.url.path}")
            _stamp_authenticated_actor(request, user)
            return user

    token = _get_access_token_from_request(request)
    if not token:
        # Log detailed info about the missing token
        has_auth_header = bool(request.headers.get("Authorization"))
        has_cookie = bool(request.cookies.get("auth"))
        logger.warning(
            f"[AUTH] 401 No token found for {request.method} {request.url.path} "
            f"(auth_header={has_auth_header}, auth_cookie={has_cookie}, "
            f"origin={request.headers.get('origin', 'none')}, "
            f"referer={request.headers.get('referer', 'none')[:100] if request.headers.get('referer') else 'none'})"
        )
        raise HTTPException(status_code=401, detail="Invalid authentication credentials")
    try:
        payload = jwt.decode(
            token,
            SECRET,
            algorithms=["HS256"],
            options={"require": ["exp"]},
        )
        user_id = int(payload.get("sub"))

        db = SessionLocal()
        try:
            user = db.query(User).filter_by(id=user_id, is_active=True).first()
            if not user:
                logger.warning(f"[AUTH] 401 User not found or inactive (user_id={user_id}) for {request.url.path}")
                raise HTTPException(status_code=401, detail="User not found or inactive")
            logger.debug(f"[AUTH] Authenticated user {user.id} ({user.email}) for {request.url.path}")
            _stamp_authenticated_actor(request, user)
            return user
        finally:
            db.close()
    except jwt.ExpiredSignatureError:
        logger.warning(f"[AUTH] 401 Expired token for {request.method} {request.url.path}")
        raise HTTPException(
            status_code=401,
            detail="Token expired",
            headers={"WWW-Authenticate": "Bearer"}
        )
    except jwt.PyJWTError as e:
        logger.warning(f"[AUTH] 401 Invalid token for {request.method} {request.url.path}: {e}")
        raise HTTPException(
            status_code=401,
            detail="Invalid token",
            headers={"WWW-Authenticate": "Bearer"}
        )


async def get_current_user_optional(request: Request) -> Optional[User]:
    """
    Get the current user if authenticated, None otherwise.

    Use this for endpoints that support both authenticated and unauthenticated
    access (e.g., federation endpoints that fall back to user auth).
    """
    # Dev-only local auth
    if local_dev_auth:
        user = local_dev_auth.try_authenticate_request(request)
        if user is not None:
            _stamp_authenticated_actor(request, user)
            return user

    token = _get_access_token_from_request(request)
    if not token:
        return None

    try:
        payload = jwt.decode(
            token,
            SECRET,
            algorithms=["HS256"],
            options={"require": ["exp"]},
        )
        user_id = int(payload.get("sub"))

        db = SessionLocal()
        try:
            user = db.query(User).filter_by(id=user_id, is_active=True).first()
            if user is not None:
                _stamp_authenticated_actor(request, user)
            return user  # May be None if user not found
        finally:
            db.close()
    except (jwt.ExpiredSignatureError, jwt.PyJWTError):
        return None


# Custom me endpoint
@router.get("/auth/me", tags=["auth"])
async def get_current_user(user: User = Depends(current_active_user)):
    return {
        "id": user.id,
        "email": user.email,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "avatar_url": user.avatar_url,
        "bio": user.bio,
        "timezone": user.timezone,
        "language_preference": user.language_preference,
        "ui_theme": user.ui_theme,
        "notification_preferences": user.notification_preferences,
        "privacy_settings": user.privacy_settings,
        "is_superuser": user.is_superuser,  # Added for permission checks
        "is_active": user.is_active,
        "last_login_at": user.last_login_at,
        "login_count": user.login_count,
        "created_at": user.created_at,
        "updated_at": user.updated_at
    }

# Custom current_superuser that works with our JWT tokens
async def current_superuser(request: Request) -> User:
    """Get the current superuser from JWT token"""
    user = await current_active_user(request)
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser access required")
    return user

# --- Helper: Issue and set refresh token ---
def issue_refresh_token(user):
    payload = {
        "sub": str(user.id),
        # Include iat/jti so rotations within the same second still produce distinct tokens.
        "iat": int(datetime.now(timezone.utc).timestamp()),
        "jti": str(uuid.uuid4()),
        "exp": datetime.now(timezone.utc) + timedelta(seconds=REFRESH_TOKEN_EXPIRE_SECONDS),
    }
    return jwt.encode(payload, REFRESH_SECRET, algorithm="HS256")

def set_refresh_token_cookie(response: Response, refresh_token: str):
    """
    Set the HttpOnly refresh token cookie.

    For subdomain-based multi-tenancy:
    - In production, sets domain=".laborforge.io" so cookies work across all subdomains
    - In development, no domain is set (localhost doesn't support cookie domain)
    """
    cookie_kwargs = {
        "key": "refresh_token",
        "value": refresh_token,
        "httponly": True,
        "secure": _default_cookie_secure(),
        "samesite": _default_cookie_samesite(),
        "max_age": REFRESH_TOKEN_EXPIRE_SECONDS,
        "path": "/",
    }
    if _COOKIE_DOMAIN:
        cookie_kwargs["domain"] = _COOKIE_DOMAIN

    response.set_cookie(**cookie_kwargs)


@router.post("/auth/login-cookie", tags=["auth"])
async def login_cookie(
    login_data: LoginRequest,
    request: Request,
    response: Response,
):
    """
    Browser-first login:
    - Sets HttpOnly cookie `auth` (access token)
    - Sets HttpOnly cookie `refresh_token` (refresh token)
    - Returns user info only (no tokens in body)
    """
    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"auth:login_cookie:{client_ip}:{_hash_email(login_data.email)}", RL_LOGIN)

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=login_data.email).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

        # Check if account is locked
        is_locked, remaining_seconds = check_account_locked(user)
        if is_locked:
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail={
                    "error": "Account temporarily locked",
                    "code": "account_locked",
                    "retry_after_seconds": remaining_seconds,
                    "message": f"Too many failed login attempts. Try again in {remaining_seconds // 60 + 1} minutes.",
                },
            )

        # Seeded users may intentionally have no password (SSO-only). Treat as invalid for password login.
        if not user.hashed_password:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

        if not pwd_context.verify(login_data.password, user.hashed_password):
            # Record failed attempt
            now_locked, lockout_seconds = record_failed_login(user, db, client_ip)
            if now_locked:
                raise HTTPException(
                    status_code=status.HTTP_423_LOCKED,
                    detail={
                        "error": "Account temporarily locked",
                        "code": "account_locked",
                        "retry_after_seconds": lockout_seconds,
                        "message": f"Too many failed login attempts. Try again in {lockout_seconds // 60 + 1} minutes.",
                    },
                )
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

        if not user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account is disabled")

        # Check if MFA is required
        if user.mfa_enabled:
            logger.info(
                "auth_login_cookie_mfa_required",
                extra={"event_type": "auth.login.cookie.mfa_required", "ip": client_ip, "user_id": user.id},
            )
            return {
                "mfa_required": True,
                "mfa_token": _generate_mfa_session_token(user.id),
                "user": {
                    "id": user.id,
                    "email": user.email,
                },
            }

        # Clear failed login attempts on success
        record_successful_login(user, db)

        refresh_token = issue_refresh_token(user)
        _load_user_memberships_for_token(db, user)
        access_token = await get_jwt_strategy().write_token(user)

        # Server-side refresh tracking + cookies
        try:
            create_user_session(db, user, request, refresh_token)
        except Exception as e:
            logger.error("Failed to create session for user %s: %s", user.id, e)

        _set_auth_cookie(response, access_token)
        set_refresh_token_cookie(response, refresh_token)

        user.last_login_at = datetime.now(timezone.utc)
        user.login_count = (user.login_count or 0) + 1
        db.commit()

        logger.info(
            "auth_login_cookie_success",
            extra={"event_type": "auth.login.cookie.success", "ip": client_ip, "user_id": user.id},
        )

        # SEC-018: Security audit for successful cookie login
        await SecurityAudit.log(
            event_type=SecurityEventType.AUTH_LOGIN_SUCCESS,
            user_id=user.id,
            username=user.email,
            request=request,
            details={"method": "password", "transport": "cookie", "mfa_used": False},
            outcome="success",
        )

        return {
            "mfa_required": False,
            "user": {
                "id": user.id,
                "email": user.email,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "is_superuser": user.is_superuser,
                "is_active": user.is_active,
            }
        }
    finally:
        db.close()


@router.post("/auth/login-cookie/mfa", tags=["auth"])
async def complete_mfa_login_cookie(
    mfa_data: MFALoginRequest,
    request: Request,
    response: Response,
):
    """
    Complete cookie-based login with MFA verification.
    Sets HttpOnly cookies on success.
    """
    from modules.security.mfa_service import verify_mfa

    client_ip = _get_client_ip(request)

    # Verify MFA session token
    user_id = _verify_mfa_session_token(mfa_data.mfa_token)

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(id=user_id).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session")

        if not user.mfa_enabled:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="MFA not enabled")

        # Verify MFA code
        success, code_type = verify_mfa(user, mfa_data.code, db)
        if not success:
            logger.info(
                "auth_mfa_cookie_failed",
                extra={"event_type": "auth.mfa.cookie.failed", "ip": client_ip, "user_id": user.id},
            )
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid MFA code")

        # Clear failed login attempts
        record_successful_login(user, db)

        # Issue tokens and set cookies
        refresh_token = issue_refresh_token(user)
        _load_user_memberships_for_token(db, user)
        access_token = await get_jwt_strategy().write_token(user)

        try:
            create_user_session(db, user, request, refresh_token)
        except Exception as e:
            logger.error("Failed to create session for user %s: %s", user.id, e)

        _set_auth_cookie(response, access_token)
        set_refresh_token_cookie(response, refresh_token)

        user.last_login_at = datetime.now(timezone.utc)
        user.login_count = (user.login_count or 0) + 1
        db.commit()

        logger.info(
            "auth_mfa_cookie_success",
            extra={"event_type": "auth.mfa.cookie.success", "ip": client_ip, "user_id": user.id, "code_type": code_type},
        )

        return {
            "user": {
                "id": user.id,
                "email": user.email,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "is_superuser": user.is_superuser,
                "is_active": user.is_active,
            },
        }
    finally:
        db.close()


@router.post("/auth/refresh-cookie", tags=["auth"])
async def refresh_cookie(request: Request, response: Response):
    """
    Browser-first refresh:
    - Reads HttpOnly cookie refresh_token
    - Rotates refresh token server-side
    - Updates cookies: `auth` + `refresh_token`
    """
    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"auth:refresh_cookie:{client_ip}", RL_REFRESH)

    refresh_token = request.cookies.get("refresh_token") if request.cookies else None
    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No refresh token")

    try:
        payload = jwt.decode(refresh_token, REFRESH_SECRET, algorithms=["HS256"])
        user_id = int(payload.get("sub"))
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

    db = SessionLocal()
    try:
        _require_active_refresh_session(db, user_id=user_id, refresh_token=refresh_token)
        user = db.query(User).filter_by(id=user_id).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

        # Deactivate old session (best-effort)
        try:
            old_hash = _get_refresh_token_hash(refresh_token)
            old_session = (
                db.query(UserSession)
                .filter_by(user_id=user_id, session_token_hash=old_hash, is_active=True)
                .first()
            )
            if old_session:
                old_session.is_active = False
                db.commit()
        except Exception:
            db.rollback()

        new_refresh_token = issue_refresh_token(user)
        _load_user_memberships_for_token(db, user)
        access_token = await get_jwt_strategy().write_token(user)

        # Track new refresh token as a session
        try:
            create_user_session(db, user, request, new_refresh_token)
        except Exception:
            db.rollback()

        _set_auth_cookie(response, access_token)
        set_refresh_token_cookie(response, new_refresh_token)

        logger.info(
            "auth_refresh_cookie_success",
            extra={"event_type": "auth.refresh.cookie.success", "ip": client_ip, "user_id": user_id},
        )

        return {"status": "ok"}
    finally:
        db.close()

# --- Refresh Token Endpoint (rotation) ---
class RefreshRequest(BaseModel):
    refresh_token: str


class AcceptInviteRequest(BaseModel):
    token: str
    email: str
    password: str

@router.post("/auth/refresh", tags=["auth"])
async def refresh_token(request: Request, payload: RefreshRequest):
    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"auth:refresh:{client_ip}", RL_REFRESH)

    refresh_token = payload.refresh_token
    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No refresh token")
    try:
        payload = jwt.decode(refresh_token, REFRESH_SECRET, algorithms=["HS256"])
        user_id = payload.get("sub")
        db = SessionLocal()
        try:
            # Enforce that this refresh token corresponds to an active server-side session
            _require_active_refresh_session(db, user_id=int(user_id), refresh_token=refresh_token)

            user = db.query(User).filter_by(id=int(user_id)).first()
            if not user:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

            # Rotate: deactivate old session, create a new refresh token + session
            try:
                old_hash = _get_refresh_token_hash(refresh_token)
                old_session = (
                    db.query(UserSession)
                    .filter_by(user_id=int(user_id), session_token_hash=old_hash, is_active=True)
                    .first()
                )
                if old_session:
                    old_session.is_active = False
                    db.commit()
            except Exception:
                db.rollback()

            new_refresh_token = issue_refresh_token(user)
            try:
                # best-effort: create a minimal request object for session metadata
                create_user_session(db, user, request, new_refresh_token)
            except Exception:
                db.rollback()

            _load_user_memberships_for_token(db, user)
            access_token = await get_jwt_strategy().write_token(user)
            logger.info(
                "auth_refresh_success",
                extra={"event_type": "auth.refresh.success", "ip": client_ip, "user_id": int(user_id)},
            )

            # SEC-018: Security audit for token refresh
            await SecurityAudit.log(
                event_type=SecurityEventType.AUTH_TOKEN_REFRESH,
                user_id=int(user_id),
                request=request,
                outcome="success",
            )

            return {"access_token": access_token, "refresh_token": new_refresh_token}
        finally:
            db.close()
    except jwt.PyJWTError:
        # SEC-018: Security audit for failed token refresh
        await SecurityAudit.log(
            event_type=SecurityEventType.AUTH_TOKEN_REFRESH,
            request=request,
            details={"reason": "invalid_token"},
            outcome="failure",
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")


@router.post("/auth/logout", tags=["auth"])
async def logout_current_session(
    request: Request,
    user: User = Depends(current_active_user),
):
    """
    Best-effort logout.
    If a refresh_token is present (cookie or body in client-managed storage), client should clear it.
    This endpoint supports server-side revocation when refresh token is provided via cookie.
    """
    # Optional: support refresh_token cookie if client chooses to store it there.
    refresh_cookie = request.cookies.get("refresh_token") if request.cookies else None

    response = JSONResponse(content={"status": "ok"})

    db = SessionLocal()
    try:
        if refresh_cookie:
            token_hash = _get_refresh_token_hash(refresh_cookie)
            sess = (
                db.query(UserSession)
                .filter_by(user_id=user.id, session_token_hash=token_hash, is_active=True)
                .first()
            )
            if sess:
                sess.is_active = False
                db.commit()
        _clear_auth_cookie(response)

        # SEC-018: Security audit for logout
        await SecurityAudit.log(
            event_type=SecurityEventType.AUTH_LOGOUT,
            user_id=user.id,
            username=user.email,
            request=request,
            details={"session_invalidated": refresh_cookie is not None},
            outcome="success",
        )

        return response
    finally:
        db.close()

# Example protected endpoint for superuser
@router.get("/protected-superadmin")
async def protected_superadmin(user: User = Depends(current_superuser)):
    return {"msg": "Superadmin only!"}

# --- RBAC Dependencies ---
def get_current_superuser(user: User = Depends(current_active_user)):
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superadmin only")
    return user

async def get_current_ecosystem_admin(request: Request):
    """
    Backward-compatible dependency: require ecosystem admin for the request ecosystem context.

    IMPORTANT: This now uses canonical ecosystem resolution:
    - path ecosystem_id / ecosystem_slug wins
    - X-Ecosystem-ID is fallback only
    - mismatches are rejected with 400
    """
    # Preserve async shape for existing call sites; delegate to sync helpers.
    user = await current_active_user(request)
    db = SessionLocal()
    try:
        ecosystem_id = require_ecosystem_id(request=request, db=db)
        require_ecosystem_admin_or_superuser(db=db, user=user, ecosystem_id=ecosystem_id)
        return user
    finally:
        db.close()

# --- Superadmin endpoint: Create an ecosystem ---
# Deprecated alias — prefer POST /api/admin/ecosystems (same validation + service spine).
@router.post("/admin/ecosystems", tags=["admin"], deprecated=True)
async def create_ecosystem(
    name: str,
    slug: str = None,
    description: str = None,
    ecosystem_prompt: str = None,
    logo_url: str = None,
    website_url: str = None,
    contact_email: str = None,
    settings: dict = None,
    is_active: bool = True,
    primary_agent_id: int = None,
    user: User = Depends(current_superuser),
):
    """Create a new ecosystem (deprecated — use POST /api/admin/ecosystems)."""
    from modules.api.ecosystem_create_shared import (
        create_ecosystem_via_service,
        ecosystem_create_response,
    )
    from modules.cascading_config import CascadingConfigManager
    from sqlalchemy import func

    db = SessionLocal()
    try:
        # Check feature flags for ecosystem creation
        cfg = CascadingConfigManager(db)
        flags, _, _ = cfg.get_feature_flags(1)  # System-wide flags
        eco_flags = flags.get('ecosystem_management', {})

        # Check if ecosystem creation is enabled
        if not eco_flags.get('creation_enabled', True):
            raise HTTPException(
                status_code=403,
                detail="Ecosystem creation is currently disabled."
            )

        # Check if superuser is required (non-superusers checked at dependency level,
        # but we can add extra validation here for non-superuser ecosystem admins if needed)
        require_superuser = eco_flags.get('require_superuser', True)
        if require_superuser and not user.is_superuser:
            raise HTTPException(
                status_code=403,
                detail="Only superusers can create new ecosystems."
            )

        # Check max ecosystems per user (for non-superusers)
        if not user.is_superuser:
            max_per_user = eco_flags.get('max_ecosystems_per_user', 1)
            if max_per_user > 0:
                # Count ecosystems where user is admin/owner
                user_ecosystem_count = db.query(func.count(UserEcosystemMembership.id)).filter(
                    UserEcosystemMembership.user_id == user.id,
                    UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
                ).scalar() or 0

                if user_ecosystem_count >= max_per_user:
                    raise HTTPException(
                        status_code=403,
                        detail=f"You have reached the maximum number of ecosystems ({max_per_user}) you can create."
                    )

        result = create_ecosystem_via_service(
            db,
            name=name,
            slug=slug,
            description=description,
            ecosystem_prompt=ecosystem_prompt,
            logo_url=logo_url,
            website_url=website_url,
            contact_email=contact_email,
            settings=settings,
            is_active=is_active,
            primary_agent_id=primary_agent_id,
            user_id=user.id if user else None,
        )
        if not result.success or result.entity is None:
            raise HTTPException(
                status_code=400,
                detail=result.error or "Failed to create ecosystem",
            )
        return ecosystem_create_response(result.entity, iso_timestamps=True)
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Error creating ecosystem: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Error creating ecosystem")
    finally:
        db.close()

@router.get("/admin/ecosystems/{ecosystem_id}", tags=["admin"])
async def get_ecosystem(ecosystem_id: int, user: User = Depends(current_superuser)):
    """Get ecosystem details"""
    logger.info("AUTH_GET_ECOSYSTEM: entered with ecosystem_id=%s", ecosystem_id)

    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            db.close()
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Centralized vector defaults (avoid relying on deprecated/unused model columns)
        try:
            from modules.cascading_config import CascadingConfigManager

            cfg = CascadingConfigManager()
            resolved_default_chunk_size = cfg.get_vector_setting(ecosystem_id, "default_chunk_size", 512)
            resolved_default_chunk_overlap = cfg.get_vector_setting(ecosystem_id, "default_chunk_overlap", 100)
            resolved_default_vector_collection = cfg.get_vector_setting(ecosystem_id, "default_vector_collection", "default")
        except Exception:
            resolved_default_chunk_size = None
            resolved_default_chunk_overlap = None
            resolved_default_vector_collection = None

        return {
            "id": ecosystem.id,
            "name": ecosystem.name,
            "slug": ecosystem.slug,
            "description": ecosystem.description,
            "system_prompt": ecosystem.system_prompt,
            "ecosystem_prompt": ecosystem.ecosystem_prompt,
            "logo_url": ecosystem.logo_url,
            "website_url": ecosystem.website_url,
            "contact_email": ecosystem.contact_email,
            "settings": ecosystem.settings,
            "is_active": ecosystem.is_active,
            "primary_agent_id": ecosystem.primary_agent_id,
            "default_embedding_model": (cfg.get_vector_setting(ecosystem_id, "default_embedding_model", None) if 'cfg' in locals() and cfg else None),
            "default_chunk_size": resolved_default_chunk_size,
            "default_chunk_overlap": resolved_default_chunk_overlap,
            "default_vector_collection": resolved_default_vector_collection,
            "created_at": ecosystem.created_at,
            "updated_at": ecosystem.updated_at
        }
    except Exception as e:
        db.close()
        raise HTTPException(status_code=500, detail="Error retrieving ecosystem")

class EcosystemUpdateRequest(BaseModel):
    name: str | None = None
    slug: str | None = None
    description: str | None = None
    system_prompt: str | None = None
    ecosystem_prompt: str | None = None
    logo_url: str | None = None
    website_url: str | None = None
    contact_email: str | None = None
    settings: dict | None = None
    is_active: bool | None = None
    primary_agent_id: int | None = None

    class Config:
        # Allow extra fields to be ignored rather than causing validation errors
        extra = "ignore"

# Note: Duplicate of admin route removed to avoid ambiguity. Keep admin.py as source of truth.
@router.put("/admin/ecosystems/{ecosystem_id}", tags=["admin"])
async def update_ecosystem_auth(
    request: EcosystemUpdateRequest,
    ecosystem_id: int,
    user: User = Depends(current_superuser)
):
    """Update ecosystem details"""
    # Debug logging (no stdout prints; avoid emojis in logs)
    logger.debug("AUTH_ECOSYSTEM_UPDATE: entered ecosystem_id=%s user_id=%s", ecosystem_id, user.id)

    # user is already validated as superuser by dependency

    logger.debug(
        "AUTH_ECOSYSTEM_UPDATE: superuser proceeding name=%s description_present=%s settings_present=%s",
        request.name,
        request.description is not None,
        request.settings is not None,
    )

    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            db.close()
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Debug: Log what was received
        logger.debug("ECOSYSTEM_UPDATE: received request ecosystem_id=%s", ecosystem_id)
        logger.debug(
            "ECOSYSTEM_UPDATE: fields name=%s description_present=%s settings_present=%s",
            request.name,
            request.description is not None,
            request.settings is not None,
        )
        if request.settings:
            logger.debug("ECOSYSTEM_UPDATE: settings keys=%s", list(request.settings.keys()))
            if 'name' in request.settings:
                logger.debug("ECOSYSTEM_UPDATE: settings contains name=%s", request.settings["name"])

        logger.debug("ECOSYSTEM_UPDATE: found ecosystem name=%s", ecosystem.name)

        # Update fields if provided
        if request.name is not None:
            logger.debug("ECOSYSTEM_UPDATE: updating name to=%s", request.name)
            ecosystem.name = request.name
        if request.slug is not None:
            # Check if new slug conflicts with existing ecosystem
            existing = db.query(Ecosystem).filter_by(slug=request.slug).first()
            if existing and existing.id != ecosystem_id:
                db.close()
                raise HTTPException(status_code=400, detail=f"Ecosystem with slug '{request.slug}' already exists")
            ecosystem.slug = request.slug
        if request.description is not None:
            logger.debug("ECOSYSTEM_UPDATE: updating description")
            ecosystem.description = request.description
        if request.system_prompt is not None:
            ecosystem.system_prompt = request.system_prompt
        if request.ecosystem_prompt is not None:
            ecosystem.ecosystem_prompt = request.ecosystem_prompt
        if request.logo_url is not None:
            ecosystem.logo_url = request.logo_url
        if request.website_url is not None:
            ecosystem.website_url = request.website_url
        if request.contact_email is not None:
            ecosystem.contact_email = request.contact_email

        # Debug: Log what was received
        logger.info("ECOSYSTEM_UPDATE: received request with ecosystem_id=%s", ecosystem_id)
        logger.info(
            "ECOSYSTEM_UPDATE: request fields: name=%s, description_present=%s, settings_present=%s",
            request.name,
            request.description is not None,
            request.settings is not None,
        )
        if request.settings:
            logger.info("ECOSYSTEM_UPDATE: settings keys=%s", list(request.settings.keys()))
            if 'name' in request.settings:
                logger.info("ECOSYSTEM_UPDATE: settings contains name=%s", request.settings.get("name"))

        logger.info("ECOSYSTEM_UPDATE: found ecosystem=%s", ecosystem.name)

        # Update fields if provided
        if request.name is not None:
            logger.info("ECOSYSTEM_UPDATE: updating name to=%s", request.name)
            ecosystem.name = request.name
        if request.slug is not None:
            # Check if new slug conflicts with existing ecosystem
            existing = db.query(Ecosystem).filter_by(slug=request.slug).first()
            if existing and existing.id != ecosystem_id:
                db.close()
                raise HTTPException(status_code=400, detail=f"Ecosystem with slug '{request.slug}' already exists")
            ecosystem.slug = request.slug
        if request.description is not None:
            logger.info("ECOSYSTEM_UPDATE: updating description")
            ecosystem.description = request.description
        if request.system_prompt is not None:
            ecosystem.system_prompt = request.system_prompt
        if request.ecosystem_prompt is not None:
            ecosystem.ecosystem_prompt = request.ecosystem_prompt
        if request.logo_url is not None:
            ecosystem.logo_url = request.logo_url
        if request.website_url is not None:
            ecosystem.website_url = request.website_url
        if request.contact_email is not None:
            ecosystem.contact_email = request.contact_email
        if request.settings is not None:
            logger.info("ECOSYSTEM_UPDATE: merging settings with %s keys", len(request.settings))
            # Merge settings instead of overwriting to preserve provider_configs and other seeded data
            if ecosystem.settings is None:
                ecosystem.settings = {}
            ecosystem.settings.update(request.settings)
        if request.is_active is not None:
            ecosystem.is_active = request.is_active
        if request.primary_agent_id is not None:
            ecosystem.primary_agent_id = request.primary_agent_id

        logger.info("ECOSYSTEM_UPDATE: committing changes")
        db.commit()
        db.refresh(ecosystem)
        db.close()

        # Invalidate cached provider data since ecosystem settings changed
        try:
            from modules.api.settings import _invalidate_provider_cache
            _invalidate_provider_cache(ecosystem_id=ecosystem_id)
            logger.info("ECOSYSTEM_UPDATE: invalidated provider cache for ecosystem %s", ecosystem_id)
        except Exception as cache_error:
            logger.warning("ECOSYSTEM_UPDATE: failed to invalidate provider cache: %s", cache_error)

        logger.info("ECOSYSTEM_UPDATE: successfully updated ecosystem=%s", ecosystem.name)
        return {
            "id": ecosystem.id,
            "name": ecosystem.name,
            "slug": ecosystem.slug,
            "description": ecosystem.description,
            "system_prompt": ecosystem.system_prompt,
            "ecosystem_prompt": ecosystem.ecosystem_prompt,
            "logo_url": ecosystem.logo_url,
            "website_url": ecosystem.website_url,
            "contact_email": ecosystem.contact_email,
            "settings": ecosystem.settings,
            "is_active": ecosystem.is_active,
            "primary_agent_id": ecosystem.primary_agent_id,
            "created_at": ecosystem.created_at,
            "updated_at": ecosystem.updated_at
        }
    except Exception as e:
        db.rollback()
        db.close()
        raise HTTPException(status_code=500, detail="Error updating ecosystem")

# --- Superadmin endpoint: Delete an ecosystem ---
@router.delete("/admin/ecosystems/{ecosystem_id}", tags=["admin"])
async def delete_ecosystem(ecosystem_id: int, user: User = Depends(current_superuser)):
    db = SessionLocal()
    ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
    if not ecosystem:
        db.close()
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    db.delete(ecosystem)
    db.commit()
    db.close()
    return {"message": f"Ecosystem {ecosystem_id} deleted"}

# --- Superadmin endpoint: List all ecosystems ---
@router.get("/admin/ecosystems", tags=["admin"])
async def list_ecosystems(user: User = Depends(current_superuser)):
    db = SessionLocal()
    cfg = None
    try:
        from modules.cascading_config import CascadingConfigManager
        cfg = CascadingConfigManager(db)
    except Exception:
        cfg = None
    ecosystems = db.query(Ecosystem).all()
    result = [
        {
            "id": e.id, 
            "name": e.name, 
            "slug": e.slug, 
            "description": e.description,
            "system_prompt": e.system_prompt,
            "ecosystem_prompt": e.ecosystem_prompt,
            "logo_url": e.logo_url,
            "website_url": e.website_url,
            "contact_email": e.contact_email,
            "settings": e.settings,
            "is_active": e.is_active,
            "primary_agent_id": e.primary_agent_id,
            "default_embedding_model": (cfg.get_vector_setting(e.id, "default_embedding_model", None) if cfg else None),
            "default_chunk_size": (cfg.get_vector_setting(e.id, "default_chunk_size", 512) if cfg else None),
            "default_chunk_overlap": (cfg.get_vector_setting(e.id, "default_chunk_overlap", 100) if cfg else None),
            "default_vector_collection": (cfg.get_vector_setting(e.id, "default_vector_collection", "default") if cfg else None),
            "created_at": e.created_at.isoformat() if e.created_at else None,
            "updated_at": e.updated_at.isoformat() if e.updated_at else None
        }
        for e in ecosystems
    ]
    db.close()
    return result

# --- Ecosystem admin endpoint: List users in an ecosystem ---
@router.get("/ecosystems/{ecosystem_id}/users", tags=["ecosystems"])
async def list_ecosystem_users(ecosystem_id: int, user: User = Depends(get_current_ecosystem_admin)):
    db = SessionLocal()
    memberships = db.query(UserEcosystemMembership).filter_by(ecosystem_id=ecosystem_id).all()
    user_ids = [m.user_id for m in memberships]
    users = db.query(User).filter(User.id.in_(user_ids)).all()
    db.close()
    return [
        {
            "id": u.id,
            "username": u.username,
            "email": u.email,
            "first_name": u.first_name,
            "last_name": u.last_name,
            "avatar_url": u.avatar_url,
            "bio": u.bio,
            "is_active": u.is_active,
            "is_superuser": u.is_superuser,
            "is_email_verified": getattr(u, 'is_email_verified', False),
            "is_verified": getattr(u, 'is_verified', False),
            "roles": [m.role for m in memberships if m.user_id == u.id],
        }
        for u in users
    ]

# --- Email Provider Abstraction (dev-friendly, pluggable) ---
class EmailProvider:
    def __init__(self, smtp_host, smtp_port, smtp_user=None, smtp_pass=None, from_addr=None):
        self.smtp_host = smtp_host
        self.smtp_port = smtp_port
        self.smtp_user = smtp_user
        self.smtp_pass = smtp_pass
        self.from_addr = from_addr or "noreply@localhost"

    def send(self, to_email, subject, body):
        import smtplib
        from email.message import EmailMessage
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self.from_addr
        msg["To"] = to_email
        msg.set_content(body)
        with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
            if self.smtp_user and self.smtp_pass:
                server.starttls()
                server.login(self.smtp_user, self.smtp_pass)
            server.send_message(msg)

# --- Configurable email provider (dev default) ---
def get_email_provider():
    return EmailProvider(
        smtp_host=os.getenv("SMTP_HOST", "localhost"),
        smtp_port=int(os.getenv("SMTP_PORT", 25)),
        smtp_user=os.getenv("SMTP_USER", None),
        smtp_pass=os.getenv("SMTP_PASS", None),
        from_addr=os.getenv("EMAIL_FROM", "noreply@localhost"),
    )

# --- User Invitation Flow ---
# 1. Ecosystem admin invites user (creates pending membership, sends invite email)
# 2. User accepts invite (sets password, activates account)

# --- Password helpers (no passlib dependency) ---
class PasswordContext:
    def hash(self, password: str) -> str:
        return hash_password(password)

    def verify(self, password: str, hashed_password: str) -> bool:
        return verify_password(password, hashed_password)


# Back-compat: other modules/tests import `pwd_context` from here.
pwd_context = PasswordContext()
INVITE_EXPIRATION_HOURS = int(os.getenv("INVITE_EXPIRATION_HOURS", 48))


def _resolve_target_ecosystem(
    db: Session,
    *,
    ecosystem_slug: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
) -> Optional[Ecosystem]:
    if ecosystem_slug:
        return db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
    if ecosystem_id:
        return db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    return None


def _validate_human_participation_email_policy(email: str, human_policy: dict) -> None:
    allowed_domains = human_policy.get("allowed_email_domains", []) or []
    blocked_domains = human_policy.get("blocked_email_domains", []) or []
    email_domain = email.split("@")[-1].lower() if "@" in email else ""

    if allowed_domains and email_domain not in [d.lower() for d in allowed_domains]:
        raise HTTPException(
            status_code=403,
            detail="Registration is restricted to specific email domains.",
        )

    if blocked_domains and email_domain in [d.lower() for d in blocked_domains]:
        raise HTTPException(
            status_code=403,
            detail="Registration from this email domain is not allowed.",
        )


def _enforce_ecosystem_member_limit(db: Session, ecosystem_id: int, human_policy: dict) -> None:
    from sqlalchemy import func

    max_members = int(human_policy.get("max_members", 0) or 0)
    if max_members <= 0:
        return

    current_user_count = db.query(func.count(UserEcosystemMembership.id)).filter(
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).scalar() or 0

    pending_invite_count = db.query(func.count(PendingInvite.id)).filter(
        PendingInvite.ecosystem_id == ecosystem_id,
        PendingInvite.accepted == False,
        PendingInvite.expires_at > datetime.now(timezone.utc),
    ).scalar() or 0

    if (current_user_count + pending_invite_count) >= max_members:
        raise HTTPException(
            status_code=403,
            detail=f"This ecosystem has reached the maximum number of users ({max_members}).",
        )

def _build_invite_link(ecosystem_slug: str, token: str, email: str, request: Optional[Request] = None) -> str:
    # Prefer request-aware base URL; fall back to env; final fallback stays localhost for dev ergonomics.
    from modules.utils.public_base_url import get_public_base_url, get_public_base_url_from_env

    base_url = get_public_base_url(request) or get_public_base_url_from_env() or "http://localhost:8080"
    return f"{base_url}/ecosystem/{ecosystem_slug}/accept-invite?token={token}&email={email}"


def _send_invite_email_best_effort(email: str, invite_link: str) -> dict:
    """
    Best-effort email send. Tier 1 onboarding does not require email to be configured.
    Always returns a status object and never raises.
    """
    try:
        provider = get_email_provider()
        provider.send(
            to_email=email,
            subject="You're invited to join a LaborForge ecosystem!",
            body=f"Click here to join: {invite_link} (expires in {INVITE_EXPIRATION_HOURS} hours)"
        )
        return {"email_sent": True}
    except Exception as e:
        logger.warning("Invite email send failed for %s: %s", email, e)
        return {"email_sent": False, "email_error": str(e)}

@router.post("/ecosystems/{ecosystem_slug}/invite", tags=["ecosystems"])
async def invite_user_to_ecosystem(ecosystem_slug: str, email: str, request: Request, user: User = Depends(get_current_ecosystem_admin)):
    from modules.cascading_config import CascadingConfigManager
    from sqlalchemy import func

    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"auth:invite:{client_ip}:{ecosystem_slug}", RL_INVITE)
    db = SessionLocal()
    ecosystem = db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
    if not ecosystem:
        db.close()
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    ecosystem_id = ecosystem.id

    # Check feature flags for user invitations
    cfg = CascadingConfigManager(db)
    flags, _, _ = cfg.get_feature_flags(ecosystem_id)
    user_flags = flags.get('user_management', {})

    # Check if admin can invite users
    if not user_flags.get('admin_can_invite_users', True):
        db.close()
        raise HTTPException(
            status_code=403,
            detail="User invitations are currently disabled for this ecosystem."
        )

    # Check max users per ecosystem
    max_users = user_flags.get('max_users_per_ecosystem', 0)
    if max_users > 0:
        current_user_count = db.query(func.count(UserEcosystemMembership.id)).filter(
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        ).scalar() or 0

        # Also count pending invites
        pending_invite_count = db.query(func.count(PendingInvite.id)).filter(
            PendingInvite.ecosystem_id == ecosystem_id,
            PendingInvite.accepted == False,
            PendingInvite.expires_at > datetime.now(timezone.utc)
        ).scalar() or 0

        if (current_user_count + pending_invite_count) >= max_users:
            db.close()
            raise HTTPException(
                status_code=403,
                detail=f"This ecosystem has reached the maximum number of users ({max_users})."
            )

    invited_user = db.query(User).filter_by(email=email).first()
    if invited_user:
        membership = db.query(UserEcosystemMembership).filter_by(user_id=invited_user.id, ecosystem_id=ecosystem_id).first()
        if membership:
            db.close()
            return {"message": f"User {email} is already a member of this ecosystem."}
    # Create a pending invite token. The raw token goes into the email link
    # (and the response below); the database holds only its hash.
    from modules.security.token_security import generate_invite_token
    raw_invite_token, invite_token_hash = generate_invite_token()
    expires_at = datetime.now(timezone.utc) + timedelta(hours=INVITE_EXPIRATION_HOURS)
    pending = PendingInvite(token_hash=invite_token_hash, email=email, ecosystem_id=ecosystem_id, expires_at=expires_at)
    db.add(pending)
    db.commit()
    # Generate invite link using slug
    invite_link = _build_invite_link(ecosystem.slug, raw_invite_token, email, request=request)
    email_status = _send_invite_email_best_effort(email, invite_link)
    # Capture IDs before closing session (objects become detached after close)
    inviter_user_id = user.id
    invite_id = pending.id
    ecosystem_slug_value = ecosystem.slug
    db.close()
    logger.info(
        "auth_invite_created",
        extra={
            "event_type": "auth.invite.created",
            "ip": client_ip,
            "ecosystem_id": ecosystem_id,
            "inviter_user_id": inviter_user_id,
            "invitee_email_hash": _hash_email(email),
            "invite_id": invite_id,
        },
    )
    return {
        "message": f"Invite created for {email} in ecosystem {ecosystem_slug_value}",
        "invite_link": invite_link,
        **email_status
    }


# Alias route for backward compatibility with older frontend paths
@router.post("/ecosystem/{ecosystem_slug}/invite", tags=["ecosystems"])
async def invite_user_to_ecosystem_alias(ecosystem_slug: str, email: str, request: Request, user: User = Depends(get_current_ecosystem_admin)):
    return await invite_user_to_ecosystem(ecosystem_slug=ecosystem_slug, email=email, request=request, user=user)


@router.get("/ecosystems/{ecosystem_slug}/invites", tags=["ecosystems"])
async def list_ecosystem_invites(ecosystem_slug: str, user: User = Depends(get_current_ecosystem_admin)):
    """Ecosystem-admin scoped invite list (Tier 1: supports manual invite link copy)."""
    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        invites = db.query(PendingInvite).filter_by(ecosystem_id=ecosystem.id).order_by(PendingInvite.created_at.desc()).all()
        # Tokens are hashed at rest; "Tier 1: copy invite link" now requires a
        # rotate-via-resend round trip rather than reading the link off this row.
        return [
            {
                "id": i.id,
                "email": i.email,
                "created_at": i.created_at.isoformat() if i.created_at else None,
                "expires_at": i.expires_at.isoformat() if i.expires_at else None,
                "accepted": i.accepted,
            }
            for i in invites
        ]
    finally:
        db.close()


@router.delete("/ecosystems/{ecosystem_slug}/invites/{invite_id}", tags=["ecosystems"])
async def revoke_ecosystem_invite(ecosystem_slug: str, invite_id: int, user: User = Depends(get_current_ecosystem_admin)):
    """Ecosystem-admin scoped invite revoke."""
    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        invite = db.query(PendingInvite).filter_by(id=invite_id, ecosystem_id=ecosystem.id).first()
        if not invite:
            raise HTTPException(status_code=404, detail="Invite not found")

        if invite.accepted:
            raise HTTPException(status_code=400, detail="Invite already accepted and cannot be revoked")

        db.delete(invite)
        db.commit()
        return {"message": "Invite revoked"}
    finally:
        db.close()


@router.post("/ecosystems/{ecosystem_slug}/invites/{invite_id}/resend", tags=["ecosystems"])
async def resend_ecosystem_invite(ecosystem_slug: str, invite_id: int, user: User = Depends(get_current_ecosystem_admin)):
    """Ecosystem-admin scoped invite resend (best-effort email; always returns invite_link)."""
    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        invite = db.query(PendingInvite).filter_by(id=invite_id, ecosystem_id=ecosystem.id).first()
        if not invite:
            raise HTTPException(status_code=404, detail="Invite not found")

        # Resending rotates the token. We don't keep the raw value around so a
        # resend can't reuse the previous link — it issues a new one and the
        # old hash is replaced. The user gets a fresh link in their email.
        from modules.security.token_security import generate_invite_token
        raw_invite_token, invite.token_hash = generate_invite_token()
        db.commit()

        invite_link = _build_invite_link(ecosystem.slug, raw_invite_token, invite.email)
        email_status = _send_invite_email_best_effort(invite.email, invite_link)

        return {
            "message": "Invite resent" if email_status.get("email_sent") else "Invite link regenerated",
            "invite_link": invite_link,
            **email_status,
        }
    finally:
        db.close()


@router.post("/ecosystem/{ecosystem_slug}/join", tags=["ecosystems"])
async def join_ecosystem(
    ecosystem_slug: str,
    request: Request,
    user: User = Depends(current_active_user),
):
    from modules.cascading_config import CascadingConfigManager
    from modules.participation import ensure_user_membership

    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"auth:join:{client_ip}:{ecosystem_slug}", RL_ACCEPT_INVITE)
    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        participation_policy, _, _ = CascadingConfigManager(db).get_participation_config(ecosystem.id)
        human_policy = participation_policy.get("human", {})

        if not human_policy.get("self_signup_enabled", False) and not human_policy.get("request_access_enabled", False):
            raise HTTPException(
                status_code=403,
                detail="This ecosystem does not allow self-service membership.",
            )

        if human_policy.get("invite_required", True) and not human_policy.get("request_access_enabled", False):
            raise HTTPException(
                status_code=403,
                detail="This ecosystem is invite only.",
            )

        existing_membership = db.query(UserEcosystemMembership).filter_by(
            user_id=user.id,
            ecosystem_id=ecosystem.id,
        ).first()
        if existing_membership:
            return {
                "message": f"Already a member of {ecosystem.slug}",
                "membership": {
                    "ecosystem_id": ecosystem.id,
                    "ecosystem_slug": ecosystem.slug,
                    "role": existing_membership.display_role,
                },
            }

        _validate_human_participation_email_policy(user.email, human_policy)
        _enforce_ecosystem_member_limit(db, ecosystem.id, human_policy)

        membership = ensure_user_membership(
            db,
            user_id=user.id,
            ecosystem_id=ecosystem.id,
            role_slug=participation_policy.get("roles", {}).get("default_human_role_slug")
            or human_policy.get("default_role_slug"),
            fallback_role="member",
        )
        db.commit()
        db.refresh(membership)

        return {
            "message": f"Joined ecosystem {ecosystem.slug}",
            "membership": {
                "ecosystem_id": ecosystem.id,
                "ecosystem_slug": ecosystem.slug,
                "role": membership.display_role,
            },
        }
    finally:
        db.close()

@router.post("/ecosystem/{ecosystem_slug}/accept-invite", tags=["ecosystems"])
async def accept_invite(ecosystem_slug: str, payload: AcceptInviteRequest, request: Request):
    from modules.cascading_config import CascadingConfigManager
    from modules.participation import ensure_user_membership

    token = payload.token
    email = payload.email
    password = payload.password
    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"auth:accept_invite:{client_ip}", RL_ACCEPT_INVITE)
    db = SessionLocal()
    ecosystem = db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
    if not ecosystem:
        db.close()
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    ecosystem_id = ecosystem.id
    ecosystem_slug_value = ecosystem.slug
    # Validate invite token
    # Accept presents the raw token from the email link; we hash and look up.
    from modules.security.token_security import hash_token as _hash_invite_token
    try:
        token_hash_to_match = _hash_invite_token(token) if token else ""
    except ValueError:
        token_hash_to_match = ""
    pending = (
        db.query(PendingInvite)
        .filter_by(token_hash=token_hash_to_match, email=email, ecosystem_id=ecosystem_id, accepted=False)
        .first()
        if token_hash_to_match
        else None
    )
    if not pending:
        db.close()
        raise HTTPException(status_code=400, detail="Invalid or already used invite token")
    # pending.expires_at is TIMESTAMP(timezone=True); compare using timezone-aware "now"
    if pending.expires_at < datetime.now(timezone.utc):
        db.close()
        raise HTTPException(status_code=400, detail="Invite token has expired")
    user = db.query(User).filter_by(email=email).first()
    if not user:
        # Creation gate: minting a brand-new account via invite-accept honors
        # the invite-system flag. When invites are disabled (launch lockdown),
        # a still-pending token must not mint a new account. EXISTING users may
        # still accept (they skip this block) — that's membership, not creation.
        accept_flags, _, _ = CascadingConfigManager(db).get_feature_flags(ecosystem_id)
        if not accept_flags.get("user_management", {}).get("admin_can_invite_users", True):
            db.close()
            raise HTTPException(
                status_code=403,
                detail="Invitations are disabled; new accounts cannot be created.",
            )
        # Generate username from email
        username = email.split('@')[0]
        # Ensure username uniqueness
        counter = 1
        original_username = username
        while db.query(User).filter_by(username=username).first():
            username = f"{original_username}{counter}"
            counter += 1
        
        user = User(
            email=email, 
            username=username,
            hashed_password="", 
            is_active=True, 
            is_superuser=False,
            timezone="UTC",
            language_preference="en",
            ui_theme="light",
            notification_preferences={
                "email_notifications": True,
                "push_notifications": True,
                "task_updates": True
            },
            privacy_settings={
                "profile_public": False,
                "show_online_status": False,
                "activity_visible": False,
                "data_analytics": True
            },
            login_count=0
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    # Hash password
    user.hashed_password = pwd_context.hash(password)
    db.commit()
    # Add membership
    membership = db.query(UserEcosystemMembership).filter_by(user_id=user.id, ecosystem_id=ecosystem_id).first()
    if not membership:
        participation_policy, _, _ = CascadingConfigManager(db).get_participation_config(ecosystem_id)
        membership = ensure_user_membership(
            db,
            user_id=user.id,
            ecosystem_id=ecosystem_id,
            role_slug=participation_policy.get("roles", {}).get("default_invite_role_slug")
            or participation_policy.get("human", {}).get("default_role_slug"),
            fallback_role="member",
        )
        db.commit()
    # Mark invite as accepted
    pending.accepted = True
    db.commit()
    # Capture IDs before closing session (objects become detached after close)
    user_id = user.id
    invite_id = pending.id
    db.close()
    logger.info(
        "auth_invite_accepted",
        extra={
            "event_type": "auth.invite.accepted",
            "ip": client_ip,
            "ecosystem_id": ecosystem_id,
            "user_id": user_id,
            "invite_id": invite_id,
        },
    )
    return {"message": f"User {email} joined ecosystem {ecosystem_slug_value}"}

# --- Ecosystem admin endpoint: Assign/revoke admin role (mock) ---
class SetEcosystemAdminRequest(BaseModel):
    is_admin: bool


@router.post("/ecosystems/{ecosystem_id}/users/{user_id}/set-admin", tags=["ecosystems"])
async def set_ecosystem_admin(ecosystem_id: int, user_id: int, body: SetEcosystemAdminRequest, request: Request, user: User = Depends(get_current_ecosystem_admin)):
    is_admin = body.is_admin
    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"auth:set_admin:{client_ip}:{ecosystem_id}", RL_ROLE_CHANGE)
    db = SessionLocal()
    membership = db.query(UserEcosystemMembership).filter_by(user_id=user_id, ecosystem_id=ecosystem_id).first()
    if not membership:
        db.close()
        raise HTTPException(status_code=404, detail="Membership not found")
    membership.role = "admin" if is_admin else "member"
    db.commit()
    db.close()
    logger.info(
        "auth_role_changed",
        extra={
            "event_type": "auth.role.changed",
            "ip": client_ip,
            "ecosystem_id": ecosystem_id,
            "actor_user_id": user.id,
            "target_user_id": user_id,
            "new_role": membership.role,
        },
    )
    return {"user_id": user_id, "ecosystem_id": ecosystem_id, "role": membership.role} 


@router.delete("/ecosystems/{ecosystem_id}/users/{user_id}", tags=["ecosystems"])
async def remove_ecosystem_user(ecosystem_id: int, user_id: int, request: Request, user: User = Depends(get_current_ecosystem_admin)):
    """Remove a user's membership from an ecosystem.

    Admin-scoped (same auth + tenant resolution as set-admin). An admin cannot
    remove themselves (prevents accidental self-lockout).
    """
    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"auth:remove_member:{client_ip}:{ecosystem_id}", RL_ROLE_CHANGE)
    if user_id == user.id:
        raise HTTPException(status_code=400, detail="You cannot remove yourself from the ecosystem.")
    db = SessionLocal()
    try:
        membership = db.query(UserEcosystemMembership).filter_by(
            user_id=user_id, ecosystem_id=ecosystem_id
        ).first()
        if not membership:
            raise HTTPException(status_code=404, detail="Membership not found")
        db.delete(membership)
        db.commit()
        logger.info(
            "auth_member_removed",
            extra={
                "event_type": "auth.member.removed",
                "ip": client_ip,
                "ecosystem_id": ecosystem_id,
                "actor_user_id": user.id,
                "target_user_id": user_id,
            },
        )
        return {"user_id": user_id, "ecosystem_id": ecosystem_id, "removed": True}
    finally:
        db.close()


# --- User endpoints ---
@router.get("/user/ecosystems", tags=["user"])
async def get_user_ecosystems(user: User = Depends(current_active_user)):
    """Get all ecosystems that the current user is a member of, or all ecosystems if superuser"""
    db = SessionLocal()
    try:
        # If user is superuser, return all ecosystems (including inactive ones for debugging)
        if user.is_superuser:
            all_ecosystems = db.query(Ecosystem).all()
            ecosystems = []
            for ecosystem in all_ecosystems:
                # Check if user has explicit membership
                membership = db.query(UserEcosystemMembership).filter_by(
                    user_id=user.id, ecosystem_id=ecosystem.id
                ).first()
                role = membership.role if membership else "admin"  # Superusers get admin role by default

                ecosystems.append({
                    "id": ecosystem.id,
                    "name": ecosystem.name,
                    "slug": ecosystem.slug,
                    "role": role,
                    "is_active": ecosystem.is_active  # Include active status for superuser visibility
                })
            return ecosystems
        else:
            # For regular users, only return ecosystems they're explicitly members of
            memberships = db.query(UserEcosystemMembership).filter_by(user_id=user.id).all()
            ecosystems = []
            for membership in memberships:
                ecosystem = db.query(Ecosystem).filter_by(id=membership.ecosystem_id).first()
                if ecosystem:
                    ecosystems.append({
                        "id": ecosystem.id,
                        "name": ecosystem.name,
                        "slug": ecosystem.slug,
                        "role": membership.role
                    })
            return ecosystems
    finally:
        db.close()

@router.get("/ecosystems/{ecosystem_id}/users/me", tags=["ecosystems"])
async def get_current_user_in_ecosystem(
    ecosystem_id: int,
    user: User = Depends(current_active_user)
):
    """Get the current user's role in a specific ecosystem"""
    db = SessionLocal()
    try:
        # Check if ecosystem exists (superusers can access inactive ecosystems for debugging)
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        # Superusers can access any ecosystem (active or inactive) with admin role
        if user.is_superuser:
            return {
                "user_id": user.id,
                "ecosystem_id": ecosystem_id,
                "role": "admin",
                "ecosystem_active": ecosystem.is_active
            }

        # For non-superusers, ecosystem must be active
        if not ecosystem.is_active:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        # Check for explicit membership
        membership = db.query(UserEcosystemMembership).filter_by(
            user_id=user.id,
            ecosystem_id=ecosystem_id
        ).first()

        if membership:
            # User has explicit membership
            return {
                "user_id": user.id,
                "ecosystem_id": ecosystem_id,
                "role": membership.role
            }
        else:
            # Regular user without membership
            raise HTTPException(status_code=404, detail="User is not a member of this ecosystem")

    finally:
        db.close()

@router.get("/ecosystems/{ecosystem_id}/primary-agent", tags=["ecosystems"])
async def get_ecosystem_primary_agent(
    ecosystem_id: int,
    user: User = Depends(current_active_user)
):
    """Get the primary agent for the current ecosystem"""
    db = SessionLocal()
    try:
        # Check if ecosystem exists (superusers can access inactive ecosystems for debugging)
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        # Check for explicit membership or superuser access
        membership = db.query(UserEcosystemMembership).filter_by(
            user_id=user.id,
            ecosystem_id=ecosystem_id
        ).first()

        if user.is_superuser:
            # Superusers can access any ecosystem (active or inactive)
            pass
        elif not ecosystem.is_active:
            # Non-superusers cannot access inactive ecosystems
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        elif not membership:
            raise HTTPException(status_code=403, detail="Not a member of this ecosystem")
        
        # Get primary agent
        if ecosystem.primary_agent_id:
            primary_agent = db.query(Agent).filter_by(id=ecosystem.primary_agent_id).first()
            if primary_agent:
                return {
                    "id": primary_agent.id,
                    "name": primary_agent.name,
                    "slug": primary_agent.slug,
                    "persona": primary_agent.persona,
                    "instructions": primary_agent.instructions,
                    "capabilities": primary_agent.capabilities,
                    "provider": primary_agent.provider,
                    "model": primary_agent.model,
                    "tools": primary_agent.tools,
                    "confidence": primary_agent.confidence,
                    "memory_scope": primary_agent.memory_scope,
                    "enabled": primary_agent.enabled,
                    "is_platform_agent": primary_agent.is_platform_agent,
                    "ecosystem_id": primary_agent.ecosystem_id
                }
        
        # No primary agent found
        return None
        
    finally:
        db.close()

# --- Test endpoint to verify router is working ---
@router.get("/test", tags=["test"])
async def test_endpoint():
    return {"message": "Auth router is working!"}


# Ecosystem Tool Configuration Endpoints
@router.get("/ecosystems/{ecosystem_slug}/tools", tags=["ecosystems"])
async def get_ecosystem_tools(
    ecosystem_slug: str,
    user: User = Depends(current_active_user)
):
    """Get tools available for an ecosystem with their configuration status."""
    try:
        # Get ecosystem by slug
        # MCP migration: Tool registry manager removed
        
        db = SessionLocal()
        try:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            
            # Check if user has access to this ecosystem
            membership = db.query(UserEcosystemMembership).filter_by(
                user_id=user.id, ecosystem_id=ecosystem.id
            ).first()
            
            if not membership and not user.is_superuser:
                raise HTTPException(status_code=403, detail="Not a member of this ecosystem")
            
            # MCP migration: Tool configs no longer exist
                # Return empty list if no tools are configured
                return []
            
            manager = get_tool_registry_manager(db)
            tools = manager.get_ecosystem_tools(ecosystem.id)
            return tools
        finally:
            db.close()
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error in get_ecosystem_tools: {e}")
        # Return empty list on error instead of 500
        return []


@router.post("/ecosystems/{ecosystem_slug}/tools/{tool_id}/configure", tags=["ecosystems"])
async def configure_ecosystem_tool(
    ecosystem_slug: str,
    tool_id: str,
    config: ToolConfigRequest,
    user: User = Depends(current_active_user)
):
    """Configure a tool for an ecosystem."""
    try:
        # Get ecosystem by slug
        from modules.tool_registry_manager import get_tool_registry_manager
        
        db = SessionLocal()
        try:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            
            # Check if user has admin access to this ecosystem
            membership = db.query(UserEcosystemMembership).filter_by(
                user_id=user.id, ecosystem_id=ecosystem.id
            ).first()
            
            if not membership and not user.is_superuser:
                raise HTTPException(status_code=403, detail="Not a member of this ecosystem")

            if membership and membership.role not in UserEcosystemRole.admin_roles() and not user.is_superuser:
                raise HTTPException(status_code=403, detail="Admin access required")
            
            manager = get_tool_registry_manager(db)
            result = manager.configure_ecosystem_tool(
                ecosystem_id=ecosystem.id,
                tool_id=tool_id,
                config_data=config.dict() # Convert Pydantic model to dict for manager
            )
            
            if "error" in result:
                raise HTTPException(status_code=400, detail=result["error"])
            
            return {"message": result["message"]}
        finally:
            db.close()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Error configuring tool")


# =============================================================================
# EMAIL VERIFICATION
# =============================================================================


@router.post("/auth/send-verification-email", tags=["auth"])
async def send_verification_email(
    request: Request,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Send email verification link to current user.

    Rate limited to prevent abuse.
    """
    from modules.services.email_verification_service import EmailVerificationService
    from modules.utils.public_base_url import get_public_base_url

    if user.is_email_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already verified"
        )

    # Resolve the link base from THIS deployment (BASE_URL/APP_URL/FRONTEND_URL
    # env, else forwarded headers / the request itself). Never fall back to the
    # production domain: a token minted by this DB is only valid here, and any
    # clone must work without laborforge.io existing at all.
    frontend_url = get_public_base_url(request) or "http://localhost:17003"
    success, message = EmailVerificationService.resend_verification(user, db, frontend_url)

    if not success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=message
        )

    return {"message": message}


@router.post("/auth/verify-email", tags=["auth"])
async def verify_email(
    token: str,
    db: Session = Depends(get_db),
):
    """
    Verify email with token from verification link.

    No authentication required - token provides verification.
    """
    from modules.services.email_verification_service import EmailVerificationService

    user = EmailVerificationService.verify_token(token, db)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token"
        )

    return {
        "message": "Email verified successfully",
        "user_id": user.id,
        "email": user.email,
    }


@router.get("/auth/verification-status", tags=["auth"])
async def get_verification_status(
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get current email verification status.
    """
    from modules.services.email_verification_service import EmailVerificationService

    pending = EmailVerificationService.get_pending_verification(user, db)

    return {
        "is_verified": user.is_email_verified,
        "email_verified_at": user.email_verified_at,
        "has_pending_verification": pending is not None,
        "pending_expires_at": pending.expires_at if pending else None,
    }


# --- Magic-link (passwordless) login ---

class MagicLinkRequestPayload(BaseModel):
    email: str


class MagicLinkVerifyPayload(BaseModel):
    token: str


@router.post("/auth/magic-link/request", tags=["auth"])
async def request_magic_link(
    payload: MagicLinkRequestPayload,
    request: Request,
):
    """
    Email a single-use sign-in link.

    Enumeration-safe: always returns the same 200 response whether or not an
    account exists; the send happens in the background.
    """
    import asyncio
    from modules.services.magic_link_service import MagicLinkService

    client_ip = _get_client_ip(request)
    enforce_rate_limit(
        f"auth:magic-link:{client_ip}:{_hash_email(payload.email)}",
        RL_MAGIC_LINK_REQUEST,
    )

    generic_response = {
        "message": "If an account exists for that address, a sign-in link is on its way."
    }

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=payload.email).first()

        if not user or not user.is_active:
            logger.info(
                "auth_magic_link_skipped",
                extra={"event_type": "auth.magic_link.skipped", "reason": "no_user_or_inactive", "ip": client_ip, "email_hash": _hash_email(payload.email)},
            )
            return generic_response

        # A locked account stays locked for passwordless login too.
        is_locked, _ = check_account_locked(user)
        if is_locked:
            logger.info(
                "auth_magic_link_skipped",
                extra={"event_type": "auth.magic_link.skipped", "reason": "account_locked", "ip": client_ip, "user_id": user.id},
            )
            return generic_response

        if MagicLinkService.in_cooldown(user, db):
            logger.info(
                "auth_magic_link_skipped",
                extra={"event_type": "auth.magic_link.skipped", "reason": "cooldown", "ip": client_ip, "user_id": user.id},
            )
            return generic_response

        token = MagicLinkService.generate_token(user, db, requested_ip=client_ip)
        # Resolve the link base from THIS deployment (BASE_URL/APP_URL/
        # FRONTEND_URL env, else forwarded headers / the request itself). Never
        # fall back to the production domain: the token below is minted by the
        # LOCAL DB and is invalid anywhere else — a laborforge.io fallback sent
        # fresh local users a dead link that also navigated them off their own
        # stack (first-login wall, fixed 2026-07-03).
        from modules.utils.public_base_url import get_public_base_url

        frontend_url = get_public_base_url(request) or "http://localhost:17003"

        # Fire-and-forget so response timing does not reveal whether the
        # account exists; the task owns its own DB session.
        asyncio.create_task(
            MagicLinkService.send_magic_link_email(
                to_email=user.email,
                display_name=user.first_name or user.username or user.email,
                token=token,
                frontend_url=frontend_url,
            )
        )

        logger.info(
            "auth_magic_link_requested",
            extra={"event_type": "auth.magic_link.requested", "ip": client_ip, "user_id": user.id},
        )
        return generic_response
    finally:
        db.close()


@router.post("/auth/magic-link/verify", tags=["auth"])
async def verify_magic_link(
    payload: MagicLinkVerifyPayload,
    request: Request,
    response: Response,
):
    """
    Consume a magic-link token and log the user in (browser-first).

    Sets the same HttpOnly `auth` + `refresh_token` cookies as
    /auth/login-cookie; accounts with MFA enabled get the standard
    mfa_token handshake (completed via /auth/login-cookie/mfa).
    """
    from modules.services.magic_link_service import MagicLinkService

    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"auth:magic-link-verify:{client_ip}", RL_MAGIC_LINK_VERIFY)

    db = SessionLocal()
    try:
        user = MagicLinkService.verify_token(payload.token, db)

        if not user:
            logger.info(
                "auth_magic_link_failed",
                extra={"event_type": "auth.magic_link.failed", "reason": "invalid_token", "ip": client_ip},
            )
            await SecurityAudit.log(
                event_type=SecurityEventType.AUTH_LOGIN_FAILURE,
                request=request,
                details={"reason": "invalid_magic_link_token", "method": "magic_link"},
                outcome="failure",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired sign-in link",
            )

        is_locked, remaining_seconds = check_account_locked(user)
        if is_locked:
            await SecurityAudit.log(
                event_type=SecurityEventType.AUTH_LOGIN_FAILURE,
                user_id=user.id,
                request=request,
                details={"reason": "account_locked", "method": "magic_link", "remaining_seconds": remaining_seconds},
                outcome="failure",
            )
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail={
                    "error": "Account temporarily locked",
                    "code": "account_locked",
                    "retry_after_seconds": remaining_seconds,
                    "message": f"Too many failed login attempts. Try again in {remaining_seconds // 60 + 1} minutes.",
                },
            )

        if user.mfa_enabled:
            logger.info(
                "auth_magic_link_mfa_required",
                extra={"event_type": "auth.magic_link.mfa_required", "ip": client_ip, "user_id": user.id},
            )
            return {
                "mfa_required": True,
                "mfa_token": _generate_mfa_session_token(user.id),
                "user": {
                    "id": user.id,
                    "email": user.email,
                },
            }

        record_successful_login(user, db)

        refresh_token = issue_refresh_token(user)

        _load_user_memberships_for_token(db, user)
        access_token = await get_jwt_strategy().write_token(user)

        try:
            create_user_session(db, user, request, refresh_token)
        except Exception as e:
            logger.error(f"Failed to create session for user {user.id}: {str(e)}")
            # Don't fail login if session creation fails

        _set_auth_cookie(response, access_token)
        set_refresh_token_cookie(response, refresh_token)

        user.last_login_at = datetime.now(timezone.utc)
        user.login_count = (user.login_count or 0) + 1
        db.commit()

        logger.info(
            "auth_magic_link_success",
            extra={"event_type": "auth.magic_link.success", "ip": client_ip, "user_id": user.id},
        )

        await SecurityAudit.log(
            event_type=SecurityEventType.AUTH_LOGIN_SUCCESS,
            user_id=user.id,
            username=user.email,
            request=request,
            details={"method": "magic_link", "transport": "cookie", "mfa_used": False},
            outcome="success",
        )

        return {
            "mfa_required": False,
            "user": {
                "id": user.id,
                "email": user.email,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "is_superuser": user.is_superuser,
                "is_active": user.is_active,
            },
        }
    finally:
        db.close()
