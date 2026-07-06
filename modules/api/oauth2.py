# modules/api/oauth2.py

from fastapi import APIRouter, Depends, HTTPException, status, Request, Response
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from modules.database import SessionLocal
from modules.models import User, OAuth2Client, OAuth2AuthorizationCode, OAuth2AccessToken, OAuth2RefreshToken, UserEcosystemMembership, Ecosystem
from modules.api.auth import current_active_user, current_superuser
from modules.api.access import require_ecosystem_admin_or_superuser
from modules.auth.ecosystem_context import require_ecosystem_id
import secrets
import jwt
import os
import hashlib
import base64
from datetime import datetime, timedelta, timezone
from typing import Optional, List
from pydantic import BaseModel, Field
from modules.security.secret_config import get_required_secret
import hmac

router = APIRouter()

# OAuth2 configuration
OAUTH2_CLIENT_ID = "laborforge_oauth2"
_ENVIRONMENT = (os.getenv("ENVIRONMENT") or "development").strip().lower()
OAUTH2_CLIENT_SECRET = get_required_secret(
    env_name="OAUTH2_CLIENT_SECRET",
    environment=_ENVIRONMENT,
    disallowed_values={"change_me_in_production", "CHANGE_ME", "your-oauth2-client-secret"},
    dev_fallback="dev-oauth2-client-secret-change-in-production",
    min_length=16,
)
OAUTH2_AUTHORIZATION_CODE_EXPIRE_MINUTES = 10
OAUTH2_ACCESS_TOKEN_EXPIRE_MINUTES = 60
SECRET = get_required_secret(
    env_name="AUTH_SECRET",
    environment=_ENVIRONMENT,
    disallowed_values={"CHANGE_ME", "your-secret-key", "your-secret-key-change-in-production"},
    dev_fallback="dev-auth-secret-change-in-production",
    min_length=16,
)

# OAuth2 error responses
OAUTH2_ERRORS = {
    "invalid_request": "The request is missing a required parameter",
    "invalid_client": "Client authentication failed",
    "invalid_grant": "The provided authorization grant is invalid",
    "unauthorized_client": "The client is not authorized to request an access token",
    "unsupported_grant_type": "The authorization grant type is not supported",
    "invalid_scope": "The requested scope is invalid",
    "server_error": "Internal server error"
}

def oauth2_error(error_code: str, description: str = None, uri: str = None):
    """Generate OAuth2 error response"""
    error_data = {
        "error": error_code,
        "error_description": description or OAUTH2_ERRORS.get(error_code, "Unknown error")
    }
    
    if uri:
        error_data["error_uri"] = uri
    
    return error_data

def generate_secure_token(length: int = 64) -> str:
    """Generate cryptographically secure token"""
    return secrets.token_urlsafe(length)


def verify_pkce(code_verifier: str, code_challenge: str, code_challenge_method: str) -> bool:
    """
    Verify PKCE code_verifier against stored code_challenge.

    RFC 7636: Proof Key for Code Exchange
    - S256: BASE64URL(SHA256(code_verifier)) == code_challenge
    - plain: code_verifier == code_challenge (not recommended)

    Args:
        code_verifier: The original random string from the client (43-128 chars)
        code_challenge: The stored challenge from the authorization request
        code_challenge_method: "S256" (recommended) or "plain"

    Returns:
        True if verification passes, False otherwise
    """
    if not code_verifier or not code_challenge:
        return False

    # Validate code_verifier length (RFC 7636: 43-128 characters)
    if len(code_verifier) < 43 or len(code_verifier) > 128:
        return False

    if code_challenge_method == "S256":
        # SHA-256 hash of code_verifier, then base64url encode (no padding)
        verifier_hash = hashlib.sha256(code_verifier.encode('ascii')).digest()
        computed_challenge = base64.urlsafe_b64encode(verifier_hash).rstrip(b'=').decode('ascii')
        return hmac.compare_digest(computed_challenge, code_challenge)
    elif code_challenge_method == "plain":
        # Direct comparison (not recommended, but supported)
        return hmac.compare_digest(code_verifier, code_challenge)
    else:
        # Unknown method
        return False


