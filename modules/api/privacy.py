# modules/api/privacy.py
"""
Privacy and access policy settings management API.

These endpoints allow ecosystem owners and admins to configure
access policies, visibility levels, and community features.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any

from modules.database import get_db
from modules.models import Ecosystem, Agent, User
from modules.api.auth import get_current_user, get_current_ecosystem_admin
from modules.cascading_config import CascadingConfigManager
from modules.permissions.access_policy import (
    AccessPolicyChecker,
    ECOSYSTEM_ACCESS_DEFAULTS,
    ECOSYSTEM_INTERACTION_DEFAULTS,
    AGENT_ACCESS_DEFAULTS,
)


router = APIRouter(prefix="/api/privacy", tags=["privacy"])


def _merge_with_defaults(config: Optional[Dict[str, Any]], defaults: Dict[str, Any]) -> Dict[str, Any]:
    merged = defaults.copy()
    if isinstance(config, dict):
        for key, value in config.items():
            if value is not None:
                merged[key] = value
    return merged


# ============================================================
# REQUEST/RESPONSE MODELS
# ============================================================

class EcosystemPrivacySettings(BaseModel):
    """Ecosystem privacy configuration using new access policy fields."""
    # Discovery
    listed: bool = False
    indexable: bool = False
    verified: bool = False
    featured: bool = False
    
    # Access
    access_level: str = Field(default="private", pattern="^(private|unlisted|read-only|interactive|public|community|template|deprecated)$")
    access_config: Dict[str, Any] = Field(default_factory=dict)
    
    # Interaction
    interaction_policy: Dict[str, Any] = Field(default_factory=dict)
    participation_policy: Dict[str, Any] = Field(default_factory=dict)
    rate_limits: Dict[str, int] = Field(default_factory=lambda: {"views_per_hour": 100, "chats_per_hour": 10})
    fork_policy: str = Field(default="disabled", pattern="^(disabled|with_attribution|open_source)$")
    
    # Legacy fields still on model
    attribution_required: bool = True
    commercial_use_allowed: bool = False
    tags: List[str] = []
    categories: List[str] = []


class AgentPrivacySettings(BaseModel):
    """Agent privacy configuration using new access policy fields."""
    # Discovery
    listed: bool = False
    featured: bool = False
    
    # Access
    access_level: str = Field(default="inherit", pattern="^(inherit|private|unlisted|read-only|interactive|public|community)$")
    access_config: Dict[str, Any] = Field(default_factory=dict)
    
    # Interaction
    chat_policy: str = Field(default="disabled", pattern="^(disabled|rate_limited|open)$")
    chat_rate_limits: Dict[str, int] = Field(default_factory=lambda: {"per_hour": 10, "per_day": 100})
    fork_policy: str = Field(default="disabled", pattern="^(disabled|with_attribution|open_source)$")
    embed_policy: str = Field(default="disabled", pattern="^(disabled|authenticated|public)$")
    
    public_description: Optional[str] = None
    tags: List[str] = []


class PrivacyPreview(BaseModel):
    """Preview of what different user types will see."""
    owner_view: Dict[str, Any]
    admin_view: Dict[str, Any]
    member_view: Dict[str, Any]
    authenticated_view: Dict[str, Any]
    anonymous_view: Dict[str, Any]


# ============================================================
# ECOSYSTEM PRIVACY ENDPOINTS
# ============================================================

@router.get("/ecosystems/{ecosystem_id}/settings")
async def get_ecosystem_privacy_settings(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_ecosystem_admin)
):
    """
    Get current privacy settings for an ecosystem.
    
    Requires: Ecosystem admin permissions
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    return {
        # Discovery
        "listed": ecosystem.listed,
        "indexable": ecosystem.indexable,
        "verified": ecosystem.verified,
        "featured": ecosystem.featured,
        
        # Access
        "access_level": ecosystem.access_level,
        "access_config": _merge_with_defaults(
            ecosystem.access_config,
            ECOSYSTEM_ACCESS_DEFAULTS
        ),
        
        # Interaction
        "interaction_policy": _merge_with_defaults(
            ecosystem.interaction_policy,
            ECOSYSTEM_INTERACTION_DEFAULTS
        ),
        "participation_policy": CascadingConfigManager(db).get_participation_config(ecosystem_id)[0],
        "rate_limits": ecosystem.rate_limits or {"views_per_hour": 100, "chats_per_hour": 10},
        "fork_policy": ecosystem.fork_policy,
        
        # Legacy fields
        "attribution_required": ecosystem.attribution_required,
        "commercial_use_allowed": ecosystem.commercial_use_allowed,
        "tags": ecosystem.tags or [],
        "categories": ecosystem.categories or [],
        
        # Metrics
        "metrics": {
            "view_count": getattr(ecosystem, 'view_count', 0) or 0,
            "interaction_count": getattr(ecosystem, 'interaction_count', 0) or 0,
            "fork_count": getattr(ecosystem, 'fork_count', 0) or 0
        }
    }


