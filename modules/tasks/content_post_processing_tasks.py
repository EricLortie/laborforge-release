"""
Content Post-Processing Tasks

Background tasks for processing uploaded content after extraction:
- Embed metadata fetching (YouTube, Twitter, Spotify, etc.)
- Content structure storage (headings, TOC, reading time)

These tasks run in the low_priority queue to avoid blocking critical operations.
"""
import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask
from modules.models import FileRecord, EmbedMetadata

logger = logging.getLogger(__name__)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.content_post_processing_tasks.process_content_metadata',
    queue='low_priority',
    max_retries=2,
    default_retry_delay=60,  # 1 minute between retries
    acks_late=True,
    reject_on_worker_lost=True,
    soft_time_limit=300,  # 5 minutes soft limit
    time_limit=360,  # 6 minutes hard limit
)
def process_content_metadata(
    self,
    file_id: int,
    ecosystem_id: int,
    embed_urls: List[Dict[str, Any]] = None,
    content_structure: Dict[str, Any] = None,
    content_stats: Dict[str, Any] = None,
) -> Dict[str, Any]:
    """
    Process content metadata after extraction.

    This task:
    1. Stores content structure (headings, TOC) in ContentStructure table
    2. Creates EmbedMetadata records for embeddable URLs
    3. Fetches oEmbed data for supported providers

    Args:
        file_id: ID of the FileRecord
        ecosystem_id: Ecosystem ID for multi-tenancy
        embed_urls: List of embed URL info dicts from extraction
        content_structure: Heading/TOC structure from extraction
        content_stats: Content statistics from extraction

    Returns:
        Dict with processing summary
    """
    return asyncio.run(_process_content_metadata_impl(
        self, file_id, ecosystem_id, embed_urls, content_structure, content_stats
    ))


async def _process_content_metadata_impl(
    task,
    file_id: int,
    ecosystem_id: int,
    embed_urls: List[Dict[str, Any]] = None,
    content_structure: Dict[str, Any] = None,
    content_stats: Dict[str, Any] = None,
) -> Dict[str, Any]:
    """Implementation of process_content_metadata."""
    from modules.services.embed_metadata_service import EmbedMetadataService
    from modules.services.content_structure_service import ContentStructureService

    db = task.db
    result = {
        "success": True,
        "file_id": file_id,
        "ecosystem_id": ecosystem_id,
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "structure_stored": False,
        "embed_urls_found": 0,
        "embed_metadata_created": 0,
        "oembed_fetched": 0,
        "oembed_failed": 0,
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

        # Store content structure
        if content_structure or content_stats:
            try:
                structure_service = ContentStructureService(db, ecosystem_id)
                await structure_service.store_structure(
                    file_id=file_id,
                    content_structure=content_structure or {},
                    content_stats=content_stats or {},
                )
                result["structure_stored"] = True
                logger.info(f"Stored content structure for file {file_id}")
            except Exception as e:
                logger.error(f"Failed to store content structure for file {file_id}: {e}")
                result["errors"].append(f"Structure storage failed: {str(e)}")

        # Process embed URLs
        if embed_urls:
            result["embed_urls_found"] = len(embed_urls)

            embed_service = EmbedMetadataService(db, ecosystem_id)

            # Create metadata records and references
            embed_result = await embed_service.process_embed_urls(
                embed_urls=embed_urls,
                source_file_id=file_id,
            )

            result["embed_metadata_created"] = embed_result.get("new_metadata", 0)
            result["existing_metadata"] = embed_result.get("existing_metadata", 0)

            # Fetch oEmbed data for new metadata records
            metadata_ids = embed_result.get("metadata_ids", [])
            for metadata_id in metadata_ids:
                try:
                    fetch_result = await embed_service.fetch_oembed(metadata_id)
                    if fetch_result.get("success"):
                        result["oembed_fetched"] += 1
                    elif fetch_result.get("status") == "unsupported":
                        pass  # Don't count as failure
                    elif fetch_result.get("status") == "already_completed":
                        result["oembed_fetched"] += 1
                    else:
                        result["oembed_failed"] += 1
                except Exception as e:
                    result["oembed_failed"] += 1
                    result["errors"].append(f"oEmbed fetch for {metadata_id}: {str(e)}")
                    logger.error(f"Error fetching oEmbed for metadata {metadata_id}: {e}")

            await embed_service.close()

        logger.info(
            f"Content metadata processing complete for file {file_id}: "
            f"structure={result['structure_stored']}, "
            f"embeds_created={result['embed_metadata_created']}, "
            f"oembed_fetched={result['oembed_fetched']}"
        )

        return result

    except Exception as e:
        logger.error(f"Content metadata processing failed for file {file_id}: {e}")
        result["success"] = False
        result["errors"].append(str(e))
        return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.content_post_processing_tasks.retry_failed_oembed',
    queue='low_priority',
    max_retries=1,
    acks_late=True,
    soft_time_limit=900,  # 15 minutes soft limit
    time_limit=960,  # 16 minutes hard limit
)
def retry_failed_oembed(
    self,
    ecosystem_id: int,
    max_retries: int = 3,
    batch_size: int = 50,
) -> Dict[str, Any]:
    """
    Retry fetching oEmbed data for failed embed metadata records.

    Args:
        ecosystem_id: Ecosystem ID for multi-tenancy
        max_retries: Maximum retry count to consider
        batch_size: Number of records to process per run

    Returns:
        Dict with retry summary
    """
    return asyncio.run(_retry_failed_oembed_impl(
        self, ecosystem_id, max_retries, batch_size
    ))


