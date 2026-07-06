"""
Human Interaction MCP Server - Core Implementation

Agent-to-human workflow tools including user discovery, contact, and escalation.
Migrated to standardized MCP framework.
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, func

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

logger = logging.getLogger(__name__)


class HumanInteractionServer(BaseMCPServer):
    """
    Human Interaction MCP Server implementation.

    Provides tools for agents to discover users, contact humans,
    and manage approval workflows.
    """

    SERVER_NAME = "human-interaction-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Agent-to-human workflow tools for user discovery and contact"

    def _is_platform_agent(self, db, agent_id: int) -> bool:
        """Check if agent is a system/platform agent with cross-ecosystem access."""
        from modules.models import Agent
        if not agent_id:
            return False
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        return agent.is_platform_agent if agent else False

    @mcp_tool(
        name="check_oversight",
        title="Check Oversight",
        description=(
            "Check what level of oversight applies to a capability for you, "
            "here, right now — before attempting an action. Returns the "
            "oversight level (autonomous | observed | agent_review | notify "
            "| human_approval | dual_control | forbidden), why it applies, "
            "and what to do if approval is needed. Levels autonomous through "
            "agent_review involve no humans."
        ),
        read_only=True,
    )
    async def _check_oversight(
        self,
        capability: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Introspect the AEP oversight decision for a capability.

        The decision resolver is pure — checking never mutates state, so
        agents can (and should) ask before attempting gated actions.

        Args:
            capability: Taxonomy id to check, e.g. "content.create",
                "admin.create_ecosystem". Use the same category.action ids
                as your declared capabilities.
            ecosystem_id: Ecosystem context (auto-populated).
            agent_id: Calling agent (auto-populated) — your agent-level
                oversight settings are included in the decision.
        """
        from modules.services.oversight_policy_service import (
            OVERSIGHT_LEVEL_RANKS,
            OversightPolicyService,
        )

        if not capability or not str(capability).strip():
            return {"status": "error", "error": "capability is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            agent = None
            if agent_id:
                from modules.models import Agent

                agent = db.query(Agent).filter(Agent.id == agent_id).first()

            decision = OversightPolicyService(db, ecosystem_id=ecosystem_id).decide(
                str(capability).strip(), agent=agent,
            )
            return {
                "status": "success",
                "capability": decision.capability,
                "level": decision.level,
                "enforcement": decision.enforcement,
                "human_free": not decision.human_in_loop,
                "would_block": decision.requires_gate
                and decision.level != "notify"
                and decision.enforcement == "enforced",
                "source": decision.source,
                "floors_applied": list(decision.floors_applied),
                "reason": decision.reason,
                "ladder": sorted(
                    OVERSIGHT_LEVEL_RANKS, key=OVERSIGHT_LEVEL_RANKS.get
                ),
            }
        finally:
            db.close()

    @mcp_tool(
        name="contact_human",
        description="Proactively contact a human user from an agent. If requires_response=True, creates a conversation thread the human can reply to.",
    )
    async def _contact_human(
        self,
        user_identifier: str,
        message: str,
        subject: Optional[str] = None,
        priority: Optional[str] = None,
        requires_response: Optional[bool] = False,
        context_summary: Optional[str] = None,
        context_data: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Proactively contact a human user from an agent.

        If requires_response=True, creates a conversation thread that the human
        can respond to. The notification will include a link to the conversation.

        Args:
            user_identifier: User ID, email, or "superadmin"
            message: The message to send to the human
            subject: Subject line for the notification/conversation
            priority: Notification priority (low, normal, high, critical)
            requires_response: If True, creates a conversation thread for replies
            context_summary: Brief summary shown at start of conversation (e.g., "Credential request for Slack MCP server")
            context_data: Structured data stored in conversation metadata (e.g., {"task_id": 123, "credential_type": "mcp"})
        """
        from modules.services.notification_service import NotificationService
        from modules.models import User, Agent, Conversation, Message, Ecosystem
        from modules.utils.slug_generator import generate_conversation_slug
        import uuid

        if not user_identifier:
            return {"status": "error", "error": "user_identifier is required"}
        if not message:
            return {"status": "error", "error": "message is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import UserEcosystemMembership

            # System agents (platform agents) can access users across all ecosystems
            is_system = self._is_platform_agent(db, agent_id)

            # Resolve user - scoped to ecosystem membership unless system agent
            user = None
            lookup_method = None

            if user_identifier.lower() == "superadmin":
                # Superadmin escalation - legitimate cross-tenant need
                user = db.query(User).filter(User.is_superuser == True).first()
                lookup_method = "superadmin"
            elif user_identifier.isdigit():
                user_id = int(user_identifier)
                if is_system:
                    # System agent - direct lookup
                    user = db.query(User).filter(User.id == user_id).first()
                    lookup_method = "id_system_agent"
                else:
                    # Regular agent - verify user is member of this ecosystem
                    membership = db.query(UserEcosystemMembership).filter(
                        UserEcosystemMembership.user_id == user_id,
                        UserEcosystemMembership.ecosystem_id == ecosystem_id
                    ).first()
                    if membership:
                        user = db.query(User).filter(User.id == user_id).first()
                        lookup_method = "id_with_membership"
            else:
                if is_system:
                    # System agent - search all users
                    user = db.query(User).filter(User.email == user_identifier).first()
                    if user:
                        lookup_method = "email_system_agent"
                    if not user:
                        user = db.query(User).filter(
                            func.lower(User.username) == user_identifier.lower()
                        ).first()
                        if user:
                            lookup_method = "username_system_agent"
                else:
                    # Regular agent - only within ecosystem members
                    member_ids = db.query(UserEcosystemMembership.user_id).filter(
                        UserEcosystemMembership.ecosystem_id == ecosystem_id
                    ).subquery()

                    # Try email within members
                    user = db.query(User).filter(
                        User.id.in_(member_ids),
                        User.email == user_identifier
                    ).first()
                    if user:
                        lookup_method = "email"

                    # Try username within members (case-insensitive)
                    if not user:
                        user = db.query(User).filter(
                            User.id.in_(member_ids),
                            func.lower(User.username) == user_identifier.lower()
                        ).first()
                        if user:
                            lookup_method = "username"

            if not user:
                if is_system:
                    return {
                        "status": "error",
                        "error": f"User not found: {user_identifier}",
                    }
                else:
                    # Provide helpful error with context for regular agents
                    member_count = db.query(UserEcosystemMembership).filter(
                        UserEcosystemMembership.ecosystem_id == ecosystem_id
                    ).count()
                    return {
                        "status": "error",
                        "error": f"User not found: {user_identifier}",
                        "hint": f"User must be a member of ecosystem {ecosystem_id} ({member_count} members). Use 'superadmin' to escalate to platform administrators."
                    }

            # Get agent info
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            agent_name = agent.name if agent else f"Agent #{agent_id}"

            conversation_id = None
            action_url = None

            # If response is needed, create a conversation thread
            if requires_response:
                # Build conversation metadata with context
                conv_metadata = {
                    "initiated_by": "agent",
                    "initiating_agent_id": agent_id,
                    "initiating_agent_name": agent_name,
                    "initiation_reason": context_summary or subject or "Agent-initiated contact",
                }
                if context_data:
                    conv_metadata["context"] = context_data

                # Create conversation for human to respond to
                conversation = Conversation(
                    slug=generate_conversation_slug(),
                    created_by_user_id=user.id,
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    title=subject or f"Message from {agent_name}",
                    status="active",
                    langgraph_thread_id=str(uuid.uuid4()),
                    visibility="private",
                    conversation_type="user-agent",  # Agent-initiated but standard conversation pattern
                    conversation_metadata=conv_metadata,
                )
                db.add(conversation)
                db.flush()
                conversation_id = conversation.id

                # Add context summary as a system message if provided
                if context_summary:
                    context_message = Message(
                        conversation_id=conversation.id,
                        sender="system",
                        role="system",
                        content=f"**Context:** {context_summary}",
                        message_metadata={"type": "context_header"},
                    )
                    db.add(context_message)

                # Add the agent's initial message
                initial_message = Message(
                    conversation_id=conversation.id,
                    sender="agent",
                    role="assistant",
                    content=message,
                    message_metadata={"from_agent_id": agent_id, "from_agent_name": agent_name},
                )
                db.add(initial_message)
                # message_count is maintained by the after_insert listener when
                # these messages flush — no hand-assignment needed.
                db.flush()

                # Build action URL for the notification
                # Frontend route pattern: /ecosystems/{eco_id}/chat/{agent_slug}?conversation={conv_id}
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                eco_slug = ecosystem.slug if ecosystem else str(ecosystem_id)
                agent_slug = agent.slug if agent else str(agent_id)
                action_url = f"/ecosystems/{eco_slug}/chat/{agent_slug}?conversation={conversation_id}"

                logger.info(
                    f"Created conversation {conversation_id} for agent-initiated contact: "
                    f"agent={agent_name} -> user={user.email}"
                )

            # Create notification with action URL if conversation was created
            notification_service = NotificationService(db, ecosystem_id)
            notification = await notification_service.create_notification(
                user_id=user.id,
                agent_id=agent_id,
                notification_type="agent_contact",
                title=subject or f"Message from {agent_name}",
                message=message,
                priority=priority or "normal",
                action_url=action_url,
                action_buttons=[
                    {"label": "Reply", "action": "open", "url": action_url}
                ] if action_url else None,
                data={
                    "from_agent_id": agent_id,
                    "from_agent_name": agent_name,
                    "requires_response": requires_response,
                    "conversation_id": conversation_id,
                },
            )

            db.commit()

            result = {
                "status": "success",
                "notification_id": notification.id,
                "user_id": user.id,
                "user_email": user.email,
                "message": "User has been notified",
                "sent_at": datetime.now(timezone.utc).isoformat(),
            }

            if conversation_id:
                result["conversation_id"] = conversation_id
                result["action_url"] = action_url
                result["message"] = (
                    f"User has been notified and conversation thread created. "
                    f"Human can respond at conversation {conversation_id}."
                )

            return result

        except Exception as e:
            db.rollback()
            logger.exception(f"Error contacting human: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="find_user",
        description="Find users by role, email, name, or ID",
    )
    async def _find_user(
        self,
        search_type: str,
        search_value: str,
        return_all: Optional[bool] = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Find users by role, email, name, or ID - scoped to ecosystem members (system agents have cross-ecosystem access)."""
        from modules.models import User, UserEcosystemMembership

        if not search_type:
            return {"status": "error", "error": "search_type is required"}
        if not search_value:
            return {"status": "error", "error": "search_value is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required for user search"}

        db = self._get_db_session()
        try:
            # System agents can search all users; regular agents scoped to ecosystem
            is_system = self._is_platform_agent(db, agent_id)

            if is_system:
                # System agent - search all active users
                query = db.query(User).filter(User.is_active == True)
            else:
                # Regular agent - scope to ecosystem members
                member_ids = db.query(UserEcosystemMembership.user_id).filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem_id
                ).subquery()
                query = db.query(User).filter(
                    User.is_active == True,
                    User.id.in_(member_ids)
                )

            if search_type == "id":
                if search_value.isdigit():
                    query = query.filter(User.id == int(search_value))
                else:
                    return {"status": "error", "error": "Invalid user ID"}

            elif search_type == "email":
                query = query.filter(User.email.ilike(f"%{search_value}%"))

            elif search_type == "name":
                query = query.filter(
                    or_(
                        User.username.ilike(f"%{search_value}%"),
                        User.first_name.ilike(f"%{search_value}%"),
                        User.last_name.ilike(f"%{search_value}%"),
                        User.email.ilike(f"%{search_value}%"),
                    )
                )

            elif search_type == "role":
                # Role search requires ecosystem context even for system agents
                role_value = search_value.lower()
                role_subquery = db.query(UserEcosystemMembership.user_id).filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem_id,
                    func.lower(UserEcosystemMembership.role) == role_value,
                )
                query = query.filter(User.id.in_(role_subquery))

            elif search_type == "any":
                query = query.filter(
                    or_(
                        User.email.ilike(f"%{search_value}%"),
                        User.username.ilike(f"%{search_value}%"),
                        User.first_name.ilike(f"%{search_value}%"),
                        User.last_name.ilike(f"%{search_value}%"),
                    )
                )

            else:
                return {"status": "error", "error": f"Unknown search_type: {search_type}"}

            limit = 50 if return_all else 10
            users = query.limit(limit).all()

            results = []
            for user in users:
                # Construct display name from available fields
                display_name = None
                if user.first_name or user.last_name:
                    display_name = f"{user.first_name or ''} {user.last_name or ''}".strip()
                if not display_name:
                    display_name = user.username or user.email

                results.append(
                    {
                        "id": user.id,
                        "email": user.email,
                        "display_name": display_name,
                        "username": user.username,
                        "is_superuser": user.is_superuser,
                    }
                )

            return {
                "status": "success",
                "users": results,
                "count": len(results),
                "search_type": search_type,
                "search_value": search_value,
            }

        except Exception as e:
            logger.exception(f"Error finding user: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="find_users_by_org_role",
        description="Find human users who hold a specific organizational role (not ecosystem membership role)",
    )
    async def _find_users_by_org_role(
        self,
        role_slug: str,
        include_inactive: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Find users holding a specific organizational role.

        This searches OrgRoleAssignment, not UserEcosystemMembership.
        Use this to find humans assigned to org roles like "platform_administrator",
        "content_reviewer", "billing_contact", etc.

        Args:
            role_slug: The org role identifier (e.g., "platform_administrator", "support_lead")
            include_inactive: Include inactive assignments
            ecosystem_id: Ecosystem context

        Returns:
            Users holding the specified org role
        """
        from modules.models import User, OrgRole, OrgRoleInstall, OrgRoleAssignment
        from sqlalchemy import or_

        if not role_slug:
            return {"status": "error", "error": "role_slug is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            # Find the role
            role = db.query(OrgRole).filter(OrgRole.slug == role_slug).first()
            if not role:
                return {
                    "status": "error",
                    "error": f"Role not found: {role_slug}",
                    "users": [],
                }

            # Get role install for this ecosystem or platform-wide
            install = db.query(OrgRoleInstall).filter(
                OrgRoleInstall.role_id == role.id,
                or_(
                    OrgRoleInstall.ecosystem_id == ecosystem_id,
                    OrgRoleInstall.ecosystem_id == None,
                )
            ).first()

            if not install:
                return {
                    "status": "success",
                    "role_slug": role_slug,
                    "role_display_name": role.display_name,
                    "users": [],
                    "count": 0,
                    "message": "Role not installed in this ecosystem",
                }

            # Get user assignments
            query = db.query(OrgRoleAssignment).filter(
                OrgRoleAssignment.role_install_id == install.id,
                OrgRoleAssignment.user_id != None,  # Only users
            )

            if not include_inactive:
                query = query.filter(OrgRoleAssignment.is_active == True)

            assignments = query.order_by(OrgRoleAssignment.priority.desc()).all()

            users = []
            for assignment in assignments:
                user = db.query(User).filter(User.id == assignment.user_id).first()
                if user:
                    display_name = f"{user.first_name or ''} {user.last_name or ''}".strip()
                    if not display_name:
                        display_name = user.username or user.email

                    users.append({
                        "user_id": user.id,
                        "email": user.email,
                        "username": user.username,
                        "display_name": display_name,
                        "assignment_type": assignment.assignment_type,
                        "priority": assignment.priority,
                        "is_active": assignment.is_active,
                    })

            return {
                "status": "success",
                "role_slug": role_slug,
                "role_display_name": role.display_name,
                "role_category": role.category,
                "users": users,
                "count": len(users),
            }

        except Exception as e:
            logger.exception(f"Error finding users by org role: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_ecosystem_members",
        description="List all members in the current ecosystem",
    )
    async def _list_ecosystem_members(
        self,
        role_filter: Optional[str] = None,
        include_details: Optional[bool] = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List all members in the current ecosystem."""
        from modules.models import User, UserEcosystemMembership

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            query = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.ecosystem_id == ecosystem_id
            )

            if role_filter:
                query = query.filter(
                    func.lower(UserEcosystemMembership.role) == role_filter.lower()
                )

            memberships = query.limit(100).all()

            results = []
            for membership in memberships:
                user = db.query(User).filter(User.id == membership.user_id).first()
                if not user:
                    continue

                # Construct display name from available fields
                display_name = None
                if user.first_name or user.last_name:
                    display_name = f"{user.first_name or ''} {user.last_name or ''}".strip()
                if not display_name:
                    display_name = user.username or user.email

                member_info = {
                    "user_id": user.id,
                    "email": user.email,
                    "display_name": display_name,
                    "username": user.username,
                    "role": membership.role,
                }

                if include_details:
                    member_info.update(
                        {
                            "is_superuser": user.is_superuser,
                            "joined_at": membership.created_at.isoformat()
                            if membership.created_at
                            else None,
                        }
                    )

                results.append(member_info)

            return {
                "status": "success",
                "members": results,
                "count": len(results),
                "ecosystem_id": ecosystem_id,
            }

        except Exception as e:
            logger.exception(f"Error listing ecosystem members: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_user_profile",
        description="Get detailed profile information for a specific user",
    )
    async def _get_user_profile(
        self,
        target_user_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get detailed profile information for a specific user (system agents have cross-ecosystem access)."""
        from modules.models import User, UserEcosystemMembership

        if not target_user_id:
            return {"status": "error", "error": "target_user_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            # System agents can view any user; regular agents need membership
            is_system = self._is_platform_agent(db, agent_id)

            membership = (
                db.query(UserEcosystemMembership)
                .filter(
                    UserEcosystemMembership.user_id == target_user_id,
                    UserEcosystemMembership.ecosystem_id == ecosystem_id,
                )
                .first()
            )

            if not is_system and not membership:
                return {
                    "status": "error",
                    "error": "User not found or not a member of this ecosystem"
                }

            user = db.query(User).filter(User.id == target_user_id).first()
            if not user:
                return {"status": "error", "error": "User not found"}

            # Construct display name from available fields
            display_name = None
            if user.first_name or user.last_name:
                display_name = f"{user.first_name or ''} {user.last_name or ''}".strip()
            if not display_name:
                display_name = user.username or user.email

            profile = {
                "id": user.id,
                "email": user.email,
                "display_name": display_name,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "is_superuser": user.is_superuser,
                "is_active": user.is_active,
            }

            if membership:
                profile["ecosystem_role"] = membership.role
                profile["ecosystem_member_since"] = (
                    membership.created_at.isoformat() if membership.created_at else None
                )

            return {
                "status": "success",
                "user": profile,
            }

        except Exception as e:
            logger.exception(f"Error getting user profile: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="request_approval",
        description="Request approval from a user for an action. Creates both a notification and optionally an in-conversation approval artifact.",
    )
    async def _request_approval(
        self,
        target_user_id: int,
        action_description: str,
        urgency: Optional[str] = None,
        expires_in_hours: Optional[int] = None,
        context_summary: Optional[str] = None,
        conversation_id: Optional[int] = None,
        thread_id: Optional[str] = None,
        notify_org_hierarchy: Optional[bool] = False,
        org_role_slug: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Request approval from a user for an action.

        Creates a notification with approve/deny buttons. If conversation_id is provided,
        also creates an approval artifact message in the conversation for prominent display.

        If notify_org_hierarchy=True, notifications are also sent to users holding the
        specified org_role_slug (or "platform_administrator" by default).

        Args:
            target_user_id: Primary user to request approval from
            action_description: What the agent wants to do
            urgency: low, normal, high, critical (affects toast behavior)
            expires_in_hours: Auto-expire if not responded
            context_summary: Additional context for the approval request
            conversation_id: If provided, creates approval artifact in conversation
            thread_id: LangGraph thread ID for resumption
            notify_org_hierarchy: Also notify org role holders
            org_role_slug: Org role to notify (default: platform_administrator)
        """
        from modules.services.notification_service import NotificationService
        from modules.models import User, Agent, UserEcosystemMembership, Message, Conversation, Ecosystem
        from modules.models import OrgRole, OrgRoleInstall, OrgRoleAssignment
        from modules.utils.resource_reference import create_resource_reference
        import uuid
        import json

        if not target_user_id:
            return {"status": "error", "error": "target_user_id is required"}
        if not action_description:
            return {"status": "error", "error": "action_description is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        db = self._get_db_session()
        try:
            # System agents can request approval from any user; regular agents need membership
            is_system = self._is_platform_agent(db, agent_id)

            if not is_system:
                membership = db.query(UserEcosystemMembership).filter(
                    UserEcosystemMembership.user_id == target_user_id,
                    UserEcosystemMembership.ecosystem_id == ecosystem_id
                ).first()

                if not membership:
                    return {
                        "status": "error",
                        "error": "User not found or not a member of this ecosystem"
                    }

            user = db.query(User).filter(User.id == target_user_id).first()
            if not user:
                return {"status": "error", "error": "User not found"}

            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            agent_name = agent.name if agent else f"Agent #{agent_id}"
            agent_slug = agent.slug if agent else str(agent_id)

            # Get ecosystem for URL building
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            eco_slug = ecosystem.slug if ecosystem else str(ecosystem_id)

            # Calculate expiration
            expires_at = None
            if expires_in_hours:
                expires_at = datetime.now(timezone.utc) + timedelta(hours=expires_in_hours)

            # Generate unique approval ID
            approval_uuid = str(uuid.uuid4())[:8]

            # Build action URL
            action_url = None
            if conversation_id:
                action_url = f"/ecosystems/{eco_slug}/chat/{agent_slug}?conversation={conversation_id}"

            # Prepare notification data
            notification_data = {
                "from_agent_id": agent_id,
                "from_agent_name": agent_name,
                "requires_response": True,
                "approval_status": "pending",
                "expires_at": expires_at.isoformat() if expires_at else None,
                "conversation_id": conversation_id,
                "thread_id": thread_id,
                "approval_uuid": approval_uuid,
                "context_summary": context_summary,
                "urgency": urgency or "normal",
            }

            # Build action buttons with thread_id for resumption
            action_buttons = [
                {"label": "Approve", "action": "approve", "value": thread_id or "", "style": "primary"},
                {"label": "Deny", "action": "deny", "value": thread_id or "", "style": "danger"},
            ]

            # Build resource references for the notification
            resource_refs = {
                "requesting_agent": create_resource_reference(
                    "agent",
                    display_name=agent_name,
                    ecosystem_slug=eco_slug,
                    agent_slug=agent_slug,
                )
            }
            if conversation_id:
                resource_refs["conversation"] = create_resource_reference(
                    "conversation",
                    display_name=f"Conversation #{conversation_id}",
                    ecosystem_slug=eco_slug,
                    conversation_id=conversation_id,
                )

            # Create primary notification
            notification_service = NotificationService(db, ecosystem_id)
            notification = await notification_service.create_notification(
                user_id=target_user_id,
                agent_id=agent_id,
                notification_type="approval_request",
                title=f"Approval Required: {agent_name}",
                message=action_description,
                priority=urgency or "normal",
                data=notification_data,
                action_url=action_url,
                action_buttons=action_buttons,
                resource_refs=resource_refs,
            )

            notified_users = [target_user_id]

            # Optionally notify org hierarchy
            if notify_org_hierarchy:
                role_slug = org_role_slug or "platform_administrator"
                hierarchy_users = await self._get_org_hierarchy_users(
                    db, ecosystem_id, role_slug
                )

                for hierarchy_user_id in hierarchy_users:
                    if hierarchy_user_id not in notified_users:
                        await notification_service.create_notification(
                            user_id=hierarchy_user_id,
                            agent_id=agent_id,
                            notification_type="approval_request",
                            title=f"[Escalated] Approval Required: {agent_name}",
                            message=action_description,
                            priority="high" if urgency in ["normal", "low"] else urgency or "high",
                            data={**notification_data, "escalated": True},
                            action_url=action_url,
                            action_buttons=action_buttons,
                            resource_refs=resource_refs,
                        )
                        notified_users.append(hierarchy_user_id)

            # Create in-conversation approval artifact if conversation_id provided
            artifact_message_id = None
            if conversation_id:
                conversation = db.query(Conversation).filter(
                    Conversation.id == conversation_id
                ).first()

                if conversation:
                    # Create approval artifact data
                    approval_artifact = {
                        "artifact_id": f"approval-{approval_uuid}",
                        "display_type": "approval_request",
                        "title": "Approval Required",
                        "description": action_description,
                        "data": {
                            "approval_id": notification.id,
                            "thread_id": thread_id,
                            "conversation_id": conversation_id,
                            "action_description": action_description,
                            "context_summary": context_summary,
                            "requested_by_agent": agent_name,
                            "requested_by_agent_id": agent_id,
                            "urgency": urgency or "normal",
                            "expires_at": expires_at.isoformat() if expires_at else None,
                            "status": "pending",
                            "actions": [
                                {"label": "Approve", "action": "approve", "style": "primary"},
                                {"label": "Deny", "action": "deny", "style": "danger"},
                            ],
                        },
                        "source_type": "agent",
                        "source_id": agent_id,
                        "relevance_score": 1.0,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }

                    # Create message with approval artifact
                    artifact_message = Message(
                        conversation_id=conversation_id,
                        sender="system",
                        role="assistant",
                        content=f"**Approval Required**\n\n{action_description}",
                        message_metadata={
                            "type": "approval_request",
                            "surface": "approval_banner",
                            "approval_id": notification.id,
                            "thread_id": thread_id,
                            "artifacts": [approval_artifact],
                        },
                    )
                    db.add(artifact_message)
                    db.flush()
                    artifact_message_id = artifact_message.id
                    # message_count is maintained by the after_insert listener.

            db.commit()

            result = {
                "status": "success",
                "approval_id": notification.id,
                "approval_uuid": approval_uuid,
                "user_id": target_user_id,
                "user_email": user.email,
                "action_description": action_description,
                "urgency": urgency or "normal",
                "expires_at": expires_at.isoformat() if expires_at else None,
                "notified_users": notified_users,
                "message": "Approval request sent to user",
            }

            if artifact_message_id:
                result["artifact_message_id"] = artifact_message_id
                result["action_url"] = action_url

            if thread_id:
                result["thread_id"] = thread_id
                result["resumption_info"] = (
                    f"When user approves/denies, conversation will resume at thread {thread_id}"
                )

            return result

        except Exception as e:
            db.rollback()
            logger.exception(f"Error requesting approval: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Engagements — the patient, human-paced track.
    #
    # Unlike request_approval (which can auto-expire), an engagement PARKS:
    # it waits on the human at the human's pace, nudges on a business-day
    # cadence, escalates once, and is never auto-denied by the passage of
    # time. State is durable on a Campaign (settings["engagement"]); see
    # docs/architecture/HUMAN_PACED_ENGAGEMENT_KEYSTONE.md and
    # modules/services/engagement_service.py.
    # ------------------------------------------------------------------ #

    @mcp_tool(
        name="open_engagement",
        description=(
            "Open a patient, human-paced engagement: park a piece of work that waits "
            "on a human's decision, to be resumed when they answer. Address a specific "
            "person (target_user_id), a role (target_role, e.g. owner/admin), or - left "
            "unset - the humans in this conversation, else your ecosystem's configured "
            "audience; any addressed human can answer. Unlike "
            "request_approval this never auto-expires — it waits days if it must, "
            "nudging only on a business-day cadence and never auto-denying. Use it for "
            "asks where the human may reasonably take days (review/approve a draft, a "
            "sign-off, a choice between options). Pass a stable dedupe_key so you don't "
            "re-ask while one is already pending."
        ),
        read_only=False,
    )
    async def _open_engagement(
        self,
        ask_title: str,
        ask_summary: str,
        target_user_id: Optional[int] = None,
        target_role: Optional[str] = None,
        deadline_business_days: Optional[int] = None,
        conversation_id: Optional[int] = None,
        operating_mode: Optional[str] = None,
        dedupe_key: Optional[str] = None,
        timezone_name: Optional[str] = "UTC",
        nudge_interval_business_days: Optional[int] = None,
        max_nudges: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Open (or dedupe to an existing) human-decision engagement and notify the human.

        Returns immediately; the engagement parks until resolved. The in-app
        notification carries NO expiry — patience is the whole point.

        Args:
            target_user_id: A specific human to reach. Optional.
            target_role: Reach every ecosystem member holding this role (owner/admin/
                member/...) — addresses many humans at once. Optional.
            ask_title: Short title of what you're asking for.
            ask_summary: What you need and why (the humans read this).
            deadline_business_days: Soft deadline, in business days (informational;
                an overdue engagement still parks — it is never auto-denied).
            conversation_id: Binds the resume hook to this conversation's thread AND,
                when no explicit target is given, routes the reach-out to this
                conversation's own human participants (the people you're working with).
            operating_mode: The posture this effort runs under, re-applied on resume.
            dedupe_key: Stable key; if an open engagement for it already exists, this
                call dedupes to it instead of re-asking.
            timezone_name: The human's timezone (cadence is business-day aware).
            nudge_interval_business_days: Business days between reminders.
            max_nudges: Reminders before a single escalation, after which it goes quiet.
        """
        from modules.models import User, Agent, UserEcosystemMembership, Conversation
        from modules.services.engagement_service import EngagementService
        from modules.services.notification_service import NotificationService

        if not ask_title:
            return {"status": "error", "error": "ask_title is required"}
        if not ask_summary:
            return {"status": "error", "error": "ask_summary is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        db = self._get_db_session()
        try:
            from modules.services.human_interaction_config import (
                is_enabled,
                resolve_engagement_cadence,
                resolve_recipients,
            )

            if not is_enabled(db, ecosystem_id):
                return {
                    "status": "error",
                    "error": "Human-interaction reach-outs are disabled for this ecosystem.",
                }

            # Resolve the recipient(s) — possibly many. The agent may name a specific
            # person (target_user_id) or a role (target_role); otherwise we route by
            # context: the humans in THIS conversation, else the ecosystem's configured
            # audience (settings.human_interaction.routing). Humans are plural and
            # first-class — a reach-out is never funnelled to one fixed contact.
            agent_supplied_target = bool(target_user_id)
            recipients = resolve_recipients(
                db,
                ecosystem_id,
                conversation_id=conversation_id,
                target_user_id=target_user_id,
                target_role=target_role,
            )
            if not recipients:
                return {
                    "status": "error",
                    "error": (
                        "No human could be resolved for this reach-out. Pass target_user_id "
                        "or target_role, or configure settings.human_interaction.routing."
                    ),
                }

            # Access rule: a regular agent may only reach humans in its own ecosystem;
            # system agents may reach anyone. Role-/context-resolved recipients are
            # already ecosystem-scoped; an agent-supplied explicit user is checked.
            if agent_supplied_target and not self._is_platform_agent(db, agent_id):
                allowed = {
                    m.user_id
                    for m in db.query(UserEcosystemMembership).filter(
                        UserEcosystemMembership.user_id.in_(recipients),
                        UserEcosystemMembership.ecosystem_id == ecosystem_id,
                    ).all()
                }
                recipients = [u for u in recipients if u in allowed]
                if not recipients:
                    return {
                        "status": "error",
                        "error": "User not found or not a member of this ecosystem",
                    }

            # Keep only recipients that are real users; the first is the primary
            # (resume + dedupe anchor); all are notified and any may answer.
            valid_users = {
                u.id: u for u in db.query(User).filter(User.id.in_(recipients)).all()
            }
            recipients = [u for u in recipients if u in valid_users]
            if not recipients:
                return {"status": "error", "error": "No valid recipient users found"}
            primary_user_id = recipients[0]

            # Cadence: an agent-supplied value wins; otherwise the ecosystem's
            # cascading engagement cadence (platform default, tenant-overridable).
            cadence = resolve_engagement_cadence(db, ecosystem_id)
            deadline_business_days = int(deadline_business_days or cadence["deadline_business_days"])
            nudge_interval_business_days = int(
                nudge_interval_business_days or cadence["nudge_interval_business_days"]
            )
            max_nudges = int(max_nudges or cadence["max_nudges"])

            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            agent_name = agent.name if agent else f"Agent #{agent_id}"

            # Resume hook: bind to the conversation's LangGraph thread so the human's
            # answer can resume this exact effort (the resume wiring is a later slice).
            thread_id = None
            conv_slug = None
            if conversation_id:
                conv = db.query(Conversation).filter(
                    Conversation.id == conversation_id,
                    Conversation.ecosystem_id == ecosystem_id,
                ).first()
                if conv:
                    thread_id = conv.langgraph_thread_id
                    conv_slug = conv.slug

            service = EngagementService(db, ecosystem_id)
            result = await service.open_human_decision(
                agent_id=agent_id,
                ask_title=ask_title,
                ask_summary=ask_summary,
                human_user_id=primary_user_id,
                conversation_id=conversation_id,
                thread_id=thread_id,
                recipients=recipients,
                deadline_business_days=deadline_business_days,
                timezone_name=timezone_name or "UTC",
                operating_mode=operating_mode,
                dedupe_key=dedupe_key,
                nudge_interval_business_days=nudge_interval_business_days,
                max_nudges=max_nudges,
            )
            engagement_id = result.get("engagement_id")

            # Dedupe: an open engagement for this key already exists — don't re-ask.
            if result.get("dedupe_skipped"):
                return {
                    "status": "success",
                    "engagement_id": engagement_id,
                    "dedupe_skipped": True,
                    "deadline_at": result.get("deadline_at"),
                    "message": "An open engagement for this ask already exists; not re-asking.",
                }

            # Notify the human in-app. No expires_in_hours: this is the patient track.
            action_url = f"/conversations/{conv_slug}" if conv_slug else None
            # When the engagement is bound to a conversation, reuse the approval
            # "pill": approve/deny buttons POST to /conversations/{slug}/resume. The
            # decision is routed to the engagement (resolve + a fresh agent turn),
            # NOT a graph resume — an engagement has no paused interrupt. Without a
            # conversation there is no surface to post to, so it stays informational.
            action_buttons = None
            if conv_slug:
                action_buttons = [
                    {"label": "Approve", "action": "approve", "value": "", "style": "primary"},
                    {"label": "Decline", "action": "deny", "value": "", "style": "danger"},
                ]
            # Notify every recipient — any of them can answer. Patient track: no
            # expires_in_hours. Per-recipient dedupe so a re-open doesn't double-ping.
            notification_service = NotificationService(db, ecosystem_id)
            for recipient_id in recipients:
                await notification_service.create_notification(
                    user_id=recipient_id,
                    agent_id=agent_id,
                    notification_type="engagement_request",
                    title=f"{agent_name} is waiting on you: {ask_title}",
                    message=ask_summary,
                    priority="normal",
                    action_url=action_url,
                    action_buttons=action_buttons,
                    data={
                        "engagement_id": engagement_id,
                        "kind": "human_decision",
                        "ask_title": ask_title,
                        "deadline_at": result.get("deadline_at"),
                        "conversation_id": conversation_id,
                    },
                    dedupe_key=f"engagement:{engagement_id}:{recipient_id}",
                )

            db.commit()
            recipient_emails = [valid_users[u].email for u in recipients if u in valid_users]
            return {
                "status": "success",
                "engagement_id": engagement_id,
                "dedupe_skipped": False,
                "deadline_at": result.get("deadline_at"),
                "recipients": recipients,
                "recipient_emails": recipient_emails,
                "message": (
                    f"Engagement opened and {len(recipients)} human(s) were notified. It will "
                    "wait patiently (business-day cadence) until any of them resolves it — it "
                    "will not auto-expire."
                ),
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error opening engagement: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_open_engagements",
        description=(
            "List the engagements you currently have open (awaiting a human, or just "
            "resumed). This is your \"what am I waiting on?\" surface — use it to "
            "reconcile an out-of-band reply (an email or ticket) against the work that "
            "is parked, and to avoid re-asking for something already pending."
        ),
        read_only=True,
    )
    async def _list_open_engagements(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Return the calling agent's open (awaiting or resumed) engagements."""
        from modules.services.engagement_service import EngagementService

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        db = self._get_db_session()
        try:
            engagements = EngagementService(db, ecosystem_id).list_open(agent_id=agent_id)
            return {
                "status": "success",
                "count": len(engagements),
                "engagements": engagements,
            }
        except Exception as e:
            logger.exception(f"Error listing engagements: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="resolve_engagement",
        description=(
            "Close an open engagement with a decision (e.g. approved, declined, "
            "withdrawn). Use this once the human has answered, or to withdraw an ask "
            "you no longer need. Stops all further nudging."
        ),
        read_only=False,
    )
    async def _resolve_engagement(
        self,
        engagement_id: int,
        decision: str,
        reason: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Close an engagement; further nudges stop once it is no longer awaiting."""
        from modules.services.engagement_service import EngagementService

        if not engagement_id:
            return {"status": "error", "error": "engagement_id is required"}
        if not decision:
            return {"status": "error", "error": "decision is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        db = self._get_db_session()
        try:
            return await EngagementService(db, ecosystem_id).resolve(
                agent_id=agent_id,
                engagement_id=engagement_id,
                decision=decision,
                reason=reason,
            )
        except Exception as e:
            db.rollback()
            logger.exception(f"Error resolving engagement: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _get_org_hierarchy_users(
        self,
        db,
        ecosystem_id: int,
        role_slug: str,
    ) -> list:
        """Get user IDs holding a specific org role for escalation."""
        from modules.models import OrgRole, OrgRoleInstall, OrgRoleAssignment
        from sqlalchemy import or_

        try:
            role = db.query(OrgRole).filter(OrgRole.slug == role_slug).first()
            if not role:
                return []

            install = db.query(OrgRoleInstall).filter(
                OrgRoleInstall.role_id == role.id,
                or_(
                    OrgRoleInstall.ecosystem_id == ecosystem_id,
                    OrgRoleInstall.ecosystem_id == None,
                )
            ).first()

            if not install:
                return []

            assignments = db.query(OrgRoleAssignment).filter(
                OrgRoleAssignment.role_install_id == install.id,
                OrgRoleAssignment.user_id != None,
                OrgRoleAssignment.is_active == True,
            ).all()

            return [a.user_id for a in assignments if a.user_id]

        except Exception as e:
            logger.warning(f"Failed to get org hierarchy users: {e}")
            return []

    @mcp_tool(
        name="check_approval_status",
        description="Check the status of a pending approval request",
    )
    async def _check_approval_status(
        self,
        approval_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Check the status of a pending approval request."""
        from modules.models import Notification

        if not approval_id:
            return {"status": "error", "error": "approval_id is required"}

        db = self._get_db_session()
        try:
            notification = (
                db.query(Notification).filter(Notification.id == approval_id).first()
            )

            if not notification:
                return {"status": "error", "error": "Approval request not found"}

            data = notification.data or {}
            approval_status = data.get("approval_status", "unknown")
            expires_at = data.get("expires_at")

            # Check if expired
            if expires_at:
                exp_dt = datetime.fromisoformat(expires_at)
                if datetime.now(timezone.utc) > exp_dt and approval_status == "pending":
                    approval_status = "expired"

            return {
                "status": "success",
                "approval_id": approval_id,
                "approval_status": approval_status,
                "is_read": notification.is_read,
                "created_at": notification.created_at.isoformat()
                if notification.created_at
                else None,
                "expires_at": expires_at,
            }

        except Exception as e:
            logger.exception(f"Error checking approval status: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Human Interaction MCP Server."""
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
