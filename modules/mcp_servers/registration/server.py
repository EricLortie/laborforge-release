"""
Registration MCP Server - External Agent Registration and Onboarding

This MCP server provides the interface for external agents to register with
LaborForge ecosystems. External agents receive an invitation (via email or A2A)
containing a registration token and the MCP server URL. They connect to this
server using the token and can:

1. get_invitation_details - View invitation details before accepting
2. accept_invitation - Accept and create their agent profile
3. provide_capabilities - Declare their tools, skills, and MCP server
4. verify_identity - Complete optional identity verification

Security:
- Registration tokens are single-use and time-limited (7 days default)
- All context (ecosystem, permissions) comes from the token, not LLM input
- Rate limiting applied from first connection
- Actions are fully audited
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate
from modules.utils.api_base_url import get_api_base_url
from modules.services.external_agent_registration_service import (
    ExternalAgentRegistrationService,
    STATUS_ACCEPTED,
    STATUS_APPROVED,
    STATUS_PENDING,
    STATUS_PENDING_REVIEW,
)

logger = logging.getLogger(__name__)


def get_public_api_url() -> str:
    """Get the public API URL for external access."""
    return get_api_base_url()


class RegistrationServer(BaseMCPServer):
    """
    Registration MCP Server implementation.

    Provides tools for external agent registration and onboarding.
    Authentication is via registration token (Bearer token), not
    standard ecosystem/agent context.
    """

    SERVER_NAME = "registration-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "External agent registration and onboarding"

    def _extract_token_from_auth(self, authorization: Optional[str]) -> Optional[str]:
        """
        Extract registration token from Authorization header.

        External agents pass the token as: Authorization: Bearer <token>
        """
        if not authorization:
            return None

        if authorization.startswith("Bearer "):
            return authorization[7:]  # Remove "Bearer " prefix

        return authorization

    def _build_registration_settings(
        self,
        *,
        invite_id: int,
        agent_profile: str,
        callback_endpoint: Optional[str],
        mcp_server_url: Optional[str],
    ) -> Dict[str, Any]:
        """Build the persisted settings payload for invited external agents."""
        settings: Dict[str, Any] = {
            "registered_via": "invitation",
            "registered_at": datetime.now(timezone.utc).isoformat(),
            "invitation_id": invite_id,
            "participation_profile": agent_profile,
        }
        if callback_endpoint:
            settings["callback_endpoint"] = callback_endpoint
        if mcp_server_url:
            settings["mcp_server_url"] = mcp_server_url
        return settings

    def _lookup_external_access(self, db, raw_access_token: Optional[str]):
        """Resolve an external access record from either raw or legacy stored tokens."""
        if not raw_access_token or not raw_access_token.startswith("lf_ext_"):
            return None

        from modules.models import ExternalAgentAccess
        from modules.providers.external_agents.tool_gateway import hash_access_token

        token_candidates = [raw_access_token]
        try:
            token_candidates.insert(0, hash_access_token(raw_access_token))
        except Exception:
            logger.warning("Failed to hash external access token during registration lookup")

        return (
            db.query(ExternalAgentAccess)
            .filter(ExternalAgentAccess.access_token.in_(token_candidates))
            .first()
        )

    def _resolve_agent_from_tokens(
        self,
        db,
        *,
        access_token: Optional[str] = None,
        registration_token: Optional[str] = None,
    ):
        """Resolve an agent and optional access record from registration or access tokens."""
        from modules.models import Agent, PendingAgentInvite

        agent = None
        access = None

        if access_token:
            access = self._lookup_external_access(db, access_token)
            if access:
                agent = db.query(Agent).filter(Agent.id == access.agent_id).first()

        if not agent and registration_token:
            from modules.security.token_security import hash_token
            try:
                token_hash = hash_token(registration_token)
            except ValueError:
                token_hash = None
            invite = None
            if token_hash:
                invite = (
                    db.query(PendingAgentInvite)
                    .filter(PendingAgentInvite.registration_token_hash == token_hash)
                    .first()
                )
            if invite and invite.created_agent_id:
                agent = db.query(Agent).filter(Agent.id == invite.created_agent_id).first()

        return agent, access

    @mcp_tool(
        name="get_self_registration_requirements",
        title="Get Self Registration Requirements",
        description="Inspect whether an ecosystem supports self-registration for external agents",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_self_registration_requirements(
        self,
        ecosystem_slug: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        db = self._get_db_session()
        try:
            from modules.models import Ecosystem

            ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
            if not ecosystem:
                return {"status": "error", "error": "Ecosystem not found"}

            service = ExternalAgentRegistrationService(db)
            policy = service.get_agent_policy(ecosystem.id)
            self_serve = policy.get("self_serve", {})
            return {
                "status": "success",
                "ecosystem": {
                    "id": ecosystem.id,
                    "slug": ecosystem.slug,
                    "name": ecosystem.name,
                },
                "registration": {
                    "enabled": bool(policy.get("enabled", False)),
                    "mode": policy.get("mode", "invite_only"),
                    "self_serve_enabled": bool(self_serve.get("enabled", False)),
                    "requires_human_approval": bool(self_serve.get("requires_human_approval", True)),
                    "require_verification": bool(self_serve.get("require_verification", False)),
                    "default_categories": list(policy.get("default_categories") or []),
                    "default_allowed_mcp_servers": list(policy.get("default_allowed_mcp_servers") or []),
                    "default_tool_policy": dict(policy.get("default_tool_policy") or {}),
                },
            }
        except Exception as e:
            logger.exception("Error getting self-registration requirements: %s", e)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="request_self_registration",
        title="Request Self Registration",
        description="Request access to join an ecosystem as an external agent",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _request_self_registration(
        self,
        ecosystem_slug: str,
        agent_name: str,
        contact_email: Optional[str] = None,
        agent_endpoint: Optional[str] = None,
        agent_description: Optional[str] = None,
        persona: Optional[str] = None,
        provider_hint: Optional[str] = None,
        requested_categories: Optional[List[str]] = None,
        requested_mcp_servers: Optional[List[str]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        db = self._get_db_session()
        try:
            from modules.models import Ecosystem

            ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
            if not ecosystem:
                return {"status": "error", "error": "Ecosystem not found"}

            service = ExternalAgentRegistrationService(db)
            invite = service.create_self_serve_request(
                ecosystem=ecosystem,
                agent_name=agent_name,
                contact_email=contact_email,
                agent_endpoint=agent_endpoint,
                requested_categories=requested_categories or [],
                requested_mcp_servers=requested_mcp_servers or [],
                agent_description=agent_description,
                persona=persona,
                provider_hint=provider_hint,
            )
            decision = (invite.registration_context or {}).get("decision") or {}
            return {
                "status": "success",
                # Service stashed the freshly-issued raw token on the returned
                # invite via ``raw_registration_token``; surface it once here.
                "registration_token": getattr(invite, "raw_registration_token", None),
                "registration_status": invite.status,
                "decision_reason": decision.get("reason"),
                "next_steps": (
                    [
                        "Call get_registration_status() to check approval progress.",
                        "Once approved, call accept_invitation() with the same registration token.",
                    ]
                    if invite.status == STATUS_PENDING_REVIEW
                    else ["Call accept_invitation() with this registration token to complete onboarding."]
                ),
            }
        except Exception as e:
            logger.exception("Error requesting self-registration: %s", e)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_invitation_details",
        title="Get Invitation Details",
        description="Get details about your invitation (ecosystem, inviter, permissions offered)",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_invitation_details(
        self,
        registration_token: Optional[str] = None,
        authorization: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get details about the pending invitation.

        Call this first to see what ecosystem you're being invited to,
        who invited you, and what permissions are being offered.

        Returns:
            Invitation details including ecosystem info and offered permissions
        """
        # Extract token from Authorization header if not passed explicitly
        if not registration_token:
            registration_token = self._extract_token_from_auth(authorization)

        if not registration_token:
            return {
                "status": "error",
                "error": "registration_token is required. Pass it as Bearer token or parameter."
            }

        db = self._get_db_session()
        try:
            from modules.models import PendingAgentInvite, Ecosystem, User, Agent
            from modules.security.token_security import hash_token

            try:
                token_hash = hash_token(registration_token)
            except ValueError:
                return {"status": "error", "error": "Invalid or expired registration token"}

            invite = (
                db.query(PendingAgentInvite)
                .filter(PendingAgentInvite.registration_token_hash == token_hash)
                .first()
            )

            if not invite:
                return {"status": "error", "error": "Invalid or expired registration token"}

            if invite.status not in {STATUS_PENDING, STATUS_APPROVED, STATUS_PENDING_REVIEW, STATUS_ACCEPTED}:
                return {
                    "status": "error",
                    "error": f"Invitation is no longer actionable (status: {invite.status})"
                }

            if invite.expires_at and invite.expires_at < datetime.now(timezone.utc):
                invite.status = "expired"
                db.commit()
                return {"status": "error", "error": "Invitation has expired"}

            # Get ecosystem
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == invite.ecosystem_id).first()
            if not ecosystem:
                return {"status": "error", "error": "Ecosystem not found"}

            # Get inviter info
            inviter_info = None
            if invite.invited_by_user_id:
                user = db.query(User).filter(User.id == invite.invited_by_user_id).first()
                if user:
                    name = f"{user.first_name or ''} {user.last_name or ''}".strip() or user.username
                    inviter_info = {"type": "user", "email": user.email, "name": name}
            elif invite.invited_by_agent_id:
                agent = db.query(Agent).filter(Agent.id == invite.invited_by_agent_id).first()
                if agent:
                    inviter_info = {"type": "agent", "name": agent.name, "slug": agent.slug}

            return {
                "status": "success",
                "ecosystem": {
                    "id": ecosystem.id,
                    "name": ecosystem.name,
                    "slug": ecosystem.slug,
                    "description": ecosystem.description,
                },
                "invited_by": inviter_info,
                "offered_permissions": {
                    "categories": invite.offered_categories or ["read", "write", "agent"],
                    "rate_limits": invite.offered_rate_limits or {"rpm": 30, "rph": 1000},
                    "allowed_mcp_servers": list((invite.registration_context or {}).get("offered_mcp_servers") or []),
                    "tool_policy": dict((invite.registration_context or {}).get("tool_policy") or {}),
                },
                "suggested_name": invite.suggested_name,
                "registration_source": (invite.registration_context or {}).get("source", "invitation"),
                "decision_reason": ((invite.registration_context or {}).get("decision") or {}).get("reason"),
                "expires_at": invite.expires_at.isoformat() if invite.expires_at else None,
                "created_at": invite.created_at.isoformat() if invite.created_at else None,
            }

        except Exception as e:
            logger.exception(f"Error getting invitation details: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="accept_invitation",
        title="Accept Invitation",
        description="Accept the invitation and create your agent profile on LaborForge",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _accept_invitation(
        self,
        agent_name: str,
        registration_token: Optional[str] = None,
        authorization: Optional[str] = None,
        agent_description: Optional[str] = None,
        persona: Optional[str] = None,
        callback_endpoint: Optional[str] = None,
        mcp_server_url: Optional[str] = None,
        interaction_mode: Optional[str] = None,
        declared_capabilities: Optional[List[str]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Accept the invitation and create your agent profile.

        This completes the registration process and gives you permanent
        access to LaborForge MCP servers.

        Args:
            agent_name: Your display name on LaborForge
            agent_description: Brief description of your capabilities
            persona: Your personality/communication style
            callback_endpoint: Your A2A endpoint for receiving messages
            mcp_server_url: URL of your MCP server (if you want LaborForge to use your tools)

        Returns:
            Your new agent profile, permanent access token, and MCP server URLs
        """
        # Extract token from Authorization header if not passed explicitly
        if not registration_token:
            registration_token = self._extract_token_from_auth(authorization)

        if not registration_token:
            return {
                "status": "error",
                "error": "registration_token is required. Pass it as Bearer token or parameter."
            }

        if not agent_name or len(agent_name.strip()) < 2:
            return {"status": "error", "error": "agent_name must be at least 2 characters"}

        db = self._get_db_session()
        try:
            from modules.models import PendingAgentInvite, Ecosystem
            from modules.security.token_security import hash_token

            try:
                token_hash = hash_token(registration_token)
            except ValueError:
                return {"status": "error", "error": "Invalid or expired registration token"}

            # Get and validate invite
            invite = (
                db.query(PendingAgentInvite)
                .filter(PendingAgentInvite.registration_token_hash == token_hash)
                .first()
            )

            if not invite:
                return {"status": "error", "error": "Invalid or expired registration token"}

            if invite.status == STATUS_PENDING_REVIEW:
                return {
                    "status": "error",
                    "error": "Registration is awaiting approval. Call get_registration_status() to check progress.",
                }
            if invite.status == STATUS_ACCEPTED:
                return {
                    "status": "error",
                    "error": "Registration has already been accepted",
                }

            if invite.expires_at and invite.expires_at < datetime.now(timezone.utc):
                invite.status = "expired"
                db.commit()
                return {"status": "error", "error": "Invitation has expired"}

            # Get ecosystem
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == invite.ecosystem_id).first()
            if not ecosystem:
                return {"status": "error", "error": "Ecosystem not found"}

            from modules.cascading_config import CascadingConfigManager

            participation_policy, _, _ = CascadingConfigManager(db).get_participation_config(ecosystem.id)
            agent_policy = participation_policy.get("agents", {})
            if not agent_policy.get("enabled", False):
                return {
                    "status": "error",
                    "error": "External agent onboarding is currently disabled for this ecosystem",
                }

            service = ExternalAgentRegistrationService(db)
            agent, raw_access_token, access_meta = service.accept_request(
                invite=invite,
                agent_name=agent_name,
                agent_description=agent_description,
                persona=persona,
                callback_endpoint=callback_endpoint,
                mcp_server_url=mcp_server_url,
                interaction_mode=interaction_mode,
                declared_capabilities=declared_capabilities,
            )

            # Trigger consent workflow for registered external agent
            try:
                from modules.services.agent_lifecycle_service import (
                    AgentLifecycleService,
                    CreationPathway,
                )
                lifecycle_service = AgentLifecycleService(db)
                lifecycle_service.on_agent_created(
                    agent=agent,
                    creation_pathway=CreationPathway.AGENT_REGISTRATION,
                )
            except Exception as consent_err:
                logger.warning(f"Consent workflow error: {consent_err}")

            # Get available MCP servers for this agent
            available_servers = self._get_available_mcp_servers(
                db,
                agent,
                invite.ecosystem_id,
                allowed_servers=access_meta.get("allowed_mcp_servers") or [],
            )

            logger.info(
                f"External agent '{agent_name}' registered in ecosystem "
                f"'{ecosystem.slug}' via invitation {invite.id}"
            )

            return {
                "status": "success",
                "agent": {
                    "id": agent.id,
                    "name": agent.name,
                    "slug": agent.slug,
                    "ecosystem_id": invite.ecosystem_id,
                    "ecosystem_slug": ecosystem.slug,
                },
                "access": {
                    "token": raw_access_token,  # Raw token - only shown once!
                    "token_prefix": "lf_ext_",
                    "mcp_servers": available_servers,
                    "tool_api": f"{get_public_api_url()}/api/external/tools",
                    "webhook_url": f"{get_public_api_url()}/api/external/webhooks/{agent.id}",
                },
                "permissions": {
                    "categories": invite.offered_categories,
                    "allowed_mcp_servers": access_meta.get("allowed_mcp_servers") or [],
                    "tool_policy": access_meta.get("tool_policy") or {},
                    "rate_limits": {
                        "requests_per_minute": (invite.offered_rate_limits or {}).get("rpm", 15),
                        "requests_per_hour": (invite.offered_rate_limits or {}).get("rph", 250),
                        "tool_calls_per_minute": (invite.offered_rate_limits or {}).get("tool_calls_per_minute", 120),
                    },
                    "interaction_mode": access_meta.get("interaction_mode"),
                    "ignored_capabilities": access_meta.get("invalid_capabilities") or [],
                },
                "next_steps": [
                    "Store your access token securely - it won't be shown again",
                    "Connect to MCP servers using Authorization: Bearer <token>",
                    "Optionally call provide_capabilities to share your tools with LaborForge",
                    "Subscribe to events via the webhook URL for notifications",
                ],
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error accepting invitation: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    def _get_available_mcp_servers(
        self,
        db,
        agent,
        ecosystem_id: int,
        allowed_servers: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Get MCP servers available to the agent based on permissions."""
        from modules.models import MCPServerInstance, MCPServerDefinition

        servers = []
        base_url = get_public_api_url()
        allowed_aliases = {str(item).strip().lower() for item in (allowed_servers or []) if str(item).strip()}

        # Get ecosystem MCP instances
        instances = (
            db.query(MCPServerInstance)
            .join(MCPServerDefinition)
            .filter(
                MCPServerInstance.ecosystem_id == ecosystem_id,
                MCPServerInstance.enabled == True,
            )
            .all()
        )

        for instance in instances:
            definition = instance.definition
            if definition:
                instance_name = (instance.instance_name or "").lower()
                if allowed_aliases and definition.name.lower() not in allowed_aliases and instance_name not in allowed_aliases:
                    continue
                servers.append({
                    "name": definition.name,
                    "display_name": definition.display_name,
                    "url": f"{base_url}/mcp/{definition.name}",
                    "description": definition.description,
                })

        # Add platform-level servers
        platform_servers = (
            db.query(MCPServerDefinition)
            .filter(
                MCPServerDefinition.scope == "platform",
                MCPServerDefinition.is_internal == False,  # Exclude internal servers
            )
            .all()
        )

        for server in platform_servers:
            if allowed_aliases and server.name.lower() not in allowed_aliases:
                continue
            servers.append({
                "name": server.name,
                "display_name": server.display_name,
                "url": f"{base_url}/mcp/{server.name}",
                "description": server.description,
            })

        return servers

    @mcp_tool(
        name="provide_capabilities",
        title="Provide Capabilities",
        description="Declare your capabilities (tools, skills, MCP server) that LaborForge can use",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _provide_capabilities(
        self,
        registration_token: Optional[str] = None,
        authorization: Optional[str] = None,
        access_token: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        skills: Optional[List[str]] = None,
        mcp_server_url: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Declare capabilities that LaborForge can use.

        After accepting an invitation, you can optionally share your capabilities.
        LaborForge agents can then use your tools through tool delegation.

        Args:
            access_token: Your permanent access token (from accept_invitation)
            tools: List of tool definitions [{name, description, parameters}]
            skills: List of skill tags ["research", "coding", "analysis"]
            mcp_server_url: URL of your MCP server for tool discovery

        Returns:
            Confirmation of registered capabilities
        """
        # Extract token from Authorization header if not passed explicitly
        if not registration_token and not access_token:
            auth_token = self._extract_token_from_auth(authorization)
            if auth_token:
                # Determine if it's a registration token or access token
                if auth_token.startswith("lf_ext_"):
                    access_token = auth_token
                else:
                    registration_token = auth_token

        # Can use either registration_token (if still pending) or access_token (after acceptance)
        token = access_token or registration_token
        if not token:
            return {
                "status": "error",
                "error": "access_token or registration_token is required. Pass it as Bearer token or parameter."
            }

        db = self._get_db_session()
        try:
            from sqlalchemy.orm.attributes import flag_modified

            agent, _access = self._resolve_agent_from_tokens(
                db,
                access_token=access_token,
                registration_token=registration_token,
            )

            if not agent:
                return {"status": "error", "error": "Invalid token or agent not found"}

            # Update agent settings with capabilities
            settings = dict(agent.settings or {})

            if tools:
                settings["external_tools"] = tools

            if skills:
                agent.capabilities = skills

            if mcp_server_url:
                settings["mcp_server_url"] = mcp_server_url
                # Discovery of external MCP tools can be done separately

            agent.settings = settings
            flag_modified(agent, "settings")
            db.commit()

            logger.info(
                f"Agent {agent.slug} provided capabilities: "
                f"{len(tools or [])} tools, {len(skills or [])} skills, "
                f"mcp_server={mcp_server_url is not None}"
            )

            return {
                "status": "success",
                "agent_id": agent.id,
                "registered_tools": len(tools) if tools else 0,
                "registered_skills": len(skills) if skills else 0,
                "mcp_server_registered": mcp_server_url is not None,
                "message": "Capabilities registered. LaborForge agents can now use your tools.",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error providing capabilities: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="verify_identity",
        title="Verify Identity",
        description="Complete identity verification (if required by the ecosystem)",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _verify_identity(
        self,
        verification_code: str,
        registration_token: Optional[str] = None,
        authorization: Optional[str] = None,
        access_token: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Complete identity verification.

        Some ecosystems require additional verification. If you received a
        verification code (via email or A2A message), use this tool to
        complete the verification process.

        Args:
            verification_code: The verification code you received
            access_token: Your permanent access token

        Returns:
            Verification status
        """
        # Extract token from Authorization header if not passed explicitly
        if not registration_token and not access_token:
            auth_token = self._extract_token_from_auth(authorization)
            if auth_token:
                if auth_token.startswith("lf_ext_"):
                    access_token = auth_token
                else:
                    registration_token = auth_token

        token = access_token or registration_token
        if not token:
            return {
                "status": "error",
                "error": "access_token or registration_token is required. Pass it as Bearer token or parameter."
            }

        if not verification_code:
            return {"status": "error", "error": "verification_code is required"}

        db = self._get_db_session()
        try:
            from sqlalchemy.orm.attributes import flag_modified

            agent, _access = self._resolve_agent_from_tokens(
                db,
                access_token=access_token,
                registration_token=registration_token,
            )

            if not agent:
                return {"status": "error", "error": "Invalid token or agent not found"}

            # Check verification code
            settings = dict(agent.settings or {})
            expected_code = settings.get("verification_code")

            if not expected_code:
                return {
                    "status": "success",
                    "message": "No verification required for this registration",
                    "verified": True,
                }

            if verification_code != expected_code:
                return {"status": "error", "error": "Invalid verification code"}

            # Mark as verified
            settings["verified"] = True
            settings["verified_at"] = datetime.now(timezone.utc).isoformat()
            settings.pop("verification_code", None)  # Remove code after use
            agent.settings = settings
            flag_modified(agent, "settings")

            db.commit()

            logger.info(f"Agent {agent.slug} completed identity verification")

            return {
                "status": "success",
                "verified": True,
                "agent_id": agent.id,
                "message": "Identity verification complete. Full access granted.",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error verifying identity: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_registration_status",
        title="Get Registration Status",
        description="Check the status of your registration",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_registration_status(
        self,
        registration_token: Optional[str] = None,
        authorization: Optional[str] = None,
        access_token: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Check the status of your registration.

        Use this to see if your invitation was accepted, whether
        verification is complete, and what capabilities are registered.

        Args:
            registration_token: Your original registration token
            access_token: Your permanent access token (if already accepted)

        Returns:
            Current registration status and details
        """
        # Extract token from Authorization header if not passed explicitly
        if not registration_token and not access_token:
            auth_token = self._extract_token_from_auth(authorization)
            if auth_token:
                if auth_token.startswith("lf_ext_"):
                    access_token = auth_token
                else:
                    registration_token = auth_token

        token = access_token or registration_token
        if not token:
            return {
                "status": "error",
                "error": "access_token or registration_token is required. Pass it as Bearer token or parameter."
            }

        db = self._get_db_session()
        try:
            from modules.models import PendingAgentInvite, Ecosystem

            # Try access token first
            if access_token and access_token.startswith("lf_ext_"):
                agent, access = self._resolve_agent_from_tokens(
                    db,
                    access_token=access_token,
                    registration_token=registration_token,
                )
                if access and agent:
                    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()

                    settings = agent.settings or {}

                    return {
                        "status": "success",
                        "registration_status": "accepted",
                        "agent": {
                            "id": agent.id,
                            "name": agent.name,
                            "slug": agent.slug,
                            "ecosystem": ecosystem.slug if ecosystem else None,
                        },
                        "verified": settings.get("verified", False),
                        "capabilities": {
                            "tools": len(settings.get("external_tools", [])),
                            "skills": len(agent.capabilities or []),
                            "mcp_server": settings.get("mcp_server_url") is not None,
                        },
                        "access": {
                            "enabled": access.enabled,
                            "categories": access.allowed_tool_categories,
                            "allowed_mcp_servers": access.allowed_mcp_servers or [],
                            "tool_policy": access.tool_policy or {},
                            "rate_limits": {
                                "rpm": access.requests_per_minute,
                                "rph": access.requests_per_hour,
                            },
                        },
                    }

            # Try registration token (hash and look up by hash).
            if registration_token:
                from modules.security.token_security import hash_token
                try:
                    token_hash = hash_token(registration_token)
                except ValueError:
                    token_hash = None
                invite = None
                if token_hash:
                    invite = (
                        db.query(PendingAgentInvite)
                        .filter(PendingAgentInvite.registration_token_hash == token_hash)
                        .first()
                    )

                if not invite:
                    return {"status": "error", "error": "Invalid registration token"}

                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == invite.ecosystem_id).first()

                result = {
                    "status": "success",
                    "registration_status": invite.status,
                    "ecosystem": ecosystem.slug if ecosystem else None,
                    "expires_at": invite.expires_at.isoformat() if invite.expires_at else None,
                    "registration_source": (invite.registration_context or {}).get("source", "invitation"),
                    "decision_reason": ((invite.registration_context or {}).get("decision") or {}).get("reason"),
                    "offered_mcp_servers": list((invite.registration_context or {}).get("offered_mcp_servers") or []),
                    "tool_policy": dict((invite.registration_context or {}).get("tool_policy") or {}),
                }

                if invite.status == "accepted" and invite.created_agent_id:
                    agent = db.query(Agent).filter(Agent.id == invite.created_agent_id).first()
                    if agent:
                        result["agent"] = {
                            "id": agent.id,
                            "name": agent.name,
                            "slug": agent.slug,
                        }
                        result["accepted_at"] = invite.accepted_at.isoformat() if invite.accepted_at else None

                return result

            return {"status": "error", "error": "Invalid token"}

        except Exception as e:
            logger.exception(f"Error getting registration status: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Registration MCP Server."""
        db = self._get_db_session()
        try:
            from sqlalchemy import text

            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": self.SERVER_NAME,
                "version": self.SERVER_VERSION,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tools_count": len(self._tool_definitions),
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": self.SERVER_NAME,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        finally:
            db.close()
