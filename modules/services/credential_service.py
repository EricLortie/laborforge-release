"""
Unified Credential Service

Single entry point for all credential operations in LaborForge.
Handles provider API keys, MCP credentials, tool credentials, and OAuth tokens.

Key Naming Convention:
    api:{provider}:api_key           # Primary API key (openai, anthropic, etc.)
    api:{provider}:endpoint          # Custom endpoint URL
    api:{provider}:config            # JSON config blob
    mcp:{server_id}:{credential}     # MCP server credentials
    oauth:{provider}:{token_type}    # OAuth tokens (access_token, refresh_token)
    tool:{tool_name}:{credential}    # Tool-specific credentials (tavily, jina, etc.)
    system:{component}:{secret}      # System-level secrets

Credential Resolution Policy:
    - Tenant ecosystems MUST NOT implicitly use admin (ecosystem 1) credentials for tenant operations.
    - Admin ecosystem credentials may be used for system operations (ecosystem 1).

    Practically: cascading fallback to admin is disabled by default for ecosystem_id != 1.
    System operations can explicitly enable fallback if needed.
"""

import logging
import json
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field
from datetime import datetime, timezone
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Lazy-loaded cache manager to avoid circular imports
_cache_manager = None


def _get_cache_manager():
    """Get the credential cache manager singleton (lazy load)."""
    global _cache_manager
    if _cache_manager is None:
        try:
            from modules.services.credential_cache_manager import get_credential_cache_manager
            _cache_manager = get_credential_cache_manager()
        except ImportError:
            logger.debug("Credential cache manager not available")
            _cache_manager = False  # Mark as unavailable
    return _cache_manager if _cache_manager else None

# Admin ecosystem ID for cascading
ADMIN_ECOSYSTEM_ID = 1

# Cache for system ecosystem IDs to avoid repeated DB queries
# This is safe because is_system flag rarely changes and only during seeding
_platform_ecosystem_cache: dict = {"ids": set(), "loaded": False}


def _is_platform_ecosystem(db: Session, ecosystem_id: int) -> bool:
    """
    Check if an ecosystem is a platform ecosystem (eligible for admin credential fallback).

    Platform ecosystems (is_platform=True) are core platform ecosystems that should have
    access to admin credentials as a fallback. This prevents race conditions during
    startup where background tasks may run before ecosystem-specific credentials are seeded.

    Uses a simple cache to avoid repeated DB queries.
    """
    global _platform_ecosystem_cache

    # Admin ecosystem is always a system ecosystem
    if ecosystem_id == ADMIN_ECOSYSTEM_ID:
        return True

    # Check cache first
    if _platform_ecosystem_cache["loaded"]:
        return ecosystem_id in _platform_ecosystem_cache["ids"]

    # Load platform ecosystem IDs into cache (core `is_platform` plus polygone for VM/game cred fallback)
    try:
        from modules.models import Ecosystem

        from modules.platform_ecosystem_constants import vm_game_infra_slugs

        platform_ecosystems = db.query(Ecosystem.id).filter(Ecosystem.is_platform == True).all()  # noqa: E712
        _platform_ecosystem_cache["ids"] = {eco.id for eco in platform_ecosystems}
        # VM/game-infra ecosystems (e.g. polygone) are platform-eligible only in
        # dev/local; on prod the accessor returns empty so they stay non-platform.
        for slug in vm_game_infra_slugs():
            row = db.query(Ecosystem.id).filter(Ecosystem.slug == slug).first()
            if row:
                _platform_ecosystem_cache["ids"].add(row.id)
        _platform_ecosystem_cache["loaded"] = True
        logger.debug("Loaded platform ecosystem cache: %s", _platform_ecosystem_cache["ids"])
        return ecosystem_id in _platform_ecosystem_cache["ids"]
    except Exception as e:
        # Fail open: if we can't determine, assume not a platform ecosystem
        # This preserves tenant isolation as the safe default
        logger.warning("Failed to check platform ecosystem status for %s: %s", ecosystem_id, e)
        return False


def clear_platform_ecosystem_cache():
    """
    Clear the system ecosystem cache.

    Call this after seeding/reset to ensure fresh data is loaded.
    """
    global _platform_ecosystem_cache
    _platform_ecosystem_cache = {"ids": set(), "loaded": False}
    logger.debug("Cleared system ecosystem cache")


class CredentialExpiredError(Exception):
    """Raised when attempting to use expired credentials."""
    def __init__(self, provider: str, expired_at: datetime):
        self.provider = provider
        self.expired_at = expired_at
        super().__init__(
            f"Credentials for provider '{provider}' expired at {expired_at.isoformat()}. "
            f"Please rotate or update the credentials."
        )


