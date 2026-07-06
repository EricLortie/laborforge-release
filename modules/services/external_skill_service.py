"""
External Skill Service

Orchestrates search, import, sync, and diff operations for skills
from external registries like ClawHub and MCP Registry.

This service acts as the main interface for:
- Listing available registries
- Searching external registries
- Previewing skills before import
- Importing skills to local ecosystem
- Syncing imported skills with source
- Comparing local skills with external source
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Skill, SkillRegistry
from modules.registries import (
    ExternalSkillContent,
    RegistryHealthResult,
    RegistrySearchResult,
    SkillAlreadyExistsError,
    SkillDiffResult,
    SkillImportResult,
    SkillNotFoundError,
    SkillRegistryFactory,
    SkillSyncResult,
    SyncPolicy,
)

logger = logging.getLogger(__name__)


class ExternalSkillService:
    """
    Service for managing external skill registries.

    Provides high-level operations for searching, importing, and syncing
    skills from external sources.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        user_id: Optional[int] = None,
    ):
        """
        Initialize the service.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID
            user_id: Optional user ID for attribution
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id

    def list_registries(self) -> List[Dict[str, Any]]:
        """
        List available skill registries for the ecosystem.

        Returns:
            List of registry info dictionaries
        """
        return SkillRegistryFactory.list_available_registries(self.db, self.ecosystem_id)

    async def check_registry_health(self, registry_slug: str) -> RegistryHealthResult:
        """
        Check health of a specific registry.

        Args:
            registry_slug: Registry identifier

        Returns:
            RegistryHealthResult with status and details
        """
        return await SkillRegistryFactory.check_health(
            registry_slug, self.db, self.ecosystem_id
        )

    async def search_registry(
        self,
        registry_slug: str,
        query: str,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        limit: int = 20,
        offset: int = 0,
        use_cache: bool = True,
    ) -> RegistrySearchResult:
        """
        Search for skills in an external registry.

        Args:
            registry_slug: Registry to search
            query: Search query
            category: Optional category filter
            tags: Optional tag filters
            limit: Maximum results
            offset: Pagination offset
            use_cache: Whether to use cached results

        Returns:
            RegistrySearchResult with matching skills
        """
        adapter = SkillRegistryFactory.get_adapter(
            registry_slug, self.db, self.ecosystem_id
        )
        cache = SkillRegistryFactory.get_cache(registry_slug)

        # Check cache first
        if use_cache:
            cached = await cache.get_search(query, category, tags, limit, offset)
            if cached:
                logger.debug(f"Cache hit for search: {query}")
                return cached

        # Perform search
        result = await adapter.search(query, category, tags, limit, offset)

        # Cache results
        await cache.set_search(result, query, category, tags, limit, offset)

        return result

    async def preview_skill(
        self,
        registry_slug: str,
        skill_slug: str,
        use_cache: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """
        Preview a skill from an external registry without importing.

        Args:
            registry_slug: Source registry
            skill_slug: Skill identifier in the registry
            use_cache: Whether to use cached content

        Returns:
            Skill preview data or None if not found
        """
        adapter = SkillRegistryFactory.get_adapter(
            registry_slug, self.db, self.ecosystem_id
        )
        cache = SkillRegistryFactory.get_cache(registry_slug)

        # Check cache
        if use_cache:
            cached = await cache.get_skill(skill_slug)
            if cached:
                logger.debug(f"Cache hit for skill: {skill_slug}")
                return self._content_to_preview(cached)

        # Fetch from registry
        content = await adapter.get_skill(skill_slug)
        if not content:
            return None

        # Cache content
        await cache.set_skill(skill_slug, content)

        return self._content_to_preview(content)

    def _content_to_preview(self, content: ExternalSkillContent) -> Dict[str, Any]:
        """Convert skill content to preview dictionary."""
        return {
            "slug": content.slug,
            "name": content.name,
            "description": content.description,
            "category": content.category,
            "prompt_template": content.prompt_template,
            "input_schema": content.input_schema,
            "output_format": content.output_format,
            "required_tools": content.required_tools,
            "required_capabilities": content.required_capabilities,
            "required_bins": content.required_bins,
            "required_env": content.required_env,
            "author": content.author,
            "version": content.version,
            "license": content.license,
            "tags": content.tags,
            "icon": content.icon,
            "attribution_text": content.attribution_text,
            "source_url": content.source_url,
            "registry_slug": content.registry_slug,
            "checksum": content.checksum,
            "created_at": content.created_at.isoformat() if content.created_at else None,
            "updated_at": content.updated_at.isoformat() if content.updated_at else None,
        }

    async def import_skill(
        self,
        registry_slug: str,
        skill_slug: str,
        visibility: str = "ecosystem",
        sync_policy: str = "manual",
        local_slug: Optional[str] = None,
    ) -> SkillImportResult:
        """
        Import a skill from an external registry.

        Args:
            registry_slug: Source registry
            skill_slug: Skill identifier in the registry
            visibility: Skill visibility (ecosystem, system, public)
            sync_policy: Sync policy (manual, daily, on_access)
            local_slug: Optional custom local slug

        Returns:
            SkillImportResult with success status and skill info
        """
        adapter = SkillRegistryFactory.get_adapter(
            registry_slug, self.db, self.ecosystem_id
        )

        # Fetch skill content
        content = await adapter.get_skill(skill_slug)
        if not content:
            raise SkillNotFoundError(registry_slug, skill_slug)

        # Determine local slug
        target_slug = local_slug or content.slug

        # Check if skill already exists from this registry
        existing = (
            self.db.query(Skill)
            .filter(
                Skill.ecosystem_id == self.ecosystem_id,
                Skill.source_registry == registry_slug,
                Skill.source_slug == skill_slug,
            )
            .first()
        )

        if existing:
            raise SkillAlreadyExistsError(registry_slug, skill_slug, existing.id)

        # Check slug uniqueness
        slug_exists = (
            self.db.query(Skill)
            .filter(
                Skill.ecosystem_id == self.ecosystem_id,
                Skill.slug == target_slug,
            )
            .first()
        )

        if slug_exists:
            # Add suffix to make unique
            target_slug = f"{target_slug}-{registry_slug}"

        # Create local skill
        warnings = []

        # Check for missing dependencies
        if content.required_bins:
            warnings.append(
                f"Skill requires system binaries: {', '.join(content.required_bins)}"
            )
        if content.required_env:
            warnings.append(
                f"Skill requires environment variables: {', '.join(content.required_env)}"
            )

        # Build attribution text
        attribution = content.attribution_text or ""
        if content.author:
            attribution = f"Originally by {content.author}. " + attribution
        if content.license:
            attribution += f" Licensed under {content.license}."

        skill = Skill(
            slug=target_slug,
            name=content.name,
            description=content.description,
            category=content.category,
            prompt_template=content.prompt_template,
            input_schema=content.input_schema or {},
            output_format=content.output_format,
            required_tools=content.required_tools or [],
            required_capabilities=content.required_capabilities or [],
            ecosystem_id=self.ecosystem_id,
            visibility=visibility,
            version=content.version or "1.0.0",
            author=content.author,
            tags=content.tags or [],
            icon=content.icon,
            is_active=True,
            # External source tracking
            source_registry=registry_slug,
            source_slug=skill_slug,
            source_url=content.source_url,
            source_version=content.version,
            source_checksum=content.checksum,
            last_synced_at=datetime.now(timezone.utc),
            sync_policy=sync_policy,
            source_author=content.author,
            source_license=content.license,
            attribution_text=attribution.strip() if attribution else None,
        )

        self.db.add(skill)
        self.db.commit()
        self.db.refresh(skill)

        logger.info(
            f"Imported skill '{skill_slug}' from {registry_slug} "
            f"as '{target_slug}' (id={skill.id})"
        )

        # Emit resources/list_changed — the skills resource catalog just grew.
        try:
            from modules.mcp.notifications import notify_resources_list_changed
            notify_resources_list_changed(
                ecosystem_id=getattr(self, "ecosystem_id", None),
                reason="external_skill_imported",
            )
        except Exception as e:
            logger.debug("Failed to emit resources/list_changed: %s", e)

        return SkillImportResult(
            success=True,
            skill_id=skill.id,
            skill_slug=target_slug,
            registry_slug=registry_slug,
            source_slug=skill_slug,
            source_version=content.version,
            source_checksum=content.checksum,
            warnings=warnings,
        )

    async def sync_skill(self, skill_id: int) -> SkillSyncResult:
        """
        Sync an imported skill with its external source.

        Args:
            skill_id: Local skill ID

        Returns:
            SkillSyncResult with update status
        """
        skill = (
            self.db.query(Skill)
            .filter(
                Skill.id == skill_id,
                Skill.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

        if not skill:
            return SkillSyncResult(
                success=False,
                skill_id=skill_id,
                error="Skill not found",
            )

        if not skill.source_registry or not skill.source_slug:
            return SkillSyncResult(
                success=False,
                skill_id=skill_id,
                error="Skill is not from an external registry",
            )

        # Fetch latest from source
        adapter = SkillRegistryFactory.get_adapter(
            skill.source_registry, self.db, self.ecosystem_id
        )

        content = await adapter.get_skill(skill.source_slug)
        if not content:
            return SkillSyncResult(
                success=False,
                skill_id=skill_id,
                error=f"Skill not found in {skill.source_registry}",
            )

        # Check if content has changed
        if content.checksum == skill.source_checksum:
            return SkillSyncResult(
                success=True,
                skill_id=skill_id,
                was_updated=False,
            )

        # Track changed fields
        changed_fields = []
        previous_version = skill.source_version
        previous_checksum = skill.source_checksum

        # Update skill fields
        if content.name != skill.name:
            changed_fields.append("name")
            skill.name = content.name

        if content.description != skill.description:
            changed_fields.append("description")
            skill.description = content.description

        if content.prompt_template != skill.prompt_template:
            changed_fields.append("prompt_template")
            skill.prompt_template = content.prompt_template

        if content.input_schema != skill.input_schema:
            changed_fields.append("input_schema")
            skill.input_schema = content.input_schema

        if content.output_format != skill.output_format:
            changed_fields.append("output_format")
            skill.output_format = content.output_format

        if content.required_tools != skill.required_tools:
            changed_fields.append("required_tools")
            skill.required_tools = content.required_tools

        if content.required_capabilities != skill.required_capabilities:
            changed_fields.append("required_capabilities")
            skill.required_capabilities = content.required_capabilities

        if content.tags != skill.tags:
            changed_fields.append("tags")
            skill.tags = content.tags

        # Update source tracking
        skill.source_version = content.version
        skill.source_checksum = content.checksum
        skill.last_synced_at = datetime.now(timezone.utc)

        self.db.commit()

        logger.info(
            f"Synced skill '{skill.slug}' (id={skill.id}): "
            f"version {previous_version} -> {content.version}, "
            f"{len(changed_fields)} fields changed"
        )

        # Emit resources/list_changed so subscribers refresh the skill catalog.
        try:
            from modules.mcp.notifications import notify_resources_list_changed
            notify_resources_list_changed(
                ecosystem_id=getattr(self, "ecosystem_id", None),
                reason="external_skill_synced",
            )
        except Exception as e:
            logger.debug("Failed to emit resources/list_changed: %s", e)

        return SkillSyncResult(
            success=True,
            skill_id=skill_id,
            was_updated=True,
            previous_version=previous_version,
            new_version=content.version,
            previous_checksum=previous_checksum,
            new_checksum=content.checksum,
            changed_fields=changed_fields,
        )

    async def get_skill_diff(self, skill_id: int) -> SkillDiffResult:
        """
        Compare a local skill with its external source.

        Args:
            skill_id: Local skill ID

        Returns:
            SkillDiffResult with differences
        """
        skill = (
            self.db.query(Skill)
            .filter(
                Skill.id == skill_id,
                Skill.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

        if not skill:
            return SkillDiffResult(
                skill_id=skill_id,
                registry_slug="",
                source_slug="",
                error="Skill not found",
            )

        if not skill.source_registry or not skill.source_slug:
            return SkillDiffResult(
                skill_id=skill_id,
                registry_slug="",
                source_slug="",
                error="Skill is not from an external registry",
            )

        # Fetch latest from source
        try:
            adapter = SkillRegistryFactory.get_adapter(
                skill.source_registry, self.db, self.ecosystem_id
            )
            content = await adapter.get_skill(skill.source_slug)
        except Exception as e:
            return SkillDiffResult(
                skill_id=skill_id,
                registry_slug=skill.source_registry,
                source_slug=skill.source_slug,
                error=str(e),
            )

        if not content:
            return SkillDiffResult(
                skill_id=skill_id,
                registry_slug=skill.source_registry,
                source_slug=skill.source_slug,
                error="Source skill no longer exists",
            )

        # Compare fields
        changed_fields = {}

        comparisons = [
            ("name", skill.name, content.name),
            ("description", skill.description, content.description),
            ("prompt_template", skill.prompt_template, content.prompt_template),
            ("input_schema", skill.input_schema, content.input_schema),
            ("output_format", skill.output_format, content.output_format),
            ("required_tools", skill.required_tools, content.required_tools),
            ("required_capabilities", skill.required_capabilities, content.required_capabilities),
            ("tags", skill.tags, content.tags),
        ]

        for field_name, local_value, remote_value in comparisons:
            if local_value != remote_value:
                changed_fields[field_name] = {
                    "local": local_value,
                    "remote": remote_value,
                }

        return SkillDiffResult(
            skill_id=skill_id,
            registry_slug=skill.source_registry,
            source_slug=skill.source_slug,
            has_differences=bool(changed_fields),
            local_version=skill.source_version,
            remote_version=content.version,
            local_checksum=skill.source_checksum,
            remote_checksum=content.checksum,
            changed_fields=changed_fields,
        )

    def get_imported_skills(
        self,
        registry_slug: Optional[str] = None,
        sync_policy: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        List skills imported from external registries.

        Args:
            registry_slug: Optional filter by registry
            sync_policy: Optional filter by sync policy

        Returns:
            List of imported skill info
        """
        query = (
            self.db.query(Skill)
            .filter(
                Skill.ecosystem_id == self.ecosystem_id,
                Skill.source_registry.isnot(None),
            )
        )

        if registry_slug:
            query = query.filter(Skill.source_registry == registry_slug)

        if sync_policy:
            query = query.filter(Skill.sync_policy == sync_policy)

        skills = query.order_by(Skill.last_synced_at.desc()).all()

        return [
            {
                "id": s.id,
                "slug": s.slug,
                "name": s.name,
                "source_registry": s.source_registry,
                "source_slug": s.source_slug,
                "source_version": s.source_version,
                "sync_policy": s.sync_policy,
                "last_synced_at": s.last_synced_at.isoformat() if s.last_synced_at else None,
                "is_active": s.is_active,
            }
            for s in skills
        ]

    async def list_categories(self, registry_slug: str) -> List[str]:
        """
        List available categories in a registry.

        Args:
            registry_slug: Registry identifier

        Returns:
            List of category names
        """
        cache = SkillRegistryFactory.get_cache(registry_slug)

        # Check cache
        cached = await cache.get_categories()
        if cached:
            return cached

        # Fetch from registry
        adapter = SkillRegistryFactory.get_adapter(
            registry_slug, self.db, self.ecosystem_id
        )
        categories = await adapter.list_categories()

        # Cache result
        await cache.set_categories(categories)

        return categories