@router.put("/ecosystems/{ecosystem_id}/settings")
async def update_ecosystem_privacy_settings(
    ecosystem_id: int,
    settings: EcosystemPrivacySettings,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_ecosystem_admin)
):
    """
    Update privacy settings for an ecosystem.
    
    Requires: Ecosystem admin permissions
    
    Warning: Making an ecosystem public will make it discoverable.
    Consider starting with 'unlisted' to test before going fully public.
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Update access policy settings
    ecosystem.listed = settings.listed
    ecosystem.indexable = settings.indexable
    ecosystem.access_level = settings.access_level
    ecosystem.access_config = _merge_with_defaults(
        settings.access_config,
        ECOSYSTEM_ACCESS_DEFAULTS
    )
    ecosystem.interaction_policy = _merge_with_defaults(
        settings.interaction_policy,
        ECOSYSTEM_INTERACTION_DEFAULTS
    )
    from sqlalchemy.orm.attributes import flag_modified

    ecosystem.settings = ecosystem.settings or {}
    existing_participation = ecosystem.settings.get("participation") or {}
    ecosystem.settings["participation"] = {
        **existing_participation,
        **(settings.participation_policy or {}),
    }
    flag_modified(ecosystem, "settings")
    ecosystem.rate_limits = settings.rate_limits
    ecosystem.fork_policy = settings.fork_policy
    
    # Legacy fields
    ecosystem.attribution_required = settings.attribution_required
    ecosystem.commercial_use_allowed = settings.commercial_use_allowed
    ecosystem.tags = settings.tags
    ecosystem.categories = settings.categories
    
    # Note: verified and featured can only be set by superusers
    if user.is_superuser:
        ecosystem.verified = settings.verified
        ecosystem.featured = settings.featured
    
    db.commit()
    db.refresh(ecosystem)
    
    return {
        "success": True,
        "message": "Privacy settings updated successfully",
        "access_level": ecosystem.access_level,
        "listed": ecosystem.listed
    }


@router.get("/ecosystems/{ecosystem_id}/preview")
async def preview_ecosystem_visibility(
    ecosystem_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_ecosystem_admin)
):
    """
    Preview what different user types will see for this ecosystem.
    
    Useful for testing privacy settings before making them public.
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    checker = AccessPolicyChecker(db)
    
    # Simulate different viewer types
    # Owner/Admin view (current user)
    owner_perms = checker.check_ecosystem_access(ecosystem, user)
    owner_view = checker.sanitize_for_public(ecosystem, 'ecosystem', owner_perms)
    owner_view['permissions'] = {
        'view': owner_perms.view,
        'interact': owner_perms.interact,
        'edit': owner_perms.edit,
        'delete': owner_perms.delete,
        'manage_permissions': owner_perms.manage_permissions,
        'fork': owner_perms.fork,
        'rate': owner_perms.rate
    }
    
    # Authenticated user view (not a member)
    from modules.models import User as MockUser
    mock_auth_user = MockUser(id=99999, email="test@example.com", username="testuser", is_superuser=False)
    auth_perms = checker.check_ecosystem_access(ecosystem, mock_auth_user)
    auth_view = checker.sanitize_for_public(ecosystem, 'ecosystem', auth_perms)
    auth_view['permissions'] = {
        'view': auth_perms.view,
        'interact': auth_perms.interact,
        'fork': auth_perms.fork,
        'rate': auth_perms.rate
    }
    
    # Anonymous user view
    anon_perms = checker.check_ecosystem_access(ecosystem, None, "127.0.0.1")
    anon_view = checker.sanitize_for_public(ecosystem, 'ecosystem', anon_perms)
    anon_view['permissions'] = {
        'view': anon_perms.view,
        'interact': anon_perms.interact,
        'fork': anon_perms.fork,
        'rate_limited': anon_perms.rate_limited
    }
    
    return {
        "owner_view": owner_view,
        "authenticated_view": auth_view,
        "anonymous_view": anon_view,
        "warnings": generate_privacy_warnings(ecosystem)
    }


