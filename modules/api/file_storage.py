from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import Optional, List
from modules.database import get_db
from modules.models import FileStorageProvider, FileRecord, User
from modules.schemas.file_storage import (
    FileStorageProviderCreate, FileStorageProviderUpdate, FileStorageProviderResponse,
    FileRecordResponse, ProviderStatistics, ProviderHealth, MigrationRequest, MigrationStatus
)
from modules.api.auth import current_active_user
from modules.services.file_storage_service import FileStorageService
from modules.api.dependencies import get_current_ecosystem_id
from modules.services.file_processing_service import FileProcessingService
from modules.constants import ADMIN_ECOSYSTEM_ID
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

router = APIRouter(tags=["file-storage"])


def _mask_sensitive_config(config: dict) -> dict:
    """Mask likely secret fields before returning provider configuration."""
    masked = (config or {}).copy()
    sensitive_fields = {
        "api_key",
        "secret",
        "secret_key",
        "access_key",
        "access_key_id",
        "token",
        "password",
        "connection_string",
        "private_key",
    }
    for key, value in list(masked.items()):
        lowered = str(key).lower()
        if lowered in sensitive_fields or any(token in lowered for token in ("secret", "token", "password", "key")):
            if value is None:
                continue
            value_str = str(value)
            masked[key] = f"{value_str[:4]}...{value_str[-4:]}" if len(value_str) > 8 else "****"
    return masked

