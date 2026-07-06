"""
SSO (Single Sign-On) API Endpoints

Handles OAuth 2.0/OIDC authentication flows for external providers:
- Google
- Microsoft
- Apple

Uses stateless JWT state tokens for CSRF protection and horizontal scalability.
"""

import logging
import os
import jwt
import hashlib
import httpx
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, List
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, Depends, Request, Response, HTTPException, status, Query, Header
from fastapi.responses import RedirectResponse, JSONResponse
from sqlalchemy.orm import Session
from pydantic import BaseModel

from modules.database import get_db, SessionLocal
from modules.models import User, OAuthProviderConfig, Ecosystem, UserEcosystemMembership
from modules.api.auth import get_jwt_strategy, current_active_user, SECRET
from modules.api.auth import issue_refresh_token, set_refresh_token_cookie, _set_auth_cookie, create_user_session
from modules.api.public import get_current_user_optional
from modules.services.sso_provider_service import SSOProviderService
from modules.utils.public_base_url import get_public_base_url
from modules.utils import parse_csv_list
from modules.auth.rate_limiter import RateLimit, enforce_rate_limit

logger = logging.getLogger(__name__)

# Rate limiting for SSO endpoints
RL_SSO_AUTH = RateLimit(limit=20, window_seconds=60)  # 20 auth attempts per minute per IP
RL_SSO_CALLBACK = RateLimit(limit=10, window_seconds=60)  # 10 callbacks per minute per IP


from modules.api.client_ip import get_client_ip as _get_client_ip

router = APIRouter(prefix="/sso", tags=["sso"])

# State token expiration (5 minutes)
STATE_TOKEN_EXPIRE_SECONDS = 300


def _oauth_subject_fingerprint(provider_user_id: Optional[str]) -> Optional[str]:
    """
    Stable, non-reversible fingerprint for the OAuth subject (`sub`).

    We intentionally do NOT log raw provider_user_id values.
    """
    if not provider_user_id:
        return None
    try:
        return hashlib.sha256(provider_user_id.encode("utf-8")).hexdigest()[:12]
    except Exception:
        return None


def _parse_csv_emails(raw: str) -> set[str]:
    return set(parse_csv_list(raw, lowercase=True))


def _ensure_membership(db: Session, *, user_id: int, ecosystem_slug: str, role: str) -> bool:
    """
    Ensure a membership exists; returns True if created/updated.
    """
    slug = (ecosystem_slug or "").strip()
    if not slug:
        return False
    eco = db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
    if not eco:
        return False
    m = (
        db.query(UserEcosystemMembership)
        .filter(UserEcosystemMembership.user_id == user_id, UserEcosystemMembership.ecosystem_id == eco.id)
        .first()
    )
    if not m:
        db.add(UserEcosystemMembership(user_id=user_id, ecosystem_id=eco.id, role=role))
        return True
    if role and m.role != role:
        m.role = role
        return True
    return False


def _apply_bootstrap_superadmin(db: Session, *, user: User, email_norm: Optional[str], sub_fp: Optional[str], provider_name: str) -> None:
    """
    Config-driven SSO bootstrap: promote allowlisted emails to superuser and ensure memberships.

    This exists because OAuth `sub` cannot be pre-seeded; we only know it at first login.
    """
    allowlist = _parse_csv_emails(os.getenv("BOOTSTRAP_SUPERADMIN_EMAILS", ""))
    if not allowlist or not email_norm:
        return
    if email_norm not in allowlist:
        return

    changed = False
    if not bool(getattr(user, "is_superuser", False)):
        user.is_superuser = True
        changed = True

    # Optional: also ensure explicit memberships (useful for UI/member counts; not strictly required for superusers).
    slugs_raw = os.getenv("BOOTSTRAP_SUPERADMIN_ECOSYSTEM_SLUGS", "admin,brand")
    role = os.getenv("BOOTSTRAP_SUPERADMIN_ROLE", "admin").strip() or "admin"
    for slug in [s.strip() for s in slugs_raw.split(",") if s and s.strip()]:
        if _ensure_membership(db, user_id=user.id, ecosystem_slug=slug, role=role):
            changed = True

    if changed:
        db.commit()
        try:
            logger.warning(
                "BOOTSTRAP superadmin applied: provider=%s sub_fp=%s user_id=%s email=%s ecosystems=%s role=%s",
                provider_name,
                sub_fp,
                getattr(user, "id", None),
                getattr(user, "email", None),
                slugs_raw,
                role,
            )
        except Exception:
            pass


