"""
Asset Localization Tasks

Background tasks for downloading external images/assets from uploaded content
and storing them locally for reliability and performance.

These are I/O bound tasks that download external resources and should run
in the low_priority queue to avoid blocking more critical operations.
"""
import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask
from modules.models import (
    Content,
    FileRecord,
    ExternalAssetMapping,
)

logger = logging.getLogger(__name__)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.asset_localization_tasks.localize_content_assets',
    queue='low_priority',
    max_retries=2,
    default_retry_delay=120,  # 2 minutes between retries
    acks_late=True,
    reject_on_worker_lost=True,
    soft_time_limit=600,  # 10 minutes soft limit
    time_limit=660,  # 11 minutes hard limit
)
def localize_content_assets(
    self,
    file_id: int,
    ecosystem_id: int,
    external_urls: List[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Localize external assets referenced in content.

    This task:
    1. Creates/looks up ExternalAssetMapping for each external URL
    2. Creates ExternalAssetReference to link content to mappings
    3. Downloads pending assets
    4. Updates content with local URLs (optional)

    Args:
        file_id: ID of the FileRecord containing the content
        ecosystem_id: Ecosystem ID for multi-tenancy
        external_urls: List of external URL info dicts from content extraction

    Returns:
        Dict with processing summary
    """
    return asyncio.run(_localize_content_assets_impl(
        self, file_id, ecosystem_id, external_urls
    ))


async def _localize_content_assets_impl(
    task,
    file_id: int,
    ecosystem_id: int,
    external_urls: List[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Implementation of localize_content_assets."""
    from modules.services.external_asset_service import ExternalAssetService

    db = task.db
    result = {
        "success": True,
        "file_id": file_id,
        "ecosystem_id": ecosystem_id,
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "urls_found": 0,
        "mappings_created": 0,
        "downloads_completed": 0,
        "downloads_failed": 0,
        "downloads_skipped": 0,
        "errors": [],
    }

    try:
        # Verify file exists
        file_record = db.query(FileRecord).filter(
            FileRecord.id == file_id
        ).first()

        if not file_record:
            result["success"] = False
            result["errors"].append(f"FileRecord {file_id} not found")
            return result

        service = ExternalAssetService(db, ecosystem_id)

        # If external_urls not provided, we can't process
        if not external_urls:
            logger.info(f"No external URLs provided for file {file_id}")
            return result

        result["urls_found"] = len(external_urls)

        # Process URLs - create mappings and references
        process_result = await service.process_content_urls(
            external_urls=external_urls,
            source_file_id=file_id,
        )

        result["mappings_created"] = process_result.get("new_mappings", 0)
        result["existing_mappings"] = process_result.get("existing_mappings", 0)
        result["references_created"] = process_result.get("references_created", 0)
        result["skipped_blocked"] = process_result.get("skipped_blocked", 0)

        # Download pending assets
        mapping_ids = process_result.get("mapping_ids", [])
        for mapping_id in mapping_ids:
            try:
                download_result = await service.download_asset(mapping_id)

                if download_result.get("success"):
                    result["downloads_completed"] += 1
                elif download_result.get("status") == "skipped":
                    result["downloads_skipped"] += 1
                elif download_result.get("status") == "already_completed":
                    result["downloads_completed"] += 1
                else:
                    result["downloads_failed"] += 1
                    result["errors"].append(
                        f"Mapping {mapping_id}: {download_result.get('error', 'Unknown error')}"
                    )
            except Exception as e:
                result["downloads_failed"] += 1
                result["errors"].append(f"Mapping {mapping_id}: {str(e)}")
                logger.error(f"Error downloading asset mapping {mapping_id}: {e}")

        await service.close()

        logger.info(
            f"Asset localization complete for file {file_id}: "
            f"{result['downloads_completed']} completed, "
            f"{result['downloads_failed']} failed, "
            f"{result['downloads_skipped']} skipped"
        )

        return result

    except Exception as e:
        logger.error(f"Asset localization failed for file {file_id}: {e}")
        result["success"] = False
        result["errors"].append(str(e))
        return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.asset_localization_tasks.retry_failed_assets',
    queue='low_priority',
    max_retries=1,
    acks_late=True,
    soft_time_limit=1800,  # 30 minutes soft limit
    time_limit=1860,  # 31 minutes hard limit
)
def retry_failed_assets(
    self,
    ecosystem_id: int,
    max_retries: int = 3,
    batch_size: int = 50,
) -> Dict[str, Any]:
    """
    Retry downloading failed external assets.

    This task finds all failed asset mappings that haven't exceeded
    the retry limit and attempts to download them again.

    Args:
        ecosystem_id: Ecosystem ID for multi-tenancy
        max_retries: Maximum retry count to consider
        batch_size: Number of assets to process per run

    Returns:
        Dict with retry summary
    """
    return asyncio.run(_retry_failed_assets_impl(
        self, ecosystem_id, max_retries, batch_size
    ))


async def _retry_failed_assets_impl(
    task,
    ecosystem_id: int,
    max_retries: int = 3,
    batch_size: int = 50,
) -> Dict[str, Any]:
    """Implementation of retry_failed_assets."""
    from modules.services.external_asset_service import ExternalAssetService

    db = task.db
    result = {
        "success": True,
        "ecosystem_id": ecosystem_id,
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "found_for_retry": 0,
        "retries_successful": 0,
        "retries_failed": 0,
        "errors": [],
    }

    try:
        service = ExternalAssetService(db, ecosystem_id)

        # Get failed mappings eligible for retry
        failed_mappings = await service.get_failed_mappings(
            max_retries=max_retries,
            limit=batch_size,
        )

        result["found_for_retry"] = len(failed_mappings)

        if not failed_mappings:
            logger.info(f"No failed assets to retry for ecosystem {ecosystem_id}")
            return result

        # Retry each mapping
        for mapping in failed_mappings:
            try:
                # Reset status to pending for retry
                mapping.status = "pending"
                db.commit()

                download_result = await service.download_asset(mapping.id)

                if download_result.get("success"):
                    result["retries_successful"] += 1
                else:
                    result["retries_failed"] += 1
                    result["errors"].append(
                        f"Mapping {mapping.id}: {download_result.get('error', 'Unknown error')}"
                    )
            except Exception as e:
                result["retries_failed"] += 1
                result["errors"].append(f"Mapping {mapping.id}: {str(e)}")
                logger.error(f"Error retrying asset mapping {mapping.id}: {e}")

        await service.close()

        logger.info(
            f"Asset retry complete for ecosystem {ecosystem_id}: "
            f"{result['retries_successful']} successful, "
            f"{result['retries_failed']} failed"
        )

        return result

    except Exception as e:
        logger.error(f"Asset retry task failed for ecosystem {ecosystem_id}: {e}")
        result["success"] = False
        result["errors"].append(str(e))
        return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.asset_localization_tasks.process_pending_assets',
    queue='low_priority',
    max_retries=1,
    acks_late=True,
    soft_time_limit=1800,  # 30 minutes soft limit
    time_limit=1860,  # 31 minutes hard limit
)
def process_pending_assets(
    self,
    ecosystem_id: int,
    batch_size: int = 100,
) -> Dict[str, Any]:
    """
    Process any pending asset mappings that haven't been downloaded yet.

    This is a catch-all task that can be run periodically to ensure
    all pending assets eventually get downloaded.

    Args:
        ecosystem_id: Ecosystem ID for multi-tenancy
        batch_size: Number of assets to process per run

    Returns:
        Dict with processing summary
    """
    return asyncio.run(_process_pending_assets_impl(
        self, ecosystem_id, batch_size
    ))


