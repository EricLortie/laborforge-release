"""
Ecosystem Migration API

REST endpoints for exporting and importing ecosystems between environments.

Endpoints:
- POST /api/ecosystems/{id}/export/yaml      - Export ecosystem to YAML archive
- GET  /api/ecosystems/{id}/export/{id}/status - Check export status
- GET  /api/ecosystems/{id}/export/{id}/download - Download export archive
- POST /api/ecosystems/import                - Import ecosystem from archive
- POST /api/ecosystems/migration/validate    - Validate archive
"""

from __future__ import annotations

import logging
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.dependencies import (
    get_db,
    get_current_user,
    get_current_ecosystem_id,
)
from modules.models import User, Ecosystem

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ecosystems", tags=["Ecosystem Migration"])


# --- Request/Response Models ---

class ExportRequest(BaseModel):
    """Request to export an ecosystem."""
    profile: str = Field(default="full", description="Export profile: seed_only, full, or data")
    include_runtime: bool = Field(default=True, description="Include runtime data")
    include_documents: bool = Field(default=True, description="Include document files")
    include_secrets: bool = Field(default=False, description="Include secrets (encrypted)")
    include_memories: bool = Field(default=True, description="Include agent memories")
    include_social: bool = Field(default=True, description="Include social posts/reactions")
    redact_pii: bool = Field(default=False, description="Redact personally identifiable info")


class ExportResponse(BaseModel):
    """Response from export request."""
    export_id: str
    ecosystem_id: int
    ecosystem_slug: str
    status: str  # "pending", "processing", "completed", "failed"
    created_at: str
    message: str


class ExportStatusResponse(BaseModel):
    """Status of an export operation."""
    export_id: str
    ecosystem_id: int
    ecosystem_slug: str
    status: str
    progress: Optional[int] = None
    export_path: Optional[str] = None
    archive_path: Optional[str] = None
    statistics: Optional[Dict[str, Any]] = None
    errors: Optional[List[str]] = None
    warnings: Optional[List[str]] = None
    duration_seconds: Optional[float] = None
    created_at: str
    completed_at: Optional[str] = None


class ImportRequest(BaseModel):
    """Request to import an ecosystem."""
    target_slug: Optional[str] = Field(None, description="Target ecosystem slug")
    conflict_mode: str = Field(default="skip", description="skip, update, or create_new")
    include_runtime: bool = Field(default=True, description="Include runtime data")
    include_documents: bool = Field(default=True, description="Include documents")
    preserve_timestamps: bool = Field(default=True, description="Keep original timestamps")
    trigger_vectorization: bool = Field(default=True, description="Queue docs for vectorization")
    dry_run: bool = Field(default=False, description="Validate without making changes")


class ImportResponse(BaseModel):
    """Response from import request."""
    import_id: str
    target_slug: str
    status: str  # "pending", "processing", "completed", "failed"
    ecosystem_id: Optional[int] = None
    statistics: Optional[Dict[str, Any]] = None
    errors: Optional[List[str]] = None
    warnings: Optional[List[str]] = None
    duration_seconds: Optional[float] = None


class ValidationRequest(BaseModel):
    """Request to validate an archive."""
    archive_path: Optional[str] = Field(None, description="Path to archive on server")


class ValidationResponse(BaseModel):
    """Response from validation request."""
    is_valid: bool
    manifest: Optional[Dict[str, Any]] = None
    statistics: Optional[Dict[str, Any]] = None
    errors: Optional[List[Dict[str, Any]]] = None
    warnings: Optional[List[Dict[str, Any]]] = None


# --- In-memory export tracking (would be Redis in production) ---

_export_jobs: Dict[str, Dict[str, Any]] = {}


def _create_export_job(ecosystem_id: int, ecosystem_slug: str) -> str:
    """Create a new export job entry."""
    export_id = str(uuid.uuid4())
    _export_jobs[export_id] = {
        "export_id": export_id,
        "ecosystem_id": ecosystem_id,
        "ecosystem_slug": ecosystem_slug,
        "status": "pending",
        "progress": 0,
        "export_path": None,
        "archive_path": None,
        "statistics": None,
        "errors": None,
        "warnings": None,
        "duration_seconds": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": None,
    }
    return export_id


def _update_export_job(export_id: str, **kwargs) -> None:
    """Update export job status."""
    if export_id in _export_jobs:
        _export_jobs[export_id].update(kwargs)


