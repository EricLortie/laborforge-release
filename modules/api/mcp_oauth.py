"""
MCP OAuth API Endpoints

Handles OAuth2 authorization flows for MCP servers that require OAuth authentication.

Endpoints:
- GET  /api/mcp/oauth/providers            - List available OAuth providers
- GET  /api/mcp/oauth/{provider}/authorize - Initiate OAuth flow
- GET  /api/mcp/oauth/callback             - OAuth callback handler
- GET  /api/mcp/oauth/{instance_id}/status - Get OAuth status for instance
- POST /api/mcp/oauth/{instance_id}/refresh - Force token refresh
- DELETE /api/mcp/oauth/{instance_id}       - Revoke OAuth connection
- GET  /api/mcp/oauth/instances/needs-auth  - List instances needing auth
- GET  /api/mcp/oauth/rotation-summary      - Token rotation status summary
"""

import logging
from typing import Optional, List
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.models import User, Ecosystem, MCPServerInstance, MCPServerDefinition, AgentMCPPermission
from modules.mcp.oauth_service import MCPOAuthService
from modules.error_handler import create_safe_500_error
from modules.services.agent_oauth_notification_service import AgentOAuthNotificationService
from modules.security import (
    rate_limit,
    validate_redirect_url,
    sanitize_redirect_url,
    log_oauth_security_event,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/mcp/oauth", tags=["MCP OAuth"])


# ============================================================================
# Helper Functions
# ============================================================================

async def get_ecosystem_id_from_header(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
) -> int:
    """Extract and validate ecosystem ID from header."""
    ecosystem_id_str = request.headers.get("X-Ecosystem-ID")

    if not ecosystem_id_str:
        if user.is_superuser:
            return 1  # Default to admin ecosystem
        raise HTTPException(status_code=400, detail="X-Ecosystem-ID header required")

    try:
        ecosystem_id = int(ecosystem_id_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid ecosystem ID")

    # Verify ecosystem exists
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # Verify user has access (unless superuser)
    if not user.is_superuser:
        from modules.api.agents import require_ecosystem_membership
        require_ecosystem_membership(user=user, ecosystem_id=ecosystem_id)

    return ecosystem_id


def _get_mcp_dependency_summary(instance: MCPServerInstance, db: Session) -> dict:
    permissions = db.query(AgentMCPPermission).filter(
        AgentMCPPermission.mcp_instance_id == instance.id,
        AgentMCPPermission.enabled == True,  # noqa: E712
    ).all()
    dependent_agent_ids = sorted({int(permission.agent_id) for permission in permissions if permission.agent_id is not None})
    blocked_agent_count = (
        len(dependent_agent_ids)
        if instance.oauth_status in {"needs_auth", "expired", "error"}
        else 0
    )
    return {
        "dependent_agent_ids": dependent_agent_ids,
        "dependent_agent_count": len(dependent_agent_ids),
        "blocked_agent_count": blocked_agent_count,
    }


# ============================================================================
# Response Models
# ============================================================================

class OAuthProviderResponse(BaseModel):
    """OAuth provider information."""
    id: int
    name: str
    display_name: str
    description: Optional[str]
    icon_url: Optional[str]
    default_scopes: List[str]
    supports_pkce: bool

    class Config:
        from_attributes = True


class OAuthStatusResponse(BaseModel):
    """OAuth status for an MCP instance."""
    instance_id: int
    instance_name: str
    oauth_required: bool
    oauth_status: str
    oauth_provider: Optional[str]
    connected_at: Optional[datetime]
    connected_by_user_id: Optional[int]
    last_refresh: Optional[datetime]
    scopes: Optional[List[str]]
    error: Optional[str]
    dependent_agent_count: int = 0
    blocked_agent_count: int = 0


class OAuthAuthorizeResponse(BaseModel):
    """Response from authorize endpoint."""
    authorization_url: str
    state: str


class OAuthCallbackResponse(BaseModel):
    """Response from callback (used in error cases)."""
    success: bool
    error: Optional[str]
    error_description: Optional[str]
    redirect_url: Optional[str]


# ============================================================================
# Endpoints
# ============================================================================

@router.get("/providers", response_model=List[OAuthProviderResponse])
async def list_oauth_providers(
    db: Session = Depends(get_db),
    _user: User = Depends(current_active_user)
):
    """
    List all available OAuth providers for MCP servers.
    """
    service = MCPOAuthService(db)
    providers = service.list_providers(active_only=True)

    return [
        OAuthProviderResponse(
            id=p.id,
            name=p.name,
            display_name=p.display_name,
            description=p.description,
            icon_url=p.icon_url,
            default_scopes=p.default_scopes or [],
            supports_pkce=p.supports_pkce
        )
        for p in providers
    ]


@router.get("/{provider_name}/authorize")
@rate_limit("oauth_authorize")
async def initiate_oauth(
    provider_name: str,
    request: Request,
    mcp_instance_id: Optional[int] = Query(None, description="MCP instance to connect"),
    scopes: Optional[str] = Query(None, description="Comma-separated scopes to request"),
    final_redirect: Optional[str] = Query(None, description="URL to redirect after success"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header)
):
    """
    Initiate OAuth authorization flow for an MCP server.

    This endpoint:
    1. Validates the provider and instance
    2. Generates state + PKCE tokens
    3. Redirects user to OAuth provider's authorization page

    Query Parameters:
    - mcp_instance_id: The MCP server instance to associate with this OAuth
    - scopes: Additional scopes to request (comma-separated)
    - final_redirect: URL to redirect user after successful authorization

    Security:
    - Rate limited: 10 requests per minute per IP
    - Redirect URL validated against whitelist
    """
    # SEC-020: Validate final_redirect to prevent open redirect attacks
    if final_redirect and not validate_redirect_url(final_redirect):
        log_oauth_security_event(
            "redirect_blocked",
            request,
            details={"blocked_url": final_redirect[:200], "provider": provider_name},
            success=False
        )
        raise HTTPException(
            status_code=400,
            detail="Invalid redirect URL. Only relative paths or approved domains allowed."
        )

    # Sanitize to default if None but valid
    safe_final_redirect = sanitize_redirect_url(final_redirect, default="/settings/integrations")

    service = MCPOAuthService(db)

    # Get provider
    provider = service.get_provider(provider_name)
    if not provider:
        raise HTTPException(status_code=404, detail=f"OAuth provider '{provider_name}' not found")

    # Validate MCP instance if provided
    if mcp_instance_id:
        instance = db.query(MCPServerInstance).filter(
            MCPServerInstance.id == mcp_instance_id
        ).first()

        if not instance:
            raise HTTPException(status_code=404, detail="MCP instance not found")

        # Verify instance belongs to ecosystem (or is platform-wide)
        if instance.ecosystem_id and instance.ecosystem_id != ecosystem_id:
            if not user.is_superuser:
                raise HTTPException(status_code=403, detail="Instance belongs to different ecosystem")

        # Verify instance definition uses this OAuth provider
        if instance.definition and instance.definition.oauth_provider_id != provider.id:
            raise HTTPException(
                status_code=400,
                detail=f"MCP instance uses different OAuth provider than '{provider_name}'"
            )

    # Parse scopes
    scope_list = scopes.split(',') if scopes else None

    # Build callback URL
    # Use the request's base URL to construct callback
    base_url = str(request.base_url).rstrip('/')
    callback_uri = f"{base_url}/api/mcp/oauth/callback"

    # Generate authorization URL
    try:
        auth_url, _state = service.generate_authorization_url(
            provider=provider,
            ecosystem_id=ecosystem_id,
            user_id=user.id,
            redirect_uri=callback_uri,
            mcp_instance_id=mcp_instance_id,
            scopes=scope_list,
            final_redirect=safe_final_redirect
        )
    except ValueError as e:
        raise create_safe_500_error(e, "generating OAuth authorization URL", logger)

    # Redirect to provider's authorization page
    return RedirectResponse(url=auth_url, status_code=302)


@router.get("/callback")
@rate_limit("oauth_callback")
async def oauth_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """
    OAuth callback handler.

    This endpoint is called by OAuth providers after user authorization.
    It exchanges the authorization code for tokens and stores them.

    Note: This endpoint does not require authentication as it's called
    by the OAuth provider redirect.

    Security:
    - Rate limited: 5 requests per minute per IP (per state)
    - Redirect URLs sanitized before use
    """
    service = MCPOAuthService(db)

    # Handle OAuth errors
    if error:
        logger.warning(f"OAuth error: {error} - {error_description}")
        log_oauth_security_event(
            "oauth_error",
            request,
            details={"error": error, "error_description": error_description},
            success=False
        )

        # Try to get final_redirect from state
        final_redirect = None
        if state:
            oauth_state = service.validate_state(state)
            if oauth_state:
                final_redirect = oauth_state.final_redirect
                # Clean up state
                db.delete(oauth_state)
                db.commit()

        # SEC-020: Sanitize redirect URL before use
        safe_redirect = sanitize_redirect_url(final_redirect)

        # Redirect with error if we have a valid redirect
        if safe_redirect and safe_redirect != "/":
            from urllib.parse import quote
            error_params = f"?oauth_error={quote(error or 'unknown')}"
            if error_description:
                error_params += f"&error_description={quote(error_description[:200])}"
            return RedirectResponse(url=f"{safe_redirect}{error_params}", status_code=302)

        # Otherwise return error response
        return OAuthCallbackResponse(
            success=False,
            error=error,
            error_description=error_description
        )

    # Validate required parameters
    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing code or state parameter")

    # Exchange code for tokens
    result = await service.exchange_code_for_tokens(code, state)

    if not result['success']:
        # SEC-020: Sanitize redirect URL before use
        final_redirect = sanitize_redirect_url(result.get('final_redirect'))

        log_oauth_security_event(
            "token_exchange_failed",
            request,
            details={"error": result.get('error')},
            success=False
        )

        if final_redirect and final_redirect != "/":
            from urllib.parse import quote
            error_params = f"?oauth_error={quote(result.get('error', 'unknown'))}"
            if result.get('error_description'):
                error_params += f"&error_description={quote(result['error_description'][:200])}"
            return RedirectResponse(url=f"{final_redirect}{error_params}", status_code=302)

        return OAuthCallbackResponse(
            success=False,
            error=result['error'],
            error_description=result.get('error_description')
        )

    # Success - redirect to final destination
    # SEC-020: Sanitize redirect URL before use
    final_redirect = sanitize_redirect_url(result.get('final_redirect'))

    log_oauth_security_event(
        "token_exchange_success",
        request,
        details={"mcp_instance_id": result.get('mcp_instance_id')},
        success=True
    )

    if final_redirect and final_redirect != "/":
        success_params = "?oauth_success=true"
        if result.get('mcp_instance_id'):
            success_params += f"&mcp_instance_id={result['mcp_instance_id']}"
        return RedirectResponse(url=f"{final_redirect}{success_params}", status_code=302)

    # No redirect - return success response
    return OAuthCallbackResponse(
        success=True,
        redirect_url=final_redirect
    )


@router.get("/{instance_id}/status", response_model=OAuthStatusResponse)
async def get_oauth_status(
    instance_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header)
):
    """
    Get OAuth status for an MCP server instance.
    """
    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == instance_id
    ).first()

    if not instance:
        raise HTTPException(status_code=404, detail="MCP instance not found")

    # Verify access
    if instance.ecosystem_id and instance.ecosystem_id != ecosystem_id:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Access denied")

    # Check if OAuth is required
    definition = instance.definition
    oauth_required = definition and definition.auth_type == 'oauth'
    oauth_provider = None

    if oauth_required and definition.oauth_provider:
        oauth_provider = definition.oauth_provider.name

    # Get token metadata for scopes
    scopes = None
    if instance.oauth_status == 'authenticated':
        service = MCPOAuthService(db)
        metadata = service.get_token_metadata(instance)
        if metadata:
            scopes = metadata.get('scopes')
    AgentOAuthNotificationService(db, ecosystem_id).sync_provider_oauth_notifications(
        provider_type="mcp",
        provider=instance,
    )
    dependency_summary = _get_mcp_dependency_summary(instance, db)

    return OAuthStatusResponse(
        instance_id=instance.id,
        instance_name=instance.instance_name,
        oauth_required=oauth_required,
        oauth_status=instance.oauth_status,
        oauth_provider=oauth_provider,
        connected_at=instance.oauth_connected_at,
        connected_by_user_id=instance.oauth_user_id,
        last_refresh=instance.last_token_refresh,
        scopes=scopes,
        error=instance.oauth_error,
        dependent_agent_count=dependency_summary["dependent_agent_count"],
        blocked_agent_count=dependency_summary["blocked_agent_count"],
    )


