"""
Package Manager Service

Provides package validation, diffing, and installation functionality
for YAML-based agent and ecosystem packages.

Usage:
    from modules.services.package_manager_service import PackageManagerService

    service = PackageManagerService(db, user_id=1)

    # Validate a package
    validation = service.validate_package("imports/packages/agents/researcher/")

    # See what would change
    diff = service.diff_package("imports/packages/agents/researcher/")

    # Install the package
    result = service.install_package(
        "imports/packages/agents/researcher/",
        mode=InstallMode.UPSERT,
        dry_run=False,
    )
"""

import logging
import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem
from modules.services.entity_management import AgentService, EcosystemService, UpdateMode

logger = logging.getLogger(__name__)


class InstallMode(str, Enum):
    """
    Controls how packages are installed.

    - CREATE_ONLY: Only create new entities, skip existing
    - UPSERT: Create new or update existing
    - UPDATE_ONLY: Only update existing, skip new
    """
    CREATE_ONLY = "create_only"
    UPSERT = "upsert"
    UPDATE_ONLY = "update_only"


@dataclass
class ValidationIssue:
    """A single validation issue."""
    severity: str  # "error" or "warning"
    message: str
    path: Optional[str] = None
    field: Optional[str] = None


@dataclass
class PackageValidationResult:
    """Result of package validation."""
    valid: bool
    package_type: Optional[str] = None  # "agent", "ecosystem", "integration"
    package_name: Optional[str] = None
    issues: List[ValidationIssue] = field(default_factory=list)
    files_found: List[str] = field(default_factory=list)

    @property
    def errors(self) -> List[ValidationIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> List[ValidationIssue]:
        return [i for i in self.issues if i.severity == "warning"]


@dataclass
class EntityDiff:
    """Diff for a single entity."""
    entity_type: str
    slug: str
    name: str
    exists: bool
    would_create: bool
    would_update: bool
    changed_fields: List[str] = field(default_factory=list)
    current_values: Dict[str, Any] = field(default_factory=dict)
    new_values: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PackageDiffResult:
    """Result of package diff."""
    package_path: str
    ecosystems: List[EntityDiff] = field(default_factory=list)
    agents: List[EntityDiff] = field(default_factory=list)

    @property
    def total_creates(self) -> int:
        return sum(1 for e in self.ecosystems + self.agents if e.would_create)

    @property
    def total_updates(self) -> int:
        return sum(1 for e in self.ecosystems + self.agents if e.would_update)

    @property
    def total_no_change(self) -> int:
        return sum(1 for e in self.ecosystems + self.agents if e.exists and not e.would_update)


@dataclass
class InstallResult:
    """Result of package installation."""
    success: bool
    dry_run: bool
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: List[str] = field(default_factory=list)
    details: List[Dict[str, Any]] = field(default_factory=list)


class PackageManagerService:
    """
    Service for managing YAML-based packages.

    Handles package validation, diffing against current database state,
    and installation using the entity management services.
    """

    def __init__(
        self,
        db: Session,
        user_id: Optional[int] = None,
    ):
        """
        Initialize the package manager service.

        Args:
            db: SQLAlchemy database session
            user_id: User ID for audit trail
        """
        self.db = db
        self.user_id = user_id

    def validate_package(self, path: str) -> PackageValidationResult:
        """
        Validate a package at the given path.

        Args:
            path: Path to package directory or YAML file

        Returns:
            PackageValidationResult with validation status and issues
        """
        path = Path(path)
        issues: List[ValidationIssue] = []
        files_found: List[str] = []
        package_type = None
        package_name = None

        # Check path exists
        if not path.exists():
            return PackageValidationResult(
                valid=False,
                issues=[ValidationIssue("error", f"Path does not exist: {path}")],
            )

        # Handle both directory and file
        yaml_files = []
        if path.is_file() and path.suffix in [".yaml", ".yml"]:
            yaml_files = [path]
        elif path.is_dir():
            yaml_files = list(path.glob("*.yaml")) + list(path.glob("*.yml"))
            # Also check for agent.yaml in subdirectories
            for subdir in path.iterdir():
                if subdir.is_dir():
                    agent_yaml = subdir / "agent.yaml"
                    if agent_yaml.exists():
                        yaml_files.append(agent_yaml)

        if not yaml_files:
            return PackageValidationResult(
                valid=False,
                issues=[ValidationIssue("error", f"No YAML files found in: {path}")],
            )

        # Validate each YAML file
        for yaml_file in yaml_files:
            files_found.append(str(yaml_file))
            file_issues, file_type, file_name = self._validate_yaml_file(yaml_file)
            issues.extend(file_issues)

            if file_type and not package_type:
                package_type = file_type
            if file_name and not package_name:
                package_name = file_name

        # Check for errors
        has_errors = any(i.severity == "error" for i in issues)

        return PackageValidationResult(
            valid=not has_errors,
            package_type=package_type,
            package_name=package_name,
            issues=issues,
            files_found=files_found,
        )

    def _validate_yaml_file(
        self, yaml_file: Path
    ) -> tuple[List[ValidationIssue], Optional[str], Optional[str]]:
        """Validate a single YAML file."""
        issues: List[ValidationIssue] = []
        file_type = None
        file_name = None

        try:
            with open(yaml_file, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)

            if not data:
                issues.append(ValidationIssue(
                    "error", "Empty YAML file", path=str(yaml_file)
                ))
                return issues, None, None

            # Detect package type
            if "ecosystem" in yaml_file.name.lower() or "slug" in data and "settings" in data:
                file_type = "ecosystem"
                file_name = data.get("name") or data.get("slug")
                issues.extend(self._validate_ecosystem_data(data, yaml_file))
            elif "agent" in yaml_file.name.lower() or "persona" in data:
                file_type = "agent"
                file_name = data.get("name")
                issues.extend(self._validate_agent_data(data, yaml_file))
            elif "provider" in yaml_file.name.lower():
                file_type = "integration"
                file_name = data.get("name") or data.get("slug")
            else:
                # Try to detect from content
                if "persona" in data or "instructions" in data:
                    file_type = "agent"
                    file_name = data.get("name")
                    issues.extend(self._validate_agent_data(data, yaml_file))
                elif "agents" in data or "settings" in data:
                    file_type = "ecosystem"
                    file_name = data.get("name") or data.get("slug")

        except yaml.YAMLError as e:
            issues.append(ValidationIssue(
                "error", f"Invalid YAML syntax: {e}", path=str(yaml_file)
            ))
        except Exception as e:
            issues.append(ValidationIssue(
                "error", f"Failed to read file: {e}", path=str(yaml_file)
            ))

        return issues, file_type, file_name

    def _validate_agent_data(
        self, data: Dict[str, Any], yaml_file: Path
    ) -> List[ValidationIssue]:
        """Validate agent YAML data."""
        issues: List[ValidationIssue] = []
        file_path = str(yaml_file)

        # Required fields
        if not data.get("name"):
            issues.append(ValidationIssue(
                "error", "Agent missing required field: name",
                path=file_path, field="name"
            ))

        # Warn about model/provider
        if not data.get("model") and not data.get("provider"):
            issues.append(ValidationIssue(
                "warning", "Agent has no model/provider specified, will use ecosystem default",
                path=file_path
            ))

        # Validate capabilities format
        capabilities = data.get("capabilities", [])
        if capabilities and not isinstance(capabilities, list):
            issues.append(ValidationIssue(
                "error", "capabilities must be a list",
                path=file_path, field="capabilities"
            ))

        # Validate tools format
        tools = data.get("tools", [])
        if tools and not isinstance(tools, list):
            issues.append(ValidationIssue(
                "error", "tools must be a list",
                path=file_path, field="tools"
            ))

        return issues

    def _validate_ecosystem_data(
        self, data: Dict[str, Any], yaml_file: Path
    ) -> List[ValidationIssue]:
        """Validate ecosystem YAML data."""
        issues: List[ValidationIssue] = []
        file_path = str(yaml_file)

        # Required fields
        if not data.get("name") and not data.get("slug"):
            issues.append(ValidationIssue(
                "error", "Ecosystem missing required field: name or slug",
                path=file_path
            ))

        # Validate settings format
        settings = data.get("settings")
        if settings is not None and not isinstance(settings, dict):
            issues.append(ValidationIssue(
                "error", "settings must be a dictionary",
                path=file_path, field="settings"
            ))

        return issues

    def diff_package(self, path: str) -> PackageDiffResult:
        """
        Compare package to current database state.

        Args:
            path: Path to package directory or YAML file

        Returns:
            PackageDiffResult with detailed diffs
        """
        path = Path(path)
        ecosystem_diffs: List[EntityDiff] = []
        agent_diffs: List[EntityDiff] = []

        # Load package data
        yaml_files = []
        if path.is_file():
            yaml_files = [path]
        elif path.is_dir():
            yaml_files = list(path.glob("*.yaml")) + list(path.glob("*.yml"))
            for subdir in path.iterdir():
                if subdir.is_dir():
                    agent_yaml = subdir / "agent.yaml"
                    if agent_yaml.exists():
                        yaml_files.append(agent_yaml)

        for yaml_file in yaml_files:
            try:
                with open(yaml_file, "r", encoding="utf-8") as f:
                    data = yaml.safe_load(f)

                if not data:
                    continue

                # Detect type and diff
                if "persona" in data or "instructions" in data or "agent" in yaml_file.name.lower():
                    diff = self._diff_agent(data, yaml_file)
                    if diff:
                        agent_diffs.append(diff)
                elif "ecosystem" in yaml_file.name.lower():
                    diff = self._diff_ecosystem(data, yaml_file)
                    if diff:
                        ecosystem_diffs.append(diff)

            except Exception as e:
                logger.warning(f"Failed to diff {yaml_file}: {e}")

        return PackageDiffResult(
            package_path=str(path),
            ecosystems=ecosystem_diffs,
            agents=agent_diffs,
        )

    def _diff_agent(self, data: Dict[str, Any], yaml_file: Path) -> Optional[EntityDiff]:
        """Diff an agent against database."""
        slug = data.get("slug")
        name = data.get("name")

        if not slug and name:
            from slugify import slugify
            slug = slugify(name)

        if not slug:
            return None

        # Look up existing agent
        existing = self.db.query(Agent).filter(Agent.slug == slug).first()

        if not existing:
            return EntityDiff(
                entity_type="agent",
                slug=slug,
                name=name or slug,
                exists=False,
                would_create=True,
                would_update=False,
            )

        # Detect changes
        changed_fields = []
        current_values = {}
        new_values = {}

        check_fields = [
            "name", "persona", "instructions", "model", "provider",
            "capabilities", "tools", "memory_scope", "enabled",
        ]

        for field in check_fields:
            current = getattr(existing, field, None)
            new = data.get(field)

            if new is not None and current != new:
                changed_fields.append(field)
                current_values[field] = current
                new_values[field] = new

        return EntityDiff(
            entity_type="agent",
            slug=slug,
            name=name or existing.name,
            exists=True,
            would_create=False,
            would_update=bool(changed_fields),
            changed_fields=changed_fields,
            current_values=current_values,
            new_values=new_values,
        )

    def _diff_ecosystem(self, data: Dict[str, Any], yaml_file: Path) -> Optional[EntityDiff]:
        """Diff an ecosystem against database."""
        slug = data.get("slug")
        name = data.get("name")

        if not slug and name:
            from slugify import slugify
            slug = slugify(name)

        if not slug:
            return None

        # Look up existing ecosystem
        existing = self.db.query(Ecosystem).filter(Ecosystem.slug == slug).first()

        if not existing:
            return EntityDiff(
                entity_type="ecosystem",
                slug=slug,
                name=name or slug,
                exists=False,
                would_create=True,
                would_update=False,
            )

        # Detect changes in settings
        changed_fields = []
        current_values = {}
        new_values = {}

        check_fields = ["name", "description", "system_prompt", "ecosystem_prompt"]

        for field in check_fields:
            current = getattr(existing, field, None)
            new = data.get(field)

            if new is not None and current != new:
                changed_fields.append(field)
                current_values[field] = current
                new_values[field] = new

        # Check settings changes
        yaml_settings = data.get("settings", {})
        if yaml_settings and existing.settings:
            for key in yaml_settings:
                if existing.settings.get(key) != yaml_settings[key]:
                    changed_fields.append(f"settings.{key}")

        return EntityDiff(
            entity_type="ecosystem",
            slug=slug,
            name=name or existing.name,
            exists=True,
            would_create=False,
            would_update=bool(changed_fields),
            changed_fields=changed_fields,
            current_values=current_values,
            new_values=new_values,
        )

    def install_package(
        self,
        path: str,
        mode: InstallMode = InstallMode.UPSERT,
        dry_run: bool = False,
        ecosystem_slug: Optional[str] = None,
    ) -> InstallResult:
        """
        Install a package using AgentService/EcosystemService.

        Args:
            path: Path to package directory or YAML file
            mode: Installation mode (CREATE_ONLY, UPSERT, UPDATE_ONLY)
            dry_run: If True, don't make changes
            ecosystem_slug: Target ecosystem for agents (if not specified in YAML)

        Returns:
            InstallResult with installation details
        """
        path = Path(path)
        created = 0
        updated = 0
        skipped = 0
        errors: List[str] = []
        details: List[Dict[str, Any]] = []

        # Validate first
        validation = self.validate_package(str(path))
        if not validation.valid:
            return InstallResult(
                success=False,
                dry_run=dry_run,
                errors=[f"Validation failed: {e.message}" for e in validation.errors],
            )

        # Load and install each YAML file
        yaml_files = []
        if path.is_file():
            yaml_files = [path]
        elif path.is_dir():
            yaml_files = list(path.glob("*.yaml")) + list(path.glob("*.yml"))
            for subdir in path.iterdir():
                if subdir.is_dir():
                    agent_yaml = subdir / "agent.yaml"
                    if agent_yaml.exists():
                        yaml_files.append(agent_yaml)

        for yaml_file in yaml_files:
            try:
                with open(yaml_file, "r", encoding="utf-8") as f:
                    data = yaml.safe_load(f)

                if not data:
                    continue

                # Detect type and install
                if "persona" in data or "instructions" in data or "agent" in yaml_file.name.lower():
                    result = self._install_agent(data, mode, dry_run, ecosystem_slug)
                elif "ecosystem" in yaml_file.name.lower():
                    result = self._install_ecosystem(data, mode, dry_run)
                else:
                    continue

                if result.get("error"):
                    errors.append(result["error"])
                elif result.get("created"):
                    created += 1
                elif result.get("updated"):
                    updated += 1
                else:
                    skipped += 1

                details.append(result)

            except Exception as e:
                errors.append(f"Failed to install {yaml_file}: {e}")
                logger.error(f"Failed to install {yaml_file}: {e}")

        return InstallResult(
            success=len(errors) == 0,
            dry_run=dry_run,
            created=created,
            updated=updated,
            skipped=skipped,
            errors=errors,
            details=details,
        )

    def _install_agent(
        self,
        data: Dict[str, Any],
        mode: InstallMode,
        dry_run: bool,
        ecosystem_slug: Optional[str],
    ) -> Dict[str, Any]:
        """Install a single agent."""
        # Resolve template inheritance if 'extends' keyword is present
        if "extends" in data:
            try:
                from modules.services.entity_management.template_resolver import AgentTemplateResolver
                resolver = AgentTemplateResolver()
                data = resolver.resolve(data)
                logger.debug(f"Resolved template inheritance for agent {data.get('name')}")
            except Exception as e:
                logger.warning(f"Failed to resolve template for agent {data.get('name')}: {e}")
                # Continue with original data if resolution fails

        # Handle 'compose' keyword for agent composition
        if "compose" in data:
            try:
                # Determine ecosystem for composition
                target_ecosystem_slug = data.get("ecosystem_name") or ecosystem_slug
                if target_ecosystem_slug:
                    ecosystem = self.db.query(Ecosystem).filter(
                        Ecosystem.slug == target_ecosystem_slug
                    ).first()
                    if ecosystem:
                        from modules.services.entity_management.composition_service import AgentCompositionService
                        comp_service = AgentCompositionService(self.db, ecosystem.id, self.user_id)
                        compose_result = comp_service.preview_composition(data.get("compose", []))
                        if compose_result.get("status") == "success":
                            composed_config = compose_result.get("composed_config", {})
                            # Merge composed config (tools, capabilities) without overriding explicit values
                            if "tools" not in data or data.get("tools") == ["$composed"]:
                                data["tools"] = composed_config.get("tools", [])
                            if "capabilities" not in data or data.get("capabilities") == ["$composed"]:
                                data["capabilities"] = composed_config.get("capabilities", [])
                            logger.debug(f"Applied composition for agent {data.get('name')}")
            except Exception as e:
                logger.warning(f"Failed to compose agent {data.get('name')}: {e}")

        slug = data.get("slug")
        name = data.get("name")

        if not slug and name:
            from slugify import slugify
            slug = slugify(name)

        if not slug or not name:
            return {"error": "Agent missing name or slug"}

        # Determine ecosystem
        target_ecosystem_slug = data.get("ecosystem_name") or ecosystem_slug
        if not target_ecosystem_slug:
            return {"error": "Agent missing ecosystem_name and no default provided"}

        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.slug == target_ecosystem_slug
        ).first()
        if not ecosystem:
            return {"error": f"Ecosystem {target_ecosystem_slug} not found"}

        # Check if exists
        existing = self.db.query(Agent).filter(
            Agent.slug == slug,
            Agent.ecosystem_id == ecosystem.id,
        ).first()

        # Apply mode filter
        if mode == InstallMode.CREATE_ONLY and existing:
            return {"slug": slug, "skipped": True, "reason": "exists"}
        if mode == InstallMode.UPDATE_ONLY and not existing:
            return {"slug": slug, "skipped": True, "reason": "not_found"}

        if dry_run:
            return {
                "slug": slug,
                "created": not existing,
                "updated": existing is not None,
                "dry_run": True,
            }

        # Install using service
        service = AgentService(
            db=self.db,
            ecosystem_id=ecosystem.id,
            user_id=self.user_id,
            skip_versioning=False,
            auto_commit=True,
        )

        result = service.upsert_by_slug(
            slug=slug,
            name=name,
            update_mode=UpdateMode.FULL,
            persona=data.get("persona"),
            instructions=data.get("instructions"),
            model=data.get("model"),
            provider=data.get("provider"),
            capabilities=data.get("capabilities", []),
            tools=data.get("tools", []),
            confidence=data.get("confidence", 0.8),
            memory_scope=data.get("memory_scope", "session"),
            enabled=data.get("enabled", True),
            is_platform_agent=data.get("is_platform_agent", False),
            settings=data.get("settings", {}),
            public_description=data.get("public_description"),
            tags=data.get("tags", []),
        )

        if result.success:
            return {
                "slug": slug,
                "created": result.created,
                "updated": result.updated,
                "id": result.entity.id if result.entity else None,
            }
        else:
            return {"slug": slug, "error": result.error}

    def _install_ecosystem(
        self,
        data: Dict[str, Any],
        mode: InstallMode,
        dry_run: bool,
    ) -> Dict[str, Any]:
        """Install a single ecosystem."""
        slug = data.get("slug")
        name = data.get("name")

        if not slug and name:
            from slugify import slugify
            slug = slugify(name)

        if not slug or not name:
            return {"error": "Ecosystem missing name or slug"}

        # Check if exists
        existing = self.db.query(Ecosystem).filter(Ecosystem.slug == slug).first()

        # Apply mode filter
        if mode == InstallMode.CREATE_ONLY and existing:
            return {"slug": slug, "skipped": True, "reason": "exists"}
        if mode == InstallMode.UPDATE_ONLY and not existing:
            return {"slug": slug, "skipped": True, "reason": "not_found"}

        if dry_run:
            return {
                "slug": slug,
                "created": not existing,
                "updated": existing is not None,
                "dry_run": True,
            }

        # Install using service
        service = EcosystemService(
            db=self.db,
            user_id=self.user_id,
            skip_versioning=False,
            auto_commit=True,
        )

        result = service.upsert_by_slug(
            slug=slug,
            name=name,
            update_mode=UpdateMode.FULL,
            description=data.get("description"),
            system_prompt=data.get("system_prompt"),
            ecosystem_prompt=data.get("ecosystem_prompt"),
            settings=data.get("settings", {}),
            default_tools=data.get("default_tools", []),
            system_agent_default_tools=data.get("system_agent_default_tools", []),
            tags=data.get("tags", []),
            categories=data.get("categories", []),
        )

        if result.success:
            return {
                "slug": slug,
                "created": result.created,
                "updated": result.updated,
                "id": result.entity.id if result.entity else None,
            }
        else:
            return {"slug": slug, "error": result.error}