async def _retry_failed_oembed_impl(
    task,
    ecosystem_id: int,
    max_retries: int = 3,
    batch_size: int = 50,
) -> Dict[str, Any]:
    """Implementation of retry_failed_oembed."""
    from modules.services.embed_metadata_service import EmbedMetadataService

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
        service = EmbedMetadataService(db, ecosystem_id)

        # Get failed metadata eligible for retry
        failed_metadata = await service.get_failed_metadata(
            max_retries=max_retries,
            limit=batch_size,
        )

        result["found_for_retry"] = len(failed_metadata)

        if not failed_metadata:
            logger.info(f"No failed oEmbed records to retry for ecosystem {ecosystem_id}")
            return result

        # Retry each metadata record
        for metadata in failed_metadata:
            try:
                # Reset status to pending for retry
                metadata.status = "pending"
                db.commit()

                fetch_result = await service.fetch_oembed(metadata.id)

                if fetch_result.get("success"):
                    result["retries_successful"] += 1
                else:
                    result["retries_failed"] += 1
                    result["errors"].append(
                        f"Metadata {metadata.id}: {fetch_result.get('error', 'Unknown error')}"
                    )
            except Exception as e:
                result["retries_failed"] += 1
                result["errors"].append(f"Metadata {metadata.id}: {str(e)}")
                logger.error(f"Error retrying oEmbed for metadata {metadata.id}: {e}")

        await service.close()

        logger.info(
            f"oEmbed retry complete for ecosystem {ecosystem_id}: "
            f"{result['retries_successful']} successful, "
            f"{result['retries_failed']} failed"
        )

        return result

    except Exception as e:
        logger.error(f"oEmbed retry task failed for ecosystem {ecosystem_id}: {e}")
        result["success"] = False
        result["errors"].append(str(e))
        return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.content_post_processing_tasks.process_pending_oembed',
    queue='low_priority',
    max_retries=1,
    acks_late=True,
    soft_time_limit=900,  # 15 minutes soft limit
    time_limit=960,  # 16 minutes hard limit
)
def process_pending_oembed(
    self,
    ecosystem_id: int,
    batch_size: int = 100,
) -> Dict[str, Any]:
    """
    Process any pending embed metadata that hasn't had oEmbed fetched yet.

    This is a catch-all task that can be run periodically to ensure
    all pending oEmbed records eventually get processed.

    Args:
        ecosystem_id: Ecosystem ID for multi-tenancy
        batch_size: Number of records to process per run

    Returns:
        Dict with processing summary
    """
    return asyncio.run(_process_pending_oembed_impl(
        self, ecosystem_id, batch_size
    ))


async def _process_pending_oembed_impl(
    task,
    ecosystem_id: int,
    batch_size: int = 100,
) -> Dict[str, Any]:
    """Implementation of process_pending_oembed."""
    from modules.services.embed_metadata_service import EmbedMetadataService

    db = task.db
    result = {
        "success": True,
        "ecosystem_id": ecosystem_id,
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "found_pending": 0,
        "fetched_successful": 0,
        "fetched_failed": 0,
        "unsupported": 0,
        "errors": [],
    }

    try:
        service = EmbedMetadataService(db, ecosystem_id)

        # Get pending metadata
        pending_metadata = await service.get_pending_metadata(limit=batch_size)
        result["found_pending"] = len(pending_metadata)

        if not pending_metadata:
            logger.info(f"No pending oEmbed records to process for ecosystem {ecosystem_id}")
            return result

        # Fetch oEmbed for each pending record
        for metadata in pending_metadata:
            try:
                fetch_result = await service.fetch_oembed(metadata.id)

                if fetch_result.get("success"):
                    result["fetched_successful"] += 1
                elif fetch_result.get("status") == "unsupported":
                    result["unsupported"] += 1
                else:
                    result["fetched_failed"] += 1
                    result["errors"].append(
                        f"Metadata {metadata.id}: {fetch_result.get('error', 'Unknown error')}"
                    )
            except Exception as e:
                result["fetched_failed"] += 1
                result["errors"].append(f"Metadata {metadata.id}: {str(e)}")
                logger.error(f"Error processing pending oEmbed {metadata.id}: {e}")

        await service.close()

        logger.info(
            f"Pending oEmbed processing complete for ecosystem {ecosystem_id}: "
            f"{result['fetched_successful']} successful, "
            f"{result['fetched_failed']} failed, "
            f"{result['unsupported']} unsupported"
        )

        return result

    except Exception as e:
        logger.error(f"Pending oEmbed task failed for ecosystem {ecosystem_id}: {e}")
        result["success"] = False
        result["errors"].append(str(e))
        return result