def _require_client_admin_access(db: Session, user: User, client: OAuth2Client) -> None:
    """Require ecosystem admin rights for the OAuth2 client's owning ecosystem."""
    require_ecosystem_admin_or_superuser(
        db,
        user,
        int(client.ecosystem_id),
        detail="Not authorized to manage this OAuth2 client",
    )

def validate_access_token(token: str) -> Optional[OAuth2AccessToken]:
    """Validate access token"""
    db = SessionLocal()
    try:
        token_record = db.query(OAuth2AccessToken).filter_by(
            access_token=token
        ).first()

        if not token_record:
            return None

        if token_record.expires_at < datetime.now(timezone.utc):
            # Token expired, clean up
            db.delete(token_record)
            db.commit()
            return None

        return token_record
    finally:
        db.close()


def require_oauth_scope(required_scope: str):
    """FastAPI dependency factory that enforces an OAuth scope on an endpoint.

    Use when an endpoint may be called with an OAuth2 access token issued
    through the ``/oauth/authorize`` flow (third-party app acting on
    behalf of a user).  Endpoints that only accept first-party cookie
    or JWT sessions do NOT need this — those sessions are full-authority
    by design.

    Example::

        @router.post("/agents")
        async def create_agent(
            payload: AgentCreate,
            token: OAuth2AccessToken = Depends(require_oauth_scope("write:agents")),
        ):
            ...

    Raises ``403`` if the token is missing the required scope, ``401`` if
    no token is present or it is invalid/expired.
    """
    async def _checker(request: Request) -> OAuth2AccessToken:
        auth_header = request.headers.get("authorization") or ""
        parts = auth_header.split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing or malformed OAuth2 Bearer token",
            )

        token_record = validate_access_token(parts[1])
        if not token_record:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired OAuth2 access token",
            )

        granted_scopes = token_record.scopes or []
        if required_scope not in granted_scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Token does not have required scope: {required_scope}",
            )

        return token_record

    return _checker

# OAuth2 Bearer scheme for userinfo endpoint
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="oauth/token")

@router.get("/oauth/authorize")
async def oauth_authorize(
    response_type: str,
    client_id: str,
    redirect_uri: str,
    state: Optional[str] = None,
    scope: str = "read write",
    code_challenge: Optional[str] = None,
    code_challenge_method: Optional[str] = None,
    user: User = Depends(current_active_user)
):
    """
    OAuth2 authorization endpoint with PKCE support (RFC 7636).

    PKCE Parameters:
    - code_challenge: BASE64URL(SHA256(code_verifier)) for S256, or plain code_verifier
    - code_challenge_method: "S256" (recommended) or "plain"

    When PKCE is used, the token endpoint will require code_verifier for verification.
    """

    try:
        # Validate response_type
        if response_type != "code":
            raise HTTPException(
                status_code=400,
                detail=oauth2_error("invalid_request", "response_type must be 'code'")
            )

        # Validate PKCE parameters
        if code_challenge:
            # If code_challenge is provided, method must also be provided
            if not code_challenge_method:
                code_challenge_method = "plain"  # Default per RFC 7636
            if code_challenge_method not in ("S256", "plain"):
                raise HTTPException(
                    status_code=400,
                    detail=oauth2_error("invalid_request", "code_challenge_method must be 'S256' or 'plain'")
                )
            # Validate code_challenge format (43-128 chars, base64url safe)
            if len(code_challenge) < 43 or len(code_challenge) > 128:
                raise HTTPException(
                    status_code=400,
                    detail=oauth2_error("invalid_request", "code_challenge must be 43-128 characters")
                )

        # Validate client_id
        db = SessionLocal()
        try:
            client = db.query(OAuth2Client).filter_by(client_id=client_id, is_active=True).first()
            if not client:
                raise HTTPException(
                    status_code=400,
                    detail=oauth2_error("invalid_client", "Unknown client_id")
                )

            # Validate redirect_uri
            if redirect_uri not in client.redirect_uris:
                raise HTTPException(
                    status_code=400,
                    detail=oauth2_error("invalid_request", "Invalid redirect_uri")
                )

            # Generate authorization code
            code = generate_secure_token(32)
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=OAUTH2_AUTHORIZATION_CODE_EXPIRE_MINUTES)

            # Store authorization code with PKCE challenge
            auth_code = OAuth2AuthorizationCode(
                code=code,
                client_id=client_id,
                user_id=user.id,
                redirect_uri=redirect_uri,
                scopes=scope.split(),
                expires_at=expires_at,
                code_challenge=code_challenge,
                code_challenge_method=code_challenge_method
            )
            db.add(auth_code)
            db.commit()

            # Build redirect URL
            redirect_url = f"{redirect_uri}?code={code}"
            if state:
                redirect_url += f"&state={state}"

            return Response(status_code=302, headers={"Location": redirect_url})
            
        finally:
            db.close()
            
    except HTTPException:
        raise
    except Exception as e:
        print(f"OAuth2 authorization error: {e}")
        raise HTTPException(
            status_code=500,
            detail=oauth2_error("server_error", "Internal server error")
        )

