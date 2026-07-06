# modules/permissions/visibility.py
"""
Visibility and permission checking for community of communities.

Implements hierarchical permission resolution:
1. Owner → Full access
2. Admin → Edit + manage permissions
3. Member → View + interact within ecosystem
4. Authenticated User → Rate-limited public access
5. Anonymous Visitor → Rate-limited public access (stricter)
"""

from typing import Optional, Dict, Any
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session

from modules.models import (
    Ecosystem, Agent, Conversation, User, UserEcosystemMembership,
    PublicInteractionLimit
)
from modules.constants import UserEcosystemRole


# ---------------------------------------------------------------------------
# Visibility configuration defaults
# ---------------------------------------------------------------------------

ECOSYSTEM_VISIBILITY_DEFAULTS: Dict[str, Any] = {
    "show_agents": True,
    "show_activity_metrics": False,
    "show_cost_metrics": False,
    "show_creation_date": True,
    "show_member_count": False,
    "anonymize_users": True,
}

ECOSYSTEM_INTERACTION_DEFAULTS: Dict[str, Any] = {
    "unlisted_interaction": False,
}

AGENT_VISIBILITY_DEFAULTS: Dict[str, Any] = {
    "show_capabilities": False,
    "show_tools": False,
    "show_model_details": False,
    "show_performance_metrics": False,
}

AGENT_INTERACTION_DEFAULTS: Dict[str, Any] = {
    "anonymous_chat_allowed": True,
}

CONVERSATION_VISIBILITY_DEFAULTS: Dict[str, Any] = {
    "show_participants": False,
    "anonymize_participants": True,
}


@dataclass
class PermissionSet:
    """Represents what a viewer can do with a resource."""
    view: bool = False
    interact: bool = False
    edit: bool = False
    delete: bool = False
    manage_permissions: bool = False
    fork: bool = False
    rate: bool = False
    limited: bool = False
    rate_limited: bool = False
    
    @classmethod
    def none(cls):
        """No permissions."""
        return cls()
    
    @classmethod
    def all(cls):
        """Full permissions (owner)."""
        return cls(
            view=True, interact=True, edit=True, 
            delete=True, manage_permissions=True, 
            fork=True, rate=True
        )
    
    @classmethod
    def intersect(cls, perm1: 'PermissionSet', perm2: 'PermissionSet') -> 'PermissionSet':
        """Return intersection of two permission sets (most restrictive)."""
        return cls(
            view=perm1.view and perm2.view,
            interact=perm1.interact and perm2.interact,
            edit=perm1.edit and perm2.edit,
            delete=perm1.delete and perm2.delete,
            manage_permissions=perm1.manage_permissions and perm2.manage_permissions,
            fork=perm1.fork and perm2.fork,
            rate=perm1.rate and perm2.rate,
            limited=perm1.limited or perm2.limited,
            rate_limited=perm1.rate_limited or perm2.rate_limited
        )


