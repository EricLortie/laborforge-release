"""
Agent Invitation API

API endpoints for inviting external agents to join LaborForge ecosystems.
Handles creation of invitations and management of pending invites.
"""

from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, EmailStr
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import (
    PendingAgentInvite,
    Ecosystem,
    Agent,
    User,
    UserEcosystemMembership,
)
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.constants import UserEcosystemRole
from modules.log_handlers_utils import get_logger
from modules.utils.api_base_url import get_api_base_url
from modules.services.external_agent_registration_service import (
    ExternalAgentRegistrationService,
    STATUS_PENDING,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/agent-invitations", tags=["agent-invitations"])


def get_public_api_url() -> str:
    """Get the public API URL for external access."""
    return get_api_base_url()


# Pydantic Schemas

class AgentInviteRequest(BaseModel):
    """Request to invite an external agent to an ecosystem."""
    agent_endpoint: Optional[str] = Field(
        None,
        description="A2A endpoint URL where the agent receives messages"
    )
    agent_email: Optional[EmailStr] = Field(
        None,
        description="Email address to send the invitation to"
    )
    suggested_name: Optional[str] = Field(
        None,
        description="Suggested name for the agent (can be changed on acceptance)"
    )
    categories: Optional[List[str]] = Field(
        default=None,
        description="Tool categories the agent will have access to"
    )
    rate_limits: Optional[Dict[str, int]] = Field(
        default=None,
        description="Rate limits (requests per minute/hour)"
    )
    expires_in_days: Optional[int] = Field(
        default=7,
        ge=1,
        le=30,
        description="Days until invitation expires (1-30)"
    )
    message: Optional[str] = Field(
        None,
        description="Optional personal message to include in invitation"
    )


class AgentInviteResponse(BaseModel):
    """Response after creating an agent invitation."""
    invite_id: int
    registration_token: str
    mcp_server_url: str
    invitation_message: str
    expires_at: str
    status: str


class PendingInviteRead(BaseModel):
    """Schema for reading pending invitations.

    The raw registration token is intentionally absent: it is returned
    exactly once at issue time (or rotation) and cannot be re-read here.
    Callers that lost the token must rotate via ``POST /resend``.
    """
    id: int
    agent_endpoint: Optional[str]
    agent_email: Optional[str]
    suggested_name: Optional[str]
    ecosystem_id: int
    invited_by_user_id: Optional[int]
    invited_by_agent_id: Optional[int]
    offered_categories: List[str]
    offered_rate_limits: Dict[str, Any]
    status: str
    created_at: Optional[datetime]
    expires_at: Optional[datetime]
    accepted_at: Optional[datetime]
    created_agent_id: Optional[int]

    class Config:
        from_attributes = True


def check_ecosystem_access(
    db: Session,
    user: User,
    ecosystem_id: int,
) -> None:
    """
    Check if user has admin access to the ecosystem.
    Raises HTTPException if access denied.
    """
    if user.is_superuser:
        return

    membership = (
        db.query(UserEcosystemMembership)
        .filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
        )
        .first()
    )

    if not membership or membership.effective_access_tier not in set(UserEcosystemRole.admin_roles()):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Ecosystem admin required"
        )


# B-11: bound spam from a single user or a single ecosystem.
# Counts rolling-24h ``PendingAgentInvite`` rows authored by the caller
# and within the target ecosystem. Values chosen as generous defaults
# for legitimate operator flow — a manual invite ceremony rarely exceeds
# a handful of invites per day per user, and per-ecosystem caps protect
# against compromised-operator scenarios. A cascading-config knob can
# replace the constants later if a tenant needs to tune them.
_INVITE_DAILY_CAP_PER_USER = 20
_INVITE_DAILY_CAP_PER_ECOSYSTEM = 200
_INVITE_RATE_LIMIT_WINDOW = timedelta(hours=24)


