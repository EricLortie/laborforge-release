"""
Storage Provider Factory with graceful dependency handling

This factory registers storage providers conditionally based on available dependencies.
Core providers (local, minio) are always available, while cloud providers are registered
only when their required packages are installed.
"""

import logging
from typing import Dict, Type, Optional
from modules.storage.base import BaseStorageProvider

logger = logging.getLogger(__name__)

class StorageProviderFactory:
    """Factory for creating storage provider instances with optional dependency support."""
    
    _providers: Dict[str, Type[BaseStorageProvider]] = {}
    _available_providers: Dict[str, bool] = {}
    
    @classmethod
    def register_provider(cls, name: str, provider_class: Type[BaseStorageProvider]) -> None:
        """Register a storage provider class."""
        cls._providers[name] = provider_class
        cls._available_providers[name] = True
        logger.info(f"Registered storage provider: {name}")
    
    @classmethod
    def register_optional_provider(cls, name: str, provider_class: Type[BaseStorageProvider], 
                                 required_packages: list = None) -> None:
        """Register a storage provider with optional dependency checking."""
        try:
            # Test if the provider can be instantiated
            if required_packages:
                for package in required_packages:
                    __import__(package)
            
            cls._providers[name] = provider_class
            cls._available_providers[name] = True
            logger.info(f"Registered storage provider: {name}")
            
        except ImportError as e:
            cls._available_providers[name] = False
            logger.info(f"Storage provider '{name}' not available (missing dependencies): {e}")
        except Exception as e:
            cls._available_providers[name] = False
            logger.warning(f"Failed to register storage provider '{name}': {e}")
    
    @classmethod
    def get_provider(cls, name: str, config: dict) -> Optional[BaseStorageProvider]:
        """Get a storage provider instance."""
        if name not in cls._providers:
            raise ValueError(f"Storage provider '{name}' not registered")
        
        if not cls._available_providers.get(name, False):
            raise ValueError(f"Storage provider '{name}' is not available (missing dependencies)")
        
        provider_class = cls._providers[name]
        return provider_class(config)
    
    @classmethod
    def get_available_providers(cls) -> list:
        """Get list of available (dependency-satisfied) providers."""
        return [name for name, available in cls._available_providers.items() if available]
    
    @classmethod
    def get_all_providers(cls) -> list:
        """Get list of all registered providers (available and unavailable)."""
        return list(cls._providers.keys())
    
    @classmethod
    def is_provider_available(cls, name: str) -> bool:
        """Check if a specific provider is available."""
        return cls._available_providers.get(name, False)

# Register core providers (always available)
try:
    from modules.storage.local import LocalStorageProvider
    StorageProviderFactory.register_provider("local", LocalStorageProvider)
    logger.info("Registered local storage provider")
except ImportError as e:
    logger.warning(f"Could not register local storage provider: {e}")

try:
    from modules.storage.minio import MinIOStorageProvider
    StorageProviderFactory.register_provider("minio", MinIOStorageProvider)
    logger.info("Registered MinIO storage provider")
except ImportError as e:
    logger.warning(f"Could not register MinIO storage provider: {e}")

# Register optional cloud providers with dependency checking
try:
    from modules.storage.aws_s3 import AWSS3StorageProvider
    StorageProviderFactory.register_optional_provider("aws_s3", AWSS3StorageProvider, ["boto3"])
except Exception as e:
    logger.info(f"Could not import AWS S3 storage provider: {e}")

try:
    from modules.storage.azure_blob import AzureBlobStorageProvider
    StorageProviderFactory.register_optional_provider("azure_blob", AzureBlobStorageProvider, ["azure.storage.blob"])
except Exception as e:
    logger.info(f"Could not import Azure Blob storage provider: {e}")

try:
    from modules.storage.google_cloud import GoogleCloudStorageProvider
    StorageProviderFactory.register_optional_provider("google_cloud", GoogleCloudStorageProvider, ["google.cloud.storage"])
except Exception as e:
    logger.info(f"Could not import Google Cloud storage provider: {e}")

try:
    from modules.storage.cloudflare_r2 import CloudflareR2StorageProvider
    StorageProviderFactory.register_optional_provider("cloudflare_r2", CloudflareR2StorageProvider, ["boto3"])
except Exception as e:
    logger.info(f"Could not import Cloudflare R2 storage provider: {e}")

try:
    from modules.storage.github import GitHubStorageProvider
    StorageProviderFactory.register_optional_provider("github", GitHubStorageProvider, ["httpx"])
except Exception as e:
    logger.info(f"Could not import GitHub storage provider: {e}")

logger.info(f"Storage provider factory initialized with {len(StorageProviderFactory._providers)} providers: {list(StorageProviderFactory._providers.keys())}") 