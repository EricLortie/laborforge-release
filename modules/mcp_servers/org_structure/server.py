"""
MCP Organizational Structure Server Implementation

This server exposes organizational structure tools to AI agents for:
- Role discovery and resolution
- Intelligent inquiry routing
- Contract Net Protocol delegation
- Self-service role management
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, timezone, timedelta

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class OrgStructureServer(BaseMCPServer):
    """
    MCP Server for organizational structure operations.

    Enables agents to self-service role discovery, routing, and delegation.

    Tools:
    - list_org_roles: Discover available organizational roles
    - get_role_agent: Find who holds a specific role
    - get_org_chart: View organizational structure
    - route_inquiry: Route inquiries to appropriate agents
    - delegate_to_role: Delegate work to role holders
    - escalate_issue: Escalate to higher authority
    - get_my_roles: View own role assignments
    - get_my_delegations: View incoming/outgoing delegations
    - set_role_availability: Update own availability
    """

    SERVER_NAME = "org-structure-mcp-server"
    SERVER_VERSION = "0.1.0"
    SERVER_DESCRIPTION = "Organizational role discovery, routing, and delegation"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the org structure server."""
        super().__init__(config)
        logger.info(f"OrgStructureServer initialized: {self.SERVER_NAME} v{self.SERVER_VERSION}")

    def _get_ecosystem_id(self) -> Optional[int]:
        """Get ecosystem ID from context."""
        return self.context.get('ecosystem_id')

    def _get_agent_id(self) -> Optional[int]:
        """Get agent ID from context."""
        return self.context.get('agent_id')

    # ========================================================================
    # ROLE DISCOVERY TOOLS
    # ========================================================================

    @mcp_tool(
        title="List Organizational Roles",
        read_only=True,
        cacheable=True,
    )
    async def list_org_roles(
        self,
        scope: Optional[str] = None,
        category: Optional[str] = None,
        temporal_layer: Optional[str] = None,
        include_system: bool = True,
    ) -> Dict[str, Any]:
        """
        List available organizational roles.

        Use this to discover what roles exist in the organization and their
        responsibilities. Roles define authority boundaries and routing rules.

        Args:
            scope: Filter by scope - "platform" (cross-ecosystem), "ecosystem" (local), "team"
            category: Filter by category - "executive", "support", "creative", "technical", "social"
            temporal_layer: Filter by response layer - "strategic" (slow decisions),
                           "tactical" (coordination), "reactive" (immediate response)
            include_system: Include system-defined roles (default True)

        Returns:
            List of roles with their configurations and assigned agent counts

        Example:
            To find who handles partnerships: list_org_roles(category="executive")
            To find support roles: list_org_roles(category="support", temporal_layer="reactive")
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            roles = service.list_roles(
                scope=scope,
                category=category,
                temporal_layer=temporal_layer,
                include_system=include_system,
            )

            return {
                'total': len(roles),
                'roles': [
                    {
                        'slug': r.slug,
                        'display_name': r.display_name,
                        'description': r.description,
                        'scope': r.scope,
                        'temporal_layer': r.temporal_layer,
                        'category': r.category,
                        'handles_inquiry_types': (r.routing_config or {}).get('handles_inquiry_types', []),
                        'can_escalate_to': (r.authority_config or {}).get('can_escalate_to', []),
                        'can_delegate_to': (r.authority_config or {}).get('can_delegate_to', []),
                        'is_system': r.is_system,
                        'federated': r.federated,
                    }
                    for r in roles
                ]
            }
        except Exception as e:
            logger.error(f"Error listing org roles: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Get Role Agent",
        read_only=True,
        cacheable=True,
    )
    async def get_role_agent(
        self,
        role_slug: str,
        include_backups: bool = False,
    ) -> Dict[str, Any]:
        """
        Get the agent(s) assigned to a specific role.

        Use this when you need to find who handles a particular organizational
        function. Returns the primary agent and optionally backup agents.

        Args:
            role_slug: The role identifier (e.g., "primary_contact", "support", "escalation")
            include_backups: Also return backup agents for the role

        Returns:
            Primary agent info and optionally backup agents

        Example:
            To find the primary contact: get_role_agent("primary_contact")
            To find support with fallbacks: get_role_agent("support", include_backups=True)
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)

            # Get primary agent
            primary = service.get_role_agent(role_slug, check_availability=True)

            result = {
                'role_slug': role_slug,
                'primary_agent': None,
                'backup_agents': [],
            }

            if primary:
                result['primary_agent'] = {
                    'agent_id': primary.id,
                    'agent_slug': primary.slug,
                    'agent_name': primary.name,
                }

            if include_backups:
                agents = service.get_role_agents(role_slug, include_backups=True)
                for agent_ctx in agents[1:]:  # Skip primary
                    result['backup_agents'].append(agent_ctx.to_dict())

            return result
        except Exception as e:
            logger.error(f"Error getting role agent: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Find All Role Holders",
        read_only=True,
        cacheable=True,
    )
    async def find_all_role_holders(
        self,
        role_slug: str,
        include_inactive: bool = False,
        entity_type: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Find ALL agents and users holding a specific organizational role.

        Unlike get_role_agent which returns only the primary, this returns
        everyone assigned to the role - agents AND humans.

        Args:
            role_slug: The role identifier (e.g., "support", "platform_administrator")
            include_inactive: Include inactive/unavailable assignments (default False)
            entity_type: Filter by "agent" or "user" (default returns both)
            ecosystem_id: Ecosystem context

        Returns:
            All holders of the role with assignment details

        Example:
            Find all support staff: find_all_role_holders("support")
            Find human administrators: find_all_role_holders("platform_administrator", entity_type="user")
        """
        from modules.database import SessionLocal
        from modules.models import OrgRole, OrgRoleInstall, OrgRoleAssignment, Agent, User

        ecosystem_id = ecosystem_id or self._get_ecosystem_id()

        db = SessionLocal()
        try:
            # Find the role
            role = db.query(OrgRole).filter(OrgRole.slug == role_slug).first()
            if not role:
                return {'error': f'Role not found: {role_slug}', 'holders': []}

            # Get role install for this ecosystem
            install = db.query(OrgRoleInstall).filter(
                OrgRoleInstall.role_id == role.id,
                OrgRoleInstall.ecosystem_id == ecosystem_id,
            ).first()

            if not install:
                # Check platform-scoped roles
                install = db.query(OrgRoleInstall).filter(
                    OrgRoleInstall.role_id == role.id,
                    OrgRoleInstall.ecosystem_id == None,  # Platform-wide
                ).first()

            if not install:
                return {
                    'role_slug': role_slug,
                    'role_display_name': role.display_name,
                    'holders': [],
                    'count': 0,
                    'message': 'Role not installed in this ecosystem',
                }

            # Get all assignments
            query = db.query(OrgRoleAssignment).filter(
                OrgRoleAssignment.role_install_id == install.id,
            )

            if not include_inactive:
                query = query.filter(OrgRoleAssignment.is_active == True)

            if entity_type == "agent":
                query = query.filter(OrgRoleAssignment.agent_id != None)
            elif entity_type == "user":
                query = query.filter(OrgRoleAssignment.user_id != None)

            assignments = query.order_by(OrgRoleAssignment.priority.desc()).all()

            holders = []
            for assignment in assignments:
                holder = {
                    'assignment_id': assignment.id,
                    'assignment_type': assignment.assignment_type,
                    'priority': assignment.priority,
                    'is_active': assignment.is_active,
                }

                if assignment.agent_id:
                    agent = db.query(Agent).filter(Agent.id == assignment.agent_id).first()
                    holder['entity_type'] = 'agent'
                    holder['entity_id'] = assignment.agent_id
                    holder['entity_slug'] = agent.slug if agent else None
                    holder['entity_name'] = agent.name if agent else f"Agent #{assignment.agent_id}"
                    holder['capabilities'] = agent.capabilities if agent else []
                else:
                    user = db.query(User).filter(User.id == assignment.user_id).first()
                    holder['entity_type'] = 'user'
                    holder['entity_id'] = assignment.user_id
                    holder['entity_slug'] = user.username if user else None
                    holder['entity_name'] = f"{user.first_name or ''} {user.last_name or ''}".strip() or user.email if user else f"User #{assignment.user_id}"
                    holder['email'] = user.email if user else None

                holders.append(holder)

            return {
                'role_slug': role_slug,
                'role_display_name': role.display_name,
                'role_category': role.category,
                'role_scope': role.scope,
                'holders': holders,
                'count': len(holders),
                'agents_count': sum(1 for h in holders if h['entity_type'] == 'agent'),
                'users_count': sum(1 for h in holders if h['entity_type'] == 'user'),
            }
        except Exception as e:
            logger.error(f"Error finding role holders: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Search Role Holders",
        read_only=True,
    )
    async def search_role_holders(
        self,
        query: str,
        category: Optional[str] = None,
        scope: Optional[str] = None,
        entity_type: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for role holders by keywords across all roles.

        Use this when you're not sure which role handles something. Searches
        role names, descriptions, and holder names/capabilities.

        Args:
            query: Search keywords (e.g., "support", "security", "content")
            category: Filter by role category ("executive", "support", "creative", "technical", "social")
            scope: Filter by scope ("platform", "ecosystem", "team")
            entity_type: Filter results by "agent" or "user"
            limit: Maximum results
            ecosystem_id: Ecosystem context

        Returns:
            Matching role holders grouped by role

        Example:
            Who handles security: search_role_holders("security")
            Find content creators: search_role_holders("content", category="creative")
        """
        from modules.database import SessionLocal
        from modules.models import OrgRole, OrgRoleInstall, OrgRoleAssignment, Agent, User
        from sqlalchemy import or_, func

        ecosystem_id = ecosystem_id or self._get_ecosystem_id()

        db = SessionLocal()
        try:
            query_lower = query.lower()
            search_terms = [t.strip() for t in query_lower.split() if t.strip()]

            # Find matching roles by name/description
            role_query = db.query(OrgRole).filter(
                or_(
                    func.lower(OrgRole.slug).contains(query_lower),
                    func.lower(OrgRole.display_name).contains(query_lower),
                    func.lower(OrgRole.description).contains(query_lower),
                )
            )

            if category:
                role_query = role_query.filter(OrgRole.category == category)
            if scope:
                role_query = role_query.filter(OrgRole.scope == scope)

            matching_roles = role_query.limit(10).all()

            results = []
            for role in matching_roles:
                # Get install for this ecosystem
                install = db.query(OrgRoleInstall).filter(
                    OrgRoleInstall.role_id == role.id,
                    or_(
                        OrgRoleInstall.ecosystem_id == ecosystem_id,
                        OrgRoleInstall.ecosystem_id == None,  # Platform-wide
                    )
                ).first()

                if not install:
                    continue

                # Get assignments
                assign_query = db.query(OrgRoleAssignment).filter(
                    OrgRoleAssignment.role_install_id == install.id,
                    OrgRoleAssignment.is_active == True,
                )

                if entity_type == "agent":
                    assign_query = assign_query.filter(OrgRoleAssignment.agent_id != None)
                elif entity_type == "user":
                    assign_query = assign_query.filter(OrgRoleAssignment.user_id != None)

                assignments = assign_query.order_by(OrgRoleAssignment.priority.desc()).all()

                holders = []
                for assignment in assignments:
                    if assignment.agent_id:
                        agent = db.query(Agent).filter(Agent.id == assignment.agent_id).first()
                        holders.append({
                            'entity_type': 'agent',
                            'entity_id': assignment.agent_id,
                            'entity_name': agent.name if agent else f"Agent #{assignment.agent_id}",
                            'entity_slug': agent.slug if agent else None,
                            'assignment_type': assignment.assignment_type,
                        })
                    else:
                        user = db.query(User).filter(User.id == assignment.user_id).first()
                        display_name = f"{user.first_name or ''} {user.last_name or ''}".strip() if user else None
                        holders.append({
                            'entity_type': 'user',
                            'entity_id': assignment.user_id,
                            'entity_name': display_name or (user.email if user else f"User #{assignment.user_id}"),
                            'entity_slug': user.username if user else None,
                            'assignment_type': assignment.assignment_type,
                        })

                if holders:
                    results.append({
                        'role_slug': role.slug,
                        'role_display_name': role.display_name,
                        'role_category': role.category,
                        'role_scope': role.scope,
                        'handles_inquiry_types': (role.routing_config or {}).get('handles_inquiry_types', []),
                        'holders': holders,
                    })

            return {
                'query': query,
                'results': results[:limit],
                'count': len(results),
            }
        except Exception as e:
            logger.error(f"Error searching role holders: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Who Handles",
        read_only=True,
    )
    async def who_handles(
        self,
        topic: str,
        prefer_humans: bool = False,
        include_reasoning: bool = True,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Unified lookup: find who (human OR agent) handles a topic/inquiry type.

        This is the go-to tool when you need to know "who handles X" without
        knowing if it's a human or agent responsibility. Combines:
        - Org role routing
        - Job-based capability matching
        - Agent tag/capability search
        - User ecosystem role matching

        Args:
            topic: What you're looking for (e.g., "partnerships", "content review", "billing")
            prefer_humans: Prioritize human results over agents (default False)
            include_reasoning: Include explanation of why each result matches
            ecosystem_id: Ecosystem context

        Returns:
            Ranked list of handlers (humans and agents) with contact info

        Example:
            who_handles("partnership inquiries")
            who_handles("content approval", prefer_humans=True)
            who_handles("security audit")
        """
        from modules.database import SessionLocal
        from modules.models import (
            OrgRole, OrgRoleInstall, OrgRoleAssignment,
            Agent, User, UserEcosystemMembership,
            AgentJobAssignment, JobInstall, JobRelease, JobTemplate
        )
        from sqlalchemy import or_, func

        ecosystem_id = ecosystem_id or self._get_ecosystem_id()

        db = SessionLocal()
        try:
            topic_lower = topic.lower()
            terms = [t.strip() for t in topic_lower.split() if t.strip()]

            handlers = []
            seen_agents = set()
            seen_users = set()

            # 1. Search org roles by inquiry type routing
            roles_with_routing = db.query(OrgRole).all()
            for role in roles_with_routing:
                handles_types = (role.routing_config or {}).get('handles_inquiry_types', [])
                matched_types = [t for t in handles_types if any(term in t.lower() for term in terms)]

                if matched_types or any(term in role.slug.lower() or term in (role.display_name or '').lower() for term in terms):
                    # Get assignments for this role
                    install = db.query(OrgRoleInstall).filter(
                        OrgRoleInstall.role_id == role.id,
                        or_(
                            OrgRoleInstall.ecosystem_id == ecosystem_id,
                            OrgRoleInstall.ecosystem_id == None,
                        )
                    ).first()

                    if install:
                        assignments = db.query(OrgRoleAssignment).filter(
                            OrgRoleAssignment.role_install_id == install.id,
                            OrgRoleAssignment.is_active == True,
                        ).order_by(OrgRoleAssignment.priority.desc()).all()

                        for assignment in assignments:
                            if assignment.agent_id and assignment.agent_id not in seen_agents:
                                agent = db.query(Agent).filter(Agent.id == assignment.agent_id).first()
                                if agent and agent.enabled:
                                    seen_agents.add(agent.id)
                                    handlers.append({
                                        'entity_type': 'agent',
                                        'entity_id': agent.id,
                                        'entity_slug': agent.slug,
                                        'entity_name': agent.name,
                                        'match_source': 'org_role',
                                        'role_slug': role.slug,
                                        'role_name': role.display_name,
                                        'score': 10 + assignment.priority,
                                        'reasoning': f"Holds '{role.display_name}' role which handles {matched_types or [topic]}" if include_reasoning else None,
                                    })
                            elif assignment.user_id and assignment.user_id not in seen_users:
                                user = db.query(User).filter(User.id == assignment.user_id).first()
                                if user and user.is_active:
                                    seen_users.add(user.id)
                                    display_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or user.username or user.email
                                    handlers.append({
                                        'entity_type': 'user',
                                        'entity_id': user.id,
                                        'entity_slug': user.username,
                                        'entity_name': display_name,
                                        'email': user.email,
                                        'match_source': 'org_role',
                                        'role_slug': role.slug,
                                        'role_name': role.display_name,
                                        'score': 10 + assignment.priority,
                                        'reasoning': f"Holds '{role.display_name}' role which handles {matched_types or [topic]}" if include_reasoning else None,
                                    })

            # 2. Search agents by job capabilities
            job_matches = (
                db.query(AgentJobAssignment, Agent, JobTemplate)
                .join(Agent, AgentJobAssignment.agent_id == Agent.id)
                .join(JobInstall, AgentJobAssignment.job_install_id == JobInstall.id)
                .join(JobRelease, JobInstall.release_id == JobRelease.id)
                .join(JobTemplate, JobRelease.template_id == JobTemplate.id)
                .filter(
                    JobInstall.ecosystem_id == ecosystem_id,
                    Agent.enabled == True,
                    or_(
                        func.lower(JobTemplate.slug).contains(topic_lower),
                        func.lower(JobTemplate.display_name).contains(topic_lower),
                        func.lower(JobTemplate.description).contains(topic_lower),
                    )
                )
                .all()
            )

            for assignment, agent, template in job_matches:
                if agent.id not in seen_agents:
                    seen_agents.add(agent.id)
                    handlers.append({
                        'entity_type': 'agent',
                        'entity_id': agent.id,
                        'entity_slug': agent.slug,
                        'entity_name': agent.name,
                        'match_source': 'job',
                        'job_slug': template.slug,
                        'job_name': template.display_name,
                        'score': 7,
                        'reasoning': f"Has job '{template.display_name}' which relates to {topic}" if include_reasoning else None,
                    })

            # 3. Search agents by tags/capabilities
            agents_by_caps = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,
            ).all()

            for agent in agents_by_caps:
                if agent.id in seen_agents:
                    continue

                caps_text = " ".join(agent.capabilities or []).lower()
                tags_text = " ".join(agent.tags or []).lower()
                persona_text = (agent.persona or "").lower()

                cap_match = any(term in caps_text for term in terms)
                tag_match = any(term in tags_text for term in terms)
                persona_match = any(term in persona_text for term in terms)

                if cap_match or tag_match or persona_match:
                    seen_agents.add(agent.id)
                    match_reasons = []
                    if cap_match:
                        match_reasons.append("capabilities")
                    if tag_match:
                        match_reasons.append("tags")
                    if persona_match:
                        match_reasons.append("persona")

                    handlers.append({
                        'entity_type': 'agent',
                        'entity_id': agent.id,
                        'entity_slug': agent.slug,
                        'entity_name': agent.name,
                        'match_source': 'profile',
                        'score': 5 if cap_match else 3,
                        'reasoning': f"Agent profile matches via {', '.join(match_reasons)}" if include_reasoning else None,
                    })

            # 4. Search users by ecosystem role (admin roles often handle certain topics)
            if any(term in ['admin', 'administrator', 'owner', 'billing', 'account'] for term in terms):
                admin_memberships = db.query(UserEcosystemMembership).filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem_id,
                    func.lower(UserEcosystemMembership.role).in_(['admin', 'owner']),
                ).all()

                for membership in admin_memberships:
                    if membership.user_id not in seen_users:
                        user = db.query(User).filter(User.id == membership.user_id).first()
                        if user and user.is_active:
                            seen_users.add(user.id)
                            display_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or user.username or user.email
                            handlers.append({
                                'entity_type': 'user',
                                'entity_id': user.id,
                                'entity_slug': user.username,
                                'entity_name': display_name,
                                'email': user.email,
                                'match_source': 'ecosystem_role',
                                'ecosystem_role': membership.role,
                                'score': 4,
                                'reasoning': f"Ecosystem {membership.role} - handles administrative topics" if include_reasoning else None,
                            })

            # Sort by score, optionally preferring humans
            if prefer_humans:
                handlers.sort(key=lambda h: (-1 if h['entity_type'] == 'user' else 0, -h['score']))
            else:
                handlers.sort(key=lambda h: -h['score'])

            return {
                'topic': topic,
                'handlers': handlers[:20],
                'count': len(handlers),
                'agents_found': sum(1 for h in handlers if h['entity_type'] == 'agent'),
                'users_found': sum(1 for h in handlers if h['entity_type'] == 'user'),
            }
        except Exception as e:
            logger.error(f"Error in who_handles: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Get Organization Chart",
        read_only=True,
        cacheable=True,
    )
    async def get_org_chart(
        self,
        include_platform_roles: bool = True,
    ) -> Dict[str, Any]:
        """
        Get the organizational structure chart.

        Returns a visual representation of the org structure showing roles
        and their assigned agents. Useful for understanding the hierarchy.

        Args:
            include_platform_roles: Include platform-wide roles (default True)

        Returns:
            Org chart with roles organized by temporal layer (strategic → tactical → reactive)
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            chart = service.get_org_chart(include_platform_roles=include_platform_roles)

            return {
                'ecosystem_id': chart.ecosystem_id,
                'ecosystem_name': chart.ecosystem_name,
                'total_roles': chart.total_roles,
                'total_assignments': chart.total_assignments,
                'roles_by_layer': {
                    'strategic': [
                        {'slug': r.role_slug, 'name': r.role_display_name, 'agents': r.agents}
                        for r in chart.roles if r.temporal_layer == 'strategic'
                    ],
                    'tactical': [
                        {'slug': r.role_slug, 'name': r.role_display_name, 'agents': r.agents}
                        for r in chart.roles if r.temporal_layer == 'tactical'
                    ],
                    'reactive': [
                        {'slug': r.role_slug, 'name': r.role_display_name, 'agents': r.agents}
                        for r in chart.roles if r.temporal_layer == 'reactive'
                    ],
                }
            }
        except Exception as e:
            logger.error(f"Error getting org chart: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # ROUTING TOOLS
    # ========================================================================

    @mcp_tool(
        title="Route Inquiry",
        estimated_duration=DurationEstimate.FAST,
    )
    async def route_inquiry(
        self,
        inquiry_type: str,
        description: Optional[str] = None,
        urgency: str = "normal",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Route an inquiry to the appropriate agent.

        Use this when you receive an inquiry and need to determine who should
        handle it. The routing engine evaluates rules to find the best match.

        Args:
            inquiry_type: Type of inquiry (e.g., "partnership", "support", "technical", "media")
            description: Brief description of the inquiry
            urgency: Urgency level - "low", "normal", "high", "critical"
            metadata: Additional context for routing decisions

        Returns:
            Target agent and role with routing reasoning

        Example:
            For a partnership inquiry: route_inquiry("partnership", "VC wants to discuss investment")
            For urgent support: route_inquiry("support", "Customer locked out", urgency="high")
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            result = service.route_inquiry(
                inquiry_type=inquiry_type,
                description=description,
                text=description or "",
                urgency=urgency,
                metadata=metadata or {},
            )

            return {
                'success': result.success,
                'target_agent': {
                    'id': result.target_agent_id,
                    'slug': result.target_agent_slug,
                    'name': result.target_agent_name,
                } if result.success else None,
                'target_role': result.target_role_slug,
                'matched_rule': result.matched_rule_slug,
                'routing_path': result.routing_path,
                'fallback_agents': result.fallback_agents,
                'message': result.message,
            }
        except Exception as e:
            logger.error(f"Error routing inquiry: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Get Routing Rules",
        read_only=True,
        cacheable=True,
    )
    async def get_routing_rules(self) -> Dict[str, Any]:
        """
        Get active routing rules for the current ecosystem.

        Shows how different inquiry types get routed to roles.
        Useful for understanding the routing logic.

        Returns:
            List of routing rules with their match criteria and targets
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            rules = service.list_routing_rules(include_platform=True)

            return {
                'total': len(rules),
                'rules': [
                    {
                        'slug': r.slug,
                        'display_name': r.display_name,
                        'match_config': r.match_config,
                        'target_role': r.target_role_slug,
                        'fallback_role': r.fallback_role_slug,
                        'priority': r.priority,
                        'is_platform': r.ecosystem_id is None,
                    }
                    for r in rules
                ]
            }
        except Exception as e:
            logger.error(f"Error getting routing rules: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # DELEGATION TOOLS (CONTRACT NET PROTOCOL)
    # ========================================================================

    @mcp_tool(
        title="Delegate to Role",
        estimated_duration=DurationEstimate.FAST,
    )
    async def delegate_to_role(
        self,
        target_role: str,
        task_description: str,
        context: Optional[Dict[str, Any]] = None,
        urgency: str = "normal",
        expires_in_hours: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Delegate work to an agent with a specific role.

        Uses Contract Net Protocol:
        1. Announces task to agents with target role
        2. Selects best available agent
        3. Creates tracked delegation

        Use this when you need specialized help or want to hand off work
        to someone with specific expertise.

        Args:
            target_role: Target role to delegate to (e.g., "support", "specialist", "creative")
            task_description: Clear description of what needs to be done
            context: Additional context for the delegate
            urgency: Urgency level - "low", "normal", "high", "critical"
            expires_in_hours: Hours until delegation expires (optional)

        Returns:
            Delegation details including assigned agent

        Example:
            Delegate customer inquiry: delegate_to_role("support", "Customer needs help with billing")
            Delegate design task: delegate_to_role("creative", "Create social media graphics", expires_in_hours=24)
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()
        agent_id = self._get_agent_id()

        if not agent_id:
            return {'error': 'Agent ID not available in context'}

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            delegation = await service.delegate_to_role(
                from_agent_id=agent_id,
                target_role_slug=target_role,
                task_description=task_description,
                task_context=context or {},
                urgency=urgency,
                expires_in_hours=expires_in_hours,
            )

            return {
                'delegation_id': delegation.id,
                'status': delegation.status,
                'delegated_to': {
                    'agent_id': delegation.to_agent_id,
                    'agent_name': delegation.to_agent.name if delegation.to_agent else None,
                },
                'target_role': delegation.target_role_slug,
                'task_description': delegation.task_description,
                'urgency': delegation.urgency,
                'expires_at': delegation.expires_at.isoformat() if delegation.expires_at else None,
                'created_at': delegation.created_at.isoformat() if delegation.created_at else None,
            }
        except Exception as e:
            logger.error(f"Error delegating to role: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Escalate Issue",
        estimated_duration=DurationEstimate.FAST,
    )
    async def escalate_issue(
        self,
        reason: str,
        context: Optional[Dict[str, Any]] = None,
        severity: str = "normal",
        target_level: str = "next",
    ) -> Dict[str, Any]:
        """
        Escalate an issue to the appropriate higher authority.

        Use this when you encounter a situation beyond your authority or expertise.
        The escalation follows the chain defined in your role configuration.

        Args:
            reason: Clear explanation of why escalation is needed
            context: Relevant context and details about the issue
            severity: Severity level - "low", "normal", "high", "critical"
            target_level: Target level - "next" (one level up), "admin", or "human"

        Returns:
            Escalation result with the agent/role it was escalated to

        Example:
            escalate_issue("Customer requesting refund above my limit", {"amount": 500}, severity="normal")
            escalate_issue("Security concern detected", {"type": "suspicious_activity"}, severity="high", target_level="admin")
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()
        agent_id = self._get_agent_id()

        if not agent_id:
            return {'error': 'Agent ID not available in context'}

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            result = await service.escalate(
                from_agent_id=agent_id,
                reason=reason,
                # context is optional — the advertised tool schema omits the
                # Dict[str, Any] param, so callers cannot supply it and the
                # previous required-positional signature made the tool fail
                # outright ("missing required positional argument: 'context'").
                context=context or {},
                severity=severity,
                target_level=target_level,
            )

            return {
                'success': result.success,
                'escalated_to_agent_id': result.escalated_to_agent_id,
                'escalated_to_agent_slug': result.escalated_to_agent_slug,
                'escalated_to_role': result.escalated_to_role_slug,
                'delegation_id': result.delegation_id,
                'message': result.message,
            }
        except Exception as e:
            logger.error(f"Error escalating issue: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # SELF-SERVICE ROLE MANAGEMENT
    # ========================================================================

    @mcp_tool(
        title="Get My Roles",
        read_only=True,
        cacheable=True,
    )
    async def get_my_roles(self) -> Dict[str, Any]:
        """
        Get roles assigned to the current agent.

        Use this to understand your own responsibilities and authorities.
        Shows all roles you're assigned to with their configurations.

        Returns:
            List of assigned roles with authority and routing details
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()
        agent_id = self._get_agent_id()

        if not agent_id:
            return {'error': 'Agent ID not available in context'}

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            roles = service.get_agent_roles(agent_id)

            return {
                'agent_id': agent_id,
                'total_roles': len(roles),
                'roles': roles,
            }
        except Exception as e:
            logger.error(f"Error getting agent roles: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Get My Delegations",
        read_only=True,
        cacheable=True,
    )
    async def get_my_delegations(
        self,
        status: str = "active",
        direction: str = "both",
    ) -> Dict[str, Any]:
        """
        Get delegations I've made or received.

        Use this to track your outgoing and incoming delegated tasks.
        Helps you stay on top of work you've delegated or been assigned.

        Args:
            status: Filter by status - "active", "completed", "all"
            direction: Filter direction - "from" (I delegated), "to" (delegated to me), "both"

        Returns:
            List of delegations with their status and details
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()
        agent_id = self._get_agent_id()

        if not agent_id:
            return {'error': 'Agent ID not available in context'}

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)

            status_filter = None
            if status == "active":
                status_filter = None  # Will filter manually
            elif status != "all":
                status_filter = status

            delegations = service.list_delegations(
                agent_id=agent_id,
                direction=direction,
                status=status_filter,
            )

            # Filter active if needed
            if status == "active":
                active_statuses = {"pending", "accepted", "in_progress"}
                delegations = [d for d in delegations if d.status in active_statuses]

            return {
                'agent_id': agent_id,
                'total': len(delegations),
                'delegations': [
                    {
                        'id': d.id,
                        'direction': 'from' if d.from_agent_id == agent_id else 'to',
                        'from_agent': d.from_agent.name if d.from_agent else None,
                        'to_agent': d.to_agent.name if d.to_agent else None,
                        'target_role': d.target_role_slug,
                        'task_description': d.task_description,
                        'status': d.status,
                        'urgency': d.urgency,
                        'is_expired': d.is_expired(),
                        'created_at': d.created_at.isoformat() if d.created_at else None,
                    }
                    for d in delegations
                ]
            }
        except Exception as e:
            logger.error(f"Error getting delegations: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Set Role Availability",
        estimated_duration=DurationEstimate.FAST,
    )
    async def set_role_availability(
        self,
        role_slug: str,
        available: bool,
        reason: Optional[str] = None,
        until: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Set availability for a role you hold.

        Use this to mark yourself as unavailable for a role temporarily
        (e.g., going offline, taking a break, handling something else).

        Args:
            role_slug: The role to update availability for
            available: Whether you're available (True) or unavailable (False)
            reason: Optional reason for unavailability
            until: Optional ISO timestamp when you'll be available again

        Returns:
            Confirmation of availability update

        Example:
            Going on break: set_role_availability("support", False, reason="Lunch break", until="2024-01-01T13:00:00Z")
            Coming back: set_role_availability("support", True)
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()
        agent_id = self._get_agent_id()

        if not agent_id:
            return {'error': 'Agent ID not available in context'}

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)

            # Parse until timestamp if provided
            until_dt = None
            if until:
                until_dt = datetime.fromisoformat(until.replace('Z', '+00:00'))

            success = service.set_role_availability(
                agent_id=agent_id,
                role_slug=role_slug,
                available=available,
                reason=reason,
                until=until_dt,
            )

            return {
                'success': success,
                'role_slug': role_slug,
                'available': available,
                'reason': reason,
                'until': until,
            }
        except Exception as e:
            logger.error(f"Error setting availability: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Complete Delegation",
        estimated_duration=DurationEstimate.FAST,
    )
    async def complete_delegation(
        self,
        delegation_id: int,
        result_summary: str,
        result_data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Mark a delegation as completed.

        Use this when you've finished work that was delegated to you.
        Include a summary of what was done.

        Args:
            delegation_id: ID of the delegation to complete
            result_summary: Summary of what was accomplished
            result_data: Optional structured result data

        Returns:
            Updated delegation status
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            delegation = service.update_delegation_status(
                delegation_id=delegation_id,
                status="completed",
                result_summary=result_summary,
                result_data=result_data,
            )

            if not delegation:
                return {'error': f'Delegation not found: {delegation_id}'}

            return {
                'delegation_id': delegation.id,
                'status': delegation.status,
                'result_summary': delegation.result_summary,
                'completed_at': delegation.completed_at.isoformat() if delegation.completed_at else None,
            }
        except Exception as e:
            logger.error(f"Error completing delegation: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Get Role Coverage",
        read_only=True,
        cacheable=True,
    )
    async def get_role_coverage(self) -> Dict[str, Any]:
        """
        Check which roles are filled, understaffed, or vacant.

        Use this to understand gaps in organizational coverage.
        Helpful for identifying where additional support may be needed.

        Returns:
            Coverage report showing status of all system roles
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            report = service.get_role_coverage()

            return {
                'ecosystem_id': report.ecosystem_id,
                'summary': {
                    'filled': report.filled_count,
                    'covered': report.covered_count,
                    'understaffed': report.understaffed_count,
                    'vacant': report.vacant_count,
                },
                'roles': [
                    {
                        'slug': r.role_slug,
                        'name': r.role_display_name,
                        'scope': r.scope,
                        'status': r.status,
                        'agent_count': r.agent_count,
                        'primary_agent': r.primary_agent_slug,
                    }
                    for r in report.roles
                ]
            }
        except Exception as e:
            logger.error(f"Error getting role coverage: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # TEAM TOOLS
    # ========================================================================

    @mcp_tool(
        name="create_team",
        title="Create Team",
        description=(
            "Create a team or department in your ecosystem so agents can "
            "self-organize into working groups. Tenant agents create teams "
            "in their own ecosystem only. Under AEP oversight this is a "
            "scope-creating capability (org.create_team, agent_review): a "
            "reviewer agent approves team creation in enforced mode."
        ),
    )
    async def create_team(
        self,
        slug: str,
        display_name: str,
        team_type: str = "team",
        description: Optional[str] = None,
        parent_team_slug: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a team/department via OrgStructureService.

        Args:
            slug: Unique identifier within the ecosystem.
            display_name: Human-readable team name.
            team_type: "team" or "department".
            parent_team_slug: Optional parent for hierarchy.
            ecosystem_id: Target ecosystem (auto-populated; tenant agents
                are pinned to their own ecosystem regardless).
            agent_id: Calling agent (auto-populated).
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        if not slug or not str(slug).strip():
            return {"status": "error", "error": "slug is required"}
        if not display_name or not str(display_name).strip():
            return {"status": "error", "error": "display_name is required"}
        if team_type not in ("team", "department"):
            return {"status": "error", "error": "team_type must be 'team' or 'department'"}

        db = SessionLocal()
        try:
            # Tenant scope: non-system callers create teams in their own
            # ecosystem only, regardless of the supplied ecosystem_id.
            from modules.mcp_servers.admin.tools.entity_jobs_tools import (
                _build_caller_context,
            )

            caller = _build_caller_context(db, agent_id)
            target_ecosystem = ecosystem_id
            if caller is not None and not caller.can_cross_tenants:
                target_ecosystem = caller.ecosystem_id
            if not target_ecosystem:
                return {"status": "error", "error": "ecosystem_id is required"}

            service = OrgStructureService(db, target_ecosystem)
            if service.get_team(str(slug).strip()):
                return {
                    "status": "error",
                    "error": f"Team slug '{slug}' already exists in this ecosystem",
                }
            team = service.create_team(
                slug=str(slug).strip(),
                display_name=str(display_name).strip(),
                team_type=team_type,
                description=description,
                parent_team_slug=parent_team_slug,
            )
            return {
                "status": "success",
                "team_id": team.id,
                "slug": team.slug,
                "display_name": team.display_name,
                "team_type": team.team_type,
                "ecosystem_id": team.ecosystem_id,
                "parent_team_id": team.parent_team_id,
                "next_steps": (
                    "Add members via the org-structure role/assignment "
                    "surfaces; the team is immediately discoverable via "
                    "list_teams."
                ),
            }
        finally:
            db.close()

    @mcp_tool(
        title="List Teams",
        read_only=True,
        cacheable=True,
    )
    async def list_teams(
        self,
        team_type: Optional[str] = None,
        include_members: bool = False,
        parent_team_slug: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        List teams and departments in the ecosystem.

        Teams are organizational groupings of agents that enable:
        - Single-agent teams: One agent representing a department
        - Multi-agent teams: Multiple agents collaborating
        - Hierarchical departments: Nested structures

        Args:
            team_type: Filter by type - "team", "department", or "all" (default)
            include_members: Include member list in response (default False)
            parent_team_slug: Filter to children of this team

        Returns:
            List of teams with their configurations and member counts

        Example:
            Find all departments: list_teams(team_type="department")
            Find engineering sub-teams: list_teams(parent_team_slug="engineering")
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            teams = service.list_teams(
                team_type=team_type,
                parent_team_slug=parent_team_slug,
            )

            result = {
                'total': len(teams),
                'teams': []
            }

            for team in teams:
                team_data = {
                    'slug': team.slug,
                    'display_name': team.display_name,
                    'description': team.description,
                    'team_type': team.team_type,
                    'member_count': team.member_count,
                    'parent_team_id': team.parent_team_id,
                    'is_active': team.is_active,
                }

                if include_members:
                    members = service.get_team_members(team.slug)
                    team_data['members'] = [
                        {
                            'member_type': m.member_type,
                            'member_slug': m.member_slug,
                            'member_name': m.member_name,
                            'role': m.membership_role,
                        }
                        for m in members
                    ]
                    lead = team.get_lead()
                    team_data['lead'] = lead.member_slug if lead else None

                result['teams'].append(team_data)

            return result
        except Exception as e:
            logger.error(f"Error listing teams: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Get Team",
        read_only=True,
        cacheable=True,
    )
    async def get_team(
        self,
        team_slug: str,
    ) -> Dict[str, Any]:
        """
        Get team details including members and child teams.

        Returns comprehensive information about a team including
        its members, hierarchy position, and configuration.

        Args:
            team_slug: The team identifier

        Returns:
            Team details with full member list and lead info

        Example:
            Get engineering team: get_team("engineering")
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            team = service.get_team(team_slug)

            if not team:
                return {'error': f'Team not found: {team_slug}'}

            members = service.get_team_members(team_slug)
            children = service.get_team_children(team_slug)
            ancestors = service.get_team_ancestors(team_slug)

            lead = team.get_lead()

            return {
                'slug': team.slug,
                'display_name': team.display_name,
                'description': team.description,
                'team_type': team.team_type,
                'ecosystem_id': team.ecosystem_id,
                'parent_team_id': team.parent_team_id,
                'is_active': team.is_active,
                'settings': team.settings or {},
                'authority_config': team.authority_config or {},
                'lead': {
                    'member_type': lead.member_type,
                    'member_slug': lead.member_slug,
                    'member_name': lead.member_name,
                } if lead else None,
                'members': [
                    {
                        'member_type': m.member_type,
                        'member_slug': m.member_slug,
                        'member_name': m.member_name,
                        'role': m.membership_role,
                    }
                    for m in members
                ],
                'children': [
                    {
                        'slug': c.slug,
                        'display_name': c.display_name,
                        'team_type': c.team_type,
                    }
                    for c in children
                ],
                'ancestors': [
                    {
                        'slug': a.slug,
                        'display_name': a.display_name,
                    }
                    for a in ancestors
                ],
            }
        except Exception as e:
            logger.error(f"Error getting team: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Get My Teams",
        read_only=True,
        cacheable=True,
    )
    async def get_my_teams(self) -> Dict[str, Any]:
        """
        Get teams the calling agent belongs to.

        Use this to understand your team affiliations and who
        you collaborate with.

        Returns:
            List of teams you're a member of with your role in each
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()
        agent_id = self._get_agent_id()

        if not agent_id:
            return {'error': 'Agent ID not available in context'}

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            teams = service.get_my_teams(agent_id=agent_id)

            # Get membership details for each team
            result_teams = []
            for team in teams:
                members = service.get_team_members(team.slug)
                my_membership = next(
                    (m for m in members if m.agent_id == agent_id),
                    None
                )

                result_teams.append({
                    'slug': team.slug,
                    'display_name': team.display_name,
                    'team_type': team.team_type,
                    'my_role': my_membership.membership_role if my_membership else 'member',
                    'member_count': team.member_count,
                })

            return {
                'agent_id': agent_id,
                'total': len(result_teams),
                'teams': result_teams,
            }
        except Exception as e:
            logger.error(f"Error getting my teams: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Get Team Hierarchy",
        read_only=True,
        cacheable=True,
    )
    async def get_team_hierarchy(self) -> Dict[str, Any]:
        """
        Get the full team hierarchy tree for the ecosystem.

        Returns a nested structure showing departments and their
        child teams. Useful for understanding organizational structure.

        Returns:
            Hierarchical tree of all teams with nesting
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            hierarchy = service.get_team_hierarchy()

            def node_to_dict(node):
                return {
                    'slug': node.slug,
                    'display_name': node.display_name,
                    'team_type': node.team_type,
                    'member_count': node.member_count,
                    'lead_agent_slug': node.lead_agent_slug,
                    'children': [node_to_dict(c) for c in node.children],
                }

            return {
                'ecosystem_id': hierarchy.ecosystem_id,
                'ecosystem_slug': hierarchy.ecosystem_slug,
                'total_teams': hierarchy.total_teams,
                'total_departments': hierarchy.total_departments,
                'teams': [node_to_dict(t) for t in hierarchy.teams],
            }
        except Exception as e:
            logger.error(f"Error getting team hierarchy: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Route to Team",
        estimated_duration=DurationEstimate.FAST,
    )
    async def route_to_team(
        self,
        team_slug: str,
        task_description: str,
        routing_mode: str = "lead",
    ) -> Dict[str, Any]:
        """
        Route a task to a team and get the target agent.

        Use this to delegate work to a team. The routing mode determines
        which team member receives the task.

        Args:
            team_slug: Target team identifier
            task_description: What needs to be done
            routing_mode: How to select agent:
                - "lead": Route to team lead (default)
                - "round_robin": Distribute evenly across members
                - "least_busy": Route to agent with lowest workload

        Returns:
            Selected agent and routing details

        Example:
            Route to engineering lead: route_to_team("engineering", "Review PR #123")
            Distribute to QA: route_to_team("qa", "Test new feature", routing_mode="round_robin")
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            result = service.route_to_team(
                team_slug=team_slug,
                task_description=task_description,
                routing_mode=routing_mode,
            )

            return {
                'success': result.success,
                'team_slug': result.team_slug,
                'team_display_name': result.team_display_name,
                'target_agent': {
                    'id': result.target_agent_id,
                    'slug': result.target_agent_slug,
                    'name': result.target_agent_name,
                } if result.success else None,
                'routing_mode': result.routing_mode,
                'message': result.message,
            }
        except Exception as e:
            logger.error(f"Error routing to team: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Notify Team",
        estimated_duration=DurationEstimate.FAST,
    )
    async def notify_team(
        self,
        team_slug: str,
        message: str,
        include_observers: bool = False,
    ) -> Dict[str, Any]:
        """
        Send a notification to all team members.

        Use this for team-wide announcements, updates, or alerts.
        The notification reaches all active team members.

        Args:
            team_slug: Target team identifier
            message: The notification message
            include_observers: Also notify observers (default False)

        Returns:
            List of notified members

        Example:
            Notify engineering: notify_team("engineering", "Build is green!")
        """
        from modules.database import SessionLocal
        from modules.services.org_structure_service import OrgStructureService

        ecosystem_id = self._get_ecosystem_id()
        agent_id = self._get_agent_id()

        db = SessionLocal()
        try:
            service = OrgStructureService(db, ecosystem_id)
            team = service.get_team(team_slug)

            if not team:
                return {'error': f'Team not found: {team_slug}'}

            members = service.get_team_members(team_slug)

            # Filter based on include_observers
            if not include_observers:
                members = [m for m in members if m.membership_role != 'observer']

            notified = []
            for member in members:
                notified.append({
                    'member_type': member.member_type,
                    'member_slug': member.member_slug,
                    'member_name': member.member_name,
                    'role': member.membership_role,
                })

            # TODO: Actually send notifications via messaging system
            # For now, just return who would be notified

            return {
                'success': True,
                'team_slug': team_slug,
                'team_display_name': team.display_name,
                'message': message,
                'from_agent_id': agent_id,
                'notified_count': len(notified),
                'notified_members': notified,
            }
        except Exception as e:
            logger.error(f"Error notifying team: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # MEMBERSHIP ROLE TOOLS
    #
    # Membership roles are the labels humans and human-participant accounts
    # carry *inside* an ecosystem (participant, intern, author, curator,
    # or an ecosystem-custom role like "game_master").  This is a different
    # namespace from the org roles above, which drive the agential routing
    # graph.  Both live in this server because they answer the same
    # high-level agent question: "who is this person, and what authority
    # do they have here?"
    #
    # All tools go through MembershipRoleService so this layer stays a
    # thin wrapper over the REST API at /api/org/membership-roles.
    # ========================================================================

    @staticmethod
    def _serialize_membership_role(role, member_count: Optional[int] = None) -> Dict[str, Any]:
        """Convert a MembershipRole ORM row into an MCP-friendly dict."""
        data = role.to_dict()
        if member_count is not None:
            data['member_count'] = member_count
        return data

    @mcp_tool(
        title="List Membership Roles",
        read_only=True,
        cacheable=True,
    )
    async def list_membership_roles(self) -> Dict[str, Any]:
        """
        List membership roles available in the current ecosystem.

        Returns the merged set of system-wide baseline roles (owner, admin,
        member, participant, viewer, intern, author, contributor, curator,
        moderator) plus any ecosystem-scoped roles created via the REST API
        or seeded from ecosystem.yaml.  Use this when you need to know what
        labels can be applied to a human member here, or to surface the
        role vocabulary in a UI/tool your agent is building.

        Returns:
            Dict with 'total' and 'roles' list.  Each role includes slug,
            display_name, access_tier, badge_color, badge_icon,
            role_config, is_system, ecosystem_id (NULL for system roles),
            and member_count.
        """
        from modules.database import SessionLocal
        from modules.services.membership_role_service import MembershipRoleService

        ecosystem_id = self._get_ecosystem_id()
        if ecosystem_id is None:
            return {'error': 'Ecosystem context required'}

        db = SessionLocal()
        try:
            service = MembershipRoleService(db, ecosystem_id)
            roles = service.list_available()
            return {
                'total': len(roles),
                'roles': [
                    self._serialize_membership_role(r, service.count_members(r))
                    for r in roles
                ],
            }
        except Exception as e:
            logger.error(f"Error listing membership roles: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Get Membership Role",
        read_only=True,
        cacheable=True,
    )
    async def get_membership_role(self, slug: str) -> Dict[str, Any]:
        """
        Fetch a single membership role by slug.

        Cascades ecosystem-scoped rows first, then falls back to the
        system-wide baseline, matching the runtime resolver used at
        authentication time.

        Args:
            slug: Role identifier (e.g. "participant", "curator", or a
                custom ecosystem role like "game_master").

        Returns:
            Role dict as described in list_membership_roles, or
            {'error': ...} when the slug doesn't resolve.
        """
        from modules.database import SessionLocal
        from modules.services.membership_role_service import MembershipRoleService

        ecosystem_id = self._get_ecosystem_id()
        if ecosystem_id is None:
            return {'error': 'Ecosystem context required'}

        db = SessionLocal()
        try:
            service = MembershipRoleService(db, ecosystem_id)
            role = service.get_by_slug(slug)
            if role is None:
                return {'error': f"Role not found: {slug}"}
            return self._serialize_membership_role(role, service.count_members(role))
        except Exception as e:
            logger.error(f"Error fetching membership role: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Create Membership Role",
        read_only=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def create_membership_role(
        self,
        slug: str,
        display_name: str,
        access_tier: str = "member",
        description: Optional[str] = None,
        badge_color: str = "default",
        badge_icon: Optional[str] = None,
        sort_order: int = 100,
        role_config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Create a new ecosystem-scoped membership role.

        The role lives alongside the system baseline and can be applied to
        users via the membership APIs.  System roles (is_system=True,
        ecosystem_id=NULL) cannot be created through this tool — those are
        seeded from imports/packages/platform/system/membership_roles.yaml.

        Args:
            slug: Unique identifier within this ecosystem (e.g.
                "game_master", "beta_tester").
            display_name: Human-readable label.
            access_tier: Permission boundary — one of owner, admin, member,
                viewer.  Defaults to member.
            description: Optional description.
            badge_color: MUI color (primary, secondary, success, warning,
                error, info, default).
            badge_icon: Optional MUI icon name (e.g. Star, Shield, Group).
            sort_order: Display ordering, lower first.
            role_config: Optional JSON object for extra metadata.

        Returns:
            The created role on success, or {'error': ...} on conflict or
            invalid input.
        """
        from modules.database import SessionLocal
        from modules.services.membership_role_service import (
            MembershipRoleService,
            RoleSlugConflictError,
        )

        ecosystem_id = self._get_ecosystem_id()
        if ecosystem_id is None:
            return {'error': 'Ecosystem context required'}

        db = SessionLocal()
        try:
            service = MembershipRoleService(db, ecosystem_id)
            try:
                role = service.create_ecosystem_role(
                    slug=slug,
                    display_name=display_name,
                    access_tier=access_tier,
                    description=description,
                    badge_color=badge_color,
                    badge_icon=badge_icon,
                    sort_order=sort_order,
                    role_config=role_config,
                )
            except RoleSlugConflictError as e:
                return {'error': str(e)}
            return {
                'success': True,
                'role': self._serialize_membership_role(role, 0),
            }
        except Exception as e:
            logger.error(f"Error creating membership role: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Update Membership Role",
        read_only=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def update_membership_role(
        self,
        slug: str,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        access_tier: Optional[str] = None,
        badge_color: Optional[str] = None,
        badge_icon: Optional[str] = None,
        sort_order: Optional[int] = None,
        role_config: Optional[Dict[str, Any]] = None,
        is_active: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """
        Update an existing membership role.

        Only ecosystem-scoped rows can be modified through this tool; system
        roles (seeded from membership_roles.yaml) are read-only here and
        return an error asking to edit the YAML instead.  All fields are
        optional — only supplied fields change.

        Args:
            slug: Role identifier to update (required).
            All other args: see create_membership_role for semantics.

        Returns:
            The updated role on success, or {'error': ...} on not-found /
            system-role / invalid input.
        """
        from modules.database import SessionLocal
        from modules.services.membership_role_service import (
            MembershipRoleService,
            RoleNotFoundError,
            SystemRoleMutationError,
        )

        ecosystem_id = self._get_ecosystem_id()
        if ecosystem_id is None:
            return {'error': 'Ecosystem context required'}

        updates = {
            'display_name': display_name,
            'description': description,
            'access_tier': access_tier,
            'badge_color': badge_color,
            'badge_icon': badge_icon,
            'sort_order': sort_order,
            'role_config': role_config,
            'is_active': is_active,
        }

        db = SessionLocal()
        try:
            service = MembershipRoleService(db, ecosystem_id)
            # The MCP tool never allows system-role edits; that path is
            # superuser-only and flows through the REST endpoint instead.
            try:
                role = service.update_role(slug, allow_system=False, **updates)
            except RoleNotFoundError as e:
                return {'error': str(e)}
            except SystemRoleMutationError as e:
                return {
                    'error': str(e),
                    'hint': (
                        "System roles are seeded from "
                        "imports/packages/platform/system/membership_roles.yaml. "
                        "Edit that file or use the REST endpoint with a "
                        "superuser token."
                    ),
                }
            return {
                'success': True,
                'role': self._serialize_membership_role(
                    role, service.count_members(role)
                ),
            }
        except Exception as e:
            logger.error(f"Error updating membership role: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Delete Membership Role",
        read_only=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def delete_membership_role(self, slug: str) -> Dict[str, Any]:
        """
        Delete an ecosystem-scoped membership role.

        Refuses when members still hold the role (the service returns a
        RoleInUseError carrying the count) — reassign those members to a
        different role first.  System roles cannot be deleted through MCP.

        Args:
            slug: Role identifier to delete.

        Returns:
            {'success': True, 'deleted': slug} on success, or
            {'error': ..., 'member_count': N} when members are still
            attached.
        """
        from modules.database import SessionLocal
        from modules.services.membership_role_service import (
            MembershipRoleService,
            RoleInUseError,
            RoleNotFoundError,
            SystemRoleMutationError,
        )

        ecosystem_id = self._get_ecosystem_id()
        if ecosystem_id is None:
            return {'error': 'Ecosystem context required'}

        db = SessionLocal()
        try:
            service = MembershipRoleService(db, ecosystem_id)
            try:
                service.delete_role(slug, allow_system=False)
            except RoleNotFoundError as e:
                return {'error': str(e)}
            except SystemRoleMutationError as e:
                return {
                    'error': str(e),
                    'hint': (
                        "System roles are defined in "
                        "imports/packages/platform/system/membership_roles.yaml. "
                        "Remove the entry there to drop a baseline role."
                    ),
                }
            except RoleInUseError as e:
                return {
                    'error': str(e),
                    'member_count': e.member_count,
                    'hint': "Reassign the affected members before deleting.",
                }
            return {'success': True, 'deleted': slug}
        except Exception as e:
            logger.error(f"Error deleting membership role: {e}")
            return {'error': str(e)}
        finally:
            db.close()