class InternalTokenExchangeRequest(BaseModel):
    """Request body for internal token exchange (no client_secret required)"""
    code: str
    redirect_uri: str
    code_verifier: Optional[str] = None  # Required if PKCE was used in authorization


@router.post("/oauth/internal-token-exchange")
async def internal_token_exchange(request: InternalTokenExchangeRequest):
    """
    Secure internal token exchange endpoint for LaborForge's own frontend.

    This endpoint handles OAuth2 authorization code exchange without requiring
    the client_secret to be sent from the frontend. The secret is retrieved
    server-side, preventing exposure in client-side code.

    Only works with the internal 'laborforge_oauth2' client.
    """
    try:
        db = SessionLocal()
        try:
            # Only allow the internal LaborForge client
            internal_client_id = "laborforge_oauth2"

            # Retrieve the client with its secret from the database
            client = db.query(OAuth2Client).filter_by(
                client_id=internal_client_id,
                is_active=True
            ).first()

            if not client:
                raise HTTPException(
                    status_code=500,
                    detail=oauth2_error("server_error", "Internal OAuth2 client not configured")
                )

            # Validate authorization code
            auth_code = db.query(OAuth2AuthorizationCode).filter_by(
                code=request.code,
                client_id=internal_client_id,
                used=False
            ).first()

            if not auth_code:
                raise HTTPException(
                    status_code=400,
                    detail=oauth2_error("invalid_grant", "Invalid authorization code")
                )

            if auth_code.expires_at < datetime.now(timezone.utc):
                raise HTTPException(
                    status_code=400,
                    detail=oauth2_error("invalid_grant", "Authorization code expired")
                )

            if auth_code.redirect_uri != request.redirect_uri:
                raise HTTPException(
                    status_code=400,
                    detail=oauth2_error("invalid_grant", "Invalid redirect_uri")
                )

            # PKCE verification (RFC 7636)
            if auth_code.code_challenge:
                # PKCE was used during authorization, code_verifier is required
                if not request.code_verifier:
                    raise HTTPException(
                        status_code=400,
                        detail=oauth2_error("invalid_request", "code_verifier is required for PKCE")
                    )
                if not verify_pkce(request.code_verifier, auth_code.code_challenge, auth_code.code_challenge_method or "plain"):
                    raise HTTPException(
                        status_code=400,
                        detail=oauth2_error("invalid_grant", "Invalid code_verifier")
                    )

            # Mark authorization code as used
            auth_code.used = True
            db.commit()

            # Generate access token
            access_token = generate_secure_token(64)
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=OAUTH2_ACCESS_TOKEN_EXPIRE_MINUTES)

            # Store access token
            token = OAuth2AccessToken(
                access_token=access_token,
                client_id=internal_client_id,
                user_id=auth_code.user_id,
                scopes=auth_code.scopes,
                expires_at=expires_at
            )
            db.add(token)
            db.flush()

            # Generate refresh token
            refresh_token = generate_secure_token(64)
            refresh_expires_at = datetime.now(timezone.utc) + timedelta(days=30)

            # Store refresh token
            refresh_token_obj = OAuth2RefreshToken(
                refresh_token=refresh_token,
                access_token_id=token.id,
                client_id=internal_client_id,
                user_id=auth_code.user_id,
                scopes=auth_code.scopes,
                expires_at=refresh_expires_at
            )
            db.add(refresh_token_obj)
            db.commit()

            return {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "Bearer",
                "expires_in": OAUTH2_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
                "scope": " ".join(auth_code.scopes)
            }

        finally:
            db.close()

    except HTTPException:
        raise
    except Exception as e:
        print(f"Internal token exchange error: {e}")
        raise HTTPException(
            status_code=500,
            detail=oauth2_error("server_error", "Internal server error")
        )