async def _process_pending_assets_impl(
    task,
    ecosystem_id: int,
    batch_size: int = 100,
) -> Dict[str, Any]:
    """Implementation of process_pending_assets."""
    from modules.services.external_asset_service import ExternalAssetService

    db = task.db
    result = {
        "success": True,
        "ecosystem_id": ecosystem_id,
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "found_pending": 0,
        "downloads_completed": 0,
        "downloads_failed": 0,
        "downloads_skipped": 0,
        "errors": [],
    }

    try:
        service = ExternalAssetService(db, ecosystem_id)

        # Get pending mappings
        pending_mappings = await service.get_pending_mappings(limit=batch_size)
        result["found_pending"] = len(pending_mappings)

        if not pending_mappings:
            logger.info(f"No pending assets to process for ecosystem {ecosystem_id}")
            return result

        # Download each pending asset
        for mapping in pending_mappings:
            try:
                download_result = await service.download_asset(mapping.id)

                if download_result.get("success"):
                    result["downloads_completed"] += 1
                elif download_result.get("status") == "skipped":
                    result["downloads_skipped"] += 1
                else:
                    result["downloads_failed"] += 1
                    result["errors"].append(
                        f"Mapping {mapping.id}: {download_result.get('error', 'Unknown error')}"
                    )
            except Exception as e:
                result["downloads_failed"] += 1
                result["errors"].append(f"Mapping {mapping.id}: {str(e)}")
                logger.error(f"Error processing pending asset {mapping.id}: {e}")

        await service.close()

        logger.info(
            f"Pending asset processing complete for ecosystem {ecosystem_id}: "
            f"{result['downloads_completed']} completed, "
            f"{result['downloads_failed']} failed, "
            f"{result['downloads_skipped']} skipped"
        )

        return result

    except Exception as e:
        logger.error(f"Pending asset task failed for ecosystem {ecosystem_id}: {e}")
        result["success"] = False
        result["errors"].append(str(e))
        return result