@dataclass
class ProviderCredentials:
    """Complete credentials for an LLM/service provider."""
    provider: str
    api_key: Optional[str] = None
    custom_endpoint: Optional[str] = None
    custom_config: Dict[str, Any] = field(default_factory=dict)
    is_configured: bool = False
    source_ecosystem_id: Optional[int] = None  # Where the credential came from (for cascade tracking)
    expires_at: Optional[datetime] = None  # Credential expiration time
    is_expired: bool = False  # True if credential exists but has expired

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "has_api_key": self.api_key is not None,
            "api_key_masked": self._mask_key(self.api_key) if self.api_key else None,
            "custom_endpoint": self.custom_endpoint,
            "custom_config": self.custom_config,
            "is_configured": self.is_configured,
            "source_ecosystem_id": self.source_ecosystem_id,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "is_expired": self.is_expired,
        }

    def raise_if_expired(self) -> None:
        """Raise CredentialExpiredError if credentials are expired."""
        if self.is_expired and self.expires_at:
            raise CredentialExpiredError(self.provider, self.expires_at)
    
    @staticmethod
    def _mask_key(key: str) -> str:
        """Mask an API key for display."""
        if not key:
            return None
        if len(key) <= 8:
            return "****" + key[-4:] if len(key) >= 4 else "****"
        return "****" + key[-4:]


@dataclass
class OAuthTokens:
    """OAuth token set for a provider."""
    provider: str
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    token_type: str = "Bearer"
    expires_at: Optional[datetime] = None
    scope: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def is_expired(self) -> bool:
        if not self.expires_at:
            return False
        return datetime.now(timezone.utc) > self.expires_at


