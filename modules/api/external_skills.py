"""
External Skills API endpoints.

Provides REST access to external skill registries including:
- Registry listing and health checks
- Skill search and preview
- Skill import and sync
"""

import asyncio
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.log_handlers_utils import get_logger
from modules.models import User
from modules.registries import (
    RegistryNotEnabledError,
    RegistryNotFoundError,
    SkillAlreadyExistsError,
    SkillNotFoundError,
)
from modules.schemas.external_skill import (
    ExternalSkillCategoriesResponse,
    ExternalSkillImportRequest,
    ExternalSkillImportResponse,
    ExternalSkillMetadataResponse,
    ExternalSkillPreviewResponse,
    ExternalSkillSearchResponse,
    ImportedSkillResponse,
    ImportedSkillsListResponse,
    RegistryCreateRequest,
    RegistryHealthResponse,
    RegistryListResponse,
    RegistryResponse,
    RegistryUpdateRequest,
    SkillDiffResponse,
    SkillSyncResponse,
    UnifiedSearchResponse,
    UnifiedSkillResult,
)
from modules.services.external_skill_service import ExternalSkillService

router = APIRouter(prefix="/skills/external", tags=["external-skills"])
logger = get_logger(__name__)


# =============================================================================
# REGISTRY ENDPOINTS
# =============================================================================


@router.get("/registries", response_model=RegistryListResponse)
def list_registries(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List available skill registries.

    Returns all registries accessible to the ecosystem including:
    - System registries (available to all ecosystems)
    - Ecosystem-specific registries
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = ExternalSkillService(db, ecosystem_id, user.id)
    registries = service.list_registries()

    return RegistryListResponse(
        registries=[RegistryResponse(**r) for r in registries],
        total=len(registries),
    )


@router.get("/registries/{registry_slug}/health", response_model=RegistryHealthResponse)
async def check_registry_health(
    registry_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Check the health of a specific registry.

    Returns status, latency, and any error information.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = ExternalSkillService(db, ecosystem_id, user.id)

    try:
        result = await service.check_registry_health(registry_slug)
        return RegistryHealthResponse(
            registry_slug=result.registry_slug,
            status=result.status.value,
            message=result.message,
            latency_ms=result.latency_ms,
            last_successful_fetch=result.last_successful_fetch,
            error=result.error,
            details=result.details,
        )
    except RegistryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Registry '{registry_slug}' not found",
        )
    except RegistryNotEnabledError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Registry '{registry_slug}' is disabled",
        )


@router.get("/registries/{registry_slug}/categories", response_model=ExternalSkillCategoriesResponse)
async def list_registry_categories(
    registry_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List available categories in a registry.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = ExternalSkillService(db, ecosystem_id, user.id)

    try:
        categories = await service.list_categories(registry_slug)
        return ExternalSkillCategoriesResponse(
            categories=categories,
            registry_slug=registry_slug,
        )
    except RegistryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Registry '{registry_slug}' not found",
        )


# =============================================================================
# SEARCH ENDPOINTS
# =============================================================================