@router.get("/providers", response_model=List[FileStorageProviderResponse])
async def list_storage_providers(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """List storage providers following the vector provider pattern.
    
    For ecosystem 1 (admin): Shows ALL providers (active and inactive) for testing/configuration
    For other ecosystems: Shows only providers marked as public (available to other ecosystems)
    Ecosystem-specific configurations can override the admin defaults.
    """
    # Determine if we should show all providers or only public ones
    show_all_providers = user.is_superuser and ecosystem_id == ADMIN_ECOSYSTEM_ID
    
    # Get providers from ecosystem 1 (admin) - these are the master configurations
    if show_all_providers:
        # Superuser in ecosystem 1: show all providers (active and inactive) for testing/configuration
        admin_providers = db.query(FileStorageProvider).filter(
            FileStorageProvider.ecosystem_id == ADMIN_ECOSYSTEM_ID
        ).all()
        logger.info(f"Superuser in ecosystem 1: showing all {len(admin_providers)} providers (active and inactive) for testing/configuration")
    else:
        # Other ecosystems: show only providers marked as public (available to other ecosystems)
        admin_providers = db.query(FileStorageProvider).filter(
            FileStorageProvider.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            FileStorageProvider.is_public == True  # Only providers available to other ecosystems
        ).all()
        logger.info(f"User in ecosystem {ecosystem_id}: showing {len(admin_providers)} providers available to this ecosystem")
    
    # Check if current ecosystem has ecosystem-specific overrides
    ecosystem_overrides = db.query(FileStorageProvider).filter(
        FileStorageProvider.ecosystem_id == ecosystem_id
    ).all()
    
    # Create a map of provider names to ecosystem-specific configs
    override_map = {p.provider_name: p for p in ecosystem_overrides}
    
    # Build response combining admin providers with ecosystem overrides
    providers_response = []
    
    for admin_provider in admin_providers:
        # Check if there's an ecosystem-specific override
        ecosystem_provider = override_map.get(admin_provider.provider_name)
        
        if ecosystem_provider:
            # Use ecosystem-specific configuration
            provider_response = FileStorageProviderResponse(
                id=ecosystem_provider.id,
                ecosystem_id=ecosystem_provider.ecosystem_id,
                provider_name=ecosystem_provider.provider_name,
                provider_config=_mask_sensitive_config(ecosystem_provider.provider_config or {}),
                is_default=ecosystem_provider.is_default,
                is_public=ecosystem_provider.is_public,
                is_active=ecosystem_provider.is_active,
                created_at=ecosystem_provider.created_at,
                updated_at=ecosystem_provider.updated_at
            )
        else:
            # Use admin configuration but mark as inherited
            provider_response = FileStorageProviderResponse(
                id=admin_provider.id,
                ecosystem_id=ecosystem_id,  # Current ecosystem
                provider_name=admin_provider.provider_name,
                provider_config=_mask_sensitive_config(admin_provider.provider_config or {}),
                is_default=admin_provider.is_default,
                is_public=admin_provider.is_public,
                is_active=admin_provider.is_active,
                created_at=admin_provider.created_at,
                updated_at=admin_provider.updated_at
            )
        
        providers_response.append(provider_response)
    
    return providers_response

@router.post("/providers", response_model=FileStorageProviderResponse)
async def create_storage_provider(
    provider_data: FileStorageProviderCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Create or update a storage provider configuration for the current ecosystem.
    
    This creates ecosystem-specific configurations that can override admin defaults.
    The base provider must exist in ecosystem 1 (admin) to be configurable.
    """
    # Check if user has permission to manage storage providers
    if not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can create storage providers"
        )
    
    # Check if the base provider exists in admin ecosystem
    admin_provider = db.query(FileStorageProvider).filter(
        FileStorageProvider.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        FileStorageProvider.provider_name == provider_data.provider_name
    ).first()
    
    if not admin_provider:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Storage provider '{provider_data.provider_name}' not available. Only providers configured in admin ecosystem can be used."
        )
    
    # Check if ecosystem already has a configuration for this provider
    existing_provider = db.query(FileStorageProvider).filter(
        FileStorageProvider.ecosystem_id == ecosystem_id,
        FileStorageProvider.provider_name == provider_data.provider_name
    ).first()
    
    if existing_provider:
        # Update existing ecosystem-specific configuration
        existing_provider.provider_config.update(provider_data.provider_config)
        existing_provider.is_default = provider_data.is_default
        existing_provider.is_public = provider_data.is_public
        existing_provider.is_active = provider_data.is_active
        existing_provider.updated_at = datetime.now(timezone.utc)
        
        db.commit()
        db.refresh(existing_provider)
        
        logger.info(f"Updated storage provider {existing_provider.id} for ecosystem {ecosystem_id}")
        return FileStorageProviderResponse(
            id=existing_provider.id,
            ecosystem_id=existing_provider.ecosystem_id,
            provider_name=existing_provider.provider_name,
            provider_config=_mask_sensitive_config(existing_provider.provider_config or {}),
            is_default=existing_provider.is_default,
            is_public=existing_provider.is_public,
            is_active=existing_provider.is_active,
            created_at=existing_provider.created_at,
            updated_at=existing_provider.updated_at,
        )
    
    # If this is the first provider or marked as default, unset other defaults
    if provider_data.is_default:
        db.query(FileStorageProvider).filter(
            FileStorageProvider.ecosystem_id == ecosystem_id,
            FileStorageProvider.is_default == True
        ).update({"is_default": False})
    
    # Create new ecosystem-specific configuration
    provider = FileStorageProvider(
        ecosystem_id=ecosystem_id,
        provider_name=provider_data.provider_name,
        provider_config=provider_data.provider_config,
        is_default=provider_data.is_default,
        is_public=provider_data.is_public,
        is_active=True
    )
    
    db.add(provider)
    db.commit()
    db.refresh(provider)
    
    logger.info(f"Created storage provider {provider.id} for ecosystem {ecosystem_id}")
    
    return FileStorageProviderResponse(
        id=provider.id,
        ecosystem_id=provider.ecosystem_id,
        provider_name=provider.provider_name,
        provider_config=_mask_sensitive_config(provider.provider_config or {}),
        is_default=provider.is_default,
        is_public=provider.is_public,
        is_active=provider.is_active,
        created_at=provider.created_at,
        updated_at=provider.updated_at,
    )

@router.put("/providers/{provider_id}", response_model=FileStorageProviderResponse)
async def update_storage_provider(
    provider_id: int,
    provider_data: FileStorageProviderUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Update a storage provider"""
    if not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can update storage providers"
        )
    
    provider = db.query(FileStorageProvider).filter(
        FileStorageProvider.id == provider_id,
        FileStorageProvider.ecosystem_id == ecosystem_id
    ).first()
    
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Storage provider not found"
        )
    
    # If setting as default, unset other defaults
    if provider_data.is_default:
        db.query(FileStorageProvider).filter(
            FileStorageProvider.ecosystem_id == ecosystem_id,
            FileStorageProvider.is_default == True,
            FileStorageProvider.id != provider_id
        ).update({"is_default": False})
    
    # Update provider fields
    for field, value in provider_data.dict(exclude_unset=True).items():
        setattr(provider, field, value)
    
    provider.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(provider)
    
    logger.info(f"Updated storage provider {provider_id}")
    
    return FileStorageProviderResponse(
        id=provider.id,
        ecosystem_id=provider.ecosystem_id,
        provider_name=provider.provider_name,
        provider_config=_mask_sensitive_config(provider.provider_config or {}),
        is_default=provider.is_default,
        is_public=provider.is_public,
        is_active=provider.is_active,
        created_at=provider.created_at,
        updated_at=provider.updated_at,
    )