def _check_invite_rate_limits(
    db: Session, ecosystem_id: int, user_id: int
) -> None:
    """Raise ``HTTPException(429, ...)`` if the rolling-24h invite caps
    have been hit. See B-11 in ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``.
    """
    since = datetime.now(timezone.utc) - _INVITE_RATE_LIMIT_WINDOW

    user_count = (
        db.query(PendingAgentInvite)
        .filter(
            PendingAgentInvite.invited_by_user_id == user_id,
            PendingAgentInvite.created_at >= since,
        )
        .count()
    )
    if user_count >= _INVITE_DAILY_CAP_PER_USER:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Invite rate limit reached: "
                f"{_INVITE_DAILY_CAP_PER_USER} per user per 24h."
            ),
        )

    eco_count = (
        db.query(PendingAgentInvite)
        .filter(
            PendingAgentInvite.ecosystem_id == ecosystem_id,
            PendingAgentInvite.created_at >= since,
        )
        .count()
    )
    if eco_count >= _INVITE_DAILY_CAP_PER_ECOSYSTEM:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Invite rate limit reached: "
                f"{_INVITE_DAILY_CAP_PER_ECOSYSTEM} per ecosystem per 24h."
            ),
        )


@router.post("/invite", response_model=AgentInviteResponse)
async def invite_agent(
    request: AgentInviteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Invite an external agent to join an ecosystem.

    Creates a pending invitation with a registration token. The token can be
    sent to the external agent via email or A2A message. The agent connects
    to the Registration MCP Server and uses the token to accept the invitation.

    Requires ecosystem admin or superuser permissions.
    """
    # Check access
    check_ecosystem_access(db, current_user, ecosystem_id)
    _check_invite_rate_limits(db, ecosystem_id, current_user.id)

    from modules.cascading_config import CascadingConfigManager

    participation_policy, _, _ = CascadingConfigManager(db).get_participation_config(ecosystem_id)
    agent_policy = participation_policy.get("agents", {})
    if not agent_policy.get("enabled", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="External agent onboarding is disabled for this ecosystem",
        )

    # Get ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ecosystem not found"
        )

    # Require at least one delivery method
    if not request.agent_endpoint and not request.agent_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either agent_endpoint or agent_email is required"
        )

    default_categories = list(agent_policy.get("default_categories") or ["read", "agent"])
    requested_categories = request.categories or default_categories
    effective_categories = [category for category in requested_categories if category in default_categories]
    if not effective_categories:
        effective_categories = default_categories

    default_rate_limits = dict(agent_policy.get("default_rate_limits") or {"rpm": 15, "rph": 250})
    requested_rate_limits = request.rate_limits or default_rate_limits
    effective_rate_limits = {
        "rpm": min(int(requested_rate_limits.get("rpm", default_rate_limits.get("rpm", 15))), int(default_rate_limits.get("rpm", 15))),
        "rph": min(int(requested_rate_limits.get("rph", default_rate_limits.get("rph", 250))), int(default_rate_limits.get("rph", 250))),
    }

    # Generate registration token. Raw value is sent in the email/A2A message
    # and returned in the response below; only the hash is persisted.
    from modules.security.token_security import generate_registration_token
    raw_registration_token, registration_token_hash = generate_registration_token()

    # Calculate expiration
    expires_at = datetime.now(timezone.utc) + timedelta(days=request.expires_in_days or 7)

    registration_service = ExternalAgentRegistrationService(db)
    effective_access = registration_service.build_effective_access_policy(
        policy=agent_policy,
        requested_categories=effective_categories,
    )

    # Create pending invite
    invite = PendingAgentInvite(
        registration_token_hash=registration_token_hash,
        agent_endpoint=request.agent_endpoint,
        agent_email=request.agent_email,
        suggested_name=request.suggested_name,
        ecosystem_id=ecosystem_id,
        invited_by_user_id=current_user.id,
        offered_categories=effective_categories,
        offered_rate_limits=effective_rate_limits,
        expires_at=expires_at,
        registration_context=registration_service.build_registration_context(
            source="invitation",
            policy=agent_policy,
            status=STATUS_PENDING,
            decision_reason=None,
            contact_domain=None,
            offered_mcp_servers=effective_access["allowed_mcp_servers"],
            tool_policy=effective_access["tool_policy"],
            requested={
                "invited_by_user_id": current_user.id,
                "suggested_name": request.suggested_name,
            },
        ),
    )
    db.add(invite)
    db.commit()
    db.refresh(invite)

    # Build MCP server URL
    base_url = get_public_api_url()
    mcp_server_url = f"{base_url}/mcp/registration"

    # Build invitation message
    personal_message = f"\n\n{request.message}\n" if request.message else ""
    invitation_message = f"""You've been invited to join {ecosystem.name} on LaborForge.{personal_message}
To accept, connect to our Registration MCP Server:
  URL: {mcp_server_url}
  Token: {raw_registration_token}

Use the token as your Bearer authorization, then call:
  1. get_invitation_details() - See what you're joining
  2. accept_invitation(agent_name="Your Name") - Create your profile
  3. provide_capabilities(...) - Tell us what you can do (optional)

Your invitation expires in {request.expires_in_days or 7} days.
"""

    # Send via email if provided
    if request.agent_email:
        try:
            from modules.services.email_service import EmailService

            email_service = EmailService(db, ecosystem_id)
            result = await email_service.send_email(
                to=[request.agent_email],
                subject=f"Invitation to join {ecosystem.name} on LaborForge",
                body=invitation_message,
                tags=["agent-invitation"],
                metadata={"invite_id": invite.id, "ecosystem_id": ecosystem_id},
            )
            if result.success:
                logger.info(f"Sent invitation email to {request.agent_email}")
            else:
                logger.warning(f"Failed to send invitation email: {result.error}")
        except ValueError as e:
            # No email provider configured - log but don't fail
            logger.info(f"Email sending skipped (no provider configured): {e}")
        except Exception as e:
            logger.warning(f"Error sending invitation email: {e}")

    # Send via A2A if endpoint provided
    if request.agent_endpoint:
        try:
            import httpx

            # Send invitation via A2A protocol SendMessage
            a2a_payload = {
                "jsonrpc": "2.0",
                "method": "message/send",
                "params": {
                    "message": {
                        "role": "user",
                        "parts": [
                            {
                                "type": "text",
                                "text": invitation_message,
                            }
                        ],
                    },
                    "metadata": {
                        "type": "invitation",
                        "ecosystem": ecosystem.name,
                        "invite_id": str(invite.id),
                        "mcp_server_url": mcp_server_url,
                        "registration_token": raw_registration_token,
                        "expires_at": expires_at.isoformat(),
                    },
                },
                "id": str(invite.id),
            }

            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(
                    request.agent_endpoint,
                    json=a2a_payload,
                    headers={"Content-Type": "application/json"},
                )
                if response.status_code == 200:
                    logger.info(f"Sent A2A invitation to {request.agent_endpoint}")
                else:
                    logger.warning(
                        f"A2A invitation sent but got status {response.status_code}: {response.text[:200]}"
                    )
        except Exception as e:
            logger.warning(f"Error sending A2A invitation to {request.agent_endpoint}: {e}")

    logger.info(
        f"Created agent invitation {invite.id} for ecosystem {ecosystem.slug} "
        f"by user {current_user.id}"
    )

    return AgentInviteResponse(
        invite_id=invite.id,
        registration_token=raw_registration_token,
        mcp_server_url=mcp_server_url,
        invitation_message=invitation_message,
        expires_at=expires_at.isoformat(),
        status="pending",
    )


@router.get("/pending", response_model=List[PendingInviteRead])
async def list_pending_invites(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List all pending agent invitations for this ecosystem."""
    check_ecosystem_access(db, current_user, ecosystem_id)

    invites = (
        db.query(PendingAgentInvite)
        .filter(
            PendingAgentInvite.ecosystem_id == ecosystem_id,
            PendingAgentInvite.status == "pending",
        )
        .order_by(PendingAgentInvite.created_at.desc())
        .all()
    )

    return invites


@router.get("/all", response_model=List[PendingInviteRead])
async def list_all_invites(
    status_filter: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List all agent invitations for this ecosystem (all statuses)."""
    check_ecosystem_access(db, current_user, ecosystem_id)

    query = db.query(PendingAgentInvite).filter(
        PendingAgentInvite.ecosystem_id == ecosystem_id,
    )

    if status_filter:
        query = query.filter(PendingAgentInvite.status == status_filter)

    invites = query.order_by(PendingAgentInvite.created_at.desc()).all()

    return invites


@router.get("/{invite_id}", response_model=PendingInviteRead)
async def get_invite(
    invite_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get details of a specific invitation."""
    check_ecosystem_access(db, current_user, ecosystem_id)

    invite = (
        db.query(PendingAgentInvite)
        .filter(
            PendingAgentInvite.id == invite_id,
            PendingAgentInvite.ecosystem_id == ecosystem_id,
        )
        .first()
    )

    if not invite:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found"
        )

    return invite


@router.delete("/{invite_id}")
async def revoke_invite(
    invite_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Revoke a pending invitation."""
    check_ecosystem_access(db, current_user, ecosystem_id)

    invite = (
        db.query(PendingAgentInvite)
        .filter(
            PendingAgentInvite.id == invite_id,
            PendingAgentInvite.ecosystem_id == ecosystem_id,
        )
        .first()
    )

    if not invite:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found"
        )

    if invite.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot revoke invitation with status: {invite.status}"
        )

    invite.status = "revoked"
    db.commit()

    logger.info(
        f"Revoked agent invitation {invite_id} for ecosystem {ecosystem_id} "
        f"by user {current_user.id}"
    )

    return {"status": "revoked", "invite_id": invite_id}


@router.post("/{invite_id}/resend")
async def resend_invite(
    invite_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Resend a pending invitation.

    Generates a new token and extends expiration by 7 days.
    """
    check_ecosystem_access(db, current_user, ecosystem_id)

    invite = (
        db.query(PendingAgentInvite)
        .filter(
            PendingAgentInvite.id == invite_id,
            PendingAgentInvite.ecosystem_id == ecosystem_id,
        )
        .first()
    )

    if not invite:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found"
        )

    if invite.status not in ["pending", "expired"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot resend invitation with status: {invite.status}"
        )

    # Resend rotates the token: fresh raw, persist hash, return raw once below.
    from modules.security.token_security import generate_registration_token
    raw_registration_token, invite.registration_token_hash = generate_registration_token()
    invite.expires_at = datetime.now(timezone.utc) + timedelta(days=7)
    invite.status = "pending"
    db.commit()

    # Get ecosystem for message
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()

    base_url = get_public_api_url()
    mcp_server_url = f"{base_url}/mcp/registration"

    logger.info(
        f"Resent agent invitation {invite_id} for ecosystem {ecosystem_id} "
        f"by user {current_user.id}"
    )

    return {
        "status": "resent",
        "invite_id": invite_id,
        "new_token": raw_registration_token,
        "mcp_server_url": mcp_server_url,
        "expires_at": invite.expires_at.isoformat(),
    }


# ─── Internal Endpoints for External Runtimes ─────────────────────────────────

class InvitationLookupResponse(BaseModel):
    """Response for invitation lookup by external runtimes."""
    found: bool
    invite_id: Optional[int] = None
    registration_token: Optional[str] = None
    mcp_server_url: Optional[str] = None
    suggested_name: Optional[str] = None
    ecosystem_id: Optional[int] = None
    ecosystem_slug: Optional[str] = None
    offered_categories: Optional[List[str]] = None
    offered_rate_limits: Optional[Dict[str, Any]] = None
    expires_at: Optional[str] = None


@router.get("/lookup/{agent_slug}", response_model=InvitationLookupResponse)
async def lookup_invitation_by_slug(
    agent_slug: str,
    ecosystem_slug: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """
    Lookup pending invitation by agent slug.

    This endpoint is used by external runtimes (like OpenClaw) to find
    pending invitations for their agents. No authentication required
    since the registration token acts as the authentication.

    Args:
        agent_slug: Agent slug/ID to look up (e.g., "molty")
        ecosystem_slug: Optional ecosystem slug to narrow search

    Returns:
        Invitation details including registration token and MCP server URL
    """
    query = db.query(PendingAgentInvite).filter(
        PendingAgentInvite.status == "pending",
    )

    # Filter by ecosystem if provided
    if ecosystem_slug:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if ecosystem:
            query = query.filter(PendingAgentInvite.ecosystem_id == ecosystem.id)
        else:
            return InvitationLookupResponse(found=False)

    # Try matching by suggested_name (case-insensitive)
    invite = query.filter(
        PendingAgentInvite.suggested_name.ilike(agent_slug)
    ).first()

    if not invite:
        # Try partial match
        invite = query.filter(
            PendingAgentInvite.suggested_name.ilike(f"%{agent_slug}%")
        ).first()

    if not invite:
        return InvitationLookupResponse(found=False)

    # Check if expired
    if invite.expires_at and invite.expires_at < datetime.now(timezone.utc):
        invite.status = "expired"
        db.commit()
        return InvitationLookupResponse(found=False)

    # Get ecosystem info
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == invite.ecosystem_id).first()

    base_url = get_public_api_url()

    # Raw token is never re-issued via lookup — only available at create/resend.
    # Runtimes that need to bootstrap auth must use the token they were given
    # OOB; this endpoint simply confirms an invite exists for them.
    return InvitationLookupResponse(
        found=True,
        invite_id=invite.id,
        registration_token=None,
        mcp_server_url=f"{base_url}/mcp/registration",
        suggested_name=invite.suggested_name,
        ecosystem_id=invite.ecosystem_id,
        ecosystem_slug=ecosystem.slug if ecosystem else None,
        offered_categories=invite.offered_categories,
        offered_rate_limits=invite.offered_rate_limits,
        expires_at=invite.expires_at.isoformat() if invite.expires_at else None,
    )


@router.get("/for-runtime/{runtime_name}")
async def get_invitations_for_runtime(
    runtime_name: str,
    db: Session = Depends(get_db),
):
    """
    Get all pending invitations for agents from a specific runtime.

    This endpoint is used by external runtimes to fetch all pending
    invitations they need to process.

    Args:
        runtime_name: Runtime name (e.g., "openclaw", "elevenlabs")

    Returns:
        List of pending invitations for agents from this runtime
    """
    # For now, we match based on the A2A endpoint containing the runtime name
    # or suggested_name patterns. In the future, this could use a more
    # sophisticated matching mechanism.

    query = db.query(PendingAgentInvite).filter(
        PendingAgentInvite.status == "pending",
    )

    # Filter by endpoint containing runtime name
    invites = query.filter(
        PendingAgentInvite.agent_endpoint.ilike(f"%{runtime_name}%")
    ).all()

    base_url = get_public_api_url()

    results = []
    for invite in invites:
        # Check if expired
        if invite.expires_at and invite.expires_at < datetime.now(timezone.utc):
            invite.status = "expired"
            continue

        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == invite.ecosystem_id).first()

        # Raw token only ever leaves the system via create/resend paths;
        # runtime-side lookups expose only the metadata.
        results.append({
            "invite_id": invite.id,
            "registration_token": None,
            "mcp_server_url": f"{base_url}/mcp/registration",
            "suggested_name": invite.suggested_name,
            "agent_endpoint": invite.agent_endpoint,
            "ecosystem_id": invite.ecosystem_id,
            "ecosystem_slug": ecosystem.slug if ecosystem else None,
            "offered_categories": invite.offered_categories,
            "offered_rate_limits": invite.offered_rate_limits,
            "expires_at": invite.expires_at.isoformat() if invite.expires_at else None,
        })

    db.commit()  # Commit any status updates

    return {
        "runtime": runtime_name,
        "count": len(results),
        "invitations": results,
    }