@router.post("/oauth/token")
async def oauth_token(
    grant_type: str,
    code: Optional[str] = None,
    refresh_token: Optional[str] = None,
    client_id: Optional[str] = None,
    client_secret: Optional[str] = None,
    redirect_uri: Optional[str] = None,
    code_verifier: Optional[str] = None  # PKCE: Required if code_challenge was used
):
    """OAuth2 token endpoint with refresh token and PKCE support (for external clients)"""

    try:
        # Validate grant_type
        if grant_type not in ["authorization_code", "refresh_token"]:
            raise HTTPException(
                status_code=400,
                detail=oauth2_error("unsupported_grant_type", "Only authorization_code and refresh_token grant types are supported")
            )

        # Validate required parameters based on grant type
        if grant_type == "authorization_code":
            if not all([code, client_id, client_secret, redirect_uri]):
                raise HTTPException(
                    status_code=400,
                    detail=oauth2_error("invalid_request", "Missing required parameters for authorization_code grant")
                )
        elif grant_type == "refresh_token":
            if not all([refresh_token, client_id, client_secret]):
                raise HTTPException(
                    status_code=400,
                    detail=oauth2_error("invalid_request", "Missing required parameters for refresh_token grant")
                )
        
        db = SessionLocal()
        try:
            # Validate client credentials
            client = db.query(OAuth2Client).filter_by(
                client_id=client_id, 
                client_secret=client_secret, 
                is_active=True
            ).first()
            if not client:
                raise HTTPException(
                    status_code=401,
                    detail=oauth2_error("invalid_client", "Invalid client credentials")
                )
            
            if grant_type == "authorization_code":
                return await _handle_authorization_code_grant(db, code, client_id, redirect_uri, client, code_verifier)
            elif grant_type == "refresh_token":
                return await _handle_refresh_token_grant(db, refresh_token, client_id, client)
            
        finally:
            db.close()
            
    except HTTPException:
        raise
    except Exception as e:
        print(f"OAuth2 token error: {e}")
        raise HTTPException(
            status_code=500,
            detail=oauth2_error("server_error", "Internal server error")
        )

async def _handle_authorization_code_grant(db: Session, code: str, client_id: str, redirect_uri: str, client: OAuth2Client, code_verifier: Optional[str] = None):
    """Handle authorization code grant type with PKCE support"""
    # Validate authorization code
    auth_code = db.query(OAuth2AuthorizationCode).filter_by(
        code=code,
        client_id=client_id,
        used=False
    ).first()
    if not auth_code:
        raise HTTPException(
            status_code=400,
            detail=oauth2_error("invalid_grant", "Invalid authorization code")
        )

    if auth_code.expires_at < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=400,
            detail=oauth2_error("invalid_grant", "Authorization code expired")
        )

    if auth_code.redirect_uri != redirect_uri:
        raise HTTPException(
            status_code=400,
            detail=oauth2_error("invalid_grant", "Invalid redirect_uri")
        )

    # PKCE verification (RFC 7636)
    if auth_code.code_challenge:
        # PKCE was used during authorization, code_verifier is required
        if not code_verifier:
            raise HTTPException(
                status_code=400,
                detail=oauth2_error("invalid_request", "code_verifier is required for PKCE")
            )
        if not verify_pkce(code_verifier, auth_code.code_challenge, auth_code.code_challenge_method or "plain"):
            raise HTTPException(
                status_code=400,
                detail=oauth2_error("invalid_grant", "Invalid code_verifier")
            )

    # Mark authorization code as used
    auth_code.used = True
    db.commit()
    
    # Generate access token
    access_token = generate_secure_token(64)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=OAUTH2_ACCESS_TOKEN_EXPIRE_MINUTES)
    
    # Store access token
    token = OAuth2AccessToken(
        access_token=access_token,
        client_id=client_id,
        user_id=auth_code.user_id,
        scopes=auth_code.scopes,
        expires_at=expires_at
    )
    db.add(token)
    db.flush()  # Flush to get the token ID
    
    # Generate refresh token
    refresh_token = generate_secure_token(64)
    refresh_expires_at = datetime.now(timezone.utc) + timedelta(days=30)  # 30 days
    
    # Store refresh token
    refresh_token_obj = OAuth2RefreshToken(
        refresh_token=refresh_token,
        access_token_id=token.id,
        client_id=client_id,
        user_id=auth_code.user_id,
        scopes=auth_code.scopes,
        expires_at=refresh_expires_at
    )
    db.add(refresh_token_obj)
    db.commit()
    
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "Bearer",
        "expires_in": OAUTH2_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "scope": " ".join(auth_code.scopes)
    }