@router.post("/{instance_id}/refresh")
@rate_limit("oauth_refresh")
async def refresh_oauth_tokens(
    instance_id: int,
    _request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header)
):
    """
    Force refresh OAuth tokens for an MCP server instance.

    Security:
    - Rate limited: 10 requests per minute per IP
    """
    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == instance_id
    ).first()

    if not instance:
        raise HTTPException(status_code=404, detail="MCP instance not found")

    # Verify access
    if instance.ecosystem_id and instance.ecosystem_id != ecosystem_id:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Access denied")

    service = MCPOAuthService(db)
    result = await service.refresh_tokens(instance)

    if not result['success']:
        raise HTTPException(
            status_code=400,
            detail=result.get('error_description', result['error'])
        )

    return {
        "success": True,
        "message": "Tokens refreshed successfully",
        "oauth_status": instance.oauth_status
    }


@router.delete("/{instance_id}")
async def revoke_oauth(
    instance_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header)
):
    """
    Revoke OAuth connection for an MCP server instance.

    This will:
    - Delete stored tokens
    - Optionally revoke at the OAuth provider
    - Mark instance as needing reauthorization
    """
    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == instance_id
    ).first()

    if not instance:
        raise HTTPException(status_code=404, detail="MCP instance not found")

    # Verify access
    if instance.ecosystem_id and instance.ecosystem_id != ecosystem_id:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Access denied")

    service = MCPOAuthService(db)
    await service.revoke_oauth(instance)

    return {
        "success": True,
        "message": "OAuth connection revoked",
        "oauth_status": instance.oauth_status
    }


