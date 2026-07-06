"""
Internal Service Authentication

Provides JWT-based authentication for service-to-service communication
within the Docker network. Reuses the same pattern as voice service.

Usage (API side - validating):
    from modules.api.internal_auth import verify_internal_jwt
    
    @router.get("/internal/admin/system-stats")
    def get_system_stats(claims: dict = Depends(verify_internal_jwt)):
        ecosystem_id = claims.get("ecosystem_id")
        server_id = claims.get("server_id")
        # ... implementation

Usage (Client side - generating):
    from modules.api.internal_auth import generate_internal_jwt
    
    token = generate_internal_jwt(
        issuer="laborforge-mcp",
        subject=f"mcp-server-{server_id}",
        ecosystem_id=ecosystem_id,
        server_id=server_id,
        scopes=["admin:read", "scheduler:trigger"]
    )
    headers = {"Authorization": f"Bearer {token}"}
"""

import logging
from typing import Optional, List
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import HTTPException, Request, Depends

logger = logging.getLogger(__name__)

# Shared secret for internal service authentication
# Same secret used by voice service for consistency
INTERNAL_JWT_SECRET_KEY = "INTERNAL_SERVICE_JWT_SECRET"
INTERNAL_JWT_ALGORITHM = "HS256"


def get_internal_jwt_secret() -> str:
    """
    Get the shared secret for internal service JWT authentication.

    Uses INTERNAL_SERVICE_JWT_SECRET env var, with fallback to
    VOICE_SIDECAR_JWT_SECRET for backward compatibility (see
    ``modules.security.secret_config.resolve_internal_service_secrets``,
    the single source of truth for this precedence + validation).

    In production (fail-closed environment classification), fails fast if
    no secret is configured or if a known-bad/short value is used.
    """
    from modules.security.secret_config import resolve_internal_service_secrets

    # Signers and this module's verifier use the first (canonical-first)
    # resolved secret.
    return resolve_internal_service_secrets(
        dev_fallback="dev-secret-change-in-production"
    )[0]


def verify_internal_jwt(request: Request) -> dict:
    """
    Verify JWT token from internal service (MCP servers, voice service, etc.).
    
    Dependency for FastAPI endpoints that require internal service authentication.
    
    Returns:
        dict: JWT claims containing:
            - iss (issuer): "laborforge-mcp" or "laborforge-voice"
            - sub (subject): e.g., "mcp-server-1"
            - aud (audience): "laborforge-api"
            - ecosystem_id: Ecosystem ID for multi-tenant isolation
            - server_id: MCP server instance ID (if applicable)
            - agent_id: Agent ID that triggered the call (if applicable)
            - scopes: List of allowed scopes (e.g., ["admin:read", "scheduler:trigger"])
            - exp: Expiration timestamp (required, max 5 minutes)
    
    Raises:
        HTTPException: 401 if token is missing, invalid, or expired
    """
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        logger.warning("Internal API call without Bearer token: %s", request.url.path)
        raise HTTPException(status_code=401, detail="Missing bearer token")
    
    token = auth.split(" ", 1)[1]
    secret = get_internal_jwt_secret()
    
    try:
        # Decode and validate JWT
        # NOTE: PyJWT 2.10+ requires explicit audience parameter when options={"require": ["aud"]}
        claims = jwt.decode(
            token,
            secret,
            algorithms=[INTERNAL_JWT_ALGORITHM],
            audience="laborforge-api",  # ✅ Explicitly validate audience
            options={"require": ["exp", "iss"]},  # aud is validated via audience param
            leeway=10  # 10 second clock skew tolerance
        )
        
        # Log authorization decision for audit trail
        logger.info(
            "Internal API authenticated: endpoint=%s, issuer=%s, subject=%s, ecosystem=%s, scopes=%s",
            request.url.path,
            claims.get("iss"),
            claims.get("sub"),
            claims.get("ecosystem_id"),
            claims.get("scopes", [])
        )
        
        return claims
    
    except jwt.ExpiredSignatureError:
        logger.warning("Expired internal JWT token for %s", request.url.path)
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError as e:
        logger.warning("Invalid internal JWT token: %s", e)
        raise HTTPException(status_code=401, detail="Invalid token")
    except Exception as e:
        logger.error("JWT validation error: %s", e)
        raise HTTPException(status_code=401, detail="Token validation failed")


