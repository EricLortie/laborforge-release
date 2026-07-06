"""
Organizational Structure Service - Orchestrates role management, routing, and delegation.

Provides:
- Role resolution with cascading inheritance (ecosystem → platform)
- Intelligent routing engine (inquiry type → role → agent)
- Contract Net Protocol delegation
- Org chart and work chart generation
- Coverage reporting and gap analysis

Usage:
    service = OrgStructureService(db, ecosystem_id=1, user_id=123)

    # Get agent for a role
    agent = service.get_role_agent("primary_contact")

    # Route an inquiry
    result = service.route_inquiry(
        inquiry_type="partnership",
        description="Investment inquiry from VC"
    )

    # Delegate to a role
    result = await service.delegate_to_role(
        from_agent_id=1,
        target_role_slug="support",
        task_description="Handle customer inquiry"
    )
"""

from __future__ import annotations

import json
import logging
from modules.redis_url import resolve_redis_url
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session, joinedload
from sqlalchemy import and_, or_, desc, func

from modules.models import (
    OrgRole,
    OrgRoleInstall,
    OrgRoleAssignment,
    OrgRoutingRule,
    OrgDelegation,
    EcosystemFrontendSlot,
    Team,
    TeamMembership,
    Agent,
    Ecosystem,
    User,
)
from modules.schemas.org_structure import (
    RoutingRequest,
    RoutingResult,
    DelegationCreate,
    DelegationResponse,
    EscalationRequest,
    EscalationResult,
    OrgChart,
    OrgChartNode,
    WorkChart,
    WorkChartEntry,
    CoverageReport,
    CoverageEntry,
    DelegationStatus,
    Urgency,
    FrontendSlotAgent,
    EcosystemFrontendSlotsResponse,
    TeamResponse,
    TeamWithMembersResponse,
    TeamMemberResponse,
    TeamHierarchy,
    TeamHierarchyNode,
    TeamRoutingResult,
    RoutingMode,
)

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════
# CACHING LAYER
# ═══════════════════════════════════════════════════════════════

class OrgStructureCache:
    """
    Redis-based cache for org structure lookups.

    Cache keys:
    - org:role:{role_slug} - Role by slug
    - org:role_agent:{ecosystem_id}:{role_slug}:{assignment_type} - Resolved agent
    - org:routing_table:{ecosystem_id} - Precomputed routing table
    - org:role_installs:{ecosystem_id} - Role installs for ecosystem
    """

    ROLE_TTL = 300  # 5 minutes
    AGENT_TTL = 60  # 1 minute (agents may change availability)
    ROUTING_TTL = 300  # 5 minutes

    def __init__(self):
        self._redis = None
        self._enabled = True
        self._init_attempted = False

    @property
    def redis(self):
        """Lazy Redis connection."""
        if self._redis is None and not self._init_attempted:
            self._init_attempted = True
            try:
                import os
                import redis
                redis_url = resolve_redis_url()
                self._redis = redis.from_url(redis_url, decode_responses=True)
                # Test connection
                self._redis.ping()
                logger.debug("Redis cache connected for org structure")
            except Exception as e:
                logger.warning(f"Redis unavailable for org cache: {e}")
                self._enabled = False
                self._redis = None
        return self._redis

    def _key(self, *parts: str) -> str:
        """Build cache key."""
        return "org:" + ":".join(str(p) for p in parts)

    def get_role(self, role_slug: str) -> Optional[Dict]:
        """Get cached role data."""
        if not self._enabled or not self.redis:
            return None
        try:
            data = self.redis.get(self._key("role", role_slug))
            return json.loads(data) if data else None
        except Exception:
            return None

    def set_role(self, role_slug: str, role_data: Dict) -> None:
        """Cache role data."""
        if not self._enabled or not self.redis:
            return
        try:
            self.redis.setex(
                self._key("role", role_slug),
                self.ROLE_TTL,
                json.dumps(role_data)
            )
        except Exception as e:
            logger.debug(f"Failed to cache role: {e}")

    def get_role_agent(
        self,
        ecosystem_id: int,
        role_slug: str,
        assignment_type: str = "primary"
    ) -> Optional[Dict]:
        """Get cached agent resolution."""
        if not self._enabled or not self.redis:
            return None
        try:
            data = self.redis.get(
                self._key("role_agent", ecosystem_id, role_slug, assignment_type)
            )
            return json.loads(data) if data else None
        except Exception:
            return None

    def set_role_agent(
        self,
        ecosystem_id: int,
        role_slug: str,
        assignment_type: str,
        agent_data: Optional[Dict]
    ) -> None:
        """Cache agent resolution."""
        if not self._enabled or not self.redis:
            return
        try:
            key = self._key("role_agent", ecosystem_id, role_slug, assignment_type)
            if agent_data:
                self.redis.setex(key, self.AGENT_TTL, json.dumps(agent_data))
            else:
                # Cache negative result too (no agent found)
                self.redis.setex(key, self.AGENT_TTL, json.dumps({"_none": True}))
        except Exception as e:
            logger.debug(f"Failed to cache role agent: {e}")

    def get_routing_table(self, ecosystem_id: int) -> Optional[List[Dict]]:
        """Get precomputed routing table."""
        if not self._enabled or not self.redis:
            return None
        try:
            data = self.redis.get(self._key("routing_table", ecosystem_id))
            return json.loads(data) if data else None
        except Exception:
            return None

    def set_routing_table(self, ecosystem_id: int, rules: List[Dict]) -> None:
        """Cache routing table."""
        if not self._enabled or not self.redis:
            return
        try:
            self.redis.setex(
                self._key("routing_table", ecosystem_id),
                self.ROUTING_TTL,
                json.dumps(rules)
            )
        except Exception as e:
            logger.debug(f"Failed to cache routing table: {e}")

    def invalidate_role(self, role_slug: str) -> None:
        """Invalidate role cache."""
        if not self._enabled or not self.redis:
            return
        try:
            self.redis.delete(self._key("role", role_slug))
            # Also invalidate all role_agent caches for this role
            pattern = self._key("role_agent", "*", role_slug, "*")
            keys = self.redis.keys(pattern)
            if keys:
                self.redis.delete(*keys)
        except Exception as e:
            logger.debug(f"Failed to invalidate role cache: {e}")

    def invalidate_ecosystem(self, ecosystem_id: int) -> None:
        """Invalidate all caches for an ecosystem."""
        if not self._enabled or not self.redis:
            return
        try:
            patterns = [
                self._key("role_agent", ecosystem_id, "*"),
                self._key("routing_table", ecosystem_id),
                self._key("role_installs", ecosystem_id),
            ]
            for pattern in patterns:
                keys = self.redis.keys(pattern)
                if keys:
                    self.redis.delete(*keys)
        except Exception as e:
            logger.debug(f"Failed to invalidate ecosystem cache: {e}")

    def invalidate_all(self) -> None:
        """Invalidate all org structure caches."""
        if not self._enabled or not self.redis:
            return
        try:
            keys = self.redis.keys("org:*")
            if keys:
                self.redis.delete(*keys)
            logger.info("Invalidated all org structure caches")
        except Exception as e:
            logger.debug(f"Failed to invalidate all caches: {e}")


# Global cache instance
_org_cache = OrgStructureCache()


class AgentWithRoleContext:
    """Agent with additional role context, including cross-ecosystem tracking."""

    def __init__(self, agent: Agent, assignment: OrgRoleAssignment, role: OrgRole):
        self.agent = agent
        self.assignment = assignment
        self.role = role

    @property
    def agent_id(self) -> int:
        return self.agent.id

    @property
    def agent_slug(self) -> str:
        return self.agent.slug

    @property
    def agent_name(self) -> str:
        return self.agent.name

    @property
    def agent_ecosystem_id(self) -> int:
        """The ecosystem the agent belongs to (may differ from assignment ecosystem)."""
        return self.agent.ecosystem_id

    @property
    def role_slug(self) -> str:
        return self.role.slug

    @property
    def priority(self) -> int:
        return self.assignment.priority

    @property
    def assignment_type(self) -> str:
        return self.assignment.assignment_type

    @property
    def is_available(self) -> bool:
        return self.assignment.is_available()

    @property
    def is_cross_ecosystem(self) -> bool:
        """Check if agent is from a different ecosystem than the assignment."""
        return self.assignment.is_cross_ecosystem

    @property
    def assignment_ecosystem_id(self) -> int:
        """The ecosystem where the role assignment exists."""
        return self.assignment.ecosystem_id

    def to_dict(self) -> dict:
        return {
            "agent_id": self.agent_id,
            "agent_slug": self.agent_slug,
            "agent_name": self.agent_name,
            "agent_ecosystem_id": self.agent_ecosystem_id,
            "role_slug": self.role_slug,
            "priority": self.priority,
            "assignment_type": self.assignment_type,
            "is_available": self.is_available,
            "is_cross_ecosystem": self.is_cross_ecosystem,
            "assignment_ecosystem_id": self.assignment_ecosystem_id,
        }