@router.get("/registries/{registry_slug}/search", response_model=ExternalSkillSearchResponse)
async def search_registry(
    registry_slug: str,
    q: str = Query(..., min_length=1, description="Search query"),
    category: Optional[str] = Query(None, description="Filter by category"),
    tags: Optional[str] = Query(None, description="Filter by tags (comma-separated)"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    use_cache: bool = Query(True, description="Use cached results"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Search for skills in an external registry.

    Supports text search, category filtering, and tag filtering.
    Results are cached by default.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = ExternalSkillService(db, ecosystem_id, user.id)
    tag_list = [t.strip() for t in tags.split(",")] if tags else None

    try:
        result = await service.search_registry(
            registry_slug=registry_slug,
            query=q,
            category=category,
            tags=tag_list,
            limit=limit,
            offset=offset,
            use_cache=use_cache,
        )

        return ExternalSkillSearchResponse(
            skills=[
                ExternalSkillMetadataResponse(
                    slug=s.slug,
                    name=s.name,
                    description=s.description,
                    category=s.category,
                    author=s.author,
                    version=s.version,
                    license=s.license,
                    tags=s.tags,
                    registry_slug=s.registry_slug,
                    source_url=s.source_url,
                    stars=s.stars,
                    downloads=s.downloads,
                    forks=s.forks,
                    verified=s.verified,
                    created_at=s.created_at,
                    updated_at=s.updated_at,
                )
                for s in result.skills
            ],
            total_count=result.total_count,
            offset=result.offset,
            limit=result.limit,
            query=result.query,
            category=result.category,
            registry_slug=result.registry_slug,
            has_more=result.has_more,
        )
    except RegistryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Registry '{registry_slug}' not found",
        )
    except RegistryNotEnabledError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Registry '{registry_slug}' is disabled",
        )


# =============================================================================
# SKILL PREVIEW ENDPOINT
# =============================================================================


@router.get("/registries/{registry_slug}/skill/{skill_slug:path}", response_model=ExternalSkillPreviewResponse)
async def preview_skill(
    registry_slug: str,
    skill_slug: str,
    use_cache: bool = Query(True, description="Use cached content"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Preview a skill from an external registry without importing.

    Returns full skill content including prompt template and dependencies.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = ExternalSkillService(db, ecosystem_id, user.id)

    try:
        preview = await service.preview_skill(
            registry_slug=registry_slug,
            skill_slug=skill_slug,
            use_cache=use_cache,
        )

        if not preview:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Skill '{skill_slug}' not found in registry '{registry_slug}'",
            )

        return ExternalSkillPreviewResponse(**preview)
    except RegistryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Registry '{registry_slug}' not found",
        )
    except RegistryNotEnabledError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Registry '{registry_slug}' is disabled",
        )


# =============================================================================
# IMPORT ENDPOINT
# =============================================================================


@router.post("/registries/{registry_slug}/import", response_model=ExternalSkillImportResponse)
async def import_skill(
    registry_slug: str,
    request: ExternalSkillImportRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Import a skill from an external registry.

    Creates a local copy of the skill with external source tracking.
    The skill can be synced with its source based on the sync_policy.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = ExternalSkillService(db, ecosystem_id, user.id)

    try:
        result = await service.import_skill(
            registry_slug=registry_slug,
            skill_slug=request.skill_slug,
            visibility=request.visibility,
            sync_policy=request.sync_policy,
            local_slug=request.local_slug,
        )

        return ExternalSkillImportResponse(
            success=result.success,
            skill_id=result.skill_id,
            skill_slug=result.skill_slug,
            error=result.error,
            registry_slug=result.registry_slug,
            source_slug=result.source_slug,
            source_version=result.source_version,
            source_checksum=result.source_checksum,
            warnings=result.warnings,
        )
    except RegistryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Registry '{registry_slug}' not found",
        )
    except RegistryNotEnabledError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Registry '{registry_slug}' is disabled",
        )
    except SkillNotFoundError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except SkillAlreadyExistsError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )


# =============================================================================
# SYNC ENDPOINTS
# =============================================================================


@router.post("/{skill_id}/sync", response_model=SkillSyncResponse)
async def sync_skill(
    skill_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Sync an imported skill with its external source.

    Updates the local skill if the source has changed.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = ExternalSkillService(db, ecosystem_id, user.id)
    result = await service.sync_skill(skill_id)

    if not result.success and result.error == "Skill not found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Skill with id {skill_id} not found",
        )

    return SkillSyncResponse(
        success=result.success,
        skill_id=result.skill_id,
        error=result.error,
        was_updated=result.was_updated,
        previous_version=result.previous_version,
        new_version=result.new_version,
        previous_checksum=result.previous_checksum,
        new_checksum=result.new_checksum,
        changed_fields=result.changed_fields,
        warnings=result.warnings,
    )


@router.get("/{skill_id}/source-diff", response_model=SkillDiffResponse)
async def get_skill_diff(
    skill_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Compare an imported skill with its external source.

    Returns detailed differences between local and remote versions.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = ExternalSkillService(db, ecosystem_id, user.id)
    result = await service.get_skill_diff(skill_id)

    if result.error == "Skill not found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Skill with id {skill_id} not found",
        )

    return SkillDiffResponse(
        skill_id=result.skill_id,
        registry_slug=result.registry_slug,
        source_slug=result.source_slug,
        has_differences=result.has_differences,
        local_version=result.local_version,
        remote_version=result.remote_version,
        local_checksum=result.local_checksum,
        remote_checksum=result.remote_checksum,
        changed_fields=result.changed_fields,
        error=result.error,
    )


