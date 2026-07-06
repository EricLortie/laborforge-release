# modules/constants.py
"""
Centralized constants for LaborForge.

This module provides system-wide constants and helper functions.
"""

import logging
from enum import Enum
from typing import Optional, Set, TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session
    from modules.models import Ecosystem

logger = logging.getLogger(__name__)


# =============================================================================
# RESERVED ECOSYSTEM SLUGS (Subdomain-based Multi-Tenancy)
# =============================================================================
# These slugs are reserved and cannot be used for tenant ecosystems.
# They are used for infrastructure, auth, platform features, or would conflict
# with the subdomain routing system.

RESERVED_ECOSYSTEM_SLUGS: Set[str] = {
    # Infrastructure subdomains
    "api", "www", "app", "static", "assets", "cdn", "mail", "ftp", "ns", "ns1", "ns2",
    # Authentication subdomains
    "login", "logout", "register", "auth", "oauth", "sso", "signin", "signup",
    # Platform feature subdomains
    "discover", "explore", "search", "settings", "profile", "support", "help", "docs",
    "status", "dashboard", "console", "portal", "beta", "staging", "dev", "test",
    # Legal and policy
    "legal", "privacy", "terms", "tos", "security", "compliance", "dmca",
    # Platform identity (reserved for platform ecosystems)
    "laborforge", "labor-forge", "admin", "brand", "social", "platform", "system",
    # Common/reserved names
    "root", "null", "undefined", "default", "new", "create", "edit", "delete",
    "public", "private", "internal", "external",
    # Potential future features
    "ai", "agents", "agent", "chat", "voice", "video", "live", "stream",
    "marketplace", "store", "shop", "billing", "payments", "enterprise",
    "community", "forum", "blog", "news", "events", "calendar",
}


def is_reserved_ecosystem_slug(slug: str) -> bool:
    """
    Check if an ecosystem slug is reserved and cannot be used.

    Args:
        slug: The ecosystem slug to check

    Returns:
        True if the slug is reserved, False otherwise
    """
    return slug.lower() in RESERVED_ECOSYSTEM_SLUGS


# =============================================================================
# PLATFORM ECOSYSTEM TYPES
# =============================================================================

class PlatformEcosystemType(str, Enum):
    """
    Types of platform ecosystems in LaborForge.

    Each type serves a distinct platform function:
    - ADMIN: Governance, operations, escalations, quality assurance
    - BRAND: External relations, marketing, partnerships, public narrative
    - SOCIAL: Public spaces, social interactions, community features

    In some deployments, multiple types may map to the same ecosystem.
    Configuration is stored in admin ecosystem settings under 'platform_ecosystems'.
    """
    ADMIN = "admin"
    BRAND = "brand"
    SOCIAL = "social"


# Backwards compatibility alias
SystemEcosystemType = PlatformEcosystemType


# =============================================================================
# ADMIN ECOSYSTEM CONFIGURATION (Legacy - for backward compatibility)
# =============================================================================

# The admin ecosystem is always ID 1 and slug 'admin'
# This is enforced by the seeding order in yaml_seeder.py
ADMIN_ECOSYSTEM_ID: int = 1
ADMIN_ECOSYSTEM_SLUG: str = "admin"

# Admin agent configuration
ADMIN_AGENT_SLUG: str = "admin"

# =============================================================================
# SYSTEM USER CONFIGURATION
# =============================================================================

# The system user is always ID 1 - used for automated/scheduled operations
# This is enforced by the seeding order (first user created during setup)
SYSTEM_USER_ID: int = 1


def get_system_user(db: "Session") -> Optional["User"]:
    """
    Get the system user from the database.

    The system user (ID 1) is used for automated operations like scheduled tasks,
    workflows, and background jobs where a user context is required.

    Args:
        db: SQLAlchemy database session

    Returns:
        The system User object, or None if not found
    """
    from modules.models import User

    return db.query(User).filter(User.id == SYSTEM_USER_ID).first()


def get_system_user_or_raise(db: "Session") -> "User":
    """
    Get the system user from the database, raising an error if not found.

    Use this when the system user is required and operations should fail
    if it doesn't exist.

    Args:
        db: SQLAlchemy database session

    Returns:
        The system User object

    Raises:
        RuntimeError: If the system user doesn't exist
    """
    user = get_system_user(db)
    if not user:
        raise RuntimeError(
            f"System user (id={SYSTEM_USER_ID}) not found. "
            "Ensure the database is properly seeded with a system user."
        )
    return user


