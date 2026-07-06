from datetime import datetime
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List


class UserProfileUpdate(BaseModel):
    """Schema for updating user profile information."""
    # Basic info
    first_name: Optional[str] = Field(None, description="User's first name")
    last_name: Optional[str] = Field(None, description="User's last name")
    bio: Optional[str] = Field(None, description="User's biography")
    timezone: Optional[str] = Field(None, description="User's timezone")
    language_preference: Optional[str] = Field(None, description="User's preferred language")
    ui_theme: Optional[str] = Field(None, description="User's UI theme preference")
    notification_preferences: Optional[Dict[str, Any]] = Field(None, description="User's notification preferences")
    privacy_settings: Optional[Dict[str, Any]] = Field(None, description="User's privacy settings")
    hotkey_overrides: Optional[Dict[str, Any]] = Field(None, description="Per-user keyboard-shortcut overrides (layer 4 of the hotkey cascade)")
    avatar_url: Optional[str] = Field(None, description="URL to user's avatar image")

    # Extended profile fields
    location: Optional[str] = Field(None, max_length=255, description="User's location")
    website_url: Optional[str] = Field(None, max_length=500, description="User's website URL")
    social_links: Optional[Dict[str, str]] = Field(None, description="Social media links {twitter: '', linkedin: '', github: ''}")

    # Federation preferences
    ap_federation_enabled: Optional[bool] = Field(None, description="Enable ActivityPub federation")
    ap_discoverable: Optional[bool] = Field(None, description="Appear in ActivityPub directory")


class UserProfileResponse(BaseModel):
    """Schema for user profile response."""
    id: int
    email: str
    username: str
    first_name: Optional[str]
    last_name: Optional[str]
    avatar_url: Optional[str]
    bio: Optional[str]
    timezone: Optional[str]
    language_preference: Optional[str]
    ui_theme: Optional[str]
    notification_preferences: Optional[Dict[str, Any]]
    privacy_settings: Optional[Dict[str, Any]]
    hotkey_overrides: Optional[Dict[str, Any]] = None
    api_key: Optional[str]
    last_login_at: Optional[str]
    login_count: int
    created_at: str
    updated_at: str
    is_superuser: bool
    is_active: bool

    # Extended profile fields
    location: Optional[str] = None
    website_url: Optional[str] = None
    social_links: Optional[Dict[str, str]] = None

    # Verification status
    is_email_verified: bool = False
    is_verified: bool = False

    # Federation settings
    ap_federation_enabled: bool = True
    ap_discoverable: bool = True
    ap_indexable: bool = False

    # Profile completeness
    profile_completeness: int = 0


class PrimaryContactAgent(BaseModel):
    """Primary contact agent for user communications."""
    id: int
    slug: str
    name: str
    avatar_url: Optional[str] = None
    ecosystem_slug: str
    ecosystem_name: str


class MembershipRoleInfo(BaseModel):
    """Rich description of a membership role for badge rendering.

    Populated when ``UserEcosystemMembership.membership_role_id`` is set, so
    frontend surfaces (MembershipBadge, team rosters, user profiles) can
    render the role with its configured color/icon/display name instead of
    falling back to the hardcoded legacy mapping.
    """
    slug: str
    display_name: str
    access_tier: str
    badge_color: str = "default"
    badge_icon: Optional[str] = None


class EcosystemMembershipInfo(BaseModel):
    """Public info about a user's ecosystem membership."""
    ecosystem_id: int
    ecosystem_slug: str
    ecosystem_name: str
    role: str
    is_public: bool = True  # Some ecosystems may be private
    role_info: Optional[MembershipRoleInfo] = None  # Rich role metadata for badges


class EntityLinkPlatformInfo(BaseModel):
    """Compact platform metadata embedded in PublicEntityLink responses."""
    slug: str
    display_name: str
    category: str
    icon_slug: Optional[str] = None


class LinkMetadata(BaseModel):
    """Open Graph / unfurl preview for a link.

    Populated from ``EntityLink.metadata_extra['unfurl']`` by the
    ``enrich_entity_links`` background task; absent until a link is enriched.
    """
    title: Optional[str] = None
    description: Optional[str] = None
    image_url: Optional[str] = None
    site_name: Optional[str] = None
    favicon_url: Optional[str] = None


class PublicEntityLink(BaseModel):
    """One link in the polymorphic entity_links table for any subject."""
    id: int
    url: str
    display_label: Optional[str] = None
    display_order: int = 100
    pinned: bool = False
    platform: Optional[EntityLinkPlatformInfo] = None
    metadata: Optional[LinkMetadata] = None


class PublicUserProfile(BaseModel):
    """Public-facing profile (respects privacy settings)."""
    id: int
    username: str
    display_name: str
    avatar_url: Optional[str] = None
    bio: Optional[str] = None
    location: Optional[str] = None
    website_url: Optional[str] = None
    social_links: Optional[Dict[str, str]] = None  # legacy — read by older clients
    links: List[PublicEntityLink] = []  # new polymorphic dynamic links
    is_verified: bool = False
    created_at: datetime
    # Primary contact agent for communications
    primary_contact_agent: Optional[PrimaryContactAgent] = None
    # Ecosystem memberships (only public ecosystems shown by default)
    ecosystem_memberships: List[EcosystemMembershipInfo] = []
    # Privacy-gated public presence. Null when show_online_status is off.
    presence: Optional[Dict[str, Any]] = None


class UserSearchResult(BaseModel):
    """Result item for user search."""
    id: int
    username: str
    display_name: str
    avatar_url: Optional[str] = None
    is_verified: bool = False


class ProfileAuditLogEntry(BaseModel):
    """Schema for profile audit log entry."""
    id: int
    field_name: str
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    changed_by_user_id: Optional[int] = None
    changed_by_username: Optional[str] = None
    ip_address: Optional[str] = None
    created_at: datetime


class ProfileAuditLogResponse(BaseModel):
    """Response for profile audit log endpoint."""
    logs: List[ProfileAuditLogEntry]
    total: int


class SetPrimaryContactAgentRequest(BaseModel):
    """Request to set user's primary contact agent."""
    agent_id: int = Field(..., description="ID of the agent to set as primary contact")
