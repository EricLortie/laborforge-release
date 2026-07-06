"""
Secrets Provider Factory

Factory for creating secrets provider instances with cascading configuration.
Follows the same pattern as DatabaseProviderFactory and VectorProviderFactory.

Configuration Resolution Order:
1. Ecosystem-specific secrets provider config (ecosystem_secrets_config table)
2. Admin ecosystem (ID 1) secrets provider config (cascade)
3. System default: DatabaseSecretsProvider with default config
"""

import logging
from typing import Dict, Any, Optional, Type
from sqlalchemy.orm import Session

from .base import BaseSecretsProvider
from modules.provider_isolation import get_provider_isolation_profile

logger = logging.getLogger(__name__)

# Admin ecosystem ID for cascading
ADMIN_ECOSYSTEM_ID = 1


class SecretsProviderFactory:
    """
    Factory for creating secrets provider instances.

    HYBRID APPROACH (Tenant Isolation):
    - Platform ecosystems (is_platform=True): Use cloud provider from SECRETS_PROVIDER env
    - Tenant ecosystems (is_platform=False): Always use database provider

    Supports multiple backends:
    - database: PostgreSQL with Fernet encryption (default, all tenants)
    - gcp: Google Cloud Secret Manager (platform ecosystems only)
    - aws: AWS Secrets Manager (platform ecosystems only)
    - azure: Azure Key Vault (platform ecosystems only)
    - hashicorp: HashiCorp Vault (platform ecosystems only)
    - env: Environment variables (development only)

    Usage:
        # Get provider for ecosystem (uses hybrid routing)
        provider = SecretsProviderFactory.get_provider(ecosystem_id, db)

        # Get system-wide provider (always database)
        system_provider = SecretsProviderFactory.get_system_provider()

        # Test a provider configuration
        result = SecretsProviderFactory.test_provider("database", config)
    """
    
    # Registry of available providers
    _providers: Dict[str, Type[BaseSecretsProvider]] = {}
    
    # Cached provider instances
    _instance_cache: Dict[int, BaseSecretsProvider] = {}

    @classmethod
    def clear_cache(cls, ecosystem_id: Optional[int] = None):
        """
        Clear cached provider instances.

        IMPORTANT: This clears the PROVIDER instances, not individual secrets.
        Individual secrets are read fresh from the provider on each get_secret() call.

        Call this when:
        - The secrets provider TYPE changes (e.g., database -> GCP)
        - The provider CONFIGURATION changes (e.g., GCP project ID, AWS region)
        - After application restart or migration

        You do NOT need to call this when:
        - Individual API keys are added/updated (they're read fresh each time)
        - ProviderConfiguration rows are modified (database provider reads live data)

        Alternative: Use force_refresh=True on get_provider() for single calls.

        Args:
            ecosystem_id: If provided, only clear cache for this ecosystem.
                         If None, clear entire cache.
        """
        if ecosystem_id is not None:
            if ecosystem_id in cls._instance_cache:
                del cls._instance_cache[ecosystem_id]
                logger.info(f"Cleared secrets provider cache for ecosystem {ecosystem_id}")
        else:
            cls._instance_cache.clear()
            logger.info("Cleared all secrets provider caches")

    @classmethod
    def register_provider(cls, name: str, provider_class: Type[BaseSecretsProvider]):
        """Register a secrets provider implementation."""
        cls._providers[name] = provider_class
        logger.debug(f"Registered secrets provider: {name}")
    
    @classmethod
    def _ensure_providers_registered(cls):
        """Ensure default providers are registered."""
        if "database" not in cls._providers:
            from .database import DatabaseSecretsProvider
            cls.register_provider("database", DatabaseSecretsProvider)

        # HTTP-backed read-only provider for trusted internal services
        # (livekit-agents worker, etc.) that don't have APP_SECRET and
        # need to fetch secrets via the platform API instead of
        # decrypting them locally. See modules/providers/secrets/http.py
        # and modules/api/internal_credentials.py.
        if "http" not in cls._providers:
            try:
                from .http import HTTPSecretsProvider
                cls.register_provider("http", HTTPSecretsProvider)
            except ImportError as exc:
                logger.debug(
                    "HTTP secrets provider not available: %s", exc,
                )

        # Register cloud providers if available
        # GCP Secret Manager
        try:
            from .gcp_secret_manager import GCPSecretManagerProvider
            cls.register_provider("gcp", GCPSecretManagerProvider)
        except ImportError:
            logger.debug("GCP Secret Manager provider not available (missing google-cloud-secret-manager)")

        # AWS Secrets Manager
        try:
            from .aws_secrets_manager import AWSSecretsManagerProvider
            cls.register_provider("aws", AWSSecretsManagerProvider)
        except ImportError:
            logger.debug("AWS Secrets Manager provider not available (missing boto3)")

        # Azure Key Vault
        try:
            from .azure_keyvault import AzureKeyVaultProvider
            cls.register_provider("azure", AzureKeyVaultProvider)
        except ImportError:
            logger.debug("Azure Key Vault provider not available (missing azure-keyvault-secrets)")

        # HashiCorp Vault
        try:
            from .hashicorp_vault import HashiCorpVaultProvider
            cls.register_provider("hashicorp", HashiCorpVaultProvider)
        except ImportError:
            logger.debug("HashiCorp Vault provider not available (missing hvac)")

        # Environment variables (development only)
        try:
            from .env_vars import EnvVarsSecretsProvider
            cls.register_provider("env", EnvVarsSecretsProvider)
        except ImportError:
            pass
    
    @classmethod
    def get_provider(
        cls,
        ecosystem_id: int,
        db: Optional[Session] = None,
        force_refresh: bool = False
    ) -> BaseSecretsProvider:
        """
        Get a secrets provider for an ecosystem.
        
        Uses cascading configuration:
        1. Ecosystem-specific config
        2. Admin ecosystem config
        3. Default database provider
        
        Args:
            ecosystem_id: Ecosystem ID
            db: Database session (optional, will create if needed)
            force_refresh: If True, ignore cached instance
            
        Returns:
            BaseSecretsProvider instance
        """
        cls._ensure_providers_registered()
        
        # Check cache
        if not force_refresh and ecosystem_id in cls._instance_cache:
            return cls._instance_cache[ecosystem_id]
        
        # Get or create database session
        close_db = False
        if db is None:
            from modules.database import SessionLocal
            db = SessionLocal()
            close_db = True
        
        try:
            provider_name, provider_config = cls._resolve_config(ecosystem_id, db)
            provider_config = cls._apply_isolation_config(
                provider_name=provider_name,
                provider_config=provider_config,
                ecosystem_id=ecosystem_id,
                db=db,
            )
            
            provider = cls._create_provider(
                provider_name=provider_name,
                ecosystem_id=ecosystem_id,
                provider_config=provider_config
            )
            
            # Cache the instance
            cls._instance_cache[ecosystem_id] = provider
            
            logger.info(
                f"Created secrets provider for ecosystem {ecosystem_id}: "
                f"type={provider_name}"
            )
            
            return provider
            
        finally:
            if close_db:
                db.close()
    
    @classmethod
    def get_env_default_provider(cls) -> str:
        """
        Get the default provider from environment variable.

        Environment variable: SECRETS_PROVIDER
        Valid values: database, gcp, aws, azure, hashicorp
        Default: database
        """
        import os
        provider = os.environ.get("SECRETS_PROVIDER", "database").lower().strip()
        valid_providers = {"database", "gcp", "aws", "azure", "hashicorp", "env"}
        if provider not in valid_providers:
            logger.warning(
                f"Invalid SECRETS_PROVIDER '{provider}', falling back to 'database'. "
                f"Valid options: {valid_providers}"
            )
            return "database"
        return provider

    @classmethod
    def _resolve_config(
        cls,
        ecosystem_id: int,
        db: Session
    ) -> tuple:
        """
        Resolve provider configuration with cascading.

        HYBRID APPROACH:
        - Platform ecosystems (is_platform=True): Use cloud provider from SECRETS_PROVIDER env var
        - Tenant ecosystems (is_platform=False): Always use database provider for isolation

        Resolution order for platform ecosystems:
        1. Ecosystem-specific EcosystemSecretsConfig (if active)
        2. Admin ecosystem (ID 1) EcosystemSecretsConfig (cascade)
        3. Environment variable SECRETS_PROVIDER with default config
        4. System default: database provider

        Returns:
            Tuple of (provider_name, provider_config)
        """
        from modules.models import EcosystemSecretsConfig, Ecosystem

        # ``SECRETS_PROVIDER=http`` honored ahead of the tenant-isolation
        # gate. The HTTP provider doesn't decrypt anything itself — it
        # forwards to ``/api/internal/credentials/secret`` on the
        # platform API, which uses ``UnifiedCredentialService(db,
        # ecosystem_id).get_provider_credentials(...)`` server-side.
        # That enforces the same per-ecosystem isolation, audit logging,
        # and admin-cascade policy that local DB lookups would. So
        # routing tenants through HTTP is no weaker than routing them
        # through the local DB provider — both end up calling the same
        # service. Use case: trusted containers like the livekit-agents
        # worker that legitimately need to read provider API keys but
        # should NOT have APP_SECRET (the master decryption key — too
        # broad a blast radius for a per-process voice runtime).
        # Containers configure this via ``SECRETS_PROVIDER=http`` in
        # their compose entry — same convention used for cloud providers
        # (gcp/aws/azure/hashicorp) on the platform side.
        import os as _os  # local: factory.py doesn't import os at module level
        if _os.environ.get("SECRETS_PROVIDER", "").lower() == "http":
            logger.debug(
                "SECRETS_PROVIDER=http: routing ecosystem %s secrets "
                "through HTTPSecretsProvider", ecosystem_id,
            )
            return "http", cls._get_default_config("http")

        # HYBRID APPROACH: Check if this is a tenant (non-platform) ecosystem
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and not ecosystem.is_platform:
            # Tenant ecosystems ALWAYS use database provider for isolation
            # This ensures:
            # - Tenants manage their own secrets
            # - No cross-tenant secret access via cloud provider
            # - No cloud storage costs for tenant secrets
            # - Clear security boundary
            logger.debug(
                f"Tenant ecosystem {ecosystem_id} ({ecosystem.name}): "
                f"using database secrets provider for isolation"
            )
            return "database", cls._get_default_config("database")

        # System ecosystems follow cascading configuration...

        # 1. Check ecosystem-specific configuration
        config = db.query(EcosystemSecretsConfig).filter(
            EcosystemSecretsConfig.ecosystem_id == ecosystem_id,
            EcosystemSecretsConfig.is_active == True
        ).first()

        if config:
            logger.debug(
                f"Using ecosystem-specific secrets config for {ecosystem_id}: "
                f"{config.provider_name}"
            )
            return config.provider_name, config.provider_config or {}

        # 2. Cascade from admin ecosystem (if not already admin)
        if ecosystem_id != ADMIN_ECOSYSTEM_ID:
            admin_config = db.query(EcosystemSecretsConfig).filter(
                EcosystemSecretsConfig.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                EcosystemSecretsConfig.is_active == True
            ).first()

            if admin_config:
                logger.debug(
                    f"Cascading secrets config from admin ecosystem for {ecosystem_id}: "
                    f"{admin_config.provider_name}"
                )
                return admin_config.provider_name, admin_config.provider_config or {}

        # 3. Check environment variable for provider preference
        env_provider = cls.get_env_default_provider()
        if env_provider != "database":
            logger.debug(
                f"Using SECRETS_PROVIDER={env_provider} for system ecosystem {ecosystem_id}"
            )
            return env_provider, cls._get_default_config(env_provider)

        # 4. Use system default (database)
        logger.debug(f"Using default database secrets provider for ecosystem {ecosystem_id}")
        return "database", cls._get_default_config("database")
    
    @classmethod
    def _get_default_config(cls, provider_name: str = "database") -> Dict[str, Any]:
        """
        Get default configuration for a provider.

        Args:
            provider_name: Provider type (database, gcp, aws, azure, hashicorp)

        Returns:
            Default configuration dictionary for the provider
        """
        import os

        if provider_name == "database":
            return {
                "audit_logging": True,
                "cache_ttl_seconds": 30,  # 30s L1 cache, coordinated with three-tier cache
                "auto_expire_check": True
            }

        elif provider_name == "gcp":
            return {
                "project_id": os.environ.get("GOOGLE_CLOUD_PROJECT") or os.environ.get("GCP_PROJECT_ID"),
                "prefix": "laborforge",
                "labels": {
                    "app": "laborforge",
                    "env": os.environ.get("ENVIRONMENT", "development")
                },
                "replication": "automatic"
            }

        elif provider_name == "aws":
            return {
                "region": os.environ.get("AWS_REGION", "us-east-1"),
                "prefix": "laborforge",
                "kms_key_id": os.environ.get("AWS_KMS_KEY_ID")
            }

        elif provider_name == "azure":
            return {
                "vault_url": os.environ.get("AZURE_VAULT_URL"),
                "prefix": "laborforge"
            }

        elif provider_name == "hashicorp":
            return {
                "vault_addr": os.environ.get("VAULT_ADDR", "http://vault:8200"),
                "mount_path": "secret",
                "prefix": "laborforge"
            }

        elif provider_name == "http":
            # Read-only HTTP provider for trusted internal services. All
            # operational config (API_BASE_URL, VOICE_SIDECAR_JWT_SECRET)
            # is read from env vars at provider init time; this dict
            # carries optional tuning knobs only.
            return {
                "timeout_seconds": 5.0,
                "token_ttl_seconds": 60,
            }

        # Fallback to database config
        return {
            "audit_logging": True,
            "cache_ttl_seconds": 0,
            "auto_expire_check": True
        }
    
    @classmethod
    def _create_provider(
        cls,
        provider_name: str,
        ecosystem_id: int,
        provider_config: Dict[str, Any]
    ) -> BaseSecretsProvider:
        """Create a provider instance."""
        if provider_name not in cls._providers:
            logger.warning(
                f"Unknown provider '{provider_name}', falling back to database"
            )
            provider_name = "database"
        
        provider_class = cls._providers[provider_name]
        return provider_class(ecosystem_id, provider_config)

    @classmethod
    def _apply_isolation_config(
        cls,
        *,
        provider_name: str,
        provider_config: Dict[str, Any],
        ecosystem_id: int,
        db: Session,
    ) -> Dict[str, Any]:
        if provider_name == "database":
            return provider_config

        from modules.models import Ecosystem

        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            return provider_config

        profile = get_provider_isolation_profile(ecosystem)
        config = dict(provider_config or {})
        prefix = str(config.get("prefix") or "laborforge").strip("-")
        config["prefix"] = f"{prefix}-{profile.data_plane}-{profile.slug}"

        labels = dict(config.get("labels") or {})
        labels["plane"] = profile.data_plane
        labels["ecosystem"] = profile.slug
        config["labels"] = labels
        return config
    
    @classmethod
    def get_system_provider(cls) -> BaseSecretsProvider:
        """
        Get the system-wide secrets provider.
        
        Always returns the database provider with ecosystem_id=0
        for system-level secrets that aren't ecosystem-scoped.
        
        Returns:
            BaseSecretsProvider instance for system use
        """
        cls._ensure_providers_registered()
        
        # Use ecosystem_id=0 for system secrets
        if 0 not in cls._instance_cache:
            from .database import DatabaseSecretsProvider
            cls._instance_cache[0] = DatabaseSecretsProvider(
                ecosystem_id=0,
                provider_config=cls._get_default_config()
            )
        
        return cls._instance_cache[0]
    
    @classmethod
    def test_provider(
        cls,
        provider_name: str,
        provider_config: Dict[str, Any],
        ecosystem_id: int = 0
    ) -> Dict[str, Any]:
        """
        Test a provider configuration.
        
        Args:
            provider_name: Provider type name
            provider_config: Provider configuration
            ecosystem_id: Test ecosystem ID (default 0)
            
        Returns:
            Test results with status, latency, etc.
        """
        cls._ensure_providers_registered()
        
        try:
            provider = cls._create_provider(
                provider_name=provider_name,
                ecosystem_id=ecosystem_id,
                provider_config=provider_config
            )
            
            # Run health check
            health = provider.get_health_status()
            
            # Try a test operation
            test_key = "__test_secret__"
            test_value = "test_value_12345"
            
            store_success = provider.store_secret(test_key, test_value)
            retrieve_value = provider.get_secret(test_key)
            delete_success = provider.delete_secret(test_key)
            
            provider.close()
            
            return {
                "status": "success",
                "provider": provider_name,
                "health": health,
                "operations": {
                    "store": store_success,
                    "retrieve": retrieve_value == test_value,
                    "delete": delete_success
                }
            }
            
        except Exception as e:
            logger.error(f"Provider test failed: {e}")
            return {
                "status": "failed",
                "provider": provider_name,
                "error": str(e),
                "error_type": type(e).__name__
            }
    
    @classmethod
    def clear_cache(cls, ecosystem_id: Optional[int] = None):
        """
        Clear cached provider instances.
        
        Args:
            ecosystem_id: Specific ecosystem to clear (None = clear all)
        """
        if ecosystem_id is not None:
            if ecosystem_id in cls._instance_cache:
                cls._instance_cache[ecosystem_id].close()
                del cls._instance_cache[ecosystem_id]
        else:
            for provider in cls._instance_cache.values():
                provider.close()
            cls._instance_cache.clear()
    
    @classmethod
    def list_available_providers(cls) -> Dict[str, bool]:
        """
        List available secrets providers and their status.

        Returns:
            Dictionary mapping provider names to availability status
        """
        cls._ensure_providers_registered()

        providers = {
            "database": True,  # Always available
            "gcp": "gcp" in cls._providers,
            "aws": "aws" in cls._providers,
            "azure": "azure" in cls._providers,
            "hashicorp": "hashicorp" in cls._providers,
            "env": "env" in cls._providers
        }

        return providers
    
    @classmethod
    def get_provider_health(cls, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get health status for an ecosystem's secrets provider.
        
        Args:
            ecosystem_id: Ecosystem ID
            
        Returns:
            Health status dictionary
        """
        try:
            provider = cls.get_provider(ecosystem_id)
            return provider.get_health_status()
        except Exception as e:
            return {
                "status": "error",
                "ecosystem_id": ecosystem_id,
                "error": str(e)
            }

