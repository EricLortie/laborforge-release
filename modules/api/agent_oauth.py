"""
Agent OAuth API Endpoints

Handles OAuth2 authorization flows for agent external accounts.

Supports two relationship types:
1. Identity accounts - Agent's own email/calendar (e.g., buddy@laborforge.io)
2. Delegated accounts - Agent accessing human accounts (e.g., Eric's Gmail)

Endpoints:
- GET  /api/agents/{id}/oauth/accounts              - List agent's external accounts
- GET  /api/agents/{id}/oauth/accounts/{account_id} - Get account details
- POST /api/agents/{id}/oauth/{provider}/authorize  - Initiate OAuth for account
- POST /api/agents/{id}/oauth/accounts/{account_id}/refresh - Refresh tokens
- DELETE /api/agents/{id}/oauth/accounts/{account_id} - Disconnect account
"""

import logging
from typing import Optional, List
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.models import (
    User,
    Agent,
    AgentExternalAccount,
    ConnectedAccount,
)
from modules.mcp.oauth_service import MCPOAuthService
from modules.error_handler import create_safe_500_error
from modules.services.agent_oauth_notification_service import AgentOAuthNotificationService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agents", tags=["Agent OAuth"])


# ============================================================================
# Response Models
# ============================================================================

class ExternalAccountPermissions(BaseModel):
    """Permissions for a delegated account."""
    calendar: Optional[dict] = None
    email: Optional[dict] = None
    drive: Optional[dict] = None

    class Config:
        from_attributes = True


class ExternalAccountResponse(BaseModel):
    """External account information."""
    id: int
    agent_id: int
    connected_account_id: int
    relationship_type: str  # "identity" | "delegated"
    account_alias: Optional[str]
    account_email: str
    provider_type: str
    permissions: dict
    is_primary: bool
    enabled: bool
    oauth_status: str  # "pending" | "authenticated" | "expired" | "error"
    oauth_connected_at: Optional[datetime]
    last_token_refresh: Optional[datetime]
    created_at: datetime

    class Config:
        from_attributes = True


class ExternalAccountCreateRequest(BaseModel):
    """Request to create/bind an external account."""
    provider: str = Field(..., description="OAuth provider name (e.g., 'google')")
    email: str = Field(..., description="Account email address")
    relationship_type: str = Field(..., description="'identity' or 'delegated'")
    alias: Optional[str] = Field(None, description="Short alias for this account")
    permissions: Optional[dict] = Field(default_factory=dict, description="Permissions for delegated access")
    is_primary: bool = Field(False, description="Set as primary account for this agent")


class OAuthAuthorizeRequest(BaseModel):
    """Request to initiate OAuth for an account."""
    account_email: str = Field(..., description="Email of the account to authorize")
    scopes: Optional[List[str]] = Field(None, description="Additional OAuth scopes to request")
    final_redirect: Optional[str] = Field(None, description="URL to redirect after OAuth completes")


class AgentOAuthStatusResponse(BaseModel):
    """Summary of agent's OAuth status across all accounts."""
    agent_id: int
    agent_name: str
    total_accounts: int
    authenticated_accounts: int
    pending_accounts: int
    expired_accounts: int
    accounts_needing_action: List[dict]


# ============================================================================
# Helper Functions
# ============================================================================

