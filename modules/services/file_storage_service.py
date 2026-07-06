"""
File Storage Service

Provides unified file storage operations using configurable storage providers.
Integrates with the existing content upload flow.
"""

import asyncio
import logging
from typing import Dict, Any, Optional, BinaryIO, List
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy import func
from modules.models import Ecosystem, FileRecord, FileStorageProvider, FileVersion, FileProcessingJob
from modules.provider_isolation import get_provider_isolation_profile
from modules.storage.factory import StorageProviderFactory
from modules.services.file_cache_service import get_file_cache_service
from modules.services.file_performance_monitor import file_performance_monitor, OperationType
from modules.services.file_message_bus import file_message_bus, FileProcessingEvent

logger = logging.getLogger(__name__)


def _peek_size_bytes(file_data: BinaryIO) -> int:
    """Best-effort byte length of a file-like object without consuming it.

    Seeks to end, records position, seeks back to start. Returns 0 if the
    stream isn't seekable (in which case the quota check degrades to no-op
    and the caller should rely on per-file ceiling at the provider layer).
    """
    try:
        if not hasattr(file_data, "seek") or not hasattr(file_data, "tell"):
            return 0
        try:
            current = file_data.tell()
        except Exception:
            current = 0
        try:
            file_data.seek(0, 2)  # SEEK_END
            size = int(file_data.tell())
        except Exception:
            return 0
        try:
            file_data.seek(current, 0)
        except Exception:
            try:
                file_data.seek(0, 0)
            except Exception:
                pass
        return max(0, size)
    except Exception:
        return 0


