"""
Storage Analytics API Endpoints

Provides analytics and statistics for file storage system including
storage providers, files, and processing jobs.

Uses StorageDataService for consistent data access.

New in v0.32.4
"""

import logging
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import User, Ecosystem
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership
from modules.services.storage_data_service import StorageDataService
from modules.log_handlers_utils import get_logger
from modules.error_handler import create_safe_500_error

logger = get_logger("api.storage_analytics")
router = APIRouter(prefix="/api/storage", tags=["storage-analytics"])


@router.get("/stats")
async def get_storage_stats(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID. If not provided, returns platform-wide stats."),
    time_range: str = Query("7d", pattern="^(1d|7d|30d|90d)$"),
    include_providers: bool = Query(True, description="Include provider details"),
    include_largest_files: bool = Query(False, description="Include largest files list"),
    include_recent_uploads: bool = Query(True, description="Include recent uploads list"),
    include_capacity: bool = Query(True, description="Include capacity/quota information"),
    file_limit: int = Query(10, ge=1, le=100, description="Max files in lists"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get comprehensive file storage statistics.
    
    **New in v0.32.4**: Unified endpoint for all storage analytics.
    
    Returns:
    - Provider overview (provider counts, types: S3/Azure/GCS/MinIO/local/R2)
    - File statistics (counts, sizes by provider, file types)
    - File activity (uploads, bandwidth usage)
    - Processing jobs (status, success rates)
    - Optional: Provider details (per-provider stats)
    - Optional: Largest files
    - Optional: Recent uploads
    - Optional: Capacity information (usage, limits, quotas)
    
    **Multi-Database Aware**: Automatically routes to correct database.
    **Supports**: Platform-wide (superuser) and ecosystem-specific queries.
    
    **Performance**: Uses optimized queries for large file collections.
    """
    try:
        # Check ecosystem access if specified
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership(db, current_user, ecosystem_id)
        
        # Create service
        service = StorageDataService(db, ecosystem_id=ecosystem_id)
        
        # Get comprehensive stats
        stats = service.get_all_stats(
            time_range=time_range,
            include_providers=include_providers,
            include_largest_files=include_largest_files,
            include_recent_uploads=include_recent_uploads,
            include_capacity=include_capacity,
            file_limit=file_limit
        )
        
        return {
            "success": True,
            "data": stats,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting storage stats", logger)


@router.get("/providers")
async def get_storage_providers(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get detailed information about storage providers.
    
    Returns providers with file counts and storage usage per provider.
    
    **New in v0.32.4**
    """
    try:
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership(db, current_user, ecosystem_id)
        
        service = StorageDataService(db, ecosystem_id=ecosystem_id)
        providers = service.get_provider_details()
        
        return {
            "success": True,
            "data": providers,
            "total": len(providers),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting storage providers", logger)


@router.get("/capacity")
async def get_storage_capacity(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get storage capacity and quota information.

    Returns current usage, limits, and available capacity.

    **New in v0.32.4**
    """
    try:
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership(db, current_user, ecosystem_id)

        service = StorageDataService(db, ecosystem_id=ecosystem_id)
        capacity = service.get_storage_capacity_info()

        return {
            "success": True,
            "data": capacity,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting storage capacity", logger)


@router.get("/usage")
async def get_storage_usage(
    ecosystem_id: Optional[int] = Query(
        None,
        description=(
            "Filter by ecosystem ID. Required for non-superusers. Superusers "
            "may omit to get a per-ecosystem leaderboard."
        ),
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Lifecycle-aware storage usage breakdown.

    Distinct from /stats: this is purpose-built for the launch quota UI
    and admin "who's using disk" page. Returns bytes split by lifecycle
    state (live / soft-deleted), by lf_kind, by storage provider, plus
    quota headroom from cascading config.

    Without ecosystem_id (superuser only): returns a leaderboard sorted
    by live bytes desc.
    """
    try:
        if ecosystem_id is not None:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership(db, current_user, ecosystem_id)

            service = StorageDataService(db, ecosystem_id=ecosystem_id)
            stats = service.get_file_statistics()
            capacity = service.get_storage_capacity_info()
            return {
                "success": True,
                "data": {
                    "ecosystem_id": ecosystem_id,
                    "lifecycle": stats["lifecycle"],
                    "by_kind": stats["by_kind"],
                    "by_provider_bytes": stats["by_provider_bytes"],
                    "capacity": capacity,
                },
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        # Cross-ecosystem leaderboard — superuser only
        if not current_user.is_superuser:
            raise HTTPException(
                status_code=403,
                detail="ecosystem_id is required for non-superusers",
            )

        rows = []
        for eco in db.query(Ecosystem).filter(Ecosystem.is_active == True).all():  # noqa: E712
            svc = StorageDataService(db, ecosystem_id=eco.id)
            try:
                stats = svc.get_file_statistics()
                cap = svc.get_storage_capacity_info()
            except Exception as exc:  # noqa: BLE001
                logger.warning("usage leaderboard skipped ecosystem=%s: %s", eco.id, exc)
                continue
            rows.append({
                "ecosystem_id": eco.id,
                "ecosystem_slug": eco.slug,
                "live_bytes": stats["lifecycle"]["live_size_bytes"],
                "soft_deleted_bytes": stats["lifecycle"]["soft_deleted_size_bytes"],
                "live_files": stats["lifecycle"]["live_files"],
                "max_storage_bytes": cap.get("max_storage_bytes"),
                "usage_percent": cap.get("usage_percent"),
            })
        rows.sort(key=lambda r: r["live_bytes"], reverse=True)

        return {
            "success": True,
            "data": {"leaderboard": rows, "count": len(rows)},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting storage usage", logger)


@router.get("/recoverable")
async def get_recoverable_storage(
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    kind: Optional[str] = Query(
        None,
        description="Filter by entity kind: 'content', 'files', or omit for both",
    ),
    limit: int = Query(100, ge=1, le=500, description="Max rows per kind"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Trash view: list soft-deleted Content + FileRecord rows still in the
    grace window (recoverable via the existing per-id /restore endpoints).

    Drives the "deleted items" UI. Rows past the configured
    `storage_lifecycle.retention.soft_delete_grace_days` window are excluded
    because they're queued for hard purge by the lifecycle beat tasks
    and cannot be safely restored — see /api/storage/usage for sizing.

    Each row exposes `time_remaining_seconds` so the UI can show "purges
    in N days".
    """
    from datetime import timedelta
    from modules.models import Content, FileRecord
    from modules.cascading_config import CascadingConfigManager

    try:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        require_ecosystem_membership(db, current_user, ecosystem_id)

        cfg, _, _ = CascadingConfigManager(db).get_storage_lifecycle_config(ecosystem_id)
        grace_days = cfg.get("retention", {}).get("soft_delete_grace_days") or 30
        grace = timedelta(days=int(grace_days))
        cutoff = datetime.now(timezone.utc) - grace

        content_rows: List[Dict[str, Any]] = []
        if kind in (None, "content"):
            for c in (
                db.query(Content)
                .filter(
                    Content.ecosystem_id == ecosystem_id,
                    Content.deleted_at.isnot(None),
                    Content.deleted_at >= cutoff,
                    Content.purged_at.is_(None),
                )
                .order_by(Content.deleted_at.desc())
                .limit(limit)
                .all()
            ):
                purge_at = c.deleted_at + grace if c.deleted_at else None
                remaining = (purge_at - datetime.now(timezone.utc)).total_seconds() if purge_at else None
                content_rows.append({
                    "kind": "content",
                    "id": c.id,
                    "filename": c.filename,
                    "conversation_id": c.conversation_id,
                    "deleted_at": c.deleted_at.isoformat() if c.deleted_at else None,
                    "deleted_by_user_id": c.deleted_by_user_id,
                    "deleted_reason": c.deleted_reason,
                    "purge_at": purge_at.isoformat() if purge_at else None,
                    "time_remaining_seconds": int(remaining) if remaining is not None else None,
                    "restore_url": f"/api/content/{c.id}/restore",
                })

        file_rows: List[Dict[str, Any]] = []
        if kind in (None, "files"):
            for f in (
                db.query(FileRecord)
                .filter(
                    FileRecord.ecosystem_id == ecosystem_id,
                    FileRecord.deleted_at.isnot(None),
                    FileRecord.deleted_at >= cutoff,
                    FileRecord.purged_at.is_(None),
                )
                .order_by(FileRecord.deleted_at.desc())
                .limit(limit)
                .all()
            ):
                purge_at = f.deleted_at + grace if f.deleted_at else None
                remaining = (purge_at - datetime.now(timezone.utc)).total_seconds() if purge_at else None
                file_rows.append({
                    "kind": "files",
                    "id": f.id,
                    "filename": f.original_filename,
                    "size_bytes": int(f.size_bytes or 0),
                    "lf_kind": f.lf_kind,
                    "legal_hold": bool(f.lf_legal_hold),
                    "deleted_at": f.deleted_at.isoformat() if f.deleted_at else None,
                    "deleted_by_user_id": f.deleted_by_user_id,
                    "deleted_reason": f.deleted_reason,
                    "purge_at": purge_at.isoformat() if purge_at else None,
                    "time_remaining_seconds": int(remaining) if remaining is not None else None,
                    "restore_url": f"/api/file-storage/files/{f.id}/restore",
                })

        return {
            "success": True,
            "data": {
                "ecosystem_id": ecosystem_id,
                "grace_days": int(grace_days),
                "content": content_rows,
                "files": file_rows,
                "total_count": len(content_rows) + len(file_rows),
            },
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting recoverable storage", logger)

