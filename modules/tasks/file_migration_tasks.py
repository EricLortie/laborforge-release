"""
File Migration Tasks

Background tasks for migrating files between storage providers.
Tracks progress in Redis for status monitoring.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from io import BytesIO

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask
from modules.models import FileRecord, FileStorageProvider
from modules.cache_manager import RedisCacheManager

logger = logging.getLogger(__name__)

# Redis key prefix for migration status
MIGRATION_STATUS_PREFIX = "file_migration"
MIGRATION_TTL = 86400 * 7  # 7 days


def _get_migration_cache_key(migration_id: str) -> str:
    """Build Redis key for migration status."""
    cache = RedisCacheManager()
    return cache.build_key(MIGRATION_STATUS_PREFIX, migration_id)


def get_migration_status(migration_id: str) -> Optional[Dict[str, Any]]:
    """
    Get current migration status from Redis.

    Returns:
        Migration status dict or None if not found.
    """
    try:
        cache = RedisCacheManager()
        key = _get_migration_cache_key(migration_id)
        data = cache.get(key)
        return data
    except Exception as e:
        logger.error(f"Failed to get migration status for {migration_id}: {e}")
        return None


def _update_migration_status(migration_id: str, status: Dict[str, Any]) -> None:
    """Update migration status in Redis."""
    try:
        cache = RedisCacheManager()
        key = _get_migration_cache_key(migration_id)
        cache.set(key, status, ttl=MIGRATION_TTL)
    except Exception as e:
        logger.error(f"Failed to update migration status for {migration_id}: {e}")


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.file_migration_tasks.migrate_files',
    max_retries=2,
    default_retry_delay=120,  # 2 minutes between retries
    acks_late=True,
    reject_on_worker_lost=True,
    soft_time_limit=3600,  # 1 hour soft limit
    time_limit=3660,  # 1 hour + 1 min hard limit
)
def migrate_files(
    self,
    migration_id: str,
    file_ids: List[int],
    source_provider_id: int,
    target_provider_id: int,
    ecosystem_id: int,
    user_id: int,
    delete_source: bool = False
) -> Dict[str, Any]:
    """
    Migrate files from one storage provider to another.

    Args:
        migration_id: Unique migration identifier
        file_ids: List of file IDs to migrate
        source_provider_id: Source storage provider ID
        target_provider_id: Target storage provider ID
        ecosystem_id: Ecosystem ID for multi-tenancy
        user_id: User who initiated the migration
        delete_source: Whether to delete source files after migration

    Returns:
        Dict with migration results
    """
    return asyncio.get_event_loop().run_until_complete(
        _migrate_files_impl(
            self,
            migration_id,
            file_ids,
            source_provider_id,
            target_provider_id,
            ecosystem_id,
            user_id,
            delete_source
        )
    )


async def _migrate_files_impl(
    task,
    migration_id: str,
    file_ids: List[int],
    source_provider_id: int,
    target_provider_id: int,
    ecosystem_id: int,
    user_id: int,
    delete_source: bool
) -> Dict[str, Any]:
    """Implementation of file migration."""
    from modules.database import SessionLocal
    from modules.storage.factory import StorageProviderFactory

    db = SessionLocal()
    started_at = datetime.now(timezone.utc)

    # Initialize status
    status = {
        "migration_id": migration_id,
        "status": "in_progress",
        "progress": 0,
        "files_total": len(file_ids),
        "files_migrated": 0,
        "files_failed": 0,
        "total_size_bytes": 0,
        "migrated_size_bytes": 0,
        "started_at": started_at.isoformat(),
        "estimated_completion": None,
        "error_message": None,
        "details": {
            "failed_files": [],
            "migrated_files": []
        }
    }
    _update_migration_status(migration_id, status)

    try:
        # Get providers
        source_provider_record = db.query(FileStorageProvider).filter(
            FileStorageProvider.id == source_provider_id,
            FileStorageProvider.ecosystem_id == ecosystem_id
        ).first()

        target_provider_record = db.query(FileStorageProvider).filter(
            FileStorageProvider.id == target_provider_id,
            FileStorageProvider.ecosystem_id == ecosystem_id
        ).first()

        if not source_provider_record or not target_provider_record:
            status["status"] = "failed"
            status["error_message"] = "Source or target provider not found"
            _update_migration_status(migration_id, status)
            return status

        # Create provider instances
        source_provider = StorageProviderFactory.get_provider(
            source_provider_record.provider_name,
            source_provider_record.provider_config
        )
        target_provider = StorageProviderFactory.get_provider(
            target_provider_record.provider_name,
            target_provider_record.provider_config
        )

        # Get files to migrate
        files = db.query(FileRecord).filter(
            FileRecord.id.in_(file_ids),
            FileRecord.storage_provider_id == source_provider_id,
            FileRecord.ecosystem_id == ecosystem_id
        ).all()

        status["files_total"] = len(files)
        status["total_size_bytes"] = sum(f.size_bytes for f in files)
        _update_migration_status(migration_id, status)

        # Migrate each file
        for idx, file_record in enumerate(files):
            try:
                # Download from source
                file_data = await source_provider.download_file(file_record.provider_object_key)
                if file_data is None:
                    raise Exception(f"Failed to download file {file_record.id}")

                # Read file data into memory for upload
                if hasattr(file_data, 'read'):
                    content = file_data.read()
                    file_data.close()
                else:
                    content = file_data

                # Upload to target
                upload_result = await target_provider.upload_file(
                    file_data=BytesIO(content),
                    key=file_record.canonical_key,
                    content_type=file_record.content_type,
                    metadata={
                        "lf_ecosystem_id": str(file_record.lf_ecosystem_id),
                        "lf_kind": file_record.lf_kind,
                        "original_filename": file_record.original_filename,
                        "sha256_hash": file_record.sha256_hash,
                    }
                )

                # Update file record
                old_key = file_record.provider_object_key
                file_record.storage_provider_id = target_provider_id
                file_record.provider_object_key = upload_result.get("key", file_record.canonical_key)
                file_record.provider_version_id = upload_result.get("version_id")

                # Delete source if requested
                if delete_source and hasattr(source_provider, 'delete_file'):
                    try:
                        await source_provider.delete_file(old_key)
                    except Exception as del_error:
                        logger.warning(f"Failed to delete source file {old_key}: {del_error}")

                status["files_migrated"] += 1
                status["migrated_size_bytes"] += file_record.size_bytes
                status["details"]["migrated_files"].append({
                    "file_id": file_record.id,
                    "filename": file_record.original_filename
                })

            except Exception as e:
                logger.error(f"Failed to migrate file {file_record.id}: {e}")
                status["files_failed"] += 1
                status["details"]["failed_files"].append({
                    "file_id": file_record.id,
                    "filename": file_record.original_filename,
                    "error": str(e)
                })

            # Update progress
            status["progress"] = int(((idx + 1) / len(files)) * 100)
            _update_migration_status(migration_id, status)

        # Commit database changes
        db.commit()

        # Final status
        completed_at = datetime.now(timezone.utc)
        if status["files_failed"] == 0:
            status["status"] = "completed"
        elif status["files_migrated"] > 0:
            status["status"] = "partial"
        else:
            status["status"] = "failed"

        status["progress"] = 100
        status["completed_at"] = completed_at.isoformat()
        status["duration_seconds"] = (completed_at - started_at).total_seconds()
        _update_migration_status(migration_id, status)

        logger.info(
            f"Migration {migration_id} completed: "
            f"{status['files_migrated']}/{status['files_total']} files, "
            f"{status['files_failed']} failures"
        )

        return status

    except Exception as e:
        logger.error(f"Migration {migration_id} failed: {e}")
        status["status"] = "failed"
        status["error_message"] = str(e)
        _update_migration_status(migration_id, status)
        db.rollback()
        raise

    finally:
        db.close()