# =============================================================================
# IMPORTED SKILLS ENDPOINTS
# =============================================================================


@router.get("/imported", response_model=ImportedSkillsListResponse)
def list_imported_skills(
    registry_slug: Optional[str] = Query(None, description="Filter by source registry"),
    sync_policy: Optional[str] = Query(None, description="Filter by sync policy"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List skills imported from external registries.

    Returns all imported skills with their source tracking info.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = ExternalSkillService(db, ecosystem_id, user.id)
    skills = service.get_imported_skills(
        registry_slug=registry_slug,
        sync_policy=sync_policy,
    )

    return ImportedSkillsListResponse(
        skills=[ImportedSkillResponse(**s) for s in skills],
        total=len(skills),
    )


# =============================================================================
# REGISTRY MANAGEMENT ENDPOINTS
# =============================================================================


@router.post("/registries", response_model=RegistryResponse, status_code=status.HTTP_201_CREATED)
def create_registry(
    request: RegistryCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create a new skill registry.

    System registries (is_system=True) require superuser permissions and
    are available to all ecosystems.

    Ecosystem-specific registries are only available to the creating ecosystem.
    """
    from modules.models import SkillRegistry

    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # System registries require superuser
    if request.is_system and not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can create system registries",
        )

    # Check slug uniqueness
    existing = db.query(SkillRegistry).filter(SkillRegistry.slug == request.slug).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Registry with slug '{request.slug}' already exists",
        )

    # Validate adapter type
    valid_adapters = ["clawhub", "mcp_registry", "generic_http"]
    if request.adapter_type not in valid_adapters:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid adapter_type. Must be one of: {', '.join(valid_adapters)}",
        )

    registry = SkillRegistry(
        slug=request.slug,
        name=request.name,
        description=request.description,
        adapter_type=request.adapter_type,
        base_url=request.base_url,
        api_key_secret=request.api_key_secret,
        rate_limit_rpm=request.rate_limit_rpm,
        cache_ttl_seconds=request.cache_ttl_seconds,
        ecosystem_id=None if request.is_system else ecosystem_id,
        is_system=request.is_system,
        is_enabled=request.is_enabled,
        health_status="unknown",
    )
    db.add(registry)
    db.commit()
    db.refresh(registry)

    logger.info(f"Created skill registry: {registry.slug} (is_system={registry.is_system})")

    return RegistryResponse.model_validate(registry)


@router.patch("/registries/{registry_slug}", response_model=RegistryResponse)
def update_registry(
    registry_slug: str,
    request: RegistryUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Update a skill registry.

    System registries can only be updated by superusers.
    Ecosystem registries can be updated by ecosystem members.
    """
    from modules.models import SkillRegistry

    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    registry = db.query(SkillRegistry).filter(SkillRegistry.slug == registry_slug).first()
    if not registry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Registry '{registry_slug}' not found",
        )

    # Check permissions
    if registry.is_system and not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can update system registries",
        )

    if registry.ecosystem_id and registry.ecosystem_id != ecosystem_id and not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot update registry from another ecosystem",
        )

    # Update fields
    update_data = request.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        if hasattr(registry, field):
            setattr(registry, field, value)

    db.commit()
    db.refresh(registry)

    logger.info(f"Updated skill registry: {registry.slug}")

    return RegistryResponse.model_validate(registry)


