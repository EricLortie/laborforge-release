"""
Image Upload Service - Centralized image upload handling for all entities.

This service provides a consistent, reusable interface for uploading images
(avatars, logos, cover photos, etc.) to ecosystem-scoped file storage.

Multi-Tenancy:
- All uploads use the target ecosystem's file storage provider
- Supports local, S3, Azure, GCS, MinIO providers
- Files are organized by entity type and ID

Security:
- Validates file types (images only)
- Enforces size limits (configurable per entity type)
- Generates unique filenames to prevent collisions
- Logs all uploads for audit trail

Usage:
    service = ImageUploadService(db, ecosystem_id)
    result = await service.upload_image(
        file=uploaded_file,
        entity_type="user",
        entity_id=user.id,
        image_type="avatar",
        max_size_mb=5
    )
    # Returns: {"success": True, "url": "/api/images/...", "file_id": 123}
"""

import io
import os
import logging
from typing import Optional, Dict, Any
from datetime import datetime, timezone
from fastapi import UploadFile, HTTPException, status
from sqlalchemy.orm import Session

from modules.models import FileRecord
from modules.services.file_storage_service import FileStorageService
from modules.services.image_variant_processor import ImageVariantProcessor

logger = logging.getLogger("image_upload_service")


class ImageUploadService:
    """Centralized service for uploading images to ecosystem-scoped storage."""
    
    # Default size limits per entity type (in MB). Avatars allow headroom for
    # animated GIF/WebP (more frames -> larger files) while staying reasonable.
    DEFAULT_SIZE_LIMITS = {
        "user_avatar": 8,
        "ecosystem_logo": 10,
        "ecosystem_cover": 20,
        "agent_avatar": 8,
        "content_thumbnail": 5,
    }
    
    # Allowed image MIME types
    ALLOWED_MIME_TYPES = [
        "image/jpeg",
        "image/jpg",
        "image/png",
        "image/gif",
        "image/webp",
        "image/svg+xml"
    ]
    
    # File extensions for each MIME type
    MIME_TO_EXT = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "image/svg+xml": ".svg"
    }
    
    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize image upload service.

        Args:
            db: Database session
            ecosystem_id: ID of ecosystem whose storage provider to use
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.storage_service = FileStorageService(db, ecosystem_id)

    async def _persist_variants(
        self,
        *,
        variants: Dict[str, Any],
        canonical_key: str,
        filename: str,
        image_type: str,
        entity_type: str,
        entity_id: int,
        agent_id: Optional[int],
        user_id: Optional[int],
        lf_kind: str,
    ) -> Dict[str, Any]:
        """
        Write a dict of pre-rendered variants to storage and return the
        per-size payload to merge into ``processing_metadata.image_variants``.

        Extracted from ``upload_image`` so a future async / Celery
        variant-completion pass can reuse the same write path with the
        same metadata shape — both writers produce identical JSONB
        records, just at different times.

        On per-variant failure we log + continue; the function returns
        only successfully-uploaded entries. Callers should treat the
        return as authoritative (don't merge in keys for variants that
        didn't land).
        """
        # Pick the extension from the variant's content_type so the
        # canonical key reflects the actual output format (webp/jpeg/avif).
        # All variants in a single call share the format because
        # `ImageVariantProcessor` enforces one format per pass.
        sample = next(iter(variants.values()), None)
        content_type = getattr(sample, 'content_type', 'image/webp')
        ext = {
            'image/webp': '.webp',
            'image/jpeg': '.jpg',
            'image/png': '.png',
            'image/avif': '.avif',
        }.get(content_type, '.webp')

        payload: Dict[str, Any] = {}
        for size_name, variant in variants.items():
            variant_key = f"{canonical_key}__{size_name}{ext}"
            variant_filename = f"{os.path.splitext(filename)[0]}__{size_name}{ext}"
            variant_file_data = io.BytesIO(variant.bytes_data)
            variant_file_data.seek(0)

            v_upload = await self.storage_service.upload_file_with_canonical_key(
                canonical_key=variant_key,
                file_data=variant_file_data,
                filename=variant_filename,
                content_type=variant.content_type,
                metadata={
                    "type": image_type,
                    "entity_type": entity_type,
                    "entity_id": str(entity_id),
                    "variant_of": canonical_key,
                    "variant_size": size_name,
                    "variant_width": str(variant.width),
                    "variant_height": str(variant.height),
                    "uploaded_at": datetime.now(timezone.utc).isoformat(),
                    "uploaded_by": str(user_id) if user_id else None,
                    "agent_id": str(agent_id) if agent_id else None,
                },
                agent_id=agent_id,
                user_id=user_id,
                kind=f"{lf_kind}_variant",
            )

            if v_upload.get("success"):
                payload[size_name] = {
                    "url": f"/api/images/{variant_key}",
                    "canonical_key": variant_key,
                    "file_id": v_upload.get("file_id"),
                    "width": variant.width,
                    "height": variant.height,
                    "content_type": variant.content_type,
                    "size_bytes": v_upload.get("size_bytes"),
                }
            else:
                logger.warning(
                    "Variant %s upload failed for %s: %s",
                    size_name, canonical_key,
                    v_upload.get("error_message", "unknown error"),
                )

        return payload
    
    async def upload_image(
        self,
        file: UploadFile,
        entity_type: str,
        entity_id: int,
        image_type: str,
        max_size_mb: Optional[int] = None,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Upload an image file to ecosystem storage.
        
        Args:
            file: Uploaded file from FastAPI
            entity_type: Type of entity (e.g., "user", "ecosystem", "agent", "generated")
            entity_id: ID of the entity
            image_type: Type of image (e.g., "avatar", "logo", "cover_photo", "ai_generated")
            max_size_mb: Maximum file size in MB (uses default if not specified)
            user_id: ID of user performing upload (for audit logging, optional for agent-generated)
            agent_id: ID of agent creating the image (for agent-generated images)
        
        Returns:
            Dict with:
                - success: bool
                - url: str (URL to access the image)
                - file_id: int (database file record ID)
                - canonical_key: str (storage key)
                - size_bytes: int
        
        Raises:
            HTTPException: If validation fails or upload errors
        """
        try:
            # Validate file type
            if not file.content_type or file.content_type not in self.ALLOWED_MIME_TYPES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid file type. Allowed types: {', '.join(self.ALLOWED_MIME_TYPES)}"
                )
            
            # Read file contents
            contents = await file.read()
            file_size = len(contents)
            
            # Determine size limit
            size_key = f"{entity_type}_{image_type}"
            max_size = max_size_mb or self.DEFAULT_SIZE_LIMITS.get(size_key, 5)
            max_bytes = max_size * 1024 * 1024
            
            # Validate file size
            if file_size > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"File size must be less than {max_size}MB"
                )
            
            # Generate unique filename
            file_ext = self.MIME_TO_EXT.get(file.content_type, '.jpg')
            timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
            filename = f"{image_type}_{entity_type}_{entity_id}_{timestamp}{file_ext}"
            
            # Upload file using ecosystem's storage provider
            # Create BytesIO object from contents (file.read() consumes the stream)
            # We need to create a fresh BytesIO for the storage service
            # Determine lf_kind based on entity_type and image_type
            # For workflow-generated images (entity_type="generated" or "workflow"), use "generated" so they appear in gallery
            # For ecosystem branding images generated via AI workflows, they use entity_type="ecosystem"
            # but we want them to appear in gallery with lf_kind="generated" so they're discoverable
            # We can detect this by checking if metadata contains "generation_prompt" (set by ImageGenerationNode)
            # However, metadata isn't available at this point, so we use a different approach:
            # Check if this is coming from a workflow by checking if entity_type is "ecosystem" AND
            # image_type is "logo" or "cover_photo" - these are typically AI-generated via branding workflow
            # But we can't be 100% sure, so we'll use image_type for now and let the gallery show all images
            if entity_type in ["generated", "workflow"]:
                lf_kind = "generated"
            elif entity_type == "ecosystem" and image_type in ["logo", "cover_photo", "cover"]:
                # Ecosystem branding images (logo/cover) - use "generated" if from AI workflow, otherwise use image_type
                # Since we can't distinguish here, we'll use image_type but they'll still appear in gallery
                # The ImageGenerationNode will set generation_prompt in metadata which we can use to identify them
                lf_kind = image_type  # "logo" or "cover"
            else:
                lf_kind = image_type  # Use image_type as kind (e.g., "avatar", "logo", etc.)

            # Normalize against the canonical taxonomy. image_type is
            # caller-supplied, so without this a novel value (a new
            # "banner", "icon", ...) would persist as an off-taxonomy
            # FileRecord — and fan out to every variant record — which
            # retention/quota skip and storage.file_record_lf_kind flags.
            # Recognized image kinds pass through unchanged; anything novel
            # coerces to generated_image and is logged so the operator can
            # extend modules.constants.VALID_LF_KINDS.
            from modules.constants import normalize_lf_kind

            _raw_lf_kind = lf_kind
            lf_kind = normalize_lf_kind(lf_kind, default="generated_image")
            if lf_kind != _raw_lf_kind:
                logger.info(
                    "image_upload: normalized off-taxonomy lf_kind=%r -> %r "
                    "(add to modules.constants.VALID_LF_KINDS if it should be canonical)",
                    _raw_lf_kind,
                    lf_kind,
                )

            # Create BytesIO object from contents for the storage service
            # file.read() consumes the UploadFile stream, so we create a fresh BytesIO
            file_data = io.BytesIO(contents)
            file_data.seek(0)  # Ensure we're at the beginning
            
            upload_result = await self.storage_service.upload_file(
                file_data=file_data,
                kind=lf_kind,
                filename=filename,
                content_type=file.content_type,
                metadata={
                    "type": image_type,
                    "entity_type": entity_type,
                    "entity_id": str(entity_id),
                    "uploaded_at": datetime.now(timezone.utc).isoformat(),
                    "uploaded_by": str(user_id) if user_id else None,
                    "agent_id": str(agent_id) if agent_id else None
                },
                agent_id=agent_id,
                user_id=user_id
            )
            
            if not upload_result.get('success'):
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to upload image: {upload_result.get('error', 'Unknown error')}"
                )
            
            # Construct image URL
            canonical_key = upload_result['canonical_key']
            image_url = f"/api/images/{canonical_key}"

            # Generate and persist tenant-configured variants. The
            # processor reads `ecosystem.settings.images.*` via cascading
            # config (see `image_variant_config.resolve_tenant_image_config`)
            # — so tenants can register custom named sizes, tune
            # quality per size, or switch output format from WebP.
            #
            # Current pass is fully synchronous: all configured sizes
            # render before this method returns. That's the "baseline
            # solid default" the user asked for; the
            # `tenant_config.sync_sizes` vs `async_sizes` split exists
            # in the config schema so a follow-up PR can move the
            # heavier sizes onto a Celery task without API changes.
            variants_payload: Dict[str, Any] = {}
            try:
                processor = ImageVariantProcessor(self.ecosystem_id, db=self.db)
                variants = await processor.process_variants(
                    image_bytes=contents,
                    input_content_type=file.content_type,
                )

                # Attach variant info to the original FileRecord.processing_metadata
                original_record = self.db.query(FileRecord).filter(
                    FileRecord.id == upload_result["file_id"]
                ).first()

                if variants:
                    variants_payload = await self._persist_variants(
                        variants=variants,
                        canonical_key=canonical_key,
                        filename=filename,
                        image_type=image_type,
                        entity_type=entity_type,
                        entity_id=entity_id,
                        agent_id=agent_id,
                        user_id=user_id,
                        lf_kind=lf_kind,
                    )

                    if original_record:
                        pm = original_record.processing_metadata if isinstance(original_record.processing_metadata, dict) else {}
                        pm.setdefault("image_variants", {})
                        pm["image_variants"].update(variants_payload)
                        # ensure we store original dims if processor could infer them
                        if "original_width" not in pm or "original_height" not in pm:
                            try:
                                dims = processor.read_image_dimensions(contents)
                                if dims:
                                    pm["original_width"] = int(dims[0])
                                    pm["original_height"] = int(dims[1])
                            except Exception:
                                pass
                        original_record.processing_metadata = pm
                        self.db.commit()

            except Exception as e:
                logger.warning("Variant generation/upload failed; continuing with original only: %s", e)
            
            # Log successful upload
            logger.info(
                f"Image uploaded: {image_type} for {entity_type} {entity_id} "
                f"(size: {file_size} bytes, ecosystem: {self.ecosystem_id})"
            )
            
            return {
                "success": True,
                "url": image_url,
                "file_id": upload_result['file_id'],
                "canonical_key": canonical_key,
                "size_bytes": upload_result['size_bytes'],
                "variants": variants_payload
            }
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error(
                f"Error uploading image for {entity_type} {entity_id} ({image_type}): {str(e)}"
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Image upload failed: {str(e)}"
            )
    
    async def delete_image(
        self,
        canonical_key: str,
        entity_type: str,
        entity_id: int,
        user_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Delete an image from ecosystem storage.
        
        Args:
            canonical_key: Storage key of the image to delete
            entity_type: Type of entity (for logging)
            entity_id: ID of the entity (for logging)
            user_id: ID of user performing deletion (for audit logging)
        
        Returns:
            Dict with success status
        """
        try:
            # Delete file using storage service
            delete_result = await self.storage_service.delete_file(canonical_key)
            
            if not delete_result.get('success'):
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to delete image: {delete_result.get('error', 'Unknown error')}"
                )
            
            # Log successful deletion
            logger.info(
                f"Image deleted for {entity_type} {entity_id} "
                f"(key: {canonical_key}, ecosystem: {self.ecosystem_id})"
            )
            
            return {"success": True}
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error(
                f"Error deleting image for {entity_type} {entity_id} (key: {canonical_key}): {str(e)}"
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Image deletion failed: {str(e)}"
            )
    
    @staticmethod
    def extract_canonical_key_from_url(url: str) -> Optional[str]:
        """
        Extract canonical key from image URL.
        
        Args:
            url: Image URL (e.g., "/api/images/ecosystem_1/branding/logo.jpg")
        
        Returns:
            Canonical key (e.g., "ecosystem_1/branding/logo.jpg") or None
        """
        if not url:
            return None
        
        # Remove /api/images/ prefix if present
        if url.startswith("/api/images/"):
            return url.replace("/api/images/", "")
        
        # Remove /api/users/uploads/ prefix (legacy user avatars)
        if url.startswith("/api/users/uploads/"):
            return url.replace("/api/users/uploads/", "")
        
        return None