@router.get("/instances/needs-auth")
async def list_instances_needing_auth(
    db: Session = Depends(get_db),
    _user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header)
):
    """
    List MCP instances that need OAuth authorization.

    Returns instances where:
    - Definition has auth_type='oauth'
    - oauth_status is 'needs_auth' or 'expired'
    """
    instances = db.query(MCPServerInstance).join(MCPServerDefinition).filter(
        MCPServerDefinition.auth_type == 'oauth',
        MCPServerInstance.oauth_status.in_(['needs_auth', 'expired']),
        (MCPServerInstance.ecosystem_id == ecosystem_id) | (MCPServerInstance.ecosystem_id == None)
    ).all()

    result = []
    for instance in instances:
        AgentOAuthNotificationService(db, ecosystem_id).sync_provider_oauth_notifications(
            provider_type="mcp",
            provider=instance,
        )
        dependency_summary = _get_mcp_dependency_summary(instance, db)
        result.append(
            {
                "id": instance.id,
                "instance_name": instance.instance_name,
                "definition_name": instance.definition.name if instance.definition else None,
                "oauth_status": instance.oauth_status,
                "oauth_provider": instance.definition.oauth_provider.name if instance.definition and instance.definition.oauth_provider else None,
                "oauth_error": instance.oauth_error,
                "dependent_agent_ids": dependency_summary["dependent_agent_ids"],
                "dependent_agent_count": dependency_summary["dependent_agent_count"],
                "blocked_agent_count": dependency_summary["blocked_agent_count"],
            }
        )
    return result