# ============================================================================
# Pydantic Models
# ============================================================================

class SSOProviderRead(BaseModel):
    """SSO provider configuration (public info only)."""
    provider_name: str
    is_active: bool
    scopes: List[str]
    ecosystem_id: Optional[int] = None
    
    class Config:
        from_attributes = True


class SSOProviderConfigCreate(BaseModel):
    """Create/update SSO provider configuration."""
    provider_name: str
    client_id: str
    client_secret: str
    is_active: bool = True
    scopes: List[str] = ["openid", "email", "profile"]
    redirect_uri_template: Optional[str] = None
    provider_config: Optional[Dict[str, Any]] = None


class LinkSSORequest(BaseModel):
    """Request to link OAuth provider to existing account."""
    provider_name: str
    password: str  # Verify existing password for security


# ============================================================================
# Helper Functions
# ============================================================================

def generate_state_token(
    provider_name: str,
    ecosystem_id: Optional[int],
    redirect_uri: str,
    nonce: str
) -> str:
    """
    Generate stateless JWT state token for CSRF protection.
    
    Args:
        provider_name: OAuth provider name
        ecosystem_id: Ecosystem ID
        redirect_uri: OAuth redirect URI
        nonce: Random nonce for replay protection
        
    Returns:
        JWT state token
    """
    payload = {
        "provider": provider_name,
        "ecosystem_id": ecosystem_id,
        "redirect_uri": redirect_uri,
        "nonce": nonce,
        "exp": datetime.now(timezone.utc) + timedelta(seconds=STATE_TOKEN_EXPIRE_SECONDS),
        "iat": datetime.now(timezone.utc)
    }
    return jwt.encode(payload, SECRET, algorithm="HS256")


def validate_state_token(state_token: str) -> Dict[str, Any]:
    """
    Validate and decode state token.
    
    Args:
        state_token: JWT state token
        
    Returns:
        Decoded payload
        
    Raises:
        HTTPException if token is invalid or expired
    """
    try:
        payload = jwt.decode(state_token, SECRET, algorithms=["HS256"])
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OAuth state token expired"
        )
    except jwt.PyJWTError as e:
        logger.warning(f"Invalid OAuth state token: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid OAuth state token"
        )


def get_base_url(request: Request) -> str:
    """
    Get the externally visible base URL.

    Uses BASE_URL/APP_URL/FRONTEND_URL (or legacy LABORFORGE_BASE_URL) when set,
    otherwise derives from forwarded headers / request host.
    """
    base = get_public_base_url(request)
    if not base:
        raise HTTPException(status_code=500, detail="Unable to determine public base URL")
    return base


# ============================================================================
# Provider Configuration Endpoints
# ============================================================================

