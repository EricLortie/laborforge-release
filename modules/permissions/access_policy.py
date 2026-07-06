# modules/permissions/access_policy.py
"""
Access Policy Checker for community of communities.

Implements hierarchical permission resolution with cleaner naming:
- Discovery: Can people find this resource?
- Access: Who can view the resource?
- Interaction: Who can use/chat/fork/embed the resource?

Resolution order:
1. Owner -> Full access
2. Admin -> Edit + manage permissions
3. Member -> View + interact within ecosystem
4. Authenticated User -> Rate-limited public access
5. Anonymous Visitor -> Rate-limited public access (stricter)
"""

from typing import Optional, Dict, Any
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
import logging

from modules.models import (
    Ecosystem, Agent, Conversation, User, UserEcosystemMembership,
)
from modules.services.public_rate_limit_service import (
    PublicRateLimitService,
    normalize_identifier,
    canonicalize_legacy_identifier,
)
from modules.constants import UserEcosystemRole

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Access configuration defaults
# ---------------------------------------------------------------------------

ECOSYSTEM_ACCESS_DEFAULTS: Dict[str, Any] = {
    "show_agents": True,
    "show_activity_metrics": False,
    "show_cost_metrics": False,
    "show_creation_date": True,
    "show_member_count": False,
    "anonymize_users": True,
}

ECOSYSTEM_INTERACTION_DEFAULTS: Dict[str, Any] = {
    "default_chat_policy": "disabled",
    "default_fork_policy": "disabled",
    "allow_anonymous": True,
}

AGENT_ACCESS_DEFAULTS: Dict[str, Any] = {
    "show_capabilities": False,
    "show_tools": False,
    "show_model_details": False,
    "show_performance_metrics": False,
    "show_creation_date": True,
}

CONVERSATION_ACCESS_DEFAULTS: Dict[str, Any] = {
    "show_participants": False,
    "anonymize_participants": True,
    "show_timestamps": True,
}


@dataclass
class PermissionSet:
    """Represents what a viewer can do with a resource."""
    discover: bool = False      # Can find in search/browse
    view: bool = False          # Can see profile/details
    interact: bool = False      # Can chat/use
    fork: bool = False          # Can clone/fork
    embed: bool = False         # Can embed externally
    edit: bool = False          # Can modify
    delete: bool = False        # Can remove
    manage: bool = False        # Can change permissions
    rate: bool = False          # Can leave reviews/ratings
    rate_limited: bool = False  # Currently rate limited
    rate_limit_remaining: Optional[int] = None  # Requests remaining
    rate_limit_reset: Optional[datetime] = None  # Hourly window end when limited
    
    @classmethod
    def none(cls):
        """No permissions."""
        return cls()
    
    @classmethod
    def full(cls):
        """Full permissions (owner)."""
        return cls(
            discover=True, view=True, interact=True,
            fork=True, embed=True, edit=True,
            delete=True, manage=True, rate=True
        )
    
    @classmethod
    def intersect(cls, perm1: 'PermissionSet', perm2: 'PermissionSet') -> 'PermissionSet':
        """Return intersection of two permission sets (most restrictive)."""
        return cls(
            discover=perm1.discover and perm2.discover,
            view=perm1.view and perm2.view,
            interact=perm1.interact and perm2.interact,
            fork=perm1.fork and perm2.fork,
            embed=perm1.embed and perm2.embed,
            edit=perm1.edit and perm2.edit,
            delete=perm1.delete and perm2.delete,
            manage=perm1.manage and perm2.manage,
            rate=perm1.rate and perm2.rate,
            rate_limited=perm1.rate_limited or perm2.rate_limited,
            rate_limit_remaining=min(
                perm1.rate_limit_remaining or 999999,
                perm2.rate_limit_remaining or 999999
            ) if perm1.rate_limit_remaining is not None or perm2.rate_limit_remaining is not None else None,
            rate_limit_reset=perm1.rate_limit_reset or perm2.rate_limit_reset,
        )


@dataclass
class InteractionResult:
    """Result of an interaction check."""
    allowed: bool
    reason: Optional[str] = None
    rate_limit_remaining: Optional[int] = None
    rate_limit_reset: Optional[datetime] = None


