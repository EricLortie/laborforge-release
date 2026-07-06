"""
MinIO Storage Provider

Provides MinIO (S3-compatible) storage with local/self-hosted capabilities.
Supports all S3 features including multipart uploads and versioning.
"""

import asyncio
import logging
from typing import Dict, Any, Optional, BinaryIO, List
from datetime import datetime, timedelta, timezone
from minio import Minio
from minio.error import S3Error

from .base import BaseStorageProvider, StorageObjectRef, UploadResult

logger = logging.getLogger(__name__)

class MinIOStorageProvider(BaseStorageProvider):
    """MinIO storage provider with S3-compatible API"""
    
    def __init__(self, config: Dict[str, Any] = None):
        super().__init__()
        self.minio_client = None
        self.bucket_name = None
        self.endpoint = None
        self.config = config or {}
        
        # Enhanced capabilities
        self.supports_multipart = True
        self.supports_versioning = True
        self.max_file_size = 5 * 1024 * 1024 * 1024 * 1024  # 5TB
        self.supports_encryption = True
        self.supports_compression = True
        
        # Performance settings
        self.chunk_size = 8 * 1024 * 1024  # 8MB for multipart
        self.max_concurrent_uploads = 10
        self.retry_attempts = 5
        self.timeout = 300
        
        # Auto-configure if config is provided
        if config and 'endpoint' in config and ('bucket_name' in config or 'bucket' in config):
            # Configure synchronously to ensure provider is ready
            try:
                asyncio.get_running_loop()
                # We're in an async context - configure manually (can't use asyncio.run())
                self.endpoint = config['endpoint']
                self.bucket_name = config.get('bucket_name') or config.get('bucket')
                # Note: MinIO client creation requires async context, so we'll mark as configured
                # but the actual client setup will happen in the first async operation
                self.is_configured = True
                self.config = config
            except RuntimeError:
                # No running event loop - safe to use asyncio.run()
                asyncio.run(self._configure_async(config))
    
    async def _configure_async(self, config: Dict[str, Any]) -> None:
        """Internal async configuration method"""
        await self.configure(config)
    
    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure MinIO client with connection details"""
        # Seed configs use `bucket`; accept both spellings.
        if 'bucket_name' not in config and 'bucket' in config:
            config = {**config, 'bucket_name': config['bucket']}
        required_keys = ['endpoint', 'bucket_name', 'access_key', 'secret_key']
        self._validate_config(required_keys)

        # The Minio SDK wants a bare host:port; seed configs carry a URL.
        # Derive `secure` from the scheme unless explicitly overridden.
        # YAML seeds may carry secure as the string "false" — coerce it.
        endpoint = config['endpoint']
        secure = config.get('secure')
        if isinstance(secure, str):
            secure = secure.strip().lower() in ('1', 'true', 'yes', 'on')
        if endpoint.startswith('https://'):
            endpoint = endpoint[len('https://'):]
            secure = True if secure is None else secure
        elif endpoint.startswith('http://'):
            endpoint = endpoint[len('http://'):]
            secure = False if secure is None else secure
        elif secure is None:
            secure = True
        endpoint = endpoint.rstrip('/')

        self.endpoint = endpoint
        self.bucket_name = config['bucket_name']

        # MinIO client configuration
        self.minio_client = Minio(
            endpoint=endpoint,
            access_key=config['access_key'],
            secret_key=config['secret_key'],
            secure=secure,
            region=config.get('region', 'us-east-1')
        )
        
        # Verify bucket access and create if needed
        try:
            if not self.minio_client.bucket_exists(self.bucket_name):
                if config.get('create_bucket', False):
                    self.minio_client.make_bucket(self.bucket_name)
                    logger.info(f"Created MinIO bucket: {self.bucket_name}")
                else:
                    raise ValueError(f"Bucket {self.bucket_name} does not exist and auto-creation is disabled")
            
            # Test bucket access (list_objects is lazy; pull one item)
            next(iter(self.minio_client.list_objects(self.bucket_name)), None)
            logger.info(f"MinIO provider configured successfully for bucket {self.bucket_name}")
            
        except S3Error as e:
            raise ValueError(f"Failed to access MinIO bucket {self.bucket_name}: {e}")
        
        self.is_configured = True
        self.config = config
    
    async def upload_file(self, file_data: BinaryIO, key: str, 
                         content_type: str = None, metadata: Dict[str, str] = None) -> UploadResult:
        """Upload file to MinIO with automatic multipart handling"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        # Ensure MinIO client is set up if we're in async context
        if not self.minio_client and self.config:
            await self.configure(self.config)
        
        self._start_operation()
        key = self._sanitize_key(key)
        content_type = self._get_content_type(key, content_type)
        
        try:
            # Check file size for multipart decision
            file_data.seek(0, 2)  # Seek to end
            file_size = file_data.tell()
            file_data.seek(0)  # Reset to beginning
            
            if file_size > self.chunk_size:
                return await self._upload_multipart_minio(file_data, key, content_type, metadata, file_size)
            else:
                return await self._upload_single_minio(file_data, key, content_type, metadata, file_size)
                
        except Exception as e:
            self._end_operation(success=False)
            logger.error(f"MinIO upload failed for {key}: {e}")
            return UploadResult(
                success=False,
                key=key,
                size=0,
                error_message=str(e)
            )
    
    async def _upload_single_minio(self, file_data: BinaryIO, key: str, 
                                   content_type: str, metadata: Dict[str, str], file_size: int) -> UploadResult:
        """Upload single file to MinIO"""
        try:
            # Prepare metadata
            minio_metadata = metadata or {}
            minio_metadata['uploaded_at'] = datetime.now(timezone.utc).isoformat()
            
            # Upload to MinIO
            result = self.minio_client.put_object(
                bucket_name=self.bucket_name,
                object_name=key,
                data=file_data,
                length=file_size,
                content_type=content_type,
                metadata=minio_metadata
            )
            
            self._end_operation(success=True)
            
            return UploadResult(
                success=True,
                key=key,
                size=file_size,
                etag=result.etag,
                metadata=minio_metadata
            )
            
        except Exception as e:
            self._end_operation(success=False)
            raise e
    
    async def _upload_multipart_minio(self, file_data: BinaryIO, key: str, 
                                      content_type: str, metadata: Dict[str, str], file_size: int) -> UploadResult:
        """Upload large file using MinIO multipart upload"""
        try:
            # Prepare metadata
            minio_metadata = metadata or {}
            minio_metadata['uploaded_at'] = datetime.now(timezone.utc).isoformat()
            
            # Initiate multipart upload
            upload_id = self.minio_client.initiate_multipart_upload(
                bucket_name=self.bucket_name,
                object_name=key,
                content_type=content_type,
                metadata=minio_metadata
            )
            
            parts = []
            part_number = 1
            
            try:
                # Upload parts
                while True:
                    chunk = file_data.read(self.chunk_size)
                    if not chunk:
                        break
                    
                    # Upload part
                    part_result = self.minio_client.put_object_part(
                        bucket_name=self.bucket_name,
                        object_name=key,
                        upload_id=upload_id,
                        part_number=part_number,
                        data=chunk,
                        length=len(chunk)
                    )
                    
                    parts.append({
                        'etag': part_result.etag,
                        'part_number': part_number
                    })
                    
                    part_number += 1
                
                # Complete multipart upload
                result = self.minio_client.complete_multipart_upload(
                    bucket_name=self.bucket_name,
                    object_name=key,
                    upload_id=upload_id,
                    parts=parts
                )
                
                self._end_operation(success=True)
                
                return UploadResult(
                    success=True,
                    key=key,
                    size=file_size,
                    etag=result.etag,
                    metadata=minio_metadata
                )
                
            except Exception as e:
                # Abort multipart upload on failure
                try:
                    self.minio_client.abort_multipart_upload(
                        bucket_name=self.bucket_name,
                        object_name=key,
                        upload_id=upload_id
                    )
                except:
                    pass
                raise e
                
        except Exception as e:
            self._end_operation(success=False)
            raise e
    
    async def download_file(self, key: str) -> Optional[BinaryIO]:
        """Download file from MinIO"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        self._start_operation()
        key = self._sanitize_key(key)
        
        try:
            response = self.minio_client.get_object(
                bucket_name=self.bucket_name,
                object_name=key
            )
            
            # Create a file-like object from the response
            from io import BytesIO
            file_data = BytesIO(response.read())
            file_data.seek(0)
            
            self._end_operation(success=True)
            return file_data
            
        except S3Error as e:
            if e.code == 'NoSuchKey':
                self._end_operation(success=False)
                return None
            else:
                self._end_operation(success=False)
                raise e
        except Exception as e:
            self._end_operation(success=False)
            raise e
    
    async def delete_file(self, key: str) -> bool:
        """Delete file from MinIO"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        self._start_operation()
        key = self._sanitize_key(key)
        
        try:
            self.minio_client.remove_object(bucket_name=self.bucket_name, object_name=key)
            self._end_operation(success=True)
            return True
        except S3Error as e:
            if e.code == 'NoSuchKey':
                self._end_operation(success=False)
                return False
            else:
                self._end_operation(success=False)
                raise e
        except Exception as e:
            self._end_operation(success=False)
            raise e
    
    async def file_exists(self, key: str) -> bool:
        """Check if file exists in MinIO"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        key = self._sanitize_key(key)
        
        try:
            self.minio_client.stat_object(bucket_name=self.bucket_name, object_name=key)
            return True
        except S3Error as e:
            if e.code == 'NoSuchKey':
                return False
            else:
                raise e
        except Exception as e:
            logger.error(f"Error checking file existence for {key}: {e}")
            return False
    
    async def get_file_info(self, key: str) -> Optional[StorageObjectRef]:
        """Get file metadata from MinIO"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        key = self._sanitize_key(key)
        
        try:
            stat = self.minio_client.stat_object(bucket_name=self.bucket_name, object_name=key)
            
            return StorageObjectRef(
                key=key,
                size=stat.size,
                content_type=stat.content_type or 'application/octet-stream',
                last_modified=stat.last_modified,
                etag=stat.etag,
                metadata=stat.metadata or {},
                version_id=getattr(stat, 'version_id', None)
            )
        except S3Error as e:
            if e.code == 'NoSuchKey':
                return None
            else:
                raise e
        except Exception as e:
            logger.error(f"Error getting file info for {key}: {e}")
            return None
    
    async def list_files(self, prefix: str = "", limit: int = 1000) -> List[StorageObjectRef]:
        """List files in MinIO with prefix filtering"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        prefix = self._sanitize_key(prefix)
        files = []
        
        try:
            import itertools
            objects = self.minio_client.list_objects(
                bucket_name=self.bucket_name,
                prefix=prefix,
            )

            for obj in itertools.islice(objects, limit):
                files.append(StorageObjectRef(
                    key=obj.object_name,
                    size=obj.size,
                    content_type='application/octet-stream',  # MinIO doesn't always provide this
                    last_modified=obj.last_modified,
                    etag=obj.etag
                ))
                
                if len(files) >= limit:
                    break
                    
        except Exception as e:
            logger.error(f"Failed to list MinIO files: {e}")
        
        return files
    
    async def copy_file(self, source_key: str, dest_key: str) -> bool:
        """Copy file within MinIO"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        source_key = self._sanitize_key(source_key)
        dest_key = self._sanitize_key(dest_key)
        
        try:
            # MinIO copy operation
            self.minio_client.copy_object(
                bucket_name=self.bucket_name,
                object_name=dest_key,
                source=f"{self.bucket_name}/{source_key}"
            )
            return True
        except Exception as e:
            logger.error(f"Failed to copy MinIO file {source_key} to {dest_key}: {e}")
            return False
    
    async def move_file(self, source_key: str, dest_key: str) -> bool:
        """Move file within MinIO (copy + delete)"""
        if await self.copy_file(source_key, dest_key):
            return await self.delete_file(source_key)
        return False
    
    async def get_presigned_url(self, key: str, operation: str = "GET", 
                               expires_in: int = 3600) -> Optional[str]:
        """Get presigned URL for direct access"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        key = self._sanitize_key(key)
        
        try:
            if operation.upper() == "GET":
                url = self.minio_client.presigned_get_object(
                    bucket_name=self.bucket_name,
                    object_name=key,
                    expires=timedelta(seconds=expires_in)
                )
            elif operation.upper() == "PUT":
                url = self.minio_client.presigned_put_object(
                    bucket_name=self.bucket_name,
                    object_name=key,
                    expires=timedelta(seconds=expires_in)
                )
            else:
                raise ValueError(f"Unsupported operation: {operation}")
            
            return url
        except Exception as e:
            logger.error(f"Failed to generate presigned URL for {key}: {e}")
            return None
    
    async def set_file_metadata(self, key: str, metadata: Dict[str, str]) -> bool:
        """Set metadata for a file (requires copying the object)"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        key = self._sanitize_key(key)
        
        try:
            # Get current object
            stat = self.minio_client.stat_object(bucket_name=self.bucket_name, object_name=key)
            
            # Copy object with new metadata
            self.minio_client.copy_object(
                bucket_name=self.bucket_name,
                object_name=key,
                source=f"{self.bucket_name}/{key}",
                metadata=metadata,
                metadata_directive="REPLACE"
            )
            
            return True
        except Exception as e:
            logger.error(f"Failed to set metadata for {key}: {e}")
            return False
    
    async def get_file_metadata(self, key: str) -> Dict[str, str]:
        """Get metadata for a file"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        key = self._sanitize_key(key)
        
        try:
            stat = self.minio_client.stat_object(bucket_name=self.bucket_name, object_name=key)
            return stat.metadata or {}
        except Exception as e:
            logger.error(f"Failed to get metadata for {key}: {e}")
            return {}
    
    async def health_check(self) -> bool:
        """Check MinIO connectivity and bucket access"""
        if not self.is_configured:
            return False
        
        try:
            # Try to list one object (generator is lazy; force one fetch)
            next(iter(self.minio_client.list_objects(bucket_name=self.bucket_name)), None)
            return True
        except Exception as e:
            logger.error(f"MinIO health check failed: {e}")
            return False 