@router.delete("/providers/{provider_id}")
async def delete_storage_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Delete a storage provider"""
    if not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can delete storage providers"
        )
    
    provider = db.query(FileStorageProvider).filter(
        FileStorageProvider.id == provider_id,
        FileStorageProvider.ecosystem_id == ecosystem_id
    ).first()
    
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Storage provider not found"
        )
    
    # Check if provider is in use
    file_count = db.query(FileRecord).filter(
        FileRecord.storage_provider_id == provider_id
    ).count()
    
    if file_count > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot delete provider with {file_count} files. Move or delete files first."
        )
    
    db.delete(provider)
    db.commit()
    
    logger.info(f"Deleted storage provider {provider_id}")
    
    return {"message": "Storage provider deleted successfully"}

@router.post("/upload", response_model=FileRecordResponse)
async def upload_file(
    file: UploadFile = File(...),
    agent_id: Optional[int] = Form(None),
    storage_provider: Optional[str] = Form("local"),
    kind: str = Form("vector_source"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Upload a file using the specified storage provider.

    `kind` controls how retention sweeps and quotas treat the resulting
    FileRecord — see `modules.constants.VALID_LF_KINDS` for the canonical
    set. Defaults to `vector_source` (RAG-indexable, no auto-expire). Use
    `chat_attachment` for conversation uploads, `avatar` for profile
    images, etc. Invalid values are rejected with HTTP 400.
    """
    from modules.constants import is_valid_lf_kind, VALID_LF_KINDS

    if not is_valid_lf_kind(kind):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": f"Invalid kind {kind!r}",
                "valid_kinds": sorted(VALID_LF_KINDS),
            },
        )
    try:
        # Create storage service
        storage_service = FileStorageService(db, ecosystem_id)

        # Upload file
        result = await storage_service.upload_file(
            file_data=file.file,
            filename=file.filename,
            content_type=file.content_type,
            agent_id=agent_id,
            user_id=user.id,
            provider_name=storage_provider,
            kind=kind,
        )
        
        if not result.get('success'):
            if result.get('quota_exceeded'):
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail={
                        "message": "Upload would exceed configured storage quota",
                        "quota": result.get('quota_details', {}),
                    },
                )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Upload failed: {result.get('error_message', 'Unknown error')}"
            )
        
        # Get the created file record
        file_record = db.query(FileRecord).filter(
            FileRecord.id == result['file_id']
        ).first()
        
        if not file_record:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="File record not found after upload"
            )
        
        return FileRecordResponse.from_orm(file_record)
        
    except Exception as e:
        logger.error(f"File upload failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Upload failed due to an internal error"
        )

