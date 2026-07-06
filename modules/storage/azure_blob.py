"""
Azure Blob Storage Provider

Implements file storage using Azure Blob Storage.
Provides SAS tokens, tier management, and Azure-specific features.
"""

import asyncio
from typing import Dict, Any, List, Tuple, Optional
from modules.storage.base import BaseStorageProvider, StorageObjectRef, UploadResult
from datetime import datetime, timedelta, timezone
import logging
import uuid

try:
    from azure.storage.blob.aio import BlobServiceClient, ContainerClient, BlobClient
    from azure.storage.blob import BlobSasPermissions, generate_blob_sas, BlobType
    from azure.core.exceptions import AzureError
    AZURE_AVAILABLE = True
except ImportError:
    AZURE_AVAILABLE = False
    logging.warning("Azure SDK not available. Install with: pip install azure-storage-blob")

logger = logging.getLogger(__name__)

class AzureBlobStorageProvider(BaseStorageProvider):
    name = "azure_blob"
    
    def __init__(self, config: Dict[str, Any] = None):
        super().__init__()
        self.config = config or {}
        if not AZURE_AVAILABLE:
            raise ImportError("Azure SDK not available. Install with: pip install azure-storage-blob")
        
        self.blob_service_client = None
        self.container_client = None
        self.container_name = None
        self.connection_string = None
        self.account_name = None
        self.account_key = None
        
        # Azure-specific configuration
        self.max_file_size = 4 * 1024 * 1024 * 1024  # 4GB for Azure Blob
        self.supports_multipart = True
        self.supports_versioning = False  # Azure Blob doesn't support versioning by default
        self.default_tier = "Hot"  # Hot, Cool, Archive
    
    def configure(self, config: Dict[str, Any]) -> None:
        """Configure Azure Blob provider with settings"""
        required_fields = ["container_name"]
        for field in required_fields:
            if field not in config:
                raise ValueError(f"Missing required field: {field}")
        
        self.container_name = config["container_name"]
        
        # Use connection string if provided, otherwise use account name and key
        if "connection_string" in config:
            self.connection_string = config["connection_string"]
            self.blob_service_client = BlobServiceClient.from_connection_string(self.connection_string)
        elif "account_name" in config and "account_key" in config:
            self.account_name = config["account_name"]
            self.account_key = config["account_key"]
            account_url = f"https://{self.account_name}.blob.core.windows.net"
            self.blob_service_client = BlobServiceClient(account_url=account_url, credential=self.account_key)
        else:
            raise ValueError("Either connection_string or account_name+account_key must be provided")
        
        # Get container client
        self.container_client = self.blob_service_client.get_container_client(self.container_name)
        
        # Set default tier if specified
        if "default_tier" in config:
            self.default_tier = config["default_tier"]
        
        self.configured = True
        logger.info(f"Configured Azure Blob provider for container {self.container_name}")
    
    async def _put_object(self, key: str, data: bytes, content_type: str, metadata: dict) -> Dict[str, Any]:
        """Azure Blob-specific object upload"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            
            # Set blob properties
            blob_properties = {
                'content_type': content_type,
                'metadata': metadata,
                'tier': self.default_tier
            }
            
            # Upload blob
            await blob_client.upload_blob(
                data,
                overwrite=True,
                blob_type=BlobType.BLOCKBLOB,
                **blob_properties
            )
            
            # Get blob properties
            properties = await blob_client.get_blob_properties()
            
            return {
                'etag': properties.etag,
                'version_id': None  # Azure Blob doesn't support versioning by default
            }
        except AzureError as e:
            logger.error(f"Azure Blob upload failed for key {key}: {e}")
            raise
    
    async def _get_object(self, key: str, version_id: str | None = None) -> bytes:
        """Azure Blob-specific object download"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            
            # Download blob
            download_stream = await blob_client.download_blob()
            return await download_stream.readall()
        except AzureError as e:
            logger.error(f"Azure Blob download failed for key {key}: {e}")
            raise
    
    async def _delete_object(self, key: str, version_id: str | None = None) -> None:
        """Azure Blob-specific object deletion"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            await blob_client.delete_blob()
        except AzureError as e:
            logger.error(f"Azure Blob deletion failed for key {key}: {e}")
            raise
    
    async def _head_object(self, key: str, version_id: str | None = None) -> Dict[str, Any]:
        """Azure Blob-specific object metadata"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            properties = await blob_client.get_blob_properties()
            
            return {
                'size_bytes': properties.size,
                'content_type': properties.content_settings.content_type,
                'etag': properties.etag,
                'last_modified': properties.last_modified,
                'metadata': properties.metadata,
                'version_id': None,
                'tier': properties.blob_tier
            }
        except AzureError as e:
            logger.error(f"Azure Blob head failed for key {key}: {e}")
            raise
    
    async def _presign_put(self, key: str, content_type: str, expires_s: int, metadata: dict) -> str:
        """Azure Blob-specific presigned upload URL using SAS token"""
        try:
            # Generate SAS token for upload
            sas_token = generate_blob_sas(
                account_name=self.account_name or self.blob_service_client.account_name,
                container_name=self.container_name,
                blob_name=key,
                account_key=self.account_key,
                permission=BlobSasPermissions(write=True, create=True),
                expiry=datetime.now(timezone.utc) + timedelta(seconds=expires_s),
                protocol='https'
            )
            
            # Build URL
            account_url = self.blob_service_client.account_url
            return f"{account_url}/{self.container_name}/{key}?{sas_token}"
        except Exception as e:
            logger.error(f"Azure Blob presigned upload URL generation failed for key {key}: {e}")
            raise
    
    async def _presign_get(self, key: str, expires_s: int, version_id: str | None = None) -> str:
        """Azure Blob-specific presigned download URL using SAS token"""
        try:
            # Generate SAS token for download
            sas_token = generate_blob_sas(
                account_name=self.account_name or self.blob_service_client.account_name,
                container_name=self.container_name,
                blob_name=key,
                account_key=self.account_key,
                permission=BlobSasPermissions(read=True),
                expiry=datetime.now(timezone.utc) + timedelta(seconds=expires_s),
                protocol='https'
            )
            
            # Build URL
            account_url = self.blob_service_client.account_url
            return f"{account_url}/{self.container_name}/{key}?{sas_token}"
        except Exception as e:
            logger.error(f"Azure Blob presigned download URL generation failed for key {key}: {e}")
            raise
    
    # Azure Blob-specific methods
    async def set_blob_tier(self, key: str, tier: str) -> bool:
        """Set blob access tier (Hot, Cool, Archive)"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            await blob_client.set_standard_blob_tier(tier)
            return True
        except AzureError as e:
            logger.error(f"Failed to set blob tier for {key}: {e}")
            return False
    
    async def get_blob_tier(self, key: str) -> Optional[str]:
        """Get blob access tier"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            properties = await blob_client.get_blob_properties()
            return properties.blob_tier
        except AzureError as e:
            logger.error(f"Failed to get blob tier for {key}: {e}")
            return None
    
    async def copy_blob(self, src_key: str, dest_key: str, metadata: Dict[str, str] = None) -> bool:
        """Copy blob within Azure Blob Storage"""
        try:
            src_blob_client = self.container_client.get_blob_client(src_key)
            dest_blob_client = self.container_client.get_blob_client(dest_key)
            
            # Start copy operation
            copy_source = src_blob_client.url
            await dest_blob_client.start_copy_from_url(copy_source)
            
            # Update metadata if provided
            if metadata:
                await dest_blob_client.set_blob_metadata(metadata)
            
            return True
        except AzureError as e:
            logger.error(f"Failed to copy blob from {src_key} to {dest_key}: {e}")
            return False
    
    async def list_blobs(self, prefix: str = "", delimiter: str = "/", max_results: int = 1000) -> List[Dict[str, Any]]:
        """List blobs in container"""
        try:
            blobs = []
            async for blob in self.container_client.list_blobs(
                name_starts_with=prefix,
                delimiter=delimiter,
                max_results=max_results
            ):
                blobs.append({
                    'name': blob.name,
                    'size': blob.size,
                    'last_modified': blob.last_modified,
                    'etag': blob.etag,
                    'tier': blob.blob_tier
                })
            
            return blobs
        except AzureError as e:
            logger.error(f"Failed to list blobs: {e}")
            return []
    
    async def get_container_properties(self) -> Dict[str, Any]:
        """Get container properties"""
        try:
            properties = await self.container_client.get_container_properties()
            
            return {
                'name': properties.name,
                'last_modified': properties.last_modified,
                'etag': properties.etag,
                'lease_status': properties.lease.status if properties.lease else None,
                'public_access': properties.public_access
            }
        except AzureError as e:
            logger.error(f"Failed to get container properties: {e}")
            return {}
    
    async def set_container_metadata(self, metadata: Dict[str, str]) -> bool:
        """Set container metadata"""
        try:
            await self.container_client.set_container_metadata(metadata)
            return True
        except AzureError as e:
            logger.error(f"Failed to set container metadata: {e}")
            return False
    
    async def get_blob_metadata(self, key: str) -> Dict[str, str]:
        """Get blob metadata"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            properties = await blob_client.get_blob_properties()
            return properties.metadata or {}
        except AzureError as e:
            logger.error(f"Failed to get blob metadata for {key}: {e}")
            return {}
    
    async def set_blob_metadata(self, key: str, metadata: Dict[str, str]) -> bool:
        """Set blob metadata"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            await blob_client.set_blob_metadata(metadata)
            return True
        except AzureError as e:
            logger.error(f"Failed to set blob metadata for {key}: {e}")
            return False
    
    async def get_blob_tags(self, key: str) -> Dict[str, str]:
        """Get blob tags"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            tags = await blob_client.get_blob_tags()
            return tags or {}
        except AzureError as e:
            logger.error(f"Failed to get blob tags for {key}: {e}")
            return {}
    
    async def set_blob_tags(self, key: str, tags: Dict[str, str]) -> bool:
        """Set blob tags"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            await blob_client.set_blob_tags(tags)
            return True
        except AzureError as e:
            logger.error(f"Failed to set blob tags for {key}: {e}")
            return False
    
    async def create_snapshot(self, key: str) -> Optional[str]:
        """Create a snapshot of a blob"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            snapshot = await blob_client.create_snapshot()
            return snapshot['snapshot']
        except AzureError as e:
            logger.error(f"Failed to create snapshot for {key}: {e}")
            return None
    
    async def delete_snapshot(self, key: str, snapshot_id: str) -> bool:
        """Delete a blob snapshot"""
        try:
            blob_client = self.container_client.get_blob_client(key)
            await blob_client.delete_blob(delete_snapshots='include')
            return True
        except AzureError as e:
            logger.error(f"Failed to delete snapshot for {key}: {e}")
            return False 