def get_agent_with_access(
    agent_id: int,
    db: Session,
    user: User,
    ecosystem_id: int
) -> Agent:
    """Get agent and verify user has access."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Verify ecosystem access
    if agent.ecosystem_id != ecosystem_id and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Access denied to this agent")

    return agent


def get_external_account(
    agent: Agent,
    account_id: int,
    db: Session
) -> AgentExternalAccount:
    """Get external account binding for agent."""
    binding = db.query(AgentExternalAccount).filter(
        AgentExternalAccount.id == account_id,
        AgentExternalAccount.agent_id == agent.id
    ).first()

    if not binding:
        raise HTTPException(status_code=404, detail="External account not found")

    return binding


def build_account_response(binding: AgentExternalAccount) -> ExternalAccountResponse:
    """Build response from account binding."""
    connected = binding.connected_account

    # Determine OAuth status from connected account or MCP connections
    oauth_status = "pending"
    oauth_connected_at = None
    last_token_refresh = None

    if connected:
        if connected.token_expires_at:
            if connected.token_expires_at < datetime.now(timezone.utc):
                oauth_status = "expired"
            else:
                oauth_status = "authenticated"
                oauth_connected_at = connected.last_refresh_at
                last_token_refresh = connected.last_refresh_at
        elif connected.token_refresh_error:
            oauth_status = "error"

    return ExternalAccountResponse(
        id=binding.id,
        agent_id=binding.agent_id,
        connected_account_id=binding.connected_account_id,
        relationship_type=binding.relationship_type,
        account_alias=binding.account_alias,
        account_email=connected.account_email if connected else "",
        provider_type=connected.provider_type if connected else "",
        permissions=binding.permissions or {},
        is_primary=binding.is_primary,
        enabled=binding.enabled,
        oauth_status=oauth_status,
        oauth_connected_at=oauth_connected_at,
        last_token_refresh=last_token_refresh,
        created_at=binding.created_at
    )


# ============================================================================
# Endpoints
# ============================================================================

@router.get("/{agent_id}/oauth/accounts", response_model=List[ExternalAccountResponse])
async def list_agent_external_accounts(
    agent_id: int,
    include_disabled: bool = Query(False, description="Include disabled accounts"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """
    List all external accounts bound to an agent.

    Returns identity and delegated accounts with their OAuth status.
    """
    agent = get_agent_with_access(agent_id, db, user, ecosystem_id)

    query = db.query(AgentExternalAccount).filter(
        AgentExternalAccount.agent_id == agent.id
    )

    if not include_disabled:
        query = query.filter(AgentExternalAccount.enabled == True)

    bindings = query.all()

    return [build_account_response(b) for b in bindings]


@router.get("/{agent_id}/oauth/accounts/{account_id}", response_model=ExternalAccountResponse)
async def get_agent_external_account(
    agent_id: int,
    account_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """Get details of a specific external account."""
    agent = get_agent_with_access(agent_id, db, user, ecosystem_id)
    binding = get_external_account(agent, account_id, db)

    return build_account_response(binding)


@router.post("/{agent_id}/oauth/accounts", response_model=ExternalAccountResponse)
async def create_agent_external_account(
    agent_id: int,
    request: ExternalAccountCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """
    Create a new external account binding for an agent.

    This creates the account record but does NOT complete OAuth.
    Use the authorize endpoint to initiate the OAuth flow.
    """
    agent = get_agent_with_access(agent_id, db, user, ecosystem_id)

    # Validate relationship type
    if request.relationship_type not in ("identity", "delegated"):
        raise HTTPException(
            status_code=400,
            detail="relationship_type must be 'identity' or 'delegated'"
        )

    # Find or create ConnectedAccount
    connected = db.query(ConnectedAccount).filter(
        ConnectedAccount.ecosystem_id == agent.ecosystem_id,
        ConnectedAccount.provider_type == request.provider,
        ConnectedAccount.account_email == request.email
    ).first()

    if not connected:
        connected = ConnectedAccount(
            ecosystem_id=agent.ecosystem_id,
            provider_type=request.provider,
            account_email=request.email,
            owner_agent_id=agent.id if request.relationship_type == "identity" else None,
            is_active=True,
            created_by_user_id=user.id
        )
        db.add(connected)
        db.flush()

    # Check if binding already exists
    existing = db.query(AgentExternalAccount).filter(
        AgentExternalAccount.agent_id == agent.id,
        AgentExternalAccount.connected_account_id == connected.id
    ).first()

    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Agent already has a binding to {request.email}"
        )

    # If setting as primary, unset other primaries
    if request.is_primary:
        db.query(AgentExternalAccount).filter(
            AgentExternalAccount.agent_id == agent.id,
            AgentExternalAccount.is_primary == True
        ).update({"is_primary": False})

    # Create binding
    binding = AgentExternalAccount(
        agent_id=agent.id,
        connected_account_id=connected.id,
        relationship_type=request.relationship_type,
        account_alias=request.alias,
        permissions=request.permissions or {},
        is_primary=request.is_primary,
        enabled=True
    )
    db.add(binding)
    db.commit()
    db.refresh(binding)

    if connected and connected.token_expires_at is None:
        try:
            AgentOAuthNotificationService(db, agent.ecosystem_id).create_oauth_required_notification(
                agent=agent,
                external_account=binding,
                connected_account=connected,
                notify_user_id=user.id,
            )
        except Exception as exc:
            logger.warning("Failed to create OAuth notification for %s: %s", request.email, exc)

    logger.info(
        "Created external account binding: %s -> %s (%s)",
        agent.name,
        request.email,
        request.relationship_type,
    )

    return build_account_response(binding)


@router.get("/{agent_id}/oauth/{provider_name}/authorize")
async def initiate_agent_oauth(
    agent_id: int,
    provider_name: str,
    request: Request,
    account_email: str = Query(..., description="Email of the account to authorize"),
    scopes: Optional[str] = Query(None, description="Comma-separated additional scopes"),
    final_redirect: Optional[str] = Query(None, description="URL to redirect after success"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """
    Initiate OAuth authorization flow for an agent's external account.

    This endpoint:
    1. Validates the agent and account binding exist
    2. Generates OAuth state with agent context
    3. Redirects to OAuth provider

    After OAuth completes, tokens are stored with agent-specific keys.
    """
    agent = get_agent_with_access(agent_id, db, user, ecosystem_id)
    service = MCPOAuthService(db)

    # Get provider
    provider = service.get_provider(provider_name)
    if not provider:
        raise HTTPException(status_code=404, detail=f"OAuth provider '{provider_name}' not found")

    # Verify account binding exists
    connected = db.query(ConnectedAccount).filter(
        ConnectedAccount.ecosystem_id == agent.ecosystem_id,
        ConnectedAccount.provider_type == provider_name,
        ConnectedAccount.account_email == account_email
    ).first()

    binding = None
    if connected:
        binding = db.query(AgentExternalAccount).filter(
            AgentExternalAccount.agent_id == agent.id,
            AgentExternalAccount.connected_account_id == connected.id
        ).first()

    if not binding:
        raise HTTPException(
            status_code=404,
            detail=f"No account binding found for {account_email}. Create one first."
        )

    # Parse scopes
    scope_list = scopes.split(',') if scopes else None

    # Build callback URL
    base_url = str(request.base_url).rstrip('/')
    callback_uri = f"{base_url}/api/mcp/oauth/callback"

    # Generate authorization URL with agent context in state
    try:
        auth_url, _state = service.generate_authorization_url(
            provider=provider,
            ecosystem_id=ecosystem_id,
            user_id=user.id,
            redirect_uri=callback_uri,
            mcp_instance_id=None,  # Not MCP instance based
            scopes=scope_list,
            final_redirect=final_redirect,
            extra_state={
                "agent_id": agent.id,
                "account_email": account_email,
                "external_account_id": binding.id
            }
        )
    except ValueError as e:
        raise create_safe_500_error(e, "generating OAuth authorization URL", logger)

    # Redirect to provider
    return RedirectResponse(url=auth_url, status_code=302)


@router.post("/{agent_id}/oauth/accounts/{account_id}/refresh")
async def refresh_agent_account_tokens(
    agent_id: int,
    account_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """
    Force refresh OAuth tokens for an agent's external account.
    """
    agent = get_agent_with_access(agent_id, db, user, ecosystem_id)
    binding = get_external_account(agent, account_id, db)

    service = MCPOAuthService(db)
    connected = binding.connected_account

    if not connected:
        raise HTTPException(status_code=404, detail="Connected account not found")

    # Get provider
    provider = service.get_provider(connected.provider_type)
    if not provider:
        raise HTTPException(status_code=404, detail="OAuth provider not found")

    # Attempt refresh using agent-specific token storage
    # For now, use the connected account's refresh token
    try:
        # TODO: Implement agent-specific token refresh
        # This will use the agent's stored tokens rather than MCP instance tokens
        return {
            "success": True,
            "message": "Token refresh initiated",
            "account_email": connected.account_email
        }
    except Exception as e:
        logger.error(f"Failed to refresh tokens for {connected.account_email}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{agent_id}/oauth/accounts/{account_id}")
async def disconnect_agent_external_account(
    agent_id: int,
    account_id: int,
    revoke_tokens: bool = Query(True, description="Also revoke tokens at provider"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """
    Disconnect an external account from an agent.

    Options:
    - revoke_tokens: If true, also revokes tokens at the OAuth provider

    This removes the binding but preserves the ConnectedAccount if used elsewhere.
    """
    agent = get_agent_with_access(agent_id, db, user, ecosystem_id)
    binding = get_external_account(agent, account_id, db)

    connected = binding.connected_account
    account_email = connected.account_email if connected else "unknown"

    # Revoke tokens if requested
    if revoke_tokens and connected:
        service = MCPOAuthService(db)
        try:
            await service.revoke_account_oauth_by_email(
                agent_id=agent.id,
                account_email=account_email,
                ecosystem_id=ecosystem_id
            )
        except Exception as e:
            logger.warning(f"Failed to revoke tokens for {account_email}: {e}")

    # Remove binding
    if connected:
        AgentOAuthNotificationService(db, agent.ecosystem_id).cleanup_completed_oauth_notifications(
            agent_id=agent.id,
            account_email=account_email,
        )
    db.delete(binding)

    # If this was the owner agent, clear owner_agent_id
    if connected and connected.owner_agent_id == agent.id:
        connected.owner_agent_id = None

    db.commit()

    logger.info("Disconnected external account: %s -> %s", agent.name, account_email)

    return {
        "success": True,
        "message": f"Disconnected {account_email} from {agent.name}",
        "tokens_revoked": revoke_tokens
    }


@router.get("/{agent_id}/oauth/status", response_model=AgentOAuthStatusResponse)
async def get_agent_oauth_status(
    agent_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """
    Get summary of an agent's OAuth status across all accounts.

    Useful for identifying accounts that need re-authentication.
    """
    agent = get_agent_with_access(agent_id, db, user, ecosystem_id)

    bindings = db.query(AgentExternalAccount).filter(
        AgentExternalAccount.agent_id == agent.id,
        AgentExternalAccount.enabled == True
    ).all()

    total = len(bindings)
    authenticated = 0
    pending = 0
    expired = 0
    needs_action = []

    for binding in bindings:
        response = build_account_response(binding)

        if response.oauth_status == "authenticated":
            authenticated += 1
        elif response.oauth_status == "pending":
            pending += 1
            needs_action.append({
                "account_id": binding.id,
                "email": response.account_email,
                "provider": response.provider_type,
                "status": "pending",
                "action": "authorize",
                "authorize_url": f"/api/agents/{agent.id}/oauth/{response.provider_type}/authorize?account_email={response.account_email}"
            })
        elif response.oauth_status in ("expired", "error"):
            expired += 1
            needs_action.append({
                "account_id": binding.id,
                "email": response.account_email,
                "provider": response.provider_type,
                "status": response.oauth_status,
                "action": "reauthorize",
                "authorize_url": f"/api/agents/{agent.id}/oauth/{response.provider_type}/authorize?account_email={response.account_email}"
            })

    return AgentOAuthStatusResponse(
        agent_id=agent.id,
        agent_name=agent.name,
        total_accounts=total,
        authenticated_accounts=authenticated,
        pending_accounts=pending,
        expired_accounts=expired,
        accounts_needing_action=needs_action
    )