@router.get("/files", response_model=List[FileRecordResponse])
async def list_files(
    prefix: str = "",
    limit: int = 1000,
    agent_id: Optional[int] = None,
    storage_provider: Optional[str] = None,
    include_deleted: bool = False,
    deleted_only: bool = False,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """List files with optional filtering.

    Soft-deleted files are excluded by default. Pass `include_deleted=true` to
    surface them (useful for the recoverable-files UI), or `deleted_only=true`
    to limit the response to soft-deleted rows.
    """
    try:
        query = db.query(FileRecord).filter(FileRecord.ecosystem_id == ecosystem_id)

        if agent_id is not None:
            query = query.filter(FileRecord.agent_id == agent_id)

        if prefix:
            query = query.filter(FileRecord.canonical_key.like(f"{prefix}%"))

        if storage_provider:
            provider_row = db.query(FileStorageProvider).filter(
                FileStorageProvider.provider_name == storage_provider,
                FileStorageProvider.ecosystem_id.in_([ecosystem_id, ADMIN_ECOSYSTEM_ID]),
            ).first()
            if provider_row:
                query = query.filter(FileRecord.storage_provider_id == provider_row.id)

        if deleted_only:
            query = query.filter(FileRecord.deleted_at.isnot(None))
        elif not include_deleted:
            query = query.filter(FileRecord.deleted_at.is_(None))

        records = query.order_by(FileRecord.created_at.desc()).limit(limit).all()
        return [FileRecordResponse.from_orm(r) for r in records]

    except Exception as e:
        logger.error(f"File listing failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="File listing failed due to an internal error"
        )

@router.get("/files/{file_id}", response_model=FileRecordResponse)
async def get_file_info(
    file_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get file information"""
    file_record = db.query(FileRecord).filter(
        FileRecord.id == file_id,
        FileRecord.ecosystem_id == ecosystem_id
    ).first()
    
    if not file_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found"
        )
    
    return FileRecordResponse.from_orm(file_record)

async def _hard_purge_file_async(
    db: Session,
    file_record: FileRecord,
    ecosystem_id: int,
) -> None:
    """Destructively remove a file from storage AND drop the FileRecord row.

    Used by `?hard=true` and the `purge_soft_deleted_files` beat task. Marks
    `purged_at` only as a transitional step before row removal so that any
    in-flight observer sees the terminal state.
    """
    storage_service = FileStorageService(db, ecosystem_id)
    canonical_key = file_record.canonical_key

    # Storage delete is best-effort — a missing object should not block the
    # database row from being purged (otherwise a half-deleted file lingers
    # forever). Failures are surfaced via logs and the message bus event.
    try:
        await storage_service.delete_file_by_key(canonical_key)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            f"Storage purge failed for file {file_record.id} "
            f"(canonical_key={canonical_key}): {exc}. Proceeding with row removal."
        )

    # delete_file_by_key already removes the row when storage delete succeeds;
    # only do it ourselves if the row is still present (storage failure path).
    surviving = db.query(FileRecord).filter(FileRecord.id == file_record.id).first()
    if surviving is not None:
        surviving.purged_at = datetime.now(timezone.utc)
        db.flush()
        db.delete(surviving)
        db.commit()


@router.delete("/files/{file_id}")
async def delete_file(
    file_id: int,
    hard: bool = False,
    reason: Optional[str] = None,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Delete a file.

    Default behaviour is a soft-delete: sets `deleted_at`, records the actor
    and reason, and leaves the underlying storage object intact for the grace
    window (recoverable via `POST /files/{file_id}/restore`). The
    `purge_soft_deleted_files` beat task hard-purges rows older than the
    configured retention.

    Pass `?hard=true` to bypass the grace window and purge immediately
    (storage object + database row). Files under legal hold cannot be deleted.
    """
    file_record = db.query(FileRecord).filter(
        FileRecord.id == file_id,
        FileRecord.ecosystem_id == ecosystem_id,
    ).first()

    if not file_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found",
        )

    if file_record.lf_legal_hold:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="File is under legal hold and cannot be deleted",
        )

    if file_record.purged_at is not None:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="File has already been permanently purged",
        )

    if hard:
        if not user.is_superuser:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only superusers can hard-purge files. Use soft-delete instead.",
            )
        try:
            await _hard_purge_file_async(db, file_record, ecosystem_id)
        except Exception as exc:  # noqa: BLE001
            logger.error(f"Hard purge failed for file {file_id}: {exc}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to permanently purge file",
            )
        return {"message": "File permanently purged", "file_id": file_id, "hard": True}

    # Soft-delete path
    if file_record.deleted_at is not None:
        return {
            "message": "File already soft-deleted",
            "file_id": file_id,
            "deleted_at": file_record.deleted_at.isoformat(),
        }

    file_record.deleted_at = datetime.now(timezone.utc)
    file_record.deleted_by_user_id = user.id
    file_record.deleted_reason = (reason or "user_delete")[:200]
    db.commit()

    return {
        "message": "File soft-deleted (recoverable during grace window)",
        "file_id": file_id,
        "deleted_at": file_record.deleted_at.isoformat(),
    }