def _get_export_job(export_id: str) -> Optional[Dict[str, Any]]:
    """Get export job details."""
    return _export_jobs.get(export_id)


# --- Background Tasks ---

def run_export_task(
    export_id: str,
    ecosystem_id: int,
    options_dict: Dict[str, Any],
) -> None:
    """Background task to run export."""
    from modules.database import SessionLocal
    from modules.migration import EcosystemMigrator, MigrationOptions

    db = SessionLocal()
    try:
        _update_export_job(export_id, status="processing", progress=10)

        options = MigrationOptions(**options_dict)
        migrator = EcosystemMigrator(db)

        _update_export_job(export_id, progress=30)

        result = migrator.export_ecosystem(
            ecosystem_id=ecosystem_id,
            output_dir="logs/exports",
            options=options,
        )

        if result.success:
            _update_export_job(
                export_id,
                status="completed",
                progress=100,
                export_path=result.export_path,
                archive_path=result.archive_path,
                statistics=result.statistics,
                warnings=[str(w) for w in result.warnings] if result.warnings else None,
                duration_seconds=result.duration_seconds,
                completed_at=datetime.now(timezone.utc).isoformat(),
            )
        else:
            _update_export_job(
                export_id,
                status="failed",
                errors=result.errors,
                completed_at=datetime.now(timezone.utc).isoformat(),
            )

    except Exception as e:
        logger.error(f"Export task failed: {e}", exc_info=True)
        _update_export_job(
            export_id,
            status="failed",
            errors=[str(e)],
            completed_at=datetime.now(timezone.utc).isoformat(),
        )
    finally:
        db.close()


# --- API Endpoints ---