class OrgStructureService:
    """
    Orchestrates organizational structure operations.

    Provides role resolution, intelligent routing, and delegation management
    with cascading config integration.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id

    # ═══════════════════════════════════════════════════════════════
    # ROLE CRUD
    # ═══════════════════════════════════════════════════════════════

    def create_role(
        self,
        slug: str,
        display_name: str,
        description: Optional[str] = None,
        scope: str = "ecosystem",
        temporal_layer: str = "tactical",
        category: Optional[str] = None,
        authority_config: Optional[Dict[str, Any]] = None,
        routing_config: Optional[Dict[str, Any]] = None,
        required_jobs: Optional[List[str]] = None,
        visibility: str = "ecosystem",
        is_system: bool = False,
        federated: bool = False,
        federation_config: Optional[Dict[str, Any]] = None,
    ) -> OrgRole:
        """Create a new organizational role."""
        role = OrgRole(
            owner_ecosystem_id=self.ecosystem_id,
            slug=slug,
            display_name=display_name,
            description=description,
            scope=scope,
            temporal_layer=temporal_layer,
            category=category,
            authority_config=authority_config or {},
            routing_config=routing_config or {},
            required_jobs=required_jobs or [],
            visibility=visibility,
            is_system=is_system,
            federated=federated,
            federation_config=federation_config,
        )
        self.db.add(role)
        self.db.commit()
        self.db.refresh(role)
        logger.info(f"Created OrgRole: {slug} (id={role.id})")
        return role

    def get_role(self, role_slug: str, use_cache: bool = True) -> Optional[OrgRole]:
        """Get a role by slug with optional caching."""
        # Check cache first
        if use_cache:
            cached = _org_cache.get_role(role_slug)
            if cached is not None:
                # Fetch fresh from DB using cached ID for ORM integrity
                return self.db.query(OrgRole).filter(OrgRole.id == cached["id"]).first()

        # Fetch from database
        role = self.db.query(OrgRole).filter(OrgRole.slug == role_slug).first()

        # Cache the result
        if use_cache and role:
            _org_cache.set_role(role_slug, {
                "id": role.id,
                "slug": role.slug,
                "scope": role.scope,
                "default_agent_slug": role.default_agent_slug,
            })

        return role

    def get_role_by_id(self, role_id: int) -> Optional[OrgRole]:
        """Get a role by ID."""
        return self.db.query(OrgRole).filter(OrgRole.id == role_id).first()

    def list_roles(
        self,
        scope: Optional[str] = None,
        category: Optional[str] = None,
        temporal_layer: Optional[str] = None,
        include_system: bool = True,
        active_only: bool = True,
    ) -> List[OrgRole]:
        """List roles with optional filtering."""
        query = self.db.query(OrgRole)

        if scope:
            query = query.filter(OrgRole.scope == scope)
        if category:
            query = query.filter(OrgRole.category == category)
        if temporal_layer:
            query = query.filter(OrgRole.temporal_layer == temporal_layer)
        if not include_system:
            query = query.filter(OrgRole.is_system == False)
        if active_only:
            query = query.filter(OrgRole.is_active == True)

        # Filter by visibility
        query = query.filter(
            or_(
                OrgRole.visibility == "system",
                OrgRole.owner_ecosystem_id == self.ecosystem_id,
            )
        )

        return query.order_by(OrgRole.scope, OrgRole.temporal_layer, OrgRole.slug).all()

    def update_role(self, role_id: int, **updates) -> Optional[OrgRole]:
        """Update a role."""
        role = self.get_role_by_id(role_id)
        if not role:
            return None

        for key, value in updates.items():
            if hasattr(role, key):
                setattr(role, key, value)

        self.db.commit()
        self.db.refresh(role)
        return role

    def delete_role(self, role_id: int) -> bool:
        """Delete a role (soft delete by setting is_active=False)."""
        role = self.get_role_by_id(role_id)
        if not role:
            return False

        role.is_active = False
        self.db.commit()
        return True

    # ═══════════════════════════════════════════════════════════════
    # ROLE INSTALLATION
    # ═══════════════════════════════════════════════════════════════

    def install_role(
        self,
        role_id: int,
        ecosystem_id: Optional[int] = None,
        config_overrides: Optional[Dict[str, Any]] = None,
        priority: int = 0,
    ) -> OrgRoleInstall:
        """Install a role in an ecosystem."""
        eco_id = ecosystem_id or self.ecosystem_id
        if not eco_id:
            raise ValueError("ecosystem_id required")

        # Check if already installed
        existing = self.db.query(OrgRoleInstall).filter(
            OrgRoleInstall.ecosystem_id == eco_id,
            OrgRoleInstall.role_id == role_id,
        ).first()

        if existing:
            # Update existing
            existing.status = "active"
            existing.config_overrides = config_overrides or existing.config_overrides
            existing.priority = priority
            self.db.commit()
            self.db.refresh(existing)
            return existing

        # Create new
        install = OrgRoleInstall(
            ecosystem_id=eco_id,
            role_id=role_id,
            config_overrides=config_overrides or {},
            priority=priority,
            status="active",
        )
        self.db.add(install)
        self.db.commit()
        self.db.refresh(install)
        logger.info(f"Installed role_id={role_id} in ecosystem_id={eco_id}")
        return install

    def get_role_install(
        self,
        role_slug: str,
        ecosystem_id: Optional[int] = None,
    ) -> Optional[OrgRoleInstall]:
        """Get a role installation for an ecosystem."""
        eco_id = ecosystem_id or self.ecosystem_id
        return (
            self.db.query(OrgRoleInstall)
            .join(OrgRole)
            .filter(
                OrgRole.slug == role_slug,
                OrgRoleInstall.ecosystem_id == eco_id,
                OrgRoleInstall.status == "active",
            )
            .first()
        )

    def list_role_installs(
        self,
        ecosystem_id: Optional[int] = None,
        status: str = "active",
    ) -> List[OrgRoleInstall]:
        """List role installations for an ecosystem."""
        eco_id = ecosystem_id or self.ecosystem_id
        query = (
            self.db.query(OrgRoleInstall)
            .options(joinedload(OrgRoleInstall.role))
            .filter(OrgRoleInstall.ecosystem_id == eco_id)
        )
        if status:
            query = query.filter(OrgRoleInstall.status == status)
        return query.order_by(OrgRoleInstall.priority.desc()).all()

    # ═══════════════════════════════════════════════════════════════
    # ROLE ASSIGNMENT
    # ═══════════════════════════════════════════════════════════════

    def assign_agent_to_role(
        self,
        agent_id: Optional[int] = None,
        role_install_id: Optional[int] = None,
        priority: int = 0,
        assignment_type: str = "primary",
        available_hours: Optional[Dict[str, Any]] = None,
        delegated_by_agent_id: Optional[int] = None,
        delegation_expires_at: Optional[datetime] = None,
        delegation_reason: Optional[str] = None,
        user_id: Optional[int] = None,
    ) -> OrgRoleAssignment:
        """
        Assign an agent OR user to a role installation.

        Either agent_id or user_id must be provided, but not both.
        This supports both AI agent assignments and human user assignments,
        enabling ecosystems to represent real organizations with human team members.

        Args:
            agent_id: ID of agent to assign (mutually exclusive with user_id)
            role_install_id: ID of the role installation
            priority: Assignment priority (higher = preferred)
            assignment_type: Type of assignment (primary, backup, delegate, trainee)
            available_hours: Availability schedule
            delegated_by_agent_id: If delegated, the delegating agent
            delegation_expires_at: Delegation expiry time
            delegation_reason: Reason for delegation
            user_id: ID of user to assign (mutually exclusive with agent_id)

        Returns:
            OrgRoleAssignment for the created/updated assignment

        Raises:
            ValueError: If neither or both agent_id and user_id are provided
        """
        # Validate polymorphic assignment
        if (agent_id is None) == (user_id is None):
            raise ValueError("Exactly one of agent_id or user_id must be provided")

        if role_install_id is None:
            raise ValueError("role_install_id is required")

        # Get ecosystem from install
        install = self.db.query(OrgRoleInstall).filter(
            OrgRoleInstall.id == role_install_id
        ).first()
        if not install:
            raise ValueError(f"Role install not found: {role_install_id}")

        # Validate the assignee exists
        if agent_id:
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                raise ValueError(f"Agent not found: {agent_id}")
        else:
            user = self.db.query(User).filter(User.id == user_id).first()
            if not user:
                raise ValueError(f"User not found: {user_id}")

        # Check for existing assignment (separate checks for agent vs user)
        if agent_id:
            existing = self.db.query(OrgRoleAssignment).filter(
                OrgRoleAssignment.agent_id == agent_id,
                OrgRoleAssignment.role_install_id == role_install_id,
            ).first()
        else:
            existing = self.db.query(OrgRoleAssignment).filter(
                OrgRoleAssignment.user_id == user_id,
                OrgRoleAssignment.role_install_id == role_install_id,
            ).first()

        if existing:
            # Update existing
            existing.priority = priority
            existing.assignment_type = assignment_type
            existing.available_hours = available_hours or existing.available_hours
            existing.is_active = True
            if delegated_by_agent_id:
                existing.delegated_by_agent_id = delegated_by_agent_id
                existing.delegation_expires_at = delegation_expires_at
                existing.delegation_reason = delegation_reason
            self.db.commit()
            self.db.refresh(existing)
            return existing

        # Create new
        assignment = OrgRoleAssignment(
            agent_id=agent_id,
            user_id=user_id,
            role_install_id=role_install_id,
            ecosystem_id=install.ecosystem_id,
            priority=priority,
            assignment_type=assignment_type,
            available_hours=available_hours or {},
            delegated_by_agent_id=delegated_by_agent_id,
            delegation_expires_at=delegation_expires_at,
            delegation_reason=delegation_reason,
        )
        self.db.add(assignment)
        self.db.commit()
        self.db.refresh(assignment)

        # Invalidate cache for this ecosystem
        _org_cache.invalidate_ecosystem(install.ecosystem_id)

        assignee_type = "agent" if agent_id else "user"
        assignee_id = agent_id or user_id
        logger.info(f"Assigned {assignee_type}_id={assignee_id} to role_install_id={role_install_id}")
        return assignment

    def assign_cross_ecosystem_agent(
        self,
        agent_slug: str,
        source_ecosystem_slug: str,
        target_ecosystem_id: int,
        role_slug: str,
        priority: int = 0,
        assignment_type: str = "primary",
    ) -> OrgRoleAssignment:
        """
        Assign an agent from one ecosystem to a role in another ecosystem.

        This enables cross-ecosystem collaboration where specialized agents can serve
        roles in multiple ecosystems. System agents from the admin ecosystem are the
        most common use case.

        Validation:
        - The agent must exist and be enabled
        - For non-admin ecosystems, the agent should typically be a system agent
        - The role must be installed in the target ecosystem

        Args:
            agent_slug: The slug of the agent to assign
            source_ecosystem_slug: The slug of the ecosystem the agent belongs to
            target_ecosystem_id: The ecosystem where the role exists
            role_slug: The role to assign the agent to
            priority: Assignment priority (higher = preferred)
            assignment_type: Type of assignment (primary, backup, delegate)

        Returns:
            OrgRoleAssignment for the cross-ecosystem assignment

        Raises:
            ValueError: If agent, ecosystem, or role not found, or validation fails
        """
        # Look up source ecosystem
        source_eco = self.db.query(Ecosystem).filter(
            Ecosystem.slug == source_ecosystem_slug
        ).first()
        if not source_eco:
            raise ValueError(f"Source ecosystem not found: {source_ecosystem_slug}")

        # Look up agent in source ecosystem
        agent = self.db.query(Agent).filter(
            Agent.slug == agent_slug,
            Agent.ecosystem_id == source_eco.id,
            Agent.enabled == True,
        ).first()
        if not agent:
            raise ValueError(
                f"Agent '{agent_slug}' not found or disabled in ecosystem '{source_ecosystem_slug}'"
            )

        # Validate cross-ecosystem assignment
        if source_eco.id != target_ecosystem_id:
            # Cross-ecosystem: prefer system agents for consistency
            if not agent.is_platform_agent:
                logger.warning(
                    f"Assigning non-system agent '{agent_slug}' cross-ecosystem. "
                    f"Consider using a system agent for better maintainability."
                )

        # Get or create role install in target ecosystem
        role_install = self.get_role_install(role_slug, ecosystem_id=target_ecosystem_id)
        if not role_install:
            # Check if role exists
            role = self.get_role(role_slug)
            if not role:
                raise ValueError(f"Role not found: {role_slug}")
            # Install the role in the target ecosystem
            role_install = self.install_role(role.id, ecosystem_id=target_ecosystem_id)

        # Create the assignment
        return self.assign_agent_to_role(
            agent_id=agent.id,
            role_install_id=role_install.id,
            priority=priority,
            assignment_type=assignment_type,
        )

    def get_cross_ecosystem_assignments(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> List[OrgRoleAssignment]:
        """
        Get all cross-ecosystem role assignments for an ecosystem.

        Returns assignments where the agent's ecosystem differs from the assignment's ecosystem.

        Args:
            ecosystem_id: Target ecosystem (defaults to self.ecosystem_id)

        Returns:
            List of cross-ecosystem OrgRoleAssignment objects
        """
        eco_id = ecosystem_id or self.ecosystem_id
        assignments = self.db.query(OrgRoleAssignment).filter(
            OrgRoleAssignment.ecosystem_id == eco_id,
            OrgRoleAssignment.is_active == True,
        ).options(
            joinedload(OrgRoleAssignment.agent),
            joinedload(OrgRoleAssignment.role_install).joinedload(OrgRoleInstall.role),
        ).all()

        # Filter to cross-ecosystem only
        return [a for a in assignments if a.is_cross_ecosystem]

    def remove_agent_from_role(
        self,
        agent_id: Optional[int] = None,
        role_install_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> bool:
        """
        Remove an agent or user from a role.

        Either agent_id or user_id must be provided, but not both.

        Args:
            agent_id: ID of agent to remove (mutually exclusive with user_id)
            role_install_id: ID of the role installation
            user_id: ID of user to remove (mutually exclusive with agent_id)

        Returns:
            True if removed successfully, False if not found
        """
        if (agent_id is None) == (user_id is None):
            raise ValueError("Exactly one of agent_id or user_id must be provided")

        if agent_id:
            assignment = self.db.query(OrgRoleAssignment).filter(
                OrgRoleAssignment.agent_id == agent_id,
                OrgRoleAssignment.role_install_id == role_install_id,
            ).first()
        else:
            assignment = self.db.query(OrgRoleAssignment).filter(
                OrgRoleAssignment.user_id == user_id,
                OrgRoleAssignment.role_install_id == role_install_id,
            ).first()

        if not assignment:
            return False

        ecosystem_id = assignment.ecosystem_id
        assignment.is_active = False
        self.db.commit()

        # Invalidate cache for this ecosystem
        _org_cache.invalidate_ecosystem(ecosystem_id)

        return True

    # ═══════════════════════════════════════════════════════════════
    # ROLE RESOLUTION
    # ═══════════════════════════════════════════════════════════════

    def get_role_agent(
        self,
        role_slug: str,
        ecosystem_id: Optional[int] = None,
        assignment_type: str = "primary",
        check_availability: bool = True,
        use_cache: bool = True,
    ) -> Optional[Agent]:
        """
        Get the agent assigned to a role with cascading resolution.

        Resolution order:
        1. Explicit ecosystem assignment (includes cross-ecosystem agents)
        2. Platform ecosystem assignment (admin/brand/social for platform-scoped roles)
        3. System agent auto-fill (using role.default_agent_slug from admin ecosystem)

        Cross-ecosystem support:
        - Agents from any ecosystem can be explicitly assigned to roles in other ecosystems
        - The assignment tracks which ecosystem the agent comes from
        - Explicit assignments always take precedence over auto-fill

        Args:
            role_slug: The role slug to find an agent for
            ecosystem_id: Target ecosystem (defaults to self.ecosystem_id)
            assignment_type: Type of assignment to look for
            check_availability: Whether to verify agent is available
            use_cache: Whether to use Redis cache (default True)

        Returns:
            Agent if found and available, None otherwise
        """
        eco_id = ecosystem_id or self.ecosystem_id

        # Check cache first
        if use_cache:
            cached = _org_cache.get_role_agent(eco_id, role_slug, assignment_type)
            if cached is not None:
                if cached.get("_none"):
                    return None  # Cached negative result
                # Fetch fresh agent from DB using cached ID
                agent = self.db.query(Agent).filter(Agent.id == cached["id"]).first()
                if agent and agent.enabled:
                    return agent
                # Cached agent no longer valid, continue to resolution

        # Resolve agent through cascading lookup
        agent = self._resolve_role_agent_uncached(
            role_slug, eco_id, assignment_type, check_availability
        )

        # Cache the result
        if use_cache:
            if agent:
                _org_cache.set_role_agent(
                    eco_id, role_slug, assignment_type,
                    {"id": agent.id, "slug": agent.slug, "ecosystem_id": agent.ecosystem_id}
                )
            else:
                _org_cache.set_role_agent(eco_id, role_slug, assignment_type, None)

        return agent

    def _resolve_role_agent_uncached(
        self,
        role_slug: str,
        ecosystem_id: int,
        assignment_type: str,
        check_availability: bool,
    ) -> Optional[Agent]:
        """Internal: resolve role agent without caching."""
        # 1. First try ecosystem-specific (includes cross-ecosystem assignments)
        agents = self._get_role_agents_for_ecosystem(
            role_slug, ecosystem_id, assignment_type, check_availability
        )
        if agents:
            return agents[0].agent

        # Get the role for further resolution
        role = self.get_role(role_slug)
        if not role:
            return None

        # 2. Fall back to platform roles (system roles with scope=platform)
        if role.scope == "platform":
            admin_eco = self.db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
            if admin_eco:
                agents = self._get_role_agents_for_ecosystem(
                    role_slug, admin_eco.id, assignment_type, check_availability
                )
                if agents:
                    return agents[0].agent

        # 3. Fall back to system agent auto-fill (using default_agent_slug)
        if role.default_agent_slug:
            # Look up the system agent from admin ecosystem
            admin_eco = self.db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
            if admin_eco:
                agent = self.db.query(Agent).filter(
                    Agent.slug == role.default_agent_slug,
                    Agent.ecosystem_id == admin_eco.id,
                    Agent.enabled == True,
                    Agent.is_platform_agent == True,
                ).first()
                if agent:
                    if check_availability:
                        logger.debug(
                            f"Auto-fill: role '{role_slug}' in ecosystem {ecosystem_id} "
                            f"resolved to system agent '{agent.slug}' via default_agent_slug"
                        )
                    return agent

        # 4. Tenant-friendly fallbacks (seed splits corporate roles from creative tenants)
        if role_slug == "primary_contact" and assignment_type == "primary":
            alt = self._get_role_agents_for_ecosystem(
                "tenant_voice", ecosystem_id, assignment_type, check_availability
            )
            if alt:
                return alt[0].agent
        if role_slug == "support" and assignment_type == "primary":
            alt = self._get_role_agents_for_ecosystem(
                "reflective_contact", ecosystem_id, assignment_type, check_availability
            )
            if alt:
                return alt[0].agent

        return None

    def get_role_agents(
        self,
        role_slug: str,
        ecosystem_id: Optional[int] = None,
        include_backups: bool = True,
        include_delegates: bool = True,
    ) -> List[AgentWithRoleContext]:
        """Get all agents for a role, ordered by priority."""
        eco_id = ecosystem_id or self.ecosystem_id
        assignment_types = ["primary"]
        if include_backups:
            assignment_types.append("backup")
        if include_delegates:
            assignment_types.append("delegate")

        # Get for this ecosystem
        agents = []
        for atype in assignment_types:
            agents.extend(self._get_role_agents_for_ecosystem(
                role_slug, eco_id, atype, check_availability=False
            ))

        # Sort by priority
        agents.sort(key=lambda x: x.priority, reverse=True)
        return agents

    def _get_role_agents_for_ecosystem(
        self,
        role_slug: str,
        ecosystem_id: int,
        assignment_type: str,
        check_availability: bool,
    ) -> List[AgentWithRoleContext]:
        """Get agents for a specific role and ecosystem."""
        query = (
            self.db.query(OrgRoleAssignment, OrgRole, Agent)
            .join(OrgRoleInstall, OrgRoleAssignment.role_install_id == OrgRoleInstall.id)
            .join(OrgRole, OrgRoleInstall.role_id == OrgRole.id)
            .join(Agent, OrgRoleAssignment.agent_id == Agent.id)
            .filter(
                OrgRole.slug == role_slug,
                OrgRoleAssignment.ecosystem_id == ecosystem_id,
                OrgRoleAssignment.assignment_type == assignment_type,
                OrgRoleAssignment.is_active == True,
                Agent.enabled == True,
            )
        )

        results = []
        for assignment, role, agent in query.order_by(OrgRoleAssignment.priority.desc()).all():
            ctx = AgentWithRoleContext(agent, assignment, role)
            if check_availability and not ctx.is_available:
                continue
            results.append(ctx)

        return results

    def resolve_role_chain(
        self,
        starting_role: str,
        direction: str = "escalation",
    ) -> List[str]:
        """
        Get the chain of roles for escalation/delegation.

        Args:
            starting_role: The role to start from
            direction: escalation | delegation | fallback

        Returns:
            List of role slugs in order
        """
        chain = [starting_role]
        visited = {starting_role}
        current = starting_role

        for _ in range(10):  # Prevent infinite loops
            role = self.get_role(current)
            if not role:
                break

            routing_config = role.routing_config or {}
            authority_config = role.authority_config or {}

            if direction == "escalation":
                next_role = routing_config.get("escalation_role")
                if not next_role:
                    escalate_to = authority_config.get("can_escalate_to", [])
                    next_role = escalate_to[0] if escalate_to else None
            elif direction == "delegation":
                delegate_to = authority_config.get("can_delegate_to", [])
                next_role = delegate_to[0] if delegate_to else None
            elif direction == "fallback":
                next_role = routing_config.get("fallback_role")
            else:
                break

            if not next_role or next_role in visited:
                break

            chain.append(next_role)
            visited.add(next_role)
            current = next_role

        return chain

    # ═══════════════════════════════════════════════════════════════
    # ROUTING ENGINE
    # ═══════════════════════════════════════════════════════════════

    def route_inquiry(
        self,
        inquiry_type: str,
        description: Optional[str] = None,
        text: Optional[str] = None,
        source_channel: Optional[str] = None,
        urgency: str = "normal",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> RoutingResult:
        """
        Route an inquiry to the appropriate agent using routing rules.

        DEPRECATED: Use OrgRoutingEngine.route() instead for better scored matching
        and support for multiple selection modes. This method uses simple binary
        matching with first-match-wins, while OrgRoutingEngine provides scored
        matching, multiple rule evaluation, and configurable agent selection.

        Args:
            inquiry_type: Type of inquiry (partnership, support, etc.)
            description: Brief description
            text: Full text for keyword matching
            source_channel: Where the inquiry came from
            urgency: Urgency level
            metadata: Additional routing context

        Returns:
            RoutingResult with target agent and role
        """
        import warnings
        warnings.warn(
            "route_inquiry() is deprecated. Use OrgRoutingEngine.route() for scored matching.",
            DeprecationWarning,
            stacklevel=2,
        )
        context = {
            "inquiry_type": inquiry_type,
            "description": description or "",
            "text": text or description or "",
            "source_channel": source_channel,
            "urgency": urgency,
            "metadata": metadata or {},
        }

        routing_path = []

        # Get applicable rules (ecosystem-specific first, then platform)
        rules = self._get_applicable_routing_rules()

        # Find matching rule
        matched_rule = None
        for rule in rules:
            if rule.matches(context):
                matched_rule = rule
                routing_path.append(f"matched_rule:{rule.slug}")
                break

        if not matched_rule:
            routing_path.append("no_rule_matched:fallback_to_support")
            # Default to support role
            target_role = "support"
        else:
            target_role = matched_rule.target_role_slug

        # Resolve role to agent
        agent = self.get_role_agent(target_role, check_availability=True)
        routing_path.append(f"target_role:{target_role}")

        if agent:
            routing_path.append(f"resolved_agent:{agent.slug}")
            return RoutingResult(
                success=True,
                target_agent_id=agent.id,
                target_agent_slug=agent.slug,
                target_agent_name=agent.name,
                target_role_slug=target_role,
                matched_rule_slug=matched_rule.slug if matched_rule else None,
                routing_path=routing_path,
                fallback_agents=self._get_fallback_agents(target_role, matched_rule),
            )

        # Try fallback
        fallback_role = matched_rule.fallback_role_slug if matched_rule else None
        if fallback_role:
            routing_path.append(f"trying_fallback:{fallback_role}")
            agent = self.get_role_agent(fallback_role, check_availability=True)
            if agent:
                routing_path.append(f"fallback_resolved:{agent.slug}")
                return RoutingResult(
                    success=True,
                    target_agent_id=agent.id,
                    target_agent_slug=agent.slug,
                    target_agent_name=agent.name,
                    target_role_slug=fallback_role,
                    matched_rule_slug=matched_rule.slug if matched_rule else None,
                    routing_path=routing_path,
                    fallback_agents=[],
                )

        routing_path.append("no_agent_available")
        return RoutingResult(
            success=False,
            routing_path=routing_path,
            message="No agent available for this inquiry type",
        )

    def _get_applicable_routing_rules(self, use_cache: bool = True) -> List[OrgRoutingRule]:
        """Get routing rules applicable to current ecosystem."""
        # Check cache first
        if use_cache and self.ecosystem_id:
            cached = _org_cache.get_routing_table(self.ecosystem_id)
            if cached is not None:
                # Reconstruct rule objects from cached data for .matches() calls
                # We cache rule IDs and load fresh to maintain ORM state
                rule_ids = [r["id"] for r in cached]
                if rule_ids:
                    rules = self.db.query(OrgRoutingRule).filter(
                        OrgRoutingRule.id.in_(rule_ids),
                        OrgRoutingRule.is_active == True,
                    ).all()
                    # Sort by cached order (priority)
                    rule_map = {r.id: r for r in rules}
                    return [rule_map[rid] for rid in rule_ids if rid in rule_map]
                return []

        # Fetch from database
        query = self.db.query(OrgRoutingRule).filter(
            OrgRoutingRule.is_active == True,
            or_(
                OrgRoutingRule.ecosystem_id == self.ecosystem_id,
                OrgRoutingRule.ecosystem_id == None,  # Platform-wide rules
            )
        )
        rules = query.order_by(OrgRoutingRule.priority.desc()).all()

        # Cache the routing table
        if use_cache and self.ecosystem_id and rules:
            cached_rules = [
                {"id": r.id, "slug": r.slug, "priority": r.priority, "target_role_slug": r.target_role_slug}
                for r in rules
            ]
            _org_cache.set_routing_table(self.ecosystem_id, cached_rules)

        return rules

    def precompute_routing_table(self, ecosystem_id: Optional[int] = None) -> int:
        """
        Precompute and cache the routing table for an ecosystem.

        Call this after seeding or bulk assignment changes to warm the cache.

        Args:
            ecosystem_id: Target ecosystem (defaults to self.ecosystem_id)

        Returns:
            Number of rules cached
        """
        eco_id = ecosystem_id or self.ecosystem_id
        if not eco_id:
            return 0

        # Invalidate existing cache
        _org_cache.invalidate_ecosystem(eco_id)

        # Force fresh computation
        old_eco = self.ecosystem_id
        self.ecosystem_id = eco_id
        rules = self._get_applicable_routing_rules(use_cache=False)
        self.ecosystem_id = old_eco

        logger.info(f"Precomputed routing table for ecosystem {eco_id}: {len(rules)} rules")
        return len(rules)

    def _get_fallback_agents(
        self,
        role_slug: str,
        rule: Optional[OrgRoutingRule],
    ) -> List[Dict[str, Any]]:
        """Get fallback agent options."""
        fallbacks = []

        # Get backup agents for this role
        backups = self.get_role_agents(role_slug, include_backups=True, include_delegates=False)
        for backup in backups[1:]:  # Skip primary
            fallbacks.append(backup.to_dict())

        # Add fallback role agents if rule specifies
        if rule and rule.fallback_role_slug:
            fallback_agents = self.get_role_agents(rule.fallback_role_slug)
            for agent_ctx in fallback_agents:
                fallbacks.append(agent_ctx.to_dict())

        return fallbacks[:5]  # Limit to 5 fallbacks

    # ═══════════════════════════════════════════════════════════════
    # ROUTING RULES CRUD
    # ═══════════════════════════════════════════════════════════════

    def create_routing_rule(
        self,
        slug: str,
        display_name: str,
        match_config: Dict[str, Any],
        target_role_slug: str,
        description: Optional[str] = None,
        fallback_role_slug: Optional[str] = None,
        routing_behavior: Optional[Dict[str, Any]] = None,
        priority: int = 0,
        ecosystem_id: Optional[int] = None,
    ) -> OrgRoutingRule:
        """Create a routing rule."""
        rule = OrgRoutingRule(
            ecosystem_id=ecosystem_id,  # None = platform-wide
            slug=slug,
            display_name=display_name,
            description=description,
            match_config=match_config,
            target_role_slug=target_role_slug,
            fallback_role_slug=fallback_role_slug,
            routing_behavior=routing_behavior or {},
            priority=priority,
        )
        self.db.add(rule)
        self.db.commit()
        self.db.refresh(rule)
        return rule

    def list_routing_rules(
        self,
        ecosystem_id: Optional[int] = None,
        include_platform: bool = True,
    ) -> List[OrgRoutingRule]:
        """List routing rules."""
        query = self.db.query(OrgRoutingRule).filter(OrgRoutingRule.is_active == True)

        conditions = []
        if ecosystem_id:
            conditions.append(OrgRoutingRule.ecosystem_id == ecosystem_id)
        if include_platform:
            conditions.append(OrgRoutingRule.ecosystem_id == None)

        if conditions:
            query = query.filter(or_(*conditions))

        return query.order_by(OrgRoutingRule.priority.desc()).all()

    def get_routing_rule(
        self,
        slug: str,
        ecosystem_id: Optional[int] = None,
    ) -> Optional[OrgRoutingRule]:
        """Get a routing rule by slug."""
        eco_id = ecosystem_id or self.ecosystem_id
        query = self.db.query(OrgRoutingRule).filter(
            OrgRoutingRule.slug == slug,
            OrgRoutingRule.is_active == True,
        )
        # Filter to ecosystem or platform-wide
        if eco_id:
            query = query.filter(
                or_(
                    OrgRoutingRule.ecosystem_id == eco_id,
                    OrgRoutingRule.ecosystem_id == None,
                )
            )
        return query.first()

    def update_routing_rule(
        self,
        rule_id: int,
        **updates,
    ) -> Optional[OrgRoutingRule]:
        """Update a routing rule."""
        rule = self.db.query(OrgRoutingRule).filter(
            OrgRoutingRule.id == rule_id
        ).first()
        if not rule:
            return None

        for key, value in updates.items():
            if hasattr(rule, key) and value is not None:
                setattr(rule, key, value)

        self.db.commit()
        self.db.refresh(rule)

        # Invalidate routing cache
        if self.ecosystem_id:
            _org_cache.invalidate_ecosystem(self.ecosystem_id)

        logger.info(f"Updated routing rule: {rule.slug} (id={rule.id})")
        return rule

    def delete_routing_rule(self, rule_id: int) -> bool:
        """Delete a routing rule (soft delete via is_active=False)."""
        rule = self.db.query(OrgRoutingRule).filter(
            OrgRoutingRule.id == rule_id
        ).first()
        if not rule:
            return False

        rule.is_active = False
        self.db.commit()

        # Invalidate routing cache
        if self.ecosystem_id:
            _org_cache.invalidate_ecosystem(self.ecosystem_id)

        logger.info(f"Deleted routing rule: {rule.slug} (id={rule.id})")
        return True

    # ═══════════════════════════════════════════════════════════════
    # ROLE INSTALL CRUD (ADDITIONAL)
    # ═══════════════════════════════════════════════════════════════

    def get_role_install_by_id(self, install_id: int) -> Optional[OrgRoleInstall]:
        """Get a role installation by ID."""
        return (
            self.db.query(OrgRoleInstall)
            .options(joinedload(OrgRoleInstall.role))
            .filter(
                OrgRoleInstall.id == install_id,
                OrgRoleInstall.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

    def delete_role_install(self, install_id: int) -> bool:
        """Delete a role installation (soft delete via status='disabled')."""
        install = self.get_role_install_by_id(install_id)
        if not install:
            return False

        install.status = "disabled"
        self.db.commit()

        # Invalidate cache for this ecosystem
        _org_cache.invalidate_ecosystem(self.ecosystem_id)

        logger.info(f"Disabled role install: id={install_id}")
        return True

    # ═══════════════════════════════════════════════════════════════
    # ROLE ASSIGNMENT CRUD (ADDITIONAL)
    # ═══════════════════════════════════════════════════════════════

    def list_role_assignments(
        self,
        role_slug: str,
        include_inactive: bool = False,
    ) -> List[OrgRoleAssignment]:
        """List all assignments for a role in the current ecosystem."""
        query = (
            self.db.query(OrgRoleAssignment)
            .join(OrgRoleInstall, OrgRoleAssignment.role_install_id == OrgRoleInstall.id)
            .join(OrgRole, OrgRoleInstall.role_id == OrgRole.id)
            .filter(
                OrgRole.slug == role_slug,
                OrgRoleAssignment.ecosystem_id == self.ecosystem_id,
            )
        )
        if not include_inactive:
            query = query.filter(OrgRoleAssignment.is_active == True)

        return query.order_by(OrgRoleAssignment.priority.desc()).all()

    def get_role_assignment_by_id(self, assignment_id: int) -> Optional[OrgRoleAssignment]:
        """Get a role assignment by ID."""
        return (
            self.db.query(OrgRoleAssignment)
            .filter(
                OrgRoleAssignment.id == assignment_id,
                OrgRoleAssignment.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

    def update_role_assignment(
        self,
        assignment_id: int,
        **updates,
    ) -> Optional[OrgRoleAssignment]:
        """Update a role assignment."""
        assignment = self.get_role_assignment_by_id(assignment_id)
        if not assignment:
            return None

        for key, value in updates.items():
            if hasattr(assignment, key) and value is not None:
                setattr(assignment, key, value)

        self.db.commit()
        self.db.refresh(assignment)

        # Invalidate cache for this ecosystem
        _org_cache.invalidate_ecosystem(self.ecosystem_id)

        logger.info(f"Updated role assignment: id={assignment_id}")
        return assignment

    # ═══════════════════════════════════════════════════════════════
    # DELEGATION (CONTRACT NET PROTOCOL)
    # ═══════════════════════════════════════════════════════════════

    async def delegate_to_role(
        self,
        from_agent_id: int,
        target_role_slug: str,
        task_description: str,
        delegation_type: str = "task",
        task_context: Optional[Dict[str, Any]] = None,
        conversation_id: Optional[int] = None,
        urgency: str = "normal",
        expires_in_hours: Optional[int] = None,
    ) -> OrgDelegation:
        """
        Delegate work to a role using Contract Net Protocol.

        1. Finds available agents with target role
        2. Selects best agent (by priority, then availability)
        3. Creates tracked delegation

        Args:
            from_agent_id: Agent creating the delegation
            target_role_slug: Target role to delegate to
            task_description: Description of the task
            delegation_type: task | conversation | full_role
            task_context: Additional context
            conversation_id: Conversation to hand off (if applicable)
            urgency: Urgency level
            expires_in_hours: Hours until expiry

        Returns:
            Created OrgDelegation
        """
        # Find best available agent for role
        agents = self.get_role_agents(target_role_slug, include_backups=True)
        available_agents = [a for a in agents if a.is_available]

        if not available_agents:
            # Create delegation in pending state (no agent available)
            delegation = OrgDelegation(
                ecosystem_id=self.ecosystem_id,
                from_agent_id=from_agent_id,
                to_agent_id=from_agent_id,  # Self-assign temporarily
                target_role_slug=target_role_slug,
                delegation_type=delegation_type,
                task_description=task_description,
                task_context=task_context or {},
                conversation_id=conversation_id,
                urgency=urgency,
                status="pending",
                expires_at=datetime.now(timezone.utc) + timedelta(hours=expires_in_hours) if expires_in_hours else None,
            )
            self.db.add(delegation)
            self.db.commit()
            self.db.refresh(delegation)
            logger.warning(f"Delegation created but no agent available for role {target_role_slug}")
            return delegation

        # Select best agent (first available by priority)
        target_agent = available_agents[0]

        # Create delegation
        delegation = OrgDelegation(
            ecosystem_id=self.ecosystem_id,
            from_agent_id=from_agent_id,
            to_agent_id=target_agent.agent_id,
            target_role_slug=target_role_slug,
            delegation_type=delegation_type,
            task_description=task_description,
            task_context=task_context or {},
            conversation_id=conversation_id,
            urgency=urgency,
            status="accepted",
            accepted_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=expires_in_hours) if expires_in_hours else None,
        )
        self.db.add(delegation)

        # Update agent metrics
        target_agent.assignment.assignments_handled += 1

        self.db.commit()
        self.db.refresh(delegation)
        logger.info(
            f"Delegated task to {target_agent.agent_slug} "
            f"(role={target_role_slug}, delegation_id={delegation.id})"
        )
        return delegation

    async def escalate(
        self,
        from_agent_id: int,
        reason: str,
        context: Dict[str, Any],
        severity: str = "normal",
        target_level: str = "next",
        conversation_id: Optional[int] = None,
    ) -> EscalationResult:
        """
        Escalate to the next level in the role hierarchy.

        Args:
            from_agent_id: Agent escalating
            reason: Reason for escalation
            context: Escalation context
            severity: Severity level
            target_level: next | admin | human
            conversation_id: Associated conversation

        Returns:
            EscalationResult with delegation info
        """
        # Find current agent's role
        from_agent = self.db.query(Agent).filter(Agent.id == from_agent_id).first()
        if not from_agent:
            return EscalationResult(
                success=False,
                message=f"Agent not found: {from_agent_id}",
            )

        # Find agent's primary role
        assignment = self.db.query(OrgRoleAssignment).filter(
            OrgRoleAssignment.agent_id == from_agent_id,
            OrgRoleAssignment.is_active == True,
            OrgRoleAssignment.assignment_type == "primary",
        ).first()

        if assignment:
            # Get escalation chain
            role_install = self.db.query(OrgRoleInstall).filter(
                OrgRoleInstall.id == assignment.role_install_id
            ).first()
            if role_install:
                chain = self.resolve_role_chain(role_install.role.slug, direction="escalation")
            else:
                chain = ["admin", "human"]
        else:
            chain = ["admin", "human"]

        # Determine target role
        if target_level == "human":
            target_role = "human"
        elif target_level == "admin":
            target_role = "admin"
        elif len(chain) > 1:
            target_role = chain[1]  # Next in chain
        else:
            target_role = "admin"

        # Delegate to escalation role
        try:
            delegation = await self.delegate_to_role(
                from_agent_id=from_agent_id,
                target_role_slug=target_role,
                task_description=f"Escalation: {reason}",
                delegation_type="conversation" if conversation_id else "task",
                task_context={"escalation_reason": reason, **context},
                conversation_id=conversation_id,
                urgency=severity,
            )

            return EscalationResult(
                success=True,
                escalated_to_agent_id=delegation.to_agent_id,
                escalated_to_agent_slug=delegation.to_agent.slug if delegation.to_agent else None,
                escalated_to_role_slug=target_role,
                delegation_id=delegation.id,
            )
        except Exception as e:
            logger.error(f"Escalation failed: {e}")
            return EscalationResult(
                success=False,
                message=str(e),
            )

    def get_delegation(self, delegation_id: int) -> Optional[OrgDelegation]:
        """Get a delegation by ID."""
        return self.db.query(OrgDelegation).filter(OrgDelegation.id == delegation_id).first()

    def list_delegations(
        self,
        agent_id: Optional[int] = None,
        direction: str = "both",
        status: Optional[str] = None,
    ) -> List[OrgDelegation]:
        """List delegations for an agent."""
        query = self.db.query(OrgDelegation).filter(
            OrgDelegation.ecosystem_id == self.ecosystem_id
        )

        if agent_id:
            if direction == "from":
                query = query.filter(OrgDelegation.from_agent_id == agent_id)
            elif direction == "to":
                query = query.filter(OrgDelegation.to_agent_id == agent_id)
            else:
                query = query.filter(
                    or_(
                        OrgDelegation.from_agent_id == agent_id,
                        OrgDelegation.to_agent_id == agent_id,
                    )
                )

        if status:
            query = query.filter(OrgDelegation.status == status)

        return query.order_by(OrgDelegation.created_at.desc()).all()

    def update_delegation_status(
        self,
        delegation_id: int,
        status: str,
        result_summary: Optional[str] = None,
        result_data: Optional[Dict[str, Any]] = None,
        satisfaction_rating: Optional[float] = None,
    ) -> Optional[OrgDelegation]:
        """Update delegation status."""
        delegation = self.get_delegation(delegation_id)
        if not delegation:
            return None

        delegation.status = status
        if status == "completed":
            delegation.completed_at = datetime.now(timezone.utc)
        if result_summary:
            delegation.result_summary = result_summary
        if result_data:
            delegation.result_data = result_data
        if satisfaction_rating is not None:
            delegation.satisfaction_rating = satisfaction_rating

        self.db.commit()
        self.db.refresh(delegation)
        return delegation

    # ═══════════════════════════════════════════════════════════════
    # ORG STRUCTURE QUERIES
    # ═══════════════════════════════════════════════════════════════

    def get_org_chart(
        self,
        ecosystem_id: Optional[int] = None,
        include_platform_roles: bool = True,
    ) -> OrgChart:
        """
        Get the organizational structure for an ecosystem.

        Returns a tree structure of roles with assigned agents.
        """
        eco_id = ecosystem_id or self.ecosystem_id
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
        eco_name = ecosystem.name if ecosystem else "Unknown"

        # Get all installed roles
        installs = self.list_role_installs(eco_id)

        # Build role nodes
        role_nodes = []
        total_assignments = 0

        for install in installs:
            role = install.role
            if not include_platform_roles and role.scope == "platform":
                continue

            # Get agents for this role
            agents = self.get_role_agents(role.slug, ecosystem_id=eco_id)
            total_assignments += len(agents)

            role_nodes.append(OrgChartNode(
                role_slug=role.slug,
                role_display_name=role.display_name,
                scope=role.scope,
                temporal_layer=role.temporal_layer,
                category=role.category,
                agents=[a.to_dict() for a in agents],
                children=[],  # Could build hierarchy based on escalation chains
            ))

        return OrgChart(
            ecosystem_id=eco_id,
            ecosystem_name=eco_name,
            roles=role_nodes,
            total_roles=len(role_nodes),
            total_assignments=total_assignments,
        )

    def get_work_chart(
        self,
        ecosystem_id: Optional[int] = None,
        time_window: str = "week",
    ) -> WorkChart:
        """
        Get task-focused work chart (not hierarchy-focused).

        Shows who's doing what, active delegations, routing patterns.
        """
        eco_id = ecosystem_id or self.ecosystem_id

        # Get all role assignments for ecosystem
        assignments = self.db.query(OrgRoleAssignment).filter(
            OrgRoleAssignment.ecosystem_id == eco_id,
            OrgRoleAssignment.is_active == True,
        ).options(
            joinedload(OrgRoleAssignment.agent),
            joinedload(OrgRoleAssignment.role_install).joinedload(OrgRoleInstall.role),
        ).all()

        # Group by agent
        agent_data = {}
        for assignment in assignments:
            agent_id = assignment.agent_id
            if agent_id not in agent_data:
                agent_data[agent_id] = {
                    "agent": assignment.agent,
                    "roles": [],
                    "assignments_handled": 0,
                }
            role = assignment.role_install.role
            agent_data[agent_id]["roles"].append(role.slug)
            agent_data[agent_id]["assignments_handled"] += assignment.assignments_handled

        # Get active delegations
        delegations = self.db.query(OrgDelegation).filter(
            OrgDelegation.ecosystem_id == eco_id,
            OrgDelegation.status.in_(["pending", "accepted", "in_progress"]),
        ).all()

        delegation_from = {}
        delegation_to = {}
        for d in delegations:
            delegation_from[d.from_agent_id] = delegation_from.get(d.from_agent_id, 0) + 1
            delegation_to[d.to_agent_id] = delegation_to.get(d.to_agent_id, 0) + 1

        # Build entries
        entries = []
        for agent_id, data in agent_data.items():
            agent = data["agent"]
            entries.append(WorkChartEntry(
                agent_id=agent_id,
                agent_slug=agent.slug,
                agent_name=agent.name,
                roles=data["roles"],
                active_delegations_from=delegation_from.get(agent_id, 0),
                active_delegations_to=delegation_to.get(agent_id, 0),
                assignments_handled_week=data["assignments_handled"],
            ))

        return WorkChart(
            ecosystem_id=eco_id,
            time_window=time_window,
            entries=entries,
        )

    def _serialize_primary_assignee(
        self,
        assignment: Optional[OrgRoleAssignment],
    ) -> Optional[Dict[str, Any]]:
        """Return a normalized primary assignee payload for org projections."""
        if not assignment:
            return None
        if assignment.agent_id and assignment.agent:
            return {
                "type": "agent",
                "id": assignment.agent.id,
                "slug": assignment.agent.slug,
                "name": assignment.agent.name,
                "avatar_url": assignment.agent.avatar_url,
            }
        if assignment.user_id and assignment.user:
            display_name = (
                f"{assignment.user.first_name} {assignment.user.last_name}".strip()
                or assignment.user.username
                or assignment.user.email
            )
            return {
                "type": "user",
                "id": assignment.user.id,
                "slug": assignment.user.username or f"user-{assignment.user.id}",
                "name": display_name,
                "avatar_url": assignment.user.avatar_url,
            }
        return None

    def _build_coverage_summary(
        self,
        role_entries: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Compute shared summary counters from projected role entries."""
        total_roles = len(role_entries)
        filled_count = sum(1 for entry in role_entries if entry.get("filled"))
        understaffed_count = sum(1 for entry in role_entries if entry.get("status") == "understaffed")
        vacant_count = sum(1 for entry in role_entries if entry.get("status") == "vacant")
        covered_count = total_roles - vacant_count
        coverage_percentage = round((covered_count / total_roles * 100), 1) if total_roles else 0.0
        fill_percentage = round((filled_count / total_roles * 100), 1) if total_roles else 0.0
        return {
            "total_roles": total_roles,
            "filled_count": filled_count,
            "covered_count": covered_count,
            "understaffed_count": understaffed_count,
            "vacant_count": vacant_count,
            "coverage_percentage": coverage_percentage,
            "fill_percentage": fill_percentage,
        }

    def get_org_projection(
        self,
        ecosystem_id: Optional[int] = None,
        *,
        include_uninstalled_platform_roles: bool = True,
    ) -> Dict[str, Any]:
        """
        Build the canonical org projection for one ecosystem.

        Semantics:
        - filled: at least one active primary assignee
        - covered: at least one active assignee of any type
        - understaffed: active assignees exist, but no active primary assignee
        - vacant: no active assignees
        """
        eco_id = ecosystem_id or self.ecosystem_id
        if not eco_id:
            raise ValueError("ecosystem_id is required for org projection")

        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
        ecosystem_slug = ecosystem.slug if ecosystem else None

        installs = (
            self.db.query(OrgRoleInstall)
            .options(joinedload(OrgRoleInstall.role))
            .filter(
                OrgRoleInstall.ecosystem_id == eco_id,
                OrgRoleInstall.status == "active",
                OrgRoleInstall.team_id.is_(None),
            )
            .order_by(OrgRoleInstall.priority.desc(), OrgRoleInstall.id.asc())
            .all()
        )
        installs_by_role_id = {
            install.role_id: install
            for install in installs
            if install.role and install.role.is_active
        }

        role_pool: List[Tuple[OrgRole, Optional[OrgRoleInstall]]] = [
            (install.role, install)
            for install in installs
            if install.role and install.role.is_active
        ]

        if include_uninstalled_platform_roles:
            platform_roles = (
                self.db.query(OrgRole)
                .filter(
                    OrgRole.is_active == True,
                    OrgRole.is_system == True,
                    OrgRole.scope == "platform",
                )
                .order_by(OrgRole.display_name.asc())
                .all()
            )
            for role in platform_roles:
                if role.id not in installs_by_role_id:
                    role_pool.append((role, None))

        role_entries: List[Dict[str, Any]] = []
        for role, install in role_pool:
            assignments: List[OrgRoleAssignment] = []
            if install:
                assignments = (
                    self.db.query(OrgRoleAssignment)
                    .filter(
                        OrgRoleAssignment.role_install_id == install.id,
                        OrgRoleAssignment.is_active == True,
                    )
                    .options(
                        joinedload(OrgRoleAssignment.agent),
                        joinedload(OrgRoleAssignment.user),
                    )
                    .order_by(
                        desc(OrgRoleAssignment.assignment_type == "primary"),
                        OrgRoleAssignment.priority.desc(),
                        OrgRoleAssignment.id.asc(),
                    )
                    .all()
                )

            active_assignments = [assignment for assignment in assignments if assignment.is_available()]
            primary_assignments = [
                assignment for assignment in active_assignments if assignment.assignment_type == "primary"
            ]
            backup_assignments = [
                assignment for assignment in active_assignments if assignment.assignment_type == "backup"
            ]
            primary_assignment = primary_assignments[0] if primary_assignments else None

            if primary_assignments:
                status = "covered"
            elif active_assignments:
                status = "understaffed"
            else:
                status = "vacant"

            primary_assignee = self._serialize_primary_assignee(primary_assignment)
            primary_agent = None
            if primary_assignee and primary_assignee["type"] == "agent":
                primary_agent = {
                    "id": primary_assignee["id"],
                    "slug": primary_assignee["slug"],
                    "name": primary_assignee["name"],
                    "avatar_url": primary_assignee.get("avatar_url"),
                }

            role_entries.append(
                {
                    "id": role.id,
                    "slug": role.slug,
                    "display_name": role.display_name,
                    "description": role.description,
                    "scope": role.scope,
                    "temporal_layer": role.temporal_layer or "tactical",
                    "category": role.category,
                    "is_system": role.is_system,
                    "federated": role.federated,
                    "routing_config": {
                        "handles_inquiry_types": (role.routing_config or {}).get("handles_inquiry_types", []),
                    },
                    "installed": install is not None,
                    "install_status": install.status if install else None,
                    "status": status,
                    "filled": bool(primary_assignments),
                    "assigned_count": len(active_assignments),
                    "backup_count": len(backup_assignments),
                    "primary_assignee": primary_assignee,
                    "primary_agent": primary_agent,
                    "assignments": [assignment.to_dict() for assignment in active_assignments],
                }
            )

        layer_order = {"strategic": 0, "tactical": 1, "reactive": 2}
        role_entries.sort(
            key=lambda entry: (
                layer_order.get(entry.get("temporal_layer"), 99),
                entry.get("display_name") or entry.get("slug"),
            )
        )
        summary = self._build_coverage_summary(role_entries)
        return {
            "ecosystem_id": eco_id,
            "ecosystem_slug": ecosystem_slug,
            "roles": role_entries,
            "stats": summary,
            "timestamp": datetime.now(timezone.utc),
        }

    def get_platform_org_metrics(self) -> Dict[str, Any]:
        """Return platform-wide org metrics using the shared role semantics."""
        role_rows = (
            self.db.query(OrgRole)
            .filter(OrgRole.is_active == True)
            .all()
        )
        active_installs = (
            self.db.query(OrgRoleInstall)
            .filter(
                OrgRoleInstall.status == "active",
                OrgRoleInstall.team_id.is_(None),
            )
            .all()
        )
        install_ids = [install.id for install in active_installs]
        assignments = []
        if install_ids:
            assignments = (
                self.db.query(OrgRoleAssignment)
                .filter(
                    OrgRoleAssignment.role_install_id.in_(install_ids),
                    OrgRoleAssignment.is_active == True,
                )
                .options(
                    joinedload(OrgRoleAssignment.agent),
                    joinedload(OrgRoleAssignment.user),
                )
                .all()
            )
        assignments_by_install: Dict[int, List[OrgRoleAssignment]] = {}
        for assignment in assignments:
            assignments_by_install.setdefault(assignment.role_install_id, []).append(assignment)

        install_entries: List[Dict[str, Any]] = []
        for install in active_installs:
            install_assignments = [
                assignment
                for assignment in assignments_by_install.get(install.id, [])
                if assignment.is_available()
            ]
            has_primary = any(assignment.assignment_type == "primary" for assignment in install_assignments)
            if has_primary:
                status = "covered"
            elif install_assignments:
                status = "understaffed"
            else:
                status = "vacant"
            install_entries.append(
                {
                    "filled": has_primary,
                    "status": status,
                }
            )

        summary = self._build_coverage_summary(install_entries)
        return {
            "org_roles_total": len(role_rows),
            "org_roles_platform": sum(1 for role in role_rows if role.scope == "platform"),
            "org_roles_ecosystem": sum(1 for role in role_rows if role.scope == "ecosystem"),
            "org_roles_strategic": sum(1 for role in role_rows if role.temporal_layer == "strategic"),
            "org_roles_tactical": sum(1 for role in role_rows if role.temporal_layer == "tactical"),
            "org_roles_reactive": sum(1 for role in role_rows if role.temporal_layer == "reactive"),
            "org_role_installs": len(active_installs),
            "org_role_assignments": len(assignments),
            "org_agents_with_roles": len({assignment.agent_id for assignment in assignments if assignment.agent_id}),
            "org_primary_assignments": sum(
                1 for assignment in assignments if assignment.assignment_type == "primary"
            ),
            "org_backup_assignments": sum(
                1 for assignment in assignments if assignment.assignment_type == "backup"
            ),
            "org_filled_roles": summary["filled_count"],
            "org_covered_roles": summary["covered_count"],
            "org_understaffed_roles": summary["understaffed_count"],
            "org_vacant_roles": summary["vacant_count"],
            "org_coverage_percent": summary["coverage_percentage"],
            "org_fill_percent": summary["fill_percentage"],
            "org_active_delegations": sum(
                1
                for assignment in assignments
                if assignment.assignment_type == "delegate"
                and (
                    assignment.delegation_expires_at is None
                    or assignment.delegation_expires_at > datetime.now(timezone.utc)
                )
            ),
        }

    def get_role_coverage(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> CoverageReport:
        """
        Check which roles are filled, understaffed, or vacant.

        Includes both agent and user assignments in the coverage report.
        """
        projection = self.get_org_projection(ecosystem_id)
        entries = [
            CoverageEntry(
                role_slug=role["slug"],
                role_display_name=role["display_name"],
                temporal_layer=role["temporal_layer"],
                scope=role["scope"],
                required=bool(role["is_system"]),
                filled=bool(role["filled"]),
                assigned_count=int(role["assigned_count"]),
                agent_count=sum(
                    1 for assignment in role["assignments"] if assignment.get("assignee_type") == "agent"
                ),
                backup_count=int(role["backup_count"]),
                primary_agent_slug=(role.get("primary_agent") or {}).get("slug"),
                primary_assignee=role.get("primary_assignee"),
                primary_agent=role.get("primary_agent"),
                status=role["status"],
            )
            for role in projection["roles"]
        ]
        stats = projection["stats"]
        return CoverageReport(
            ecosystem_id=projection["ecosystem_id"],
            ecosystem_slug=projection.get("ecosystem_slug"),
            total_roles=stats["total_roles"],
            filled_count=stats["filled_count"],
            covered_count=stats["covered_count"],
            roles=entries,
            understaffed_count=stats["understaffed_count"],
            vacant_count=stats["vacant_count"],
            coverage_percentage=stats["coverage_percentage"],
            fill_percentage=stats["fill_percentage"],
            timestamp=projection.get("timestamp"),
        )

    # ═══════════════════════════════════════════════════════════════
    # AGENT ROLE QUERIES (Self-Service)
    # ═══════════════════════════════════════════════════════════════

    def get_agent_roles(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Get all roles assigned to an agent."""
        query = (
            self.db.query(OrgRoleAssignment)
            .options(
                joinedload(OrgRoleAssignment.role_install).joinedload(OrgRoleInstall.role)
            )
            .filter(
                OrgRoleAssignment.agent_id == agent_id,
                OrgRoleAssignment.is_active == True,
            )
        )

        if ecosystem_id:
            query = query.filter(OrgRoleAssignment.ecosystem_id == ecosystem_id)

        results = []
        for assignment in query.all():
            role = assignment.role_install.role
            results.append({
                "role_slug": role.slug,
                "role_display_name": role.display_name,
                "scope": role.scope,
                "temporal_layer": role.temporal_layer,
                "category": role.category,
                "assignment_type": assignment.assignment_type,
                "priority": assignment.priority,
                "is_available": assignment.is_available(),
                "assignments_handled": assignment.assignments_handled,
            })

        return results

    def set_role_availability(
        self,
        agent_id: int,
        role_slug: str,
        available: bool,
        reason: Optional[str] = None,
        until: Optional[datetime] = None,
    ) -> bool:
        """Set availability for a specific role assignment."""
        # Find the assignment
        assignment = (
            self.db.query(OrgRoleAssignment)
            .join(OrgRoleInstall)
            .join(OrgRole)
            .filter(
                OrgRoleAssignment.agent_id == agent_id,
                OrgRole.slug == role_slug,
                OrgRoleAssignment.is_active == True,
            )
            .first()
        )

        if not assignment:
            return False

        assignment.is_active = available
        if not available and until:
            # Store unavailability end time in delegation_expires_at
            assignment.delegation_expires_at = until
            assignment.delegation_reason = reason

        self.db.commit()
        return True

    # ═══════════════════════════════════════════════════════════════
    # FRONTEND SLOT RESOLUTION
    # ═══════════════════════════════════════════════════════════════

    def get_frontend_slot_agent(
        self,
        slot_name: str,
        ecosystem_id: Optional[int] = None,
    ) -> Optional[FrontendSlotAgent]:
        """
        Resolve the agent for a frontend display slot.

        Resolution order:
        1. Direct agent_id override on slot
        2. Role-based lookup (role_slug -> get_role_agent)
        3. Fallback agent if configured
        4. Ecosystem primary_agent (if fallback_to_primary=True)

        Args:
            slot_name: Name of the frontend slot (hero, support, etc.)
            ecosystem_id: Ecosystem to resolve for (defaults to self.ecosystem_id)

        Returns:
            FrontendSlotAgent with resolved agent info, or None if unfilled
        """
        eco_id = ecosystem_id or self.ecosystem_id
        if not eco_id:
            logger.warning("No ecosystem_id provided for frontend slot resolution")
            return None

        # Get slot configuration
        slot = self.db.query(EcosystemFrontendSlot).filter(
            EcosystemFrontendSlot.ecosystem_id == eco_id,
            EcosystemFrontendSlot.slot_name == slot_name,
            EcosystemFrontendSlot.is_active == True,
        ).first()

        # Get ecosystem for fallback
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
        if not ecosystem:
            return None

        resolved_agent = None
        resolved_via = None
        resolved_role = None
        slot_config = {}

        if slot:
            slot_config = slot.config or {}

            # 1. Direct agent override
            if slot.agent_id:
                resolved_agent = self.db.query(Agent).filter(
                    Agent.id == slot.agent_id,
                    Agent.enabled == True,
                ).first()
                if resolved_agent:
                    resolved_via = "direct"

            # 2. Role-based lookup
            if not resolved_agent and slot.role_slug:
                role_agent = self.get_role_agent(slot.role_slug, eco_id)
                if role_agent:
                    # get_role_agent returns Agent directly, not a dict
                    resolved_agent = role_agent
                    resolved_via = "role"
                    resolved_role = slot.role_slug

            # 3. Specific fallback agent
            if not resolved_agent and slot.fallback_agent_id:
                resolved_agent = self.db.query(Agent).filter(
                    Agent.id == slot.fallback_agent_id,
                    Agent.enabled == True,
                ).first()
                if resolved_agent:
                    resolved_via = "fallback"

            # 4. Ecosystem primary (if enabled)
            if not resolved_agent and slot.fallback_to_primary and ecosystem.primary_agent_id:
                resolved_agent = self.db.query(Agent).filter(
                    Agent.id == ecosystem.primary_agent_id,
                    Agent.enabled == True,
                ).first()
                if resolved_agent:
                    resolved_via = "primary"
        else:
            # No slot config - use ecosystem primary if no explicit slot exists
            if ecosystem.primary_agent_id:
                resolved_agent = self.db.query(Agent).filter(
                    Agent.id == ecosystem.primary_agent_id,
                    Agent.enabled == True,
                ).first()
                if resolved_agent:
                    resolved_via = "primary"

        if not resolved_agent:
            return None

        return FrontendSlotAgent(
            agent_id=resolved_agent.id,
            agent_slug=resolved_agent.slug,
            agent_name=resolved_agent.name,
            agent_email=resolved_agent.email,
            avatar_url=resolved_agent.avatar_url,
            persona=resolved_agent.persona,
            resolved_via=resolved_via,
            role_slug=resolved_role,
            slot_config=slot_config,
        )

    def get_all_frontend_slots(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> EcosystemFrontendSlotsResponse:
        """
        Get all configured frontend slots with resolved agents.

        Returns a map of slot names to resolved agents for the ecosystem.
        Includes both explicitly configured slots and default slot names.

        Args:
            ecosystem_id: Ecosystem to resolve for (defaults to self.ecosystem_id)

        Returns:
            EcosystemFrontendSlotsResponse with slot->agent mapping
        """
        eco_id = ecosystem_id or self.ecosystem_id
        if not eco_id:
            logger.warning("No ecosystem_id provided for frontend slots")
            return EcosystemFrontendSlotsResponse(
                ecosystem_id=0,
                ecosystem_slug="unknown",
                slots={},
            )

        # Get ecosystem
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
        if not ecosystem:
            return EcosystemFrontendSlotsResponse(
                ecosystem_id=eco_id,
                ecosystem_slug="unknown",
                slots={},
            )

        # Get all configured slots for this ecosystem
        configured_slots = self.db.query(EcosystemFrontendSlot).filter(
            EcosystemFrontendSlot.ecosystem_id == eco_id,
            EcosystemFrontendSlot.is_active == True,
        ).all()

        # Default slot names to always include
        default_slots = {"hero", "support", "social", "analyst", "creative", "greeter"}

        # Collect all slot names
        all_slot_names = default_slots.union({s.slot_name for s in configured_slots})

        # Resolve each slot
        slots = {}
        for slot_name in all_slot_names:
            agent = self.get_frontend_slot_agent(slot_name, eco_id)
            slots[slot_name] = agent

        return EcosystemFrontendSlotsResponse(
            ecosystem_id=eco_id,
            ecosystem_slug=ecosystem.slug,
            slots=slots,
        )

    def configure_frontend_slot_from_role(
        self,
        slot_name: str,
        role_slug: str,
        ecosystem_id: Optional[int] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> EcosystemFrontendSlot:
        """
        Configure a frontend slot to use a specific role.

        Convenience method for setting up slot->role mappings.

        Args:
            slot_name: Name of the frontend slot
            role_slug: Role to use for this slot
            ecosystem_id: Ecosystem to configure
            config: Optional slot display config

        Returns:
            Created or updated EcosystemFrontendSlot
        """
        eco_id = ecosystem_id or self.ecosystem_id
        if not eco_id:
            raise ValueError("ecosystem_id is required")

        # Check if slot exists
        existing = self.db.query(EcosystemFrontendSlot).filter(
            EcosystemFrontendSlot.ecosystem_id == eco_id,
            EcosystemFrontendSlot.slot_name == slot_name,
        ).first()

        if existing:
            existing.role_slug = role_slug
            existing.config = config or existing.config
            self.db.commit()
            self.db.refresh(existing)
            return existing

        # Create new slot
        slot = EcosystemFrontendSlot(
            ecosystem_id=eco_id,
            slot_name=slot_name,
            role_slug=role_slug,
            fallback_to_primary=True,
            config=config or {},
            is_active=True,
        )
        self.db.add(slot)
        self.db.commit()
        self.db.refresh(slot)

        return slot

    # ═══════════════════════════════════════════════════════════════
    # TEAM MANAGEMENT
    # ═══════════════════════════════════════════════════════════════

    def list_teams(
        self,
        team_type: Optional[str] = None,
        parent_team_slug: Optional[str] = None,
        include_inactive: bool = False,
    ) -> List[Team]:
        """
        List teams in the ecosystem.

        Args:
            team_type: Filter by team type (team, department)
            parent_team_slug: Filter to children of this team
            include_inactive: Include inactive teams

        Returns:
            List of Team objects
        """
        query = self.db.query(Team).filter(Team.ecosystem_id == self.ecosystem_id)

        if team_type and team_type != "all":
            query = query.filter(Team.team_type == team_type)

        if parent_team_slug:
            parent = self.db.query(Team).filter(
                Team.ecosystem_id == self.ecosystem_id,
                Team.slug == parent_team_slug,
            ).first()
            if parent:
                query = query.filter(Team.parent_team_id == parent.id)
            else:
                return []

        if not include_inactive:
            query = query.filter(Team.is_active == True)

        return query.order_by(Team.display_name).all()

    def get_team(self, team_slug: str) -> Optional[Team]:
        """Get a team by slug."""
        return self.db.query(Team).filter(
            Team.ecosystem_id == self.ecosystem_id,
            Team.slug == team_slug,
        ).first()

    def get_team_by_id(self, team_id: int) -> Optional[Team]:
        """Get a team by ID."""
        return self.db.query(Team).filter(
            Team.id == team_id,
            Team.ecosystem_id == self.ecosystem_id,
        ).first()

    def create_team(
        self,
        slug: str,
        display_name: str,
        team_type: str = "team",
        description: Optional[str] = None,
        parent_team_slug: Optional[str] = None,
        authority_config: Optional[Dict[str, Any]] = None,
        settings: Optional[Dict[str, Any]] = None,
    ) -> Team:
        """
        Create a new team.

        Args:
            slug: Unique identifier within ecosystem
            display_name: Display name
            team_type: "team" or "department"
            description: Optional description
            parent_team_slug: Parent team slug for hierarchy
            authority_config: Authority configuration
            settings: Team settings

        Returns:
            Created Team
        """
        parent_team_id = None
        if parent_team_slug:
            parent = self.get_team(parent_team_slug)
            if parent:
                parent_team_id = parent.id

        team = Team(
            slug=slug,
            display_name=display_name,
            description=description,
            ecosystem_id=self.ecosystem_id,
            parent_team_id=parent_team_id,
            team_type=team_type,
            authority_config=authority_config or {},
            settings=settings or {},
            is_active=True,
        )
        self.db.add(team)
        self.db.commit()
        self.db.refresh(team)

        logger.info(f"Created team: {slug} (type={team_type})")
        return team

    def update_team(
        self,
        team_id: int,
        **updates,
    ) -> Optional[Team]:
        """
        Update a team.

        Args:
            team_id: Team ID
            **updates: Fields to update

        Returns:
            Updated Team or None if not found
        """
        team = self.get_team_by_id(team_id)
        if not team:
            return None

        # Handle parent_team_slug -> parent_team_id conversion
        if "parent_team_slug" in updates:
            parent_slug = updates.pop("parent_team_slug")
            if parent_slug:
                parent = self.get_team(parent_slug)
                updates["parent_team_id"] = parent.id if parent else None
            else:
                updates["parent_team_id"] = None

        for key, value in updates.items():
            if value is not None and hasattr(team, key):
                setattr(team, key, value)

        self.db.commit()
        self.db.refresh(team)

        logger.info(f"Updated team: {team.slug}")
        return team

    def delete_team(self, team_id: int) -> bool:
        """
        Soft-delete a team by setting is_active=False.

        Args:
            team_id: Team ID

        Returns:
            True if deleted, False if not found
        """
        team = self.get_team_by_id(team_id)
        if not team:
            return False

        team.is_active = False
        self.db.commit()

        logger.info(f"Soft-deleted team: {team.slug}")
        return True

    def get_team_members(
        self,
        team_slug: str,
        include_inactive: bool = False,
    ) -> List[TeamMembership]:
        """
        Get all members of a team.

        Args:
            team_slug: Team slug
            include_inactive: Include inactive memberships

        Returns:
            List of TeamMembership objects
        """
        team = self.get_team(team_slug)
        if not team:
            return []

        query = self.db.query(TeamMembership).filter(
            TeamMembership.team_id == team.id,
        )

        if not include_inactive:
            query = query.filter(TeamMembership.is_active == True)

        return query.order_by(
            # Lead first, then members, then observers
            TeamMembership.membership_role.desc(),
            TeamMembership.joined_at,
        ).all()

    def add_team_member(
        self,
        team_slug: str,
        agent_slug: Optional[str] = None,
        user_email: Optional[str] = None,
        membership_role: str = "member",
    ) -> Optional[TeamMembership]:
        """
        Add a member to a team.

        Args:
            team_slug: Team slug
            agent_slug: Agent slug (mutually exclusive with user_email)
            user_email: User email (mutually exclusive with agent_slug)
            membership_role: "lead", "member", or "observer"

        Returns:
            Created TeamMembership or None if invalid
        """
        if not agent_slug and not user_email:
            logger.warning("add_team_member requires agent_slug or user_email")
            return None

        team = self.get_team(team_slug)
        if not team:
            logger.warning(f"Team not found: {team_slug}")
            return None

        agent_id = None
        user_id = None

        if agent_slug:
            agent = self.db.query(Agent).filter(
                Agent.slug == agent_slug,
                Agent.ecosystem_id == self.ecosystem_id,
            ).first()
            if not agent:
                logger.warning(f"Agent not found: {agent_slug}")
                return None
            agent_id = agent.id
        else:
            user = self.db.query(User).filter(User.email == user_email).first()
            if not user:
                logger.warning(f"User not found: {user_email}")
                return None
            user_id = user.id

        # Check for existing membership
        existing_query = self.db.query(TeamMembership).filter(
            TeamMembership.team_id == team.id,
        )
        if agent_id:
            existing_query = existing_query.filter(TeamMembership.agent_id == agent_id)
        else:
            existing_query = existing_query.filter(TeamMembership.user_id == user_id)

        existing = existing_query.first()
        if existing:
            logger.info(f"Membership already exists, updating role")
            existing.membership_role = membership_role
            existing.is_active = True
            self.db.commit()
            self.db.refresh(existing)
            return existing

        membership = TeamMembership(
            team_id=team.id,
            agent_id=agent_id,
            user_id=user_id,
            membership_role=membership_role,
            is_active=True,
        )
        self.db.add(membership)
        self.db.commit()
        self.db.refresh(membership)

        member_name = agent_slug or user_email
        logger.info(f"Added {member_name} to team {team_slug} as {membership_role}")
        return membership

    def update_team_membership(
        self,
        membership_id: int,
        membership_role: Optional[str] = None,
        is_active: Optional[bool] = None,
    ) -> Optional[TeamMembership]:
        """
        Update a team membership.

        Args:
            membership_id: Membership ID
            membership_role: New role
            is_active: Active status

        Returns:
            Updated TeamMembership or None
        """
        membership = self.db.query(TeamMembership).filter(
            TeamMembership.id == membership_id,
        ).first()

        if not membership:
            return None

        # Verify team belongs to this ecosystem
        team = self.get_team_by_id(membership.team_id)
        if not team:
            return None

        if membership_role is not None:
            membership.membership_role = membership_role
        if is_active is not None:
            membership.is_active = is_active

        self.db.commit()
        self.db.refresh(membership)

        return membership

    def remove_team_member(self, membership_id: int) -> bool:
        """
        Remove a member from a team (soft delete).

        Args:
            membership_id: Membership ID

        Returns:
            True if removed, False if not found
        """
        membership = self.db.query(TeamMembership).filter(
            TeamMembership.id == membership_id,
        ).first()

        if not membership:
            return False

        # Verify team belongs to this ecosystem
        team = self.get_team_by_id(membership.team_id)
        if not team:
            return False

        membership.is_active = False
        self.db.commit()

        return True

    def get_team_hierarchy(self) -> TeamHierarchy:
        """
        Get the full team hierarchy tree for the ecosystem.

        Returns:
            TeamHierarchy with nested structure
        """
        teams = self.list_teams(include_inactive=False)
        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.id == self.ecosystem_id
        ).first()

        # Build lookup maps
        team_by_id = {t.id: t for t in teams}
        children_by_parent = {}
        root_teams = []

        for team in teams:
            if team.parent_team_id:
                if team.parent_team_id not in children_by_parent:
                    children_by_parent[team.parent_team_id] = []
                children_by_parent[team.parent_team_id].append(team)
            else:
                root_teams.append(team)

        def build_node(team: Team) -> TeamHierarchyNode:
            lead = team.get_lead()
            lead_slug = None
            if lead and lead.agent:
                lead_slug = lead.agent.slug

            children = children_by_parent.get(team.id, [])
            child_nodes = [build_node(c) for c in children]

            return TeamHierarchyNode(
                id=team.id,
                slug=team.slug,
                display_name=team.display_name,
                team_type=team.team_type,
                member_count=team.member_count,
                lead_agent_slug=lead_slug,
                children=child_nodes,
            )

        root_nodes = [build_node(t) for t in root_teams]
        total_teams = sum(1 for t in teams if t.team_type == "team")
        total_depts = sum(1 for t in teams if t.team_type == "department")

        return TeamHierarchy(
            ecosystem_id=self.ecosystem_id,
            ecosystem_slug=ecosystem.slug if ecosystem else "",
            teams=root_nodes,
            total_teams=total_teams,
            total_departments=total_depts,
        )

    def get_team_children(self, team_slug: str) -> List[Team]:
        """
        Get direct child teams of a team.

        Args:
            team_slug: Parent team slug

        Returns:
            List of child Team objects
        """
        parent = self.get_team(team_slug)
        if not parent:
            return []

        return self.db.query(Team).filter(
            Team.parent_team_id == parent.id,
            Team.is_active == True,
        ).order_by(Team.display_name).all()

    def get_team_ancestors(self, team_slug: str) -> List[Team]:
        """
        Get parent chain (ancestors) of a team for breadcrumbs.

        Args:
            team_slug: Team slug

        Returns:
            List of Team objects from root to immediate parent
        """
        team = self.get_team(team_slug)
        if not team:
            return []

        ancestors = []
        current = team
        seen_ids = {current.id}  # Prevent infinite loops

        while current.parent_team_id:
            parent = self.get_team_by_id(current.parent_team_id)
            if not parent or parent.id in seen_ids:
                break
            ancestors.insert(0, parent)
            seen_ids.add(parent.id)
            current = parent

        return ancestors

    def get_agent_teams(self, agent_id: int) -> List[Team]:
        """
        Get teams an agent belongs to.

        Args:
            agent_id: Agent ID

        Returns:
            List of Team objects
        """
        memberships = self.db.query(TeamMembership).filter(
            TeamMembership.agent_id == agent_id,
            TeamMembership.is_active == True,
        ).all()

        team_ids = [m.team_id for m in memberships]
        if not team_ids:
            return []

        return self.db.query(Team).filter(
            Team.id.in_(team_ids),
            Team.ecosystem_id == self.ecosystem_id,
            Team.is_active == True,
        ).order_by(Team.display_name).all()

    def get_my_teams(self, agent_id: Optional[int] = None, user_id: Optional[int] = None) -> List[Team]:
        """
        Get teams the current agent or user belongs to.

        Args:
            agent_id: Agent ID (if known)
            user_id: User ID (if known)

        Returns:
            List of Team objects
        """
        if agent_id:
            return self.get_agent_teams(agent_id)

        if user_id:
            memberships = self.db.query(TeamMembership).filter(
                TeamMembership.user_id == user_id,
                TeamMembership.is_active == True,
            ).all()

            team_ids = [m.team_id for m in memberships]
            if not team_ids:
                return []

            return self.db.query(Team).filter(
                Team.id.in_(team_ids),
                Team.ecosystem_id == self.ecosystem_id,
                Team.is_active == True,
            ).order_by(Team.display_name).all()

        return []

    def route_to_team(
        self,
        team_slug: str,
        task_description: str,
        routing_mode: str = "lead",
    ) -> TeamRoutingResult:
        """
        Route a task to a team and select target agent.

        Args:
            team_slug: Target team slug
            task_description: Description of the task
            routing_mode: How to select agent: "lead", "round_robin", "least_busy"

        Returns:
            TeamRoutingResult with selected agent
        """
        team = self.get_team(team_slug)
        if not team:
            return TeamRoutingResult(
                success=False,
                team_slug=team_slug,
                team_display_name="",
                routing_mode=routing_mode,
                message=f"Team not found: {team_slug}",
            )

        members = self.get_team_members(team_slug)
        if not members:
            return TeamRoutingResult(
                success=False,
                team_slug=team_slug,
                team_display_name=team.display_name,
                routing_mode=routing_mode,
                message="Team has no active members",
            )

        # Filter to agent members only (not user members)
        agent_members = [m for m in members if m.agent_id]
        if not agent_members:
            return TeamRoutingResult(
                success=False,
                team_slug=team_slug,
                team_display_name=team.display_name,
                routing_mode=routing_mode,
                message="Team has no agent members",
            )

        target_member = None

        if routing_mode == "lead":
            # Find team lead
            leads = [m for m in agent_members if m.membership_role == "lead"]
            target_member = leads[0] if leads else agent_members[0]

        elif routing_mode == "round_robin":
            # Simple round-robin: pick based on least recent join (oldest first)
            sorted_members = sorted(agent_members, key=lambda m: m.joined_at or datetime.min)
            target_member = sorted_members[0]

        elif routing_mode == "least_busy":
            # NOTE: Workload-based routing not yet implemented.
            # Falls back to lead mode behavior for now.
            # Future enhancement: integrate with delegation tracking to count active tasks.
            leads = [m for m in agent_members if m.membership_role == "lead"]
            target_member = leads[0] if leads else agent_members[0]

        else:
            # Default to first member
            target_member = agent_members[0]

        if not target_member or not target_member.agent:
            return TeamRoutingResult(
                success=False,
                team_slug=team_slug,
                team_display_name=team.display_name,
                routing_mode=routing_mode,
                message="Could not select target agent",
            )

        return TeamRoutingResult(
            success=True,
            team_slug=team_slug,
            team_display_name=team.display_name,
            target_agent_id=target_member.agent.id,
            target_agent_slug=target_member.agent.slug,
            target_agent_name=target_member.agent.name,
            routing_mode=routing_mode,
            message=f"Routed to {target_member.agent.name} via {routing_mode}",
        )