class AccessPolicyChecker:
    """
    Checks access policies for resources.
    
    Usage:
        checker = AccessPolicyChecker(db)
        
        # Check if resource is discoverable
        if checker.can_discover(ecosystem, viewer):
            # Show in search results
        
        # Get full permission set
        perms = checker.can_access(agent, viewer, ip_address)
        if perms.view:
            # Show agent profile
        if perms.interact:
            # Allow chat
        
        # Check specific interaction
        result = checker.can_interact(agent, viewer, 'chat', ip_address)
        if result.allowed:
            # Proceed with chat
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
    
    # ------------------------------------------------------------------
    # Discovery checks
    # ------------------------------------------------------------------
    
    def can_discover(
        self,
        resource,
        viewer: Optional[User] = None
    ) -> bool:
        """
        Check if a resource can be discovered (found in search/browse).
        
        Args:
            resource: Ecosystem, Agent, or Conversation
            viewer: The user viewing (None if anonymous)
        
        Returns:
            True if resource should appear in search/browse
        """
        # Owners and admins can always discover their own resources
        if isinstance(resource, Ecosystem):
            if viewer and self._is_ecosystem_owner_or_admin(resource, viewer):
                return True
            return resource.listed
        
        elif isinstance(resource, Agent):
            if viewer and resource.ecosystem_id:
                ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == resource.ecosystem_id).first()
                if ecosystem and self._is_ecosystem_owner_or_admin(ecosystem, viewer):
                    return True
            return resource.listed
        
        return False
    
    # ------------------------------------------------------------------
    # Access checks
    # ------------------------------------------------------------------
    
    def can_access(
        self,
        resource,
        viewer: Optional[User] = None,
        ip_address: Optional[str] = None
    ) -> PermissionSet:
        """
        Check what access a viewer has to a resource.
        
        Args:
            resource: Ecosystem, Agent, or Conversation
            viewer: The user viewing (None if anonymous)
            ip_address: IP address for rate limiting
        
        Returns:
            PermissionSet with allowed actions
        """
        if isinstance(resource, Ecosystem):
            return self._check_ecosystem_access(resource, viewer, ip_address)
        elif isinstance(resource, Agent):
            return self._check_agent_access(resource, viewer, ip_address)
        elif isinstance(resource, Conversation):
            return self._check_conversation_access(resource, viewer, ip_address)
        
        return PermissionSet.none()
    
    def _check_ecosystem_access(
        self,
        ecosystem: Ecosystem,
        viewer: Optional[User] = None,
        ip_address: Optional[str] = None
    ) -> PermissionSet:
        """Check ecosystem access permissions."""
        interaction_policy = self._merge_config(ecosystem.interaction_policy, ECOSYSTEM_INTERACTION_DEFAULTS)
        
        # Owner/admin check
        if viewer and self._is_ecosystem_owner_or_admin(ecosystem, viewer):
            return PermissionSet.full()
        
        # Member check
        if viewer and self._is_ecosystem_member(ecosystem, viewer):
            return PermissionSet(
                discover=ecosystem.listed,
                view=True,
                interact=True,
                fork=ecosystem.fork_policy != 'disabled',
                rate=True
            )
        
        # Public access checks based on access_level
        if ecosystem.access_level == 'none' or ecosystem.access_level == 'private':
            return PermissionSet.none()
        
        elif ecosystem.access_level == 'direct_link':
            # Accessible via direct link only
            return PermissionSet(
                discover=False,
                view=True,
                interact=interaction_policy.get('allow_anonymous', False),
                fork=ecosystem.fork_policy == 'open'
            )
        
        elif ecosystem.access_level == 'members':
            # Only members can access (already handled above)
            return PermissionSet.none()
        
        elif ecosystem.access_level == 'authenticated':
            # Authenticated users only
            if viewer:
                return PermissionSet(
                    discover=ecosystem.listed,
                    view=True,
                    interact=True,
                    fork=ecosystem.fork_policy != 'disabled',
                    rate=True
                )
            return PermissionSet(discover=ecosystem.listed, view=False, interact=False)
        
        elif ecosystem.access_level == 'public':
            # Check rate limits for public interaction
            rate_limits = ecosystem.rate_limits or {"views_per_hour": 100, "chats_per_hour": 10}
            allow_anonymous = interaction_policy.get('allow_anonymous', True)
            identifier, identifier_type = self._rate_limit_identifier(viewer, ip_address if allow_anonymous else None)
            
            if identifier:
                within_limit, remaining, reset_at = self._check_rate_limit(
                    identifier, 'ecosystem_view', ecosystem.id,
                    limit=rate_limits.get('views_per_hour', 100),
                    identifier_type=identifier_type,
                )
                if within_limit:
                    return PermissionSet(
                        discover=ecosystem.listed,
                        view=True,
                        interact=True,
                        fork=ecosystem.fork_policy != 'disabled',
                        rate=True,
                        rate_limit_remaining=remaining
                    )
                else:
                    return PermissionSet(
                        discover=ecosystem.listed,
                        view=True,
                        interact=False,
                        rate_limited=True,
                        rate_limit_reset=reset_at,
                    )
            
            return PermissionSet(
                discover=ecosystem.listed,
                view=True,
                interact=interaction_policy.get('allow_anonymous', True),
                fork=ecosystem.fork_policy == 'open'
            )
        
        return PermissionSet.none()
    
    def _check_agent_access(
        self,
        agent: Agent,
        viewer: Optional[User] = None,
        ip_address: Optional[str] = None
    ) -> PermissionSet:
        """Check agent access permissions, considering ecosystem inheritance."""
        # Get ecosystem permissions first
        ecosystem = agent.ecosystem
        if not ecosystem:
            # System agents without ecosystem - check directly
            if agent.access_level == 'none' or agent.access_level == 'private':
                return PermissionSet.none()
            return self._resolve_agent_access(agent, viewer, ip_address)
        
        ecosystem_perms = self._check_ecosystem_access(ecosystem, viewer, ip_address)
        
        # If agent inherits access, return ecosystem permissions adjusted for agent settings
        if agent.access_level == 'inherit':
            # Respect agent-level chat_policy semantics even when inheriting ecosystem access.
            # Without this, anonymous users can be allowed through ecosystem perms even when the agent
            # explicitly requires authentication, leading to confusing 403s later (e.g., voice WS).
            chat_allowed = agent.chat_policy != 'disabled'
            if agent.chat_policy == 'authenticated':
                chat_allowed = viewer is not None
            elif agent.chat_policy == 'members_only':
                chat_allowed = bool(viewer and self._is_ecosystem_member(ecosystem, viewer))

            # Adjust based on agent's chat_policy
            perms = PermissionSet(
                discover=ecosystem_perms.discover and agent.listed,
                view=ecosystem_perms.view,
                interact=ecosystem_perms.interact and chat_allowed,
                fork=ecosystem_perms.fork and agent.fork_policy != 'disabled',
                embed=agent.embed_policy != 'disabled',
                edit=ecosystem_perms.edit,
                delete=ecosystem_perms.delete,
                manage=ecosystem_perms.manage,
                rate=ecosystem_perms.rate,
                rate_limited=ecosystem_perms.rate_limited,
                rate_limit_remaining=ecosystem_perms.rate_limit_remaining
            )
            
            # Check agent-specific rate limits if interacting
            if perms.interact and agent.chat_policy == 'rate_limited':
                identifier, identifier_type = self._rate_limit_identifier(viewer, ip_address)
                if identifier:
                    chat_limits = agent.chat_rate_limits or {"per_hour": 10, "per_day": 100}
                    within_limit, remaining, reset_at = self._check_rate_limit(
                        identifier, 'agent_chat', agent.id,
                        limit=chat_limits.get('per_hour', 10),
                        identifier_type=identifier_type,
                        limit_day=chat_limits.get('per_day'),
                    )
                    if not within_limit:
                        perms.interact = False
                        perms.rate_limited = True
                        perms.rate_limit_reset = reset_at
                    else:
                        perms.rate_limit_remaining = remaining
            
            return perms
        
        # Agent has custom access level - resolve it
        agent_perms = self._resolve_agent_access(agent, viewer, ip_address)

        # Agent-specific access can be stricter than ecosystem defaults, and for public ecosystems
        # can also be more conversational than the ecosystem-wide anonymous default. Ecosystem view
        # remains the hard boundary; explicit agent interaction policy controls whether this
        # particular agent is actually chatable once the viewer can see the ecosystem.
        combined = PermissionSet.intersect(ecosystem_perms, agent_perms)

        if combined.view:
            combined.interact = agent_perms.interact
            combined.rate_limited = ecosystem_perms.rate_limited or agent_perms.rate_limited

            if (
                ecosystem_perms.rate_limit_remaining is not None
                and agent_perms.rate_limit_remaining is not None
            ):
                combined.rate_limit_remaining = min(
                    ecosystem_perms.rate_limit_remaining,
                    agent_perms.rate_limit_remaining,
                )
            elif agent_perms.rate_limit_remaining is not None:
                combined.rate_limit_remaining = agent_perms.rate_limit_remaining
            else:
                combined.rate_limit_remaining = ecosystem_perms.rate_limit_remaining

        return combined
    
    def _resolve_agent_access(
        self,
        agent: Agent,
        viewer: Optional[User],
        ip_address: Optional[str]
    ) -> PermissionSet:
        """Resolve agent-specific access settings."""
        if agent.access_level == 'none' or agent.access_level == 'private':
            return PermissionSet.none()
        
        elif agent.access_level == 'direct_link':
            return PermissionSet(
                discover=False,
                view=True,
                interact=agent.chat_policy != 'disabled',
                fork=agent.fork_policy != 'disabled',
                embed=agent.embed_policy != 'disabled'
            )
        
        elif agent.access_level == 'members':
            # Handled by ecosystem check
            return PermissionSet.none()
        
        elif agent.access_level == 'authenticated':
            if viewer:
                return PermissionSet(
                    discover=agent.listed,
                    view=True,
                    interact=agent.chat_policy != 'disabled',
                    fork=agent.fork_policy != 'disabled',
                    embed=agent.embed_policy != 'disabled',
                    rate=True
                )
            return PermissionSet(discover=agent.listed, view=False, interact=False)
        
        elif agent.access_level == 'public':
            identifier, identifier_type = self._rate_limit_identifier(viewer, ip_address)
            
            # Check chat policy
            can_interact = False
            rate_limited = False
            remaining = None
            reset_at = None
            
            if agent.chat_policy == 'disabled':
                can_interact = False
            elif agent.chat_policy == 'members_only':
                can_interact = False  # Would need ecosystem member check
            elif agent.chat_policy == 'authenticated':
                can_interact = viewer is not None
            elif agent.chat_policy == 'rate_limited':
                if identifier:
                    chat_limits = agent.chat_rate_limits or {"per_hour": 10, "per_day": 100}
                    within_limit, remaining, reset_at = self._check_rate_limit(
                        identifier, 'agent_chat', agent.id,
                        limit=chat_limits.get('per_hour', 10),
                        identifier_type=identifier_type,
                        limit_day=chat_limits.get('per_day'),
                    )
                    can_interact = within_limit
                    rate_limited = not within_limit
                else:
                    can_interact = True  # Allow without tracking if no identifier
            elif agent.chat_policy == 'open':
                can_interact = True
            
            return PermissionSet(
                discover=agent.listed,
                view=True,
                interact=can_interact,
                fork=agent.fork_policy != 'disabled',
                embed=agent.embed_policy != 'disabled',
                rate=True,
                rate_limited=rate_limited,
                rate_limit_remaining=remaining,
                rate_limit_reset=reset_at,
            )
        
        return PermissionSet.none()
    
    def _check_conversation_access(
        self,
        conversation: Conversation,
        viewer: Optional[User] = None,
        ip_address: Optional[str] = None,
        share_token: Optional[str] = None
    ) -> PermissionSet:
        """Check conversation access permissions."""
        # Owner check
        if viewer and conversation.created_by_user_id == viewer.id:
            return PermissionSet.full()
        
        # Participant check
        if viewer and conversation.can_continue_user_ids:
            if viewer.id in conversation.can_continue_user_ids:
                return PermissionSet(
                    discover=False,
                    view=True,
                    interact=True,
                    edit=False
                )
        
        # Share token check — hash the presented raw token and compare to the stored hash.
        from modules.security.token_security import verify_token
        if share_token and verify_token(share_token, conversation.share_link_token_hash or ""):
            if conversation.share_link_expires_at:
                if datetime.now(timezone.utc) > conversation.share_link_expires_at:
                    return PermissionSet.none()
            return PermissionSet(
                discover=False,
                view=True,
                interact=False
            )
        
        # Ecosystem member check
        if viewer and conversation.ecosystem_id:
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == conversation.ecosystem_id).first()
            if ecosystem and self._is_ecosystem_member(ecosystem, viewer):
                if conversation.access_level in ('ecosystem', 'authenticated', 'public'):
                    return PermissionSet(discover=False, view=True, interact=False)
        
        # Public access
        if conversation.access_level == 'public':
            identifier, identifier_type = self._rate_limit_identifier(viewer, ip_address)
            if identifier:
                within_limit, remaining, _reset_at = self._check_rate_limit(
                    identifier, 'conversation_view', conversation.id, limit=50,
                    identifier_type=identifier_type,
                )
                return PermissionSet(
                    discover=False,
                    view=True,
                    interact=False,
                    rate_limited=not within_limit,
                    rate_limit_remaining=remaining
                )
            return PermissionSet(discover=False, view=True)
        
        elif conversation.access_level == 'authenticated' and viewer:
            return PermissionSet(discover=False, view=True)
        
        return PermissionSet.none()
    
    # ------------------------------------------------------------------
    # Interaction checks
    # ------------------------------------------------------------------
    
    def can_interact(
        self,
        resource,
        viewer: Optional[User],
        interaction_type: str,
        ip_address: Optional[str] = None,
        perms: Optional[PermissionSet] = None,
    ) -> InteractionResult:
        """
        Check if a specific interaction is allowed.

        Args:
            resource: The resource to interact with
            viewer: The user (None if anonymous)
            interaction_type: 'chat', 'fork', 'embed', 'rate'
            ip_address: For rate limiting anonymous users

        Returns:
            InteractionResult with allowed status and details
        """
        perms = perms or self.can_access(resource, viewer, ip_address)

        if interaction_type == 'chat':
            if not perms.interact:
                if perms.rate_limited:
                    return InteractionResult(
                        allowed=False,
                        reason="You've reached the chat limit. Please try again later.",
                        rate_limit_remaining=0,
                        rate_limit_reset=perms.rate_limit_reset,
                    )
                # Provide specific reasons based on resource type and policy
                reason = self._get_chat_unavailable_reason(resource, viewer)
                return InteractionResult(allowed=False, reason=reason)

            try:
                from modules.activity_control.gates import check_activity_allowed

                ecosystem_id = None
                agent_id = None
                conversation_id = None

                if isinstance(resource, Ecosystem):
                    ecosystem_id = resource.id
                elif isinstance(resource, Agent):
                    ecosystem_id = resource.ecosystem_id
                    agent_id = resource.id
                elif isinstance(resource, Conversation):
                    ecosystem_id = resource.ecosystem_id
                    agent_id = getattr(resource, "agent_id", None)
                    conversation_id = resource.id

                if ecosystem_id is not None:
                    decision = check_activity_allowed(
                        self.db,
                        ecosystem_id=int(ecosystem_id),
                        category="interactive_chat",
                        agent_id=int(agent_id) if agent_id is not None else None,
                        conversation_id=int(conversation_id) if conversation_id is not None else None,
                    )
                    if not decision.allowed:
                        return InteractionResult(
                            allowed=False,
                            reason=f"Chat is paused ({decision.scope}): {decision.reason}",
                        )
            except Exception:
                # Discovery/access checks should fail open if activity-control lookup has issues.
                pass

            return InteractionResult(
                allowed=True,
                rate_limit_remaining=perms.rate_limit_remaining,
                rate_limit_reset=perms.rate_limit_reset,
            )
        
        elif interaction_type == 'fork':
            if not perms.fork:
                return InteractionResult(allowed=False, reason="Forking not enabled")
            return InteractionResult(allowed=True)
        
        elif interaction_type == 'embed':
            if not perms.embed:
                return InteractionResult(allowed=False, reason="Embedding not enabled")
            return InteractionResult(allowed=True)
        
        elif interaction_type == 'rate':
            if not perms.rate:
                return InteractionResult(allowed=False, reason="Rating not enabled")
            return InteractionResult(allowed=True)
        
        return InteractionResult(allowed=False, reason=f"Unknown interaction type: {interaction_type}")

    def _get_chat_unavailable_reason(self, resource, viewer: Optional[User]) -> str:
        """
        Get a human-readable reason why chat is unavailable for a resource.

        Returns specific, actionable messages that help users understand
        what they need to do to chat (e.g., sign in, join ecosystem).
        """
        # Check if it's an Agent
        if isinstance(resource, Agent):
            if not getattr(resource, 'enabled', True):
                return "This agent is currently offline."

            chat_policy = getattr(resource, 'chat_policy', 'disabled')

            if chat_policy == 'disabled':
                return "Chat is not available for this agent."
            elif chat_policy == 'authenticated':
                if not viewer:
                    return "Please sign in to chat with this agent."
                return "Chat access is restricted."
            elif chat_policy == 'members_only':
                if not viewer:
                    return "Please sign in and join this ecosystem to chat."
                # User is logged in but not a member
                return "You must be a member of this ecosystem to chat with this agent."

        # Check if it's a Conversation
        elif isinstance(resource, Conversation):
            if getattr(resource, 'status', 'active') != 'active':
                return "This conversation is no longer active."
            access_level = getattr(resource, 'access_level', 'private')
            if access_level == 'private':
                return "This is a private conversation."
            elif access_level == 'participants':
                if not viewer:
                    return "Please sign in to access this conversation."
                return "You are not a participant in this conversation."

        # Check if it's an Ecosystem
        elif isinstance(resource, Ecosystem):
            if not getattr(resource, 'is_active', True):
                return "This ecosystem is currently inactive."
            access_level = getattr(resource, 'access_level', 'private')
            if access_level in ('none', 'private'):
                return "This ecosystem is private."
            elif access_level == 'members':
                if not viewer:
                    return "Please sign in and join this ecosystem to chat."
                return "You must be a member of this ecosystem to chat."

        # Generic fallback
        return "Chat access is restricted for this resource."

    # ------------------------------------------------------------------
    # Display config
    # ------------------------------------------------------------------
    
    def get_display_config(
        self,
        resource,
        viewer: Optional[User] = None
    ) -> Dict[str, Any]:
        """
        Get what fields should be shown for a resource.
        
        Args:
            resource: Ecosystem, Agent, or Conversation
            viewer: The user viewing
        
        Returns:
            Dict of field visibility settings
        """
        if isinstance(resource, Ecosystem):
            return self._merge_config(resource.access_config, ECOSYSTEM_ACCESS_DEFAULTS)
        elif isinstance(resource, Agent):
            return self._merge_config(resource.access_config, AGENT_ACCESS_DEFAULTS)
        elif isinstance(resource, Conversation):
            return self._merge_config(resource.access_config, CONVERSATION_ACCESS_DEFAULTS)
        
        return {}
    
    # ------------------------------------------------------------------
    # Sanitization for public views
    # ------------------------------------------------------------------
    
    def sanitize_for_public(
        self,
        resource,
        resource_type: str,
        perms: PermissionSet
    ) -> dict:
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
            "access_level": ecosystem.access_level,
            "listed": ecosystem.listed,
        }
        
        # Conditionally include based on access config
        config = self._merge_config(ecosystem.access_config, ECOSYSTEM_ACCESS_DEFAULTS)
        
        if config.get("show_activity_metrics", False):
            data["view_count"] = ecosystem.view_count
            data["interaction_count"] = ecosystem.interaction_count
        
        if config.get("show_creation_date", True):
            data["created_at"] = ecosystem.created_at.isoformat() if ecosystem.created_at else None
        
        if config.get("show_member_count", False):
            data["member_count"] = len(ecosystem.users) if ecosystem.users else 0
        
        # Always show for public
        data["verified"] = ecosystem.verified
        data["featured"] = ecosystem.featured
        data["fork_policy"] = ecosystem.fork_policy
        data["website_url"] = ecosystem.website_url
        
        # Include interaction info
        data["can_chat"] = perms.interact
        data["can_fork"] = perms.fork
        data["rate_limited"] = perms.rate_limited
        
        return data
    
    def _sanitize_agent(self, agent: Agent, perms: PermissionSet) -> dict:
        """Sanitize agent for public view."""
        # Resolve avatar URL: prefer agent.avatar_url, fall back to active AgentAvatar
        avatar_url = getattr(agent, "avatar_url", None)
        if not avatar_url:
            avatar_url = self._get_agent_avatar_url(agent)

        # Surface the procedural avatar config (visualizer / wireframe
        # families) so the frontend ``<AgentAvatar>`` dispatcher can
        # render the identity tier deterministically. The config is
        # purely style data — colors, animation parameters, FFT bin
        # sizes — no agent persona, no internal state, no secrets.
        # Safe at the public discovery tier alongside the existing
        # avatar_url and tags.
        avatar_config = None
        try:
            active = self._get_active_avatar(agent)  # type: ignore[attr-defined]
        except AttributeError:
            active = None
        if active is None:
            # Fall back to scanning the relationship directly if no
            # helper exists yet — keeps this resilient against a
            # refactor of the helper without breaking the payload.
            avatars = getattr(agent, "avatars", None) or []
            active = next(
                (a for a in avatars if getattr(a, "is_active", True)),
                None,
            )
        if active is not None:
            cfg = getattr(active, "avatar_config", None)
            if isinstance(cfg, dict):
                avatar_config = {
                    **cfg,
                    # Include the family hint explicitly so the
                    # frontend doesn't have to derive it from the
                    # config shape. Matches the avatar_type column.
                    "avatar_type": getattr(active, "avatar_type", None),
                }

        data = {
            "id": agent.id,
            "slug": agent.slug,
            "name": agent.name,
            "display_name": getattr(agent, "display_name", None) or agent.name,
            "avatar_url": avatar_url,
            # Procedural avatar config (style only — no PII). Nullable;
            # frontend AgentAvatar falls back to boring-avatars marble
            # seeded from the agent slug when absent.
            "avatar_config": avatar_config,
            # Wide hero/banner image (mirrors Ecosystem.cover_photo_url).
            # Public field, like avatar_url — nullable. UI uses it for
            # the profile-page banner above the avatar; missing values
            # render the existing avatar-only header without empty space.
            "hero_url": getattr(agent, "hero_url", None),
            # Public views should only show explicitly public text. Do not leak internal persona by default.
            "public_description": getattr(agent, "public_description", None),
            "tags": agent.tags,
            "access_level": agent.access_level,
            "listed": agent.listed,
            "chat_policy": agent.chat_policy,
        }
        
        # Conditionally include based on access config
        config = self._merge_config(agent.access_config, AGENT_ACCESS_DEFAULTS)
        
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

        if config.get("show_creation_date", True):
            data["created_at"] = agent.created_at.isoformat() if agent.created_at else None
        
        # Include interaction info
        data["can_chat"] = perms.interact
        data["can_fork"] = perms.fork
        data["can_embed"] = perms.embed
        data["rate_limited"] = perms.rate_limited
        if perms.rate_limit_remaining is not None:
            data["rate_limit_remaining"] = perms.rate_limit_remaining
        
        return data

    def build_public_agent_payload(
        self,
        agent: Agent,
        viewer: Optional[User] = None,
        ip_address: Optional[str] = None,
        perms: Optional[PermissionSet] = None,
    ) -> dict:
        """Return a viewer-specific public payload for an agent."""
        perms = perms or self.can_access(agent, viewer, ip_address)
        data = self.sanitize_for_public(agent, "agent", perms)

        data["access_level"] = agent.access_level
        data["listed"] = agent.listed
        data["featured"] = agent.featured
        data["chat_policy"] = agent.chat_policy
        data["chat_rate_limits"] = agent.chat_rate_limits
        data["fork_policy"] = agent.fork_policy
        data["embed_policy"] = agent.embed_policy

        # Expose the agent's declared UI surface (components + action
        # policy). This is purely rendering metadata — `ui://` resource
        # URIs the agent's UI is permitted to render and tool slugs its
        # embedded UI is permitted to dispatch — no secrets. Public
        # surfaces (`/discover/agents/<slug>`) need this so the chat
        # tree can enforce the declaration at render time without an
        # extra authenticated round-trip.
        settings = getattr(agent, "settings", None) or {}
        ui_surface = settings.get("ui_surface") if isinstance(settings, dict) else None
        data["ui_surface"] = ui_surface if isinstance(ui_surface, dict) else None

        interaction_result = self.can_interact(agent, viewer, "chat", ip_address, perms=perms)
        can_chat = bool(getattr(agent, "enabled", True) and interaction_result.allowed)
        data["chat_enabled"] = can_chat
        data["can_chat"] = can_chat
        data["can_fork"] = perms.fork
        data["can_embed"] = perms.embed
        data["can_rate"] = perms.rate
        data["rate_limited"] = bool(perms.rate_limited)
        if perms.rate_limit_remaining is not None:
            data["rate_limit_remaining"] = perms.rate_limit_remaining
        if perms.rate_limit_reset is not None:
            data["rate_limit_resets_at"] = perms.rate_limit_reset.isoformat()
        data["rate_limit_depleted"] = bool(perms.rate_limited)
        data["chat_unavailable_reason"] = None if can_chat else interaction_result.reason

        # Backbone readiness (soft, non-blocking). Chat stays offered — interactive
        # calls should still attempt and surface the real error — but when the
        # shared LLM backbone is account-down we flag it so the UI can show a
        # "temporarily unavailable" indicator instead of presenting chat as fully
        # healthy and letting the user hit a silent failure. Same canonical signal
        # that gates metering (so a degraded agent isn't charged either), and 15s-
        # cached + fail-open, so this stays cheap across a discovery list.
        chat_degraded = False
        chat_degraded_reason = None
        if can_chat:
            try:
                from modules.tasks._llm_gate import llm_backbone_blocked

                blocked, _reason = llm_backbone_blocked(db=self.db)
                if blocked:
                    chat_degraded = True
                    chat_degraded_reason = (
                        "The AI backend is temporarily unavailable — replies may "
                        "fail or be delayed."
                    )
            except Exception:
                pass
        data["chat_degraded"] = chat_degraded
        data["chat_degraded_reason"] = chat_degraded_reason
        return data

    def _get_agent_avatar_url(self, agent: Agent) -> Optional[str]:
        """Get avatar URL from AgentAvatar table if available."""
        try:
            from modules.models import AgentAvatar
            avatar = self.db.query(AgentAvatar).filter(
                AgentAvatar.agent_id == agent.id,
                AgentAvatar.is_active == True
            ).first()
            if avatar:
                return avatar.thumbnail_url or avatar.preview_url
        except Exception:
            pass
        return None

    def _sanitize_conversation(self, conversation: Conversation, perms: PermissionSet) -> dict:
        """Sanitize conversation for public view."""
        data = {
            "id": conversation.id,
            "title": conversation.title,
            "access_level": conversation.access_level,
            "message_count": conversation.message_count,
            "created_at": conversation.created_at.isoformat() if conversation.created_at else None,
        }
        
        config = self._merge_config(conversation.access_config, CONVERSATION_ACCESS_DEFAULTS)
        
        if config.get("show_participants", False):
            data["agent_name"] = conversation.agent.name if conversation.agent else None
        
        if not config.get("anonymize_participants", True):
            data["created_by"] = conversation.created_by_user.username if conversation.created_by_user else "Anonymous"
        
        return data
    
    # ------------------------------------------------------------------
    # Helper methods
    # ------------------------------------------------------------------
    
    def _is_ecosystem_owner_or_admin(self, ecosystem: Ecosystem, user: User) -> bool:
        """Check if user is owner or admin of ecosystem."""
        if user.is_superuser:
            return True
        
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
    
    def _rate_limit_identifier(
        self,
        viewer: Optional[User],
        ip_address: Optional[str],
    ) -> tuple[Optional[str], Optional[str]]:
        return normalize_identifier(user=viewer, ip_address=ip_address)

    def _check_rate_limit(
        self,
        identifier: str,
        resource_type: str,
        resource_id: int,
        limit: int = 10,
        identifier_type: Optional[str] = None,
        limit_day: Optional[int] = None,
    ) -> tuple[bool, int, Optional[datetime]]:
        """
        Peek at rate limit status without incrementing counters.

        Returns:
            Tuple of (within_limit, remaining_hour, window_end_hour)
        """
        if not identifier:
            return True, limit, None

        canonical, id_type = canonicalize_legacy_identifier(identifier, identifier_type)
        svc = PublicRateLimitService(self.db)
        status = svc.peek_limit(
            identifier=canonical,
            identifier_type=id_type,
            resource_type=resource_type,
            resource_id=resource_id,
            limit_hour=limit,
            limit_day=limit_day,
        )
        reset_at = status.window_end_hour if status.depleted else status.window_end_hour
        return status.within_limit, status.remaining_hour, reset_at


# Backwards compatibility alias
VisibilityChecker = AccessPolicyChecker