@router.post("/{ecosystem_id}/export/yaml", response_model=ExportResponse)
async def export_ecosystem_yaml(
    ecosystem_id: int,
    request: ExportRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Export an ecosystem to a YAML archive.

    Exports ecosystem seed data (YAML format matching imports/), runtime data (JSONL),
    and binary content to a compressed archive for migration to another environment.

    Requires ecosystem admin or superuser permissions.
    """
    # Check permissions
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # Check authorization (ecosystem admin or superuser)
    if not current_user.is_superuser:
        from modules.models import UserEcosystemMembership
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == current_user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
            UserEcosystemMembership.role == "admin",
        ).first()
        if not membership:
            raise HTTPException(status_code=403, detail="Ecosystem admin or superuser required")

    # Create export job
    export_id = _create_export_job(ecosystem_id, ecosystem.slug)

    # Prepare options
    options_dict = {
        "include_runtime": request.include_runtime,
        "include_documents": request.include_documents,
        "include_secrets": request.include_secrets,
        "include_memories": request.include_memories,
        "include_social": request.include_social,
        "redact_pii": request.redact_pii,
        "create_archive": True,
    }

    # Start background task
    background_tasks.add_task(run_export_task, export_id, ecosystem_id, options_dict)

    return ExportResponse(
        export_id=export_id,
        ecosystem_id=ecosystem_id,
        ecosystem_slug=ecosystem.slug,
        status="pending",
        created_at=datetime.now(timezone.utc).isoformat(),
        message="Export started. Check status endpoint for progress.",
    )


@router.get("/{ecosystem_id}/export/{export_id}/status", response_model=ExportStatusResponse)
async def get_export_status(
    ecosystem_id: int,
    export_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get the status of an export operation.
    """
    job = _get_export_job(export_id)
    if not job:
        raise HTTPException(status_code=404, detail="Export job not found")

    if job["ecosystem_id"] != ecosystem_id:
        raise HTTPException(status_code=404, detail="Export job not found for this ecosystem")

    return ExportStatusResponse(**job)


@router.get("/{ecosystem_id}/export/{export_id}/download")
async def download_export(
    ecosystem_id: int,
    export_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Download an export archive.

    Returns the tar.gz archive file for completed exports.
    """
    job = _get_export_job(export_id)
    if not job:
        raise HTTPException(status_code=404, detail="Export job not found")

    if job["ecosystem_id"] != ecosystem_id:
        raise HTTPException(status_code=404, detail="Export job not found for this ecosystem")

    if job["status"] != "completed":
        raise HTTPException(
            status_code=400,
            detail=f"Export not ready for download. Status: {job['status']}"
        )

    archive_path = job.get("archive_path")
    if not archive_path or not Path(archive_path).exists():
        raise HTTPException(status_code=404, detail="Archive file not found")

    return FileResponse(
        path=archive_path,
        filename=Path(archive_path).name,
        media_type="application/gzip",
    )


@router.post("/import", response_model=ImportResponse)
async def import_ecosystem(
    request: ImportRequest = None,
    archive: UploadFile = File(None),
    archive_path: str = Query(None, description="Path to archive on server"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Import an ecosystem from an archive.

    Either upload an archive file or specify a path to an archive on the server.
    Requires superuser permissions to create new ecosystems.
    """
    from modules.migration import EcosystemMigrator, MigrationOptions

    # Superuser required for import
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser required for import")

    request = request or ImportRequest()

    # Get archive path
    temp_file = None
    if archive:
        # Save uploaded file
        temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".tar.gz")
        content = await archive.read()
        temp_file.write(content)
        temp_file.close()
        archive_path = temp_file.name
    elif not archive_path:
        raise HTTPException(status_code=400, detail="Either archive file or archive_path required")

    try:
        if not Path(archive_path).exists():
            raise HTTPException(status_code=404, detail="Archive file not found")

        # Run import
        options = MigrationOptions(
            include_runtime=request.include_runtime,
            include_documents=request.include_documents,
            include_memories=True,
            include_social=True,
            conflict_mode=request.conflict_mode,
            preserve_timestamps=request.preserve_timestamps,
            trigger_vectorization=request.trigger_vectorization,
            dry_run=request.dry_run,
        )

        migrator = EcosystemMigrator(db)
        result = migrator.import_ecosystem(
            archive_path=archive_path,
            target_slug=request.target_slug,
            options=options,
        )

        status = "completed" if result.success else "failed"
        if request.dry_run and result.success:
            status = "validated"

        return ImportResponse(
            import_id=str(uuid.uuid4()),
            target_slug=result.ecosystem_slug,
            status=status,
            ecosystem_id=result.statistics.get("ecosystem_id") if result.statistics else None,
            statistics=result.statistics,
            errors=result.errors if result.errors else None,
            warnings=result.warnings if result.warnings else None,
            duration_seconds=result.duration_seconds,
        )

    finally:
        # Cleanup temp file
        if temp_file and Path(temp_file.name).exists():
            os.unlink(temp_file.name)


@router.post("/migration/validate", response_model=ValidationResponse)
async def validate_archive(
    archive: UploadFile = File(None),
    archive_path: str = Query(None, description="Path to archive on server"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Validate a migration archive without importing.

    Checks archive structure, manifest integrity, and file checksums.
    """
    from modules.migration import MigrationValidator

    # Get archive path
    temp_file = None
    if archive:
        temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".tar.gz")
        content = await archive.read()
        temp_file.write(content)
        temp_file.close()
        archive_path = temp_file.name
    elif not archive_path:
        raise HTTPException(status_code=400, detail="Either archive file or archive_path required")

    try:
        if not Path(archive_path).exists():
            raise HTTPException(status_code=404, detail="Archive file not found")

        validator = MigrationValidator(db)
        result = validator.validate_archive(archive_path)

        return ValidationResponse(
            is_valid=result.is_valid,
            manifest=result.manifest,
            statistics=result.statistics,
            errors=[
                {"severity": e.severity, "category": e.category, "message": e.message}
                for e in result.errors
            ] if result.errors else None,
            warnings=[
                {"severity": w.severity, "category": w.category, "message": w.message}
                for w in result.warnings
            ] if result.warnings else None,
        )

    finally:
        if temp_file and Path(temp_file.name).exists():
            os.unlink(temp_file.name)


@router.get("/migration/exports", response_model=List[ExportStatusResponse])
async def list_exports(
    ecosystem_id: int = Query(None, description="Filter by ecosystem ID"),
    status: str = Query(None, description="Filter by status"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    List export jobs.

    Returns a list of recent export operations.
    """
    jobs = list(_export_jobs.values())

    # Filter by ecosystem_id
    if ecosystem_id:
        jobs = [j for j in jobs if j["ecosystem_id"] == ecosystem_id]

    # Filter by status
    if status:
        jobs = [j for j in jobs if j["status"] == status]

    # Sort by created_at (newest first)
    jobs.sort(key=lambda j: j.get("created_at", ""), reverse=True)

    # Limit results
    jobs = jobs[:limit]

    return [ExportStatusResponse(**j) for j in jobs]