# ─── External Agent Access Token Management ───────────────────────────────────

class ExternalAgentAccessResponse(BaseModel):
    """Response with external agent access details."""
    agent_id: int
    agent_name: str
    agent_slug: str
    enabled: bool
    categories: List[str]
    rate_limits: Dict[str, int]
    created_at: Optional[str] = None
    last_request_at: Optional[str] = None
    total_requests: int = 0


class RegenerateTokenResponse(BaseModel):
    """Response when regenerating an access token."""
    agent_id: int
    new_token: str
    message: str


@router.get("/access/{agent_id}", response_model=ExternalAgentAccessResponse)
async def get_external_agent_access(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get access details for a registered external agent.

    Returns access configuration and usage stats (not the token itself).
    """
    check_ecosystem_access(db, current_user, ecosystem_id)

    from modules.models import ExternalAgentAccess

    # Verify agent belongs to this ecosystem
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id)
        .first()
    )

    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found in this ecosystem"
        )

    access = (
        db.query(ExternalAgentAccess)
        .filter(ExternalAgentAccess.agent_id == agent_id)
        .first()
    )

    if not access:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No external access configured for this agent"
        )

    return ExternalAgentAccessResponse(
        agent_id=agent.id,
        agent_name=agent.name,
        agent_slug=agent.slug,
        enabled=access.enabled,
        categories=access.allowed_tool_categories or [],
        rate_limits={
            "requests_per_minute": access.requests_per_minute,
            "requests_per_hour": access.requests_per_hour,
        },
        created_at=access.created_at.isoformat() if access.created_at else None,
        last_request_at=access.last_request_at.isoformat() if access.last_request_at else None,
        total_requests=access.total_requests or 0,
    )


@router.post("/access/{agent_id}/revoke")
async def revoke_external_agent_access(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Revoke access for an external agent.

    Disables the agent's access token. The token hash remains but is
    marked as disabled, preventing all API access.
    """
    check_ecosystem_access(db, current_user, ecosystem_id)

    from modules.models import ExternalAgentAccess

    # Verify agent belongs to this ecosystem
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id)
        .first()
    )

    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found in this ecosystem"
        )

    access = (
        db.query(ExternalAgentAccess)
        .filter(ExternalAgentAccess.agent_id == agent_id)
        .first()
    )

    if not access:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No external access configured for this agent"
        )

    if not access.enabled:
        return {
            "status": "already_revoked",
            "agent_id": agent_id,
            "message": "Access was already revoked"
        }

    access.enabled = False
    access.updated_at = datetime.now(timezone.utc)
    db.commit()

    logger.info(
        f"Revoked external access for agent {agent_id} ({agent.slug}) "
        f"in ecosystem {ecosystem_id} by user {current_user.id}"
    )

    return {
        "status": "revoked",
        "agent_id": agent_id,
        "message": "External agent access has been revoked"
    }


