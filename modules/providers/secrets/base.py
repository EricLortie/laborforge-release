"""
Base Secrets Provider Interface

Defines the abstract interface that all secrets providers must implement.
This enables LaborForge to support multiple secrets management backends
(PostgreSQL, HashiCorp Vault, AWS Secrets Manager, Azure Key Vault)
while maintaining a consistent API.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
import logging
import json

logger = logging.getLogger(__name__)


class SecretMetadata:
    """Metadata associated with a stored secret."""
    
    def __init__(
        self,
        key: str,
        version: int = 1,
        created_at: Optional[datetime] = None,
        updated_at: Optional[datetime] = None,
        accessed_at: Optional[datetime] = None,
        expires_at: Optional[datetime] = None,
        created_by_user_id: Optional[int] = None,
        tags: Optional[Dict[str, str]] = None,
        description: Optional[str] = None
    ):
        self.key = key
        self.version = version
        self.created_at = created_at or datetime.now(timezone.utc)
        self.updated_at = updated_at or datetime.now(timezone.utc)
        self.accessed_at = accessed_at
        self.expires_at = expires_at
        self.created_by_user_id = created_by_user_id
        self.tags = tags or {}
        self.description = description
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "version": self.version,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "accessed_at": self.accessed_at.isoformat() if self.accessed_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "created_by_user_id": self.created_by_user_id,
            "tags": self.tags,
            "description": self.description
        }


class BaseSecretsProvider(ABC):
    """
    Base class for secrets management providers.
    
    All secrets providers must implement this interface to be compatible
    with LaborForge's multi-tenant architecture.
    
    Attributes:
        ecosystem_id: The ecosystem this provider serves
        provider_config: Provider-specific configuration
    
    Key Naming Convention:
        - MCP credentials: "mcp:{server_id}:{secret_name}"
        - API keys: "api:{provider}:{key_name}"
        - OAuth tokens: "oauth:{provider}:{token_type}"
        - Custom: "{namespace}:{identifier}:{name}"
    """
    
    def __init__(self, ecosystem_id: int, provider_config: Dict[str, Any]):
        """
        Initialize secrets provider.
        
        Args:
            ecosystem_id: ID of the ecosystem this provider serves
            provider_config: Provider-specific configuration
                Example for database provider:
                {
                    "encryption_key_source": "env",  # or "kms", "file"
                    "audit_logging": True,
                    "cache_ttl_seconds": 300
                }
        """
        self.ecosystem_id = ecosystem_id
        self.provider_config = provider_config
        self._initialize_client()
    
    @abstractmethod
    def _initialize_client(self):
        """
        Initialize the secrets backend client.
        
        This method should:
        1. Set up connection to secrets backend
        2. Validate credentials/permissions
        3. Initialize any caching layer
        
        Raises:
            ValueError: If required configuration is missing
            ConnectionError: If unable to connect to secrets backend
        """
        pass
    
    @abstractmethod
    def store_secret(
        self,
        key: str,
        value: str,
        metadata: Optional[Dict[str, Any]] = None,
        expires_at: Optional[datetime] = None,
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """
        Store a secret value.
        
        Args:
            key: Unique identifier for the secret (namespaced)
            value: The secret value to store (will be encrypted)
            metadata: Optional metadata (tags, description, etc.)
            expires_at: Optional expiration timestamp
            created_by_user_id: User who created this secret
            
        Returns:
            True if storage succeeded, False otherwise
            
        Note:
            If a secret with this key already exists, it will be updated
            and the version number incremented.
        """
        pass
    
    @abstractmethod
    def get_secret(self, key: str, version: Optional[int] = None) -> Optional[str]:
        """
        Retrieve a secret value.
        
        Args:
            key: The secret key to retrieve
            version: Optional specific version (defaults to latest)
            
        Returns:
            The decrypted secret value, or None if not found
            
        Note:
            This method should update the accessed_at timestamp
            for audit purposes.
        """
        pass
    
    @abstractmethod
    def delete_secret(self, key: str) -> bool:
        """
        Delete a secret.
        
        Args:
            key: The secret key to delete
            
        Returns:
            True if deletion succeeded, False otherwise
            
        Warning:
            This permanently removes the secret and all versions.
            Consider using soft-delete in implementations.
        """
        pass
    
    @abstractmethod
    def list_secrets(
        self,
        prefix: Optional[str] = None,
        include_metadata: bool = False
    ) -> List[Dict[str, Any]]:
        """
        List secrets, optionally filtered by prefix.
        
        Args:
            prefix: Filter keys starting with this prefix
            include_metadata: Include full metadata in results
            
        Returns:
            List of secret information (keys, metadata if requested)
            Does NOT include secret values for security.
        """
        pass
    
    @abstractmethod
    def rotate_secret(
        self,
        key: str,
        new_value: str,
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """
        Rotate a secret to a new value.
        
        Args:
            key: The secret key to rotate
            new_value: The new secret value
            created_by_user_id: User performing the rotation
            
        Returns:
            True if rotation succeeded, False otherwise
            
        Note:
            This increments the version number and maintains
            audit history of the rotation.
        """
        pass
    
    @abstractmethod
    def get_secret_metadata(self, key: str) -> Optional[SecretMetadata]:
        """
        Get metadata for a secret without retrieving the value.
        
        Args:
            key: The secret key
            
        Returns:
            SecretMetadata object or None if not found
        """
        pass
    
    @abstractmethod
    def get_health_status(self) -> Dict[str, Any]:
        """
        Get health status of the secrets backend.
        
        Returns:
            Dictionary containing health information:
            {
                "status": "healthy" | "degraded" | "unhealthy",
                "provider": "database" | "hashicorp" | "aws" | "azure",
                "latency_ms": 15.3,
                "secrets_count": 42,
                "last_operation": "2025-12-01T10:30:00Z",
                "error": "error message" (if unhealthy)
            }
        """
        pass
    
    # =========================================================================
    # Convenience Methods for MCP Credentials
    # =========================================================================
    
    def store_mcp_credentials(
        self,
        server_id: int,
        credentials: Dict[str, str],
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """
        Store credentials for an MCP server instance.
        
        Args:
            server_id: MCP server instance ID
            credentials: Dictionary of credential key-value pairs
                Example: {"api_key": "xxx", "api_secret": "yyy"}
            created_by_user_id: User storing the credentials
            
        Returns:
            True if all credentials stored successfully
        """
        success = True
        for cred_name, cred_value in credentials.items():
            key = f"mcp:{server_id}:{cred_name}"
            if not self.store_secret(
                key=key,
                value=cred_value,
                metadata={"mcp_server_id": server_id, "credential_name": cred_name},
                created_by_user_id=created_by_user_id
            ):
                logger.error(f"Failed to store MCP credential: {key}")
                success = False
        return success
    
    def get_mcp_credentials(self, server_id: int) -> Dict[str, str]:
        """
        Retrieve all credentials for an MCP server instance.
        
        Args:
            server_id: MCP server instance ID
            
        Returns:
            Dictionary of credential key-value pairs
        """
        prefix = f"mcp:{server_id}:"
        credentials = {}
        
        # List secrets with this prefix
        secrets = self.list_secrets(prefix=prefix)
        
        for secret_info in secrets:
            key = secret_info.get("key", "")
            if key.startswith(prefix):
                cred_name = key[len(prefix):]
                value = self.get_secret(key)
                if value:
                    credentials[cred_name] = value
        
        return credentials
    
    def delete_mcp_credentials(self, server_id: int) -> bool:
        """
        Delete all credentials for an MCP server instance.
        
        Args:
            server_id: MCP server instance ID
            
        Returns:
            True if all credentials deleted successfully
        """
        prefix = f"mcp:{server_id}:"
        secrets = self.list_secrets(prefix=prefix)
        
        success = True
        for secret_info in secrets:
            key = secret_info.get("key", "")
            if not self.delete_secret(key):
                logger.error(f"Failed to delete MCP credential: {key}")
                success = False
        
        return success
    
    # =========================================================================
    # Convenience Methods for API Keys
    # =========================================================================
    
    def store_api_key(
        self,
        provider: str,
        key_name: str,
        value: str,
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """
        Store an API key for a provider.
        
        Args:
            provider: Provider name (e.g., "openai", "anthropic")
            key_name: Key identifier (e.g., "api_key", "secret_key")
            value: The API key value
            created_by_user_id: User storing the key
            
        Returns:
            True if stored successfully
        """
        key = f"api:{provider}:{key_name}"
        return self.store_secret(
            key=key,
            value=value,
            metadata={"provider": provider, "key_name": key_name},
            created_by_user_id=created_by_user_id
        )
    
    def get_api_key(self, provider: str, key_name: str = "api_key") -> Optional[str]:
        """
        Retrieve an API key for a provider.
        
        Args:
            provider: Provider name
            key_name: Key identifier (defaults to "api_key")
            
        Returns:
            The API key value or None if not found
        """
        key = f"api:{provider}:{key_name}"
        return self.get_secret(key)
    
    # =========================================================================
    # Bulk Operations
    # =========================================================================
    
    def store_secrets_bulk(
        self,
        secrets: Dict[str, str],
        metadata: Optional[Dict[str, Any]] = None,
        created_by_user_id: Optional[int] = None
    ) -> Dict[str, bool]:
        """
        Store multiple secrets at once.
        
        Args:
            secrets: Dictionary of key-value pairs to store
            metadata: Shared metadata for all secrets
            created_by_user_id: User storing the secrets
            
        Returns:
            Dictionary mapping keys to success status
        """
        results = {}
        for key, value in secrets.items():
            results[key] = self.store_secret(
                key=key,
                value=value,
                metadata=metadata,
                created_by_user_id=created_by_user_id
            )
        return results
    
    def get_secrets_bulk(self, keys: List[str]) -> Dict[str, Optional[str]]:
        """
        Retrieve multiple secrets at once.
        
        Args:
            keys: List of secret keys to retrieve
            
        Returns:
            Dictionary mapping keys to values (None if not found)
        """
        results = {}
        for key in keys:
            results[key] = self.get_secret(key)
        return results
    
    # =========================================================================
    # Context Manager Support
    # =========================================================================
    
    def close(self):
        """
        Close connections and clean up resources.
        
        Override in subclasses if cleanup is needed.
        """
        pass
    
    def __enter__(self):
        """Context manager entry."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - ensures cleanup."""
        self.close()