def verify_internal_jwt_with_scope(required_scope: str):
    """
    Create a dependency that requires specific scope in JWT token.
    
    Args:
        required_scope: Scope required (e.g., "admin:read", "scheduler:trigger")
    
    Example:
        @router.post("/internal/admin/trigger-job")
        def trigger_job(claims: dict = Depends(verify_internal_jwt_with_scope("scheduler:trigger"))):
            # Only callable by services with "scheduler:trigger" scope
            pass
    """
    def dependency(claims: dict = Depends(verify_internal_jwt)) -> dict:
        scopes = claims.get("scopes", [])
        if required_scope not in scopes:
            logger.warning(
                "Insufficient scope: required=%s, provided=%s, subject=%s",
                required_scope, scopes, claims.get("sub")
            )
            raise HTTPException(
                status_code=403,
                detail=f"Insufficient permissions: requires '{required_scope}' scope"
            )
        return claims
    return dependency


def generate_internal_jwt(
    issuer: str,
    subject: str,
    ecosystem_id: Optional[int] = None,
    server_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    scopes: Optional[List[str]] = None,
    expiry_minutes: int = 5
) -> str:
    """
    Generate a JWT token for internal service authentication.
    
    Tokens are short-lived (default 5 minutes) to minimize security impact if leaked.
    
    Args:
        issuer: Service that created the token (e.g., "laborforge-mcp", "laborforge-voice")
        subject: Specific service identity (e.g., "mcp-server-1", "voice-service")
        ecosystem_id: Ecosystem ID for multi-tenant isolation
        server_id: MCP server instance ID (if from MCP server)
        agent_id: Agent ID that triggered the call
        user_id: User ID that initiated the request
        conversation_id: Conversation ID for context
        scopes: List of allowed scopes (e.g., ["admin:read", "scheduler:trigger"])
        expiry_minutes: Token validity period (default 5 minutes, max 60)
    
    Returns:
        str: Encoded JWT token
    
    Example:
        # From MCP Client Manager before calling MCP server
        token = generate_internal_jwt(
            issuer="laborforge-mcp",
            subject=f"mcp-server-{server_id}",
            ecosystem_id=1,
            server_id=1,
            agent_id=3,
            scopes=["admin:read", "scheduler:trigger"]
        )
        
        # Forward to MCP server, which forwards to API
        headers = {"Authorization": f"Bearer {token}"}
    """
    if expiry_minutes > 60:
        logger.warning("JWT expiry capped at 60 minutes (requested: %d)", expiry_minutes)
        expiry_minutes = 60
    
    now = datetime.now(timezone.utc)
    expiry = now + timedelta(minutes=expiry_minutes)
    
    payload = {
        "iss": issuer,
        "sub": subject,
        "aud": "laborforge-api",
        "iat": now,
        "exp": expiry,
    }
    
    # Add optional claims
    if ecosystem_id is not None:
        payload["ecosystem_id"] = ecosystem_id
    if server_id is not None:
        payload["server_id"] = server_id
    if agent_id is not None:
        payload["agent_id"] = agent_id
    if user_id is not None:
        payload["user_id"] = user_id
    if conversation_id is not None:
        payload["conversation_id"] = conversation_id
    if scopes:
        payload["scopes"] = scopes
    
    secret = get_internal_jwt_secret()
    token = jwt.encode(payload, secret, algorithm=INTERNAL_JWT_ALGORITHM)
    
    logger.debug(
        "Generated internal JWT: issuer=%s, subject=%s, ecosystem=%s, expires_in=%dm",
        issuer, subject, ecosystem_id, expiry_minutes
    )
    
    return token

