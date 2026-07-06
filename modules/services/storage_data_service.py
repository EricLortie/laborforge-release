"""
Storage Data Service

Provides analytics and statistics for file storage system including
storage providers, file records, and processing jobs.

This service consolidates all storage-related queries and metrics without
modifying storage behavior or file operations.
"""

from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from sqlalchemy import func, desc, case
from datetime import datetime, timedelta, timezone

from modules.models import (
    FileStorageProvider,
    FileRecord,
    FileVersion,
    FileProcessingJob
)
from modules.cascading_config import CascadingConfigManager
from modules.log_handlers_utils import get_logger

logger = get_logger("storage_data_service")


class StorageDataService:
    """
    Analytics service for file storage system.
    
    Provides structured data for dashboards and reports without
    interfering with file storage or retrieval operations.
    
    Usage:
        # Platform-level (all ecosystems)
        service = StorageDataService(db)
        stats = service.get_all_stats()
        
        # Ecosystem-level
        service = StorageDataService(db, ecosystem_id=5)
        stats = service.get_all_stats()
    """
    
    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        """
        Initialize service.
        
        Args:
            db: Database session (system database)
            ecosystem_id: Optional ecosystem ID for scoped queries
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        # Pass db to avoid connection leaks in long-running processes
        self.config_manager = CascadingConfigManager(self.db)
    
    def _filter_by_ecosystem(self, query, model):
        """Apply ecosystem filter to query if ecosystem_id is set."""
        if self.ecosystem_id:
            # FileProcessingJob doesn't have ecosystem_id, need to join with FileRecord
            if model == FileProcessingJob:
                from sqlalchemy.orm import aliased
                file_alias = aliased(FileRecord)
                return query.join(file_alias, FileProcessingJob.file_id == file_alias.id).filter(
                    file_alias.ecosystem_id == self.ecosystem_id
                )
            return query.filter(model.ecosystem_id == self.ecosystem_id)
        return query
    
    def _filter_by_time_range(self, query, model, time_range: str = "7d"):
        """Apply time range filter to query."""
        time_map = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "30d": timedelta(days=30),
            "90d": timedelta(days=90)
        }
        
        if time_range not in time_map:
            time_range = "7d"
        
        cutoff = datetime.now(timezone.utc) - time_map[time_range]
        return query.filter(model.created_at >= cutoff)
    
    def get_provider_overview(self) -> Dict[str, Any]:
        """
        Get high-level storage provider statistics.
        
        Returns:
            Dictionary with provider counts and types
        """
        # Get storage providers
        provider_query = self.db.query(FileStorageProvider)
        provider_query = self._filter_by_ecosystem(provider_query, FileStorageProvider)
        
        total_providers = provider_query.count()
        active_providers = provider_query.filter(FileStorageProvider.is_active == True).count()
        
        # Count by provider type (using provider_name as type identifier)
        provider_types = {}
        for provider in provider_query.all():
            provider_type = provider.provider_name  # e.g., 'aws_s3', 'local', 'minio'
            provider_types[provider_type] = provider_types.get(provider_type, 0) + 1
        
        return {
            "total_providers": total_providers,
            "active_providers": active_providers,
            "inactive_providers": total_providers - active_providers,
            "provider_types": provider_types
        }
    
    def get_file_statistics(self) -> Dict[str, Any]:
        """
        Get file storage statistics.

        Returns counts and sizes split by lifecycle state (live / soft-deleted)
        plus breakdowns by lf_kind, content_type, and storage provider.
        Soft-deleted files are reported separately so callers (and quota
        enforcement) can distinguish "actual" usage from recoverable rows.
        """
        # Live = not soft-deleted, not purged. Deleted = soft-deleted but not
        # yet hard-purged (still occupies storage during grace window).
        live_query = self.db.query(FileRecord).filter(FileRecord.deleted_at.is_(None))
        deleted_query = self.db.query(FileRecord).filter(
            FileRecord.deleted_at.isnot(None),
            FileRecord.purged_at.is_(None),
        )
        live_query = self._filter_by_ecosystem(live_query, FileRecord)
        deleted_query = self._filter_by_ecosystem(deleted_query, FileRecord)

        live_count = live_query.count()
        deleted_count = deleted_query.count()

        live_size = self._sum_bytes(live_query)
        deleted_size = self._sum_bytes(deleted_query)

        avg_size = self.db.query(func.avg(FileRecord.size_bytes))
        avg_size = self._filter_by_ecosystem(avg_size, FileRecord)
        avg_size = avg_size.filter(FileRecord.deleted_at.is_(None))
        avg_size_result = avg_size.scalar() or 0

        # Count by content type (live only)
        content_types: Dict[str, int] = {}
        for content_type, count in self._group_count(live_query, FileRecord.content_type):
            content_types[content_type or "unknown"] = count

        # Count by lf_kind (live only) — chat_attachment vs vector_source vs avatar etc.
        by_kind_count: Dict[str, int] = {}
        by_kind_bytes: Dict[str, int] = {}
        kind_q = self.db.query(
            FileRecord.lf_kind,
            func.count(FileRecord.id),
            func.coalesce(func.sum(FileRecord.size_bytes), 0),
        ).filter(FileRecord.deleted_at.is_(None))
        if self.ecosystem_id:
            kind_q = kind_q.filter(FileRecord.ecosystem_id == self.ecosystem_id)
        for lf_kind, count, size_bytes in kind_q.group_by(FileRecord.lf_kind).all():
            key = lf_kind or "unknown"
            by_kind_count[key] = int(count)
            by_kind_bytes[key] = int(size_bytes)

        # Count by storage provider (live only)
        files_by_provider: Dict[str, int] = {}
        bytes_by_provider: Dict[str, int] = {}
        provider_q = self.db.query(
            FileStorageProvider.provider_name,
            func.count(FileRecord.id),
            func.coalesce(func.sum(FileRecord.size_bytes), 0),
        ).join(
            FileRecord, FileRecord.storage_provider_id == FileStorageProvider.id
        ).filter(FileRecord.deleted_at.is_(None))
        if self.ecosystem_id:
            provider_q = provider_q.filter(FileRecord.ecosystem_id == self.ecosystem_id)
        for provider_name, count, size_bytes in provider_q.group_by(FileStorageProvider.provider_name).all():
            files_by_provider[provider_name] = int(count)
            bytes_by_provider[provider_name] = int(size_bytes)

        return {
            # Backwards-compatible fields (live counts)
            "total_files": live_count,
            "total_size_bytes": int(live_size),
            "total_size_mb": round(live_size / (1024 * 1024), 2),
            "total_size_gb": round(live_size / (1024 * 1024 * 1024), 2),
            "average_file_size_bytes": round(avg_size_result, 2),
            "file_types": content_types,
            "files_by_provider": files_by_provider,
            # New: lifecycle + breakdown details
            "lifecycle": {
                "live_files": live_count,
                "live_size_bytes": int(live_size),
                "soft_deleted_files": deleted_count,
                "soft_deleted_size_bytes": int(deleted_size),
            },
            "by_kind": {
                "files": by_kind_count,
                "bytes": by_kind_bytes,
            },
            "by_provider_bytes": bytes_by_provider,
        }

    def _sum_bytes(self, query) -> int:
        """Sum size_bytes on a FileRecord query. Returns 0 if empty."""
        sub = query.with_entities(func.coalesce(func.sum(FileRecord.size_bytes), 0))
        return int(sub.scalar() or 0)

    def _group_count(self, query, column):
        """Yield (value, count) pairs grouped by `column`."""
        sub = query.with_entities(column, func.count(FileRecord.id)).group_by(column)
        for value, count in sub.all():
            yield value, int(count)
    
    def get_file_activity(self, time_range: str = "7d") -> Dict[str, Any]:
        """
        Get file activity statistics.
        
        Args:
            time_range: Time range for statistics
        
        Returns:
            Dictionary with upload/download activity
        """
        # Get recent file uploads
        upload_query = self.db.query(FileRecord)
        upload_query = self._filter_by_ecosystem(upload_query, FileRecord)
        upload_query = self._filter_by_time_range(upload_query, FileRecord, time_range)
        
        uploads_count = upload_query.count()
        
        # Total size uploaded
        uploads_size = self.db.query(func.sum(FileRecord.size_bytes))
        uploads_size = self._filter_by_ecosystem(uploads_size, FileRecord)
        uploads_size = self._filter_by_time_range(uploads_size, FileRecord, time_range)
        uploads_size_result = uploads_size.scalar() or 0
        
        # Get file versions (tracks updates)
        version_query = self.db.query(FileVersion)
        
        # Join with file records to filter by ecosystem
        if self.ecosystem_id:
            version_query = version_query.join(
                FileRecord,
                FileVersion.file_id == FileRecord.id
            ).filter(FileRecord.ecosystem_id == self.ecosystem_id)
        
        version_query = self._filter_by_time_range(version_query, FileVersion, time_range)
        
        versions_count = version_query.count()
        
        return {
            "uploads_count": uploads_count,
            "uploads_size_bytes": int(uploads_size_result),
            "uploads_size_mb": round(uploads_size_result / (1024 * 1024), 2),
            "file_versions_created": versions_count,
            "time_range": time_range
        }
    
    def get_processing_jobs(self, time_range: str = "7d") -> Dict[str, Any]:
        """
        Get file processing job statistics.
        
        Args:
            time_range: Time range for statistics
        
        Returns:
            Dictionary with processing job counts and status
        """
        # Get processing jobs
        job_query = self.db.query(FileProcessingJob)
        job_query = self._filter_by_ecosystem(job_query, FileProcessingJob)
        job_query = self._filter_by_time_range(job_query, FileProcessingJob, time_range)
        
        total_jobs = job_query.count()
        
        # Count by status
        pending = job_query.filter(FileProcessingJob.status == "pending").count()
        processing = job_query.filter(FileProcessingJob.status == "processing").count()
        completed = job_query.filter(FileProcessingJob.status == "completed").count()
        failed = job_query.filter(FileProcessingJob.status == "failed").count()
        
        # Calculate success rate
        finished = completed + failed
        success_rate = (completed / finished * 100) if finished > 0 else 0
        
        # Average processing time - need to calculate from started_at/completed_at
        # FileProcessingJob doesn't have processing_duration_seconds, skip for now
        avg_duration_result = 0
        
        return {
            "total_jobs": total_jobs,
            "pending": pending,
            "processing": processing,
            "completed": completed,
            "failed": failed,
            "success_rate": round(success_rate, 2),
            "average_processing_duration_seconds": round(avg_duration_result, 2),
            "time_range": time_range
        }
    
    def get_provider_details(self) -> List[Dict[str, Any]]:
        """
        Get detailed information about storage providers.
        
        Returns:
            List of provider details
        """
        provider_query = self.db.query(FileStorageProvider)
        provider_query = self._filter_by_ecosystem(provider_query, FileStorageProvider)
        
        results = []
        for provider in provider_query.all():
            # Count files using this provider
            file_count = self.db.query(func.count(FileRecord.id)).filter(
                FileRecord.storage_provider_id == provider.id
            )
            
            if self.ecosystem_id:
                file_count = file_count.filter(FileRecord.ecosystem_id == self.ecosystem_id)
            
            file_count_result = file_count.scalar() or 0
            
            # Total size on this provider
            total_size = self.db.query(func.sum(FileRecord.size_bytes)).filter(
                FileRecord.storage_provider_id == provider.id
            )
            
            if self.ecosystem_id:
                total_size = total_size.filter(FileRecord.ecosystem_id == self.ecosystem_id)
            
            total_size_result = total_size.scalar() or 0
            
            results.append({
                "provider_id": provider.id,
                "provider_name": provider.provider_name,
                "is_active": provider.is_active,
                "is_default": provider.is_default,
                "file_count": file_count_result,
                "total_size_bytes": int(total_size_result),
                "total_size_mb": round(total_size_result / (1024 * 1024), 2),
                "total_size_gb": round(total_size_result / (1024 * 1024 * 1024), 2),
                "created_at": provider.created_at.isoformat() if provider.created_at else None
            })
        
        return results
    
    def get_largest_files(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get largest files.
        
        Args:
            limit: Maximum number of files to return
        
        Returns:
            List of file details ordered by size
        """
        file_query = self.db.query(FileRecord)
        file_query = self._filter_by_ecosystem(file_query, FileRecord)
        file_query = file_query.order_by(desc(FileRecord.size_bytes)).limit(limit)
        
        results = []
        for file_record in file_query.all():
            results.append({
                "file_id": file_record.id,
                "filename": file_record.original_filename,
                "content_type": file_record.content_type,
                "size_bytes": file_record.size_bytes,
                "size_mb": round(file_record.size_bytes / (1024 * 1024), 2) if file_record.size_bytes else 0,
                "storage_provider_id": file_record.storage_provider_id,
                "created_at": file_record.created_at.isoformat() if file_record.created_at else None
            })
        
        return results
    
    def get_recent_uploads(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get most recent file uploads.
        
        Args:
            limit: Maximum number of files to return
        
        Returns:
            List of file details ordered by upload time
        """
        file_query = self.db.query(FileRecord)
        file_query = self._filter_by_ecosystem(file_query, FileRecord)
        file_query = file_query.order_by(desc(FileRecord.created_at)).limit(limit)
        
        results = []
        for file_record in file_query.all():
            results.append({
                "file_id": file_record.id,
                "filename": file_record.original_filename,
                "content_type": file_record.content_type,
                "size_bytes": file_record.size_bytes,
                "size_mb": round(file_record.size_bytes / (1024 * 1024), 2) if file_record.size_bytes else 0,
                "storage_provider_id": file_record.storage_provider_id,
                "created_at": file_record.created_at.isoformat() if file_record.created_at else None
            })
        
        return results
    
    def get_storage_capacity_info(self) -> Dict[str, Any]:
        """
        Get storage capacity information from cascading config.

        Reads from ecosystem.settings.storage_lifecycle.quotas (with admin
        cascade and hardcoded defaults) instead of the legacy
        storage_settings block.
        """
        if not self.ecosystem_id:
            return {}

        try:
            quotas = self._get_quotas()
            file_stats = self.get_file_statistics()

            # Decide what counts toward usage based on
            # quotas.count_soft_deleted_against_quota.
            count_soft = bool(quotas.get("count_soft_deleted_against_quota", False))
            live_bytes = int(file_stats["lifecycle"]["live_size_bytes"])
            soft_bytes = int(file_stats["lifecycle"]["soft_deleted_size_bytes"])
            usage_bytes = live_bytes + (soft_bytes if count_soft else 0)

            result: Dict[str, Any] = {
                "current_usage_bytes": usage_bytes,
                "current_usage_mb": round(usage_bytes / (1024 * 1024), 2),
                "current_usage_gb": round(usage_bytes / (1024 * 1024 * 1024), 2),
                "live_bytes": live_bytes,
                "soft_deleted_bytes": soft_bytes,
                "count_soft_deleted_against_quota": count_soft,
            }

            max_total_bytes = quotas.get("max_total_bytes")
            if max_total_bytes:
                result["max_storage_bytes"] = int(max_total_bytes)
                result["max_storage_gb"] = round(max_total_bytes / (1024 * 1024 * 1024), 2)
                result["usage_percent"] = round((usage_bytes / max_total_bytes) * 100, 2) if max_total_bytes else 0
                result["available_bytes"] = max(0, int(max_total_bytes) - usage_bytes)
                result["available_gb"] = round(result["available_bytes"] / (1024 * 1024 * 1024), 2)

            max_file_bytes = quotas.get("max_file_bytes")
            if max_file_bytes:
                result["max_file_size_bytes"] = int(max_file_bytes)
                result["max_file_size_mb"] = round(max_file_bytes / (1024 * 1024), 2)

            by_kind_max = quotas.get("by_kind_max_bytes") or {}
            if by_kind_max:
                kind_usage = file_stats.get("by_kind", {}).get("bytes", {})
                result["by_kind"] = {
                    kind: {
                        "max_bytes": int(limit),
                        "usage_bytes": int(kind_usage.get(kind, 0)),
                        "available_bytes": max(0, int(limit) - int(kind_usage.get(kind, 0))),
                    }
                    for kind, limit in by_kind_max.items()
                }

            return result
        except Exception as e:
            logger.warning(f"Error getting storage capacity info: {e}")
            return {"error": str(e)}

    def check_upload_allowed(
        self,
        size_bytes: int,
        lf_kind: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Pre-upload quota check.

        Returns a dict shaped like:
            {"allowed": bool, "reason": str | None, "limit": int | None,
             "current": int | None, "would_be": int | None}

        Used by the upload endpoint to refuse over-quota uploads with
        HTTP 413 BEFORE the bytes hit storage.
        """
        if not self.ecosystem_id:
            return {"allowed": True, "reason": None}

        quotas = self._get_quotas()
        size_bytes = max(0, int(size_bytes or 0))

        # Per-file ceiling
        max_file = quotas.get("max_file_bytes")
        if max_file and size_bytes > int(max_file):
            return {
                "allowed": False,
                "reason": "max_file_bytes_exceeded",
                "limit": int(max_file),
                "current": None,
                "would_be": size_bytes,
            }

        # Total quota
        max_total = quotas.get("max_total_bytes")
        if max_total:
            count_soft = bool(quotas.get("count_soft_deleted_against_quota", False))
            live = self._sum_bytes(
                self._filter_by_ecosystem(
                    self.db.query(FileRecord).filter(FileRecord.deleted_at.is_(None)),
                    FileRecord,
                )
            )
            soft = 0
            if count_soft:
                soft = self._sum_bytes(
                    self._filter_by_ecosystem(
                        self.db.query(FileRecord).filter(
                            FileRecord.deleted_at.isnot(None),
                            FileRecord.purged_at.is_(None),
                        ),
                        FileRecord,
                    )
                )
            current = live + soft
            would_be = current + size_bytes
            if would_be > int(max_total):
                return {
                    "allowed": False,
                    "reason": "max_total_bytes_exceeded",
                    "limit": int(max_total),
                    "current": int(current),
                    "would_be": int(would_be),
                }

        # Per-kind ceiling
        if lf_kind:
            by_kind_max = quotas.get("by_kind_max_bytes") or {}
            kind_limit = by_kind_max.get(lf_kind)
            if kind_limit:
                kind_current = self._sum_bytes(
                    self._filter_by_ecosystem(
                        self.db.query(FileRecord).filter(
                            FileRecord.deleted_at.is_(None),
                            FileRecord.lf_kind == lf_kind,
                        ),
                        FileRecord,
                    )
                )
                kind_would_be = kind_current + size_bytes
                if kind_would_be > int(kind_limit):
                    return {
                        "allowed": False,
                        "reason": f"by_kind_max_bytes_exceeded:{lf_kind}",
                        "limit": int(kind_limit),
                        "current": int(kind_current),
                        "would_be": int(kind_would_be),
                    }

        return {"allowed": True, "reason": None}

    def _get_quotas(self) -> Dict[str, Any]:
        """Resolve quotas block from storage_lifecycle cascading config."""
        if self.ecosystem_id is None:
            return {}
        cfg, _, _ = self.config_manager.get_storage_lifecycle_config(self.ecosystem_id)
        return cfg.get("quotas", {}) or {}
    
    def get_all_stats(
        self,
        time_range: str = "7d",
        include_providers: bool = True,
        include_largest_files: bool = False,
        include_recent_uploads: bool = True,
        include_capacity: bool = True,
        file_limit: int = 10
    ) -> Dict[str, Any]:
        """
        Get comprehensive storage statistics (all data in one call).
        
        This is the primary method for getting all storage data at once.
        Used by dashboard endpoints and comprehensive agent tools.
        
        Args:
            time_range: Time range for statistics (1d, 7d, 30d, 90d)
            include_providers: Include provider details
            include_largest_files: Include largest files list
            include_recent_uploads: Include recent uploads list
            include_capacity: Include capacity/quota information
            file_limit: Max files in lists
        
        Returns:
            Comprehensive dictionary with all storage statistics
        """
        stats = {
            "provider_overview": self.get_provider_overview(),
            "file_statistics": self.get_file_statistics(),
            "file_activity": self.get_file_activity(time_range),
            "processing_jobs": self.get_processing_jobs(time_range),
            "ecosystem_id": self.ecosystem_id,
            "time_range": time_range,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
        if include_providers:
            stats["providers"] = self.get_provider_details()
        
        if include_largest_files:
            stats["largest_files"] = self.get_largest_files(file_limit)
        
        if include_recent_uploads:
            stats["recent_uploads"] = self.get_recent_uploads(file_limit)
        
        if include_capacity:
            stats["capacity"] = self.get_storage_capacity_info()
        
        return stats

