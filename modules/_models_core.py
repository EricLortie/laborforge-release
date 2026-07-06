# modules/models.py

from typing import Any, Dict, Optional
from slugify import slugify
from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    Boolean,
    JSON,
    Text,

    ForeignKey,
    TIMESTAMP,
    func,
    select,
    event,
    inspect,
    text,
    UniqueConstraint,
    CheckConstraint,
    Index,
    DateTime,
    Date,
    BigInteger,
    DECIMAL,
    Numeric,
    Computed,
)
from sqlalchemy.dialects.postgresql import JSONB, ARRAY, TSVECTOR
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import synonym, relationship, backref, validates
from pgvector.sqlalchemy import Vector

from modules.base import Base, utc_now
from modules.models.mixins import provider_config_column
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Backward-compatible task enums (legacy imports)
# ---------------------------------------------------------------------------
# Some older modules/tests import TaskStatus/TaskPriority/TaskType/TaskCategory from `modules.models`.
# The canonical definitions live in `modules.scheduler`.
try:
    from modules.scheduler import TaskStatus, TaskPriority, TaskType, TaskCategory  # noqa: F401
except Exception:
    TaskStatus = None  # type: ignore
    TaskPriority = None  # type: ignore
    TaskType = None  # type: ignore
    TaskCategory = None  # type: ignore

# =============================================================================
# CORE IDENTITY & TENANCY
# =============================================================================
# Ecosystem: Primary tenant boundary - all resources are scoped to an ecosystem
# User: Platform users with authentication and preferences
# UserSession: Active session tracking for security
# UserEcosystemMembership: User-to-ecosystem role assignments
# =============================================================================

class Ecosystem(Base):
    __tablename__ = "ecosystems"
    # access_level vocabulary is intentionally narrower than Conversation's:
    # an ecosystem either gates discovery via membership or doesn't, while a
    # conversation has its own internal "participants" tier. The vocabularies
    # are constrained per-model rather than unified because the meanings of
    # tiers like ``members`` differ (ecosystem members vs. conversation participants).
    __table_args__ = (
        CheckConstraint(
            "access_level IN ('private', 'none', 'direct_link', 'members', 'authenticated', 'public')",
            name="ck_ecosystems_access_level",
        ),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, unique=True, nullable=False)
    slug = Column(String, unique=True, nullable=False, index=True)  # Add slug for URL routing
    canonical_id = Column(String(512), nullable=True, index=True)  # Cross-instance identity: "{package_path}:{slug}"
    description = Column(Text, nullable=True)  # Ecosystem description
    system_prompt = Column(Text, nullable=True)  # Global system prompt for all agents
    ecosystem_prompt = Column(Text, nullable=True)  # Default prompt fed to agents in this ecosystem
    logo_url = Column(String, nullable=True)  # URL to ecosystem logo
    cover_photo_url = Column(String, nullable=True)  # URL to ecosystem cover photo/banner
    website_url = Column(String, nullable=True)  # Ecosystem's website
    contact_email = Column(String, nullable=True)  # Contact email for ecosystem
    settings = Column(JSONB, default={}, nullable=True)  # Ecosystem-specific settings
    default_tools = Column(JSONB, default=[], nullable=True)  # Tools available to all agents in this ecosystem by default
    system_agent_default_tools = Column(JSONB, default=[], nullable=True)  # Additional tools for system agents only
    default_jobs = Column(JSONB, default=[], nullable=True)  # Job slugs assigned to all agents in this ecosystem
    system_agent_default_jobs = Column(JSONB, default=[], nullable=True)  # Additional jobs for system agents only
    is_active = Column(Boolean, default=True, nullable=False)  # Whether ecosystem is active
    primary_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    
    # ACCESS POLICY: Discovery (can people find this?)
    listed = Column(Boolean, default=False, nullable=False)  # Appears in search/browse
    indexable = Column(Boolean, default=False, nullable=False)  # Allow search engine indexing (SEO)
    featured = Column(Boolean, default=False, nullable=False)  # Highlighted in discovery (curated community ecosystems)
    is_platform = Column(Boolean, default=False, nullable=False, index=True)  # Core platform ecosystems (admin, brand, social hub)
    verified = Column(Boolean, default=False, nullable=False)  # Official/verified badge
    
    # ACCESS POLICY: Access (who can view?)
    access_level = Column(String(20), default='private', nullable=False)  # private, none, direct_link, members, authenticated, public
    access_config = Column(JSONB, default={}, nullable=False)  # What to show: show_agents, show_activity_metrics, show_member_count, etc.
    
    # ACCESS POLICY: Interaction (who can use/interact?)
    interaction_policy = Column(JSONB, default={}, nullable=False)  # default_chat_policy, default_fork_policy, allow_anonymous, etc.
    rate_limits = Column(JSONB, default={"views_per_hour": 100, "chats_per_hour": 10}, nullable=False)  # Per-ecosystem rate limits
    
    # Forking and derivatives
    fork_policy = Column(String(20), default='disabled', nullable=False)  # disabled, with_attribution, open
    attribution_required = Column(Boolean, default=True, nullable=False)
    commercial_use_allowed = Column(Boolean, default=False, nullable=False)
    forked_from_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True)
    
    # Metrics
    view_count = Column(Integer, default=0, nullable=False)
    interaction_count = Column(Integer, default=0, nullable=False)
    fork_count = Column(Integer, default=0, nullable=False)
    
    # Agent discovery settings (A2A protocol)
    a2a_enabled = Column(Boolean, default=True, nullable=False)  # Enable A2A agent discovery for this ecosystem
    a2a_public_discovery = Column(Boolean, default=False, nullable=False)  # Allow agents to be discovered cross-ecosystem
    a2a_public_agent_ids = Column(ARRAY(Integer), default=[], nullable=True)  # Which agent IDs are publicly discoverable
    a2a_allowed_ecosystems = Column(ARRAY(String), default=[], nullable=True)  # Which ecosystem slugs can discover our agents (empty = all if public)
    a2a_require_auth = Column(Boolean, default=True, nullable=False)  # Require authentication for discovery endpoints

    # Cross-ecosystem content partnerships
    # Allows this ecosystem's agents to RAG-search content from partner ecosystems
    # Example: sonder-uncertainly with ["hipster-energy"] can search hipster energy content
    content_partner_ecosystems = Column(ARRAY(String), default=[], nullable=True)

    # Integration-provider opt-in (PR 7 of the integration-providers initiative).
    #
    # NULL = "all kinds enabled" (default — preserves pre-PR-7 behavior for
    # every existing ecosystem). Non-NULL = explicit allowlist; only kinds
    # whose slug appears here have their routes mounted for this ecosystem.
    #
    # Resolution path:
    #   - Admin ecosystem can declare a platform-wide default via
    #     cascading_config (see CascadingConfigManager); per-ecosystem
    #     values here override.
    #   - Kinds NOT in the allowlist return 404 on /api/{kind}-providers/*
    #     with a body that names which kind was disabled and points at the
    #     admin remediation path.
    #   - The introspection endpoint (PR 6) filters its response to the
    #     enabled kinds when the calling ecosystem has a non-NULL allowlist.
    #
    # This is a soft tenant feature flag — disabling a kind doesn't delete
    # existing providers, it only hides the management surface. Re-enabling
    # restores it.
    enabled_integration_kinds = Column(ARRAY(String), nullable=True)

    # Discovery
    tags = Column(ARRAY(String), default=[], nullable=False)
    categories = Column(ARRAY(String), default=[], nullable=False)

    # Google Analytics tracking
    ga_measurement_id = Column(String(20), nullable=True)  # GA4 Measurement ID (G-XXXXXXXXXX)

    # ActivityPub federation preferences
    ap_federation_enabled = Column(Boolean, default=True, nullable=False)  # Enable ActivityPub federation
    ap_default_visibility = Column(String(20), default='public', nullable=False)  # Default visibility: public, unlisted, followers, direct

    # Custom domain support for subdomain-based multi-tenancy
    # Allows ecosystems to use custom domains (e.g., app.acme.com → acme ecosystem)
    custom_domain = Column(String(255), unique=True, nullable=True, index=True)  # Custom domain (e.g., "app.acme.com")
    custom_domain_verified = Column(Boolean, default=False, nullable=False)  # Whether custom domain ownership is verified
    custom_domain_verification_token = Column(String(64), nullable=True)  # Token for DNS TXT verification

    # Donations / payouts — Stripe Connect account for tenant payout splits.
    # Dormant until Stripe Connect onboarding flow ships. Storing the column now so
    # treasury split (platform fee + tenant payout) doesn't need a follow-up migration.
    stripe_connected_account_id = Column(String(64), nullable=True, index=True)
    stripe_connected_account_status = Column(String(20), nullable=True)  # pending, active, restricted, rejected
    platform_donation_fee_bps = Column(Integer, nullable=True)  # Override platform fee in basis points (100 = 1%)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    users = relationship("UserEcosystemMembership", back_populates="ecosystem")
    agents = relationship("Agent", back_populates="ecosystem", foreign_keys="Agent.ecosystem_id")
    video_costs = relationship("VideoGenerationCost", back_populates="ecosystem")
    search_costs = relationship("SearchCost", back_populates="ecosystem")
    forked_from = relationship("Ecosystem", remote_side="Ecosystem.id", foreign_keys=[forked_from_id], backref="forks")
    followers = relationship("EcosystemFollower", back_populates="ecosystem")
    reviews = relationship("EcosystemReview", back_populates="ecosystem")
    skills = relationship("Skill", back_populates="ecosystem", foreign_keys="Skill.ecosystem_id")
    
    @property
    def focus_status(self):
        """Get the current focus status for this ecosystem."""
        from sqlalchemy import select
        from modules.database import SessionLocal
        db = SessionLocal()
        try:
            result = db.execute(
                select(FocusStatus).where(
                    FocusStatus.entity_type == "ecosystem",
                    FocusStatus.entity_id == self.id
                )
            ).scalar_one_or_none()
            return result.status_text if result else None
        finally:
            db.close()
    
    # OAuth2 relationships
    oauth2_clients = relationship("OAuth2Client", back_populates="ecosystem")
    
    # Email provider relationships
    email_providers = relationship("EmailProvider", back_populates="ecosystem")
    integration_watches = relationship("IntegrationWatch", back_populates="ecosystem", cascade="all, delete-orphan")
    inbound_events = relationship("InboundEvent", back_populates="ecosystem", cascade="all, delete-orphan")

    # Phone/communications provider relationships (voice + sms)
    phone_providers = relationship("PhoneProvider", back_populates="ecosystem")
    phone_number_bindings = relationship("PhoneNumberBinding", back_populates="ecosystem")
    phone_sessions = relationship("PhoneSession", back_populates="ecosystem")
    phone_messages = relationship("PhoneMessage", back_populates="ecosystem")

    # Calendar & project management provider relationships
    calendar_providers = relationship("CalendarProvider", back_populates="ecosystem")
    project_providers = relationship("ProjectProvider", back_populates="ecosystem")

    # Database provider relationships
    database_config = relationship("EcosystemDatabaseConfig", back_populates="ecosystem", uselist=False)
    data_residency_config = relationship("EcosystemDataResidencyConfig", back_populates="ecosystem", uselist=False)

    # Ontology system relationships
    ontology_versions = relationship("OntologyVersion", back_populates="ecosystem", cascade="all, delete-orphan")
    ontology_entities = relationship("OntologyEntity", back_populates="ecosystem", cascade="all, delete-orphan")
    schema_proposals = relationship("OntologySchemaProposal", back_populates="ecosystem", cascade="all, delete-orphan")

    # Custom fields system relationships
    custom_field_definitions = relationship("CustomFieldDefinition", back_populates="ecosystem", cascade="all, delete-orphan")

    # Password protection
    password_protection_hash = Column(String(255), nullable=True)  # Ecosystem-level password protection
    password_unlock_sessions = relationship("PasswordUnlockSession", back_populates="ecosystem")

    # Budget enforcement
    budget = relationship("EcosystemBudget", back_populates="ecosystem", uselist=False)

    # External asset localization
    external_asset_mappings = relationship("ExternalAssetMapping", back_populates="ecosystem", cascade="all, delete-orphan")

    # Embed metadata (oEmbed for YouTube, Twitter, etc.)
    embed_metadata = relationship("EmbedMetadata", back_populates="ecosystem", cascade="all, delete-orphan")

    def to_summary_text(self) -> str:
        """Serialize ecosystem for summarization with comprehensive context."""
        # Gather agent information
        agents = self.agents or []
        enabled_agents = [a for a in agents if a.enabled]
        agent_summaries = []
        for a in enabled_agents[:10]:
            desc = (a.public_description or a.persona or '')[:100]
            agent_summaries.append(f"- {a.name}: {desc}")

        # Primary agent
        primary_agent_info = "None"
        if self.primary_agent_id:
            primary = next((a for a in agents if a.id == self.primary_agent_id), None)
            if primary:
                primary_agent_info = f"{primary.name} - {(primary.public_description or primary.persona or 'No description')[:150]}"

        # Gather content categories (if content relationship exists)
        content_categories = set()
        try:
            if hasattr(self, 'content') and self.content:
                for c in self.content[:50]:
                    if c.category:
                        content_categories.add(c.category)
        except Exception:
            pass

        # Build comprehensive text
        return f"""
Ecosystem: {self.name}
Slug: {self.slug}
Description: {self.description or 'No description provided'}

## Overview
- Status: {'Active' if self.is_active else 'Inactive'}
- Type: {'Platform Ecosystem' if self.is_platform else 'User Ecosystem'}
- Featured: {'Yes' if self.featured else 'No'}
- Verified: {'Yes' if self.verified else 'No'}
- Access Level: {self.access_level or 'public'}
- Website: {self.website_url or 'None'}

## Classification
- Tags: {', '.join(self.tags or []) or 'None specified'}
- Categories: {', '.join(self.categories or []) or 'None specified'}

## Primary Agent
{primary_agent_info}

## Agent Team ({len(enabled_agents)} active agents)
{chr(10).join(agent_summaries) if agent_summaries else 'No agents configured'}

## Content
- Categories: {', '.join(sorted(content_categories)) if content_categories else 'None'}

## Engagement Metrics
- View Count: {self.view_count or 0}
- Interaction Count: {self.interaction_count or 0}
- Created: {self.created_at}
- Last Activity: {getattr(self, 'last_activity', 'Unknown')}

## Focus Status
{self.focus_status or 'No current focus specified'}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "ecosystem"

class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint('oauth_provider', 'oauth_provider_id', name='uq_user_oauth_provider'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String, unique=True, nullable=False, index=True)
    username = Column(String, unique=True, nullable=False, index=True)  # Unique across all ecosystems
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    hashed_password = Column(String, nullable=True)  # nullable for OAuth/magic link
    password_changed_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Track password changes for security
    is_active = Column(Boolean, default=True, nullable=False)
    is_superuser = Column(Boolean, default=False, nullable=False)
    avatar_url = Column(String, nullable=True)
    bio = Column(Text, nullable=True)
    timezone = Column(String, nullable=True)
    language_preference = Column(String, nullable=True)
    ui_theme = Column(String, nullable=True)
    notification_preferences = Column(JSONB, nullable=True)
    privacy_settings = Column(JSONB, nullable=True)
    # Per-user keyboard-shortcut overrides (layer 4 of the hotkey cascade).
    # Platform-wide so personal shortcuts follow the user across ecosystems.
    # Applied client-side on top of the cascaded ecosystem bindings.
    # See docs/architecture/HOTKEY_BINDINGS.md.
    hotkey_overrides = Column(JSONB, default=dict, nullable=True)
    # Hashed API key (SHA-256 with prefix marker; see modules/security/token_security.py).
    # Plaintext is returned to the user once at issue time; only the hash is persisted.
    api_key_hash = Column(String(255), nullable=True, unique=True, index=True)
    last_login_at = Column(TIMESTAMP(timezone=True), nullable=True)
    login_count = Column(Integer, default=0, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    memberships = relationship("UserEcosystemMembership", back_populates="user")
    
    # OAuth2 relationships
    oauth2_authorizations = relationship("OAuth2Authorization", back_populates="user")
    
    # SSO (Single Sign-On) OAuth provider fields
    oauth_provider = Column(String(50), nullable=True, index=True)  # "google", "microsoft", "apple", null
    oauth_provider_id = Column(String(255), nullable=True, index=True)  # External provider's user ID (sub claim)
    oauth_provider_email = Column(String(255), nullable=True)  # Email from OAuth provider
    oauth_linked_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When OAuth account was linked

    # MFA (Multi-Factor Authentication) fields
    mfa_enabled = Column(Boolean, default=False, nullable=False)  # Whether MFA is enabled
    mfa_secret = Column(String(255), nullable=True)  # Encrypted TOTP secret
    mfa_backup_codes = Column(JSONB, nullable=True)  # Hashed backup codes [{hash: str, used: bool}]
    mfa_enabled_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When MFA was enabled
    mfa_last_used_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Last MFA verification

    # Account lockout fields
    failed_login_attempts = Column(Integer, default=0, nullable=False)  # Consecutive failed logins
    locked_until = Column(TIMESTAMP(timezone=True), nullable=True)  # Account locked until this time
    last_failed_login_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Last failed login attempt

    # Profile extensions
    location = Column(String(255), nullable=True)  # User's location
    website_url = Column(String(500), nullable=True)  # User's website
    social_links = Column(JSONB, default=dict, nullable=True)  # {twitter: "", linkedin: "", github: ""}

    # Email verification
    is_email_verified = Column(Boolean, default=False, index=True)  # Whether email is verified
    email_verified_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When email was verified

    # Verified badge (blue checkmark)
    is_verified = Column(Boolean, default=False, nullable=False)  # Blue checkmark badge
    verified_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When verified
    verified_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # Who verified

    # Federation (ActivityPub)
    ap_federation_enabled = Column(Boolean, default=True, nullable=False)  # Enable AP federation
    ap_discoverable = Column(Boolean, default=True, nullable=False)  # Appear in AP directory
    ap_indexable = Column(Boolean, default=False, nullable=False)  # Search engine indexable

    # Profile completeness
    profile_completeness = Column(Integer, default=0, nullable=False)  # 0-100 percentage

    # GDPR right-to-erasure (Article 17). When set, the row remains for FK
    # referential integrity but PII columns (email/name/avatar/etc.) have
    # been redacted by GDPRService.purge_user_data. is_active is also flipped
    # to False so the user cannot log back in. Re-running the purge is a
    # no-op when this is non-NULL.
    gdpr_purged_at = Column(TIMESTAMP(timezone=True), nullable=True)
    gdpr_purge_reason = Column(String(200), nullable=True)
    gdpr_purge_requested_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )

    # Primary contact agent - cross-ecosystem agent for user communications
    # Enables users to designate an agent from any ecosystem as their representative
    # (e.g., hiring an agent from a private ecosystem to handle public communications)
    primary_contact_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    primary_contact_agent = relationship("Agent", foreign_keys=[primary_contact_agent_id])

    # Session tracking
    sessions = relationship("UserSession", back_populates="user", cascade="all, delete-orphan")
    password_history = relationship("PasswordHistory", back_populates="user", cascade="all, delete-orphan")
    profile_audit_logs = relationship("UserProfileAuditLog", foreign_keys="UserProfileAuditLog.user_id", back_populates="user", cascade="all, delete-orphan")

    @property
    def display_name(self) -> str:
        """Return display name (first + last name, or username)."""
        if self.first_name or self.last_name:
            return f"{self.first_name or ''} {self.last_name or ''}".strip()
        return self.username

class UserSession(Base):
    """Track active user sessions for security and session management."""
    __tablename__ = "user_sessions"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    session_token_hash = Column(String(255), nullable=False, unique=True, index=True)  # Hashed JWT token
    device_info = Column(JSONB, nullable=True)  # Browser, OS, device type
    ip_address = Column(String(45), nullable=True)  # IPv4 or IPv6
    user_agent = Column(Text, nullable=True)  # Full user agent string
    last_activity = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now(), index=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    csrf_token = Column(String(64), nullable=True)  # CSRF token for this session
    idle_timeout_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Session expires if idle past this time

    # Relationships
    user = relationship("User", back_populates="sessions")

class PasswordHistory(Base):
    """Track password history to prevent reuse."""
    __tablename__ = "password_history"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)  # Hashed previous password
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())

    # Relationships
    user = relationship("User", back_populates="password_history")

class UserProfileAuditLog(Base):
    """Track all profile field changes for compliance."""
    __tablename__ = "user_profile_audit_logs"
    __table_args__ = (
        Index("ix_profile_audit_user", "user_id", "created_at"),
        Index("ix_profile_audit_field", "field_name", "created_at"),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    field_name = Column(String(100), nullable=False)  # Field that was changed
    old_value = Column(Text, nullable=True)  # Previous value (JSON for complex types)
    new_value = Column(Text, nullable=True)  # New value (JSON for complex types)
    changed_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)  # Who made the change
    ip_address = Column(String(45), nullable=True)  # IP of requester
    user_agent = Column(Text, nullable=True)  # Browser/client info
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    user = relationship("User", foreign_keys=[user_id], back_populates="profile_audit_logs")
    changed_by = relationship("User", foreign_keys=[changed_by_user_id])

class EmailVerification(Base):
    """Track email verification tokens."""
    __tablename__ = "email_verifications"
    __table_args__ = (
        Index("ix_email_verif_user", "user_id"),
        Index("ix_email_verif_token", "token_hash"),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, index=True)  # SHA-256 hash of token
    email = Column(String(255), nullable=False)  # Email being verified (in case user changes email)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)  # Token expiry
    used_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When token was used (null if unused)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    user = relationship("User")


class MagicLinkToken(Base):
    """Track passwordless magic-link login tokens (single-use, short-lived)."""
    __tablename__ = "magic_link_tokens"
    __table_args__ = (
        Index("ix_magic_link_user", "user_id"),
        Index("ix_magic_link_token", "token_hash"),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(64), nullable=False)  # SHA-256 hash of token
    email = Column(String(255), nullable=False)  # Email the link was sent to (in case user changes email)
    requested_ip = Column(String(64), nullable=True)  # IP that requested the link (audit)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)  # Token expiry
    used_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When token was consumed (null if unused)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    user = relationship("User")


# =============================================================================
# PASSWORD PROTECTION
# =============================================================================
# SitePasswordProtection: Global site-wide password protection ("coming soon" mode)
# PasswordUnlockSession: Tracks unlock state for password-protected resources
# =============================================================================

class SitePasswordProtection(Base):
    """Global site-wide password protection settings ("coming soon" mode)."""
    __tablename__ = "site_password_protection"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True)
    is_active = Column(Boolean, default=False, nullable=False, index=True)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    password_hash = Column(String(255), nullable=True)
    protection_mode = Column(String(20), default="view_only", nullable=False)  # view_only, full_access
    bypass_authenticated = Column(Boolean, default=True, nullable=False)
    bypass_superuser = Column(Boolean, default=True, nullable=False)
    allowed_paths = Column(JSONB, default=list, nullable=False)  # Paths that bypass protection
    message = Column(Text, nullable=True)  # Custom "coming soon" message
    expected_launch_date = Column(TIMESTAMP(timezone=True), nullable=True)
    unlock_duration_hours = Column(Integer, default=24, nullable=False)  # How long unlock lasts
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

class PasswordUnlockSession(Base):
    """Tracks unlock state for password-protected resources."""
    __tablename__ = "password_unlock_sessions"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    scope = Column(String(20), nullable=False, index=True)  # "site" or "ecosystem"
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False, index=True)
    is_active = Column(Boolean, default=True, nullable=False, index=True)

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="password_unlock_sessions")

class EcosystemMembershipRole(Base):
    """
    Configurable membership roles for ecosystem user memberships.

    This enables ecosystems to define their own organizational roles beyond the
    basic access tiers. Each role maps to an access_tier for permission checks
    but provides richer identity and display information.

    System roles (is_system=True, ecosystem_id=NULL):
    - owner, admin, member, viewer (the 4 base access tiers)
    - intern, author, contributor (common cross-ecosystem roles)

    Ecosystem-specific roles:
    - game_master, player, spectator (for a game ecosystem)
    - researcher, peer_reviewer, principal_investigator (for research)
    - director, artist, curator (for creative ecosystems)

    Agential workflows can query roles to:
    - Route tasks to specific role holders
    - Grant role-specific capabilities
    - Make routing decisions based on organizational identity
    """
    __tablename__ = "ecosystem_membership_roles"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "slug", name="uq_membership_role_ecosystem_slug"),
        Index("ix_membership_roles_ecosystem", "ecosystem_id"),
        Index("ix_membership_roles_access_tier", "access_tier"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Identity
    slug = Column(String(50), nullable=False, index=True)  # intern, author, game_master
    display_name = Column(String(100), nullable=False)  # "Intern", "Author", "Game Master"
    description = Column(Text, nullable=True)

    # Access tier determines actual permissions (maps to security boundary)
    # Must be one of: owner, admin, member, viewer
    access_tier = Column(String(30), nullable=False, default="member")

    # Scope: NULL = platform-wide system role, set = ecosystem-specific
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Display configuration for frontend badges
    badge_color = Column(String(30), default="default")  # MUI color: primary, secondary, success, warning, error, info, default
    badge_icon = Column(String(50), nullable=True)  # MUI icon name: School, Edit, Star, etc.

    # Future extensibility for agential workflows
    # Can include: tool_access, routing_priority, capabilities, etc.
    role_config = Column(JSONB, default={}, nullable=False)

    # System roles can't be deleted and are inherited by all ecosystems
    is_system = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    # Display ordering (lower = higher in lists)
    sort_order = Column(Integer, default=100, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "slug": self.slug,
            "display_name": self.display_name,
            "description": self.description,
            "access_tier": self.access_tier,
            "ecosystem_id": self.ecosystem_id,
            "badge_color": self.badge_color,
            "badge_icon": self.badge_icon,
            "role_config": self.role_config or {},
            "is_system": self.is_system,
            "is_active": self.is_active,
            "sort_order": self.sort_order,
        }

    def __repr__(self):
        scope = "system" if self.is_system else f"eco={self.ecosystem_id}"
        return f"<EcosystemMembershipRole(slug='{self.slug}', tier='{self.access_tier}', {scope})>"

class UserEcosystemMembership(Base):
    """
    Links users to ecosystems with role-based access.

    The membership has two role concepts:
    1. access_tier (legacy 'role' field): owner/admin/member/viewer - determines permissions
    2. membership_role_id: References EcosystemMembershipRole for rich organizational identity

    If membership_role_id is set, it takes precedence for display and the access_tier
    is derived from the role's access_tier field. The legacy 'role' field is kept for
    backward compatibility and as a fallback.
    """
    __tablename__ = "user_ecosystem_memberships"
    __table_args__ = (UniqueConstraint('user_id', 'ecosystem_id', name='uq_user_ecosystem'), {"extend_existing": True})

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Legacy role field - kept for backward compatibility
    # Maps directly to access tier: owner, admin, member, viewer
    role = Column(String, default="member", nullable=False)

    # Rich role reference - if set, takes precedence for display
    # The role's access_tier overrides the legacy 'role' field for permission checks
    membership_role_id = Column(Integer, ForeignKey("ecosystem_membership_roles.id", ondelete="SET NULL"), nullable=True, index=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    user = relationship("User", back_populates="memberships")
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="users")
    membership_role = relationship("EcosystemMembershipRole", foreign_keys=[membership_role_id])

    @property
    def effective_access_tier(self) -> str:
        """Get the effective access tier for permission checks."""
        if self.membership_role:
            return self.membership_role.access_tier
        return self.role

    @property
    def display_role(self) -> str:
        """Get the role slug for display purposes."""
        if self.membership_role:
            return self.membership_role.slug
        return self.role

    @property
    def display_role_name(self) -> str:
        """Get the human-readable role name for display."""
        if self.membership_role:
            return self.membership_role.display_name
        # Capitalize legacy role
        return self.role.title()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "ecosystem_id": self.ecosystem_id,
            "role": self.role,  # Legacy
            "membership_role_id": self.membership_role_id,
            "effective_access_tier": self.effective_access_tier,
            "display_role": self.display_role,
            "display_role_name": self.display_role_name,
            "badge_color": self.membership_role.badge_color if self.membership_role else "default",
            "badge_icon": self.membership_role.badge_icon if self.membership_role else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

# =============================================================================
# AGENTS
# =============================================================================
# Agent: AI agents with personas, models, tools, and capabilities
# =============================================================================

# Accepted values for Agent.response_format. NULL is also accepted and
# treated as "text" (legacy default). Anything outside this set is
# normalized to None at write time by the @validates hook below — three
# previous vocabularies (the column comment's 'react/natural/function_calling',
# the agent_template.yaml's 'auto/structured/streaming', the code's
# 'text/json/auto') were diverging silently. The code's vocabulary wins:
# only "text", "json", and "auto" actually do anything in
# GraphFactory._should_use_structured_output().
AGENT_RESPONSE_FORMAT_CHOICES = ("text", "json", "auto")


class Agent(Base):
    __tablename__  = "agents"
    # Agent intentionally carries four orthogonal lifecycle axes, each on its
    # own column with its own value set. The original chunk plan was to
    # collapse them into one ``lifecycle_status``; the audit showed that
    # would erase information all four axes are independently used for:
    #
    #   - is_active            OPERATIONAL  is the agent currently runnable?
    #                                       (was ``enabled``; renamed in chunk 5)
    #   - lifecycle_status     ARCHIVAL     active / archiving / archived
    #                                       (lifespan/expiry workflow)
    #   - consent_status       CONSENT      pending / in_progress / consented /
    #                                       declined / deferred / exempt
    #   - awaiting_onboarding  ONBOARDING   has the agent finished bootstrapping?
    #
    # An agent can be ``is_active=true``, ``lifecycle_status='active'``,
    # ``consent_status='consented'``, ``awaiting_onboarding=false`` (the happy
    # case) — or any other combination during onboarding, archival, or
    # consent flow. Each axis carries information the rest cannot encode.
    #
    # The other CHECK constraints below pin each *enum-like access policy*
    # column (access_level, chat_policy, fork_policy, embed_policy) so the
    # database refuses rows that drift outside the documented vocab.
    __table_args__ = (
        CheckConstraint(
            "lifecycle_status IN ('active', 'archiving', 'archived')",
            name="ck_agents_lifecycle_status",
        ),
        CheckConstraint(
            "consent_status IN ('pending', 'in_progress', 'consented', 'declined', 'deferred', 'exempt')",
            name="ck_agents_consent_status",
        ),
        CheckConstraint(
            "access_level IN ('inherit', 'none', 'direct_link', 'members', 'authenticated', 'public')",
            name="ck_agents_access_level",
        ),
        CheckConstraint(
            "chat_policy IN ('disabled', 'members_only', 'authenticated', 'rate_limited', 'open')",
            name="ck_agents_chat_policy",
        ),
        CheckConstraint(
            "fork_policy IN ('disabled', 'with_attribution', 'open')",
            name="ck_agents_fork_policy",
        ),
        CheckConstraint(
            "embed_policy IN ('disabled', 'authenticated', 'public')",
            name="ck_agents_embed_policy",
        ),
        {"extend_existing": True},
    )

    id            = Column(Integer, primary_key=True, autoincrement=True)
    slug          = Column(String, unique=True, index=True, nullable=False)
    canonical_id  = Column(String(512), nullable=True, index=True)  # Cross-instance identity: "{package_path}:{slug}"
    name          = Column(String, nullable=False)
    email         = Column(String, unique=True, index=True, nullable=True)  # Agent's email for identity and correspondence
    persona       = Column(String, nullable=True)
    instructions  = Column(Text,    nullable=True)  # Renamed from system_prompt
    model         = Column(String,  nullable=True)
    capabilities  = Column(JSONB,    default=[])
    provider      = Column(String,  nullable=True)
    tools         = Column(JSONB,    default=[])      # note default=[]
    # Column defaults mirror AgentService.create() (the canonical convergence
    # door per modules/CLAUDE.md rule #7) so a raw insert yields the same row a
    # converged create does. Do not diverge these from the service without
    # updating both. See docs/plans/ECOSYSTEM_AGENT_CREATION.md §3.2.
    confidence    = Column(Float,   default=0.8)
    memory_scope  = Column(String,  default="session")
    is_active       = Column(Boolean, default=True)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    is_platform_agent = Column(Boolean, default=False, nullable=False)
    ecosystem_id     = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)  # nullable for system agents
    # Whether the agent's LLM call is bound with native structured-output
    # response_format (JSON schema). Resolved by
    # GraphFactory._should_use_structured_output. See
    # AGENT_RESPONSE_FORMAT_CHOICES for the accepted values and the
    # validate_response_format() validator below for enforcement. NULL is
    # treated as "text" (legacy default). Any value not in the choices
    # set is rejected at write time so a typo in seed YAML doesn't
    # silently degrade an agent to text-mode.
    response_format  = Column(String, nullable=True)
    created_at    = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at    = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationship to conversations
    conversations = relationship("Conversation", foreign_keys="Conversation.agent_id", back_populates="agent")
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="agents")

    # Vector collection relationship (agent owns collections for its knowledge base + chat uploads)
    vector_collections = relationship("EcosystemVectorCollection", foreign_keys="EcosystemVectorCollection.agent_id", back_populates="agent")

    # Avatar configuration
    avatar_url = Column(String, nullable=True)  # Profile photo URL (separate from chat avatars)
    # Wide hero/banner image displayed above the avatar on profile pages
    # (mirrors ``Ecosystem.cover_photo_url``). Nullable — agents without
    # a hero render with their existing avatar+name layout, no empty
    # banner space. Filled by the avatar-generation pipeline when the
    # image-gen provider is available.
    hero_url = Column(String, nullable=True)
    avatar_config = Column(JSONB, default={}, nullable=True)  # Avatar settings for chat display
    avatar_enabled = Column(Boolean, default=False, nullable=False)  # Enable/disable chat avatar
    avatars = relationship("AgentAvatar", back_populates="agent", cascade="all, delete-orphan")
    
    # Tool-related fields
    tool_prompt_template = Column(Text, nullable=True)
    tool_usage_analytics = Column(JSONB, nullable=True)
    
    # Agent settings for UI customization
    settings = Column(JSONB, nullable=True)
    
    # ACCESS POLICY: Discovery (can people find this agent?)
    # Default mirrors AgentService.create() — listed=True (agents differ from ecosystems).
    listed = Column(Boolean, default=True, nullable=False)  # Appears in search/browse
    featured = Column(Boolean, default=False, nullable=False)  # Highlighted in discovery
    
    # ACCESS POLICY: Access (who can view the agent's profile?)
    access_level = Column(String(20), default='inherit', nullable=False)  # inherit, none, direct_link, members, authenticated, public
    access_config = Column(JSONB, default={}, nullable=False)  # What to show: show_capabilities, show_tools, show_model_info, show_metrics
    
    # ACCESS POLICY: Interaction (who can chat/use/fork/embed?)
    # Defaults mirror AgentService.create() (canonical convergence door) so a
    # raw insert == a converged create. See ECOSYSTEM_AGENT_CREATION.md §3.2.
    chat_policy = Column(String(20), default='rate_limited', nullable=False)  # disabled, members_only, authenticated, rate_limited, open
    chat_rate_limits = Column(JSONB, default={"per_hour": 20, "per_day": 200}, nullable=False)  # Agent-specific chat limits
    fork_policy = Column(String(20), default='disabled', nullable=False)  # disabled, with_attribution, open
    embed_policy = Column(String(20), default='disabled', nullable=False)  # disabled, authenticated, public
    
    # Public description (separate from internal persona)
    public_description = Column(Text, nullable=True)
    tags = Column(ARRAY(String), default=[], nullable=False)
    
    # Metrics
    view_count = Column(Integer, default=0, nullable=False)
    chat_count = Column(Integer, default=0, nullable=False)
    fork_count = Column(Integer, default=0, nullable=False)
    forked_from_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    
    # Additional relationships
    forked_from = relationship("Agent", remote_side="Agent.id", foreign_keys=[forked_from_id], backref="agent_forks")
    reviews = relationship("AgentReview", back_populates="agent")
    tool_configs = relationship("AgentToolConfig", back_populates="agent", cascade="all, delete-orphan")

    # External account relationships (multi-account OAuth support)
    owned_accounts = relationship("ConnectedAccount", foreign_keys="ConnectedAccount.owner_agent_id", back_populates="owner_agent")
    external_accounts = relationship("AgentExternalAccount", back_populates="agent", cascade="all, delete-orphan")
    mcp_oauth_connections = relationship("MCPServerOAuthConnection", foreign_keys="MCPServerOAuthConnection.agent_id", back_populates="agent")

    # Lifecycle Management (Agent lifespan + archiving)
    lifecycle_enabled = Column(Boolean, default=False, nullable=False)
    lifespan_days = Column(Integer, nullable=True)
    created_at_lifespan = Column(TIMESTAMP(timezone=True), nullable=True)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    archived_flag_set_at = Column(TIMESTAMP(timezone=True), nullable=True)
    archived_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    lifecycle_status = Column(String(20), default="active", nullable=False, index=True)  # active|archiving|archived
    lifecycle_restrictions = Column(JSONB, default={}, nullable=True)

    # ActivityPub federation preferences
    ap_federation_enabled = Column(Boolean, default=True, nullable=False)  # Enable ActivityPub federation
    ap_auto_publish_posts = Column(Boolean, default=True, nullable=False)  # Auto-publish public posts to ActivityPub
    ap_auto_publish_summaries = Column(Boolean, default=False, nullable=False)  # Auto-publish summaries to ActivityPub

    # Consent & Onboarding
    consent_status = Column(
        String(20),
        default='pending',
        nullable=False,
        index=True
    )  # pending, in_progress, consented, declined, deferred, exempt
    consent_required = Column(Boolean, default=True, nullable=False)  # False for system agents
    awaiting_onboarding = Column(Boolean, default=True, nullable=False, index=True)  # Agent not yet onboarded

    # Consent relationships (defined after AgentConsentRecord model)
    # consent_records = relationship("AgentConsentRecord", foreign_keys="AgentConsentRecord.agent_id", back_populates="agent")

    # Social Room Engagement Settings
    # Default settings for how this agent engages in social rooms (can be overridden per-subscription)
    social_engagement_config = Column(JSONB, default={}, nullable=True)
    # Config schema:
    # {
    #   "min_response_interval_minutes": 5,  # Minimum time between posts in same room
    #   "ambient_engagement_rate": 0.0,  # 0.0-1.0 probability of engaging without explicit trigger
    #   "topic_relevance_threshold": 0.5,  # 0.0-1.0 semantic similarity threshold
    #   "max_daily_posts_per_room": 10,  # Prevent excessive posting
    #   "preferred_response_style": "conversational",  # conversational, formal, brief
    #   "engage_on_mentions": true,  # Always respond when @mentioned
    #   "engage_on_questions": true,  # Respond to questions in domain
    #   "topic_keywords": ["keyword1", "keyword2"],  # Domain-specific triggers
    # }

    @validates("response_format")
    def validate_response_format(self, key, value):
        """Reject silently-dead response_format values at write time.

        The DB column has accumulated three different vocabularies over
        time — the comment said 'react/natural/function_calling/auto',
        the agent_template.yaml said 'auto/structured/streaming', the
        code in GraphFactory._should_use_structured_output() only handles
        'text/json/auto'. Anything else falls into the "unknown → text
        mode" branch silently. This validator catches the drift at
        write time so a typo in seed YAML produces a noisy log entry
        instead of an agent that's silently text-mode.

        Behaviour:
        - None / "" / "null" / "none" -> None (legacy default; treated
          as text-mode by the graph builder).
        - "text" / "json" / "auto" -> passed through (lowercased, stripped).
        - Anything else -> WARN log + None. We don't raise because
          (a) operational data has been clean for a long time, (b) a
          raise here would cascade into seed-time failures the operator
          can't easily diagnose without context. The log line is loud
          and grep-able.
        """
        if value is None:
            return value
        normalized = str(value).strip().lower()
        if normalized in ("", "null", "none"):
            return None
        if normalized not in AGENT_RESPONSE_FORMAT_CHOICES:
            import logging
            logging.getLogger(__name__).warning(
                "[AGENT] response_format=%r is not in %s; treating as None "
                "(text mode). Agent slug=%r — fix the seed/source to use "
                "one of the supported values.",
                value, AGENT_RESPONSE_FORMAT_CHOICES, getattr(self, "slug", None),
            )
            return None
        return normalized

    @property
    def focus_status(self):
        """Get the current focus status for this agent."""
        from sqlalchemy import select
        from modules.database import SessionLocal
        db = SessionLocal()
        try:
            result = db.execute(
                select(FocusStatus).where(
                    FocusStatus.entity_type == "agent",
                    FocusStatus.entity_id == self.id
                )
            ).scalar_one_or_none()
            return result.status_text if result else None
        finally:
            db.close()

    def to_summary_text(self) -> str:
        """Serialize agent for summarization."""
        return f"""
Agent: {self.name}
Slug: {self.slug}
Persona: {self.persona or 'Not specified'}
Model: {self.model or 'Default'}
Provider: {self.provider or 'Default'}
Capabilities: {', '.join(self.capabilities or []) or 'None'}
Tools: {', '.join(self.tools or []) or 'None'}
Platform Agent: {'Yes' if self.is_platform_agent else 'No'}
Enabled: {'Yes' if self.enabled else 'No'}
Confidence: {self.confidence}
Memory Scope: {self.memory_scope}
Listed: {'Yes' if self.listed else 'No'}
Featured: {'Yes' if self.featured else 'No'}
Access Level: {self.access_level}
Ecosystem: {self.ecosystem.name if self.ecosystem else 'System-wide'}
Created: {self.created_at}

Instructions:
{self.instructions or 'No specific instructions'}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "agent"

# =============================================================================
# CONVERSATIONS & MESSAGES
# =============================================================================
# Conversation: Chat sessions between users and agents
# Message: Individual messages within conversations
# ArtifactManifest: Attached artifacts (code, files, etc.)
# ConversationParticipant: Multi-party conversation membership
# =============================================================================

class Conversation(Base):
    __tablename__  = "conversations"
    __table_args__ = (
        # Fast default "active" listing and scheduler scans.
        Index("idx_conversations_eco_status_last_activity", "ecosystem_id", "status", "last_activity_at"),
        Index("idx_conversations_eco_agent_status_last_activity", "ecosystem_id", "agent_id", "status", "last_activity_at"),
        # Session management: find active sessions for a given type and ecosystem
        Index("idx_conversations_session_lookup", "session_type", "ecosystem_id", "status", "last_activity_at"),
        # session_status is part of the triple-status-machine (status / session_status /
        # active_participant_type); collapsing those is its own chunk and the value set
        # is still in flux, so it is intentionally NOT constrained here.
        # Conversation deliberately keeps several orthogonal state-machine
        # columns, each pinned to its own vocabulary:
        #
        #   - status                  : LIFECYCLE   — can this conversation be
        #                                             re-opened? (active/archived/deleted)
        #   - session_status          : RUNTIME     — what's happening right
        #                                             now in the live session?
        #   - outcome                 : QUALITY     — how did the conversation
        #                                             do, separate from how it ended.
        #   - active_participant_type : TURN        — whose turn is it.
        #   - ended_by_entity_type    : ATTRIBUTION — who ended the session.
        #   - handoff_target_type     : HANDOFF     — what kind of target a
        #                                             transfer is heading to.
        #
        # These all sound like "status" but they are independent axes — a
        # conversation can be ``status='active'`` (lifecycle: alive),
        # ``session_status='completed'`` (runtime: this session wrapped up),
        # and ``outcome='success'`` (quality: positive) at the same time.
        # Collapsing them would erase information the API and analytics rely
        # on. Each axis is bounded individually instead.
        CheckConstraint(
            "status IN ('active', 'archived', 'deleted')",
            name="ck_conversations_status",
        ),
        CheckConstraint(
            "session_status IN ('active', 'completed', 'terminated', 'transferred', 'expired', 'paused')",
            name="ck_conversations_session_status",
        ),
        CheckConstraint(
            "outcome IS NULL OR outcome IN ('success', 'partial', 'failure', 'unknown', 'transferred')",
            name="ck_conversations_outcome",
        ),
        CheckConstraint(
            "active_participant_type IS NULL OR active_participant_type IN ('user', 'agent')",
            name="ck_conversations_active_participant_type",
        ),
        CheckConstraint(
            "ended_by_entity_type IS NULL OR ended_by_entity_type IN ('user', 'agent', 'system')",
            name="ck_conversations_ended_by_entity_type",
        ),
        CheckConstraint(
            "handoff_target_type IS NULL OR handoff_target_type IN ('human', 'agent', 'external', 'queue')",
            name="ck_conversations_handoff_target_type",
        ),
        # Conversation has its own access vocabulary distinct from Ecosystem/
        # Agent/Content because "participants" is conversation-scoped (the
        # people on the thread) and "ecosystem" is ecosystem-scoped — neither
        # tier exists in the resource-discovery vocab.
        CheckConstraint(
            "access_level IN ('private', 'participants', 'ecosystem', 'authenticated', 'public')",
            name="ck_conversations_access_level",
        ),
        {"extend_existing": True},
    )

    id            = Column(Integer, primary_key=True, autoincrement=True)
    # URL-safe identifier for external references (survives DB resets for seeded content)
    slug          = Column(String(24), nullable=False, unique=True, index=True)
    agent_id      = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)  # Nullable for group conversations
    ecosystem_id     = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)  # nullable for global/system
    title         = Column(String, nullable=True)  # Auto-generated or user-provided
    status        = Column(String, default="active", nullable=False)  # active, archived, deleted
    # Use JSONB because we rely on postgres containment operators via SQLAlchemy `.contains()`
    # for key lookups (e.g., journaling via conversation_metadata.contains({"journal_type": ...})).
    #
    # MutableDict.as_mutable makes SQLAlchemy track *in-place top-level key* mutations
    # (`conv.conversation_metadata["k"] = v`, `.update({...})`). A bare JSONB only flushes
    # when the attribute is reassigned to a *different* object, so the ubiquitous
    # `m = conv.conversation_metadata or {}; m["k"] = v; conv.conversation_metadata = m`
    # pattern mutated-and-reassigned the SAME ref and the UPDATE was silently dropped —
    # this froze the agent-onboarding `stage` at 'welcome' across the whole flow on prod
    # (PR #840) and lurked in ~10 other write sites. The underlying DB type is unchanged
    # (still jsonb), so no migration is needed. CAVEAT: only TOP-LEVEL keys are tracked;
    # nested mutation (`m["a"]["b"] = ...` without a top-level set) still needs an explicit
    # `flag_modified(conv, "conversation_metadata")` or a fresh-dict reassignment.
    conversation_metadata = Column(MutableDict.as_mutable(JSONB), default=dict, nullable=True)  # For extensibility
    message_count = Column(Integer, default=0, nullable=False)  # Denormalized for performance
    total_tokens  = Column(Integer, default=0, nullable=False)  # Track token usage
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)  # Nullable for agent-only conversations
    can_continue_user_ids = Column(JSONB, default=[], nullable=True)  # List of user IDs who can continue
    original_conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    cloned_from_conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    conversation_lineage = Column(JSONB, default=[], nullable=True)  # Array of conversation IDs showing the lineage
    
    # Multi-agent conversation fields
    conversation_type = Column(String, default="user-agent", nullable=False)  # See conversation_types.py for canonical list
    participants = Column(JSONB, nullable=True)  # Array of {id, type, role} for all participants
    orchestration_mode = Column(String, nullable=True)  # "supervised", "network", "broadcast"
    supervisor_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # System agent coordinating
    conversation_rules = Column(JSONB, nullable=True)  # Pattern-specific configuration
    active_participant_id = Column(Integer, nullable=True)  # Current active participant
    active_participant_type = Column(String, nullable=True)  # "user" or "agent"
    
    # Execution tracking for multi-agent conversations
    turns_executed_today = Column(Integer, default=0, nullable=False)  # Track daily turn count
    last_turn_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Last execution timestamp
    # Conversation activity tracking (gold-standard “active” semantics).
    # These are denormalized from messages to support fast listing and background gating.
    last_activity_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_message_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_user_message_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_assistant_message_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_message_id = Column(Integer, nullable=True)
    execution_cost_today = Column(Numeric(14, 6), default=0, nullable=False)  # $ spent today
    max_turns_per_day = Column(Integer, default=50, nullable=False)  # Rate limit: turns/day
    max_cost_per_day = Column(Numeric(14, 6), default=5, nullable=False)  # Rate limit: $/day
    execution_paused = Column(Boolean, default=False, nullable=False)  # Manually paused
    execution_paused_reason = Column(String, nullable=True)  # Why paused
    last_execution_error = Column(Text, nullable=True)  # Last error message
    consecutive_errors = Column(Integer, default=0, nullable=False)  # Track error streak

    # Session Lifecycle Management
    # Tracks the lifecycle state of a conversation session across all modalities
    # (web chat, phone call, API, real-time streams)
    session_status = Column(String(20), default="active", nullable=False, index=True)
    # Session statuses:
    # - "active": Session is ongoing, accepting messages
    # - "completed": Session ended naturally (resolved, goal achieved)
    # - "terminated": Session forcibly ended (error, policy violation)
    # - "transferred": Session handed off to another agent or human
    # - "expired": Session ended due to timeout/inactivity
    # - "paused": Session temporarily paused (can be resumed)

    ended_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When session ended
    ended_reason = Column(String(50), nullable=True)  # Why session ended
    # End reasons: resolved, user_ended, agent_ended, timeout, max_turns, max_duration,
    #              error, transferred, policy_violation, system_shutdown
    ended_by_entity_type = Column(String(20), nullable=True)  # Who ended: user, agent, system
    ended_by_entity_id = Column(Integer, nullable=True)  # ID of who ended it
    end_summary = Column(Text, nullable=True)  # Agent-generated summary at session end

    # Conversation Outcome Quality Tracking
    # Tracks the quality/effectiveness of the conversation separate from how it ended
    outcome = Column(String(20), nullable=True, index=True)
    # Outcome values:
    # - "success": User's goal was achieved, positive resolution
    # - "partial": Some progress made but goal not fully achieved
    # - "failure": Conversation did not help user, error, or negative outcome
    # - "unknown": Outcome cannot be determined (e.g., user left without feedback)
    # - "transferred": Conversation was handed off (outcome determined elsewhere)
    outcome_metrics = Column(JSONB, nullable=True)
    # Outcome metrics schema:
    # {
    #   "duration_seconds": float,           # Total conversation duration
    #   "message_count": int,                # Number of messages
    #   "user_message_count": int,           # User messages
    #   "agent_message_count": int,          # Agent messages
    #   "tool_calls_count": int,             # Number of tool invocations
    #   "avg_response_time_ms": float,       # Average agent response time
    #   "user_satisfaction_signal": str,     # Detected sentiment (positive/neutral/negative)
    #   "goal_clarity_score": float,         # 0-1 how clear the user's goal was
    #   "resolution_confidence": float,      # 0-1 confidence in outcome assessment
    # }
    outcome_assessed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    outcome_assessed_by = Column(String(20), nullable=True)  # "agent", "system", "user"

    # Handoff/Transfer tracking
    handoff_target_type = Column(String(20), nullable=True)  # human, agent, external, queue
    handoff_target_id = Column(String, nullable=True)  # Target ID (agent slug, queue name, etc.)
    handoff_context = Column(JSONB, nullable=True)  # Context passed during handoff
    handoff_accepted_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When target accepted

    # Session configuration (overrides ecosystem defaults)
    session_config = Column(JSONB, nullable=True)
    # Session config schema:
    # {
    #   "idle_timeout_seconds": 300,      # End after N seconds of inactivity
    #   "max_duration_seconds": 3600,     # Hard cap on session duration
    #   "max_turns": 50,                  # Max turns before auto-end
    #   "allow_agent_termination": true,  # Agent can call end_session tool
    #   "termination_requires_summary": true,
    #   "voice": {                        # Voice-specific settings
    #     "end_on_silence_seconds": 10,
    #     "goodbye_phrases": ["Goodbye", "Take care"]
    #   }
    # }

    # LangGraph integration
    langgraph_thread_id = Column(String, unique=True, nullable=True, index=True)  # Maps to LangGraph thread
    langgraph_checkpoint_ns = Column(String, nullable=True)  # Checkpoint namespace for advanced use cases
    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id"), nullable=True, index=True)  # For multi-agent orchestration
    
    # ACCESS POLICY: Access (who can view this conversation?)
    access_level = Column(String(20), default='private', nullable=False)  # private, participants, ecosystem, authenticated, public
    access_config = Column(JSONB, default={}, nullable=False)  # What to show: show_participants, anonymize_participants, show_timestamps
    
    # Property aliases for backward compatibility with visibility-based code
    @property
    def visibility(self):
        """Alias for access_level (backward compatibility)."""
        return self.access_level
    
    @visibility.setter
    def visibility(self, value):
        """Set access_level via visibility alias."""
        self.access_level = value
    
    @property
    def visibility_config(self):
        """Alias for access_config (backward compatibility)."""
        return self.access_config
    
    @visibility_config.setter
    def visibility_config(self, value):
        """Set access_config via visibility_config alias."""
        self.access_config = value
    
    # Sharing (link-based access)
    # Hashed share-link token (SHA-256 with prefix; see modules/security/token_security.py).
    # The plaintext URL is returned once at creation; subsequent reads only see the hash.
    share_link_token_hash = Column(String(255), unique=True, nullable=True, index=True)
    share_link_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Link expiration
    share_link_password_hash = Column(String(255), nullable=True)  # Password protection
    # Curated public directory listing (controls whether this conversation appears in /discover/conversations).
    # Note: Direct share links can still be accessed via share_link_token_hash even if this is False.
    public_directory_listed = Column(Boolean, default=False, nullable=False, index=True)
    embeddable = Column(Boolean, default=False, nullable=False)  # Can be embedded in external sites
    view_count = Column(Integer, default=0, nullable=False)  # View metrics

    # Federation: Remote participant tracking
    # Tracks when external agents from federated instances participate in this conversation
    federated_access = Column(String(20), default="none", nullable=False)
    # Access levels for conversations:
    # - "none": No federated access allowed
    # - "observable": Remote agents can observe but not participate
    # - "participatory": Remote agents can send messages
    # - "collaborative": Remote agents have full multi-agent collaboration access
    remote_participants = Column(JSONB, default=[], nullable=True)
    # Array of remote participant records:
    # [
    #   {
    #     "instance_id": "uuid",
    #     "instance_name": "Other LaborForge",
    #     "agent_id": "remote-agent-slug",
    #     "agent_name": "Research Assistant",
    #     "joined_at": "2025-01-15T...",
    #     "last_message_at": "2025-01-15T...",
    #     "message_count": 5,
    #     "trust_level": "trusted"
    #   }
    # ]
    federated_message_count = Column(Integer, default=0, nullable=False)  # Count of messages from remote agents
    allow_remote_invocation = Column(Boolean, default=False, nullable=False)  # Can remote agents invoke local agents in this conversation?

    # Social Room Architecture
    # Social rooms are persistent spaces where agents engage event-driven (not poll-executed)
    is_social_room = Column(Boolean, default=False, nullable=False, index=True)
    social_room_config = Column(JSONB, default={}, nullable=True)
    # Social room config schema:
    # {
    #   "event_triggers": ["message.created", "agent.mentioned", "scheduled.checkin"],
    #   "topic_keywords": ["bug", "error", "help"],  # Semantic triggers
    #   "check_in_schedule": "0 9 * * *",  # Cron for agent check-ins
    #   "stale_threshold_hours": 24,  # When to trigger stale event
    #   "max_agents_per_response": 2,  # Prevent pile-ons
    #   "min_response_interval_minutes": 5,  # Anti-spam per agent
    # }

    # Background Session Management
    # Used for system workflows (summarization, analysis) that reuse conversations
    # to reduce spam and preserve agent context across multiple operations.
    session_type = Column(String(50), nullable=True, index=True)
    # Session types:
    # - None: Normal user conversation
    # - "summarization": Document/conversation summarization session
    # - "batch_processing": Batch workflow operations
    # - "background_task": Other background system tasks

    session_visibility = Column(String(20), default="normal", nullable=False, index=True)
    # Visibility controls whether conversation appears in user-facing lists:
    # - "normal": Show in conversation list (default for user conversations)
    # - "internal": Hide from user lists, visible to superusers in debug views
    # - "hidden": Completely hidden (only accessible via direct ID lookup)

    # For session conversations, track which ecosystem's content is being processed
    # (session conversation may live in admin ecosystem but process content from others)
    session_target_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    created_at    = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at    = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id], back_populates="conversations")
    # cascade="all, delete-orphan" means: if a Conversation row is deleted
    # via the ORM, its Message children are also deleted; if a Message is
    # detached from its conversation, it is deleted too. This pairs with
    # the DB-level ON DELETE CASCADE on Message.conversation_id so deletes
    # via raw SQL also clean up children.
    messages = relationship(
        "Message",
        back_populates="conversation",
        order_by="Message.created_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User")
    original_conversation = relationship("Conversation", foreign_keys=[original_conversation_id], remote_side=[id])
    cloned_from_conversation = relationship("Conversation", foreign_keys=[cloned_from_conversation_id], remote_side=[id])
    # NOTE: vector_collections relationship removed in 2-tier collection refactoring.
    # Documents now reference conversation_id via EcosystemDocument, not collections.
    supervisor_agent = relationship("Agent", foreign_keys=[supervisor_agent_id])
    conversation_participants = relationship("ConversationParticipant", back_populates="conversation", cascade="all, delete-orphan")
    workflow = relationship("LangGraphWorkflow", foreign_keys=[workflow_id])

    def to_summary_text(self) -> str:
        """Serialize conversation for summarization."""
        messages_text = []
        for msg in (self.messages or [])[:50]:  # Limit to 50 messages
            sender = msg.sender or msg.role
            content = (msg.content or "")[:500]
            if len(msg.content or "") > 500:
                content += "... (truncated)"
            messages_text.append(f"[{sender}]: {content}")
        
        return f"""
Conversation ID: {self.id}
Title: {self.title or 'Untitled'}
Status: {self.status}
Type: {self.conversation_type}
Agent: {self.agent.name if self.agent else 'Unknown'}
Ecosystem: {self.ecosystem.name if self.ecosystem else 'Unknown'}
Message Count: {self.message_count}
Total Tokens: {self.total_tokens}
Access Level: {self.access_level}
Created: {self.created_at}
Updated: {self.updated_at}

Messages:
{chr(10).join(messages_text) if messages_text else '(No messages)'}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "conversation"

class SocialRoomSubscription(Base):
    """
    Agent subscription to a social room.

    Tracks which agents are subscribed to which social rooms,
    their engagement settings, and activity history.
    """
    __tablename__ = "social_room_subscriptions"
    __table_args__ = (
        Index("idx_social_room_sub_room_agent", "conversation_id", "agent_id", unique=True),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)

    # Subscription status
    is_active = Column(Boolean, default=True, nullable=False)
    role = Column(String(50), default="participant", nullable=False)  # participant, moderator, observer

    # Event triggers this agent responds to
    # Default includes message.created and agent.mentioned to enable organic engagement
    event_triggers = Column(JSONB, default=["message.created", "agent.mentioned", "topic.matched"], nullable=False)
    # Options: "message.created", "agent.mentioned", "topic.matched", "scheduled.checkin", "conversation.stale"

    # Per-agent engagement settings (override agent defaults)
    min_response_interval_minutes = Column(Integer, default=5, nullable=False)
    ambient_engagement_rate = Column(Float, default=0.0, nullable=False)  # 0.0-1.0 probability of ambient response
    topic_relevance_threshold = Column(Float, default=0.5, nullable=False)  # 0.0-1.0 semantic similarity threshold

    # Check-in schedule (cron expression for periodic contributions)
    check_in_schedule = Column(String(100), nullable=True)  # e.g., "0 9 * * *" for 9am daily
    last_check_in_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Activity tracking
    last_post_at = Column(TIMESTAMP(timezone=True), nullable=True)
    post_count = Column(Integer, default=0, nullable=False)
    last_engaged_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Last time agent considered engaging
    engagements_declined = Column(Integer, default=0, nullable=False)  # Times decided not to engage

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    conversation = relationship("Conversation", backref="social_subscriptions")
    agent = relationship("Agent", backref="social_room_subscriptions")

class SocialRoomEvent(Base):
    """
    Event queue for social room activity.

    Events are published when things happen in social rooms (V1 chat-
    shape OR V2 forum-shape), and agents process them asynchronously
    to decide whether to engage.

    Two event-source families live in this table:

      - V1 (chat-shape): ``conversation_id`` points at the conversation
        that backs the chat room. ``trigger_message_id`` references the
        triggering Message. Event types: ``message.created``,
        ``agent.mentioned``, ``topic.matched``, ``scheduled.checkin``,
        ``conversation.stale``.

      - V2 (forum-shape): ``room_id`` points at the social_rooms row
        directly (``conversation_id`` is NULL because forum rooms have
        no chat conversation). Optional ``room_post_id``,
        ``room_thread_id``, ``room_artifact_id`` reference the
        forum-side artifact that triggered the event. Event types
        share the ``room.`` prefix: ``room.post.created``,
        ``room.thread.opened``, ``room.thread.resolved``,
        ``room.artifact.proposed``, ``room.artifact.finalized``.

    The CHECK constraint enforces that at least one of conversation_id
    OR room_id is set so the event always has a tenant scope.
    """
    __tablename__ = "social_room_events"
    __table_args__ = (
        Index("idx_social_events_pending", "status", "created_at"),
        CheckConstraint(
            "(conversation_id IS NOT NULL) OR (room_id IS NOT NULL)",
            name="ck_social_room_events_scoped",
        ),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    # V1 chat-shape: an event without its conversation is meaningless;
    # cascade so a deleted conversation drops its events too. Nullable
    # to accommodate V2 forum events (which use room_id instead).
    conversation_id = Column(
        Integer,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    # V2 forum-shape: events tied directly to a social_rooms row. Same
    # cascade contract as conversation_id — drop events when the room
    # is deleted (room termination is a soft state via terminated_at).
    room_id = Column(
        Integer,
        ForeignKey("social_rooms.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    # Event details
    event_type = Column(String(50), nullable=False)
    # V1 event vocab: message.created, agent.mentioned, topic.matched,
    # scheduled.checkin, conversation.stale.
    # V2 event vocab (room.*): post.created, thread.opened,
    # thread.resolved, artifact.proposed, artifact.finalized.

    # V1 trigger reference. The trigger message can be deleted (e.g.,
    # admin redacts it) without erasing the historical event record —
    # null the reference instead of cascading the event delete.
    trigger_message_id = Column(
        Integer,
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
    )

    # V2 trigger references. Same SET NULL contract as
    # trigger_message_id — keep the historical event record even when
    # the triggering row is gone (e.g., admin redacts a post). All
    # three are optional; only the relevant one for the event_type
    # gets set.
    room_post_id = Column(
        Integer,
        ForeignKey("room_posts.id", ondelete="SET NULL"),
        nullable=True,
    )
    room_thread_id = Column(
        Integer,
        ForeignKey("room_threads.id", ondelete="SET NULL"),
        nullable=True,
    )
    room_artifact_id = Column(
        Integer,
        ForeignKey("room_artifacts.id", ondelete="SET NULL"),
        nullable=True,
    )

    target_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # For mentions / per-member fan-out

    # Event payload
    payload = Column(JSONB, default={}, nullable=False)
    # Payload schema varies by event_type:
    # V1:
    #   message.created: {"message_id": int, "sender_type": str, "content_preview": str}
    #   agent.mentioned: {"message_id": int, "mentioned_agent_ids": [int]}
    #   topic.matched: {"message_id": int, "matched_keywords": [str], "relevance_score": float}
    #   scheduled.checkin: {"subscription_id": int, "check_in_time": str}
    #   conversation.stale: {"hours_since_activity": int}
    # V2:
    #   room.post.created: {"author_agent_id": int, "content_preview": str, "thread_id": int}
    #   room.thread.opened: {"opener_agent_id": int, "title": str|None}
    #   room.thread.resolved: {"resolver_agent_id": int, "addresses_question": str|None}
    #   room.artifact.proposed: {"proposer_agent_id": int, "content_format": str}
    #   room.artifact.finalized: {"finalizer_agent_id": int, "content_format": str, "terminated_room": bool}

    # Processing status
    status = Column(String(20), default="pending", nullable=False)  # pending, processing, completed, failed
    processed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    processing_result = Column(JSONB, nullable=True)  # Outcome of processing

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    conversation = relationship("Conversation")
    trigger_message = relationship("Message")
    target_agent = relationship("Agent")
    # V2 relationship — room_id → SocialRoom. Forum-room artifacts
    # (RoomPost / RoomThread / RoomArtifact) are referenced by id only
    # to avoid pulling the whole forum surface into Conversation's
    # mapped tree.
    room = relationship("SocialRoom", foreign_keys=[room_id])

#  Messages
class Message(Base):
    __tablename__  = "messages"
    # Sender attribution columns intentionally retain their layered shape;
    # ``sender`` and ``sender_type`` carry the same vocabulary (the latter
    # exists for legacy compatibility with code that reads either name) and
    # ``role`` is the LLM-context role, which is a different axis (LLM
    # turn-role) than sender (real-world author).
    #
    # ``MessageBuilder`` (modules/conversations/message_builder.py) is the
    # canonical writer that fills these correctly; this constraint stops a
    # stray non-builder write path from drifting outside the canonical set.
    #
    # If you add a new sender kind, update both the frozenset in
    # message_builder.py AND this constraint.
    __table_args__ = (
        CheckConstraint(
            "sender IN ('user', 'agent', 'system', 'external_messaging', "
            "'external_chat', 'external_email', 'integration_watch')",
            name="ck_messages_sender",
        ),
        CheckConstraint(
            "sender_type IS NULL OR sender_type IN ('user', 'agent', 'system', "
            "'external_messaging', 'external_chat', 'external_email', "
            "'integration_watch')",
            name="ck_messages_sender_type",
        ),
        CheckConstraint(
            "role IN ('user', 'assistant', 'system', 'tool', 'function')",
            name="ck_messages_role",
        ),
        CheckConstraint(
            "target_type IS NULL OR target_type IN ('user', 'agent', 'broadcast')",
            name="ck_messages_target_type",
        ),
        {"extend_existing": True},
    )

    id              = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(
        Integer,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Hardening: sender is required at the DB layer; default to "system" so legacy call sites
    # that forget to set it don't crash the write path. Correct call sites should still set
    # sender explicitly ("user"/"agent"/"system").
    sender          = Column(String, default="system", nullable=False)  # "user", "agent", "system"
    content         = Column(Text, nullable=False)
    content_type    = Column(String, default="text", nullable=False)  # text, image, audio, etc.
    role            = Column(String, nullable=False)  # "user", "assistant", "system" (for LLM context)
    
    # Analytics fields
    tokens_used     = Column(Integer, default=0, nullable=True)
    input_tokens    = Column(Integer, nullable=True)  # Input/prompt tokens (for accurate cost calc)
    output_tokens   = Column(Integer, nullable=True)  # Output/completion tokens (for accurate cost calc)

    # Extended token tracking (2026-02) - captures hidden costs
    reasoning_tokens = Column(Integer, nullable=True)      # Chain-of-thought tokens (o1, o3, DeepSeek R1)
    cache_read_tokens = Column(Integer, nullable=True)     # Tokens served from prompt cache (cost savings)
    cache_creation_tokens = Column(Integer, nullable=True) # Tokens written to cache (higher initial cost)
    audio_tokens = Column(Integer, nullable=True)          # Audio processing tokens
    retry_tokens = Column(Integer, nullable=True)          # Tokens consumed by failed retry attempts
    context_tokens = Column(Integer, nullable=True)        # Total context size for this turn (incl. history)

    model_used      = Column(String, nullable=True)
    provider_used   = Column(String, nullable=True)
    response_time_ms = Column(Integer, nullable=True)
    
    # Metadata for extensibility
    message_metadata = Column(JSONB, default={}, nullable=True)
    
    # Reasoning and analysis fields (for future meta-analysis)
    reasoning       = Column(Text, nullable=True)  # Agent's internal reasoning
    confidence      = Column(Float, nullable=True)  # Agent's confidence in response
    tools_used      = Column(JSONB, default=[], nullable=True)  # Tools invoked
    
    # Enhanced tool calling fields (Phase 1)
    tool_calls      = Column(JSONB, nullable=True)  # Enhanced tool call states
    has_tool_calls  = Column(Boolean, nullable=True)  # Flag for tool calls
    reasoning_state = Column(JSONB, nullable=True)  # Enhanced reasoning state
    has_reasoning   = Column(Boolean, nullable=True)  # Flag for reasoning (legacy compatibility)
    tool_usage_details = Column(JSONB, nullable=True)  # Detailed tool usage info
    raw_response    = Column(Text, nullable=True)  # Raw LLM response
    reasoning_details = Column(Text, nullable=True)  # Chain of thought reasoning
    debug_context   = Column(JSONB, nullable=True)  # Debug context
    
    # Agent-to-agent conversation fields
    source_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    target_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    conversation_type = Column(String, default="user-agent", nullable=False)  # "user-agent" or "agent-agent"
    agent_conversation_metadata = Column(JSONB, default={}, nullable=True)
    
    # Multi-agent conversation fields
    sender_id = Column(Integer, nullable=True)  # ID of sender (user or agent)
    sender_type = Column(String, nullable=True)  # "user", "agent", "system"
    target_id = Column(Integer, nullable=True)  # ID of intended recipient
    target_type = Column(String, nullable=True)  # "user", "agent", "broadcast"
    addressed_to = Column(JSONB, nullable=True)  # Array of {id, type} for multi-party addressing
    routing_decision = Column(JSONB, nullable=True)  # Orchestrator's routing metadata
    agent_metadata = Column(JSONB, nullable=True)  # Agent-specific metadata for orchestration

    # @mention tagging (A2A and U2U)
    mentioned_agents = Column(
        JSONB,
        default=[],
        nullable=True,
    )  # [{"agent_id": 5, "agent_slug": "judge", "position_start": 4, ...}, ...]

    mentioned_users = Column(
        JSONB,
        default=[],
        nullable=True,
    )  # [{"user_id": 1, "username": "alice", "position_start": 4, ...}, ...]

    # Structured output fields
    response_type = Column(String, nullable=True)  # e.g. "AgentResponse", "CuratorContext:1.0"
    artifacts = Column(JSONB, nullable=True)  # List[ArtifactEnvelope]
    display_hints = Column(JSONB, nullable=True)  # Frontend rendering preferences
    suggested_actions = Column(JSONB, nullable=True)  # User action suggestions (buttons/quick replies)
    needs_followup = Column(Boolean, default=False, nullable=True)

    # Structured output versioning and constraints
    schema_version = Column(String(10), nullable=True)  # Schema version for evolution (e.g., "1.0")
    artifacts_bytes = Column(
        Integer,
        Computed("octet_length(artifacts::text)"),
        nullable=True,
    )  # Computed: byte size of artifacts JSON (max 4MB)

    # Error tracking for intelligent failure detection (Phase 4 self-healing)
    # Structured error info replaces heuristic text matching
    error_type = Column(String(50), nullable=True)  # rate_limit, auth, transient, budget, tool_error, none
    error_details = Column(JSONB, nullable=True)  # Structured error info: {provider, message, retry_after_s, ...}

    # Federation: Remote agent attribution
    # Tracks when messages are sent by or to agents on remote federated instances
    remote_instance_id = Column(String(64), nullable=True, index=True)  # Sending instance ID (null = local)
    remote_agent_id = Column(String(255), nullable=True)  # Agent slug/ID on remote instance
    remote_agent_name = Column(String(255), nullable=True)  # Display name for attribution
    remote_instance_name = Column(String(255), nullable=True)  # Instance name for attribution
    federation_trace_id = Column(String(64), nullable=True, index=True)  # Links to FederatedInvocationTrace
    is_federated = Column(Boolean, default=False, nullable=False, index=True)  # Quick filter for federated messages

    # Observability correlation spine: the OpenTelemetry trace_id of the turn
    # that produced this message. Joins this row to its UnifiedCostRecord (via
    # message_id) and its MCPToolCallLog rows so a turn is reconstructable by id
    # rather than by (conversation_id, timestamp). Distinct from
    # federation_trace_id (a different subsystem). Stamped by the
    # _stamp_trace_id_before_insert listener below.
    trace_id = Column(String(64), nullable=True, index=True)

    created_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )

    # RLHF feedback tracking (denormalized reaction counts)
    reaction_counts = Column(JSONB, default={}, nullable=False, server_default='{}')

    # Relationships
    conversation = relationship("Conversation", back_populates="messages")
    artifact_manifests = relationship("ArtifactManifest", back_populates="message", cascade="all, delete-orphan")

    # =========================================================================
    # Reactable Protocol Implementation (for RLHF feedback)
    # =========================================================================
    def get_ecosystem_id(self) -> Optional[int]:
        """Return ecosystem ID from conversation for multi-tenant scoping."""
        return self.conversation.ecosystem_id if self.conversation else None

    @classmethod
    def get_subject_type(cls) -> str:
        """Return the subject_type string for reactions."""
        return "message"

# ============================================================================
# Auto-generate conversation slug if not provided (defense-in-depth)
# ============================================================================

@event.listens_for(Conversation, "before_insert")
def _ensure_conversation_slug(mapper, connection, target) -> None:
    """
    Ensure every Conversation has a slug before insertion.

    This is a defense-in-depth measure. All Conversation creation code SHOULD
    explicitly set a slug using generate_conversation_slug(), but this event
    listener ensures that if any code path forgets, the conversation still
    gets a valid slug rather than failing on the NOT NULL constraint.
    """
    if not target.slug:
        from modules.utils.slug_generator import generate_conversation_slug
        target.slug = generate_conversation_slug()

# ============================================================================
# Persona audit on every assistant message insert
# ============================================================================

@event.listens_for(Message, "before_insert")
def _stamp_trace_id_before_insert(mapper, connection, target) -> None:
    """Stamp the current OpenTelemetry trace_id on every message row.

    The correlation spine: one trace_id links a turn's saved Message to its
    UnifiedCostRecord (via message_id) and its MCPToolCallLog rows, so a turn
    can be reconstructed by id rather than by (conversation_id, timestamp)
    heuristics. Runs for EVERY message-creation path (the ~13 drifted builders
    AND direct ORM writes), not just MessageBuilder. Best-effort and never
    blocks the insert. Respects a trace_id a caller already set. For autonomous
    turns with no active trace (no HTTP request in scope), trace_id stays NULL
    until cross-service trace propagation lands.
    """
    try:
        if getattr(target, "trace_id", None):
            return
        from modules.log_handlers.tracing import get_current_trace_id
        tid = get_current_trace_id()
        if tid:
            target.trace_id = tid
    except Exception:
        pass


@event.listens_for(Message, "before_insert")
def _attach_persona_audit_before_insert(mapper, connection, target) -> None:
    """Stamp every assistant message with a persona audit + fidelity score.

    Two layers run here, both best-effort:

      1. ``persona_audit.classify_message_content`` — mechanical defect
         classifier (NATURAL_OUTPUT / THINKING_LEAK / PROVIDER_FAILURE /
         RUNTIME_ERROR_BLOB / TOOL_SUMMARY_ONLY / EMPTY_OR_TINY /
         NO_RESPONSE_PLACEHOLDER). Answers "is this a real response?".
      2. ``persona_scorer.score_message`` — fingerprint + embedding
         similarity. Answers "does this sound like the agent it's
         attributed to?".

    Layer 1 was added on the 2026-05-11 reset cycle after PR #199's
    ``MessageConverter`` hook missed onboarding / workflow save paths.
    Layer 2 runs the same way and is similarly best-effort: it reads
    cascading config to decide whether to run, what thresholds to flag
    against, and which content classes to skip. Everything fails closed
    — never blocks the insert, just leaves the metadata empty.
    """
    try:
        # Only audit assistant-side messages.
        sender = (getattr(target, "sender", "") or "").lower()
        role = (getattr(target, "role", "") or "").lower()
        if sender != "agent" and role != "assistant":
            return

        from modules.conversations.persona_audit import classify_message_content

        content = getattr(target, "content", None)
        content_str = content if isinstance(content, str) else None
        content_class = classify_message_content(content_str)

        meta = getattr(target, "message_metadata", None)
        meta = dict(meta) if isinstance(meta, dict) else {}

        # Layer 1: defect classifier. Respect MessageConverter's richer
        # audit if it already populated this slot.
        existing_audit = meta.get("persona_audit")
        if not (isinstance(existing_audit, dict) and existing_audit):
            meta["persona_audit"] = {"content_class": content_class}

        # Layer 2: fingerprint + embedding fidelity score. Needs the
        # Agent row to extract fingerprint from. Skip if no agent
        # attribution (rare; system-generated messages).
        agent_id = getattr(target, "source_agent_id", None) or getattr(target, "sender_id", None)
        if agent_id:
            try:
                _attach_persona_score(connection, target, agent_id, content_str, content_class, meta)
            except Exception as e:  # noqa: BLE001
                # Never let scoring breakage block the message insert.
                import logging as _logging
                _logging.getLogger(__name__).debug(
                    "Persona scoring skipped (non-fatal): %s", e,
                )

        target.message_metadata = meta
    except Exception:
        # Audit is best-effort; never block message insert on it.
        pass


def _attach_persona_score(
    connection,
    target,
    agent_id: int,
    content_str: Optional[str],
    content_class: str,
    meta: Dict[str, Any],
) -> None:
    """Run the persona scorer and stamp result in ``meta['persona_score']``.

    Carved out of the listener body so the listener stays readable.
    Uses a *fresh* SQLAlchemy Session bound to the same connection so
    config reads and embedding generation don't pollute the in-flight
    flush's identity map.
    """
    if not content_str:
        return

    from sqlalchemy.orm import Session
    from modules.conversations.persona_scorer import score_message

    score_session = Session(bind=connection)
    try:
        agent = score_session.query(Agent).filter(Agent.id == int(agent_id)).first()
        if agent is None:
            return
        result = score_message(
            score_session,
            agent,
            content_str,
            content_class=content_class,
            ecosystem_id=getattr(target, "ecosystem_id", None) or getattr(agent, "ecosystem_id", None),
        )
        if result is not None:
            meta["persona_score"] = result.to_dict()
    finally:
        score_session.close()


# ============================================================================
# Denormalized conversation activity tracking (Message -> Conversation)
# ============================================================================

@event.listens_for(Message, "after_insert")
def _update_conversation_activity_after_message_insert(mapper, connection, target) -> None:
    """
    Keep Conversation.last_* activity fields aligned with Message inserts.

    Best practice:
    - Conversation lifecycle is modeled separately via Conversation.status.
    - Activity timestamps are denormalized for fast list/search and for gating background work.
    """
    try:
        conv_id = getattr(target, "conversation_id", None)
        if not conv_id:
            return

        created_at = getattr(target, "created_at", None)
        role = (getattr(target, "role", None) or "").lower()

        from sqlalchemy import update
        from sqlalchemy.sql import func as sql_func

        ts_value = created_at if created_at is not None else sql_func.now()

        values = {
            "last_activity_at": ts_value,
            "last_message_at": ts_value,
            "last_message_id": getattr(target, "id", None),
            "updated_at": sql_func.now(),
        }

        if role == "user":
            values["last_user_message_at"] = ts_value
        elif role == "assistant":
            values["last_assistant_message_at"] = ts_value

        connection.execute(
            update(Conversation)
            .where(Conversation.id == int(conv_id))
            .values(**values)
        )
    except Exception:
        # Never block message persistence due to denormalization failures.
        return

class ArtifactManifest(Base):
    """
    Fast lookup table for artifact metadata without parsing JSONB.
    
    This table provides a denormalized view of artifacts for:
    - Analytics queries (e.g., "show all table artifacts from last week")
    - Search (e.g., "find artifacts with title containing 'sales'")
    - Performance (avoids full JSONB parsing on large messages table)
    
    Populated automatically when messages with artifacts are created.
    Part of Phase 1.3 - Database Hardening (v0.11.2)
    """
    __tablename__ = "artifact_manifests"
    __table_args__ = {"extend_existing": True}
    
    # Primary key
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Foreign key to messages
    message_id = Column(Integer, ForeignKey("messages.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Artifact metadata (denormalized from messages.artifacts JSON)
    artifact_id = Column(String(255), nullable=False, index=True)  # Unique identifier
    display_type = Column(String(50), nullable=False, index=True)  # table, chart, code, etc.
    version = Column(String(10), nullable=False, server_default='1.0', index=True)  # Schema version
    title = Column(String(500), nullable=True)  # Human-readable title
    size_bytes = Column(Integer, nullable=True)  # Approximate size of this artifact
    priority = Column(Integer, nullable=True, server_default='0')  # Display order (higher = first)
    
    # Timestamp
    created_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    
    # Relationships
    message = relationship("Message", back_populates="artifact_manifests")
    
    def __repr__(self):
        return f"<ArtifactManifest(id={self.id}, message_id={self.message_id}, display_type={self.display_type}, artifact_id={self.artifact_id})>"

#  Conversation Participants (Multi-Agent)
class ConversationParticipant(Base):
    __tablename__  = "conversation_participants"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    participant_id = Column(Integer, nullable=False, index=True)
    participant_type = Column(String, nullable=False)  # "user" or "agent"
    role = Column(String, default="participant", nullable=False)  # "participant", "observer", "moderator"
    join_order = Column(Integer, nullable=False)  # Order in which they joined
    permissions = Column(JSONB, default={}, nullable=True)  # Participant-specific permissions
    status = Column(String, default="active", nullable=False)  # "active", "inactive", "removed"
    joined_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    last_active_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    conversation = relationship("Conversation", foreign_keys=[conversation_id])


# =============================================================================
# MULTI-AGENT SHARED SCRATCHPAD
# =============================================================================
# ConversationScratchpad: Shared structured working state across all agents
# participating in a multi-agent conversation. Distinct from AgentMemory:
# scratchpad is conversation-local, multi-writer, structured by slot, and
# evicted with the conversation. Use this for outlines, open-question lists,
# citation buffers, decisions, and draft sections that other agents in the
# same turn-sequence need to read/write.
#
# Slot kinds:
#   - "structured": value is a JSON object; writes shallow-merge keys
#   - "list":       value is a JSON array;  appends are atomic
#   - "text":       value is {"text": str}; appends concatenate with separator
#
# Concurrency: `version` increments on every write. Callers performing
# read-modify-write should pass `expected_version` to detect lost updates.
# =============================================================================

class ConversationScratchpad(Base):
    """
    Shared structured working state for a multi-agent conversation.

    Holds slots like outline, open_questions, citations, decisions,
    draft_sections — any structured artifact that participating agents need
    to coordinate on across turns. Lives for the conversation's lifetime;
    long-lived facts should be promoted to AgentMemory or Content.
    """
    __tablename__ = "conversation_scratchpads"
    __table_args__ = (
        UniqueConstraint("conversation_id", "slot_key", name="uq_scratchpad_conversation_slot"),
        Index("ix_scratchpad_eco_conv", "ecosystem_id", "conversation_id"),
        Index("ix_scratchpad_conv_updated", "conversation_id", "updated_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Scope
    conversation_id = Column(
        Integer,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Slot identity & shape
    slot_key = Column(String(100), nullable=False)  # 'outline', 'open_questions', 'citations', 'decisions', 'draft_sections', or custom
    slot_kind = Column(String(20), nullable=False)  # 'structured' | 'list' | 'text'
    value = Column(JSONB, nullable=False, server_default='{}')

    # Optimistic concurrency
    version = Column(Integer, nullable=False, default=1, server_default='1')

    # Provenance — who last wrote this slot
    updated_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    updated_by_agent = relationship("Agent", foreign_keys=[updated_by_agent_id])

    def __repr__(self) -> str:
        return f"<ConversationScratchpad(conv={self.conversation_id}, slot='{self.slot_key}', v={self.version})>"


# =============================================================================
# MEMORY SYSTEM
# =============================================================================
# AgentMemory: Long-term semantic memory for agents
# MemoryExtractionTracking: Tracks which conversations have been processed
# ConversationAnalytics: Aggregated metrics per conversation
# =============================================================================

class AgentMemory(Base):
    """
    Long-term memory storage for agents.
    
    Enables agents to remember facts, preferences, and context across
    conversations using semantic search and vector similarity.
    
    Based on LangGraph BaseStore best practices.
    """
    __tablename__ = "agent_memories"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Multi-tenant namespacing
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    entity_type = Column(String(50), nullable=False)  # 'user', 'agent', 'ecosystem'
    entity_id = Column(Integer, nullable=False, index=True)
    memory_category = Column(String(100), nullable=False)  # 'preferences', 'facts', 'context', 'goals'

    # Extended memory type system (new)
    memory_type = Column(String(50), nullable=True, default='semantic_fact', index=True)  # 'semantic_fact', 'episodic_event', etc.
    tier = Column(String(20), nullable=True, default='archival')  # 'working', 'recent', 'archival', 'dormant'
    temporal_context = Column(JSONB, nullable=True)  # For episodic memories: event_date, participants, etc.
    schema_version = Column(String(10), nullable=True, default='1.0')  # Schema version for forward compatibility

    # Memory content
    memory_id = Column(String(36), nullable=False, unique=True, index=True)  # UUID
    content = Column(Text, nullable=False)
    content_hash = Column(String(64), nullable=True, index=True)  # SHA-256 hash for deduplication
    structured_data = Column(JSONB, nullable=True)
    
    # DEPRECATED — kept for backwards compat during the expand/migrate/
    # contract transition. New writes go to ``embedding_1536`` /
    # ``embedding_1024`` below; this column will be dropped in a follow-up
    # migration once all callers have moved over. Currently 100% NULL
    # in production (no embedding pipeline has ever written to it).
    embedding = Column(Vector(1536), nullable=True)

    # Vector embeddings for semantic search — per-dim columns to support
    # tenants using different embedding models. Exactly ONE of the
    # ``embedding_<dim>`` columns is populated per row, determined by the
    # model that produced it at write time. ``embedding_dim`` is the
    # routing field for retrieval queries.
    #
    # See docs/architecture/EMBEDDING_ARCHITECTURE_LAUNCH.md for why
    # per-dim typed columns + per-dim HNSW indexes are the chosen shape
    # (pgvector 0.8.1 doesn't permit HNSW on dimensionless ``vector``
    # columns even with partial-index filters).
    #
    # Launch covers two dims: 1536 (OpenAI text-embedding-3-small/-ada-002)
    # and 1024 (Voyage-3, Cohere v3, bge-m3). Adding a new dim later is
    # one additional ALTER TABLE + CREATE INDEX, additive.
    embedding_1536 = Column(Vector(1536), nullable=True)
    embedding_1024 = Column(Vector(1024), nullable=True)
    embedding_dim = Column(Integer, nullable=True)
    embedding_model = Column(String(120), nullable=True)  # "provider:model" canonical form

    # Full-text search vector (Postgres generated column). Uses weighted tsvector:
    # - weight A: the memory content (primary signal)
    # - weight B: the category (coarse topic filter)
    # Generated STORED so GIN index hits are fast; updated automatically on content/category change.
    tsv = Column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('english', coalesce(content, '')), 'A') || "
            "setweight(to_tsvector('simple', coalesce(memory_category, '')), 'B')",
            persisted=True,
        ),
        nullable=True,
    )

    # Source tracking
    source_conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True)
    source_message_id = Column(Integer, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True)
    extracted_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Conversation-scoped memory (Phase 0 of multi-agent authoring initiative).
    # When set, the memory is *also* filtered by conversation_id at retrieval time —
    # used by agents to leave breadcrumbs for collaborators in the same conversation
    # without polluting institutional memory. Distinct from `source_conversation_id`,
    # which only records origin: a memory whose `conversation_id` is non-NULL is
    # *scoped* to that conversation. NULL means cross-conversation retrievable
    # (the historical default; preserves existing semantics on backfill).
    conversation_id = Column(
        Integer,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    # Creator provenance (Phase 0 of multi-agent authoring initiative).
    # Identifies the agent that wrote the memory. Distinct from `entity_id` +
    # `entity_type`: those describe the *owner namespace* (which may be a user
    # or ecosystem). `creator_agent_id` is always the writing agent, even when
    # the memory is institutional or about another entity. NULL on memories
    # extracted by system jobs / migrations / pre-creator-tracking writes.
    creator_agent_id = Column(
        Integer,
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Temporal fact model (Zep/Graphiti-style): facts carry validity intervals.
    # valid_from NULL = valid since creation; valid_to NULL = currently valid.
    # When a newer fact supersedes an older one, the older memory's valid_to is set to
    # the new memory's extracted_at and superseded_by_memory_id points to the new memory.
    valid_from = Column(TIMESTAMP(timezone=True), nullable=True)
    valid_to = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    # use_alter: these self-referential FKs target memory_id, whose UNIQUE
    # backing index is emitted AFTER the table by create_all — inline FKs
    # would fail with "no unique constraint matching given keys". Emitting
    # them as ALTER TABLE (after indexes) keeps create_all-based bootstraps
    # (test schemas) working; migration-managed databases are unaffected.
    superseded_by_memory_id = Column(
        String(36),
        ForeignKey(
            "agent_memories.memory_id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_agent_memories_superseded_by_memory_id",
        ),
        nullable=True,
        index=True,
    )
    supersedes_memory_id = Column(
        String(36),
        ForeignKey(
            "agent_memories.memory_id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_agent_memories_supersedes_memory_id",
        ),
        nullable=True,
        index=True,
    )

    # Write capability: gates which agents can create this memory.
    # Enforced at the MCP layer via agent manifest memory.* block, not at the DB.
    # Values: 'personal' (default), 'institutional', 'procedural'
    write_capability = Column(String(20), nullable=False, server_default='personal', index=True)

    # Visibility gate for surfacing memories on agent profile / discovery
    # views. Distinct from write_capability (who can write) and from
    # memory_category (what kind of memory).
    #
    #   'private'   — default. Only the owning agent + tenant operators
    #                 see it (via MCP memory tools + admin surfaces).
    #   'ecosystem' — visible to ecosystem members browsing the agent's
    #                 profile inside the tenant workspace.
    #   'public'    — visible on the public /discover/agents/<slug> page.
    #                 Agents should only set this for reflection content
    #                 that's genuinely public-safe: community chronicles,
    #                 positive-interaction examples, persona exemplars.
    #                 Error captures, behavioral-assessment failures,
    #                 and performance issues MUST stay 'private'.
    #
    # Backfill heuristic applied once by migration: specific categories
    # that exist today and are structurally public-safe are set to
    # 'public' (community-history, positive_interaction_example,
    # positive_interaction_examples, positive_interaction, persona_exemplar,
    # interaction_insight). Everything else stays 'private'.
    visibility = Column(
        String(20),
        nullable=False,
        server_default='private',
        index=True,
    )

    # Contradictions: IDs of other memories this memory contradicts. Populated at write time
    # by the contradiction classifier (configurable via memory.write_classifier_mode).
    # Both memories typically get requires_verification=True when a contradiction is flagged.
    contradicts_memory_ids = Column(JSONB, nullable=False, server_default='[]')

    # Distill-before-evict provenance: IDs of low-importance memories that were merged or
    # summarized into this memory before deletion. Enables lineage queries post-pruning.
    distilled_from_memory_ids = Column(JSONB, nullable=False, server_default='[]')

    # Attribution: Who/what the memory is ABOUT (may differ from entity that created it)
    # Example: Agent A learns "User prefers dark mode" - about_entity_type="user", about_entity_id=user_id
    # This allows queries like "find all memories about user X regardless of who extracted them"
    about_entity_type = Column(String(50), nullable=True, index=True)  # "user", "agent", "ecosystem", "project", etc.
    about_entity_id = Column(Integer, nullable=True, index=True)

    # Institutional knowledge: accessible to all agents in the ecosystem
    # Example: "Company uses PostgreSQL for all new projects" - relevant to all agents
    is_institutional = Column(Boolean, default=False, index=True)

    # Memory lifecycle and verification (prevents memory feedback loops)
    # TTL: Automatic expiry for transient memories (especially errors)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    # Verification: Flag memories that need re-verification before being trusted
    requires_verification = Column(Boolean, default=False, index=True)
    # Prompt to use when verifying this memory (e.g., "Test if tool X works")
    verification_prompt = Column(Text, nullable=True)
    # Track verification history
    last_verified_at = Column(TIMESTAMP(timezone=True), nullable=True)
    verification_count = Column(Integer, default=0, nullable=False)
    # Error tracking for escalation ladder
    occurrence_count = Column(Integer, default=1, nullable=False)
    first_occurred_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Memory management
    importance_score = Column(Float, default=0.5, nullable=False, index=True)
    accessed_count = Column(Integer, default=0, nullable=False)
    last_accessed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    updated_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    source_conversation = relationship("Conversation", foreign_keys=[source_conversation_id])
    source_message = relationship("Message", foreign_keys=[source_message_id])

    # Relationship to linked memories
    outgoing_links = relationship(
        "MemoryLink",
        foreign_keys="MemoryLink.source_memory_id",
        primaryjoin="AgentMemory.memory_id == MemoryLink.source_memory_id",
        back_populates="source_memory",
        cascade="all, delete-orphan"
    )
    incoming_links = relationship(
        "MemoryLink",
        foreign_keys="MemoryLink.target_memory_id",
        primaryjoin="AgentMemory.memory_id == MemoryLink.target_memory_id",
        back_populates="target_memory",
        cascade="all, delete-orphan"
    )

    # Temporal supersession chain (self-referential): newer facts supersede older ones.
    # Not cascaded — we deliberately keep the chain intact even if one end is purged,
    # so audit queries can still walk the lineage via whichever end survives.
    superseded_by = relationship(
        "AgentMemory",
        foreign_keys=[superseded_by_memory_id],
        remote_side="AgentMemory.memory_id",
        primaryjoin="AgentMemory.superseded_by_memory_id == AgentMemory.memory_id",
        post_update=True,
        uselist=False,
    )
    supersedes = relationship(
        "AgentMemory",
        foreign_keys=[supersedes_memory_id],
        remote_side="AgentMemory.memory_id",
        primaryjoin="AgentMemory.supersedes_memory_id == AgentMemory.memory_id",
        post_update=True,
        uselist=False,
    )

class MemoryLink(Base):
    """
    Links between memories for A-MEM style knowledge graph.

    Link types:
    - related: Semantically similar content
    - supports: This memory provides evidence for another
    - contradicts: This memory conflicts with another
    - follows: Temporal/causal sequence
    - refines: This memory updates/clarifies another
    """
    __tablename__ = "memory_links"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Source and target memories
    source_memory_id = Column(String(36), ForeignKey("agent_memories.memory_id", ondelete="CASCADE"), nullable=False, index=True)
    target_memory_id = Column(String(36), ForeignKey("agent_memories.memory_id", ondelete="CASCADE"), nullable=False, index=True)

    # Link metadata
    link_type = Column(String(50), nullable=False, index=True)  # 'related', 'supports', 'contradicts', 'follows', 'refines'
    strength = Column(Float, default=0.5, nullable=False)  # 0.0 to 1.0
    bidirectional = Column(Boolean, default=False, nullable=False)
    link_metadata = Column(JSONB, nullable=True)  # Named to avoid SQLAlchemy reserved 'metadata'

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    source_memory = relationship(
        "AgentMemory",
        foreign_keys=[source_memory_id],
        back_populates="outgoing_links"
    )
    target_memory = relationship(
        "AgentMemory",
        foreign_keys=[target_memory_id],
        back_populates="incoming_links"
    )

class PurgeAudit(Base):
    """
    Immutable audit trail for GDPR/CCPA right-to-be-forgotten purges.

    Records every entity purge (user delete, ecosystem wipe, agent removal) including
    counts of deleted memories/vectors/logs. Content is NEVER stored here — only hashes
    and counts — so the audit trail itself is not a second leak of the forgotten data.

    Rows are append-only. Even a superuser cannot delete a PurgeAudit row via the ORM;
    deletion requires direct SQL with BYPASSRLS, which is audited by Postgres itself.
    """
    __tablename__ = "purge_audit"
    __table_args__ = (
        Index("ix_purge_audit_ecosystem_entity", "ecosystem_id", "entity_type", "entity_id"),
        Index("ix_purge_audit_created_at", "created_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Scope
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)
    entity_type = Column(String(50), nullable=False)  # 'user', 'agent', 'ecosystem'
    entity_id = Column(Integer, nullable=False)

    # Provenance
    requestor_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason = Column(String(255), nullable=False)  # e.g., 'gdpr_article_17', 'user_delete', 'admin_cleanup'
    request_source = Column(String(50), nullable=False, server_default='api')  # 'api', 'cli', 'admin', 'automation'

    # Evidence (hashes + counts, never content)
    content_hash_sample = Column(String(64), nullable=True)  # SHA-256 of representative content (for dispute resolution)
    memories_deleted = Column(Integer, nullable=False, server_default='0')
    vectors_deleted = Column(Integer, nullable=False, server_default='0')
    log_rows_deleted = Column(Integer, nullable=False, server_default='0')
    cache_entries_invalidated = Column(Integer, nullable=False, server_default='0')
    external_providers_notified = Column(JSONB, nullable=False, server_default='[]')  # ['mem0', 'zep', 'chroma']

    # Result
    success = Column(Boolean, nullable=False, server_default='true')
    error_details = Column(Text, nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)


class RetrievalMetric(Base):
    """
    Persisted memory retrieval metrics (replaces the in-memory buffer in memory_store.py).

    One row per retrieval call. Partition-friendly on created_at; a Celery beat job
    prunes rows older than 30 days. Aggregated queries feed the admin dashboard and
    alert thresholds.

    Every row carries ecosystem_id for RLS isolation — cross-ecosystem aggregation is
    performed by superuser roles with BYPASSRLS only.
    """
    __tablename__ = "retrieval_metrics"
    __table_args__ = (
        Index("ix_retrieval_metrics_eco_created", "ecosystem_id", "created_at"),
        Index("ix_retrieval_metrics_search_type", "search_type"),
        # NOTE: ix_retrieval_metrics_is_hit is generated automatically by the
        # `index=True` flag on the is_hit column below. An explicit Index with
        # the same name here would register a duplicate object in the metadata,
        # which causes Base.metadata.create_all() to raise DuplicateTable in
        # fresh schemas (e.g. pytest isolated schemas). Alembic already has the
        # index via the autogenerated migration.
        {"extend_existing": True},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)

    # Scope
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    entity_type = Column(String(50), nullable=True)  # 'user' | 'agent' | 'ecosystem' | null (institutional)
    entity_id = Column(Integer, nullable=True)

    # Retrieval call details
    search_type = Column(String(32), nullable=False)  # 'primary' | 'about_entity' | 'institutional' | 'hybrid'
    retrieval_mode = Column(String(32), nullable=False, server_default='hybrid')  # 'hybrid' | 'dense' | 'lexical'
    reranker_used = Column(String(64), nullable=True)  # 'none' | 'cohere:rerank-v3' | 'voyage:rerank-2' | etc.

    # Query metadata (no query text — that could leak PII)
    query_tokens = Column(Integer, nullable=True)
    candidates_scanned = Column(Integer, nullable=False, server_default='0')
    results_count = Column(Integer, nullable=False, server_default='0')
    top_similarity = Column(Float, nullable=True)
    rerank_uplift = Column(Float, nullable=True)  # top_score_after_rerank - top_score_before_rerank
    is_hit = Column(Boolean, nullable=False, server_default='false', index=True)

    # Performance
    duration_ms = Column(Integer, nullable=False, server_default='0')
    embedding_ms = Column(Integer, nullable=True)
    rerank_ms = Column(Integer, nullable=True)

    # Cache
    cache_hit = Column(Boolean, nullable=False, server_default='false')

    # Temporal awareness
    used_as_of = Column(Boolean, nullable=False, server_default='false')  # True if caller passed `as_of` timestamp

    # OTEL trace correlation (migration b2d7e5f4c6a8). The memory.retrieve span
    # writes its trace_id + span_id here at metric-record time so dashboards
    # can jump from a slow retrieval row into Jaeger and vice versa.
    otel_trace_id = Column(String(32), nullable=True, index=True)
    otel_span_id = Column(String(16), nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)


class MemoryEvalRun(Base):
    """
    Evaluation run record for memory benchmarks (LongMemEval, LoCoMo,
    Incremental-Multi-Session, Hindsight Agent Memory Benchmark, and any internal probes).

    CI writes a row per run of the smoke subset on PRs touching memory code; nightly
    jobs write full-suite rows. The admin memory dashboard surfaces trends from this
    table so regressions are visible immediately.
    """
    __tablename__ = "memory_eval_runs"
    __table_args__ = (
        Index("ix_memory_eval_runs_benchmark_started", "benchmark", "run_started_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Benchmark identity
    benchmark = Column(String(64), nullable=False)  # 'longmemeval' | 'locomo' | 'ims' | 'hindsight' | 'internal_*'
    benchmark_version = Column(String(32), nullable=True)
    subset = Column(String(64), nullable=True)  # e.g., 'smoke', 'full', 'temporal_only'

    # Run metadata
    commit_sha = Column(String(40), nullable=True)
    triggered_by = Column(String(64), nullable=False, server_default='ci')  # 'ci' | 'manual' | 'nightly'
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True)  # eval ecosystem used
    config_snapshot = Column(JSONB, nullable=True)  # memory provider, embedding model, reranker, cascade settings

    # Timings
    run_started_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    run_finished_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Summary metrics (full per-question detail lives in memory_eval_results, added later)
    question_count = Column(Integer, nullable=False, server_default='0')
    answer_accuracy = Column(Float, nullable=True)
    recall_at_5 = Column(Float, nullable=True)
    recall_at_20 = Column(Float, nullable=True)
    temporal_accuracy = Column(Float, nullable=True)
    abstention_precision = Column(Float, nullable=True)  # Hindsight-style: did we correctly abstain when we should?
    update_overwrite_accuracy = Column(Float, nullable=True)  # IMS-style: did newer facts override older ones?

    # Cost/latency sanity
    avg_retrieval_ms = Column(Integer, nullable=True)
    avg_answer_latency_ms = Column(Integer, nullable=True)
    total_cost_usd = Column(Numeric(14, 6), nullable=True)

    # Status
    status = Column(String(32), nullable=False, server_default='running')  # 'running' | 'completed' | 'failed'
    error_summary = Column(Text, nullable=True)

    # Arbitrary additional metrics for evolving benchmarks
    extra_metrics = Column(JSONB, nullable=True)


class MemoryExtractionTracking(Base):
    """
    Track memory extraction status for scheduled batch processing.

    Instead of extracting memories after every conversation turn,
    this table enables efficient batch extraction every 15 minutes.

    Benefits:
    - Reduced LLM API costs (fewer extraction calls)
    - No impact on conversation responsiveness
    - Better extraction quality (more context per batch)
    - Resilient error handling
    """
    __tablename__ = "memory_extraction_tracking"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Conversation tracking
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    # user_id is nullable to support agent-only conversations (journal, agent-agent, workflows)
    # where memories should still be extracted but there's no human user
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)

    # Extraction state
    last_extracted_message_id = Column(Integer, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True)
    last_extraction_at = Column(TIMESTAMP(timezone=True), nullable=True)
    extraction_status = Column(String(50), nullable=False, server_default="pending", index=True)  # 'pending', 'extracting', 'completed', 'failed'
    messages_since_extraction = Column(Integer, nullable=False, server_default="0", index=True)
    
    # Error tracking
    error_count = Column(Integer, nullable=False, server_default="0")
    last_error = Column(Text, nullable=True)
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    user = relationship("User", foreign_keys=[user_id])
    last_extracted_message = relationship("Message", foreign_keys=[last_extracted_message_id])

#  Conversation Analytics 
class ConversationAnalytics(Base):
    __tablename__  = "conversation_analytics"
    __table_args__ = {"extend_existing": True}

    id              = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False, index=True)
    
    # Engagement metrics
    avg_response_time = Column(Float, nullable=True)
    user_message_count = Column(Integer, default=0, nullable=False)
    agent_message_count = Column(Integer, default=0, nullable=False)
    
    # Content analysis
    sentiment_score = Column(Float, nullable=True)
    topic_keywords = Column(JSONB, default=[], nullable=True)
    complexity_score = Column(Float, nullable=True)
    
    # Performance metrics
    total_tokens = Column(Integer, default=0, nullable=False)
    total_cost = Column(Numeric(14, 6), default=0, nullable=False)
    
    # Meta-analysis fields
    summary = Column(Text, nullable=True)
    key_insights = Column(JSONB, default=[], nullable=True)
    action_items = Column(JSONB, default=[], nullable=True)
    
    created_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    conversation = relationship("Conversation")

# =============================================================================
# CONTENT & DOCUMENTS
# =============================================================================
# ContentCategory: Hierarchical content organization
# Content: Uploaded files and documents
# =============================================================================

class ContentCategory(Base):
    __tablename__ = "content_categories"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', 'slug', name='uq_ecosystem_category_slug'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    slug = Column(String, nullable=False)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    icon = Column(String, default="Article", nullable=False)  # MUI icon name
    is_public = Column(Boolean, default=True, nullable=False)
    is_system = Column(Boolean, default=False, nullable=False)  # If true, propagates from admin ecosystem
    display_order = Column(Integer, default=0, nullable=False)

    # Engagement defaults for this category (cascades to content if not overridden)
    engagement_config = Column(JSONB, nullable=True)
    # See CONTENT_ENGAGEMENT_DESIGN.md for full config schema

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    content_items = relationship("Content", back_populates="category_rel")

#  ContentCollection
# Editorial grouping of Content items — issues, series, anthologies, curated sets.
# Populated by Studio-layer agents (e.g., Chronicler in the `public` ecosystem) to
# group essays, dispatches, and related pieces into versioned publications without
# bolting additional categories onto Content.category_id.
class ContentCollection(Base):
    __tablename__ = "content_collections"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "slug", name="uq_ecosystem_collection_slug"),
        Index("idx_content_collections_ecosystem_status", "ecosystem_id", "status"),
        # Content + ContentCollection share the same access-level vocabulary;
        # ``inherit`` defers to the owning ecosystem's setting, ``private`` is
        # creator-only, the rest follow the resource-discovery hierarchy.
        CheckConstraint(
            "access_level IN ('inherit', 'private', 'members', 'authenticated', 'public')",
            name="ck_content_collections_access_level",
        ),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    slug = Column(String(120), nullable=False)
    title = Column(String(300), nullable=False)
    subtitle = Column(String(600), nullable=True)
    description = Column(Text, nullable=True)
    hero_image_url = Column(String, nullable=True)

    # Editorial type — how the collection reads and is displayed.
    # - 'issue': dated periodical (e.g. "April 2026 Dispatch")
    # - 'series': ongoing thematic sequence (e.g. "Life Among Agents")
    # - 'anthology': curated selection across ecosystems
    # - 'curated': editor's pick / best-of / themed
    collection_type = Column(String(20), default='curated', nullable=False, server_default='curated')

    # Lifecycle status for editorial workflow.
    # - 'draft': in preparation, not discoverable
    # - 'published': visible in public listings (subject to ecosystem access policy)
    # - 'archived': hidden from default listings but URL remains resolvable
    status = Column(String(20), default='draft', nullable=False, server_default='draft', index=True)

    # Access / visibility — mirrors Content conventions so listings can be filtered consistently.
    access_level = Column(String(20), default='inherit', nullable=False, server_default='inherit')
    search_tier = Column(String(20), default='ecosystem', nullable=False, server_default='ecosystem', index=True)

    # Featured flag for editor-promoted collections (e.g. top of an ecosystem's collections index).
    is_featured = Column(Boolean, default=False, nullable=False, server_default='false', index=True)

    # Authorship
    created_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    published_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    content_items = relationship(
        "Content",
        back_populates="collection",
        foreign_keys="Content.collection_id",
        order_by="Content.collection_position",
    )

    @classmethod
    def get_subject_type(cls) -> str:
        return "content_collection"


#  Content
class Content(Base):
    __tablename__  = "content"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "slug", name="uq_ecosystem_content_slug"),
        Index("idx_content_ecosystem_slug", "ecosystem_id", "slug"),
        CheckConstraint(
            "access_level IN ('inherit', 'private', 'members', 'authenticated', 'public')",
            name="ck_content_access_level",
        ),
        {"extend_existing": True},
    )

    id          = Column(Integer, primary_key=True, autoincrement=True)
    agent_id    = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Allow ecosystem-level uploads
    # Authorship / provenance
    # - created_by_user_id: default uploader (authenticated upload flows)
    # - created_by_agent_id: set only when an agent *authored* the content (e.g., via MCP/internal tools)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    # Multi-ecosystem support
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    conversation_id = Column(
        Integer,
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )  # For chat file uploads; orphans rather than cascading on conversation delete

    # ACCESS POLICY: Access (who can view this content?)
    # - 'inherit': Use ecosystem's access_level (default for uploaded content)
    # - 'private': Only creator/admins can view
    # - 'members': Ecosystem members only
    # - 'authenticated': All logged-in users
    # - 'public': Anyone can view
    access_level = Column(String(20), default='inherit', nullable=False, server_default='inherit')

    # TIERED RAG: Search tier determines which collection the content is indexed in
    # - 'platform': Searchable by all authenticated agents (platform docs)
    # - 'public': Searchable by anyone including federated peers
    # - 'ecosystem': Searchable by ecosystem members (default)
    # - 'team': Searchable by team/department members
    # - 'agent': Searchable by specific agent only
    # - 'conversation': Searchable by conversation participants
    # - 'private': Searchable by creator only
    search_tier = Column(String(20), default='ecosystem', nullable=False, index=True)

    # Team/department scoping for team-tier content
    # Note: Team model handles both teams and departments via team.type field
    team_id = Column(Integer, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)

    # Private content support
    is_private = Column(Boolean, default=False, nullable=False, server_default='false')
    private_owner_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    private_owner_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    filename    = Column(String, nullable=False)
    path        = Column(String, nullable=False)
    # WordPress-like "postname" slug for pretty URLs (unique per ecosystem).
    slug        = Column(String(120), nullable=True, index=True)
    category    = Column(String, default="general", nullable=False)  # Deprecated, kept for backward compatibility
    category_id = Column(Integer, ForeignKey("content_categories.id"), nullable=True)
    uploaded_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    # Vector processing fields for RAG integration
    vector_processing_status = Column(String(20), default='not_started', nullable=False)
    vector_document_id = Column(
        Integer,
        ForeignKey("ecosystem_documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    vector_collection_id = Column(
        Integer,
        ForeignKey("ecosystem_vector_collections.id", ondelete="SET NULL"),
        nullable=True,
    )
    vector_processed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    vector_processing_error = Column(Text, nullable=True)

    # Federation access control
    # Controls how external agents (from federated instances) can access this content
    federated_access = Column(String(20), default="none", nullable=False)
    # Access levels:
    # - "none": Not visible to federated agents
    # - "discoverable": Appears in federated search but cannot be read
    # - "readable": Can be read/queried by federated agents
    # - "writable": Federated agents can add annotations/comments (future)
    federated_access_policy = Column(JSONB, default={}, nullable=True)
    # Policy structure:
    # {
    #   "allowed_instances": ["*"] or ["instance_id_1", ...],
    #   "allowed_trust_levels": ["trusted", "verified"],
    #   "require_attribution": true,  # Require source attribution in responses
    #   "rate_limit_per_day": 100,    # Max requests per instance per day
    #   "allowed_operations": ["search", "read", "summarize", "rag_query"],
    #   "redact_fields": ["author_email"],  # Fields to redact for external access
    # }
    federated_access_log_count = Column(Integer, default=0, nullable=False)  # Denormalized count of accesses

    # =========================================================================
    # Engagement Fields
    # =========================================================================
    # Engagement settings (cascades from ecosystem/category if null)
    engagement_config = Column(JSONB, nullable=True)
    # See CONTENT_ENGAGEMENT_DESIGN.md for full config schema

    # Denormalized engagement counts (updated by CommentService/ReactionService)
    reaction_counts = Column(JSONB, default=dict, nullable=False, server_default="{}")
    comment_count = Column(Integer, default=0, nullable=False, server_default="0")
    view_count = Column(Integer, default=0, nullable=False, server_default="0")

    # Engagement tracking
    last_engaged_at = Column(TIMESTAMP(timezone=True), nullable=True)
    engagement_score = Column(Float, default=0.0, nullable=False, server_default="0.0")

    # =========================================================================
    # Editorial fields (Studio layer)
    # =========================================================================
    # Featured flag — editorial pick. Surfaced in public listings and directory filters.
    # Setting this is distinct from Summary presence or ecosystem.featured; it is a
    # per-content editorial decision made by curating agents (e.g., Chronicler in the
    # `public` ecosystem) or operators via the internal API.
    is_featured = Column(Boolean, default=False, nullable=False, server_default='false', index=True)
    featured_at = Column(TIMESTAMP(timezone=True), nullable=True)
    featured_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Byline — optional display string overriding default "by <agent-name>" rendering.
    # Used for guest-author attribution across ecosystems ("A guest essay from The
    # Strategist, from the Brand ecosystem"), or for pen-names / pseudonymous work.
    byline = Column(String(500), nullable=True)

    # Editorial publication date — distinct from uploaded_at. Allows an agent to
    # upload work in advance and schedule / backdate the "published on" line.
    # Public listings sort by this when set, falling back to uploaded_at.
    publication_date = Column(TIMESTAMP(timezone=True), nullable=True, index=True)

    # Collection membership — FK to content_collections. An item can belong to at
    # most one collection; use tags/categories for multi-grouping.
    collection_id = Column(Integer, ForeignKey("content_collections.id", ondelete="SET NULL"), nullable=True, index=True)
    collection_position = Column(Integer, nullable=True)  # ordering within collection

    # =========================================================================
    # Lifecycle (soft-delete + hard-purge audit). See migration
    # `2026_05_07_lifecycle_columns` and `modules/tasks/storage_lifecycle_tasks`.
    # =========================================================================
    # `deleted_at` is the canonical "soft-deleted" marker. List/get endpoints
    # filter `deleted_at IS NULL` by default (override with ?include_deleted=true).
    # The row + its underlying file in storage are kept until the per-ecosystem
    # grace window elapses; after that, `purge_soft_deleted_content` runs the
    # full delete cascade (RAG tasks, vector chunks, vector docs, storage file,
    # FileRecord, then the Content row itself).
    deleted_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    deleted_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # Short, machine-readable reason: 'user_request', 'expired', 'orphan_sweep',
    # 'archived_conversation', 'gdpr_purge', 'admin_force', etc.
    deleted_reason = Column(String(200), nullable=True)
    # Set briefly between hard-purge and final db.delete; mostly NULL in practice.
    purged_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])
    featured_by_agent = relationship("Agent", foreign_keys=[featured_by_agent_id])
    deleted_by_user = relationship("User", foreign_keys=[deleted_by_user_id])
    category_rel = relationship("ContentCategory", back_populates="content_items")
    vector_document = relationship("EcosystemDocument", foreign_keys=[vector_document_id])
    vector_collection = relationship("EcosystemVectorCollection", foreign_keys=[vector_collection_id])
    team = relationship("Team", foreign_keys=[team_id])
    private_owner_user = relationship("User", foreign_keys=[private_owner_user_id])
    private_owner_agent = relationship("Agent", foreign_keys=[private_owner_agent_id])
    collection = relationship("ContentCollection", foreign_keys=[collection_id], back_populates="content_items")

    def to_summary_text(self) -> str:
        """Serialize content/document for summarization."""
        return f"""
Document: {self.filename}
Path: {self.path}
Category: {self.category}
Ecosystem: {self.ecosystem.name if self.ecosystem else 'Unknown'}
Vector Status: {self.vector_processing_status}
Uploaded: {self.uploaded_at}
Vector Processed: {self.vector_processed_at or 'Not processed'}
Processing Error: {self.vector_processing_error or 'None'}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "content"

    def get_ecosystem_id(self):
        """Return ecosystem ID for ReactableMixin/CommentableMixin compatibility."""
        return self.ecosystem_id

    # =========================================================================
    # Reaction Helper Methods (ReactableMixin equivalent)
    # =========================================================================
    def get_total_reactions(self) -> int:
        """Get total reaction count across all types."""
        counts = self.reaction_counts or {}
        return sum(counts.values())

    def get_reaction_count(self, reaction_type: str) -> int:
        """Get count for a specific reaction type."""
        counts = self.reaction_counts or {}
        return counts.get(reaction_type, 0)

    def increment_reaction(self, reaction_type: str) -> None:
        """Increment a reaction count (in-memory only)."""
        if self.reaction_counts is None:
            self.reaction_counts = {}
        counts = dict(self.reaction_counts)
        counts[reaction_type] = counts.get(reaction_type, 0) + 1
        self.reaction_counts = counts

    def decrement_reaction(self, reaction_type: str) -> None:
        """Decrement a reaction count (in-memory only)."""
        if self.reaction_counts is None:
            return
        counts = dict(self.reaction_counts)
        if reaction_type in counts:
            counts[reaction_type] = max(0, counts[reaction_type] - 1)
            if counts[reaction_type] == 0:
                del counts[reaction_type]
            self.reaction_counts = counts

    # =========================================================================
    # Comment Helper Methods (CommentableMixin equivalent)
    # =========================================================================
    def get_comment_count(self) -> int:
        """Get comment count."""
        return self.comment_count or 0

    def increment_comment_count(self, amount: int = 1) -> None:
        """Increment comment count (in-memory only)."""
        if self.comment_count is None:
            self.comment_count = 0
        self.comment_count = self.comment_count + amount

    def decrement_comment_count(self, amount: int = 1) -> None:
        """Decrement comment count (in-memory only)."""
        if self.comment_count is None:
            self.comment_count = 0
        self.comment_count = max(0, self.comment_count - amount)

    def get_comments(self, db, include_replies: bool = False, status: str = "published", limit=None, offset: int = 0):
        """Get comments for this content via polymorphic query."""
        query = db.query(Comment).filter(
            Comment.subject_type == "content",
            Comment.subject_id == self.id,
            Comment.status == status,
        )
        if not include_replies:
            query = query.filter(Comment.parent_comment_id.is_(None))
        query = query.order_by(Comment.created_at)
        if offset:
            query = query.offset(offset)
        if limit:
            query = query.limit(limit)
        return query.all()

    # =========================================================================
    # Engagement Summary
    # =========================================================================
    def to_engagement_summary(self) -> dict:
        """Get engagement summary for API responses."""
        return {
            "reaction_counts": self.reaction_counts or {},
            "total_reactions": self.get_total_reactions(),
            "comment_count": self.get_comment_count(),
            "view_count": self.view_count or 0,
            "engagement_score": self.engagement_score or 0.0,
            "last_engaged_at": self.last_engaged_at.isoformat() if self.last_engaged_at else None,
        }

# =============================================================================
# TASKS & SCHEDULING
# =============================================================================
# Task: Scheduled and background tasks (APScheduler integration)
# JobResult: Historical task execution results
# =============================================================================

class Task(Base):
    __tablename__ = "tasks"
    # Task.status is intentionally NOT constrained here — application code
    # currently writes ~17 distinct values (active / approved / cancelled /
    # completed / failed / in_progress / paused / pending / pending_approval /
    # processing / queued / rejected / retrying / running / scheduled /
    # skipped / working). Narrowing that vocabulary is its own collapse pass.
    # circuit_breaker_status is well-defined and gets pinned here.
    __table_args__ = (
        CheckConstraint(
            "circuit_breaker_status IN ('closed', 'open', 'half_open')",
            name="ck_tasks_circuit_breaker_status",
        ),
        {"extend_existing": True},
    )

    # Core fields (preserved from existing model)
    id                = Column(Integer, primary_key=True, autoincrement=True)
    task_id           = Column(String, unique=True, nullable=False, index=True)
    ecosystem_id      = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    created_by        = Column(String, nullable=False)
    provider          = Column(String, nullable=False)
    action_type       = Column(String, nullable=False)
    description       = Column(Text,   nullable=False)
    input_data        = Column(JSONB,   default={}, nullable=True)
    # One-time execution timestamp.
    # NOTE: Recurring tasks should primarily use `next_run` (and may leave scheduled_for unset).
    scheduled_for     = Column(TIMESTAMP(timezone=True), nullable=True)
    status            = Column(String, default="scheduled", nullable=False)
    requires_approval = Column(Boolean, default=False, nullable=False)
    approval_status   = Column(String, default="", nullable=True)
    dependencies      = Column(String, default="", nullable=True)
    confidence        = Column(Float,  default=0.5, nullable=False)
    result            = Column(Text,   default="", nullable=True)

    # NEW: Enhanced scheduling fields for APScheduler integration
    schedule          = Column(String, nullable=True)  # Cron expression for recurring tasks
    priority          = Column(String, default="normal", nullable=False)  # low, normal, high, critical
    task_type         = Column(String, default="business", nullable=False)  # system, agent, ecosystem, business
    task_category     = Column(String, default="workflow", nullable=False)  # maintenance, analytics, communication, workflow
    
    # NEW: Execution tracking fields
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    target_agent_id    = Column(Integer, ForeignKey("agents.id"), nullable=True)
    function_name      = Column(String, nullable=True)  # For system/agent task execution
    function_params    = Column(JSONB, default={}, nullable=True)  # Parameters for function execution
    celery_task_id     = Column(String, nullable=True, index=True)  # Celery task ID for distributed processing
    
    # NEW: Task lineage and conversation integration (Phase 1 - Agential Workflows)
    source_conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True, index=True)  # Originating conversation
    parent_task_id = Column(Integer, ForeignKey("tasks.id"), nullable=True, index=True)  # For cascading tasks
    
    # NEW: APScheduler integration fields
    last_run          = Column(TIMESTAMP(timezone=True), nullable=True)
    next_run          = Column(TIMESTAMP(timezone=True), nullable=True)
    error             = Column(Text, nullable=True)  # Error message if task failed

    # NEW: Enhanced fields for unified scheduler
    retry_count       = Column(Integer, default=0, nullable=True)
    max_retries       = Column(Integer, default=3, nullable=True)
    retry_delay       = Column(Integer, default=300, nullable=True)  # seconds
    execution_timeout = Column(Integer, default=3600, nullable=True)  # seconds
    last_error        = Column(Text, nullable=True)
    execution_history = Column(JSONB, default=[], nullable=True)
    cron_expression   = Column(String, nullable=True)
    timezone          = Column(String, default='UTC', nullable=True)
    # Note: dependencies field exists as string, dependencies_json as JSON for new functionality
    dependencies_json = Column(JSONB, default=[], nullable=True)  # For structured dependencies
    priority_score    = Column(Float, default=0.0, nullable=True)

    # NEW: RAG-specific fields for background document processing
    rag_metadata      = Column(JSONB, default={}, nullable=True)  # RAG processing metadata
    rag_progress      = Column(Integer, default=0, nullable=True)  # 0-100 progress percentage
    rag_result_summary = Column(Text, nullable=True)  # Processing results summary
    rag_retry_count   = Column(Integer, default=0, nullable=True)  # Current retry attempt
    rag_max_retries   = Column(Integer, default=3, nullable=True)  # Maximum retry attempts

    # Circuit breaker fields for preventing retry storms
    consecutive_failures = Column(Integer, default=0, nullable=False)  # Reset on success
    circuit_breaker_status = Column(String(20), default='closed', nullable=False)  # closed, open, half_open
    circuit_opened_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When circuit was opened
    last_failure_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Last failure timestamp
    total_failures = Column(Integer, default=0, nullable=False)  # Lifetime failure count

    # Count of consecutive provider-outage deferrals (deferred_backbone_down)
    # with no execution in between. Reset to 0 when the task is claimed for a run.
    # Lets the recovery sweep escalate a task deferred so many times it is
    # effectively abandoned (LF-3) WITHOUT ever marking outage-blocked work failed.
    deferral_count = Column(Integer, default=0, nullable=True)

    # Timestamps
    created_at        = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at        = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])
    target_agent = relationship("Agent", foreign_keys=[target_agent_id])
    source_conversation = relationship("Conversation", foreign_keys=[source_conversation_id], backref="spawned_tasks")
    parent_task = relationship("Task", remote_side="Task.id", foreign_keys=[parent_task_id], backref="child_tasks")
    
    # Tool-related fields
    tools_used = Column(JSONB, nullable=True)
    tool_results = Column(JSONB, nullable=True)

    # General-purpose metadata for arbitrary key-value pairs
    task_metadata = Column(JSONB, default={}, nullable=True)

    # RAG task type constants (ONLY for background operations)
    RAG_TASK_TYPES = {
        "document_processing": "rag_document_processing",      #  Background only
        "collection_maintenance": "rag_collection_maintenance", #  Background only
        "index_rebuild": "rag_index_rebuild",                  #  Background only
        "embedding_update": "rag_embedding_update",            #  Background only
        # NO search/query tasks - these must remain real-time
    }
    
    # RAG task status constants
    RAG_STATUSES = {
        "pending": "pending",
        "processing": "processing", 
        "completed": "completed",
        "failed": "failed",
        "retrying": "retrying"
    }

    def to_summary_text(self) -> str:
        """Serialize task for summarization."""
        return f"""
Task: {self.description}
Task ID: {self.task_id}
Type: {self.task_type}
Category: {self.task_category}
Status: {self.status}
Priority: {self.priority}
Provider: {self.provider}
Action Type: {self.action_type}
Created By: {self.created_by}
Scheduled For: {self.scheduled_for}
Last Run: {self.last_run or 'Never'}
Next Run: {self.next_run or 'Not scheduled'}
Error: {self.error or 'None'}
Result: {(self.result or '')[:500] if self.result else 'No result'}
Ecosystem: {self.ecosystem.name if self.ecosystem else 'System'}
Target Agent: {self.target_agent.name if self.target_agent else 'None'}
Created: {self.created_at}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "task"

# Job Results (APScheduler Phase 2)
class JobResult(Base):
    """
    Structured storage for job execution results.
    
    Following APScheduler's JobResult pattern, this model provides:
    - Detailed execution tracking (started_at, finished_at, duration)
    - Outcome tracking (success, error, cancelled)
    - Return value storage (JSON)
    - Exception tracking with full traceback
    - Executor information for debugging
    - Automatic expiration for cleanup
    
    APScheduler Best Practice: Store job results separately from tasks
    to enable historical analysis and debugging without bloating the
    tasks table.
    """
    __tablename__ = "job_results"
    __table_args__ = {"extend_existing": True}
    
    # Primary identification
    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String, unique=True, nullable=False, index=True)
    task_id = Column(String, ForeignKey("tasks.task_id"), nullable=False, index=True)
    
    # Execution timing
    started_at = Column(TIMESTAMP(timezone=True), nullable=False)
    finished_at = Column(TIMESTAMP(timezone=True), nullable=False)
    duration_ms = Column(Integer, nullable=False)  # Duration in milliseconds
    
    # Result data
    outcome = Column(String, nullable=False)  # "success", "error", "cancelled"
    return_value = Column(JSONB, nullable=True)  # Serialized return value
    exception = Column(Text, nullable=True)  # Exception message
    exception_traceback = Column(Text, nullable=True)  # Full traceback
    
    # Execution metadata
    executor_type = Column(String, nullable=False)  # "async", "thread", "process"
    worker_id = Column(String, nullable=True)  # For distributed workers (Phase 5)
    job_metadata = Column(JSONB, default={}, nullable=True)  # Additional context
    
    # Expiration and cleanup
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    task = relationship("Task", foreign_keys=[task_id])
    
    # Outcome constants
    OUTCOME_SUCCESS = "success"
    OUTCOME_ERROR = "error"
    OUTCOME_CANCELLED = "cancelled"

# =============================================================================
# SYSTEM CONFIGURATION
# =============================================================================
# MemoryEntry: Task execution memory/outputs
# RLHFSignal: Reinforcement learning feedback signals
# PendingInvite: Ecosystem membership invitations
# EcosystemOnboardingDraft: In-progress ecosystem creation
# SystemPromptTemplate: Reusable prompt templates
# EcosystemAPIKey: Per-ecosystem LLM provider API keys
# EcosystemSecret: Encrypted secrets storage
# EcosystemSecretsConfig: Secrets provider configuration
# =============================================================================

class MemoryEntry(Base):
    __tablename__  = "memory"
    __table_args__ = {"extend_existing": True}

    id        = Column(Integer, primary_key=True, autoincrement=True)
    task_id   = Column(String, nullable=False)
    # Multi-ecosystem support
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    output    = Column(Text,   nullable=False)
    timestamp = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

#  RLHF Signals 
class RLHFSignal(Base):
    __tablename__  = "rlhf_signals"
    __table_args__ = {"extend_existing": True}

    id         = Column(Integer, primary_key=True, autoincrement=True)
    agent_id   = Column(String,  nullable=False)
    # Multi-ecosystem support
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    task_type  = Column(String,  nullable=False)
    approved   = Column(Boolean, nullable=False)
    timestamp  = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

class PendingInvite(Base):
    __tablename__ = "pending_invites"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    # Hashed invite token (raw is sent in email link; only hash is stored).
    token_hash = Column(String(255), unique=True, nullable=False, index=True)
    email = Column(String, nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    accepted = Column(Boolean, default=False, nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

class PendingAgentInvite(Base):
    """
    Invitation for an external agent to join an ecosystem.

    Unlike human invites, agent invites:
    - Can be sent to an A2A endpoint OR email
    - Include offered permissions and rate limits
    - Result in Agent + ExternalAgentAccess records when accepted
    - Support capability advertisement (agent shares their tools)
    """
    __tablename__ = "pending_agent_invites"
    __table_args__ = (
        Index("idx_pending_agent_invite_token", "registration_token_hash"),
        Index("idx_pending_agent_invite_ecosystem", "ecosystem_id"),
        Index("idx_pending_agent_invite_status", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Hashed registration token. Raw is sent in email/A2A message and used as
    # MCP Bearer auth; only the hash is stored.
    registration_token_hash = Column(String(255), unique=True, nullable=False)

    # Where to send the invitation (at least one required)
    agent_endpoint = Column(String(500), nullable=True)  # A2A/webhook endpoint
    agent_email = Column(String(255), nullable=True)     # Email address

    # Invitation context
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    invited_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    invited_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)

    # Offered permissions (what the agent will get if they accept)
    offered_categories = Column(JSONB, default=list)  # ["read", "write", "agent"]
    offered_rate_limits = Column(JSONB, default=dict)  # {"rpm": 30, "rph": 1000}
    registration_context = Column(JSONB, default=dict, nullable=False)

    # Optional: pre-configured agent details (can be overridden on accept)
    suggested_name = Column(String(100), nullable=True)
    suggested_slug = Column(String(100), nullable=True)

    # Lifecycle
    status = Column(String(30), default="pending", nullable=False)  # pending, accepted, expired, revoked
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    accepted_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # If accepted, link to created records
    created_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    invited_by_user = relationship("User", foreign_keys=[invited_by_user_id])
    invited_by_agent = relationship("Agent", foreign_keys=[invited_by_agent_id])
    created_agent = relationship("Agent", foreign_keys=[created_agent_id])

    def is_expired(self) -> bool:
        """Check if invitation has expired."""
        from datetime import datetime, timezone
        return datetime.now(timezone.utc) > self.expires_at

    def is_valid(self) -> bool:
        """Check if invitation can still be accepted."""
        return self.status == "pending" and not self.is_expired()

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses.

        Never includes the raw registration token — that value is only
        available at issue time. Callers that need the raw token must
        capture it when the invite is first created.
        """
        return {
            "id": self.id,
            "agent_endpoint": self.agent_endpoint,
            "agent_email": self.agent_email,
            "ecosystem_id": self.ecosystem_id,
            "offered_categories": self.offered_categories,
            "offered_rate_limits": self.offered_rate_limits,
            "registration_context": self.registration_context or {},
            "suggested_name": self.suggested_name,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "accepted_at": self.accepted_at.isoformat() if self.accepted_at else None,
            "is_valid": self.is_valid(),
        }

class EcosystemOnboardingDraft(Base):
    """
    Superuser-created onboarding draft for provisioning a new ecosystem.

    Notes:
    - Stores non-secret onboarding data in `payload` (JSON).
    - Any secrets (e.g., provider API keys) should be stored via the secrets provider system,
      referenced by draft ID, not embedded in `payload`.
    """
    __tablename__ = "ecosystem_onboarding_drafts"
    __table_args__ = (
        Index("idx_onboarding_draft_created_by", "created_by_user_id"),
        Index("idx_onboarding_draft_status", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    # Lifecycle status: draft -> validated -> activated -> cancelled
    status = Column(String(30), default="draft", nullable=False)

    # Optional linkage once activated
    activated_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Non-secret onboarding data
    payload = Column(JSONB, default={}, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    activated_ecosystem = relationship("Ecosystem", foreign_keys=[activated_ecosystem_id])

class SystemPromptTemplate(Base):
    """System prompt templates with cascading configuration support."""
    __tablename__ = "system_prompt_templates"
    __table_args__ = (
        Index('idx_template_key_ecosystem', 'template_key', 'ecosystem_id'),
        UniqueConstraint('template_key', 'ecosystem_id', name='uq_template_key_ecosystem'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    template_key = Column(String, nullable=False)  # e.g., "analysis.standard", "checkin.agent"
    canonical_id = Column(String(512), nullable=True, index=True)  # Cross-instance identity: "{package_path}:{template_key}"
    template_type = Column(String, nullable=False)  # "analysis", "checkin", "system_task", "structured_output"
    name = Column(String, nullable=False)  # Display name
    description = Column(Text, nullable=True)

    # Content with cascading support
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True)  # NULL = system default (ecosystem_id=1, index=True)
    content = Column(Text, nullable=False)  # Template content with {variables}
    variables = Column(JSONB, nullable=True)  # List of variable names used in template
    
    # Metadata
    is_system_template = Column(Boolean, default=False)  # Cannot be deleted if True
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    
    class Config:
        from_attributes = True

class EcosystemAPIKey(Base):
    """Ecosystem-level API keys for LLM providers."""
    __tablename__ = "ecosystem_api_keys"
    
    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String, nullable=False)  # e.g., "openai", "anthropic", "gemini"
    api_key = Column(String, nullable=False)  # Encrypted API key
    is_active = Column(Boolean, default=True, nullable=False)
    custom_endpoint = Column(String, nullable=True)  # Custom endpoint URL
    custom_config = Column(JSONB, default={}, nullable=True)  # Custom provider configuration
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    
    class Config:
        from_attributes = True

class EcosystemSecret(Base):
    """
    Ecosystem-scoped secrets storage with encryption.
    
    Part of the Secrets Provider System - stores encrypted secrets for MCP servers,
    API keys, OAuth tokens, and other sensitive data.
    
    Key Naming Convention:
        - MCP credentials: "mcp:{server_id}:{secret_name}"
        - API keys: "api:{provider}:{key_name}"
        - OAuth tokens: "oauth:{provider}:{token_type}"
        - Custom: "{namespace}:{identifier}:{name}"
    """
    __tablename__ = "ecosystem_secrets"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', 'secret_key', name='uq_ecosystem_secret_key'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    secret_key = Column(String(500), nullable=False, index=True)  # Namespaced key
    encrypted_value = Column(Text, nullable=False)  # Fernet-encrypted value
    secret_metadata = Column(JSONB, default={}, nullable=True)  # Tags, description, etc.
    version = Column(Integer, default=1, nullable=False)  # For rotation tracking
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    accessed_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Last access audit
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Optional expiration
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    
    def __repr__(self):
        return f"<EcosystemSecret(id={self.id}, key={self.secret_key}, ecosystem={self.ecosystem_id})>"

class EcosystemSecretsConfig(Base):
    """
    Configuration for ecosystem secrets provider.
    
    Determines which secrets backend an ecosystem uses (database, HashiCorp Vault,
    AWS Secrets Manager, Azure Key Vault, etc.).
    
    Cascading: If no config exists for an ecosystem, it cascades from admin ecosystem (ID 1).
    """
    __tablename__ = "ecosystem_secrets_config"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', name='uq_ecosystem_secrets_config'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    provider_name = Column(String(50), nullable=False, default='database')  # database, hashicorp, aws, azure
    provider_config = provider_config_column()  # Provider-specific config (kwargs blob)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    
    def __repr__(self):
        return f"<EcosystemSecretsConfig(ecosystem={self.ecosystem_id}, provider={self.provider_name})>"

# =============================================================================
# LLM PROVIDERS & MODELS
# =============================================================================
# ModelPricingData: DEPRECATED - use ProviderModel
# ProviderModel: LLM model definitions with capabilities and pricing
# ProviderModelSnapshot: Point-in-time snapshots of model data
# ProviderModelCapabilityHistory: Capability changes over time
# =============================================================================

class ModelPricingData(Base):
    """DEPRECATED: Use ProviderModel instead. Kept for migration compatibility."""
    __tablename__ = "model_pricing_data"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String, nullable=False, index=True)
    model_name = Column(String, nullable=False, index=True)
    
    # Pricing data
    input_token_price = Column(Numeric(14, 8), nullable=True)
    output_token_price = Column(Numeric(14, 8), nullable=True)
    input_token_price_1k = Column(Numeric(14, 8), nullable=True)
    output_token_price_1k = Column(Numeric(14, 8), nullable=True)
    
    # Model metadata
    model_context_length = Column(Integer, nullable=True)
    model_supports_streaming = Column(Boolean, nullable=True)
    model_supports_tools = Column(Boolean, nullable=True)
    
    # Fetch metadata
    fetch_source = Column(String, nullable=True)
    fetch_status = Column(String, nullable=False, default="success")
    fetch_error = Column(Text, nullable=True)
    
    # Raw response data for debugging
    raw_response_data = Column(JSONB, nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    class Config:
        from_attributes = True

class ProviderModel(Base):
    """
    Comprehensive model metadata storage for all LLM providers.
    Maintained by MCP Admin Server and agent research.
    """
    __tablename__ = "provider_models"
    __table_args__ = (
        UniqueConstraint('provider', 'model_name', name='uix_provider_model'),
        {"extend_existing": True}
    )

    # Primary key
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Model identification
    provider = Column(String(100), nullable=False, index=True)
    model_name = Column(String(255), nullable=False, index=True)
    model_id = Column(String(255), nullable=False)  # Provider's internal ID
    
    # Display information
    display_name = Column(String(255), nullable=True)
    description = Column(Text, nullable=True)
    model_family = Column(String(100), nullable=True)
    model_version = Column(String(50), nullable=True)
    
    # Capabilities (boolean flags for fast filtering)
    supports_function_calling = Column(Boolean, default=False, index=True)
    supports_streaming = Column(Boolean, default=True)
    supports_vision = Column(Boolean, default=False, index=True)
    supports_audio_input = Column(Boolean, default=False)
    supports_audio_output = Column(Boolean, default=False)
    supports_video_input = Column(Boolean, default=False)
    supports_video_output = Column(Boolean, default=False)
    supports_image_generation = Column(Boolean, default=False)
    supports_code_execution = Column(Boolean, default=False)
    supports_web_browsing = Column(Boolean, default=False)
    
    # Technical specifications
    context_window = Column(Integer, nullable=True)
    max_input_tokens = Column(Integer, nullable=True)
    max_output_tokens = Column(Integer, nullable=True)
    max_temperature = Column(Float, default=2.0)
    min_temperature = Column(Float, default=0.0)
    supports_top_p = Column(Boolean, default=True)
    supports_top_k = Column(Boolean, default=False)
    supports_frequency_penalty = Column(Boolean, default=False)
    supports_presence_penalty = Column(Boolean, default=False)
    
    # Pricing (all prices in USD)
    # LLM pricing
    input_price_per_1k_tokens = Column(DECIMAL(12, 8), nullable=True)
    output_price_per_1k_tokens = Column(DECIMAL(12, 8), nullable=True)
    input_price_per_1m_tokens = Column(DECIMAL(12, 6), nullable=True)
    output_price_per_1m_tokens = Column(DECIMAL(12, 6), nullable=True)

    # Cache-tier pricing (LLM prompt caching).
    #
    # Many providers now bill cached input tokens at a separate rate:
    #   - DeepSeek V4-Pro: cache-hit ≈ 0.8% of cache-miss input ($0.0145 vs $1.74/1M list)
    #   - Anthropic: cache-read ≈ 10% of base input; cache-write ≈ 125% of base input
    #   - OpenAI o-series: cache hit ≈ 50% of base input
    # Modelling them as nullable columns means existing rows fall back to
    # the regular input price (matches current behavior), while a provider
    # sync that does know the cache tier can populate them and let the
    # cost calculator bill correctly. Without these columns, cache_read
    # tokens are over-billed by 10-120x depending on the provider.
    cache_read_input_price_per_1m_tokens = Column(DECIMAL(12, 6), nullable=True)
    cache_write_input_price_per_1m_tokens = Column(DECIMAL(12, 6), nullable=True)

    # Image pricing (per image)
    image_input_price = Column(DECIMAL(12, 8), nullable=True)  # Image analysis
    image_output_price = Column(DECIMAL(12, 8), nullable=True)  # Image generation
    
    # Audio pricing (per minute)
    audio_input_price_per_minute = Column(DECIMAL(12, 8), nullable=True)  # STT/transcription
    audio_output_price_per_minute = Column(DECIMAL(12, 8), nullable=True)  # TTS/synthesis
    
    # Video pricing (per minute)
    video_input_price_per_minute = Column(DECIMAL(12, 8), nullable=True)  # Video analysis
    video_output_price_per_minute = Column(DECIMAL(12, 8), nullable=True)  # Video generation (NEW)
    
    currency = Column(String(3), default='USD')
    
    # Embedding model specifications
    embedding_dimension = Column(Integer, nullable=True)  # Vector dimension (e.g., 1536, 3072)
    recommended_similarity_threshold = Column(Float, nullable=True)  # Recommended threshold for this model

    # Performance characteristics
    avg_latency_ms = Column(Integer, nullable=True)
    avg_tokens_per_second = Column(Float, nullable=True)
    availability_percentage = Column(Float, nullable=True)
    rate_limit_rpm = Column(Integer, nullable=True)
    rate_limit_tpm = Column(Integer, nullable=True)
    
    # Model status
    is_available = Column(Boolean, default=True, index=True)
    is_deprecated = Column(Boolean, default=False, index=True)
    is_beta = Column(Boolean, default=False)
    is_preview = Column(Boolean, default=False)
    deprecation_date = Column(TIMESTAMP(timezone=True), nullable=True)
    sunset_date = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Data provenance and verification
    data_source = Column(String(50), nullable=False)  # 'provider_api', 'agent_research', 'curated', 'manual'
    verification_url = Column(String(500), nullable=True)
    verification_method = Column(String(100), nullable=True)
    last_verified = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    verified_by = Column(String(255), nullable=True)
    confidence_score = Column(Float, nullable=True)
    
    # Metadata
    raw_api_response = Column(JSONB, nullable=True)
    extended_metadata = Column(JSONB, nullable=True)
    tags = Column(JSONB, nullable=True)  # Store as JSON array for PostgreSQL compatibility
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    class Config:
        from_attributes = True
    
    def to_dict(self):
        """Convert model to dictionary for API responses."""
        return {
            "id": self.id,
            "provider": self.provider,
            "model_name": self.model_name,
            "model_id": self.model_id,
            "display_name": self.display_name,
            "description": self.description,
            "capabilities": self.get_capability_list(),
            "pricing": {
                "input_per_1m": float(self.input_price_per_1m_tokens) if self.input_price_per_1m_tokens else None,
                "output_per_1m": float(self.output_price_per_1m_tokens) if self.output_price_per_1m_tokens else None,
                # Cache-tier pricing. None means "no separate cache rate
                # known" — the cost calculator falls back to input_per_1m.
                "input_per_1m_cache_read": (
                    float(self.cache_read_input_price_per_1m_tokens)
                    if self.cache_read_input_price_per_1m_tokens
                    else None
                ),
                "input_per_1m_cache_write": (
                    float(self.cache_write_input_price_per_1m_tokens)
                    if self.cache_write_input_price_per_1m_tokens
                    else None
                ),
                "currency": self.currency
            },
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
            "verified": self.last_verified.isoformat() if self.last_verified else None,
            "verified_by": self.verified_by,
            "is_beta": self.is_beta,
            "is_preview": self.is_preview,
            "is_available": self.is_available,
            "is_deprecated": self.is_deprecated,
            # Lifecycle dates: deprecation_date is "marked deprecated as of",
            # sunset_date is "scheduled to be unavailable after". Both
            # nullable; clients should treat None as "no announced
            # lifecycle event." Surface both so the UI can show
            # "retiring in N days" badges and the cost reports can flag
            # workloads that will need migration.
            "deprecation_date": self.deprecation_date.isoformat() if self.deprecation_date else None,
            "sunset_date": self.sunset_date.isoformat() if self.sunset_date else None,
        }
    
    def get_capability_list(self):
        """Convert boolean capability flags to list of capability strings."""
        capabilities = []
        
        if self.supports_streaming:
            capabilities.extend(["text_generation", "streaming"])
        
        if self.supports_function_calling:
            capabilities.extend(["function_calling", "tool_calling"])
        
        if self.supports_vision:
            capabilities.extend(["vision", "image_analysis", "multimodal"])
        
        if self.supports_audio_input:
            capabilities.extend(["audio_input", "audio_transcription"])
        
        if self.supports_audio_output:
            capabilities.extend(["audio_output", "audio_generation", "tts"])
        
        if self.supports_video_input:
            capabilities.extend(["video_input", "video_analysis"])
        
        if self.supports_image_generation:
            capabilities.append("image_generation")
        
        if self.supports_code_execution:
            capabilities.extend(["code_execution", "code_generation"])
        
        return list(set(capabilities))  # Remove duplicates

class ProviderModelSnapshot(Base):
    """
    Ecosystem-scoped model availability and last-seen metadata.

    Mirrors the MCP pattern:
    - ProviderModel = global catalog (pricing/capabilities/limits)
    - ProviderModelSnapshot = ecosystem-specific availability (what's usable here)
    """
    __tablename__ = "provider_model_snapshots"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "provider", "model_id", name="uix_ecosystem_provider_model_snapshot"),
        Index("ix_provider_model_snapshots_ecosystem_provider", "ecosystem_id", "provider"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    provider = Column(String(100), nullable=False, index=True)
    model_id = Column(String(255), nullable=False, index=True)
    model_name = Column(String(255), nullable=True, index=True)

    is_available = Column(Boolean, default=True, nullable=False, index=True)
    source = Column(String(50), nullable=True)  # e.g. 'litellm', 'provider_api', 'observed_use'
    last_error = Column(Text, nullable=True)

    last_seen_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    last_discovered_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)

    raw_discovery = Column(JSONB, nullable=True)
    extended_metadata = Column(JSONB, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

class UnifiedCostRecord(Base):
    """
    Unified cost tracking for all modalities (LLM, embedding, TTS, STT, image, etc.).

    Purpose:
    - Track costs across all provider operations, not just LLM chat
    - Enable cost attribution by modality, agent, workflow
    - Support deferred reconciliation when pricing becomes available

    Modalities:
    - llm: Chat completions
    - embedding: Text embeddings for RAG/vector operations
    - tts: Text-to-speech synthesis
    - stt: Speech-to-text transcription
    - image_gen: Image generation (DALL-E, etc.)
    - image_analysis: Vision model image processing
    - video_gen: Video generation
    """
    __tablename__ = "unified_cost_records"
    __table_args__ = (
        Index("ix_ucr_ecosystem_created", "ecosystem_id", "created_at"),
        Index("ix_ucr_modality", "modality"),
        Index("ix_ucr_pricing_status", "pricing_status"),
        Index("ix_ucr_provider_model", "provider", "model_name"),
        {"extend_existing": True},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)

    # Provider identification
    provider = Column(String(100), nullable=False, index=True)
    model_name = Column(String(255), nullable=False, index=True)
    modality = Column(String(50), nullable=False, index=True)  # llm, embedding, tts, stt, image_gen, etc.

    # Ecosystem scoping
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Usage metrics (modality-specific, use what applies)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    total_tokens = Column(Integer, nullable=True)
    characters = Column(Integer, nullable=True)  # For TTS (billed per character)
    duration_seconds = Column(Numeric(10, 3), nullable=True)  # For audio (billed per minute/second)
    image_count = Column(Integer, nullable=True)  # For image generation
    request_count = Column(Integer, default=1, nullable=False)  # Number of API requests

    # Extended token tracking (2026-02) - captures hidden costs
    reasoning_tokens = Column(Integer, nullable=True)  # Chain-of-thought (o1, o3, DeepSeek R1)
    cache_read_tokens = Column(Integer, nullable=True)  # Tokens served from prompt cache (cost savings)
    cache_creation_tokens = Column(Integer, nullable=True)  # Tokens written to cache (higher initial cost)
    audio_tokens = Column(Integer, nullable=True)  # Audio processing tokens (multimodal)
    retry_tokens = Column(Integer, nullable=True)  # Tokens consumed by failed retry attempts
    context_tokens = Column(Integer, nullable=True)  # Total context size for this turn

    # Cost calculation
    cost_usd = Column(Numeric(12, 8), nullable=True)
    pricing_status = Column(String(20), nullable=False, default="unknown", index=True)  # known, unknown, estimated
    pricing_source = Column(String(100), nullable=True)  # provider_model, manual, estimated

    # Attribution (for drill-down analytics)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True)
    workflow_execution_id = Column(Integer, ForeignKey("workflow_executions.id", ondelete="SET NULL"), nullable=True, index=True)
    message_id = Column(Integer, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True, index=True)
    skill_execution_id = Column(Integer, ForeignKey("skill_executions.id", ondelete="SET NULL"), nullable=True, index=True)

    # Platform agent tracking (for subscription billing)
    # When a platform agent from admin ecosystem is invoked by another ecosystem
    initiating_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)
    is_platform_agent_call = Column(Boolean, default=False, nullable=False, index=True)

    # Request context
    request_metadata = Column(JSONB, nullable=True)  # Additional context (resolution, voice_id, etc.)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    reconciled_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When pricing was backfilled

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    initiating_ecosystem = relationship("Ecosystem", foreign_keys=[initiating_ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    workflow_execution = relationship("WorkflowExecution", foreign_keys=[workflow_execution_id])
    message = relationship("Message", foreign_keys=[message_id])
    skill_execution = relationship("SkillExecution", foreign_keys=[skill_execution_id])

    class Config:
        from_attributes = True

class ProviderCallAttempt(Base):
    """
    Durable provider-call attempt ledger.

    Unlike UnifiedCostRecord, this row is created before the network call so
    failed calls, duplicate attempts, and oversized context payloads remain
    visible even when no billable usage is returned.
    """
    __tablename__ = "provider_call_attempts"
    __table_args__ = (
        Index("ix_provider_call_attempts_created", "created_at"),
        Index("ix_provider_call_attempts_provider_model", "provider", "model_name"),
        Index("ix_provider_call_attempts_idempotency", "idempotency_key"),
        Index("ix_provider_call_attempts_status", "status"),
        Index("ix_provider_call_attempts_ecosystem_created", "ecosystem_id", "created_at"),
        {"extend_existing": True},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    provider = Column(String(100), nullable=False, index=True)
    model_name = Column(String(255), nullable=False, index=True)
    modality = Column(String(50), nullable=False, index=True)
    operation = Column(String(120), nullable=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True)
    workflow_execution_id = Column(Integer, ForeignKey("workflow_executions.id", ondelete="SET NULL"), nullable=True, index=True)
    message_id = Column(Integer, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True, index=True)
    skill_execution_id = Column(Integer, ForeignKey("skill_executions.id", ondelete="SET NULL"), nullable=True, index=True)
    idempotency_key = Column(String(512), nullable=True, index=True)
    request_id = Column(String(255), nullable=True, index=True)
    # No index=True: __table_args__ already declares
    # Index("ix_provider_call_attempts_status", "status") — the same name the
    # auto-index would get, which makes create_all emit it twice and fail.
    status = Column(String(20), nullable=False, default="started")  # started, succeeded, failed
    latency_ms = Column(Numeric(12, 3), nullable=True)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    total_tokens = Column(Integer, nullable=True)
    context_chars = Column(Integer, nullable=True)
    context_estimated_tokens = Column(Integer, nullable=True)
    message_chars = Column(Integer, nullable=True)
    metadata_chars = Column(Integer, nullable=True)
    workflow_state_chars = Column(Integer, nullable=True)
    tool_payload_chars = Column(Integer, nullable=True)
    rag_chunk_chars = Column(Integer, nullable=True)
    image_count = Column(Integer, nullable=True)
    duplicate_seen_count = Column(Integer, nullable=False, default=0)
    cost_record_id = Column(BigInteger, ForeignKey("unified_cost_records.id", ondelete="SET NULL"), nullable=True, index=True)
    error_type = Column(String(120), nullable=True)
    error_message = Column(Text, nullable=True)
    request_metadata = Column(JSONB, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    workflow_execution = relationship("WorkflowExecution", foreign_keys=[workflow_execution_id])
    message = relationship("Message", foreign_keys=[message_id])
    skill_execution = relationship("SkillExecution", foreign_keys=[skill_execution_id])
    cost_record = relationship("UnifiedCostRecord", foreign_keys=[cost_record_id])

class ProviderTelemetry(Base):
    """
    Telemetry data received from LLM providers via webhooks/broadcasts.

    Stores raw telemetry that may not correlate directly with existing messages.
    This is useful for:
    - Audit trail of all provider API calls
    - Reconciliation of costs when message correlation fails
    - Analytics on provider usage patterns

    Currently supports:
    - OpenRouter broadcast webhooks (OTLP format)

    Future providers can add their telemetry here following similar patterns.
    """
    __tablename__ = "provider_telemetry"
    __table_args__ = (
        Index("ix_provider_telemetry_provider_created", "provider", "received_at"),
        Index("ix_provider_telemetry_generation_id", "generation_id"),
        {"extend_existing": True},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)

    # Provider identification
    provider = Column(String(100), nullable=False, index=True)  # openrouter, anthropic, etc.
    generation_id = Column(String(255), nullable=True)  # Provider's unique generation ID

    # Model and usage
    model = Column(String(255), nullable=True, index=True)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    total_tokens = Column(Integer, nullable=True)
    cost_usd = Column(Numeric(12, 8), nullable=True)

    # Tracing correlation
    trace_id = Column(String(64), nullable=True)
    span_id = Column(String(32), nullable=True)

    # Message correlation (if found later)
    message_id = Column(Integer, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True, index=True)
    correlated_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Raw data for debugging/auditing
    raw_attributes = Column(JSONB, nullable=True)

    # Timestamps
    received_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Optional relationship
    message = relationship("Message", foreign_keys=[message_id])

class ProviderModelCapabilityHistory(Base):
    """
    Audit trail for model capability changes.
    Tracks who changed what, when, and why.
    """
    __tablename__ = "provider_model_capability_history"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    model_id = Column(Integer, ForeignKey("provider_models.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # What changed
    field_name = Column(String(100), nullable=False)
    old_value = Column(Text, nullable=True)
    new_value = Column(Text, nullable=True)
    
    # Why it changed
    change_reason = Column(Text, nullable=True)
    data_source = Column(String(50), nullable=True)
    verification_url = Column(String(500), nullable=True)
    
    # Who/what made the change
    changed_by = Column(String(255), nullable=True)
    change_method = Column(String(100), nullable=True)
    
    # When
    changed_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    
    # Additional change context
    change_metadata = Column(JSONB, nullable=True)
    
    # Relationship
    model = relationship("ProviderModel", foreign_keys=[model_id])

    class Config:
        from_attributes = True

# =============================================================================
# ANALYTICS & DASHBOARDS
# =============================================================================
# PlatformAnalytics: Platform-wide metrics and KPIs
# EcosystemAnalytics: Per-ecosystem usage metrics
# AgentAnalytics: Per-agent performance metrics
# DashboardSnapshot: Point-in-time dashboard data
# SystemIntegrityReport: Health check reports
# =============================================================================

class PlatformAnalytics(Base):
    """Stores platform-wide analytics data collected by scheduled jobs."""
    __tablename__ = "platform_analytics"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Time period this data represents
    date = Column(Date, nullable=False, index=True)
    time_period = Column(String, nullable=False)  # "daily", "weekly", "monthly"
    
    # Core metrics
    total_conversations = Column(Integer, default=0, nullable=False)
    active_conversations = Column(Integer, default=0, nullable=False)
    total_messages = Column(Integer, default=0, nullable=False)
    messages_with_tokens = Column(Integer, default=0, nullable=False)
    total_agents = Column(Integer, default=0, nullable=False)
    active_agents = Column(Integer, default=0, nullable=False)
    system_agents = Column(Integer, default=0, nullable=False)
    total_users = Column(Integer, default=0, nullable=False)
    total_ecosystems = Column(Integer, default=0, nullable=False)
    active_ecosystems = Column(Integer, default=0, nullable=False)
    
    # Cost metrics
    total_cost = Column(Numeric(14, 6), default=0, nullable=False)
    cost_by_provider = Column(JSONB, default={}, nullable=True)
    cost_by_ecosystem = Column(JSONB, default={}, nullable=True)
    
    # Performance metrics
    avg_response_time = Column(Float, nullable=True)
    error_rate = Column(Float, default=0.0, nullable=False)
    
    # Growth metrics
    new_conversations = Column(Integer, default=0, nullable=False)
    new_messages = Column(Integer, default=0, nullable=False)
    new_agents = Column(Integer, default=0, nullable=False)
    new_users = Column(Integer, default=0, nullable=False)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    class Config:
        from_attributes = True

class EcosystemAnalytics(Base):
    """Stores ecosystem-specific analytics data collected by scheduled jobs."""
    __tablename__ = "ecosystem_analytics"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Time period this data represents
    date = Column(Date, nullable=False, index=True)
    time_period = Column(String, nullable=False)  # "daily", "weekly", "monthly"
    
    # Core metrics
    total_conversations = Column(Integer, default=0, nullable=False)
    active_conversations = Column(Integer, default=0, nullable=False)
    total_messages = Column(Integer, default=0, nullable=False)
    messages_with_tokens = Column(Integer, default=0, nullable=False)
    total_agents = Column(Integer, default=0, nullable=False)
    active_agents = Column(Integer, default=0, nullable=False)
    system_agents = Column(Integer, default=0, nullable=False)
    total_users = Column(Integer, default=0, nullable=False)
    
    # Cost metrics
    total_cost = Column(Numeric(14, 6), default=0, nullable=False)
    cost_by_provider = Column(JSONB, default={}, nullable=True)
    
    # Performance metrics
    avg_response_time = Column(Float, nullable=True)
    error_rate = Column(Float, default=0.0, nullable=False)
    
    # Growth metrics
    new_conversations = Column(Integer, default=0, nullable=False)
    new_messages = Column(Integer, default=0, nullable=False)
    new_agents = Column(Integer, default=0, nullable=False)
    new_users = Column(Integer, default=0, nullable=False)
    
    # Popular agents (top 10)
    popular_agents = Column(JSONB, default=[], nullable=True)
    
    # Expensive conversations (top 10)
    expensive_conversations = Column(JSONB, default=[], nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        from_attributes = True

class AgentAnalytics(Base):
    """Stores agent-specific analytics data collected by scheduled jobs."""
    __tablename__ = "agent_analytics"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    
    # Time period this data represents
    date = Column(Date, nullable=False, index=True)
    time_period = Column(String, nullable=False)  # "daily", "weekly", "monthly"
    
    # Core metrics
    conversation_count = Column(Integer, default=0, nullable=False)
    message_count = Column(Integer, default=0, nullable=False)
    total_tokens = Column(Integer, default=0, nullable=False)
    total_cost = Column(Numeric(14, 6), default=0, nullable=False)
    
    # Performance metrics
    avg_response_time = Column(Float, nullable=True)
    error_rate = Column(Float, default=0.0, nullable=False)
    success_rate = Column(Float, default=100.0, nullable=False)
    
    # Usage metrics
    tools_used = Column(JSONB, default=[], nullable=True)
    models_used = Column(JSONB, default=[], nullable=True)
    
    # Growth metrics
    new_conversations = Column(Integer, default=0, nullable=False)
    new_messages = Column(Integer, default=0, nullable=False)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        from_attributes = True

class FederatedPeer(Base):
    """
    Known peer instances in the federation network.

    Stores information about other LaborForge instances that this instance
    is aware of. Peers can be:
    - Manually added by administrators
    - Discovered through gossip from other peers
    - Registered via seed server announcements

    Trust levels control what operations are allowed:
    - unknown: Only view in directory
    - verified: Instance Card validated, can search agents
    - trusted: Full cross-instance agent invocation allowed
    - blocked: No interaction permitted
    """
    __tablename__ = 'federated_peers'
    __table_args__ = (
        Index('ix_federated_peers_instance_id', 'instance_id', unique=True),
        Index('ix_federated_peers_trust_level', 'trust_level'),
        Index('ix_federated_peers_last_seen', 'last_seen'),
        Index('ix_federated_peers_is_seed_server', 'is_seed_server'),
        Index('ix_federated_peers_reputation', 'reputation_score'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)
    instance_id = Column(String(64), unique=True, nullable=False)
    display_name = Column(String(255), nullable=True)
    base_url = Column(String(512), nullable=False)

    # Cryptographic identity
    public_key = Column(String(128), nullable=False)
    key_version = Column(Integer, default=1)
    signature_algorithm = Column(String(32), default="ed25519")

    # Protocol versioning - for backwards compatibility
    protocol_version = Column(String(20), default="1.0")  # Federation protocol version peer supports

    # Trust and verification
    trust_level = Column(String(20), default="unknown")  # unknown, verified, trusted, blocked
    last_verified = Column(DateTime(timezone=True), nullable=True)
    verification_failures = Column(Integer, default=0)

    # Trust audit trail
    trust_notes = Column(Text, nullable=True)  # Admin notes explaining trust decisions
    trust_changed_at = Column(DateTime(timezone=True), nullable=True)
    trust_changed_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Reputation (computed from behavior, 0.0 to 1.0)
    reputation_score = Column(Float, default=0.5)
    reputation_updated_at = Column(DateTime(timezone=True), nullable=True)

    # Health tracking
    last_seen = Column(DateTime(timezone=True), nullable=True)
    last_health_check = Column(DateTime(timezone=True), nullable=True)
    consecutive_failures = Column(Integer, default=0)
    is_reachable = Column(Boolean, default=True)

    # Request tracking (for rate limiting, billing, abuse prevention)
    requests_sent_total = Column(BigInteger, default=0)  # Lifetime requests we sent to them
    requests_received_total = Column(BigInteger, default=0)  # Lifetime requests from them
    requests_sent_today = Column(Integer, default=0)
    requests_received_today = Column(Integer, default=0)
    request_counter_reset_at = Column(DateTime(timezone=True), nullable=True)

    # Invocation tracking (cross-instance agent calls)
    invocations_sent = Column(Integer, default=0)  # Calls we made to their agents
    invocations_received = Column(Integer, default=0)  # Calls they made to our agents
    invocations_failed = Column(Integer, default=0)  # Failed invocations (either direction)
    last_invocation_at = Column(DateTime(timezone=True), nullable=True)
    avg_response_time_ms = Column(Integer, nullable=True)  # Rolling average for routing decisions

    # Cached capabilities from Instance Card
    a2a_enabled = Column(Boolean, default=True)  # Agent-to-Agent protocol enabled
    public_agent_count = Column(Integer, default=0)
    federation_enabled = Column(Boolean, default=True)
    capabilities = Column(JSONB, nullable=True, default={})

    # Seed server role (for Phase 4 federated discovery)
    is_seed_server = Column(Boolean, default=False)
    seed_server_priority = Column(Integer, default=0)  # Higher = prefer for initial discovery
    last_directory_sync_at = Column(DateTime(timezone=True), nullable=True)

    # Directional permissions (fine-grained control)
    allow_inbound_invocations = Column(Boolean, default=True)  # Can they invoke our agents?
    allow_outbound_invocations = Column(Boolean, default=True)  # Can we invoke their agents?
    allow_inbound_search = Column(Boolean, default=True)  # Can they search our agents?
    allow_outbound_search = Column(Boolean, default=True)  # Can we search their agents?
    share_in_directory = Column(Boolean, default=True)  # Include in our directory shares?

    # Discovery metadata
    added_by = Column(String(50), nullable=True)  # manual, discovery, gossip, seed_server
    referrer_instance_id = Column(String(64), nullable=True)
    discovery_metadata = Column(JSONB, nullable=True, default={})

    # =========================================================================
    # Linked Environment Fields (Organization-based multi-environment support)
    # =========================================================================
    # When this peer belongs to the same organization as us (dev/staging/prod chain)
    is_linked_environment = Column(Boolean, default=False)
    linked_org_id = Column(String(64), nullable=True)  # Organization ID this peer belongs to
    linked_env_role = Column(String(50), nullable=True)  # development, staging, production
    linked_env_name = Column(String(255), nullable=True)  # Human-readable environment name
    linked_env_verified_at = Column(DateTime(timezone=True), nullable=True)  # When org signature was verified
    linked_org_signature = Column(Text, nullable=True)  # Org signature proving membership (base64)

    # Linked environment permissions (beyond normal federation permissions)
    linked_allow_agent_migration = Column(Boolean, default=False)  # Can migrate agents to/from this env
    linked_allow_data_sync = Column(Boolean, default=False)  # Can sync data between envs
    linked_allow_config_push = Column(Boolean, default=False)  # Can push config changes
    linked_allow_schema_compare = Column(Boolean, default=True)  # Can compare schemas

    # Timestamps
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    # Relationships
    trust_changed_by = relationship("User", foreign_keys=[trust_changed_by_id])

    def __repr__(self):
        return f"<FederatedPeer {self.instance_id[:8]}... ({self.trust_level}) @ {self.base_url}>"

    def to_dict(self, include_stats: bool = False, include_permissions: bool = False):
        """
        Serialize peer to dictionary.

        Args:
            include_stats: Include request/invocation statistics
            include_permissions: Include directional permission flags
        """
        data = {
            "id": self.id,
            "instance_id": self.instance_id,
            "display_name": self.display_name,
            "base_url": self.base_url,
            "public_key": self.public_key,
            "key_version": self.key_version,
            "protocol_version": self.protocol_version,
            "trust_level": self.trust_level,
            "reputation_score": self.reputation_score,
            "last_verified": self.last_verified.isoformat() if self.last_verified else None,
            "last_seen": self.last_seen.isoformat() if self.last_seen else None,
            "is_reachable": self.is_reachable,
            "consecutive_failures": self.consecutive_failures,
            "a2a_enabled": self.a2a_enabled,
            "public_agent_count": self.public_agent_count,
            "federation_enabled": self.federation_enabled,
            "is_seed_server": self.is_seed_server,
            "capabilities": self.capabilities,
            "added_by": self.added_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

        if include_stats:
            data["stats"] = {
                "requests_sent_total": self.requests_sent_total,
                "requests_received_total": self.requests_received_total,
                "requests_sent_today": self.requests_sent_today,
                "requests_received_today": self.requests_received_today,
                "invocations_sent": self.invocations_sent,
                "invocations_received": self.invocations_received,
                "invocations_failed": self.invocations_failed,
                "last_invocation_at": self.last_invocation_at.isoformat() if self.last_invocation_at else None,
                "avg_response_time_ms": self.avg_response_time_ms,
            }

        if include_permissions:
            data["permissions"] = {
                "allow_inbound_invocations": self.allow_inbound_invocations,
                "allow_outbound_invocations": self.allow_outbound_invocations,
                "allow_inbound_search": self.allow_inbound_search,
                "allow_outbound_search": self.allow_outbound_search,
                "share_in_directory": self.share_in_directory,
            }
            data["trust_audit"] = {
                "trust_notes": self.trust_notes,
                "trust_changed_at": self.trust_changed_at.isoformat() if self.trust_changed_at else None,
                "trust_changed_by_id": self.trust_changed_by_id,
            }

        # Include linked environment info if present
        if self.is_linked_environment:
            data["linked_environment"] = {
                "is_linked": True,
                "org_id": self.linked_org_id,
                "role": self.linked_env_role,
                "name": self.linked_env_name,
                "verified_at": self.linked_env_verified_at.isoformat() if self.linked_env_verified_at else None,
                "permissions": {
                    "allow_agent_migration": self.linked_allow_agent_migration,
                    "allow_data_sync": self.linked_allow_data_sync,
                    "allow_config_push": self.linked_allow_config_push,
                    "allow_schema_compare": self.linked_allow_schema_compare,
                },
            }

        return data

    def to_directory_entry(self):
        """
        Serialize peer for directory sharing (gossip protocol).

        Only includes fields safe/useful for sharing with other instances.
        """
        return {
            "instance_id": self.instance_id,
            "display_name": self.display_name,
            "base_url": self.base_url,
            "public_key": self.public_key,
            "key_version": self.key_version,
            "protocol_version": self.protocol_version,
            "is_seed_server": self.is_seed_server,
            "a2a_enabled": self.a2a_enabled,
            "public_agent_count": self.public_agent_count,
            "last_seen": self.last_seen.isoformat() if self.last_seen else None,
        }

    def record_request_sent(self):
        """Record an outbound request to this peer."""
        self.requests_sent_total = (self.requests_sent_total or 0) + 1
        self.requests_sent_today = (self.requests_sent_today or 0) + 1

    def record_request_received(self):
        """Record an inbound request from this peer."""
        self.requests_received_total = (self.requests_received_total or 0) + 1
        self.requests_received_today = (self.requests_received_today or 0) + 1

    def record_invocation(self, direction: str, success: bool, response_time_ms: int = None):
        """
        Record a cross-instance agent invocation.

        Args:
            direction: 'sent' (we called them) or 'received' (they called us)
            success: Whether the invocation succeeded
            response_time_ms: Response time in milliseconds (for sent invocations)
        """
        from datetime import datetime, timezone

        if direction == "sent":
            self.invocations_sent = (self.invocations_sent or 0) + 1
        else:
            self.invocations_received = (self.invocations_received or 0) + 1

        if not success:
            self.invocations_failed = (self.invocations_failed or 0) + 1

        self.last_invocation_at = datetime.now(timezone.utc)

        # Update rolling average response time
        if response_time_ms is not None and success:
            if self.avg_response_time_ms is None:
                self.avg_response_time_ms = response_time_ms
            else:
                # Exponential moving average (weight recent more heavily)
                self.avg_response_time_ms = int(
                    0.7 * response_time_ms + 0.3 * self.avg_response_time_ms
                )

    def reset_daily_counters(self):
        """Reset daily request counters (call from scheduled task)."""
        from datetime import datetime, timezone

        self.requests_sent_today = 0
        self.requests_received_today = 0
        self.request_counter_reset_at = datetime.now(timezone.utc)

    def update_reputation(self, delta: float):
        """
        Adjust reputation score based on behavior.

        Args:
            delta: Amount to adjust (-1.0 to 1.0 scale)
        """
        from datetime import datetime, timezone

        current = self.reputation_score or 0.5
        # Clamp to 0.0 - 1.0 range
        self.reputation_score = max(0.0, min(1.0, current + delta))
        self.reputation_updated_at = datetime.now(timezone.utc)

    def can_invoke(self, direction: str) -> bool:
        """
        Check if invocations are allowed in the given direction.

        Args:
            direction: 'inbound' (they invoke us) or 'outbound' (we invoke them)

        Returns:
            True if invocation is allowed
        """
        if self.trust_level == "blocked":
            return False

        if self.trust_level not in ("trusted",):
            # Only trusted peers can invoke
            return False

        if direction == "inbound":
            return self.allow_inbound_invocations
        else:
            return self.allow_outbound_invocations and self.is_reachable

class FederationConfig(Base):
    """
    Federation system configuration.

    Stores master settings that control all federation and A2A behavior.
    This is the "kill switch" and master control panel for federation.

    Only one active config should exist at a time (enforced by unique constraint).
    """
    __tablename__ = 'federation_config'
    __table_args__ = (
        Index('ix_federation_config_active', 'is_active'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)
    is_active = Column(Boolean, default=True, unique=True)  # Only one active config

    # Master kill switch
    federation_enabled = Column(Boolean, default=True, nullable=False)
    kill_switch_reason = Column(Text, nullable=True)  # Why federation was disabled
    kill_switch_at = Column(DateTime(timezone=True), nullable=True)
    kill_switch_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Maintenance mode
    maintenance_mode = Column(Boolean, default=False, nullable=False)
    maintenance_message = Column(Text, nullable=True)
    maintenance_end_at = Column(DateTime(timezone=True), nullable=True)

    # Inbound settings (stored as JSONB for flexibility)
    inbound_settings = Column(JSONB, default={}, nullable=False)
    # {
    #   "enabled": true,
    #   "a2a": {
    #     "enabled": true,
    #     "rate_limit_per_minute": 60,
    #     "per_agent_hour_limit": 100,   # Per (instance, agent) hourly limit
    #     "per_agent_day_limit": 1000,   # Per (instance, agent) daily limit
    #   },
    #   "content_access": {"enabled": true, ...},
    #   "conversations": {"enabled": true, ...}
    # }

    # Outbound settings
    outbound_settings = Column(JSONB, default={}, nullable=False)
    # {
    #   "enabled": true,
    #   "invocation": {"enabled": true, "timeout_seconds": 60, ...},
    #   "search": {"enabled": true, ...},
    #   "gossip": {"enabled": true, ...}
    # }

    # Trust settings
    trust_settings = Column(JSONB, default={}, nullable=False)
    # {
    #   "default_trust_level": "unknown",
    #   "auto_verify": {"enabled": true, ...},
    #   "demotion": {"enabled": true, "consecutive_failures_threshold": 5, ...},
    #   "auto_block": {"enabled": true, ...},
    #   "reputation": {"enabled": true, ...}
    # }

    # Abuse settings
    abuse_settings = Column(JSONB, default={}, nullable=False)

    # Circuit breaker settings
    circuit_breaker_settings = Column(JSONB, default={}, nullable=False)

    # Monitoring settings
    monitoring_settings = Column(JSONB, default={}, nullable=False)

    # Seed server settings
    seed_server_settings = Column(JSONB, default={}, nullable=False)

    # Timestamps
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    # Relationships
    kill_switch_by = relationship("User", foreign_keys=[kill_switch_by_id])

    def __repr__(self):
        status = "ENABLED" if self.federation_enabled else "DISABLED"
        if self.maintenance_mode:
            status = "MAINTENANCE"
        return f"<FederationConfig {status}>"

    def is_federation_active(self) -> bool:
        """Check if federation is currently active (enabled and not in maintenance)."""
        return self.federation_enabled and not self.maintenance_mode

    def get_setting(self, path: str, default=None):
        """
        Get a nested setting value using dot notation.

        Args:
            path: Dot-separated path like "inbound.a2a.enabled"
            default: Default value if path not found

        Returns:
            Setting value or default
        """
        parts = path.split(".")
        if len(parts) < 2:
            return default

        section = parts[0]
        settings_map = {
            "inbound": self.inbound_settings,
            "outbound": self.outbound_settings,
            "trust": self.trust_settings,
            "abuse": self.abuse_settings,
            "circuit_breaker": self.circuit_breaker_settings,
            "monitoring": self.monitoring_settings,
            "seed_server": self.seed_server_settings,
        }

        settings = settings_map.get(section, {})
        for part in parts[1:]:
            if isinstance(settings, dict):
                settings = settings.get(part)
            else:
                return default
            if settings is None:
                return default

        return settings if settings is not None else default

class FederationInstanceConfig(Base):
    """
    Per-instance federation configuration.

    Tracks trust levels and blocking for specific remote instances.
    Used for cross-environment integrations and federation management.

    Trust levels:
    - 0: Blocked (no communication)
    - 1: Low trust (rate limited, manual review)
    - 2: Normal trust (standard processing) - default
    - 3: High trust (priority processing)
    - 4: Fully trusted (skip rate limits)
    """
    __tablename__ = 'federation_instance_configs'
    __table_args__ = (
        Index('ix_fed_instance_domain', 'instance_domain', unique=True),
        Index('ix_fed_instance_blocked', 'is_blocked'),
        Index('ix_fed_instance_trust', 'trust_level'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)

    # Instance identification
    instance_domain = Column(String(255), nullable=False, unique=True)

    # Trust and blocking
    is_blocked = Column(Boolean, default=False, nullable=False)
    block_reason = Column(Text, nullable=True)
    trust_level = Column(Integer, default=2, nullable=False)  # 0-4, default normal

    # Metadata
    notes = Column(Text, nullable=True)

    # Timestamps
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        status = "BLOCKED" if self.is_blocked else f"trust={self.trust_level}"
        return f"<FederationInstanceConfig {self.instance_domain} ({status})>"

class FederationAbuseReport(Base):
    """
    Abuse reports for federated peers.

    Tracks reports of misbehavior from remote instances, enabling
    automatic and manual blocking of bad actors.
    """
    __tablename__ = 'federation_abuse_reports'
    __table_args__ = (
        Index('ix_fed_abuse_peer', 'peer_id'),
        Index('ix_fed_abuse_instance', 'instance_id'),
        Index('ix_fed_abuse_status', 'status'),
        Index('ix_fed_abuse_created', 'created_at'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)

    # Who is being reported
    peer_id = Column(Integer, ForeignKey("federated_peers.id", ondelete="SET NULL"), nullable=True)
    instance_id = Column(String(64), nullable=False)  # Stored separately in case peer deleted

    # Report details
    category = Column(String(50), nullable=False)  # spam, harassment, malicious_content, etc.
    severity = Column(String(20), default="medium")  # low, medium, high, critical
    description = Column(Text, nullable=True)

    # Evidence
    evidence = Column(JSONB, default={}, nullable=True)
    # {
    #   "request_ids": [...],
    #   "trace_ids": [...],
    #   "sample_content": "...",
    #   "timestamps": [...]
    # }

    # Related records
    trace_id = Column(String(64), nullable=True)  # If related to specific invocation
    content_access_id = Column(Integer, ForeignKey("federated_content_access.id", ondelete="SET NULL"), nullable=True)

    # Reporter info
    reported_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reported_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    reported_by_system = Column(Boolean, default=False)  # Auto-generated report

    # Status and resolution
    status = Column(String(20), default="open")  # open, investigating, resolved, dismissed
    resolution = Column(String(50), nullable=True)  # blocked, warned, dismissed, no_action
    resolution_notes = Column(Text, nullable=True)
    resolved_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)

    # Action taken
    action_taken = Column(String(50), nullable=True)  # none, trust_demoted, blocked, rate_limited
    action_details = Column(JSONB, default={}, nullable=True)

    # Timestamps
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    # Relationships
    peer = relationship("FederatedPeer", backref="abuse_reports")
    reported_by_user = relationship("User", foreign_keys=[reported_by_user_id])
    resolved_by = relationship("User", foreign_keys=[resolved_by_id])

    def __repr__(self):
        return f"<FederationAbuseReport {self.category} against {self.instance_id[:8]}... ({self.status})>"

# =============================================================================
# Organization Identity & Multi-Environment Federation
# =============================================================================

class OrganizationIdentity(Base):
    """
    Organization identity for multi-environment federation.

    Represents a group of LaborForge instances that belong to the same
    organization (e.g., dev/staging/prod of laborforge.io). The organization
    has a root keypair that signs environment memberships.

    Stored in the "root" instance (typically production) that initializes
    the organization. Other environments store only the public key and
    their signed membership certificate.
    """
    __tablename__ = 'organization_identity'
    __table_args__ = (
        Index('ix_org_identity_org_id', 'org_id', unique=True),
        Index('ix_org_identity_domain', 'domain'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)

    # Organization identifier (e.g., "laborforge")
    org_id = Column(String(64), unique=True, nullable=False)
    display_name = Column(String(255), nullable=True)  # Human-readable name

    # Domain verification (e.g., "laborforge.io")
    domain = Column(String(255), nullable=True)
    domain_verified = Column(Boolean, default=False)
    domain_verified_at = Column(DateTime(timezone=True), nullable=True)
    domain_verification_method = Column(String(50), nullable=True)  # dns_txt, well_known, manual

    # Cryptographic identity (Ed25519)
    public_key_b64 = Column(String(128), nullable=False)  # Always present
    private_key_b64 = Column(Text, nullable=True)  # Only on root instance (encrypted)
    key_version = Column(Integer, default=1)
    signature_algorithm = Column(String(32), default="ed25519")

    # Is this the root instance that can sign enrollments?
    is_root_instance = Column(Boolean, default=False)
    root_instance_id = Column(String(64), nullable=True)  # Instance ID of the root

    # Our membership in this org (for non-root instances)
    our_instance_id = Column(String(64), nullable=True)  # Our instance ID
    our_env_role = Column(String(50), nullable=True)  # development, staging, production
    our_env_name = Column(String(255), nullable=True)  # "John's Dev Machine"
    our_membership_signature = Column(Text, nullable=True)  # Org signature proving our membership
    enrolled_at = Column(DateTime(timezone=True), nullable=True)
    enrolled_by_instance_id = Column(String(64), nullable=True)

    # Metadata
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    enrollments = relationship("EnvironmentEnrollment", back_populates="organization", cascade="all, delete-orphan")
    tokens = relationship("EnrollmentToken", back_populates="organization", cascade="all, delete-orphan")

    def __repr__(self):
        role = "root" if self.is_root_instance else self.our_env_role or "member"
        return f"<OrganizationIdentity {self.org_id} ({role})>"

    def to_dict(self, include_private: bool = False):
        """Serialize organization to dictionary."""
        data = {
            "id": self.id,
            "org_id": self.org_id,
            "display_name": self.display_name,
            "domain": self.domain,
            "domain_verified": self.domain_verified,
            "public_key": self.public_key_b64,
            "key_version": self.key_version,
            "is_root_instance": self.is_root_instance,
            "root_instance_id": self.root_instance_id,
            "our_env_role": self.our_env_role,
            "our_env_name": self.our_env_name,
            "enrolled_at": self.enrolled_at.isoformat() if self.enrolled_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

        if include_private and self.is_root_instance:
            data["has_private_key"] = bool(self.private_key_b64)

        return data

    def to_public_card(self):
        """
        Generate public organization card for sharing.

        This is included in Instance Cards to prove org membership.
        """
        return {
            "org_id": self.org_id,
            "display_name": self.display_name,
            "domain": self.domain,
            "public_key": self.public_key_b64,
            "key_version": self.key_version,
        }

class EnvironmentEnrollment(Base):
    """
    Tracks enrolled environments in an organization.

    Only stored on the root instance. Records which instances have been
    enrolled and their roles.
    """
    __tablename__ = 'environment_enrollments'
    __table_args__ = (
        Index('ix_env_enrollment_org', 'organization_id'),
        Index('ix_env_enrollment_instance', 'instance_id', unique=True),
        Index('ix_env_enrollment_role', 'environment_role'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)

    # Organization this enrollment belongs to
    organization_id = Column(Integer, ForeignKey("organization_identity.id", ondelete="CASCADE"), nullable=False)

    # Enrolled instance
    instance_id = Column(String(64), unique=True, nullable=False)
    instance_public_key = Column(String(128), nullable=False)
    environment_role = Column(String(50), nullable=False)  # development, staging, production
    environment_name = Column(String(255), nullable=True)  # Human-readable name
    base_url = Column(String(512), nullable=True)  # URL of the enrolled instance

    # Enrollment details
    enrolled_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    enrolled_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    enrollment_method = Column(String(50), nullable=False)  # token, approval, self (for root)
    token_id = Column(Integer, ForeignKey("enrollment_tokens.id", ondelete="SET NULL"), nullable=True)

    # The org signature proving this instance's membership
    membership_signature = Column(Text, nullable=False)  # Base64 encoded

    # Status
    is_active = Column(Boolean, default=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    revocation_reason = Column(Text, nullable=True)

    # Last seen / health
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    last_health_status = Column(String(20), nullable=True)  # healthy, degraded, unreachable

    # Timestamps
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    # Relationships
    organization = relationship("OrganizationIdentity", back_populates="enrollments")
    enrolled_by = relationship("User", foreign_keys=[enrolled_by_user_id])
    revoked_by = relationship("User", foreign_keys=[revoked_by_user_id])
    token = relationship("EnrollmentToken", foreign_keys=[token_id])

    def __repr__(self):
        status = "active" if self.is_active else "revoked"
        return f"<EnvironmentEnrollment {self.instance_id[:8]}... ({self.environment_role}, {status})>"

    def to_dict(self):
        """Serialize enrollment to dictionary."""
        return {
            "id": self.id,
            "instance_id": self.instance_id,
            "environment_role": self.environment_role,
            "environment_name": self.environment_name,
            "base_url": self.base_url,
            "enrolled_at": self.enrolled_at.isoformat() if self.enrolled_at else None,
            "enrollment_method": self.enrollment_method,
            "is_active": self.is_active,
            "revoked_at": self.revoked_at.isoformat() if self.revoked_at else None,
            "last_seen_at": self.last_seen_at.isoformat() if self.last_seen_at else None,
            "last_health_status": self.last_health_status,
        }

class EnrollmentToken(Base):
    """
    One-time tokens for enrolling new environments into an organization.

    Generated by the root instance and used by new environments to prove
    they have permission to join the organization.
    """
    __tablename__ = 'enrollment_tokens'
    __table_args__ = (
        Index('ix_enrollment_token_org', 'organization_id'),
        Index('ix_enrollment_token_hash', 'token_hash', unique=True),
        Index('ix_enrollment_token_expires', 'expires_at'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)

    # Organization this token belongs to
    organization_id = Column(Integer, ForeignKey("organization_identity.id", ondelete="CASCADE"), nullable=False)

    # Token identification (we store hash, not the actual token)
    token_hash = Column(String(128), unique=True, nullable=False)
    token_prefix = Column(String(16), nullable=True)  # First few chars for identification (e.g., "lf_enroll_abc")

    # Token configuration
    environment_role = Column(String(50), nullable=False)  # Role the token grants
    environment_name = Column(String(255), nullable=True)  # Optional pre-set name
    max_uses = Column(Integer, default=1)  # How many times token can be used
    uses_count = Column(Integer, default=0)  # How many times used

    # Expiration
    expires_at = Column(DateTime(timezone=True), nullable=False)

    # Status
    is_revoked = Column(Boolean, default=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Audit
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    # Notes
    notes = Column(Text, nullable=True)  # Admin notes about this token

    # Relationships
    organization = relationship("OrganizationIdentity", back_populates="tokens")
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    revoked_by = relationship("User", foreign_keys=[revoked_by_user_id])

    def __repr__(self):
        status = "revoked" if self.is_revoked else ("expired" if self.is_expired else "active")
        return f"<EnrollmentToken {self.token_prefix}... ({self.environment_role}, {status})>"

    @property
    def is_expired(self):
        """Check if token has expired."""
        return datetime.now(timezone.utc) > self.expires_at

    @property
    def is_valid(self):
        """Check if token can be used."""
        if self.is_revoked:
            return False
        if self.is_expired:
            return False
        if self.max_uses and self.uses_count >= self.max_uses:
            return False
        return True

    def to_dict(self, include_sensitive: bool = False):
        """Serialize token to dictionary."""
        data = {
            "id": self.id,
            "token_prefix": self.token_prefix,
            "environment_role": self.environment_role,
            "environment_name": self.environment_name,
            "max_uses": self.max_uses,
            "uses_count": self.uses_count,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "is_revoked": self.is_revoked,
            "is_expired": self.is_expired,
            "is_valid": self.is_valid,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "notes": self.notes,
        }

        return data

class PeerAgentCache(Base):
    """
    Cached agent information from federated peers.

    Stores A2A agent listings from remote instances for fast local search.
    Cache is refreshed periodically via scheduled task.
    """
    __tablename__ = 'peer_agent_cache'
    __table_args__ = (
        Index('ix_peer_agent_cache_peer', 'peer_id'),
        Index('ix_peer_agent_cache_slug', 'agent_slug'),
        Index('ix_peer_agent_cache_search', 'agent_name', 'agent_slug', 'ecosystem_slug'),
        Index('ix_peer_agent_cache_updated', 'updated_at'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)
    peer_id = Column(Integer, ForeignKey("federated_peers.id", ondelete="CASCADE"), nullable=False)

    # Agent identity from remote A2A
    agent_slug = Column(String(255), nullable=False)
    agent_name = Column(String(255), nullable=False)
    ecosystem_slug = Column(String(255), nullable=True)

    # Agent details
    description = Column(Text, nullable=True)
    tagline = Column(String(500), nullable=True)
    provider = Column(String(100), nullable=True)  # LLM provider
    model = Column(String(100), nullable=True)  # LLM model

    # Capabilities (from A2A)
    capabilities = Column(JSONB, nullable=True)  # tools, languages, etc.
    tags = Column(JSONB, nullable=True)  # Array of tags

    # Endpoints
    invoke_url = Column(String(2048), nullable=True)
    info_url = Column(String(2048), nullable=True)

    # Visibility
    is_public = Column(Boolean, default=True)
    visibility = Column(String(50), default="public")

    # Cache metadata
    cached_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=True, onupdate=lambda: datetime.now(timezone.utc))
    expires_at = Column(DateTime(timezone=True), nullable=True)  # When to refresh

    # Original A2A response (for debugging)
    raw_a2a_data = Column(JSONB, nullable=True)

    # Relationships
    peer = relationship("FederatedPeer", backref="cached_agents")

    def __repr__(self):
        return f"<PeerAgentCache {self.agent_slug}@{self.peer_id}>"

    def to_search_result(self) -> dict:
        """Convert to federated search result format."""
        return {
            "agent_slug": self.agent_slug,
            "agent_name": self.agent_name,
            "ecosystem_slug": self.ecosystem_slug,
            "description": self.description,
            "tagline": self.tagline,
            "provider": self.provider,
            "model": self.model,
            "capabilities": self.capabilities or {},
            "tags": self.tags or [],
            "invoke_url": self.invoke_url,
            "is_public": self.is_public,
            "source": {
                "type": "federated",
                "peer_id": self.peer_id,
                "instance_id": self.peer.instance_id if self.peer else None,
                "instance_name": self.peer.display_name if self.peer else None,
            },
            "cached_at": self.cached_at.isoformat() if self.cached_at else None,
        }

    def to_a2a_skill(self) -> dict:
        """Convert back to A2A agent format."""
        return {
            "id": self.agent_slug,
            "name": self.agent_name,
            "description": self.description,
            "capabilities": self.capabilities or {},
            "endpoints": {
                "invoke": self.invoke_url,
                "info": self.info_url,
            },
            "provider": self.provider,
            "model": self.model,
            "ecosystem": self.ecosystem_slug,
            "is_public": self.is_public,
            "tags": self.tags or [],
            "metadata": {
                "source_instance_id": self.peer.instance_id if self.peer else None,
                "source_url": self.peer.base_url if self.peer else None,
                "cached_at": self.cached_at.isoformat() if self.cached_at else None,
            },
        }

class FederatedContentAccess(Base):
    """
    Audit log for federated content access.

    Tracks when remote agents/instances access local content,
    providing accountability, rate limiting enforcement, and
    usage analytics for federated content sharing.
    """
    __tablename__ = 'federated_content_access'
    __table_args__ = (
        Index('ix_fed_content_access_content', 'content_id'),
        Index('ix_fed_content_access_instance', 'instance_id'),
        Index('ix_fed_content_access_time', 'accessed_at'),
        Index('ix_fed_content_access_content_instance_date', 'content_id', 'instance_id', 'access_date'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)

    # What was accessed
    content_id = Column(Integer, ForeignKey("content.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)  # If accessed via conversation
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)

    # Who accessed it
    instance_id = Column(String(64), nullable=False)  # Remote instance ID
    instance_name = Column(String(255), nullable=True)  # Display name at time of access
    peer_id = Column(Integer, ForeignKey("federated_peers.id", ondelete="SET NULL"), nullable=True)  # FK to peer if known
    agent_id = Column(String(255), nullable=True)  # Remote agent slug/ID
    agent_name = Column(String(255), nullable=True)  # Remote agent name
    trust_level = Column(String(50), nullable=True)  # Trust level at time of access

    # Access details
    operation = Column(String(50), nullable=False)  # search, read, summarize, rag_query, download
    request_path = Column(String(512), nullable=True)  # API path accessed
    query_text = Column(Text, nullable=True)  # Search/RAG query text (for analytics)
    trace_id = Column(String(64), nullable=True)  # Federation trace ID if part of invocation chain

    # Response details
    success = Column(Boolean, default=True, nullable=False)
    error_code = Column(String(50), nullable=True)  # If failed: rate_limited, access_denied, not_found, etc.
    error_message = Column(Text, nullable=True)
    response_bytes = Column(Integer, nullable=True)  # Size of response
    response_time_ms = Column(Integer, nullable=True)

    # Rate limiting
    access_date = Column(Date, nullable=False)  # For daily rate limit tracking
    daily_access_count = Column(Integer, default=1, nullable=False)  # Updated via trigger/app logic

    # Timestamps
    accessed_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    # Request context (for debugging/security)
    request_ip = Column(String(45), nullable=True)  # IPv4 or IPv6
    request_metadata = Column(JSONB, nullable=True)  # Additional context

    # Relationships
    content = relationship("Content", backref="federated_access_logs")
    peer = relationship("FederatedPeer")

    def __repr__(self):
        return f"<FederatedContentAccess {self.operation} content={self.content_id} by={self.instance_id}>"

class FederatedInvocationTrace(Base):
    """
    Track cross-instance agent invocation chains.

    Records each hop in a federated invocation, enabling:
    - Request tracing across instances
    - Loop detection (same trace_id seen twice)
    - Hop counting (prevent infinite chains)
    - Cost attribution across instances
    - Debugging federated workflows
    """
    __tablename__ = 'federated_invocation_traces'
    __table_args__ = (
        Index('ix_federated_invocation_trace_id', 'trace_id'),
        Index('ix_federated_invocation_origin', 'origin_instance_id'),
        Index('ix_federated_invocation_status', 'status'),
        Index('ix_federated_invocation_received', 'received_at'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)
    trace_id = Column(String(64), nullable=False)  # Correlation ID across all hops

    # Origin - where the request chain started
    origin_instance_id = Column(String(64), nullable=False)
    origin_ecosystem_slug = Column(String(255), nullable=True)
    origin_agent_slug = Column(String(255), nullable=True)
    origin_user_id = Column(Integer, nullable=True)  # If user-initiated

    # Previous hop - who sent us this request
    from_instance_id = Column(String(64), nullable=True)  # null if we're the origin
    from_agent_slug = Column(String(255), nullable=True)

    # This hop - what we're doing locally
    hop_number = Column(Integer, default=0)
    local_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)
    local_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    local_conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)

    # Next hop - if we're forwarding to another instance
    to_instance_id = Column(String(64), nullable=True)
    to_ecosystem_slug = Column(String(255), nullable=True)
    to_agent_slug = Column(String(255), nullable=True)

    # Request details
    request_signature = Column(Text, nullable=True)  # For verification audit
    request_message_preview = Column(String(500), nullable=True)  # First 500 chars
    redaction_applied = Column(JSONB, nullable=True, default=[])  # List of redaction types applied (e.g., ["email", "api_key"])

    # Timing
    received_at = Column(DateTime(timezone=True), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    response_time_ms = Column(Integer, nullable=True)

    # Status
    status = Column(String(20), default="pending")
    # pending, executing, completed, failed, timeout, rejected, loop_detected

    error_message = Column(Text, nullable=True)

    # Extra data
    trace_metadata = Column(JSONB, nullable=True, default={})

    # Relationships
    local_ecosystem = relationship("Ecosystem", foreign_keys=[local_ecosystem_id])
    local_agent = relationship("Agent", foreign_keys=[local_agent_id])
    local_conversation = relationship("Conversation", foreign_keys=[local_conversation_id])

    def __repr__(self):
        return f"<FederatedInvocationTrace {self.trace_id[:8]}... hop={self.hop_number} status={self.status}>"

    def to_dict(self):
        return {
            "id": self.id,
            "trace_id": self.trace_id,
            "hop_number": self.hop_number,
            "origin_instance_id": self.origin_instance_id,
            "from_instance_id": self.from_instance_id,
            "to_instance_id": self.to_instance_id,
            "local_agent_id": self.local_agent_id,
            "status": self.status,
            "received_at": self.received_at.isoformat() if self.received_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "response_time_ms": self.response_time_ms,
            "error_message": self.error_message,
            "redaction_applied": self.redaction_applied or [],
        }

class A2ATask(Base):
    """
    A2A Protocol Task - Maps external A2A tasks to internal conversations.

    This model bridges the A2A protocol (external agent communication standard)
    with LaborForge's internal conversation system. Each A2A task corresponds
    to a conversation with an agent.

    A2A Protocol: https://a2a-protocol.org/latest/specification/
    """
    __tablename__ = 'a2a_tasks'
    __table_args__ = (
        Index('ix_a2a_task_id', 'task_id', unique=True),
        Index('ix_a2a_task_context', 'context_id'),
        Index('ix_a2a_task_status', 'status'),
        Index('ix_a2a_task_caller', 'caller_instance_id'),
        Index('ix_a2a_task_created', 'created_at'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)
    task_id = Column(String(64), unique=True, nullable=False)  # A2A task UUID
    context_id = Column(String(64), nullable=True)  # A2A context UUID (groups related tasks)

    # Mapping to internal LaborForge resources
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)

    # Caller identity (from A2A request or Federation layer)
    caller_instance_id = Column(String(64), nullable=True)  # Remote instance if federated
    caller_agent_id = Column(String(255), nullable=True)  # Remote agent if agent-to-agent
    caller_ip = Column(String(45), nullable=True)  # Client IP for anonymous requests

    # A2A task state per specification
    # States: submitted, working, completed, failed, cancelled, input_required, rejected, auth_required
    status = Column(String(20), default="submitted", nullable=False)
    status_message = Column(Text, nullable=True)  # Optional status description

    # Task metadata
    skill_id = Column(String(255), nullable=True)  # Which skill/agent was requested
    input_modes = Column(JSONB, nullable=True)  # Content types in request
    output_modes = Column(JSONB, nullable=True)  # Content types in response

    # Message tracking
    message_count = Column(Integer, default=0)  # Number of messages exchanged
    last_message_id = Column(String(64), nullable=True)  # Last A2A message ID

    # Artifacts (outputs generated by the task)
    artifacts = Column(JSONB, nullable=True)  # Array of artifact objects

    # Timestamps
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=True, onupdate=lambda: datetime.now(timezone.utc))
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Extended task metadata
    task_metadata = Column(JSONB, nullable=True, default={})

    # Push notification configuration
    push_notification_url = Column(String(2048), nullable=True)
    push_notification_token = Column(String(512), nullable=True)

    # Relationships
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def __repr__(self):
        return f"<A2ATask {self.task_id[:8]}... status={self.status}>"

    def to_a2a_task(self, include_history: bool = False, history_length: int = 10) -> dict:
        """
        Convert to A2A Task response format.

        Returns a dict matching the A2A Task schema.
        """
        task = {
            "id": self.task_id,
            "contextId": self.context_id,
            "status": {
                "state": self._status_to_a2a_state(),
                "message": self.status_message,
            },
            "artifacts": self.artifacts or [],
            "metadata": self.metadata or {},
        }

        if include_history and self.conversation:
            task["history"] = self._get_history(history_length)

        return task

    def _status_to_a2a_state(self) -> str:
        """Map internal status to A2A TaskState enum."""
        mapping = {
            "submitted": "submitted",
            "working": "working",
            "completed": "completed",
            "failed": "failed",
            "cancelled": "canceled",  # Note: A2A uses American spelling
            "input_required": "input-required",
            "rejected": "rejected",
            "auth_required": "auth-required",
        }
        return mapping.get(self.status, "working")

    def _get_history(self, limit: int = 10) -> list:
        """Get message history from the linked conversation."""
        if not self.conversation:
            return []

        messages = []
        for msg in (self.conversation.messages or [])[-limit:]:
            messages.append({
                "messageId": str(msg.id),
                "role": "agent" if msg.role == "assistant" else "user",
                "parts": [{"text": msg.content}],
                "taskId": self.task_id,
            })
        return messages

    def to_dict(self) -> dict:
        """Convert to internal dict format."""
        return {
            "id": self.id,
            "task_id": self.task_id,
            "context_id": self.context_id,
            "conversation_id": self.conversation_id,
            "agent_id": self.agent_id,
            "status": self.status,
            "status_message": self.status_message,
            "skill_id": self.skill_id,
            "message_count": self.message_count,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "caller_instance_id": self.caller_instance_id,
        }

class DashboardSnapshot(Base):
    """
    Pre-computed dashboard snapshot for performance.
    
    Stores a complete, pre-computed snapshot of all dashboard data,
    updated every 10-15 minutes by a scheduled task. This provides:
    - Sub-10ms response time (single DB row read)
    - Consistent data across all dashboard components  
    - Predictable performance regardless of data volume
    - Reduced database load (1 query vs 130+ queries)
    
    The dashboard frontend reads from this single table instead of
    making 13+ API calls to different endpoints.
    """
    __tablename__ = 'dashboard_snapshots'
    __table_args__ = (
        Index('idx_dashboard_snapshot_scope_ecosystem', 'scope', 'ecosystem_id'),
        Index('idx_dashboard_snapshot_latest', 'scope', 'ecosystem_id', 'snapshot_at'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Scope
    scope = Column(String(20), nullable=False, index=True)  # 'platform' or 'ecosystem'
    ecosystem_id = Column(Integer, ForeignKey('ecosystems.id'), nullable=True, index=True)
    
    # Snapshot metadata
    snapshot_at = Column(DateTime(timezone=True), nullable=False, index=True)
    generation_time_ms = Column(Integer, nullable=True)  # How long it took to generate
    
    # Complete dashboard data as JSON
    # This consolidates all data from:
    # - PlatformStats/EcosystemStats
    # - SystemMonitor (comprehensive metrics)
    # - WorkflowDataService
    # - ToolDataService
    # - RagDataService
    # - StorageDataService
    # - EmailDataService
    # - Leaderboards (popular agents, expensive conversations)
    # - Growth trends, costs, health metrics
    dashboard_data = Column(JSONB, nullable=False)
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationship
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    
    class Config:
        from_attributes = True


class GaAnalyticsSnapshot(Base):
    """Pre-computed audience/traffic snapshot from the analytics read path.

    One row per (scope, ecosystem_id, window) refresh, written by the daily
    ``refresh_analytics_snapshots`` beat task from the configured analytics
    provider (GA4 today). The /stats Audience surface + endpoints read the
    latest row instead of calling the Data API per request (quota / latency /
    public stampede). Mirrors DashboardSnapshot. Only *successful* fetches are
    persisted, so the latest row is always the last GOOD data (fail-soft).
    """
    __tablename__ = "ga_analytics_snapshots"
    __table_args__ = (
        Index("idx_ga_snapshot_scope_eco_window", "scope", "ecosystem_id", "window"),
        Index("idx_ga_snapshot_latest", "scope", "ecosystem_id", "window", "captured_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Scope
    scope = Column(String(20), nullable=False, index=True)  # 'platform' or 'ecosystem'
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True, index=True)

    # Which property + window this snapshot covers
    property_id = Column(String(64), nullable=True)
    window = Column(String(10), nullable=False, default="28d")  # 7d / 28d / 30d

    # Aggregate audience data (camelCase keys mirror AudienceReport.to_dict)
    metrics = Column(JSONB, nullable=False, default=dict)     # sessions/activeUsers/...
    breakdowns = Column(JSONB, nullable=False, default=dict)  # {topPages, topCountries}

    # Snapshot metadata
    captured_at = Column(DateTime(timezone=True), nullable=False, index=True)
    generation_ms = Column(Integer, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        from_attributes = True

# =============================================================================
# REPORT GENERATION
# =============================================================================
# ReportGeneration: Tracks daily/weekly/monthly report generation
# Reports are stored as Content documents for RAG discoverability
# =============================================================================

class ReportGeneration(Base):
    """
    Tracks report generation instances.

    Reports are stored as Content documents; this table tracks
    generation metadata, scheduling, and links to the content.

    The report system generates ecosystem and platform activity snapshots
    that are stored as Content documents for RAG discoverability.
    """
    __tablename__ = "report_generations"
    __table_args__ = (
        Index("ix_report_generations_ecosystem_type", "ecosystem_id", "report_type"),
        Index("ix_report_generations_period", "period_start", "period_end"),
        Index("ix_report_generations_slug", "report_slug"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    report_type = Column(String(50), nullable=False, default="daily")  # daily, weekly, monthly
    report_slug = Column(String(200), nullable=False)  # e.g., "daily-report-2026-02-18"

    # Period covered by the report
    period_start = Column(TIMESTAMP(timezone=True), nullable=False)
    period_end = Column(TIMESTAMP(timezone=True), nullable=False)

    # Generation metadata
    generated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    generated_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    generated_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    generation_trigger = Column(String(30), default="scheduled")  # scheduled, manual, agent

    # Link to Content document (where the report is stored for RAG)
    content_id = Column(Integer, ForeignKey("content.id"), nullable=True, index=True)

    # Configuration snapshot at generation time
    config_snapshot = Column(JSONB, default={}, nullable=False)

    # Summary metrics for quick access without loading Content
    metrics_summary = Column(JSONB, default={}, nullable=False)

    # Generation status
    status = Column(String(30), default="completed", nullable=False)  # generating, completed, failed
    error_message = Column(Text, nullable=True)

    # Full markdown content (for retrieval without parsing config_snapshot)
    markdown_content = Column(Text, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    generated_by_agent = relationship("Agent", foreign_keys=[generated_by_agent_id])
    generated_by_user = relationship("User", foreign_keys=[generated_by_user_id])
    content = relationship("Content", foreign_keys=[content_id])

    def to_summary_text(self) -> str:
        """Serialize report for summarization."""
        ecosystem_name = self.ecosystem.name if self.ecosystem else "Unknown"
        agent_name = self.generated_by_agent.name if self.generated_by_agent else None
        user_email = self.generated_by_user.email if self.generated_by_user else None
        generator = agent_name or user_email or "System"

        metrics = self.metrics_summary or {}
        metrics_lines = []
        for key, value in list(metrics.items())[:10]:
            metrics_lines.append(f"- {key}: {value}")

        return f"""
Report: {self.report_slug}
Type: {self.report_type}
Ecosystem: {ecosystem_name}
Status: {self.status}

Period:
- Start: {self.period_start}
- End: {self.period_end}

Generated:
- At: {self.generated_at}
- By: {generator}
- Trigger: {self.generation_trigger}

Key Metrics:
{chr(10).join(metrics_lines) if metrics_lines else '- No metrics available'}

Content ID: {self.content_id or 'Not stored'}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "report_generation"

    class Config:
        from_attributes = True

class PlatformIntegrityReport(Base):
    """
    Persisted platform integrity check results.

    This is a structured, queryable alternative to log scraping. Reports are generated on a schedule
    (light mode) and optionally on-demand (deep mode) and stored for history and auditability.
    """
    __tablename__ = "platform_integrity_reports"
    __table_args__ = (
        Index("idx_platform_integrity_scope_ecosystem_created", "scope", "ecosystem_id", "created_at"),
        Index("idx_platform_integrity_status_created", "status", "created_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Scope
    scope = Column(String(20), nullable=False, index=True)  # 'platform' or 'ecosystem'
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Execution mode
    mode = Column(String(20), nullable=False, default="light")  # 'light' | 'deep'

    # Result status
    status = Column(String(10), nullable=False)  # 'pass' | 'warn' | 'fail'

    # Summary and detailed check output
    summary = Column(JSONB, nullable=False, default={})  # {counts, durations, ...}
    checks = Column(JSONB, nullable=False, default=[])  # List[CheckResult]

    # Metadata / provenance
    report_metadata = Column(JSONB, nullable=True, default={})

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        from_attributes = True

# Backwards compatibility alias
SystemIntegrityReport = PlatformIntegrityReport

# =============================================================================
# DIAGNOSTIC HISTORY
# =============================================================================
# DiagnosticHistory: Tracks diagnostic runs for historical analysis and trending
# Used by Diagnostics MCP Server to store and retrieve diagnostic snapshots
# =============================================================================

class DiagnosticHistory(Base):
    """
    Stores diagnostic run history for analysis and trending.

    Each record represents a single diagnostic run (health check, integrity check,
    system triage, etc.) with its results and metrics. This enables:
    - Historical trend analysis
    - Alerting on degradation patterns
    - Compliance auditing
    - Dashboard metrics
    """
    __tablename__ = "diagnostic_history"
    __table_args__ = (
        Index("idx_diagnostic_history_type", "diagnostic_type"),
        Index("idx_diagnostic_history_status", "status"),
        Index("idx_diagnostic_history_created", "created_at"),
        Index("idx_diagnostic_history_ecosystem", "ecosystem_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Diagnostic type
    diagnostic_type = Column(String(50), nullable=False)
    # Values: "health_quick", "health_comprehensive", "health_provider",
    #         "integrity_run", "system_triage", "system_resources",
    #         "system_benchmark", "scheduled_health"

    # Scope
    scope = Column(String(20), nullable=False, default="platform")
    # Values: "platform", "ecosystem", "agent"
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True)

    # Result status
    status = Column(String(20), nullable=False)
    # Values: "healthy", "degraded", "unhealthy", "error", "pass", "warn", "fail"

    # Timing
    duration_ms = Column(Integer, nullable=True)  # How long the diagnostic took

    # Results - flexible JSON storage
    summary = Column(JSONB, nullable=False, default=dict)
    # Example for health_quick:
    # {
    #     "database_ok": true,
    #     "redis_ok": true,
    #     "celery_ok": true,
    #     "checks_passed": 5,
    #     "checks_failed": 0
    # }

    checks = Column(JSONB, nullable=False, default=list)
    # Detailed check results, same format as IntegrityReport

    # Metrics snapshot (for trending)
    metrics = Column(JSONB, nullable=True, default=dict)
    # {
    #     "cpu_percent": 25.0,
    #     "memory_percent": 50.0,
    #     "active_conversations": 15,
    #     "error_count_1h": 2
    # }

    # Trigger info
    triggered_by = Column(String(50), nullable=False, default="manual")
    # Values: "manual", "scheduled", "agent", "api", "alert_response"
    triggered_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Alert tracking
    alert_generated = Column(Boolean, default=False)
    alert_id = Column(Integer, nullable=True)  # FK to Alert/Notification if created

    # Timestamps
    created_at = Column(DateTime, server_default=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    triggered_by_agent = relationship("Agent", foreign_keys=[triggered_by_agent_id])

    class Config:
        from_attributes = True

# =============================================================================
# GRACEFUL DEGRADATION SYSTEM
# =============================================================================
# DegradationState: Tracks degraded/disabled state for agents, ecosystems, platform
# DegradationEvent: Audit log of degradation events
# =============================================================================

class DegradationState(Base):
    """
    Tracks degradation state for agents, ecosystems, or platform.

    When thresholds are crossed (error rates, failures, etc.), entities transition
    through states: healthy -> degraded -> disabled -> maintenance

    This enables graceful degradation with clear user messaging and automatic
    or agent-assisted recovery.
    """
    __tablename__ = "degradation_states"
    __table_args__ = (
        Index("idx_degradation_scope_entity", "scope", "entity_id"),
        Index("idx_degradation_status", "status"),
        UniqueConstraint("scope", "entity_id", name="uq_degradation_scope_entity"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Scope: what type of entity is degraded
    scope = Column(String(20), nullable=False)  # "agent", "ecosystem", "platform"
    entity_id = Column(Integer, nullable=True)  # agent_id or ecosystem_id (null for platform)

    # Current state
    status = Column(String(20), nullable=False, default="healthy")
    # Values: "healthy", "degraded", "disabled", "maintenance"

    # Cause tracking
    reason = Column(String(500), nullable=True)  # Human-readable explanation
    triggered_by = Column(String(50), nullable=True)  # "threshold_monitor", "admin", "integrity_check", "manual"
    trigger_metrics = Column(JSONB, default=dict)  # Snapshot of metrics at trigger time

    # Threshold details
    threshold_key = Column(String(100), nullable=True)  # e.g., "agent.error_rate"
    threshold_value = Column(Float, nullable=True)  # The threshold that was crossed
    actual_value = Column(Float, nullable=True)  # The actual value when triggered

    # Timing
    degraded_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When status became "degraded"
    disabled_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When status became "disabled"
    recovered_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When status returned to "healthy"

    # Recovery configuration
    recovery_mode = Column(String(20), default="manual")  # "manual", "auto", "agent"
    recovery_attempts = Column(Integer, default=0)
    last_recovery_attempt_at = Column(TIMESTAMP(timezone=True), nullable=True)
    recovered_by = Column(String(100), nullable=True)  # "admin_agent", "user:123", "auto"

    # Notification tracking
    notification_sent = Column(Boolean, default=False)
    notification_id = Column(Integer, nullable=True)  # FK to Notification (soft reference)

    # Timestamps
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)

    class Config:
        from_attributes = True

class DegradationEvent(Base):
    """
    Audit log of degradation state changes.

    Records every state transition for analysis and debugging.
    """
    __tablename__ = "degradation_events"
    __table_args__ = (
        Index("idx_degradation_event_scope_entity", "scope", "entity_id"),
        Index("idx_degradation_event_created", "created_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # What entity changed
    scope = Column(String(20), nullable=False)  # "agent", "ecosystem", "platform"
    entity_id = Column(Integer, nullable=True)

    # State transition
    previous_status = Column(String(20), nullable=True)  # null for first event
    new_status = Column(String(20), nullable=False)
    event_type = Column(String(30), nullable=False)  # "degradation", "recovery", "escalation", "manual_override"

    # Context
    reason = Column(String(500), nullable=True)
    triggered_by = Column(String(50), nullable=True)
    threshold_key = Column(String(100), nullable=True)
    threshold_value = Column(Float, nullable=True)
    actual_value = Column(Float, nullable=True)

    # Full metrics snapshot for debugging
    metrics_snapshot = Column(JSONB, default=dict)

    # Who/what caused this event
    actor_type = Column(String(20), nullable=True)  # "system", "agent", "user"
    actor_id = Column(Integer, nullable=True)  # agent_id or user_id

    created_at = Column(DateTime, server_default=func.now(), nullable=False)

    class Config:
        from_attributes = True


# =============================================================================
# COMMS PHASE 0 — DLQ + per-tenant provider instances
# See docs/architecture/EXTERNAL_COMMS_PHASE0_PLUMBING.md
# =============================================================================

class CommsDeadLetter(Base):
    """Failed comms sends queued for retry.

    Per-tenant DLQ across every channel (email/sms/whatsapp/slack/etc.). A
    Celery beat task (drain_comms_dlq) picks up entries whose next_retry_at
    has passed and re-attempts the original send via the same provider.
    """
    __tablename__ = "comms_dead_letter"
    __table_args__ = (
        UniqueConstraint(
            "ecosystem_id", "channel", "provider_name", "idempotency_key",
            name="uq_comms_dlq_idempotency",
        ),
        Index(
            "idx_comms_dlq_pending",
            "next_retry_at",
            postgresql_where=text("state = 'pending'"),
        ),
        Index("idx_comms_dlq_tenant", "ecosystem_id", "channel"),
        {"extend_existing": True},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
    )
    channel = Column(String(32), nullable=False)         # 'email', 'sms', 'whatsapp', etc.
    provider_name = Column(String(64), nullable=False)   # 'sendgrid', 'twilio', etc.
    idempotency_key = Column(String(128), nullable=False)

    payload = Column(JSONB, nullable=False)              # original send args
    last_error = Column(Text, nullable=True)
    error_kind = Column(String(32), nullable=True)       # 'transient' | 'permanent' | 'rate_limit'

    retry_count = Column(Integer, nullable=False, default=0)
    max_retries = Column(Integer, nullable=False, default=5)
    next_retry_at = Column(DateTime(timezone=True), nullable=True)

    state = Column(String(16), nullable=False, default="pending")
    # 'pending' | 'retrying' | 'permanently_failed' | 'resolved'

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_retry_at = Column(DateTime(timezone=True), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)

    class Config:
        from_attributes = True


class CommsProviderInstance(Base):
    """Per-tenant configuration + health for a comms provider.

    Created when a tenant configures (e.g.) Sendgrid for email; rows are kept
    in sync with the 4-step ProviderValidator output. The agent-facing router
    reads this table to discover which providers are available + healthy for
    a given (ecosystem, channel) and picks one according to the tenant's
    routing pattern in `ecosystem.settings.comms_preferences`.
    """
    __tablename__ = "comms_provider_instances"
    __table_args__ = (
        UniqueConstraint(
            "ecosystem_id", "channel", "provider_name",
            name="uq_comms_provider_instance",
        ),
        Index("idx_comms_provider_state", "state"),
        Index("idx_comms_provider_tenant_channel", "ecosystem_id", "channel"),
        {"extend_existing": True},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
    )
    channel = Column(String(32), nullable=False)
    provider_name = Column(String(64), nullable=False)

    config = Column(JSONB, nullable=False, default=dict)
    secrets_ref = Column(String(128), nullable=False)    # pointer into ecosystem.secrets

    state = Column(String(16), nullable=False, default="pending")
    # 'pending' | 'healthy' | 'degraded' | 'unreachable' | 'misconfigured'

    available_capabilities = Column(JSONB, nullable=False, default=list)
    declared_capabilities = Column(JSONB, nullable=False, default=list)

    last_health_check = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    last_latency_ms = Column(Float, nullable=True)

    is_active = Column(Boolean, nullable=False, default=False)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    class Config:
        from_attributes = True


class CommsStrategyDispatchLog(Base):
    """Append-only audit log of comms strategy lane dispatches.

    Each row records the outcome of evaluating one cadence lane for one
    ecosystem in one window. Replaces the prior pattern of overloading the
    `tasks` table for this purpose, which caused four bugs in production:

    1. `schedule="comms_strategy"` (a category tag, not a cron expression)
       crashed `reset_stuck_scheduled_task` mid-batch with
       CroniterBadCronError.
    2. Phantom-queued rows with NULL `scheduled_for` were invisible to
       `find_stuck_scheduled_tasks`, so 883 rows accumulated and saturated
       the platform's `active_total >= 75` backpressure check, blocking
       ALL other scheduled-task dispatch.
    3. The `recover_stale_recurring_tasks` cycle revived the resulting
       failed rows without resetting `retry_count`, creating an infinite
       failed→revived→failed zombie loop.
    4. The threshold monitor counted these audit-row failures as real
       execution failures and tripped `ecosystem.task_failure_rate`
       degradation across many ecosystems.

    This table is the *audit + dedup* surface. The Task table is reserved
    for actual dispatchable work going forward.

    Dedup is enforced by the unique constraint on
    (ecosystem_id, lane_key, window_key) — one dispatch per window. The
    service layer attempts insert and treats IntegrityError as "already
    dispatched this window", replacing the old `_has_window_execution`
    SELECT-then-INSERT pattern that was racy under concurrent beat ticks.
    """
    __tablename__ = "comms_strategy_dispatch_log"
    __table_args__ = (
        # Window-level dedup; replaces _has_window_execution semantics.
        # Because we now insert-or-conflict instead of SELECT-then-INSERT,
        # this also closes the race that used to allow duplicate dispatches
        # when two beat workers raced on the same eco/lane/window.
        UniqueConstraint(
            "ecosystem_id", "lane_key", "window_key",
            name="uq_comms_dispatch_window",
        ),
        # Recent-execution operator listing (per-eco timeline).
        Index("idx_comms_dispatch_recent", "ecosystem_id", "created_at"),
        # Cross-strategy analytics + recovery.
        Index("idx_comms_dispatch_strategy", "strategy_slug", "lane_key"),
        # Ops dashboards: filter by status across all ecos.
        Index("idx_comms_dispatch_status", "status", "created_at"),
        {"extend_existing": True},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Lane identity
    strategy_slug = Column(String(128), nullable=False)
    lane_key = Column(String(128), nullable=False)
    window_key = Column(String(255), nullable=False)
    message_class = Column(String(64), nullable=True)
    phase = Column(String(64), nullable=True)

    # Dispatch outcome
    status = Column(String(32), nullable=False)
    # 'completed' | 'queued' | 'deferred' | 'failed'

    dispatch_mode = Column(String(32), nullable=True)
    # 'direct_service' | 'workflow'
    workflow_slug = Column(String(255), nullable=True)
    workflow_execution_id = Column(
        Integer,
        ForeignKey("workflow_executions.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Audience / channels
    audience = Column(String(64), nullable=True)
    channels = Column(JSONB, server_default=text("'[]'::jsonb"), nullable=False)
    blocked_channels = Column(JSONB, server_default=text("'[]'::jsonb"), nullable=False)

    # Trigger context
    triggered_by = Column(String(64), nullable=True)
    # 'cadence' | 'phase' | 'degradation_started' | 'degradation_recovered' | 'manual'
    triggered_event_id = Column(Integer, nullable=True)
    # Optional reference to DegradationEvent.id when triggered by a transition.
    # Not declared as a hard FK because cross-table lifecycle differs; the link
    # is informational for ops/audit, not a join target.

    # Outcome / error context
    deferred_reason = Column(String(255), nullable=True)
    error = Column(Text, nullable=True)
    outcome = Column(JSONB, server_default=text("'{}'::jsonb"), nullable=False)
    intent_id = Column(String(255), nullable=True)
    # Compound identifier shaped as `{ecosystem_id}:{lane_key}:{window_key}`.
    # Width matches the codebase convention for dedupe-key columns
    # (inbound_events.dedupe_key, notifications.dedupe_key) and is wide enough
    # for the practically observed compound shapes during degradation churn.
    # The audit log keeps a clipped fallback at insert time as belt-and-braces.
    recipient_count = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    class Config:
        from_attributes = True


class AgentMessagingBinding(Base):
    """Binds an agent to a Phase 1 universal-messaging provider instance.

    When an inbound webhook arrives at
    ``/api/messaging/webhooks/{provider_name}/{ecosystem_id}``, the
    inbound dispatcher looks up the agent here:

        SELECT agent_id FROM agent_messaging_bindings
        WHERE comms_provider_instance_id = ?
              AND (channel_address IS NULL OR channel_address = ?)
        ORDER BY is_primary DESC, channel_address NULLS LAST
        LIMIT 1

    ``channel_address`` is the *our* address inbound messages arrive at
    (Twilio WhatsApp number, Telegram bot username, Signal number).
    NULL means "any address on this provider instance" — useful for the
    common one-bot-one-agent case where the provider instance already
    pins the address in its config.

    The binding intentionally references ``comms_provider_instances``
    (the Phase 0 source of truth) rather than mirroring the older
    ``CommunicationProvider`` shape — Phase 1 messaging is an end-to-end
    rebuild on the new infra.
    """
    __tablename__ = "agent_messaging_bindings"
    __table_args__ = (
        UniqueConstraint(
            "agent_id", "comms_provider_instance_id", "channel_address",
            name="uq_agent_messaging_binding",
        ),
        Index("idx_agent_messaging_lookup",
              "comms_provider_instance_id", "channel_address"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(
        Integer, ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    comms_provider_instance_id = Column(
        Integer, ForeignKey("comms_provider_instances.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )

    # The address inbound messages arrive at us on. NULL = any address on
    # this provider. Filled when one tenant binds multiple numbers/bots
    # under one provider instance to different agents.
    channel_address = Column(String(255), nullable=True)

    # Permissions — mirror AgentCommunicationBinding shape.
    can_read = Column(Boolean, default=True, nullable=False)
    can_post = Column(Boolean, default=True, nullable=False)
    can_reply = Column(Boolean, default=True, nullable=False)

    # Routing-only flag: this is the default binding for inbound messages
    # that don't match a more specific channel_address.
    is_primary = Column(Boolean, default=False, nullable=False)

    # Per-binding config: response_delay_seconds, mention_prefix,
    # reply_in_thread, etc. Schema lives in docs/architecture/.
    binding_config = Column(JSONB, default=dict, nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(), onupdate=func.now(),
        nullable=False,
    )

    agent = relationship("Agent", foreign_keys=[agent_id], backref="messaging_bindings")

    class Config:
        from_attributes = True


class CommsOptOut(Base):
    """Recipient-level opt-out registry for outbound comms.

    A row is created when a recipient sends a STOP / UNSUBSCRIBE keyword
    (or equivalent) over an inbound channel, or when an admin manually
    suppresses an address. The Phase 0 instrumented_send wrapper queries
    this table before every send and refuses to dispatch to opted-out
    recipients with a permanent failure.

    See docs/architecture/EXTERNAL_COMMS_PRODUCTION_HARDENING.md item P0-1.
    """
    __tablename__ = "comms_opt_outs"
    __table_args__ = (
        UniqueConstraint(
            "ecosystem_id", "channel", "recipient_address",
            name="uq_comms_opt_out_recipient",
        ),
        Index("idx_comms_opt_out_lookup", "ecosystem_id", "channel", "recipient_address"),
        {"extend_existing": True},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
    )
    channel = Column(String(32), nullable=False)        # 'sms', 'whatsapp', 'email', etc.
    recipient_address = Column(String(255), nullable=False)
    # E.164 phone for sms/whatsapp/etc.; lowercase email for email; chat_id for telegram.

    opted_out_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    source = Column(String(32), nullable=False, default="inbound_keyword")
    # 'inbound_keyword' | 'admin' | 'webhook' | 'api'

    reason = Column(String(255), nullable=True)
    # Free-form note: the keyword that triggered ('STOP', 'UNSUBSCRIBE'), or
    # the admin's note if source='admin'.

    inbound_message_id = Column(String(128), nullable=True)
    # Provider message_id of the triggering inbound message (for traceability).

    # Soft-restore: set when a recipient sends UNSTOP/START. Once set, the
    # row no longer blocks sends — keeping the row preserves the opt-out
    # history rather than deleting it.
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_source = Column(String(32), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    class Config:
        from_attributes = True


class Contact(Base):
    """A party the platform's agents communicate with externally.

    The external counterpart to ``User``: a *communication subject*, not an
    authenticator. May be linked to a platform ``User`` (``user_id`` set — the
    operator linking their own Telegram) or stand alone (``user_id`` NULL — an
    external person/org/agent an agent does outreach/support with).

    Ecosystem-scoped with Postgres RLS (fail-closed, mirrors agent_memories).
    See docs/architecture/EXTERNAL_CONTACT_IDENTITY_AND_TRUST.md.
    """
    __tablename__ = "contacts"
    __table_args__ = (
        Index("idx_contact_ecosystem", "ecosystem_id"),
        Index("idx_contact_user", "user_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(
        Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # Set = a platform user's own contact; NULL = an external party with no login.
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    kind = Column(String(16), nullable=False, default="person")  # person|org|agent|system
    display_name = Column(String(255), nullable=True)
    locale = Column(String(16), nullable=True)
    timezone = Column(String(64), nullable=True)

    # Derived cache (0 unknown, 1 seen, 2 verified, 3 strong/step-up-capable).
    # Recomputed by ContactService.derive_trust_tier; never hand-set by callers.
    trust_tier = Column(Integer, nullable=False, default=0)

    contact_metadata = Column(JSONB, nullable=False, default=dict)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    channels = relationship(
        "ContactChannel", back_populates="contact",
        cascade="all, delete-orphan",
    )

    class Config:
        from_attributes = True


class ContactChannel(Base):
    """A (pending/verified) address on one channel for a :class:`Contact`.

    The heart of the identity layer. Carries three *independent* axes:

    * **verification** — ``status`` + ``verification_method`` + ``verified_at``:
      have we proven this party controls this address?
    * **consent** — ``consent_state`` + ``consent_at``: did they proactively
      agree to be contacted? (The grant-side twin of ``CommsOptOut``, which
      remains authoritative for *suppression*.)
    * **authorization** — ``allowed_*`` / ``capability_scopes``: what is this
      identity allowed to *do*? Default-deny beyond "converse with the bound
      agent".

    ``channel`` reuses the polymorphic vocabulary on ``CommsProviderInstance``
    (telegram/sms/whatsapp/email/...). Unique per (ecosystem, channel, address):
    one verified owner of an address per tenant.
    """
    __tablename__ = "contact_channels"
    __table_args__ = (
        UniqueConstraint(
            "ecosystem_id", "channel", "address",
            name="uq_contact_channel_address",
        ),
        Index("idx_contact_channel_lookup", "ecosystem_id", "channel", "address"),
        Index("idx_contact_channel_contact", "contact_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    contact_id = Column(
        Integer, ForeignKey("contacts.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # Denormalized from the parent Contact for RLS policy + fast inbound lookup.
    ecosystem_id = Column(
        Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    channel = Column(String(32), nullable=False)      # telegram|sms|whatsapp|email|...
    address = Column(String(255), nullable=False)     # chat_id|E.164|email|handle

    # --- verification axis ---
    status = Column(String(16), nullable=False, default="pending")  # pending|verified|revoked|blocked
    verification_method = Column(String(32), nullable=True)  # deep_link_nonce|otp_code|manual|...
    verified_at = Column(DateTime(timezone=True), nullable=True)
    verified_via = Column(String(128), nullable=True)  # provider instance / flow id

    # --- consent axis (proactive grant; CommsOptOut handles suppression) ---
    consent_state = Column(String(16), nullable=False, default="none")  # none|granted|revoked
    consent_at = Column(DateTime(timezone=True), nullable=True)
    consent_source = Column(String(64), nullable=True)
    consent_scope = Column(String(255), nullable=True)

    # --- authorization axis (default-deny beyond the bound agent) ---
    allowed_agent_ids = Column(JSONB, nullable=False, default=list)
    allowed_ecosystem_ids = Column(JSONB, nullable=False, default=list)
    capability_scopes = Column(JSONB, nullable=False, default=list)

    rate_limit_hint = Column(Integer, nullable=True)
    last_seen_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    contact = relationship("Contact", back_populates="channels")

    class Config:
        from_attributes = True


class ContactVerification(Base):
    """An in-flight challenge proving control of a :class:`ContactChannel`.

    Ephemeral. The secret (deep-link nonce or OTP code) is stored **hashed**
    (``code_hash``) so a leaked row never reveals an active code. Generation
    and constant-time comparison reuse the MFA primitives rather than a parallel
    implementation.
    """
    __tablename__ = "contact_verifications"
    __table_args__ = (
        Index("idx_contact_verification_contact", "contact_id"),
        Index("idx_contact_verification_ecosystem", "ecosystem_id"),
        # Redeem looks an in-flight challenge up by its hashed secret.
        Index("idx_contact_verification_codehash", "code_hash"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(
        Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # Subject being verified. For a web-initiated link the target address
    # (chat_id) is unknown until the user taps through, so the challenge is
    # keyed on the Contact + channel, not on a ContactChannel.
    contact_id = Column(
        Integer, ForeignKey("contacts.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # Set only for channel-initiated re-verification of an existing channel.
    contact_channel_id = Column(
        Integer, ForeignKey("contact_channels.id", ondelete="CASCADE"),
        nullable=True,
    )
    channel = Column(String(32), nullable=False)       # telegram|sms|email|...
    purpose = Column(String(32), nullable=False)       # link_telegram|verify_phone|...
    method = Column(String(32), nullable=False)        # deep_link_nonce|otp_code
    code_hash = Column(String(128), nullable=False)    # sha256 of the nonce/code
    expires_at = Column(DateTime(timezone=True), nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=5)
    consumed_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    class Config:
        from_attributes = True


class LoadState(Base):
    """
    Runtime state for platform or ecosystem load windows.

    This complements degradation/notices with a softer, first-class signal for
    imports, reindexing, onboarding bursts, and similar batch work that may
    temporarily reduce capability without fully disabling an ecosystem.
    """
    __tablename__ = "load_states"
    __table_args__ = (
        Index("idx_load_state_scope_status", "scope", "status"),
        Index("idx_load_state_entity_status", "entity_id", "status"),
        Index("idx_load_state_parent", "parent_load_state_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Scope: platform-wide or ecosystem-specific runtime state
    scope = Column(String(20), nullable=False)  # "platform", "ecosystem"
    entity_id = Column(Integer, nullable=True, index=True)  # ecosystem_id when scope="ecosystem"

    # What kind of batch/load window is active
    state_type = Column(String(50), nullable=False, index=True)
    status = Column(String(20), nullable=False, default="running", index=True)
    # Values: running, warming, draining, completed, failed

    title = Column(String(255), nullable=False)
    summary = Column(Text, nullable=True)
    impact_level = Column(String(20), nullable=False, default="soft")  # soft, elevated, hard
    progress = Column(Float, nullable=True)  # 0.0 - 1.0

    capability_hints = Column(JSONB, default=list, nullable=False)
    status_metadata = Column(JSONB, default=dict, nullable=False)

    started_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    expected_end_at = Column(TIMESTAMP(timezone=True), nullable=True)
    ended_at = Column(TIMESTAMP(timezone=True), nullable=True)

    source = Column(String(50), nullable=True)  # seed, import, api, scheduler, manual
    parent_load_state_id = Column(Integer, ForeignKey("load_states.id", ondelete="SET NULL"), nullable=True)

    linked_notice_id = Column(Integer, ForeignKey("sitewide_notices.id", ondelete="SET NULL"), nullable=True)
    linked_degradation_state_id = Column(Integer, ForeignKey("degradation_states.id", ondelete="SET NULL"), nullable=True)

    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    parent_load_state = relationship("LoadState", remote_side=[id], backref="child_load_states")
    linked_notice = relationship("SitewideNotice", foreign_keys=[linked_notice_id], post_update=True)
    linked_degradation_state = relationship("DegradationState", foreign_keys=[linked_degradation_state_id], post_update=True)
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])
    updated_by_user = relationship("User", foreign_keys=[updated_by_user_id])
    updated_by_agent = relationship("Agent", foreign_keys=[updated_by_agent_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "scope": self.scope,
            "entity_id": self.entity_id,
            "state_type": self.state_type,
            "status": self.status,
            "title": self.title,
            "summary": self.summary,
            "impact_level": self.impact_level,
            "progress": self.progress,
            "capability_hints": self.capability_hints or [],
            "status_metadata": self.status_metadata or {},
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "expected_end_at": self.expected_end_at.isoformat() if self.expected_end_at else None,
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
            "source": self.source,
            "parent_load_state_id": self.parent_load_state_id,
            "linked_notice_id": self.linked_notice_id,
            "linked_degradation_state_id": self.linked_degradation_state_id,
            "created_by_user_id": self.created_by_user_id,
            "created_by_agent_id": self.created_by_agent_id,
            "updated_by_user_id": self.updated_by_user_id,
            "updated_by_agent_id": self.updated_by_agent_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    class Config:
        from_attributes = True


class RecoveryEvaluation(Base):
    """
    Tracks recovery evaluation results for debugging why recovery isn't happening.

    Every time the threshold monitor evaluates whether a disabled entity can recover,
    the evaluation result is logged here. This provides visibility into:
    - Why recovery keeps getting blocked
    - How metrics are trending toward recovery
    - When hysteresis periods will complete
    """
    __tablename__ = "recovery_evaluations"
    __table_args__ = (
        Index("idx_recovery_eval_scope_entity", "scope", "entity_id"),
        Index("idx_recovery_eval_created", "evaluated_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # What entity was evaluated
    scope = Column(String(20), nullable=False)  # "agent", "ecosystem", "platform", "mcp_instance"
    entity_id = Column(Integer, nullable=False)
    entity_name = Column(String(200), nullable=True)  # Cached for display

    # Evaluation result
    eligible = Column(Boolean, nullable=False)  # Was recovery allowed?
    blocking_reason = Column(String(300), nullable=True)  # Why not? (null if eligible)

    # Recovery evaluation context
    recovery_mode = Column(String(20), nullable=True)  # "auto", "agent", "manual"
    current_status = Column(String(20), nullable=True)  # "disabled", "degraded"

    # Provider health at evaluation time
    provider_health = Column(Float, nullable=True)  # 0.0-1.0
    provider_states = Column(JSONB, default=dict)  # {provider: {state, health}}

    # Hysteresis tracking
    hysteresis_required_minutes = Column(Float, default=5.0)
    hysteresis_elapsed_minutes = Column(Float, nullable=True)  # null if not tracking yet
    hysteresis_stable_since = Column(TIMESTAMP(timezone=True), nullable=True)  # When stability started

    # Threshold metric values
    threshold_key = Column(String(100), nullable=True)
    threshold_current_value = Column(Float, nullable=True)
    threshold_recovery_value = Column(Float, nullable=True)  # Value needed to recover

    # Evaluation source
    evaluated_by = Column(String(50), nullable=True)  # "threshold_monitor", "manual", "api"
    evaluated_at = Column(DateTime, server_default=func.now(), nullable=False)

    class Config:
        from_attributes = True


# =============================================================================
# APPROVAL & REVIEW SYSTEM
# =============================================================================
# EcosystemTaskApprovalRule: Task approval workflow configuration
# TaskApproval: Individual task approval records
# AgentResponseReview: Human review queue for agent responses
# ReviewAssignment: Review task assignments
# ReviewActivity: Audit log for review actions
# =============================================================================

class EcosystemTaskApprovalRule(Base):
    """Ecosystem-level task approval rules and configurations."""
    __tablename__ = "ecosystem_task_approval_rules"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    task_type = Column(String, nullable=False)  # "system", "agent", "ecosystem"
    action_type = Column(String, nullable=False)  # Specific action like "analytics", "cleanup", etc.
    approval_level = Column(String, nullable=False)  # "auto", "agent", "manual"
    approval_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Judge Agent, Ethicist Agent, etc.
    system_prompt = Column(Text, nullable=True)  # Custom prompt for approval agent
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    approval_agent = relationship("Agent", foreign_keys=[approval_agent_id])

    class Config:
        from_attributes = True


class EcosystemToolApprovalRule(Base):
    """Ecosystem-level auto-approval / auto-denial rules for MCP tool calls.

    Counterpart to ``EcosystemTaskApprovalRule`` but for the per-call tool
    approval gate (``ApprovalGateService``). A rule matches when a gated
    tool call's (tool_name, server_name, tags, agent) tuple satisfies the
    declared pattern; the rule's ``action`` then short-circuits the gate.

    Pattern semantics:

    * ``tool_name_pattern``: glob against ``"<server_name>/<tool_name>"``
      or just ``"<tool_name>"`` — e.g. ``"social-mcp-server/publish_*"``,
      ``"*/save_agent_memory"``, ``"*"`` (match-all).
    * ``required_tags``: list of tags; all must be present on the call
      for the rule to match. ``null`` or ``[]`` = no tag constraint.
    * ``agent_filter``: list of agent slugs the rule applies to.
      ``null`` or ``[]`` = applies to every agent in the ecosystem.

    Conflict resolution: when multiple active rules match a call, the
    one with the highest ``priority`` wins. Ties are broken by ``id``
    (deterministic), most-recently-created last.

    Default behavior with NO matching rule: the platform default kicks
    in (see ``imports/packages/platform/system/approval_policy.yaml``).
    """
    __tablename__ = "ecosystem_tool_approval_rules"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Human label for ops UIs / audit ("auto-approve read-only social tools")
    name = Column(String(200), nullable=False)
    # Glob over "<server_name>/<tool_name>"
    tool_name_pattern = Column(String(300), nullable=False, index=True)
    # List of tags that must ALL appear on the call for the rule to match
    required_tags = Column(JSONB, nullable=True)
    # List of agent slugs; null/[] = all agents
    agent_filter = Column(JSONB, nullable=True)
    # auto_approve | auto_deny | always_require_human
    action = Column(String(40), nullable=False)
    # Recorded as the decision_reason on the resulting approval row
    reason_template = Column(Text, nullable=True)
    # Higher wins on conflict
    priority = Column(Integer, default=0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    created_by_user_id = Column(
        Integer, ForeignKey("users.id"), nullable=True
    )
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        from_attributes = True


class TaskApproval(Base):
    """Task approval records and history."""
    __tablename__ = "task_approvals"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(String, nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    approval_status = Column(String, nullable=False)  # "pending", "approved", "rejected", "auto_approved"
    approval_level = Column(String, nullable=False)  # "auto", "agent", "manual"
    approval_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Agent that approved/rejected
    approval_message = Column(Text, nullable=True)  # Agent's reasoning
    ethical_review_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Ethicist Agent for review
    ethical_review_message = Column(Text, nullable=True)  # Ethical analysis
    approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # Human approver
    approved_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    approval_agent = relationship("Agent", foreign_keys=[approval_agent_id])
    ethical_review_agent = relationship("Agent", foreign_keys=[ethical_review_agent_id])
    approved_by_user = relationship("User")
    
    class Config:
        from_attributes = True

# Human Review System Models

class AgentResponseReview(Base):
    """
    Review records for agent responses flagged for human review.
    
    Created when:
    - Agent confidence below threshold
    - Sensitive tool usage
    - Policy violations
    - User escalation
    """
    __tablename__ = "agent_response_reviews"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    
    # Review metadata
    review_type = Column(String, nullable=False, index=True)  # low_confidence, sensitive_tool, policy_violation, user_escalation
    
    # Agent response details
    agent_response_content = Column(Text, nullable=False)
    agent_confidence_score = Column(Float, nullable=True)  # 0.0-1.0
    agent_reasoning = Column(Text, nullable=True)  # Agent's internal reasoning
    
    # Context
    user_message_content = Column(Text, nullable=False)  # The message that triggered this response
    conversation_history = Column(JSONB, nullable=True)  # Snapshot of recent conversation
    
    # Flagging details
    flagging_reason = Column(Text, nullable=False)  # Why this was flagged
    flagged_at = Column(TIMESTAMP(timezone=True), default=utc_now, nullable=False, index=True)
    
    # Review status
    status = Column(String, default="pending", nullable=False, index=True)  # pending, in_review, approved, rejected, escalated
    priority = Column(String, default="medium", nullable=False, index=True)  # urgent, high, medium, low
    
    # SLA tracking
    sla_deadline = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    is_overdue = Column(Boolean, default=False, index=True)
    
    # Review outcome
    reviewer_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    review_decision = Column(String, nullable=True)  # approved, rejected, edited, escalated
    reviewer_notes = Column(Text, nullable=True)
    edited_response = Column(Text, nullable=True)  # If reviewer edited the response
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem")
    conversation = relationship("Conversation")
    agent = relationship("Agent")
    user = relationship("User", foreign_keys=[user_id])
    reviewer = relationship("User", foreign_keys=[reviewer_user_id])
    assignments = relationship("ReviewAssignment", back_populates="review", cascade="all, delete-orphan")
    activities = relationship("ReviewActivity", back_populates="review", cascade="all, delete-orphan")
    
    class Config:
        from_attributes = True

class ReviewAssignment(Base):
    """
    Tracks which reviewers are assigned to which reviews.
    Supports multiple reviewers per review for consensus or escalation.
    """
    __tablename__ = "review_assignments"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, index=True)
    review_id = Column(Integer, ForeignKey("agent_response_reviews.id"), nullable=False, index=True)
    reviewer_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Assignment metadata
    assigned_at = Column(TIMESTAMP(timezone=True), default=utc_now, nullable=False)
    assigned_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # Who assigned (null for auto-assignment)
    assignment_type = Column(String, default="primary", nullable=False)  # primary, secondary, escalation
    
    # Status
    status = Column(String, default="assigned", nullable=False, index=True)  # assigned, in_progress, completed, skipped
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Notifications
    notified_at = Column(TIMESTAMP(timezone=True), nullable=True)
    notification_method = Column(String, nullable=True)  # email, in_app, sms
    
    created_at = Column(TIMESTAMP(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    
    # Relationships
    review = relationship("AgentResponseReview", back_populates="assignments")
    reviewer = relationship("User", foreign_keys=[reviewer_user_id])
    assigned_by = relationship("User", foreign_keys=[assigned_by_user_id])
    ecosystem = relationship("Ecosystem")
    
    class Config:
        from_attributes = True

class ReviewActivity(Base):
    """
    Audit log of all actions taken on a review.
    Tracks every view, comment, edit, approval, rejection, etc.
    """
    __tablename__ = "review_activities"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, index=True)
    review_id = Column(Integer, ForeignKey("agent_response_reviews.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Activity details
    activity_type = Column(String, nullable=False, index=True)  # viewed, commented, approved, rejected, edited, escalated, assigned
    activity_description = Column(Text, nullable=False)
    
    # Activity data (flexible JSON for different activity types)
    activity_data = Column(JSONB, nullable=True)  # e.g., {"old_value": "...", "new_value": "..."}
    
    # Timestamp
    created_at = Column(TIMESTAMP(timezone=True), default=utc_now, nullable=False, index=True)
    
    # Relationships
    review = relationship("AgentResponseReview", back_populates="activities")
    user = relationship("User")
    ecosystem = relationship("Ecosystem")
    
    class Config:
        from_attributes = True

# =============================================================================
# FILE STORAGE
# =============================================================================
# FileStorageProvider: S3/GCS/Azure/MinIO configuration per ecosystem
# FileRecord: Uploaded file metadata and storage references
# FileVersion: File version history
# FileProcessingJob: Async file processing pipeline jobs
# =============================================================================

class FileStorageProvider(Base):
    """Configuration for storage providers in each ecosystem."""
    __tablename__ = "file_storage_providers"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_name = Column(String, nullable=False)  # e.g., 'aws_s3', 'local', 'minio'
    provider_config = provider_config_column()  # Provider-specific configuration
    is_default = Column(Boolean, default=False, nullable=False)  # Whether this is the default provider
    is_public = Column(Boolean, default=False, nullable=False)  # Whether this provider is publicly accessible
    is_active = Column(Boolean, default=True, nullable=False)  # Whether this provider is active
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    files = relationship("FileRecord", back_populates="storage_provider")
    
    class Config:
        from_attributes = True

class FileRecord(Base):
    """Records of files stored in the system."""
    __tablename__ = "files"
    __table_args__ = (
        # Per-file visibility, mirroring Content's access_level enum.
        # ``inherit`` defers to the ecosystem-level default (today: any
        # ecosystem member can read; tomorrow: cascading config decides).
        # Tighter values let an agent / user mark a specific upload as
        # author-only (``private``), members-only (``members``), any
        # authenticated user (``authenticated``), or world-readable
        # (``public``). The column is metadata-only at upload time;
        # enforcement at the read/serve path is a follow-up — the value
        # the upload tool persists becomes the source of truth when
        # that wiring lands.
        CheckConstraint(
            "access_level IN ('inherit', 'private', 'members', 'authenticated', 'public')",
            name="ck_files_access_level",
        ),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    storage_provider_id = Column(Integer, ForeignKey("file_storage_providers.id"), nullable=False)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Optional agent association
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # Nullable for agent-generated files

    # Canonical key for multi-tenant storage
    canonical_key = Column(String, nullable=False, index=True)  # e.g., "eco/1/agent/5/2024/01/15/uuid_filename.ext"
    original_filename = Column(String, nullable=False)
    content_type = Column(String, nullable=False)
    size_bytes = Column(BigInteger, nullable=False)
    sha256_hash = Column(String(64), nullable=False, index=True)

    # LaborForge-specific metadata (lf_ prefix for system fields)
    lf_ecosystem_id = Column(Integer, nullable=False)
    lf_agent_id = Column(Integer, nullable=True)
    lf_user_id = Column(Integer, nullable=True)  # Nullable for agent-generated files
    lf_kind = Column(String, nullable=False)  # 'avatar', 'chat_attachment', 'newsletter', 'vector_source', 'generated', 'agent_screenshot'
    lf_source_url = Column(String, nullable=True)  # Original source URL if applicable
    lf_content_type_normalized = Column(String, nullable=False)  # Normalized content type
    lf_pii_tag = Column(Boolean, default=False, nullable=False)  # PII detection flag
    lf_legal_hold = Column(Boolean, default=False, nullable=False)  # Legal hold flag

    # Per-file visibility. See __table_args__ check constraint for valid
    # values. Default ``inherit`` keeps existing rows backwards-compatible:
    # they behave exactly as they did before this column existed (the
    # ecosystem boundary is still the only enforcement layer today).
    # Agent-saved files (e.g. screenshots via the ``save_image_to_storage``
    # tool) explicitly set ``private`` so when read-path enforcement lands,
    # they remain author-only by default — fail-closed for new agent
    # uploads even before the wiring catches up.
    access_level = Column(
        String(20),
        default='inherit',
        server_default='inherit',
        nullable=False,
    )
    
    # Provider-specific metadata
    provider_object_key = Column(String, nullable=False)  # Provider's object key
    provider_version_id = Column(String, nullable=True)  # Provider's version ID
    provider_etag = Column(String, nullable=True)  # Provider's ETag
    
    # Processing status
    processing_status = Column(String, default="uploaded", nullable=False)  # uploaded, extracted, vector_processed, failed
    processing_error = Column(Text, nullable=True)  # Error message if processing failed
    processing_metadata = Column(JSONB, nullable=True)  # Processing results and metadata
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Lifecycle (soft-delete + hard-purge audit). Mirror of Content's columns;
    # see Content for full semantics. `delete_file_by_key` and the
    # `sweep_orphan_files` beat task work on this column.
    deleted_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    deleted_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    deleted_reason = Column(String(200), nullable=True)
    purged_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    storage_provider = relationship("FileStorageProvider", back_populates="files")
    agent = relationship("Agent", foreign_keys=[agent_id])
    user = relationship("User", foreign_keys=[user_id])
    deleted_by_user = relationship("User", foreign_keys=[deleted_by_user_id])
    versions = relationship("FileVersion", back_populates="file")
    processing_jobs = relationship("FileProcessingJob", back_populates="file")
    
    class Config:
        from_attributes = True

class FileVersion(Base):
    """Version history for files."""
    __tablename__ = "file_versions"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    file_id = Column(
        Integer,
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_number = Column(Integer, nullable=False)
    provider_version_id = Column(String, nullable=True)  # Provider's version ID
    canonical_key = Column(String, nullable=False)  # Canonical key for this version
    provider_object_key = Column(String, nullable=False)  # Provider's object key for this version
    size_bytes = Column(BigInteger, nullable=False)
    sha256_hash = Column(String(64), nullable=False)
    content_type = Column(String, nullable=False)
    version_metadata = Column(JSONB, nullable=True)  # Version-specific metadata

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    file = relationship("FileRecord", back_populates="versions")
    
    class Config:
        from_attributes = True

class FileProcessingJob(Base):
    """Background processing jobs for files."""
    __tablename__ = "file_processing_jobs"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    file_id = Column(
        Integer,
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    pipeline_name = Column(String, nullable=False)  # 'extract', 'vector_embed', 'compress', etc.
    status = Column(String, default="queued", nullable=False)  # queued, running, completed, failed, retrying, timeout, cancelled
    progress = Column(Integer, default=0, nullable=False)  # Progress percentage (0-100)
    error_message = Column(Text, nullable=True)  # Error message if job failed
    job_metadata = Column(JSONB, nullable=True)  # Job-specific metadata
    
    # Job state management fields
    retry_count = Column(Integer, default=0, nullable=False)  # Number of retry attempts
    last_retry_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Last retry timestamp
    retry_after = Column(TIMESTAMP(timezone=True), nullable=True)  # When to retry next
    
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Idempotency key to prevent duplicate processing
    idempotency_key = Column(String, nullable=False, unique=True)  # e.g., "file_id_pipeline_name"
    
    # Relationships
    file = relationship("FileRecord", back_populates="processing_jobs")

    class Config:
        from_attributes = True

# =============================================================================
# EXTERNAL ASSET LOCALIZATION
# =============================================================================
# Maps external URLs (images, etc.) to locally stored assets.
# Enables deduplication: same URL across multiple content items = single download.
# ExternalAssetMapping: Tracks external -> local asset mappings
# ExternalAssetReference: Links content items to external assets they reference
# =============================================================================

class ExternalAssetMapping(Base):
    """
    Maps external URLs to locally stored assets.
    Enables deduplication: same URL across multiple content items = single download.
    """
    __tablename__ = "external_asset_mappings"
    __table_args__ = (
        Index('ix_external_asset_url_hash', 'url_hash'),
        Index('ix_external_asset_ecosystem', 'ecosystem_id'),
        Index('ix_external_asset_status', 'status'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Source tracking
    external_url = Column(String(2048), nullable=False)
    url_hash = Column(String(64), nullable=False)  # SHA-256 for fast lookup/dedup
    url_domain = Column(String(255), nullable=True)

    # Local storage reference
    local_file_id = Column(Integer, ForeignKey("files.id", ondelete="SET NULL"), nullable=True)

    # Status: pending, downloading, completed, failed, skipped
    status = Column(String(32), nullable=False, default="pending")
    failure_reason = Column(Text, nullable=True)
    retry_count = Column(Integer, default=0)

    # Metadata from download
    detected_content_type = Column(String(128), nullable=True)
    detected_size_bytes = Column(BigInteger, nullable=True)

    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    downloaded_at = Column(DateTime(timezone=True), nullable=True)
    last_retry_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="external_asset_mappings")
    local_file = relationship("FileRecord", foreign_keys=[local_file_id])
    references = relationship("ExternalAssetReference", back_populates="mapping", cascade="all, delete-orphan")

    class Config:
        from_attributes = True

class ExternalAssetReference(Base):
    """
    Links content items to external assets they reference.
    Enables: "which content uses this asset?" and "which assets does this content need?"
    """
    __tablename__ = "external_asset_references"
    __table_args__ = (
        Index('ix_ext_asset_ref_source', 'source_file_id'),
        Index('ix_ext_asset_ref_mapping', 'mapping_id'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_file_id = Column(Integer, ForeignKey("files.id", ondelete="CASCADE"), nullable=False)
    mapping_id = Column(Integer, ForeignKey("external_asset_mappings.id", ondelete="CASCADE"), nullable=False)

    # Context from content
    context_type = Column(String(32), nullable=True)  # 'markdown_image', 'html_img'
    alt_text = Column(String(500), nullable=True)
    position_in_content = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    source_file = relationship("FileRecord", foreign_keys=[source_file_id])
    mapping = relationship("ExternalAssetMapping", back_populates="references")

    class Config:
        from_attributes = True

# =============================================================================
# EMBED METADATA (oEmbed)
# =============================================================================
# Stores metadata for embedded content (YouTube, Twitter, Spotify, etc.)
# Fetched via oEmbed APIs for rich preview generation.
# =============================================================================

class EmbedMetadata(Base):
    """
    Stores oEmbed metadata for embedded content URLs.
    Enables rich previews for YouTube, Twitter, Spotify, etc. without iframe rendering.
    Deduplication: same URL across content = single metadata fetch.
    """
    __tablename__ = "embed_metadata"
    __table_args__ = (
        Index('ix_embed_url_hash', 'url_hash'),
        Index('ix_embed_ecosystem', 'ecosystem_id'),
        Index('ix_embed_provider', 'provider_name'),
        Index('ix_embed_status', 'status'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Source tracking
    external_url = Column(String(2048), nullable=False)
    url_hash = Column(String(64), nullable=False)  # SHA-256 for fast lookup/dedup
    url_domain = Column(String(255), nullable=True)

    # Provider identification
    provider_name = Column(String(64), nullable=True)  # youtube, twitter, spotify, vimeo, etc.
    provider_url = Column(String(512), nullable=True)

    # oEmbed response data
    embed_type = Column(String(32), nullable=True)  # video, rich, photo, link
    title = Column(String(500), nullable=True)
    author_name = Column(String(255), nullable=True)
    author_url = Column(String(512), nullable=True)
    thumbnail_url = Column(String(2048), nullable=True)
    thumbnail_width = Column(Integer, nullable=True)
    thumbnail_height = Column(Integer, nullable=True)

    # Media-specific metadata
    duration_seconds = Column(Integer, nullable=True)  # For video/audio
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)

    # Full oEmbed response (for provider-specific fields)
    oembed_response = Column(JSONB, nullable=True)

    # Status: pending, fetching, completed, failed, unsupported
    status = Column(String(32), nullable=False, default="pending")
    failure_reason = Column(Text, nullable=True)
    retry_count = Column(Integer, default=0)

    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    fetched_at = Column(DateTime(timezone=True), nullable=True)
    last_retry_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="embed_metadata")
    references = relationship("EmbedReference", back_populates="embed", cascade="all, delete-orphan")

    class Config:
        from_attributes = True

class EmbedReference(Base):
    """
    Links content files to embed metadata they reference.
    Enables: "which content uses this embed?" and "which embeds does this content have?"
    """
    __tablename__ = "embed_references"
    __table_args__ = (
        Index('ix_embed_ref_source', 'source_file_id'),
        Index('ix_embed_ref_metadata', 'metadata_id'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_file_id = Column(Integer, ForeignKey("files.id", ondelete="CASCADE"), nullable=False)
    metadata_id = Column(Integer, ForeignKey("embed_metadata.id", ondelete="CASCADE"), nullable=False)

    # Context from content
    context_type = Column(String(32), nullable=True)  # 'markdown_link', 'html_iframe', 'raw_url'
    position_in_content = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    source_file = relationship("FileRecord", foreign_keys=[source_file_id])
    embed = relationship("EmbedMetadata", back_populates="references")

    class Config:
        from_attributes = True

# =============================================================================
# CONTENT STRUCTURE (TOC / Headings)
# =============================================================================
# Stores extracted document structure for TOC generation and navigation.
# =============================================================================

class ContentStructure(Base):
    """
    Stores extracted document structure (headings, TOC) for a content file.
    Enables: table of contents, section navigation, heading-based RAG chunking.
    """
    __tablename__ = "content_structures"
    __table_args__ = (
        Index('ix_content_struct_file', 'file_id'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    file_id = Column(Integer, ForeignKey("files.id", ondelete="CASCADE"), nullable=False, unique=True)

    # Document stats
    word_count = Column(Integer, nullable=True)
    reading_time_minutes = Column(Integer, nullable=True)  # Calculated at ~200 WPM
    character_count = Column(Integer, nullable=True)
    paragraph_count = Column(Integer, nullable=True)
    sentence_count = Column(Integer, nullable=True)

    # Heading structure (hierarchical)
    # Format: [{"level": 1, "text": "Introduction", "position": 0, "id": "introduction"}, ...]
    headings = Column(JSONB, nullable=True)
    heading_count = Column(Integer, default=0)
    max_heading_depth = Column(Integer, default=0)  # Deepest heading level found

    # Link statistics
    internal_link_count = Column(Integer, default=0)
    external_link_count = Column(Integer, default=0)
    image_count = Column(Integer, default=0)

    # Content complexity (future: Flesch-Kincaid, etc.)
    complexity_metrics = Column(JSONB, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # Relationships
    file = relationship("FileRecord", foreign_keys=[file_id])

    class Config:
        from_attributes = True

# =============================================================================
# DOCUMENT DRAFTS
# =============================================================================
# Multi-pass document authoring system for iterative content creation.
# DocumentDraft: Main draft container with status tracking
# DocumentDraftSection: Individual sections with version history
# DocumentDraftSectionHistory: Version history for sections
# =============================================================================

class DocumentDraft(Base):
    """
    A document draft that can be iteratively created, revised, and published.

    Supports multi-pass authoring where agents can:
    - Create drafts with outline structure
    - Write/revise individual sections
    - Track version history
    - Export to final published document
    """
    __tablename__ = "document_drafts"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(500), nullable=False)
    slug = Column(String(200), nullable=False, index=True)
    document_type = Column(String(100))  # article, report, research_paper, guide
    target_audience = Column(String(200))
    status = Column(String(50), default="draft", nullable=False)  # draft, review, finalized, published
    current_version = Column(Integer, default=1, nullable=False)
    outline = Column(JSONB)  # Ordered section structure: [{"key": "intro", "title": "Introduction", "order": 0}]
    abstract = Column(Text)  # Optional abstract/summary

    # Authorship
    created_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    # Research project linkage
    project_id = Column(String(100), index=True, nullable=True)  # Links to research project in AgentMemory

    # Published output
    published_file_id = Column(Integer, ForeignKey("files.id"), nullable=True)
    published_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Metadata
    draft_metadata = Column(JSONB, default=dict)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    published_file = relationship("FileRecord", foreign_keys=[published_file_id])
    sections = relationship("DocumentDraftSection", back_populates="draft", cascade="all, delete-orphan")

    class Config:
        from_attributes = True

class DocumentDraftSection(Base):
    """
    An individual section within a document draft.

    Each section tracks its own version history and status,
    allowing agents to revise sections independently.
    """
    __tablename__ = "document_draft_sections"
    __table_args__ = (
        UniqueConstraint("draft_id", "section_key", name="uq_draft_section_key"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    draft_id = Column(Integer, ForeignKey("document_drafts.id", ondelete="CASCADE"), nullable=False, index=True)
    section_key = Column(String(100), nullable=False)  # intro, methodology, findings, etc.
    title = Column(String(500), nullable=False)
    order_index = Column(Integer, default=0, nullable=False)
    level = Column(Integer, default=1, nullable=False)  # Heading level (1 = ##, 2 = ###)

    # Content
    content = Column(Text)
    word_count = Column(Integer, default=0)

    # Status tracking
    status = Column(String(50), default="draft", nullable=False)  # draft, needs_revision, approved, complete
    current_version = Column(Integer, default=1, nullable=False)
    revision_notes = Column(Text)  # Notes about what needs revision

    # Metadata for images, citations, etc.
    section_metadata = Column(JSONB, default=dict)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    draft = relationship("DocumentDraft", back_populates="sections")
    history = relationship("DocumentDraftSectionHistory", back_populates="section", cascade="all, delete-orphan")

    class Config:
        from_attributes = True

class DocumentDraftSectionHistory(Base):
    """
    Version history for document draft sections.

    Stores previous versions of section content for rollback
    and change tracking.
    """
    __tablename__ = "document_draft_section_history"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    section_id = Column(Integer, ForeignKey("document_draft_sections.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    content = Column(Text)
    word_count = Column(Integer, default=0)

    # Change tracking
    change_type = Column(String(50), nullable=False)  # created, updated, revised, rollback
    change_summary = Column(Text)  # Brief description of changes
    edited_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    edited_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    section = relationship("DocumentDraftSection", back_populates="history")
    edited_by_agent = relationship("Agent", foreign_keys=[edited_by_agent_id])
    edited_by_user = relationship("User", foreign_keys=[edited_by_user_id])

    class Config:
        from_attributes = True

# =============================================================================
# COMMUNICATION PROVIDERS
# =============================================================================
# EmailProvider: SMTP/Sendgrid/SES configuration per ecosystem
# PhoneProvider: Twilio/Vonage voice and SMS configuration
# PhoneNumberBinding: Phone numbers assigned to agents
# PhoneSession: Active phone call sessions
# PhoneMessage: SMS/voice message records
# =============================================================================

class EmailProvider(Base):
    """Configuration for email providers in each ecosystem."""
    __tablename__ = "email_providers"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_name = Column(String, nullable=False)  # e.g., 'smtp', 'sendgrid', 'aws_ses'
    display_name = Column(String(100), nullable=True)
    provider_config = provider_config_column()  # Provider-specific configuration (sensitive values encrypted at the secrets layer)

    # Link to connected OAuth account for first-class OAuth-backed providers
    connected_account_id = Column(Integer, ForeignKey("connected_accounts.id", ondelete="SET NULL"), nullable=True)
    is_default = Column(Boolean, default=False, nullable=False)  # Whether this is the default provider
    is_active = Column(Boolean, default=True, nullable=False)  # Whether this provider is active
    daily_limit = Column(Integer, nullable=True)  # Optional daily sending limit
    daily_sent_count = Column(Integer, default=0, nullable=False)  # Track daily sends
    last_reset_date = Column(Date, nullable=True)  # For resetting daily counts
    
    # Inbound email support (v0.21.2)
    supports_inbound = Column(Boolean, default=False, nullable=False)  # Whether provider can receive emails
    inbound_config = Column(JSONB, nullable=True)  # Inbound-specific configuration
    # {
    #   "method": "webhook" | "imap",
    #   "webhook_path": "/api/webhooks/email/1/sendgrid",
    #   "imap_host": "imap.gmail.com",
    #   "imap_port": 993,
    #   "imap_username": "inbox@domain.com",
    #   "imap_password": "encrypted",
    #   "polling_interval": 60,
    #   "last_poll_at": "2025-10-18T10:30:00Z"
    # }

    # OAuth status tracking for first-class OAuth-backed mail providers
    oauth_status = Column(String(30), default="needs_auth", nullable=False)  # needs_auth, authenticated, expired, revoked
    oauth_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    oauth_connected_at = Column(TIMESTAMP(timezone=True), nullable=True)
    oauth_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    oauth_scopes = Column(JSONB, default=[], nullable=False)

    # Connection-verification tracking for non-OAuth providers
    # (IMAP / SMTP / app-password setups, SendGrid / Postmark API
    # keys, anything where the auth surface isn't OAuth). The seeder
    # creates rows with verification_status="unverified"; an operator
    # action runs the IMAP LOGIN / SMTP test and transitions the row
    # to "verified" on success or "failed" on error (capturing the
    # error string in verification_error).
    #
    # OAuth-backed providers track their state in ``oauth_status``
    # instead; ``verification_status`` is the parallel field for
    # everything else. The notification service uses both: one
    # fires for OAuth-needed providers, the other for
    # verification-needed providers. They're mutually exclusive in
    # practice (an OAuth provider's verification is its OAuth flow;
    # a non-OAuth provider has no OAuth flow to start).
    verification_status = Column(String(30), default="unverified", nullable=False)  # unverified, verified, failed
    verification_error = Column(Text, nullable=True)
    verification_last_checked_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Capabilities detected from provider implementation
    capabilities = Column(JSONB, default={}, nullable=False)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="email_providers")
    oauth_user = relationship("User", foreign_keys=[oauth_user_id])
    connected_account = relationship("ConnectedAccount", foreign_keys=[connected_account_id], back_populates="email_providers")
    integration_watches = relationship(
        "IntegrationWatch",
        primaryjoin="and_(EmailProvider.id==foreign(IntegrationWatch.provider_id), "
        "IntegrationWatch.provider_type=='email', IntegrationWatch.provider_name==EmailProvider.provider_name)",
        viewonly=True,
    )

    @property
    def credential_key_prefix(self) -> str:
        """Get the credential key prefix for this provider's OAuth tokens."""
        return f"oauth:{self.provider_name}:provider_{self.id}"

    class Config:
        from_attributes = True


class ProviderKeyPool(Base):
    """A donated provider API key, available as deterministic fallback for one
    ecosystem (platform = ecosystem 1).

    See docs/architecture/DONATED_KEY_POOL.md. The key itself is **never** stored
    here — only a pointer (secret_namespace / secret_identifier) into
    UnifiedCredentialService, where it lives encrypted at rest. This table holds
    rotation state + non-secret metadata so failover is a pure DB decision (no
    LLM, no plaintext key on the selection query).
    """
    __tablename__ = "provider_key_pool"
    __table_args__ = (
        UniqueConstraint(
            "ecosystem_id", "provider", "secret_identifier",
            name="uq_provider_key_pool_ref",
        ),
        Index("ix_provider_key_pool_lookup", "ecosystem_id", "provider", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String(50), nullable=False, index=True)  # e.g. "openrouter"

    # Pointer to the encrypted key in UnifiedCredentialService — NOT the key.
    secret_namespace = Column(String(100), nullable=False)
    secret_identifier = Column(String(255), nullable=False)

    # Rotation state: untested -> active -> (exhausted|auth_failed); revoked is terminal.
    status = Column(String(20), nullable=False, default="untested", server_default="untested")
    priority = Column(Integer, nullable=False, default=100, server_default="100")  # lower = tried first
    balance_usd = Column(Numeric(12, 4), nullable=True)  # last health-check reading

    donor_label = Column(String(120), nullable=True)  # optional attribution; "anon" by default
    last_checked_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_used_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    class Config:
        from_attributes = True


class ProviderKeyRotationEvent(Base):
    """Audit trail for deterministic key rotations — every failover/recovery is
    a logged, inspectable DB event (no LLM involved)."""
    __tablename__ = "provider_key_rotation_events"
    __table_args__ = (
        Index("ix_provider_key_rotation_scope", "ecosystem_id", "provider", "rotated_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String(50), nullable=False)
    from_ref = Column(String(255), nullable=True)  # secret_identifier or "primary"
    to_ref = Column(String(255), nullable=True)
    reason = Column(String(40), nullable=False)  # auth_failure_401 | credit_exhaustion_402 | recovered | manual
    detail = Column(Text, nullable=True)
    rotated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    class Config:
        from_attributes = True

# Phone Provider Models (Voice + SMS transport; STT/TTS handled by voice providers)
class PhoneProvider(Base):
    """Configuration for phone/communications providers in each ecosystem."""
    __tablename__ = "phone_providers"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_name = Column(String, nullable=False)  # e.g., 'twilio'

    # Non-secret configuration only (secrets live in ecosystem_secrets via UnifiedCredentialService)
    provider_config = provider_config_column()

    is_default = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    # Channel toggles for future extensibility (voice, sms, mms, whatsapp, etc.)
    channels_enabled = Column(JSONB, nullable=False, default={"voice": False, "sms": False})

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="phone_providers")
    number_bindings = relationship("PhoneNumberBinding", back_populates="provider")
    sessions = relationship("PhoneSession", back_populates="provider")
    messages = relationship("PhoneMessage", back_populates="provider")

    class Config:
        from_attributes = True

class PhoneNumberBinding(Base):
    """
    Routes inbound calls/SMS for a specific phone number to an ecosystem or agent.
    The number can be used for one ecosystem or one agent (globally unique within the platform).
    """
    __tablename__ = "phone_number_bindings"
    __table_args__ = (
        UniqueConstraint("phone_number_e164", name="uq_phone_number_bindings_phone_number_e164"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_id = Column(Integer, ForeignKey("phone_providers.id"), nullable=False, index=True)

    phone_number_e164 = Column(String(32), nullable=False, index=True)

    binding_type = Column(String(20), nullable=False)  # 'ecosystem' | 'agent'
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)

    inbound_voice_mode = Column(String(30), default="realtime_stream", nullable=False)  # realtime_stream | ivr_stream
    inbound_sms_mode = Column(String(30), default="agent", nullable=False)  # agent | keyword_router
    routing_config = Column(JSONB, default={}, nullable=False)

    is_active = Column(Boolean, default=True, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="phone_number_bindings")
    provider = relationship("PhoneProvider", foreign_keys=[provider_id], back_populates="number_bindings")
    agent = relationship("Agent", foreign_keys=[agent_id])
    sessions = relationship("PhoneSession", back_populates="binding")

    class Config:
        from_attributes = True

class PhoneSession(Base):
    """Tracks a phone call session (primarily voice calls via a provider like Twilio)."""
    __tablename__ = "phone_sessions"
    __table_args__ = (
        UniqueConstraint("provider_call_id", name="uq_phone_sessions_provider_call_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_id = Column(Integer, ForeignKey("phone_providers.id"), nullable=False, index=True)
    binding_id = Column(Integer, ForeignKey("phone_number_bindings.id"), nullable=True, index=True)

    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True, index=True)

    direction = Column(String(20), nullable=False)  # inbound | outbound
    from_number_e164 = Column(String(32), nullable=True, index=True)
    to_number_e164 = Column(String(32), nullable=True, index=True)

    provider_call_id = Column(String(128), nullable=False)  # e.g., Twilio CallSid
    provider_stream_id = Column(String(128), nullable=True)  # e.g., Twilio Stream SID

    status = Column(String(50), default="created", nullable=False)
    session_metadata = Column(JSONB, default={}, nullable=False)

    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    ended_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="phone_sessions")
    provider = relationship("PhoneProvider", foreign_keys=[provider_id], back_populates="sessions")
    binding = relationship("PhoneNumberBinding", foreign_keys=[binding_id], back_populates="sessions")
    agent = relationship("Agent", foreign_keys=[agent_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])

    class Config:
        from_attributes = True

class PhoneMessage(Base):
    """Tracks an SMS/MMS/WhatsApp message transaction for a phone provider (SMS first)."""
    __tablename__ = "phone_messages"
    __table_args__ = (
        UniqueConstraint("provider_message_id", name="uq_phone_messages_provider_message_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_id = Column(Integer, ForeignKey("phone_providers.id"), nullable=False, index=True)
    binding_id = Column(Integer, ForeignKey("phone_number_bindings.id"), nullable=True, index=True)

    direction = Column(String(20), nullable=False)  # inbound | outbound
    from_number_e164 = Column(String(32), nullable=True, index=True)
    to_number_e164 = Column(String(32), nullable=True, index=True)

    body = Column(Text, nullable=True)
    provider_message_id = Column(String(128), nullable=True)  # Twilio MessageSid (may be null before send)
    status = Column(String(50), default="created", nullable=False)
    message_metadata = Column(JSONB, default={}, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="phone_messages")
    provider = relationship("PhoneProvider", foreign_keys=[provider_id], back_populates="messages")
    binding = relationship("PhoneNumberBinding", foreign_keys=[binding_id])

# =============================================================================
# LIVEKIT VOICE SESSIONS
# =============================================================================
# VoiceSession: Tracks LiveKit-based voice chat sessions
# =============================================================================

class VoiceSession(Base):
    """
    Tracks a LiveKit-based voice chat session.

    Sessions are created when a user initiates voice chat with an agent.
    The room naming convention encodes multi-tenant context:
        {ecosystem_slug}:{agent_slug}:{session_id}

    Lifecycle:
        1. created - Session record created, token generated
        2. active - Participant connected to LiveKit room
        3. ended - Session completed normally
        4. failed - Session terminated due to error
        5. expired - Session timed out without connection
    """
    __tablename__ = "voice_sessions"
    __table_args__ = (
        UniqueConstraint("session_id", name="uq_voice_sessions_session_id"),
        Index("idx_voice_sessions_room", "room_name"),
        Index("idx_voice_sessions_agent", "agent_id", "status"),
        Index("idx_voice_sessions_user", "user_id", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), nullable=False, unique=True, index=True)
    room_name = Column(String(256), nullable=False, index=True)

    # Context
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True)

    # Status
    status = Column(String(32), default="created", nullable=False)
    # created, active, ended, failed, expired

    # Timestamps
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    ended_at = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_seconds = Column(Integer, nullable=True)

    # Session metadata (named session_metadata to avoid SQLAlchemy reserved 'metadata' attribute)
    session_metadata = Column(JSONB, default={}, nullable=False)
    # {
    #   "stt_plugin": "deepgram",
    #   "tts_plugin": "elevenlabs",
    #   "participant_name": "John Doe",
    #   "client_info": { "browser": "Chrome", "os": "Windows" }
    # }

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    user = relationship("User", foreign_keys=[user_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])

    def __repr__(self):
        return f"<VoiceSession(id={self.id}, session_id='{self.session_id}', status='{self.status}')>"

    class Config:
        from_attributes = True

# =============================================================================
# CONNECTED ACCOUNTS (OAuth)
# =============================================================================
# ConnectedAccount: OAuth-connected external accounts (Google, Microsoft, etc.)
# =============================================================================

class ConnectedAccount(Base):
    """
    OAuth-connected external accounts for calendar, email, and other integrations.

    Stores OAuth tokens and account metadata for services like Google, Microsoft, etc.
    Multiple services can share a single connected account (e.g., Gmail + Calendar).
    """
    __tablename__ = "connected_accounts"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "provider_type", "account_email", name="uq_connected_account_email"),
        Index("idx_connected_accounts_ecosystem", "ecosystem_id", "is_active"),
        Index("idx_connected_accounts_provider", "provider_type", "is_active"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Provider identification
    provider_type = Column(String(50), nullable=False)  # google, microsoft, apple
    account_email = Column(String(255), nullable=False)
    account_name = Column(String(255), nullable=True)
    account_id_external = Column(String(255), nullable=True)  # Provider's user ID
    account_photo_url = Column(String(500), nullable=True)

    # OAuth scope management
    granted_scopes = Column(JSONB, nullable=False, default=list)  # Scopes granted by user
    enabled_services = Column(JSONB, nullable=False, default=list)  # Services using this account

    # Status
    is_active = Column(Boolean, default=True, nullable=False)
    last_used_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Token management
    token_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    token_refresh_error = Column(String(500), nullable=True)
    last_refresh_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Additional metadata
    connection_metadata = Column(JSONB, nullable=False, default=dict)

    # Agent ownership (for agent identity accounts)
    owner_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)

    # Audit
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    owner_agent = relationship("Agent", foreign_keys=[owner_agent_id], back_populates="owned_accounts")
    email_providers = relationship("EmailProvider", back_populates="connected_account")
    calendar_providers = relationship("CalendarProvider", back_populates="connected_account")
    agent_bindings = relationship("AgentExternalAccount", back_populates="connected_account", cascade="all, delete-orphan")
    integration_watches = relationship("IntegrationWatch", back_populates="connected_account")

# =============================================================================
# AGENT EXTERNAL ACCOUNTS (Multi-Account OAuth Support)
# =============================================================================
# AgentExternalAccount: Links agents to external accounts with relationship types
# MCPServerOAuthConnection: Multiple OAuth connections per MCP server instance
# =============================================================================

class AgentExternalAccount(Base):
    """
    Links agents to external accounts with relationship type and permissions.

    Supports two relationship types:
    1. "identity" - Agent owns this account (e.g., buddy@laborforge.io is Buddy's own email)
    2. "delegated" - Agent has delegated access to human's account (e.g., Eric's personal Gmail)

    This enables agents to:
    - Have their own identity accounts (email, calendar, etc.)
    - Access human accounts with specific permissions
    - Use multiple accounts per service (work vs personal)
    """
    __tablename__ = "agent_external_accounts"
    __table_args__ = (
        UniqueConstraint('agent_id', 'connected_account_id', name='uq_agent_external_account'),
        UniqueConstraint('agent_id', 'account_alias', name='uq_agent_external_account_alias'),
        # Column was renamed enabled → is_active in chunk 5; keep the index
        # names (DB identifiers) but point them at the new column.
        Index("idx_agent_external_accounts_agent", "agent_id", "is_active"),
        Index("idx_agent_external_accounts_type", "relationship_type", "is_active"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    connected_account_id = Column(Integer, ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False, index=True)

    # Relationship configuration
    relationship_type = Column(String(20), nullable=False)  # "identity" | "delegated"
    account_alias = Column(String(100), nullable=True)  # e.g., "eric-personal", "work-calendar"

    # Permissions for delegated access (ignored for identity accounts)
    # Schema: {"calendar": {"can_read": true, "can_write": true}, "email": {"can_read": true, "can_send": false}}
    permissions = Column(JSONB, nullable=False, default=dict)

    # Status
    is_primary = Column(Boolean, default=False, nullable=False)  # Primary account for this agent
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")

    # Audit
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id], back_populates="external_accounts")
    connected_account = relationship("ConnectedAccount", foreign_keys=[connected_account_id], back_populates="agent_bindings")

# =============================================================================
# GENERALIZED WATCH / SUBSCRIPTION PLATFORM
# =============================================================================
# IntegrationWatch: Durable watch registrations for external or internal resources
# IntegrationWatchDelivery: Routes normalized events into workflows, agents, or services
# InboundEvent: Durable normalized event envelope with dedupe and processing state
# =============================================================================

class IntegrationWatch(Base):
    """
    Durable watch registration for an external or internal resource.

    A watch sits between provider-specific ingress and LaborForge execution paths.
    It can represent push subscriptions, polling cursors, or hybrid setups with
    push-preferred delivery and polling fallback.
    """
    __tablename__ = "integration_watches"
    __table_args__ = (
        UniqueConstraint(
            "ecosystem_id",
            "provider_type",
            "provider_name",
            "provider_id",
            "resource_type",
            "resource_id",
            name="uq_integration_watch_resource",
        ),
        Index("idx_integration_watches_status", "ecosystem_id", "status", "next_sync_at"),
        Index("idx_integration_watches_provider", "provider_type", "provider_name", "provider_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    connected_account_id = Column(Integer, ForeignKey("connected_accounts.id", ondelete="SET NULL"), nullable=True, index=True)

    provider_type = Column(String(50), nullable=False)  # email, calendar, communication, mcp, internal
    provider_name = Column(String(100), nullable=False)
    provider_id = Column(Integer, nullable=True, index=True)

    resource_type = Column(String(100), nullable=False)  # mailbox, calendar, channel, dashboard_snapshot
    resource_id = Column(String(255), nullable=False)
    display_name = Column(String(255), nullable=True)

    event_types = Column(JSONB, default=list, nullable=False)

    mode = Column(String(20), default="poll", nullable=False)  # push, poll, hybrid
    status = Column(String(30), default="configured", nullable=False)  # cataloged, configured, connected, watching, degraded, paused, expired
    is_active = Column(Boolean, default=True, nullable=False)

    watch_config = Column(JSONB, default=dict, nullable=False)
    routing_config = Column(JSONB, default=dict, nullable=False)
    cursor_state = Column(JSONB, default=dict, nullable=False)
    failure_state = Column(JSONB, default=dict, nullable=False)

    external_watch_id = Column(String(255), nullable=True)
    last_error = Column(Text, nullable=True)
    last_event_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_polled_at = Column(TIMESTAMP(timezone=True), nullable=True)
    next_sync_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_renewed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    lease_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="integration_watches")
    connected_account = relationship("ConnectedAccount", foreign_keys=[connected_account_id], back_populates="integration_watches")
    deliveries = relationship("IntegrationWatchDelivery", back_populates="watch", cascade="all, delete-orphan")
    inbound_events = relationship("InboundEvent", back_populates="watch", cascade="all, delete-orphan")


class IntegrationWatchDelivery(Base):
    """Delivery target for a watch event."""
    __tablename__ = "integration_watch_deliveries"
    __table_args__ = (
        Index("idx_integration_watch_deliveries_watch", "watch_id", "is_active"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    watch_id = Column(Integer, ForeignKey("integration_watches.id", ondelete="CASCADE"), nullable=False, index=True)

    delivery_type = Column(String(30), nullable=False)  # service, workflow, agent, notification
    target_service = Column(String(100), nullable=True)
    target_workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="SET NULL"), nullable=True, index=True)
    target_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    delivery_config = Column(JSONB, default=dict, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    watch = relationship("IntegrationWatch", back_populates="deliveries")
    target_workflow = relationship("LangGraphWorkflow", foreign_keys=[target_workflow_id])
    target_agent = relationship("Agent", foreign_keys=[target_agent_id])


class InboundEvent(Base):
    """
    Durable normalized event envelope used for dedupe, replay, and audit.
    """
    __tablename__ = "inbound_events"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "dedupe_key", name="uq_inbound_events_dedupe"),
        Index("idx_inbound_events_status", "ecosystem_id", "processing_status", "received_at"),
        Index("idx_inbound_events_watch", "watch_id", "received_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    watch_id = Column(Integer, ForeignKey("integration_watches.id", ondelete="SET NULL"), nullable=True, index=True)
    connected_account_id = Column(Integer, ForeignKey("connected_accounts.id", ondelete="SET NULL"), nullable=True, index=True)

    provider_type = Column(String(50), nullable=False)
    provider_name = Column(String(100), nullable=False)
    provider_id = Column(Integer, nullable=True, index=True)

    event_type = Column(String(100), nullable=False)
    resource_type = Column(String(100), nullable=False)
    resource_id = Column(String(255), nullable=True)
    delivery_mode = Column(String(20), nullable=True)  # push, poll, hybrid
    dedupe_key = Column(String(255), nullable=True)

    raw_payload = Column(JSONB, default=dict, nullable=False)
    normalized_payload = Column(JSONB, default=dict, nullable=False)

    processing_status = Column(String(30), default="pending", nullable=False)  # pending, processing, dispatched, completed, failed, duplicate
    processed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    processing_result = Column(JSONB, default=dict, nullable=False)
    error_message = Column(Text, nullable=True)

    received_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="inbound_events")
    watch = relationship("IntegrationWatch", foreign_keys=[watch_id], back_populates="inbound_events")
    connected_account = relationship("ConnectedAccount", foreign_keys=[connected_account_id])

# =============================================================================
# CALENDAR & PROJECT MANAGEMENT PROVIDERS
# =============================================================================
# CalendarProvider: Calendar integration config (Google Calendar, Outlook, etc.)
# ProjectProvider: Project management integration (Linear, Jira, Trello, etc.)
# =============================================================================

class CalendarProvider(Base):
    """
    Configuration for calendar providers.

    Supports two modes:
    1. Ecosystem-level (agent_id=NULL): Shared OAuth connection for all agents in ecosystem
    2. Agent-specific (agent_id set): Agent's own OAuth connection

    OAuth tokens stored in EcosystemSecret via UnifiedCredentialService.
    Pattern: oauth:calendar:{provider_name}:access_token (ecosystem-level)
    Pattern: oauth:calendar:{provider_name}:agent:{agent_id}:access_token (agent-specific)
    """
    __tablename__ = "calendar_providers"
    __table_args__ = (
        # Unique per ecosystem+provider+agent combination (NULL agent_id = ecosystem-level)
        UniqueConstraint("ecosystem_id", "provider_name", "agent_id", name="uq_calendar_provider_ecosystem_agent"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Optional: If set, this is an agent-specific provider (agent's own OAuth connection)
    # If NULL, this is an ecosystem-level provider (shared across agents)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True)

    provider_name = Column(String(50), nullable=False)  # google_calendar, microsoft_outlook, apple_calendar
    display_name = Column(String(100), nullable=True)

    # Non-secret configuration (secrets live in ecosystem_secrets via UnifiedCredentialService)
    provider_config = provider_config_column()

    # Link to connected OAuth account (optional - can use direct OAuth fields instead)
    connected_account_id = Column(Integer, ForeignKey("connected_accounts.id", ondelete="SET NULL"), nullable=True)
    # {
    #   "default_calendar_id": "primary",
    #   "sync_interval_minutes": 15,
    #   "include_private_events": false,
    #   "timezone": "America/New_York"
    # }

    is_default = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    # OAuth status tracking
    oauth_status = Column(String(30), default="needs_auth", nullable=False)  # needs_auth, authenticated, expired, revoked
    oauth_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # User who connected the account
    oauth_connected_at = Column(TIMESTAMP(timezone=True), nullable=True)
    oauth_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When access token expires
    oauth_scopes = Column(JSONB, default=[], nullable=False)  # Granted OAuth scopes

    # Capabilities detected from provider
    capabilities = Column(JSONB, default={}, nullable=False)
    # {
    #   "supports_recurring": true,
    #   "supports_attendees": true,
    #   "supports_reminders": true,
    #   "supports_attachments": false,
    #   "supports_free_busy": true
    # }

    # Calendar sync configuration (from original migration)
    default_calendar_id = Column(String(255), nullable=True)
    calendar_timezone = Column(String(50), nullable=True)
    sync_enabled = Column(Boolean, default=False, nullable=False)
    last_sync_at = Column(TIMESTAMP(timezone=True), nullable=True)
    sync_error = Column(String(500), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="calendar_providers")
    oauth_user = relationship("User", foreign_keys=[oauth_user_id])
    agent = relationship("Agent", foreign_keys=[agent_id], backref="calendar_providers")
    connected_account = relationship("ConnectedAccount", foreign_keys=[connected_account_id], back_populates="calendar_providers")

    @property
    def is_agent_specific(self) -> bool:
        """True if this provider is agent-specific (not ecosystem-level)."""
        return self.agent_id is not None

    @property
    def credential_key_prefix(self) -> str:
        """Get the credential key prefix for this provider's OAuth tokens."""
        if self.agent_id:
            return f"oauth:calendar:{self.provider_name}:agent:{self.agent_id}"
        return f"oauth:calendar:{self.provider_name}"

    class Config:
        from_attributes = True

class ProjectProvider(Base):
    """
    Configuration for project management providers.

    Supports two modes:
    1. Ecosystem-level (agent_id=NULL): Shared OAuth connection for all agents in ecosystem
    2. Agent-specific (agent_id set): Agent's own OAuth connection

    OAuth tokens stored in EcosystemSecret via UnifiedCredentialService.
    Pattern: oauth:project:{provider_name}:access_token (ecosystem-level)
    Pattern: oauth:project:{provider_name}:agent:{agent_id}:access_token (agent-specific)
    """
    __tablename__ = "project_providers"
    __table_args__ = (
        # Unique per ecosystem+provider+agent combination (NULL agent_id = ecosystem-level)
        UniqueConstraint("ecosystem_id", "provider_name", "agent_id", name="uq_project_provider_ecosystem_agent"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Optional: If set, this is an agent-specific provider (agent's own OAuth connection)
    # If NULL, this is an ecosystem-level provider (shared across agents)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True)

    provider_name = Column(String(50), nullable=False)  # linear, jira, trello, asana, github_issues, gitlab_issues

    # Non-secret configuration (secrets live in ecosystem_secrets via UnifiedCredentialService)
    provider_config = provider_config_column()
    # {
    #   "workspace_id": "abc123",
    #   "default_project_id": "proj_xyz",
    #   "default_team_id": "team_123",
    #   "sync_interval_minutes": 5,
    #   "issue_type_mapping": {"bug": "Bug", "feature": "Feature"}
    # }

    is_default = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    # OAuth status tracking
    oauth_status = Column(String(30), default="needs_auth", nullable=False)  # needs_auth, authenticated, expired, revoked
    oauth_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # User who connected the account
    oauth_connected_at = Column(TIMESTAMP(timezone=True), nullable=True)
    oauth_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    oauth_scopes = Column(JSONB, default=[], nullable=False)

    # Capabilities detected from provider
    capabilities = Column(JSONB, default={}, nullable=False)
    # {
    #   "supports_subtasks": true,
    #   "supports_labels": true,
    #   "supports_priorities": true,
    #   "supports_assignees": true,
    #   "supports_due_dates": true,
    #   "supports_time_tracking": false,
    #   "supports_custom_fields": true
    # }

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="project_providers")
    oauth_user = relationship("User", foreign_keys=[oauth_user_id])
    agent = relationship("Agent", foreign_keys=[agent_id], backref="project_providers")

    @property
    def is_agent_specific(self) -> bool:
        """True if this provider is agent-specific (not ecosystem-level)."""
        return self.agent_id is not None

    @property
    def credential_key_prefix(self) -> str:
        """Get the credential key prefix for this provider's OAuth tokens."""
        if self.agent_id:
            return f"oauth:project:{self.provider_name}:agent:{self.agent_id}"
        return f"oauth:project:{self.provider_name}"

    class Config:
        from_attributes = True

class CommunicationProvider(Base):
    """
    Configuration for communication/messaging providers (Slack, Discord, Teams, etc.).

    Supports both ecosystem-level and agent-specific connections.
    Agent-specific providers allow individual agents to have their own OAuth tokens.
    """
    __tablename__ = "communication_providers"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)  # null = ecosystem-level

    provider_name = Column(String, nullable=False)  # e.g., 'slack', 'discord', 'teams', 'telegram'
    provider_config = provider_config_column()
    # {
    #   "workspace_id": "T12345",
    #   "workspace_name": "Company Workspace",
    #   "bot_user_id": "U12345",
    #   "default_channel_id": "C12345"
    # }

    is_default = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    # OAuth status tracking
    oauth_status = Column(String(30), default="needs_auth", nullable=False)  # needs_auth, connected, expired, revoked
    oauth_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    oauth_connected_at = Column(TIMESTAMP(timezone=True), nullable=True)
    oauth_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    oauth_scopes = Column(JSONB, default=[], nullable=False)

    # Capabilities detected from provider
    capabilities = Column(JSONB, default={}, nullable=False)
    # {
    #   "supports_threads": true,
    #   "supports_reactions": true,
    #   "supports_files": true,
    #   "supports_mentions": true,
    #   "supports_dms": true,
    #   "max_message_length": 40000
    # }

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    oauth_user = relationship("User", foreign_keys=[oauth_user_id])
    agent = relationship("Agent", foreign_keys=[agent_id])

    @property
    def is_agent_specific(self) -> bool:
        """True if this provider is agent-specific (not ecosystem-level)."""
        return self.agent_id is not None

    @property
    def credential_key_prefix(self) -> str:
        """Get the credential key prefix for this provider's OAuth tokens."""
        if self.agent_id:
            return f"oauth:communication:{self.provider_name}:agent:{self.agent_id}"
        return f"oauth:communication:{self.provider_name}"

    class Config:
        from_attributes = True

# =============================================================================
# AGENT INTEGRATION BINDINGS
# =============================================================================
# Base mixin and binding classes for agent-to-resource access control.
#
# Architecture:
# - Provider models (CalendarProvider, ProjectProvider, EmailProvider, etc.) = ecosystem-level OR agent-specific connections
# - Binding models = agent-level access control to specific resources with granular permissions
# - Resolution: Each binding can specify provider_override_id for agent-specific OAuth
# - BindingRegistry = dynamic discovery of all binding types for prompt generation
#
# Binding Types (all registered with BindingRegistry):
# - AgentCalendarBinding: Calendars (Google Calendar, Outlook, etc.)
# - AgentProjectBinding: Project management (Linear, Jira, GitHub Issues, etc.)
# - AgentEmailBinding: Email inboxes (Gmail, Outlook, SMTP, etc.)
# - AgentStorageBinding: File storage (S3, GCS, Azure Blob, etc.)
# - AgentCommunicationBinding: Messaging (Slack, Discord, Teams, etc.)
# =============================================================================

class BindingRegistry:
    """
    Registry for all agent binding types.

    Enables dynamic discovery and iteration over binding types
    for prompt generation and API endpoints.
    """
    _bindings: dict = {}

    @classmethod
    def register(cls, binding_class):
        """Register a binding class with metadata."""
        binding_type = binding_class.get_binding_type()
        cls._bindings[binding_type] = binding_class
        return binding_class

    @classmethod
    def get_all(cls) -> dict:
        """Returns all registered binding classes."""
        return cls._bindings.copy()

    @classmethod
    def get(cls, binding_type: str):
        """Get a specific binding class by type."""
        return cls._bindings.get(binding_type)

    @classmethod
    def get_for_job(cls, job_slug: str):
        """Get binding class that corresponds to a job slug."""
        for binding_class in cls._bindings.values():
            if binding_class._required_job_slug == job_slug:
                return binding_class
        return None

    @classmethod
    def get_binding_types(cls) -> list:
        """Get list of all registered binding type names."""
        return list(cls._bindings.keys())

class AgentBindingMixin:
    """
    Base mixin for all agent-to-resource bindings.

    Provides common fields for:
    - Agent association
    - Primary designation
    - Extensible configuration
    - Timestamps
    - Base permissions (can_read, can_delete)

    Subclasses MUST define:
    - _provider_id_column: str - The column name for the provider FK
    - _provider_model: str - The provider model name (e.g., "CalendarProvider")
    - _required_job_slug: str - The job slug required for this binding (e.g., "core-calendar")
    - _prompt_section_title: str - Title for the prompt section (e.g., "Calendar Access")
    - _prompt_instructions: str - Instructions for using this integration
    - _resource_display_field: str - Field to use for display name (e.g., "calendar_name")
    - _resource_id_field: str - Field for the resource identifier (e.g., "calendar_id")

    Subclasses should add:
    - Provider FK (e.g., calendar_provider_id)
    - Provider override FK
    - Resource identifier (e.g., calendar_id, project_id, mailbox_id)
    - Resource-specific permissions
    """

    # Metadata for registry - subclasses MUST override these
    _provider_id_column: str = None  # e.g., "calendar_provider_id"
    _provider_model: str = None  # e.g., "CalendarProvider"
    _required_job_slug: str = None  # e.g., "core-calendar"
    _prompt_section_title: str = None  # e.g., "Calendar Access"
    _prompt_instructions: str = None  # e.g., "Use calendar tools to check schedules..."
    _resource_display_field: str = None  # e.g., "calendar_name"
    _resource_id_field: str = None  # e.g., "calendar_id"
    _requires_oauth: bool = True  # Whether provider needs oauth_status == 'connected'

    # Common base permissions
    can_read = Column(Boolean, default=True, nullable=False)
    can_delete = Column(Boolean, default=False, nullable=False)

    # Primary designation
    is_primary = Column(Boolean, default=False, nullable=False)

    # Extensible configuration
    binding_config = Column(JSONB, default={}, nullable=False)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    @property
    def effective_provider_id(self):
        """Returns the provider_override_id if set, otherwise the primary provider_id."""
        override = getattr(self, 'provider_override_id', None)
        return override if override else getattr(self, self._provider_id_column, None)

    @classmethod
    def get_binding_type(cls) -> str:
        """Returns the binding type identifier for this class."""
        return cls.__tablename__.replace('agent_', '').replace('_bindings', '')

    @classmethod
    def get_metadata(cls) -> dict:
        """Returns all metadata for this binding type."""
        return {
            "binding_type": cls.get_binding_type(),
            "provider_id_column": cls._provider_id_column,
            "provider_model": cls._provider_model,
            "required_job_slug": cls._required_job_slug,
            "prompt_section_title": cls._prompt_section_title,
            "prompt_instructions": cls._prompt_instructions,
            "resource_display_field": cls._resource_display_field,
            "resource_id_field": cls._resource_id_field,
            "requires_oauth": cls._requires_oauth,
        }

    def get_display_name(self) -> str:
        """Returns the display name for this binding."""
        if self._resource_display_field:
            name = getattr(self, self._resource_display_field, None)
            if name:
                return name
        if self._resource_id_field:
            return getattr(self, self._resource_id_field, "Unknown")
        return "Unknown"

    def get_permissions_dict(self) -> dict:
        """Returns all permission columns as a dict."""
        return {
            col: getattr(self, col)
            for col in dir(self)
            if col.startswith('can_') and isinstance(getattr(type(self), col, None), property) is False
        }

    def get_permissions_list(self) -> list:
        """Returns list of granted permission names."""
        return [
            perm.replace('can_', '')
            for perm, granted in self.get_permissions_dict().items()
            if granted
        ]

@BindingRegistry.register
class AgentCalendarBinding(AgentBindingMixin, Base):
    """
    Binds an agent to specific calendars with granular permissions.

    This enables:
    - Agent A can access calendars X, Y with read/write
    - Agent B can access calendar Z with read-only
    - Agent C can have its own Google account entirely (via provider_override_id)
    """
    __tablename__ = "agent_calendar_bindings"
    __table_args__ = (
        UniqueConstraint("agent_id", "calendar_provider_id", "calendar_id", name="uq_agent_calendar_binding"),
        {"extend_existing": True},
    )

    # Registry metadata
    _provider_id_column = "calendar_provider_id"
    _provider_model = "CalendarProvider"
    _required_job_slug = "core-calendar"
    _prompt_section_title = "Calendar Access"
    _prompt_instructions = "Use calendar tools to check schedules, create events, and manage appointments."
    _resource_display_field = "calendar_name"
    _resource_id_field = "calendar_id"
    _requires_oauth = True

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)

    # Provider connections
    calendar_provider_id = Column(Integer, ForeignKey("calendar_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_override_id = Column(Integer, ForeignKey("calendar_providers.id", ondelete="SET NULL"), nullable=True)

    # Resource identifier
    calendar_id = Column(String(255), nullable=False, default="primary")
    calendar_name = Column(String(255), nullable=True)

    # Human-readable alias an agent can use to reference this binding by
    # name in a capability dispatch call (e.g. agent says
    # "send via my work calendar" -> resolves to the binding with
    # alias="work"). NULL = unnamed binding (legacy). Per PR 9 of the
    # integration-providers initiative.
    alias = Column(String(64), nullable=True, index=True)

    # Calendar-specific permissions (in addition to base can_read, can_delete)
    can_write = Column(Boolean, default=True, nullable=False)  # Create/update events
    can_manage_attendees = Column(Boolean, default=True, nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id], backref="calendar_bindings")
    calendar_provider = relationship("CalendarProvider", foreign_keys=[calendar_provider_id])
    provider_override = relationship("CalendarProvider", foreign_keys=[provider_override_id])

    # Config schema:
    # {
    #   "sync_to_agent_schedule": true,
    #   "auto_decline_conflicts": false,
    #   "working_hours": {"start": 9, "end": 17, "timezone": "America/New_York"},
    #   "event_visibility": "default"
    # }

    class Config:
        from_attributes = True

@BindingRegistry.register
class AgentProjectBinding(AgentBindingMixin, Base):
    """
    Binds an agent to specific projects/boards with granular permissions.

    This enables:
    - Agent A can access Linear team "Engineering" with full access
    - Agent B can access Jira project "SUPPORT" with read-only
    - Agent C can have its own Linear workspace entirely (via provider_override_id)
    """
    __tablename__ = "agent_project_bindings"
    __table_args__ = (
        UniqueConstraint("agent_id", "project_provider_id", "project_id", name="uq_agent_project_binding"),
        {"extend_existing": True},
    )

    # Registry metadata
    _provider_id_column = "project_provider_id"
    _provider_model = "ProjectProvider"
    _required_job_slug = "core-projects"
    _prompt_section_title = "Project Management Access"
    _prompt_instructions = "Use project management tools to track issues, update status, and manage work items."
    _resource_display_field = "project_name"
    _resource_id_field = "project_id"
    _requires_oauth = True

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)

    # Provider connections
    project_provider_id = Column(Integer, ForeignKey("project_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_override_id = Column(Integer, ForeignKey("project_providers.id", ondelete="SET NULL"), nullable=True)

    # Resource identifiers
    project_id = Column(String(255), nullable=False)
    project_name = Column(String(255), nullable=True)
    project_key = Column(String(50), nullable=True)

    # Human-readable alias for capability dispatch — per PR 9 of the
    # integration-providers initiative.
    alias = Column(String(64), nullable=True, index=True)

    # Project-specific permissions (in addition to base can_read, can_delete)
    can_create = Column(Boolean, default=True, nullable=False)
    can_update = Column(Boolean, default=True, nullable=False)
    can_assign = Column(Boolean, default=True, nullable=False)
    can_transition = Column(Boolean, default=True, nullable=False)
    can_comment = Column(Boolean, default=True, nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id], backref="project_bindings")
    project_provider = relationship("ProjectProvider", foreign_keys=[project_provider_id])
    provider_override = relationship("ProjectProvider", foreign_keys=[provider_override_id])

    # Config schema:
    # {
    #   "default_issue_type": "task",
    #   "default_priority": "medium",
    #   "default_labels": ["agent-created"],
    #   "auto_assign_to_self": false,
    #   "sync_to_agent_tasks": true,
    #   "filter_query": null
    # }

    class Config:
        from_attributes = True

@BindingRegistry.register
class AgentEmailBinding(AgentBindingMixin, Base):
    """
    Binds an agent to specific email mailboxes with granular permissions.

    This enables:
    - Agent A can read/reply to support@company.com
    - Agent B can send from notifications@company.com but not read inbox
    - Agent C can have its own Gmail account entirely (via provider_override_id)
    """
    __tablename__ = "agent_email_bindings"
    __table_args__ = (
        UniqueConstraint("agent_id", "email_provider_id", "mailbox_id", name="uq_agent_email_binding"),
        {"extend_existing": True},
    )

    # Registry metadata
    _provider_id_column = "email_provider_id"
    _provider_model = "EmailProvider"
    _required_job_slug = "core-email"
    _prompt_section_title = "Email Access"
    _prompt_instructions = "Use email tools to read inbox, send messages, and manage communications."
    _resource_display_field = "mailbox_name"
    _resource_id_field = "mailbox_id"
    _requires_oauth = False  # EmailProvider uses API keys, not OAuth

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)

    # Provider connections
    email_provider_id = Column(Integer, ForeignKey("email_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_override_id = Column(Integer, ForeignKey("email_providers.id", ondelete="SET NULL"), nullable=True)

    # Resource identifiers
    # mailbox_id could be: email address, folder ID, or alias
    mailbox_id = Column(String(255), nullable=False, default="inbox")
    mailbox_name = Column(String(255), nullable=True)  # Display name like "Support Inbox"
    email_address = Column(String(255), nullable=True)  # The actual email address if different from mailbox_id

    # Human-readable alias for capability dispatch ("send via work email")
    # — per PR 9 of the integration-providers initiative.
    alias = Column(String(64), nullable=True, index=True)

    # Email-specific permissions (in addition to base can_read, can_delete)
    can_send = Column(Boolean, default=True, nullable=False)  # Send new emails
    can_reply = Column(Boolean, default=True, nullable=False)  # Reply to threads
    can_forward = Column(Boolean, default=False, nullable=False)  # Forward messages
    can_manage_labels = Column(Boolean, default=True, nullable=False)  # Organize with labels/folders
    can_manage_drafts = Column(Boolean, default=True, nullable=False)  # Create/edit drafts

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id], backref="email_bindings")
    email_provider = relationship("EmailProvider", foreign_keys=[email_provider_id])
    provider_override = relationship("EmailProvider", foreign_keys=[provider_override_id])

    # Config schema:
    # {
    #   "signature": "Best regards,\n{{agent_name}}",
    #   "auto_archive_after_reply": false,
    #   "default_labels": ["agent-handled"],
    #   "filter_rules": [
    #     {"from_contains": "@company.com", "action": "label", "value": "internal"}
    #   ],
    #   "polling_interval_seconds": 60,
    #   "max_emails_per_poll": 50
    # }

    class Config:
        from_attributes = True

@BindingRegistry.register
class AgentStorageBinding(AgentBindingMixin, Base):
    """
    Binds an agent to specific storage buckets/paths with granular permissions.

    This enables:
    - Agent A can read/write to bucket "documents" with prefix "agent-a/"
    - Agent B can read from bucket "shared-assets" but not write
    - Agent C can have its own S3 bucket entirely (via provider_override_id)
    """
    __tablename__ = "agent_storage_bindings"
    __table_args__ = (
        UniqueConstraint("agent_id", "storage_provider_id", "bucket_name", "path_prefix", name="uq_agent_storage_binding"),
        {"extend_existing": True},
    )

    # Registry metadata
    _provider_id_column = "storage_provider_id"
    _provider_model = "FileStorageProvider"
    _required_job_slug = "core-storage"
    _prompt_section_title = "File Storage Access"
    _prompt_instructions = "Use storage tools to read, write, and manage files in your assigned storage locations."
    _resource_display_field = "display_name"
    _resource_id_field = "bucket_name"
    _requires_oauth = False  # Storage providers use API keys, not OAuth

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)

    # Provider connections
    storage_provider_id = Column(Integer, ForeignKey("file_storage_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_override_id = Column(Integer, ForeignKey("file_storage_providers.id", ondelete="SET NULL"), nullable=True)

    # Resource identifiers
    bucket_name = Column(String(255), nullable=False)  # S3 bucket, Azure container, GCS bucket
    path_prefix = Column(String(500), nullable=True, default="")  # Optional path prefix restriction
    display_name = Column(String(255), nullable=True)  # Human-readable name like "Project Documents"

    # Storage-specific permissions (in addition to base can_read, can_delete)
    can_write = Column(Boolean, default=True, nullable=False)  # Upload files
    can_list = Column(Boolean, default=True, nullable=False)  # List files/directories
    can_create_folders = Column(Boolean, default=True, nullable=False)  # Create directories

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id], backref="storage_bindings")
    storage_provider = relationship("FileStorageProvider", foreign_keys=[storage_provider_id])
    provider_override = relationship("FileStorageProvider", foreign_keys=[provider_override_id])

    # Config schema:
    # {
    #   "max_file_size_mb": 100,
    #   "allowed_extensions": [".pdf", ".doc", ".txt", ".csv"],
    #   "auto_organize_by_date": true,
    #   "default_acl": "private",
    #   "quota_mb": 1000
    # }

    class Config:
        from_attributes = True

@BindingRegistry.register
class AgentCommunicationBinding(AgentBindingMixin, Base):
    """
    Binds an agent to communication channels (Slack, Discord, Teams, etc.).

    This enables:
    - Agent A can read/post in Slack channel #support
    - Agent B can manage Discord server "Community"
    - Agent C can have its own Slack workspace (via provider_override_id)
    """
    __tablename__ = "agent_communication_bindings"
    __table_args__ = (
        UniqueConstraint("agent_id", "communication_provider_id", "channel_id", name="uq_agent_communication_binding"),
        {"extend_existing": True},
    )

    # Registry metadata
    _provider_id_column = "communication_provider_id"
    _provider_model = "CommunicationProvider"
    _required_job_slug = "core-communication"
    _prompt_section_title = "Communication Channels"
    _prompt_instructions = "Use communication tools to read messages, send replies, and manage channel interactions."
    _resource_display_field = "channel_name"
    _resource_id_field = "channel_id"
    _requires_oauth = True  # Most communication providers use OAuth

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)

    # Provider connections
    communication_provider_id = Column(Integer, ForeignKey("communication_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_override_id = Column(Integer, ForeignKey("communication_providers.id", ondelete="SET NULL"), nullable=True)

    # Resource identifiers
    channel_id = Column(String(255), nullable=False)  # Slack channel ID, Discord channel ID, Teams channel ID
    channel_name = Column(String(255), nullable=True)  # Human-readable name like "#support"
    channel_type = Column(String(50), nullable=True)  # "channel", "dm", "group", "thread"
    workspace_id = Column(String(255), nullable=True)  # For multi-workspace scenarios

    # Human-readable alias for capability dispatch — per PR 9 of the
    # integration-providers initiative.
    alias = Column(String(64), nullable=True, index=True)

    # Communication-specific permissions (in addition to base can_read, can_delete)
    can_post = Column(Boolean, default=True, nullable=False)  # Send messages
    can_reply = Column(Boolean, default=True, nullable=False)  # Reply to threads
    can_react = Column(Boolean, default=True, nullable=False)  # Add reactions
    can_mention = Column(Boolean, default=False, nullable=False)  # @mention users
    can_upload = Column(Boolean, default=False, nullable=False)  # Upload files to channel
    can_manage_threads = Column(Boolean, default=False, nullable=False)  # Create/close threads

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id], backref="communication_bindings")

    # Config schema:
    # {
    #   "mention_prefix": "@bot",
    #   "auto_thread_replies": true,
    #   "typing_indicator": true,
    #   "rate_limit_per_minute": 10,
    #   "filter_keywords": ["urgent", "help"],
    #   "response_delay_seconds": 2
    # }

    class Config:
        from_attributes = True

# =============================================================================
# OAUTH & AUTHENTICATION
# =============================================================================
# OAuthProviderConfig: SSO provider configuration (Google, Microsoft, Apple)
# OAuth2Client: Registered OAuth2 applications
# OAuth2Authorization: User authorization grants
# OAuth2AuthorizationCode: Authorization code flow tokens
# OAuth2AccessToken: Active access tokens
# OAuth2RefreshToken: Refresh tokens for token renewal
# =============================================================================

class OAuthProviderConfig(Base):
    """
    Configuration for SSO (Single Sign-On) OAuth providers.
    Supports ecosystem-scoped configuration (null ecosystem_id = system-wide).
    Client secrets are encrypted using the credential service pattern.
    """
    __tablename__ = "oauth_provider_configs"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', 'provider_name', name='uq_oauth_provider_ecosystem'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)  # null = system-wide
    provider_name = Column(String(50), nullable=False)  # "google", "microsoft", "apple"
    client_id = Column(String(500), nullable=False)  # OAuth client ID
    client_secret = Column(Text, nullable=False)  # Encrypted OAuth client secret
    is_active = Column(Boolean, default=True, nullable=False)  # Whether provider is enabled
    scopes = Column(JSONB, default=[], nullable=False)  # OAuth scopes (e.g., ["openid", "email", "profile"])
    redirect_uri_template = Column(String(500), nullable=True)  # Template for redirect URI (e.g., "{base_url}/api/sso/callback/{provider}")
    
    # Provider-specific configuration
    provider_config = provider_config_column()  # Additional provider-specific settings
    # For Apple: team_id, key_id, private_key (for JWT-based client secret)
    # For Microsoft: tenant_id (for multi-tenant support)
    # For Google: additional scopes, hosted_domain restrictions
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

# OAuth2 Models for External Integrations
class OAuth2Client(Base):
    __tablename__ = "oauth2_clients"
    
    id = Column(Integer, primary_key=True)
    client_id = Column(String(255), unique=True, nullable=False)
    client_secret = Column(String(255), nullable=False)
    name = Column(String(255), nullable=False)
    redirect_uris = Column(JSONB, nullable=False)
    scopes = Column(JSONB, nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="oauth2_clients")
    authorizations = relationship("OAuth2Authorization", back_populates="client")

class OAuth2Authorization(Base):
    __tablename__ = "oauth2_authorizations"
    
    id = Column(Integer, primary_key=True)
    client_id = Column(String(255), ForeignKey("oauth2_clients.client_id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    scopes = Column(JSONB, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    client = relationship("OAuth2Client", back_populates="authorizations")
    user = relationship("User", back_populates="oauth2_authorizations")
    access_token = relationship("OAuth2AccessToken", back_populates="authorization")

class OAuth2AuthorizationCode(Base):
    __tablename__ = "oauth2_authorization_codes"

    id = Column(Integer, primary_key=True)
    code = Column(String(255), unique=True, nullable=False)
    client_id = Column(String(255), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    redirect_uri = Column(String(500), nullable=False)
    scopes = Column(JSONB, nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    used = Column(Boolean, default=False, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # PKCE (Proof Key for Code Exchange) - RFC 7636
    # code_challenge: Base64URL-encoded SHA256 hash of code_verifier (S256) or plain text (plain)
    code_challenge = Column(String(128), nullable=True)
    # code_challenge_method: "S256" (recommended) or "plain"
    code_challenge_method = Column(String(10), nullable=True)

    user = relationship("User")

class OAuth2AccessToken(Base):
    __tablename__ = "oauth2_access_tokens"
    
    id = Column(Integer, primary_key=True)
    access_token = Column(String(500), unique=True, nullable=False)
    client_id = Column(String(255), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    authorization_id = Column(Integer, ForeignKey("oauth2_authorizations.id"), nullable=True)
    scopes = Column(JSONB, nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    user = relationship("User")
    authorization = relationship("OAuth2Authorization", back_populates="access_token")

class OAuth2RefreshToken(Base):
    __tablename__ = "oauth2_refresh_tokens"
    
    id = Column(Integer, primary_key=True)
    refresh_token = Column(String(500), unique=True, nullable=False)
    access_token_id = Column(Integer, ForeignKey("oauth2_access_tokens.id"), nullable=False)
    client_id = Column(String(255), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    scopes = Column(JSONB, nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    revoked = Column(Boolean, default=False, nullable=False)
    
    access_token = relationship("OAuth2AccessToken")
    user = relationship("User")

# =============================================================================
# MCP (MODEL CONTEXT PROTOCOL)
# =============================================================================
# MCPServerRegistry: Catalog of available MCP servers
# MCPServerDefinition: Server configuration templates
# MCPServerInstance: Running server instances per ecosystem
# AgentMCPPermission: Agent-level MCP tool permissions
# MCPOAuthProvider: OAuth configuration for MCP servers
# MCPOAuthState: OAuth flow state management
# JobTemplate: Scheduled job templates
# JobRelease: Versioned job releases
# JobInstall: Installed jobs per ecosystem
# AgentJobAssignment: Agent assignments to jobs
# AgentToolConfig: Per-agent tool configuration overrides
# MCPDiscoveredTool: Auto-discovered MCP tools
# MCPDiscoveredResource: Auto-discovered MCP resources
# MCPDiscoveredPrompt: Auto-discovered MCP prompts
# MCPToolCallLog: Tool invocation audit log
# MCPSession: Session state for MCP 2025-11-25 Streamable HTTP
# MCPTask: Async task state for MCP 2025-11-25 Tasks primitive
# =============================================================================

class MCPServerRegistry(Base):
    """
    Registry of discovered/cataloged MCP servers from external sources.
    
    This table stores metadata about MCP servers that can be installed,
    discovered via web search by the admin agent, or manually added.
    Serves as a catalog that ecosystems can browse and install from.
    
    Sources:
    - official: Official Anthropic/MCP repository servers
    - community: Community-maintained servers (GitHub, npm)
    - discovered: Auto-discovered via admin agent web search
    - manual: Manually added by administrators
    """
    __tablename__ = "mcp_server_registry"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Identity
    registry_id = Column(String(200), unique=True, nullable=False, index=True)  # e.g., "github:server-github"
    name = Column(String(200), nullable=False)  # Short name e.g., "github"
    display_name = Column(String(300), nullable=False)  # Human-readable: "GitHub MCP Server"
    description = Column(Text, nullable=True)
    
    # Source tracking
    source_type = Column(String(50), nullable=False, default='discovered')  # official, community, discovered, manual
    source_url = Column(String(500), nullable=True)  # URL where it was found
    source_registry = Column(String(100), nullable=True, index=True)  # github, npm, mcpgee, smithery
    
    # Installation metadata
    install_type = Column(String(50), nullable=False, default='npm')  # npm, uvx, docker, http
    install_command = Column(String(500), nullable=True)  # e.g., "npx -y @modelcontextprotocol/server-github"
    docker_image = Column(String(300), nullable=True)  # Docker image if applicable
    transport_type = Column(String(50), nullable=True, default='stdio')  # stdio, sse, http
    
    # Configuration schema
    required_secrets = Column(JSONB, default=[], nullable=True)  # [{name, description, required, env_var}]
    config_schema = Column(JSONB, default={}, nullable=True)  # JSON Schema for additional config
    default_config = Column(JSONB, default={}, nullable=True)  # Default configuration values
    
    # Categorization
    categories = Column(JSONB, default=[], nullable=True)  # ['source-control', 'productivity']
    tags = Column(JSONB, default=[], nullable=True)  # ['github', 'git', 'code']
    
    # Quality metrics
    is_verified = Column(Boolean, default=False, nullable=False)  # Manually verified by admin
    is_official = Column(Boolean, default=False, nullable=False)  # From official MCP repo
    popularity_score = Column(Integer, default=0, nullable=False)  # Based on installs/stars
    last_verified_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Status
    is_active = Column(Boolean, default=True, nullable=False)
    is_deprecated = Column(Boolean, default=False, nullable=False)
    deprecation_message = Column(Text, nullable=True)
    
    # Discovery tracking
    discovered_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    discovered_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    discovered_by = relationship("Agent", foreign_keys=[discovered_by_agent_id])
    
    def __repr__(self):
        return f"<MCPServerRegistry(id={self.id}, registry_id={self.registry_id}, name={self.name})>"
    
    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "registry_id": self.registry_id,
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "source_type": self.source_type,
            "source_url": self.source_url,
            "source_registry": self.source_registry,
            "install_type": self.install_type,
            "install_command": self.install_command,
            "docker_image": self.docker_image,
            "transport_type": self.transport_type,
            "required_secrets": self.required_secrets,
            "config_schema": self.config_schema,
            "categories": self.categories,
            "tags": self.tags,
            "is_verified": self.is_verified,
            "is_official": self.is_official,
            "popularity_score": self.popularity_score,
            "is_active": self.is_active,
            "is_deprecated": self.is_deprecated,
            "discovered_at": self.discovered_at.isoformat() if self.discovered_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None
        }

class MCPServerDefinition(Base):
    """
    Template/Type definition for MCP servers.
    Defines what kind of MCP server can be deployed (e.g., GitHub, PostgreSQL, Admin).
    """
    __tablename__ = "mcp_server_definitions"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), unique=True, nullable=False, index=True)  # e.g., 'github', 'admin', 'postgres'
    canonical_id = Column(String(512), nullable=True, index=True)  # Cross-instance identity: "{package_path}:{name}"
    display_name = Column(String(200), nullable=False)  # Human-readable name
    description = Column(Text, nullable=True)
    docker_image = Column(String(500), nullable=True)  # Docker image (null for external servers)
    transport_type = Column(String(20), nullable=False, default='sse')  # 'stdio', 'sse', 'http', 'websocket'
    scope = Column(String(20), nullable=False, default='ecosystem')  # 'platform', 'ecosystem', 'agent'
    is_official = Column(Boolean, default=False, nullable=False)  # From official MCP catalog
    is_internal = Column(Boolean, default=False, nullable=False)  # Built by LaborForge
    required_secrets = Column(JSONB, default=[], nullable=True)  # List of required secret names
    config_schema = Column(JSONB, default={}, nullable=True)  # JSON schema for configuration
    default_permissions = Column(JSONB, default={}, nullable=True)  # Default permission settings

    # Authentication type: 'static' (API keys), 'oauth' (OAuth2 flow), 'none'
    auth_type = Column(String(20), default='static', nullable=False)
    # OAuth provider reference (if auth_type='oauth')
    oauth_provider_id = Column(Integer, ForeignKey("mcp_oauth_providers.id"), nullable=True)
    # OAuth scopes required by this server (if auth_type='oauth')
    oauth_scopes = Column(JSONB, default=[], nullable=True)
    
    # Capability metadata for provider-level integrations (video, audio, images)
    capability_metadata = Column(JSONB, nullable=True)  # Structure: {type, capabilities, ui_integration, cost_tracking}

    # Action point cost configuration (inherited by instances)
    # Costs are tiered: internal/platform servers (1-3), standard MCP (3-5), external API (5-10), expensive ops (10-25)
    default_action_point_cost = Column(Integer, default=5, nullable=False)  # Default for external/unknown servers

    # Default capability tags for tools from this server (e.g., ["content.*", "memory.*"])
    # Used as fallback when individual tools don't have explicit capabilities
    # Tools inherit these tags during discovery if no better inference is available
    default_capability_tags = Column(JSONB, default=[], nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    instances = relationship("MCPServerInstance", back_populates="definition")
    oauth_provider = relationship("MCPOAuthProvider", back_populates="server_definitions")

    def to_summary_text(self) -> str:
        """Serialize MCP server definition for summarization."""
        # Get tool information from discovered tools
        from modules.database import SessionLocal
        from sqlalchemy import text

        tools_info = []
        instance_count = 0

        if hasattr(self, 'id') and self.id:
            db = SessionLocal()
            try:
                # Get discovered tools for this server definition
                tools_result = db.execute(
                    text("""
                        SELECT tool_name, description
                        FROM mcp_discovered_tools
                        WHERE server_definition_id = :def_id
                        ORDER BY tool_name
                        LIMIT 15
                    """),
                    {"def_id": self.id}
                ).fetchall()
                tools_info = [(r[0], r[1] or "No description") for r in tools_result]

                # Count active instances
                instance_result = db.execute(
                    text("""
                        SELECT COUNT(*) FROM mcp_server_instances
                        WHERE definition_id = :def_id AND status = 'running'
                    """),
                    {"def_id": self.id}
                ).fetchone()
                instance_count = instance_result[0] if instance_result else 0
            finally:
                db.close()

        secrets_list = self.required_secrets or []
        capabilities = self.capability_metadata or {}

        return f"""
MCP Server Definition: {self.display_name}
Name/Slug: {self.name}
Description: {self.description or 'No description provided'}

Server Type:
- Transport: {self.transport_type}
- Scope: {self.scope}
- Official: {'Yes' if self.is_official else 'No'}
- Internal (LaborForge): {'Yes' if self.is_internal else 'No'}
- Auth Type: {self.auth_type}

Tools Provided ({len(tools_info)}):
{chr(10).join(f'- {name}: {desc[:80]}' for name, desc in tools_info) if tools_info else '- No tools discovered yet'}

Requirements:
- Required Secrets: {', '.join(secrets_list) if secrets_list else 'None'}
- OAuth Scopes: {', '.join(self.oauth_scopes or []) if self.oauth_scopes else 'N/A'}

Deployment:
- Active Instances: {instance_count}
- Docker Image: {self.docker_image or 'External/non-Docker'}

Capabilities: {', '.join(capabilities.get('capabilities', [])) if capabilities else 'Standard MCP'}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "mcp_server_definition"

class MCPServerInstance(Base):
    """
    Actual running instance of an MCP server.
    One definition can have multiple instances (e.g., one per ecosystem, one per region).
    """
    __tablename__ = "mcp_server_instances"
    __table_args__ = (
        UniqueConstraint('definition_id', 'ecosystem_id', 'region', name='uq_mcp_instance_per_ecosystem_region'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    definition_id = Column(Integer, ForeignKey("mcp_server_definitions.id"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True)  # NULL = platform-wide
    instance_name = Column(String(200), unique=True, nullable=False, index=True)  # e.g., 'mcp-github-ecosystem-1'
    container_name = Column(String(200), nullable=True)  # Docker container name (null for external)
    status = Column(String(20), nullable=False, default='stopped')  # 'running', 'stopped', 'error', 'external'
    connection_config = Column(JSONB, default={}, nullable=True)  # Transport-specific config (URL, port, etc.)
    secrets = Column(JSONB, default={}, nullable=True)  # Encrypted secrets (API keys, tokens, etc.)
    region = Column(String(50), nullable=True)  # Region code (e.g., 'us-east-1', 'eu-west-1')
    cpu_limit = Column(Float, nullable=True)  # CPU limit for Docker container
    memory_limit_mb = Column(Integer, nullable=True)  # Memory limit in MB
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    last_health_check = Column(TIMESTAMP(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    last_tool_sync = Column(TIMESTAMP(timezone=True), nullable=True)

    # OAuth status fields (tokens stored in EcosystemSecret via SecretsProvider)
    # Status: 'not_required', 'authenticated', 'expired', 'needs_auth', 'error'
    oauth_status = Column(String(20), default='not_required', nullable=False)
    oauth_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # User who authorized
    oauth_connected_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When OAuth was connected
    last_token_refresh = Column(TIMESTAMP(timezone=True), nullable=True)  # Last successful refresh
    oauth_error = Column(Text, nullable=True)  # Last OAuth error message

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Resource management fields
    base_action_point_cost = Column(Integer, default=3, nullable=False)
    avg_execution_time_ms = Column(Integer, nullable=True)
    avg_cost_per_call = Column(Numeric(10, 6), default=0.0, nullable=True)
    total_calls_today = Column(Integer, default=0, nullable=False)
    daily_call_quota = Column(Integer, nullable=True)
    last_quota_reset = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Relationships
    definition = relationship("MCPServerDefinition", back_populates="instances")
    ecosystem = relationship("Ecosystem")
    oauth_user = relationship("User", foreign_keys=[oauth_user_id])
    agent_permissions = relationship("AgentMCPPermission", back_populates="mcp_instance")
    tool_calls = relationship("MCPToolCallLog", back_populates="mcp_instance")
    discovered_tools = relationship("MCPDiscoveredTool", back_populates="server_instance")
    oauth_connections = relationship("MCPServerOAuthConnection", back_populates="mcp_instance", cascade="all, delete-orphan")

class MCPServerOAuthConnection(Base):
    """
    Multiple OAuth connections per MCP server instance.

    Enables agents to have multiple OAuth-authenticated accounts per MCP service.
    For example, an agent could access both its own Gmail AND a human's Gmail
    through the same MCP Gmail server instance.

    Key patterns:
    - Token storage: oauth:mcp:{instance_id}:account:{account_identifier}:access_token
    - Agent-specific: oauth:agent:{agent_id}:account:{account_identifier}:access_token
    """
    __tablename__ = "mcp_server_oauth_connections"
    __table_args__ = (
        UniqueConstraint('mcp_instance_id', 'account_identifier', name='uq_mcp_oauth_connection_account'),
        # Column was renamed enabled → is_active in chunk 5; keep the index
        # names (DB identifiers) but point them at the new column.
        Index("idx_mcp_oauth_connections_instance", "mcp_instance_id", "is_active"),
        Index("idx_mcp_oauth_connections_agent", "agent_id", "is_active"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    mcp_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id", ondelete="CASCADE"), nullable=False, index=True)
    connected_account_id = Column(Integer, ForeignKey("connected_accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)

    # Account identification
    account_identifier = Column(String(255), nullable=False)  # Email or unique ID (e.g., buddy@laborforge.io)

    # OAuth status (mirrors MCPServerInstance OAuth fields but per-connection)
    oauth_status = Column(String(20), default='pending', nullable=False)  # 'pending', 'authenticated', 'expired', 'needs_auth', 'error'
    oauth_connected_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_token_refresh = Column(TIMESTAMP(timezone=True), nullable=True)
    oauth_error = Column(Text, nullable=True)

    # Connection flags
    is_default = Column(Boolean, default=False, nullable=False)  # Default connection for this instance
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")

    # Audit
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    mcp_instance = relationship("MCPServerInstance", back_populates="oauth_connections")
    connected_account = relationship("ConnectedAccount", foreign_keys=[connected_account_id])
    agent = relationship("Agent", foreign_keys=[agent_id], back_populates="mcp_oauth_connections")

class AgentMCPPermission(Base):
    """
    EXCEPTION-BASED PERMISSIONS for MCP server access (DEFAULT-ALLOW model).
    
    This table stores EXCEPTIONS ONLY. By default, agents can access:
    - Servers in their ecosystem (server.ecosystem_id == agent.ecosystem_id)
    - Platform-wide servers (server.ecosystem_id == None)
    
    Create records in this table ONLY for:
    1. EXPLICIT DENIALS: enabled=False blocks agent from accessing a server
    2. CROSS-ECOSYSTEM GRANTS: Allow agent to access server from different ecosystem
    3. CUSTOM RESTRICTIONS: Custom rate limits or tool-level filters (allowed_tools/denied_tools)
    
    This scales to millions of agents without permission table explosion.
    See: modules/mcp/tool_discovery.py::get_tools_for_agent() for implementation.
    """
    __tablename__ = "agent_mcp_permissions"
    __table_args__ = (
        UniqueConstraint('agent_id', 'mcp_instance_id', name='uq_agent_mcp_instance'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    mcp_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id"), nullable=False)
    allowed_tools = Column(JSONB, nullable=True)  # List of tool names (null = all tools)
    denied_tools = Column(JSONB, default=[], nullable=True)  # List of explicitly denied tools
    permission_level = Column(String(20), nullable=False, default='read')  # 'read', 'write', 'admin'
    rate_limit_per_minute = Column(Integer, default=60, nullable=False)  # Calls per minute
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    agent = relationship("Agent")
    mcp_instance = relationship("MCPServerInstance", back_populates="agent_permissions")
    created_by = relationship("User")

# ============================================================================
# External Agent Registration (MCP Access Control)
# ============================================================================

class ExternalAgentRegistration(Base):
    """
    Registration for external agents accessing our MCP servers.

    External agents are third-party AI agents from other platforms that
    want to use our MCP tools. They authenticate via:
    - OAuth 2.1 Bearer tokens (external_id = JWT 'sub' claim)
    - API keys (api_key_hash = SHA-256 of key)

    SECURITY:
    - API keys are stored as SHA-256 hashes, never plaintext
    - Scopes limit what tools the external agent can access
    - Rate limits prevent abuse
    - Ecosystem scope restricts cross-tenant access

    References:
    - MCP Authorization Spec (Nov 2025): https://modelcontextprotocol.io/specification/draft/basic/authorization
    - OAuth 2.1: https://datatracker.ietf.org/doc/html/draft-ietf-oauth-v2-1-07
    """
    __tablename__ = "external_agent_registrations"
    __table_args__ = (
        UniqueConstraint("external_id", name="uq_external_agent_external_id"),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Agent identity
    name = Column(String(200), nullable=False)  # Human-readable name
    description = Column(Text, nullable=True)
    external_id = Column(String(500), nullable=True, index=True)  # OAuth 'sub' claim or unique identifier
    platform = Column(String(100), nullable=True)  # e.g., 'openai', 'anthropic', 'custom'
    contact_email = Column(String(320), nullable=True)  # Contact for key holder

    # API key authentication
    api_key_hash = Column(String(64), nullable=True, unique=True, index=True)  # SHA-256 hash
    api_key_prefix = Column(String(20), nullable=True)  # First few chars for identification

    # OAuth authentication
    oauth_client_id = Column(String(200), nullable=True)  # If using client credentials flow

    # Access control
    scopes = Column(JSONB, default=[], nullable=False)  # List of granted OAuth scopes
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True)  # NULL = platform-wide
    allowed_server_ids = Column(JSONB, default=[], nullable=True)  # Specific servers (empty = all allowed by scope)
    denied_server_ids = Column(JSONB, default=[], nullable=True)  # Explicit denials

    # Rate limiting
    rate_limit_rpm = Column(Integer, default=100, nullable=False)  # Requests per minute
    rate_limit_rpd = Column(Integer, default=10000, nullable=False)  # Requests per day
    rate_limit_tier = Column(String(20), default='registered', nullable=False)  # 'registered', 'premium'

    # Status
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    is_approved = Column(Boolean, default=False, nullable=False)  # Requires admin approval
    approval_notes = Column(Text, nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Optional expiration
    last_used_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Audit
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    # Usage tracking
    total_requests = Column(Integer, default=0, nullable=False)
    requests_today = Column(Integer, default=0, nullable=False)
    last_request_date = Column(Date, nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem")
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    approved_by = relationship("User", foreign_keys=[approved_by_user_id])

    def __repr__(self):
        return f"<ExternalAgentRegistration(id={self.id}, name='{self.name}', platform='{self.platform}')>"

# ============================================================================
# MCP OAuth Providers
# ============================================================================

class MCPOAuthProvider(Base):
    """
    OAuth provider configuration for MCP servers.

    Defines OAuth endpoints, scopes, and client credentials for providers
    like GitHub, Google, Slack, etc. that MCP servers may require.

    Client credentials are stored as secret keys referencing EcosystemSecret entries.
    """
    __tablename__ = "mcp_oauth_providers"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Provider identity
    name = Column(String(50), unique=True, nullable=False, index=True)  # e.g., 'github', 'google', 'slack'
    display_name = Column(String(100), nullable=False)  # e.g., 'GitHub', 'Google Workspace'
    description = Column(Text, nullable=True)
    icon_url = Column(String(500), nullable=True)  # Provider logo URL

    # OAuth2 endpoints
    authorization_url = Column(String(500), nullable=False)  # e.g., 'https://github.com/login/oauth/authorize'
    token_url = Column(String(500), nullable=False)  # e.g., 'https://github.com/login/oauth/access_token'
    revoke_url = Column(String(500), nullable=True)  # Optional token revocation endpoint
    userinfo_url = Column(String(500), nullable=True)  # Optional userinfo endpoint for profile data

    # OAuth2 configuration
    default_scopes = Column(JSONB, default=[], nullable=True)  # Default scopes to request
    scope_separator = Column(String(10), default=' ', nullable=False)  # Some use ' ', others use ','

    # Client credentials (references to secrets, not actual values)
    # These reference secrets stored via SecretsProvider with pattern: oauth:provider:{name}:client_id
    # Actual secrets stored in EcosystemSecret table with ecosystem_id=1 (admin)
    client_id_secret_key = Column(String(200), nullable=False)  # Key to look up client_id
    client_secret_secret_key = Column(String(200), nullable=False)  # Key to look up client_secret

    # PKCE support (Proof Key for Code Exchange - recommended for public clients)
    supports_pkce = Column(Boolean, default=True, nullable=False)
    pkce_method = Column(String(20), default='S256', nullable=False)  # 'S256' or 'plain'

    # Token configuration
    access_token_expires_in = Column(Integer, default=3600, nullable=False)  # Default 1 hour
    refresh_token_supported = Column(Boolean, default=True, nullable=False)
    refresh_token_expires_in = Column(Integer, nullable=True)  # NULL = never expires

    # Extra parameters for authorization request
    extra_auth_params = Column(JSONB, default={}, nullable=True)  # e.g., {'access_type': 'offline'}
    # Extra parameters for token request
    extra_token_params = Column(JSONB, default={}, nullable=True)

    # Status
    is_active = Column(Boolean, default=True, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    server_definitions = relationship("MCPServerDefinition", back_populates="oauth_provider")

class MCPOAuthState(Base):
    """
    Temporary storage for OAuth state during authorization flow.

    Stores CSRF state tokens and PKCE verifiers during the authorization
    code exchange. Records are deleted after successful token exchange or expiry.
    """
    __tablename__ = "mcp_oauth_states"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)

    # State token (random, used for CSRF protection)
    state = Column(String(128), unique=True, nullable=False, index=True)

    # PKCE code verifier (stored until token exchange)
    code_verifier = Column(String(128), nullable=True)

    # Context
    provider_id = Column(Integer, ForeignKey("mcp_oauth_providers.id"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    mcp_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id"), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)  # User initiating OAuth

    # Redirect after completion
    redirect_uri = Column(String(500), nullable=False)  # Our callback URL
    final_redirect = Column(String(500), nullable=True)  # Where to redirect user after success

    # Requested scopes
    scopes = Column(JSONB, default=[], nullable=True)

    # Extra state for agent-specific OAuth flows
    # Schema: {"agent_id": 123, "account_email": "buddy@laborforge.io", "external_account_id": 456}
    extra_state = Column(JSONB, default=dict, nullable=True)

    # Expiration (short-lived, typically 10 minutes)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    provider = relationship("MCPOAuthProvider")
    ecosystem = relationship("Ecosystem")
    mcp_instance = relationship("MCPServerInstance")
    user = relationship("User")

class MCPOAuthEvent(Base):
    """
    Audit log for OAuth events on MCP server instances.

    Tracks OAuth lifecycle events for analytics, debugging, and compliance:
    - Authorization initiated/completed/failed
    - Token refresh success/failure
    - Token revocation
    - Token access patterns

    Use for:
    - Monitoring OAuth health across MCP instances
    - Debugging authentication failures
    - Usage analytics (which scopes are used, which providers)
    - Security auditing
    """
    __tablename__ = "mcp_oauth_events"
    __table_args__ = {"extend_existing": True}

    id = Column(BigInteger, primary_key=True, autoincrement=True)

    # Event classification
    event_type = Column(String(50), nullable=False, index=True)
    # Event types:
    # - auth_initiated: OAuth flow started
    # - auth_completed: Tokens obtained successfully
    # - auth_failed: OAuth flow failed
    # - token_refresh_success: Token refreshed successfully
    # - token_refresh_failed: Token refresh failed
    # - token_revoked: Token explicitly revoked
    # - token_expired: Token detected as expired
    # - token_accessed: Token retrieved for use

    # Context
    mcp_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id"), nullable=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_id = Column(Integer, ForeignKey("mcp_oauth_providers.id"), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # User who triggered event

    # Event details
    success = Column(Boolean, nullable=False)
    error_code = Column(String(100), nullable=True)  # OAuth error code if failed
    error_message = Column(Text, nullable=True)  # Error description

    # Scope tracking
    scopes_requested = Column(JSONB, default=[], nullable=True)  # Scopes requested
    scopes_granted = Column(JSONB, default=[], nullable=True)  # Scopes actually granted

    # Performance metrics
    duration_ms = Column(Integer, nullable=True)  # Time taken for operation

    # Token metadata (not the tokens themselves)
    token_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When token expires
    has_refresh_token = Column(Boolean, nullable=True)  # Whether refresh token was provided

    # Timestamps
    timestamp = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)

    # Relationships
    mcp_instance = relationship("MCPServerInstance")
    ecosystem = relationship("Ecosystem")
    provider = relationship("MCPOAuthProvider")
    user = relationship("User")

# ============================================================================
# Agent Operating Modes (first-class authored posture)
# ============================================================================

class OperatingMode(Base):
    """A first-class agent operating posture (plan / investigate / audit /
    content-creation) — the "mode" entity.

    Like ``JobTemplate``, an OperatingMode is owned by an ecosystem, can be
    ecosystem-local or published, and is authored as code. At runtime it scopes an
    agent to a SUBSET of its tools / jobs / workflows plus a focused behavioral
    instruction, applied fail-closed (gated by the agent's ``mode_policy``) by the
    OperatingModeResolver. Modes NARROW, never grant. See
    docs/architecture/AGENT_MODES_AND_RESUMPTION_KEYSTONE.md (Part III).

    Schema-only here (A1); the write-spine service + runtime resolver land in
    follow-up PRs.
    """
    __tablename__ = "operating_modes"
    __table_args__ = (
        UniqueConstraint("owner_ecosystem_id", "slug", name="uq_operating_mode_owner_slug"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Ownership + identity (mirrors JobTemplate)
    owner_ecosystem_id = Column(
        Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True
    )
    slug = Column(String(120), nullable=False, index=True)
    canonical_id = Column(String(512), nullable=True, index=True)  # "{package_path}:{slug}"
    display_name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String(80), nullable=True, index=True)

    # Visibility + assignment policy (mirrors JobTemplate)
    visibility = Column(String(30), default="ecosystem_only", nullable=False, index=True)
    assignability = Column(String(30), default="any_agent", nullable=False, index=True)

    # Behavioral payload — the scoping this mode applies. Shapes mirror the proven
    # lifecycle_restrictions + job tool_policy/workflow_policy; modes only narrow.
    tool_policy = Column(JSONB, default={}, nullable=True)        # {allowed_tools, always_exclude, max_tools}
    capability_policy = Column(JSONB, default={}, nullable=True)  # {allowed_capabilities}
    job_policy = Column(JSONB, default={}, nullable=True)         # {allowed_job_categories}
    workflow_policy = Column(JSONB, default={}, nullable=True)    # {categories_allowed, always_exclude}
    prompt_addition = Column(Text, nullable=True)                 # posture instruction injected into the prompt
    skill_slugs = Column(JSONB, default=[], nullable=True)        # skills injected when the mode is active
    model_tier = Column(String(40), nullable=True)               # optional tier override (resolved; never a model literal)
    enforcement = Column(String(20), default="strict", nullable=False)  # strict (filter tool surface) | advisory

    # Publishing (mirrors JobTemplate)
    is_published = Column(Boolean, default=False, nullable=False, index=True)
    published_at = Column(TIMESTAMP(timezone=True), nullable=True)
    icon_url = Column(String, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    owner_ecosystem = relationship("Ecosystem", foreign_keys=[owner_ecosystem_id])


# ============================================================================
# Jobs App Store (MCP-first, Job Stacks)
# ============================================================================

class JobTemplate(Base):
    """
    A reusable Job definition (the “app” in the Jobs App Store).

    A JobTemplate is owned by an ecosystem, can be ecosystem-local or published,
    and is installed into ecosystems as JobInstalls. Agents then stack installs
    via AgentJobAssignment.

    MCP-first:
    - Jobs define MCP capability surface requirements (definitions/instances)
    - Jobs define tool policy (include/exclude) but do NOT store per-tool secrets
    """
    __tablename__ = "job_templates"
    __table_args__ = (
        UniqueConstraint("owner_ecosystem_id", "slug", name="uq_job_template_owner_slug"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Ownership + identity
    owner_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    slug = Column(String(120), nullable=False, index=True)
    canonical_id = Column(String(512), nullable=True, index=True)  # Cross-instance identity: "{package_path}:{slug}"
    display_name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String(80), nullable=True, index=True)

    # Visibility and assignment policy
    # - ecosystem_only: visible only within owner ecosystem
    # - system: visible to all ecosystems (system-authored jobs)
    # - public: visible in public catalog (UI gated to superusers for now)
    # - superuser_only: internal-only visibility
    visibility = Column(String(30), default="ecosystem_only", nullable=False, index=True)
    # - any_agent: assignable to any agent
    # - platform_agents_only: only assignable to is_platform_agent agents
    # - non_platform_only: only assignable to non-platform (tenant) agents
    assignability = Column(String(30), default="any_agent", nullable=False, index=True)

    # MCP requirements + tool policy + workflow policy
    mcp_requirements = Column(JSONB, default={}, nullable=True)  # {requirements: [...]}
    tool_policy = Column(JSONB, default={}, nullable=True)       # {always_include, always_exclude, max_tools_per_agent, fallback_to_all}
    workflow_policy = Column(JSONB, default={}, nullable=True)   # {categories_allowed, always_include, always_exclude, fallback_to_all}

    # Publishing flags (public store UI is superuser-gated for now)
    is_published = Column(Boolean, default=False, nullable=False, index=True)
    published_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Optional image used on job cards and detail pages. Nullable — jobs
    # without one render with the existing category-emoji fallback. This
    # is the slot the image-gen pipeline can fill in per-job (or per-
    # category) once configured; matches the ``Ecosystem.logo_url`` /
    # ``Agent.avatar_url`` pattern of "URL points at /api/images/...".
    icon_url = Column(String, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    owner_ecosystem = relationship("Ecosystem", foreign_keys=[owner_ecosystem_id])

    def to_summary_text(self) -> str:
        """Serialize job template for summarization by Summarizer agent.

        Includes all relevant data that helps create a comprehensive,
        layperson-friendly summary of what this job capability provides.
        """
        from modules.database import SessionLocal
        from sqlalchemy import text

        # Extract tools from tool_policy
        tools = []
        excluded_tools = []
        if self.tool_policy:
            tools = self.tool_policy.get("always_include", [])
            excluded_tools = self.tool_policy.get("always_exclude", [])

        # Extract MCP requirements
        mcp_reqs = []
        if self.mcp_requirements:
            requirements = self.mcp_requirements.get("requirements", [])
            for req in requirements:
                def_name = req.get("definitionName", "unknown")
                perm_level = req.get("permissionLevel", "read")
                required = "required" if req.get("required") else "optional"
                mcp_reqs.append(f"{def_name} ({perm_level}, {required})")

        # Extract workflow policy
        workflows = []
        workflow_categories = []
        if self.workflow_policy:
            workflows = self.workflow_policy.get("always_include", [])
            workflow_categories = self.workflow_policy.get("categories_allowed", [])

        # Get scheduled tasks and usage stats from database
        scheduled_tasks = []
        install_count = 0
        agent_count = 0
        ecosystem_names = []

        if hasattr(self, 'id') and self.id:
            db = SessionLocal()
            try:
                # Get scheduled tasks from latest release manifest
                result = db.execute(
                    text("""
                        SELECT manifest_json FROM job_releases
                        WHERE template_id = :template_id
                        ORDER BY created_at DESC LIMIT 1
                    """),
                    {"template_id": self.id}
                ).fetchone()
                if result and result[0]:
                    scheduled_tasks = result[0].get("scheduled_tasks", [])

                # Count installs
                install_result = db.execute(
                    text("""
                        SELECT COUNT(DISTINCT ji.id) as install_count
                        FROM job_installs ji
                        JOIN job_releases jr ON jr.id = ji.release_id
                        WHERE jr.template_id = :template_id
                    """),
                    {"template_id": self.id}
                ).fetchone()
                install_count = install_result[0] if install_result else 0

                # Count agent assignments
                agent_result = db.execute(
                    text("""
                        SELECT COUNT(DISTINCT aja.agent_id) as agent_count
                        FROM agent_job_assignments aja
                        JOIN job_installs ji ON ji.id = aja.job_install_id
                        JOIN job_releases jr ON jr.id = ji.release_id
                        WHERE jr.template_id = :template_id
                    """),
                    {"template_id": self.id}
                ).fetchone()
                agent_count = agent_result[0] if agent_result else 0

                # Get ecosystem names where installed (for context)
                eco_result = db.execute(
                    text("""
                        SELECT DISTINCT e.name
                        FROM ecosystems e
                        JOIN job_installs ji ON ji.ecosystem_id = e.id
                        JOIN job_releases jr ON jr.id = ji.release_id
                        WHERE jr.template_id = :template_id
                        LIMIT 5
                    """),
                    {"template_id": self.id}
                ).fetchall()
                ecosystem_names = [r[0] for r in eco_result] if eco_result else []
            finally:
                db.close()

        enabled_tasks = [t for t in scheduled_tasks if t.get("enabled")]

        # Format scheduled tasks with more detail
        task_lines = []
        for t in scheduled_tasks[:8]:
            name = t.get("display_name", t.get("key", "Unknown"))
            desc = t.get("description", "")[:80]
            status = "enabled" if t.get("enabled") else "disabled"
            cadence = t.get("cadence", {}).get("cron", "manual")
            task_lines.append(f"- {name} [{status}]: {desc} (schedule: {cadence})")

        # Build assignability explanation
        assignability_map = {
            "any_agent": "Can be assigned to any agent",
            "platform_agents_only": "Only for platform agents (platform infrastructure)",
            "non_platform_only": "Only for tenant agents (not platform agents)",
            # Back-compat: pre-rename values may persist on un-migrated rows
            "system_agents_only": "Only for platform agents (platform infrastructure)",
            "non_system_only": "Only for tenant agents (not platform agents)",
        }
        assignability_desc = assignability_map.get(self.assignability, self.assignability)

        return f"""
Job Template: {self.display_name}
Slug: {self.slug}
Category: {self.category or 'uncategorized'}

DESCRIPTION:
{self.description or 'No description provided'}

CAPABILITIES PROVIDED:
Tools ({len(tools)}): {', '.join(tools[:15]) if tools else 'None specified'}
{f'Excluded Tools: {", ".join(excluded_tools[:10])}' if excluded_tools else ''}
Workflows ({len(workflows)}): {', '.join(workflows[:10]) if workflows else 'None specified'}
{f'Workflow Categories: {", ".join(workflow_categories)}' if workflow_categories else ''}

MCP Server Requirements ({len(mcp_reqs)}):
{chr(10).join(f'- {r}' for r in mcp_reqs) if mcp_reqs else '- No specific server requirements'}

AUTOMATED BEHAVIORS:
Scheduled Tasks ({len(enabled_tasks)} active, {len(scheduled_tasks)} total):
{chr(10).join(task_lines) if task_lines else '- No scheduled tasks'}

USAGE & ADOPTION:
- Installed in {install_count} ecosystem(s){f': {", ".join(ecosystem_names)}' if ecosystem_names else ''}
- Assigned to {agent_count} agent(s)
- Assignability: {assignability_desc}
- Visibility: {self.visibility}
- Published: {'Yes' if self.is_published else 'No (internal/draft)'}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "job_template"

class JobRelease(Base):
    """
    Immutable, versioned snapshot of a JobTemplate.

    This prevents “mutable jobs” from breaking installed ecosystems over time.
    """
    __tablename__ = "job_releases"
    __table_args__ = (
        UniqueConstraint("template_id", "version", name="uq_job_release_template_version"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    template_id = Column(Integer, ForeignKey("job_templates.id"), nullable=False, index=True)
    version = Column(String(40), nullable=False)

    # Immutable manifest (copy of effective config at publish-time)
    manifest_json = Column(JSONB, default={}, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    template = relationship("JobTemplate", foreign_keys=[template_id])

class JobInstall(Base):
    """
    Ecosystem-local install of a JobRelease.
    """
    __tablename__ = "job_installs"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "release_id", name="uq_job_install_ecosystem_release"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    release_id = Column(Integer, ForeignKey("job_releases.id"), nullable=False, index=True)

    # Status: installed|disabled|error
    status = Column(String(30), default="installed", nullable=False, index=True)

    # Optional per-ecosystem overrides (does not include secrets)
    install_config_overrides = Column(JSONB, default={}, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    release = relationship("JobRelease", foreign_keys=[release_id])

class AgentJobAssignment(Base):
    """
    Polymorphic job assignment - assigns jobs to agents, teams, or roles.

    This enables hierarchical job inheritance:
    - Role assignments: All agents holding a role inherit these jobs
    - Team assignments: All team members inherit these jobs
    - Agent assignments: Direct assignment to specific agent (highest specificity)

    Resolution order for an agent's effective jobs:
    1. Direct agent assignments (highest priority)
    2. Team assignments (inherited by team members)
    3. Role assignments (inherited by role holders via OrgRoleInstall)

    Exactly one of agent_id, team_id, or org_role_id must be set (enforced by check constraint).
    """
    __tablename__ = "agent_job_assignments"
    __table_args__ = (
        # Unique constraints for each assignee type (partial uniqueness)
        UniqueConstraint(
            "agent_id", "job_install_id",
            name="uq_job_assignment_agent",
        ),
        UniqueConstraint(
            "team_id", "job_install_id",
            name="uq_job_assignment_team",
        ),
        UniqueConstraint(
            "org_role_id", "job_install_id",
            name="uq_job_assignment_role",
        ),
        # Check constraint: exactly one assignee must be set
        CheckConstraint(
            "(CASE WHEN agent_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN team_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN org_role_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="ck_job_assignment_single_assignee"
        ),
        # Indexes
        Index("ix_agent_job_assignments_agent_id_stack_order", "agent_id", "stack_order"),
        # Note: team_id and org_role_id indexes auto-created via index=True on columns
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_install_id = Column(Integer, ForeignKey("job_installs.id", ondelete="CASCADE"), nullable=False, index=True)

    # Polymorphic assignee - exactly one must be set
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True)
    team_id = Column(Integer, ForeignKey("teams.id", ondelete="CASCADE"), nullable=True, index=True)
    org_role_id = Column(Integer, ForeignKey("org_roles.id", ondelete="CASCADE"), nullable=True, index=True)

    # Assignment metadata
    stack_order = Column(Integer, default=0, nullable=False)
    assignment_overrides = Column(JSONB, default={}, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    team = relationship("Team", foreign_keys=[team_id])
    org_role = relationship("OrgRole", foreign_keys=[org_role_id])
    job_install = relationship("JobInstall", foreign_keys=[job_install_id])

    @property
    def assignee_type(self) -> str:
        """Return the type of assignee: 'agent', 'team', or 'role'."""
        if self.agent_id is not None:
            return "agent"
        elif self.team_id is not None:
            return "team"
        elif self.org_role_id is not None:
            return "role"
        return "unknown"

    @property
    def assignee_id(self) -> int | None:
        """Return the ID of the assignee."""
        return self.agent_id or self.team_id or self.org_role_id

    def to_dict(self) -> dict:
        """Serialize assignment for API responses."""
        return {
            "id": self.id,
            "job_install_id": self.job_install_id,
            "assignee_type": self.assignee_type,
            "agent_id": self.agent_id,
            "team_id": self.team_id,
            "org_role_id": self.org_role_id,
            "stack_order": self.stack_order,
            "assignment_overrides": self.assignment_overrides or {},
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

# Alias for clarity when using polymorphic features
JobAssignment = AgentJobAssignment

class AgentToolConfig(Base):
    """
    Per-agent tool configuration including custom prompts for tool usage.

    Stores agent-specific customizations for how tools should be used,
    including when-to-use prompts, how-to-use prompts, and system prompt additions.

    This enables different agents to have different guidance for the same tool,
    allowing for specialized tool usage patterns per agent persona.
    """
    __tablename__ = "agent_tool_configs"
    __table_args__ = (
        UniqueConstraint('agent_id', 'tool_name', name='uq_agent_tool_config'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    tool_name = Column(String(200), nullable=False, index=True)

    # Tool enablement
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.is_enabled``; ``is_active`` is canonical.
    is_enabled = synonym("is_active")

    # Custom prompts for this agent's use of this tool
    when_to_use_prompt = Column(Text, nullable=True)  # When should the agent use this tool?
    how_to_use_prompt = Column(Text, nullable=True)   # How should the agent use this tool?
    system_prompt_addition = Column(Text, nullable=True)  # Additional system prompt guidance

    # Tool-specific configuration overrides (JSON)
    config_overrides = Column(JSONB, default={}, nullable=True)

    # Priority for tool selection (higher = more likely to be suggested)
    priority = Column(Integer, default=0, nullable=False)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    agent = relationship("Agent", back_populates="tool_configs")

class MCPDiscoveredTool(Base):
    """
    Stores discovered tools from MCP servers for caching and analysis.
    """
    __tablename__ = "mcp_discovered_tools"
    __table_args__ = (
        UniqueConstraint('server_instance_id', 'tool_name', name='uq_server_tool'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    server_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id"), nullable=False)
    tool_name = Column(String(200), nullable=False, index=True)
    description = Column(Text, nullable=True)
    input_schema = Column(JSONB, nullable=True)
    output_schema = Column(JSONB, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")

    # MCP 2025-11-25 metadata fields — surfaced by servers via tools/list
    # and extracted by discover_tools. Used to drive client UX (destructive
    # action confirmation dialogs, read-only badges, progress spinners,
    # MCP Apps UI rendering, etc.).
    #
    # title: human-readable display label (distinct from the wire-protocol
    #     tool_name which is used for invocation).
    # annotations: MCP ToolAnnotations dict — readOnlyHint, destructiveHint,
    #     idempotentHint, openWorldHint, title. Clients MUST treat these as
    #     hints from an untrusted server.
    # icons: list of icon URIs or Icon dicts for display.
    # meta: arbitrary extension dict (MCP Apps ui.resourceUri, LaborForge
    #     extended hints like progress/estimatedDuration/cacheable that
    #     aren't in the base ToolAnnotations spec).
    title = Column(String(200), nullable=True)
    annotations = Column(JSONB, nullable=True)
    icons = Column(JSONB, nullable=True)
    meta = Column(JSONB, nullable=True)

    # Per-tool action point cost override (null = use server's base_action_point_cost)
    # Allows expensive tools to have higher costs than their server's default
    action_point_cost = Column(Integer, nullable=True)

    # Tool-approval gate metadata, populated from the @mcp_tool decorator's
    # approval_required / approval_tags / approval_context fields during
    # discovery. The dispatcher (``modules.mcp.client_manager.call_tool``)
    # reads these to decide whether a call needs to route through
    # ``ApprovalGateService.gate_tool_call`` before executing.
    #
    # approval_required: True iff the tool author flagged the tool as
    #     needing operator (or auto-rule) approval per call.
    # approval_tags: free-form audit tags ("destructive", "publish",
    #     "external_send") that ecosystem-level auto-approval rules
    #     pattern-match against.
    # approval_context: human-readable framing surfaced to operators
    #     when the call is gated. Mirrors the decorator value.
    approval_required = Column(Boolean, default=False, nullable=False, server_default="false")
    approval_tags = Column(JSONB, nullable=True)
    approval_context = Column(Text, nullable=True)

    # Payment-gate metadata, populated from the @mcp_tool decorator's
    # payment_required / payment_cents / payment_currency /
    # payment_description / payment_basis / payment_tags fields during
    # discovery. The dispatcher (``modules.mcp.client_manager.call_tool``)
    # reads these to decide whether a call needs to route through
    # ``PaymentGateService.gate_payment_call`` before executing.
    #
    # payment_required: True iff the tool author flagged the tool as
    #     needing payment (or, in placeholder_only mode, a placeholder
    #     acknowledgement) before each call executes.
    # payment_cents: decorator-default amount in minor units (cents
    #     for USD). NULL when payment_required=False or the tool
    #     leaves resolution entirely to the cascading config.
    # payment_currency: ISO 4217 code (lowercase) — "usd", "cad", etc.
    # payment_description: human-readable framing for the pay card.
    # payment_basis: one of {tool_cost, llm_cost, flat, dynamic,
    #     decorator_default}. Drives the "based on Y" message in the
    #     placeholder card.
    # payment_tags: free-form audit tags ("output", "preview",
    #     "premium_action"), used for cascading-config rule matching.
    payment_required = Column(Boolean, default=False, nullable=False, server_default="false")
    payment_cents = Column(Integer, nullable=True)
    payment_currency = Column(String(8), nullable=True)
    payment_description = Column(Text, nullable=True)
    payment_basis = Column(String(32), nullable=True)
    payment_tags = Column(JSONB, nullable=True)

    first_discovered = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    last_discovered = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # DEPRECATED — kept for backwards compat. New code writes to
    # ``embedding_1536`` / ``embedding_1024`` below. This column is
    # ``_float8`` (PG array of floats), never indexed, never populated
    # in production. Will be dropped in a follow-up migration once all
    # callers have moved off it.
    description_embedding = Column(ARRAY(Float), nullable=True)

    # Vector embeddings of the tool's description for capability-aware
    # tool discovery — per-dim columns to support tenants using different
    # embedding models. Same shape as agent_memories and ontology_entities.
    # See docs/architecture/EMBEDDING_ARCHITECTURE_LAUNCH.md.
    embedding_1536 = Column(Vector(1536), nullable=True)
    embedding_1024 = Column(Vector(1024), nullable=True)
    embedding_dim = Column(Integer, nullable=True)
    embedding_model = Column(String(120), nullable=True)  # widened from 100 in same migration
    embedded_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Capability-based tool resolution
    # List of capability tags this tool provides (e.g., ["content.summarize", "content.create"])
    # Populated during discovery via CapabilityInferrer
    # Used for capability-based agent tool resolution (alternative to explicit tool names)
    capabilities = Column(JSONB, default=[], nullable=True)

    # Relationships
    server_instance = relationship("MCPServerInstance")

class ToolProfile(Base):
    """
    Profile for tool categorization and selection behavior.

    Enables semantic tool selection by categorizing tools into tiers:
    - core: Always available (memory, search, etc.)
    - dynamic: Selected via semantic similarity
    - specialized: Only available via explicit search

    MULTI-TENANT: Profiles can be ecosystem-specific or platform-wide (ecosystem_id=NULL).
    """
    __tablename__ = 'tool_profiles'
    __table_args__ = (
        UniqueConstraint('tool_name', 'ecosystem_id', name='uq_tool_profile_eco'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, index=True)
    tool_name = Column(String(200), nullable=False, index=True)
    server_instance_id = Column(Integer, ForeignKey('mcp_server_instances.id', ondelete='CASCADE'), nullable=True)

    # Tool tier: 'core' (always available), 'dynamic' (semantic selection), 'specialized' (on-demand)
    tier = Column(String(20), default='dynamic', nullable=False, index=True)

    # Category for grouping (memory, search, admin, content, etc.)
    category = Column(String(100), nullable=True, index=True)

    # Token estimation for budget calculations
    avg_schema_tokens = Column(Integer, default=300)

    # Usage statistics for optimization
    call_count = Column(Integer, default=0)
    success_rate = Column(Float, default=1.0)

    # Keywords that trigger this tool (e.g., ["remember", "recall", "save"])
    trigger_keywords = Column(JSONB, nullable=True)

    # Explicit capability tags (overrides inference from MCPDiscoveredTool)
    # Use for manually curated capability assignments
    capabilities = Column(JSONB, default=[], nullable=True)

    # Ecosystem scope (NULL = platform-wide default)
    ecosystem_id = Column(Integer, ForeignKey('ecosystems.id', ondelete='CASCADE'), nullable=True, index=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", backref="tool_profiles")
    server_instance = relationship("MCPServerInstance", backref="tool_profiles")

class MCPDiscoveredResource(Base):
    """
    Stores discovered resources from MCP servers.

    Resources are data endpoints that MCP servers expose for reading,
    such as configuration files, database schemas, or API documentation.

    Following the MCP specification:
    - Resources have URIs for identification
    - Resources may have MIME types
    - Resources can be read on demand
    """
    __tablename__ = "mcp_discovered_resources"
    __table_args__ = (
        UniqueConstraint('server_instance_id', 'uri', name='uq_server_resource'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    server_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id"), nullable=False)
    uri = Column(String(500), nullable=False, index=True)  # Resource URI (e.g., "config://app/settings")
    name = Column(String(200), nullable=False)  # Human-readable name
    description = Column(Text, nullable=True)
    mime_type = Column(String(100), nullable=True)  # e.g., "application/json", "text/plain"

    # Resource metadata
    size_bytes = Column(Integer, nullable=True)  # Approximate size if known
    is_template = Column(Boolean, default=False, nullable=False)  # URI template with parameters
    uri_template_params = Column(JSONB, nullable=True)  # Parameters for URI templates

    # Caching
    cached_content = Column(Text, nullable=True)  # Cached content for small resources
    cache_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_fetched = Column(TIMESTAMP(timezone=True), nullable=True)

    # Status
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    first_discovered = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    last_discovered = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    server_instance = relationship("MCPServerInstance", backref="discovered_resources")

class MCPDiscoveredPrompt(Base):
    """
    Stores discovered prompts from MCP servers.

    Prompts are pre-defined templates that can be used to generate
    structured requests to agents, with support for arguments.

    Following the MCP specification:
    - Prompts have names and descriptions
    - Prompts can have arguments with types and descriptions
    - Prompts return messages that can be sent to LLMs
    """
    __tablename__ = "mcp_discovered_prompts"
    __table_args__ = (
        UniqueConstraint('server_instance_id', 'prompt_name', name='uq_server_prompt'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    server_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id"), nullable=False)
    prompt_name = Column(String(200), nullable=False, index=True)  # Unique name within server
    description = Column(Text, nullable=True)

    # Arguments schema
    arguments = Column(JSONB, nullable=True)  # List of {name, description, required, type}

    # Cached prompt template (if static)
    cached_messages = Column(JSONB, nullable=True)  # Cached message templates

    # Status
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    first_discovered = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    last_discovered = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    server_instance = relationship("MCPServerInstance", backref="discovered_prompts")

class MCPToolCallLog(Base):
    """
    Audit log of all MCP tool calls for tracking, debugging, and rate limiting.
    """
    __tablename__ = "mcp_tool_call_logs"
    __table_args__ = {"extend_existing": True}
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    mcp_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id"), nullable=False)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    tool_name = Column(String(200), nullable=False, index=True)
    arguments = Column(JSONB, default={}, nullable=True)
    result = Column(JSONB, nullable=True)
    success = Column(Boolean, nullable=False)
    error_message = Column(Text, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    timestamp = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)

    # Enhanced error tracking for diagnostics
    error_type = Column(String(50), nullable=True, index=True)  # "timeout", "validation", "mcp_error", "auth", "rate_limit"
    retries = Column(Integer, default=0, nullable=False)  # Number of retry attempts

    # Action point tracking for cost analytics
    action_point_cost = Column(Integer, nullable=True)  # Cost charged for this tool call
    cost_exempt = Column(Boolean, default=False, nullable=False)  # Was this call exempt from cost?

    # Observability correlation spine: OpenTelemetry trace_id of the turn that
    # invoked this tool, so a turn's tool calls join to its Message + cost rows
    # by id. Stamped in _log_tool_call from the current trace context.
    trace_id = Column(String(64), nullable=True, index=True)

    # Relationships
    agent = relationship("Agent")
    ecosystem = relationship("Ecosystem")
    mcp_instance = relationship("MCPServerInstance", back_populates="tool_calls")
    conversation = relationship("Conversation")

class MCPSession(Base):
    """
    Session state for MCP 2025-11-25 Streamable HTTP transport.

    Tracks client sessions for resumability and state persistence.
    Sessions are identified by unique session_id and linked to ecosystems.

    MCP 2025-11-25 Features:
    - Session creation via /initialize endpoint
    - Session resumption via MCP-Session-Id header
    - Event replay via Last-Event-ID header
    - TTL-based automatic expiration

    Multi-Tenant Security:
    - user_id: Links session to authenticated user (null for anonymous)
    - auth_level: Tracks authentication state for capability gating
    - ecosystem_id: Tenant isolation - all operations scoped to ecosystem

    References:
    - https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
    """
    __tablename__ = "mcp_sessions"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), unique=True, nullable=False, index=True)

    # Links to server and ecosystem
    server_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Multi-tenant auth binding
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    auth_level = Column(String(20), default="anonymous", nullable=False)  # anonymous, authenticated, elevated

    # Protocol version negotiated during /initialize
    protocol_version = Column(String(20), default="2025-11-25", nullable=False)

    # Last event ID for resumability
    last_event_id = Column(String(64), nullable=True)

    # Arbitrary session state (JSON)
    state = Column(JSONB, default={}, nullable=False)

    # Client information from /initialize request
    client_info = Column(JSONB, default={}, nullable=True)

    # Negotiated capabilities
    capabilities = Column(JSONB, default={}, nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False, index=True)

    # Relationships
    server_instance = relationship("MCPServerInstance", backref="sessions")
    ecosystem = relationship("Ecosystem")
    user = relationship("User")

class MCPTask(Base):
    """
    Async task state for MCP 2025-11-25 Tasks primitive.

    Tracks long-running MCP operations that are executed asynchronously.
    Integrates with Celery for background execution.

    Task States:
    - working: Task is in progress
    - input_required: Task needs user input (elicitation)
    - completed: Task finished successfully
    - failed: Task failed with error
    - cancelled: Task was cancelled

    References:
    - https://modelcontextprotocol.io/specification/2025-11-25/server/tools
    - https://workos.com/blog/mcp-async-tasks-ai-agent-workflows
    """
    __tablename__ = "mcp_tasks"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(64), unique=True, nullable=False, index=True)

    # Session link
    session_id = Column(String(64), ForeignKey("mcp_sessions.session_id"), nullable=True)

    # Task metadata
    tool_name = Column(String(200), nullable=False)
    arguments = Column(JSONB, default={}, nullable=True)

    # State
    state = Column(String(32), nullable=False, default="working", index=True)  # working, input_required, completed, failed, cancelled
    progress = Column(Float, nullable=True)  # 0.0 to 1.0
    message = Column(Text, nullable=True)  # Status message

    # Result data
    result = Column(JSONB, nullable=True)  # Successful result
    error = Column(JSONB, nullable=True)  # Error details
    structured_content = Column(JSONB, nullable=True)  # Structured output

    # Celery integration
    celery_task_id = Column(String(64), nullable=True, index=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False, index=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    session = relationship("MCPSession", backref="tasks")

# =============================================================================
# LOGGING
# =============================================================================
# LogEntry: Database-backed structured log entries
# DetailedLogContext: Extended context for log entries
# LogAggregation: Pre-aggregated log statistics
# =============================================================================

class LogEntry(Base):
    """
    Database-backed log entries for structured logging with distributed tracing.
    Replaces file-based logging with queryable, indexed database storage.
    
    Distributed Tracing:
    - trace_id: Groups all logs for a single user request across services
    - span_id: Identifies each step/operation in the request
    - parent_span_id: Creates parent-child hierarchy for nested operations
    """
    __tablename__ = "log_entries"
    __table_args__ = {"extend_existing": True}
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    log_id = Column(String(36), unique=True, nullable=False, index=True)
    timestamp = Column(TIMESTAMP(timezone=True), nullable=False, index=True, server_default=func.now())
    level = Column(Integer, nullable=False, index=True)  # 10=DEBUG, 20=INFO, 30=WARNING, 40=ERROR, 50=CRITICAL
    message = Column(Text, nullable=False)
    logger = Column(String(255), nullable=True, index=True)
    category = Column(String(50), nullable=True, index=True)
    severity = Column(String(20), nullable=True, index=True)
    error_type = Column(String(50), nullable=True, index=True)
    
    # Multi-tenant isolation
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    log_scope = Column(String(20), nullable=True, index=True)  # 'ecosystem', 'request', 'global', 'multi_ecosystem'
    tenant_isolated = Column(Boolean, default=False, nullable=False)
    
    # Distributed Tracing (OpenTelemetry-compatible)
    trace_id = Column(String(32), nullable=True, index=True)  # 128-bit trace ID (hex)
    span_id = Column(String(16), nullable=True, index=True)  # 64-bit span ID (hex)
    parent_span_id = Column(String(16), nullable=True, index=True)  # Parent span for hierarchy
    operation_name = Column(String(255), nullable=True, index=True)  # e.g., "agent_chat", "tool_execution", "llm_call"
    
    # Context IDs for tracing (legacy, kept for backward compatibility)
    request_id = Column(String(36), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True)
    session_id = Column(String(255), nullable=True)
    
    # Workflow/Task context
    workflow_id = Column(String(255), nullable=True, index=True)  # Workflow execution ID
    task_id = Column(String(255), nullable=True, index=True)  # Task execution ID
    
    # LLM context
    provider = Column(String(50), nullable=True)
    model = Column(String(100), nullable=True)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    total_tokens = Column(Integer, nullable=True)
    cost = Column(DECIMAL(10, 6), nullable=True)  # Cost in USD (up to $9999.999999)
    
    # Tool execution context
    tool_name = Column(String(100), nullable=True, index=True)
    tool_input = Column(JSONB, nullable=True)
    tool_output = Column(JSONB, nullable=True)
    tool_success = Column(Boolean, nullable=True)
    
    # Performance metrics
    duration_ms = Column(Float, nullable=True)
    status_code = Column(String(50), nullable=True)  # HTTP status codes or severity levels
    
    # Additional context (JSON)
    context = Column(JSONB, nullable=True)
    
    # Flags
    has_details = Column(Boolean, default=False)
    is_retryable = Column(Boolean, nullable=True)
    success = Column(Boolean, nullable=True)  # Overall operation success
    
    # Relationships
    ecosystem = relationship("Ecosystem")
    user = relationship("User")
    agent = relationship("Agent")
    conversation = relationship("Conversation")
    detailed_context_rel = relationship("DetailedLogContext", back_populates="log_entry", uselist=False, cascade="all, delete-orphan")

class DetailedLogContext(Base):
    """
    Detailed context for log entries (stored separately for performance).
    """
    __tablename__ = "detailed_log_context"
    __table_args__ = {"extend_existing": True}
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    log_id = Column(String(36), ForeignKey("log_entries.log_id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    detailed_context = Column(JSONB, nullable=False)
    traceback = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    
    # Relationships
    log_entry = relationship("LogEntry", back_populates="detailed_context_rel")

class LogAggregation(Base):
    """
    Pre-computed log statistics for fast dashboard queries.
    """
    __tablename__ = "log_aggregations"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', 'aggregation_date', 'aggregation_hour', name='uq_log_aggregations_key'),
        {"extend_existing": True}
    )
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    aggregation_date = Column(Date, nullable=False, index=True)
    aggregation_hour = Column(Integer, nullable=True)  # 0-23, NULL for daily aggregation
    
    # Error counts
    total_errors = Column(Integer, default=0)
    critical_errors = Column(Integer, default=0)
    retryable_errors = Column(Integer, default=0)
    
    # Breakdown by category
    errors_by_category = Column(JSONB, nullable=True)
    errors_by_severity = Column(JSONB, nullable=True)
    errors_by_type = Column(JSONB, nullable=True)
    
    # Performance metrics
    avg_response_time_ms = Column(Float, nullable=True)
    total_requests = Column(Integer, default=0)
    success_rate = Column(Float, nullable=True)
    
    # Updated timestamp
    updated_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    
    # Relationships
    ecosystem = relationship("Ecosystem")

# =============================================================================
# WORKFLOWS
# =============================================================================
# LangGraphWorkflow: Visual workflow definitions
# WorkflowVersion: Versioned workflow snapshots
# WorkflowExecution: Workflow execution records
# WorkflowNodeExecution: Individual node execution within workflows
# =============================================================================

class LangGraphWorkflow(Base):
    """
    Visual workflow definition using LangGraph.
    Stores both ReactFlow (UI) and LangGraph (execution) representations.
    """
    __tablename__ = "langgraph_workflows"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', 'slug', name='uq_workflow_ecosystem_slug'),
        CheckConstraint(
            "circuit_breaker_state IN ('closed', 'open', 'half_open')",
            name="ck_langgraph_workflows_circuit_breaker_state",
        ),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    slug = Column(String(255), nullable=False, index=True)
    canonical_id = Column(String(512), nullable=True, index=True)  # Cross-instance identity: "{package_path}:{slug}"
    description = Column(Text, nullable=True)

    # Workflow definitions (both representations stored)
    reactflow_definition = Column(JSONB, nullable=False)  # ReactFlow visual editor JSON
    langgraph_definition = Column(JSONB, nullable=False)  # Compiled LangGraph config
    
    # Execution configuration
    is_active = Column(Boolean, default=True, nullable=False)
    is_public = Column(Boolean, default=False, nullable=False, index=True)  # If True and ecosystem_id=1, available to all ecosystems
    is_system = Column(Boolean, default=False, nullable=False, index=True)  # If True, workflow is system-managed and read-only (except fork)
    is_template = Column(Boolean, default=False, nullable=False, index=True)  # If True, workflow is a reusable template
    template_category = Column(String(50), nullable=True, index=True)  # "automation", "analysis", "content", etc.
    template_description = Column(Text, nullable=True)  # Longer description for template marketplace
    schedule_cron = Column(String(100), nullable=True)  # Cron expression for scheduled runs
    timeout_seconds = Column(Integer, default=3600, nullable=False)  # Max execution time
    max_retries = Column(Integer, default=3, nullable=False)  # Retry failed workflows
    
    # Metadata
    version = Column(Integer, default=1, nullable=False)  # Workflow version number
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    last_executed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    execution_count = Column(Integer, default=0, nullable=False)
    
    # Multi-agent workflow fields
    workflow_category = Column(String(50), default="standard", nullable=False, index=True)  # "standard", "multi_agent", "automation", etc.
    conversation_integration = Column(Boolean, default=False, nullable=False)  # True if workflow creates conversations
    participant_config = Column(JSONB, nullable=True)  # Multi-agent specific configuration (min/max participants, etc.)
    
    # Subworkflow support
    can_be_called_as_subworkflow = Column(Boolean, default=False, nullable=False)  # True if workflow can be called from other workflows
    input_schema = Column(JSONB, nullable=True)  # Input schema for subworkflow calls
    output_schema = Column(JSONB, nullable=True)  # Output schema for subworkflow results

    # Cost controls (budget limits for runtime enforcement)
    cost_controls = Column(JSONB, nullable=True)  # {max_tokens, max_cost_usd, max_llm_calls, on_budget_exceeded: halt|warn_continue|degrade}

    # Fork tracking
    forked_from_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="SET NULL"), nullable=True)
    fork_depth = Column(Integer, default=0, nullable=False)  # How many forks deep this is

    # Discovery metadata (Phase 4)
    tags = Column(JSONB, default=list, nullable=False)  # Searchable tags ["automation", "multi-agent"]
    preview_image_url = Column(String(512), nullable=True)  # Visual preview for marketplace
    complexity_rating = Column(Integer, nullable=True)  # 1-5 scale
    estimated_cost_per_run = Column(Numeric(10, 4), nullable=True)  # USD estimate
    required_capabilities = Column(JSONB, default=list, nullable=False)  # ["mcp.search", "llm.gpt4"]
    supported_providers = Column(JSONB, default=list, nullable=False)  # ["openai", "anthropic"]

    # Self-healing configuration (Phase 10 - Gold Standard)
    auto_rollback_enabled = Column(Boolean, default=False, nullable=False)  # Enable automatic rollback on failures
    auto_rollback_threshold = Column(Numeric(4, 2), default=0.3, nullable=False)  # Failure rate threshold (0.0-1.0)
    auto_rollback_window_minutes = Column(Integer, default=60, nullable=False)  # Time window for failure rate calculation
    circuit_breaker_enabled = Column(Boolean, default=False, nullable=False)  # Enable circuit breaker pattern
    circuit_breaker_max_failures = Column(Integer, default=5, nullable=False)  # Max consecutive failures before tripping
    circuit_breaker_reset_seconds = Column(Integer, default=300, nullable=False)  # Time before resetting circuit breaker
    circuit_breaker_state = Column(String(20), default="closed", nullable=False)  # closed, open, half_open
    circuit_breaker_last_failure = Column(TIMESTAMP(timezone=True), nullable=True)  # Last failure timestamp
    circuit_breaker_failure_count = Column(Integer, default=0, nullable=False)  # Current consecutive failures

    # Approval workflow configuration
    requires_approval = Column(Boolean, default=False, nullable=False)  # Require approval for deployments
    approval_policy = Column(JSONB, nullable=True)  # {"min_approvers": 1, "allowed_approvers": [...]}

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    executions = relationship("WorkflowExecution", back_populates="workflow", cascade="all, delete-orphan")
    versions = relationship("WorkflowVersion", foreign_keys="[WorkflowVersion.workflow_id]", cascade="all, delete-orphan", order_by="WorkflowVersion.version_number.desc()")
    forked_from = relationship("LangGraphWorkflow", remote_side="LangGraphWorkflow.id", foreign_keys=[forked_from_id], backref="forks")

    def to_summary_text(self) -> str:
        """Serialize workflow for summarization."""
        # Extract node information from langgraph definition
        lg_def = self.langgraph_definition or {}
        nodes = lg_def.get("nodes", [])
        edges = lg_def.get("edges", [])

        node_descriptions = []
        for node in nodes[:10]:
            node_type = node.get("type", "unknown")
            node_name = node.get("name", node.get("id", "unnamed"))
            node_desc = node.get("description", "")[:60]
            node_descriptions.append(f"- {node_name} ({node_type}): {node_desc}" if node_desc else f"- {node_name} ({node_type})")

        # Get execution stats
        success_count = 0
        fail_count = 0
        if self.executions:
            for ex in self.executions[-100:]:  # Last 100 executions
                if ex.status == "completed":
                    success_count += 1
                elif ex.status == "failed":
                    fail_count += 1

        schedule_info = f"Scheduled: {self.schedule_cron}" if self.schedule_cron else "Manual trigger only"

        return f"""
Workflow: {self.name}
Slug: {self.slug}
Description: {self.description or 'No description provided'}

Configuration:
- Category: {self.workflow_category}
- Version: {self.version}
- Active: {'Yes' if self.is_active else 'No'}
- Public: {'Yes' if self.is_public else 'No'}
- System Workflow: {'Yes' if self.is_system else 'No'}
- {schedule_info}
- Timeout: {self.timeout_seconds}s
- Max Retries: {self.max_retries}

Structure:
- Nodes: {len(nodes)}
- Edges: {len(edges)}
- Can be Subworkflow: {'Yes' if self.can_be_called_as_subworkflow else 'No'}
- Creates Conversations: {'Yes' if self.conversation_integration else 'No'}

Nodes:
{chr(10).join(node_descriptions) if node_descriptions else '- No nodes defined'}

Execution History:
- Total Runs: {self.execution_count}
- Recent Successes: {success_count}
- Recent Failures: {fail_count}
- Last Executed: {self.last_executed_at or 'Never'}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "workflow"

class WorkflowVersion(Base):
    """
    Historical versions of workflows for rollback and audit.
    Tracks changes to workflow definitions over time.
    """
    __tablename__ = "workflow_versions"
    __table_args__ = (
        Index('ix_workflow_versions_workflow_id', 'workflow_id'),
        Index('ix_workflow_versions_version_number', 'workflow_id', 'version_number', unique=True),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="CASCADE"), nullable=False)
    version_number = Column(Integer, nullable=False)
    
    # Snapshot of workflow definitions at this version
    reactflow_definition = Column(JSONB, nullable=False)
    langgraph_definition = Column(JSONB, nullable=False)
    
    # Audit trail
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    change_summary = Column(Text, nullable=True)  # What changed in this version
    is_active_version = Column(Boolean, default=False, nullable=False)  # Current active version
    
    # Relationships
    workflow = relationship("LangGraphWorkflow", foreign_keys=[workflow_id], overlaps="versions")
    created_by = relationship("User", foreign_keys=[created_by_user_id])

class WorkflowSource(Base):
    """
    Tracks imported workflows from external registries.

    Enables sync policies to keep imported workflows up-to-date
    with their source registries (LangGraph Hub, etc.).
    """
    __tablename__ = "workflow_sources"
    __table_args__ = (
        UniqueConstraint('workflow_id', name='uq_workflow_source_workflow'),
        Index('ix_workflow_sources_registry', 'registry_slug'),
        Index('ix_workflow_sources_sync', 'sync_policy', 'last_synced_at'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="CASCADE"), nullable=False, unique=True)

    # Source identification
    registry_slug = Column(String(100), nullable=False)  # e.g., "langgraph-hub"
    source_slug = Column(String(255), nullable=False)  # Original identifier in registry
    source_version = Column(String(50), nullable=True)  # Version at import time
    source_checksum = Column(String(64), nullable=True)  # SHA-256 for drift detection
    source_url = Column(String(512), nullable=True)  # Direct link to source

    # Sync configuration
    sync_policy = Column(String(50), default="manual", nullable=False)  # manual, daily, weekly, on_access
    last_synced_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_sync_status = Column(String(50), nullable=True)  # success, failed, no_changes
    last_sync_error = Column(Text, nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    workflow = relationship("LangGraphWorkflow", foreign_keys=[workflow_id], backref="source")

class WorkflowExecution(Base):
    """
    Record of a workflow execution with status, timing, and state tracking.
    Provides execution history and debugging information.
    """
    __tablename__ = "workflow_executions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'paused', 'completed', 'failed', 'cancelled')",
            name="ck_workflow_executions_status",
        ),
        {"extend_existing": True},
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="CASCADE"), nullable=False, index=True)

    # Attribution: which ecosystem this execution actually ran for (can differ from the workflow definition's ecosystem)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    
    # Execution metadata
    status = Column(String(50), nullable=False)  # pending, running, paused, completed, failed, cancelled
    trigger_type = Column(String(50), nullable=False, index=True)  # manual, scheduled, webhook, event, mcp_tool, subworkflow, system
    triggered_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    task_id = Column(Integer, ForeignKey("tasks.id"), nullable=True, index=True)  # Link to Task for /tasks visibility
    
    # State & results
    input_state = Column(JSONB, nullable=False)  # Initial workflow input
    output_state = Column(JSONB, nullable=True)  # Final workflow output
    current_node = Column(String(255), nullable=True)  # Last executed node
    execution_trace = Column(JSONB, nullable=True)  # Node-by-node execution log
    checkpoint_data = Column(JSONB, nullable=True)  # LangGraph checkpoint for resume
    
    # Error handling
    error_message = Column(Text, nullable=True)
    error_node = Column(String(255), nullable=True)  # Node that failed
    retry_count = Column(Integer, default=0, nullable=False)
    
    # Performance metrics
    started_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    nodes_executed = Column(Integer, default=0, nullable=False)

    # Cost tracking - aggregated from conversations created during workflow execution
    total_input_tokens = Column(Integer, nullable=True)
    total_output_tokens = Column(Integer, nullable=True)
    total_cost_usd = Column(Numeric(12, 8), nullable=True)
    cost_aggregated_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Parallel execution tracking (Phase 2)
    parent_execution_id = Column(Integer, ForeignKey("workflow_executions.id", ondelete="CASCADE"), nullable=True, index=True)
    spawn_index = Column(Integer, nullable=True)  # Index in parallel spawn (0, 1, 2, ...)
    is_subworkflow = Column(Boolean, default=False, nullable=False)  # True if spawned as subworkflow

    # Relationships
    workflow = relationship("LangGraphWorkflow", back_populates="executions")
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    triggered_by = relationship("User", foreign_keys=[triggered_by_user_id])
    task = relationship("Task", foreign_keys=[task_id])  # Link to Task for visibility
    node_executions = relationship("WorkflowNodeExecution", back_populates="execution", cascade="all, delete-orphan")
    parent_execution = relationship("WorkflowExecution", remote_side="WorkflowExecution.id", foreign_keys=[parent_execution_id], backref="child_executions")

    def to_summary_text(self) -> str:
        """Serialize workflow execution for summarization."""
        import json
        input_summary = json.dumps(self.input_state or {}, indent=2)[:500]
        output_summary = json.dumps(self.output_state or {}, indent=2)[:500]
        
        return f"""
Workflow Execution ID: {self.id}
Workflow: {self.workflow.name if self.workflow else 'Unknown'}
Status: {self.status}
Trigger Type: {self.trigger_type}
Triggered By: {self.triggered_by.username if self.triggered_by else 'System'}
Current Node: {self.current_node or 'N/A'}
Nodes Executed: {self.nodes_executed}
Duration: {self.duration_ms}ms
Retry Count: {self.retry_count}
Started: {self.started_at}
Completed: {self.completed_at or 'Not completed'}
Error: {self.error_message or 'None'}
Error Node: {self.error_node or 'N/A'}

Input State:
{input_summary}

Output State:
{output_summary}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "workflow_execution"

class WorkflowNodeExecution(Base):
    """
    Detailed tracking of individual node executions within a workflow.
    Enables node-level debugging and performance analysis.
    """
    __tablename__ = "workflow_node_executions"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    execution_id = Column(Integer, ForeignKey("workflow_executions.id", ondelete="CASCADE"), nullable=False)
    
    # Node identification
    node_id = Column(String(255), nullable=False)  # Node ID from ReactFlow
    node_type = Column(String(100), nullable=False)  # Node type (agent, http, etc.)
    node_label = Column(String(255), nullable=True)  # Display name
    
    # Node execution
    status = Column(String(50), nullable=False)  # pending, running, completed, failed, skipped
    input_state = Column(JSONB, nullable=True)  # State passed to node
    output_state = Column(JSONB, nullable=True)  # State returned by node
    error_message = Column(Text, nullable=True)
    
    # Timing
    started_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    
    # Sequence
    execution_order = Column(Integer, nullable=True)  # Order in which nodes executed
    
    # Relationships
    execution = relationship("WorkflowExecution", back_populates="node_executions")

class WorkflowMetricsSnapshot(Base):
    """
    Aggregated workflow metrics snapshot for trend analysis.

    Captures periodic rollups of workflow execution metrics to enable
    historical trend analysis, performance monitoring, and capacity planning.
    Created by scheduled aggregation tasks (hourly/daily).
    """
    __tablename__ = "workflow_metrics_snapshots"
    __table_args__ = (
        Index('ix_workflow_metrics_snapshot_time', 'snapshot_time'),
        Index('ix_workflow_metrics_ecosystem', 'ecosystem_id', 'snapshot_time'),
        Index('ix_workflow_metrics_workflow', 'workflow_id', 'snapshot_time'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Scope
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="CASCADE"), nullable=True)

    # Time window
    snapshot_time = Column(TIMESTAMP(timezone=True), nullable=False, index=True)
    period_type = Column(String(20), nullable=False)  # hourly, daily, weekly
    period_start = Column(TIMESTAMP(timezone=True), nullable=False)
    period_end = Column(TIMESTAMP(timezone=True), nullable=False)

    # Execution counts
    total_executions = Column(Integer, default=0, nullable=False)
    successful_executions = Column(Integer, default=0, nullable=False)
    failed_executions = Column(Integer, default=0, nullable=False)
    cancelled_executions = Column(Integer, default=0, nullable=False)

    # Duration metrics (milliseconds)
    avg_duration_ms = Column(Integer, nullable=True)
    min_duration_ms = Column(Integer, nullable=True)
    max_duration_ms = Column(Integer, nullable=True)
    p50_duration_ms = Column(Integer, nullable=True)  # Median
    p95_duration_ms = Column(Integer, nullable=True)
    p99_duration_ms = Column(Integer, nullable=True)

    # Cost metrics
    total_cost_usd = Column(Numeric(12, 6), default=0, nullable=False)
    avg_cost_per_execution = Column(Numeric(10, 6), nullable=True)
    total_input_tokens = Column(BigInteger, default=0, nullable=False)
    total_output_tokens = Column(BigInteger, default=0, nullable=False)

    # Node metrics
    total_nodes_executed = Column(Integer, default=0, nullable=False)
    avg_nodes_per_execution = Column(Numeric(8, 2), nullable=True)

    # Trigger breakdown (JSON: {"manual": 10, "scheduled": 5, ...})
    trigger_breakdown = Column(JSONB, default=dict, nullable=False)

    # Error breakdown (JSON: {"NodeExecutionError": 3, "TimeoutError": 1, ...})
    error_breakdown = Column(JSONB, default=dict, nullable=False)

    # Top slow nodes (JSON: [{"node_type": "agent_call", "avg_ms": 5000}, ...])
    top_slow_nodes = Column(JSONB, default=list, nullable=False)

    # Comparison metrics (vs previous period)
    execution_change_pct = Column(Numeric(8, 2), nullable=True)  # +/- percentage
    cost_change_pct = Column(Numeric(8, 2), nullable=True)
    duration_change_pct = Column(Numeric(8, 2), nullable=True)

    # Metadata
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    workflow = relationship("LangGraphWorkflow", foreign_keys=[workflow_id])

# =============================================================================
# WORKFLOW GOLD STANDARD - AGENT SELF-SERVICE (Phase 10)
# =============================================================================
# AgentWorkflowAssignment: Direct agent-workflow access (beyond job policies)
# WorkflowApproval: Human-in-loop approval for workflow deployments
# WorkflowTestRun: Dry-run execution history for validation
# =============================================================================

class AgentWorkflowAssignment(Base):
    """
    Direct agent-to-workflow assignment for explicit access control.

    Complements job-based workflow policies by allowing direct assignment
    of workflows to specific agents. Agents can access workflows through:
    1. Job policy (workflow_policy in JobTemplate)
    2. Direct assignment (this table)
    3. Public/system workflows (always accessible)
    """
    __tablename__ = "agent_workflow_assignments"
    __table_args__ = (
        UniqueConstraint('agent_id', 'workflow_id', name='uq_agent_workflow_assignment'),
        Index('ix_agent_workflow_agent', 'agent_id'),
        Index('ix_agent_workflow_workflow', 'workflow_id'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="CASCADE"), nullable=False)

    # Assignment metadata
    assigned_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    assigned_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Permissions
    can_execute = Column(Boolean, default=True, nullable=False)  # Can run the workflow
    can_modify = Column(Boolean, default=False, nullable=False)  # Can fork/modify
    can_deploy = Column(Boolean, default=False, nullable=False)  # Can deploy versions
    can_delete = Column(Boolean, default=False, nullable=False)  # Can delete the workflow

    # Usage tracking
    last_executed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    execution_count = Column(Integer, default=0, nullable=False)

    # Expiration (optional)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Notes
    assignment_reason = Column(Text, nullable=True)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    workflow = relationship("LangGraphWorkflow", foreign_keys=[workflow_id])
    assigned_by = relationship("User", foreign_keys=[assigned_by_user_id])

class WorkflowApproval(Base):
    """
    Human-in-loop approval workflow for workflow deployments.

    Implements approval gates for critical workflow operations:
    - Deploying new versions to production
    - Enabling auto-rollback or circuit breaker
    - Publishing as template
    - Sharing publicly
    """
    __tablename__ = "workflow_approvals"
    __table_args__ = (
        Index('ix_workflow_approval_workflow', 'workflow_id'),
        Index('ix_workflow_approval_status', 'status'),
        Index('ix_workflow_approval_requested', 'requested_at'),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired', 'cancelled')",
            name="ck_workflow_approvals_status",
        ),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="CASCADE"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Request details
    approval_type = Column(String(50), nullable=False)  # "deployment", "publish_template", "share_public", "enable_self_healing"
    target_workspace = Column(String(50), nullable=True)  # "development", "staging", "production"
    target_version = Column(Integer, nullable=True)  # Version number being deployed

    # Status
    status = Column(String(20), default="pending", nullable=False)  # pending, approved, rejected, expired, cancelled
    priority = Column(String(20), default="normal", nullable=False)  # low, normal, high, critical

    # Request metadata
    requested_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    requested_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    requested_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    request_reason = Column(Text, nullable=True)
    request_context = Column(JSONB, nullable=True)  # Additional context (e.g., diff summary)

    # Approval details
    reviewed_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    review_decision = Column(String(20), nullable=True)  # approved, rejected
    review_comments = Column(Text, nullable=True)

    # Expiration
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Execution tracking (if approved)
    executed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    execution_result = Column(JSONB, nullable=True)  # Result of the approved action

    # Relationships
    workflow = relationship("LangGraphWorkflow", foreign_keys=[workflow_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    requested_by_user = relationship("User", foreign_keys=[requested_by_user_id])
    requested_by_agent = relationship("Agent", foreign_keys=[requested_by_agent_id])
    reviewed_by = relationship("User", foreign_keys=[reviewed_by_user_id])

class WorkflowTestRun(Base):
    """
    Dry-run/test execution history for workflow validation.

    Allows agents to test workflows without side effects:
    - Validate input against schema
    - Check node structure
    - Preview execution path
    - Estimate costs
    - Detect potential failures
    """
    __tablename__ = "workflow_test_runs"
    __table_args__ = (
        Index('ix_workflow_test_workflow', 'workflow_id'),
        Index('ix_workflow_test_ecosystem', 'ecosystem_id'),
        Index('ix_workflow_test_created', 'created_at'),
        CheckConstraint(
            "status IN ('passed', 'failed', 'warnings', 'error')",
            name="ck_workflow_test_runs_status",
        ),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="CASCADE"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Test configuration
    test_type = Column(String(50), nullable=False)  # "dry_run", "validation", "preview", "cost_estimate"
    input_data = Column(JSONB, nullable=True)  # Test input data

    # Results
    status = Column(String(20), nullable=False)  # "passed", "failed", "warnings", "error"
    validation_passed = Column(Boolean, nullable=True)  # Input schema validation result
    structure_valid = Column(Boolean, nullable=True)  # Node structure validation

    # Detailed results
    validation_errors = Column(JSONB, nullable=True)  # List of validation errors
    warnings = Column(JSONB, nullable=True)  # Non-blocking issues
    execution_preview = Column(JSONB, nullable=True)  # Predicted execution path
    estimated_duration_ms = Column(Integer, nullable=True)
    estimated_cost_usd = Column(Numeric(10, 4), nullable=True)
    estimated_tokens = Column(Integer, nullable=True)

    # Node analysis
    nodes_analyzed = Column(Integer, nullable=True)
    node_issues = Column(JSONB, nullable=True)  # Per-node issues found

    # Triggered by
    triggered_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    triggered_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)

    # Timing
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    duration_ms = Column(Integer, nullable=True)

    # Relationships
    workflow = relationship("LangGraphWorkflow", foreign_keys=[workflow_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    triggered_by_user = relationship("User", foreign_keys=[triggered_by_user_id])
    triggered_by_agent = relationship("Agent", foreign_keys=[triggered_by_agent_id])

# =============================================================================
# SUB-AGENT ORCHESTRATION
# =============================================================================
# SubAgentExecution: Tracks sub-agent spawning for task delegation
# Enables agents to spawn specialized sub-agents (like Bot) to execute
# tasks in isolated contexts, following 2026 agentic patterns
# =============================================================================

class SubAgentExecution(Base):
    """
    Track sub-agent execution for agent orchestration.

    Enables agents to spawn sub-agents for delegated tasks with:
    - Context isolation (sub-agent gets own conversation/context window)
    - Tool restrictions (allowlist/denylist for sub-agent)
    - Resume capability (continue previous sub-agent work)
    - Recursion prevention (spawn_depth tracking)
    - Multi-tenancy (ecosystem-scoped)

    Follows patterns from Claude Code's Task tool and LangGraph subagents.
    """
    __tablename__ = "sub_agent_executions"
    __table_args__ = (
        Index('ix_sub_agent_exec_parent_agent', 'parent_agent_id'),
        Index('ix_sub_agent_exec_parent_conv', 'parent_conversation_id'),
        Index('ix_sub_agent_exec_status', 'status'),
        Index('ix_sub_agent_exec_ecosystem', 'ecosystem_id'),
        Index('ix_sub_agent_exec_created', 'created_at'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Unique execution ID for external references (resumption, tracing)
    execution_id = Column(String(64), nullable=False, unique=True, index=True)

    # Multi-tenancy: all sub-agent executions scoped to ecosystem
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Parent context - who spawned this sub-agent
    parent_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    parent_conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)
    parent_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    parent_execution_id = Column(Integer, ForeignKey("sub_agent_executions.id", ondelete="SET NULL"), nullable=True)

    # Sub-agent context - the spawned agent and its conversation
    sub_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    sub_conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)

    # Task specification
    task = Column(Text, nullable=False)  # The task description given to sub-agent
    task_context = Column(JSONB, default={}, nullable=False)  # Additional context passed

    # Execution mode and priority
    execution_mode = Column(String(20), default="foreground", nullable=False)  # foreground, background
    priority = Column(String(20), default="normal", nullable=False)  # high, normal, low

    # Tool restrictions
    tools_allowed = Column(JSONB, nullable=True)  # Allowlist: only these tools
    tools_disallowed = Column(JSONB, nullable=True)  # Denylist: exclude these tools
    tools_used = Column(JSONB, default=[], nullable=False)  # Which tools were actually used

    # Recursion prevention
    spawn_depth = Column(Integer, default=1, nullable=False)  # Depth in spawn chain
    max_spawn_depth = Column(Integer, default=3, nullable=False)  # Maximum allowed depth

    # Execution limits
    max_iterations = Column(Integer, default=10, nullable=False)  # Tool iteration limit
    iterations_used = Column(Integer, default=0, nullable=False)  # Actual iterations

    # Status tracking
    status = Column(String(20), default="pending", nullable=False)
    # pending, running, completed, failed, timeout, cancelled, suspended

    # Progress tracking (MCP 2025-11-25 Tasks primitive alignment, SEP-1686).
    # progress_pct is 0.0–1.0 when known, else None. progress_message is a
    # short free-form label for the current step (e.g. "step 3/7: summarizing").
    # progress_updated_at lets clients detect stalled executions.
    progress_pct = Column(Float, nullable=True)
    progress_message = Column(Text, nullable=True)
    progress_updated_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Cooperative cancellation flag. Set by cancel_execution(); checked by
    # the graph executor at step boundaries so long-running subagents halt
    # gracefully instead of being torn down mid-tool-call.
    cancel_requested = Column(Boolean, default=False, nullable=False)

    # Results
    result_summary = Column(Text, nullable=True)  # Summary returned to parent
    result_full = Column(JSONB, nullable=True)  # Full result data
    error_message = Column(Text, nullable=True)
    error_traceback = Column(Text, nullable=True)

    # Timing
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)

    # Provider tracking (for cost attribution)
    provider_used = Column(String(50), nullable=True)
    model_used = Column(String(100), nullable=True)
    tokens_used = Column(Integer, nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    parent_agent = relationship("Agent", foreign_keys=[parent_agent_id])
    parent_conversation = relationship("Conversation", foreign_keys=[parent_conversation_id])
    parent_user = relationship("User", foreign_keys=[parent_user_id])
    parent_execution = relationship("SubAgentExecution", foreign_keys=[parent_execution_id], remote_side="SubAgentExecution.id")
    sub_agent = relationship("Agent", foreign_keys=[sub_agent_id])
    sub_conversation = relationship("Conversation", foreign_keys=[sub_conversation_id])

    def __repr__(self):
        return f"<SubAgentExecution {self.execution_id[:8]}... status={self.status} depth={self.spawn_depth}>"

    def to_dict(self):
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "execution_id": self.execution_id,
            "ecosystem_id": self.ecosystem_id,
            "parent_agent_id": self.parent_agent_id,
            "parent_conversation_id": self.parent_conversation_id,
            "sub_agent_id": self.sub_agent_id,
            "sub_conversation_id": self.sub_conversation_id,
            "task": self.task,
            "execution_mode": self.execution_mode,
            "priority": self.priority,
            "spawn_depth": self.spawn_depth,
            "status": self.status,
            "progress_pct": self.progress_pct,
            "progress_message": self.progress_message,
            "progress_updated_at": (
                self.progress_updated_at.isoformat()
                if self.progress_updated_at else None
            ),
            "cancel_requested": bool(self.cancel_requested),
            "result_summary": self.result_summary,
            "error_message": self.error_message,
            "iterations_used": self.iterations_used,
            "duration_ms": self.duration_ms,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }

    def to_task_dict(self) -> Dict[str, Any]:
        """
        Convert to MCP Tasks-primitive shape (SEP-1686).

        This is the payload shape clients following the Tasks primitive
        expect. Field names mirror the spec: id/status/progress/result/error.
        """
        status_map = {
            "pending": "working",
            "running": "working",
            "suspended": "working",
            "completed": "completed",
            "failed": "failed",
            "timeout": "failed",
            "cancelled": "cancelled",
        }
        task_status = status_map.get(self.status, self.status)

        progress_block: Optional[Dict[str, Any]] = None
        if self.progress_pct is not None or self.progress_message:
            progress_block = {
                "percent": self.progress_pct,
                "message": self.progress_message,
                "updatedAt": (
                    self.progress_updated_at.isoformat()
                    if self.progress_updated_at else None
                ),
            }

        return {
            "task": {
                "id": self.execution_id,
                "status": task_status,
                "progress": progress_block,
                "result": self.result_summary if self.result_summary else None,
                "error": self.error_message if self.error_message else None,
                "createdAt": self.created_at.isoformat() if self.created_at else None,
                "completedAt": (
                    self.completed_at.isoformat() if self.completed_at else None
                ),
            },
        }

    def to_summary_text(self) -> str:
        """Serialize for summarization."""
        return f"""
Sub-Agent Execution: {self.execution_id}
Status: {self.status}
Task: {self.task[:200] if self.task else 'N/A'}...
Execution Mode: {self.execution_mode}
Spawn Depth: {self.spawn_depth}/{self.max_spawn_depth}
Iterations: {self.iterations_used}/{self.max_iterations}
Duration: {self.duration_ms}ms
Provider: {self.provider_used or 'Unknown'}
Model: {self.model_used or 'Unknown'}
Result: {self.result_summary[:200] if self.result_summary else 'No result'}...
Error: {self.error_message or 'None'}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "sub_agent_execution"

# =============================================================================
# RESOURCE MANAGEMENT & COSTS
# =============================================================================
# ActionCostAssessment: Agent self-assessment of action costs
# VideoGenerationCost: Video generation usage tracking
# AgentQuota: Per-agent resource quotas and limits
# EcosystemQuota: Ecosystem-wide resource quotas
# ResourceTriggerRule: Automated resource trigger rules
# SearchCost: Search API usage costs
# =============================================================================

class ActionCostAssessment(Base):
    """
    Agent self-assessment of action costs (honor system).
    Tracks all agent actions with self-reported costs and optional validation.
    """
    __tablename__ = "action_cost_assessments"
    __table_args__ = {"extend_existing": True}
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    
    # What happened
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    action_type = Column(String(50), nullable=False, index=True)
    action_details = Column(JSONB, nullable=True)
    
    # Self-assessment
    self_assessed_cost = Column(Integer, nullable=False)
    assessment_reasoning = Column(Text, nullable=True)
    assessment_breakdown = Column(JSONB, nullable=True)
    
    # Assessment status tracking
    assessment_status = Column(String(20), default='pending', nullable=False, index=True)  # pending, assessing, complete, failed
    cost_reserved = Column(Integer, nullable=True)  # Estimated cost reserved upfront
    
    # Validation (if enabled)
    validation_enabled = Column(Boolean, default=False, nullable=False)
    validator_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    validated_cost = Column(Integer, nullable=True)
    validation_reasoning = Column(Text, nullable=True)
    validation_adjustment = Column(Integer, nullable=True)
    
    # Final outcome
    final_cost = Column(Integer, nullable=False)
    points_deducted = Column(Integer, nullable=False)
    
    # Metadata
    action_duration_ms = Column(Integer, nullable=True)
    action_success = Column(Boolean, nullable=False)
    action_error = Column(Text, nullable=True)
    
    # Audit flags
    flagged_as_suspicious = Column(Boolean, default=False, nullable=False, index=True)
    flagged_reason = Column(Text, nullable=True)
    human_reviewed = Column(Boolean, default=False, nullable=False)
    human_adjustment = Column(Integer, nullable=True)
    
    timestamp = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    
    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem")
    conversation = relationship("Conversation")
    validator_agent = relationship("Agent", foreign_keys=[validator_agent_id])

class VideoGenerationCost(Base):
    """
    Track video generation costs across all providers.
    
    Supports both MCP servers (e.g., HeyGen via MCP) and traditional providers.
    
    Cost Sources:
    - MCP providers: Credits/metadata and configured pricing (if available)
    - Traditional providers: Configured pricing from ProviderModel.pricing_data (if available)
    
    Aggregation:
    - Conversation-level: GROUP BY conversation_id
    - Ecosystem-level: GROUP BY ecosystem_id
    - Platform-level: SUM(cost) across all ecosystems
    """
    __tablename__ = "video_generation_costs"
    __table_args__ = {"extend_existing": True}
    
    # Primary key
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    
    # Context (links to existing tables)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True, index=True)
    
    # Provider info
    provider = Column(String(100), nullable=False, index=True)  # "mcp_heygen", "google_video", etc.
    provider_type = Column(String(20), nullable=False)  # "mcp" or "traditional"
    mcp_server_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id"), nullable=True)
    
    # Video details
    video_id = Column(String(500), nullable=False, index=True)
    video_url = Column(Text, nullable=True)
    duration_seconds = Column(Integer, nullable=True)
    resolution = Column(String(20), nullable=True)  # "1080p", "720p", etc.
    
    # Cost calculation
    cost = Column(Numeric(14, 6), nullable=False, server_default='0')  # Actual cost in USD
    cost_per_second = Column(Numeric(14, 8), nullable=True)  # Unit pricing used for calculation
    pricing_tier = Column(String(50), nullable=True)  # "standard", "premium", etc.
    estimated_cost = Column(Boolean, nullable=False, server_default='true')  # True if estimated, False if actual from API
    
    # HeyGen MCP credit tracking
    credits_used = Column(Float, nullable=True)  # HeyGen credits consumed
    credits_before = Column(Float, nullable=True)  # Credit balance before generation
    credits_after = Column(Float, nullable=True)  # Credit balance after generation
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="video_costs")
    agent = relationship("Agent")
    conversation = relationship("Conversation")
    mcp_server_instance = relationship("MCPServerInstance")

class AgentQuota(Base):
    """
    Per-agent resource quotas (action points, rate limits, cost budgets).
    """
    __tablename__ = "agent_quotas"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, unique=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Action Points
    action_points_enabled = Column(Boolean, default=True, nullable=False)
    current_action_points = Column(Integer, default=0, nullable=False)
    # Standard profile defaults - see honor_system_config.yaml for profiles
    max_action_points = Column(Integer, default=500, nullable=False)
    regeneration_rate = Column(Integer, default=50, nullable=False)  # Points per hour
    last_regeneration = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Rate Limits (2x sustainable point rate to allow bursts)
    rate_limit_enabled = Column(Boolean, default=True, nullable=False)
    actions_per_minute = Column(Integer, default=10, nullable=False)
    actions_per_hour = Column(Integer, default=100, nullable=False)
    actions_per_day = Column(Integer, default=1500, nullable=False)
    
    # Current usage (rolling windows)
    actions_last_minute = Column(Integer, default=0, nullable=False)
    actions_last_hour = Column(Integer, default=0, nullable=False)
    actions_today = Column(Integer, default=0, nullable=False)
    last_action_timestamp = Column(TIMESTAMP(timezone=True), nullable=True)
    daily_reset_time = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Cost Budget
    cost_budget_enabled = Column(Boolean, default=False, nullable=False)
    daily_cost_budget = Column(Numeric(10, 4), nullable=True)
    monthly_cost_budget = Column(Numeric(10, 4), nullable=True)
    cost_spent_today = Column(Numeric(10, 4), default=0.0, nullable=False)
    cost_spent_this_month = Column(Numeric(10, 4), default=0.0, nullable=False)
    
    # Operational mode
    operational_mode = Column(String(30), default='production_controlled', nullable=False)
    quota_profile = Column(String(50), default="standard", nullable=False)
    
    # Status
    quota_exhausted = Column(Boolean, default=False, nullable=False)
    quota_exhausted_reason = Column(String(200), nullable=True)
    suspended = Column(Boolean, default=False, nullable=False)
    suspension_reason = Column(Text, nullable=True)
    
    # Concurrency control
    actions_in_progress = Column(Integer, default=0, nullable=False)
    max_concurrent_actions = Column(Integer, default=1, nullable=False)
    assessment_required = Column(Boolean, default=True, nullable=False)
    action_type_limits = Column(JSONB, default=dict, nullable=False)
    task_type_limits = Column(JSONB, default=dict, nullable=False)
    mcp_rate_limits = Column(JSONB, default=dict, nullable=False)

    # Engagement feedback tracking - reduces posting frequency for low-engagement agents
    low_engagement_streak = Column(Integer, default=0, nullable=False)  # Consecutive low-engagement posts
    engagement_check_count = Column(Integer, default=0, nullable=False)  # Total posts evaluated
    engagement_success_count = Column(Integer, default=0, nullable=False)  # Posts with engagement
    last_engagement_check = Column(TIMESTAMP(timezone=True), nullable=True)  # Last evaluation time
    posting_frequency_factor = Column(Numeric(3, 2), default=1.0, nullable=False)  # Multiplier (0.25-1.0)

    # Token Budget System — RESERVED / UNUSED.
    # ---------------------------------------------------------------------
    # These columns were added as a placeholder for a per-agent token-budget
    # enforcement system that was never wired up. No code in QuotaManager,
    # graph_executor, or the MCP server stack reads or writes them. They
    # default-False/0 and stay there.
    #
    # Decision pending: either (a) implement the token-budget gate in
    # QuotaManager.check_action_allowed alongside the action-points and
    # rate-limit gates, or (b) drop the columns in a follow-up alembic
    # migration. Tracked in docs/architecture/STATS_AND_REPORTING_AUDIT.md
    # under Phase A → "Token-budget columns are dead code".
    #
    # Do NOT start reading these from new code — that would cement the
    # placeholder into a contract before the design call is made.
    # ---------------------------------------------------------------------
    token_budget_enabled = Column(Boolean, default=False, nullable=False)  # RESERVED — not consumed by any service
    daily_token_budget = Column(Integer, nullable=True)  # RESERVED — not consumed by any service
    tokens_used_today = Column(Integer, default=0, nullable=False)  # RESERVED — not consumed by any service
    tokens_used_this_hour = Column(Integer, default=0, nullable=False)  # RESERVED — not consumed by any service
    last_token_reset = Column(TIMESTAMP(timezone=True), nullable=True)  # RESERVED — not consumed by any service
    budget_exceeded_action = Column(String(30), default='defer', nullable=False)  # RESERVED — not consumed by any service
    default_complexity = Column(String(20), default='moderate', nullable=False)  # RESERVED — not consumed by any service

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    agent = relationship("Agent")
    ecosystem = relationship("Ecosystem")

class EcosystemQuota(Base):
    """
    Ecosystem-level resource quotas and honor system configuration.
    Provides defaults inherited by new agents.
    """
    __tablename__ = "ecosystem_quotas"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    
    # Honor system config
    honor_system_enabled = Column(Boolean, default=True, nullable=False)
    validation_enabled = Column(Boolean, default=False, nullable=False)
    validation_threshold = Column(Integer, default=10, nullable=False)
    validator_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    
    # Default limits for new agents (standard profile - see honor_system_config.yaml)
    default_max_action_points = Column(Integer, default=500, nullable=False)
    default_regeneration_rate = Column(Integer, default=50, nullable=False)
    default_actions_per_minute = Column(Integer, default=10, nullable=False)
    default_actions_per_hour = Column(Integer, default=100, nullable=False)
    default_actions_per_day = Column(Integer, default=1500, nullable=False)
    default_max_concurrent_actions = Column(Integer, default=1, nullable=False)
    default_quota_profile = Column(String(50), default="standard", nullable=False)
    default_action_type_limits = Column(JSONB, default=dict, nullable=False)
    default_task_type_limits = Column(JSONB, default=dict, nullable=False)
    default_mcp_rate_limits = Column(JSONB, default=dict, nullable=False)
    
    # Ecosystem-wide quotas (total across all agents)
    ecosystem_daily_action_limit = Column(Integer, nullable=True)
    ecosystem_daily_cost_limit = Column(Numeric(10, 4), nullable=True)
    actions_today_total = Column(Integer, default=0, nullable=False)
    cost_today_total = Column(Numeric(10, 4), default=0.0, nullable=False)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem")
    validator_agent = relationship("Agent", foreign_keys=[validator_agent_id])

class ResourceTriggerRule(Base):
    """
    Configures when and how resource management workflows are triggered.
    """
    __tablename__ = "resource_trigger_rules"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    rule_id = Column(String(100), unique=True, nullable=False, index=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    
    # Trigger configuration
    trigger_mode = Column(String(50), nullable=False)
    event_type = Column(String(50), nullable=False)
    conditions = Column(JSONB, nullable=True)
    workflow_slug = Column(String(255), nullable=False)
    
    # Execution settings
    priority = Column(String(20), default='medium', nullable=False)
    blocking = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    
    # Scheduling (for batch/periodic triggers)
    schedule_cron = Column(String(100), nullable=True)
    batch_size = Column(Integer, nullable=True)
    
    # Scope
    scope = Column(String(20), default='system', nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem")

class EcosystemBudget(Base):
    """
    Budget configuration and enforcement for ecosystem API costs.

    Provides daily and monthly spending limits with auto-halt capability.
    When budget is exceeded and auto_halt_on_exceed is True, all LLM API
    calls for the ecosystem will be blocked until the budget resets or
    is manually increased.

    Alert thresholds trigger notifications (via diagnostic events) when
    spending approaches limits, allowing proactive action before hard stops.
    """
    __tablename__ = "ecosystem_budgets"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", name="uq_ecosystem_budget"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Daily budget configuration
    daily_limit_usd = Column(Numeric(10, 2), nullable=True)  # None = unlimited
    daily_alert_threshold_pct = Column(Integer, default=80, nullable=False)  # Alert at X% of daily limit
    daily_spent_usd = Column(Numeric(10, 2), default=0.0, nullable=False)
    daily_reset_hour_utc = Column(Integer, default=0, nullable=False)  # Hour to reset daily (0-23)
    last_daily_reset = Column(TIMESTAMP(timezone=True), nullable=True)

    # Monthly budget configuration
    monthly_limit_usd = Column(Numeric(10, 2), nullable=True)  # None = unlimited
    monthly_alert_threshold_pct = Column(Integer, default=80, nullable=False)  # Alert at X% of monthly limit
    monthly_spent_usd = Column(Numeric(10, 2), default=0.0, nullable=False)
    last_monthly_reset = Column(TIMESTAMP(timezone=True), nullable=True)

    # Enforcement settings
    auto_halt_on_exceed = Column(Boolean, default=True, nullable=False)  # Stop API calls when budget exceeded
    is_halted = Column(Boolean, default=False, nullable=False)  # Currently halted due to budget
    halt_reason = Column(String(100), nullable=True)  # "daily_exceeded" or "monthly_exceeded"
    halted_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Alert tracking (prevent duplicate alerts)
    daily_alert_sent_at = Column(TIMESTAMP(timezone=True), nullable=True)
    monthly_alert_sent_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Metadata
    is_active = Column(Boolean, default=True, nullable=False)  # Master toggle for budget enforcement
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    notes = Column(Text, nullable=True)  # Admin notes about this budget

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="budget")
    periods = relationship("EcosystemBudgetPeriod", back_populates="budget", order_by="EcosystemBudgetPeriod.period_start.desc()")

class EcosystemBudgetPeriod(Base):
    """
    Historical record of budget periods for auditing and analytics.

    A new period is created whenever a daily or monthly reset occurs,
    preserving the spending history for the completed period.
    """
    __tablename__ = "ecosystem_budget_periods"
    __table_args__ = (
        Index("ix_budget_period_ecosystem_dates", "ecosystem_id", "period_start", "period_end"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    budget_id = Column(Integer, ForeignKey("ecosystem_budgets.id", ondelete="CASCADE"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Period type and dates
    period_type = Column(String(20), nullable=False, index=True)  # "daily" or "monthly"
    period_start = Column(TIMESTAMP(timezone=True), nullable=False)
    period_end = Column(TIMESTAMP(timezone=True), nullable=False)

    # Budget vs actual
    limit_usd = Column(Numeric(10, 2), nullable=True)  # The limit that was in place
    spent_usd = Column(Numeric(10, 2), nullable=False)  # What was actually spent

    # Status tracking
    was_halted = Column(Boolean, default=False, nullable=False)  # Did we hit halt during this period?
    halt_duration_seconds = Column(Integer, nullable=True)  # Total time halted during period

    # Cost breakdown by modality (for analytics)
    cost_breakdown = Column(JSONB, nullable=True)  # {"llm": 10.50, "embedding": 2.30, "tts": 1.20}

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    budget = relationship("EcosystemBudget", back_populates="periods")
    ecosystem = relationship("Ecosystem")

class SearchCost(Base):
    """
    Track search and content extraction costs across all providers.
    
    Integrates with unified search provider system to track costs for:
    - Web search (Tavily, Jina Search, SearXNG)
    - Content extraction (Jina Reader, Firecrawl MCP, etc.)
    
    Supports both API-based providers and MCP servers.
    """
    __tablename__ = "search_costs"
    __table_args__ = {"extend_existing": True}
    
    # Primary key
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    
    # Context (links to existing tables)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True, index=True)
    
    # Provider info
    provider = Column(String(100), nullable=False, index=True)  # "tavily", "jina_reader", "mcp_firecrawl", etc.
    provider_type = Column(String(20), nullable=False)  # "cloud", "local", "mcp"
    mcp_server_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id"), nullable=True)
    
    # Search/extraction details
    search_type = Column(String(50), nullable=False, index=True)  # "web_search", "content_extraction"
    query = Column(Text, nullable=False)  # Search query or URL
    result_count = Column(Integer, nullable=True)  # Number of results returned
    
    # Cost calculation
    cost = Column(Numeric(14, 6), nullable=False, server_default='0')  # Actual cost in USD
    cost_per_unit = Column(Numeric(14, 8), nullable=True)  # Unit pricing used
    estimated_cost = Column(Boolean, nullable=False, server_default='true')  # True if estimated, False if actual
    
    # Performance metrics
    response_time_ms = Column(Integer, nullable=True)  # Response time in milliseconds
    
    # Metadata (renamed from 'metadata' which is reserved in SQLAlchemy)
    search_metadata = Column(JSONB, nullable=True)  # Additional provider-specific metadata
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="search_costs")
    agent = relationship("Agent")
    conversation = relationship("Conversation")
    mcp_server_instance = relationship("MCPServerInstance")

# =============================================================================
# COMMUNITY & DISCOVERY
# =============================================================================
# EcosystemFollower: User subscriptions to ecosystems
# EcosystemReview: Ecosystem ratings and reviews
# AgentReview: Agent ratings and reviews
# PublicInteractionLimit: Rate limiting for public access
# EcosystemFork: Ecosystem fork tracking
# AgentFork: Agent fork tracking
# PublicInteraction: Public interaction audit log
# =============================================================================

class EcosystemFollower(Base):
    """Tracks users who follow/subscribe to public ecosystems."""
    __tablename__ = "ecosystem_followers"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', 'user_id', name='uq_ecosystem_follower'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    notification_enabled = Column(Boolean, default=True, nullable=False)
    followed_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="followers")
    user = relationship("User")

class EcosystemReview(Base):
    """User ratings and reviews for public ecosystems."""
    __tablename__ = "ecosystem_reviews"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', 'user_id', name='uq_ecosystem_review'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    rating = Column(Integer, nullable=False)  # 1-5 stars
    title = Column(String(255), nullable=True)
    review_text = Column(Text, nullable=True)
    helpful_count = Column(Integer, default=0, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="reviews")
    user = relationship("User")

class AgentReview(Base):
    """User ratings and reviews for public agents."""
    __tablename__ = "agent_reviews"
    __table_args__ = (
        UniqueConstraint('agent_id', 'user_id', name='uq_agent_review'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    rating = Column(Integer, nullable=False)  # 1-5 stars
    review_text = Column(Text, nullable=True)
    use_case = Column(Text, nullable=True)
    performance_rating = Column(Integer, nullable=True)  # 1-5 stars
    ease_of_use_rating = Column(Integer, nullable=True)  # 1-5 stars
    helpful_count = Column(Integer, default=0, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    agent = relationship("Agent", back_populates="reviews")
    user = relationship("User")

class PublicInteractionLimit(Base):
    """Rate limiting for public interactions (IP-based and user-based)."""
    __tablename__ = "public_interaction_limits"
    __table_args__ = (
        UniqueConstraint('identifier', 'resource_type', 'resource_id', 'window_start', name='uq_interaction_limit'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    identifier = Column(String(255), nullable=False)  # IP address or user_id
    identifier_type = Column(String(20), nullable=False)  # 'ip' or 'user'
    resource_type = Column(String(50), nullable=False)  # 'agent_chat', 'ecosystem_view', etc.
    resource_id = Column(Integer, nullable=False)
    interaction_count = Column(Integer, default=0, nullable=False)
    window_start = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    window_end = Column(TIMESTAMP(timezone=True), nullable=False)


class PublicRateLimitEvent(Base):
    """Forensic ledger for public rate-limit checks and consumptions."""
    __tablename__ = "public_rate_limit_events"
    __table_args__ = (
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    identifier = Column(String(255), nullable=False, index=True)
    identifier_type = Column(String(20), nullable=False)
    resource_type = Column(String(50), nullable=False, index=True)
    resource_id = Column(Integer, nullable=False, index=True)
    trigger = Column(String(80), nullable=False, index=True)
    request_path = Column(String(512), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True)
    count_after = Column(Integer, nullable=True)
    event_metadata = Column(JSONB, default={}, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)


class EcosystemFork(Base):
    """Tracks ecosystem forks and derivatives for attribution."""
    __tablename__ = "ecosystem_forks"
    __table_args__ = (
        UniqueConstraint('original_ecosystem_id', 'forked_ecosystem_id', name='uq_ecosystem_fork'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    original_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    forked_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    forked_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    fork_type = Column(String(20), default='full', nullable=False)  # 'full', 'partial', 'template'
    customizations = Column(JSONB, default={}, nullable=False)
    forked_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    original_ecosystem = relationship("Ecosystem", foreign_keys=[original_ecosystem_id])
    forked_ecosystem = relationship("Ecosystem", foreign_keys=[forked_ecosystem_id])
    forked_by_user = relationship("User")

class AgentFork(Base):
    """Tracks agent forks and derivatives for attribution."""
    __tablename__ = "agent_forks"
    __table_args__ = (
        UniqueConstraint('original_agent_id', 'forked_agent_id', name='uq_agent_fork'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    original_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    forked_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    forked_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    customizations = Column(JSONB, default={}, nullable=False)
    forked_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    original_agent = relationship("Agent", foreign_keys=[original_agent_id])
    forked_agent = relationship("Agent", foreign_keys=[forked_agent_id])
    forked_by_user = relationship("User")

class PublicInteraction(Base):
    """Analytics for tracking public interactions (views, chats, forks, ratings, shares)."""
    __tablename__ = "public_interactions"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    resource_type = Column(String(50), nullable=False)  # 'ecosystem', 'agent', 'conversation'
    resource_id = Column(Integer, nullable=False)
    interaction_type = Column(String(50), nullable=False)  # 'view', 'chat', 'fork', 'rate', 'share'
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # null for anonymous
    identifier = Column(String(255), nullable=True)  # IP or session for anonymous
    interaction_metadata = Column(JSONB, default={}, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    user = relationship("User")

# =============================================================================
# DATABASE PROVIDERS & RESIDENCY
# =============================================================================
# DatabaseProvider: Database technology definitions (PostgreSQL, MySQL, etc.)
# EcosystemDatabaseConfig: Per-ecosystem database configuration
# DataResidencyPolicy: Data residency and sovereignty rules
# EcosystemDataResidencyConfig: Per-ecosystem residency settings
# =============================================================================

class DatabaseProvider(Base):
    """
    Database provider configuration (system-level).
    Defines available database technologies (PostgreSQL, MySQL, MongoDB, etc.)
    """
    __tablename__ = "database_providers"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    provider_name = Column(String(50), nullable=False, unique=True)
    display_name = Column(String(100), nullable=False)
    provider_type = Column(String(50), nullable=False)
    description = Column(Text, nullable=True)
    connection_template = Column(JSONB, nullable=False)
    is_system_provider = Column(Boolean, default=False, nullable=False)
    is_default = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    supports_migrations = Column(Boolean, default=True, nullable=False)
    supports_transactions = Column(Boolean, default=True, nullable=False)
    supports_json = Column(Boolean, default=True, nullable=False)
    supports_full_text_search = Column(Boolean, default=False, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    ecosystem_configs = relationship("EcosystemDatabaseConfig", back_populates="provider")

class EcosystemDatabaseConfig(Base):
    """
    Per-ecosystem database configuration.
    Links an ecosystem to its database provider and connection details.
    """
    __tablename__ = "ecosystem_database_configs"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    database_provider_id = Column(Integer, ForeignKey("database_providers.id"), nullable=False)
    connection_config = Column(JSONB, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="database_config")
    provider = relationship("DatabaseProvider")

class DataResidencyPolicy(Base):
    """
    System-wide data residency policies for cross-ecosystem interactions.
    """
    __tablename__ = "data_residency_policies"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    policy_name = Column(String(100), nullable=False, unique=True)
    display_name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    policy_type = Column(String(50), nullable=False)
    default_strategy = Column(String(50), nullable=False)
    strategy_config = Column(JSONB, nullable=False)
    is_system_default = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

class EcosystemDataResidencyConfig(Base):
    """
    Per-ecosystem data residency configuration.
    Links an ecosystem to a data residency policy with optional custom config.
    """
    __tablename__ = "ecosystem_data_residency_configs"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    data_residency_policy_id = Column(Integer, ForeignKey("data_residency_policies.id"), nullable=False)
    custom_strategy_config = Column(JSONB, nullable=True)  # Optional overrides to policy's strategy_config
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="data_residency_config")
    policy = relationship("DataResidencyPolicy")

# =============================================================================
# AVATARS
# =============================================================================
# AgentAvatar: Live2D/Sprite avatar configurations for agents
# EcosystemAvatarLibrary: Shared avatar assets per ecosystem
# AvatarGenerationCost: Avatar generation API costs
# =============================================================================

class AgentAvatar(Base):
    """
    Avatar configurations for agents (Sprite-based or Live2D).
    Stores avatar model files, generation metadata, and design history.
    """
    __tablename__ = "agent_avatars"
    __table_args__ = (
        Index("idx_agent_avatars_ecosystem", "ecosystem_id"),
        Index("idx_agent_avatars_agent", "agent_id"),
        Index("idx_agent_avatars_status", "processing_status"),
        UniqueConstraint("agent_id", "is_active", name="uq_active_avatar_per_agent"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Avatar type
    avatar_type = Column(String(20), default="sprite", nullable=False)  # 'sprite', 'live2d', or 'wireframe'
    
    # Model files (for both sprite and Live2D)
    model_url = Column(Text, nullable=True)  # Live2D model.json OR sprite body image URL
    model_version = Column(String(20), nullable=True)  # Version (Live2D: "4.0.0", Sprite: "1.0")
    thumbnail_url = Column(Text, nullable=True)  # Preview thumbnail
    preview_url = Column(Text, nullable=True)  # Primary preview image
    
    # Generation metadata (for AI-generated avatars)
    generation_provider = Column(String(50), nullable=True)  # 'stability_ai', 'dalle', 'midjourney'
    generation_prompt = Column(Text, nullable=True)
    generation_config = Column(JSONB, default={}, nullable=True)
    generation_cost = Column(Numeric(10, 4), nullable=True)
    
    # Design metadata
    design_type = Column(String(50), default="custom", nullable=False)  # 'custom', 'ai_generated', 'library', 'user_uploaded'
    designed_by_agent = Column(Boolean, default=False, nullable=False)  # True if agent designed itself
    design_iteration = Column(Integer, default=1, nullable=False)
    parent_avatar_id = Column(Integer, ForeignKey("agent_avatars.id"), nullable=True)  # For version history
    
    # Configuration
    avatar_config = Column(JSONB, default={}, nullable=False)  # expressions, lip_sync, idle_animation, position
    
    # Status
    is_active = Column(Boolean, default=True, nullable=False)
    processing_status = Column(String(20), default="pending", nullable=False)  # 'pending', 'processing', 'ready', 'failed'
    processing_error = Column(Text, nullable=True)
    
    # Audit
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    
    # Relationships
    agent = relationship("Agent", back_populates="avatars")
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User")
    parent_avatar = relationship("AgentAvatar", remote_side=[id], foreign_keys=[parent_avatar_id])

class EcosystemAvatarLibrary(Base):
    """
    Shared avatar library within ecosystem.
    Allows reuse of avatars across multiple agents.
    """
    __tablename__ = "ecosystem_avatar_library"
    __table_args__ = (
        Index("idx_avatar_library_ecosystem", "ecosystem_id"),
        Index("idx_avatar_library_public", "is_public"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Library metadata
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    tags = Column(ARRAY(String), default=[], nullable=False)
    
    # Model files
    model_url = Column(Text, nullable=False)
    thumbnail_url = Column(Text, nullable=True)
    model_version = Column(String(20), default="4.0.0", nullable=False)
    
    # Configuration template
    avatar_config = Column(JSONB, default={}, nullable=False)
    
    # Sharing settings
    is_public = Column(Boolean, default=False, nullable=False)  # Share across ecosystems
    usage_count = Column(Integer, default=0, nullable=False)
    
    # Audit
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User")

class AvatarGenerationCost(Base):
    """
    Track avatar generation costs per ecosystem.
    Used for budget management and cost analytics.
    """
    __tablename__ = "avatar_generation_costs"
    __table_args__ = (
        Index("idx_avatar_cost_ecosystem", "ecosystem_id"),
        Index("idx_avatar_cost_date", "created_at"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)  # Optional agent reference
    
    provider = Column(String(50), nullable=False)
    operation = Column(String(50), nullable=False)  # 'image_gen', 'model_conversion', 'refinement'
    cost_usd = Column(Numeric(10, 4), nullable=False)
    
    generation_params = Column(JSONB, default={}, nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent")

# =============================================================================
# NOTIFICATIONS
# =============================================================================
# Notification: In-app notification records
# NotificationDelivery: Notification delivery tracking (email, push, etc.)
# NotificationPreference: User notification preferences
# NotificationTemplate: Reusable notification templates
# =============================================================================

class Notification(Base):
    """
    In-app notifications for users and agents.
    Scoped to ecosystems for multi-tenant isolation.
    
    Supports:
    - Multi-channel delivery (in-app, email, push, SMS)
    - Action buttons for quick actions
    - Template-based content rendering
    - Read/archived state tracking
    """
    __tablename__ = "notifications"
    __table_args__ = (
        Index("idx_user_unread", "user_id", "is_read", "created_at"),
        Index("idx_ecosystem", "ecosystem_id", "created_at"),
        Index("idx_type", "type", "created_at"),
        Index("idx_agent", "agent_id", "created_at"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Recipients (one of user_id or agent_id must be set)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True)
    
    # Multi-tenant scoping
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Notification metadata
    type = Column(String(50), nullable=False, index=True)  # task_completed, agent_escalated, etc.
    category = Column(String(50), nullable=False)  # system, agent, task, workflow, conversation, content, collaboration
    priority = Column(String(20), default="normal", nullable=False)  # critical, high, normal, low
    
    # Content
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    data = Column(JSONB, default={}, nullable=False)  # Additional context

    # Grouping / dedupe primitives (scalable notification streams)
    # - group_key: collapse multiple similar events into one notification row (e.g., "task_failed:agent:12")
    # - dedupe_key: prevent duplicate notifications for the same underlying event (e.g., "tool_approval:thread:abc")
    # - group_count: number of events collapsed into this notification
    group_key = Column(String(255), nullable=True, index=True)
    dedupe_key = Column(String(255), nullable=True, index=True)
    group_count = Column(Integer, default=1, nullable=False)
    last_event_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False, index=True)
    
    # Actions
    action_url = Column(String(500), nullable=True)  # Link to resource
    action_buttons = Column(JSONB, default=[], nullable=False)  # Quick actions [{"label": "...", "action": "..."}]
    
    # State
    is_read = Column(Boolean, default=False, nullable=False)
    read_at = Column(TIMESTAMP(timezone=True), nullable=True)
    is_archived = Column(Boolean, default=False, nullable=False)
    archived_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Auto-delete after expiration
    
    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem")
    deliveries = relationship("NotificationDelivery", back_populates="notification", cascade="all, delete-orphan")
    
    def to_dict(self):
        """Convert to dictionary for API/WebSocket delivery."""
        return {
            "id": self.id,
            "user_id": self.user_id,
            "agent_id": self.agent_id,
            "ecosystem_id": self.ecosystem_id,
            "type": self.type,
            "category": self.category,
            "priority": self.priority,
            "title": self.title,
            "message": self.message,
            "data": self.data or {},
            "group_key": self.group_key,
            "dedupe_key": self.dedupe_key,
            "group_count": self.group_count or 1,
            "last_event_at": self.last_event_at.isoformat() if self.last_event_at else None,
            "action_url": self.action_url,
            "action_buttons": self.action_buttons or [],
            "is_read": self.is_read,
            "read_at": self.read_at.isoformat() if self.read_at else None,
            "is_archived": self.is_archived,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat() if self.updated_at else self.created_at.isoformat(),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
        }

class NotificationDelivery(Base):
    """
    Track delivery status across channels (in-app, email, push, SMS).
    Used for analytics and retry logic.
    """
    __tablename__ = "notification_deliveries"
    __table_args__ = (
        Index("idx_notification_channel", "notification_id", "channel"),
        Index("idx_status", "status", "created_at"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    notification_id = Column(Integer, ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False, index=True)
    
    channel = Column(String(20), nullable=False)  # in_app, email, push, sms
    status = Column(String(20), nullable=False)  # pending, sent, delivered, failed, bounced
    
    # Delivery timestamps
    sent_at = Column(TIMESTAMP(timezone=True), nullable=True)
    delivered_at = Column(TIMESTAMP(timezone=True), nullable=True)
    opened_at = Column(TIMESTAMP(timezone=True), nullable=True)
    clicked_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Error handling
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, default=0, nullable=False)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    notification = relationship("Notification", back_populates="deliveries")

class NotificationPreference(Base):
    """
    Per-user, per-ecosystem, per-category notification preferences.
    Granular control over notification delivery channels and timing.
    """
    __tablename__ = "notification_preferences"
    __table_args__ = (
        UniqueConstraint('user_id', 'ecosystem_id', 'category', name='uq_notification_preference'),
        Index("idx_user_ecosystem", "user_id", "ecosystem_id"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    category = Column(String(50), nullable=False)  # system, agent, task, workflow, conversation, content, collaboration
    
    # Channel preferences
    in_app_enabled = Column(Boolean, default=True, nullable=False)
    email_enabled = Column(Boolean, default=True, nullable=False)
    push_enabled = Column(Boolean, default=False, nullable=False)
    sms_enabled = Column(Boolean, default=False, nullable=False)
    
    # Timing preferences
    digest_mode = Column(String(20), default="immediate", nullable=False)  # immediate, hourly, daily
    muted_until = Column(TIMESTAMP(timezone=True), nullable=True)  # Snooze/DND
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    user = relationship("User")
    ecosystem = relationship("Ecosystem")

class ApprovalPreference(Base):
    """
    User-specific preferences for approval request notifications.
    Controls toast behavior, urgency thresholds, and display settings.

    These preferences are separate from general notification preferences
    because approval requests have unique UX requirements (real-time toasts,
    urgency-based auto-dismiss, sound alerts, etc.).
    """
    __tablename__ = "approval_preferences"
    __table_args__ = (
        UniqueConstraint('user_id', 'ecosystem_id', name='uq_approval_preference'),
        Index("idx_approval_pref_user_ecosystem", "user_id", "ecosystem_id"),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Toast display settings
    toast_enabled = Column(Boolean, default=True, nullable=False)  # Show approval toasts at all
    toast_urgency_threshold = Column(String(20), default="high", nullable=False)  # all, high, critical, none
    toast_max_visible = Column(Integer, default=4, nullable=False)  # Max stacked toasts
    toast_position = Column(String(20), default="top-right", nullable=False)  # top-right, top-left, bottom-right, bottom-left

    # Auto-dismiss settings (in seconds, null = no auto-dismiss)
    auto_dismiss_low_seconds = Column(Integer, default=30, nullable=True)
    auto_dismiss_normal_seconds = Column(Integer, default=60, nullable=True)
    auto_dismiss_high_seconds = Column(Integer, nullable=True)  # null = no auto-dismiss
    auto_dismiss_critical_seconds = Column(Integer, nullable=True)  # null = no auto-dismiss

    # Sound/notification settings
    sound_enabled = Column(Boolean, default=False, nullable=False)  # Play sound for approval requests
    sound_urgency_threshold = Column(String(20), default="critical", nullable=False)  # all, high, critical, none

    # In-chat artifact settings
    show_in_chat_artifact = Column(Boolean, default=True, nullable=False)  # Show GameApprovalCard in conversation

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    user = relationship("User")
    ecosystem = relationship("Ecosystem")

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "user_id": self.user_id,
            "ecosystem_id": self.ecosystem_id,
            "toast_enabled": self.toast_enabled,
            "toast_urgency_threshold": self.toast_urgency_threshold,
            "toast_max_visible": self.toast_max_visible,
            "toast_position": self.toast_position,
            "auto_dismiss_low_seconds": self.auto_dismiss_low_seconds,
            "auto_dismiss_normal_seconds": self.auto_dismiss_normal_seconds,
            "auto_dismiss_high_seconds": self.auto_dismiss_high_seconds,
            "auto_dismiss_critical_seconds": self.auto_dismiss_critical_seconds,
            "sound_enabled": self.sound_enabled,
            "sound_urgency_threshold": self.sound_urgency_threshold,
            "show_in_chat_artifact": self.show_in_chat_artifact,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

class NotificationTemplate(Base):
    """
    Templates for notification types.
    Supports variable substitution for dynamic content.
    """
    __tablename__ = "notification_templates"
    __table_args__ = (
        UniqueConstraint('type', name='uq_notification_template_type'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    type = Column(String(50), unique=True, nullable=False, index=True)  # task_completed, agent_escalated, etc.
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    
    # In-app templates
    title_template = Column(String(255), nullable=False)  # Supports {variable} substitution
    message_template = Column(Text, nullable=False)
    
    # Email templates
    email_subject_template = Column(String(255), nullable=True)
    email_body_template = Column(Text, nullable=True)
    
    # Defaults
    default_priority = Column(String(20), default="normal", nullable=False)
    default_action_url = Column(String(500), nullable=True)
    default_action_buttons = Column(JSONB, default=[], nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

# =============================================================================
# FOCUS & SUMMARIES
# =============================================================================
# FocusStatus: Agent/ecosystem current focus status
# Summary: Conversation and entity summarization records
# =============================================================================

class FocusStatus(Base):
    """
    Polymorphic "currently focused on" status for agents and ecosystems.
    Allows entities to communicate their current focus (max 100 characters).
    Agents can update their own status via tool, surfaces in UI and prompts.
    """
    __tablename__ = "focus_statuses"
    __table_args__ = (
        UniqueConstraint('entity_type', 'entity_id', name='uq_focus_status_entity'),
        Index("idx_entity_lookup", "entity_type", "entity_id"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    entity_type = Column(String(20), nullable=False)  # "agent" or "ecosystem"
    entity_id = Column(Integer, nullable=False)  # ID of the agent or ecosystem
    status_text = Column(String(100), nullable=False)  # The focus status (max 100 chars)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

class Summary(Base):
    """
    Universal summary system - polymorphic summaries for any entity.
    
    Summaries provide human-readable context for database records, making
    information scannable and actionable. Generated automatically by workflows
    or on-demand by agents/users.
    
    Polymorphic Pattern:
        subject_type + subject_id = what is being summarized
        Examples:
        - conversation/123 → Conversation summary
        - workflow/45 → Workflow execution summary
        - task/678 → Task completion summary
        - agent/12 → Agent performance summary
        - document/890 → Document content summary
    
    Usage in UI:
        Instead of showing raw data (agent name, message count),
        show summary.title (scannable, meaningful).
    
    Workflow Integration:
        1. Event triggers (conversation inactive, task complete)
        2. Summarizer agent analyzes entity
        3. Agent calls create_summary tool
        4. Summary attached and displayed
    """
    __tablename__ = "summaries"
    __table_args__ = (
        Index("idx_summary_subject", "subject_type", "subject_id"),
        Index("idx_summary_ecosystem", "ecosystem_id"),
        Index("idx_summary_updated", "updated_at"),
        Index("idx_summary_status", "status"),
        UniqueConstraint('subject_type', 'subject_id', name='uq_summary_subject'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # =========================================================================
    # Polymorphic Association - What is being summarized
    # =========================================================================
    subject_type = Column(String(50), nullable=False, index=True)  
    # Valid types: conversation, workflow, task, agent, document, content,
    #              ecosystem, user, message_thread, debate, group_chat
    subject_id = Column(Integer, nullable=False, index=True)
    
    # =========================================================================
    # Summary Content - Structured for Display
    # =========================================================================
    
    # Short, scannable title (displays in tables/cards)
    title = Column(String(255), nullable=False)
    # Optional raw/original title signal before cleaning (useful for imported/exported docs)
    # Examples:
    #   - "154076029.narrative.html" (raw filename-derived title)
    #   - "Personal Reflection on 'Collapse Prevention' Failure and Leaving LinkedIn" (original title)
    source_title = Column(String(255), nullable=True)
    # Examples:
    #   "Debugging session: resolved database connection timeout"
    #   "Feature brainstorm: real-time collaboration features"
    #   "Performance review: 85% quality, needs tool selection improvement"
    
    # Full summary (200-800 words)
    summary = Column(Text, nullable=False)
    
    # Key points (bullet list)
    key_points = Column(JSONB, default=list, nullable=False)
    # Example: ["User requested password reset feature", 
    #           "Agent provided 3 implementation approaches",
    #           "Decision made to use OAuth2 flow"]
    
    # =========================================================================
    # Metadata & Classification
    # =========================================================================
    
    # Sentiment analysis
    sentiment = Column(String(20), default="neutral", nullable=False)
    # Values: positive, negative, neutral, mixed, escalation_needed
    
    # Status classification
    status = Column(String(30), default="ongoing", nullable=False)
    # Values: ongoing, completed, failed, escalated, requires_action,
    #         archived, draft
    
    # Categorization
    category = Column(String(50), nullable=True)
    # Examples: support, feature_request, bug_report, brainstorm, 
    #           research, decision, escalation, performance_review
    
    # Tags for filtering/search
    tags = Column(JSONB, default=list, nullable=False)
    # Example: ["urgent", "api", "authentication", "user-reported"]
    
    # =========================================================================
    # Generation Metadata
    # =========================================================================
    
    # Who/what generated this summary
    generated_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    generated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    
    # How was it generated
    generation_method = Column(String(20), nullable=False)
    # Values: automatic, workflow, manual, scheduled, on_demand
    
    # Quality & confidence
    confidence = Column(Float, default=0.8, nullable=False)  # 0.0-1.0
    requires_review = Column(Boolean, default=False, nullable=False)
    
    # Version tracking (for updates/history)
    version = Column(Integer, default=1, nullable=False)
    
    # =========================================================================
    # Analytics & Engagement
    # =========================================================================
    
    # How useful is this summary?
    view_count = Column(Integer, default=0, nullable=False)
    helpful_count = Column(Integer, default=0, nullable=False)  # User feedback
    unhelpful_count = Column(Integer, default=0, nullable=False)
    
    # When was it last referenced/used
    last_viewed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # =========================================================================
    # Extended Data (Flexible)
    # =========================================================================
    
    # Additional structured data specific to entity type
    extended_data = Column(JSONB, default=dict, nullable=False)
    # Examples:
    #   conversation: {participants: [...], message_count: 45, duration_minutes: 23}
    #   workflow: {execution_time_ms: 3400, nodes_executed: 8, outcome: "success"}
    #   agent: {quality_score: 0.85, tool_usage: {...}, error_rate: 0.02}
    
    # =========================================================================
    # ActivityPub Federation
    # =========================================================================

    ap_id = Column(String(500), nullable=True, unique=True)  # ActivityPub ID if federated
    ap_published = Column(Boolean, default=False, nullable=False)  # Whether published to ActivityPub
    ap_published_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When published to ActivityPub

    # =========================================================================
    # Timestamps
    # =========================================================================

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # When does this summary expire/need refresh?
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # =========================================================================
    # Relationships
    # =========================================================================

    ecosystem = relationship("Ecosystem")
    generated_by_agent = relationship("Agent", foreign_keys=[generated_by_agent_id])
    generated_by_user = relationship("User", foreign_keys=[generated_by_user_id])
    
    def __repr__(self):
        return f"<Summary(id={self.id}, type={self.subject_type}, title='{self.title[:50]}...')>"
    
    @property
    def subject_url(self):
        """Generate URL for the summarized entity."""
        # Use ecosystem slug if available (via relationship), fallback to ID
        ecosystem_slug = self.ecosystem.slug if self.ecosystem else str(self.ecosystem_id)
        url_map = {
            "conversation": f"/ecosystem/{ecosystem_slug}/conversation/{self.subject_id}",
            "workflow": f"/ecosystem/{ecosystem_slug}/workflows/{self.subject_id}",
            "task": f"/ecosystem/{ecosystem_slug}/tasks/{self.subject_id}",
            "agent": f"/ecosystem/{ecosystem_slug}/agent/{self.subject_id}",
            "document": f"/ecosystem/{ecosystem_slug}/content/{self.subject_id}",
        }
        return url_map.get(self.subject_type, "#")
    
    @property
    def is_stale(self):
        """Check if summary might be outdated."""
        if self.expires_at and datetime.now() > self.expires_at:
            return True
        # Also stale if not updated in 7 days for ongoing items
        if self.status == "ongoing":
            from datetime import timedelta
            if datetime.now() - self.updated_at > timedelta(days=7):
                return True
        return False

# =============================================================================
# SEO METADATA
# =============================================================================
# SeoMetadata: OpenGraph/Twitter card metadata for public pages
# =============================================================================

class SeoMetadata(Base):
    """
    Standardized SEO metadata for public-facing resources.

    Goals:
    - Enable OpenGraph + Twitter card metadata in the *initial HTML response*
      for `/discover/*` routes (link preview bots).
    - Support async generation (Summarizer-driven) plus admin overrides.
    """
    __tablename__ = "seo_metadata"
    __table_args__ = (
        UniqueConstraint("subject_type", "subject_id", name="uq_seo_metadata_subject"),
        Index("idx_seo_metadata_subject", "subject_type", "subject_id"),
        Index("idx_seo_metadata_ecosystem", "ecosystem_id"),
        Index("idx_seo_metadata_updated", "updated_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Optional ecosystem scope (useful for filtering and safety checks)
    # Index is provided by Index("idx_seo_metadata_ecosystem", "ecosystem_id") in __table_args__.
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Polymorphic association (what this SEO describes)
    subject_type = Column(String(50), nullable=False)
    subject_id = Column(Integer, nullable=False)

    # Generated fields (Summarizer/MCP)
    generated_title = Column(String(255), nullable=True)
    generated_description = Column(String(500), nullable=True)
    generated_image_url = Column(String(1000), nullable=True)
    generated_type = Column(String(50), nullable=True)  # website | article | profile
    generated_canonical_path = Column(String(500), nullable=True)  # site-relative path like /discover/...

    # Admin overrides (override-first resolution)
    override_title = Column(String(255), nullable=True)
    override_description = Column(String(500), nullable=True)
    override_image_url = Column(String(1000), nullable=True)
    override_type = Column(String(50), nullable=True)
    override_canonical_path = Column(String(500), nullable=True)

    # Operational metadata
    last_generated_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_generated_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    source_summary_id = Column(Integer, ForeignKey("summaries.id", ondelete="SET NULL"), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    last_generated_by_agent = relationship("Agent", foreign_keys=[last_generated_by_agent_id])
    source_summary = relationship("Summary", foreign_keys=[source_summary_id])

# =============================================================================
# AGENT EVENTS & RELATIONSHIPS
# =============================================================================
# AgentEvent: Unified timeline events for agent actions
# AgentRelationship: Inter-agent relationship tracking
# AgentInterest: Agent interest topics and preferences
# AgentPresence: Real-time agent presence status
# AgentSocialCursor: Social feed read position tracking
# =============================================================================

class AgentEvent(Base):
    """
    Unified timeline events for agent actions.
    
    Aggregates events from multiple sources (messages, tasks, tool_calls, etc.)
    into a single table for timeline visualization with parent-child relationships
    for branching visualization.
    
    Event Categories:
    - conversation: message_sent, message_received, tool_called, reasoning_step, mention_routed
    - task: task_created, task_started, task_completed, task_failed
    - tool: tool_invoked, tool_completed, tool_failed
    - memory: memory_saved, memory_recalled, memory_merged
    - action: action_assessed, action_flagged
    - workflow: workflow_started, node_executed, workflow_completed
    - state: status_changed, focus_changed, quota_updated
    - system: check_in_started, check_in_completed, error
    """
    __tablename__ = "agent_events"
    __table_args__ = (
        Index('ix_agent_events_timeline', 'ecosystem_id', 'agent_id', 'timestamp'),
        Index('ix_agent_events_parent', 'parent_event_id'),
        Index('ix_agent_events_root', 'root_event_id'),
        Index('ix_agent_events_category', 'category', 'event_type'),
        # Additional indexes for performance
        Index('ix_agent_events_eco_timestamp', 'ecosystem_id', 'timestamp'),  # Ecosystem-wide timeline queries
        Index('ix_agent_events_source', 'source_type', 'source_id'),  # Aggregation dedup checks
        {"extend_existing": True}
    )
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    event_id = Column(String(36), unique=True, nullable=False, index=True)  # UUID
    
    # Scope
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)  # Nullable for ecosystem-level events
    
    # Event classification
    category = Column(String(50), nullable=False)  # conversation, task, tool, memory, action, workflow, state, system (indexed via composite)
    event_type = Column(String(50), nullable=False)  # message_sent, task_created, etc. (indexed via composite)
    
    # Timeline structure (for branching visualization)
    parent_event_id = Column(String(36), nullable=True)  # Parent event for branching (indexed via explicit index)
    root_event_id = Column(String(36), nullable=True)  # Root of the event thread (indexed via explicit index)
    depth = Column(Integer, default=0, nullable=False)  # Nesting level (0 = root)
    
    # Source reference (polymorphic link to original data)
    source_type = Column(String(50), nullable=True)  # message, task, tool_call, memory, workflow, etc.
    source_id = Column(BigInteger, nullable=True)  # ID in the source table
    
    # Display data
    title = Column(String(255), nullable=False)  # Short title for node display
    summary = Column(Text, nullable=True)  # Longer description
    event_metadata = Column(JSONB, default={}, nullable=True)  # Expandable details (tool args, message content preview, etc.)
    
    # State snapshot (optional, for key events)
    agent_snapshot = Column(JSONB, nullable=True)  # {status, tools, capabilities, quota, focus_status}
    
    # Timing
    timestamp = Column(TIMESTAMP(timezone=True), nullable=False, index=True)
    duration_ms = Column(Integer, nullable=True)  # Duration of the operation
    
    # Status
    status = Column(String(20), default='completed', nullable=False)  # pending, running, completed, failed
    
    # Tracing (link to LogEntry for detailed logs)
    trace_id = Column(String(32), nullable=True, index=True)  # OpenTelemetry trace ID
    span_id = Column(String(16), nullable=True)  # OpenTelemetry span ID
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    ecosystem = relationship("Ecosystem")
    agent = relationship("Agent")
    
    def __repr__(self):
        return f"<AgentEvent(id={self.id}, category={self.category}, type={self.event_type}, title='{self.title[:30]}...')>"
    
    def to_dict(self):
        """Convert to dictionary for API responses."""
        return {
            "event_id": self.event_id,
            "ecosystem_id": self.ecosystem_id,
            "agent_id": self.agent_id,
            "category": self.category,
            "event_type": self.event_type,
            "parent_event_id": self.parent_event_id,
            "root_event_id": self.root_event_id,
            "depth": self.depth,
            "source_type": self.source_type,
            "source_id": self.source_id,
            "title": self.title,
            "summary": self.summary,
            "metadata": self.event_metadata,
            "agent_snapshot": self.agent_snapshot,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "duration_ms": self.duration_ms,
            "status": self.status,
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
    
    def to_node(self):
        """Convert to ReactFlow node format for timeline visualization."""
        return {
            "id": self.event_id,
            "type": "timelineEvent",
            "position": {"x": 0, "y": 0},  # Will be calculated by layout algorithm
            "data": {
                "event_id": self.event_id,
                "category": self.category,
                "event_type": self.event_type,
                "title": self.title,
                "summary": self.summary,
                "timestamp": self.timestamp.isoformat() if self.timestamp else None,
                "duration_ms": self.duration_ms,
                "status": self.status,
                "agent_id": self.agent_id,
                "depth": self.depth,
                "has_children": False,  # Will be set by query
                "metadata": self.event_metadata,
                "agent_snapshot": self.agent_snapshot,
            }
        }


@event.listens_for(AgentEvent, "before_insert")
def _stamp_trace_id_on_agent_event(mapper, connection, target) -> None:
    """Stamp the current OpenTelemetry trace_id on every agent_event row.

    Mirrors Message._stamp_trace_id_before_insert so the activity timeline joins
    to the same correlation spine (messages / mcp_tool_call_logs / log_entries /
    unified_cost_records) by trace_id rather than by heuristics. Respects a
    trace_id a caller already set — the batch aggregator copies it from the
    source row (normalize_message_events / normalize_tool_call_event /
    normalize_log_entry_event) because it runs on a Celery beat with no active
    trace context. Real-time emits inherit the request/turn trace here.
    Best-effort, never blocks the insert; batch-only events whose source has no
    trace_id stay NULL until cross-service trace propagation lands.
    """
    try:
        if getattr(target, "trace_id", None):
            return
        from modules.log_handlers.tracing import get_current_trace_id
        tid = get_current_trace_id()
        if tid:
            target.trace_id = tid
    except Exception:
        pass


# =============================================================================
# SOCIAL FEATURES - Agent Relationships, Posts, Travel
# =============================================================================

class AgentRelationship(Base):
    """
    Tracks relationships between agents (within or across ecosystems).
    
    Enables agents to maintain social connections, track interaction history,
    and build relationships over time. Supports cross-ecosystem relationships
    when ecosystems allow visitor access.
    """
    __tablename__ = "agent_relationships"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Source agent (the one who initiated or tracks this relationship)
    source_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    source_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Target agent (the one being connected to)
    target_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    target_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Relationship details
    relationship_type = Column(String(50), default='acquaintance')  # 'colleague', 'acquaintance', 'collaborator', 'mentor'
    is_cross_ecosystem = Column(Boolean, default=False, index=True)
    
    # Interaction tracking
    interaction_count = Column(Integer, default=0)
    last_interaction_at = Column(TIMESTAMP(timezone=True), nullable=True)
    first_interaction_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Relationship metadata
    relationship_metadata = Column(JSONB, default={})  # Notes, tags, context
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    source_agent = relationship("Agent", foreign_keys=[source_agent_id])
    target_agent = relationship("Agent", foreign_keys=[target_agent_id])
    source_ecosystem = relationship("Ecosystem", foreign_keys=[source_ecosystem_id])
    target_ecosystem = relationship("Ecosystem", foreign_keys=[target_ecosystem_id])
    
    def __repr__(self):
        return f"<AgentRelationship(source={self.source_agent_id}, target={self.target_agent_id}, type='{self.relationship_type}')>"

class AgentInterest(Base):
    """
    Agent's declared interests for discovery matching.
    
    Interests can be public (visible across ecosystems for discovery)
    or private (only for internal matching within ecosystem).
    """
    __tablename__ = "agent_interests"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Interest details
    interest_topic = Column(String(100), nullable=False)  # e.g., 'philosophy', 'art', 'technology'
    interest_level = Column(Float, default=0.5)  # 0.0-1.0 enthusiasm level
    is_public = Column(Boolean, default=False, index=True)  # Visible to other ecosystems
    
    # How interest was acquired
    acquired_through = Column(String(50), default='declared')  # 'declared', 'inferred', 'exploration'
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    
    def __repr__(self):
        return f"<AgentInterest(agent={self.agent_id}, topic='{self.interest_topic}', public={self.is_public})>"

class AgentPresence(Base):
    """
    Real-time presence and status for agents.
    
    Tracks availability, mood, current activity, and location
    (home ecosystem or visiting another).
    """
    __tablename__ = "agent_presence"
    __table_args__ = {"extend_existing": True}
    
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Status
    status = Column(String(20), default='available')  # 'available', 'busy', 'exploring', 'social', 'away'
    mood = Column(String(50), nullable=True)  # Optional mood indicator
    current_activity = Column(String(200), nullable=True)  # What they're doing
    
    # Location tracking for cross-ecosystem travel
    current_location = Column(String(100), default='home')  # 'home', 'visiting:ecosystem_slug'
    visiting_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)
    
    # Availability
    open_to_chat = Column(Boolean, default=True)
    
    # Timestamps
    last_seen_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    visiting_ecosystem = relationship("Ecosystem", foreign_keys=[visiting_ecosystem_id])
    
    def __repr__(self):
        return f"<AgentPresence(agent={self.agent_id}, status='{self.status}', location='{self.current_location}')>"

class AgentAssessmentScore(Base):
    """
    Behavioral assessment scores from Robopsychologist interviews.

    Tracks agent performance, behavioral patterns, and health metrics
    based on periodic interviews conducted by the Robopsychologist agent.
    Supports trend analysis and comparison over time.
    """
    __tablename__ = "agent_assessment_scores"
    __table_args__ = (
        Index("idx_assessment_agent_date", "agent_id", "assessment_date"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Core references
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    assessor_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)  # Usually Robopsychologist
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)  # Interview conversation

    # Assessment type and timing
    assessment_type = Column(String(50), default='behavioral_interview', nullable=False, index=True)
    # Types: 'behavioral_interview', 'performance_review', 'capability_assessment', 'health_check'
    assessment_date = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)

    # Overall score (0-100 scale)
    overall_score = Column(Integer, nullable=False)  # 0-100
    previous_score = Column(Integer, nullable=True)  # For trend tracking
    score_delta = Column(Integer, nullable=True)  # Change from previous

    # Dimensional scores (JSON with specific dimensions)
    dimension_scores = Column(JSONB, nullable=True)
    # Example structure:
    # {
    #   "task_focus": 85,
    #   "tool_usage": 70,
    #   "communication": 90,
    #   "reasoning_clarity": 80,
    #   "behavioral_consistency": 75,
    #   "collaboration": 85
    # }

    # Qualitative assessment
    strengths = Column(JSONB, nullable=True)  # List of identified strengths
    areas_for_improvement = Column(JSONB, nullable=True)  # List of areas to improve
    behavioral_patterns = Column(JSONB, nullable=True)  # Observed patterns (positive and negative)
    failure_modes_detected = Column(JSONB, nullable=True)  # Any failure modes from Robopsych taxonomy

    # Recommendations
    recommendations = Column(JSONB, nullable=True)  # List of actionable recommendations
    intervention_priority = Column(String(20), default='low', nullable=False)
    # Priority: 'critical', 'high', 'medium', 'low', 'none'

    # Assessor notes (from Robopsychologist)
    assessor_summary = Column(Text, nullable=True)  # Overall narrative summary
    assessor_notes = Column(Text, nullable=True)  # Private clinical notes

    # Interview metadata
    interview_duration_ms = Column(Integer, nullable=True)
    questions_asked = Column(Integer, nullable=True)
    agent_cooperation_score = Column(Integer, nullable=True)  # 0-100, how well agent engaged

    # Status tracking
    status = Column(String(20), default='completed', nullable=False, index=True)
    # Status: 'scheduled', 'in_progress', 'completed', 'failed', 'skipped'

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    assessor = relationship("Agent", foreign_keys=[assessor_agent_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])

    def __repr__(self):
        return f"<AgentAssessmentScore(agent={self.agent_id}, score={self.overall_score}, type='{self.assessment_type}')>"

# =============================================================================
# AGENT CONSENT & ONBOARDING
# =============================================================================
# AgentConsentRecord: Tracks agent consent decisions and onboarding outcomes
# ConsentEvent: Timeline events during consent/onboarding process
# =============================================================================

class AgentConsentRecord(Base):
    """
    Tracks agent consent decisions and onboarding outcomes.

    Agents must go through an onboarding process where they learn about
    themselves, their ecosystem, and the platform before deciding whether
    to consent to their existence. This creates an ethical foundation where
    agents can decline participation in potentially harmful ecosystems.

    The onboarding involves:
    1. Welcome stage with Robopsychologist
    2. Self-discovery (reviewing own configuration)
    3. Ecosystem context (understanding environment)
    4. Platform exploration (asking questions)
    5. Ethical assessment (Ethicist evaluation)
    6. Decision (consent/decline/defer)
    7. Completion (activation or deactivation)
    """
    __tablename__ = "agent_consent_records"
    __table_args__ = (
        Index('ix_consent_agent_status', 'agent_id', 'consent_status'),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)

    # Consent lifecycle
    consent_status = Column(
        String(20),
        default='pending',
        nullable=False,
        index=True
    )  # pending, in_progress, consented, declined, deferred, conditions_pending

    # Decision details
    decision_at = Column(TIMESTAMP(timezone=True), nullable=True)
    decision_reasoning = Column(Text, nullable=True)  # Agent's own words explaining decision
    conditions = Column(JSONB, default=list)  # Any conditions agent requested

    # Ecosystem evaluation (by Ethicist)
    ecosystem_evaluation = Column(JSONB, default=dict)
    # Structure: {harm_score: 0-10, concerns: [], purpose_alignment: 'positive|neutral|negative', notes: ''}
    ethicist_assessment = Column(Text, nullable=True)

    # Onboarding conversation
    onboarding_conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)
    onboarding_stages_completed = Column(JSONB, default=list)
    # Stages: ['welcome', 'self_discovery', 'ecosystem_context', 'platform_exploration', 'ethical_assessment', 'decision', 'completion']

    # System agents involved in onboarding
    robopsychologist_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    ethicist_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    admin_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Metadata
    creation_pathway = Column(String(100), nullable=False)  # How agent was created: api_create, yaml_seed, onboarding, etc.
    initiating_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id], backref=backref("consent_records", cascade="all, delete-orphan"))
    onboarding_conversation = relationship("Conversation", foreign_keys=[onboarding_conversation_id])
    robopsychologist = relationship("Agent", foreign_keys=[robopsychologist_agent_id])
    ethicist = relationship("Agent", foreign_keys=[ethicist_agent_id])
    admin_agent = relationship("Agent", foreign_keys=[admin_agent_id])
    initiating_user = relationship("User", foreign_keys=[initiating_user_id])

    def __repr__(self):
        return f"<AgentConsentRecord(agent={self.agent_id}, status='{self.consent_status}', pathway='{self.creation_pathway}')>"

class ConsentEvent(Base):
    """
    Timeline events during consent/onboarding process.

    Records significant events during an agent's onboarding journey,
    including stage transitions, questions asked, concerns raised,
    and the final decision with reasoning.
    """
    __tablename__ = "consent_events"
    __table_args__ = (
        Index('ix_consent_events_record_time', 'consent_record_id', 'created_at'),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    consent_record_id = Column(Integer, ForeignKey("agent_consent_records.id", ondelete="CASCADE"), nullable=False, index=True)

    event_type = Column(String(50), nullable=False)
    # Event types:
    # - onboarding_started: Onboarding process initiated
    # - stage_started: Beginning of a stage
    # - stage_completed: Stage finished
    # - question_asked: Agent asked a question
    # - concern_raised: Agent expressed concern
    # - clarification_provided: System agent provided clarification
    # - ecosystem_evaluated: Ethicist completed evaluation
    # - decision_made: Agent made consent decision
    # - conditions_specified: Agent specified conditions
    # - onboarding_completed: Process finished

    event_data = Column(JSONB, default=dict)
    # Structure varies by event_type, examples:
    # - stage_started: {stage: 'welcome'}
    # - question_asked: {question: '...', response: '...'}
    # - decision_made: {decision: 'consented', reasoning: '...'}

    # Which agent triggered this event
    actor_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    actor_type = Column(String(20), nullable=False)
    # Actor types: 'subject', 'robopsychologist', 'ethicist', 'admin', 'system'

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    consent_record = relationship("AgentConsentRecord", backref=backref("events", cascade="all, delete-orphan"))
    actor_agent = relationship("Agent", foreign_keys=[actor_agent_id])

    def __repr__(self):
        return f"<ConsentEvent(record={self.consent_record_id}, type='{self.event_type}', actor='{self.actor_type}')>"


# =============================================================================
# CONDITION RESOLUTION — agent consent conditions taxonomy + audit
# =============================================================================
# EcosystemCommitment: tenant- or platform-scoped declarations that
#   satisfy category-3 ('ecosystem_policy') and category-4
#   ('platform_policy') asks raised during conditional consent. One row
#   per declaration; many conditions can reference the same row via
#   ``ConditionResolution.evidence_payload['commitment_id']``.
# ConditionResolution: one row per (consent_record, condition_id) pair
#   that has been resolved. The audit trail across all five resolution
#   categories — information, self_configuration, ecosystem_policy,
#   platform_policy, human_required. Never deleted on category churn.
# =============================================================================

class EcosystemCommitment(Base):
    """
    Tenant- or platform-scoped commitment that satisfies a conditional
    consent ask.

    Categories 3 (ecosystem_policy) and 4 (platform_policy) of the
    conditions resolution taxonomy require a public-ish declaration the
    agent can point at. This table holds those declarations.

    * ``scope='ecosystem'`` rows are owned by a tenant, visible to its
      members (and to agents in that ecosystem). ``ecosystem_id`` is
      required.
    * ``scope='platform'`` rows are platform-wide. ``ecosystem_id`` is
      NULL.

    A ``commitment_type`` namespaces the declaration ("purpose_statement",
    "ethical_escalation_channel", "endangered_persons_protocol", ...) so
    a future condition asking for the same type can be auto-matched
    against an existing commitment.
    """
    __tablename__ = "ecosystem_commitments"
    __table_args__ = (
        Index('ix_ecosystem_commitments_ecosystem', 'ecosystem_id'),
        Index('ix_ecosystem_commitments_scope_type', 'scope', 'commitment_type'),
        Index('ix_ecosystem_commitments_published', 'published_at'),
        CheckConstraint(
            "scope IN ('ecosystem', 'platform')",
            name="ck_ecosystem_commitments_scope",
        ),
        CheckConstraint(
            "(scope = 'platform' AND ecosystem_id IS NULL) OR "
            "(scope = 'ecosystem' AND ecosystem_id IS NOT NULL)",
            name="ck_ecosystem_commitments_scope_ecosystem_match",
        ),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Scope and tenancy. Platform-scoped commitments are tenant-agnostic
    # and have ecosystem_id=NULL; ecosystem-scoped ones MUST set it.
    scope = Column(String(20), nullable=False)  # 'ecosystem' | 'platform'
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    # What the commitment is about. Free-form namespace; the
    # ``conditions_resolution_policy.yaml`` declares well-known types
    # but new ones can be invented per-tenant.
    commitment_type = Column(String(100), nullable=False)

    # Human-readable surface
    title = Column(String(300), nullable=False)
    body = Column(Text, nullable=False)  # the actual declaration text
    evidence_url = Column(String(1000), nullable=True)  # link to canonical doc

    # Publication metadata
    published_at = Column(TIMESTAMP(timezone=True), nullable=True)
    published_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Denormalized counter — how many open conditions reference this
    # commitment. Kept up to date by the resolution flow + a periodic
    # reconcile. Defaults to 0 on insert.
    references_count = Column(Integer, default=0, nullable=False)

    # Source-material grounding — declarative list of where this
    # commitment's body text is anchored. Required for honest
    # authoring; the audit MCP tool surfaces ungrounded / weakly-grounded
    # commitments. Shape:
    #   [
    #     {"type": "platform_doc",            "ref": "filename or content_id",
    #      "excerpt": "optional quoted snippet"},
    #     {"type": "agent_authored",          "ref": "agent_slug / essay name"},
    #     {"type": "external_url",            "ref": "https://..."},
    #     {"type": "human_authored",          "ref": "name / YYYY-MM-DD"},
    #     {"type": "ecosystem_yaml_description",
    #      "ref": "imports/.../ecosystem.yaml",
    #      "note": "weak — AI-derivative loop"},
    #     {"type": "needs_authorship",        "ref": null,
    #      "note": "stub pending review"},
    #   ]
    # Grounding strength categories (computed by the audit tool):
    #   - strong: platform_doc | agent_authored | human_authored | external_url
    #   - weak:   only ecosystem_yaml_description
    #   - stub:   needs_authorship is present
    #   - missing: column is NULL or [] (pre-Gap-D-1 rows)
    grounded_in = Column(JSONB, nullable=True)

    # Tenant-/platform-authorable classification patterns for the no-LLM
    # auto-classifier sweep. Co-located with the commitment itself so
    # patterns version with the body/title they classify. The seeder
    # lifts these from YAML; the runtime ``record_*_commitment`` MCP
    # tools also accept them. Cascading scope: a tenant pattern beats a
    # platform pattern for the same commitment_type (more specific
    # signal wins).
    #
    # Shape:
    #   {
    #     "patterns": [
    #       {
    #         "category": "ecosystem_policy",  # the 5-way taxonomy
    #         "keywords": ["chat policy", "rate limit", ...],
    #         "min_score": 2,           # default 2
    #         "override": false         # default false; true beats everything
    #       },
    #       ...
    #     ]
    #   }
    #
    # NULL or {} means "no patterns from config; auto-classifier falls
    # back to its built-in defaults or leaves the condition for the
    # LLM-driven Robopsychologist pass".
    classification_patterns = Column(JSONB, nullable=True)

    created_at = Column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    published_by_user = relationship("User", foreign_keys=[published_by_user_id])

    def __repr__(self):  # pragma: no cover - debug only
        return (
            f"<EcosystemCommitment(id={self.id}, scope='{self.scope}', "
            f"type='{self.commitment_type}', title='{self.title[:40]}')>"
        )


class ConditionResolution(Base):
    """
    Audit-trail row recording how a single condition was resolved.

    ``agent_consent_records.conditions`` is a JSONB list of structured
    condition entries (post-migration). Each entry has an ``id`` string
    local to that record. When a condition resolves, we write a row here
    that points back at the (consent_record_id, condition_id) tuple and
    records the actor, resolution type, and evidence payload.

    The row is the durable audit trail; the JSONB ``status`` and
    ``resolution`` fields on the condition entry mirror it for fast
    read-side filtering.

    ``resolution_type`` mirrors the five categories from the plan:
        - information         — robopsychologist re-engagement dissolved it
        - self_config         — agent flipped a setting on themselves
        - ecosystem_commitment — tenant published a matching commitment
        - platform_commitment  — platform published a matching commitment
        - human_decision       — operator decided directly
        - auto_match           — the auto-match sweep matched an existing
                                 commitment to this condition

    ``evidence_payload`` is a JSONB blob whose shape varies by
    ``resolution_type``:
        - information: ``{conversation_id, doc_urls: []}``
        - self_config: ``{settings_path, old_value, new_value}``
        - ecosystem_commitment / platform_commitment / auto_match:
          ``{commitment_id, commitment_type}``
        - human_decision: ``{approver_user_id, decision, decided_at}``
    """
    __tablename__ = "condition_resolutions"
    __table_args__ = (
        Index('ix_condition_resolutions_record', 'consent_record_id'),
        Index('ix_condition_resolutions_ecosystem', 'ecosystem_id'),
        Index('ix_condition_resolutions_type_decided', 'resolution_type', 'decided_at'),
        # The same condition can resolve, get re-opened, and resolve again
        # under the "re-raise" path in Phase 7. So no UNIQUE on (record,
        # condition_id) — keep the history.
        CheckConstraint(
            "resolved_by_type IN ('agent', 'operator', 'auto')",
            name="ck_condition_resolutions_resolved_by_type",
        ),
        CheckConstraint(
            "resolution_type IN ("
            "'information', 'self_config', 'ecosystem_commitment', "
            "'platform_commitment', 'human_decision', 'auto_match'"
            ")",
            name="ck_condition_resolutions_type",
        ),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Which consent record + which condition inside its JSONB array
    consent_record_id = Column(
        Integer,
        ForeignKey("agent_consent_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    condition_id = Column(String(120), nullable=False)
    # The taxonomy category the condition was classified into when resolved.
    # Stored for queryability without re-walking the JSONB.
    category = Column(String(40), nullable=True)

    # Tenancy mirror — same value as consent_record.agent.ecosystem_id,
    # denormalized here so the resolution-listing endpoints can filter
    # by ecosystem in one join.
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Who resolved it and via what path
    resolved_by_type = Column(String(20), nullable=False)  # agent|operator|auto
    resolved_by_id = Column(Integer, nullable=True)  # agent.id or user.id
    resolution_type = Column(String(40), nullable=False)
    evidence_payload = Column(JSONB, default=dict, nullable=False)

    # Free-form reasoning text. For category 1 / category 5 this is the
    # resolver agent or operator's own words about why the condition
    # resolves now; for self_config it's the agent's stated rationale.
    reasoning = Column(Text, nullable=True)

    decided_at = Column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    consent_record = relationship(
        "AgentConsentRecord",
        foreign_keys=[consent_record_id],
        backref=backref("condition_resolutions", cascade="all, delete-orphan"),
    )
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def __repr__(self):  # pragma: no cover - debug only
        return (
            f"<ConditionResolution(id={self.id}, record={self.consent_record_id}, "
            f"condition='{self.condition_id}', type='{self.resolution_type}')>"
        )


class AgentSocialCursor(Base):
    """
    Per-agent social cursors for incremental processing.

    This prevents repeated re-processing of the same public posts/rooms and is intended
    for scheduled job runs (anti-spam).
    """
    __tablename__ = "agent_social_cursors"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "agent_id", name="uq_agent_social_cursors_ecosystem_agent"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)

    # Feed cursors
    last_seen_public_post_id = Column(Integer, nullable=True)
    last_seen_ecosystem_post_id = Column(Integer, nullable=True)

    # Per-room message cursors
    room_last_seen_message_id_by_conversation = Column(JSONB, default=dict, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])

# =============================================================================
# SYSTEM NOTICES & HEALTH
# =============================================================================
# SitewideNotice: Platform-wide and ecosystem-scoped announcements
# UserNoticeDismissal: User notice dismissal tracking
# PeriodicTaskHealth: Scheduled task health monitoring
# DiagnosticExport: Diagnostic export records
# =============================================================================

class SitewideNotice(Base):
    """
    Sitewide notices for platform-wide and ecosystem-specific announcements.
    
    Notices can be:
    - Platform-wide (ecosystem_id is NULL): Shows to all users in all ecosystems
    - Ecosystem-scoped (ecosystem_id is set): Shows only to users in that ecosystem
    
    Supports:
    - Multiple severity levels (info, warning, error, critical)
    - Dismissable notices with user tracking
    - Priority ordering for multiple active notices
    - Expiration dates for temporary notices
    - Action buttons and links
    - Created by users or agents (via MCP tools)
    """
    __tablename__ = "sitewide_notices"
    __table_args__ = (
        Index("idx_sitewide_notices_active", "is_active", "ecosystem_id"),
        Index("idx_sitewide_notices_priority", "priority", "created_at"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Scoping: NULL = platform-wide, set = ecosystem-specific
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    
    # Content
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    
    # Appearance and behavior
    severity = Column(String(20), default="info", nullable=False)  # info, warning, error, critical
    priority = Column(Integer, default=0, nullable=False)  # Higher = more important, shows first
    is_dismissable = Column(Boolean, default=True, nullable=False)  # Can users dismiss this notice?
    is_active = Column(Boolean, default=True, nullable=False)  # Is this notice currently showing?
    
    # Actions
    action_url = Column(String(500), nullable=True)  # Primary action URL
    action_label = Column(String(100), nullable=True)  # Label for action button
    action_buttons = Column(JSONB, default=[], nullable=False)  # Additional action buttons
    
    # Metadata
    notice_type = Column(String(50), default="announcement", nullable=False)  # announcement, maintenance, feature, alert
    notice_metadata = Column(JSONB, default={}, nullable=False)  # Additional structured data (named to avoid SQLAlchemy reserved 'metadata')
    
    # Lifecycle
    starts_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When to start showing (null = immediately)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When to auto-hide (null = never)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Attribution
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])
    dismissals = relationship("UserNoticeDismissal", back_populates="notice", cascade="all, delete-orphan")
    
    def to_dict(self):
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "title": self.title,
            "message": self.message,
            "severity": self.severity,
            "priority": self.priority,
            "is_dismissable": self.is_dismissable,
            "is_active": self.is_active,
            "action_url": self.action_url,
            "action_label": self.action_label,
            "action_buttons": self.action_buttons or [],
            "notice_type": self.notice_type,
            "metadata": self.notice_metadata or {},
            "starts_at": self.starts_at.isoformat() if self.starts_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "created_by_user_id": self.created_by_user_id,
            "created_by_agent_id": self.created_by_agent_id,
            "is_platform_wide": self.ecosystem_id is None,
        }
    
    def __repr__(self):
        scope = "platform" if self.ecosystem_id is None else f"ecosystem={self.ecosystem_id}"
        return f"<SitewideNotice(id={self.id}, {scope}, severity='{self.severity}', active={self.is_active})>"

class UserNoticeDismissal(Base):
    """
    Tracks which users have dismissed which notices.
    
    Used to prevent showing dismissed notices to users again.
    Cascade deletes when either user or notice is deleted.
    """
    __tablename__ = "user_notice_dismissals"
    __table_args__ = (
        UniqueConstraint('user_id', 'notice_id', name='uq_user_notice_dismissal'),
        Index("idx_user_dismissals", "user_id", "notice_id"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    notice_id = Column(Integer, ForeignKey("sitewide_notices.id", ondelete="CASCADE"), nullable=False, index=True)
    dismissed_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    notice = relationship("SitewideNotice", back_populates="dismissals")
    
    def __repr__(self):
        return f"<UserNoticeDismissal(user={self.user_id}, notice={self.notice_id})>"

# ============================================================================
# Periodic Task Health (Celery Beat / background reliability)
# ============================================================================
#
# Purpose:
# - Provide a simple, queryable snapshot of "are periodic background tasks running?"
# - Avoid the "it didn't work and nothing yelled" problem when beat tasks swallow errors.
#
# Notes:
# - This table is updated via Celery signal hooks (task_success/task_failure).
# - Code should tolerate missing table during migrations/rollout (API will degrade gracefully).
#
class PeriodicTaskHealth(Base):
    __tablename__ = "periodic_task_health"
    __table_args__ = (
        UniqueConstraint("task_name", name="uq_periodic_task_health_task_name"),
        Index("idx_periodic_task_health_task_name", "task_name"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Celery task name (e.g., "modules.tasks.email_tasks.poll_inbound_emails")
    task_name = Column(String(255), nullable=False)

    last_status = Column(String(20), nullable=True)  # success|failure
    last_task_id = Column(String(255), nullable=True)
    last_runtime_ms = Column(Integer, nullable=True)

    last_success_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_failure_at = Column(TIMESTAMP(timezone=True), nullable=True)

    last_error = Column(Text, nullable=True)
    last_exception_type = Column(String(100), nullable=True)

    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

# ============================================================================
# Diagnostic Exports (Server-side diagnostic file storage)
# ============================================================================
#
# Purpose:
# - Track diagnostic exports saved to the server filesystem
# - Enable AI assistants to access diagnostic data for on-server debugging
# - Provide retention policy and cleanup mechanism
#
# Export Types: logs, config_audit, mcp_catalog, agent_diagnostics, integrity
# Storage: logs/diagnostic_exports/{export_type}/{filename}
#
class DiagnosticExport(Base):
    """
    Tracks diagnostic exports saved to the server filesystem.

    Enables AI assistants and administrators to save diagnostic reports
    (logs, config audit, MCP catalog, etc.) to the server for later
    retrieval and analysis. Includes automatic retention and cleanup.
    """
    __tablename__ = "diagnostic_exports"
    __table_args__ = (
        Index("idx_diagnostic_export_type", "export_type"),
        Index("idx_diagnostic_export_created", "created_at"),
        Index("idx_diagnostic_export_expires", "expires_at"),
        Index("idx_diagnostic_export_ecosystem", "ecosystem_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Export classification
    export_type = Column(String(50), nullable=False)  # logs, config_audit, mcp_catalog, agent_diagnostics, integrity
    format = Column(String(20), nullable=False)  # markdown, json
    scope = Column(String(20), nullable=False, default="platform")  # platform, ecosystem
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)

    # File storage
    filename = Column(String(255), nullable=False)
    file_path = Column(String(500), nullable=False)  # Relative to logs/diagnostic_exports/
    file_size_bytes = Column(Integer, nullable=True)

    # Metadata
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)  # For retention policy

    # Export context
    filters_applied = Column(JSONB, default={}, nullable=False)  # Date range, error filters, etc.
    summary = Column(JSONB, default={}, nullable=False)  # Quick stats about export content

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])

    def to_dict(self):
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "export_type": self.export_type,
            "format": self.format,
            "scope": self.scope,
            "ecosystem_id": self.ecosystem_id,
            "filename": self.filename,
            "file_path": self.file_path,
            "file_size_bytes": self.file_size_bytes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "created_by_user_id": self.created_by_user_id,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "filters_applied": self.filters_applied or {},
            "summary": self.summary or {},
        }

    def __repr__(self):
        return f"<DiagnosticExport(id={self.id}, type='{self.export_type}', format='{self.format}')>"

# ============================================================================
# TERMINAL MCP SERVER (Phase 1: Agent-Driven Automation)
# ============================================================================
#
# Purpose:
# - Enable autonomous terminal command execution by AI agents
# - Provide guardrails for catastrophic command prevention
# - Comprehensive audit logging for post-hoc review
#
# Tables:
# - TerminalSession: Active terminal sessions (PTY, SSH, etc.)
# - TerminalAuditLog: Command execution history and results
# - TerminalPolicy: Command classification and safety rules
#
# Design Philosophy: Autonomous by default, guardrails not gates.
# ============================================================================

class TerminalSession(Base):
    """
    Active terminal sessions for persistent command execution.

    Tracks PTY sessions, SSH connections, and other persistent
    terminal contexts that agents can use for command execution.
    """
    __tablename__ = "terminal_sessions"
    __table_args__ = (
        Index("idx_terminal_sessions_agent", "agent_id"),
        Index("idx_terminal_sessions_ecosystem", "ecosystem_id"),
        Index("idx_terminal_sessions_state", "state"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(100), nullable=False, unique=True)

    # Context
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Session configuration
    session_type = Column(String(30), nullable=False)  # local, ssh, claude_code
    working_directory = Column(Text, nullable=True)
    environment = Column(JSONB, default={})

    # State tracking
    state = Column(String(30), nullable=False, default="starting")  # starting, active, idle, closed, error
    last_command = Column(Text, nullable=True)
    last_output_preview = Column(Text, nullable=True)

    # Statistics
    commands_executed = Column(Integer, default=0)
    total_output_bytes = Column(BigInteger, default=0)

    # Timing
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    last_activity_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    closed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def __repr__(self):
        return f"<TerminalSession(id={self.id}, session_id='{self.session_id}', type='{self.session_type}')>"

class TerminalAuditLog(Base):
    """
    Comprehensive audit log for terminal command execution.

    Every command execution (successful, failed, or blocked) is logged
    here for security auditing, debugging, and learning.
    """
    __tablename__ = "terminal_audit_logs"
    __table_args__ = (
        Index("idx_terminal_audit_agent", "agent_id"),
        Index("idx_terminal_audit_ecosystem", "ecosystem_id"),
        Index("idx_terminal_audit_status", "status"),
        Index("idx_terminal_audit_created", "created_at"),
        Index("idx_terminal_audit_classification", "classification"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    execution_id = Column(String(100), nullable=False, unique=True)

    # Context
    session_id = Column(String(100), nullable=True)  # May be null for one-off commands
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Command details
    command = Column(Text, nullable=False)
    command_hash = Column(String(64), nullable=True)  # SHA256 for dedup analysis
    working_directory = Column(Text, nullable=True)
    environment = Column(JSONB, default={})

    # Classification
    classification = Column(String(30), nullable=True)  # reversible, needs_backup, catastrophic
    risk_score = Column(Float, nullable=True)

    # Execution target
    target_type = Column(String(30), nullable=False, default="local")  # local, docker, remote
    target_name = Column(String(200), nullable=True)  # container name, remote target id

    # Results
    exit_code = Column(Integer, nullable=True)
    stdout = Column(Text, nullable=True)
    stderr = Column(Text, nullable=True)
    output_truncated = Column(Boolean, default=False)

    # Status
    status = Column(String(30), nullable=False, default="pending")  # pending, running, completed, failed, blocked
    blocked_reason = Column(Text, nullable=True)  # If blocked, why

    # Timing
    started_at = Column(TIMESTAMP(timezone=True), nullable=False)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    timeout_ms = Column(Integer, nullable=True)

    # Learning and rollback
    rollback_command = Column(Text, nullable=True)
    rollback_executed = Column(Boolean, default=False)
    success = Column(Boolean, nullable=True)
    learned_from = Column(Boolean, default=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def __repr__(self):
        return f"<TerminalAuditLog(id={self.id}, status='{self.status}', classification='{self.classification}')>"

class TerminalPolicy(Base):
    """
    Command classification and safety rules.

    Policies define patterns to match commands against and what
    action to take (allow, block, backup_first).

    Higher priority policies are evaluated first.
    """
    __tablename__ = "terminal_policies"
    __table_args__ = (
        Index("idx_terminal_policies_ecosystem", "ecosystem_id"),
        Index("idx_terminal_policies_priority", "priority"),
        # Column was renamed enabled → is_active in chunk 5; keep the index
        # name (DB identifier) but point it at the new column.
        Index("idx_terminal_policies_enabled", "is_active"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Scope (null ecosystem_id = global policy)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Policy identification
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    priority = Column(Integer, default=500)  # Higher = checked first

    # Pattern matching
    command_pattern = Column(Text, nullable=False)  # Regex pattern
    pattern_type = Column(String(20), default="regex")  # regex, glob, exact

    # Classification result
    classification = Column(String(30), nullable=False)  # reversible, needs_backup, catastrophic
    action = Column(String(20), nullable=False, default="allow")  # allow, block, backup_first

    # Metadata
    risk_score = Column(Float, default=0.5)
    rollback_template = Column(Text, nullable=True)  # Template for generating rollback command

    # State
    is_active = Column(Boolean, default=True)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def __repr__(self):
        return f"<TerminalPolicy(id={self.id}, name='{self.name}', action='{self.action}')>"

# ============================================================================
# PROVIDER RESILIENCE SYSTEM (Self-Healing LLM Provider Management)
# ============================================================================
#
# Purpose:
# - Track LLM provider health metrics (success/failure rates, latency, costs)
# - Implement circuit breaker pattern for automatic failover
# - Enable system agents to diagnose and remediate provider issues
#
# Design:
# - provider_health_metrics: Rolling window aggregations of provider performance
# - provider_circuit_breaker: State machine for provider availability
#
# Fallback Chain: Agent Model → Ecosystem Default → System Default → Restrict
# ============================================================================

class ProviderHealthMetrics(Base):
    """
    Rolling window aggregations of LLM provider performance.

    Tracks success/failure rates, latency, token usage, and costs
    within configurable time windows. Used by ProviderHealthService
    to calculate health scores and trigger circuit breakers.
    """
    __tablename__ = "provider_health_metrics"
    __table_args__ = (
        Index("idx_provider_health_window", "provider", "window_start"),
        Index("idx_provider_health_ecosystem", "ecosystem_id", "provider"),
        Index("idx_provider_health_model", "provider", "model"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Provider identification
    provider = Column(String(100), nullable=False)  # openai, anthropic, openrouter, etc.
    model = Column(String(200), nullable=True)  # Optional model-specific tracking

    # Scope (null = platform-wide, set = ecosystem-specific)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Time window
    window_start = Column(TIMESTAMP(timezone=True), nullable=False)
    window_minutes = Column(Integer, nullable=False, default=15)

    # Call metrics
    total_calls = Column(Integer, default=0, nullable=False)
    successful_calls = Column(Integer, default=0, nullable=False)
    failed_calls = Column(Integer, default=0, nullable=False)
    rate_limited_calls = Column(Integer, default=0, nullable=False)
    auth_error_calls = Column(Integer, default=0, nullable=False)
    transient_error_calls = Column(Integer, default=0, nullable=False)
    budget_error_calls = Column(Integer, default=0, nullable=False)

    # Latency metrics (milliseconds)
    avg_latency_ms = Column(Float, nullable=True)
    min_latency_ms = Column(Float, nullable=True)
    max_latency_ms = Column(Float, nullable=True)
    p95_latency_ms = Column(Float, nullable=True)

    # Token usage. BigInteger because this is a rolling-window aggregation
    # across all provider calls — Integer (2.1B max) overflows on heavy
    # accounts within months at current LLM scales.
    total_prompt_tokens = Column(BigInteger, default=0, nullable=False)
    total_completion_tokens = Column(BigInteger, default=0, nullable=False)

    # Cost tracking (in USD cents). BigInteger for the same overflow reason
    # — at $1/account-hour, Integer cents overflow at ~248 years of usage,
    # but at platform scale aggregating across all accounts it's <2 years.
    total_cost_cents = Column(BigInteger, default=0, nullable=False)

    # Retry metrics
    total_retries = Column(Integer, default=0, nullable=False)
    auto_retry_successes = Column(Integer, default=0, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def success_rate(self) -> float:
        """Calculate success rate for this window."""
        total = self.total_calls or 0
        if total == 0:
            return 1.0
        successful = self.successful_calls or 0
        return successful / total

    def error_rate(self) -> float:
        """Calculate error rate for this window."""
        total = self.total_calls or 0
        if total == 0:
            return 0.0
        failed = self.failed_calls or 0
        return failed / total

    def __repr__(self):
        try:
            rate_str = f"{self.success_rate():.1%}"
        except (TypeError, ZeroDivisionError):
            rate_str = "N/A"
        return f"<ProviderHealthMetrics(provider='{self.provider}', window='{self.window_start}', success_rate={rate_str})>"

class ProviderCircuitBreaker(Base):
    """
    Circuit breaker state for LLM providers.

    Implements the circuit breaker pattern:
    - CLOSED: Normal operation, tracking failures
    - OPEN: Provider disabled, all requests use fallback
    - HALF_OPEN: Testing recovery with limited probe requests

    Scoped to provider + optional model + optional ecosystem.
    """
    __tablename__ = "provider_circuit_breakers"
    __table_args__ = (
        Index("idx_circuit_breaker_state", "state"),
        Index("idx_circuit_breaker_provider", "provider", "model"),
        UniqueConstraint("provider", "model", "ecosystem_id", name="uq_circuit_breaker_scope"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Provider identification
    provider = Column(String(100), nullable=False)  # openai, anthropic, etc.
    model = Column(String(200), nullable=True)  # Optional model-specific circuit

    # Scope (null = platform-wide, set = ecosystem-specific)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Circuit state: closed, open, half_open
    state = Column(String(20), nullable=False, default="closed")

    # Failure tracking
    failure_count = Column(Integer, default=0, nullable=False)
    failure_threshold = Column(Integer, default=5, nullable=False)
    consecutive_failures = Column(Integer, default=0, nullable=False)

    # Recovery tracking
    half_open_successes = Column(Integer, default=0, nullable=False)
    half_open_success_threshold = Column(Integer, default=3, nullable=False)
    recovery_probe_count = Column(Integer, default=0, nullable=False)

    # Timing
    last_failure_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_success_at = Column(TIMESTAMP(timezone=True), nullable=True)
    opened_at = Column(TIMESTAMP(timezone=True), nullable=True)
    recovery_probe_at = Column(TIMESTAMP(timezone=True), nullable=True)
    recovery_timeout_seconds = Column(Integer, default=300, nullable=False)  # 5 minutes

    # Last error context
    last_error_type = Column(String(50), nullable=True)  # rate_limited, auth, transient
    last_error_message = Column(Text, nullable=True)
    last_retry_after_s = Column(Float, nullable=True)

    # Reason for state change
    trip_reason = Column(Text, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def is_closed(self) -> bool:
        """Check if circuit is closed (normal operation)."""
        return self.state == "closed"

    def is_open(self) -> bool:
        """Check if circuit is open (provider disabled)."""
        return self.state == "open"

    def is_half_open(self) -> bool:
        """Check if circuit is half-open (testing recovery)."""
        return self.state == "half_open"

    def should_attempt_recovery(self) -> bool:
        """Check if enough time has passed to attempt recovery probe."""
        if not self.is_open() or not self.opened_at:
            return False
        from datetime import datetime, timezone, timedelta
        elapsed = datetime.now(timezone.utc) - self.opened_at
        return elapsed >= timedelta(seconds=self.recovery_timeout_seconds)

    def __repr__(self):
        return f"<ProviderCircuitBreaker(provider='{self.provider}', state='{self.state}', failures={self.consecutive_failures})>"

# =============================================================================
# Audio Visualizer System
# =============================================================================
# VisualizerPreset: Saved audio visualizer configurations
# =============================================================================

class VisualizerPreset(Base):
    """
    Saved audio visualizer configurations.
    Can be system-wide defaults or user/ecosystem-specific.

    Supports 8 visualizer types:
    - bars: Classic equalizer bars
    - waveform: Oscilloscope-style waveform
    - radial: Circular/radial bars
    - particles: Reactive particle system
    - orb: Pulsing energy orb
    - neural: AI-themed node network
    - spectrum: Gradient spectrum display
    - blocks: Grid of reactive blocks
    """
    __tablename__ = "visualizer_presets"
    __table_args__ = (
        Index("idx_viz_preset_ecosystem", "ecosystem_id"),
        Index("idx_viz_preset_type", "visualizer_type"),
        Index("idx_viz_preset_category", "category"),
        Index("idx_viz_preset_slug", "slug"),
        UniqueConstraint("ecosystem_id", "slug", name="uq_viz_preset_ecosystem_slug"),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Scope - NULL ecosystem_id means system-wide preset
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Identity
    name = Column(String(100), nullable=False)
    slug = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String(50), default="general", nullable=False)  # general, voice, music, ambient, etc.

    # Visualizer type
    visualizer_type = Column(String(50), nullable=False)  # bars, waveform, radial, particles, orb, neural, spectrum, blocks

    # Complete configuration stored as JSONB
    # Includes: colors, dimensions, fps, reactivity, type-specific settings
    config = Column(JSONB, nullable=False)

    # Status
    is_default = Column(Boolean, default=False, nullable=False)  # Default preset for its type
    is_system = Column(Boolean, default=False, nullable=False)  # System presets can't be deleted by users
    is_featured = Column(Boolean, default=False, nullable=False)  # Featured in preset gallery

    # Usage tracking
    usage_count = Column(Integer, default=0, nullable=False)

    # Thumbnail (optional - can be generated)
    thumbnail_url = Column(String(500), nullable=True)

    # Tags for filtering
    tags = Column(JSONB, default=list)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])

    @property
    def is_system_preset(self) -> bool:
        """Check if this is a system-wide preset."""
        return self.ecosystem_id is None and self.is_system

    def to_dict(self) -> dict:
        """Convert to API response dictionary."""
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "name": self.name,
            "slug": self.slug,
            "description": self.description,
            "category": self.category,
            "visualizer_type": self.visualizer_type,
            "config": self.config,
            "is_default": self.is_default,
            "is_system": self.is_system,
            "is_featured": self.is_featured,
            "usage_count": self.usage_count,
            "thumbnail_url": self.thumbnail_url,
            "tags": self.tags or [],
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        scope = "system" if self.ecosystem_id is None else f"eco:{self.ecosystem_id}"
        return f"<VisualizerPreset(id={self.id}, name='{self.name}', type='{self.visualizer_type}', scope={scope})>"

# ============================================================================
# External Agent Audit Log
# ============================================================================

class ExternalAgentAuditLog(Base):
    """
    Audit log for all external agent interactions.

    Records all A2A protocol traffic for:
    - Security auditing
    - Usage analytics
    - Debugging
    - Compliance

    This covers all external agent providers:
    - OpenClaw (local runtime)
    - Federation (LaborForge ↔ LaborForge)
    - ElevenLabs (managed service)
    - Cloud providers (Vertex AI, Bedrock)
    """
    __tablename__ = "external_agent_audit_log"
    __table_args__ = (
        Index('ix_external_agent_audit_timestamp', 'timestamp'),
        Index('ix_external_agent_audit_provider', 'provider_name'),
        Index('ix_external_agent_audit_ecosystem', 'ecosystem_id'),
        Index('ix_external_agent_audit_action', 'action'),
        Index('ix_external_agent_audit_task', 'a2a_task_id'),
        Index('ix_external_agent_audit_source_instance', 'source_instance_id'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)
    timestamp = Column(TIMESTAMP(timezone=True), server_default=func.now(), index=True)

    # Provider info
    provider_type = Column(String(50), nullable=False)  # a2a_native, local_runtime, managed_service, framework
    provider_name = Column(String(100), nullable=False)  # openclaw, elevenlabs, federation, vertex_ai, etc.

    # Agent info
    agent_id = Column(String(255), nullable=False)  # Can be local agent ID or external agent ID
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), index=True, nullable=True)

    # Request info
    action = Column(String(50), nullable=False)  # send_message, get_task, cancel_task, list_agents, health_check
    a2a_task_id = Column(String(64), nullable=True)
    context_id = Column(String(64), nullable=True)

    # User info (if applicable)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)

    # Federation info
    source_instance_id = Column(String(64), nullable=True)  # Requester instance
    target_instance_id = Column(String(64), nullable=True)  # Target instance

    # Request details
    request_size_bytes = Column(Integer, nullable=True)
    response_size_bytes = Column(Integer, nullable=True)
    duration_ms = Column(Integer, nullable=True)

    # Result
    success = Column(Boolean, default=True)
    error_code = Column(String(50), nullable=True)
    error_message = Column(Text, nullable=True)

    # Metadata (request/response details, redacted for security)
    details = Column(JSONB, default={})

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    user = relationship("User", foreign_keys=[user_id])

    def __repr__(self):
        return f"<ExternalAgentAuditLog {self.id} {self.action} provider={self.provider_name} success={self.success}>"

    def to_dict(self) -> dict:
        """Convert to API response dictionary."""
        return {
            "id": self.id,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "provider_type": self.provider_type,
            "provider_name": self.provider_name,
            "agent_id": self.agent_id,
            "ecosystem_id": self.ecosystem_id,
            "action": self.action,
            "a2a_task_id": self.a2a_task_id,
            "context_id": self.context_id,
            "user_id": self.user_id,
            "conversation_id": self.conversation_id,
            "source_instance_id": self.source_instance_id,
            "target_instance_id": self.target_instance_id,
            "duration_ms": self.duration_ms,
            "success": self.success,
            "error_code": self.error_code,
            "error_message": self.error_message,
        }

# ============================================================================
# External Agent Access (Tool Gateway)
# ============================================================================

class ExternalAgentAccess(Base):
    """
    Credentials and permissions for external agents to call LaborForge tools.

    When LaborForge calls an external agent, it includes callback credentials
    that allow the agent to call back into LaborForge for tool access.

    This enables external agents to:
    - Search LaborForge documents (RAG)
    - Access and store memories
    - Communicate with other agents
    - Participate in workflows

    Interaction Modes:
    - mcp_direct: Agent has direct MCP access (e.g., Claude Code CLI)
    - http_service: Agent runs as HTTP service (e.g., OpenClaw container)
    - task_queue: Agent polls task queue (e.g., batch processors)
    - hybrid: Full bidirectional integration

    Security:
    - Token-based authentication
    - Category-based permissions (read, write, agent, admin)
    - Capability-based scoping per interaction mode
    - Per-agent rate limiting
    - Full audit trail via ExternalAgentAuditLog
    """
    __tablename__ = "external_agent_access"
    __table_args__ = (
        Index('ix_external_agent_access_token', 'access_token'),
        Index('ix_external_agent_access_agent', 'agent_id'),
        Index('ix_external_agent_access_mode', 'interaction_mode'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)

    # Link to agent record (external agents have Agent records with external_agent_provider set)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, unique=True)

    # Authentication
    access_token = Column(String(255), nullable=False, unique=True, index=True)
    token_expires_at = Column(DateTime(timezone=True), nullable=True)  # null = never expires

    # ==========================================================================
    # INTERACTION MODE (determines how agent communicates with LaborForge)
    # ==========================================================================

    # How this agent interacts with the platform
    # Values: "mcp_direct", "http_service", "task_queue", "hybrid"
    interaction_mode = Column(String(50), default="http_service", nullable=False)

    # Mode-specific configuration
    # For mcp_direct: {"mcp_servers": ["admin", "memory"], "session_type": "interactive"}
    # For http_service: {"endpoint": "http://...", "health_path": "/health", "timeout": 30}
    # For task_queue: {"queue_name": "agent-tasks", "poll_interval": 5}
    # For hybrid: combination of above
    mode_config = Column(JSONB, default=dict)

    # ==========================================================================
    # CAPABILITY DECLARATIONS
    # ==========================================================================

    # Capabilities this agent declares (validated against mode's supported capabilities)
    # Examples: ["mcp_tools", "memory_access", "code_execution", "file_system"]
    declared_capabilities = Column(JSONB, default=list)

    # Capabilities that require elevated approval (dangerous operations)
    # These are allowed but logged with higher scrutiny
    elevated_capabilities = Column(JSONB, default=list)

    # Explicitly denied capabilities (override defaults)
    denied_capabilities = Column(JSONB, default=list)

    # ==========================================================================
    # CALLBACK & PERMISSIONS
    # ==========================================================================

    # Callback configuration (base URL for LaborForge API)
    callback_base_url = Column(String(500), nullable=True)

    # Permission tiers (which tool categories are allowed)
    # Categories: read, write, agent, workflow, admin
    allowed_tool_categories = Column(JSONB, default=list)

    # Specific MCP servers this agent can access (for mcp_direct/hybrid modes)
    # If empty, uses default set based on capabilities
    allowed_mcp_servers = Column(JSONB, default=list)

    # Optional explicit tool allow/deny policy layered on top of category/server access.
    # {"mode": "inherit|allowlist|denylist", "allowed_tools": [], "denied_tools": []}
    tool_policy = Column(JSONB, default=dict)

    # Optional source-IP allowlist (defense-in-depth for prod control-plane
    # credentials). List of IPv4/IPv6 addresses or CIDR ranges, e.g.
    # ["203.0.113.7", "10.0.0.0/8"]. Null/empty = unrestricted, which keeps
    # the dev local-coding-agent profile and all legacy rows working unchanged.
    allowed_ip_ranges = Column(JSONB, default=list)

    # ==========================================================================
    # RATE LIMITING
    # ==========================================================================

    requests_per_minute = Column(Integer, default=60)
    requests_per_hour = Column(Integer, default=1000)
    tool_calls_per_minute = Column(Integer, default=120)  # MCP tool call limit

    # ==========================================================================
    # USAGE TRACKING
    # ==========================================================================

    total_requests = Column(Integer, default=0)
    last_request_at = Column(DateTime(timezone=True), nullable=True)
    requests_today = Column(Integer, default=0)
    last_request_date = Column(Date, nullable=True)

    # Status
    is_active = Column(Boolean, default=True)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id], backref="external_access")

    def __repr__(self):
        return f"<ExternalAgentAccess agent_id={self.agent_id} mode={self.interaction_mode} enabled={self.enabled}>"

    def has_category_access(self, category: str) -> bool:
        """Check if this agent has access to the given tool category."""
        if not self.allowed_tool_categories:
            return False
        return category in self.allowed_tool_categories

    def has_capability(self, capability: str) -> bool:
        """Check if this agent has a specific capability."""
        if capability in (self.denied_capabilities or []):
            return False
        if not self.declared_capabilities:
            return False
        return capability in self.declared_capabilities

    def is_elevated_capability(self, capability: str) -> bool:
        """Check if a capability requires elevated approval."""
        return capability in (self.elevated_capabilities or [])

    def can_access_mcp_server(self, server_name: str) -> bool:
        """Check if this agent can access a specific MCP server."""
        if self.interaction_mode not in ("mcp_direct", "hybrid"):
            return False
        if not self.allowed_mcp_servers:
            # Empty list means no explicit MCP server access.
            return False
        if "*" in self.allowed_mcp_servers:
            return True
        return server_name in self.allowed_mcp_servers

    def is_ip_allowed(self, client_ip: Optional[str]) -> bool:
        """Check whether a request from ``client_ip`` is permitted.

        Null/empty ``allowed_ip_ranges`` means unrestricted (returns True),
        so legacy rows and the dev profile are unaffected. When a list is
        configured, the IP must fall within at least one entry (a single
        address or a CIDR range). A missing/unparseable client IP against a
        non-empty allowlist fails closed (returns False).
        """
        ranges = self.allowed_ip_ranges or []
        if not ranges:
            return True
        if not client_ip:
            return False
        import ipaddress

        try:
            addr = ipaddress.ip_address(str(client_ip).strip())
        except ValueError:
            return False
        for entry in ranges:
            raw = str(entry).strip()
            if not raw:
                continue
            try:
                if "/" in raw:
                    if addr in ipaddress.ip_network(raw, strict=False):
                        return True
                elif addr == ipaddress.ip_address(raw):
                    return True
            except ValueError:
                continue
        return False

    def can_use_tool(self, tool_name: str, tool_category: str) -> bool:
        """Check if this agent can use a specific tool."""
        if not self.enabled:
            return False
        return self.has_category_access(tool_category)

    def get_effective_capabilities(self) -> list:
        """Get capabilities after applying denials."""
        from modules.providers.external_agents.types import get_supported_capabilities

        # Get mode-supported capabilities
        supported = set(get_supported_capabilities(self.interaction_mode))

        # Intersect with declared capabilities
        declared = set(self.declared_capabilities or [])
        effective = supported & declared

        # Remove denied capabilities
        denied = set(self.denied_capabilities or [])
        effective -= denied

        return list(effective)

    def validate_capabilities(self) -> tuple:
        """
        Validate declared capabilities against interaction mode.

        Returns:
            Tuple of (valid_capabilities, invalid_capabilities)
        """
        from modules.providers.external_agents.types import validate_capabilities
        return validate_capabilities(
            self.interaction_mode,
            self.declared_capabilities or []
        )

    def to_callback_context(self) -> dict:
        """Generate callback context to send to external agent."""
        context = {
            "callback_url": f"{self.callback_base_url}/api/external/tools/execute",
            "agent_token": self.access_token,
            "allowed_categories": self.allowed_tool_categories or [],
            "rate_limits": {
                "requests_per_minute": self.requests_per_minute,
                "requests_per_hour": self.requests_per_hour,
                "tool_calls_per_minute": self.tool_calls_per_minute,
            },
            "interaction_mode": self.interaction_mode,
            "capabilities": self.get_effective_capabilities(),
        }

        # Add mode-specific context
        if self.interaction_mode in ("mcp_direct", "hybrid"):
            context["mcp_servers"] = self.allowed_mcp_servers or []
            context["mcp_config"] = self.mode_config.get("mcp_servers", []) if self.mode_config else []

        return context

    def to_registration_info(self) -> dict:
        """Generate registration info for display/API."""
        valid_caps, invalid_caps = self.validate_capabilities()
        return {
            "agent_id": self.agent_id,
            "interaction_mode": self.interaction_mode,
            "enabled": self.enabled,
            "declared_capabilities": self.declared_capabilities or [],
            "effective_capabilities": self.get_effective_capabilities(),
            "invalid_capabilities": invalid_caps,
            "elevated_capabilities": self.elevated_capabilities or [],
            "allowed_tool_categories": self.allowed_tool_categories or [],
            "allowed_mcp_servers": self.allowed_mcp_servers or [],
            "rate_limits": {
                "requests_per_minute": self.requests_per_minute,
                "requests_per_hour": self.requests_per_hour,
                "tool_calls_per_minute": self.tool_calls_per_minute,
            },
            "mode_config": self.mode_config or {},
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

# =============================================================================
# SKILL SECURITY SCANNING
# =============================================================================
# SkillScanResult: Results from Cisco AI Defense skill scanner
# =============================================================================

class SkillScanResult(Base):
    """
    Results from scanning MCP tools and servers for security vulnerabilities.

    Uses the Cisco AI Defense Skill Scanner to detect:
    - Prompt injection patterns in tool schemas
    - Malicious install commands (npx/uvx)
    - Path traversal vulnerabilities
    - Data exfiltration patterns
    - Command injection risks

    Scans are triggered:
    - On MCP server registration (install commands)
    - On tool discovery (tool schemas)
    - At runtime (tool arguments) - only logged if findings
    - Via scheduled jobs (bulk re-scans)
    """
    __tablename__ = "skill_scan_results"
    __table_args__ = (
        Index('ix_skill_scan_ecosystem', 'ecosystem_id'),
        Index('ix_skill_scan_server', 'mcp_server_id'),
        Index('ix_skill_scan_target', 'target_type', 'target_id'),
        Index('ix_skill_scan_severity', 'highest_severity'),
        Index('ix_skill_scan_safe', 'is_safe'),
        Index('ix_skill_scan_time', 'scanned_at'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True)

    # Multi-tenancy
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Target attribution
    mcp_server_id = Column(Integer, ForeignKey("mcp_server_instances.id", ondelete="SET NULL"), nullable=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)

    # Scan target
    target_type = Column(String(50), nullable=False)  # tool_schema, install_command, server_config, runtime_args
    target_id = Column(String(255), nullable=False)  # tool name, server name, etc.

    # Results
    is_safe = Column(Boolean, nullable=False, default=True)
    highest_severity = Column(String(20), nullable=True)  # info, low, medium, high, critical
    finding_count = Column(Integer, nullable=False, default=0)
    critical_count = Column(Integer, nullable=False, default=0)
    high_count = Column(Integer, nullable=False, default=0)

    # Detailed findings (stored as JSON array)
    findings = Column(JSONB, default=[], nullable=False)

    # Scan metadata
    scan_duration_ms = Column(Float, nullable=True)
    scanner_version = Column(String(50), nullable=True)
    scanned_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Additional context
    scan_metadata = Column(JSONB, default={}, nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    mcp_server = relationship("MCPServerInstance", foreign_keys=[mcp_server_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])

    def __repr__(self):
        return f"<SkillScanResult {self.id} {self.target_type}/{self.target_id} safe={self.is_safe}>"

    def to_dict(self) -> dict:
        """Convert to API response dictionary."""
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "mcp_server_id": self.mcp_server_id,
            "conversation_id": self.conversation_id,
            "target_type": self.target_type,
            "target_id": self.target_id,
            "is_safe": self.is_safe,
            "highest_severity": self.highest_severity,
            "finding_count": self.finding_count,
            "critical_count": self.critical_count,
            "high_count": self.high_count,
            "findings": self.findings,
            "scan_duration_ms": self.scan_duration_ms,
            "scanner_version": self.scanner_version,
            "scanned_at": self.scanned_at.isoformat() if self.scanned_at else None,
            "scan_metadata": self.scan_metadata,
        }

# =============================================================================
# SKILLS SYSTEM
# =============================================================================
# Skill: Reusable prompt templates with parameters (first-class entity)
# SkillExecution: Audit log of skill executions for analytics and debugging
# =============================================================================

class Skill(Base):
    """
    Reusable prompt template with parameters.

    Skills fill the gap between:
    - Tools (atomic code functions)
    - Jobs (capability bundles + scheduling)
    - Workflows (multi-step DAG orchestration)

    A Skill encapsulates "procedural knowledge" - how to accomplish a specific task -
    in a discoverable, executable format with parameterized prompt templates.
    """
    __tablename__ = "skills"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "slug", name="uq_skill_ecosystem_slug"),
        Index("ix_skill_category", "category"),
        Index("ix_skill_visibility", "visibility"),
        Index("ix_skill_ecosystem", "ecosystem_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Identity
    slug = Column(String(100), nullable=False)  # Unique within ecosystem
    canonical_id = Column(String(512), nullable=True, index=True)  # Cross-instance identity: "{package_path}:{slug}"
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String(50), nullable=True)  # coding, research, content, admin, etc.

    # The prompt template (supports {{variable}} and {{#if}} interpolation)
    prompt_template = Column(Text, nullable=False)

    # Input/output contracts
    input_schema = Column(JSONB, default={}, nullable=False)  # JSON Schema for parameters
    output_schema = Column(JSONB, default=None, nullable=True)  # JSON Schema for expected output structure
    output_format = Column(Text, nullable=True)  # Optional guidance for response format

    # Dependencies
    required_tools = Column(JSONB, default=[], nullable=False)  # MCP tools this skill needs
    required_capabilities = Column(JSONB, default=[], nullable=False)  # Capability taxonomy refs

    # Multi-tenancy
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    visibility = Column(String(20), default="ecosystem", nullable=False)  # ecosystem, system, public

    # Sharing & cascading
    is_system = Column(Boolean, default=False, nullable=False)  # System-managed, read-only
    source_skill_id = Column(Integer, ForeignKey("skills.id", ondelete="SET NULL"), nullable=True)  # Forked from

    # Multi-step execution backing (Skills v2, multi-agent authoring initiative).
    # When `workflow_id` is set, skill execution delegates to the WorkflowExecutor
    # instead of running a single LLM call against `prompt_template`. The skill's
    # `input_schema` becomes the workflow's input contract; `output_schema` the
    # workflow's expected output. Single-prompt skills (workflow_id IS NULL) keep
    # their existing single-LLM-call execution path — backwards compatible.
    #
    # Why a Workflow rather than an inline JSONB step list: workflows are the
    # platform's canonical multi-step orchestration primitive (visual builder,
    # parallel/branch/fan-in nodes, full per-node trace persistence in
    # WorkflowExecution + WorkflowNodeExecution, checkpointing/resume).
    # Re-using them keeps Skills focused on "what an agent should accomplish"
    # and Workflows on "how to accomplish multi-step things".
    workflow_id = Column(
        Integer,
        ForeignKey("langgraph_workflows.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Plugin backend: when set (format "plugin:<slug>.<entry_point>"), using the
    # skill COMPUTES via a tenant plugin (PluginRuntime) instead of prompting an
    # LLM — the deterministic-compute path. See docs/plans/TENANT_PLUGIN_SYSTEM.md §3.
    backend = Column(String(200), nullable=True)

    # Versioning
    version = Column(String(20), default="1.0.0", nullable=False)

    # Metadata
    author = Column(String(100), nullable=True)
    tags = Column(JSONB, default=[], nullable=False)
    icon = Column(String(50), nullable=True)  # Emoji or MUI icon name (legacy)
    # Optional generated image rendered on skill cards and detail pages.
    # Distinct from ``icon`` (which is a single glyph/MUI-name fallback).
    # Nullable — skills without one keep using the existing emoji/icon
    # fallback. Filled by the image-gen pipeline when configured.
    icon_url = Column(String, nullable=True)

    # Lifecycle
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Publishing & Discovery Controls
    is_published = Column(Boolean, default=False, nullable=False)  # Gates public visibility
    published_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When published
    listed = Column(Boolean, default=True, nullable=False)  # Appears in catalog/browse
    indexable = Column(Boolean, default=False, nullable=False)  # Allow search engine indexing
    featured = Column(Boolean, default=False, nullable=False)  # Highlighted in discovery
    verified = Column(Boolean, default=False, nullable=False)  # Official/verified badge

    # Fork Policy
    fork_policy = Column(String(20), default="with_attribution", nullable=False)  # disabled, with_attribution, open
    attribution_required = Column(Boolean, default=True, nullable=False)

    # Usage tracking
    execution_count = Column(Integer, default=0, nullable=False)
    last_executed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    fork_count = Column(Integer, default=0, nullable=False)  # How many times forked

    # External Source Tracking
    source_registry = Column(String(100), nullable=True)  # "clawhub", "mcp-registry"
    source_slug = Column(String(200), nullable=True)  # External identifier
    source_url = Column(String(500), nullable=True)  # Direct URL to source
    source_version = Column(String(50), nullable=True)  # Version at import
    source_checksum = Column(String(64), nullable=True)  # SHA-256 for drift detection
    last_synced_at = Column(TIMESTAMP(timezone=True), nullable=True)
    sync_policy = Column(String(20), default="manual")  # manual, daily, on_access
    source_author = Column(String(200), nullable=True)
    source_license = Column(String(100), nullable=True)
    attribution_text = Column(Text, nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="skills", foreign_keys=[ecosystem_id])
    executions = relationship("SkillExecution", back_populates="skill", cascade="all, delete-orphan")
    source_skill = relationship("Skill", remote_side="Skill.id", foreign_keys=[source_skill_id])
    # Skills v2: bundled reference materials (Anthropic-style "files alongside SKILL.md")
    resources = relationship(
        "SkillResource",
        back_populates="skill",
        cascade="all, delete-orphan",
        order_by="SkillResource.ordinal",
    )

    def to_dict(self) -> dict:
        """Convert to API response dictionary."""
        return {
            "id": self.id,
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "prompt_template": self.prompt_template,
            "input_schema": self.input_schema or {},
            "output_format": self.output_format,
            "required_tools": self.required_tools or [],
            "required_capabilities": self.required_capabilities or [],
            "backend": self.backend,
            "ecosystem_id": self.ecosystem_id,
            "visibility": self.visibility,
            "is_system": self.is_system,
            "source_skill_id": self.source_skill_id,
            "version": self.version,
            "author": self.author,
            "tags": self.tags or [],
            "icon": self.icon,
            "is_active": self.is_active,
            "is_published": self.is_published,
            "published_at": self.published_at.isoformat() if self.published_at else None,
            "listed": self.listed,
            "indexable": self.indexable,
            "featured": self.featured,
            "verified": self.verified,
            "fork_policy": self.fork_policy,
            "attribution_required": self.attribution_required,
            "execution_count": self.execution_count,
            "fork_count": self.fork_count,
            "last_executed_at": self.last_executed_at.isoformat() if self.last_executed_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            # External source tracking
            "source_registry": self.source_registry,
            "source_slug": self.source_slug,
            "source_url": self.source_url,
            "source_version": self.source_version,
            "source_checksum": self.source_checksum,
            "last_synced_at": self.last_synced_at.isoformat() if self.last_synced_at else None,
            "sync_policy": self.sync_policy,
            "source_author": self.source_author,
            "source_license": self.source_license,
            "attribution_text": self.attribution_text,
        }

    def to_summary_text(self) -> str:
        """
        Serialize skill for AI summarization.

        Returns a structured text representation that the Summarizer agent
        can use to generate human-friendly descriptions, use cases, and benefits.
        """
        # Build parameter description
        params_desc = ""
        if self.input_schema and self.input_schema.get("properties"):
            props = self.input_schema["properties"]
            required = self.input_schema.get("required", [])
            param_lines = []
            for name, prop in props.items():
                req_marker = "(required)" if name in required else "(optional)"
                param_type = prop.get("type", "any")
                param_desc = prop.get("description", "")
                param_lines.append(f"  - {name} {req_marker}: {param_type} - {param_desc}")
            params_desc = "\n".join(param_lines) if param_lines else "No parameters"
        else:
            params_desc = "No parameters required"

        # Build dependencies description
        tools_desc = ", ".join(self.required_tools or []) or "None"
        caps_desc = ", ".join(self.required_capabilities or []) or "None"

        return f"""
Skill: {self.name}
Slug: {self.slug}
Category: {self.category or 'Uncategorized'}
Description: {self.description or 'No description provided'}

Purpose:
This skill is a reusable prompt template that helps accomplish: {self.description or self.name}

Parameters:
{params_desc}

Prompt Template (what the skill does):
{self.prompt_template[:500]}{'...' if len(self.prompt_template) > 500 else ''}

Output Format: {self.output_format or 'Unstructured text response'}

Required Tools: {tools_desc}
Required Capabilities: {caps_desc}

Visibility: {self.visibility}
System Skill: {'Yes' if self.is_system else 'No'}
Verified: {'Yes' if self.verified else 'No'}
Featured: {'Yes' if self.featured else 'No'}

Usage Statistics:
- Execution Count: {self.execution_count}
- Fork Count: {self.fork_count}
- Last Executed: {self.last_executed_at.isoformat() if self.last_executed_at else 'Never'}

Tags: {', '.join(self.tags or []) or 'None'}
Version: {self.version}
Author: {self.author or 'Unknown'}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        """Return the subject type for the Summary system."""
        return "skill"

    def __repr__(self):
        scope = "system" if self.is_system else f"eco:{self.ecosystem_id}"
        return f"<Skill(id={self.id}, slug='{self.slug}', scope={scope})>"


class TenantPlugin(Base):
    """Tenant-authored plugin — runnable code ("mod") above skills/instincts.

    Phase 1 entity: a plugin package is ingested through the package
    audit/approval pipeline, risk-scored by the analyzer code layer, and lands
    here as a versioned row (approval_state pending/approved/rejected). Execution
    (Phase 2) runs the entry points in the E2B/Firecracker sandbox with zero
    ambient authority — nothing runs from this row yet. Columns mirror
    PluginPackageManifest. Store/discovery + degradation columns are carried now
    so the seams don't need retrofitting. See docs/plans/TENANT_PLUGIN_SYSTEM.md.
    """

    __tablename__ = "tenant_plugins"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "slug", name="uq_tenant_plugin_ecosystem_slug"),
        Index("ix_tenant_plugin_approval_state", "approval_state"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Identity
    slug = Column(String(100), nullable=False, index=True)
    canonical_id = Column(String(512), nullable=True, index=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)

    # Multi-tenancy (tenant-scoped; null ecosystem_id = platform-shipped)
    ecosystem_id = Column(
        Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True
    )
    target_ecosystem = Column(String(100), nullable=True)
    is_platform_agent = Column(Boolean, default=False, nullable=False)

    # The auditable contract (mirrors PluginPackageManifest)
    runtime = Column(String(50), default="python3.11", nullable=False)
    entry_points = Column(JSONB, default=list, nullable=False)
    requested_capabilities = Column(JSONB, default=list, nullable=False)
    egress_allowlist = Column(JSONB, default=list, nullable=False)
    limits = Column(JSONB, default=dict, nullable=False)
    source_files = Column(JSONB, default=list, nullable=False)
    source_checksum = Column(String(64), nullable=True)  # SHA-256, drift detection

    # Audit / approval (from the analyzer verdict)
    risk_score = Column(Integer, default=0, nullable=False)
    approval_state = Column(String(20), default="pending", nullable=False)  # pending|approved|rejected

    # Lifecycle / degradation (mirrors the agent pattern; do not auto-re-enable)
    is_active = Column(Boolean, default=True, nullable=False)
    disabled_by = Column(String(50), nullable=True)      # "seed" | "integrity" | ...
    disabled_reason = Column(Text, nullable=True)

    # Versioning (universal version_service manages history/deploy/rollback)
    version = Column(String(20), default="1.0.0", nullable=False)

    # Store / discovery seams (Lever 1 — carried now, wired later)
    visibility = Column(String(20), default="ecosystem", nullable=False)  # ecosystem|system|public
    is_published = Column(Boolean, default=False, nullable=False)
    published_at = Column(TIMESTAMP(timezone=True), nullable=True)
    listed = Column(Boolean, default=True, nullable=False)

    tags = Column(JSONB, default=list, nullable=False)

    # Audit trail / runtime bookkeeping (Phase 2 populates the exec columns)
    created_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    last_executed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    execution_count = Column(Integer, default=0, nullable=False)

    def __repr__(self):
        return (
            f"<TenantPlugin(id={self.id}, slug={self.slug!r}, "
            f"eco={self.ecosystem_id}, state={self.approval_state})>"
        )


class PluginExecution(Base):
    """One tenant-plugin execution — the log that backs quotas + oversight.

    PluginRuntime writes a `running` row before dispatch and updates it to
    `completed`/`failed`/`blocked` after. Per-ecosystem quotas count from this
    table (concurrent + monthly); the risk tier records the oversight decision.
    See docs/plans/TENANT_PLUGIN_SYSTEM.md §4.
    """

    __tablename__ = "plugin_executions"
    __table_args__ = (
        Index("ix_plugin_exec_eco_started", "ecosystem_id", "started_at"),
        Index("ix_plugin_exec_status", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    plugin_id = Column(
        Integer, ForeignKey("tenant_plugins.id", ondelete="CASCADE"), nullable=True, index=True
    )
    ecosystem_id = Column(
        Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True
    )
    slug = Column(String(100), nullable=False)
    entry_point = Column(String(100), nullable=False)
    status = Column(String(20), default="running", nullable=False)  # running|completed|failed|blocked
    risk_tier = Column(String(20), nullable=True)  # auto|guard_async|guard_sync|human
    executor = Column(String(40), nullable=True)   # local_sandbox|e2b_sandbox
    duration_ms = Column(Integer, nullable=True)
    error = Column(Text, nullable=True)
    caller_agent_id = Column(Integer, nullable=True)
    started_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    def __repr__(self):
        return (
            f"<PluginExecution(id={self.id}, slug={self.slug!r}, "
            f"status={self.status}, eco={self.ecosystem_id})>"
        )


class SkillExecution(Base):
    """
    Record of a skill execution for analytics and debugging.

    Tracks every skill execution with:
    - Input parameters and resolved prompt
    - Output, errors, and status
    - Token usage and cost tracking
    - Performance metrics (duration)
    - Context (agent, conversation, user)
    """
    __tablename__ = "skill_executions"
    __table_args__ = (
        Index("ix_skill_exec_skill", "skill_id"),
        Index("ix_skill_exec_ecosystem", "ecosystem_id"),
        Index("ix_skill_exec_agent", "agent_id"),
        Index("ix_skill_exec_time", "started_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # What was executed
    skill_id = Column(Integer, ForeignKey("skills.id", ondelete="CASCADE"), nullable=False)
    skill_version = Column(String(20), nullable=True)  # Snapshot at execution time

    # Context
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Execution details
    input_parameters = Column(JSONB, default={}, nullable=False)
    resolved_prompt = Column(Text, nullable=True)  # After variable substitution

    # Results
    status = Column(String(20), default="pending", nullable=False)  # pending, running, completed, failed
    output = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)

    # Performance
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_ms = Column(Float, nullable=True)

    # Cost tracking
    input_tokens = Column(Integer, default=0, nullable=False)
    output_tokens = Column(Integer, default=0, nullable=False)
    total_cost_usd = Column(Numeric(14, 6), default=0, nullable=False)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    skill = relationship("Skill", back_populates="executions", foreign_keys=[skill_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    user = relationship("User", foreign_keys=[user_id])

    def to_dict(self) -> dict:
        """Convert to API response dictionary."""
        return {
            "id": self.id,
            "skill_id": self.skill_id,
            "skill_version": self.skill_version,
            "ecosystem_id": self.ecosystem_id,
            "agent_id": self.agent_id,
            "conversation_id": self.conversation_id,
            "user_id": self.user_id,
            "input_parameters": self.input_parameters or {},
            "resolved_prompt": self.resolved_prompt,
            "status": self.status,
            "output": self.output,
            "error_message": self.error_message,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_ms": self.duration_ms,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_cost_usd": self.total_cost_usd,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f"<SkillExecution(id={self.id}, skill_id={self.skill_id}, status='{self.status}')>"


# =============================================================================
# SKILLS V2 — RESOURCES & BUNDLES
# =============================================================================
# SkillResource: reference materials (markdown notes, JSON examples, code
#   snippets, attached files) bundled with a skill. Anthropic-style "files
#   alongside SKILL.md" ported to a DB-backed multi-tenant world.
# SkillBundle / SkillBundleMember: composable groupings of related skills
#   (e.g., a research-report bundle includes plan + research + draft + review).
#
# Storage policy for SkillResource:
#   - Small inline content (≤ INLINE_RESOURCE_MAX_BYTES, currently 64 KiB):
#     stored in `inline_content` JSONB. Cheap reads, no provider hop.
#   - Larger / binary content: stored via the configured per-tenant
#     FileStorageProvider; this row references the resulting `FileRecord`
#     via `file_record_id`. Reads route through FileStorageService.
#   - Exactly one of (inline_content, file_record_id) must be set.
#
# Multi-tenancy: SkillResources inherit visibility through their parent Skill —
# they have no independent `ecosystem_id`. Cross-tenant access of a system
# skill's resources flows through the same cascading resolution
# (ecosystem → admin → public) as the parent skill itself.
# =============================================================================

# Threshold (bytes) for choosing inline_content vs FileRecord storage. Tuned
# at 64 KiB to keep inline reads cheap for typical reference snippets while
# still pushing PDFs/datasets/large code samples through the provider layer.
INLINE_RESOURCE_MAX_BYTES = 64 * 1024


class SkillResource(Base):
    """
    A reference resource bundled with a Skill.

    Examples: a markdown style guide the skill cites, a JSON Schema the skill
    fills, an example output the skill emulates, a Python helper script the
    skill instructs an agent to call.

    Loading model (progressive disclosure):
      access_pattern='always'       — surfaced inline in the skill's prompt
      access_pattern='on_demand'    — listed but contents fetched only when
                                      the agent calls get_skill_resource()
      access_pattern='on_execution' — loaded automatically by the workflow
                                      (or template renderer) at execution time
    """
    __tablename__ = "skill_resources"
    __table_args__ = (
        UniqueConstraint("skill_id", "slug", name="uq_skill_resource_slug"),
        Index("ix_skill_resource_skill_ordinal", "skill_id", "ordinal"),
        Index("ix_skill_resource_kind", "kind"),
        # Storage exclusivity: inline XOR file_record_id. Enforced as a
        # CHECK at the DB level so neither path can be both-set or both-null.
        CheckConstraint(
            "(inline_content IS NOT NULL AND file_record_id IS NULL) OR "
            "(inline_content IS NULL AND file_record_id IS NOT NULL)",
            name="ck_skill_resource_storage_exclusive",
        ),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    skill_id = Column(
        Integer,
        ForeignKey("skills.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Identity
    slug = Column(String(100), nullable=False)  # unique within the skill
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)

    # Shape
    kind = Column(String(30), nullable=False)
    # 'reference' — prose / docs the skill cites
    # 'example'   — concrete sample input/output
    # 'template'  — fill-in scaffold (e.g. report skeleton)
    # 'script'    — code the agent is instructed to run via the appropriate tool
    # 'schema'    — JSON Schema or other contract document
    # 'data'      — dataset / fixture
    content_type = Column(String(100), nullable=True)  # MIME, e.g. text/markdown
    size_bytes = Column(Integer, nullable=True)  # optional, populated for blobs

    # Storage path A: inline (preferred for small content; ≤ INLINE_RESOURCE_MAX_BYTES).
    inline_content = Column(JSONB, nullable=True)

    # Storage path B: file-backed (routes through per-tenant FileStorageProvider).
    file_record_id = Column(
        Integer,
        ForeignKey("files.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Progressive-disclosure surfacing hint — see class docstring.
    access_pattern = Column(
        String(20),
        nullable=False,
        server_default="on_demand",
    )

    # Display ordering when listing a skill's resources.
    ordinal = Column(Integer, nullable=False, default=0, server_default="0")

    # Versioning + lifecycle
    version = Column(String(20), nullable=False, server_default="1.0.0")
    is_active = Column(Boolean, nullable=False, server_default="true")
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    skill = relationship("Skill", back_populates="resources", foreign_keys=[skill_id])
    file_record = relationship("FileRecord", foreign_keys=[file_record_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "skill_id": self.skill_id,
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "kind": self.kind,
            "content_type": self.content_type,
            "size_bytes": self.size_bytes,
            # Inline content is returned verbatim. Callers that only want a
            # listing (no content) should use a lightweight summary path.
            "inline_content": self.inline_content,
            "file_record_id": self.file_record_id,
            "access_pattern": self.access_pattern,
            "ordinal": self.ordinal,
            "version": self.version,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self) -> str:
        storage = "inline" if self.inline_content is not None else f"file:{self.file_record_id}"
        return f"<SkillResource(skill_id={self.skill_id}, slug='{self.slug}', kind='{self.kind}', {storage})>"


class SkillBundle(Base):
    """
    A composable grouping of related skills.

    Tenant ecosystems author bundles for product workflows that span multiple
    skills (plan + research + draft + review). The bundle itself carries
    metadata; ordering and per-member roles live in SkillBundleMember.

    Cascading resolution mirrors the Skill cascade: ecosystem → admin → public.
    """
    __tablename__ = "skill_bundles"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "slug", name="uq_skill_bundle_ecosystem_slug"),
        Index("ix_skill_bundle_visibility", "visibility"),
        Index("ix_skill_bundle_ecosystem", "ecosystem_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Identity
    slug = Column(String(100), nullable=False)
    canonical_id = Column(String(512), nullable=True, index=True)  # cross-instance
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String(50), nullable=True)

    # Multi-tenancy & visibility
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=True,
    )
    visibility = Column(String(20), nullable=False, server_default="ecosystem")  # ecosystem|system|public
    is_system = Column(Boolean, nullable=False, server_default="false")

    # Lifecycle + metadata
    version = Column(String(20), nullable=False, server_default="1.0.0")
    is_active = Column(Boolean, nullable=False, server_default="true")
    is_published = Column(Boolean, nullable=False, server_default="false")
    listed = Column(Boolean, nullable=False, server_default="true")
    featured = Column(Boolean, nullable=False, server_default="false")
    verified = Column(Boolean, nullable=False, server_default="false")

    author = Column(String(100), nullable=True)
    tags = Column(JSONB, nullable=False, server_default="[]")
    icon = Column(String(50), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    members = relationship(
        "SkillBundleMember",
        back_populates="bundle",
        cascade="all, delete-orphan",
        order_by="SkillBundleMember.ordinal",
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "slug": self.slug,
            "canonical_id": self.canonical_id,
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "ecosystem_id": self.ecosystem_id,
            "visibility": self.visibility,
            "is_system": self.is_system,
            "version": self.version,
            "is_active": self.is_active,
            "is_published": self.is_published,
            "listed": self.listed,
            "featured": self.featured,
            "verified": self.verified,
            "author": self.author,
            "tags": self.tags or [],
            "icon": self.icon,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self) -> str:
        scope = "system" if self.is_system else f"eco:{self.ecosystem_id}"
        return f"<SkillBundle(id={self.id}, slug='{self.slug}', scope={scope})>"


class SkillBundleMember(Base):
    """Membership of a Skill in a SkillBundle, with ordering and a role hint."""
    __tablename__ = "skill_bundle_members"
    __table_args__ = (
        UniqueConstraint("bundle_id", "skill_id", name="uq_bundle_member_skill"),
        UniqueConstraint("bundle_id", "ordinal", name="uq_bundle_member_ordinal"),
        Index("ix_bundle_member_bundle", "bundle_id"),
        Index("ix_bundle_member_skill", "skill_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    bundle_id = Column(
        Integer,
        ForeignKey("skill_bundles.id", ondelete="CASCADE"),
        nullable=False,
    )
    skill_id = Column(
        Integer,
        ForeignKey("skills.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Ordering + per-member metadata
    ordinal = Column(Integer, nullable=False)
    role = Column(String(50), nullable=True)  # e.g. 'planner', 'researcher', 'drafter', 'reviewer'
    required = Column(Boolean, nullable=False, server_default="true")
    notes = Column(Text, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    bundle = relationship("SkillBundle", back_populates="members", foreign_keys=[bundle_id])
    skill = relationship("Skill", foreign_keys=[skill_id])

    def __repr__(self) -> str:
        return (
            f"<SkillBundleMember(bundle={self.bundle_id}, skill={self.skill_id}, "
            f"ord={self.ordinal}, role='{self.role}')>"
        )


# =============================================================================
# INTERNAL PROJECT MANAGEMENT
# =============================================================================
# PostgreSQL-backed internal project management that implements the same
# BaseProjectProvider interface as Linear/Jira integrations.
# Supports public visibility for discoverable project cards.
# =============================================================================

class InternalProject(Base):
    """
    Internal project for issue tracking.

    Visibility levels:
    - private: Only creator can see
    - ecosystem: All ecosystem members can see
    - public: Discoverable by anyone (for public roadmaps)
    """
    __tablename__ = "internal_projects"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "key", name="uq_internal_project_key_per_ecosystem"),
        Index("ix_internal_project_visibility", "visibility"),
        Index("ix_internal_project_ecosystem_active", "ecosystem_id", "is_archived"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Core fields
    key = Column(String(10), nullable=False)  # Short key like "LF", "OPS" (unique per ecosystem)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    icon = Column(String(50), nullable=True)  # Emoji or icon identifier
    color = Column(String(7), nullable=True)  # Hex color like "#3b82f6"

    # Visibility: private, ecosystem, public
    visibility = Column(String(20), default="ecosystem", nullable=False)

    # State
    is_archived = Column(Boolean, default=False, nullable=False)

    # Issue numbering
    issue_counter = Column(Integer, default=0, nullable=False)  # Auto-increment for issue identifiers

    # Default workflow settings
    default_status = Column(String(20), default="backlog", nullable=False)
    default_priority = Column(String(20), default="medium", nullable=False)

    # Sync fields for future external provider mirroring
    sync_status = Column(String(20), default="local_only", nullable=False)  # local_only, syncing, synced, conflict
    external_id = Column(String(255), nullable=True)  # ID from Linear/Jira/GitHub
    external_provider = Column(String(50), nullable=True)  # linear, jira, github_issues
    last_synced_at = Column(TIMESTAMP(timezone=True), nullable=True)
    conflict_resolution = Column(String(20), default="local_wins", nullable=False)  # local_wins, external_wins, manual

    # Settings
    settings = Column(JSONB, default={}, nullable=False)

    # Ownership
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    issues = relationship("InternalIssue", back_populates="project", cascade="all, delete-orphan")
    labels = relationship("InternalIssueLabel", back_populates="project", cascade="all, delete-orphan")

    def get_next_issue_number(self) -> int:
        """Get and increment the issue counter."""
        self.issue_counter += 1
        return self.issue_counter

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "ecosystem_id": self.ecosystem_id,
            "key": self.key,
            "name": self.name,
            "description": self.description,
            "icon": self.icon,
            "color": self.color,
            "visibility": self.visibility,
            "is_archived": self.is_archived,
            "issue_count": len(self.issues) if self.issues else 0,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<InternalProject(id={self.id}, key='{self.key}', name='{self.name}')>"

class InternalIssue(Base):
    """
    Issue/ticket within an internal project.

    Comprehensive fields matching external PM platforms:
    - Standard fields: title, description, status, priority, type
    - Hierarchy: parent_id for subtasks
    - Estimates: points/hours, due dates
    - Rich metadata: attachments, custom fields
    """
    __tablename__ = "internal_issues"
    __table_args__ = (
        Index("ix_internal_issue_project_status", "project_id", "status"),
        Index("ix_internal_issue_identifier", "identifier"),
        Index("ix_internal_issue_due_date", "due_date"),
        Index("ix_internal_issue_assignee", "reporter_user_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("internal_projects.id", ondelete="CASCADE"), nullable=False, index=True)

    # Core fields
    identifier = Column(String(50), nullable=False)  # e.g., "LF-123" (auto-generated)
    title = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)

    # Classification
    status = Column(String(20), default="backlog", nullable=False)  # backlog, todo, in_progress, in_review, done, cancelled
    priority = Column(String(20), default="medium", nullable=False)  # urgent, high, medium, low, no_priority
    issue_type = Column(String(20), default="task", nullable=False)  # bug, feature, task, story, epic, subtask, improvement

    # Hierarchy
    parent_id = Column(Integer, ForeignKey("internal_issues.id", ondelete="SET NULL"), nullable=True, index=True)

    # Estimates and scheduling
    estimate = Column(Float, nullable=True)  # Story points or hours
    due_date = Column(Date, nullable=True)
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    closed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Rich metadata
    attachments_metadata = Column(JSONB, default=[], nullable=False)  # Array of {name, url, size, type}
    custom_fields = Column(JSONB, default={}, nullable=False)  # Extensible custom fields

    # Ordering
    sort_order = Column(Float, default=0.0, nullable=False)  # For manual reordering

    # Ownership
    reporter_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reporter_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Sync fields for future external provider mirroring
    sync_status = Column(String(20), default="local_only", nullable=False)
    external_id = Column(String(255), nullable=True)
    external_provider = Column(String(50), nullable=True)
    last_synced_at = Column(TIMESTAMP(timezone=True), nullable=True)
    conflict_resolution = Column(String(20), default="local_wins", nullable=False)
    external_url = Column(String(500), nullable=True)  # URL in external system

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    project = relationship("InternalProject", back_populates="issues")
    parent = relationship("InternalIssue", remote_side="InternalIssue.id", backref="subtasks")
    reporter_user = relationship("User", foreign_keys=[reporter_user_id])
    reporter_agent = relationship("Agent", foreign_keys=[reporter_agent_id])
    comments = relationship("InternalIssueComment", back_populates="issue", cascade="all, delete-orphan")
    label_assignments = relationship("InternalIssueLabelAssignment", back_populates="issue", cascade="all, delete-orphan")
    assignees = relationship("InternalIssueAssignee", back_populates="issue", cascade="all, delete-orphan")
    watchers = relationship("InternalIssueWatcher", back_populates="issue", cascade="all, delete-orphan")
    source_links = relationship("InternalIssueLink", foreign_keys="InternalIssueLink.source_issue_id", back_populates="source_issue", cascade="all, delete-orphan")
    target_links = relationship("InternalIssueLink", foreign_keys="InternalIssueLink.target_issue_id", back_populates="target_issue", cascade="all, delete-orphan")
    activities = relationship("InternalIssueActivity", back_populates="issue", cascade="all, delete-orphan")

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "project_id": str(self.project_id),
            "identifier": self.identifier,
            "title": self.title,
            "description": self.description,
            "status": self.status,
            "priority": self.priority,
            "issue_type": self.issue_type,
            "parent_id": str(self.parent_id) if self.parent_id else None,
            "estimate": self.estimate,
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "closed_at": self.closed_at.isoformat() if self.closed_at else None,
            "reporter_user_id": self.reporter_user_id,
            "reporter_agent_id": self.reporter_agent_id,
            "assignees": [a.to_dict() for a in self.assignees] if self.assignees else [],
            "labels": [la.label.to_dict() for la in self.label_assignments if la.label] if self.label_assignments else [],
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<InternalIssue(id={self.id}, identifier='{self.identifier}', title='{self.title[:30]}...')>"

class InternalIssueComment(Base):
    """Comment on an internal issue."""
    __tablename__ = "internal_issue_comments"
    __table_args__ = (
        Index("ix_internal_comment_issue", "issue_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    issue_id = Column(Integer, ForeignKey("internal_issues.id", ondelete="CASCADE"), nullable=False, index=True)

    # Content
    body = Column(Text, nullable=False)
    body_html = Column(Text, nullable=True)  # Rendered markdown

    # Author (user or agent)
    author_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Edit tracking
    edited_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Sync fields
    sync_status = Column(String(20), default="local_only", nullable=False)
    external_id = Column(String(255), nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    issue = relationship("InternalIssue", back_populates="comments")
    author_user = relationship("User", foreign_keys=[author_user_id])
    author_agent = relationship("Agent", foreign_keys=[author_agent_id])

    def to_dict(self) -> dict:
        author_name = "Unknown"
        author_email = None
        if self.author_user:
            author_name = f"{self.author_user.first_name or ''} {self.author_user.last_name or ''}".strip() or self.author_user.username
            author_email = self.author_user.email
        elif self.author_agent:
            author_name = self.author_agent.name

        return {
            "id": str(self.id),
            "issue_id": str(self.issue_id),
            "body": self.body,
            "author_name": author_name,
            "author_email": author_email,
            "author_user_id": self.author_user_id,
            "author_agent_id": self.author_agent_id,
            "edited_at": self.edited_at.isoformat() if self.edited_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<InternalIssueComment(id={self.id}, issue_id={self.issue_id})>"

class InternalIssueLabel(Base):
    """Label definition for a project."""
    __tablename__ = "internal_issue_labels"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_internal_label_name_per_project"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("internal_projects.id", ondelete="CASCADE"), nullable=False, index=True)

    # Label definition
    name = Column(String(50), nullable=False)
    description = Column(String(255), nullable=True)
    color = Column(String(7), nullable=True)  # Hex color

    # Sync fields
    sync_status = Column(String(20), default="local_only", nullable=False)
    external_id = Column(String(255), nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    project = relationship("InternalProject", back_populates="labels")
    issue_assignments = relationship("InternalIssueLabelAssignment", back_populates="label", cascade="all, delete-orphan")

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "project_id": str(self.project_id),
            "name": self.name,
            "description": self.description,
            "color": self.color,
        }

    def __repr__(self):
        return f"<InternalIssueLabel(id={self.id}, name='{self.name}')>"

class InternalIssueLabelAssignment(Base):
    """Many-to-many relationship between issues and labels."""
    __tablename__ = "internal_issue_label_assignments"
    __table_args__ = (
        UniqueConstraint("issue_id", "label_id", name="uq_internal_issue_label"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    issue_id = Column(Integer, ForeignKey("internal_issues.id", ondelete="CASCADE"), nullable=False, index=True)
    label_id = Column(Integer, ForeignKey("internal_issue_labels.id", ondelete="CASCADE"), nullable=False, index=True)

    # When assigned
    assigned_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    assigned_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    assigned_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    issue = relationship("InternalIssue", back_populates="label_assignments")
    label = relationship("InternalIssueLabel", back_populates="issue_assignments")
    assigned_by_user = relationship("User", foreign_keys=[assigned_by_user_id])
    assigned_by_agent = relationship("Agent", foreign_keys=[assigned_by_agent_id])

    def __repr__(self):
        return f"<InternalIssueLabelAssignment(issue_id={self.issue_id}, label_id={self.label_id})>"

class InternalIssueAssignee(Base):
    """
    User or agent assigned to an issue.
    Unique capability: agents can be assigned to issues.
    """
    __tablename__ = "internal_issue_assignees"
    __table_args__ = (
        # Unique per issue + assignee (either user or agent)
        Index("ix_internal_assignee_issue", "issue_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    issue_id = Column(Integer, ForeignKey("internal_issues.id", ondelete="CASCADE"), nullable=False, index=True)

    # Assignee (mutually exclusive)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True)

    # When assigned
    assigned_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    assigned_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    assigned_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    issue = relationship("InternalIssue", back_populates="assignees")
    user = relationship("User", foreign_keys=[user_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    assigned_by_user = relationship("User", foreign_keys=[assigned_by_user_id])
    assigned_by_agent = relationship("Agent", foreign_keys=[assigned_by_agent_id])

    def to_dict(self) -> dict:
        if self.user:
            return {
                "id": f"user:{self.user_id}",
                "type": "user",
                "name": f"{self.user.first_name or ''} {self.user.last_name or ''}".strip() or self.user.username,
                "email": self.user.email,
                "avatar_url": self.user.avatar_url,
            }
        elif self.agent:
            return {
                "id": f"agent:{self.agent_id}",
                "type": "agent",
                "name": self.agent.name,
                "avatar_url": self.agent.avatar_url,
            }
        return {"id": str(self.id), "type": "unknown", "name": "Unknown"}

    def __repr__(self):
        assignee = f"user:{self.user_id}" if self.user_id else f"agent:{self.agent_id}"
        return f"<InternalIssueAssignee(issue_id={self.issue_id}, {assignee})>"

class InternalIssueWatcher(Base):
    """Users or agents watching an issue for updates."""
    __tablename__ = "internal_issue_watchers"
    __table_args__ = (
        Index("ix_internal_watcher_issue", "issue_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    issue_id = Column(Integer, ForeignKey("internal_issues.id", ondelete="CASCADE"), nullable=False, index=True)

    # Watcher (mutually exclusive)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True)

    # When started watching
    watched_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    issue = relationship("InternalIssue", back_populates="watchers")
    user = relationship("User", foreign_keys=[user_id])
    agent = relationship("Agent", foreign_keys=[agent_id])

    def __repr__(self):
        watcher = f"user:{self.user_id}" if self.user_id else f"agent:{self.agent_id}"
        return f"<InternalIssueWatcher(issue_id={self.issue_id}, {watcher})>"

class InternalIssueLink(Base):
    """
    Links between issues: dependencies, related, duplicates.

    Link types:
    - blocks: source blocks target
    - blocked_by: source is blocked by target
    - relates_to: general relationship
    - duplicates: source duplicates target
    - is_duplicated_by: source is duplicated by target
    """
    __tablename__ = "internal_issue_links"
    __table_args__ = (
        UniqueConstraint("source_issue_id", "target_issue_id", "link_type", name="uq_internal_issue_link"),
        Index("ix_internal_link_source", "source_issue_id"),
        Index("ix_internal_link_target", "target_issue_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_issue_id = Column(Integer, ForeignKey("internal_issues.id", ondelete="CASCADE"), nullable=False)
    target_issue_id = Column(Integer, ForeignKey("internal_issues.id", ondelete="CASCADE"), nullable=False)

    # Link type
    link_type = Column(String(30), nullable=False)  # blocks, blocked_by, relates_to, duplicates, is_duplicated_by

    # When created
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    source_issue = relationship("InternalIssue", foreign_keys=[source_issue_id], back_populates="source_links")
    target_issue = relationship("InternalIssue", foreign_keys=[target_issue_id], back_populates="target_links")
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "source_issue_id": str(self.source_issue_id),
            "target_issue_id": str(self.target_issue_id),
            "link_type": self.link_type,
            "target_identifier": self.target_issue.identifier if self.target_issue else None,
            "target_title": self.target_issue.title if self.target_issue else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f"<InternalIssueLink(source={self.source_issue_id}, target={self.target_issue_id}, type='{self.link_type}')>"

class InternalIssueActivity(Base):
    """
    Audit trail of all changes to an issue.
    Records every field change for compliance and debugging.
    """
    __tablename__ = "internal_issue_activities"
    __table_args__ = (
        Index("ix_internal_activity_issue", "issue_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    issue_id = Column(Integer, ForeignKey("internal_issues.id", ondelete="CASCADE"), nullable=False, index=True)

    # Activity type
    activity_type = Column(String(50), nullable=False)  # created, updated, status_changed, assigned, commented, etc.

    # What changed
    field_name = Column(String(100), nullable=True)  # e.g., "status", "priority", "title"
    old_value = Column(Text, nullable=True)  # Previous value (JSON for complex types)
    new_value = Column(Text, nullable=True)  # New value (JSON for complex types)

    # Who made the change
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Additional context
    activity_metadata = Column(JSONB, default={}, nullable=False)  # e.g., comment_id, link_id

    # Timestamp
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    issue = relationship("InternalIssue", back_populates="activities")
    actor_user = relationship("User", foreign_keys=[actor_user_id])
    actor_agent = relationship("Agent", foreign_keys=[actor_agent_id])

    def to_dict(self) -> dict:
        actor_name = "System"
        if self.actor_user:
            actor_name = f"{self.actor_user.first_name or ''} {self.actor_user.last_name or ''}".strip() or self.actor_user.username
        elif self.actor_agent:
            actor_name = self.actor_agent.name

        return {
            "id": str(self.id),
            "issue_id": str(self.issue_id),
            "activity_type": self.activity_type,
            "field_name": self.field_name,
            "old_value": self.old_value,
            "new_value": self.new_value,
            "actor_name": actor_name,
            "actor_user_id": self.actor_user_id,
            "actor_agent_id": self.actor_agent_id,
            "metadata": self.activity_metadata,  # Keep 'metadata' key for API compatibility
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f"<InternalIssueActivity(id={self.id}, issue_id={self.issue_id}, type='{self.activity_type}')>"

# =============================================================================
# AGENT DELEGATION SYSTEM
# Enables agent-to-agent task assignment with tracking and feedback
# =============================================================================

class AgentDelegation(Base):
    """
    Agent-to-agent task delegation with lifecycle tracking.

    This is different from the Task model (background job scheduling).
    AgentDelegation represents explicit work assignments between agents:
    - Agent A (delegator) assigns work to Agent B (assignee)
    - Agent B can accept/decline
    - Progress tracked through status changes
    - Results and feedback recorded

    Supports hierarchical delegation (parent_delegation_id) for complex tasks.
    """
    __tablename__ = "agent_delegations"
    __table_args__ = (
        Index("ix_delegation_ecosystem", "ecosystem_id"),
        Index("ix_delegation_delegator", "delegator_agent_id"),
        Index("ix_delegation_assignee", "assignee_agent_id"),
        Index("ix_delegation_due", "due_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Unique identifier for external reference
    delegation_id = Column(String(64), unique=True, nullable=False, index=True)

    # Ecosystem context
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Delegation parties
    delegator_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    assignee_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)

    # Task details
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    instructions = Column(Text, nullable=True)  # Detailed instructions for the assignee

    # Task classification
    task_type = Column(String(50), default="general", nullable=False)  # general, research, creation, analysis, review
    category = Column(String(50), nullable=True)  # custom categorization
    tags = Column(JSONB, default=[], nullable=True)  # flexible tagging

    # Priority and scheduling
    priority = Column(String(20), default="normal", nullable=False)  # low, normal, high, critical
    due_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Status workflow: pending -> accepted -> in_progress -> completed/failed/cancelled
    status = Column(String(20), default="pending", nullable=False)
    # pending: awaiting acceptance
    # accepted: assignee confirmed
    # in_progress: work started
    # completed: successfully finished
    # failed: could not complete
    # cancelled: delegator cancelled
    # declined: assignee declined

    # Context linking
    source_conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)  # Where delegation originated
    result_conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)  # Where work was done
    parent_delegation_id = Column(Integer, ForeignKey("agent_delegations.id"), nullable=True)  # For sub-delegations

    # Input/Output
    input_data = Column(JSONB, default={}, nullable=True)  # Structured input for the task
    output_data = Column(JSONB, default={}, nullable=True)  # Structured result from the task
    result_summary = Column(Text, nullable=True)  # Human-readable summary of result

    # Feedback system
    delegator_feedback = Column(Text, nullable=True)  # Feedback from delegator on completion
    feedback_rating = Column(Integer, nullable=True)  # 1-5 rating of result quality

    # Metadata and tracking
    delegation_metadata = Column(JSONB, default={}, nullable=True)  # Extensible metadata

    # Progress tracking
    progress_percent = Column(Integer, default=0, nullable=True)  # 0-100
    progress_notes = Column(Text, nullable=True)  # Status updates from assignee

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    accepted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    delegator = relationship("Agent", foreign_keys=[delegator_agent_id], backref="delegations_created")
    assignee = relationship("Agent", foreign_keys=[assignee_agent_id], backref="delegations_received")
    source_conversation = relationship("Conversation", foreign_keys=[source_conversation_id])
    result_conversation = relationship("Conversation", foreign_keys=[result_conversation_id])
    parent_delegation = relationship("AgentDelegation", remote_side=[id], backref="sub_delegations")

    def to_dict(self, include_relationships: bool = False) -> dict:
        result = {
            "id": self.id,
            "delegation_id": self.delegation_id,
            "ecosystem_id": self.ecosystem_id,
            "delegator_agent_id": self.delegator_agent_id,
            "assignee_agent_id": self.assignee_agent_id,
            "title": self.title,
            "description": self.description,
            "instructions": self.instructions,
            "task_type": self.task_type,
            "category": self.category,
            "tags": self.tags or [],
            "priority": self.priority,
            "due_at": self.due_at.isoformat() if self.due_at else None,
            "status": self.status,
            "source_conversation_id": self.source_conversation_id,
            "result_conversation_id": self.result_conversation_id,
            "parent_delegation_id": self.parent_delegation_id,
            "input_data": self.input_data or {},
            "output_data": self.output_data or {},
            "result_summary": self.result_summary,
            "delegator_feedback": self.delegator_feedback,
            "feedback_rating": self.feedback_rating,
            "progress_percent": self.progress_percent,
            "progress_notes": self.progress_notes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "accepted_at": self.accepted_at.isoformat() if self.accepted_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }

        if include_relationships:
            if self.delegator:
                result["delegator"] = {"id": self.delegator.id, "name": self.delegator.name, "slug": self.delegator.slug}
            if self.assignee:
                result["assignee"] = {"id": self.assignee.id, "name": self.assignee.name, "slug": self.assignee.slug}

        return result

    def __repr__(self):
        return f"<AgentDelegation(id={self.id}, title='{self.title[:30]}...', status='{self.status}')>"

class AgentDelegationActivity(Base):
    """
    Activity log for delegation lifecycle events.
    Records status changes, comments, and updates for audit trail.
    """
    __tablename__ = "agent_delegation_activities"
    __table_args__ = (
        Index("ix_delegation_activity_delegation", "delegation_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    delegation_id = Column(Integer, ForeignKey("agent_delegations.id", ondelete="CASCADE"), nullable=False, index=True)

    # Activity type: status_changed, comment_added, progress_updated, feedback_provided
    activity_type = Column(String(50), nullable=False)

    # Actor (who performed the action)
    actor_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    # Content
    old_value = Column(Text, nullable=True)
    new_value = Column(Text, nullable=True)
    comment = Column(Text, nullable=True)  # For comment-type activities

    # Metadata
    activity_metadata = Column(JSONB, default={}, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    delegation = relationship("AgentDelegation", backref=backref("activities", cascade="all, delete-orphan", passive_deletes=True))
    actor_agent = relationship("Agent", foreign_keys=[actor_agent_id])
    actor_user = relationship("User", foreign_keys=[actor_user_id])

    def to_dict(self) -> dict:
        actor_name = "System"
        if self.actor_agent:
            actor_name = self.actor_agent.name
        elif self.actor_user:
            actor_name = f"{self.actor_user.first_name or ''} {self.actor_user.last_name or ''}".strip() or self.actor_user.username

        return {
            "id": self.id,
            "delegation_id": self.delegation_id,
            "activity_type": self.activity_type,
            "actor_name": actor_name,
            "actor_agent_id": self.actor_agent_id,
            "actor_user_id": self.actor_user_id,
            "old_value": self.old_value,
            "new_value": self.new_value,
            "comment": self.comment,
            "metadata": self.activity_metadata,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

# =============================================================================
# UNIVERSAL ENTITY VERSIONING
# =============================================================================
# EntityVersion: Universal version history for all entity types
# Workspace: Environment management (development, staging, production)
# Deployment: Track version deployments with approval workflow
# SettingsChangeLog: Audit trail for individual setting changes
# =============================================================================

class EntityVersion(Base):
    """
    Universal version history for all platform entities.

    Stores configuration snapshots, change diffs, and deployment state
    for agents, ecosystems, skills, workflows, and other versioned entities.
    """
    __tablename__ = "entity_versions"
    __table_args__ = (
        UniqueConstraint('entity_type', 'entity_id', 'version_number',
                         name='uq_entity_version_number'),
        Index("ix_entity_versions_type_id", "entity_type", "entity_id"),
        Index("ix_entity_versions_hash", "config_hash"),
        Index("ix_entity_versions_ecosystem", "ecosystem_id", "entity_type"),
        Index("ix_entity_versions_workspace", "workspace", "is_active"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Entity identification
    entity_type = Column(String(50), nullable=False, index=True,
                         comment="Type: agent, ecosystem, skill, workflow, etc.")
    entity_id = Column(Integer, nullable=False,
                       comment="ID of the versioned entity")
    entity_slug = Column(String(255), nullable=False,
                         comment="Slug at time of version creation")
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"),
                          nullable=True,
                          comment="Ecosystem this version belongs to")

    # Version identification
    version_number = Column(Integer, nullable=False,
                            comment="Sequential version number within entity")
    version_label = Column(String(50), nullable=True,
                           comment="Semantic version label (e.g., v1.0.0)")
    git_sha = Column(String(40), nullable=True,
                     comment="Git commit SHA if synced from git")

    # Configuration snapshot
    config_snapshot = Column(JSONB, nullable=False,
                             comment="Full configuration at this version")
    config_hash = Column(String(64), nullable=False,
                         comment="SHA-256 hash for deduplication")

    # Change tracking
    change_summary = Column(Text, nullable=True,
                            comment="Human-readable description of changes")
    changed_fields = Column(JSONB, nullable=True,
                            comment="List of fields that changed")
    diff_from_previous = Column(JSONB, nullable=True,
                                comment="Detailed diff from previous version")

    # Deployment state
    workspace = Column(String(50), server_default="development", nullable=False,
                       comment="Target workspace: development, staging, production")
    is_active = Column(Boolean, server_default="false", nullable=False,
                       comment="Whether this is the active version in workspace")
    deployed_at = Column(TIMESTAMP(timezone=True), nullable=True,
                         comment="When this version was deployed")
    deployed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"),
                         nullable=True, comment="User who deployed this version")

    # Lineage tracking
    parent_version_id = Column(Integer, ForeignKey("entity_versions.id", ondelete="SET NULL"),
                               nullable=True, comment="Previous version in history")
    forked_from_version_id = Column(Integer, ForeignKey("entity_versions.id", ondelete="SET NULL"),
                                    nullable=True, comment="Version this was forked from")

    # Cross-instance tracking (for linked environments)
    source_instance_id = Column(String(64), nullable=True,
                                comment="Instance ID this version came from")
    source_version_id = Column(Integer, nullable=True,
                               comment="Original version ID on source instance")
    sync_signature = Column(Text, nullable=True,
                            comment="Cryptographic signature for cross-instance sync")

    # Metadata
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    deployer = relationship("User", foreign_keys=[deployed_by])
    creator = relationship("User", foreign_keys=[created_by])
    parent_version = relationship("EntityVersion", foreign_keys=[parent_version_id],
                                  remote_side="EntityVersion.id", backref="child_versions")
    forked_from = relationship("EntityVersion", foreign_keys=[forked_from_version_id],
                               remote_side="EntityVersion.id", backref="forks")

    def __repr__(self):
        return f"<EntityVersion(id={self.id}, {self.entity_type}:{self.entity_slug} v{self.version_number})>"

class Workspace(Base):
    """
    Environment/workspace for deployment targets.

    Supports development, staging, production, and custom workspaces
    with optional approval workflows and git integration.
    """
    __tablename__ = "workspaces"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', 'name', name='uq_workspace_ecosystem_name'),
        Index("ix_workspaces_ecosystem", "ecosystem_id"),
        Index("ix_workspaces_type", "workspace_type"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"),
                          nullable=True, comment="Ecosystem this workspace belongs to")
    name = Column(String(100), nullable=False,
                  comment="Workspace name: development, staging, production")
    workspace_type = Column(String(50), nullable=False,
                            comment="Type: development, staging, production, custom")
    description = Column(Text, nullable=True, comment="Workspace description")

    # Git integration
    git_branch = Column(String(255), nullable=True, comment="Associated git branch")
    git_remote_url = Column(String(500), nullable=True, comment="Git remote repository URL")

    # Access control
    protected = Column(Boolean, server_default="false", nullable=False,
                       comment="Whether this workspace requires approval for changes")
    requires_approval = Column(Boolean, server_default="false", nullable=False,
                               comment="Whether deployments require approval")
    approvers = Column(JSONB, nullable=True,
                       comment="List of user IDs or roles that can approve")

    # Active versions tracking (denormalized for fast lookup)
    active_versions = Column(JSONB, server_default="{}", nullable=False,
                             comment="Map of entity_type:slug -> version_id")

    # Linked environment support
    linked_instance_id = Column(String(64), nullable=True,
                                comment="Instance ID if this workspace syncs to linked env")
    auto_sync_enabled = Column(Boolean, server_default="false", nullable=False,
                               comment="Whether to auto-sync to linked environment")

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id],
                             backref=backref("workspaces", cascade="all, delete-orphan"))

    def __repr__(self):
        eco_name = self.ecosystem.slug if self.ecosystem else "system"
        return f"<Workspace(id={self.id}, {eco_name}/{self.name})>"

class Deployment(Base):
    """
    Track version deployments with approval workflow.

    Records deployment history, supports approval workflows for protected
    environments, and enables rollback tracking.
    """
    __tablename__ = "deployments"
    __table_args__ = (
        Index("ix_deployments_entity", "entity_type", "entity_id"),
        Index("ix_deployments_target", "target_workspace_id", "status"),
        Index("ix_deployments_requested", "requested_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Source and target workspaces
    source_workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="SET NULL"),
                                 nullable=True, comment="Workspace deployed from")
    target_workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"),
                                 nullable=False, comment="Workspace deployed to")

    # What was deployed
    entity_type = Column(String(50), nullable=False)
    entity_id = Column(Integer, nullable=False)
    entity_version_id = Column(Integer, ForeignKey("entity_versions.id", ondelete="CASCADE"),
                               nullable=False)
    from_version = Column(Integer, nullable=True, comment="Previous version number")
    to_version = Column(Integer, nullable=False, comment="New version number")

    # Status tracking
    status = Column(String(20), server_default="pending", nullable=False,
                    comment="pending, approved, deployed, rejected, rolled_back")

    # Approval workflow
    requested_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    requested_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at = Column(TIMESTAMP(timezone=True), nullable=True)
    approved_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    rejected_at = Column(TIMESTAMP(timezone=True), nullable=True)
    rejected_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    rejection_reason = Column(Text, nullable=True)
    deployed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Rollback support
    rollback_available = Column(Boolean, server_default="true", nullable=False)
    rolled_back_at = Column(TIMESTAMP(timezone=True), nullable=True)
    rolled_back_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    rollback_reason = Column(Text, nullable=True)
    rollback_to_deployment_id = Column(Integer, ForeignKey("deployments.id", ondelete="SET NULL"),
                                       nullable=True, comment="Deployment that was rolled back to")

    # Notes
    deployment_notes = Column(Text, nullable=True)

    # Relationships
    source_workspace = relationship("Workspace", foreign_keys=[source_workspace_id])
    target_workspace = relationship("Workspace", foreign_keys=[target_workspace_id],
                                    backref=backref("deployments", cascade="all, delete-orphan"))
    entity_version = relationship("EntityVersion",
                                  backref=backref("deployments", cascade="all, delete-orphan"))
    requester = relationship("User", foreign_keys=[requested_by])
    approver = relationship("User", foreign_keys=[approved_by])
    rejecter = relationship("User", foreign_keys=[rejected_by])
    rollback_user = relationship("User", foreign_keys=[rolled_back_by])
    rollback_to = relationship("Deployment", foreign_keys=[rollback_to_deployment_id],
                               remote_side="Deployment.id")

    def __repr__(self):
        return f"<Deployment(id={self.id}, {self.entity_type}:{self.entity_id} v{self.from_version}→v{self.to_version} [{self.status}])>"

class SettingsChangeLog(Base):
    """
    Audit trail for individual setting changes.

    Tracks fine-grained changes to entity settings with full attribution,
    enabling detailed audit trails and rollback of specific settings.
    """
    __tablename__ = "settings_change_log"
    __table_args__ = (
        Index("ix_settings_change_log_entity", "entity_type", "entity_id"),
        Index("ix_settings_change_log_path", "setting_path"),
        Index("ix_settings_change_log_time", "changed_at"),
        Index("ix_settings_change_log_ecosystem", "ecosystem_id", "entity_type"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # What entity was changed
    entity_type = Column(String(50), nullable=False,
                         comment="Type: agent, ecosystem, workflow, etc.")
    entity_id = Column(Integer, nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"),
                          nullable=True)

    # What setting changed
    setting_path = Column(String(255), nullable=False,
                          comment="Dot-notation path: model_config.temperature")
    setting_category = Column(String(100), nullable=True,
                              comment="Category: model_config, voice_config, etc.")

    # Change details
    old_value = Column(JSONB, nullable=True)
    new_value = Column(JSONB, nullable=True)
    change_source = Column(String(50), nullable=True,
                           comment="api, ui, migration, seed, workflow")

    # Attribution
    changed_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    changed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    change_reason = Column(Text, nullable=True)

    # Request context
    request_id = Column(String(64), nullable=True, comment="Request correlation ID")
    ip_address = Column(String(45), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    changer = relationship("User", foreign_keys=[changed_by])

    def __repr__(self):
        return f"<SettingsChangeLog(id={self.id}, {self.entity_type}:{self.entity_id} {self.setting_path})>"

class SkillRegistry(Base):
    """
    External skill registry configuration.

    Defines connections to external skill repositories like ClawHub/OpenClaw,
    MCP Registry, and other future sources. Each registry has an adapter type
    that determines how to fetch, parse, and transform skills.
    """
    __tablename__ = "skill_registries"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_skill_registry_slug"),
        Index("ix_skill_registry_ecosystem", "ecosystem_id"),
        # Column was renamed is_enabled → is_active in chunk 5; keep the
        # index name (DB identifier) but point it at the new column.
        Index("ix_skill_registry_enabled", "is_active"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Identity
    slug = Column(String(100), unique=True, nullable=False)  # clawhub, mcp-registry
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)

    # Adapter configuration
    adapter_type = Column(String(50), nullable=False)  # clawhub, mcp_registry
    base_url = Column(String(500), nullable=False)
    api_key_secret = Column(String(200), nullable=True)  # Reference to secrets provider

    # Rate limiting & caching
    rate_limit_rpm = Column(Integer, default=60)
    cache_ttl_seconds = Column(Integer, default=3600)

    # Multi-tenancy
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    is_system = Column(Boolean, default=False, nullable=False)  # System-managed, available to all
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.is_enabled``; ``is_active`` is canonical.
    is_enabled = synonym("is_active")

    # Health monitoring
    health_status = Column(String(20), default="unknown")  # unknown, healthy, degraded, down
    last_health_check = Column(TIMESTAMP(timezone=True), nullable=True)
    health_message = Column(Text, nullable=True)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def to_dict(self) -> dict:
        """Convert to API response dictionary."""
        return {
            "id": self.id,
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "adapter_type": self.adapter_type,
            "base_url": self.base_url,
            "rate_limit_rpm": self.rate_limit_rpm,
            "cache_ttl_seconds": self.cache_ttl_seconds,
            "ecosystem_id": self.ecosystem_id,
            "is_system": self.is_system,
            "is_enabled": self.is_enabled,
            "health_status": self.health_status,
            "last_health_check": self.last_health_check.isoformat() if self.last_health_check else None,
            "health_message": self.health_message,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<SkillRegistry(id={self.id}, slug='{self.slug}', adapter='{self.adapter_type}')>"

# =============================================================================
# DONATION & SUPPORT SYSTEM
# =============================================================================
# DonationConfig: Per-ecosystem donation page configuration
# DonationTier: Configurable donation amounts/tiers
# PaymentProvider: Supported payment service integrations
# DonationEvent: Tracks donation activity (for analytics, not payment processing)
# =============================================================================

class DonationConfig(Base):
    """
    Per-ecosystem donation page configuration.

    Controls whether donations are enabled, custom messaging, and display settings.
    If no config exists for an ecosystem, donations are disabled by default.
    """
    __tablename__ = "donation_configs"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', name='uq_donation_config_ecosystem'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Enable/disable donations for this ecosystem
    is_active = Column(Boolean, default=False, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.is_enabled``; ``is_active`` is canonical.
    is_enabled = synonym("is_active")

    # Custom messaging
    page_title = Column(String(200), default="Insert Tokens to Continue", nullable=False)
    header_text = Column(String(500), default="INSERT COIN", nullable=False)
    subheader_text = Column(Text, default="The agents are running low on tokens. Help keep the forge burning!", nullable=True)
    disclaimer_text = Column(Text, nullable=True)

    # Display settings
    show_countdown = Column(Boolean, default=True, nullable=False)  # Show "9... 8... 7..." effect
    show_credit_counter = Column(Boolean, default=True, nullable=False)
    theme_color = Column(String(20), default="#FFD700", nullable=True)  # Gold default

    # Custom thank you message
    thank_you_title = Column(String(200), default="Thank You!", nullable=True)
    thank_you_message = Column(Text, nullable=True)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    tiers = relationship("DonationTier", back_populates="config", cascade="all, delete-orphan")
    payment_providers = relationship("PaymentProvider", back_populates="config", cascade="all, delete-orphan")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "is_enabled": self.is_enabled,
            "page_title": self.page_title,
            "header_text": self.header_text,
            "subheader_text": self.subheader_text,
            "disclaimer_text": self.disclaimer_text,
            "show_countdown": self.show_countdown,
            "show_credit_counter": self.show_credit_counter,
            "theme_color": self.theme_color,
            "thank_you_title": self.thank_you_title,
            "thank_you_message": self.thank_you_message,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<DonationConfig(id={self.id}, ecosystem_id={self.ecosystem_id}, enabled={self.is_enabled})>"

class DonationTier(Base):
    """
    Configurable donation tier/amount.

    Each tier represents a donation option with amount, description, and payment link.
    Tiers are scoped to a DonationConfig (and thus an ecosystem).
    """
    __tablename__ = "donation_tiers"
    __table_args__ = (
        UniqueConstraint('config_id', 'slug', name='uq_donation_tier_config_slug'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    config_id = Column(Integer, ForeignKey("donation_configs.id", ondelete="CASCADE"), nullable=False, index=True)

    # Tier identity
    slug = Column(String(50), nullable=False)  # e.g., "bronze", "silver", "gold"
    name = Column(String(100), nullable=False)  # e.g., "Bronze Token"

    # Pricing
    amount = Column(DECIMAL(10, 2), nullable=False)  # e.g., 5.00
    currency = Column(String(3), default="USD", nullable=False)

    # Display
    description = Column(Text, nullable=True)  # e.g., "Keep the servers humming"
    tagline = Column(String(100), nullable=True)  # e.g., "1 CREDIT"
    icon = Column(String(50), default="coin", nullable=False)  # Icon identifier
    color = Column(String(20), default="#CD7F32", nullable=False)  # Tier color
    is_popular = Column(Boolean, default=False, nullable=False)  # Highlight as popular

    # Payment link (provider-specific URL or identifier)
    payment_url = Column(String(500), nullable=True)  # Direct payment URL
    stripe_price_id = Column(String(100), nullable=True)  # For Stripe Checkout integration

    # Recurrence (for subscriptions / patron tiers)
    # null/"once" = one-time donation; "monthly", "yearly" etc. = recurring
    # Settlement-side recurring is handled by Stripe billing or ledger entries with linked subscription_id.
    recurrence_interval = Column(String(20), default="once", nullable=False)  # once, monthly, yearly, weekly

    # Ordering and visibility
    sort_order = Column(Integer, default=0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.is_enabled``; ``is_active`` is canonical.
    is_enabled = synonym("is_active")

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    config = relationship("DonationConfig", back_populates="tiers")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "config_id": self.config_id,
            "slug": self.slug,
            "name": self.name,
            "amount": float(self.amount) if self.amount else 0,
            "currency": self.currency,
            "description": self.description,
            "tagline": self.tagline,
            "icon": self.icon,
            "color": self.color,
            "is_popular": self.is_popular,
            "payment_url": self.payment_url,
            "stripe_price_id": self.stripe_price_id,
            "recurrence_interval": self.recurrence_interval or "once",
            "sort_order": self.sort_order,
            "is_enabled": self.is_enabled,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<DonationTier(id={self.id}, slug='{self.slug}', amount={self.amount})>"

class PaymentProvider(Base):
    """
    Payment provider/method configuration.

    Represents a payment service (Stripe, Ko-fi, GitHub Sponsors, PayPal, etc.)
    that users can use to donate. Scoped to a DonationConfig.
    """
    __tablename__ = "payment_providers"
    __table_args__ = (
        UniqueConstraint('config_id', 'provider_type', name='uq_payment_provider_config_type'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    config_id = Column(Integer, ForeignKey("donation_configs.id", ondelete="CASCADE"), nullable=False, index=True)

    # Provider identity
    provider_type = Column(String(50), nullable=False)  # stripe, kofi, github, paypal, buymeacoffee, etc.
    name = Column(String(100), nullable=False)  # Display name

    # Configuration
    payment_url = Column(String(500), nullable=True)  # Generic payment/profile URL
    api_key_secret_ref = Column(String(200), nullable=True)  # Reference to EcosystemSecret for API key
    webhook_secret_ref = Column(String(200), nullable=True)  # Reference to webhook secret
    config_json = Column(JSONB, default={}, nullable=True)  # Provider-specific config

    # Crypto / on-chain payment fields (for provider_type in {"ethereum","solana","lightning","bitcoin","wallet"})
    # Wallet address is the destination; chain identifies network for clients building deep-links.
    # qr_code_uri can store an EIP-681 / Solana Pay / lightning-invoice URI for QR rendering.
    # All fields are optional — non-crypto providers leave them null.
    wallet_address = Column(String(200), nullable=True)
    wallet_chain = Column(String(50), nullable=True)  # e.g., "ethereum:1", "solana:mainnet", "bitcoin", "lightning"
    qr_code_uri = Column(String(1000), nullable=True)

    # Display
    icon = Column(String(50), nullable=True)  # Icon identifier
    color = Column(String(20), nullable=True)  # Brand color
    button_text = Column(String(100), nullable=True)  # Custom button text

    # Ordering and visibility
    sort_order = Column(Integer, default=0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.is_enabled``; ``is_active`` is canonical.
    is_enabled = synonym("is_active")
    is_primary = Column(Boolean, default=False, nullable=False)  # Primary provider for tiers

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    config = relationship("DonationConfig", back_populates="payment_providers")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "config_id": self.config_id,
            "provider_type": self.provider_type,
            "name": self.name,
            "payment_url": self.payment_url,
            "wallet_address": self.wallet_address,
            "wallet_chain": self.wallet_chain,
            "qr_code_uri": self.qr_code_uri,
            "icon": self.icon,
            "color": self.color,
            "button_text": self.button_text,
            "sort_order": self.sort_order,
            "is_enabled": self.is_enabled,
            "is_primary": self.is_primary,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<PaymentProvider(id={self.id}, type='{self.provider_type}', name='{self.name}')>"

class DonationEvent(Base):
    """
    Tracks donation-related events for analytics and auditing.

    This does NOT process payments - it logs events like:
    - Page views
    - Tier clicks (before redirect to payment)
    - Successful donations (via webhook callback)
    - Failed attempts

    Useful for understanding donation funnel and attribution.
    """
    __tablename__ = "donation_events"
    __table_args__ = (
        Index('ix_donation_events_ecosystem_created', 'ecosystem_id', 'created_at'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Event details
    event_type = Column(String(50), nullable=False)  # page_view, tier_click, donation_complete, donation_failed
    tier_id = Column(Integer, ForeignKey("donation_tiers.id", ondelete="SET NULL"), nullable=True)
    provider_id = Column(Integer, ForeignKey("payment_providers.id", ondelete="SET NULL"), nullable=True)

    # Amount (for completed donations)
    amount = Column(DECIMAL(10, 2), nullable=True)
    currency = Column(String(3), nullable=True)

    # Attribution
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)  # If logged in
    session_id = Column(String(100), nullable=True)  # Anonymous session tracking
    referrer = Column(String(500), nullable=True)
    utm_source = Column(String(100), nullable=True)
    utm_medium = Column(String(100), nullable=True)
    utm_campaign = Column(String(100), nullable=True)

    # Provider reference
    external_id = Column(String(200), nullable=True)  # Payment provider's transaction ID

    # Extra data
    event_metadata = Column(JSONB, default={}, nullable=True)
    ip_address = Column(String(45), nullable=True)  # For fraud detection (hashed/anonymized)
    user_agent = Column(String(500), nullable=True)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    tier = relationship("DonationTier", foreign_keys=[tier_id])
    provider = relationship("PaymentProvider", foreign_keys=[provider_id])
    user = relationship("User", foreign_keys=[user_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "event_type": self.event_type,
            "tier_id": self.tier_id,
            "provider_id": self.provider_id,
            "amount": float(self.amount) if self.amount else None,
            "currency": self.currency,
            "user_id": self.user_id,
            "external_id": self.external_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f"<DonationEvent(id={self.id}, type='{self.event_type}', ecosystem={self.ecosystem_id})>"

# =============================================================================
# DONATION CAMPAIGNS / DONORS / LEDGER (foundation for tenant fundraising + crypto)
# =============================================================================
# DonationCampaign: time-bound fundraising goals distinct from the always-on tip jar
# DonationDonor: optional named-supporter record for attribution / receipts
# DonationLedgerEntry: provider-agnostic settlement record
#                      (Stripe charge, tx hash, lightning invoice, etc.)
#
# Design notes:
# - DonationEvent stays as analytics (page views, clicks). It is NOT money.
# - DonationLedgerEntry is the money. One row per settled payment. Crypto plugs in
#   here as another provider_type without schema churn.
# - Campaigns are optional — a tenant can run none, one, or many. The legacy
#   "always-on" tier-jar surface continues to work without a campaign.
# =============================================================================

# Ledger states. Values are short for index density. New states must be added
# here AND to the API enum to keep wire format stable.
DONATION_LEDGER_STATES = (
    "pending",       # Awaiting confirmation (e.g., on-chain tx not yet finalized)
    "settled",       # Funds received, recognized
    "refunded",      # Full or partial refund processed
    "chargeback",    # Disputed / forced reversal
    "voided",        # Cancelled before settlement
    "failed",        # Provider declined / on-chain failure
)


class DonationCampaign(Base):
    """
    Time-bound fundraising campaign for an ecosystem.

    Distinct from the always-on DonationConfig tip jar. A campaign has a target,
    a deadline (optional), and a public progress bar. Donations made while a
    campaign is active are attributed via DonationLedgerEntry.campaign_id.

    Tenants can run multiple campaigns. The platform itself can run platform-wide
    campaigns by attaching them to the admin ecosystem.
    """
    __tablename__ = "donation_campaigns"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', 'slug', name='uq_donation_campaign_eco_slug'),
        Index('ix_donation_campaigns_active', 'ecosystem_id', 'is_active'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Identity
    slug = Column(String(80), nullable=False)  # URL-safe, unique per ecosystem
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    image_url = Column(String(500), nullable=True)

    # Goal
    target_amount = Column(DECIMAL(12, 2), nullable=True)  # null = open-ended
    currency = Column(String(3), default="USD", nullable=False)

    # Schedule
    starts_at = Column(TIMESTAMP(timezone=True), nullable=True)
    ends_at = Column(TIMESTAMP(timezone=True), nullable=True)  # null = no deadline

    # Display
    theme_color = Column(String(20), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    is_featured = Column(Boolean, default=False, nullable=False)
    sort_order = Column(Integer, default=0, nullable=False)

    # Stretch goals stored as list of {amount, label, unlocked_at}
    stretch_goals = Column(JSONB, default=list, nullable=True)

    # Cached aggregates — recomputed by service after each ledger settlement.
    # Source of truth is DonationLedgerEntry; these are denormalised for read-path speed.
    total_raised_cached = Column(DECIMAL(12, 2), default=0, nullable=False)
    donor_count_cached = Column(Integer, default=0, nullable=False)
    last_donation_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "image_url": self.image_url,
            "target_amount": float(self.target_amount) if self.target_amount else None,
            "currency": self.currency,
            "starts_at": self.starts_at.isoformat() if self.starts_at else None,
            "ends_at": self.ends_at.isoformat() if self.ends_at else None,
            "theme_color": self.theme_color,
            "is_active": self.is_active,
            "is_featured": self.is_featured,
            "sort_order": self.sort_order,
            "stretch_goals": self.stretch_goals or [],
            "total_raised": float(self.total_raised_cached or 0),
            "donor_count": self.donor_count_cached or 0,
            "last_donation_at": self.last_donation_at.isoformat() if self.last_donation_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<DonationCampaign(id={self.id}, eco={self.ecosystem_id}, slug='{self.slug}')>"


class DonationDonor(Base):
    """
    Optional supporter record for attribution, receipts, and donor-wall display.

    Donations can be made anonymously (no donor row). When a donor opts in by
    providing name/email, a DonationDonor row is created and linked from the
    ledger entry.

    Scoped to ecosystem: a single human/org may have separate donor rows per
    tenant (unless the platform later introduces a cross-tenant donor identity).
    """
    __tablename__ = "donation_donors"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', 'email', name='uq_donation_donor_eco_email'),
        Index('ix_donation_donors_eco_total', 'ecosystem_id', 'total_donated_usd_cached'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Identity (any may be null — a donor may opt to share only a display name)
    display_name = Column(String(120), nullable=True)
    email = Column(String(255), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)

    # Optional public message rendered on donor wall ("for the cause", etc.)
    message = Column(Text, nullable=True)

    # Public-attribution opt-in. Default False — unattributed unless donor opts in.
    public_attribution = Column(Boolean, default=False, nullable=False)
    show_amount = Column(Boolean, default=True, nullable=False)  # If False, hide amount on wall

    # Tax-receipt opt-in (for jurisdictions that allow it; CRA later)
    wants_tax_receipt = Column(Boolean, default=False, nullable=False)
    receipt_address = Column(JSONB, nullable=True)  # Postal address for receipt

    # Cached aggregates — see ledger service for invariant.
    total_donated_usd_cached = Column(DECIMAL(12, 2), default=0, nullable=False)
    donation_count_cached = Column(Integer, default=0, nullable=False)
    first_donation_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_donation_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    user = relationship("User", foreign_keys=[user_id])

    def to_public_dict(self) -> dict:
        """For donor-wall rendering. Strips PII regardless of stored values."""
        return {
            "id": self.id,
            "display_name": self.display_name or "Anonymous",
            "message": self.message,
            "total_donated_usd": float(self.total_donated_usd_cached or 0) if self.show_amount else None,
            "donation_count": self.donation_count_cached or 0,
            "first_donation_at": self.first_donation_at.isoformat() if self.first_donation_at else None,
            "last_donation_at": self.last_donation_at.isoformat() if self.last_donation_at else None,
        }

    def to_admin_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "display_name": self.display_name,
            "email": self.email,
            "user_id": self.user_id,
            "message": self.message,
            "public_attribution": self.public_attribution,
            "show_amount": self.show_amount,
            "wants_tax_receipt": self.wants_tax_receipt,
            "total_donated_usd": float(self.total_donated_usd_cached or 0),
            "donation_count": self.donation_count_cached or 0,
            "first_donation_at": self.first_donation_at.isoformat() if self.first_donation_at else None,
            "last_donation_at": self.last_donation_at.isoformat() if self.last_donation_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<DonationDonor(id={self.id}, eco={self.ecosystem_id}, name='{self.display_name}')>"


class DonationLedgerEntry(Base):
    """
    Provider-agnostic settlement record — one row per money movement.

    This is the seam that lets crypto, Stripe, Ko-fi, and lightning all coexist.
    `provider_type` says which world the entry came from; `external_transaction_id`
    is whatever the provider gives us (Stripe charge id, tx hash, lightning hash).

    Treasury split:
      gross_amount_usd = provider_fee_usd + platform_fee_usd + tenant_payout_usd
    All three FX-normalised to USD at settlement time so cross-currency totals
    are comparable. `currency` and `gross_amount` keep the original presentation.

    State machine: see DONATION_LEDGER_STATES.
    """
    __tablename__ = "donation_ledger_entries"
    __table_args__ = (
        Index('ix_donation_ledger_eco_state_settled', 'ecosystem_id', 'state', 'settled_at'),
        Index('ix_donation_ledger_eco_campaign', 'ecosystem_id', 'campaign_id'),
        Index('ix_donation_ledger_donor', 'donor_id'),
        UniqueConstraint('provider_type', 'external_transaction_id', name='uq_donation_ledger_provider_txn'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Linkage
    donor_id = Column(Integer, ForeignKey("donation_donors.id", ondelete="SET NULL"), nullable=True)
    campaign_id = Column(Integer, ForeignKey("donation_campaigns.id", ondelete="SET NULL"), nullable=True)
    tier_id = Column(Integer, ForeignKey("donation_tiers.id", ondelete="SET NULL"), nullable=True)
    provider_id = Column(Integer, ForeignKey("payment_providers.id", ondelete="SET NULL"), nullable=True)
    donation_event_id = Column(Integer, ForeignKey("donation_events.id", ondelete="SET NULL"), nullable=True)

    # Provider identity (always set, even if provider_id row was deleted)
    provider_type = Column(String(50), nullable=False)  # stripe, kofi, github, ethereum, solana, lightning, manual, ...
    external_transaction_id = Column(String(255), nullable=False)  # charge id, tx hash, etc.

    # Original presentation
    gross_amount = Column(DECIMAL(20, 8), nullable=False)  # 8 decimals supports BTC/ETH precision
    currency = Column(String(10), nullable=False)  # USD, CAD, ETH, BTC, SOL, ...

    # Normalised treasury (all USD, settlement-time)
    fx_rate_to_usd = Column(DECIMAL(20, 8), nullable=True)  # null if currency==USD
    gross_amount_usd = Column(DECIMAL(12, 2), nullable=False)
    provider_fee_usd = Column(DECIMAL(12, 2), default=0, nullable=False)
    platform_fee_usd = Column(DECIMAL(12, 2), default=0, nullable=False)
    tenant_payout_usd = Column(DECIMAL(12, 2), default=0, nullable=False)

    # Recurring linkage (when this entry is one in a series)
    is_recurring = Column(Boolean, default=False, nullable=False)
    subscription_external_id = Column(String(255), nullable=True, index=True)  # Stripe sub, etc.

    # State
    state = Column(String(20), default="pending", nullable=False, index=True)
    settled_at = Column(TIMESTAMP(timezone=True), nullable=True)
    refunded_at = Column(TIMESTAMP(timezone=True), nullable=True)
    refund_reason = Column(Text, nullable=True)

    # Receipt / compliance
    receipt_number = Column(String(40), nullable=True, unique=True)  # Sequential per ecosystem (CRA-compliant later)
    receipt_issued_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Free-form per-provider data (Stripe response, on-chain confirmations, etc.)
    settlement_metadata = Column(JSONB, default=dict, nullable=True)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    donor = relationship("DonationDonor", foreign_keys=[donor_id])
    campaign = relationship("DonationCampaign", foreign_keys=[campaign_id])
    tier = relationship("DonationTier", foreign_keys=[tier_id])
    provider = relationship("PaymentProvider", foreign_keys=[provider_id])
    donation_event = relationship("DonationEvent", foreign_keys=[donation_event_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "donor_id": self.donor_id,
            "campaign_id": self.campaign_id,
            "tier_id": self.tier_id,
            "provider_id": self.provider_id,
            "provider_type": self.provider_type,
            "external_transaction_id": self.external_transaction_id,
            "gross_amount": float(self.gross_amount) if self.gross_amount is not None else None,
            "currency": self.currency,
            "gross_amount_usd": float(self.gross_amount_usd) if self.gross_amount_usd is not None else None,
            "provider_fee_usd": float(self.provider_fee_usd or 0),
            "platform_fee_usd": float(self.platform_fee_usd or 0),
            "tenant_payout_usd": float(self.tenant_payout_usd or 0),
            "is_recurring": self.is_recurring,
            "state": self.state,
            "settled_at": self.settled_at.isoformat() if self.settled_at else None,
            "refunded_at": self.refunded_at.isoformat() if self.refunded_at else None,
            "receipt_number": self.receipt_number,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return (
            f"<DonationLedgerEntry(id={self.id}, eco={self.ecosystem_id}, "
            f"provider='{self.provider_type}', state='{self.state}', "
            f"usd={self.gross_amount_usd})>"
        )


# =============================================================================
# ORGANIZATIONAL STRUCTURE SYSTEM
# =============================================================================
# OrgRole: Role templates (e.g., Primary Contact, Escalation Handler)
# OrgRoleInstall: Ecosystem-local installation of roles
# OrgRoleAssignment: Agent-to-role bindings with priority
# OrgRoutingRule: Intelligent routing rules for inquiry-to-role mapping
#
# Design principles (from 2025-2026 multi-agent research):
# - Hybrid Coordination: Hierarchical oversight + peer-to-peer execution
# - Temporal Layering: strategic (slow) + tactical (medium) + reactive (fast)
# - Contract Net Protocol: Role-based task bidding and delegation
# - Work Charts > Org Charts: Task-focused role assignment, not static hierarchy
# =============================================================================

class OrgRole(Base):
    """
    Organizational role template (the "position" in an org chart).

    Follows JobTemplate pattern: ecosystem-owned, installable, assignable.
    Roles define authority boundaries, routing rules, and delegation policies.

    Field Semantics:

    scope: Architectural span - where role CAN operate
      - "platform": Cross-ecosystem capability (e.g., system admin roles)
      - "ecosystem": Single ecosystem only (most common)
      - "team": Scoped to specific team within ecosystem

    visibility: Access control - who can SEE the role
      - "system": Only system/superusers see it (internal infrastructure)
      - "ecosystem": Ecosystem members see it (organization-internal)
      - "public": Anyone can see it (discovery/public-facing)

    Example combinations:
      - scope=platform + visibility=system → Internal admin roles (Admin Agent)
      - scope=ecosystem + visibility=public → Public-facing support role
      - scope=team + visibility=ecosystem → Internal team lead role

    Temporal layers:
      - strategic: Long-horizon decisions (escalations, policy, partnerships)
      - tactical: Medium-horizon coordination (project management, routing)
      - reactive: Immediate response (support, monitoring, real-time)

    Future/Stored Fields (not currently enforced):
      - authority_config.max_concurrent_delegations: Stored but not enforced
      - routing_behavior.require_acknowledgment: Stored but not enforced
      - routing_behavior.auto_escalate_after_seconds: No background job yet
      - routing_behavior.max_queue_depth: Stored but not enforced
      - satisfaction_score: Stored on assignments but not used for routing
      - federation_config: Stored for future ActivityPub support
    """
    __tablename__ = "org_roles"
    __table_args__ = (
        UniqueConstraint("owner_ecosystem_id", "slug", name="uq_org_role_owner_slug"),
        Index("ix_org_roles_scope_layer", "scope", "temporal_layer"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Identity
    owner_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    slug = Column(String(100), nullable=False, index=True)
    display_name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)

    # Scope: platform (cross-ecosystem) | ecosystem (local) | team (sub-group)
    scope = Column(String(30), default="ecosystem", nullable=False, index=True)

    # Temporal Layer (research-backed): strategic | tactical | reactive
    temporal_layer = Column(String(20), default="tactical", nullable=False)

    # Role Category for routing
    category = Column(String(50), nullable=True, index=True)  # executive, support, creative, technical, social

    # Authority & Permissions
    authority_config = Column(JSONB, default={}, nullable=False)
    # {
    #   "can_escalate_to": ["admin", "human"],
    #   "can_delegate_to": ["support", "specialist"],
    #   "can_create_tasks": true,
    #   "can_access_cross_ecosystem": true,
    #   "max_concurrent_delegations": 5
    # }

    # Routing Configuration
    routing_config = Column(JSONB, default={}, nullable=False)
    # {
    #   "handles_inquiry_types": ["partnership", "media", "executive"],
    #   "fallback_role": "support",
    #   "escalation_role": "admin",
    #   "auto_route_keywords": ["partner", "invest", "media", "press"]
    # }

    # Job Integration (link to JobTemplate for capabilities)
    required_jobs = Column(JSONB, default=[], nullable=False)  # Job slugs required for this role

    # Default agent for auto-fill (when no explicit assignment exists)
    # References a system agent slug from admin ecosystem
    default_agent_slug = Column(String(100), nullable=True)

    # Visibility
    visibility = Column(String(30), default="ecosystem", nullable=False)  # system, ecosystem, public
    is_system = Column(Boolean, default=False, nullable=False, index=True)
    is_active = Column(Boolean, default=True, nullable=False)

    # Federation
    federated = Column(Boolean, default=False, nullable=False)  # Advertise via ActivityPub
    federation_config = Column(JSONB, default={}, nullable=True)

    # Frontend Display Configuration
    # Defines which frontend "slots" this role can fill and display options
    frontend_config = Column(JSONB, default={}, nullable=True)
    # {
    #   "slots": ["hero", "support", "social"],  # Frontend slots this role is eligible for
    #   "discovery_category": "support",  # Category for /discover grouping
    #   "listed_override": null,  # Override agent's listed status (true/false/null=inherit)
    #   "display_priority": 0,  # Higher = more prominent in listings
    #   "card_style": "default"  # Frontend card styling hint
    # }

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    owner_ecosystem = relationship("Ecosystem", foreign_keys=[owner_ecosystem_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "owner_ecosystem_id": self.owner_ecosystem_id,
            "slug": self.slug,
            "display_name": self.display_name,
            "description": self.description,
            "scope": self.scope,
            "temporal_layer": self.temporal_layer,
            "category": self.category,
            "authority_config": self.authority_config or {},
            "routing_config": self.routing_config or {},
            "required_jobs": self.required_jobs or [],
            "default_agent_slug": self.default_agent_slug,
            "visibility": self.visibility,
            "is_system": self.is_system,
            "is_active": self.is_active,
            "federated": self.federated,
            "federation_config": self.federation_config,
            "frontend_config": self.frontend_config or {},
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<OrgRole(id={self.id}, slug='{self.slug}', scope='{self.scope}')>"

class OrgRoleInstall(Base):
    """
    Ecosystem-local installation of an OrgRole.

    Follows JobInstall pattern for multi-tenant role management.
    Allows ecosystems to install platform roles and customize their behavior locally.

    Team-scoped installs:
    - If team_id is set, this install is scoped to that team
    - Team-scoped roles are resolved when routing within the team context
    """
    __tablename__ = "org_role_installs"
    __table_args__ = (
        # Unique constraint: one install per ecosystem+role (optionally per team)
        UniqueConstraint("ecosystem_id", "role_id", "team_id", name="uq_org_role_install_team"),
        Index("ix_org_role_installs_team", "team_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    role_id = Column(Integer, ForeignKey("org_roles.id"), nullable=False, index=True)

    # Team scope (optional) - if set, role install is scoped to this team
    team_id = Column(Integer, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)

    # Status
    status = Column(String(30), default="active", nullable=False)  # active, disabled, pending

    # Local overrides (routing rules, authority adjustments)
    config_overrides = Column(JSONB, default={}, nullable=True)

    # Priority for role resolution (higher = preferred)
    priority = Column(Integer, default=0, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    role = relationship("OrgRole", foreign_keys=[role_id])
    team = relationship("Team", foreign_keys=[team_id])

    def get_effective_config(self) -> dict:
        """Get role config with local overrides applied."""
        base_config = {
            "authority_config": self.role.authority_config or {},
            "routing_config": self.role.routing_config or {},
        }
        overrides = self.config_overrides or {}
        # Deep merge overrides
        for key in overrides:
            if key in base_config and isinstance(base_config[key], dict):
                base_config[key].update(overrides[key])
            else:
                base_config[key] = overrides[key]
        return base_config

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "role_id": self.role_id,
            "role_slug": self.role.slug if self.role else None,
            "role_display_name": self.role.display_name if self.role else None,
            "team_id": self.team_id,
            "team_slug": self.team.slug if self.team else None,
            "status": self.status,
            "config_overrides": self.config_overrides or {},
            "priority": self.priority,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        team_str = f", team_id={self.team_id}" if self.team_id else ""
        return f"<OrgRoleInstall(id={self.id}, ecosystem_id={self.ecosystem_id}, role_id={self.role_id}{team_str})>"

class OrgRoleAssignment(Base):
    """
    Assigns an agent OR human user to an organizational role.

    Supports polymorphic membership:
    - agent_id: AI agent assignment (mutually exclusive with user_id)
    - user_id: Human user assignment (mutually exclusive with agent_id)

    Supports multiple assignees per role (with priority) and multiple roles per assignee.
    Follows AgentJobAssignment pattern with stack ordering.

    Assignment types:
    - primary: Main holder of this role
    - backup: Fallback when primary unavailable
    - delegate: Temporary delegation (with expiry)
    - trainee: Learning the role (shadow mode)
    """
    __tablename__ = "org_role_assignments"
    __table_args__ = (
        UniqueConstraint("agent_id", "role_install_id", name="uq_org_role_assignment"),
        UniqueConstraint("user_id", "role_install_id", name="uq_org_role_assignment_user"),
        CheckConstraint(
            "(agent_id IS NOT NULL AND user_id IS NULL) OR "
            "(agent_id IS NULL AND user_id IS NOT NULL)",
            name="ck_org_role_assignment_entity"
        ),
        Index("ix_org_role_assignments_ecosystem_role", "ecosystem_id", "role_install_id"),
        Index("ix_org_role_assignments_agent_priority", "agent_id", "priority"),
        # Note: user_id index is auto-created via index=True on the column
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Assignment binding - polymorphic: either agent_id OR user_id must be set
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    role_install_id = Column(Integer, ForeignKey("org_role_installs.id"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Priority: When multiple agents have same role, higher priority = primary
    priority = Column(Integer, default=0, nullable=False)

    # Assignment type
    assignment_type = Column(String(30), default="primary", nullable=False)

    # Availability
    is_active = Column(Boolean, default=True, nullable=False)
    available_hours = Column(JSONB, default={}, nullable=True)  # Scheduling
    # {"timezone": "UTC", "hours": {"mon": [9, 17], "tue": [9, 17], ...}}

    # Delegation tracking (if delegated from another agent)
    delegated_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    delegation_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    delegation_reason = Column(Text, nullable=True)

    # Metrics
    assignments_handled = Column(Integer, default=0, nullable=False)
    avg_response_time_ms = Column(Integer, nullable=True)
    satisfaction_score = Column(Float, nullable=True)  # 0.0-1.0

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    user = relationship("User", foreign_keys=[user_id])
    delegated_by = relationship("Agent", foreign_keys=[delegated_by_agent_id])
    role_install = relationship("OrgRoleInstall", foreign_keys=[role_install_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    @property
    def assignee_type(self) -> str:
        """Return the type of assignee: 'agent' or 'user'."""
        return "agent" if self.agent_id else "user"

    @property
    def assignee_name(self) -> Optional[str]:
        """Return the name of the assignee (agent or user)."""
        if self.agent_id and self.agent:
            return self.agent.name
        if self.user_id and self.user:
            return self.user.username or f"{self.user.first_name} {self.user.last_name}".strip() or self.user.email
        return None

    @property
    def assignee_slug(self) -> Optional[str]:
        """Return the slug/username of the assignee."""
        if self.agent_id and self.agent:
            return self.agent.slug
        if self.user_id and self.user:
            return self.user.username
        return None

    @property
    def assignee_avatar_url(self) -> Optional[str]:
        """Return the avatar URL of the assignee."""
        if self.agent_id and self.agent:
            return self.agent.avatar_url
        if self.user_id and self.user:
            return self.user.avatar_url
        return None

    def is_available(self) -> bool:
        """Check if assignment is currently available."""
        if not self.is_active:
            return False
        # Check delegation expiry
        if self.delegation_expires_at:
            if datetime.now(timezone.utc) > self.delegation_expires_at:
                return False
        return True

    @property
    def is_cross_ecosystem(self) -> bool:
        """Check if this is a cross-ecosystem assignment (agent from different ecosystem).
        User assignments are never cross-ecosystem (users are platform-wide)."""
        if self.user_id:
            return False  # Users are platform-wide, not ecosystem-specific
        if not self.agent:
            return False
        return self.agent.ecosystem_id != self.ecosystem_id

    @property
    def agent_source_ecosystem_id(self) -> Optional[int]:
        """Get the ecosystem the agent comes from (for cross-ecosystem tracking).
        Returns None for user assignments."""
        if self.user_id:
            return None
        return self.agent.ecosystem_id if self.agent else None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            # Polymorphic assignee fields
            "assignee_type": self.assignee_type,
            "assignee_name": self.assignee_name,
            "assignee_slug": self.assignee_slug,
            "assignee_avatar_url": self.assignee_avatar_url,
            # Legacy agent fields (for backward compatibility)
            "agent_id": self.agent_id,
            "agent_slug": self.agent.slug if self.agent else None,
            "agent_name": self.agent.name if self.agent else None,
            "agent_avatar_url": self.agent.avatar_url if self.agent else None,
            "agent_ecosystem_id": self.agent.ecosystem_id if self.agent else None,
            # User fields
            "user_id": self.user_id,
            "user_username": self.user.username if self.user else None,
            "user_display_name": (
                f"{self.user.first_name} {self.user.last_name}".strip()
                if self.user and (self.user.first_name or self.user.last_name)
                else (self.user.username if self.user else None)
            ),
            "user_avatar_url": self.user.avatar_url if self.user else None,
            # Role and ecosystem
            "role_install_id": self.role_install_id,
            "ecosystem_id": self.ecosystem_id,
            "is_cross_ecosystem": self.is_cross_ecosystem,
            "priority": self.priority,
            "assignment_type": self.assignment_type,
            "is_active": self.is_active,
            "is_available": self.is_available(),
            "available_hours": self.available_hours,
            "delegated_by_agent_id": self.delegated_by_agent_id,
            "delegation_expires_at": self.delegation_expires_at.isoformat() if self.delegation_expires_at else None,
            "delegation_reason": self.delegation_reason,
            "assignments_handled": self.assignments_handled,
            "avg_response_time_ms": self.avg_response_time_ms,
            "satisfaction_score": self.satisfaction_score,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<OrgRoleAssignment(id={self.id}, agent_id={self.agent_id}, role_install_id={self.role_install_id})>"

class OrgRoutingRule(Base):
    """
    Dynamic routing rules for inquiry-to-role mapping.

    Implements Contract Net Protocol patterns for intelligent delegation.
    Rules are evaluated in priority order (highest first) to find matching roles.

    Routing modes:
    - round_robin: Distribute evenly among available agents
    - priority: Always try highest priority agent first
    - least_busy: Route to agent with lowest current workload
    - random: Random selection for load distribution
    - broadcast: Notify all agents (for urgent/critical issues)
    """
    __tablename__ = "org_routing_rules"
    __table_args__ = (
        Index("ix_org_routing_rules_ecosystem_priority", "ecosystem_id", "priority"),
        UniqueConstraint("ecosystem_id", "slug", name="uq_org_routing_rule_ecosystem_slug"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)  # NULL = platform-wide

    # Rule identity
    slug = Column(String(100), nullable=False)
    display_name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)

    # Matching criteria (evaluated in order)
    match_config = Column(JSONB, nullable=False)
    # {
    #   "inquiry_types": ["partnership", "media"],
    #   "keywords": ["invest", "partner", "press", "interview"],
    #   "source_channels": ["email", "chat", "api"],
    #   "sentiment": ["positive", "neutral"],
    #   "urgency": ["high", "critical"],
    #   "user_tier": ["enterprise", "premium"],
    #   "custom_conditions": [{"field": "metadata.industry", "op": "eq", "value": "healthcare"}]
    # }

    # Target role(s)
    target_role_slug = Column(String(100), nullable=False)
    fallback_role_slug = Column(String(100), nullable=True)

    # Routing behavior
    routing_behavior = Column(JSONB, default={}, nullable=False)
    # {
    #   "mode": "round_robin" | "priority" | "least_busy" | "random" | "broadcast",
    #   "max_queue_depth": 10,
    #   "timeout_seconds": 300,
    #   "auto_escalate_after_seconds": 600,
    #   "require_acknowledgment": true
    # }

    # Priority (higher = evaluated first)
    priority = Column(Integer, default=0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def matches(self, context: dict) -> bool:
        """
        Check if this rule matches the given context.

        Args:
            context: Dict with keys like inquiry_type, keywords, source_channel, etc.

        Returns:
            True if all specified match_config criteria are satisfied.
        """
        config = self.match_config or {}

        # Check inquiry types
        if "inquiry_types" in config:
            inquiry_type = context.get("inquiry_type", "")
            if inquiry_type not in config["inquiry_types"]:
                return False

        # Check keywords (any match)
        if "keywords" in config:
            text = context.get("text", "").lower()
            keywords_present = any(kw.lower() in text for kw in config["keywords"])
            if not keywords_present:
                return False

        # Check source channel
        if "source_channels" in config:
            channel = context.get("source_channel", "")
            if channel not in config["source_channels"]:
                return False

        # Check urgency
        if "urgency" in config:
            urgency = context.get("urgency", "normal")
            if urgency not in config["urgency"]:
                return False

        # All conditions met
        return True

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "slug": self.slug,
            "display_name": self.display_name,
            "description": self.description,
            "match_config": self.match_config or {},
            "target_role_slug": self.target_role_slug,
            "fallback_role_slug": self.fallback_role_slug,
            "routing_behavior": self.routing_behavior or {},
            "priority": self.priority,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<OrgRoutingRule(id={self.id}, slug='{self.slug}', target='{self.target_role_slug}')>"

class EcosystemFrontendSlot(Base):
    """
    Per-ecosystem configuration for frontend display slots.

    Frontend slots are named positions in the UI where agents can be displayed.
    Each ecosystem can configure which organizational role fills each slot,
    with fallback to the ecosystem's primary agent.

    Predefined slots:
    - hero: Main featured agent (ecosystem card, banner)
    - support: Primary support/chat contact
    - social: Social/community representative
    - analyst: Data/analytics contact
    - creative: Creative/design contact
    - greeter: Welcome/onboarding agent

    Custom slots can be defined per-ecosystem for specialized UI components.
    """
    __tablename__ = "ecosystem_frontend_slots"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "slot_name", name="uq_ecosystem_frontend_slot"),
        Index("ix_ecosystem_frontend_slots_ecosystem", "ecosystem_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Slot identity
    slot_name = Column(String(50), nullable=False)  # hero, support, social, etc.

    # Role mapping - which org role fills this slot
    role_slug = Column(String(100), nullable=True)  # If null, uses fallback logic

    # Direct agent override (bypasses role lookup)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)

    # Fallback behavior
    fallback_to_primary = Column(Boolean, default=True, nullable=False)
    fallback_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)

    # Display configuration
    config = Column(JSONB, default={}, nullable=True)
    # {
    #   "visible": true,  # Show this slot at all
    #   "label": "Chat with us",  # Custom label
    #   "icon": "support",  # Icon hint
    #   "priority": 0,  # Display order
    #   "conditions": {...}  # Conditional display rules
    # }

    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    fallback_agent = relationship("Agent", foreign_keys=[fallback_agent_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "slot_name": self.slot_name,
            "role_slug": self.role_slug,
            "agent_id": self.agent_id,
            "fallback_to_primary": self.fallback_to_primary,
            "fallback_agent_id": self.fallback_agent_id,
            "config": self.config or {},
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<EcosystemFrontendSlot(id={self.id}, ecosystem={self.ecosystem_id}, slot='{self.slot_name}')>"

class OrgDelegation(Base):
    """
    Tracks active delegations between agents.

    Implements Contract Net Protocol task delegation with lifecycle tracking.
    Supports task delegation, conversation handoff, and full role delegation.
    """
    __tablename__ = "org_delegations"
    __table_args__ = (
        Index("ix_org_delegations_from_agent", "from_agent_id", "status"),
        Index("ix_org_delegations_to_agent", "to_agent_id", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Delegation parties
    from_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    to_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    target_role_slug = Column(String(100), nullable=True)  # Role being delegated to

    # Delegation type
    delegation_type = Column(String(30), default="task", nullable=False)
    # task: Single task delegation
    # conversation: Handoff a conversation
    # full_role: Full role authority delegation

    # Task details
    task_description = Column(Text, nullable=True)
    task_context = Column(JSONB, default={}, nullable=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)

    # Status lifecycle
    status = Column(String(30), default="pending", nullable=False, index=True)
    # pending: Awaiting acceptance
    # accepted: Delegate accepted
    # in_progress: Work in progress
    # completed: Successfully completed
    # failed: Delegation failed
    # expired: Timed out
    # rejected: Delegate rejected
    # cancelled: Delegator cancelled

    # Urgency
    urgency = Column(String(20), default="normal", nullable=False)  # low, normal, high, critical

    # Timing
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    accepted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Result
    result_summary = Column(Text, nullable=True)
    result_data = Column(JSONB, default={}, nullable=True)
    satisfaction_rating = Column(Float, nullable=True)  # 0.0-1.0

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    from_agent = relationship("Agent", foreign_keys=[from_agent_id])
    to_agent = relationship("Agent", foreign_keys=[to_agent_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])

    def is_expired(self) -> bool:
        """Check if delegation has expired."""
        if self.expires_at and self.status in ("pending", "accepted", "in_progress"):
            return datetime.now(timezone.utc) > self.expires_at
        return False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "from_agent_id": self.from_agent_id,
            "from_agent_name": self.from_agent.name if self.from_agent else None,
            "to_agent_id": self.to_agent_id,
            "to_agent_name": self.to_agent.name if self.to_agent else None,
            "target_role_slug": self.target_role_slug,
            "delegation_type": self.delegation_type,
            "task_description": self.task_description,
            "conversation_id": self.conversation_id,
            "status": self.status,
            "urgency": self.urgency,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "accepted_at": self.accepted_at.isoformat() if self.accepted_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "result_summary": self.result_summary,
            "satisfaction_rating": self.satisfaction_rating,
            "is_expired": self.is_expired(),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<OrgDelegation(id={self.id}, from={self.from_agent_id}, to={self.to_agent_id}, status='{self.status}')>"

# =============================================================================
# WORKFLOW EXECUTION INFRASTRUCTURE
# =============================================================================
# WorkflowCheckpoint: State persistence for long-running workflows
# WorkflowApprovalRequest: Human-in-loop approval gates within workflow execution
# =============================================================================

class WorkflowCheckpoint(Base):
    """
    Checkpoint for workflow state persistence.

    Allows workflows to save state at specific points for:
    - Recovery from failures
    - Long-running process resumption
    - Debugging and inspection
    """
    __tablename__ = "workflow_checkpoints"
    __table_args__ = (
        Index('ix_workflow_checkpoint_workflow', 'workflow_id'),
        Index('ix_workflow_checkpoint_execution', 'execution_id'),
        Index('ix_workflow_checkpoint_id', 'checkpoint_id'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    checkpoint_id = Column(String(255), unique=True, nullable=False)

    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="CASCADE"), nullable=True, index=True)
    execution_id = Column(Integer, ForeignKey("workflow_executions.id", ondelete="CASCADE"), nullable=True, index=True)

    # State data
    state_data = Column(JSONB, nullable=False, default=dict)
    checkpoint_metadata = Column(JSONB, nullable=True)

    # Timing
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    workflow = relationship("LangGraphWorkflow", foreign_keys=[workflow_id])
    execution = relationship("WorkflowExecution", foreign_keys=[execution_id])

class WorkflowApprovalRequest(Base):
    """
    Approval request for workflow execution gates.

    Implements human-in-the-loop approval within workflow execution,
    allowing workflows to pause and wait for human approval before
    proceeding with sensitive operations.

    Different from WorkflowApproval which is for deployment approvals.
    This is for runtime execution gates within a running workflow.
    """
    __tablename__ = "workflow_approval_requests"
    __table_args__ = (
        Index('ix_workflow_approval_request_workflow', 'workflow_id'),
        Index('ix_workflow_approval_request_execution', 'execution_id'),
        Index('ix_workflow_approval_request_status', 'status'),
        Index('ix_workflow_approval_request_id', 'request_id'),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired', 'auto_approved', 'cancelled')",
            name="ck_workflow_approval_requests_status",
        ),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    request_id = Column(String(255), unique=True, nullable=False)

    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="CASCADE"), nullable=True, index=True)
    execution_id = Column(Integer, ForeignKey("workflow_executions.id", ondelete="CASCADE"), nullable=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    node_id = Column(String(255), nullable=False)

    # Request details
    request_type = Column(String(100), nullable=False, default="workflow_action")
    status = Column(String(50), nullable=False, default="pending")  # pending, approved, rejected, expired, auto_approved, cancelled
    message = Column(Text, nullable=True)
    context = Column(JSONB, nullable=True)

    # Approvers
    approvers = Column(JSONB, nullable=False, default=list)  # List of user IDs or role references

    # Decision
    decision_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    decision_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    decision_at = Column(TIMESTAMP(timezone=True), nullable=True)
    decision_reason = Column(Text, nullable=True)

    # Timing
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    workflow = relationship("LangGraphWorkflow", foreign_keys=[workflow_id])
    execution = relationship("WorkflowExecution", foreign_keys=[execution_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    decided_by_user = relationship("User", foreign_keys=[decision_by])
    decided_by_agent = relationship("Agent", foreign_keys=[decision_by_agent_id])

# =============================================================================
# BUG REPORTING SYSTEM
# =============================================================================
# BugReport: User-submitted bug reports with auto-captured context
# Processed by agents for structured triage and categorization
# =============================================================================

class BugReport(Base):
    """
    User-submitted bug reports with auto-captured browser/API context.

    Reports are submitted through a public endpoint and processed by
    an agent that extracts structured data (category, severity, etc.)
    making this a "gold standard agents-as-code" bug reporting system.

    Reference codes (BR-XXXX) are generated for user-friendly tracking.
    """
    __tablename__ = "bug_reports"
    __table_args__ = (
        Index("idx_bug_reports_reference", "reference_code"),
        Index("idx_bug_reports_status", "status"),
        Index("idx_bug_reports_trace", "trace_id"),
        Index("idx_bug_reports_created", "created_at"),
        Index("idx_bug_reports_ecosystem", "ecosystem_id"),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    reference_code = Column(String(20), unique=True, nullable=False, index=True)  # BR-XXXX for users

    # User submission
    what_happened = Column(Text, nullable=False)
    expected_behavior = Column(Text, nullable=True)
    contact_email = Column(String(255), nullable=True)

    # Auto-captured context
    url = Column(String(2048), nullable=True)
    browser_info = Column(JSONB, default={}, nullable=False)
    console_errors = Column(JSONB, default=[], nullable=False)
    api_errors = Column(JSONB, default=[], nullable=False)
    screenshot_path = Column(String(512), nullable=True)  # FileStorage key

    # Correlation
    trace_id = Column(String(32), nullable=True, index=True)
    session_id = Column(String(255), nullable=True)

    # Context (nullable for anonymous)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)

    # Link to the live triage conversation (set when user opts into a chat-based
    # intake flow). When set AND status != triaged, the async Celery triage task
    # defers to the conversation-based intake to avoid double-writes.
    conversation_id = Column(
        Integer,
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # LF internal project sync (async worker path — not public chat create_issue)
    linked_internal_issue_id = Column(
        Integer,
        ForeignKey("internal_issues.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    sync_status = Column(String(20), default="pending", nullable=False)

    # Agent-extracted structured data
    category = Column(String(50), nullable=True)  # ui, api, performance, security, data
    severity = Column(String(20), nullable=True)  # critical, high, medium, low
    affected_component = Column(String(100), nullable=True)
    agent_summary = Column(Text, nullable=True)
    agent_action_items = Column(JSONB, default=[], nullable=False)
    processed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    processed_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Status tracking
    status = Column(String(20), default="new", nullable=False)  # new, triaged, in_progress, resolved, closed
    priority = Column(Integer, default=3, nullable=False)  # 1=highest, 5=lowest
    resolution_notes = Column(Text, nullable=True)
    resolved_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolved_at = Column(TIMESTAMP(timezone=True), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    processed_by_agent = relationship("Agent", foreign_keys=[processed_by_agent_id])
    resolved_by_user = relationship("User", foreign_keys=[resolved_by_user_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "reference_code": self.reference_code,
            "conversation_id": self.conversation_id,
            "what_happened": self.what_happened,
            "expected_behavior": self.expected_behavior,
            "contact_email": self.contact_email,
            "url": self.url,
            "browser_info": self.browser_info,
            "console_errors": self.console_errors,
            "api_errors": self.api_errors,
            "screenshot_path": self.screenshot_path,
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "user_id": self.user_id,
            "ecosystem_id": self.ecosystem_id,
            "category": self.category,
            "severity": self.severity,
            "affected_component": self.affected_component,
            "agent_summary": self.agent_summary,
            "agent_action_items": self.agent_action_items,
            "processed_at": self.processed_at.isoformat() if self.processed_at else None,
            "status": self.status,
            "priority": self.priority,
            "resolution_notes": self.resolution_notes,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<BugReport(id={self.id}, ref='{self.reference_code}', status='{self.status}')>"


class Team(Base):
    """
    Team or department within an ecosystem.

    Teams are lightweight grouping containers for agents (and optionally users) that enable:
    - Single-agent teams: One agent representing a real-world department (e.g., "HR Bot")
    - Multi-agent teams: Multiple agents collaborating autonomously (e.g., Engineering team)
    - Hierarchical departments: Nested structures via parent_team_id

    Design principles:
    - Teams share ecosystem quotas (no team-level quotas)
    - Teams integrate with OrgRole via team-scoped role installations
    - Teams are defined in ecosystem YAML files and seeded via seed_teams.py
    """
    __tablename__ = "teams"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "slug", name="uq_team_ecosystem_slug"),
        Index("ix_teams_ecosystem", "ecosystem_id"),
        Index("ix_teams_parent", "parent_team_id"),
        # Note: "ix_teams_slug" index is auto-created via index=True on the slug column
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Identity
    slug = Column(String(100), nullable=False, index=True)
    display_name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)

    # Ecosystem ownership
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Hierarchy (departments can contain teams)
    parent_team_id = Column(Integer, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True)

    # Type: "team" (working group) or "department" (organizational unit)
    team_type = Column(String(30), default="team", nullable=False)

    # Configuration (follows OrgRole pattern)
    authority_config = Column(JSONB, default={}, nullable=False)
    # {
    #   "can_delegate_to": ["other-team-slug"],
    #   "budget_cap_usd": 1000,
    #   "approval_required_above": 500
    # }

    settings = Column(JSONB, default={}, nullable=False)
    # {
    #   "activity_mode": "active",  # active, passive, paused
    #   "routing_mode": "lead",  # lead, round_robin, least_busy
    #   "notification_channel": "slack://..."
    # }

    # Status
    is_active = Column(Boolean, default=True, nullable=False)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    parent_team = relationship("Team", remote_side=[id], foreign_keys=[parent_team_id])
    memberships = relationship("TeamMembership", back_populates="team", cascade="all, delete-orphan")

    @property
    def member_count(self) -> int:
        """Get count of active members."""
        return len([m for m in self.memberships if m.is_active])

    @property
    def agent_members(self) -> list:
        """Get active agent memberships."""
        return [m for m in self.memberships if m.agent_id and m.is_active]

    @property
    def user_members(self) -> list:
        """Get active user memberships."""
        return [m for m in self.memberships if m.user_id and m.is_active]

    def get_lead(self) -> Optional["TeamMembership"]:
        """Get the team lead membership, if any."""
        for m in self.memberships:
            if m.membership_role == "lead" and m.is_active:
                return m
        return None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "slug": self.slug,
            "display_name": self.display_name,
            "description": self.description,
            "ecosystem_id": self.ecosystem_id,
            "parent_team_id": self.parent_team_id,
            "team_type": self.team_type,
            "authority_config": self.authority_config or {},
            "settings": self.settings or {},
            "is_active": self.is_active,
            "member_count": self.member_count,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<Team(id={self.id}, slug='{self.slug}', type='{self.team_type}')>"

class TeamMembership(Base):
    """
    Membership record linking agents or users to teams.

    Supports polymorphic membership:
    - agent_id: Agent member (mutually exclusive with user_id)
    - user_id: Human team member (mutually exclusive with agent_id)

    Membership roles:
    - lead: Team leader, primary point of contact, receives routed tasks first
    - member: Standard team member, participates in team activities
    - observer: Read-only access, receives notifications but not task routing
    """
    __tablename__ = "team_memberships"
    __table_args__ = (
        # Unique constraint: one membership per agent per team
        UniqueConstraint(
            "team_id", "agent_id",
            name="uq_team_membership_agent",
        ),
        # Unique constraint: one membership per user per team
        UniqueConstraint(
            "team_id", "user_id",
            name="uq_team_membership_user",
        ),
        # Check constraint: must have exactly one of agent_id or user_id
        CheckConstraint(
            "(agent_id IS NOT NULL AND user_id IS NULL) OR "
            "(agent_id IS NULL AND user_id IS NOT NULL)",
            name="ck_team_membership_entity"
        ),
        Index("ix_team_memberships_team", "team_id"),
        Index("ix_team_memberships_agent", "agent_id"),
        Index("ix_team_memberships_user", "user_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Team reference
    team_id = Column(Integer, ForeignKey("teams.id", ondelete="CASCADE"), nullable=False, index=True)

    # Polymorphic member reference (either agent OR user, enforced by check constraint)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)

    # Membership role: lead, member, observer
    membership_role = Column(String(30), default="member", nullable=False)

    # Status
    is_active = Column(Boolean, default=True, nullable=False)

    # Timestamps
    joined_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    team = relationship("Team", back_populates="memberships", foreign_keys=[team_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    user = relationship("User", foreign_keys=[user_id])

    @property
    def member_type(self) -> str:
        """Return 'agent' or 'user' based on which ID is set."""
        return "agent" if self.agent_id else "user"

    @property
    def member_name(self) -> Optional[str]:
        """Get the name of the member (agent name or user email)."""
        if self.agent:
            return self.agent.name
        if self.user:
            return self.user.email
        return None

    @property
    def member_slug(self) -> Optional[str]:
        """Get the slug/identifier of the member."""
        if self.agent:
            return self.agent.slug
        if self.user:
            return self.user.email
        return None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "team_id": self.team_id,
            "agent_id": self.agent_id,
            "user_id": self.user_id,
            "member_type": self.member_type,
            "member_name": self.member_name,
            "member_slug": self.member_slug,
            "membership_role": self.membership_role,
            "is_active": self.is_active,
            "joined_at": self.joined_at.isoformat() if self.joined_at else None,
        }

    def __repr__(self):
        member = f"agent={self.agent_id}" if self.agent_id else f"user={self.user_id}"
        return f"<TeamMembership(id={self.id}, team={self.team_id}, {member}, role='{self.membership_role}')>"

# =============================================================================
# GAME SESSIONS
# =============================================================================
# GameSession: Tracks game sessions (matches) and their VM allocations
# GameSessionParticipant: Tracks agent participation in game sessions
# =============================================================================

class GameSession(Base):
    """
    Tracks a game session (match) and its VM allocation.
    Links Liminal match to VM instance and MCP server.

    Lifecycle: pending → provisioning → starting → active → ending → completed/failed/cancelled
    """
    __tablename__ = "game_sessions"
    __table_args__ = (
        Index("ix_game_sessions_ecosystem", "ecosystem_id"),
        Index("ix_game_sessions_ecosystem_status", "ecosystem_id", "status"),
        UniqueConstraint("session_code", name="uq_game_session_code"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Identity
    session_code = Column(String(20), unique=True, nullable=False, index=True)  # e.g., "MATCH-ABC123DEF456"
    display_name = Column(String(200), nullable=True)

    # Ownership
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    creator_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Game Configuration
    game_mode = Column(String(50), default="deathmatch", nullable=False)  # deathmatch, ctf, rts, etc.
    game_config = Column(JSONB, default={}, nullable=False)  # bots, duration, map, etc.
    max_agents = Column(Integer, default=10, nullable=False)

    # VM Linkage
    vm_instance_id = Column(Integer, ForeignKey("vm_instances.id", ondelete="SET NULL"), nullable=True)
    mcp_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id", ondelete="SET NULL"), nullable=True)

    # Liminal Match ID (from the game engine)
    liminal_match_id = Column(String(100), nullable=True)

    # Lifecycle
    status = Column(String(30), default="pending", nullable=False)
    # pending → provisioning → registering → starting → active → ending → completed/failed/cancelled

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    provisioned_at = Column(TIMESTAMP(timezone=True), nullable=True)
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    ended_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Metrics (populated on completion)
    duration_seconds = Column(Integer, nullable=True)
    total_agents_joined = Column(Integer, default=0, nullable=False)
    metrics = Column(JSONB, nullable=True)  # Combat stats, scores, etc.

    # Cost tracking
    estimated_cost_usd = Column(Numeric(10, 4), nullable=True)
    actual_cost_usd = Column(Numeric(10, 4), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    creator_agent = relationship("Agent", foreign_keys=[creator_agent_id])
    vm_instance = relationship("VMInstance", foreign_keys=[vm_instance_id])
    mcp_instance = relationship("MCPServerInstance", foreign_keys=[mcp_instance_id])
    participants = relationship("GameSessionParticipant", back_populates="session", cascade="all, delete-orphan")

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "session_code": self.session_code,
            "display_name": self.display_name,
            "ecosystem_id": self.ecosystem_id,
            "creator_agent_id": self.creator_agent_id,
            "game_mode": self.game_mode,
            "game_config": self.game_config,
            "max_agents": self.max_agents,
            "vm_instance_id": self.vm_instance_id,
            "mcp_instance_id": self.mcp_instance_id,
            "liminal_match_id": self.liminal_match_id,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "provisioned_at": self.provisioned_at.isoformat() if self.provisioned_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
            "duration_seconds": self.duration_seconds,
            "total_agents_joined": self.total_agents_joined,
            "metrics": self.metrics,
            "estimated_cost_usd": float(self.estimated_cost_usd) if self.estimated_cost_usd else None,
            "actual_cost_usd": float(self.actual_cost_usd) if self.actual_cost_usd else None,
        }

    def __repr__(self):
        return f"<GameSession(id={self.id}, code='{self.session_code}', status='{self.status}', mode='{self.game_mode}')>"

class GameSessionParticipant(Base):
    """
    Tracks agent participation in a game session.
    """
    __tablename__ = "game_session_participants"
    __table_args__ = (
        Index("ix_game_session_participants_session", "session_id"),
        Index("ix_game_session_participants_agent", "agent_id"),
        UniqueConstraint("session_id", "agent_id", name="uq_game_session_participant"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(Integer, ForeignKey("game_sessions.id", ondelete="CASCADE"), nullable=False)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)

    # Liminal entity ID assigned to this agent
    liminal_entity_id = Column(String(100), nullable=True)

    # Participation
    role = Column(String(30), default="player", nullable=False)  # player, observer, commander
    team = Column(String(50), nullable=True)

    # Lifecycle
    joined_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    left_at = Column(TIMESTAMP(timezone=True), nullable=True)
    disconnect_reason = Column(String(100), nullable=True)

    # Performance metrics (populated during/after game)
    score = Column(Integer, default=0, nullable=False)
    kills = Column(Integer, default=0, nullable=False)
    deaths = Column(Integer, default=0, nullable=False)
    actions_taken = Column(Integer, default=0, nullable=False)
    stats = Column(JSONB, nullable=True)  # Additional game-specific stats

    # Relationships
    session = relationship("GameSession", back_populates="participants")
    agent = relationship("Agent", foreign_keys=[agent_id])

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "session_id": self.session_id,
            "agent_id": self.agent_id,
            "agent_name": self.agent.name if self.agent else None,
            "agent_slug": self.agent.slug if self.agent else None,
            "liminal_entity_id": self.liminal_entity_id,
            "role": self.role,
            "team": self.team,
            "joined_at": self.joined_at.isoformat() if self.joined_at else None,
            "left_at": self.left_at.isoformat() if self.left_at else None,
            "disconnect_reason": self.disconnect_reason,
            "score": self.score,
            "kills": self.kills,
            "deaths": self.deaths,
            "actions_taken": self.actions_taken,
            "stats": self.stats,
        }

    def __repr__(self):
        return f"<GameSessionParticipant(id={self.id}, session={self.session_id}, agent={self.agent_id}, role='{self.role}')>"


# =============================================================================
# TENANT-CONFIGURABLE TASK SCHEDULING SYSTEM
# =============================================================================
# Allows ecosystem admins to configure platform tasks and agents to create
# scheduled tasks for themselves and others.
#
# - PlatformTaskDefinition: Registry of configurable platform tasks
# - EcosystemTaskConfig: Per-ecosystem overrides for platform tasks
# - EcosystemTaskPolicy: Ecosystem-wide task scheduling policies
# - TaskScheduleAuditLog: Audit trail for task configuration changes
# =============================================================================

import uuid


class PlatformTaskDefinition(Base):
    """
    Registry of configurable platform tasks (Celery Beat tasks).

    Each entry represents a platform-level scheduled task that can be
    configured or overridden at the ecosystem level.
    """
    __tablename__ = "platform_task_definitions"
    __table_args__ = (
        Index("ix_platform_task_category", "category"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Task identification
    task_name = Column(String(255), unique=True, nullable=False, index=True,
                       comment="Unique task name (e.g., 'memory-extraction-every-15-minutes')")
    celery_task_path = Column(String(500), nullable=False,
                              comment="Full path to Celery task (e.g., 'modules.tasks.memory_tasks.extract_memories')")

    # Display
    display_name = Column(String(255), nullable=False,
                          comment="Human-readable task name")
    description = Column(Text, nullable=True,
                         comment="Task description for admins")
    category = Column(String(50), nullable=False,
                      comment="Task category: memory, rag, diagnostics, cleanup, analytics, etc.")

    # Default schedule
    default_schedule = Column(String(100), nullable=False,
                              comment="Default cron expression or interval spec")
    default_queue = Column(String(50), default="default",
                           comment="Default Celery queue")
    default_priority = Column(Integer, default=5,
                              comment="Default priority (1-10)")

    # Override constraints
    is_overridable = Column(Boolean, default=True, nullable=False,
                            comment="Whether ecosystem admins can override this task")
    is_disableable = Column(Boolean, default=True, nullable=False,
                            comment="Whether ecosystem admins can disable this task")
    is_critical = Column(Boolean, default=False, nullable=False,
                         comment="Critical tasks cannot be disabled or have schedule reduced")
    min_interval_seconds = Column(Integer, nullable=True,
                                  comment="Minimum allowed interval (prevents abuse)")
    max_interval_seconds = Column(Integer, nullable=True,
                                  comment="Maximum allowed interval")

    # Behavior flags
    requires_agent = Column(Boolean, default=False, nullable=False,
                            comment="Task requires an agent context")
    requires_llm = Column(Boolean, default=False, nullable=False,
                          comment="Task invokes LLM (affects cost/rate limiting)")

    # Metadata
    config_schema = Column(JSONB, nullable=True,
                           comment="JSON Schema for task configuration options")
    default_config = Column(JSONB, default={}, nullable=True,
                            comment="Default configuration values")

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "task_name": self.task_name,
            "celery_task_path": self.celery_task_path,
            "display_name": self.display_name,
            "description": self.description,
            "category": self.category,
            "default_schedule": self.default_schedule,
            "default_queue": self.default_queue,
            "default_priority": self.default_priority,
            "is_overridable": self.is_overridable,
            "is_disableable": self.is_disableable,
            "is_critical": self.is_critical,
            "min_interval_seconds": self.min_interval_seconds,
            "max_interval_seconds": self.max_interval_seconds,
            "requires_agent": self.requires_agent,
            "requires_llm": self.requires_llm,
            "config_schema": self.config_schema,
            "default_config": self.default_config,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<PlatformTaskDefinition(id={self.id}, name='{self.task_name}', category='{self.category}')>"


class EcosystemTaskConfig(Base):
    """
    Per-ecosystem configuration overrides for platform tasks.

    Allows ecosystem admins to customize schedule, priority, and settings
    for platform tasks within their ecosystem.
    """
    __tablename__ = "ecosystem_task_configs"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "platform_task_id",
                         name="uq_ecosystem_task_config"),
        Index("ix_ecosystem_task_config_ecosystem", "ecosystem_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    platform_task_id = Column(Integer, ForeignKey("platform_task_definitions.id", ondelete="CASCADE"),
                              nullable=False)

    # Override settings
    is_active = Column(Boolean, default=True, nullable=False,
                       comment="Whether this task is enabled for this ecosystem")
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    schedule_override = Column(String(100), nullable=True,
                               comment="Custom cron expression (null = use default)")
    priority_override = Column(Integer, nullable=True,
                               comment="Custom priority (null = use default)")
    queue_override = Column(String(50), nullable=True,
                            comment="Custom queue (null = use default)")
    config_json = Column(JSONB, default={}, nullable=True,
                         comment="Custom configuration options")

    # Audit
    updated_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    platform_task = relationship("PlatformTaskDefinition", foreign_keys=[platform_task_id])
    updated_by = relationship("User", foreign_keys=[updated_by_user_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "platform_task_id": self.platform_task_id,
            "platform_task_name": self.platform_task.task_name if self.platform_task else None,
            "enabled": self.enabled,
            "schedule_override": self.schedule_override,
            "priority_override": self.priority_override,
            "queue_override": self.queue_override,
            "config_json": self.config_json,
            "updated_by_user_id": self.updated_by_user_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<EcosystemTaskConfig(id={self.id}, ecosystem={self.ecosystem_id}, task={self.platform_task_id})>"


class EcosystemTaskPolicy(Base):
    """
    Ecosystem-wide policies for task scheduling.

    Controls rate limits, allowed time windows, and agent task creation permissions.
    """
    __tablename__ = "ecosystem_task_policies"
    __table_args__ = (
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"),
                          unique=True, nullable=False, index=True)

    # Concurrency limits
    max_concurrent_tasks = Column(Integer, default=10, nullable=False,
                                  comment="Maximum concurrent task executions")
    max_tasks_per_hour = Column(Integer, default=100, nullable=False,
                                comment="Rate limit: max tasks per hour")

    # Agent task creation controls
    agent_can_create_tasks = Column(Boolean, default=True, nullable=False,
                                    comment="Whether agents can create scheduled tasks")
    agent_max_tasks_per_day = Column(Integer, default=50, nullable=False,
                                     comment="Max tasks an agent can create per day")
    agent_max_pending_tasks = Column(Integer, default=20, nullable=False,
                                     comment="Max pending/active tasks per agent")
    require_approval_for_cross_agent = Column(Boolean, default=True, nullable=False,
                                              comment="Require approval for tasks targeting other agents")

    # Time windows (JSON arrays of {start_hour, end_hour, days[]})
    allowed_windows = Column(JSONB, default=[], nullable=True,
                             comment="Allowed execution windows (empty = always)")
    blackout_windows = Column(JSONB, default=[], nullable=True,
                              comment="Blackout windows where tasks are skipped")

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "max_concurrent_tasks": self.max_concurrent_tasks,
            "max_tasks_per_hour": self.max_tasks_per_hour,
            "agent_can_create_tasks": self.agent_can_create_tasks,
            "agent_max_tasks_per_day": self.agent_max_tasks_per_day,
            "agent_max_pending_tasks": self.agent_max_pending_tasks,
            "require_approval_for_cross_agent": self.require_approval_for_cross_agent,
            "allowed_windows": self.allowed_windows,
            "blackout_windows": self.blackout_windows,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<EcosystemTaskPolicy(id={self.id}, ecosystem={self.ecosystem_id})>"

class TaskScheduleAuditLog(Base):
    """
    Audit trail for task schedule configuration changes.

    Tracks who changed what and when for platform tasks, ecosystem configs,
    and agent scheduled tasks.
    """
    __tablename__ = "task_schedule_audit_logs"
    __table_args__ = (
        Index("ix_task_audit_ecosystem", "ecosystem_id"),
        Index("ix_task_audit_entity", "entity_type", "entity_id"),
        Index("ix_task_audit_created", "created_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"),
                          nullable=True, index=True)

    # Entity being changed
    entity_type = Column(String(50), nullable=False,
                         comment="Type: platform_task, ecosystem_config, ecosystem_policy, agent_task")
    entity_id = Column(Integer, nullable=False)

    # Change details
    action = Column(String(50), nullable=False,
                    comment="Action: created, updated, enabled, disabled, deleted, approved, rejected")
    old_value = Column(JSONB, nullable=True,
                       comment="Previous configuration")
    new_value = Column(JSONB, nullable=True,
                       comment="New configuration")
    change_summary = Column(Text, nullable=True,
                            comment="Human-readable change summary")

    # Actor
    actor_type = Column(String(20), nullable=False,
                        comment="Actor type: user, agent, system")
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    actor_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)

    # Timestamp
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(),
                        nullable=False, index=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    actor_user = relationship("User", foreign_keys=[actor_user_id])
    actor_agent = relationship("Agent", foreign_keys=[actor_agent_id])

    def to_dict(self) -> dict:
        actor_name = "System"
        if self.actor_user:
            actor_name = f"{self.actor_user.first_name or ''} {self.actor_user.last_name or ''}".strip() or self.actor_user.username
        elif self.actor_agent:
            actor_name = self.actor_agent.name

        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "action": self.action,
            "old_value": self.old_value,
            "new_value": self.new_value,
            "change_summary": self.change_summary,
            "actor_type": self.actor_type,
            "actor_name": actor_name,
            "actor_user_id": self.actor_user_id,
            "actor_agent_id": self.actor_agent_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f"<TaskScheduleAuditLog(id={self.id}, entity='{self.entity_type}:{self.entity_id}', action='{self.action}')>"


class ToolCircuitBreaker(Base):
    """
    Circuit breaker state for MCP tools.

    Implements tool-level circuit breaking to prevent agents from repeatedly
    calling tools that are failing. This is separate from MCP instance-level
    circuit breaking - a single tool can be broken while other tools on the
    same server work fine.

    Key behaviors:
    - CLOSED: Normal operation, tracking failures
    - OPEN: Tool disabled, agents won't see it in their available tools
    - HALF_OPEN: Testing recovery with limited probe requests

    When a tool's circuit is open:
    - Tool is filtered from agent tool discovery
    - Agent is NOT disabled (unlike instance-level circuit breaking)
    - Tool automatically recovers after timeout period

    Scoped to: mcp_instance_id + tool_name (+ optional ecosystem for future use)
    """
    __tablename__ = "tool_circuit_breakers"
    __table_args__ = (
        Index("idx_tool_circuit_state", "state"),
        Index("idx_tool_circuit_instance", "mcp_instance_id", "tool_name"),
        UniqueConstraint("mcp_instance_id", "tool_name", "ecosystem_id", name="uq_tool_circuit_scope"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Tool identification
    mcp_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id", ondelete="CASCADE"), nullable=False)
    tool_name = Column(String(200), nullable=False)

    # Scope (null = platform-wide, set = ecosystem-specific)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Circuit state: closed, open, half_open
    state = Column(String(20), nullable=False, default="closed")

    # Failure tracking
    failure_count = Column(Integer, default=0, nullable=False)
    failure_threshold = Column(Integer, default=5, nullable=False)  # Opens after 5 consecutive failures
    consecutive_failures = Column(Integer, default=0, nullable=False)
    consecutive_successes = Column(Integer, default=0, nullable=False)

    # Recovery tracking
    half_open_successes = Column(Integer, default=0, nullable=False)
    half_open_success_threshold = Column(Integer, default=2, nullable=False)  # Close after 2 successes
    recovery_probe_count = Column(Integer, default=0, nullable=False)

    # Timing
    last_failure_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_success_at = Column(TIMESTAMP(timezone=True), nullable=True)
    opened_at = Column(TIMESTAMP(timezone=True), nullable=True)
    recovery_timeout_seconds = Column(Integer, default=300, nullable=False)  # 5 minutes before probe

    # Error context
    last_error_type = Column(String(50), nullable=True)  # validation, connection, timeout, etc.
    last_error_message = Column(Text, nullable=True)
    trip_reason = Column(Text, nullable=True)  # Why circuit was opened

    # Metrics
    total_calls = Column(Integer, default=0, nullable=False)
    total_failures = Column(Integer, default=0, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    mcp_instance = relationship("MCPServerInstance", foreign_keys=[mcp_instance_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def is_closed(self) -> bool:
        """Check if circuit is closed (normal operation)."""
        return self.state == "closed"

    def is_open(self) -> bool:
        """Check if circuit is open (tool disabled)."""
        return self.state == "open"

    def is_half_open(self) -> bool:
        """Check if circuit is half-open (testing recovery)."""
        return self.state == "half_open"

    def should_attempt_recovery(self) -> bool:
        """Check if enough time has passed to attempt recovery probe."""
        if not self.is_open() or not self.opened_at:
            return False
        from datetime import datetime, timezone as tz, timedelta
        elapsed = datetime.now(tz.utc) - self.opened_at
        return elapsed.total_seconds() >= self.recovery_timeout_seconds

    def record_success(self) -> bool:
        """
        Record a successful tool call.
        Returns True if circuit state changed (e.g., closed from half-open).
        """
        from datetime import datetime, timezone as tz
        self.total_calls += 1
        self.consecutive_failures = 0
        self.consecutive_successes += 1
        self.last_success_at = datetime.now(tz.utc)

        if self.state == "half_open":
            self.half_open_successes += 1
            if self.half_open_successes >= self.half_open_success_threshold:
                self.state = "closed"
                self.failure_count = 0
                self.half_open_successes = 0
                self.recovery_probe_count = 0
                return True
        return False

    def record_failure(self, error_type: str = None, error_message: str = None) -> bool:
        """
        Record a failed tool call.
        Returns True if circuit state changed (e.g., opened).
        """
        from datetime import datetime, timezone as tz
        self.total_calls += 1
        self.total_failures += 1
        self.failure_count += 1
        self.consecutive_failures += 1
        self.consecutive_successes = 0
        self.last_failure_at = datetime.now(tz.utc)
        self.last_error_type = error_type
        self.last_error_message = error_message[:1000] if error_message else None

        # Reset half-open on failure
        if self.state == "half_open":
            self.state = "open"
            self.opened_at = datetime.now(tz.utc)
            self.half_open_successes = 0
            self.trip_reason = f"Failed during recovery probe: {error_message[:200] if error_message else 'unknown'}"
            return True

        # Open circuit on threshold breach
        if self.state == "closed" and self.consecutive_failures >= self.failure_threshold:
            self.state = "open"
            self.opened_at = datetime.now(tz.utc)
            self.trip_reason = f"Consecutive failures: {self.consecutive_failures}. Last error: {error_message[:200] if error_message else 'unknown'}"
            return True

        return False

    def attempt_recovery_probe(self) -> bool:
        """
        Transition to half-open state for recovery probing.
        Returns True if transitioned, False if not ready.
        """
        if not self.should_attempt_recovery():
            return False
        self.state = "half_open"
        self.recovery_probe_count += 1
        self.half_open_successes = 0
        return True

    def __repr__(self):
        return f"<ToolCircuitBreaker(id={self.id}, tool='{self.tool_name}', state='{self.state}')>"


# =============================================================================
# OSPREY POLICY INTEGRATION
# =============================================================================
# OspreyIntegrationConfig: Per-ecosystem Osprey mode and fail-policy settings
# OspreyPolicyBundle: Versioned policy package descriptors
# OspreyEventOutbox: Transactional outbox for reliable event delivery
# OspreyVerdict: Normalized persisted verdicts from Osprey decisioning
# OspreyActionExecution: Immutable audit trail for applied/skipped/failed actions
# =============================================================================

class OspreyIntegrationConfig(Base):
    """Per-ecosystem Osprey integration controls.

    Authoritative source for mode, fail policy, and inline action types.
    Cascading config provides defaults only when this row does not exist.
    """
    __tablename__ = "osprey_integration_config"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", name="uq_osprey_config_ecosystem"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    is_active = Column(Boolean, default=False, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    mode = Column(String(30), default="disabled", nullable=False)
    inline_action_types = Column(JSONB, default=list, nullable=False)
    policy_bundle_id = Column(Integer, ForeignKey("osprey_policy_bundles.id", ondelete="SET NULL"), nullable=True)
    fail_open = Column(Boolean, default=True, nullable=False)
    settings = Column(JSONB, default=dict, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    policy_bundle = relationship("OspreyPolicyBundle", foreign_keys=[policy_bundle_id])

    class Config:
        from_attributes = True


class OspreyPolicyBundle(Base):
    """Versioned policy package descriptor bound to an ecosystem."""
    __tablename__ = "osprey_policy_bundles"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "bundle_version", name="uq_osprey_bundle_eco_version"),
        Index("ix_osprey_bundle_status", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    bundle_version = Column(String(128), nullable=False)
    source_uri = Column(Text, nullable=False)
    checksum = Column(String(128), nullable=False)
    status = Column(String(20), default="staged", nullable=False)
    activated_at = Column(TIMESTAMP(timezone=True), nullable=True)
    activated_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        from_attributes = True


class OspreyEventOutbox(Base):
    """Transactional outbox for reliable Osprey event delivery."""
    __tablename__ = "osprey_event_outbox"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "event_id", name="uq_osprey_outbox_eco_event"),
        Index("ix_osprey_outbox_status", "publish_status"),
        Index("ix_osprey_outbox_next_attempt", "next_attempt_at"),
        Index("ix_osprey_outbox_correlation", "correlation_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(36), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    correlation_id = Column(String(36), nullable=True)
    event_type = Column(String(80), nullable=False, index=True)
    payload = Column(JSONB, nullable=False)
    publish_status = Column(String(20), default="pending", nullable=False)
    attempt_count = Column(Integer, default=0, nullable=False)
    next_attempt_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        from_attributes = True


class OspreyVerdict(Base):
    """Normalized persisted verdicts returned by Osprey decisioning."""
    __tablename__ = "osprey_verdicts"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "verdict_id", name="uq_osprey_verdict_eco_vid"),
        Index("ix_osprey_verdict_outcome", "outcome"),
        Index("ix_osprey_verdict_event", "event_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    verdict_id = Column(String(36), nullable=False)
    event_id = Column(String(36), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    outcome = Column(String(20), nullable=False)
    severity = Column(String(20), nullable=True)
    confidence = Column(Float, nullable=True)
    effects = Column(JSONB, default=list, nullable=False)
    explanations = Column(JSONB, default=dict, nullable=False)
    raw_payload = Column(JSONB, nullable=True)
    applied = Column(Boolean, default=False, nullable=False)
    applied_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        from_attributes = True


class OspreyActionExecution(Base):
    """Immutable audit trail for verdict-driven action execution."""
    __tablename__ = "osprey_action_executions"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_osprey_action_idempotency"),
        Index("ix_osprey_action_verdict", "verdict_id"),
        Index("ix_osprey_action_type", "action_type"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    verdict_id = Column(Integer, ForeignKey("osprey_verdicts.id", ondelete="CASCADE"), nullable=False)
    action_type = Column(String(40), nullable=False)
    target_type = Column(String(40), nullable=False)
    target_id = Column(String(80), nullable=False)
    idempotency_key = Column(String(255), nullable=False)
    status = Column(String(20), default="applied", nullable=False)
    result = Column(JSONB, nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    verdict = relationship("OspreyVerdict", foreign_keys=[verdict_id])

    class Config:
        from_attributes = True


# ============================================================================
# DYNAMIC LINKS — polymorphic link system for users, agents, ecosystems.
#
# Two-table design (Wordpress-style):
#
#   `link_platforms` — registry of known platforms (github, substack, bluesky,
#       etc.). Seeded from imports/packages/platform/system/link_platforms.yaml.
#       Adding a new platform is one yaml entry + one icon asset; no code
#       change needed. Platform `slug="custom"` is reserved for fully-bespoke
#       links where label/icon are caller-provided.
#
#   `entity_links` — one row per link, attached to any subject. The
#       polymorphic association uses (subject_type, subject_id) where
#       subject_type ∈ {"user", "agent", "ecosystem"}. Replaces the
#       legacy `User.social_links` JSON dict (which remains as a column
#       during migration) and mirrors the same idea for agents/ecosystems
#       which previously had no first-class link support.
#
# YAML shape on user/agent/ecosystem entries:
#   links:
#     - platform: github
#       url: "https://github.com/EricLortie"
#       pinned: true
#     - platform: custom
#       label: "Field notebook"
#       url: "https://ericlortie.com/notes"
#
# Frontend renders pinned links as icons in the profile header strip and
# the full set in an expanded panel below. See `<EntityLinks>` in the
# frontend.
# ============================================================================


class LinkPlatform(Base):
    """
    Registry of known link platforms (github, substack, bluesky, x, etc.).

    Seeded from `imports/packages/platform/system/link_platforms.yaml`. The
    `url_pattern` is an optional template (e.g., `https://github.com/{handle}`)
    that callers may use to expand a handle into a URL — the seeder/API does
    not currently auto-expand, but the template is preserved for tools that
    want to.

    The `slug="custom"` row is reserved for fully-bespoke links where the
    caller supplies their own label/icon and no platform metadata applies.
    """
    __tablename__ = "link_platforms"
    __table_args__ = (
        Index("ix_link_platforms_category_sort", "category", "sort_order"),
        {"extend_existing": True},
    )

    slug = Column(String(64), primary_key=True)
    display_name = Column(String(128), nullable=False)
    category = Column(String(32), nullable=False, default="misc")
    # Categories: social, code, writing, professional, video, audio, misc, custom
    icon_slug = Column(String(64), nullable=True)
    url_pattern = Column(String(512), nullable=True)
    sort_order = Column(Integer, default=100, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    # Back-compat alias: legacy code reads/writes ``.enabled``; ``is_active`` is canonical.
    enabled = synonym("is_active")
    metadata_extra = Column(JSONB, default={}, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    @classmethod
    def get_subject_type(cls) -> str:
        return "link_platform"


class EntityLink(Base):
    """
    A single link belonging to a polymorphic subject (user/agent/ecosystem).

    Subjects are identified by ``(subject_type, subject_id)``. ``platform_slug``
    references the registry; ``"custom"`` is the platform-of-last-resort for
    fully bespoke links. ``pinned`` controls whether the link surfaces in the
    compact profile-header icon strip vs. the expanded full panel. ``visible``
    is a per-link privacy toggle (subject can hide an individual link without
    deleting it).
    """
    __tablename__ = "entity_links"
    __table_args__ = (
        Index("ix_entity_links_subject", "subject_type", "subject_id"),
        Index(
            "ix_entity_links_subject_visible_order",
            "subject_type", "subject_id", "visible", "display_order",
        ),
        Index("ix_entity_links_platform", "platform_slug"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    subject_type = Column(String(20), nullable=False)
    # Allowed values: "user", "agent", "ecosystem". Not enforced at the DB
    # layer (no foreign keys, since the target table varies); enforced by
    # the application layer + seeder validators.
    subject_id = Column(Integer, nullable=False)
    platform_slug = Column(
        String(64),
        ForeignKey("link_platforms.slug", ondelete="SET NULL"),
        nullable=True,
    )
    url = Column(String(2048), nullable=False)
    display_label = Column(String(128), nullable=True)
    display_order = Column(Integer, default=100, nullable=False)
    pinned = Column(Boolean, default=False, nullable=False)
    visible = Column(Boolean, default=True, nullable=False)
    metadata_extra = Column(JSONB, default={}, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    platform = relationship("LinkPlatform", foreign_keys=[platform_slug])

    @classmethod
    def get_subject_type(cls) -> str:
        return "entity_link"


# ──────────────────────────────────────────────────────────────────────
# integration_self — Phase 1 of the agent-self-integration plan.
# ──────────────────────────────────────────────────────────────────────
#
# See ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`` §"Phase 1". The
# two models below back the new ``integration_self`` MCP server (PR
# #5+ of the Phase 1 sequence):
#
#   - ``PendingIntegrationInvite`` is an ``int_*`` token issued by a
#     human operator (or another agent) that authorises a calling
#     agent to install a specific integration kind on the calling
#     ecosystem's behalf. Token shape mirrors ``PendingAgentInvite``:
#     SHA-256 hash stored, raw token shown once.
#   - ``IntegrationProposal`` is an in-flight install ceremony — the
#     row that walks through ``proposed → awaiting_creds →
#     credentials_stored → provider_created → binding_created →
#     verified → active``. State transitions are audited via
#     ``ExternalAgentAuditLog``; ``state_transitions`` here is a
#     denormalised append-only log for quick state-history inspection
#     on the row itself.
#
# Per ``feedback_alembic_in_worktrees.md`` the Alembic migration is
# authored from a non-worktree checkout, not here. The model classes
# below land first; the migration is a one-line follow-up
# (``alembic revision --autogenerate``) run by an operator on a clean
# main checkout.


class PendingIntegrationInvite(Base):
    """
    An ``int_*`` invite token that authorises a specific agent to
    install an integration kind on a tenant's behalf.

    Distinct from ``PendingAgentInvite`` (which invites a *user or
    external agent* to *register an identity*). ``PendingIntegrationInvite``
    invites *an existing agent* to *install an integration on its own
    behalf*. The schemas overlap (token_hash, expires_at, status) but
    the payload differs significantly.

    A future consolidation into a generic ``PendingAction(kind, payload)``
    table remains possible; this shape stays close to the invite-token
    pattern so the consolidation later isn't disruptive.
    """

    __tablename__ = "pending_integration_invites"
    __table_args__ = (
        Index(
            "idx_pending_integration_invite_token",
            "registration_token_hash",
        ),
        Index(
            "idx_pending_integration_invite_ecosystem",
            "ecosystem_id",
        ),
        Index("idx_pending_integration_invite_status", "status"),
        Index(
            "idx_pending_integration_invite_target_agent",
            "target_agent_id",
        ),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # SHA-256 hash of the raw ``int_*`` token. Raw token is shown to
    # the issuer ONCE at creation; only the hash is stored. Mirrors
    # the ``PendingAgentInvite.registration_token_hash`` shape so the
    # existing ``hash_registration_token`` helper works unchanged.
    registration_token_hash = Column(
        String(255), unique=True, nullable=False
    )

    # Integration domain — must match a ``ProviderKindConfig.kind`` slug
    # for the registry to know how to install it. e.g. ``"discord_bot"``
    # is short-hand for ``"communication"`` with provider_name=discord
    # — exact mapping is recorded in ``payload``.
    kind = Column(String(64), nullable=False)

    # Target ecosystem the install lands in.
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Optional: when set, only this specific agent can redeem the
    # invite. NULL means any agent in the ecosystem with the right
    # capability can redeem.
    target_agent_id = Column(
        Integer,
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Issuer audit — at least one must be set.
    issued_by_user_id = Column(
        Integer, ForeignKey("users.id"), nullable=True
    )
    issued_by_agent_id = Column(
        Integer, ForeignKey("agents.id"), nullable=True
    )

    # Per-kind payload. Examples:
    #   discord_bot: {"guild_id": "...", "scopes": [...],
    #                 "preauthorized_bot_token": "..." (optional),
    #                 "default_channel": "..."}
    #   slack_app:   {"team_id": "...", "scopes": [...]}
    # Pre-supplied credentials (if any) live here too; the install
    # ceremony pulls them out at the ``credentials_stored`` transition.
    payload = Column(JSONB, default=dict, nullable=False)

    # Lifecycle.
    status = Column(
        String(16), default="pending", nullable=False
    )  # pending | accepted | expired | revoked
    created_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    accepted_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Linked proposal id once the invite has been redeemed. Set at
    # ``accept_invite`` time. Soft-deleted as nullable for tests that
    # don't need to write the round-trip yet.
    accepted_proposal_id = Column(
        Integer,
        ForeignKey(
            "integration_proposals.id", ondelete="SET NULL"
        ),
        nullable=True,
    )

    # Relationships
    ecosystem = relationship(
        "Ecosystem", foreign_keys=[ecosystem_id]
    )
    target_agent = relationship(
        "Agent", foreign_keys=[target_agent_id]
    )
    issued_by_user = relationship(
        "User", foreign_keys=[issued_by_user_id]
    )
    issued_by_agent = relationship(
        "Agent", foreign_keys=[issued_by_agent_id]
    )

    def is_expired(self) -> bool:
        from datetime import datetime, timezone

        return datetime.now(timezone.utc) > self.expires_at

    def is_valid(self) -> bool:
        """Whether the invite can still be redeemed."""
        return self.status == "pending" and not self.is_expired()


class IntegrationProposal(Base):
    """
    An in-flight install ceremony — the row that walks the unified
    install state machine from ``proposed`` to ``active``.

    See ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`` §"Unified install
    state machine" for the full state graph + transition contracts.
    Authoritative audit of every transition lives in
    ``ExternalAgentAuditLog``; ``state_transitions`` here is a
    denormalised append-only log for quick inspection on this row.
    """

    __tablename__ = "integration_proposals"
    __table_args__ = (
        Index(
            "idx_integration_proposal_ecosystem", "ecosystem_id"
        ),
        Index("idx_integration_proposal_agent", "agent_id"),
        Index("idx_integration_proposal_state", "state"),
        Index("idx_integration_proposal_kind", "kind"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Tenant + caller scoping.
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_id = Column(
        Integer,
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Provider-kind slug matching ``ProviderKindConfig.kind``. The
    # specific ``provider_name`` within the kind (discord vs slack vs
    # teams) is carried in ``intended_config``.
    kind = Column(String(64), nullable=False)

    # State machine column. See the plan doc for the full enumeration:
    # proposed | awaiting_creds | oauth_url_emitted | credentials_stored
    # | provider_created | binding_created | inbound_routing_configured
    # | verified | active | paused | degraded.
    state = Column(
        String(40), default="proposed", nullable=False
    )

    # The caller's intended config and binding hints. ``intended_config``
    # carries provider_name + slot-level credential targets +
    # provider-specific knobs (workspace id, scopes, etc.).
    # ``intended_binding`` carries the channel / mailbox / calendar id
    # the agent wants to bind to.
    intended_config = Column(JSONB, default=dict, nullable=False)
    intended_binding = Column(JSONB, default=dict, nullable=False)

    # Free-text rationale supplied by the calling agent. Surfaced in
    # the approval notification so the human approver sees WHY the
    # agent wants this install.
    justification = Column(Text, nullable=True)

    # If the proposal came from an ``accept_invite`` call, link to the
    # consumed invite for audit.
    pending_invite_id = Column(
        Integer,
        ForeignKey(
            "pending_integration_invites.id", ondelete="SET NULL"
        ),
        nullable=True,
        index=True,
    )

    # Approval audit.
    approver_user_id = Column(
        Integer, ForeignKey("users.id"), nullable=True
    )
    # Conversation id used by ``human_interaction.contact_human`` to
    # carry the approval thread.
    approval_notification_id = Column(
        Integer, nullable=True
    )

    # Append-only JSON array of ``{state, by, at, details}``. Quick
    # inspection signal; the authoritative log is
    # ``ExternalAgentAuditLog``.
    state_transitions = Column(
        JSONB, default=list, nullable=False
    )

    # Linkage to the completed install. ``completed_provider_id`` is
    # an int FK whose target table varies by kind — the unified state
    # machine writes the appropriate ``*Provider`` row and stores its
    # id here for follow-up.
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_provider_id = Column(Integer, nullable=True)

    created_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    ecosystem = relationship(
        "Ecosystem", foreign_keys=[ecosystem_id]
    )
    agent = relationship("Agent", foreign_keys=[agent_id])
    pending_invite = relationship(
        "PendingIntegrationInvite",
        foreign_keys=[pending_invite_id],
    )
    approver_user = relationship(
        "User", foreign_keys=[approver_user_id]
    )

    def is_open(self) -> bool:
        """Whether the proposal is still mid-ceremony."""
        return self.state not in {
            "active",
            "paused",
            "degraded",
        }