class FileStorageService:
    """Unified file storage service with caching and performance monitoring"""
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.cache_service = get_file_cache_service(ecosystem_id)
    
    def _get_default_provider(self) -> FileStorageProvider:
        """Get the default storage provider for this ecosystem"""
        provider = self.db.query(FileStorageProvider).filter(
            FileStorageProvider.ecosystem_id == self.ecosystem_id,
            FileStorageProvider.is_default == True,
            FileStorageProvider.is_active == True
        ).first()
        
        if not provider:
            raise ValueError(f"No default storage provider configured for ecosystem {self.ecosystem_id}")
        
        return provider
    
    async def _get_storage_provider_instance(self, provider_name: str = None):
        """Get configured storage provider instance with caching"""
        if provider_name:
            provider_config = self.db.query(FileStorageProvider).filter(
                FileStorageProvider.ecosystem_id == self.ecosystem_id,
                FileStorageProvider.provider_name == provider_name,
                FileStorageProvider.is_active == True
            ).first()
        else:
            provider_config = self._get_default_provider()
        
        if not provider_config:
            raise ValueError(f"Storage provider {provider_name or 'default'} not found or inactive")
        
        # Check cache for provider capabilities
        cached_capabilities = await self.cache_service.get_cached_provider_capabilities(
            provider_config.provider_name
        )
        
        # Always create a fresh provider instance (providers should be stateless or internally cache)
        provider_instance = StorageProviderFactory.get_provider(
            provider_config.provider_name,
            provider_config.provider_config
        )
            
        # Ensure provider is properly configured (explicit async configure)
        if not provider_instance.is_configured:
            await provider_instance.configure(provider_config.provider_config)
            logger.debug(f"Configured storage provider '{provider_config.provider_name}' for ecosystem {self.ecosystem_id}")
        
        # Cache provider capabilities if not already cached
        if not cached_capabilities:
            capabilities = provider_instance.get_capabilities()
            try:
                # Cache the capabilities asynchronously
                await self.cache_service.cache_provider_capabilities(
                    provider_config.provider_name,
                    capabilities
                )
            except Exception as e:
                logger.warning(f"Could not cache provider capabilities: {e}")
        
        return provider_instance, provider_config

    async def _get_provider_for_file_record(self, file_record: FileRecord):
        """Resolve the storage provider that *actually owns* this file's bytes.

        delete/download/exists must route to the provider the file was
        uploaded to (via FileRecord.storage_provider_id), NOT the current
        ecosystem default. Tenants that switch providers mid-life still
        have files on the old one and must be able to clean them up.

        Falls back to the default provider only when the FK is unreachable
        (provider row deleted or marked inactive after the upload).
        """
        provider_config: Optional[FileStorageProvider] = None
        if file_record.storage_provider_id is not None:
            provider_config = self.db.query(FileStorageProvider).filter(
                FileStorageProvider.id == file_record.storage_provider_id
            ).first()
            if provider_config is not None and not provider_config.is_active:
                logger.warning(
                    "Storage provider %s (id=%s) for file %s is inactive; "
                    "attempting delete anyway against its config",
                    provider_config.provider_name, provider_config.id, file_record.id,
                )

        if provider_config is None:
            logger.warning(
                "FileRecord %s references unknown storage_provider_id=%s; "
                "falling back to default provider",
                file_record.id, file_record.storage_provider_id,
            )
            return await self._get_storage_provider_instance(None)

        provider_instance = StorageProviderFactory.get_provider(
            provider_config.provider_name,
            provider_config.provider_config,
        )
        if not provider_instance.is_configured:
            await provider_instance.configure(provider_config.provider_config)
        return provider_instance, provider_config

    def _generate_canonical_key(self, filename: str, agent_id: Optional[int] = None,
                               kind: str = "vector_source") -> str:
        """Generate canonical key for file storage with ecosystem isolation"""
        import uuid
        import os
        
        # Create slug from filename
        slug = self._slugify(filename)
        
        # Generate UUID for uniqueness
        file_uuid = str(uuid.uuid4())
        
        # Get file extension
        _, ext = os.path.splitext(filename)

        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
        isolation_profile = get_provider_isolation_profile(ecosystem or "unknown", ecosystem_id=self.ecosystem_id)
        
        # Build canonical key with ecosystem isolation
        key_parts = [
            "plane",
            isolation_profile.data_plane,
            "surface",
            isolation_profile.surface,
            "eco",
            isolation_profile.slug,
            "id",
            str(self.ecosystem_id),
            "kind",
            kind,
        ]
        
        if agent_id:
            key_parts.extend(["agent", str(agent_id)])
        
        key_parts.extend([
            datetime.now().strftime("%Y/%m/%d"),
            f"{file_uuid}_{slug}{ext}"
        ])
        
        return "/".join(key_parts)
    
    def _slugify(self, text: str) -> str:
        """Convert text to URL-friendly slug (shared content slugifier, no truncation)."""
        from modules.utils.content_slug import slugify_for_content
        return slugify_for_content(text, max_length=0)
    
    def _check_storage_residency(self, provider_row) -> Optional[Dict[str, Any]]:
        """AEP Phase-2 residency gate for byte placement.

        Resolves the provider's deployment region and asks the tenant's
        data-residency policy whether bytes may be placed there. Returns a
        refusal dict (same shape as the quota refusal) when the placement
        is rejected, ``None`` when it may proceed. Tenants without a
        residency policy short-circuit to allowed inside ``check_region``;
        ``warn``/``log_only`` postures surface the violation in the
        residency log but do not refuse.
        """
        try:
            from modules.services.data_residency_service import (
                DataResidencyService,
                resolve_storage_provider_region,
            )

            region = resolve_storage_provider_region(
                getattr(provider_row, "provider_name", None),
                getattr(provider_row, "provider_config", None) or {},
            )
            decision = DataResidencyService(self.db, self.ecosystem_id).check_region(
                region, action="storage_placement",
            )
            if not decision.allowed:
                return {
                    "success": False,
                    "residency_violation": True,
                    "error_message": (
                        "Storage placement refused by data-residency policy: "
                        f"{decision.reason}"
                    ),
                }
            return None
        except Exception as exc:
            # check_region itself never raises — this guards the glue
            # (imports, attribute access). Same fail-closed posture.
            logger.error(
                "Residency gate failed for ecosystem %s; refusing storage "
                "placement as a safety default: %s",
                self.ecosystem_id, exc,
            )
            return {
                "success": False,
                "residency_violation": True,
                "error_message": (
                    "Residency check failed; refusing storage placement as "
                    "a safety default."
                ),
            }

    async def upload_file(self, file_data: BinaryIO, filename: str,
                         content_type: str = None, metadata: Dict[str, str] = None,
                         agent_id: Optional[int] = None, user_id: Optional[int] = None,
                         provider_name: str = None, kind: str = "vector_source",
                         access_level: Optional[str] = None) -> Dict[str, Any]:
        """Upload file using configured storage provider.

        Performs a pre-upload quota check before bytes ever hit storage. If
        the upload would exceed the per-file ceiling, total ecosystem quota,
        or per-kind ceiling configured under
        `storage_lifecycle.quotas`, returns
        `{"success": False, "quota_exceeded": True, "quota_details": {...}}`
        without writing anything.

        Args:
            access_level: Per-file visibility (``inherit``, ``private``,
                ``members``, ``authenticated``, ``public``). When None,
                FileRecord's column default (``inherit``) applies — the
                ecosystem-level default governs. Callers that want
                explicit control (the ``save_image_to_storage`` MCP
                tool, for example) pass a literal value. Invalid
                strings are rejected by the DB check constraint
                ``ck_files_access_level``.
        """
        try:
            # Pre-upload quota check (cheap; just sums existing rows).
            size_bytes = _peek_size_bytes(file_data)
            from modules.services.storage_data_service import StorageDataService
            check = StorageDataService(self.db, self.ecosystem_id).check_upload_allowed(
                size_bytes=size_bytes, lf_kind=kind,
            )
            if not check.get("allowed"):
                logger.warning(
                    "Upload refused for ecosystem %s: %s (size=%d, kind=%s)",
                    self.ecosystem_id, check.get("reason"), size_bytes, kind,
                )
                return {
                    "success": False,
                    "quota_exceeded": True,
                    "error_message": f"Upload would exceed quota: {check.get('reason')}",
                    "quota_details": check,
                }

            # Start performance monitoring
            operation_id = file_performance_monitor.start_operation(
                OperationType.UPLOAD, filename, self.ecosystem_id
            )

            # Generate canonical key (use kind parameter if provided)
            canonical_key = self._generate_canonical_key(filename, agent_id, kind=kind)

            # Get storage provider and config
            provider, provider_config = await self._get_storage_provider_instance(provider_name)

            # Data-residency gate before any bytes leave the platform.
            _residency_refusal = self._check_storage_residency(provider_config)
            if _residency_refusal is not None:
                file_performance_monitor.end_operation(operation_id, success=False)
                return _residency_refusal

            # Upload file
            upload_result = await provider.upload_file(file_data, canonical_key, content_type, metadata)
            
            if not upload_result.get('success'):
                error_msg = upload_result.get('error_message', 'Unknown error')
                logger.error(f"File upload to storage provider failed: {error_msg} (key: {canonical_key})")
                file_performance_monitor.end_operation(operation_id, success=False)
                return upload_result
            
            # Verify file exists in storage before creating database record
            file_exists = await provider.file_exists(canonical_key)
            if not file_exists:
                logger.error(f"File uploaded but doesn't exist in storage: {canonical_key}")
                file_performance_monitor.end_operation(operation_id, success=False)
                return {
                    "success": False,
                    "error_message": f"File upload verification failed: file doesn't exist in storage"
                }
            
            # Create file record in database
            file_record_kwargs = dict(
                ecosystem_id=self.ecosystem_id,
                storage_provider_id=provider_config.id,  # Use the database record ID, not provider instance ID
                agent_id=agent_id,
                user_id=user_id,
                original_filename=filename,
                canonical_key=canonical_key,
                size_bytes=upload_result['size'],
                content_type=content_type or 'application/octet-stream',
                sha256_hash=upload_result.get('etag', ''),
                provider_object_key=canonical_key,
                # Add required LaborForge fields
                lf_ecosystem_id=self.ecosystem_id,
                lf_agent_id=agent_id,
                lf_user_id=user_id,
                lf_kind=kind,
                lf_content_type_normalized=content_type or 'application/octet-stream',
                # Add other required fields with defaults
                lf_pii_tag=False,
                lf_legal_hold=False,
                processing_status="uploaded",
            )
            # Pass access_level only when the caller specified one; the
            # FileRecord column has ``server_default='inherit'`` so
            # omitting it preserves the historical behaviour for
            # callers that don't yet know about the field.
            if access_level is not None:
                file_record_kwargs["access_level"] = access_level
            file_record = FileRecord(**file_record_kwargs)
            
            self.db.add(file_record)
            self.db.commit()
            self.db.refresh(file_record)
            
            # Create initial version
            version = FileVersion(
                file_id=file_record.id,
                version_number=1,
                canonical_key=canonical_key,
                provider_object_key=canonical_key,
                size_bytes=upload_result['size'],
                sha256_hash=upload_result.get('etag', ''),
                content_type=content_type or 'application/octet-stream'
            )
            
            self.db.add(version)
            self.db.commit()
            
            # End performance monitoring
            file_performance_monitor.end_operation(operation_id, success=True)
            
            # Publish upload event
            file_message_bus.publish_event(
                FileProcessingEvent.FILE_UPLOADED,
                {
                    "file_id": file_record.id,
                    "filename": filename,
                    "size": upload_result['size'],
                    "provider": provider_name or "default",
                    "canonical_key": canonical_key
                },
                self.ecosystem_id
            )
            
            return {
                "success": True,
                "file_id": file_record.id,
                "canonical_key": canonical_key,
                "size_bytes": upload_result['size'],
                "storage_provider": provider_name or "default",
                "access_level": file_record.access_level,
            }
            
        except Exception as e:
            logger.error(f"File upload failed: {e}")
            if 'operation_id' in locals():
                file_performance_monitor.end_operation(operation_id, success=False)
            
            return {
                "success": False,
                "error_message": str(e)
            }

    async def upload_file_with_canonical_key(
        self,
        *,
        canonical_key: str,
        file_data: BinaryIO,
        filename: str,
        content_type: str = None,
        metadata: Dict[str, str] = None,
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
        provider_name: str = None,
        kind: str = "vector_source",
    ) -> Dict[str, Any]:
        """
        Upload a file using a caller-provided canonical_key.

        This is used for deterministic derivative artifacts (e.g. image variants) where we want
        stable naming like `{original_key}__medium.webp`.
        """
        if not isinstance(canonical_key, str) or not canonical_key.strip():
            return {"success": False, "error_message": "canonical_key is required"}

        canonical_key = canonical_key.strip()
        # Tenant-scope check: accept either the legacy
        # ``eco/{ecosystem_id}/...`` prefix OR the modern
        # ``plane/.../eco/{slug}/id/{ecosystem_id}/...`` shape that the
        # storage path builder actually produces today.
        #
        # The original check only knew about the legacy form and rejected
        # every variant upload — because the variant key is built as
        # ``{parent_canonical_key}__{size}.webp`` and inherits whatever
        # shape the parent has. That silent rejection is why every image
        # in production has ``processing_metadata.image_variants = {}``
        # despite the variant pipeline running successfully: PIL
        # generated the bytes, this guard refused the write, the inner
        # loop got ``success: False`` for each size and added nothing to
        # the variants_payload dict.
        #
        # We still want a tenant-scope check (caller shouldn't be able
        # to write to another tenant's keyspace), so we accept either
        # shape but require the ecosystem id to appear in the key. The
        # storage provider routing is already tenant-scoped via
        # ``_get_storage_provider_instance``; this is defense in depth.
        legacy_prefix = canonical_key.startswith(f"eco/{self.ecosystem_id}/")
        modern_segment = f"/id/{self.ecosystem_id}/" in canonical_key
        if not (legacy_prefix or modern_segment):
            return {
                "success": False,
                "error_message": (
                    f"canonical_key must be ecosystem-scoped "
                    f"(expected eco/{self.ecosystem_id}/... or .../id/{self.ecosystem_id}/...)"
                ),
            }

        try:
            operation_id = file_performance_monitor.start_operation(
                OperationType.UPLOAD, filename, self.ecosystem_id
            )

            provider, provider_config = await self._get_storage_provider_instance(provider_name)

            # Data-residency gate before any bytes leave the platform.
            _residency_refusal = self._check_storage_residency(provider_config)
            if _residency_refusal is not None:
                file_performance_monitor.end_operation(operation_id, success=False)
                return _residency_refusal

            upload_result = await provider.upload_file(file_data, canonical_key, content_type, metadata)
            if not upload_result.get("success"):
                error_msg = upload_result.get("error_message", "Unknown error")
                logger.error("Deterministic upload failed: %s (key: %s)", error_msg, canonical_key)
                file_performance_monitor.end_operation(operation_id, success=False)
                return upload_result

            file_exists = await provider.file_exists(canonical_key)
            if not file_exists:
                file_performance_monitor.end_operation(operation_id, success=False)
                return {
                    "success": False,
                    "error_message": "File upload verification failed: file doesn't exist in storage",
                }

            existing = self.db.query(FileRecord).filter(
                FileRecord.canonical_key == canonical_key,
                FileRecord.ecosystem_id == self.ecosystem_id,
            ).first()

            if existing:
                existing.original_filename = filename
                existing.size_bytes = upload_result["size"]
                existing.content_type = content_type or existing.content_type
                existing.sha256_hash = upload_result.get("etag", "") or existing.sha256_hash
                existing.provider_object_key = canonical_key
                existing.lf_kind = kind
                existing.lf_content_type_normalized = content_type or existing.lf_content_type_normalized
                existing.processing_status = "uploaded"
                self.db.commit()
                self.db.refresh(existing)

                last_version = (
                    self.db.query(func.max(FileVersion.version_number))
                    .filter(FileVersion.file_id == existing.id)
                    .scalar()
                ) or 1
                version = FileVersion(
                    file_id=existing.id,
                    version_number=int(last_version) + 1,
                    canonical_key=canonical_key,
                    provider_object_key=canonical_key,
                    size_bytes=upload_result["size"],
                    sha256_hash=upload_result.get("etag", "") or "",
                    content_type=content_type or existing.content_type,
                )
                self.db.add(version)
                self.db.commit()

                file_performance_monitor.end_operation(operation_id, success=True)
                return {
                    "success": True,
                    "file_id": existing.id,
                    "canonical_key": canonical_key,
                    "size_bytes": upload_result["size"],
                    "storage_provider": provider_name or "default",
                }

            file_record = FileRecord(
                ecosystem_id=self.ecosystem_id,
                storage_provider_id=provider_config.id,
                agent_id=agent_id,
                user_id=user_id,
                original_filename=filename,
                canonical_key=canonical_key,
                size_bytes=upload_result["size"],
                content_type=content_type or "application/octet-stream",
                sha256_hash=upload_result.get("etag", "") or "",
                provider_object_key=canonical_key,
                lf_ecosystem_id=self.ecosystem_id,
                lf_agent_id=agent_id,
                lf_user_id=user_id,
                lf_kind=kind,
                lf_content_type_normalized=content_type or "application/octet-stream",
                lf_pii_tag=False,
                lf_legal_hold=False,
                processing_status="uploaded",
            )
            self.db.add(file_record)
            self.db.commit()
            self.db.refresh(file_record)

            version = FileVersion(
                file_id=file_record.id,
                version_number=1,
                canonical_key=canonical_key,
                provider_object_key=canonical_key,
                size_bytes=upload_result["size"],
                sha256_hash=upload_result.get("etag", "") or "",
                content_type=content_type or "application/octet-stream",
            )
            self.db.add(version)
            self.db.commit()

            file_performance_monitor.end_operation(operation_id, success=True)
            return {
                "success": True,
                "file_id": file_record.id,
                "canonical_key": canonical_key,
                "size_bytes": upload_result["size"],
                "storage_provider": provider_name or "default",
            }

        except Exception as e:
            logger.error("Deterministic file upload failed: %s", e)
            if "operation_id" in locals():
                file_performance_monitor.end_operation(operation_id, success=False)
            return {"success": False, "error_message": str(e)}
    
    async def download_file(self, file_id: int, provider_name: str = None) -> Optional[BinaryIO]:
        """Download file using configured storage provider by file ID"""
        try:
            # Get file record
            file_record = self.db.query(FileRecord).filter(
                FileRecord.id == file_id,
                FileRecord.ecosystem_id == self.ecosystem_id
            ).first()
            
            if not file_record:
                return None
            
            # Start performance monitoring
            operation_id = file_performance_monitor.start_operation(
                OperationType.DOWNLOAD, file_record.original_filename, self.ecosystem_id
            )

            # Route to the provider that owns this file's bytes
            if provider_name:
                provider, _ = await self._get_storage_provider_instance(provider_name)
            else:
                provider, _ = await self._get_provider_for_file_record(file_record)

            # Download file
            file_data = await provider.download_file(file_record.canonical_key)
            
            if file_data:
                file_performance_monitor.end_operation(operation_id, success=True)
                
                # Publish download event
                file_message_bus.publish_event(
                    FileProcessingEvent.FILE_DOWNLOADED,
                    {
                        "file_id": file_id,
                        "filename": file_record.original_filename,
                        "size": file_record.size_bytes
                    },
                    self.ecosystem_id
                )
                
                return file_data
            else:
                file_performance_monitor.end_operation(operation_id, success=False)
                return None
                
        except Exception as e:
            logger.error(f"File download failed: {e}")
            if 'operation_id' in locals():
                file_performance_monitor.end_operation(operation_id, success=False)
            return None
    
    async def download_file_by_key(self, canonical_key: str, provider_name: str = None) -> Optional[BinaryIO]:
        """Download file using configured storage provider by canonical key"""
        logger.info(
            f"[FILE_STORAGE] download_file_by_key called: key={canonical_key[:50]}..., "
            f"ecosystem_id={self.ecosystem_id}, provider={provider_name}"
        )
        try:
            # Get file record
            file_record = self.db.query(FileRecord).filter(
                FileRecord.canonical_key == canonical_key,
                FileRecord.ecosystem_id == self.ecosystem_id
            ).first()
            
            if not file_record:
                logger.warning(
                    f"[FILE_STORAGE] File record not found for canonical key: {canonical_key}, "
                    f"ecosystem_id: {self.ecosystem_id}. "
                    f"Checking if any FileRecord exists with this key..."
                )
                # Debug: Check if file exists with different ecosystem_id
                any_record = self.db.query(FileRecord).filter(
                    FileRecord.canonical_key == canonical_key
                ).first()
                if any_record:
                    logger.warning(
                        f"[FILE_STORAGE] FileRecord exists but with different ecosystem_id: "
                        f"{any_record.ecosystem_id} (requested: {self.ecosystem_id})"
                    )
                else:
                    logger.warning(f"[FILE_STORAGE] No FileRecord found with key: {canonical_key}")
                # Fallback: older Content rows may have a valid storage key in Content.path but no FileRecord.
                # In that case, attempt to download directly from the configured provider.
                try:
                    provider, _ = await self._get_storage_provider_instance(provider_name)
                    logger.info(
                        f"[FILE_STORAGE] Fallback download: attempting provider.download_file(key={canonical_key[:50]}...) "
                        f"without FileRecord (ecosystem_id={self.ecosystem_id})"
                    )
                    file_data = await provider.download_file(canonical_key)
                    if file_data:
                        return file_data
                except Exception as e:
                    logger.warning(f"[FILE_STORAGE] Fallback download failed: {e}")
                return None
            
            logger.info(f"[FILE_STORAGE] FileRecord found: id={file_record.id}, filename={file_record.original_filename}")

            # Start performance monitoring
            operation_id = file_performance_monitor.start_operation(
                OperationType.DOWNLOAD, file_record.original_filename, self.ecosystem_id
            )

            # Route to the provider that owns this file's bytes
            logger.info(f"[FILE_STORAGE] Resolving storage provider for file_record={file_record.id}...")
            try:
                if provider_name:
                    provider, provider_config = await self._get_storage_provider_instance(provider_name)
                else:
                    provider, provider_config = await self._get_provider_for_file_record(file_record)
                logger.info(f"[FILE_STORAGE] Provider retrieved: {type(provider).__name__}, is_configured={getattr(provider, 'is_configured', 'unknown')}")
            except Exception as e:
                logger.error(f"[FILE_STORAGE] Failed to get storage provider: {e}", exc_info=True)
                file_performance_monitor.end_operation(operation_id, success=False)
                return None
            
            # Download file
            logger.info(f"[FILE_STORAGE] Calling provider.download_file(canonical_key={canonical_key[:50]}...)")
            try:
                file_data = await provider.download_file(canonical_key)
                logger.info(f"[FILE_STORAGE] provider.download_file returned: {type(file_data).__name__ if file_data else 'None'}")
            except Exception as e:
                logger.error(f"[FILE_STORAGE] Exception during provider.download_file: {e}", exc_info=True)
                file_performance_monitor.end_operation(operation_id, success=False)
                return None
            
            if file_data:
                file_performance_monitor.end_operation(operation_id, success=True)
                
                # Publish download event
                file_message_bus.publish_event(
                    FileProcessingEvent.FILE_DOWNLOADED,
                    {
                        "file_id": file_record.id,
                        "filename": file_record.original_filename,
                        "size": file_record.size_bytes
                    },
                    self.ecosystem_id
                )
                
                return file_data
            else:
                file_performance_monitor.end_operation(operation_id, success=False)
                return None
                
        except Exception as e:
            logger.error(
                f"File download by key failed: {e} | "
                f"canonical_key={canonical_key} | ecosystem_id={self.ecosystem_id}",
                exc_info=True
            )
            if 'operation_id' in locals():
                file_performance_monitor.end_operation(operation_id, success=False)
            return None
    
    async def delete_file(self, file_id: int, provider_name: str = None) -> bool:
        """Delete file using the storage provider that owns it.

        provider_name is honored only when explicitly passed; otherwise we
        route to the provider recorded on the FileRecord (NOT the current
        ecosystem default). Tenants who switched providers must still be
        able to delete files written under the old configuration.
        """
        try:
            # Get file record
            file_record = self.db.query(FileRecord).filter(
                FileRecord.id == file_id,
                FileRecord.ecosystem_id == self.ecosystem_id
            ).first()

            if not file_record:
                return False

            # Start performance monitoring
            operation_id = file_performance_monitor.start_operation(
                OperationType.DELETE, file_record.original_filename, self.ecosystem_id
            )

            # Route to the provider that owns this file's bytes
            if provider_name:
                provider, _ = await self._get_storage_provider_instance(provider_name)
            else:
                provider, _ = await self._get_provider_for_file_record(file_record)

            # Delete file from storage
            storage_deleted = await provider.delete_file(file_record.canonical_key)
            
            if storage_deleted:
                # Delete from database
                self.db.delete(file_record)
                self.db.commit()
                
                file_performance_monitor.end_operation(operation_id, success=True)
                
                # Publish delete event
                file_message_bus.publish_event(
                    FileProcessingEvent.FILE_DELETED,
                    {
                        "file_id": file_id,
                        "filename": file_record.original_filename
                    },
                    self.ecosystem_id
                )
                
                return True
            else:
                file_performance_monitor.end_operation(operation_id, success=False)
                return False
                
        except Exception as e:
            logger.error(f"File deletion failed: {e}")
            if 'operation_id' in locals():
                file_performance_monitor.end_operation(operation_id, success=False)
            return False
    
    async def delete_file_by_key(self, canonical_key: str, provider_name: str = None) -> bool:
        """Delete file using the storage provider that owns it.

        See `delete_file` — same multi-provider safety: route to the
        FileRecord's recorded provider unless caller forces one.
        """
        try:
            # Get file record
            file_record = self.db.query(FileRecord).filter(
                FileRecord.canonical_key == canonical_key,
                FileRecord.ecosystem_id == self.ecosystem_id
            ).first()

            if not file_record:
                logger.warning(f"File record not found for canonical key: {canonical_key}")
                return False

            # Start performance monitoring
            operation_id = file_performance_monitor.start_operation(
                OperationType.DELETE, file_record.original_filename, self.ecosystem_id
            )

            # Route to the provider that owns this file's bytes
            if provider_name:
                provider, _ = await self._get_storage_provider_instance(provider_name)
            else:
                provider, _ = await self._get_provider_for_file_record(file_record)

            # Delete file from storage
            storage_deleted = await provider.delete_file(canonical_key)
            
            if storage_deleted:
                # Delete from database
                self.db.delete(file_record)
                self.db.commit()
                
                file_performance_monitor.end_operation(operation_id, success=True)
                
                # Publish delete event
                file_message_bus.publish_event(
                    FileProcessingEvent.FILE_DELETED,
                    {
                        "file_id": file_record.id,
                        "filename": file_record.original_filename
                    },
                    self.ecosystem_id
                )
                
                return True
            else:
                file_performance_monitor.end_operation(operation_id, success=False)
                return False
                
        except Exception as e:
            logger.error(f"File deletion by key failed: {e}")
            if 'operation_id' in locals():
                file_performance_monitor.end_operation(operation_id, success=False)
            return False
    
    async def list_files(self, prefix: str = "", limit: int = 1000, 
                        agent_id: Optional[int] = None, provider_name: str = None) -> List[Dict[str, Any]]:
        """List files with optional filtering"""
        try:
            # Build database query
            query = self.db.query(FileRecord).filter(
                FileRecord.ecosystem_id == self.ecosystem_id
            )
            
            if agent_id:
                query = query.filter(FileRecord.agent_id == agent_id)
            
            if prefix:
                query = query.filter(FileRecord.canonical_key.like(f"{prefix}%"))
            
            # Get file records
            file_records = query.limit(limit).all()
            
            # Convert to response format
            files = []
            for record in file_records:
                files.append({
                    "id": record.id,
                    "filename": record.original_filename,
                    "canonical_key": record.canonical_key,
                    "size_bytes": record.size_bytes,
                    "content_type": record.content_type,
                    "created_at": record.created_at,
                    "agent_id": record.agent_id,
                    "user_id": record.user_id
                })
            
            return files
            
        except Exception as e:
            logger.error(f"File listing failed: {e}")
            return []
    
    async def get_file_info(self, file_id: int) -> Optional[Dict[str, Any]]:
        """Get file information"""
        try:
            file_record = self.db.query(FileRecord).filter(
                FileRecord.id == file_id,
                FileRecord.ecosystem_id == self.ecosystem_id
            ).first()
            
            if not file_record:
                return None
            
            return {
                "id": file_record.id,
                "filename": file_record.filename,
                "canonical_key": file_record.canonical_key,
                "size_bytes": file_record.size_bytes,
                "content_type": file_record.content_type,
                "created_at": file_record.created_at,
                "updated_at": file_record.updated_at,
                "agent_id": file_record.agent_id,
                "user_id": file_record.user_id
            }
            
        except Exception as e:
            logger.error(f"Failed to get file info: {e}")
            return None
    
    async def health_check(self, provider_name: str = None) -> Dict[str, Any]:
        """Check storage provider health"""
        try:
            provider, _ = await self._get_storage_provider_instance(provider_name)
            is_healthy = await provider.health_check()
            
            return {
                "provider": provider_name or "default",
                "is_healthy": is_healthy,
                "capabilities": provider.get_capabilities()
            }
            
        except Exception as e:
            logger.error(f"Health check failed: {e}")
            return {
                "provider": provider_name or "default",
                "is_healthy": False,
                "error": str(e)
            } 