async def _handle_refresh_token_grant(db: Session, refresh_token: str, client_id: str, client: OAuth2Client):
    """Handle refresh token grant type"""
    # Validate refresh token
    refresh_token_obj = db.query(OAuth2RefreshToken).filter_by(
        refresh_token=refresh_token,
        client_id=client_id,
        revoked=False
    ).first()
    
    if not refresh_token_obj:
        raise HTTPException(
            status_code=400,
            detail=oauth2_error("invalid_grant", "Invalid refresh token")
        )
    
    if refresh_token_obj.expires_at < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=400,
            detail=oauth2_error("invalid_grant", "Refresh token expired")
        )
    
    # Revoke the old refresh token
    refresh_token_obj.revoked = True
    
    # Generate new access token
    new_access_token = generate_secure_token(64)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=OAUTH2_ACCESS_TOKEN_EXPIRE_MINUTES)
    
    # Store new access token
    new_token = OAuth2AccessToken(
        access_token=new_access_token,
        client_id=client_id,
        user_id=refresh_token_obj.user_id,
        scopes=refresh_token_obj.scopes,
        expires_at=expires_at
    )
    db.add(new_token)
    db.flush()  # Flush to get the token ID
    
    # Generate new refresh token
    new_refresh_token = generate_secure_token(64)
    refresh_expires_at = datetime.now(timezone.utc) + timedelta(days=30)  # 30 days
    
    # Store new refresh token
    new_refresh_token_obj = OAuth2RefreshToken(
        refresh_token=new_refresh_token,
        access_token_id=new_token.id,
        client_id=client_id,
        user_id=refresh_token_obj.user_id,
        scopes=refresh_token_obj.scopes,
        expires_at=refresh_expires_at
    )
    db.add(new_refresh_token_obj)
    db.commit()
    
    return {
        "access_token": new_access_token,
        "refresh_token": new_refresh_token,
        "token_type": "Bearer",
        "expires_in": OAUTH2_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "scope": " ".join(refresh_token_obj.scopes)
    }

@router.get("/oauth/userinfo")
async def oauth_userinfo(access_token: str = Depends(oauth2_scheme)):
    """OAuth2 user info endpoint"""
    
    try:
        # Validate access token
        token_record = validate_access_token(access_token)
        if not token_record:
            raise HTTPException(
                status_code=401,
                detail=oauth2_error("invalid_grant", "Invalid or expired access token")
            )
        
        db = SessionLocal()
        try:
            # Get user information
            user = db.query(User).filter_by(id=token_record.user_id).first()
            if not user:
                raise HTTPException(
                    status_code=401,
                    detail=oauth2_error("invalid_grant", "User not found")
                )
            
            # Get user's ecosystem memberships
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
            
            return {
                "id": user.id,
                "email": user.email,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "is_superuser": user.is_superuser,
                "ecosystems": ecosystems,
                "preferred_ecosystem": ecosystems[0] if ecosystems else None
            }
            
        finally:
            db.close()
            
    except HTTPException:
        raise
    except Exception as e:
        print(f"OAuth2 userinfo error: {e}")
        raise HTTPException(
            status_code=500,
            detail=oauth2_error("server_error", "Internal server error")
        )