def generate_privacy_warnings(ecosystem: Ecosystem) -> List[str]:
    """Generate warnings about privacy implications."""
    warnings = []
    
    if ecosystem.access_level in ('interactive', 'public', 'community', 'template'):
        warnings.append("Your ecosystem is publicly accessible and will appear in search results if listed is enabled.")
    
    if ecosystem.indexable:
        warnings.append("Search engines will be able to index your ecosystem, making it appear in Google, Bing, etc.")
    
    if ecosystem.fork_policy != 'disabled':
        warnings.append("Other users can create copies (forks) of your ecosystem structure.")
    
    if ecosystem.commercial_use_allowed:
        warnings.append("Other users can use forks of your ecosystem for commercial purposes.")
    
    access_config = {
        **ECOSYSTEM_ACCESS_DEFAULTS,
        **(ecosystem.access_config or {})
    }

    if access_config.get('show_agents', True):
        warnings.append("Your agents list will be visible to anyone who can view your ecosystem.")
    
    if not access_config.get('anonymize_users', True):
        warnings.append("User information will be visible in public views (not recommended).")
    
    return warnings


# ============================================================
# AGENT PRIVACY ENDPOINTS
# ============================================================

@router.get("/agents/{agent_id}/settings")
async def get_agent_privacy_settings(
    agent_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """Get current privacy settings for an agent."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Check if user has permission (owner or ecosystem admin)
    if agent.ecosystem:
        checker = AccessPolicyChecker(db)
        if not checker._is_ecosystem_owner_or_admin(agent.ecosystem, user):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
    
    return {
        # Discovery
        "listed": agent.listed,
        "featured": agent.featured,
        
        # Access
        "access_level": agent.access_level,
        "access_config": _merge_with_defaults(
            agent.access_config,
            AGENT_ACCESS_DEFAULTS
        ),
        
        # Interaction
        "chat_policy": agent.chat_policy,
        "chat_rate_limits": agent.chat_rate_limits or {"per_hour": 10, "per_day": 100},
        "fork_policy": agent.fork_policy,
        "embed_policy": agent.embed_policy,
        
        # Other
        "public_description": agent.public_description,
        "tags": agent.tags or [],
        
        # Metrics
        "metrics": {
            "view_count": getattr(agent, 'view_count', 0) or 0,
            "chat_count": getattr(agent, 'chat_count', 0) or 0,
            "fork_count": getattr(agent, 'fork_count', 0) or 0
        }
    }


@router.put("/agents/{agent_id}/settings")
async def update_agent_privacy_settings(
    agent_id: int,
    settings: AgentPrivacySettings,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """Update privacy settings for an agent."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Check permissions
    if agent.ecosystem:
        checker = AccessPolicyChecker(db)
        if not checker._is_ecosystem_owner_or_admin(agent.ecosystem, user):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
    
    # Update settings
    agent.listed = settings.listed
    agent.featured = settings.featured
    agent.access_level = settings.access_level
    agent.access_config = _merge_with_defaults(
        settings.access_config,
        AGENT_ACCESS_DEFAULTS
    )
    agent.chat_policy = settings.chat_policy
    agent.chat_rate_limits = settings.chat_rate_limits
    agent.fork_policy = settings.fork_policy
    agent.embed_policy = settings.embed_policy
    agent.public_description = settings.public_description
    agent.tags = settings.tags
    
    db.commit()
    db.refresh(agent)
    
    return {
        "success": True,
        "message": "Agent privacy settings updated successfully",
        "access_level": agent.access_level,
        "chat_policy": agent.chat_policy
    }


@router.get("/agents/{agent_id}/preview")
async def preview_agent_visibility(
    agent_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """Preview what different user types will see for this agent."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Check permissions
    if agent.ecosystem:
        checker = AccessPolicyChecker(db)
        if not checker._is_ecosystem_owner_or_admin(agent.ecosystem, user):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
    
    checker = AccessPolicyChecker(db)
    
    # Owner view
    owner_perms = checker.check_agent_access(agent, user)
    owner_view = checker.sanitize_for_public(agent, 'agent', owner_perms)
    
    # Authenticated user view
    from modules.models import User as MockUser
    mock_auth_user = MockUser(id=99999, email="test@example.com", username="testuser", is_superuser=False)
    auth_perms = checker.check_agent_access(agent, mock_auth_user)
    auth_view = checker.sanitize_for_public(agent, 'agent', auth_perms)
    
    # Anonymous view
    anon_perms = checker.check_agent_access(agent, None, "127.0.0.1")
    anon_view = checker.sanitize_for_public(agent, 'agent', anon_perms)
    
    return {
        "owner_view": owner_view,
        "authenticated_view": auth_view,
        "anonymous_view": anon_view,
        "warnings": [
            "Your system prompt/instructions are never exposed publicly.",
            "Internal persona is not shown - use public_description for public info.",
            "Agent access level inherits from ecosystem unless explicitly overridden."
        ]
    }


# ============================================================
# QUICK ACTIONS
# ============================================================

@router.post("/ecosystems/{ecosystem_id}/make-public")
async def make_ecosystem_public(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_ecosystem_admin)
):
    """
    Quick action: Make ecosystem public (interactive, listed).
    
    This is a convenience endpoint for the common case of making
    an ecosystem publicly accessible.
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    ecosystem.access_level = 'public'
    ecosystem.listed = True
    ecosystem.indexable = False  # Don't enable SEO by default
    ecosystem.interaction_policy = {
        "default_chat_policy": "rate_limited",
        "default_fork_policy": "disabled",
        "allow_anonymous": True
    }
    
    db.commit()
    
    return {
        "success": True,
        "message": "Ecosystem is now public and listed!",
        "next_steps": [
            "Add tags and categories to improve discoverability",
            "Consider enabling specific agents for public chat",
            "Enable SEO (indexable) if you want search engine visibility"
        ]
    }


@router.post("/ecosystems/{ecosystem_id}/make-private")
async def make_ecosystem_private(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_ecosystem_admin)
):
    """Quick action: Make ecosystem private (members only)."""
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    ecosystem.access_level = 'private'
    ecosystem.listed = False
    ecosystem.indexable = False
    
    db.commit()
    
    return {
        "success": True,
        "message": "Ecosystem is now private (members only)"
    }


@router.post("/agents/{agent_id}/enable-chat")
async def enable_agent_chat(
    agent_id: int,
    rate_limit_per_hour: int = 10,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """Quick action: Enable public chat for an agent."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Check permissions
    if agent.ecosystem:
        checker = AccessPolicyChecker(db)
        if not checker._is_ecosystem_owner_or_admin(agent.ecosystem, user):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
    
    agent.chat_policy = 'rate_limited'
    agent.chat_rate_limits = {"per_hour": rate_limit_per_hour, "per_day": rate_limit_per_hour * 10}
    agent.listed = True
    
    # If agent is private, suggest making it at least interactive
    if agent.access_level == 'private':
        agent.access_level = 'interactive'
    
    db.commit()
    
    return {
        "success": True,
        "message": f"Public chat enabled for {agent.name}!",
        "rate_limit": f"{rate_limit_per_hour} chats per hour",
        "note": "Agent access level set to 'interactive' to allow public access"
    }
