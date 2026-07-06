"""
Base Storage Provider Interface

Defines the core interface and data structures for storage providers.
All storage providers must implement this interface.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, BinaryIO, List, Union
from dataclasses import dataclass
from datetime import datetime, timezone
import asyncio
import logging

logger = logging.getLogger(__name__)

@dataclass
class StorageObjectRef:
    """Reference to a stored object with metadata"""
    key: str
    size: int
    content_type: str
    last_modified: datetime
    etag: Optional[str] = None
    metadata: Optional[Dict[str, str]] = None
    version_id: Optional[str] = None

@dataclass
class UploadResult:
    """Result of an upload operation"""
    success: bool
    key: str
    size: int
    etag: Optional[str] = None
    version_id: Optional[str] = None
    error_message: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None

class BaseStorageProvider(ABC):
    """Base interface for all storage providers"""
    
    def __init__(self):
        self.name = self.__class__.__name__
        self.is_configured = False
        self.config = {}
        
        # Provider capabilities
        self.supports_multipart = False
        self.supports_versioning = False
        self.max_file_size = 0
        self.supports_encryption = False
        self.supports_compression = False
        
        # Performance settings
        self.chunk_size = 8 * 1024 * 1024  # 8MB default
        self.max_concurrent_uploads = 5
        self.retry_attempts = 3
        self.timeout = 300  # 5 minutes
        
        # Monitoring
        self.request_id = None
        self.operation_start = None
    
    @abstractmethod
    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure the storage provider with connection details"""
        pass
    
    @abstractmethod
    async def upload_file(self, file_data: BinaryIO, key: str, 
                         content_type: str = None, metadata: Dict[str, str] = None) -> UploadResult:
        """Upload a file to storage"""
        pass
    
    @abstractmethod
    async def download_file(self, key: str) -> Optional[BinaryIO]:
        """Download a file from storage"""
        pass
    
    @abstractmethod
    async def delete_file(self, key: str) -> bool:
        """Delete a file from storage"""
        pass
    
    @abstractmethod
    async def file_exists(self, key: str) -> bool:
        """Check if a file exists in storage"""
        pass
    
    @abstractmethod
    async def get_file_info(self, key: str) -> Optional[StorageObjectRef]:
        """Get metadata for a file"""
        pass
    
    @abstractmethod
    async def list_files(self, prefix: str = "", limit: int = 1000) -> List[StorageObjectRef]:
        """List files with optional prefix filtering"""
        pass
    
    @abstractmethod
    async def copy_file(self, source_key: str, dest_key: str) -> bool:
        """Copy a file within the same storage"""
        pass
    
    @abstractmethod
    async def move_file(self, source_key: str, dest_key: str) -> bool:
        """Move a file within the same storage"""
        pass
    
    # Optional methods with default implementations
    async def upload_multipart(self, file_data: BinaryIO, key: str, 
                              content_type: str = None, metadata: Dict[str, str] = None) -> UploadResult:
        """Upload a file using multipart upload (if supported)"""
        if not self.supports_multipart:
            # Fall back to regular upload
            return await self.upload_file(file_data, key, content_type, metadata)
        
        # Default multipart implementation
        raise NotImplementedError(f"Multipart upload not implemented for {self.name}")
    
    async def get_presigned_url(self, key: str, operation: str = "GET", 
                               expires_in: int = 3600) -> Optional[str]:
        """Get a presigned URL for direct access (if supported)"""
        return None
    
    async def set_file_metadata(self, key: str, metadata: Dict[str, str]) -> bool:
        """Set metadata for a file (if supported)"""
        return False
    
    async def get_file_metadata(self, key: str) -> Dict[str, str]:
        """Get metadata for a file (if supported)"""
        return {}
    
    # Utility methods
    def _generate_request_id(self) -> str:
        """Generate a unique request ID for tracking"""
        import uuid
        return str(uuid.uuid4())
    
    def _start_operation(self) -> None:
        """Start timing an operation"""
        self.operation_start = datetime.now(timezone.utc)
        self.request_id = self._generate_request_id()
        logger.debug(f"Started operation {self.request_id} for {self.name}")
    
    def _end_operation(self, success: bool = True) -> None:
        """End timing an operation"""
        if self.operation_start:
            duration = (datetime.now(timezone.utc) - self.operation_start).total_seconds()
            status = "success" if success else "failed"
            logger.debug(f"Operation {self.request_id} completed with {status} in {duration:.3f}s")
    
    def _validate_config(self, required_keys: List[str]) -> None:
        """Validate that required configuration keys are present"""
        missing_keys = [key for key in required_keys if key not in self.config]
        if missing_keys:
            raise ValueError(f"Missing required configuration keys: {missing_keys}")
    
    def _sanitize_key(self, key: str) -> str:
        """Sanitize storage key to prevent injection attacks"""
        # Remove any path traversal attempts
        key = key.replace("..", "").replace("//", "/")
        # Ensure key starts with valid characters
        if key.startswith("/"):
            key = key[1:]
        return key
    
    def _get_content_type(self, filename: str, content_type: str = None) -> str:
        """Determine content type from filename or provided type"""
        if content_type:
            return content_type
        
        # Simple MIME type detection
        import mimetypes
        detected_type, _ = mimetypes.guess_type(filename)
        return detected_type or "application/octet-stream"
    
    async def health_check(self) -> bool:
        """Check if the storage provider is healthy and accessible"""
        try:
            # Try to list files with limit 1 to test connectivity
            await self.list_files(limit=1)
            return True
        except Exception as e:
            logger.error(f"Health check failed for {self.name}: {e}")
            return False
    
    def get_capabilities(self) -> Dict[str, Any]:
        """Get provider capabilities and configuration"""
        return {
            "name": self.name,
            "supports_multipart": self.supports_multipart,
            "supports_versioning": self.supports_versioning,
            "max_file_size": self.max_file_size,
            "supports_encryption": self.supports_encryption,
            "supports_compression": self.supports_compression,
            "chunk_size": self.chunk_size,
            "max_concurrent_uploads": self.max_concurrent_uploads,
            "retry_attempts": self.retry_attempts,
            "timeout": self.timeout,
            "is_configured": self.is_configured
        } 