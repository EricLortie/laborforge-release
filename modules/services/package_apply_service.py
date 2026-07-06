"""
Package Application Service

Enables runtime application of YAML packages with proper controls and versioning.
Bridges the gap between seeding (conservative SEED mode) and runtime updates (FULL mode).

Features:
- Apply agent, job, skill packages from imports/
- Diff packages against database state before applying
- Dry-run mode for preview
- Automatic versioning on apply
- Permission controls
- Audit trail

Usage:
    service = PackageApplyService(db, ecosystem_id, user_id)

    # Preview changes
    diff = await service.diff_agent_package("imports/packages/agents/ontologist")

    # Apply with versioning
    result = await service.apply_agent_package(
        "imports/packages/agents/ontologist",
        dry_run=False
    )
"""

import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple, Union

from sqlalchemy.orm import Session

from modules.import_package.reader import (
    AgentPackageReader,
    JobPackageReader,
    find_agent_packages,
    find_job_packages,
    SkillPackageReader,
    WorkflowPackageReader,
    find_skill_packages,
    find_workflow_packages,
)
from modules.jobs.tool_reference_validation import (
    collect_job_reference_surface,
    find_uncovered_required_capabilities,
    resolve_job_tool_references,
    validate_job_manifest_alignment,
)
from modules.models import (
    Agent,
    Ecosystem,
    JobInstall,
    JobRelease,
    JobTemplate,
    LangGraphWorkflow,
    MCPDiscoveredTool,
    MCPServerInstance,
    Skill,
)
from modules.services.auto_versioning import auto_version_entity
from modules.services.entity_management import AgentService, EcosystemService
from modules.services.entity_management.types import UpdateMode

logger = logging.getLogger(__name__)


class ApplyMode(str, Enum):
    """How to apply package changes."""
    FULL = "full"  # Replace all fields
    MERGE = "merge"  # Deep merge settings, replace other fields
    SETTINGS_ONLY = "settings_only"  # Only update settings dict


@dataclass
class FieldDiff:
    """Represents a change to a single field."""
    field_name: str
    old_value: Any
    new_value: Any
    change_type: str  # "added", "removed", "modified", "unchanged"

    def to_dict(self) -> dict:
        return {
            "field": self.field_name,
            "old": self._serialize(self.old_value),
            "new": self._serialize(self.new_value),
            "change": self.change_type,
        }

    def _serialize(self, value: Any) -> Any:
        """Serialize value for JSON output."""
        if value is None:
            return None
        if isinstance(value, (list, dict)):
            return value
        if isinstance(value, (int, float, bool, str)):
            return value
        return str(value)


@dataclass
class PackageDiff:
    """Complete diff between package and database state."""
    entity_type: str
    entity_slug: str
    package_path: str
    exists_in_db: bool
    field_diffs: List[FieldDiff] = field(default_factory=list)
    has_changes: bool = False
    summary: str = ""
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "entity_type": self.entity_type,
            "entity_slug": self.entity_slug,
            "package_path": self.package_path,
            "exists_in_db": self.exists_in_db,
            "has_changes": self.has_changes,
            "summary": self.summary,
            "changes": [d.to_dict() for d in self.field_diffs if d.change_type != "unchanged"],
            "unchanged_count": len([d for d in self.field_diffs if d.change_type == "unchanged"]),
            "warnings": self.warnings,
        }


@dataclass
class ApplyResult:
    """Result of applying a package."""
    success: bool
    entity_type: str
    entity_slug: str
    entity_id: Optional[int] = None
    created: bool = False
    updated: bool = False
    version_number: Optional[int] = None
    changed_fields: List[str] = field(default_factory=list)
    error: Optional[str] = None
    dry_run: bool = False
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "success": self.success,
            "entity_type": self.entity_type,
            "entity_slug": self.entity_slug,
            "entity_id": self.entity_id,
            "created": self.created,
            "updated": self.updated,
            "version_number": self.version_number,
            "changed_fields": self.changed_fields,
            "error": self.error,
            "dry_run": self.dry_run,
            "warnings": self.warnings,
        }


