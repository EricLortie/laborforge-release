"""
Local Storage Provider

Provides local file system storage for development and testing.
"""

import os
import shutil
import tempfile
from typing import Dict, Any, Optional, BinaryIO, List
from datetime import datetime
from pathlib import Path
import logging
import asyncio

logger = logging.getLogger(__name__)

class LocalStorageProvider:
    """Local file system storage provider"""
    
    def __init__(self, config: Dict[str, Any] = None):
        self.name = "LocalStorageProvider"
        self.base_path = None
        self.is_configured = False
        self.config = config or {}
        
        # Provider capabilities
        self.supports_multipart = False
        self.supports_versioning = False
        self.max_file_size = 1024 * 1024 * 1024  # 1GB
        self.supports_encryption = False
        self.supports_compression = False
        
        # Performance settings
        self.chunk_size = 8 * 1024 * 1024  # 8MB default
        self.max_concurrent_uploads = 5
        self.retry_attempts = 3
        self.timeout = 300
        
        # Auto-configure if config is provided. Prefer storage_path because seeded
        # provider configs use it for tenant-isolated roots; base_path is legacy.
        path_key = 'storage_path' if config and 'storage_path' in config else 'base_path'
        if config and path_key in config:
            # Configure synchronously to ensure provider is ready
            try:
                asyncio.get_running_loop()
                # We're in an async context - configure manually (can't use asyncio.run())
                self.base_path = Path(config[path_key])
                self.base_path.mkdir(parents=True, exist_ok=True)
                self.is_configured = True
                self.config = config
            except RuntimeError:
                # No running event loop - safe to use asyncio.run()
                asyncio.run(self._configure_async(config))
    
    async def _configure_async(self, config: Dict[str, Any]) -> None:
        """Internal async configuration method"""
        await self.configure(config)
    
    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure local storage with base path"""
        # Accept both keys for compatibility, but prefer tenant-isolated storage_path.
        path_key = 'storage_path' if 'storage_path' in config else 'base_path'
        if path_key not in config:
            raise ValueError("Missing required configuration key: base_path or storage_path")
        
        self.base_path = Path(config[path_key])
        
        # Create base directory if it doesn't exist
        self.base_path.mkdir(parents=True, exist_ok=True)
        
        self.is_configured = True
        self.config = config
    
    async def upload_file(self, file_data: BinaryIO, key: str, 
                         content_type: str = None, metadata: Dict[str, str] = None) -> Dict[str, Any]:
        """Upload file to local storage"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        try:
            # Ensure file_data is at position 0 (in case it was read before)
            file_data.seek(0)
            
            # Create full file path
            file_path = self.base_path / key
            file_path.parent.mkdir(parents=True, exist_ok=True)
            
            # Copy file data
            with open(file_path, 'wb') as f:
                shutil.copyfileobj(file_data, f)
                # Force flush to disk before closing file handle
                f.flush()
                import os
                try:
                    os.fsync(f.fileno())
                except (OSError, AttributeError):
                    # Some file objects don't support fsync, that's okay
                    pass
            
            # Verify file was written (check size)
            file_size = file_path.stat().st_size
            if file_size == 0:
                logger.error(f"File uploaded but size is 0: {key} (path: {file_path})")
                if file_path.exists():
                    file_path.unlink()  # Remove empty file
                return {
                    "success": False,
                    "key": key,
                    "size": 0,
                    "error_message": "File upload resulted in 0-byte file"
                }
            
            logger.info(f"File uploaded successfully: {key} (path: {file_path}, size: {file_size} bytes)")
            
            return {
                "success": True,
                "key": key,
                "size": file_size,
                "metadata": metadata or {}
            }
            
        except Exception as e:
            return {
                "success": False,
                "key": key,
                "size": 0,
                "error_message": str(e)
            }
    
    async def download_file(self, key: str) -> Optional[BinaryIO]:
        """Download file from local storage"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        file_path = self.base_path / key
        if not file_path.exists():
            return None
        
        try:
            return open(file_path, 'rb')
        except Exception:
            return None
    
    async def delete_file(self, key: str) -> bool:
        """Delete file from local storage"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        file_path = self.base_path / key
        try:
            if file_path.exists():
                file_path.unlink()
                return True
            return False
        except Exception:
            return False
    
    async def file_exists(self, key: str) -> bool:
        """Check if file exists in local storage"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        file_path = self.base_path / key
        exists = file_path.exists()
        
        # Log for debugging if file doesn't exist but we expected it to
        if not exists:
            logger.warning(f"File does not exist: {file_path} (key: {key}, base_path: {self.base_path})")
        else:
            logger.debug(f"File exists: {file_path}")
        
        return exists
    
    async def get_file_info(self, key: str) -> Optional[Dict[str, Any]]:
        """Get file metadata from local storage"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        file_path = self.base_path / key
        if not file_path.exists():
            return None
        
        try:
            stat = file_path.stat()
            return {
                "key": key,
                "size": stat.st_size,
                "content_type": self._get_content_type(key),
                "last_modified": datetime.fromtimestamp(stat.st_mtime),
                "metadata": {}
            }
        except Exception:
            return None
    
    async def list_files(self, prefix: str = "", limit: int = 1000) -> List[Dict[str, Any]]:
        """List files in local storage"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        files = []
        prefix_path = self.base_path / prefix if prefix else self.base_path
        
        try:
            for file_path in prefix_path.rglob('*'):
                if file_path.is_file():
                    if len(files) >= limit:
                        break
                    
                    try:
                        stat = file_path.stat()
                        relative_key = str(file_path.relative_to(self.base_path))
                        files.append({
                            "key": relative_key,
                            "size": stat.st_size,
                            "content_type": self._get_content_type(relative_key),
                            "last_modified": datetime.fromtimestamp(stat.st_mtime),
                            "metadata": {}
                        })
                    except Exception:
                        continue
        except Exception:
            pass
        
        return files
    
    async def copy_file(self, source_key: str, dest_key: str) -> bool:
        """Copy file within local storage"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        source_path = self.base_path / source_key
        dest_path = self.base_path / dest_key
        
        try:
            if source_path.exists():
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_path, dest_path)
                return True
            return False
        except Exception:
            return False
    
    async def move_file(self, source_key: str, dest_key: str) -> bool:
        """Move file within local storage"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        source_path = self.base_path / source_key
        dest_path = self.base_path / dest_key
        
        try:
            if source_path.exists():
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source_path), str(dest_path))
                return True
            return False
        except Exception:
            return False
    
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