class UnifiedCredentialService:
    """
    Single entry point for all credential operations.
    
    Uses SecretsProviderFactory internally for storage/retrieval with proper
    encryption, versioning, and audit logging.
    
    Implements credential lookup with an optional cascading fallback to admin ecosystem.

    IMPORTANT:
    - By default, fallback to admin credentials is ENABLED only for ecosystem_id=1.
    - For ecosystem_id != 1, fallback is DISABLED by default to enforce tenant-owned credentials.
    
    Usage:
        service = UnifiedCredentialService(db, ecosystem_id=2)
        
        # Get provider credentials (with cascading)
        creds = service.get_provider_credentials("openai")
        if creds.is_configured:
            api_key = creds.api_key
            endpoint = creds.custom_endpoint
        
        # Set ecosystem-specific credentials
        service.set_provider_api_key("openai", "sk-xxx...")
        
        # Get MCP server credentials
        mcp_creds = service.get_mcp_credentials(server_id=15)
    """
    
    def __init__(self, db: Session, ecosystem_id: int, allow_admin_fallback: Optional[bool] = None):
        """
        Initialize the credential service.

        Args:
            db: SQLAlchemy database session
            ecosystem_id: Ecosystem ID for credential operations
            allow_admin_fallback: Override for admin fallback behavior. If None, automatically
                                  enables fallback for platform ecosystems (is_platform=True).
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

        # Default policy:
        # - Admin ecosystem (ID=1): always allow fallback (to itself)
        # - Platform ecosystems (is_platform=True): allow fallback to admin credentials
        #   This prevents race conditions during startup where tasks run before seeding.
        # - Tenant ecosystems: MUST NOT implicitly use admin credentials (isolation)
        if allow_admin_fallback is not None:
            self.allow_admin_fallback = allow_admin_fallback
        elif ecosystem_id == ADMIN_ECOSYSTEM_ID:
            self.allow_admin_fallback = True
        else:
            # Check if this is a platform ecosystem - they get admin fallback
            self.allow_admin_fallback = _is_platform_ecosystem(db, ecosystem_id)

        self._provider = None
        self._admin_provider = None
    
    def _get_provider(self, ecosystem_id: int):
        """Get secrets provider for a specific ecosystem."""
        from modules.providers.secrets.factory import SecretsProviderFactory
        return SecretsProviderFactory.get_provider(ecosystem_id, self.db)
    
    @property
    def provider(self):
        """Lazy-load secrets provider for current ecosystem."""
        if self._provider is None:
            self._provider = self._get_provider(self.ecosystem_id)
        return self._provider
    
    @property
    def admin_provider(self):
        """Lazy-load secrets provider for admin ecosystem (cascading)."""
        if not self.allow_admin_fallback:
            return None
        if self._admin_provider is None and self.ecosystem_id != ADMIN_ECOSYSTEM_ID:
            self._admin_provider = self._get_provider(ADMIN_ECOSYSTEM_ID)
        return self._admin_provider
    
    # =========================================================================
    # Key Builders (enforce naming convention)
    # =========================================================================
    
    @staticmethod
    def _api_key(provider: str, key_type: str = "api_key") -> str:
        """Build API key name: api:{provider}:{key_type}"""
        return f"api:{provider}:{key_type}"
    
    @staticmethod
    def _mcp_key(server_id: int, credential: str) -> str:
        """Build MCP credential key: mcp:{server_id}:{credential}"""
        return f"mcp:{server_id}:{credential}"
    
    @staticmethod
    def _tool_key(tool_name: str, credential: str) -> str:
        """Build tool credential key: tool:{tool_name}:{credential}"""
        return f"tool:{tool_name}:{credential}"
    
    @staticmethod
    def _oauth_key(provider: str, token_type: str) -> str:
        """Build OAuth key: oauth:{provider}:{token_type}"""
        return f"oauth:{provider}:{token_type}"
    
    @staticmethod
    def _system_key(component: str, secret: str) -> str:
        """Build system key: system:{component}:{secret}"""
        return f"system:{component}:{secret}"

    @staticmethod
    def _shaped_credential_key(namespace: str, identifier: str) -> str:
        """Build shape-validated credential key: cred:{namespace}:{identifier}.

        Distinct from the older ``api:``, ``oauth:``, ``tool:``,
        ``mcp:``, ``system:`` prefixes so existing credential lookups
        are untouched and so a grep for ``cred:`` immediately finds
        every shape-validated credential in the codebase.

        ``namespace`` groups related credentials (e.g. ``substack``,
        ``bluesky``, ``stripe_dashboard``). ``identifier`` distinguishes
        multiple credentials in the same namespace when a tenant runs
        more than one (e.g. a "primary" vs "backup" account, or a
        per-newsletter-publication credential).
        """
        return f"cred:{namespace}:{identifier}"

    # =========================================================================
    # Cascading Helper
    # =========================================================================
    
    def _get_with_cascade(self, key: str, use_cache: bool = True) -> tuple:
        """
        Get a secret with cascading fallback.

        Args:
            key: Secret key to look up
            use_cache: Whether to use the three-tier cache (default True)

        Returns:
            Tuple of (value, source_ecosystem_id) or (None, None)
        """
        cache_manager = _get_cache_manager() if use_cache else None

        # 1. Try cache first (if enabled)
        if cache_manager:
            value = cache_manager.get_credential(
                self.ecosystem_id,
                key,
                include_cascade=self.allow_admin_fallback
            )
            if value is not None:
                # Determine source from cache entry or assume ecosystem
                return value, self.ecosystem_id

        # 2. Try ecosystem-specific (direct DB)
        value = self.provider.get_secret(key)
        if value is not None:
            return value, self.ecosystem_id

        # 3. Optional cascade from admin ecosystem
        if self.allow_admin_fallback and self.admin_provider is not None:
            value = self.admin_provider.get_secret(key)
            if value is not None:
                return value, ADMIN_ECOSYSTEM_ID

        return None, None

    def _invalidate_credential_cache(self, key: str) -> None:
        """Invalidate a credential in the cache after write operations.

        Fail-safe: cache invalidation is best-effort. If the cache
        backend is down or transiently unavailable, the DB write has
        already succeeded and the worst-case fallout is one cache TTL
        window of stale reads — far better than letting the cache layer
        block (or abort) credential writes. Before B-8 a raise here
        could break the caller's transaction and leave a half-applied
        credential change. We now log at WARNING and continue.

        A full write-through pattern (cache the new value alongside the
        DB write instead of invalidating) would eliminate even that
        TTL window but requires every call site to pass the new value
        through — deferred. See B-8 in
        ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``.
        """
        cache_manager = _get_cache_manager()
        if not cache_manager:
            return
        try:
            cache_manager.invalidate_credential(self.ecosystem_id, key)
        except Exception as e:  # pragma: no cover — defensive against backend issues
            logger.warning(
                "Credential cache invalidation failed for eco=%s key=%s: %s",
                self.ecosystem_id,
                key,
                e,
                exc_info=True,
            )

    def _check_secret_expiration(self, key: str) -> tuple:
        """
        Check if a secret exists and if it's expired.

        This is used when get_secret returns None to distinguish between
        "secret doesn't exist" and "secret exists but is expired".

        Returns:
            Tuple of (exists: bool, is_expired: bool, expires_at: datetime|None, source_ecosystem_id: int|None)
        """
        # Check ecosystem-specific
        metadata = self.provider.get_secret_metadata(key)
        if metadata is not None:
            is_expired = False
            if metadata.expires_at:
                is_expired = datetime.now(timezone.utc) > metadata.expires_at
            return True, is_expired, metadata.expires_at, self.ecosystem_id

        # Check admin fallback
        if self.allow_admin_fallback and self.admin_provider is not None:
            metadata = self.admin_provider.get_secret_metadata(key)
            if metadata is not None:
                is_expired = False
                if metadata.expires_at:
                    is_expired = datetime.now(timezone.utc) > metadata.expires_at
                return True, is_expired, metadata.expires_at, ADMIN_ECOSYSTEM_ID

        return False, False, None, None
    
    # =========================================================================
    # Provider Credentials (LLM API Keys)
    # =========================================================================
    
    def get_provider_api_key(self, provider: str) -> Optional[str]:
        """
        Get API key for a provider with cascading.
        
        Args:
            provider: Provider name (openai, anthropic, etc.)
            
        Returns:
            Decrypted API key or None
        """
        key = self._api_key(provider, "api_key")
        value, _ = self._get_with_cascade(key)
        return value
    
    def get_provider_credentials(self, provider: str) -> ProviderCredentials:
        """
        Get complete credentials for a provider with cascading.
        
        This retrieves:
        - api_key: The main API key
        - custom_endpoint: Custom API endpoint URL
        - custom_config: Additional configuration (JSON)
        
        Args:
            provider: Provider name
            
        Returns:
            ProviderCredentials object with all credential data
        """
        creds = ProviderCredentials(provider=provider)

        # Get API key (with cascade tracking)
        api_key_name = self._api_key(provider, "api_key")
        api_key, source = self._get_with_cascade(api_key_name)
        if api_key:
            creds.api_key = api_key
            creds.source_ecosystem_id = source
            creds.is_configured = True
            # Also check for expiration metadata even when key is valid
            # (to expose upcoming expiration for alerts)
            exists, is_expired, expires_at, _ = self._check_secret_expiration(api_key_name)
            if exists:
                creds.expires_at = expires_at

            # Audit cross-ecosystem credential access
            if source and source != self.ecosystem_id:
                try:
                    from modules.services.cross_ecosystem_audit_service import (
                        get_cross_ecosystem_audit_service
                    )
                    audit_service = get_cross_ecosystem_audit_service(self.db)
                    audit_service.log_credential_access(
                        ecosystem_id=self.ecosystem_id,
                        provider=provider,
                        access_type="read",
                        source_ecosystem_id=source,
                        success=True,
                    )
                except Exception as e:
                    logger.debug(f"Audit logging skipped: {e}")
        else:
            # API key is None - check if it's because the credential expired
            exists, is_expired, expires_at, exp_source = self._check_secret_expiration(api_key_name)
            if exists and is_expired:
                # Credential exists but has expired
                creds.is_expired = True
                creds.expires_at = expires_at
                creds.source_ecosystem_id = exp_source
                creds.is_configured = True  # Was configured, just expired
                logger.warning(
                    f"Expired credentials detected for provider '{provider}' "
                    f"(ecosystem={exp_source}, expired_at={expires_at})"
                )

        # Get endpoint (with cascade)
        endpoint_key = self._api_key(provider, "endpoint")
        endpoint, _ = self._get_with_cascade(endpoint_key)
        if endpoint:
            creds.custom_endpoint = endpoint
        
        # Get config (with cascade)
        config_key = self._api_key(provider, "config")
        config_str, _ = self._get_with_cascade(config_key)
        if config_str:
            try:
                creds.custom_config = json.loads(config_str)
            except json.JSONDecodeError:
                logger.warning(f"Invalid JSON in config for {provider}")
                creds.custom_config = {}

        # Donated-key failover (toggle-gated, deterministic, no LLM). When the
        # primary provider key is in the circuit's auth/budget failover cooldown
        # AND this ecosystem has the donated_keys toggle on, swap in a health-
        # validated donated pool key instead. Strictly pass-through (no-op) when
        # the toggle is off or the pool is empty — dead code until opted in.
        # Fail-safe: any error keeps the primary key. See
        # docs/architecture/DONATED_KEY_POOL.md.
        try:
            from modules.services.provider_key_pool_service import apply_donated_key_failover
            pool_key = apply_donated_key_failover(self.db, self.ecosystem_id, provider)
            if pool_key and pool_key.api_key:
                logger.warning(
                    "[KEY_POOL] primary %s key in failover (ecosystem=%s) — serving "
                    "donated pool key (pool_id=%s)",
                    provider, self.ecosystem_id, pool_key.pool_id,
                )
                creds.api_key = pool_key.api_key
                creds.is_configured = True
        except Exception as e:  # noqa: BLE001 — failover must never break resolution
            logger.warning(f"[KEY_POOL] donated-key failover wrapper error (fail-safe): {e}")

        return creds
    
    def set_provider_api_key(
        self,
        provider: str,
        api_key: str,
        custom_endpoint: Optional[str] = None,
        custom_config: Optional[Dict[str, Any]] = None,
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """
        Set API key and related credentials for a provider.
        
        This stores credentials at the ecosystem level (no cascading on write).
        
        Args:
            provider: Provider name
            api_key: The API key to store
            custom_endpoint: Optional custom endpoint URL
            custom_config: Optional additional configuration
            created_by_user_id: User performing the operation
            
        Returns:
            True if all operations succeeded
        """
        success = True
        
        # Store API key
        api_key_name = self._api_key(provider, "api_key")
        if not self.provider.store_secret(
            key=api_key_name,
            value=api_key,
            metadata={"provider": provider, "credential_type": "api_key"},
            created_by_user_id=created_by_user_id
        ):
            logger.error(f"Failed to store API key for {provider}")
            success = False
        else:
            # Invalidate cache after successful write
            self._invalidate_credential_cache(api_key_name)

        # Store endpoint if provided
        if custom_endpoint:
            endpoint_key = self._api_key(provider, "endpoint")
            if not self.provider.store_secret(
                key=endpoint_key,
                value=custom_endpoint,
                metadata={"provider": provider, "credential_type": "endpoint"},
                created_by_user_id=created_by_user_id
            ):
                logger.error(f"Failed to store endpoint for {provider}")
                success = False
            else:
                self._invalidate_credential_cache(endpoint_key)

        # Store config if provided
        if custom_config:
            config_key = self._api_key(provider, "config")
            if not self.provider.store_secret(
                key=config_key,
                value=json.dumps(custom_config),
                metadata={"provider": provider, "credential_type": "config"},
                created_by_user_id=created_by_user_id
            ):
                logger.error(f"Failed to store config for {provider}")
                success = False
            else:
                self._invalidate_credential_cache(config_key)

        return success
    
    def delete_provider_credentials(self, provider: str) -> bool:
        """
        Delete all credentials for a provider from this ecosystem.

        Args:
            provider: Provider name

        Returns:
            True if deletion succeeded
        """
        success = True

        for key_type in ["api_key", "endpoint", "config"]:
            key = self._api_key(provider, key_type)
            # Only try to delete if it exists
            if self.provider.get_secret(key) is not None:
                if not self.provider.delete_secret(key):
                    logger.error(f"Failed to delete {key_type} for {provider}")
                    success = False
                else:
                    # Invalidate cache after successful deletion
                    self._invalidate_credential_cache(key)

        return success
    
    def list_configured_providers(self, include_cascaded: bool = True) -> List[Dict[str, Any]]:
        """
        List all configured providers for this ecosystem.
        
        Args:
            include_cascaded: Include providers from admin ecosystem cascade
            
        Returns:
            List of provider info dicts
        """
        providers = {}
        
        # Get ecosystem-specific providers
        secrets = self.provider.list_secrets(prefix="api:", include_metadata=True)
        for secret in secrets:
            key = secret["key"]
            # Parse: api:{provider}:{key_type}
            parts = key.split(":")
            if len(parts) >= 3 and parts[2] == "api_key":
                provider = parts[1]
                providers[provider] = {
                    "provider": provider,
                    "source": "ecosystem",
                    "ecosystem_id": self.ecosystem_id
                }
        
        # Get cascaded providers from admin
        if include_cascaded and self.admin_provider is not None:
            admin_secrets = self.admin_provider.list_secrets(prefix="api:", include_metadata=True)
            for secret in admin_secrets:
                key = secret["key"]
                parts = key.split(":")
                if len(parts) >= 3 and parts[2] == "api_key":
                    provider = parts[1]
                    if provider not in providers:
                        providers[provider] = {
                            "provider": provider,
                            "source": "cascade",
                            "ecosystem_id": ADMIN_ECOSYSTEM_ID
                        }
        
        return list(providers.values())
    
    # =========================================================================
    # MCP Server Credentials
    # =========================================================================
    
    def get_mcp_credentials(self, server_id: int) -> Dict[str, str]:
        """
        Get all credentials for an MCP server instance.
        
        Args:
            server_id: MCP server instance ID
            
        Returns:
            Dict of credential name -> value
        """
        # MCP credentials are ecosystem-specific, no cascade
        return self.provider.get_mcp_credentials(server_id)
    
    def set_mcp_credentials(
        self,
        server_id: int,
        credentials: Dict[str, str],
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """
        Set credentials for an MCP server instance.
        
        Args:
            server_id: MCP server instance ID
            credentials: Dict of credential name -> value
            created_by_user_id: User performing the operation
            
        Returns:
            True if all credentials stored successfully
        """
        return self.provider.store_mcp_credentials(
            server_id=server_id,
            credentials=credentials,
            created_by_user_id=created_by_user_id
        )
    
    def delete_mcp_credentials(self, server_id: int) -> bool:
        """
        Delete all credentials for an MCP server instance.
        
        Args:
            server_id: MCP server instance ID
            
        Returns:
            True if deletion succeeded
        """
        return self.provider.delete_mcp_credentials(server_id)
    
    # =========================================================================
    # Tool Credentials (Tavily, Jina, etc.)
    # =========================================================================
    
    def get_tool_api_key(self, tool_name: str) -> Optional[str]:
        """
        Get API key for a tool with cascading.
        
        Args:
            tool_name: Tool name (tavily, jina, etc.)
            
        Returns:
            Decrypted API key or None
        """
        key = self._tool_key(tool_name, "api_key")
        value, _ = self._get_with_cascade(key)
        return value
    
    def get_tool_credentials(self, tool_name: str) -> Dict[str, str]:
        """
        Get all credentials for a tool with cascading.
        
        Args:
            tool_name: Tool name
            
        Returns:
            Dict of credential name -> value
        """
        credentials = {}
        prefix = f"tool:{tool_name}:"
        
        # Get ecosystem-specific first
        secrets = self.provider.list_secrets(prefix=prefix)
        for secret in secrets:
            key = secret["key"]
            cred_name = key[len(prefix):]
            value = self.provider.get_secret(key)
            if value:
                credentials[cred_name] = value
        
        # Fill in from cascade if not found
        if self.admin_provider is not None:
            admin_secrets = self.admin_provider.list_secrets(prefix=prefix)
            for secret in admin_secrets:
                key = secret["key"]
                cred_name = key[len(prefix):]
                if cred_name not in credentials:
                    value = self.admin_provider.get_secret(key)
                    if value:
                        credentials[cred_name] = value
        
        return credentials
    
    def set_tool_api_key(
        self,
        tool_name: str,
        api_key: str,
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """
        Set API key for a tool.

        Args:
            tool_name: Tool name
            api_key: The API key
            created_by_user_id: User performing the operation

        Returns:
            True if stored successfully
        """
        key = self._tool_key(tool_name, "api_key")
        result = self.provider.store_secret(
            key=key,
            value=api_key,
            metadata={"tool": tool_name, "credential_type": "api_key"},
            created_by_user_id=created_by_user_id
        )
        if result:
            self._invalidate_credential_cache(key)
        return result
    
    # =========================================================================
    # OAuth Tokens
    # =========================================================================
    
    def get_oauth_tokens(self, provider: str) -> Optional[OAuthTokens]:
        """
        Get OAuth tokens for a provider.
        
        Args:
            provider: OAuth provider name
            
        Returns:
            OAuthTokens object or None
        """
        access_key = self._oauth_key(provider, "access_token")
        refresh_key = self._oauth_key(provider, "refresh_token")
        metadata_key = self._oauth_key(provider, "metadata")
        
        # OAuth tokens are ecosystem-specific, no cascade
        access_token = self.provider.get_secret(access_key)
        if not access_token:
            return None
        
        refresh_token = self.provider.get_secret(refresh_key)
        metadata_str = self.provider.get_secret(metadata_key)
        
        metadata = {}
        if metadata_str:
            try:
                metadata = json.loads(metadata_str)
            except json.JSONDecodeError:
                pass
        
        expires_at = None
        if "expires_at" in metadata:
            try:
                expires_at = datetime.fromisoformat(metadata["expires_at"])
            except (ValueError, TypeError):
                pass
        
        return OAuthTokens(
            provider=provider,
            access_token=access_token,
            refresh_token=refresh_token,
            token_type=metadata.get("token_type", "Bearer"),
            expires_at=expires_at,
            scope=metadata.get("scope"),
            metadata=metadata
        )
    
    def store_oauth_tokens(
        self,
        provider: str,
        access_token: str,
        refresh_token: Optional[str] = None,
        token_type: str = "Bearer",
        expires_at: Optional[datetime] = None,
        scope: Optional[str] = None,
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """
        Store OAuth tokens for a provider.
        
        Args:
            provider: OAuth provider name
            access_token: The access token
            refresh_token: Optional refresh token
            token_type: Token type (default: Bearer)
            expires_at: Token expiration time
            scope: OAuth scope
            created_by_user_id: User performing the operation
            
        Returns:
            True if stored successfully
        """
        success = True
        
        # Store access token
        access_key = self._oauth_key(provider, "access_token")
        if not self.provider.store_secret(
            key=access_key,
            value=access_token,
            metadata={"provider": provider, "credential_type": "oauth_access"},
            expires_at=expires_at,
            created_by_user_id=created_by_user_id
        ):
            success = False
        else:
            self._invalidate_credential_cache(access_key)

        # Store refresh token
        if refresh_token:
            refresh_key = self._oauth_key(provider, "refresh_token")
            if not self.provider.store_secret(
                key=refresh_key,
                value=refresh_token,
                metadata={"provider": provider, "credential_type": "oauth_refresh"},
                created_by_user_id=created_by_user_id
            ):
                success = False
            else:
                self._invalidate_credential_cache(refresh_key)

        # Store metadata
        metadata = {
            "token_type": token_type,
            "scope": scope,
            "expires_at": expires_at.isoformat() if expires_at else None
        }
        metadata_key = self._oauth_key(provider, "metadata")
        if not self.provider.store_secret(
            key=metadata_key,
            value=json.dumps(metadata),
            metadata={"provider": provider, "credential_type": "oauth_metadata"},
            created_by_user_id=created_by_user_id
        ):
            success = False
        else:
            self._invalidate_credential_cache(metadata_key)

        return success
    
    def delete_oauth_tokens(self, provider: str) -> bool:
        """
        Delete OAuth tokens for a provider.

        Args:
            provider: OAuth provider name

        Returns:
            True if deletion succeeded
        """
        success = True

        for token_type in ["access_token", "refresh_token", "metadata"]:
            key = self._oauth_key(provider, token_type)
            if self.provider.get_secret(key) is not None:
                if not self.provider.delete_secret(key):
                    success = False
                else:
                    self._invalidate_credential_cache(key)

        return success
    
    # =========================================================================
    # Shape-Validated Credentials (generic)
    #
    # Newer credential types — username/password for UI-driven logins,
    # session cookies for resumed browser sessions, browser-profile refs
    # — store under the ``cred:`` key prefix and carry a declared shape
    # from ``modules.services.credential_shapes``. The shape is
    # validated on store (so bad payloads can't reach the encrypted
    # blob) and on retrieve (so a caller asking for ``username_password``
    # gets a clear error if the stored credential is actually a
    # ``session_cookie``).
    #
    # This path is purely additive: existing ``set_provider_api_key`` /
    # ``store_oauth_tokens`` / ``set_system_secret`` flows are
    # untouched. New callers should prefer this generic path for any
    # credential that isn't a vanilla API key.
    # =========================================================================

    def store_credential(
        self,
        namespace: str,
        identifier: str,
        shape_type: str,
        values: Dict[str, Any],
        created_by_user_id: Optional[int] = None,
        expires_at: Optional[datetime] = None,
    ) -> bool:
        """Store a shape-validated credential under ``cred:{namespace}:{identifier}``.

        Args:
            namespace: Logical group (e.g. ``"substack"``, ``"bluesky"``,
                ``"stripe_dashboard"``). Tenant-chosen; never enforced
                against a platform allow-list.
            identifier: Distinguishes credentials within a namespace
                (e.g. ``"primary"``, ``"backup"``, a publication slug).
                Use ``"default"`` for the common single-credential case.
            shape_type: One of ``credential_shapes.SHAPES`` (e.g.
                ``"username_password"``, ``"session_cookie"``).
            values: Dict matching the shape. Validated against
                ``CredentialShape.validate`` before encryption — a bad
                shape raises ``CredentialShapeError`` and nothing is
                written.
            created_by_user_id: User performing the operation; passes
                through to the audit trail.
            expires_at: Optional credential expiration. Browser sessions
                and OAuth-derived shapes typically carry one.

        Returns:
            True if the underlying ``store_secret`` succeeded.

        Raises:
            CredentialShapeError: shape unknown or values don't fit it.
        """
        from modules.services.credential_shapes import get_shape

        shape = get_shape(shape_type)
        shape.validate(values)

        # Embed the shape marker into the stored blob itself so the
        # retrieve path can validate round-trip integrity without
        # consulting metadata (and so an operator inspecting the
        # encrypted-at-rest payload can tell what they're looking at
        # after decryption).
        payload = dict(values)
        payload["__shape__"] = shape_type
        payload["__stored_at__"] = datetime.now(timezone.utc).isoformat()

        key = self._shaped_credential_key(namespace, identifier)
        success = self.provider.store_secret(
            key=key,
            value=json.dumps(payload),
            metadata={
                "credential_type": "shaped",
                "shape_type": shape_type,
                "namespace": namespace,
                "identifier": identifier,
            },
            expires_at=expires_at,
            created_by_user_id=created_by_user_id,
        )
        if success:
            self._invalidate_credential_cache(key)
        return success

    def get_credential(
        self,
        namespace: str,
        identifier: str,
        expected_shape: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Retrieve a shape-validated credential.

        Args:
            namespace: As passed to ``store_credential``.
            identifier: As passed to ``store_credential``.
            expected_shape: If provided, raises
                ``CredentialShapeMismatchError`` when the stored shape
                disagrees. Most callers should set this — it converts
                "I assumed username_password but the operator stored a
                session_cookie" from a runtime ``KeyError`` later to a
                clear shape error here.

        Returns:
            The credential dict (including the reserved ``__shape__``
            and ``__stored_at__`` keys, which callers may ignore), or
            ``None`` if no credential is stored at that key.

        Raises:
            CredentialShapeMismatchError: stored shape ≠ expected shape.
        """
        from modules.services.credential_shapes import (
            CredentialShapeMismatchError,
            get_shape,
        )

        key = self._shaped_credential_key(namespace, identifier)
        raw, _source = self._get_with_cascade(key)
        if raw is None:
            return None

        try:
            payload = json.loads(raw)
        except (TypeError, ValueError) as e:
            # Stored payload is corrupt — surface clearly rather than
            # returning silently-wrong data.
            raise CredentialShapeMismatchError(
                f"Credential at cred:{namespace}:{identifier} is not valid JSON: {e}"
            ) from e

        stored_shape = payload.get("__shape__")
        if expected_shape is not None and stored_shape != expected_shape:
            raise CredentialShapeMismatchError(
                f"Credential at cred:{namespace}:{identifier} has stored shape "
                f"'{stored_shape}', caller expected '{expected_shape}'. "
                f"Rotate the credential or update the caller."
            )

        # Re-validate on retrieve so a credential whose shape definition
        # has tightened since storage surfaces as a clear error rather
        # than silently-malformed downstream usage.
        if stored_shape is not None:
            try:
                shape = get_shape(stored_shape)
            except Exception:
                # Unknown shape — surface but don't block retrieval; the
                # operator may need the value to migrate it.
                return payload
            # Strip reserved keys for validation — they're internal markers.
            shape.validate({k: v for k, v in payload.items() if k not in ("__shape__", "__stored_at__")})

        return payload

    def delete_credential(self, namespace: str, identifier: str) -> bool:
        """Delete a shape-validated credential. Idempotent."""
        key = self._shaped_credential_key(namespace, identifier)
        if self.provider.get_secret(key) is None:
            return True  # already absent
        success = self.provider.delete_secret(key)
        if success:
            self._invalidate_credential_cache(key)
        return success

    def list_shaped_credentials(self, namespace: Optional[str] = None) -> List[Dict[str, Any]]:
        """List shape-validated credentials in this ecosystem.

        ``namespace=None`` lists all; otherwise filters by namespace.
        Returns metadata only — never the decrypted credential values.
        Used by admin UI / inventory tooling.
        """
        prefix = "cred:" if namespace is None else f"cred:{namespace}:"
        try:
            entries = self.provider.list_secrets(prefix=prefix, include_metadata=True)
        except Exception as e:
            logger.warning("Failed to list shaped credentials (prefix=%s): %s", prefix, e)
            return []

        out: List[Dict[str, Any]] = []
        for entry in entries:
            key = entry.get("key") or ""
            parts = key.split(":", 2)
            if len(parts) < 3:
                continue
            _, ns, ident = parts
            entry_meta = entry.get("metadata") or {}
            out.append(
                {
                    "namespace": ns,
                    "identifier": ident,
                    "shape_type": entry_meta.get("shape_type"),
                    "ecosystem_id": self.ecosystem_id,
                    "created_at": entry.get("created_at"),
                    "expires_at": entry.get("expires_at"),
                }
            )
        return out

    # =========================================================================
    # System Secrets
    # =========================================================================
    
    def get_system_secret(self, component: str, secret_name: str) -> Optional[str]:
        """
        Get a system-level secret with cascading.
        
        Args:
            component: System component name
            secret_name: Secret name
            
        Returns:
            Decrypted secret or None
        """
        key = self._system_key(component, secret_name)
        value, _ = self._get_with_cascade(key)
        return value
    
    def set_system_secret(
        self,
        component: str,
        secret_name: str,
        value: str,
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """
        Set a system-level secret.

        Args:
            component: System component name
            secret_name: Secret name
            value: Secret value
            created_by_user_id: User performing the operation

        Returns:
            True if stored successfully
        """
        key = self._system_key(component, secret_name)
        result = self.provider.store_secret(
            key=key,
            value=value,
            metadata={"component": component, "secret_name": secret_name},
            created_by_user_id=created_by_user_id
        )
        if result:
            self._invalidate_credential_cache(key)
        return result
    
    # =========================================================================
    # Utility Methods
    # =========================================================================
    
    def test_provider_credentials(self, provider: str) -> Dict[str, Any]:
        """
        Test if credentials for a provider are valid.
        
        This does a basic validation check - actual API connectivity
        testing should be done by the provider factory.
        
        Args:
            provider: Provider name
            
        Returns:
            Test result with status and details
        """
        creds = self.get_provider_credentials(provider)
        
        result = {
            "provider": provider,
            "is_configured": creds.is_configured,
            "has_api_key": creds.api_key is not None,
            "has_endpoint": creds.custom_endpoint is not None,
            "has_config": bool(creds.custom_config),
            "source_ecosystem_id": creds.source_ecosystem_id,
        }
        
        if creds.is_configured:
            # Basic validation
            api_key = creds.api_key
            if not api_key or len(api_key.strip()) < 10:
                result["status"] = "invalid"
                result["error"] = "API key is too short"
            else:
                result["status"] = "configured"
        else:
            result["status"] = "not_configured"
        
        return result
    
    def get_credential_summary(self) -> Dict[str, Any]:
        """
        Get a summary of all credentials for this ecosystem.
        
        Returns:
            Summary with counts by category
        """
        summary = {
            "ecosystem_id": self.ecosystem_id,
            "providers": {"count": 0, "cascaded": 0},
            "mcp_servers": {"count": 0},
            "tools": {"count": 0, "cascaded": 0},
            "oauth": {"count": 0},
            "system": {"count": 0, "cascaded": 0},
        }
        
        # Count by prefix
        for prefix, category in [
            ("api:", "providers"),
            ("mcp:", "mcp_servers"),
            ("tool:", "tools"),
            ("oauth:", "oauth"),
            ("system:", "system"),
        ]:
            secrets = self.provider.list_secrets(prefix=prefix)
            # Only count unique entities (not individual keys)
            if prefix == "api:":
                unique = set()
                for s in secrets:
                    parts = s["key"].split(":")
                    if len(parts) >= 2:
                        unique.add(parts[1])
                summary[category]["count"] = len(unique)
            else:
                summary[category]["count"] = len(secrets)
        
        # Count cascaded from admin
        if self.admin_provider is not None:
            for prefix, category in [
                ("api:", "providers"),
                ("tool:", "tools"),
                ("system:", "system"),
            ]:
                admin_secrets = self.admin_provider.list_secrets(prefix=prefix)
                eco_secrets = self.provider.list_secrets(prefix=prefix)
                
                admin_keys = {s["key"] for s in admin_secrets}
                eco_keys = {s["key"] for s in eco_secrets}
                
                # Cascaded = in admin but not in ecosystem
                cascaded = len(admin_keys - eco_keys)
                if "cascaded" in summary[category]:
                    summary[category]["cascaded"] = cascaded
        
        return summary

