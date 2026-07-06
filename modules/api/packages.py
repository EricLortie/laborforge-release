"""
Package Operations API

REST endpoints for applying YAML packages at runtime.
Enables non-destructive updates without requiring full reset/seed.
"""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.dependencies import (
    get_current_ecosystem_id,
    get_db,
)
from modules.api.auth import current_active_user, get_current_superuser
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.models import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/packages", tags=["packages"])


# =============================================================================
# Request/Response Models
# =============================================================================

class PackageInfo(BaseModel):
    """Basic package information."""
    slug: str
    name: str
    path: str
    version: str
    target_ecosystem: Optional[str] = None
    category: Optional[str] = None


class PackageListResponse(BaseModel):
    """Response for listing available packages."""
    agents: List[PackageInfo]
    jobs: List[PackageInfo]
    total_agents: int
    total_jobs: int


class FieldChange(BaseModel):
    """A single field change."""
    field: str
    old: Any
    new: Any
    change: str  # added, removed, modified, unchanged


class PackageDiffResponse(BaseModel):
    """Response for package diff."""
    entity_type: str
    entity_slug: str
    package_path: str
    exists_in_db: bool
    has_changes: bool
    summary: str
    changes: List[FieldChange]
    unchanged_count: int
    warnings: List[str] = []


class ApplyPackageRequest(BaseModel):
    """Request to apply a package."""
    package_path: str = Field(..., description="Path to package directory")
    dry_run: bool = Field(False, description="Preview only without making changes")
    change_summary: Optional[str] = Field(None, description="Description for version history")
    target_ecosystem_id: Optional[int] = Field(None, description="Override target ecosystem")


class ApplyPackageResponse(BaseModel):
    """Response from applying a package."""
    success: bool
    entity_type: str
    entity_slug: str
    entity_id: Optional[int] = None
    created: bool = False
    updated: bool = False
    version_number: Optional[int] = None
    changed_fields: List[str] = []
    error: Optional[str] = None
    dry_run: bool = False
    warnings: List[str] = []


class BulkApplyRequest(BaseModel):
    """Request to apply multiple packages."""
    package_type: str = Field(..., description="'agent' or 'job'")
    dry_run: bool = Field(True, description="Preview only (default True for safety)")
    filter_slugs: Optional[List[str]] = Field(None, description="Only apply these slugs")
    target_ecosystem_id: Optional[int] = Field(None, description="Override ecosystem")


class BulkApplySummary(BaseModel):
    """Summary of bulk apply operation."""
    total: int
    created: int
    updated: int
    unchanged: int
    failed: int


class BulkApplyResponse(BaseModel):
    """Response from bulk apply."""
    package_type: str
    dry_run: bool
    results: List[ApplyPackageResponse]
    summary: BulkApplySummary


# =============================================================================
# Endpoints
# =============================================================================

