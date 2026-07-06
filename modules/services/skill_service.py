"""
Skill Service

Provides skill discovery, resolution, and management functionality.
Skills are reusable prompt templates with parameters that fill the gap between
Tools (atomic code functions) and Workflows (multi-step DAG orchestration).
"""

import logging
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone

from sqlalchemy import or_, and_, func
from sqlalchemy.orm import Session
from slugify import slugify

from modules.models import Skill, SkillExecution, Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext, EntityResult

logger = logging.getLogger(__name__)


# Canonical column whitelist for upsert_by_slug. Callers (package apply,
# yaml seeder, REST API, MCP) can push values for any of these without
# the service silently dropping the field. Mirrors the WorkflowService
# ROW_FIELDS pattern so every entity service exposes the same idiom.
#
# When a new column is added to the Skill model:
#   * Caller-supplied / declarative? Add it here.
#   * Service-managed (computed, timestamp, FK relationship state)?
#     Add to SKILL_IGNORE_FIELDS instead.
SKILL_ROW_FIELDS: tuple = (
    # Identity + content
    "name",
    "description",
    "category",
    "prompt_template",
    "canonical_id",
    # Contracts
    "input_schema",
    "output_schema",
    "output_format",
    # Dependencies
    "required_tools",
    "required_capabilities",
    "workflow_id",
    # Multi-tenancy / sharing
    "visibility",
    "is_system",
    # Versioning + authorship
    "version",
    "author",
    "tags",
    "icon",
    "icon_url",
    # Lifecycle + discovery
    "is_active",
    "is_published",
    "listed",
    "indexable",
    "featured",
    "verified",
    # Fork policy
    "fork_policy",
    "attribution_required",
    # External-registry import tracking
    "source_registry",
    "source_slug",
    "source_url",
    "source_version",
    "source_checksum",
    "sync_policy",
    "source_author",
    "source_license",
    "attribution_text",
)

# Columns the service refuses to set from caller blobs -- runtime/computed
# state managed by the service itself or by the database. Listed here so
# the convergence rule extends consistently as new managed fields appear.
SKILL_IGNORE_FIELDS: tuple = (
    "id",
    "ecosystem_id",
    "created_at",
    "updated_at",
    "published_at",
    "execution_count",
    "last_executed_at",
    "fork_count",
    "last_synced_at",
    "source_skill_id",
)


