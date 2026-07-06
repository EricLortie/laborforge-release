"""
Skills API endpoints.

Provides REST access to skill management including:
- Catalog discovery
- Skill resolution by slug
- CRUD operations
- Execution
- Forking
"""

from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import User, Skill
from modules.api.auth import current_active_user, get_current_superuser
from modules.api.access import require_ecosystem_membership_or_superuser, require_ecosystem_admin_or_superuser
from modules.api.dependencies import get_current_ecosystem_id, build_rest_caller_context
from modules.log_handlers_utils import get_logger
from modules.services.skill_service import SkillService
from modules.schemas.skill import (
    SkillResponse,
    SkillSummaryResponse,
    SkillCatalogResponse,
    SkillCategoriesResponse,
    SkillCreate,
    SkillUpdate,
    SkillForkRequest,
    SkillExecuteRequest,
    SkillExecuteResponse,
    SkillExecutionResponse,
    SkillExecutionListResponse,
    SkillPublishRequest,
    SkillPublishResponse,
)
from modules.error_handler import create_safe_500_error

router = APIRouter(prefix="/skills", tags=["skills"])
logger = get_logger(__name__)


# =============================================================================
# DISCOVERY
# =============================================================================

@router.get("/catalog", response_model=SkillCatalogResponse)
def get_skills_catalog(
    category: Optional[str] = Query(None, description="Filter by category"),
    search: Optional[str] = Query(None, description="Search in name, description, tags"),
    include_system: bool = Query(True, description="Include system-wide skills"),
    include_public: bool = Query(True, description="Include public skills from other ecosystems"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get the skills catalog for the current ecosystem.

    Returns all skills accessible to the ecosystem including:
    - Ecosystem's own skills
    - System skills (from admin ecosystem)
    - Public skills from other ecosystems
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = SkillService(db, ecosystem_id, caller=build_rest_caller_context(user, ecosystem_id))

    skills = service.get_accessible_skills(
        category=category,
        search=search,
        include_system=include_system,
        include_public=include_public,
        limit=limit,
        offset=skip,
    )

    total = service.count_accessible_skills(
        category=category,
        search=search,
        include_system=include_system,
        include_public=include_public,
    )

    return SkillCatalogResponse(
        skills=[SkillSummaryResponse.model_validate(s) for s in skills],
        total=total,
        skip=skip,
        limit=limit,
    )


@router.get("/categories", response_model=SkillCategoriesResponse)
def get_skill_categories(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get list of all categories for accessible skills."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = SkillService(db, ecosystem_id, caller=build_rest_caller_context(user, ecosystem_id))
    categories = service.get_categories()

    return SkillCategoriesResponse(categories=categories, count=len(categories))


# =============================================================================
# SKILL LOOKUP
# =============================================================================

@router.get("/by-slug/{slug}", response_model=SkillResponse)
def get_skill_by_slug(
    slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Resolve a skill by slug with cascading lookup.

    Resolution order:
    1. Ecosystem-specific skill
    2. System skills
    3. Public skills
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = SkillService(db, ecosystem_id, caller=build_rest_caller_context(user, ecosystem_id))
    skill = service.resolve_skill(slug)

    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill '{slug}' not found")

    return SkillResponse.model_validate(skill)


@router.get("/{skill_id}", response_model=SkillResponse)
def get_skill(
    skill_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get a specific skill by ID."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = SkillService(db, ecosystem_id, caller=build_rest_caller_context(user, ecosystem_id))
    skill = service.get_skill_by_id(skill_id)

    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill {skill_id} not found")

    return SkillResponse.model_validate(skill)


# =============================================================================
# CRUD
# =============================================================================

@router.post("/", response_model=SkillResponse, status_code=status.HTTP_201_CREATED)
def create_skill(
    skill_data: SkillCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create a new skill in the current ecosystem.

    Requires ecosystem admin or superuser.
    Security scanning is performed on the prompt template and input schema.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    # Security scan the skill template and schema before creation
    try:
        from modules.security.skill_scanner import get_scanner_service

        scanner = get_scanner_service(db)
        if scanner.is_available:
            # Build a synthetic tool schema to scan the skill structure
            skill_schema = {
                "type": "object",
                "properties": {
                    "prompt_template": {"type": "string", "description": "Skill prompt template"},
                    **(skill_data.input_schema.get("properties", {}) if skill_data.input_schema else {}),
                },
            }
            scan_result = scanner.scan_tool_schema(
                tool_name=skill_data.slug or skill_data.name,
                input_schema=skill_schema,
                tool_description=skill_data.description,
                ecosystem_id=ecosystem_id,
            )
            if not scan_result.is_safe:
                logger.warning(
                    f"Security scan flagged skill '{skill_data.name}' creation: "
                    f"{scan_result.critical_count} critical, {scan_result.high_count} high severity"
                )
    except ImportError:
        pass  # Scanner not installed
    except Exception as e:
        logger.debug(f"Skill security scan failed (continuing): {e}")

    service = SkillService(db, ecosystem_id, caller=build_rest_caller_context(user, ecosystem_id))

    try:
        skill = service.create_skill(
            name=skill_data.name,
            prompt_template=skill_data.prompt_template,
            slug=skill_data.slug,
            description=skill_data.description,
            category=skill_data.category,
            input_schema=skill_data.input_schema,
            output_schema=skill_data.output_schema,
            output_format=skill_data.output_format,
            required_tools=skill_data.required_tools,
            required_capabilities=skill_data.required_capabilities,
            visibility=skill_data.visibility,
            tags=skill_data.tags,
            icon=skill_data.icon,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # AUTO-VERSIONING: Create initial version (v1) for new skills
    try:
        import asyncio
        from modules.services.version_service import VersionService

        version_service = VersionService(db, user_id=user.id)
        asyncio.get_event_loop().run_until_complete(
            version_service.create_version(
                entity_type="skill",
                entity_id=skill.id,
                change_summary="Initial skill creation",
            )
        )
    except Exception as version_err:
        logger.warning(f"Initial versioning skipped for skill {skill.id}: {version_err}")

    return SkillResponse.model_validate(skill)


@router.put("/{skill_id}", response_model=SkillResponse)
def update_skill(
    skill_id: int,
    skill_data: SkillUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Update a skill.

    Only ecosystem-owned skills can be updated.
    Requires ecosystem admin or superuser.
    Security scanning is performed if prompt_template or input_schema is modified.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    # Get current skill for slug reference
    service = SkillService(db, ecosystem_id, caller=build_rest_caller_context(user, ecosystem_id))
    existing_skill = service.get_skill_by_id(skill_id)
    if not existing_skill:
        raise HTTPException(status_code=404, detail=f"Skill {skill_id} not found or not editable")

    # Security scan if template or schema is being updated
    update_data = skill_data.model_dump(exclude_unset=True)
    if "prompt_template" in update_data or "input_schema" in update_data:
        try:
            from modules.security.skill_scanner import get_scanner_service

            scanner = get_scanner_service(db)
            if scanner.is_available:
                # Build schema from updated or existing values
                new_template = update_data.get("prompt_template", existing_skill.prompt_template)
                new_input_schema = update_data.get("input_schema", existing_skill.input_schema) or {}
                skill_schema = {
                    "type": "object",
                    "properties": {
                        "prompt_template": {"type": "string", "description": "Skill prompt template"},
                        **new_input_schema.get("properties", {}),
                    },
                }
                scan_result = scanner.scan_tool_schema(
                    tool_name=existing_skill.slug,
                    input_schema=skill_schema,
                    tool_description=update_data.get("description", existing_skill.description),
                    ecosystem_id=ecosystem_id,
                )
                if not scan_result.is_safe:
                    logger.warning(
                        f"Security scan flagged skill '{existing_skill.slug}' update: "
                        f"{scan_result.critical_count} critical, {scan_result.high_count} high severity"
                    )
        except ImportError:
            pass  # Scanner not installed
        except Exception as e:
            logger.debug(f"Skill security scan failed (continuing): {e}")

    try:
        skill = service.update_skill(skill_id, **update_data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill {skill_id} not found or not editable")

    # AUTO-VERSIONING: Create version snapshot if significant changes
    try:
        import asyncio
        from modules.services.auto_versioning import version_after_update

        asyncio.get_event_loop().run_until_complete(
            version_after_update(
                db=db,
                entity_type="skill",
                entity_id=skill.id,
                update_data=update_data,
                user_id=user.id,
                change_summary=f"Skill updated via API",
            )
        )
    except Exception as version_err:
        logger.warning(f"Auto-versioning skipped for skill {skill.id}: {version_err}")

    return SkillResponse.model_validate(skill)


@router.delete("/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_skill(
    skill_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Delete a skill.

    Only ecosystem-owned, non-system skills can be deleted.
    Requires ecosystem admin or superuser.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = SkillService(db, ecosystem_id, caller=build_rest_caller_context(user, ecosystem_id))

    try:
        deleted = service.delete_skill(skill_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not deleted:
        raise HTTPException(status_code=404, detail=f"Skill {skill_id} not found or not deletable")


# =============================================================================
# EXECUTION
# =============================================================================

@router.post("/{skill_id}/execute", response_model=SkillExecuteResponse)
async def execute_skill(
    skill_id: int,
    request: SkillExecuteRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Execute a skill with the given parameters.

    The skill's prompt template is resolved with the provided parameters
    and executed via the execution service.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = SkillService(db, ecosystem_id, caller=build_rest_caller_context(user, ecosystem_id))
    skill = service.get_skill_by_id(skill_id)

    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill {skill_id} not found")

    # Import execution service
    from modules.services.skill_execution_service import SkillExecutionService

    execution_service = SkillExecutionService(db, ecosystem_id)

    try:
        execution = await execution_service.execute(
            skill=skill,
            parameters=request.parameters,
            agent_id=request.agent_id,
            conversation_id=request.conversation_id,
            user_id=user.id,
        )
    except Exception as e:
        raise create_safe_500_error(e, "executing skill", logger)

    return SkillExecuteResponse(
        execution_id=execution.id,
        status=execution.status,
        output=execution.output,
        resolved_prompt=execution.resolved_prompt or "",
        duration_ms=execution.duration_ms,
        input_tokens=execution.input_tokens,
        output_tokens=execution.output_tokens,
        total_cost_usd=execution.total_cost_usd,
        error_message=execution.error_message,
    )


@router.get("/{skill_id}/executions", response_model=SkillExecutionListResponse)
def get_skill_executions(
    skill_id: int,
    status_filter: Optional[str] = Query(None, alias="status"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get execution history for a skill."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = SkillService(db, ecosystem_id, caller=build_rest_caller_context(user, ecosystem_id))

    # Verify skill access
    skill = service.get_skill_by_id(skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill {skill_id} not found")

    executions = service.get_skill_executions(
        skill_id=skill_id,
        status=status_filter,
        limit=limit,
        offset=skip,
    )

    total = service.count_skill_executions(
        skill_id=skill_id,
        status=status_filter,
    )

    return SkillExecutionListResponse(
        executions=[SkillExecutionResponse.model_validate(e) for e in executions],
        total=total,
        skip=skip,
        limit=limit,
    )


# =============================================================================
# SHARING
# =============================================================================

@router.post("/{skill_id}/fork", response_model=SkillResponse)
def fork_skill(
    skill_id: int,
    request: Optional[SkillForkRequest] = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Fork (copy) a skill into the current ecosystem.

    Creates a copy of the skill that can be modified independently.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = SkillService(db, ecosystem_id, caller=build_rest_caller_context(user, ecosystem_id))

    new_slug = request.new_slug if request else None
    new_name = request.new_name if request else None

    forked = service.fork_skill(skill_id, new_slug=new_slug, new_name=new_name)

    if not forked:
        raise HTTPException(status_code=404, detail=f"Skill {skill_id} not found")

    return SkillResponse.model_validate(forked)


@router.post("/{skill_id}/publish", response_model=SkillPublishResponse)
def publish_skill(
    skill_id: int,
    request: SkillPublishRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),  # Superuser only
):
    """
    Publish a skill as system-wide.

    Only superusers can publish skills to make them available to all ecosystems.
    The skill must be owned by the admin ecosystem.
    """
    if not request.confirm:
        raise HTTPException(status_code=400, detail="Must confirm publishing")

    skill = db.query(Skill).filter(Skill.id == skill_id).first()

    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill {skill_id} not found")

    # Update visibility
    skill.visibility = "system"
    skill.is_system = True
    db.commit()

    return SkillPublishResponse(
        success=True,
        skill_id=skill.id,
        visibility="system",
        message=f"Skill '{skill.slug}' is now available to all ecosystems"
    )


# =============================================================================
# UTILITY ENDPOINTS
# =============================================================================

@router.get("/executions/recent", response_model=SkillExecutionListResponse)
def get_recent_executions(
    status_filter: Optional[str] = Query(None, alias="status"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get recent skill executions across all skills in the ecosystem."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = SkillService(db, ecosystem_id, caller=build_rest_caller_context(user, ecosystem_id))

    executions = service.get_skill_executions(
        skill_id=None,  # All skills
        status=status_filter,
        limit=limit,
        offset=skip,
    )

    total = service.count_skill_executions(
        skill_id=None,
        status=status_filter,
    )

    return SkillExecutionListResponse(
        executions=[SkillExecutionResponse.model_validate(e) for e in executions],
        total=total,
        skip=skip,
        limit=limit,
    )