def is_admin_ecosystem(ecosystem_id: Optional[int] = None, ecosystem_slug: Optional[str] = None) -> bool:
    """
    Check if the given ecosystem is the admin ecosystem.
    
    Can check by ID, slug, or both. At least one must be provided.
    Returns True if the ecosystem matches the admin ecosystem.
    
    Args:
        ecosystem_id: Ecosystem ID to check
        ecosystem_slug: Ecosystem slug to check
        
    Returns:
        True if this is the admin ecosystem
        
    Examples:
        >>> is_admin_ecosystem(ecosystem_id=1)
        True
        >>> is_admin_ecosystem(ecosystem_slug='admin')
        True
        >>> is_admin_ecosystem(ecosystem_id=2)
        False
    """
    if ecosystem_id is not None and ecosystem_id == ADMIN_ECOSYSTEM_ID:
        return True
    if ecosystem_slug is not None and ecosystem_slug == ADMIN_ECOSYSTEM_SLUG:
        return True
    return False


def is_admin_cascade_agent(db: "Session", agent_id: Optional[int]) -> bool:
    """Check whether an agent is an admin-ecosystem system agent.

    Admin-ecosystem system agents (the platform's own operators — Admin
    Agent, Auditor, Orchestrator, Local Coding Agent, etc.) cascade across
    ecosystems for read operations. They need cross-tenant visibility to
    do their jobs: integrity audits, diagnostics, smoke tests, and
    cross-ecosystem coordination. Tenant agents (anything outside the
    admin ecosystem) stay bounded by the standard per-ecosystem guard
    rails.

    Use this to gate cross-ecosystem READ bypasses in MCP tool
    implementations. Writes are a different question and should be
    audited separately.

    Fail-closed: returns False if ``agent_id`` is missing, the agent row
    doesn't exist, the agent is in a non-admin ecosystem, or the agent
    is not flagged as a system agent.
    """
    if agent_id is None:
        return False
    from modules.models import Agent  # late import to avoid circular dependency
    try:
        agent_id_int = int(agent_id)
    except (TypeError, ValueError):
        return False
    agent = db.query(Agent).filter(Agent.id == agent_id_int).first()
    if not agent:
        return False
    return (
        agent.ecosystem_id == ADMIN_ECOSYSTEM_ID
        and bool(agent.is_platform_agent)
    )


def get_admin_ecosystem(db: "Session") -> Optional["Ecosystem"]:
    """
    Get the admin ecosystem from the database.
    
    Uses both ID and slug for robustness - if ID 1 exists but has wrong slug,
    falls back to finding by slug.
    
    Args:
        db: SQLAlchemy database session
        
    Returns:
        The admin Ecosystem object, or None if not found
    """
    from modules.models import Ecosystem
    
    # Primary lookup: by ID (most efficient)
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    
    # Verify it's actually the admin ecosystem
    if ecosystem and ecosystem.slug == ADMIN_ECOSYSTEM_SLUG:
        return ecosystem
    
    # Fallback: search by slug (handles edge cases)
    return db.query(Ecosystem).filter(Ecosystem.slug == ADMIN_ECOSYSTEM_SLUG).first()


def get_admin_agent(db: "Session") -> Optional["Agent"]:
    """
    Get the admin agent from the database.
    
    Args:
        db: SQLAlchemy database session
        
    Returns:
        The admin Agent object, or None if not found
    """
    from modules.models import Agent
    
    return db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == ADMIN_AGENT_SLUG
    ).first()


def require_admin_ecosystem(ecosystem_id: int, action: str = "this action") -> None:
    """
    Raise an exception if not in the admin ecosystem.

    Use this for operations that should only be performed from the admin ecosystem.

    Args:
        ecosystem_id: The current ecosystem ID
        action: Description of the action for error message

    Raises:
        PermissionError: If not in admin ecosystem
    """
    if not is_admin_ecosystem(ecosystem_id=ecosystem_id):
        raise PermissionError(
            f"{action} can only be performed from the admin ecosystem (ID: {ADMIN_ECOSYSTEM_ID})"
        )


# =============================================================================
# PLATFORM ECOSYSTEM HELPERS (Configurable Multi-Type)
# =============================================================================