@router.get("/providers", response_model=List[SSOProviderRead])
async def list_sso_providers(
    ecosystem_id: Optional[int] = Query(None, alias="ecosystem_id"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    List available SSO providers.
    
    Returns ecosystem-specific providers first, then system-wide providers.
    """
    providers = []
    
    # Get ecosystem-specific providers
    if ecosystem_id:
        eco_providers = db.query(OAuthProviderConfig).filter(
            OAuthProviderConfig.ecosystem_id == ecosystem_id,
            OAuthProviderConfig.is_active == True
        ).all()
        providers.extend(eco_providers)
    
    # Get system-wide providers
    system_providers = db.query(OAuthProviderConfig).filter(
        OAuthProviderConfig.ecosystem_id == None,
        OAuthProviderConfig.is_active == True
    ).all()
    providers.extend(system_providers)
    
    # Remove duplicates (same provider_name)
    seen = set()
    unique_providers = []
    for provider in providers:
        if provider.provider_name not in seen:
            seen.add(provider.provider_name)
            unique_providers.append(provider)
    
    return [
        SSOProviderRead(
            provider_name=p.provider_name,
            is_active=p.is_active,
            scopes=p.scopes or [],
            ecosystem_id=p.ecosystem_id
        )
        for p in unique_providers
    ]


@router.get("/providers/{provider_name}", response_model=SSOProviderRead)
async def get_sso_provider(
    provider_name: str,
    ecosystem_id: Optional[int] = Query(None, alias="ecosystem_id"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """Get SSO provider configuration."""
    service = SSOProviderService(db, ecosystem_id)
    config = service.get_provider_config(provider_name, ecosystem_id)
    
    if not config:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"SSO provider '{provider_name}' not found"
        )
    
    return SSOProviderRead(
        provider_name=config.provider_name,
        is_active=config.is_active,
        scopes=config.scopes or [],
        ecosystem_id=config.ecosystem_id
    )


# Well-known OIDC discovery documents per provider. Fetching these is a
# side-effect-free reachability + config-consistency probe (no user flow, no
# token exchange), which is the most meaningful "verify" we can do for an
# authorization-code provider without a live browser round-trip.
_OIDC_DISCOVERY_URLS = {
    "google": "https://accounts.google.com/.well-known/openid-configuration",
    "microsoft": "https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration",
    "apple": "https://appleid.apple.com/.well-known/openid-configuration",
}


@router.post("/providers/{provider_name}/test")
async def test_sso_provider(
    provider_name: str,
    ecosystem_id: Optional[int] = Query(None, alias="ecosystem_id"),
    db: Session = Depends(get_db),
    _user: User = Depends(current_active_user),
):
    """
    Verify an SSO provider configuration without initiating a login flow.

    Checks, in order:
      1. The provider row exists and is active.
      2. ``client_id`` is present and a ``client_secret`` is resolvable
         (presence only — the secret value is never returned or logged).
      3. The provider's OIDC discovery document is reachable and exposes the
         authorization + token endpoints (network + provider-metadata sanity).

    Returns ``{success, error, details}``. Requires an authenticated user;
    performs no writes and never exposes secret material.
    """
    provider_name = (provider_name or "").strip().lower()
    details: Dict[str, Any] = {"provider": provider_name}

    service = SSOProviderService(db, ecosystem_id)
    config = service.get_provider_config(provider_name, ecosystem_id)
    if not config:
        return {"success": False, "error": f"SSO provider '{provider_name}' not configured", "details": details}

    # Credential shape — presence only, never the value.
    client_id = (config.client_id or "").strip()
    details["client_id_present"] = bool(client_id)
    try:
        secret = service.get_client_secret_decrypted(config)
    except Exception as e:  # noqa: BLE001
        logger.debug("sso test: secret resolution failed for %s", provider_name, exc_info=True)
        secret = None
        details["secret_error"] = str(e)
    details["client_secret_present"] = bool((secret or "").strip())

    if not client_id:
        return {"success": False, "error": "client_id is missing from the provider configuration", "details": details}
    if not details["client_secret_present"]:
        return {"success": False, "error": "client_secret is missing or could not be decrypted", "details": details}

    # OIDC discovery reachability — the real, side-effect-free operation.
    discovery_url = _OIDC_DISCOVERY_URLS.get(provider_name)
    if not discovery_url:
        # No discovery doc (unknown/custom provider): config shape passed, so
        # report success but flag that reachability wasn't verified.
        details["discovery"] = "skipped (no well-known URL for provider)"
        return {"success": True, "error": None, "details": details}

    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            resp = await client.get(discovery_url)
        resp.raise_for_status()
        doc = resp.json()
    except Exception as e:  # noqa: BLE001
        logger.debug("sso test: discovery fetch failed for %s", provider_name, exc_info=True)
        return {
            "success": False,
            "error": f"OIDC discovery unreachable: {e}",
            "details": details,
        }

    authz = doc.get("authorization_endpoint")
    token = doc.get("token_endpoint")
    details["issuer"] = doc.get("issuer")
    details["authorization_endpoint"] = authz
    details["token_endpoint"] = token
    if not authz or not token:
        return {
            "success": False,
            "error": "OIDC discovery document is missing authorization/token endpoints",
            "details": details,
        }

    return {"success": True, "error": None, "details": details}


# ============================================================================
# OAuth Flow Endpoints
# ============================================================================

@router.get("/auth/{provider_name}")
async def initiate_sso(
    provider_name: str,
    request: Request,
    ecosystem_id: Optional[int] = Query(None, alias="ecosystem_id"),
    redirect_uri: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """
    Initiate OAuth flow - redirects to provider's authorization page.

    Generates stateless JWT state token for CSRF protection.
    """
    # Rate limit SSO initiation attempts
    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"sso:auth:{client_ip}:{provider_name}", RL_SSO_AUTH)

    # Get provider config
    service = SSOProviderService(db, ecosystem_id)
    config = service.get_provider_config(provider_name, ecosystem_id)
    
    if not config:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"SSO provider '{provider_name}' not configured"
        )
    
    # Build redirect URI
    base_url = get_base_url(request)
    if not redirect_uri:
        # Use default callback path
        redirect_uri = f"{base_url}/api/sso/callback/{provider_name}"
    else:
        # Validate redirect URI is from same origin
        expected_host = urlparse(base_url).netloc
        parsed = urlparse(redirect_uri)
        if parsed.netloc and parsed.netloc != expected_host:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid redirect URI"
            )
    
    # Generate state token (stateless JWT)
    import secrets
    nonce = secrets.token_urlsafe(32)
    state_token = generate_state_token(
        provider_name=provider_name,
        ecosystem_id=ecosystem_id,
        redirect_uri=redirect_uri,
        nonce=nonce
    )
    
    # Build authorization URL
    try:
        auth_url = service.build_authorization_url(
            provider_name=provider_name,
            redirect_uri=redirect_uri,
            state=state_token,
            ecosystem_id=ecosystem_id
        )
        
        # Redirect to OAuth provider
        return RedirectResponse(url=auth_url, status_code=302)
    except Exception as e:
        logger.error(f"Failed to initiate SSO for {provider_name}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to initiate SSO"
        )


@router.get("/callback/{provider_name}")
async def sso_callback(
    provider_name: str,
    request: Request,
    code: str = Query(...),
    state: str = Query(...),
    error: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """
    Handle OAuth callback from provider.

    Validates state token, exchanges code for tokens, gets user info,
    and creates/logs in user.
    """
    # Rate limit callback attempts
    client_ip = _get_client_ip(request)
    enforce_rate_limit(f"sso:callback:{client_ip}:{provider_name}", RL_SSO_CALLBACK)

    # Handle OAuth errors
    if error:
        logger.warning(f"OAuth error from {provider_name}: {error}")
        # Redirect to frontend with error
        base_url = get_base_url(request)
        frontend_url = f"{base_url}/ecosystem/admin/login?sso_error={error}"
        return RedirectResponse(url=frontend_url, status_code=302)
    
    # Validate state token
    try:
        state_payload = validate_state_token(state)
    except HTTPException:
        # Redirect to frontend with error
        base_url = get_base_url(request)
        frontend_url = f"{base_url}/ecosystem/admin/login?sso_error=invalid_state"
        return RedirectResponse(url=frontend_url, status_code=302)
    
    ecosystem_id = state_payload.get("ecosystem_id")
    redirect_uri = state_payload.get("redirect_uri")
    
    # Exchange code for tokens
    service = SSOProviderService(db, ecosystem_id)
    try:
        tokens = service.exchange_code_for_tokens(
            provider_name=provider_name,
            code=code,
            redirect_uri=redirect_uri,
            ecosystem_id=ecosystem_id
        )
    except Exception as e:
        logger.error(f"Failed to exchange code for tokens: {e}", exc_info=True)
        base_url = get_base_url(request)
        frontend_url = f"{base_url}/ecosystem/admin/login?sso_error=token_exchange_failed"
        return RedirectResponse(url=frontend_url, status_code=302)
    
    # Get user info
    try:
        user_info = service.get_user_info(
            provider_name=provider_name,
            access_token=tokens["access_token"],
            id_token=tokens.get("id_token")
        )
    except Exception as e:
        logger.error(f"Failed to get user info: {e}", exc_info=True)
        base_url = get_base_url(request)
        frontend_url = f"{base_url}/ecosystem/admin/login?sso_error=userinfo_failed"
        return RedirectResponse(url=frontend_url, status_code=302)
    
    # Extract user info
    provider_user_id = user_info.get("sub")
    email = user_info.get("email")
    name = user_info.get("name") or user_info.get("given_name")
    email_verified = user_info.get("email_verified", False)
    sub_fp = _oauth_subject_fingerprint(provider_user_id)
    email_norm = (email or "").strip().lower() if email else None
    
    if not provider_user_id or not email:
        logger.error(f"Missing required user info from {provider_name}: {user_info}")
        base_url = get_base_url(request)
        frontend_url = f"{base_url}/ecosystem/admin/login?sso_error=missing_userinfo"
        return RedirectResponse(url=frontend_url, status_code=302)
    
    try:
        logger.info(
            "SSO callback received: provider=%s sub_fp=%s email_norm=%s ecosystem_id=%s",
            provider_name,
            sub_fp,
            email_norm,
            ecosystem_id,
        )
    except Exception:
        pass

    # Find or create user
    try:
        # Extract profile picture URL from OAuth response (Google, Microsoft provide this)
        picture_url = user_info.get("picture") if user_info else None

        user, is_new = service.find_or_create_user_from_oauth(
            provider_name=provider_name,
            provider_user_id=provider_user_id,
            email=email,
            name=name,
            email_verified=email_verified,
            picture_url=picture_url
        )
        
        if user is None:
            # User exists but OAuth not linked - need account linking
            base_url = get_base_url(request)
            frontend_url = f"{base_url}/ecosystem/admin/login?sso_link_required={email}&provider={provider_name}"
            return RedirectResponse(url=frontend_url, status_code=302)

        # Config-driven bootstrap: allowlist emails promoted to superuser on first SSO login.
        _apply_bootstrap_superadmin(db, user=user, email_norm=email_norm, sub_fp=sub_fp, provider_name=provider_name)

        try:
            from modules.services.follow_graph_service import FollowGraphService

            follow_service = FollowGraphService(db)
            membership_ecosystem_ids = [
                int(row.ecosystem_id)
                for row in db.query(UserEcosystemMembership.ecosystem_id)
                .filter(UserEcosystemMembership.user_id == user.id)
                .all()
                if getattr(row, "ecosystem_id", None) is not None
            ]
            for membership_ecosystem_id in membership_ecosystem_ids:
                await follow_service.ensure_default_user_membership_follow(
                    user_id=user.id,
                    ecosystem_id=membership_ecosystem_id,
                    requested_by_user_id=user.id,
                )
        except Exception:
            logger.warning(
                "Failed to bootstrap default ecosystem follows for SSO user_id=%s",
                getattr(user, "id", None),
                exc_info=True,
            )
        
        # Generate JWT tokens
        jwt_strategy = get_jwt_strategy()
        access_token = await jwt_strategy.write_token(user)
        refresh_token = issue_refresh_token(user)
        
        try:
            logger.info(
                "SSO login ok: provider=%s sub_fp=%s user_id=%s email=%s is_superuser=%s ecosystem_id=%s is_new=%s",
                provider_name,
                sub_fp,
                getattr(user, "id", None),
                getattr(user, "email", None),
                bool(getattr(user, "is_superuser", False)),
                ecosystem_id,
                bool(is_new),
            )
        except Exception:
            pass

        # Cookie-first auth: set HttpOnly cookies for the session (matches login-cookie behavior),
        # then redirect to the frontend callback page to complete navigation.
        base_url = get_base_url(request)
        # Choose a redirect target that the signed-in user can actually access.
        # This avoids redirecting non-members to /ecosystem/admin/* which then 403s.
        ecosystem_slug: Optional[str] = None

        def _user_can_access_ecosystem(target_id: int) -> bool:
            if getattr(user, "is_superuser", False):
                return True
            return (
                db.query(UserEcosystemMembership)
                .filter(
                    UserEcosystemMembership.user_id == user.id,
                    UserEcosystemMembership.ecosystem_id == target_id,
                )
                .first()
                is not None
            )

        # 1) Prefer requested ecosystem (from OAuth initiation) if accessible
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and _user_can_access_ecosystem(int(ecosystem.id)):
                ecosystem_slug = ecosystem.slug
            else:
                try:
                    logger.warning(
                        "SSO requested ecosystem not accessible: provider=%s sub_fp=%s user_id=%s ecosystem_id=%s is_superuser=%s",
                        provider_name,
                        sub_fp,
                        getattr(user, "id", None),
                        ecosystem_id,
                        bool(getattr(user, "is_superuser", False)),
                    )
                except Exception:
                    pass

        # 2) Otherwise, pick the first ecosystem this user is a member of (stable order)
        if not ecosystem_slug and not getattr(user, "is_superuser", False):
            membership = (
                db.query(UserEcosystemMembership)
                .filter(UserEcosystemMembership.user_id == user.id)
                .order_by(UserEcosystemMembership.ecosystem_id.asc())
                .first()
            )
            if membership:
                eco = db.query(Ecosystem).filter(Ecosystem.id == membership.ecosystem_id).first()
                if eco:
                    ecosystem_slug = eco.slug

        # 3) Superusers default to admin; otherwise fall back to /my/ecosystems
        if not ecosystem_slug and getattr(user, "is_superuser", False):
            ecosystem_slug = "admin"

        if ecosystem_slug:
            frontend_url = f"{base_url}/ecosystem/{ecosystem_slug}/sso/callback?provider={provider_name}"
        else:
            # User has no memberships yet (e.g., brand new OAuth user). Send them to a safe page.
            frontend_url = f"{base_url}/my/ecosystems"

        try:
            # Useful for diagnosing unexpected 403s after SSO: we log membership snapshot + redirect choice.
            membership_count = (
                db.query(UserEcosystemMembership)
                .filter(UserEcosystemMembership.user_id == user.id)
                .count()
            )
            admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
            admin_role = None
            if admin_eco and not getattr(user, "is_superuser", False):
                admin_role = (
                    db.query(UserEcosystemMembership.role)
                    .filter(
                        UserEcosystemMembership.user_id == user.id,
                        UserEcosystemMembership.ecosystem_id == admin_eco.id,
                    )
                    .scalar()
                )
            logger.info(
                "SSO redirect decided: provider=%s sub_fp=%s user_id=%s is_superuser=%s membership_count=%s admin_role=%s target_slug=%s",
                provider_name,
                sub_fp,
                getattr(user, "id", None),
                bool(getattr(user, "is_superuser", False)),
                membership_count,
                admin_role,
                ecosystem_slug,
            )
        except Exception:
            pass

        resp = RedirectResponse(url=frontend_url, status_code=302)
        try:
            # Ensure token claims include current memberships
            # (mirrors login-cookie behavior; safe if memberships already loaded)
            from modules.api.auth import _load_user_memberships_for_token
            _load_user_memberships_for_token(db, user)
        except Exception:
            pass

        try:
            create_user_session(db, user, request, refresh_token)
        except Exception as e:
            logger.error("Failed to create SSO session for user %s: %s", user.id, e)

        _set_auth_cookie(resp, access_token)
        set_refresh_token_cookie(resp, refresh_token)

        try:
            user.last_login_at = datetime.now(timezone.utc)
            user.login_count = (user.login_count or 0) + 1
            db.commit()
        except Exception:
            db.rollback()

        return resp
        
    except Exception as e:
        logger.error(f"Failed to create/login user from OAuth: {e}", exc_info=True)
        base_url = get_base_url(request)
        frontend_url = f"{base_url}/ecosystem/admin/login?sso_error=user_creation_failed"
        return RedirectResponse(url=frontend_url, status_code=302)


# ============================================================================
# Account Linking Endpoints
# ============================================================================

@router.post("/link/{provider_name}")
async def link_sso_provider(
    provider_name: str,
    request: LinkSSORequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Link OAuth provider to existing account.
    
    Requires password verification for security.
    """
    from modules.security.passwords import verify_password

    # Verify password
    if not user.hashed_password or not verify_password(request.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid password"
        )
    
    # Check if provider is already linked
    if user.oauth_provider == provider_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider '{provider_name}' is already linked to this account"
        )
    
    # Check if another user has this provider linked
    existing = db.query(User).filter(
        User.oauth_provider == provider_name,
        User.id != user.id
    ).first()
    
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider '{provider_name}' is already linked to another account"
        )
    
    # For now, this endpoint requires the OAuth flow to have been initiated
    # and the user info to be available. In a full implementation, you would
    # store pending OAuth links temporarily and complete them here.
    
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Account linking not yet fully implemented"
    )


@router.post("/unlink/{provider_name}")
async def unlink_sso_provider(
    provider_name: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """Unlink OAuth provider from account."""
    if user.oauth_provider != provider_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider '{provider_name}' is not linked to this account"
        )
    
    # Only allow unlinking if user has a password (can still log in)
    if not user.hashed_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot unlink OAuth provider: account has no password. Please set a password first."
        )
    
    # Unlink provider
    user.oauth_provider = None
    user.oauth_provider_id = None
    user.oauth_provider_email = None
    user.oauth_linked_at = None
    
    db.commit()
    
    logger.info(f"Unlinked OAuth provider '{provider_name}' from user {user.id}")
    
    return {"message": f"Provider '{provider_name}' unlinked successfully"}