@router.get(
    "/available",
    response_model=PackageListResponse,
    summary="List available packages",
    description="List all YAML packages available in imports/packages/",
)
async def list_available_packages(
    package_type: Optional[str] = Query(None, description="Filter by type: 'agent' or 'job'"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """List all available packages that can be applied."""
    from modules.services.package_apply_service import PackageApplyService

    service = PackageApplyService(
        db=db,
        ecosystem_id=ecosystem_id,
        user_id=current_user.id,
    )

    result = service.list_available_packages(package_type=package_type)

    return PackageListResponse(
        agents=[PackageInfo(**a) for a in result.get("agents", [])],
        jobs=[PackageInfo(**j) for j in result.get("jobs", [])],
        total_agents=len(result.get("agents", [])),
        total_jobs=len(result.get("jobs", [])),
    )


@router.get(
    "/diff/agent",
    response_model=PackageDiffResponse,
    summary="Diff agent package",
    description="Compare an agent package against the database state",
)
async def diff_agent_package(
    package_path: str = Query(..., description="Path to agent package"),
    target_ecosystem_id: Optional[int] = Query(None, description="Override target ecosystem"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Preview changes that would occur if an agent package were applied."""
    from modules.services.package_apply_service import PackageApplyService
    resolved_target_ecosystem_id = target_ecosystem_id or ecosystem_id
    require_ecosystem_membership_or_superuser(db, current_user, resolved_target_ecosystem_id)

    service = PackageApplyService(
        db=db,
        ecosystem_id=resolved_target_ecosystem_id,
        user_id=current_user.id,
    )

    diff = service.diff_agent_package(package_path, resolved_target_ecosystem_id)

    return PackageDiffResponse(
        entity_type=diff.entity_type,
        entity_slug=diff.entity_slug,
        package_path=diff.package_path,
        exists_in_db=diff.exists_in_db,
        has_changes=diff.has_changes,
        summary=diff.summary,
        changes=[FieldChange(**c.to_dict()) for c in diff.field_diffs if c.change_type != "unchanged"],
        unchanged_count=len([c for c in diff.field_diffs if c.change_type == "unchanged"]),
        warnings=diff.warnings,
    )


@router.get(
    "/diff/job",
    response_model=PackageDiffResponse,
    summary="Diff job package",
    description="Compare a job package against the database state",
)
async def diff_job_package(
    package_path: str = Query(..., description="Path to job package"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Preview changes that would occur if a job package were applied."""
    from modules.services.package_apply_service import PackageApplyService

    service = PackageApplyService(
        db=db,
        ecosystem_id=ecosystem_id,
        user_id=current_user.id,
    )

    diff = service.diff_job_package(package_path)

    return PackageDiffResponse(
        entity_type=diff.entity_type,
        entity_slug=diff.entity_slug,
        package_path=diff.package_path,
        exists_in_db=diff.exists_in_db,
        has_changes=diff.has_changes,
        summary=diff.summary,
        changes=[FieldChange(**c.to_dict()) for c in diff.field_diffs if c.change_type != "unchanged"],
        unchanged_count=len([c for c in diff.field_diffs if c.change_type == "unchanged"]),
        warnings=diff.warnings,
    )


@router.post(
    "/apply/agent",
    response_model=ApplyPackageResponse,
    summary="Apply agent package",
    description="Apply an agent YAML package, creating or updating the agent with versioning",
)
async def apply_agent_package(
    request: ApplyPackageRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_superuser),  # Superuser only
):
    """
    Apply an agent package to the database.

    This creates or updates an agent with full field replacement (unlike seeding
    which only updates the enabled flag). A version snapshot is created for rollback.

    Requires superuser permissions for safety.
    """
    from modules.services.package_apply_service import PackageApplyService

    service = PackageApplyService(
        db=db,
        ecosystem_id=request.target_ecosystem_id or ecosystem_id,
        user_id=current_user.id,
    )

    result = await service.apply_agent_package(
        package_path=request.package_path,
        target_ecosystem_id=request.target_ecosystem_id or ecosystem_id,
        dry_run=request.dry_run,
        change_summary=request.change_summary,
    )

    if not result.success and not request.dry_run:
        raise HTTPException(status_code=400, detail=result.error)

    return ApplyPackageResponse(**result.to_dict())


@router.post(
    "/apply/job",
    response_model=ApplyPackageResponse,
    summary="Apply job package",
    description="Apply a job YAML package, creating or updating the job template with versioning",
)
async def apply_job_package(
    request: ApplyPackageRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_superuser),  # Superuser only
):
    """
    Apply a job package to the database.

    Creates or updates a job template and creates a new release with the
    package configuration. A version snapshot is created for rollback.

    Requires superuser permissions for safety.
    """
    from modules.services.package_apply_service import PackageApplyService

    service = PackageApplyService(
        db=db,
        ecosystem_id=ecosystem_id,
        user_id=current_user.id,
    )

    result = await service.apply_job_package(
        package_path=request.package_path,
        dry_run=request.dry_run,
        change_summary=request.change_summary,
    )

    if not result.success and not request.dry_run:
        raise HTTPException(status_code=400, detail=result.error)

    return ApplyPackageResponse(**result.to_dict())


@router.post(
    "/apply/bulk",
    response_model=BulkApplyResponse,
    summary="Apply all packages",
    description="Apply all packages of a given type from imports/",
)
async def apply_all_packages(
    request: BulkApplyRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_superuser),  # Superuser only
):
    """
    Apply all packages of a given type.

    By default runs in dry_run mode for safety. Set dry_run=False to actually
    apply changes.

    Requires superuser permissions.
    """
    if request.package_type not in ("agent", "job", "operating_mode"):
        raise HTTPException(
            status_code=400,
            detail="package_type must be 'agent', 'job', or 'operating_mode'",
        )

    from modules.services.package_apply_service import PackageApplyService

    service = PackageApplyService(
        db=db,
        ecosystem_id=request.target_ecosystem_id or ecosystem_id,
        user_id=current_user.id,
    )

    if request.package_type == "agent":
        results = await service.apply_all_agent_packages(
            target_ecosystem_id=request.target_ecosystem_id or ecosystem_id,
            dry_run=request.dry_run,
            filter_slugs=request.filter_slugs,
        )
    elif request.package_type == "operating_mode":
        # Operating modes are system-scoped by default (owner_ecosystem_id=None);
        # an explicit target_ecosystem_id installs a tenant-local mode instead.
        results = await service.apply_all_operating_mode_packages(
            target_ecosystem_id=request.target_ecosystem_id,
            dry_run=request.dry_run,
            filter_slugs=request.filter_slugs,
        )
    else:
        results = await service.apply_all_job_packages(
            dry_run=request.dry_run,
            filter_slugs=request.filter_slugs,
        )

    # Build summary
    created = sum(1 for r in results if r.created)
    updated = sum(1 for r in results if r.updated)
    failed = sum(1 for r in results if not r.success)
    unchanged = len(results) - created - updated - failed

    return BulkApplyResponse(
        package_type=request.package_type,
        dry_run=request.dry_run,
        results=[ApplyPackageResponse(**r.to_dict()) for r in results],
        summary=BulkApplySummary(
            total=len(results),
            created=created,
            updated=updated,
            unchanged=unchanged,
            failed=failed,
        ),
    )


@router.get(
    "/diff/all",
    summary="Diff all packages",
    description="Compare all packages against database state to see drift",
)
async def diff_all_packages(
    package_type: Optional[str] = Query(None, description="Filter: 'agent', 'job', or all"),
    only_with_changes: bool = Query(True, description="Only show packages with differences"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """
    Compare all packages against database state.

    Useful for understanding drift between YAML packages and deployed configuration.
    """
    from modules.services.package_apply_service import PackageApplyService
    from modules.import_package.reader import find_agent_packages, find_job_packages
    import os

    service = PackageApplyService(
        db=db,
        ecosystem_id=ecosystem_id,
        user_id=current_user.id,
    )

    results = {"agents": [], "jobs": []}

    # Diff agents
    if package_type in (None, "agent"):
        agents_path = os.path.join(service.packages_path, "agents")
        if os.path.exists(agents_path):
            for reader in find_agent_packages(agents_path):
                if reader.is_valid():
                    diff = service.diff_agent_package(reader.package_path, ecosystem_id)
                    if not only_with_changes or diff.has_changes:
                        results["agents"].append(diff.to_dict())

    # Diff jobs
    if package_type in (None, "job"):
        jobs_path = os.path.join(service.packages_path, "jobs")
        if os.path.exists(jobs_path):
            for reader in find_job_packages(jobs_path):
                if reader.is_valid():
                    diff = service.diff_job_package(reader.package_path)
                    if not only_with_changes or diff.has_changes:
                        results["jobs"].append(diff.to_dict())

    agents_with_changes = sum(1 for d in results["agents"] if d.get("has_changes"))
    jobs_with_changes = sum(1 for d in results["jobs"] if d.get("has_changes"))

    return {
        "agents": results["agents"],
        "jobs": results["jobs"],
        "summary": {
            "total_agents": len(results["agents"]),
            "agents_with_changes": agents_with_changes,
            "total_jobs": len(results["jobs"]),
            "jobs_with_changes": jobs_with_changes,
            "only_with_changes": only_with_changes,
        },
    }