@router.get("/oauth/health")
async def oauth2_health():
    """Enhanced OAuth2 health check endpoint"""
    db = SessionLocal()
    try:
        health_status = {
            "status": "healthy",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "checks": {}
        }
        
        # Check if OAuth2 client exists and is active
        oauth2_client = db.query(OAuth2Client).filter_by(
            client_id="laborforge_oauth2",
            is_active=True
        ).first()
        
        if oauth2_client:
            health_status["checks"]["oauth2_client"] = {
                "status": "healthy",
                "client_id": oauth2_client.client_id,
                "name": oauth2_client.name,
                "redirect_uris_count": len(oauth2_client.redirect_uris),
                "scopes": oauth2_client.scopes
            }
        else:
            health_status["checks"]["oauth2_client"] = {
                "status": "unhealthy",
                "error": "OAuth2 client not found or inactive"
            }
            health_status["status"] = "unhealthy"
        
        # Check if any OAuth2 clients exist
        total_clients = db.query(OAuth2Client).count()
        active_clients = db.query(OAuth2Client).filter_by(is_active=True).count()
        
        health_status["checks"]["clients"] = {
            "status": "healthy" if total_clients > 0 else "warning",
            "total_clients": total_clients,
            "active_clients": active_clients
        }
        
        # Check token generation capability
        try:
            test_token = generate_secure_token(32)
            health_status["checks"]["token_generation"] = {
                "status": "healthy",
                "test_token_length": len(test_token)
            }
        except Exception as e:
            health_status["checks"]["token_generation"] = {
                "status": "unhealthy",
                "error": str(e)
            }
            health_status["status"] = "unhealthy"
        
        # Check database connectivity
        try:
            from sqlalchemy import text
            db.execute(text("SELECT 1"))
            health_status["checks"]["database"] = {
                "status": "healthy"
            }
        except Exception as e:
            health_status["checks"]["database"] = {
                "status": "unhealthy",
                "error": str(e)
            }
            health_status["status"] = "unhealthy"
        
        return health_status
        
    except Exception as e:
        return {
            "status": "unhealthy",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error": str(e)
        }
    finally:
        db.close()

# Token cleanup function
def cleanup_expired_tokens():
    """Clean up expired tokens"""
    db = SessionLocal()
    try:
        # Clean up expired authorization codes
        expired_codes = db.query(OAuth2AuthorizationCode).filter(
            OAuth2AuthorizationCode.expires_at < datetime.now(timezone.utc)
        ).all()
        
        for code in expired_codes:
            db.delete(code)
        
        # Clean up expired access tokens
        expired_tokens = db.query(OAuth2AccessToken).filter(
            OAuth2AccessToken.expires_at < datetime.now(timezone.utc)
        ).all()
        
        for token in expired_tokens:
            db.delete(token)
        
        db.commit()
        print(f"Cleaned up {len(expired_codes)} expired codes and {len(expired_tokens)} expired tokens")
        
    except Exception as e:
        print(f"Error cleaning up tokens: {e}")
        db.rollback()
    finally:
        db.close()


# OAuth2 Client Management Models
class OAuth2ClientCreate(BaseModel):
    client_id: str
    client_secret: str
    name: str
    redirect_uris: List[str]
    scopes: List[str]
    is_active: bool = True

class OAuth2ClientUpdate(BaseModel):
    name: Optional[str] = None
    redirect_uris: Optional[List[str]] = None
    scopes: Optional[List[str]] = None
    is_active: Optional[bool] = None

class OAuth2ClientResponse(BaseModel):
    id: int
    client_id: str
    name: str
    redirect_uris: List[str]
    scopes: List[str]
    is_active: bool
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True  # Pydantic V2: renamed from orm_mode

# OAuth2 Client Management Endpoints
@router.get("/oauth/clients", response_model=List[OAuth2ClientResponse])
async def list_oauth2_clients(
    user: User = Depends(current_superuser)  # Only superusers can manage clients
):
    """List all OAuth2 clients"""
    db = SessionLocal()
    try:
        clients = db.query(OAuth2Client).all()
        return clients
    finally:
        db.close()