# Default configuration for platform ecosystems (used when not configured in DB)
# NOTE: Slugs updated for subdomain-based multi-tenancy routing:
# - "laborforge" -> "brand" (avoids laborforge.laborforge.io)
# - "the-lofts" -> "social" (cleaner subdomain: social.laborforge.io)
_DEFAULT_PLATFORM_ECOSYSTEMS = {
    PlatformEcosystemType.ADMIN: "admin",
    PlatformEcosystemType.BRAND: "brand",
    PlatformEcosystemType.SOCIAL: "social",
}

# Backwards compatibility alias
_DEFAULT_SYSTEM_ECOSYSTEMS = _DEFAULT_PLATFORM_ECOSYSTEMS


def get_platform_ecosystem_slug(
    db: "Session",
    ecosystem_type: PlatformEcosystemType,
) -> Optional[str]:
    """
    Get the slug for a platform ecosystem type.

    Configuration is stored in admin ecosystem's settings under 'platform_ecosystems'.
    Falls back to hardcoded defaults if not configured.

    Args:
        db: SQLAlchemy database session
        ecosystem_type: The type of platform ecosystem to look up

    Returns:
        The ecosystem slug, or None if not configured and no default
    """
    from modules.models import Ecosystem

    # Get the admin ecosystem settings
    admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if admin and admin.settings:
        # Check new key first, fall back to legacy key
        platform_ecosystems = admin.settings.get("platform_ecosystems") or admin.settings.get("system_ecosystems", {})
        if ecosystem_type.value in platform_ecosystems:
            return platform_ecosystems[ecosystem_type.value]

    # Fall back to default
    return _DEFAULT_PLATFORM_ECOSYSTEMS.get(ecosystem_type)


# Backwards compatibility alias
get_system_ecosystem_slug = get_platform_ecosystem_slug


def get_platform_ecosystem_id(
    db: "Session",
    ecosystem_type: PlatformEcosystemType,
) -> Optional[int]:
    """
    Get the ID for a platform ecosystem type.

    Configuration is stored in admin ecosystem's settings under 'platform_ecosystems'.
    The config maps ecosystem type to slug, which is then resolved to an ID.

    Args:
        db: SQLAlchemy database session
        ecosystem_type: The type of platform ecosystem to look up

    Returns:
        The ecosystem ID, or None if not found

    Example:
        >>> ecosystem_id = get_platform_ecosystem_id(db, PlatformEcosystemType.BRAND)
        >>> # Returns the ID of the brand ecosystem (e.g., 2 for 'brand')
    """
    slug = get_platform_ecosystem_slug(db, ecosystem_type)
    if not slug:
        return None

    from modules.models import Ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
    return ecosystem.id if ecosystem else None


# Backwards compatibility alias
get_system_ecosystem_id = get_platform_ecosystem_id


def get_platform_ecosystem(
    db: "Session",
    ecosystem_type: PlatformEcosystemType,
) -> Optional["Ecosystem"]:
    """
    Get the ecosystem object for a platform ecosystem type.

    Configuration is stored in admin ecosystem's settings under 'platform_ecosystems'.
    The config maps ecosystem type to slug, which is then resolved to the full object.

    Args:
        db: SQLAlchemy database session
        ecosystem_type: The type of platform ecosystem to look up

    Returns:
        The Ecosystem object, or None if not found

    Example:
        >>> brand_ecosystem = get_platform_ecosystem(db, PlatformEcosystemType.BRAND)
        >>> print(brand_ecosystem.name)  # "LaborForge Brand"
    """
    slug = get_platform_ecosystem_slug(db, ecosystem_type)
    if not slug:
        return None

    from modules.models import Ecosystem
    return db.query(Ecosystem).filter(Ecosystem.slug == slug).first()


# Backwards compatibility alias
get_system_ecosystem = get_platform_ecosystem


def is_platform_ecosystem(
    db: "Session",
    ecosystem_id: Optional[int] = None,
    ecosystem_slug: Optional[str] = None,
) -> bool:
    """
    Check if an ecosystem is one of the configured platform ecosystems.

    Args:
        db: SQLAlchemy database session
        ecosystem_id: Ecosystem ID to check
        ecosystem_slug: Ecosystem slug to check

    Returns:
        True if this is a platform ecosystem (admin, brand, or social)
    """
    if ecosystem_id is None and ecosystem_slug is None:
        return False

    for ecosystem_type in PlatformEcosystemType:
        if ecosystem_id is not None:
            plat_id = get_platform_ecosystem_id(db, ecosystem_type)
            if plat_id == ecosystem_id:
                return True
        if ecosystem_slug is not None:
            plat_slug = get_platform_ecosystem_slug(db, ecosystem_type)
            if plat_slug == ecosystem_slug:
                return True

    return False


