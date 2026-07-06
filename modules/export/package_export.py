"""
Package Export Service

Exports skills, workflows, and jobs to reusable export bundles.
Supports both individual entity export and bulk ecosystem-scoped exports.

Usage:
    # CLI
    python -m modules.export.package_export --type skill --ecosystem-id 1
    python -m modules.export.package_export --type workflow --all
    python -m modules.export.package_export --type job --id 5

    # Python
    from modules.export.package_export import (
        export_skills, export_workflows, export_jobs,
        PackageExporter, PackageExportOptions
    )
    result = export_skills(db, ecosystem_id=1)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union

import yaml
from sqlalchemy import func
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class PackageType(str, Enum):
    """Type of package to export."""
    SKILL = "skill"
    WORKFLOW = "workflow"
    JOB = "job"


@dataclass
class PackageExportOptions:
    """Options for package exports."""
    include_version_history: bool = True
    include_executions: bool = False  # Include execution history
    include_analytics: bool = False   # Include usage analytics
    organize_by_category: bool = True  # Organize skills by category
    yaml_format: bool = True          # Export as YAML (vs JSON)
    include_system: bool = False      # Include system entities
    max_versions: int = 10            # Max version history entries


@dataclass
class PackageExportStats:
    """Statistics about the export."""
    total_exported: int = 0
    categories: int = 0
    files_created: int = 0
    versions_included: int = 0
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class PackageExportResult:
    """Result of a package export operation."""
    success: bool
    package_type: str
    export_path: Optional[str] = None
    manifest_path: Optional[str] = None
    stats: PackageExportStats = field(default_factory=PackageExportStats)
    duration_seconds: float = 0.0


class PackageExporter:
    """
    Unified exporter for skills, workflows, and jobs.

    Skills, workflows, and jobs are exported as installable package contracts
    that match the corresponding package readers.
    """

    VERSION = "1.0"
    FORMAT = "laborforge-package-export"

    def __init__(
        self,
        db: Session,
        output_dir: str = "logs/exports/packages",
        options: Optional[PackageExportOptions] = None,
    ):
        self.db = db
        self.output_dir = Path(output_dir)
        self.options = options or PackageExportOptions()
        self.stats = PackageExportStats()

    def _serialize_datetime(self, dt: Optional[datetime]) -> Optional[str]:
        """Serialize datetime to ISO format."""
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()

    def _write_yaml(self, path: Path, data: Any) -> None:
        """Write data to YAML file."""
        with open(path, 'w', encoding='utf-8') as f:
            yaml.dump(data, f, default_flow_style=False, allow_unicode=True,
                     sort_keys=False, width=120)
        self.stats.files_created += 1

    def _write_json(self, path: Path, data: Any) -> None:
        """Write data to JSON file."""
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False, default=str)
        self.stats.files_created += 1

    def _get_version_history(
        self, entity_type: str, entity_id: int
    ) -> List[Dict[str, Any]]:
        """Get version history for an entity."""
        from modules.models import EntityVersion

        versions = (
            self.db.query(EntityVersion)
            .filter(
                EntityVersion.entity_type == entity_type,
                EntityVersion.entity_id == entity_id,
            )
            .order_by(EntityVersion.version_number.desc())
            .limit(self.options.max_versions)
            .all()
        )

        self.stats.versions_included += len(versions)

        return [
            {
                "version_number": v.version_number,
                "version_label": v.version_label,
                "change_summary": v.change_summary,
                "config_hash": v.config_hash[:12] + "...",
                "is_active": v.is_active,
                "workspace": v.workspace,
                "changed_fields": v.changed_fields,
                "created_at": self._serialize_datetime(v.created_at),
            }
            for v in versions
        ]

    # =========================================================================
    # SKILL EXPORT
    # =========================================================================

    def export_skills(
        self,
        ecosystem_id: Optional[int] = None,
        skill_ids: Optional[List[int]] = None,
    ) -> PackageExportResult:
        """
        Export skills to a standalone skill package.

        Args:
            ecosystem_id: Export all skills from this ecosystem
            skill_ids: Export specific skills by ID

        Returns:
            PackageExportResult with export path and statistics
        """
        from modules.models import Skill, SkillExecution

        start_time = datetime.now(timezone.utc)

        try:
            # Build query
            query = self.db.query(Skill)

            if skill_ids:
                query = query.filter(Skill.id.in_(skill_ids))
            elif ecosystem_id:
                query = query.filter(Skill.ecosystem_id == ecosystem_id)
                if not self.options.include_system:
                    query = query.filter(Skill.is_system == False)
            else:
                # All non-system skills
                if not self.options.include_system:
                    query = query.filter(Skill.is_system == False)

            skills = query.all()

            if not skills:
                return PackageExportResult(
                    success=True,
                    package_type="skill",
                    stats=PackageExportStats(warnings=["No skills found to export"]),
                )

            # Create export directory
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            scope = f"ecosystem_{ecosystem_id}" if ecosystem_id else "all"
            export_name = f"skills_{scope}_{timestamp}"
            export_path = self.output_dir / export_name
            export_path.mkdir(parents=True, exist_ok=True)

            logger.info(f"Exporting {len(skills)} skills to {export_path}")

            # Organize by category
            categorized: Dict[str, List[Skill]] = defaultdict(list)
            for skill in skills:
                category = skill.category or "uncategorized"
                categorized[category].append(skill)

            self.stats.categories = len(categorized)

            # Export each category
            for category, cat_skills in categorized.items():
                category_dir = export_path / category
                category_dir.mkdir(exist_ok=True)

                for skill in cat_skills:
                    skill_data = self._skill_to_dict(skill)

                    # Add version history
                    if self.options.include_version_history:
                        skill_data["_version_history"] = self._get_version_history(
                            "skill", skill.id
                        )

                    # Add execution stats
                    if self.options.include_executions:
                        exec_count = self.db.query(func.count(SkillExecution.id)).filter(
                            SkillExecution.skill_id == skill.id
                        ).scalar()
                        skill_data["_execution_count"] = exec_count

                    # Write skill file
                    skill_file = category_dir / f"{skill.slug}.yaml"
                    self._write_yaml(skill_file, skill_data)
                    self.stats.total_exported += 1

                # Write category index
                category_index = {
                    "category": category,
                    "skill_count": len(cat_skills),
                    "skills": [
                        {
                            "slug": s.slug,
                            "name": s.name,
                            "config_file": f"{s.slug}.yaml",
                        }
                        for s in cat_skills
                    ],
                }
                self._write_json(category_dir / "index.json", category_index)

            # Write root index
            root_index = {
                "description": f"Skills exported from ecosystem {ecosystem_id}" if ecosystem_id else "All skills export",
                "export_date": self._serialize_datetime(datetime.now(timezone.utc)),
                "default_visibility": skills[0].visibility if skills else "ecosystem",
                "total_skills": len(skills),
                "categories": [
                    {
                        "name": cat,
                        "path": f"{cat}/",
                        "skill_count": len(cat_skills),
                    }
                    for cat, cat_skills in sorted(categorized.items())
                ],
            }
            self._write_json(export_path / "index.json", root_index)

            manifest = self._build_skill_package_manifest(
                package_id=export_name,
                skills=skills,
                categorized=categorized,
                ecosystem_id=ecosystem_id,
            )
            self._write_json(export_path / "manifest.json", manifest)

            duration = (datetime.now(timezone.utc) - start_time).total_seconds()

            logger.info(f"Skill export complete: {self.stats.total_exported} skills in {self.stats.categories} categories")

            return PackageExportResult(
                success=True,
                package_type="skill",
                export_path=str(export_path),
                manifest_path=str(export_path / "manifest.json"),
                stats=self.stats,
                duration_seconds=duration,
            )

        except Exception as e:
            logger.error(f"Skill export failed: {e}", exc_info=True)
            self.stats.errors.append(str(e))
            return PackageExportResult(
                success=False,
                package_type="skill",
                stats=self.stats,
            )

    def _skill_to_dict(self, skill) -> Dict[str, Any]:
        """Convert skill to exportable dict."""
        return {
            "slug": skill.slug,
            "name": skill.name,
            "description": skill.description,
            "category": skill.category,
            "prompt_template": skill.prompt_template,
            "input_schema": skill.input_schema or {},
            "output_schema": skill.output_schema,
            "output_format": skill.output_format,
            "required_tools": skill.required_tools or [],
            "required_capabilities": skill.required_capabilities or [],
            "visibility": skill.visibility,
            "is_system": skill.is_system,
            "version": skill.version,
            "author": skill.author,
            "tags": skill.tags or [],
            "icon": skill.icon,
            "is_active": skill.is_active,
            "is_published": skill.is_published,
            "fork_policy": skill.fork_policy,
            # Source tracking
            "source_registry": skill.source_registry,
            "source_slug": skill.source_slug,
            "source_version": skill.source_version,
            # Metadata
            "_exported_at": self._serialize_datetime(datetime.now(timezone.utc)),
            "_source_id": skill.id,
            "_ecosystem_id": skill.ecosystem_id,
        }

    # =========================================================================
    # WORKFLOW EXPORT
    # =========================================================================

    def export_workflows(
        self,
        ecosystem_id: Optional[int] = None,
        workflow_ids: Optional[List[int]] = None,
    ) -> PackageExportResult:
        """
        Export workflows to a standalone workflow package.

        Args:
            ecosystem_id: Export all workflows from this ecosystem
            workflow_ids: Export specific workflows by ID

        Returns:
            PackageExportResult with export path and statistics
        """
        from modules.models import LangGraphWorkflow, WorkflowExecution

        start_time = datetime.now(timezone.utc)

        try:
            query = self.db.query(LangGraphWorkflow)

            if workflow_ids:
                query = query.filter(LangGraphWorkflow.id.in_(workflow_ids))
            elif ecosystem_id:
                query = query.filter(LangGraphWorkflow.ecosystem_id == ecosystem_id)

            workflows = query.all()

            if not workflows:
                return PackageExportResult(
                    success=True,
                    package_type="workflow",
                    stats=PackageExportStats(warnings=["No workflows found to export"]),
                )

            # Create export directory
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            scope = f"ecosystem_{ecosystem_id}" if ecosystem_id else "all"
            export_name = f"workflows_{scope}_{timestamp}"
            export_path = self.output_dir / export_name
            export_path.mkdir(parents=True, exist_ok=True)

            logger.info(f"Exporting {len(workflows)} workflows to {export_path}")

            # Export each workflow
            for workflow in workflows:
                workflow_data = self._workflow_to_dict(workflow)

                # Add version history
                if self.options.include_version_history:
                    workflow_data["_version_history"] = self._get_version_history(
                        "workflow", workflow.id
                    )

                # Add execution stats
                if self.options.include_executions:
                    exec_count = self.db.query(func.count(WorkflowExecution.id)).filter(
                        WorkflowExecution.workflow_id == workflow.id
                    ).scalar()
                    workflow_data["_execution_count"] = exec_count

                # Write workflow file
                workflow_file = export_path / f"{workflow.slug}.yaml"
                self._write_yaml(workflow_file, workflow_data)
                self.stats.total_exported += 1

            # Write index
            index = {
                "description": f"Workflows exported from ecosystem {ecosystem_id}" if ecosystem_id else "All workflows export",
                "export_date": self._serialize_datetime(datetime.now(timezone.utc)),
                "total_workflows": len(workflows),
                "workflows": [
                    {
                        "slug": w.slug,
                        "name": w.name,
                        "category": w.workflow_category,
                        "is_active": w.is_active,
                        "config_file": f"{w.slug}.yaml",
                    }
                    for w in workflows
                ],
            }
            self._write_json(export_path / "index.json", index)

            manifest = self._build_workflow_package_manifest(
                package_id=export_name,
                workflows=workflows,
                ecosystem_id=ecosystem_id,
            )
            self._write_json(export_path / "manifest.json", manifest)

            duration = (datetime.now(timezone.utc) - start_time).total_seconds()

            logger.info(f"Workflow export complete: {self.stats.total_exported} workflows")

            return PackageExportResult(
                success=True,
                package_type="workflow",
                export_path=str(export_path),
                manifest_path=str(export_path / "manifest.json"),
                stats=self.stats,
                duration_seconds=duration,
            )

        except Exception as e:
            logger.error(f"Workflow export failed: {e}", exc_info=True)
            self.stats.errors.append(str(e))
            return PackageExportResult(
                success=False,
                package_type="workflow",
                stats=self.stats,
            )

    def _workflow_to_dict(self, workflow) -> Dict[str, Any]:
        """Convert workflow to exportable dict."""
        return {
            "slug": workflow.slug,
            "name": workflow.name,
            "description": workflow.description,
            "workflow_category": workflow.workflow_category,
            "schedule_cron": workflow.schedule_cron,
            "reactflow_definition": workflow.reactflow_definition,
            "langgraph_definition": workflow.langgraph_definition,
            "is_active": workflow.is_active,
            "is_public": workflow.is_public,
            "is_system": workflow.is_system,
            "version": workflow.version,
            "timeout_seconds": workflow.timeout_seconds,
            "max_retries": workflow.max_retries,
            "conversation_integration": workflow.conversation_integration,
            "can_be_called_as_subworkflow": workflow.can_be_called_as_subworkflow,
            "input_schema": workflow.input_schema,
            "output_schema": workflow.output_schema,
            # Metadata
            "_exported_at": self._serialize_datetime(datetime.now(timezone.utc)),
            "_source_id": workflow.id,
            "_ecosystem_id": workflow.ecosystem_id,
        }

    # =========================================================================
    # JOB EXPORT
    # =========================================================================

    def export_jobs(
        self,
        ecosystem_id: Optional[int] = None,
        job_ids: Optional[List[int]] = None,
    ) -> PackageExportResult:
        """
        Export job templates to standalone installable job packages.

        Args:
            ecosystem_id: Export all jobs from this ecosystem
            job_ids: Export specific jobs by ID

        Returns:
            PackageExportResult with export path and statistics
        """
        from modules.models import JobRelease, JobTemplate

        start_time = datetime.now(timezone.utc)

        try:
            query = self.db.query(JobTemplate)

            if job_ids:
                query = query.filter(JobTemplate.id.in_(job_ids))
            elif ecosystem_id:
                query = query.filter(JobTemplate.owner_ecosystem_id == ecosystem_id)

            jobs = query.all()

            if not jobs:
                return PackageExportResult(
                    success=True,
                    package_type="job",
                    stats=PackageExportStats(warnings=["No jobs found to export"]),
                )

            # Create export directory
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            scope = f"ecosystem_{ecosystem_id}" if ecosystem_id else "all"
            export_name = f"jobs_{scope}_{timestamp}"
            export_path = self.output_dir / export_name
            export_path.mkdir(parents=True, exist_ok=True)

            logger.info("Exporting %s jobs to %s", len(jobs), export_path)

            self.stats.categories = len({job.category or "uncategorized" for job in jobs})
            exported_packages = []

            for job in jobs:
                latest_release = (
                    self.db.query(JobRelease)
                    .filter(JobRelease.template_id == job.id)
                    .order_by(JobRelease.created_at.desc())
                    .first()
                )

                job_data = self._job_to_package_dict(job, latest_release)

                if self.options.include_version_history:
                    job_data["_version_history"] = self._get_version_history("job", job.id)

                package_dir = export_path / job.slug
                package_dir.mkdir(parents=True, exist_ok=True)
                self._write_yaml(package_dir / "job.yaml", job_data)

                manifest = self._build_job_package_manifest(job, job_data, latest_release)
                self._write_json(package_dir / "manifest.json", manifest)

                exported_packages.append(
                    {
                        "slug": job.slug,
                        "display_name": job.display_name,
                        "category": job.category or "uncategorized",
                        "path": job.slug,
                        "version": manifest["version"],
                    }
                )
                self.stats.total_exported += 1

            bundle_index = {
                "description": (
                    f"Installable job packages exported from ecosystem {ecosystem_id}"
                    if ecosystem_id
                    else "Installable job packages export"
                ),
                "export_date": self._serialize_datetime(datetime.now(timezone.utc)),
                "total_jobs": len(jobs),
                "packages": exported_packages,
            }
            self._write_json(export_path / "index.json", bundle_index)

            duration = (datetime.now(timezone.utc) - start_time).total_seconds()

            logger.info(
                "Job export complete: %s standalone job packages across %s categories",
                self.stats.total_exported,
                self.stats.categories,
            )

            return PackageExportResult(
                success=True,
                package_type="job",
                export_path=str(export_path),
                manifest_path=str(export_path / "index.json"),
                stats=self.stats,
                duration_seconds=duration,
            )

        except Exception as e:
            logger.error(f"Job export failed: {e}", exc_info=True)
            self.stats.errors.append(str(e))
            return PackageExportResult(
                success=False,
                package_type="job",
                stats=self.stats,
            )

    def _job_to_dict(self, job) -> Dict[str, Any]:
        """Convert job template to exportable dict."""
        return {
            "slug": job.slug,
            "display_name": job.display_name,
            "description": job.description,
            "category": job.category,
            "visibility": job.visibility,
            "assignability": job.assignability,
            "mcp_requirements": job.mcp_requirements,
            "tool_policy": job.tool_policy,
            "workflow_policy": job.workflow_policy,
            "is_published": job.is_published,
            # Metadata
            "_exported_at": self._serialize_datetime(datetime.now(timezone.utc)),
            "_source_id": job.id,
            "_ecosystem_id": job.owner_ecosystem_id,
        }

    def _job_to_package_dict(self, job, latest_release) -> Dict[str, Any]:
        """Build installable job.yaml content, preferring the latest release manifest."""
        config = {}
        if latest_release and latest_release.manifest_json:
            config = dict(latest_release.manifest_json)

        config.setdefault("slug", job.slug)
        config.setdefault("display_name", job.display_name)
        if job.description and not config.get("description"):
            config["description"] = job.description
        if job.category and not config.get("category"):
            config["category"] = job.category
        if job.visibility and not config.get("visibility"):
            config["visibility"] = job.visibility
        if job.assignability and not config.get("assignability"):
            config["assignability"] = job.assignability
        if job.mcp_requirements and not config.get("mcp_requirements"):
            config["mcp_requirements"] = job.mcp_requirements
        if job.tool_policy and not config.get("tool_policy"):
            config["tool_policy"] = job.tool_policy
        if job.workflow_policy and not config.get("workflow_policy"):
            config["workflow_policy"] = job.workflow_policy
        config.setdefault("is_published", job.is_published)
        if latest_release and latest_release.version and not config.get("version"):
            config["version"] = latest_release.version

        return config

    def _build_job_package_manifest(self, job, config: Dict[str, Any], latest_release) -> Dict[str, Any]:
        """Build a standalone job package manifest compatible with JobPackageReader."""
        requirements = (config.get("mcp_requirements") or {}).get("requirements") or []
        required_mcp_servers = sorted(
            {
                req.get("definitionName")
                for req in requirements
                if isinstance(req, dict) and req.get("definitionName")
            }
        )

        tags = list(config.get("tags") or [])
        if "job" not in tags:
            tags.insert(0, "job")
        category = config.get("category") or job.category or "general"
        if category and category not in tags:
            tags.append(category)

        owner_scope = config.get("owner_scope")
        if not owner_scope:
            owner_scope = "system" if job.visibility == "system" else "ecosystem"

        version = str(
            config.get("version")
            or (latest_release.version if latest_release and latest_release.version else "1.0.0")
        )

        scheduled_tasks = config.get("scheduled_tasks") or []
        tool_policy = config.get("tool_policy") or {}
        workflow_policy = config.get("workflow_policy") or {}

        return {
            "format_version": self.VERSION,
            "package_id": job.slug,
            "package_type": "job",
            "display_name": f"{job.display_name} Job",
            "description": config.get("description") or job.description or job.display_name,
            "version": version,
            "job_slug": job.slug,
            "job_display_name": config.get("display_name", job.display_name),
            "job_category": category,
            "author": "LaborForge",
            "author_url": None,
            "license": "MIT",
            "owner_scope": owner_scope,
            "visibility": config.get("visibility", job.visibility or "system"),
            "assignability": config.get("assignability", job.assignability or "any_agent"),
            "requires": config.get("requires", ["platform"]),
            "required_mcp_servers": required_mcp_servers,
            "required_capabilities": config.get("required_capabilities", []),
            "components": {
                "tools": len(tool_policy.get("always_include", []) or []),
                "mcp_requirements": len(requirements),
                "scheduled_tasks": len(scheduled_tasks),
            },
            "has_scheduled_tasks": bool(scheduled_tasks),
            "has_workflow_policy": bool(workflow_policy),
            "tags": tags,
            "created_at": self._serialize_datetime(
                latest_release.created_at if latest_release else job.created_at
            ),
            "homepage": None,
            "repository": None,
        }

    def _build_skill_package_manifest(
        self,
        package_id: str,
        skills: List[Any],
        categorized: Dict[str, List[Any]],
        ecosystem_id: Optional[int],
    ) -> Dict[str, Any]:
        """Build a standalone skill package manifest compatible with SkillPackageReader."""
        required_capabilities = sorted(
            {
                capability
                for skill in skills
                for capability in (skill.required_capabilities or [])
            }
        )
        return {
            "format_version": self.VERSION,
            "package_id": package_id,
            "package_type": "skill",
            "display_name": f"Skill Export {package_id}",
            "description": (
                f"Skills exported from ecosystem {ecosystem_id}"
                if ecosystem_id
                else "Standalone exported skill package"
            ),
            "version": "1.0.0",
            "author": "LaborForge",
            "license": "MIT",
            "requires": ["platform"],
            "required_capabilities": required_capabilities,
            "components": {
                "skills": len(skills),
                "categories": len(categorized),
            },
            "categories": sorted(categorized.keys()),
            "tags": ["skill", "export"],
            "created_at": self._serialize_datetime(datetime.now(timezone.utc)),
        }

    def _build_workflow_package_manifest(
        self,
        package_id: str,
        workflows: List[Any],
        ecosystem_id: Optional[int],
    ) -> Dict[str, Any]:
        """Build a standalone workflow package manifest compatible with WorkflowPackageReader."""
        scheduled_count = sum(1 for workflow in workflows if workflow.schedule_cron)
        return {
            "format_version": self.VERSION,
            "package_id": package_id,
            "package_type": "workflow",
            "display_name": f"Workflow Export {package_id}",
            "description": (
                f"Workflows exported from ecosystem {ecosystem_id}"
                if ecosystem_id
                else "Standalone exported workflow package"
            ),
            "version": "1.0.0",
            "author": "LaborForge",
            "license": "MIT",
            "requires": ["platform"],
            "required_agents": [],
            "components": {
                "workflows": len(workflows),
                "scheduled": scheduled_count,
            },
            "tags": ["workflow", "export"],
            "created_at": self._serialize_datetime(datetime.now(timezone.utc)),
        }

    # =========================================================================
    # SHARED UTILITIES
    # =========================================================================


# =============================================================================
# CONVENIENCE FUNCTIONS
# =============================================================================

def export_skills(
    db: Session,
    ecosystem_id: Optional[int] = None,
    skill_ids: Optional[List[int]] = None,
    output_dir: str = "logs/exports/packages",
    options: Optional[PackageExportOptions] = None,
) -> PackageExportResult:
    """Export skills to a standalone installable skill package."""
    exporter = PackageExporter(db, output_dir, options)
    return exporter.export_skills(ecosystem_id, skill_ids)


def export_workflows(
    db: Session,
    ecosystem_id: Optional[int] = None,
    workflow_ids: Optional[List[int]] = None,
    output_dir: str = "logs/exports/packages",
    options: Optional[PackageExportOptions] = None,
) -> PackageExportResult:
    """Export workflows to a standalone installable workflow package."""
    exporter = PackageExporter(db, output_dir, options)
    return exporter.export_workflows(ecosystem_id, workflow_ids)


def export_jobs(
    db: Session,
    ecosystem_id: Optional[int] = None,
    job_ids: Optional[List[int]] = None,
    output_dir: str = "logs/exports/packages",
    options: Optional[PackageExportOptions] = None,
) -> PackageExportResult:
    """Export jobs to standalone installable job packages."""
    exporter = PackageExporter(db, output_dir, options)
    return exporter.export_jobs(ecosystem_id, job_ids)


# =============================================================================
# CLI INTERFACE
# =============================================================================

def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Export skills, workflows, or jobs to package format"
    )
    parser.add_argument(
        "--type", "-t",
        choices=["skill", "workflow", "job"],
        required=True,
        help="Type of package to export"
    )
    parser.add_argument(
        "--ecosystem-id", "-e",
        type=int,
        help="Export from specific ecosystem"
    )
    parser.add_argument(
        "--id",
        type=int,
        nargs="+",
        help="Export specific entities by ID"
    )
    parser.add_argument(
        "--all", "-a",
        action="store_true",
        help="Export all entities"
    )
    parser.add_argument(
        "--output-dir", "-o",
        default="logs/exports/packages",
        help="Output directory"
    )
    parser.add_argument(
        "--include-system",
        action="store_true",
        help="Include system entities"
    )
    parser.add_argument(
        "--include-executions",
        action="store_true",
        help="Include execution history"
    )
    parser.add_argument(
        "--no-versions",
        action="store_true",
        help="Exclude version history"
    )

    args = parser.parse_args()

    # Validate arguments
    if not args.ecosystem_id and not args.id and not args.all:
        parser.error("Must specify --ecosystem-id, --id, or --all")

    # Initialize database
    from modules.database import SessionLocal
    db = SessionLocal()

    try:
        options = PackageExportOptions(
            include_version_history=not args.no_versions,
            include_executions=args.include_executions,
            include_system=args.include_system,
        )

        exporter = PackageExporter(db, args.output_dir, options)

        if args.type == "skill":
            result = exporter.export_skills(args.ecosystem_id, args.id)
        elif args.type == "workflow":
            result = exporter.export_workflows(args.ecosystem_id, args.id)
        elif args.type == "job":
            result = exporter.export_jobs(args.ecosystem_id, args.id)

        # Print results
        print(f"\n{'='*60}")
        print(f"PACKAGE EXPORT: {args.type.upper()}")
        print(f"{'='*60}")
        print(f"  Success: {result.success}")
        print(f"  Export path: {result.export_path}")
        print(f"  Total exported: {result.stats.total_exported}")
        print(f"  Categories: {result.stats.categories}")
        print(f"  Files created: {result.stats.files_created}")
        print(f"  Versions included: {result.stats.versions_included}")
        print(f"  Duration: {result.duration_seconds:.2f}s")

        if result.stats.errors:
            print(f"\n  Errors:")
            for error in result.stats.errors:
                print(f"    - {error}")

        if result.stats.warnings:
            print(f"\n  Warnings:")
            for warning in result.stats.warnings:
                print(f"    - {warning}")

        print()

        sys.exit(0 if result.success else 1)

    finally:
        db.close()


if __name__ == "__main__":
    main()