class PackageApplyService:
    """
    Service for applying YAML packages at runtime with versioning.

    Unlike seeding (which uses UpdateMode.SEED for safety), this service
    uses UpdateMode.FULL to apply all package fields, enabling true
    package-based updates.
    """

    # Default imports path
    DEFAULT_PACKAGES_PATH = "imports/packages"

    # Fields to compare for agents
    AGENT_DIFF_FIELDS = [
        "name", "slug", "email", "persona", "instructions",
        "model", "provider", "capabilities", "tools",
        "confidence", "memory_scope", "enabled", "is_platform_agent",
        "settings", "access_policy", "tags",
    ]

    # Fields to compare for jobs
    JOB_DIFF_FIELDS = [
        "slug", "display_name", "description", "category", "version",
        "owner_scope", "visibility", "assignability", "is_published",
        "required_capabilities", "mcp_requirements", "tool_policy",
        "workflow_policy", "job_contract", "scheduled_tasks",
    ]

    # Fields to compare for skills
    SKILL_DIFF_FIELDS = [
        "slug", "name", "description", "category", "prompt_template",
        "input_schema", "output_schema", "output_format",
        "required_tools", "required_capabilities", "visibility",
        "tags", "icon", "is_active", "is_published",
    ]

    WORKFLOW_DIFF_FIELDS = [
        "slug",
        "name",
        "description",
        "reactflow_definition",
        "is_active",
        "is_public",
        "schedule_cron",
        "workflow_category",
        "conversation_integration",
        "participant_config",
        "can_be_called_as_subworkflow",
        "input_schema",
        "output_schema",
        "tags",
        "required_capabilities",
        "supported_providers",
        "cost_controls",
    ]

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        packages_path: Optional[str] = None,
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id
        self.agent_id = agent_id
        self.packages_path = packages_path or self.DEFAULT_PACKAGES_PATH

        # Initialize entity services
        self._agent_service = None
        self._ecosystem_service = None

    @property
    def agent_service(self) -> AgentService:
        if self._agent_service is None:
            self._agent_service = AgentService(
                db=self.db,
                ecosystem_id=self.ecosystem_id,
                user_id=self.user_id,
                skip_versioning=True,  # We handle versioning ourselves
                auto_commit=False,  # Batch commits for atomicity
            )
        return self._agent_service

    @property
    def ecosystem_service(self) -> EcosystemService:
        if self._ecosystem_service is None:
            self._ecosystem_service = EcosystemService(
                db=self.db,
                user_id=self.user_id,
                skip_versioning=True,
                auto_commit=False,
            )
        return self._ecosystem_service

    def _ensure_package_import_convergence(self, ecosystem_id: Optional[int]) -> None:
        """Content/runtime package apply: parity with ZIP import convergence."""
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.launch.lifecycle import mark_ecosystem_import_convergence
        from modules.models import Ecosystem

        if not ecosystem_id or int(ecosystem_id) == ADMIN_ECOSYSTEM_ID:
            return
        eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        mark_ecosystem_import_convergence(
            self.db,
            int(ecosystem_id),
            slug=eco.slug if eco else None,
            source="package_apply",
        )

    # =========================================================================
    # LISTING AVAILABLE PACKAGES
    # =========================================================================

    def list_available_packages(self, package_type: Optional[str] = None) -> dict:
        """
        List all available packages in the imports directory.

        Args:
            package_type: Filter by type ("agent", "job", "skill", "workflow", or None for all)

        Returns:
            Dict with package lists by type
        """
        result = {"agents": [], "jobs": [], "skills": [], "workflows": []}

        agents_path = os.path.join(self.packages_path, "agents")
        jobs_path = os.path.join(self.packages_path, "jobs")
        skills_path = os.path.join(self.packages_path, "skills")
        workflows_path = os.path.join(self.packages_path, "workflows")

        if package_type in (None, "agent") and os.path.exists(agents_path):
            agent_packages = find_agent_packages(agents_path)
            for reader in agent_packages:
                if reader.is_valid():
                    result["agents"].append({
                        "slug": reader.manifest.agent_slug,
                        "name": reader.manifest.agent_name,
                        "path": reader.package_path,
                        "version": reader.manifest.version,
                        "target_ecosystem": reader.manifest.target_ecosystem,
                    })

        if package_type in (None, "job") and os.path.exists(jobs_path):
            job_packages = find_job_packages(jobs_path)
            for reader in job_packages:
                if reader.is_valid():
                    result["jobs"].append({
                        "slug": reader.manifest.job_slug,
                        "name": reader.manifest.job_display_name,
                        "path": reader.package_path,
                        "version": reader.manifest.version,
                        "category": reader.manifest.job_category,
                    })

        if package_type in (None, "skill") and os.path.exists(skills_path):
            skill_packages = find_skill_packages(skills_path)
            for reader in skill_packages:
                if reader.is_valid():
                    result["skills"].append({
                        "slug": reader.package_id,
                        "name": reader.manifest.display_name,
                        "path": reader.package_path,
                        "version": reader.manifest.version,
                        "skills": len(reader.get_skill_index().skills),
                    })

        if package_type in (None, "workflow") and os.path.exists(workflows_path):
            workflow_packages = find_workflow_packages(workflows_path)
            for reader in workflow_packages:
                if reader.is_valid():
                    result["workflows"].append({
                        "slug": reader.package_id,
                        "name": reader.manifest.display_name,
                        "path": reader.package_path,
                        "version": reader.manifest.version,
                        "workflows": len(reader.get_workflow_index().workflows),
                    })

        return result

    # =========================================================================
    # AGENT PACKAGE OPERATIONS
    # =========================================================================

    def diff_agent_package(
        self,
        package_path: str,
        target_ecosystem_id: Optional[int] = None,
    ) -> PackageDiff:
        """
        Compare an agent package against the database state.

        Args:
            package_path: Path to agent package directory
            target_ecosystem_id: Override ecosystem (defaults to service ecosystem)

        Returns:
            PackageDiff with field-by-field comparison
        """
        eco_id = target_ecosystem_id or self.ecosystem_id

        # Load package
        reader = AgentPackageReader(package_path)
        errors = reader.validate()
        if errors:
            return PackageDiff(
                entity_type="agent",
                entity_slug="unknown",
                package_path=package_path,
                exists_in_db=False,
                summary=f"Invalid package: {'; '.join(errors)}",
                warnings=errors,
            )

        package_config = reader.get_agent_config()
        slug = package_config.get("slug")

        # Find existing agent
        existing = self.db.query(Agent).filter(
            Agent.slug == slug,
            Agent.ecosystem_id == eco_id,
        ).first()

        diff = PackageDiff(
            entity_type="agent",
            entity_slug=slug,
            package_path=package_path,
            exists_in_db=existing is not None,
        )

        if not existing:
            diff.has_changes = True
            diff.summary = f"Agent '{slug}' will be created"
            for field_name in self.AGENT_DIFF_FIELDS:
                if field_name in package_config:
                    diff.field_diffs.append(FieldDiff(
                        field_name=field_name,
                        old_value=None,
                        new_value=package_config.get(field_name),
                        change_type="added",
                    ))
            return diff

        # Compare fields
        changes = []
        for field_name in self.AGENT_DIFF_FIELDS:
            old_val = self._get_agent_field(existing, field_name)
            new_val = package_config.get(field_name)

            # Normalize for comparison
            old_normalized = self._normalize_for_compare(old_val)
            new_normalized = self._normalize_for_compare(new_val)

            if old_normalized != new_normalized:
                change_type = "modified"
                if old_val is None:
                    change_type = "added"
                elif new_val is None:
                    change_type = "removed"
                changes.append(field_name)
                diff.field_diffs.append(FieldDiff(
                    field_name=field_name,
                    old_value=old_val,
                    new_value=new_val,
                    change_type=change_type,
                ))
            else:
                diff.field_diffs.append(FieldDiff(
                    field_name=field_name,
                    old_value=old_val,
                    new_value=new_val,
                    change_type="unchanged",
                ))

        diff.has_changes = len(changes) > 0
        if changes:
            diff.summary = f"Agent '{slug}' will be updated: {', '.join(changes)}"
        else:
            diff.summary = f"Agent '{slug}' is up to date"

        return diff

    async def apply_agent_package(
        self,
        package_path: str,
        target_ecosystem_id: Optional[int] = None,
        mode: ApplyMode = ApplyMode.FULL,
        dry_run: bool = False,
        change_summary: Optional[str] = None,
    ) -> ApplyResult:
        """
        Apply an agent package to the database.

        Args:
            package_path: Path to agent package directory
            target_ecosystem_id: Override ecosystem
            mode: How to apply changes (FULL, MERGE, SETTINGS_ONLY)
            dry_run: If True, don't actually apply changes
            change_summary: Description for version history

        Returns:
            ApplyResult with outcome details
        """
        eco_id = target_ecosystem_id or self.ecosystem_id

        # Load and validate package
        reader = AgentPackageReader(package_path)
        errors = reader.validate()
        if errors:
            return ApplyResult(
                success=False,
                entity_type="agent",
                entity_slug="unknown",
                error=f"Invalid package: {'; '.join(errors)}",
                dry_run=dry_run,
            )

        package_config = reader.get_install_config(target_ecosystem=eco_id)
        slug = package_config.get("slug")
        name = package_config.get("name")

        # Validate agent tool references against MCP discovery
        tool_warnings = self._get_agent_package_validation_warnings(package_config)

        if dry_run:
            diff = self.diff_agent_package(package_path, eco_id)
            return ApplyResult(
                success=True,
                entity_type="agent",
                entity_slug=slug,
                created=not diff.exists_in_db,
                updated=diff.exists_in_db and diff.has_changes,
                changed_fields=[d.field_name for d in diff.field_diffs if d.change_type != "unchanged"],
                dry_run=True,
                warnings=diff.warnings + tool_warnings,
            )

        try:
            # Build update fields
            update_mode = UpdateMode.FULL if mode == ApplyMode.FULL else UpdateMode.SETTINGS_ONLY

            # Map package fields to service fields
            fields = self._map_agent_package_to_fields(package_config)

            # Apply using entity service
            result = self.agent_service.upsert_by_slug(
                slug=slug,
                name=name,
                update_mode=update_mode,
                **fields,
            )

            if not result.success:
                return ApplyResult(
                    success=False,
                    entity_type="agent",
                    entity_slug=slug,
                    error=result.error,
                    dry_run=False,
                )

            # Commit the changes
            self.db.commit()

            # Create version
            version_number = None
            if result.entity and (result.created or result.updated):
                summary = change_summary or f"Applied from package: {package_path}"
                version = await auto_version_entity(
                    db=self.db,
                    entity_type="agent",
                    entity_id=result.entity.id,
                    changed_fields=result.changed_fields or list(fields.keys()),
                    change_summary=summary,
                    user_id=self.user_id,
                    force=True,  # Always create version for package applies
                )
                if version:
                    version_number = version.version_number

            self._ensure_package_import_convergence(self.ecosystem_id)

            return ApplyResult(
                success=True,
                entity_type="agent",
                entity_slug=slug,
                entity_id=result.entity.id if result.entity else None,
                created=result.created,
                updated=result.updated,
                version_number=version_number,
                changed_fields=result.changed_fields,
                dry_run=False,
                warnings=(result.warnings or []) + tool_warnings,
            )

        except Exception as e:
            self.db.rollback()
            logger.exception(f"Failed to apply agent package: {e}")
            return ApplyResult(
                success=False,
                entity_type="agent",
                entity_slug=slug,
                error=str(e),
                dry_run=False,
            )

    # =========================================================================
    # JOB PACKAGE OPERATIONS
    # =========================================================================

    def diff_job_package(self, package_path: str) -> PackageDiff:
        """
        Compare a job package against the database state.

        Jobs are matched by slug across all ecosystems (they're not ecosystem-scoped).
        """
        # Load package
        reader = JobPackageReader(package_path)
        errors = reader.validate()
        if errors:
            return PackageDiff(
                entity_type="job",
                entity_slug="unknown",
                package_path=package_path,
                exists_in_db=False,
                summary=f"Invalid package: {'; '.join(errors)}",
                warnings=errors,
            )

        package_config = reader.get_job_config()
        slug = package_config.get("slug")
        warnings = self._get_job_package_validation_warnings(reader)

        # Find existing job template
        existing = self.db.query(JobTemplate).filter(
            JobTemplate.slug == slug,
        ).first()

        diff = PackageDiff(
            entity_type="job",
            entity_slug=slug,
            package_path=package_path,
            exists_in_db=existing is not None,
            warnings=warnings,
        )

        if not existing:
            diff.has_changes = True
            diff.summary = f"Job '{slug}' will be created"
            return diff

        # Get latest release for comparison
        latest_release = self.db.query(JobRelease).filter(
            JobRelease.template_id == existing.id,
        ).order_by(JobRelease.created_at.desc()).first()

        # Compare fields
        changes = []
        for field_name in self.JOB_DIFF_FIELDS:
            old_val = self._get_job_field(existing, latest_release, field_name)
            new_val = package_config.get(field_name)

            old_normalized = self._normalize_for_compare(old_val)
            new_normalized = self._normalize_for_compare(new_val)

            if old_normalized != new_normalized:
                change_type = "modified"
                if old_val is None:
                    change_type = "added"
                elif new_val is None:
                    change_type = "removed"
                changes.append(field_name)
                diff.field_diffs.append(FieldDiff(
                    field_name=field_name,
                    old_value=old_val,
                    new_value=new_val,
                    change_type=change_type,
                ))
            else:
                diff.field_diffs.append(FieldDiff(
                    field_name=field_name,
                    old_value=old_val,
                    new_value=new_val,
                    change_type="unchanged",
                ))

        diff.has_changes = len(changes) > 0
        if changes:
            diff.summary = f"Job '{slug}' will be updated: {', '.join(changes)}"
        else:
            diff.summary = f"Job '{slug}' is up to date"

        return diff

    async def apply_job_package(
        self,
        package_path: str,
        dry_run: bool = False,
        change_summary: Optional[str] = None,
        bump_version: bool = True,
    ) -> ApplyResult:
        """
        Apply a job package to the database.

        Jobs work differently from agents:
        - JobTemplate holds metadata
        - JobRelease holds the actual configuration (manifest)
        - Applying creates a new release with bumped version

        Args:
            package_path: Path to job package
            dry_run: Preview only
            change_summary: Version description
            bump_version: If True, create new release with incremented version
        """
        # Load and validate
        reader = JobPackageReader(package_path)
        errors = reader.validate()
        if errors:
            return ApplyResult(
                success=False,
                entity_type="job",
                entity_slug="unknown",
                error=f"Invalid package: {'; '.join(errors)}",
                dry_run=dry_run,
            )

        package_config = reader.get_job_config()
        slug = package_config.get("slug")
        warnings = self._get_job_package_validation_warnings(reader)

        if dry_run:
            diff = self.diff_job_package(package_path)
            return ApplyResult(
                success=True,
                entity_type="job",
                entity_slug=slug,
                created=not diff.exists_in_db,
                updated=diff.exists_in_db and diff.has_changes,
                changed_fields=[d.field_name for d in diff.field_diffs if d.change_type != "unchanged"],
                dry_run=True,
                warnings=diff.warnings,
            )

        try:
            # Find or create template
            template = self.db.query(JobTemplate).filter(
                JobTemplate.slug == slug,
            ).first()

            created = False
            if not template:
                created = True
                template = JobTemplate(
                    slug=slug,
                    display_name=package_config.get("display_name", slug),
                    description=package_config.get("description"),
                    category=package_config.get("category"),
                    visibility=package_config.get("visibility", "ecosystem_only"),
                    assignability=package_config.get("assignability", "any_agent"),
                    is_published=package_config.get("is_published", True),
                )
                self.db.add(template)
                self.db.flush()
            else:
                # Update template metadata
                template.display_name = package_config.get("display_name", template.display_name)
                template.description = package_config.get("description", template.description)
                template.category = package_config.get("category", template.category)
                template.visibility = package_config.get("visibility", template.visibility)
                template.assignability = package_config.get("assignability", template.assignability)

            # Create new release with full manifest
            version = package_config.get("version", "1.0.0")
            if bump_version and not created:
                # Get latest release and bump version
                latest = self.db.query(JobRelease).filter(
                    JobRelease.template_id == template.id,
                ).order_by(JobRelease.created_at.desc()).first()
                if latest:
                    # Simple version bump
                    parts = latest.version.split(".")
                    if len(parts) == 3:
                        parts[2] = str(int(parts[2]) + 1)
                        version = ".".join(parts)

            # Build manifest from package
            manifest = {
                "required_capabilities": package_config.get("required_capabilities", []),
                "mcp_requirements": package_config.get("mcp_requirements", {}),
                "tool_policy": package_config.get("tool_policy", {}),
                "workflow_policy": package_config.get("workflow_policy", {}),
                "job_contract": package_config.get("job_contract", {}),
                "scheduled_tasks": package_config.get("scheduled_tasks", []),
                "seed_installs": package_config.get("seed_installs", []),
                "seed_assignments": package_config.get("seed_assignments", []),
            }

            release = JobRelease(
                template_id=template.id,
                version=version,
                manifest_json=manifest,
            )
            self.db.add(release)

            self.db.commit()

            # Create entity version for audit
            version_number = None
            try:
                version_obj = await auto_version_entity(
                    db=self.db,
                    entity_type="job",
                    entity_id=template.id,
                    changed_fields=list(manifest.keys()),
                    change_summary=change_summary or f"Applied from package: {package_path}",
                    user_id=self.user_id,
                    force=True,
                )
                if version_obj:
                    version_number = version_obj.version_number
            except Exception as e:
                logger.warning(f"Failed to create job version: {e}")

            return ApplyResult(
                success=True,
                entity_type="job",
                entity_slug=slug,
                entity_id=template.id,
                created=created,
                updated=not created,
                version_number=version_number,
                changed_fields=list(manifest.keys()) if not created else [],
                dry_run=False,
                warnings=warnings,
            )

        except Exception as e:
            self.db.rollback()
            logger.exception(f"Failed to apply job package: {e}")
            return ApplyResult(
                success=False,
                entity_type="job",
                entity_slug=slug,
                error=str(e),
                dry_run=False,
            )

    # =========================================================================
    # SKILL PACKAGE OPERATIONS
    # =========================================================================

    def diff_skill_package(
        self,
        package_path: str,
        target_ecosystem_id: Optional[int] = None,
    ) -> PackageDiff:
        eco_id = target_ecosystem_id or self.ecosystem_id
        reader = SkillPackageReader(package_path)
        errors = reader.validate()
        if errors:
            return PackageDiff(
                entity_type="skill_package",
                entity_slug="unknown",
                package_path=package_path,
                exists_in_db=False,
                summary=f"Invalid package: {'; '.join(errors)}",
                warnings=errors,
            )

        diff = PackageDiff(
            entity_type="skill_package",
            entity_slug=reader.package_id,
            package_path=package_path,
            exists_in_db=True,
        )

        changed_slugs: List[str] = []
        for config in reader.get_install_config():
            slug = config.get("slug") or "unknown"
            existing = self.db.query(Skill).filter(
                Skill.ecosystem_id == eco_id,
                Skill.slug == slug,
            ).first()

            if not existing:
                diff.exists_in_db = False
                changed_slugs.append(slug)
                diff.field_diffs.append(
                    FieldDiff(
                        field_name=f"{slug}",
                        old_value=None,
                        new_value="create",
                        change_type="added",
                    )
                )
                continue

            for field_name in self.SKILL_DIFF_FIELDS:
                old_val = self._get_skill_field(existing, field_name)
                new_val = config.get(field_name)
                if self._normalize_for_compare(old_val) == self._normalize_for_compare(new_val):
                    continue
                changed_slugs.append(slug)
                diff.field_diffs.append(
                    FieldDiff(
                        field_name=f"{slug}.{field_name}",
                        old_value=old_val,
                        new_value=new_val,
                        change_type="modified",
                    )
                )

        unique_changes = sorted(set(changed_slugs))
        diff.has_changes = bool(unique_changes)
        diff.summary = (
            f"Skill package '{reader.package_id}' will update {len(unique_changes)} skill(s)"
            if unique_changes
            else f"Skill package '{reader.package_id}' is up to date"
        )
        return diff

    async def apply_skill_package(
        self,
        package_path: str,
        target_ecosystem_id: Optional[int] = None,
        dry_run: bool = False,
    ) -> ApplyResult:
        eco_id = target_ecosystem_id or self.ecosystem_id
        reader = SkillPackageReader(package_path)
        errors = reader.validate()
        if errors:
            return ApplyResult(
                success=False,
                entity_type="skill_package",
                entity_slug="unknown",
                error=f"Invalid package: {'; '.join(errors)}",
                dry_run=dry_run,
            )

        if dry_run:
            diff = self.diff_skill_package(package_path, target_ecosystem_id=eco_id)
            return ApplyResult(
                success=True,
                entity_type="skill_package",
                entity_slug=reader.package_id,
                created=not diff.exists_in_db,
                updated=diff.has_changes,
                changed_fields=[d.field_name for d in diff.field_diffs],
                dry_run=True,
                warnings=diff.warnings,
            )

        # Convergence: every Skill write goes through SkillService.upsert_by_slug.
        # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
        from modules.services.skill_service import SkillService

        skill_service = SkillService(db=self.db, ecosystem_id=eco_id)
        created_slugs: List[str] = []
        updated_slugs: List[str] = []
        try:
            for config in reader.get_install_config():
                slug = config.get("slug")
                if not slug:
                    continue

                name = config.get("name", slug.replace("-", " ").title())
                prompt_template = config.get("prompt_template")
                if not prompt_template:
                    # Skip skills that don't carry a runnable template;
                    # the read path requires one for execution.
                    logger.warning(
                        "Skill '%s' in package '%s' has no prompt_template; skipping",
                        slug, reader.package_id,
                    )
                    continue

                # Pass the entire config blob to the service; ROW_FIELDS /
                # IGNORE_FIELDS does the filtering. The few keys with
                # caller-side default semantics live here so the apply
                # path stays the source of truth for "what default does
                # the package layer want when YAML omits a key?".
                fields = {
                    "canonical_id": f"skills/{reader.package_id}:{slug}",
                    "category": config.get("category"),
                    "input_schema": config.get("input_schema", {}),
                    "output_schema": config.get("output_schema"),
                    "output_format": config.get("output_format"),
                    "required_tools": config.get("required_tools", []),
                    "required_capabilities": config.get("required_capabilities", []),
                    "visibility": config.get("visibility", "ecosystem"),
                    "is_system": eco_id == 1 and config.get("visibility") == "system",
                    "version": config.get("version", "1.0.0"),
                    "author": config.get("author"),
                    "tags": config.get("tags", []),
                    "icon": config.get("icon"),
                    "is_active": config.get("is_active", True),
                    "is_published": config.get("is_published", False),
                    "listed": config.get("listed", True),
                    "indexable": config.get("indexable", False),
                    "featured": config.get("featured", False),
                    "verified": config.get("verified", False),
                    "fork_policy": config.get("fork_policy", "with_attribution"),
                    "attribution_required": config.get("attribution_required", True),
                }
                result = skill_service.upsert_by_slug(
                    slug=slug,
                    name=name,
                    prompt_template=prompt_template,
                    description=config.get("description"),
                    fields=fields,
                )
                if not result.success or result.entity is None:
                    raise RuntimeError(
                        f"SkillService.upsert_by_slug failed for '{slug}': "
                        f"{result.error}"
                    )
                # The service commits per-row; track which slugs landed
                # as net-new versus in-place updates for the response.
                if result.changed_fields is not None:
                    updated_slugs.append(slug)
                else:
                    created_slugs.append(slug)

            return ApplyResult(
                success=True,
                entity_type="skill_package",
                entity_slug=reader.package_id,
                created=bool(created_slugs),
                updated=bool(updated_slugs),
                changed_fields=created_slugs + updated_slugs,
                dry_run=False,
            )
        except Exception as e:
            self.db.rollback()
            logger.exception("Failed to apply skill package: %s", e)
            return ApplyResult(
                success=False,
                entity_type="skill_package",
                entity_slug=reader.package_id,
                error=str(e),
                dry_run=False,
            )

    # =========================================================================
    # WORKFLOW PACKAGE OPERATIONS
    # =========================================================================

    def diff_workflow_package(
        self,
        package_path: str,
        target_ecosystem_id: Optional[int] = None,
    ) -> PackageDiff:
        eco_id = target_ecosystem_id or self.ecosystem_id
        reader = WorkflowPackageReader(package_path)
        errors = reader.validate()
        if errors:
            return PackageDiff(
                entity_type="workflow_package",
                entity_slug="unknown",
                package_path=package_path,
                exists_in_db=False,
                summary=f"Invalid package: {'; '.join(errors)}",
                warnings=errors,
            )

        diff = PackageDiff(
            entity_type="workflow_package",
            entity_slug=reader.package_id,
            package_path=package_path,
            exists_in_db=True,
        )

        changed_slugs: List[str] = []
        for config in reader.get_install_config():
            slug = config.get("slug") or "unknown"
            existing = self.db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.ecosystem_id == eco_id,
                LangGraphWorkflow.slug == slug,
            ).first()

            if not existing:
                diff.exists_in_db = False
                changed_slugs.append(slug)
                diff.field_diffs.append(
                    FieldDiff(
                        field_name=f"{slug}",
                        old_value=None,
                        new_value="create",
                        change_type="added",
                    )
                )
                continue

            for field_name in self.WORKFLOW_DIFF_FIELDS:
                old_val = self._get_workflow_field(existing, field_name)
                new_val = config.get(field_name)
                if self._normalize_for_compare(old_val) == self._normalize_for_compare(new_val):
                    continue
                changed_slugs.append(slug)
                diff.field_diffs.append(
                    FieldDiff(
                        field_name=f"{slug}.{field_name}",
                        old_value=old_val,
                        new_value=new_val,
                        change_type="modified",
                    )
                )

        unique_changes = sorted(set(changed_slugs))
        diff.has_changes = bool(unique_changes)
        diff.summary = (
            f"Workflow package '{reader.package_id}' will update {len(unique_changes)} workflow(s)"
            if unique_changes
            else f"Workflow package '{reader.package_id}' is up to date"
        )
        return diff

    async def apply_workflow_package(
        self,
        package_path: str,
        target_ecosystem_id: Optional[int] = None,
        dry_run: bool = False,
    ) -> ApplyResult:
        eco_id = target_ecosystem_id or self.ecosystem_id
        reader = WorkflowPackageReader(package_path)
        errors = reader.validate()
        if errors:
            return ApplyResult(
                success=False,
                entity_type="workflow_package",
                entity_slug="unknown",
                error=f"Invalid package: {'; '.join(errors)}",
                dry_run=dry_run,
            )

        if dry_run:
            diff = self.diff_workflow_package(package_path, target_ecosystem_id=eco_id)
            return ApplyResult(
                success=True,
                entity_type="workflow_package",
                entity_slug=reader.package_id,
                created=not diff.exists_in_db,
                updated=diff.has_changes,
                changed_fields=[d.field_name for d in diff.field_diffs],
                dry_run=True,
                warnings=diff.warnings,
            )

        # Convergence: every LangGraphWorkflow write goes through
        # WorkflowService.upsert_by_slug. See:
        # docs/architecture/WRITE_SPINE_CONVERGENCE.md
        from modules.services.entity_management import WorkflowService

        workflow_service = WorkflowService(
            db=self.db,
            user_id=self.user_id,
            # Apply is package-declarative; the service's version snapshot
            # + summary hooks fire from the user-facing entry points
            # (REST PUT). Apply runs idempotently across many packages
            # at boot/seed time so we skip both.
            skip_versioning=True,
            skip_lifecycle_hooks=True,
        )
        created_slugs: List[str] = []
        updated_slugs: List[str] = []
        try:
            for config in reader.get_install_config():
                slug = config.get("slug")
                reactflow_definition = config.get("reactflow_definition")
                if not slug or not reactflow_definition:
                    continue

                compiled_definition = self._compile_workflow_definition(reactflow_definition)
                name = config.get("name", slug.replace("-", " ").title())
                langgraph_definition = (
                    compiled_definition or config.get("langgraph_definition", {})
                )
                fields = {
                    "canonical_id": f"workflows/{reader.package_id}:{slug}",
                    "is_active": config.get("is_active", True),
                    "is_public": config.get("is_public", False),
                    "is_system": eco_id == 1 and config.get("is_public", False),
                    "schedule_cron": config.get("schedule_cron"),
                    "timeout_seconds": config.get("timeout_seconds", 3600),
                    "max_retries": config.get("max_retries", 3),
                    "workflow_category": config.get("workflow_category", "standard"),
                    "conversation_integration": config.get("conversation_integration", False),
                    "participant_config": config.get("participant_config"),
                    "can_be_called_as_subworkflow": config.get("can_be_called_as_subworkflow", False),
                    "input_schema": config.get("input_schema"),
                    "output_schema": config.get("output_schema"),
                    "tags": config.get("tags", []),
                    "required_capabilities": config.get("required_capabilities", []),
                    "supported_providers": config.get("supported_providers", []),
                    "cost_controls": config.get("cost_controls"),
                }
                result = workflow_service.upsert_by_slug(
                    ecosystem_id=eco_id,
                    slug=slug,
                    name=name,
                    description=config.get("description"),
                    reactflow_definition=reactflow_definition,
                    langgraph_definition=langgraph_definition,
                    fields=fields,
                )
                if not result.success or result.entity is None:
                    raise RuntimeError(
                        f"WorkflowService.upsert_by_slug failed for '{slug}': "
                        f"{result.error}"
                    )
                # The service treats `version` as a managed field (IGNORE_
                # FIELDS) -- set the package-declared version explicitly
                # so the row reflects the package's intent. Same pattern
                # seed_workflows uses post-upsert.
                package_version = config.get("version", 1)
                if result.entity.version != package_version:
                    result.entity.version = package_version
                    self.db.add(result.entity)
                    self.db.commit()
                if result.changed_fields is not None:
                    updated_slugs.append(slug)
                else:
                    created_slugs.append(slug)

            self._ensure_package_import_convergence(eco_id)

            return ApplyResult(
                success=True,
                entity_type="workflow_package",
                entity_slug=reader.package_id,
                created=bool(created_slugs),
                updated=bool(updated_slugs),
                changed_fields=created_slugs + updated_slugs,
                dry_run=False,
            )
        except Exception as e:
            self.db.rollback()
            logger.exception("Failed to apply workflow package: %s", e)
            return ApplyResult(
                success=False,
                entity_type="workflow_package",
                entity_slug=reader.package_id,
                error=str(e),
                dry_run=False,
            )

    # =========================================================================
    # BULK OPERATIONS
    # =========================================================================

    async def apply_all_agent_packages(
        self,
        target_ecosystem_id: Optional[int] = None,
        dry_run: bool = False,
        filter_slugs: Optional[List[str]] = None,
    ) -> List[ApplyResult]:
        """
        Apply all agent packages from imports/packages/agents/.

        Args:
            target_ecosystem_id: Override ecosystem
            dry_run: Preview only
            filter_slugs: Only apply these slugs (None = all)
        """
        agents_path = os.path.join(self.packages_path, "agents")
        if not os.path.exists(agents_path):
            return []

        results = []
        packages = find_agent_packages(agents_path)

        for reader in packages:
            if not reader.is_valid():
                continue

            slug = reader.manifest.agent_slug
            if filter_slugs and slug not in filter_slugs:
                continue

            result = await self.apply_agent_package(
                reader.package_path,
                target_ecosystem_id=target_ecosystem_id,
                dry_run=dry_run,
            )
            results.append(result)

        return results

    async def apply_all_job_packages(
        self,
        dry_run: bool = False,
        filter_slugs: Optional[List[str]] = None,
    ) -> List[ApplyResult]:
        """Apply all job packages from imports/packages/jobs/."""
        jobs_path = os.path.join(self.packages_path, "jobs")
        if not os.path.exists(jobs_path):
            return []

        results = []
        packages = find_job_packages(jobs_path)

        for reader in packages:
            if not reader.is_valid():
                continue

            slug = reader.manifest.job_slug
            if slug == "openclaw-monitor":
                from modules.openclaw_gate import is_openclaw_enabled

                if not is_openclaw_enabled():
                    logger.info("Skipping OpenClaw monitor job package; OpenClaw is disabled")
                    continue

            if filter_slugs and slug not in filter_slugs:
                continue

            result = await self.apply_job_package(
                reader.package_path,
                dry_run=dry_run,
            )
            results.append(result)

        return results

    # =========================================================================
    # OPERATING-MODE PACKAGE OPERATIONS
    # =========================================================================

    async def apply_operating_mode_package(
        self,
        package_path: str,
        target_ecosystem_id: Optional[int] = None,
        dry_run: bool = False,
        change_summary: Optional[str] = None,
    ) -> ApplyResult:
        """Apply an operating-mode package to the database.

        Unlike the legacy job/agent apply paths (direct ORM), OperatingMode writes
        route through the entity-service write-spine (OperatingMode is in
        WATCHED_ENTITIES). ``target_ecosystem_id=None`` applies a system-scoped mode.
        """
        from modules.import_package.reader import OperatingModePackageReader
        from modules.models import OperatingMode
        from modules.services.entity_management.operating_mode_service import (
            OperatingModeService,
        )

        reader = OperatingModePackageReader(package_path)
        errors = reader.validate()
        if errors:
            return ApplyResult(
                success=False,
                entity_type="operating_mode",
                entity_slug="unknown",
                error=f"Invalid package: {'; '.join(errors)}",
                dry_run=dry_run,
            )

        config = reader.get_mode_config()
        slug = config.get("slug")
        owner_ecosystem_id = target_ecosystem_id

        q = self.db.query(OperatingMode).filter(OperatingMode.slug == slug)
        q = (
            q.filter(OperatingMode.owner_ecosystem_id.is_(None))
            if owner_ecosystem_id is None
            else q.filter(OperatingMode.owner_ecosystem_id == owner_ecosystem_id)
        )
        existed = q.first() is not None

        if dry_run:
            return ApplyResult(
                success=True,
                entity_type="operating_mode",
                entity_slug=slug,
                created=not existed,
                updated=existed,
                dry_run=True,
            )

        try:
            svc = OperatingModeService(
                self.db,
                user_id=self.user_id,
                skip_versioning=True,      # versioned via auto_version_entity below
                skip_lifecycle_hooks=True,
                auto_commit=False,         # we commit explicitly
                caller=None,               # trusted apply path
            )
            result = svc.upsert_by_slug(
                owner_ecosystem_id=owner_ecosystem_id,
                slug=slug,
                display_name=config.get("display_name", slug),
                fields=config,
            )
            if not result.success:
                self.db.rollback()
                return ApplyResult(
                    success=False,
                    entity_type="operating_mode",
                    entity_slug=slug,
                    error=result.error,
                    dry_run=False,
                )
            row = result.entity
            self.db.commit()

            version_number = None
            try:
                version_obj = await auto_version_entity(
                    db=self.db,
                    entity_type="operating_mode",
                    entity_id=row.id,
                    changed_fields=result.changed_fields or [],
                    change_summary=change_summary or f"Applied from package: {package_path}",
                    user_id=self.user_id,
                    force=True,
                )
                if version_obj:
                    version_number = version_obj.version_number
            except Exception as e:
                logger.warning(f"Failed to create operating-mode version: {e}")

            return ApplyResult(
                success=True,
                entity_type="operating_mode",
                entity_slug=slug,
                entity_id=row.id,
                created=not existed,
                updated=existed,
                version_number=version_number,
                changed_fields=result.changed_fields or [],
                dry_run=False,
            )
        except Exception as e:
            self.db.rollback()
            logger.exception(f"Failed to apply operating-mode package: {e}")
            return ApplyResult(
                success=False,
                entity_type="operating_mode",
                entity_slug=slug,
                error=str(e),
                dry_run=False,
            )

    async def apply_all_operating_mode_packages(
        self,
        target_ecosystem_id: Optional[int] = None,
        dry_run: bool = False,
        filter_slugs: Optional[List[str]] = None,
    ) -> List[ApplyResult]:
        """Apply all operating-mode packages from imports/packages/operating_modes/."""
        from modules.import_package.reader import find_operating_mode_packages

        modes_path = os.path.join(self.packages_path, "operating_modes")
        if not os.path.exists(modes_path):
            return []

        results: List[ApplyResult] = []
        for reader in find_operating_mode_packages(modes_path):
            if not reader.is_valid():
                continue
            slug = reader.manifest.mode_slug
            if filter_slugs and slug not in filter_slugs:
                continue
            results.append(
                await self.apply_operating_mode_package(
                    reader.package_path,
                    target_ecosystem_id=target_ecosystem_id,
                    dry_run=dry_run,
                )
            )
        return results

    async def apply_all_skill_packages(
        self,
        target_ecosystem_id: Optional[int] = None,
        dry_run: bool = False,
        filter_slugs: Optional[List[str]] = None,
    ) -> List[ApplyResult]:
        """Apply all skill packages from imports/packages/skills/."""
        skills_path = os.path.join(self.packages_path, "skills")
        if not os.path.exists(skills_path):
            return []

        results = []
        packages = find_skill_packages(skills_path)
        for reader in packages:
            if not reader.is_valid():
                continue
            if filter_slugs and reader.package_id not in filter_slugs:
                continue
            results.append(
                await self.apply_skill_package(
                    reader.package_path,
                    target_ecosystem_id=target_ecosystem_id,
                    dry_run=dry_run,
                )
            )
        return results

    async def apply_all_workflow_packages(
        self,
        target_ecosystem_id: Optional[int] = None,
        dry_run: bool = False,
        filter_slugs: Optional[List[str]] = None,
    ) -> List[ApplyResult]:
        """Apply all workflow packages from imports/packages/workflows/."""
        workflows_path = os.path.join(self.packages_path, "workflows")
        if not os.path.exists(workflows_path):
            return []

        results = []
        packages = find_workflow_packages(workflows_path)
        for reader in packages:
            if not reader.is_valid():
                continue
            if filter_slugs and reader.package_id not in filter_slugs:
                continue
            results.append(
                await self.apply_workflow_package(
                    reader.package_path,
                    target_ecosystem_id=target_ecosystem_id,
                    dry_run=dry_run,
                )
            )
        return results

    # =========================================================================
    # HELPER METHODS
    # =========================================================================

    def _get_agent_field(self, agent: Agent, field_name: str) -> Any:
        """Get field value from agent, handling nested access."""
        if field_name == "access_policy":
            return {
                "listed": agent.listed,
                "featured": agent.featured,
                "access_level": agent.access_level,
                "chat_policy": agent.chat_policy,
            }
        if field_name == "tags":
            return agent.tags or []
        return getattr(agent, field_name, None)

    def _get_job_field(
        self,
        template: JobTemplate,
        release: Optional[JobRelease],
        field_name: str,
    ) -> Any:
        """Get field value from job template/release."""
        # Fields on template
        if field_name in ["slug", "display_name", "description", "category",
                         "owner_scope", "visibility", "assignability", "is_published"]:
            return getattr(template, field_name, None)

        # Fields in release manifest
        if release and release.manifest_json:
            if field_name == "version":
                return release.version
            return release.manifest_json.get(field_name)

        return None

    def _get_skill_field(self, skill: Skill, field_name: str) -> Any:
        """Get field value from skill model."""
        return getattr(skill, field_name, None)

    def _get_workflow_field(self, workflow: LangGraphWorkflow, field_name: str) -> Any:
        """Get field value from workflow model."""
        return getattr(workflow, field_name, None)

    def _normalize_for_compare(self, value: Any) -> Any:
        """Normalize value for comparison (handle None, empty, etc.)."""
        if value is None:
            return None
        if isinstance(value, str):
            return value.strip() if value.strip() else None
        if isinstance(value, list):
            if not value:
                return None
            # Only sort if all elements are comparable (strings, numbers)
            # Don't sort lists of dicts as they can't be compared with <
            if value and all(isinstance(v, (str, int, float)) for v in value):
                return sorted(value)
            return value
        if isinstance(value, dict):
            return value if value else None
        return value

    def _compile_workflow_definition(self, reactflow_definition: Dict[str, Any]) -> Dict[str, Any]:
        """Compile a ReactFlow definition into workflow metadata when possible."""
        try:
            from modules.workflows.compiler import WorkflowCompiler

            compiler = WorkflowCompiler(reactflow_definition, user_role="superuser")
            validation_errors = compiler.validate()
            if validation_errors:
                raise ValueError(f"Workflow compiler validation failed: {validation_errors}")
            return compiler.get_workflow_info()
        except Exception as e:
            logger.warning("Failed to compile workflow definition: %s", e)
            return {}

    def _map_agent_package_to_fields(self, package_config: dict) -> dict:
        """Map package config to agent service fields."""
        fields = {}

        # Direct mappings
        direct_fields = [
            "email", "persona", "instructions", "model", "provider",
            "capabilities", "tools", "confidence", "memory_scope",
            "enabled", "is_platform_agent", "settings",
        ]
        for field_name in direct_fields:
            if field_name in package_config:
                fields[field_name] = package_config[field_name]

        # Access policy mapping
        if "access_policy" in package_config:
            ap = package_config["access_policy"]
            if "listed" in ap:
                fields["listed"] = ap["listed"]
            if "featured" in ap:
                fields["featured"] = ap["featured"]
            if "access_level" in ap:
                fields["access_level"] = ap["access_level"]
            if "chat_policy" in ap:
                fields["chat_policy"] = ap["chat_policy"]

        # Tags
        if "tags" in package_config:
            fields["tags"] = package_config["tags"]

        return fields

    def _get_agent_package_validation_warnings(
        self, package_config: dict
    ) -> List[str]:
        """Return non-fatal warnings for agent tool references that don't
        match any discovered MCP tools.  Mirrors the job-level validation in
        ``_get_job_package_validation_warnings``.
        """
        tools = package_config.get("tools")
        if not tools or not isinstance(tools, list):
            return []

        # Build the set of currently-discovered tool names
        discovered_tool_names = {
            tool.tool_name
            for tool in (
                self.db.query(MCPDiscoveredTool.tool_name)
                .join(MCPServerInstance)
                .filter(
                    MCPServerInstance.enabled == True,   # noqa: E712
                    MCPDiscoveredTool.enabled == True,    # noqa: E712
                )
                .all()
            )
            if tool.tool_name
        }

        unknown_tools = sorted(
            t for t in tools
            if isinstance(t, str) and t not in discovered_tool_names
        )

        warnings: List[str] = []
        if unknown_tools:
            warnings.append(
                "Agent references tools not found in MCP discovery: "
                + ", ".join(unknown_tools)
            )
        return warnings

    def _get_job_package_validation_warnings(self, reader: JobPackageReader) -> List[str]:
        """Return non-fatal warnings for package drift against runtime surfaces."""
        job_config = reader.get_job_config()
        warnings = list(validate_job_manifest_alignment(reader.manifest, job_config))

        available_tools = [
            {
                "tool_name": tool.tool_name,
                "capabilities": tool.capabilities or [],
            }
            for tool in (
                self.db.query(MCPDiscoveredTool)
                .join(MCPServerInstance)
                .filter(
                    MCPServerInstance.enabled == True,  # noqa: E712
                    MCPDiscoveredTool.enabled == True,  # noqa: E712
                )
                .all()
            )
            if tool.tool_name
        ]

        reference_surface = collect_job_reference_surface(job_config)
        allow_resolution = resolve_job_tool_references(reference_surface["tool_allowlist"], available_tools)
        deny_resolution = resolve_job_tool_references(reference_surface["tool_denylist"], available_tools)

        if allow_resolution["missing_refs"]:
            warnings.append(
                "Tool allowlist references unavailable tools/capabilities: "
                + ", ".join(sorted(allow_resolution["missing_refs"]))
            )
        if deny_resolution["missing_refs"]:
            warnings.append(
                "Tool denylist references unavailable tools/capabilities: "
                + ", ".join(sorted(deny_resolution["missing_refs"]))
            )

        uncovered_capabilities = find_uncovered_required_capabilities(
            reference_surface["required_capabilities"],
            available_tools,
        )
        if uncovered_capabilities:
            warnings.append(
                "Required capabilities are not covered by discovered tool capabilities: "
                + ", ".join(sorted(uncovered_capabilities))
            )

        workflow_refs = reference_surface["workflow_allowlist"] + reference_surface["workflow_denylist"]
        if workflow_refs:
            known_workflows = {
                slug
                for (slug,) in self.db.query(LangGraphWorkflow.slug).distinct().all()
                if slug
            }
            missing_workflows = sorted(
                {
                    workflow_ref
                    for workflow_ref in workflow_refs
                    if workflow_ref not in known_workflows
                }
            )
            if missing_workflows:
                warnings.append(
                    "Workflow policy references unknown workflows: "
                    + ", ".join(missing_workflows)
                )

        return warnings
