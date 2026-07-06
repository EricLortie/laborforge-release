"""
OAuth Scope Policy Service

Enforces ecosystem-level OAuth scope restrictions.
Implements least-privilege principle by filtering scopes through ecosystem policies.

This is a DETERMINISTIC security control - it operates purely on configuration
without LLM involvement, ensuring consistent enforcement.

Usage:
    from modules.security.oauth_scope_policy import OAuthScopePolicy

    policy = OAuthScopePolicy(db)
    allowed, denied = policy.filter_scopes(
        ecosystem_id=1,
        provider='github',
        requested_scopes=['repo', 'read:user', 'delete_repo']
    )
    # allowed: ['read:user']
    # denied: ['repo', 'delete_repo']
"""

import logging
from dataclasses import dataclass, field
from typing import Dict, Any, List, Optional, Tuple, Set

from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.security.audit_service import SecurityAudit

logger = logging.getLogger(__name__)


# =============================================================================
# DATA CLASSES
# =============================================================================

@dataclass
class ScopeFilterResult:
    """Result of filtering OAuth scopes through policy."""
    allowed_scopes: List[str]
    denied_scopes: List[str]
    restricted: bool  # True if any scopes were denied
    policy_applied: str  # 'ecosystem', 'admin', 'defaults', 'none'
    max_scopes_enforced: bool = False


@dataclass
class ProviderScopePolicy:
    """Scope policy for a specific OAuth provider."""
    allowed_scopes: Set[str] = field(default_factory=set)
    denied_scopes: Set[str] = field(default_factory=set)
    max_scopes: int = 10
    require_explicit_allow: bool = False  # If True, only allowed_scopes are permitted


# =============================================================================
# DEFAULT POLICIES
# =============================================================================

# These are sensible defaults that can be overridden by ecosystem settings
# or the platform-wide oauth_security_defaults.yaml

DEFAULT_DENIED_SCOPES = {
    "github": {
        # Administrative scopes
        "admin:org",
        "admin:repo_hook",
        "admin:org_hook",
        "admin:enterprise",
        "admin:gpg_key",
        "admin:public_key",
        "admin:ssh_signing_key",
        # Destructive scopes
        "delete_repo",
        # Package publishing (potential supply chain risk)
        "write:packages",
        "delete:packages",
        # User administration
        "user:follow",
    },
    "google": {
        # Full write access scopes (prefer readonly versions)
        "https://www.googleapis.com/auth/calendar",
        "https://www.googleapis.com/auth/drive",
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/gmail.compose",
        "https://www.googleapis.com/auth/gmail.modify",
        "https://www.googleapis.com/auth/contacts",
        # Cloud infrastructure (high privilege)
        "https://www.googleapis.com/auth/cloud-platform",
        "https://www.googleapis.com/auth/compute",
    },
    "slack": {
        # Message posting
        "chat:write",
        "chat:write.public",
        "chat:write.customize",
        # File operations
        "files:write",
        # User administration
        "users:write",
        "admin",
        "admin.conversations:write",
        "admin.users:write",
    },
    "microsoft": {
        # Mail send
        "Mail.Send",
        "Mail.ReadWrite",
        # Full file access
        "Files.ReadWrite.All",
        # Directory administration
        "Directory.ReadWrite.All",
        "User.ReadWrite.All",
    },
}

# Safe read-only scopes that are generally allowed
DEFAULT_SAFE_SCOPES = {
    "github": {
        "read:user",
        "user:email",
        "read:org",
        "repo:status",
        "public_repo",
    },
    "google": {
        "https://www.googleapis.com/auth/calendar.readonly",
        "https://www.googleapis.com/auth/drive.readonly",
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/userinfo.email",
        "https://www.googleapis.com/auth/userinfo.profile",
        "openid",
        "profile",
        "email",
    },
    "slack": {
        "channels:read",
        "users:read",
        "users:read.email",
        "team:read",
        "files:read",
        "groups:read",
    },
    "microsoft": {
        "User.Read",
        "Mail.Read",
        "Calendars.Read",
        "Files.Read",
        "openid",
        "profile",
        "email",
        "offline_access",
    },
}


