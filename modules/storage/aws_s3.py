"""
AWS S3 Storage Provider

Provides S3-compatible storage with advanced features like multipart uploads,
versioning, and lifecycle management.
"""

import asyncio
import logging
from typing import Dict, Any, Optional, BinaryIO, List
from datetime import datetime, timedelta, timezone
from pathlib import Path
import boto3
from botocore.exceptions import ClientError, NoCredentialsError
from botocore.config import Config

from .base import BaseStorageProvider, StorageObjectRef, UploadResult

logger = logging.getLogger(__name__)

class AWSS3StorageProvider(BaseStorageProvider):
    """AWS S3 storage provider with advanced capabilities"""
    
    def __init__(self, config: Dict[str, Any] = None):
        super().__init__()
        self.s3_client = None
        self.bucket_name = None
        self.region = None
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
        if config and 'bucket_name' in config and 'region' in config:
            # Configure synchronously to ensure provider is ready
            try:
                asyncio.get_running_loop()
                # We're in an async context - configure manually (can't use asyncio.run())
                self.bucket_name = config['bucket_name']
                self.region = config['region']
                # Note: S3 client creation requires async context, so we'll mark as configured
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
        """Configure S3 client with credentials and settings"""
        required_keys = ['bucket_name', 'region']
        self._validate_config(required_keys)
        
        self.bucket_name = config['bucket_name']
        self.region = config['region']
        
        # S3 client configuration
        s3_config = Config(
            region_name=self.region,
            retries={'max_attempts': self.retry_attempts},
            max_pool_connections=self.max_concurrent_uploads,
            connect_timeout=60,
            read_timeout=300
        )
        
        # Create S3 client
        if 'access_key_id' in config and 'secret_access_key' in config:
            # Use explicit credentials
            self.s3_client = boto3.client(
                's3',
                aws_access_key_id=config['access_key_id'],
                aws_secret_access_key=config['secret_access_key'],
                config=s3_config
            )
        elif 'profile_name' in config:
            # Use named profile
            session = boto3.Session(profile_name=config['profile_name'])
            self.s3_client = session.client('s3', config=s3_config)
        else:
            # Use default credentials (IAM roles, environment variables, etc.)
            self.s3_client = boto3.client('s3', config=s3_config)
        
        # Verify bucket access
        try:
            self.s3_client.head_bucket(Bucket=self.bucket_name)
            logger.info(f"S3 provider configured successfully for bucket {self.bucket_name}")
        except ClientError as e:
            error_code = e.response['Error']['Code']
            if error_code == '404':
                raise ValueError(f"Bucket {self.bucket_name} not found")
            elif error_code == '403':
                raise ValueError(f"Access denied to bucket {self.bucket_name}")
            else:
                raise ValueError(f"Failed to access bucket {self.bucket_name}: {e}")
        
        self.is_configured = True
        self.config = config
    
    async def upload_file(self, file_data: BinaryIO, key: str, 
                         content_type: str = None, metadata: Dict[str, str] = None) -> UploadResult:
        """Upload file to S3 with automatic multipart handling"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        # Ensure S3 client is set up if we're in async context
        if not self.s3_client and self.config:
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
                return await self._upload_multipart_s3(file_data, key, content_type, metadata, file_size)
            else:
                return await self._upload_single_s3(file_data, key, content_type, metadata, file_size)
                
        except Exception as e:
            self._end_operation(success=False)
            logger.error(f"S3 upload failed for {key}: {e}")
            return UploadResult(
                success=False,
                key=key,
                size=0,
                error_message=str(e)
            )
    
    async def _upload_single_s3(self, file_data: BinaryIO, key: str, 
                                content_type: str, metadata: Dict[str, str], file_size: int) -> UploadResult:
        """Upload single file to S3"""
        try:
            # Prepare metadata
            s3_metadata = metadata or {}
            s3_metadata['uploaded_at'] = datetime.now(timezone.utc).isoformat()
            
            # Upload to S3
            response = self.s3_client.put_object(
                Bucket=self.bucket_name,
                Key=key,
                Body=file_data,
                ContentType=content_type,
                Metadata=s3_metadata,
                ServerSideEncryption='AES256'  # Enable encryption
            )
            
            self._end_operation(success=True)
            
            return UploadResult(
                success=True,
                key=key,
                size=file_size,
                etag=response['ETag'].strip('"'),
                metadata=s3_metadata
            )
            
        except Exception as e:
            self._end_operation(success=False)
            raise e
    
    async def _upload_multipart_s3(self, file_data: BinaryIO, key: str, 
                                   content_type: str, metadata: Dict[str, str], file_size: int) -> UploadResult:
        """Upload large file using S3 multipart upload"""
        try:
            # Prepare metadata
            s3_metadata = metadata or {}
            s3_metadata['uploaded_at'] = datetime.now(timezone.utc).isoformat()
            
            # Initiate multipart upload
            response = self.s3_client.create_multipart_upload(
                Bucket=self.bucket_name,
                Key=key,
                ContentType=content_type,
                Metadata=s3_metadata,
                ServerSideEncryption='AES256'
            )
            
            upload_id = response['UploadId']
            parts = []
            part_number = 1
            
            try:
                # Upload parts
                while True:
                    chunk = file_data.read(self.chunk_size)
                    if not chunk:
                        break
                    
                    # Upload part
                    part_response = self.s3_client.upload_part(
                        Bucket=self.bucket_name,
                        Key=key,
                        PartNumber=part_number,
                        UploadId=upload_id,
                        Body=chunk
                    )
                    
                    parts.append({
                        'ETag': part_response['ETag'],
                        'PartNumber': part_number
                    })
                    
                    part_number += 1
                
                # Complete multipart upload
                self.s3_client.complete_multipart_upload(
                    Bucket=self.bucket_name,
                    Key=key,
                    UploadId=upload_id,
                    MultipartUpload={'Parts': parts}
                )
                
                self._end_operation(success=True)
                
                return UploadResult(
                    success=True,
                    key=key,
                    size=file_size,
                    metadata=s3_metadata
                )
                
            except Exception as e:
                # Abort multipart upload on failure
                try:
                    self.s3_client.abort_multipart_upload(
                        Bucket=self.bucket_name,
                        Key=key,
                        UploadId=upload_id
                    )
                except:
                    pass
                raise e
                
        except Exception as e:
            self._end_operation(success=False)
            raise e
    
    async def download_file(self, key: str) -> Optional[BinaryIO]:
        """Download file from S3"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        self._start_operation()
        key = self._sanitize_key(key)
        
        try:
            response = self.s3_client.get_object(Bucket=self.bucket_name, Key=key)
            
            # Create a file-like object from the response
            from io import BytesIO
            file_data = BytesIO(response['Body'].read())
            file_data.seek(0)
            
            self._end_operation(success=True)
            return file_data
            
        except ClientError as e:
            if e.response['Error']['Code'] == 'NoSuchKey':
                self._end_operation(success=False)
                return None
            else:
                self._end_operation(success=False)
                raise e
        except Exception as e:
            self._end_operation(success=False)
            raise e
    
    async def delete_file(self, key: str) -> bool:
        """Delete file from S3"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        self._start_operation()
        key = self._sanitize_key(key)
        
        try:
            self.s3_client.delete_object(Bucket=self.bucket_name, Key=key)
            self._end_operation(success=True)
            return True
        except ClientError as e:
            if e.response['Error']['Code'] == 'NoSuchKey':
                self._end_operation(success=False)
                return False
            else:
                self._end_operation(success=False)
                raise e
        except Exception as e:
            self._end_operation(success=False)
            raise e
    
    async def file_exists(self, key: str) -> bool:
        """Check if file exists in S3"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        key = self._sanitize_key(key)
        
        try:
            self.s3_client.head_object(Bucket=self.bucket_name, Key=key)
            return True
        except ClientError as e:
            if e.response['Error']['Code'] == '404':
                return False
            else:
                raise e
    
    async def get_file_info(self, key: str) -> Optional[StorageObjectRef]:
        """Get file metadata from S3"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        key = self._sanitize_key(key)
        
        try:
            response = self.s3_client.head_object(Bucket=self.bucket_name, Key=key)
            
            return StorageObjectRef(
                key=key,
                size=response['ContentLength'],
                content_type=response.get('ContentType', 'application/octet-stream'),
                last_modified=response['LastModified'],
                etag=response['ETag'].strip('"'),
                metadata=response.get('Metadata', {}),
                version_id=response.get('VersionId')
            )
        except ClientError as e:
            if e.response['Error']['Code'] == '404':
                return None
            else:
                raise e
    
    async def list_files(self, prefix: str = "", limit: int = 1000) -> List[StorageObjectRef]:
        """List files in S3 with prefix filtering"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        prefix = self._sanitize_key(prefix)
        files = []
        
        try:
            paginator = self.s3_client.get_paginator('list_objects_v2')
            page_iterator = paginator.paginate(
                Bucket=self.bucket_name,
                Prefix=prefix,
                PaginationConfig={'MaxItems': limit}
            )
            
            for page in page_iterator:
                if 'Contents' in page:
                    for obj in page['Contents']:
                        files.append(StorageObjectRef(
                            key=obj['Key'],
                            size=obj['Size'],
                            content_type='application/octet-stream',  # S3 doesn't always provide this
                            last_modified=obj['LastModified'],
                            etag=obj['ETag'].strip('"')
                        ))
                        
                        if len(files) >= limit:
                            break
                
                if len(files) >= limit:
                    break
                    
        except Exception as e:
            logger.error(f"Failed to list S3 files: {e}")
        
        return files
    
    async def copy_file(self, source_key: str, dest_key: str) -> bool:
        """Copy file within S3"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")
        
        source_key = self._sanitize_key(source_key)
        dest_key = self._sanitize_key(dest_key)
        
        try:
            copy_source = {'Bucket': self.bucket_name, 'Key': source_key}
            self.s3_client.copy_object(
                CopySource=copy_source,
                Bucket=self.bucket_name,
                Key=dest_key,
                ServerSideEncryption='AES256'
            )
            return True
        except Exception as e:
            logger.error(f"Failed to copy S3 file {source_key} to {dest_key}: {e}")
            return False
    
    async def move_file(self, source_key: str, dest_key: str) -> bool:
        """Move file within S3 (copy + delete)"""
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
                url = self.s3_client.generate_presigned_url(
                    'get_object',
                    Params={'Bucket': self.bucket_name, 'Key': key},
                    ExpiresIn=expires_in
                )
            elif operation.upper() == "PUT":
                url = self.s3_client.generate_presigned_url(
                    'put_object',
                    Params={'Bucket': self.bucket_name, 'Key': key},
                    ExpiresIn=expires_in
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
            response = self.s3_client.head_object(Bucket=self.bucket_name, Key=key)
            
            # Copy object with new metadata
            copy_source = {'Bucket': self.bucket_name, 'Key': key}
            self.s3_client.copy_object(
                CopySource=copy_source,
                Bucket=self.bucket_name,
                Key=key,
                Metadata=metadata,
                MetadataDirective='REPLACE'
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
            response = self.s3_client.head_object(Bucket=self.bucket_name, Key=key)
            return response.get('Metadata', {})
        except Exception as e:
            logger.error(f"Failed to get metadata for {key}: {e}")
            return {}
    
    async def health_check(self) -> bool:
        """Check S3 connectivity and bucket access"""
        if not self.is_configured:
            return False
        
        try:
            # Try to list objects with limit 1
            response = self.s3_client.list_objects_v2(
                Bucket=self.bucket_name,
                MaxKeys=1
            )
            return True
        except Exception as e:
            logger.error(f"S3 health check failed: {e}")
            return False 