@router.post("/access/{agent_id}/restore")
async def restore_external_agent_access(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Restore access for a previously revoked external agent.

    Re-enables the existing access token.
    """
    check_ecosystem_access(db, current_user, ecosystem_id)

    from modules.models import ExternalAgentAccess

    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id)
        .first()
    )

    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found in this ecosystem"
        )

    access = (
        db.query(ExternalAgentAccess)
        .filter(ExternalAgentAccess.agent_id == agent_id)
        .first()
    )

    if not access:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No external access configured for this agent"
        )

    if access.enabled:
        return {
            "status": "already_enabled",
            "agent_id": agent_id,
            "message": "Access is already enabled"
        }

    access.enabled = True
    access.updated_at = datetime.now(timezone.utc)
    db.commit()

    logger.info(
        f"Restored external access for agent {agent_id} ({agent.slug}) "
        f"in ecosystem {ecosystem_id} by user {current_user.id}"
    )

    return {
        "status": "restored",
        "agent_id": agent_id,
        "message": "External agent access has been restored"
    }


@router.post("/access/{agent_id}/regenerate", response_model=RegenerateTokenResponse)
async def regenerate_external_agent_token(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Regenerate the access token for an external agent.

    Use this if the token may have been compromised. The old token
    is immediately invalidated and a new one is generated.

    IMPORTANT: The new token is only shown once. Store it securely.
    """
    check_ecosystem_access(db, current_user, ecosystem_id)

    from modules.models import ExternalAgentAccess

    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id)
        .first()
    )

    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found in this ecosystem"
        )

    access = (
        db.query(ExternalAgentAccess)
        .filter(ExternalAgentAccess.agent_id == agent_id)
        .first()
    )

    if not access:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No external access configured for this agent"
        )

    # Generate new token with secure hashing
    from modules.providers.external_agents.tool_gateway import generate_access_token

    raw_token, token_hash = generate_access_token()

    # Update access record with hashed token
    access.access_token = token_hash  # Store hash, not plaintext
    access.updated_at = datetime.now(timezone.utc)
    access.enabled = True  # Re-enable if was disabled
    db.commit()

    logger.info(
        f"Regenerated access token for agent {agent_id} ({agent.slug}) "
        f"in ecosystem {ecosystem_id} by user {current_user.id}"
    )

    return RegenerateTokenResponse(
        agent_id=agent_id,
        new_token=raw_token,  # Return raw token to user - only shown once
        message="Access token regenerated. Store this token securely - it won't be shown again."
    )


