"""
External Job Service

Orchestrates search, import, sync, and diff operations for jobs
from external registries like ClawHub Jobs.

This service acts as the main interface for:
- Listing available job registries
- Searching external job registries
- Previewing jobs before import
- Importing jobs to local ecosystem
- Syncing imported jobs with source
- Comparing local jobs with external source
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import (
    JobTemplate,
    JobRelease,
    JobInstall,
    AgentJobAssignment,
    Agent,
)
from modules.registries.job_types import (
    ExternalJobContent,
    JobDiffResult,
    JobImportResult,
    JobInstallPreview,
    JobSearchResult,
    JobSyncResult,
    JobSyncPolicy,
)
from modules.registries.types import RegistryHealthResult

logger = logging.getLogger(__name__)


class JobNotFoundError(Exception):
    """Raised when a job is not found in a registry."""

    def __init__(self, registry_slug: str, job_slug: str):
        self.registry_slug = registry_slug
        self.job_slug = job_slug
        super().__init__(f"Job '{job_slug}' not found in registry '{registry_slug}'")


class JobAlreadyExistsError(Exception):
    """Raised when trying to import a job that already exists."""

    def __init__(self, registry_slug: str, job_slug: str, existing_id: int):
        self.registry_slug = registry_slug
        self.job_slug = job_slug
        self.existing_id = existing_id
        super().__init__(
            f"Job '{job_slug}' from '{registry_slug}' already exists as template ID {existing_id}"
        )


class ExternalJobService:
    """
    Service for managing external job registries.

    Provides high-level operations for searching, importing, and syncing
    jobs from external sources.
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
        List available job registries for the ecosystem.

        Returns:
            List of registry info dictionaries
        """
        # For now, return static list. Can be extended to load from DB.
        return [
            {
                "slug": "clawhub-jobs",
                "name": "ClawHub Jobs",
                "adapter_type": "clawhub_jobs",
                "description": "Community job packages from ClawHub",
                "is_system": True,
            }
        ]

    async def search_registry(
        self,
        registry_slug: str,
        query: str,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> JobSearchResult:
        """
        Search for jobs in an external registry.

        Args:
            registry_slug: Registry to search
            query: Search query
            category: Optional category filter
            tags: Optional tag filters
            limit: Maximum results
            offset: Pagination offset

        Returns:
            JobSearchResult with matching jobs
        """
        # Get adapter from factory (to be implemented)
        # For now, return empty results
        logger.info(f"Searching {registry_slug} for jobs: {query}")

        return JobSearchResult(
            jobs=[],
            total_count=0,
            offset=offset,
            limit=limit,
            query=query,
            category=category,
            registry_slug=registry_slug,
        )

    async def preview_job(
        self,
        registry_slug: str,
        job_slug: str,
    ) -> Optional[JobInstallPreview]:
        """
        Preview a job from an external registry without importing.

        Args:
            registry_slug: Source registry
            job_slug: Job identifier in the registry

        Returns:
            JobInstallPreview or None if not found
        """
        # TODO: Implement with actual registry adapter
        logger.info(f"Previewing job {job_slug} from {registry_slug}")
        return None

    async def import_job(
        self,
        registry_slug: str,
        job_slug: str,
        visibility: str = "system",
        sync_policy: str = "manual",
        local_slug: Optional[str] = None,
        install_in_ecosystems: Optional[List[int]] = None,
    ) -> JobImportResult:
        """
        Import a job from an external registry.

        Args:
            registry_slug: Source registry
            job_slug: Job identifier in the registry
            visibility: Job visibility (ecosystem_only, system, public)
            sync_policy: Sync policy (manual, daily, on_access)
            local_slug: Optional custom local slug
            install_in_ecosystems: Optional list of ecosystem IDs to install in

        Returns:
            JobImportResult with success status and job info
        """
        # TODO: Get from registry adapter
        # For now, create a stub implementation

        # Determine local slug
        target_slug = local_slug or job_slug

        # Check if job already exists from this registry
        existing = (
            self.db.query(JobTemplate)
            .filter(
                JobTemplate.slug == target_slug,
            )
            .first()
        )

        if existing:
            raise JobAlreadyExistsError(registry_slug, job_slug, existing.id)

        # Create job template
        template = JobTemplate(
            owner_ecosystem_id=None,  # System-level job
            slug=target_slug,
            display_name=job_slug.replace("-", " ").title(),
            description=f"Imported from {registry_slug}",
            category="imported",
            visibility=visibility,
            assignability="any_agent",
            mcp_requirements={},
            tool_policy={},
            workflow_policy={},
            is_published=False,
        )

        self.db.add(template)
        self.db.flush()

        # Create initial release
        release = JobRelease(
            template_id=template.id,
            version="1.0.0",
            manifest_json={
                "source_registry": registry_slug,
                "source_slug": job_slug,
                "sync_policy": sync_policy,
                "imported_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        self.db.add(release)
        self.db.flush()

        # Install in requested ecosystems
        installs_created = 0
        installs_blocked = 0

        if install_in_ecosystems:
            for eco_id in install_in_ecosystems:
                install = JobInstall(
                    ecosystem_id=eco_id,
                    release_id=release.id,
                    status="installed",
                    install_config_overrides={},
                )
                self.db.add(install)
                installs_created += 1

        self.db.commit()
        self.db.refresh(template)

        logger.info(
            f"Imported job '{job_slug}' from {registry_slug} "
            f"as '{target_slug}' (id={template.id})"
        )

        return JobImportResult(
            success=True,
            template_id=template.id,
            job_slug=target_slug,
            registry_slug=registry_slug,
            source_slug=job_slug,
            source_version="1.0.0",
            installs_created=installs_created,
            installs_blocked=installs_blocked,
        )

    async def sync_job(self, template_id: int) -> JobSyncResult:
        """
        Sync an imported job with its external source.

        Args:
            template_id: Local job template ID

        Returns:
            JobSyncResult with update status
        """
        template = self.db.query(JobTemplate).filter(JobTemplate.id == template_id).first()

        if not template:
            return JobSyncResult(
                success=False,
                template_id=template_id,
                error="Job template not found",
            )

        # Get latest release to check source info
        release = (
            self.db.query(JobRelease)
            .filter(JobRelease.template_id == template_id)
            .order_by(JobRelease.created_at.desc())
            .first()
        )

        if not release or not release.manifest_json.get("source_registry"):
            return JobSyncResult(
                success=False,
                template_id=template_id,
                error="Job is not from an external registry",
            )

        # TODO: Fetch latest from source registry
        # For now, return no update
        return JobSyncResult(
            success=True,
            template_id=template_id,
            was_updated=False,
        )

    async def diff_job(self, template_id: int) -> JobDiffResult:
        """
        Compare a job with its external source.

        Args:
            template_id: Local job template ID

        Returns:
            JobDiffResult with comparison details
        """
        template = self.db.query(JobTemplate).filter(JobTemplate.id == template_id).first()

        if not template:
            return JobDiffResult(
                template_id=template_id,
                registry_slug="",
                source_slug="",
                error="Job template not found",
            )

        # Get latest release
        release = (
            self.db.query(JobRelease)
            .filter(JobRelease.template_id == template_id)
            .order_by(JobRelease.created_at.desc())
            .first()
        )

        if not release:
            return JobDiffResult(
                template_id=template_id,
                registry_slug="",
                source_slug="",
                error="No releases found for job",
            )

        manifest = release.manifest_json or {}
        source_registry = manifest.get("source_registry", "")
        source_slug = manifest.get("source_slug", "")

        if not source_registry or not source_slug:
            return JobDiffResult(
                template_id=template_id,
                registry_slug="",
                source_slug="",
                error="Job is not from an external registry",
            )

        # TODO: Fetch from source and compare
        return JobDiffResult(
            template_id=template_id,
            registry_slug=source_registry,
            source_slug=source_slug,
            has_differences=False,
            local_version=release.version,
        )

    def get_installed_jobs(
        self,
        ecosystem_id: Optional[int] = None,
        include_external_only: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Get jobs installed in an ecosystem.

        Args:
            ecosystem_id: Target ecosystem (default: current ecosystem)
            include_external_only: If True, only include jobs from external registries

        Returns:
            List of installed job info
        """
        eco_id = ecosystem_id or self.ecosystem_id

        query = (
            self.db.query(JobInstall, JobRelease, JobTemplate)
            .join(JobRelease, JobInstall.release_id == JobRelease.id)
            .join(JobTemplate, JobRelease.template_id == JobTemplate.id)
            .filter(JobInstall.ecosystem_id == eco_id)
        )

        if include_external_only:
            # Filter to only externally-sourced jobs
            query = query.filter(
                JobRelease.manifest_json["source_registry"].astext.isnot(None)
            )

        results = []
        for install, release, template in query.all():
            manifest = release.manifest_json or {}
            results.append({
                "install_id": install.id,
                "template_id": template.id,
                "slug": template.slug,
                "display_name": template.display_name,
                "description": template.description,
                "category": template.category,
                "version": release.version,
                "status": install.status,
                "source_registry": manifest.get("source_registry"),
                "source_slug": manifest.get("source_slug"),
                "sync_policy": manifest.get("sync_policy", "manual"),
                "installed_at": install.created_at.isoformat() if install.created_at else None,
            })

        return results

    def get_job_assignments(self, template_id: int) -> List[Dict[str, Any]]:
        """
        Get agent assignments for a job template.

        Args:
            template_id: Job template ID

        Returns:
            List of assignment info
        """
        # Get all installs for this template
        installs = (
            self.db.query(JobInstall)
            .join(JobRelease, JobInstall.release_id == JobRelease.id)
            .filter(JobRelease.template_id == template_id)
            .all()
        )

        install_ids = [i.id for i in installs]
        if not install_ids:
            return []

        assignments = (
            self.db.query(AgentJobAssignment, Agent)
            .join(Agent, AgentJobAssignment.agent_id == Agent.id)
            .filter(AgentJobAssignment.job_install_id.in_(install_ids))
            .all()
        )

        results = []
        for assignment, agent in assignments:
            results.append({
                "assignment_id": assignment.id,
                "agent_id": agent.id,
                "agent_slug": agent.slug,
                "agent_name": agent.name,
                "ecosystem_id": agent.ecosystem_id,
                "stack_order": assignment.stack_order,
                "created_at": assignment.created_at.isoformat() if assignment.created_at else None,
            })

        return results