@router.post("/oauth/clients", response_model=OAuth2ClientResponse)
async def create_oauth2_client(
    client_data: OAuth2ClientCreate,
    user: User = Depends(current_superuser)
):
    """Create a new OAuth2 client"""
    db = SessionLocal()
    try:
        # Check if client_id already exists
        existing_client = db.query(OAuth2Client).filter_by(
            client_id=client_data.client_id
        ).first()
        
        if existing_client:
            raise HTTPException(
                status_code=400,
                detail="Client ID already exists"
            )
        
        # Create new client
        oauth2_client = OAuth2Client(
            client_id=client_data.client_id,
            client_secret=client_data.client_secret,
            name=client_data.name,
            redirect_uris=client_data.redirect_uris,
            scopes=client_data.scopes,
            is_active=client_data.is_active
        )
        
        db.add(oauth2_client)
        db.commit()
        db.refresh(oauth2_client)
        
        return oauth2_client
        
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to create OAuth2 client"
        )
    finally:
        db.close()

@router.put("/oauth/clients/{client_id}", response_model=OAuth2ClientResponse)
async def update_oauth2_client(
    client_id: str,
    client_data: OAuth2ClientUpdate,
    user: User = Depends(current_superuser)
):
    """Update an OAuth2 client"""
    db = SessionLocal()
    try:
        client = db.query(OAuth2Client).filter_by(client_id=client_id).first()
        
        if not client:
            raise HTTPException(
                status_code=404,
                detail="OAuth2 client not found"
            )
        
        # Update fields if provided
        if client_data.name is not None:
            client.name = client_data.name
        if client_data.redirect_uris is not None:
            client.redirect_uris = client_data.redirect_uris
        if client_data.scopes is not None:
            client.scopes = client_data.scopes
        if client_data.is_active is not None:
            client.is_active = client_data.is_active
        
        db.commit()
        db.refresh(client)
        
        return client
        
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to update OAuth2 client"
        )
    finally:
        db.close()

@router.delete("/oauth/clients/{client_id}")
async def deactivate_oauth2_client(
    client_id: str,
    user: User = Depends(current_superuser)
):
    """Deactivate an OAuth2 client (soft delete)"""
    db = SessionLocal()
    try:
        client = db.query(OAuth2Client).filter_by(client_id=client_id).first()
        
        if not client:
            raise HTTPException(
                status_code=404,
                detail="OAuth2 client not found"
            )
        
        client.is_active = False
        db.commit()
        
        return {"message": f"OAuth2 client {client_id} deactivated successfully"}
        
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to deactivate OAuth2 client"
        )
    finally:
        db.close()