@router.post("/files/{file_id}/restore")
async def restore_file(
    file_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Restore a soft-deleted file.

    Returns 410 if the file has already been hard-purged (storage object gone),
    404 if the file does not exist or belongs to a different ecosystem.
    """
    file_record = db.query(FileRecord).filter(
        FileRecord.id == file_id,
        FileRecord.ecosystem_id == ecosystem_id,
    ).first()

    if not file_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found",
        )

    if file_record.purged_at is not None:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="File has been permanently purged and cannot be restored",
        )

    if file_record.deleted_at is None:
        return {"message": "File is not deleted", "file_id": file_id}

    file_record.deleted_at = None
    file_record.deleted_by_user_id = None
    file_record.deleted_reason = None
    db.commit()

    return {"message": "File restored", "file_id": file_id}

@router.post("/files/{file_id}/process")
async def process_file(
    file_id: int,
    pipeline_name: str = "extract",
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Process a file through the specified pipeline"""
    try:
        processing_service = FileProcessingService(db, ecosystem_id)
        success = await processing_service.process_file(file_id, pipeline_name)
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to start file processing"
            )
        
        return {"message": f"File processing started for pipeline: {pipeline_name}"}
        
    except Exception as e:
        logger.error(f"File processing failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="File processing failed due to an internal error"
        )

@router.get("/health")
async def get_file_storage_health(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get overall file storage system health"""
    try:
        # Get basic stats
        total_providers = db.query(FileStorageProvider).filter(
            FileStorageProvider.ecosystem_id == ADMIN_ECOSYSTEM_ID
        ).count()
        
        active_providers = db.query(FileStorageProvider).filter(
            FileStorageProvider.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            FileStorageProvider.is_active == True
        ).count()
        
        total_files = db.query(FileRecord).filter(
            FileRecord.ecosystem_id == ecosystem_id
        ).count()
        
        total_size = db.query(func.sum(FileRecord.size_bytes)).filter(
            FileRecord.ecosystem_id == ecosystem_id
        ).scalar() or 0
        
        return {
            "status": "healthy",
            "ecosystem_id": ecosystem_id,
            "total_providers": total_providers,
            "active_providers": active_providers,
            "total_files": total_files,
            "total_size_bytes": total_size,
            "timestamp": datetime.now(timezone.utc)
        }
    except Exception as e:
        logger.error(f"Error getting file storage health: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get file storage health"
        )

@router.get("/providers/{provider_id}/stats", response_model=ProviderStatistics)
async def get_provider_statistics(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get detailed statistics for a specific storage provider"""
    try:
        # Verify provider exists and user has access
        provider = db.query(FileStorageProvider).filter(
            FileStorageProvider.id == provider_id
        ).first()
        
        if not provider:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Storage provider not found"
            )
        
        # Check if user has access to this provider
        if not user.is_superuser and ecosystem_id != ADMIN_ECOSYSTEM_ID:
            if not provider.is_public:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied to this storage provider"
                )
        
        # Get file statistics
        files_query = db.query(FileRecord).filter(
            FileRecord.storage_provider_id == provider_id,
            FileRecord.ecosystem_id == ecosystem_id
        )
        
        file_count = files_query.count()
        total_size = files_query.with_entities(func.sum(FileRecord.size_bytes)).scalar() or 0
        
        # Get last file upload
        last_file = files_query.order_by(FileRecord.created_at.desc()).first()
        last_file_upload = last_file.created_at if last_file else None
        
        # Calculate directory count (simplified - count unique prefixes)
        directory_count = 0
        if file_count > 0:
            # This is a simplified approach - in practice you'd want more sophisticated directory detection
            unique_prefixes = set()
            for file_record in files_query.limit(1000):  # Limit for performance
                if '/' in file_record.canonical_key:
                    prefix = file_record.canonical_key.rsplit('/', 1)[0]
                    unique_prefixes.add(prefix)
            directory_count = len(unique_prefixes)
        
        # Mock storage usage (in real implementation, get from provider)
        storage_used_percentage = min(95.0, (total_size / (1024 * 1024 * 1024 * 100)) * 100)  # Assume 100GB capacity
        available_space = None  # Most providers don't expose this easily
        
        # Mock error rate and response time (in real implementation, get from monitoring)
        error_rate = 0.0
        avg_response_time_ms = 150.0
        
        return ProviderStatistics(
            provider_id=provider_id,
            file_count=file_count,
            total_size_bytes=total_size,
            directory_count=directory_count,
            last_file_upload=last_file_upload,
            storage_used_percentage=storage_used_percentage,
            available_space=available_space,
            error_rate=error_rate,
            avg_response_time_ms=avg_response_time_ms
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting provider statistics: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get provider statistics"
        )