# Backwards compatibility alias
is_system_ecosystem = is_platform_ecosystem


def get_platform_ecosystem_type(
    db: "Session",
    ecosystem_id: Optional[int] = None,
    ecosystem_slug: Optional[str] = None,
) -> Optional[PlatformEcosystemType]:
    """
    Get the platform ecosystem type for a given ecosystem.

    Args:
        db: SQLAlchemy database session
        ecosystem_id: Ecosystem ID to check
        ecosystem_slug: Ecosystem slug to check

    Returns:
        The PlatformEcosystemType if this is a platform ecosystem, None otherwise
    """
    if ecosystem_id is None and ecosystem_slug is None:
        return None

    for ecosystem_type in PlatformEcosystemType:
        if ecosystem_id is not None:
            plat_id = get_platform_ecosystem_id(db, ecosystem_type)
            if plat_id == ecosystem_id:
                return ecosystem_type
        if ecosystem_slug is not None:
            plat_slug = get_platform_ecosystem_slug(db, ecosystem_type)
            if plat_slug == ecosystem_slug:
                return ecosystem_type

    return None


# Backwards compatibility alias
get_system_ecosystem_type = get_platform_ecosystem_type


# =============================================================================
# USER ECOSYSTEM MEMBERSHIP ROLES
# =============================================================================

class UserEcosystemRole(str, Enum):
    """
    Roles for user membership within an ecosystem.

    Role hierarchy (highest to lowest privileges):
    - OWNER: Full control, can delete ecosystem
    - ADMIN: Manage users, agents, settings
    - MEMBER: Standard access, can interact with agents
    - VIEWER: Read-only access

    Usage:
        from modules.constants import UserEcosystemRole

        # Check role
        if membership.role == UserEcosystemRole.ADMIN:
            ...

        # Check admin-level access
        if membership.role in UserEcosystemRole.admin_roles():
            ...
    """
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"

    @classmethod
    def admin_roles(cls) -> tuple:
        """Roles with administrative privileges."""
        return (cls.OWNER, cls.ADMIN)

    @classmethod
    def member_roles(cls) -> tuple:
        """Roles with member-level access (can interact)."""
        return (cls.OWNER, cls.ADMIN, cls.MEMBER)

    @classmethod
    def all_roles(cls) -> tuple:
        """All valid roles."""
        return (cls.OWNER, cls.ADMIN, cls.MEMBER, cls.VIEWER)


# =============================================================================
# SYSTEM AGENT CONFIGURATION
# =============================================================================

# System agents that cascade to all ecosystems
SYSTEM_AGENT_SLUGS = [
    "summarizer",
    "robopsychologist",
    # Note: "admin" agent does NOT cascade - it's specific to admin ecosystem
]

# The admin agent slug (does not cascade to other ecosystems)
NON_CASCADING_SYSTEM_AGENTS = ["admin"]


# =============================================================================
# ECOSYSTEM SETTINGS WHITELIST
# =============================================================================

# Settings that can be modified via API
ALLOWED_ECOSYSTEM_SETTINGS = {
    # Model/Provider settings
    "model_config", "default_models", "provider_configs", "capability_models",

    # Memory settings
    "memory", "agent_memory",

    # Voice settings
    "voice_config", "voice_mode",

    # Resource management & rate limits
    # NOTE: these are also listed in SUPERUSER_ONLY_SETTINGS so ordinary
    # ecosystem admins cannot grant themselves unlimited quotas or disable
    # platform abuse protections.  They remain in this whitelist so that
    # superusers can still adjust them through the same endpoints.
    "resource_management", "rate_limits",

    # Feature/Content settings
    "feature_flags", "content_views", "summarization", "rag_capabilities",
    "chunking_config", "ontology", "knowledge_vault", "public_chat", "seo_generation",

    # UI/Branding
    "brand_palette", "style_guide",

    # Processing
    "processing", "response_validation", "http_cache",

    # Agent config
    "agents", "agent_timeline",

    # Operating modes (context-aware default postures: public vs private chat)
    "operating_modes",

    # Reports
    "reports",

    # Federation/Social
    "federation", "social_config", "social",

    # Communications strategy
    "comms_strategy",

    # Page presentation (page-as-data — see docs/architecture/DYNAMIC_PAGES.md)
    # view_mode: "standard" (GameTheme tabbed view) | "landing" (the ecosystem's
    # own settings.landing composition) for its in-app view page.
    "view_mode",
}

