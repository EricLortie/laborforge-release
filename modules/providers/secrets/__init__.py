"""
Secrets Provider System

Multi-provider secrets management following the established provider pattern.
Supports various backends: PostgreSQL (default), GCP Secret Manager, AWS Secrets Manager,
Azure Key Vault, HashiCorp Vault.

HYBRID APPROACH (Tenant Isolation):
- Platform ecosystems (is_platform=True): Use cloud provider from SECRETS_PROVIDER env var
  - Secrets persist across database resets and VM replacements
  - Ideal for platform API keys, OAuth credentials, etc.
- Tenant ecosystems (is_platform=False): Always use database provider
  - Clear security boundary between tenants
  - No cross-tenant secret access via cloud provider
  - No cloud storage costs for tenant secrets
  - Tenants manage their own secrets

Environment-aware activation via SECRETS_PROVIDER env var (platform ecosystems only):
- "database" (default) - PostgreSQL with Fernet encryption
- "gcp" - Google Cloud Secret Manager (recommended for GCP deployments)
- "aws" - AWS Secrets Manager
- "azure" - Azure Key Vault
- "hashicorp" - HashiCorp Vault

Usage:
    from modules.providers.secrets import SecretsProviderFactory

    # Get provider for ecosystem (uses cascading config)
    provider = SecretsProviderFactory.get_provider(ecosystem_id, db)

    # Store a secret
    provider.store_secret("mcp:github:token", "ghp_xxx...")

    # Retrieve a secret
    token = provider.get_secret("mcp:github:token")

    # Store MCP server credentials
    provider.store_mcp_credentials(server_id=5, credentials={"api_key": "xxx"})

Configuration:
    Set SECRETS_PROVIDER=gcp and GOOGLE_CLOUD_PROJECT=your-project-id in docker/.env
    for GCP Secret Manager. System ecosystem secrets will persist across database resets
    and VM replacements.
"""

from .base import BaseSecretsProvider, SecretMetadata
from .factory import SecretsProviderFactory
from .database import DatabaseSecretsProvider

# GCP provider is conditionally imported in factory to avoid hard dependency
__all__ = [
    'BaseSecretsProvider',
    'SecretMetadata',
    'SecretsProviderFactory',
    'DatabaseSecretsProvider',
]

