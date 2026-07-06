"""
Common Storage Provider Mixin

Provides shared functionality and common operations for all storage providers.
This mixin is applied to all providers to ensure consistent behavior.
"""

import asyncio
import logging
from typing import Dict, Any, Optional, List, BinaryIO
from datetime import datetime, timedelta, timezone
from .base import StorageObjectRef, UploadResult

logger = logging.getLogger(__name__)

class StorageProviderMixin:
    """Mixin providing common storage operations and utilities"""
    
    async def upload_with_retry(self, file_data: BinaryIO, key: str, 
                               content_type: str = None, metadata: Dict[str, str] = None,
                               max_retries: int = None) -> UploadResult:
        """Upload file with automatic retry logic"""
        max_retries = max_retries or getattr(self, 'retry_attempts', 3)
        
        for attempt in range(max_retries + 1):
            try:
                self._start_operation()
                result = await self.upload_file(file_data, key, content_type, metadata)
                self._end_operation(success=result.success)
                
                if result.success:
                    return result
                
                # If upload failed but no exception, retry
                if attempt < max_retries:
                    await asyncio.sleep(2 ** attempt)  # Exponential backoff
                    continue
                    
            except Exception as e:
                logger.warning(f"Upload attempt {attempt + 1} failed for {key}: {e}")
                if attempt < max_retries:
                    await asyncio.sleep(2 ** attempt)
                    continue
                else:
                    self._end_operation(success=False)
                    return UploadResult(
                        success=False,
                        key=key,
                        size=0,
                        error_message=str(e)
                    )
        
        return UploadResult(
            success=False,
            key=key,
            size=0,
            error_message=f"Upload failed after {max_retries + 1} attempts"
        )
    
    async def download_with_retry(self, key: str, max_retries: int = None) -> Optional[BinaryIO]:
        """Download file with automatic retry logic"""
        max_retries = max_retries or getattr(self, 'retry_attempts', 3)
        
        for attempt in range(max_retries + 1):
            try:
                self._start_operation()
                result = await self.download_file(key)
                self._end_operation(success=result is not None)
                return result
                
            except Exception as e:
                logger.warning(f"Download attempt {attempt + 1} failed for {key}: {e}")
                if attempt < max_retries:
                    await asyncio.sleep(2 ** attempt)
                    continue
                else:
                    self._end_operation(success=False)
                    raise
        
        return None
    
    async def batch_upload(self, files: List[tuple], max_concurrent: int = None) -> List[UploadResult]:
        """Upload multiple files concurrently"""
        max_concurrent = max_concurrent or getattr(self, 'max_concurrent_uploads', 5)
        semaphore = asyncio.Semaphore(max_concurrent)
        
        async def upload_single(file_info):
            async with semaphore:
                file_data, key, content_type, metadata = file_info
                return await self.upload_with_retry(file_data, key, content_type, metadata)
        
        tasks = [upload_single(file_info) for file_info in files]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Handle any exceptions that occurred
        processed_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(f"Upload failed for file {i}: {result}")
                processed_results.append(UploadResult(
                    success=False,
                    key=files[i][1] if len(files[i]) > 1 else "unknown",
                    size=0,
                    error_message=str(result)
                ))
            else:
                processed_results.append(result)
        
        return processed_results
    
    async def batch_download(self, keys: List[str], max_concurrent: int = None) -> List[tuple]:
        """Download multiple files concurrently"""
        max_concurrent = max_concurrent or getattr(self, 'max_concurrent_uploads', 5)
        semaphore = asyncio.Semaphore(max_concurrent)
        
        async def download_single(key):
            async with semaphore:
                try:
                    result = await self.download_with_retry(key)
                    return (key, result, True, None)
                except Exception as e:
                    return (key, None, False, str(e))
        
        tasks = [download_single(key) for key in keys]
        results = await asyncio.gather(*tasks)
        
        return results
    
    async def batch_delete(self, keys: List[str], max_concurrent: int = None) -> List[tuple]:
        """Delete multiple files concurrently"""
        max_concurrent = max_concurrent or getattr(self, 'max_concurrent_uploads', 5)
        semaphore = asyncio.Semaphore(max_concurrent)
        
        async def delete_single(key):
            async with semaphore:
                try:
                    success = await self.delete_file(key)
                    return (key, success, None)
                except Exception as e:
                    return (key, False, str(e))
        
        tasks = [delete_single(key) for key in keys]
        results = await asyncio.gather(*tasks)
        
        return results
    
    async def list_files_recursive(self, prefix: str = "", max_depth: int = 10) -> List[StorageObjectRef]:
        """List files recursively with depth limit"""
        all_files = []
        current_prefix = prefix
        depth = 0
        
        while depth < max_depth:
            files = await self.list_files(current_prefix, limit=1000)
            
            if not files:
                break
            
            # Add files at current level
            all_files.extend(files)
            
            # Find subdirectories for next iteration
            subdirs = set()
            for file_ref in files:
                key = file_ref.key
                if key.startswith(current_prefix):
                    remaining = key[len(current_prefix):]
                    if remaining.startswith('/'):
                        remaining = remaining[1:]
                    if '/' in remaining:
                        subdir = remaining.split('/')[0]
                        subdirs.add(f"{current_prefix}{subdir}/")
            
            if not subdirs:
                break
            
            # Continue with subdirectories
            current_prefix = list(subdirs)[0]
            depth += 1
        
        return all_files
    
    async def get_file_size(self, key: str) -> Optional[int]:
        """Get file size without downloading the entire file"""
        try:
            file_info = await self.get_file_info(key)
            return file_info.size if file_info else None
        except Exception as e:
            logger.warning(f"Failed to get file size for {key}: {e}")
            return None
    
    async def file_is_empty(self, key: str) -> bool:
        """Check if a file is empty"""
        size = await self.get_file_size(key)
        return size == 0 if size is not None else False
    
    async def get_file_age(self, key: str) -> Optional[timedelta]:
        """Get the age of a file"""
        try:
            file_info = await self.get_file_info(key)
            if file_info and file_info.last_modified:
                return datetime.now(timezone.utc) - file_info.last_modified
            return None
        except Exception as e:
            logger.warning(f"Failed to get file age for {key}: {e}")
            return None
    
    async def cleanup_old_files(self, prefix: str = "", max_age_days: int = 30) -> int:
        """Clean up files older than specified age"""
        try:
            files = await self.list_files(prefix)
            cutoff_date = datetime.now(timezone.utc) - timedelta(days=max_age_days)
            old_files = []
            
            for file_ref in files:
                if file_ref.last_modified and file_ref.last_modified < cutoff_date:
                    old_files.append(file_ref.key)
            
            if old_files:
                results = await self.batch_delete(old_files)
                deleted_count = sum(1 for _, success, _ in results if success)
                logger.info(f"Cleaned up {deleted_count}/{len(old_files)} old files")
                return deleted_count
            
            return 0
            
        except Exception as e:
            logger.error(f"Failed to cleanup old files: {e}")
            return 0
    
    def get_storage_usage(self, prefix: str = "") -> Dict[str, Any]:
        """Get storage usage statistics (if supported)"""
        # This is a placeholder - actual implementation depends on provider capabilities
        return {
            "total_files": 0,
            "total_size": 0,
            "average_file_size": 0,
            "oldest_file": None,
            "newest_file": None
        }
    
    async def validate_storage(self) -> Dict[str, Any]:
        """Validate storage configuration and connectivity"""
        results = {
            "provider": self.name,
            "configured": self.is_configured,
            "health_check": False,
            "capabilities": self.get_capabilities(),
            "errors": []
        }
        
        try:
            # Test basic connectivity
            results["health_check"] = await self.health_check()
            
            # Test basic operations if health check passes
            if results["health_check"]:
                # Test list operation
                try:
                    files = await self.list_files(limit=1)
                    results["list_operation"] = "success"
                    results["file_count"] = len(files)
                except Exception as e:
                    results["list_operation"] = "failed"
                    results["errors"].append(f"List operation failed: {e}")
                
        except Exception as e:
            results["errors"].append(f"Validation failed: {e}")
        
        return results 