@router.get("/providers/{provider_id}/health", response_model=ProviderHealth)
async def get_provider_health(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get health status for a specific storage provider"""
    try:
        # Verify provider exists and user has access
        provider = db.query(FileStorageProvider).filter(
            FileStorageProvider.id == provider_id
        ).first()
        
        if not provider:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Storage provider not found"
            )
        
        # Check if user has access to this provider
        if not user.is_superuser and ecosystem_id != ADMIN_ECOSYSTEM_ID:
            if not provider.is_public:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied to this storage provider"
                )
        
        # Mock health check (in real implementation, test provider connectivity)
        is_healthy = provider.is_active
        connectivity_status = "connected" if provider.is_active else "disconnected"
        storage_status = "normal" if provider.is_active else "critical"
        performance_status = "normal" if provider.is_active else "degraded"
        
        # Mock error counts (in real implementation, get from monitoring)
        error_count = 0
        warning_count = 0
        recommendations = []
        
        if not provider.is_active:
            recommendations.append("Provider is currently inactive")
        
        if provider.is_default and not provider.is_active:
            recommendations.append("Default provider is inactive - consider activating or changing default")
        
        return ProviderHealth(
            provider_id=provider_id,
            is_healthy=is_healthy,
            last_check=datetime.now(timezone.utc),
            connectivity_status=connectivity_status,
            storage_status=storage_status,
            performance_status=performance_status,
            error_count=error_count,
            warning_count=warning_count,
            recommendations=recommendations
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting provider health: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get provider health"
        )


@router.post("/providers/{provider_id}/test")
async def test_storage_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Real connectivity test: upload a tiny object, read it back, delete it.
    Unlike GET /providers/{id}/health (which only reports is_active), this
    actually exercises the credentials + bucket so an operator can confirm the
    storage integration works end-to-end. Mirrors the messaging/social /test
    pattern."""
    provider = db.query(FileStorageProvider).filter(
        FileStorageProvider.id == provider_id
    ).first()
    if not provider:
        raise HTTPException(status_code=404, detail="Storage provider not found")
    if not user.is_superuser and ecosystem_id != ADMIN_ECOSYSTEM_ID and not provider.is_public:
        raise HTTPException(status_code=403, detail="Access denied to this storage provider")

    import io
    import uuid
    from modules.storage.factory import StorageProviderFactory

    try:
        sp = StorageProviderFactory.get_provider(provider.provider_name, provider.provider_config or {})
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Provider unavailable: {exc}"}
    if sp is None:
        return {"success": False, "error": f"Unknown/unavailable storage provider: {provider.provider_name}"}

    key = f"_lf_healthcheck/{uuid.uuid4().hex}.txt"
    payload = b"laborforge storage round-trip test"
    steps = {"upload": False, "read_back": False, "delete": False}
    try:
        await sp.upload_file(io.BytesIO(payload), key, content_type="text/plain")
        steps["upload"] = True
        data = await sp.download_file(key)
        got = data.read() if hasattr(data, "read") else data
        steps["read_back"] = bool(got) and bytes(got) == payload
        steps["delete"] = bool(await sp.delete_file(key))
        all_ok = all(steps.values())
        return {"success": all_ok, "error": None if all_ok else "Round-trip incomplete", "details": steps}
    except Exception as exc:  # noqa: BLE001
        try:
            await sp.delete_file(key)  # best-effort cleanup
        except Exception:
            pass
        return {"success": False, "error": str(exc), "details": steps}

@router.post("/migrate", response_model=MigrationStatus)
async def start_file_migration(
    migration_request: MigrationRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Start migration of files between storage providers"""
    try:
        # Verify both providers exist and user has access
        source_provider = db.query(FileStorageProvider).filter(
            FileStorageProvider.id == migration_request.source_provider_id
        ).first()
        
        target_provider = db.query(FileStorageProvider).filter(
            FileStorageProvider.id == migration_request.target_provider_id
        ).first()
        
        if not source_provider or not target_provider:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="One or both storage providers not found"
            )
        
        # Check if user has access to both providers
        if not user.is_superuser and ecosystem_id != ADMIN_ECOSYSTEM_ID:
            if not source_provider.is_public or not target_provider.is_public:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied to one or both storage providers"
                )
        
        # Get files to migrate
        files_query = db.query(FileRecord).filter(
            FileRecord.storage_provider_id == migration_request.source_provider_id,
            FileRecord.ecosystem_id == ecosystem_id
        )
        
        if migration_request.file_ids:
            files_query = files_query.filter(FileRecord.id.in_(migration_request.file_ids))
        
        files = files_query.all()
        
        if not files:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No files found to migrate"
            )
        
        # Calculate migration details
        total_size = sum(f.size_bytes for f in files)
        file_ids = [f.id for f in files]
        migration_id = f"migration_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{user.id}"

        # Start async migration task
        from modules.tasks.file_migration_tasks import migrate_files

        migrate_files.delay(
            migration_id=migration_id,
            file_ids=file_ids,
            source_provider_id=migration_request.source_provider_id,
            target_provider_id=migration_request.target_provider_id,
            ecosystem_id=ecosystem_id,
            user_id=user.id,
            delete_source=migration_request.delete_source if hasattr(migration_request, 'delete_source') else False
        )

        return MigrationStatus(
            migration_id=migration_id,
            status="pending",
            progress=0,
            files_total=len(files),
            files_migrated=0,
            files_failed=0,
            total_size_bytes=total_size,
            migrated_size_bytes=0,
            started_at=datetime.now(timezone.utc),
            estimated_completion=None,
            error_message=None,
            details={"note": "Migration started in background. Use GET /migrate/{migration_id} to check status."}
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error starting file migration: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to start file migration"
        )

@router.get("/migrate/{migration_id}", response_model=MigrationStatus)
async def get_migration_status(
    migration_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get status of a file migration operation"""
    from modules.tasks.file_migration_tasks import get_migration_status as get_status

    status_data = get_status(migration_id)

    if not status_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Migration '{migration_id}' not found"
        )

    # Parse datetime strings back to datetime objects
    started_at = None
    if status_data.get("started_at"):
        started_at = datetime.fromisoformat(status_data["started_at"].replace("Z", "+00:00"))

    estimated_completion = None
    if status_data.get("estimated_completion"):
        estimated_completion = datetime.fromisoformat(status_data["estimated_completion"].replace("Z", "+00:00"))

    return MigrationStatus(
        migration_id=status_data.get("migration_id", migration_id),
        status=status_data.get("status", "unknown"),
        progress=status_data.get("progress", 0),
        files_total=status_data.get("files_total", 0),
        files_migrated=status_data.get("files_migrated", 0),
        files_failed=status_data.get("files_failed", 0),
        total_size_bytes=status_data.get("total_size_bytes", 0),
        migrated_size_bytes=status_data.get("migrated_size_bytes", 0),
        started_at=started_at,
        estimated_completion=estimated_completion,
        error_message=status_data.get("error_message"),
        details=status_data.get("details", {})
    )

@router.get("/providers/availability")
async def get_provider_availability(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get availability status of all storage providers."""
    try:
        from modules.storage.factory import StorageProviderFactory
        
        availability = {}
        for provider_name in StorageProviderFactory.get_all_providers():
            is_available = StorageProviderFactory.is_provider_available(provider_name)
            availability[provider_name] = {
                "available": is_available,
                "reason": None if is_available else "Dependencies not installed"
            }
        
        return {
            "ecosystem_id": ecosystem_id,
            "providers": availability,
            "summary": {
                "total_providers": len(availability),
                "available_providers": len([p for p in availability.values() if p["available"]]),
                "unavailable_providers": len([p for p in availability.values() if not p["available"]])
            }
        }
        
    except Exception as e:
        logger.error(f"Error getting provider availability: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get provider availability"
        ) 