# =============================================================================
# OAUTH SCOPE POLICY
# =============================================================================

class OAuthScopePolicy:
    """
    Enforces ecosystem-level OAuth scope restrictions.

    This policy engine filters OAuth scopes through a hierarchy:
    1. Ecosystem-specific policy (settings.oauth_restrictions.providers.{provider})
    2. Admin ecosystem policy (cascading config)
    3. Platform defaults (oauth_security_defaults.yaml)
    4. Hardcoded defaults (DEFAULT_DENIED_SCOPES)

    Policy configuration in ecosystem.yaml settings:
    ```yaml
    settings:
      oauth_restrictions:
        enabled: true
        default_policy: "restrictive"  # restrictive, permissive
        providers:
          github:
            allowed_scopes:
              - "repo:status"
              - "read:user"
            denied_scopes:
              - "repo"
              - "delete_repo"
            max_scopes: 5
    ```
    """

    def __init__(self, db: Session):
        self.db = db
        self.config_manager = CascadingConfigManager(db)

    def get_provider_policy(
        self,
        ecosystem_id: int,
        provider: str
    ) -> Tuple[ProviderScopePolicy, str]:
        """
        Get OAuth scope policy for a provider.

        Returns:
            Tuple of (ProviderScopePolicy, source) where source indicates
            where the policy came from ('ecosystem', 'admin', 'defaults')
        """
        # Check if OAuth restrictions are enabled
        enabled = self.config_manager.get_setting(
            ecosystem_id,
            "oauth_restrictions.enabled",
            default=True  # Default to enabled for security
        )

        if not enabled:
            return ProviderScopePolicy(), "none"

        # Get default policy type
        default_policy = self.config_manager.get_setting(
            ecosystem_id,
            "oauth_restrictions.default_policy",
            default="restrictive"
        )

        # Get provider-specific configuration
        provider_config = self.config_manager.get_setting(
            ecosystem_id,
            f"oauth_restrictions.providers.{provider}",
            default=None
        )

        policy = ProviderScopePolicy()
        source = "defaults"

        if provider_config:
            source = "ecosystem"
            # Parse provider configuration
            if "allowed_scopes" in provider_config:
                policy.allowed_scopes = set(provider_config["allowed_scopes"])
                policy.require_explicit_allow = True

            if "denied_scopes" in provider_config:
                policy.denied_scopes = set(provider_config["denied_scopes"])

            if "max_scopes" in provider_config:
                policy.max_scopes = provider_config["max_scopes"]

        # If no ecosystem-specific config, apply defaults based on policy type
        if default_policy == "restrictive" and not policy.denied_scopes:
            # Apply default denied scopes for provider
            policy.denied_scopes = DEFAULT_DENIED_SCOPES.get(provider, set())

        return policy, source

    def filter_scopes(
        self,
        ecosystem_id: int,
        provider: str,
        requested_scopes: List[str],
        log_audit: bool = True
    ) -> ScopeFilterResult:
        """
        Filter OAuth scopes through ecosystem policy.

        Args:
            ecosystem_id: Ecosystem requesting OAuth
            provider: OAuth provider name (github, google, slack, etc.)
            requested_scopes: Scopes requested by the OAuth flow
            log_audit: Whether to log audit events for restrictions

        Returns:
            ScopeFilterResult with allowed and denied scopes
        """
        policy, source = self.get_provider_policy(ecosystem_id, provider)

        if source == "none":
            # OAuth restrictions disabled
            return ScopeFilterResult(
                allowed_scopes=requested_scopes,
                denied_scopes=[],
                restricted=False,
                policy_applied="none"
            )

        allowed = []
        denied = []

        for scope in requested_scopes:
            # Check explicit deny first
            if scope in policy.denied_scopes:
                denied.append(scope)
                continue

            # If require_explicit_allow, check allowed list
            if policy.require_explicit_allow:
                if scope in policy.allowed_scopes:
                    allowed.append(scope)
                else:
                    denied.append(scope)
            else:
                # Permissive mode: allow if not explicitly denied
                allowed.append(scope)

        # Enforce max scopes
        max_scopes_enforced = False
        if len(allowed) > policy.max_scopes:
            # Keep only first N scopes
            excess = allowed[policy.max_scopes:]
            allowed = allowed[:policy.max_scopes]
            denied.extend(excess)
            max_scopes_enforced = True

        result = ScopeFilterResult(
            allowed_scopes=allowed,
            denied_scopes=denied,
            restricted=len(denied) > 0,
            policy_applied=source,
            max_scopes_enforced=max_scopes_enforced
        )

        # Log audit event if scopes were restricted
        if result.restricted and log_audit:
            self._log_scope_restriction(
                ecosystem_id, provider, requested_scopes, result
            )

        return result

    def _log_scope_restriction(
        self,
        ecosystem_id: int,
        provider: str,
        requested_scopes: List[str],
        result: ScopeFilterResult
    ) -> None:
        """Log audit event for scope restriction."""
        try:
            # Use sync logging since we're in a sync context
            SecurityAudit.log_sync(
                event_type="oauth.scope.restricted",
                db=self.db,
                ecosystem_id=ecosystem_id,
                details={
                    "provider": provider,
                    "requested_scopes": requested_scopes,
                    "allowed_scopes": result.allowed_scopes,
                    "denied_scopes": result.denied_scopes,
                    "policy_source": result.policy_applied,
                    "max_scopes_enforced": result.max_scopes_enforced,
                },
                outcome="success"
            )
        except Exception as e:
            logger.warning(f"Failed to log scope restriction audit: {e}")

    def validate_scopes(
        self,
        ecosystem_id: int,
        provider: str,
        scopes: List[str]
    ) -> Tuple[bool, List[str]]:
        """
        Validate if all scopes are allowed by policy.

        Returns:
            Tuple of (all_allowed, denied_scopes)
        """
        result = self.filter_scopes(
            ecosystem_id, provider, scopes, log_audit=False
        )
        return not result.restricted, result.denied_scopes

    def get_recommended_scopes(
        self,
        ecosystem_id: int,
        provider: str
    ) -> List[str]:
        """
        Get recommended safe scopes for a provider.

        Returns scopes that are known to be safe and commonly needed.
        """
        policy, _ = self.get_provider_policy(ecosystem_id, provider)

        # Start with default safe scopes
        safe = DEFAULT_SAFE_SCOPES.get(provider, set())

        # If ecosystem has explicit allowed scopes, intersect
        if policy.require_explicit_allow and policy.allowed_scopes:
            safe = safe.intersection(policy.allowed_scopes)

        # Remove any that are denied
        safe = safe - policy.denied_scopes

        return list(safe)


# =============================================================================
# SINGLETON ACCESS
# =============================================================================

_policy_instance: Optional[OAuthScopePolicy] = None


def get_oauth_scope_policy(db: Session) -> OAuthScopePolicy:
    """Get or create OAuth scope policy instance."""
    global _policy_instance
    # Always create new instance with provided session
    # to avoid session issues across requests
    return OAuthScopePolicy(db)


def filter_oauth_scopes(
    db: Session,
    ecosystem_id: int,
    provider: str,
    requested_scopes: List[str]
) -> ScopeFilterResult:
    """
    Convenience function to filter OAuth scopes.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        provider: OAuth provider name
        requested_scopes: Requested scopes

    Returns:
        ScopeFilterResult
    """
    policy = get_oauth_scope_policy(db)
    return policy.filter_scopes(ecosystem_id, provider, requested_scopes)