class SkillService(BaseEntityService):
    """
    Service for skill discovery, resolution, and management.

    Handles:
    - Skill resolution with cascading lookup (ecosystem → system → public)
    - Catalog discovery with filtering
    - CRUD operations with visibility rules
    - Fork functionality

    Inherits from BaseEntityService so writes participate in the same
    caller-context tenant-scope guard as the rest of the entity
    services. Existing callers continue to work because every new
    ``__init__`` argument has a safe default.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        skip_versioning: bool = False,
        skip_lifecycle_hooks: bool = False,
        auto_commit: bool = True,
        caller: Optional[CallerContext] = None,
    ):
        """
        Initialize skill service.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem context
            user_id: Caller user id for audit trail (optional)
            skip_versioning: Skip version creation (seeders / importers)
            skip_lifecycle_hooks: Skip lifecycle hooks (seeders / importers)
            auto_commit: Commit transactions automatically
            caller: Identity of the principal driving the write. When
                provided, write paths refuse cross-tenant writes from
                non-system / non-superuser callers.
        """
        super().__init__(
            db=db,
            user_id=user_id,
            skip_versioning=skip_versioning,
            skip_lifecycle_hooks=skip_lifecycle_hooks,
            auto_commit=auto_commit,
            caller=caller,
        )
        self.ecosystem_id = ecosystem_id

    def get_accessible_skills(
        self,
        category: Optional[str] = None,
        search: Optional[str] = None,
        include_system: bool = True,
        include_public: bool = True,
        active_only: bool = True,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Skill]:
        """
        Get all skills accessible to the current ecosystem.

        Resolution order:
        1. Ecosystem's own skills
        2. System skills (from admin ecosystem, visibility=system)
        3. Public skills from other ecosystems

        Args:
            category: Filter by category
            search: Search in name, description, tags
            include_system: Include system-wide skills
            include_public: Include public skills from other ecosystems
            active_only: Only return active skills
            limit: Maximum number of results
            offset: Skip first N results

        Returns:
            List of accessible skills
        """
        # Build base conditions
        conditions = []

        # 1. Ecosystem's own skills
        own_condition = Skill.ecosystem_id == self.ecosystem_id

        # 2. System skills (from admin ecosystem, visibility=system)
        system_condition = and_(
            Skill.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Skill.visibility == "system"
        )

        # 3. Public skills from other ecosystems
        public_condition = and_(
            Skill.visibility == "public",
            Skill.ecosystem_id != self.ecosystem_id
        )

        # Combine based on flags
        if include_system and include_public:
            conditions.append(or_(own_condition, system_condition, public_condition))
        elif include_system:
            conditions.append(or_(own_condition, system_condition))
        elif include_public:
            conditions.append(or_(own_condition, public_condition))
        else:
            conditions.append(own_condition)

        # Build query
        query = self.db.query(Skill).filter(*conditions)

        # Apply filters
        if active_only:
            query = query.filter(Skill.is_active == True)

        if category:
            query = query.filter(Skill.category == category)

        if search:
            search_term = f"%{search.lower()}%"
            query = query.filter(
                or_(
                    func.lower(Skill.name).like(search_term),
                    func.lower(Skill.description).like(search_term),
                    func.lower(Skill.slug).like(search_term),
                )
            )

        # Order and paginate
        query = query.order_by(Skill.name)
        total = query.count()
        skills = query.offset(offset).limit(limit).all()

        return skills

    def count_accessible_skills(
        self,
        category: Optional[str] = None,
        search: Optional[str] = None,
        include_system: bool = True,
        include_public: bool = True,
        active_only: bool = True,
    ) -> int:
        """
        Count all skills accessible to the current ecosystem.

        Uses same resolution as get_accessible_skills.
        """
        # Build conditions same as get_accessible_skills
        conditions = []

        own_condition = Skill.ecosystem_id == self.ecosystem_id
        system_condition = and_(
            Skill.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Skill.visibility == "system"
        )
        public_condition = and_(
            Skill.visibility == "public",
            Skill.ecosystem_id != self.ecosystem_id
        )

        if include_system and include_public:
            conditions.append(or_(own_condition, system_condition, public_condition))
        elif include_system:
            conditions.append(or_(own_condition, system_condition))
        elif include_public:
            conditions.append(or_(own_condition, public_condition))
        else:
            conditions.append(own_condition)

        query = self.db.query(Skill).filter(*conditions)

        if active_only:
            query = query.filter(Skill.is_active == True)

        if category:
            query = query.filter(Skill.category == category)

        if search:
            search_term = f"%{search.lower()}%"
            query = query.filter(
                or_(
                    func.lower(Skill.name).like(search_term),
                    func.lower(Skill.description).like(search_term),
                    func.lower(Skill.slug).like(search_term),
                )
            )

        return query.count()

    def resolve_skill(
        self,
        slug: str,
        active_only: bool = True,
    ) -> Optional[Skill]:
        """
        Resolve a skill by slug with cascading lookup.

        Resolution order:
        1. Ecosystem-specific skill
        2. System skills (from admin ecosystem)
        3. Public skills from other ecosystems

        Args:
            slug: Skill slug to resolve
            active_only: Only return active skills

        Returns:
            Resolved skill or None
        """
        base_filters = [Skill.slug == slug]
        if active_only:
            base_filters.append(Skill.is_active == True)

        # 1. Check ecosystem-specific skill
        skill = self.db.query(Skill).filter(
            *base_filters,
            Skill.ecosystem_id == self.ecosystem_id
        ).first()

        if skill:
            return skill

        # 2. Check system skills
        skill = self.db.query(Skill).filter(
            *base_filters,
            Skill.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Skill.visibility == "system"
        ).first()

        if skill:
            return skill

        # 3. Check public skills
        skill = self.db.query(Skill).filter(
            *base_filters,
            Skill.visibility == "public",
            Skill.ecosystem_id != self.ecosystem_id
        ).first()

        return skill

    def get_skill_by_id(self, skill_id: int) -> Optional[Skill]:
        """
        Get a skill by ID with access check.

        Returns None if skill doesn't exist or isn't accessible.
        """
        skill = self.db.query(Skill).filter(Skill.id == skill_id).first()

        if not skill:
            return None

        # Check access
        if skill.ecosystem_id == self.ecosystem_id:
            return skill
        if skill.visibility == "system" and skill.ecosystem_id == ADMIN_ECOSYSTEM_ID:
            return skill
        if skill.visibility == "public":
            return skill

        return None

    def get_categories(self) -> List[str]:
        """
        Get unique categories for accessible skills.
        """
        conditions = or_(
            Skill.ecosystem_id == self.ecosystem_id,
            and_(
                Skill.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                Skill.visibility == "system"
            ),
            Skill.visibility == "public"
        )

        categories = self.db.query(Skill.category).filter(
            conditions,
            Skill.is_active == True,
            Skill.category.isnot(None)
        ).distinct().all()

        return sorted([c[0] for c in categories if c[0]])

    def create_skill(
        self,
        name: str,
        prompt_template: str,
        slug: Optional[str] = None,
        description: Optional[str] = None,
        category: Optional[str] = None,
        input_schema: Optional[Dict[str, Any]] = None,
        output_schema: Optional[Dict[str, Any]] = None,
        output_format: Optional[str] = None,
        required_tools: Optional[List[str]] = None,
        required_capabilities: Optional[List[str]] = None,
        visibility: str = "ecosystem",
        tags: Optional[List[str]] = None,
        icon: Optional[str] = None,
    ) -> Skill:
        """
        Create a new skill in the current ecosystem.

        Args:
            name: Display name
            prompt_template: The prompt template
            slug: URL-safe identifier (auto-generated if not provided)
            description: Description of what the skill does
            category: Category for organization
            input_schema: JSON Schema for input parameters
            output_schema: JSON Schema for expected output structure
            output_format: Optional guidance for response format
            required_tools: MCP tools this skill needs
            required_capabilities: Capability taxonomy references
            visibility: Visibility level
            tags: Tags for categorization
            icon: Emoji or icon name

        Returns:
            Created skill
        """
        if not slug:
            slug = slugify(name)

        # Multi-tenancy guard: tenant callers may only create skills in
        # their own ecosystem.
        scope_error = self._check_tenant_scope(self.ecosystem_id)
        if scope_error:
            raise ValueError(scope_error)

        # Check for slug conflict
        existing = self.db.query(Skill).filter(
            Skill.ecosystem_id == self.ecosystem_id,
            Skill.slug == slug
        ).first()

        if existing:
            raise ValueError(f"Skill with slug '{slug}' already exists")

        skill = Skill(
            ecosystem_id=self.ecosystem_id,
            slug=slug,
            name=name,
            description=description,
            category=category,
            prompt_template=prompt_template,
            input_schema=input_schema or {},
            output_schema=output_schema,
            output_format=output_format,
            required_tools=required_tools or [],
            required_capabilities=required_capabilities or [],
            visibility=visibility,
            is_system=False,
            tags=tags or [],
            icon=icon,
            is_active=True,
            execution_count=0,
        )

        self.db.add(skill)
        self.db.commit()
        self.db.refresh(skill)

        logger.info(f"Created skill '{slug}' in ecosystem {self.ecosystem_id}")
        return skill

    def update_skill(
        self,
        skill_id: int,
        **updates
    ) -> Optional[Skill]:
        """
        Update a skill.

        Only ecosystem-owned skills can be updated (not system skills).

        Args:
            skill_id: ID of skill to update
            **updates: Fields to update

        Returns:
            Updated skill or None if not found/not authorized
        """
        # Multi-tenancy guard: scope is already pinned by the query
        # filter below, but we surface a clearer error to tenant callers
        # who tried to update from outside their own ecosystem.
        scope_error = self._check_tenant_scope(self.ecosystem_id)
        if scope_error:
            raise ValueError(scope_error)

        skill = self.db.query(Skill).filter(
            Skill.id == skill_id,
            Skill.ecosystem_id == self.ecosystem_id  # Can only update own skills
        ).first()

        if not skill:
            return None

        if skill.is_system:
            raise ValueError("Cannot update system skills")

        # Apply updates
        allowed_fields = {
            'name', 'description', 'category', 'prompt_template',
            'input_schema', 'output_schema', 'output_format', 'required_tools',
            'required_capabilities', 'visibility', 'tags', 'icon', 'is_active',
            # `backend` lets an agent wire a skill to a plugin at runtime
            # (e.g. "plugin:hipster-tools.biif"), turning an LLM-approximated
            # skill into a deterministically-computed one. Seed-only before;
            # now mutable through the mediated update path. Pass "" to revert
            # to the LLM/prompt path.
            'backend',
        }

        for key, value in updates.items():
            if key in allowed_fields and value is not None:
                setattr(skill, key, value)

        skill.updated_at = datetime.now(timezone.utc)

        self.db.commit()
        self.db.refresh(skill)

        logger.info(f"Updated skill '{skill.slug}' (id={skill_id})")
        return skill

    def upsert_by_slug(
        self,
        *,
        slug: str,
        name: str,
        prompt_template: str,
        ecosystem_id: Optional[int] = None,
        description: Optional[str] = None,
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Find-or-create a Skill by (ecosystem_id, slug).

        This is the canonical entry point for package-apply, yaml-seeder,
        and any other importer-style flow that needs to land a Skill
        row whose shape is defined declaratively by the source (not
        chosen interactively by an end-user).

        ``fields`` is an optional override blob for the columns listed
        in ``SKILL_ROW_FIELDS``. Unknown or service-managed
        (``SKILL_IGNORE_FIELDS``) keys are silently dropped so the
        caller can hand the whole config dict in without filtering.

        Behaviour:
          * existing row + new fields -> in-place setattr loop,
            ``success_updated`` with the list of changed columns.
          * existing row + identical fields -> ``success_no_change``,
            no version bump.
          * absent row -> create a new Skill, ``success_created``.

        ``is_published`` transitions: when the caller turns
        ``is_published`` from False to True (or sets it True on a fresh
        row) the service stamps ``published_at`` with the current UTC
        timestamp.  ``published_at`` itself lives in
        ``SKILL_IGNORE_FIELDS`` so the caller cannot set it directly.
        """
        try:
            target_ecosystem_id = (
                ecosystem_id if ecosystem_id is not None else self.ecosystem_id
            )
            if not slug:
                return EntityResult.failure("slug is required")
            if not name or not name.strip():
                return EntityResult.failure("name is required")
            if not prompt_template:
                return EntityResult.failure("prompt_template is required")

            # Multi-tenancy guard: tenant callers may only upsert skills
            # in their own ecosystem.
            scope_error = self._check_tenant_scope(target_ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            merged: Dict[str, Any] = {
                "name": name,
                "prompt_template": prompt_template,
            }
            if description is not None:
                merged["description"] = description
            for key, value in (fields or {}).items():
                if key in SKILL_IGNORE_FIELDS:
                    continue
                if key in SKILL_ROW_FIELDS:
                    merged[key] = value

            existing = (
                self.db.query(Skill)
                .filter(
                    Skill.ecosystem_id == target_ecosystem_id,
                    Skill.slug == slug,
                )
                .first()
            )

            if existing:
                changed: List[str] = []
                for key, value in merged.items():
                    if getattr(existing, key, None) != value:
                        setattr(existing, key, value)
                        changed.append(key)

                if not changed:
                    return EntityResult.success_no_change(existing)

                if (
                    "is_published" in changed
                    and existing.is_published
                    and not existing.published_at
                ):
                    existing.published_at = datetime.now(timezone.utc)

                existing.updated_at = datetime.now(timezone.utc)
                self.db.commit()
                self.db.refresh(existing)
                logger.info(
                    "Updated skill '%s' (id=%s, fields=%s)",
                    existing.slug, existing.id, changed,
                )
                return EntityResult.success_updated(
                    entity=existing, changed_fields=changed,
                )

            # Create path -- ecosystem_id is set explicitly here so it
            # never leaks from the caller's fields blob.
            kwargs = {
                "ecosystem_id": target_ecosystem_id,
                "slug": slug,
                **merged,
            }
            # Sensible defaults for cols the caller didn't pass.
            kwargs.setdefault("input_schema", {})
            kwargs.setdefault("required_tools", [])
            kwargs.setdefault("required_capabilities", [])
            kwargs.setdefault("tags", [])
            kwargs.setdefault("visibility", "ecosystem")
            kwargs.setdefault("is_active", True)
            skill = Skill(**kwargs)
            if skill.is_published and not getattr(skill, "published_at", None):
                skill.published_at = datetime.now(timezone.utc)
            self.db.add(skill)
            self.db.commit()
            self.db.refresh(skill)
            logger.info(
                "Created skill '%s' in ecosystem %s (upsert)",
                skill.slug, target_ecosystem_id,
            )
            return EntityResult.success_created(entity=skill)
        except Exception as exc:
            self.db.rollback()
            logger.exception("Failed to upsert skill %s: %s", slug, exc)
            return EntityResult.failure(str(exc))

    def delete_skill(self, skill_id: int) -> bool:
        """
        Delete a skill.

        Only ecosystem-owned, non-system skills can be deleted.

        Args:
            skill_id: ID of skill to delete

        Returns:
            True if deleted, False if not found/not authorized
        """
        # Multi-tenancy guard.
        scope_error = self._check_tenant_scope(self.ecosystem_id)
        if scope_error:
            raise ValueError(scope_error)

        skill = self.db.query(Skill).filter(
            Skill.id == skill_id,
            Skill.ecosystem_id == self.ecosystem_id
        ).first()

        if not skill:
            return False

        if skill.is_system:
            raise ValueError("Cannot delete system skills")

        self.db.delete(skill)
        self.db.commit()

        logger.info(f"Deleted skill '{skill.slug}' (id={skill_id})")
        return True

    def fork_skill(
        self,
        skill_id: int,
        new_slug: Optional[str] = None,
        new_name: Optional[str] = None,
    ) -> Optional[Skill]:
        """
        Fork (copy) a skill into the current ecosystem.

        Args:
            skill_id: ID of skill to fork
            new_slug: Custom slug for forked skill
            new_name: Custom name for forked skill

        Returns:
            Forked skill or None if source not found
        """
        source = self.get_skill_by_id(skill_id)

        if not source:
            return None

        # Generate slug/name
        slug = new_slug or f"{source.slug}-fork"
        name = new_name or f"{source.name} (Fork)"

        # Ensure unique slug
        counter = 1
        base_slug = slug
        while self.db.query(Skill).filter(
            Skill.ecosystem_id == self.ecosystem_id,
            Skill.slug == slug
        ).first():
            slug = f"{base_slug}-{counter}"
            counter += 1

        # Create forked skill
        forked = Skill(
            ecosystem_id=self.ecosystem_id,
            slug=slug,
            name=name,
            description=source.description,
            category=source.category,
            prompt_template=source.prompt_template,
            input_schema=source.input_schema or {},
            output_format=source.output_format,
            required_tools=source.required_tools or [],
            required_capabilities=source.required_capabilities or [],
            visibility="ecosystem",  # Forked skills start as ecosystem-only
            is_system=False,
            source_skill_id=source.id,
            version="1.0.0",
            author=source.author,
            tags=source.tags or [],
            icon=source.icon,
            is_active=True,
            execution_count=0,
        )

        self.db.add(forked)
        self.db.commit()
        self.db.refresh(forked)

        logger.info(f"Forked skill '{source.slug}' as '{slug}' in ecosystem {self.ecosystem_id}")
        return forked

    def get_skill_executions(
        self,
        skill_id: Optional[int] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[SkillExecution]:
        """
        Get skill executions for the current ecosystem.

        Args:
            skill_id: Filter by specific skill
            status: Filter by status
            limit: Maximum number of results
            offset: Skip first N results

        Returns:
            List of skill executions
        """
        query = self.db.query(SkillExecution).filter(
            SkillExecution.ecosystem_id == self.ecosystem_id
        )

        if skill_id:
            query = query.filter(SkillExecution.skill_id == skill_id)

        if status:
            query = query.filter(SkillExecution.status == status)

        query = query.order_by(SkillExecution.created_at.desc())
        return query.offset(offset).limit(limit).all()

    def count_skill_executions(
        self,
        skill_id: Optional[int] = None,
        status: Optional[str] = None,
    ) -> int:
        """
        Count skill executions for the current ecosystem.
        """
        query = self.db.query(SkillExecution).filter(
            SkillExecution.ecosystem_id == self.ecosystem_id
        )

        if skill_id:
            query = query.filter(SkillExecution.skill_id == skill_id)

        if status:
            query = query.filter(SkillExecution.status == status)

        return query.count()