@router.get("/rotation-summary")
async def get_oauth_rotation_summary(
    db: Session = Depends(get_db),
    _user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header)
):
    """
    Get OAuth token rotation summary for all MCP instances.

    Returns similar structure to credential rotation summary:
    - Tokens needing immediate attention (expired)
    - Tokens with warnings (expiring soon, age warnings)
    - Healthy tokens

    This aligns with the API key rotation tracking for unified monitoring.
    """
    from datetime import timezone, timedelta

    service = MCPOAuthService(db)
    now = datetime.now(timezone.utc)
    expiring_threshold = now + timedelta(hours=24)
    age_warning_days = 30

    # Get all OAuth-enabled instances for this ecosystem
    instances = db.query(MCPServerInstance).join(MCPServerDefinition).filter(
        MCPServerDefinition.auth_type == 'oauth',
        MCPServerInstance.enabled == True,
        (MCPServerInstance.ecosystem_id == ecosystem_id) | (MCPServerInstance.ecosystem_id == None)
    ).all()

    summary = {
        "total_oauth_instances": len(instances),
        "needs_attention": 0,
        "warnings": 0,
        "healthy": 0,
        "instances": [],
        "checked_at": now.isoformat(),
    }

    for instance in instances:
        definition = instance.definition
        provider_name = definition.oauth_provider.name if definition and definition.oauth_provider else None

        instance_info = {
            "instance_id": instance.id,
            "instance_name": instance.instance_name,
            "server_name": definition.name if definition else "unknown",
            "oauth_provider": provider_name,
            "oauth_status": instance.oauth_status,
            "connected_at": instance.oauth_connected_at.isoformat() if instance.oauth_connected_at else None,
            "last_refresh": instance.last_token_refresh.isoformat() if instance.last_token_refresh else None,
            "alert_level": "healthy",
            "issues": [],
        }

        # Check various conditions
        if instance.oauth_status in ['needs_auth', 'error']:
            instance_info["alert_level"] = "expired"
            instance_info["issues"].append("Requires re-authorization")
            summary["needs_attention"] += 1

        elif instance.oauth_status == 'expired':
            instance_info["alert_level"] = "expired"
            instance_info["issues"].append("Token has expired")
            summary["needs_attention"] += 1

        elif instance.oauth_status == 'authenticated':
            # Get token metadata for detailed checks
            metadata = service.get_token_metadata(instance)
            expires_at = None
            connected_at = None
            has_refresh_token = False

            if metadata:
                if 'expires_at' in metadata:
                    try:
                        expires_at = datetime.fromisoformat(metadata['expires_at'])
                        if expires_at.tzinfo is None:
                            expires_at = expires_at.replace(tzinfo=timezone.utc)
                    except (ValueError, TypeError):
                        pass

                if 'connected_at' in metadata:
                    try:
                        connected_at = datetime.fromisoformat(metadata['connected_at'])
                        if connected_at.tzinfo is None:
                            connected_at = connected_at.replace(tzinfo=timezone.utc)
                    except (ValueError, TypeError):
                        pass

                has_refresh_token = metadata.get('has_refresh_token', False)
                instance_info["has_refresh_token"] = has_refresh_token
                instance_info["scopes"] = metadata.get('scopes', [])

            # Fallback estimation
            if not expires_at and instance.last_token_refresh:
                expires_at = instance.last_token_refresh + timedelta(hours=1)
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)

            if not connected_at:
                connected_at = instance.oauth_connected_at

            # Check token expiration
            if expires_at:
                instance_info["estimated_expires_at"] = expires_at.isoformat()

                if expires_at < now:
                    instance_info["alert_level"] = "expired"
                    hours_expired = int((now - expires_at).total_seconds() / 3600)
                    instance_info["issues"].append(f"Token expired {hours_expired} hours ago")
                    summary["needs_attention"] += 1

                elif expires_at < expiring_threshold:
                    hours_until = int((expires_at - now).total_seconds() / 3600)
                    if instance_info["alert_level"] == "healthy":
                        instance_info["alert_level"] = "warning"
                    instance_info["issues"].append(f"Token expires in {hours_until} hours")
                    if instance_info["alert_level"] == "warning":
                        summary["warnings"] += 1
                else:
                    summary["healthy"] += 1

            # Check token age (for non-refresh tokens)
            if connected_at and not has_refresh_token:
                token_age_days = (now - connected_at).days
                instance_info["token_age_days"] = token_age_days

                if token_age_days > age_warning_days:
                    if instance_info["alert_level"] == "healthy":
                        instance_info["alert_level"] = "warning"
                        summary["warnings"] += 1
                    instance_info["issues"].append(
                        f"Token is {token_age_days} days old without refresh capability"
                    )

            # If no specific issues but not counted yet
            if not instance_info["issues"] and instance_info["alert_level"] == "healthy":
                if instance not in [i for i in instances if i.oauth_status == 'authenticated']:
                    summary["healthy"] += 1

        else:
            summary["healthy"] += 1

        summary["instances"].append(instance_info)

    # Sort by alert level priority
    alert_priority = {"expired": 0, "urgent": 1, "warning": 2, "healthy": 3}
    summary["instances"].sort(key=lambda x: alert_priority.get(x["alert_level"], 3))

    return summary