# Settings only admins/superusers can READ (security-sensitive)
ADMIN_ONLY_SETTINGS = {
    "platform_ecosystems",
    "activity_control",
    "session_config",
    "circuit_breaker_exempt",
    "vm_provisioning",
}

# Settings only superusers can WRITE (platform-level)
# Tenants cannot modify these because doing so would let them bypass
# platform-wide quotas, rate limits, or security controls.
SUPERUSER_ONLY_SETTINGS = {
    "platform_ecosystems",
    "circuit_breaker_exempt",
    "vm_provisioning",
    # Resource & rate controls — must be platform-managed to prevent
    # tenants from granting themselves unlimited action points or
    # disabling abuse protections.
    "resource_management",
    "rate_limits",
}


# =============================================================================
# FileRecord.lf_kind taxonomy
# =============================================================================
# Canonical list of values that may be written to FileRecord.lf_kind.
# Retention sweeps in modules/tasks/storage_lifecycle_tasks.py and quota
# enforcement in StorageDataService both branch on this value, so any new
# kind must be added here AND the relevant retention/quota rules updated
# (otherwise the kind silently escapes lifecycle management).
#
# Categories:
#   user uploads      — chat_attachment (90d retention), vector_source (forever)
#   profile assets    — avatar (forever, tied to User/Agent)
#   generated content — generated, generated_image, agent_output, report,
#                       authored_document, newsletter
#   platform internals— skill_resource, localized_asset
VALID_LF_KINDS: Set[str] = {
    # User uploads
    "chat_attachment",
    "vector_source",
    # Profile assets
    "avatar",
    "avatar_variant",
    # Branding / visual-identity assets (ecosystem + agent). These exist in
    # storage but were missing from this set, so retention sweeps + quotas
    # skipped 31 FileRecords (integrity: storage.file_record_lf_kind).
    "logo",
    "logo_variant",
    "cover",
    "cover_photo",
    "cover_photo_variant",
    "cover_variant",
    # Generated / authored content
    "generated",
    "generated_image",
    "agent_output",
    "report",
    "authored_document",
    "newsletter",
    # Platform internals
    "skill_resource",
    "localized_asset",
    # Image assets & derived images. image_upload_service writes the
    # caller-supplied image_type straight through as lf_kind (avatars,
    # branding, gallery, thumbnails, hero images, AI-generated images, agent
    # screenshots) and fans the same kind out to every variant FileRecord.
    # These were missing here, so retention/quota + the
    # storage.file_record_lf_kind integrity check treated them as
    # off-taxonomy — the same class the logo/cover entries above fixed
    # earlier. Retention is Content+conversation_id based (see
    # storage_lifecycle_tasks.py), NOT lf_kind based, so recognizing these
    # carries no auto-deletion risk; it only restores quota accounting and
    # clears the integrity FAIL. image_upload_service now also normalizes at
    # write time so a novel image_type can't reopen this gap.
    "gallery",
    "thumbnail",
    "hero_image",
    "agent_screenshot",
    "avatar_self_design",
    "ai_generated",
    # Generic document fallback used by some MCP servers
    "document",
}


def is_valid_lf_kind(value: Optional[str]) -> bool:
    """True if `value` is a recognized FileRecord.lf_kind.

    None, empty string, and unrecognized values all return False.
    """
    return bool(value) and value in VALID_LF_KINDS


def normalize_lf_kind(value: Optional[str], *, default: str = "document") -> str:
    """Coerce an arbitrary, caller-supplied lf_kind to a recognized one.

    Centralizes write-time taxonomy enforcement so an upload path that
    forwards a raw caller value (e.g. image_upload_service passing the
    client's ``image_type``) can't silently persist an off-taxonomy
    FileRecord — the exact failure mode the ``storage.file_record_lf_kind``
    integrity check exists to catch, and that retention/quota then skip.

    - ``None`` / empty / off-taxonomy -> ``default``
    - a recognized value             -> returned unchanged

    ``default`` MUST itself be a valid kind (asserted) so this can never be
    the source of a new off-taxonomy value. Callers that want to surface the
    coercion should compare the result to their input and log it (mirrors
    the content MCP server's ``_normalize_lf_kind``).
    """
    if value and value in VALID_LF_KINDS:
        return value
    if default not in VALID_LF_KINDS:
        raise ValueError(
            f"normalize_lf_kind default {default!r} is not a valid lf_kind"
        )
    return default