# OAuth2 Client Registration Endpoints
@router.post("/oauth/register")
async def register_oauth2_client(
    client_name: str,
    redirect_uris: List[str],
    scopes: List[str] = ["read", "write"],
    description: Optional[str] = None,
    website: Optional[str] = None,
    ecosystem_id: int = Depends(require_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Dynamic OAuth2 client registration endpoint"""
    
    try:
        # Validate input
        if not client_name or not redirect_uris:
            raise HTTPException(
                status_code=400,
                detail="client_name and redirect_uris are required"
            )
        
        if not isinstance(redirect_uris, list) or len(redirect_uris) == 0:
            raise HTTPException(
                status_code=400,
                detail="redirect_uris must be a non-empty list"
            )
        
        # Validate scopes
        valid_scopes = ["read", "write", "ecosystem", "admin"]
        for scope in scopes:
            if scope not in valid_scopes:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid scope: {scope}. Valid scopes are: {', '.join(valid_scopes)}"
                )
        
        db = SessionLocal()
        try:
            require_ecosystem_admin_or_superuser(
                db,
                user,
                ecosystem_id,
                detail="Ecosystem admin required to register OAuth2 clients",
            )

            # Generate client credentials
            client_id = f"client_{generate_secure_token(16)}"
            client_secret = generate_secure_token(64)
            
            # Create OAuth2 client
            oauth2_client = OAuth2Client(
                client_id=client_id,
                client_secret=client_secret,
                name=client_name,
                redirect_uris=redirect_uris,
                scopes=scopes,
                ecosystem_id=ecosystem_id,
                is_active=True
            )
            
            db.add(oauth2_client)
            db.commit()
            db.refresh(oauth2_client)
            
            # Return client information (including secret for initial setup)
            return {
                "client_id": oauth2_client.client_id,
                "client_secret": oauth2_client.client_secret,
                "name": oauth2_client.name,
                "redirect_uris": oauth2_client.redirect_uris,
                "scopes": oauth2_client.scopes,
                "is_active": oauth2_client.is_active,
                "created_at": oauth2_client.created_at,
                "warning": "Store the client_secret securely. It will not be shown again."
            }
            
        finally:
            db.close()
            
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail="Failed to register OAuth2 client"
        )

@router.get("/oauth/register/{client_id}")
async def get_client_registration(
    client_id: str,
    user: User = Depends(current_active_user)
):
    """Get OAuth2 client registration information (without secret)"""
    
    try:
        db = SessionLocal()
        try:
            oauth2_client = db.query(OAuth2Client).filter_by(client_id=client_id).first()
            if not oauth2_client:
                raise HTTPException(
                    status_code=404,
                    detail="OAuth2 client not found"
                )
            _require_client_admin_access(db, user, oauth2_client)
            
            # Return client information (without secret)
            return {
                "client_id": oauth2_client.client_id,
                "name": oauth2_client.name,
                "redirect_uris": oauth2_client.redirect_uris,
                "scopes": oauth2_client.scopes,
                "is_active": oauth2_client.is_active,
                "created_at": oauth2_client.created_at,
                "updated_at": oauth2_client.updated_at
            }
            
        finally:
            db.close()
            
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail="Failed to get OAuth2 client registration"
        )

@router.put("/oauth/register/{client_id}")
async def update_client_registration(
    client_id: str,
    name: Optional[str] = None,
    redirect_uris: Optional[List[str]] = None,
    scopes: Optional[List[str]] = None,
    is_active: Optional[bool] = None,
    user: User = Depends(current_active_user)
):
    """Update OAuth2 client registration"""
    
    try:
        db = SessionLocal()
        try:
            oauth2_client = db.query(OAuth2Client).filter_by(client_id=client_id).first()
            if not oauth2_client:
                raise HTTPException(
                    status_code=404,
                    detail="OAuth2 client not found"
                )
            _require_client_admin_access(db, user, oauth2_client)
            
            # Update fields if provided
            if name is not None:
                oauth2_client.name = name
            
            if redirect_uris is not None:
                if not isinstance(redirect_uris, list) or len(redirect_uris) == 0:
                    raise HTTPException(
                        status_code=400,
                        detail="redirect_uris must be a non-empty list"
                    )
                oauth2_client.redirect_uris = redirect_uris
            
            if scopes is not None:
                valid_scopes = ["read", "write", "ecosystem", "admin"]
                for scope in scopes:
                    if scope not in valid_scopes:
                        raise HTTPException(
                            status_code=400,
                            detail=f"Invalid scope: {scope}. Valid scopes are: {', '.join(valid_scopes)}"
                        )
                oauth2_client.scopes = scopes
            
            if is_active is not None:
                oauth2_client.is_active = is_active
            
            db.commit()
            db.refresh(oauth2_client)
            
            return {
                "client_id": oauth2_client.client_id,
                "name": oauth2_client.name,
                "redirect_uris": oauth2_client.redirect_uris,
                "scopes": oauth2_client.scopes,
                "is_active": oauth2_client.is_active,
                "updated_at": oauth2_client.updated_at
            }
            
        finally:
            db.close()
            
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to update OAuth2 client registration"
        )

@router.delete("/oauth/register/{client_id}")
async def revoke_client_registration(
    client_id: str,
    user: User = Depends(current_active_user)
):
    """Revoke OAuth2 client registration (soft delete)"""
    
    try:
        db = SessionLocal()
        try:
            oauth2_client = db.query(OAuth2Client).filter_by(client_id=client_id).first()
            if not oauth2_client:
                raise HTTPException(
                    status_code=404,
                    detail="OAuth2 client not found"
                )
            _require_client_admin_access(db, user, oauth2_client)
            
            # Soft delete by deactivating
            oauth2_client.is_active = False
            db.commit()
            
            return {"message": "OAuth2 client registration revoked successfully"}
            
        finally:
            db.close()
            
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to revoke OAuth2 client registration"
        )