class VisibilityChecker:
    """
    Checks visibility and permissions for resources.
    
    Usage:
        checker = VisibilityChecker(db)
        perms = checker.check_ecosystem_access(ecosystem, viewer, ip_address)
        if perms.view:
            # Show ecosystem
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    # ------------------------------------------------------------------
    # Configuration helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _merge_config(config: Optional[Dict[str, Any]], defaults: Dict[str, Any]) -> Dict[str, Any]:
        """Return config with sensible defaults applied."""
        merged = defaults.copy()
        if isinstance(config, dict):
            for key, value in config.items():
                if value is not None:
                    merged[key] = value
        return merged
    
    def check_ecosystem_access(
        self, 
        ecosystem: Ecosystem, 
        viewer: Optional[User] = None,
        ip_address: Optional[str] = None
    ) -> PermissionSet:
        """
        Check what access a viewer has to an ecosystem.
        
        Args:
            ecosystem: The ecosystem to check access for
            viewer: The user viewing (None if anonymous)
            ip_address: IP address for rate limiting (required if viewer is None)
        
        Returns:
            PermissionSet with allowed actions
        """
        
        interaction_config = self._merge_config(ecosystem.interaction_config, ECOSYSTEM_INTERACTION_DEFAULTS)

        # Owner check (check if user is an owner/admin of the ecosystem)
        if viewer and self._is_ecosystem_owner_or_admin(ecosystem, viewer):
            return PermissionSet.all()
        
        # Member check
        if viewer and self._is_ecosystem_member(ecosystem, viewer):
            return PermissionSet(
                view=True,
                interact=True,
                edit=False,
                fork=ecosystem.fork_enabled,
                rate=True
            )
        
        # Public visibility checks
        if ecosystem.visibility == 'private':
            return PermissionSet.none()
        
        elif ecosystem.visibility == 'unlisted':
            # Accessible via direct link
            return PermissionSet(
                view=True,
                interact=interaction_config.get('unlisted_interaction', False),
                fork=ecosystem.fork_enabled
            )
        
        elif ecosystem.visibility == 'read-only':
            return PermissionSet(
                view=True,
                interact=False,
                fork=ecosystem.fork_enabled,
                rate=True
            )
        
        elif ecosystem.visibility in ('interactive', 'community'):
            # Check rate limits for public interaction
            identifier = str(viewer.id) if viewer else ip_address
            if identifier and self._check_rate_limit(identifier, 'ecosystem_view', ecosystem.id):
                return PermissionSet(
                    view=True,
                    interact=True,
                    fork=ecosystem.fork_enabled,
                    rate=True,
                    limited=True
                )
            else:
                return PermissionSet(
                    view=True,
                    interact=False,
                    rate_limited=True
                )
        
        elif ecosystem.visibility == 'template':
            # Templates encourage forking
            return PermissionSet(
                view=True,
                interact=True,  # Demo mode
                fork=True,
                rate=False  # No rate limits for templates
            )
        
        elif ecosystem.visibility == 'deprecated':
            # Historical, view-only
            return PermissionSet(
                view=True,
                interact=False,
                fork=False
            )
        
        return PermissionSet.none()
    
    def check_agent_access(
        self,
        agent: Agent,
        viewer: Optional[User] = None,
        ip_address: Optional[str] = None
    ) -> PermissionSet:
        """
        Check agent access, considering both agent and ecosystem permissions.
        
        Agent visibility can override ecosystem visibility, but child can't be 
        more visible than parent.
        """
        
        # Get ecosystem permissions first
        ecosystem = agent.ecosystem
        if not ecosystem:
            # System agents without ecosystem - check visibility directly
            if agent.visibility == 'private':
                return PermissionSet.none()
            # System agents can be public if explicitly set
            return self._resolve_agent_visibility(agent, viewer, ip_address)
        
        ecosystem_perms = self.check_ecosystem_access(ecosystem, viewer, ip_address)
        
        # If agent inherits visibility, return ecosystem permissions
        if agent.visibility == 'inherit':
            # But respect agent-specific settings
            interaction_config = self._merge_config(agent.interaction_config, AGENT_INTERACTION_DEFAULTS)
            if agent.chat_enabled and ecosystem_perms.interact:
                identifier = str(viewer.id) if viewer else ip_address
                if viewer is None and not interaction_config.get("anonymous_chat_allowed", True):
                    return PermissionSet(
                        view=ecosystem_perms.view,
                        interact=False,
                        rate_limited=True
                    )
                if identifier and not self._check_rate_limit(identifier, 'agent_chat', agent.id):
                    # Rate limited for agent chat specifically
                    return PermissionSet(
                        view=ecosystem_perms.view,
                        interact=False,
                        rate_limited=True
                    )
            return ecosystem_perms
        
        # Agent has custom visibility - resolve it
        agent_perms = self._resolve_agent_visibility(agent, viewer, ip_address)
        
        # Return intersection (most restrictive)
        return PermissionSet.intersect(ecosystem_perms, agent_perms)
    
    def check_conversation_access(
        self,
        conversation: Conversation,
        viewer: Optional[User] = None,
        ip_address: Optional[str] = None,
        share_token: Optional[str] = None,
        share_password: Optional[str] = None
    ) -> PermissionSet:
        """
        Check conversation access.
        
        Conversations are most sensitive - default to private.
        Can be shared via token.
        """
        
        # Owner check
        if viewer and conversation.created_by_user_id == viewer.id:
            return PermissionSet.all()
        
        # Share token check — hash the presented raw token and compare to the stored hash.
        from modules.security.token_security import verify_token
        if share_token and verify_token(share_token, conversation.share_link_token_hash or ""):
            # Verify token hasn't expired
            if conversation.share_link_expires_at:
                if datetime.now(timezone.utc) > conversation.share_link_expires_at:
                    return PermissionSet.none()

            # Check password if set
            if conversation.share_link_password_hash:
                if not share_password:
                    # Password required but not provided
                    return PermissionSet.none()
                from modules.security.passwords import verify_password
                if not verify_password(share_password, conversation.share_link_password_hash):
                    # Password doesn't match
                    return PermissionSet.none()

            return PermissionSet(
                view=True,
                interact=False,  # Shared conversations are view-only
                fork=False
            )
        
        # Ecosystem member check
        if viewer and conversation.ecosystem_id:
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == conversation.ecosystem_id).first()
            if ecosystem and self._is_ecosystem_member(ecosystem, viewer):
                if conversation.visibility in ('ecosystem_members', 'unlisted', 'authenticated', 'public'):
                    return PermissionSet(view=True, interact=False)
        
        # Public visibility
        if conversation.visibility == 'public':
            # Check rate limits
            identifier = str(viewer.id) if viewer else ip_address
            if identifier and self._check_rate_limit(identifier, 'conversation_view', conversation.id):
                return PermissionSet(view=True, interact=False, limited=True)
            else:
                return PermissionSet(view=True, interact=False, rate_limited=True)
        
        elif conversation.visibility == 'authenticated' and viewer:
            return PermissionSet(view=True, interact=False)
        
        return PermissionSet.none()
    
    def _resolve_agent_visibility(
        self,
        agent: Agent,
        viewer: Optional[User],
        ip_address: Optional[str]
    ) -> PermissionSet:
        """Resolve agent-specific visibility settings."""
        interaction_config = self._merge_config(agent.interaction_config, AGENT_INTERACTION_DEFAULTS)
        
        if agent.visibility == 'private':
            return PermissionSet.none()
        
        elif agent.visibility == 'unlisted':
            return PermissionSet(
                view=True,
                interact=agent.chat_enabled,
                fork=agent.fork_enabled
            )
        
        elif agent.visibility == 'read-only':
            return PermissionSet(
                view=True,
                interact=False,
                fork=agent.fork_enabled,
                rate=True
            )
        
        elif agent.visibility in ('interactive', 'community'):
            identifier = str(viewer.id) if viewer else ip_address
            
            # Check agent chat rate limit if chat is enabled
            if agent.chat_enabled:
                # Enforce anonymous chat config
                if viewer is None and not interaction_config.get("anonymous_chat_allowed", True):
                    return PermissionSet(
                        view=True,
                        interact=False,
                        fork=agent.fork_enabled,
                        rate_limited=True
                    )
                if identifier and self._check_rate_limit(identifier, 'agent_chat', agent.id):
                    return PermissionSet(
                        view=True,
                        interact=True,
                        fork=agent.fork_enabled,
                        rate=True,
                        limited=True
                    )
                else:
                    return PermissionSet(
                        view=True,
                        interact=False,
                        rate_limited=True
                    )
            else:
                return PermissionSet(
                    view=True,
                    interact=False,
                    fork=agent.fork_enabled,
                    rate=True
                )
        
        return PermissionSet.none()
    
    def _is_ecosystem_owner_or_admin(self, ecosystem: Ecosystem, user: User) -> bool:
        """Check if user is owner or admin of ecosystem."""
        # Check if user is superuser (has access to everything)
        if user.is_superuser:
            return True
        
        # Check ecosystem membership for owner or admin role
        membership = self.db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.ecosystem_id == ecosystem.id,
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
        ).first()
        return membership is not None
    
    def _is_ecosystem_member(self, ecosystem: Ecosystem, user: User) -> bool:
        """Check if user is a member of the ecosystem (any role)."""
        membership = self.db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.ecosystem_id == ecosystem.id,
            UserEcosystemMembership.user_id == user.id
        ).first()
        return membership is not None
    
    def _check_rate_limit(
        self, 
        identifier: str, 
        resource_type: str, 
        resource_id: int
    ) -> bool:
        """Peek rate limit without incrementing."""
        from modules.services.public_rate_limit_service import (
            PublicRateLimitService,
            canonicalize_legacy_identifier,
        )
        limits = {
            'ecosystem_view': 100,
            'agent_chat': 10,
            'conversation_view': 50
        }
        limit = limits.get(resource_type, 10)
        canonical, id_type = canonicalize_legacy_identifier(identifier, None)
        svc = PublicRateLimitService(self.db)
        status = svc.peek_limit(
            identifier=canonical,
            identifier_type=id_type,
            resource_type=resource_type,
            resource_id=resource_id,
            limit_hour=limit,
        )
        return status.within_limit
    
    def sanitize_for_public(self, resource, resource_type: str, perms: PermissionSet) -> dict:
        """
        Remove sensitive data from resource based on permissions.
        
        Args:
            resource: Ecosystem, Agent, or Conversation object
            resource_type: 'ecosystem', 'agent', or 'conversation'
            perms: PermissionSet for the viewer
        
        Returns:
            Sanitized dictionary safe for public view
        """
        if not perms.view:
            return {}
        
        if resource_type == 'ecosystem':
            return self._sanitize_ecosystem(resource, perms)
        elif resource_type == 'agent':
            return self._sanitize_agent(resource, perms)
        elif resource_type == 'conversation':
            return self._sanitize_conversation(resource, perms)
        
        return {}
    
    def _sanitize_ecosystem(self, ecosystem: Ecosystem, perms: PermissionSet) -> dict:
        """Sanitize ecosystem for public view."""
        data = {
            "id": ecosystem.id,
            "slug": ecosystem.slug,
            "name": ecosystem.name,
            "description": ecosystem.description,
            "logo_url": ecosystem.logo_url,
            "tags": ecosystem.tags,
            "categories": ecosystem.categories,
            "visibility": ecosystem.visibility,
        }
        
        # Conditionally include based on visibility config
        config = self._merge_config(ecosystem.visibility_config, ECOSYSTEM_VISIBILITY_DEFAULTS)
        
        if config.get("show_activity_metrics", False):
            data["view_count"] = ecosystem.view_count
            data["interaction_count"] = ecosystem.interaction_count
        
        if config.get("show_creation_date", True):
            data["created_at"] = ecosystem.created_at.isoformat() if ecosystem.created_at else None
        
        if config.get("show_member_count", False):
            data["member_count"] = len(ecosystem.users)
        
        # Always show for public
        data["verified"] = ecosystem.verified
        data["featured"] = ecosystem.featured
        data["fork_enabled"] = ecosystem.fork_enabled
        data["website_url"] = ecosystem.website_url
        
        return data
    
    def _sanitize_agent(self, agent: Agent, perms: PermissionSet) -> dict:
        """Sanitize agent for public view."""
        data = {
            "id": agent.id,
            "slug": agent.slug,
            "name": agent.name,
            "public_description": agent.public_description or agent.persona,
            "tags": agent.tags,
            "visibility": agent.visibility,
            "chat_enabled": agent.chat_enabled,
        }
        
        # Conditionally include based on visibility config
        config = self._merge_config(agent.visibility_config, AGENT_VISIBILITY_DEFAULTS)
        
        if config.get("show_capabilities", False):
            data["capabilities"] = agent.capabilities
        
        if config.get("show_tools", False):
            data["tools"] = agent.tools
        
        if config.get("show_model_details", False):
            data["model"] = agent.model
            data["provider"] = agent.provider
        
        if config.get("show_performance_metrics", False):
            data["chat_count"] = agent.chat_count
            data["view_count"] = agent.view_count
        
        # Never expose system prompt/instructions publicly (sensitive IP)
        # Never expose internal persona (use public_description)
        
        return data
    
    def _sanitize_conversation(self, conversation: Conversation, perms: PermissionSet) -> dict:
        """Sanitize conversation for public view."""
        data = {
            "id": conversation.id,
            "title": conversation.title,
            "visibility": conversation.visibility,
            "message_count": conversation.message_count,
            "created_at": conversation.created_at.isoformat() if conversation.created_at else None,
        }
        
        # Conditionally include based on visibility config
        config = self._merge_config(conversation.visibility_config, CONVERSATION_VISIBILITY_DEFAULTS)
        
        if config.get("show_participants", False):
            data["agent_name"] = conversation.agent.name if conversation.agent else None
        
        if not config.get("anonymize_participants", True):
            # Only show user info if not anonymized
            data["created_by"] = conversation.created_by_user.username if conversation.created_by_user else "Anonymous"
        
        # Never expose messages directly in list view
        # Messages require separate endpoint with their own permissions
        
        return data