@router.delete("/registries/{registry_slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_registry(
    registry_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Delete a skill registry.

    System registries can only be deleted by superusers.
    Cannot delete registries that have imported skills.
    """
    from modules.models import Skill, SkillRegistry

    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    registry = db.query(SkillRegistry).filter(SkillRegistry.slug == registry_slug).first()
    if not registry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Registry '{registry_slug}' not found",
        )

    # Check permissions
    if registry.is_system and not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can delete system registries",
        )

    if registry.ecosystem_id and registry.ecosystem_id != ecosystem_id and not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot delete registry from another ecosystem",
        )

    # Check for imported skills
    imported_count = db.query(Skill).filter(Skill.source_registry == registry_slug).count()
    if imported_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete registry with {imported_count} imported skills. "
                   f"Delete or reassign the skills first.",
        )

    db.delete(registry)
    db.commit()

    logger.info(f"Deleted skill registry: {registry_slug}")


# =============================================================================
# UNIFIED SEARCH ENDPOINT
# =============================================================================


@router.get("/search", response_model=UnifiedSearchResponse)
async def unified_skill_search(
    q: str = Query(..., min_length=1, description="Search query"),
    category: Optional[str] = Query(None, description="Filter by category"),
    include_local: bool = Query(True, description="Include local skills"),
    include_external: bool = Query(True, description="Include external registries"),
    registries: Optional[str] = Query(
        None,
        description="Comma-separated list of registry slugs to search (default: all)",
    ),
    limit: int = Query(20, ge=1, le=100, description="Max results per source"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Unified search across local skills and external registries.

    Searches both the local skill database and configured external registries
    in parallel, returning combined results with source attribution.

    This is the primary search endpoint for discovering skills from any source.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    from modules.services.skill_service import SkillService

    results: List[UnifiedSkillResult] = []
    errors: dict = {}
    registries_searched: List[str] = []
    local_count = 0
    external_counts: dict = {}

    # Parse registry filter
    registry_filter = None
    if registries:
        registry_filter = [r.strip() for r in registries.split(",")]

    # Search local skills
    if include_local:
        try:
            registries_searched.append("local")
            skill_service = SkillService(db, ecosystem_id)
            local_skills = skill_service.get_accessible_skills(
                search=q,
                category=category,
                limit=limit,
            )
            local_count = len(local_skills)

            for skill in local_skills:
                results.append(UnifiedSkillResult(
                    slug=skill.slug,
                    name=skill.name,
                    description=skill.description,
                    category=skill.category,
                    author=skill.author,
                    version=skill.version,
                    tags=skill.tags or [],
                    source="local",
                    source_url=None,
                    id=skill.id,
                    is_imported=bool(skill.source_registry),
                    registry_slug=skill.source_registry,
                    stars=0,
                    downloads=skill.use_count or 0,
                    verified=False,
                ))
        except Exception as e:
            logger.error(f"Error searching local skills: {e}")
            errors["local"] = str(e)

    # Search external registries
    if include_external:
        service = ExternalSkillService(db, ecosystem_id, user.id)
        available_registries = service.list_registries()

        # Filter registries if specified
        if registry_filter:
            available_registries = [
                r for r in available_registries
                if r["slug"] in registry_filter
            ]

        # Search each registry in parallel
        async def search_registry_safe(reg_slug: str) -> tuple:
            try:
                result = await service.search_registry(
                    registry_slug=reg_slug,
                    query=q,
                    category=category,
                    limit=limit,
                )
                return (reg_slug, result, None)
            except Exception as e:
                return (reg_slug, None, str(e))

        tasks = [
            search_registry_safe(r["slug"])
            for r in available_registries
            if r.get("is_enabled", True)
        ]

        if tasks:
            search_results = await asyncio.gather(*tasks)

            for reg_slug, result, error in search_results:
                registries_searched.append(reg_slug)

                if error:
                    errors[reg_slug] = error
                    continue

                if result and result.skills:
                    external_counts[reg_slug] = len(result.skills)

                    for skill in result.skills:
                        # Check if already imported
                        from modules.models import Skill
                        imported = db.query(Skill).filter(
                            Skill.ecosystem_id == ecosystem_id,
                            Skill.source_registry == reg_slug,
                            Skill.source_slug == skill.slug,
                        ).first()

                        results.append(UnifiedSkillResult(
                            slug=skill.slug,
                            name=skill.name,
                            description=skill.description,
                            category=skill.category,
                            author=skill.author,
                            version=skill.version,
                            tags=skill.tags or [],
                            source=reg_slug,
                            source_url=skill.source_url,
                            id=imported.id if imported else None,
                            is_imported=imported is not None,
                            registry_slug=reg_slug,
                            stars=skill.stars,
                            downloads=skill.downloads,
                            verified=skill.verified,
                        ))

    return UnifiedSearchResponse(
        results=results,
        total_count=len(results),
        query=q,
        category=category,
        local_count=local_count,
        external_counts=external_counts,
        registries_searched=registries_searched,
        errors=errors,
    )
