"""
External Skills MCP Server

Provides MCP tools for AI agents to search, preview, and import skills
from external registries like ClawHub and MCP Registry.
"""

import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class ExternalSkillsServer(BaseMCPServer):
    """
    MCP Server for external skill registry operations.

    Provides tools for:
    - Listing available skill registries
    - Searching registries for skills
    - Previewing skills before import
    - Importing skills to local ecosystem
    - Syncing imported skills with source
    """

    SERVER_NAME = "external-skills"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Search and import skills from external registries"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the external skills server."""
        super().__init__(config)
        logger.info(f"ExternalSkillsServer initialized: {self.SERVER_NAME} v{self.SERVER_VERSION}")

    def _get_service(self, ecosystem_id: int):
        """Get ExternalSkillService instance."""
        from modules.database import SessionLocal
        from modules.services.external_skill_service import ExternalSkillService

        db = SessionLocal()
        return ExternalSkillService(db, ecosystem_id), db

    @mcp_tool(
        title="List Skill Registries",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def list_skill_registries(
        self,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        List available skill registries.

        Returns all registries accessible to the ecosystem including
        system registries and ecosystem-specific registries.

        Args:
            ecosystem_id: Ecosystem ID to list registries for

        Returns:
            List of registry information including name, type, and health status
        """
        try:
            service, db = self._get_service(ecosystem_id)
            try:
                registries = service.list_registries()
                return {
                    "success": True,
                    "registries": registries,
                    "count": len(registries),
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error listing skill registries: {e}")
            return {
                "success": False,
                "error": str(e),
                "registries": [],
            }

    @mcp_tool(
        title="Search Skills",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def search_external_skills(
        self,
        registry: str,
        query: str,
        category: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Search for skills in an external registry.

        Searches the specified registry for skills matching the query.
        Results include skill metadata without full content.

        Args:
            registry: Registry slug (e.g., "clawhub", "mcp-registry")
            query: Search query string
            category: Optional category filter
            limit: Maximum results to return (default 20, max 100)
            ecosystem_id: Ecosystem ID for access control

        Returns:
            Search results with skill metadata
        """
        try:
            service, db = self._get_service(ecosystem_id)
            try:
                result = await service.search_registry(
                    registry_slug=registry,
                    query=query,
                    category=category,
                    limit=min(limit, 100),
                )

                return {
                    "success": True,
                    "query": result.query,
                    "registry": result.registry_slug,
                    "total_count": result.total_count,
                    "skills": [
                        {
                            "slug": s.slug,
                            "name": s.name,
                            "description": s.description,
                            "category": s.category,
                            "author": s.author,
                            "version": s.version,
                            "tags": s.tags,
                            "verified": s.verified,
                        }
                        for s in result.skills
                    ],
                    "has_more": result.has_more,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error searching external skills: {e}")
            return {
                "success": False,
                "error": str(e),
                "skills": [],
            }

    @mcp_tool(
        title="Preview Skill",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def preview_external_skill(
        self,
        registry: str,
        skill_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Preview a skill from an external registry without importing.

        Fetches full skill content including prompt template, dependencies,
        and metadata for review before import.

        Args:
            registry: Registry slug (e.g., "clawhub")
            skill_slug: Skill identifier in the registry
            ecosystem_id: Ecosystem ID for access control

        Returns:
            Full skill preview data
        """
        try:
            service, db = self._get_service(ecosystem_id)
            try:
                preview = await service.preview_skill(
                    registry_slug=registry,
                    skill_slug=skill_slug,
                )

                if not preview:
                    return {
                        "success": False,
                        "error": f"Skill '{skill_slug}' not found in registry '{registry}'",
                    }

                return {
                    "success": True,
                    "skill": preview,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error previewing external skill: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool(
        title="Import Skill",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def import_external_skill(
        self,
        registry: str,
        skill_slug: str,
        visibility: str = "ecosystem",
        sync_policy: str = "manual",
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Import a skill from an external registry.

        Creates a local copy of the skill with external source tracking.
        The skill can be synced with its source based on the sync_policy.

        Args:
            registry: Registry slug (e.g., "clawhub")
            skill_slug: Skill identifier in the registry
            visibility: Skill visibility (ecosystem, system, public)
            sync_policy: How to sync updates (manual, daily, on_access)
            ecosystem_id: Ecosystem to import skill into

        Returns:
            Import result with skill ID and any warnings
        """
        try:
            service, db = self._get_service(ecosystem_id)
            try:
                result = await service.import_skill(
                    registry_slug=registry,
                    skill_slug=skill_slug,
                    visibility=visibility,
                    sync_policy=sync_policy,
                )

                return {
                    "success": result.success,
                    "skill_id": result.skill_id,
                    "skill_slug": result.skill_slug,
                    "source_version": result.source_version,
                    "warnings": result.warnings,
                    "error": result.error,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error importing external skill: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool(
        title="Sync Imported Skill",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def sync_imported_skill(
        self,
        skill_id: int,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Sync an imported skill with its external source.

        Fetches the latest version from the source registry and updates
        the local skill if changes are detected.

        Args:
            skill_id: Local skill ID to sync
            ecosystem_id: Ecosystem ID for access control

        Returns:
            Sync result with update status and changed fields
        """
        try:
            service, db = self._get_service(ecosystem_id)
            try:
                result = await service.sync_skill(skill_id)

                return {
                    "success": result.success,
                    "skill_id": result.skill_id,
                    "was_updated": result.was_updated,
                    "previous_version": result.previous_version,
                    "new_version": result.new_version,
                    "changed_fields": result.changed_fields,
                    "warnings": result.warnings,
                    "error": result.error,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error syncing imported skill: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool(
        title="List Imported Skills",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def list_imported_skills(
        self,
        registry: Optional[str] = None,
        sync_policy: Optional[str] = None,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        List skills imported from external registries.

        Returns all imported skills with their source tracking information.

        Args:
            registry: Optional filter by source registry
            sync_policy: Optional filter by sync policy (manual, daily, on_access)
            ecosystem_id: Ecosystem ID

        Returns:
            List of imported skills with sync status
        """
        try:
            service, db = self._get_service(ecosystem_id)
            try:
                skills = service.get_imported_skills(
                    registry_slug=registry,
                    sync_policy=sync_policy,
                )

                return {
                    "success": True,
                    "skills": skills,
                    "count": len(skills),
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error listing imported skills: {e}")
            return {
                "success": False,
                "error": str(e),
                "skills": [],
            }

    @mcp_tool(
        title="Check Skill Diff",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def check_skill_diff(
        self,
        skill_id: int,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Compare an imported skill with its external source.

        Returns detailed differences between the local skill and
        the current version in the external registry.

        Args:
            skill_id: Local skill ID to compare
            ecosystem_id: Ecosystem ID for access control

        Returns:
            Diff result with changed fields and versions
        """
        try:
            service, db = self._get_service(ecosystem_id)
            try:
                result = await service.get_skill_diff(skill_id)

                return {
                    "success": not bool(result.error),
                    "skill_id": result.skill_id,
                    "registry": result.registry_slug,
                    "source_slug": result.source_slug,
                    "has_differences": result.has_differences,
                    "local_version": result.local_version,
                    "remote_version": result.remote_version,
                    "changed_fields": result.changed_fields,
                    "error": result.error,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error checking skill diff: {e}")
            return {
                "success": False,
                "error": str(e),
            }
