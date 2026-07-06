"""
Cloudflare R2 Storage Provider

Implements file storage using Cloudflare R2's S3-compatible API via boto3.
Provides global edge locations and cost-effective storage.
"""

import asyncio
import logging
from typing import Dict, Any, Optional, BinaryIO, List
from datetime import datetime, timezone
import boto3
from botocore.exceptions import ClientError
from botocore.config import Config

from .base import BaseStorageProvider, StorageObjectRef, UploadResult

logger = logging.getLogger(__name__)

class CloudflareR2StorageProvider(BaseStorageProvider):
    """Cloudflare R2 storage provider using the S3-compatible API"""

    def __init__(self, config: Dict[str, Any] = None):
        super().__init__()
        self.name = "cloudflare_r2"
        self.s3_client = None
        self.bucket = None
        self.account_id = None
        self.endpoint_url = None
        self.public_url = None
        self.config = config or {}

        # R2 capabilities
        self.supports_multipart = True
        self.supports_versioning = True
        self.max_file_size = 5 * 1024 * 1024 * 1024  # 5GB for R2

        # Performance settings
        self.chunk_size = 8 * 1024 * 1024  # 8MB for multipart
        self.max_concurrent_uploads = 10
        self.retry_attempts = 5
        self.timeout = 300

        # Auto-configure if config is provided
        if config and 'bucket' in config and 'account_id' in config:
            try:
                asyncio.get_running_loop()
                # We're in an async context - defer client creation to first async operation
                self.bucket = config['bucket']
                self.account_id = config['account_id']
                self.is_configured = True
                self.config = config
            except RuntimeError:
                # No running event loop - safe to use asyncio.run()
                asyncio.run(self.configure(config))

    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure R2 client with credentials and settings"""
        self.config = config
        required_keys = ['bucket', 'account_id', 'access_key_id', 'secret_access_key']
        self._validate_config(required_keys)

        self.bucket = config['bucket']
        self.account_id = config['account_id']

        # R2 S3-compatible endpoint
        self.endpoint_url = config.get(
            'endpoint_url',
            f"https://{self.account_id}.r2.cloudflarestorage.com"
        )

        # Public URL if a custom domain or public r2.dev access is configured
        if config.get('custom_domain'):
            self.public_url = f"https://{config['custom_domain']}"
        else:
            self.public_url = f"https://{self.bucket}.{self.account_id}.r2.dev"

        r2_config = Config(
            region_name='auto',  # R2 uses 'auto' region
            retries={'max_attempts': self.retry_attempts},
            max_pool_connections=self.max_concurrent_uploads,
            connect_timeout=60,
            read_timeout=300
        )

        self.s3_client = boto3.client(
            's3',
            endpoint_url=self.endpoint_url,
            aws_access_key_id=config['access_key_id'],
            aws_secret_access_key=config['secret_access_key'],
            config=r2_config
        )

        # Verify bucket access
        try:
            self.s3_client.head_bucket(Bucket=self.bucket)
            logger.info(f"Configured Cloudflare R2 provider for bucket {self.bucket}")
        except ClientError as e:
            error_code = e.response['Error']['Code']
            if error_code == '404':
                raise ValueError(f"Bucket {self.bucket} not found")
            elif error_code == '403':
                raise ValueError(f"Access denied to bucket {self.bucket}")
            else:
                raise ValueError(f"Failed to access bucket {self.bucket}: {e}")

        self.is_configured = True

    async def _ensure_client(self) -> None:
        """Create the R2 client if configuration was deferred (async-context init)"""
        if not self.s3_client and self.config:
            await self.configure(self.config)

    async def upload_file(self, file_data: BinaryIO, key: str,
                         content_type: str = None, metadata: Dict[str, str] = None) -> UploadResult:
        """Upload file to R2 with automatic multipart handling"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")

        await self._ensure_client()

        self._start_operation()
        key = self._sanitize_key(key)
        content_type = self._get_content_type(key, content_type)

        try:
            # Check file size for multipart decision
            file_data.seek(0, 2)  # Seek to end
            file_size = file_data.tell()
            file_data.seek(0)  # Reset to beginning

            if file_size > self.chunk_size:
                return await self._upload_multipart_r2(file_data, key, content_type, metadata, file_size)
            else:
                return await self._upload_single_r2(file_data, key, content_type, metadata, file_size)

        except Exception as e:
            self._end_operation(success=False)
            logger.error(f"R2 upload failed for {key}: {e}")
            return UploadResult(
                success=False,
                key=key,
                size=0,
                error_message=str(e)
            )

    async def _upload_single_r2(self, file_data: BinaryIO, key: str,
                                content_type: str, metadata: Dict[str, str], file_size: int) -> UploadResult:
        """Upload single file to R2"""
        try:
            r2_metadata = metadata or {}
            r2_metadata['uploaded_at'] = datetime.now(timezone.utc).isoformat()

            response = self.s3_client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=file_data,
                ContentType=content_type,
                Metadata=r2_metadata
            )

            self._end_operation(success=True)

            return UploadResult(
                success=True,
                key=key,
                size=file_size,
                etag=response['ETag'].strip('"'),
                version_id=response.get('VersionId'),
                metadata=r2_metadata
            )

        except Exception as e:
            self._end_operation(success=False)
            raise e

    async def _upload_multipart_r2(self, file_data: BinaryIO, key: str,
                                   content_type: str, metadata: Dict[str, str], file_size: int) -> UploadResult:
        """Upload large file using R2 multipart upload"""
        try:
            r2_metadata = metadata or {}
            r2_metadata['uploaded_at'] = datetime.now(timezone.utc).isoformat()

            response = self.s3_client.create_multipart_upload(
                Bucket=self.bucket,
                Key=key,
                ContentType=content_type,
                Metadata=r2_metadata
            )

            upload_id = response['UploadId']
            parts = []
            part_number = 1

            try:
                while True:
                    chunk = file_data.read(self.chunk_size)
                    if not chunk:
                        break

                    part_response = self.s3_client.upload_part(
                        Bucket=self.bucket,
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

                self.s3_client.complete_multipart_upload(
                    Bucket=self.bucket,
                    Key=key,
                    UploadId=upload_id,
                    MultipartUpload={'Parts': parts}
                )

                self._end_operation(success=True)

                return UploadResult(
                    success=True,
                    key=key,
                    size=file_size,
                    metadata=r2_metadata
                )

            except Exception as e:
                # Abort multipart upload on failure
                try:
                    self.s3_client.abort_multipart_upload(
                        Bucket=self.bucket,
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
        """Download file from R2"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")

        await self._ensure_client()

        self._start_operation()
        key = self._sanitize_key(key)

        try:
            response = self.s3_client.get_object(Bucket=self.bucket, Key=key)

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
        """Delete file from R2"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")

        await self._ensure_client()

        self._start_operation()
        key = self._sanitize_key(key)

        try:
            self.s3_client.delete_object(Bucket=self.bucket, Key=key)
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
        """Check if file exists in R2"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")

        await self._ensure_client()

        key = self._sanitize_key(key)

        try:
            self.s3_client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as e:
            if e.response['Error']['Code'] == '404':
                return False
            else:
                raise e

    async def get_file_info(self, key: str) -> Optional[StorageObjectRef]:
        """Get file metadata from R2"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")

        await self._ensure_client()

        key = self._sanitize_key(key)

        try:
            response = self.s3_client.head_object(Bucket=self.bucket, Key=key)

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
        """List files in R2 with prefix filtering"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")

        await self._ensure_client()

        prefix = self._sanitize_key(prefix)
        files = []

        try:
            paginator = self.s3_client.get_paginator('list_objects_v2')
            page_iterator = paginator.paginate(
                Bucket=self.bucket,
                Prefix=prefix,
                PaginationConfig={'MaxItems': limit}
            )

            for page in page_iterator:
                if 'Contents' in page:
                    for obj in page['Contents']:
                        files.append(StorageObjectRef(
                            key=obj['Key'],
                            size=obj['Size'],
                            content_type='application/octet-stream',  # Listing doesn't include this
                            last_modified=obj['LastModified'],
                            etag=obj['ETag'].strip('"')
                        ))

                        if len(files) >= limit:
                            break

                if len(files) >= limit:
                    break

        except Exception as e:
            logger.error(f"Failed to list R2 files: {e}")

        return files

    async def copy_file(self, source_key: str, dest_key: str) -> bool:
        """Copy file within R2"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")

        await self._ensure_client()

        source_key = self._sanitize_key(source_key)
        dest_key = self._sanitize_key(dest_key)

        try:
            copy_source = {'Bucket': self.bucket, 'Key': source_key}
            self.s3_client.copy_object(
                CopySource=copy_source,
                Bucket=self.bucket,
                Key=dest_key
            )
            return True
        except Exception as e:
            logger.error(f"Failed to copy R2 file {source_key} to {dest_key}: {e}")
            return False

    async def move_file(self, source_key: str, dest_key: str) -> bool:
        """Move file within R2 (copy + delete)"""
        if await self.copy_file(source_key, dest_key):
            return await self.delete_file(source_key)
        return False

    async def get_presigned_url(self, key: str, operation: str = "GET",
                               expires_in: int = 3600) -> Optional[str]:
        """Get presigned URL for direct access"""
        if not self.is_configured:
            raise RuntimeError("Provider not configured")

        await self._ensure_client()

        key = self._sanitize_key(key)

        try:
            if operation.upper() == "GET":
                url = self.s3_client.generate_presigned_url(
                    'get_object',
                    Params={'Bucket': self.bucket, 'Key': key},
                    ExpiresIn=expires_in
                )
            elif operation.upper() == "PUT":
                url = self.s3_client.generate_presigned_url(
                    'put_object',
                    Params={'Bucket': self.bucket, 'Key': key},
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

        await self._ensure_client()

        key = self._sanitize_key(key)

        try:
            copy_source = {'Bucket': self.bucket, 'Key': key}
            self.s3_client.copy_object(
                CopySource=copy_source,
                Bucket=self.bucket,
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

        await self._ensure_client()

        key = self._sanitize_key(key)

        try:
            response = self.s3_client.head_object(Bucket=self.bucket, Key=key)
            return response.get('Metadata', {})
        except Exception as e:
            logger.error(f"Failed to get metadata for {key}: {e}")
            return {}

    async def get_public_url(self, key: str) -> str:
        """Get public URL for object (if public bucket / custom domain configured)"""
        if not self.public_url:
            raise ValueError("Public URL not configured for this R2 bucket")

        return f"{self.public_url}/{self._sanitize_key(key)}"

    async def health_check(self) -> bool:
        """Check R2 connectivity and bucket access"""
        if not self.is_configured:
            return False

        try:
            await self._ensure_client()
            self.s3_client.list_objects_v2(
                Bucket=self.bucket,
                MaxKeys=1
            )
            return True
        except Exception as e:
            logger.error(f"R2 health check failed: {e}")
            return False