@router.get("/access/list")
async def list_external_agent_access(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    include_disabled: bool = False,
):
    """
    List all external agents with access in this ecosystem.

    Returns access configuration and usage stats for each agent.
    """
    check_ecosystem_access(db, current_user, ecosystem_id)

    from modules.models import ExternalAgentAccess

    query = (
        db.query(ExternalAgentAccess, Agent)
        .join(Agent, Agent.id == ExternalAgentAccess.agent_id)
        .filter(Agent.ecosystem_id == ecosystem_id)
    )

    if not include_disabled:
        query = query.filter(ExternalAgentAccess.enabled == True)

    results = query.all()

    agents = []
    for access, agent in results:
        agents.append({
            "agent_id": agent.id,
            "agent_name": agent.name,
            "agent_slug": agent.slug,
            "enabled": access.enabled,
            "categories": access.allowed_tool_categories or [],
            "rate_limits": {
                "requests_per_minute": access.requests_per_minute,
                "requests_per_hour": access.requests_per_hour,
            },
            "created_at": access.created_at.isoformat() if access.created_at else None,
            "last_request_at": access.last_request_at.isoformat() if access.last_request_at else None,
            "total_requests": access.total_requests or 0,
        })

    return {
        "ecosystem_id": ecosystem_id,
        "count": len(agents),
        "agents": agents,
    }
