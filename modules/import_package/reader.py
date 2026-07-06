"""
Package Reader for Import Package format.

Reads and validates import packages from filesystem, providing a unified interface
for accessing package contents (manifests, ecosystems, documents, agents, jobs).
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import yaml

from modules.import_package.models import (
    PackageManifest,
    DocumentIndex,
    DocumentEntry,
    AgentIndex,
    AgentEntry,
    JobIndex,
    JobEntry,
    EcosystemConfig,
    SkillIndex,
    SkillEntry,
    WorkflowIndex,
    WorkflowEntry,
    ToolIndex,
    MCPServerEntry,
    AgentPackageManifest,
    JobPackageManifest,
    OperatingModePackageManifest,
    MCPServerPackageManifest,
    SkillPackageManifest,
    WorkflowPackageManifest,
    ContentPackageManifest,
    PluginPackageManifest,
)
from modules.jobs.tool_reference_validation import collect_job_reference_surface

logger = logging.getLogger(__name__)


class PackageValidationError(Exception):
    """Raised when a package fails validation."""
    pass


class PackageReader:
    """
    Reads and validates import packages.

    Provides methods to access package contents in a structured way,
    abstracting the filesystem layout and format details.
    """

    MANIFEST_FILENAME = "manifest.json"
    ECOSYSTEMS_DIR = "ecosystems"
    SYSTEM_DIR = "system"

    def __init__(self, package_path: Union[str, Path]):
        """
        Initialize the PackageReader.

        Args:
            package_path: Path to the package root directory (containing manifest.json)

        Raises:
            PackageValidationError: If the package is invalid or manifest is missing
        """
        self.package_path = Path(package_path)
        self._manifest: Optional[PackageManifest] = None
        self._document_indexes: Dict[str, DocumentIndex] = {}
        self._agent_indexes: Dict[str, AgentIndex] = {}
        self._job_indexes: Dict[str, JobIndex] = {}
        self._skill_index: Optional[SkillIndex] = None
        self._workflow_index: Optional[WorkflowIndex] = None
        self._tool_index: Optional[ToolIndex] = None

        # Validate and load manifest on init
        self._load_manifest()

    def _load_manifest(self) -> None:
        """Load and validate the package manifest."""
        manifest_path = self.package_path / self.MANIFEST_FILENAME

        if not manifest_path.exists():
            raise PackageValidationError(
                f"Package manifest not found at {manifest_path}"
            )

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._manifest = PackageManifest(**data)
            logger.info(f"Loaded package manifest: {self._manifest.display_name} v{self._manifest.version}")
        except json.JSONDecodeError as e:
            raise PackageValidationError(f"Invalid JSON in manifest: {e}")
        except Exception as e:
            raise PackageValidationError(f"Failed to parse manifest: {e}")

    @property
    def manifest(self) -> PackageManifest:
        """Get the package manifest."""
        if self._manifest is None:
            raise PackageValidationError("Manifest not loaded")
        return self._manifest

    @property
    def package_id(self) -> str:
        """Get the package ID."""
        return self.manifest.package_id

    @property
    def ecosystems_path(self) -> Path:
        """Get the path to the ecosystems directory."""
        return self.package_path / self.ECOSYSTEMS_DIR

    @property
    def system_path(self) -> Path:
        """Get the path to the system directory."""
        return self.package_path / self.SYSTEM_DIR

    def get_ecosystem_slugs(self) -> List[str]:
        """
        Get list of ecosystem slugs in the package.

        Uses a HYBRID approach:
        1. Manifest ecosystems are always included first (official/required)
        2. Additional ecosystems discovered from directory are appended

        This allows:
        - Platform packages to declare required ecosystems in manifest
        - Custom ecosystems to be auto-discovered without manifest changes
        - Directories starting with '_' are excluded (templates/private)
        """
        manifest_ecosystems = self.manifest.ecosystems or []

        # Discover ecosystems from directory
        ecosystems_dir = self.ecosystems_path
        discovered = []
        if ecosystems_dir.exists():
            discovered = [
                d.name
                for d in ecosystems_dir.iterdir()
                if d.is_dir() and not d.name.startswith("_")
            ]

        # Merge: manifest first, then discovered (excluding duplicates)
        result = list(manifest_ecosystems)
        for slug in discovered:
            if slug not in result:
                result.append(slug)
                logger.info(f"Auto-discovered ecosystem: {slug}")

        return result

    def get_ecosystem_path(self, ecosystem_slug: str) -> Path:
        """Get the path to a specific ecosystem directory."""
        return self.ecosystems_path / ecosystem_slug

    def get_ecosystem_config_path(self, ecosystem_slug: str) -> Optional[Path]:
        """
        Get the path to the ecosystem configuration file.

        Looks for ecosystem.yaml or ecosystem.json.
        """
        eco_path = self.get_ecosystem_path(ecosystem_slug)

        # Check for YAML first (preferred)
        yaml_path = eco_path / "ecosystem.yaml"
        if yaml_path.exists():
            return yaml_path

        # Check for JSON
        json_path = eco_path / "ecosystem.json"
        if json_path.exists():
            return json_path

        return None

    def get_ecosystem_config(self, ecosystem_slug: str) -> Dict[str, Any]:
        """
        Load ecosystem configuration from YAML/JSON file.

        Returns the raw config dict (not validated against full schema).
        """
        config_path = self.get_ecosystem_config_path(ecosystem_slug)
        if config_path is None:
            raise PackageValidationError(
                f"No ecosystem config found for {ecosystem_slug}"
            )

        with open(config_path, "r", encoding="utf-8") as f:
            if config_path.suffix == ".json":
                return json.load(f)
            else:
                return yaml.safe_load(f)

    def get_document_index_path(self, ecosystem_slug: str) -> Path:
        """Get the path to the document index file."""
        return self.get_ecosystem_path(ecosystem_slug) / "documents" / "index.json"

    def get_document_index(self, ecosystem_slug: str) -> DocumentIndex:
        """
        Get the document index for an ecosystem.

        Returns a DocumentIndex with explicit metadata for each document.
        If no index.json exists, generates one by scanning the documents directory.
        """
        # Check cache
        if ecosystem_slug in self._document_indexes:
            return self._document_indexes[ecosystem_slug]

        index_path = self.get_document_index_path(ecosystem_slug)

        if index_path.exists():
            # Load explicit index
            with open(index_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            index = DocumentIndex(**data)
        else:
            # Generate index from filesystem (legacy/compatibility)
            index = self._generate_document_index(ecosystem_slug)

        self._document_indexes[ecosystem_slug] = index
        return index

    def _generate_document_index(self, ecosystem_slug: str) -> DocumentIndex:
        """
        Generate a document index by scanning the documents directory.

        This provides backward compatibility with the current filesystem-based approach.
        """
        docs_path = self.get_ecosystem_path(ecosystem_slug) / "documents"
        if not docs_path.exists():
            return DocumentIndex(documents=[])

        documents = []

        for category_dir in docs_path.iterdir():
            if not category_dir.is_dir():
                continue
            if category_dir.name.startswith("_") or category_dir.name.startswith("."):
                continue

            category = category_dir.name

            for doc_file in category_dir.iterdir():
                if not doc_file.is_file():
                    continue
                if doc_file.suffix not in (".md", ".txt", ".html", ".json"):
                    continue
                if doc_file.name.startswith("."):
                    continue

                # Generate title from filename
                title = self._title_from_filename(doc_file.stem)

                doc_entry = DocumentEntry(
                    filename=doc_file.name,
                    title=title,
                    category=category,
                    rag_enabled=True,
                )
                documents.append(doc_entry)

        return DocumentIndex(
            default_category="documentation",
            default_rag_enabled=True,
            documents=documents,
        )

    @staticmethod
    def _title_from_filename(filename: str) -> str:
        """
        Convert a filename to a human-readable title.

        Examples:
            CORE_SYSTEMS_GUIDE -> Core Systems Guide
            admin_agent_guide -> Admin Agent Guide
            my-document-name -> My Document Name
        """
        # Replace underscores and hyphens with spaces
        title = filename.replace("_", " ").replace("-", " ")
        # Title case
        title = title.title()
        return title

    @staticmethod
    def _iter_visible_yaml_files(base_dir: Path) -> List[Path]:
        """Recursively list non-hidden YAML files under a package directory."""
        if not base_dir.exists() or not base_dir.is_dir():
            return []

        yaml_files: List[Path] = []
        for path in base_dir.rglob("*"):
            if not path.is_file() or path.suffix not in (".yaml", ".yml"):
                continue
            if path.name == "index.yaml":
                continue

            relative_parts = path.relative_to(base_dir).parts
            if any(part.startswith("_") or part.startswith(".") for part in relative_parts):
                continue

            yaml_files.append(path)

        return sorted(yaml_files)

    @staticmethod
    def _relative_posix_path(base_dir: Path, path: Path) -> str:
        """Convert a path under base_dir to a portable relative path string."""
        return path.relative_to(base_dir).as_posix()

    @staticmethod
    def _load_yaml_file(path: Path) -> Optional[Dict[str, Any]]:
        """Load a YAML file and return a mapping when possible."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
            if isinstance(data, dict):
                return data
        except Exception as e:
            logger.warning("Failed to load YAML file %s: %s", path, e)

        return None

    def _generate_agent_index_from_directory(self, ecosystem_slug: str) -> AgentIndex:
        """Generate an agent index by scanning ecosystem agent config files."""
        agents_dir = self.get_ecosystem_path(ecosystem_slug) / "agents"
        if not agents_dir.exists():
            return AgentIndex(agents=[])

        agents: List[AgentEntry] = []
        for i, agent_file in enumerate(self._iter_visible_yaml_files(agents_dir)):
            agent_data = self._load_yaml_file(agent_file)
            if not agent_data:
                continue

            slug = agent_data.get("slug") or agent_file.stem
            agents.append(
                AgentEntry(
                    slug=slug,
                    config_file=self._relative_posix_path(agents_dir, agent_file),
                    enabled=agent_data.get("enabled", True),
                    sort_order=i,
                )
            )

        return AgentIndex(agents=agents)

    def _generate_job_index_from_directory(self, ecosystem_slug: str) -> JobIndex:
        """Generate a job index for an ecosystem.

        Supports two on-disk shapes, in this preference order:

        1. ``ecosystems/{slug}/jobs.yaml`` -- a single file, either a top-
           level list of jobs or a ``{"jobs": [...]}`` mapping. This is the
           canonical seed shape documented in
           ``imports/packages/_templates/ecosystem/schemas/README.md`` and
           the format the ``yaml_importer._import_jobs`` install path
           reads. Used by every per-ecosystem job export.
        2. ``ecosystems/{slug}/jobs/{job}.yaml`` -- one file per job in a
           subdirectory. Useful for hand-authored packages where each job
           is reviewed independently.

        Returns an empty index when neither is present.
        """
        ecosystem_path = self.get_ecosystem_path(ecosystem_slug)

        # Shape 1: jobs.yaml single file.
        jobs_yaml = ecosystem_path / "jobs.yaml"
        if jobs_yaml.exists():
            data = self._load_yaml_file(jobs_yaml)
            entries: List[Dict[str, Any]] = []
            if isinstance(data, list):
                entries = data
            elif isinstance(data, dict):
                value = data.get("jobs")
                if isinstance(value, list):
                    entries = value

            jobs: List[JobEntry] = []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                slug = entry.get("slug")
                if not slug:
                    continue
                jobs.append(
                    JobEntry(
                        slug=slug,
                        display_name=entry.get(
                            "display_name",
                            entry.get("name", self._title_from_filename(slug)),
                        ),
                        description=entry.get("description"),
                        config_file=entry.get("config_file"),
                        enabled=entry.get("enabled", True),
                    )
                )
            return JobIndex(jobs=jobs)

        # Shape 2: jobs/ directory with per-job YAMLs.
        jobs_dir = ecosystem_path / "jobs"
        if not jobs_dir.exists():
            return JobIndex(jobs=[])

        jobs = []
        for job_file in self._iter_visible_yaml_files(jobs_dir):
            job_data = self._load_yaml_file(job_file)
            if not job_data:
                continue

            slug = job_data.get("slug") or job_file.stem
            jobs.append(
                JobEntry(
                    slug=slug,
                    display_name=job_data.get(
                        "display_name",
                        job_data.get("name", self._title_from_filename(slug)),
                    ),
                    description=job_data.get("description"),
                    config_file=self._relative_posix_path(jobs_dir, job_file),
                    enabled=job_data.get("enabled", True),
                )
            )

        return JobIndex(jobs=jobs)

    def _generate_skill_index_from_directory(self) -> SkillIndex:
        """Generate a skill index by scanning the packaged skills directory."""
        skills_dir = self.system_path / "skills"
        if not skills_dir.exists():
            return SkillIndex(skills=[])

        description: Optional[str] = None
        default_visibility = "system"
        index_path = skills_dir / "index.json"
        if index_path.exists():
            try:
                with open(index_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    description = data.get("description")
                    default_visibility = data.get("default_visibility", "system")
            except Exception as e:
                logger.warning("Failed to parse skill index metadata at %s: %s", index_path, e)

        skills: List[SkillEntry] = []
        for skill_file in self._iter_visible_yaml_files(skills_dir):
            skill_data = self._load_yaml_file(skill_file)
            if not skill_data:
                continue

            relative_path = self._relative_posix_path(skills_dir, skill_file)
            category = skill_data.get("category")
            if not category:
                relative = skill_file.relative_to(skills_dir)
                category = relative.parts[0] if len(relative.parts) > 1 else "general"

            skills.append(
                SkillEntry(
                    slug=skill_data.get("slug", skill_file.stem),
                    name=skill_data.get("name", self._title_from_filename(skill_file.stem)),
                    description=skill_data.get("description"),
                    category=category,
                    visibility=skill_data.get("visibility", default_visibility),
                    config_file=relative_path,
                    enabled=skill_data.get("enabled", True),
                    tags=skill_data.get("tags", []),
                )
            )

        return SkillIndex(
            description=description,
            default_visibility=default_visibility,
            skills=skills,
        )

    def _generate_workflow_index_from_directory(self) -> WorkflowIndex:
        """Generate a workflow index by scanning packaged workflow config files."""
        workflows_dir = self.system_path / "workflows"
        if not workflows_dir.exists():
            return WorkflowIndex(workflows=[])

        description: Optional[str] = None
        index_path = workflows_dir / "index.json"
        if index_path.exists():
            try:
                with open(index_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    description = data.get("description")
            except Exception as e:
                logger.warning("Failed to parse workflow index metadata at %s: %s", index_path, e)

        workflows: List[WorkflowEntry] = []
        for workflow_file in self._iter_visible_yaml_files(workflows_dir):
            workflow_data = self._load_yaml_file(workflow_file)
            if not workflow_data:
                continue

            slug = workflow_data.get("slug", workflow_file.stem)
            workflows.append(
                WorkflowEntry(
                    slug=slug,
                    name=workflow_data.get("name", self._title_from_filename(slug)),
                    description=workflow_data.get("description"),
                    config_file=self._relative_posix_path(workflows_dir, workflow_file),
                    is_active=workflow_data.get("is_active", True),
                    is_public=workflow_data.get("is_public", False),
                    schedule_cron=workflow_data.get("schedule_cron"),
                    tags=workflow_data.get("tags", []),
                )
            )

        return WorkflowIndex(description=description, workflows=workflows)

    def _generate_tool_index_from_directory(self) -> ToolIndex:
        """Generate a tool index by scanning packaged MCP server config files."""
        tools_dir = self.system_path / "tools"
        if not tools_dir.exists():
            return ToolIndex(servers=[])

        description: Optional[str] = None
        index_path = tools_dir / "index.json"
        if index_path.exists():
            try:
                with open(index_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    description = data.get("description")
            except Exception as e:
                logger.warning("Failed to parse tool index metadata at %s: %s", index_path, e)

        servers: List[MCPServerEntry] = []
        for server_file in self._iter_visible_yaml_files(tools_dir):
            server_data = self._load_yaml_file(server_file)
            if not server_data:
                continue

            slug = server_data.get("slug", server_file.stem)
            tools = [
                {
                    "name": tool.get("name", ""),
                    "description": tool.get("description"),
                    "required_params": tool.get("required_params", []),
                    "optional_params": tool.get("optional_params", []),
                    "returns": tool.get("returns"),
                }
                for tool in server_data.get("mcp_tools", [])
                if isinstance(tool, dict)
            ]

            servers.append(
                MCPServerEntry(
                    slug=slug,
                    display_name=server_data.get(
                        "display_name",
                        server_data.get("name", self._title_from_filename(slug)),
                    ),
                    description=server_data.get("description"),
                    transport_type=server_data.get("transport_type", "sse"),
                    scope=server_data.get("scope", "platform"),
                    is_official=server_data.get("is_official", False),
                    is_internal=server_data.get("is_internal", False),
                    config_file=self._relative_posix_path(tools_dir, server_file),
                    enabled=server_data.get("enabled", True),
                    required_secrets=server_data.get("required_secrets", []),
                    default_capability_tags=server_data.get("default_capability_tags", []),
                    tools=tools,
                )
            )

        return ToolIndex(description=description, servers=servers)

    def get_document_path(
        self, ecosystem_slug: str, category: str, filename: str
    ) -> Path:
        """Get the full path to a specific document file."""
        return (
            self.get_ecosystem_path(ecosystem_slug) / "documents" / category / filename
        )

    def get_agents_path(self, ecosystem_slug: str) -> Path:
        """Get the path to the agents directory."""
        eco_path = self.get_ecosystem_path(ecosystem_slug)
        return eco_path / "agents"

    def get_agent_index(self, ecosystem_slug: str) -> AgentIndex:
        """
        Get the agent index for an ecosystem.

        Reads packaged agent config files from `agents/`.
        """
        if ecosystem_slug in self._agent_indexes:
            return self._agent_indexes[ecosystem_slug]

        index = self._generate_agent_index_from_directory(ecosystem_slug)
        self._agent_indexes[ecosystem_slug] = index
        return index

    def get_agent_config(
        self, ecosystem_slug: str, config_file: str
    ) -> Optional[Dict[str, Any]]:
        """
        Load an individual agent configuration file.

        Args:
            ecosystem_slug: The ecosystem slug
            config_file: The config filename (e.g., 'admin.yaml')

        Returns:
            Agent configuration dict, or None if file not found
        """
        eco_path = self.get_ecosystem_path(ecosystem_slug)
        agents_dir = eco_path / "agents"
        config_path = agents_dir / config_file

        if not config_path.exists():
            logger.warning(f"Agent config not found: {config_path}")
            return None

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        except Exception as e:
            logger.error(f"Failed to load agent config {config_path}: {e}")
            return None

    def get_jobs_path(self, ecosystem_slug: str) -> Path:
        """Get the path to the jobs directory."""
        eco_path = self.get_ecosystem_path(ecosystem_slug)
        return eco_path / "jobs"

    def get_job_index(self, ecosystem_slug: str) -> JobIndex:
        """Get the job index for an ecosystem."""
        if ecosystem_slug in self._job_indexes:
            return self._job_indexes[ecosystem_slug]

        index = self._generate_job_index_from_directory(ecosystem_slug)
        self._job_indexes[ecosystem_slug] = index
        return index

    def get_system_file_path(self, filename: str) -> Path:
        """Get the path to a system configuration file."""
        return self.system_path / filename

    def get_system_file(self, filename: str) -> Optional[Dict[str, Any]]:
        """
        Load a system configuration file (YAML or JSON).

        Returns None if file doesn't exist.
        """
        filepath = self.get_system_file_path(filename)
        if not filepath.exists():
            return None

        with open(filepath, "r", encoding="utf-8") as f:
            if filepath.suffix == ".json":
                return json.load(f)
            else:
                return yaml.safe_load(f)

    def list_system_files(self) -> List[str]:
        """List all files in the system directory."""
        if not self.system_path.exists():
            return []

        return [f.name for f in self.system_path.iterdir() if f.is_file()]

    # =========================================================================
    # SKILLS
    # =========================================================================

    def get_skill_index_path(self) -> Path:
        """Get the path to the skills index file."""
        return self.system_path / "skills" / "index.json"

    def get_skill_index(self) -> SkillIndex:
        """
        Get the skill index for the package.

        Returns a SkillIndex with entries for each packaged skill.
        """
        if self._skill_index is not None:
            return self._skill_index

        self._skill_index = self._generate_skill_index_from_directory()
        return self._skill_index

    def get_skill_config(self, config_file: str) -> Optional[Dict[str, Any]]:
        """
        Load an individual skill configuration file.

        Args:
            config_file: Path relative to skills directory (e.g., 'coding/commit-changes.yaml')

        Returns:
            Skill configuration dict, or None if not found
        """
        skills_dir = self.system_path / "skills"
        config_path = skills_dir / config_file

        if not config_path.exists():
            logger.warning(f"Skill config not found: {config_path}")
            return None

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        except Exception as e:
            logger.error(f"Failed to load skill config {config_path}: {e}")
            return None

    def get_skills_by_category(self, category: str) -> List[SkillEntry]:
        """Get all skills in a specific category."""
        index = self.get_skill_index()
        return [s for s in index.skills if s.category == category]

    def get_skill_categories(self) -> List[str]:
        """Get list of all skill categories."""
        index = self.get_skill_index()
        return sorted(set(s.category for s in index.skills))

    # =========================================================================
    # WORKFLOWS
    # =========================================================================

    def get_workflow_index_path(self) -> Path:
        """Get the path to the workflows index file."""
        return self.system_path / "workflows" / "index.json"

    def get_workflow_index(self) -> WorkflowIndex:
        """
        Get the workflow index for the package.

        Returns a WorkflowIndex with entries for each packaged workflow.
        """
        if self._workflow_index is not None:
            return self._workflow_index

        self._workflow_index = self._generate_workflow_index_from_directory()
        return self._workflow_index

    def get_workflow_config(self, config_file: str) -> Optional[Dict[str, Any]]:
        """
        Load an individual workflow configuration file.

        Args:
            config_file: Path relative to workflows directory (e.g., 'content/document-processing-pipeline.yaml')

        Returns:
            Workflow configuration dict, or None if not found
        """
        workflows_dir = self.system_path / "workflows"
        config_path = workflows_dir / config_file

        if not config_path.exists():
            logger.warning(f"Workflow config not found: {config_path}")
            return None

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        except Exception as e:
            logger.error(f"Failed to load workflow config {config_path}: {e}")
            return None

    # =========================================================================
    # TOOLS (MCP SERVERS)
    # =========================================================================

    def get_tool_index_path(self) -> Path:
        """Get the path to the tools/MCP server index file."""
        return self.system_path / "tools" / "index.json"

    def get_tool_index(self) -> ToolIndex:
        """
        Get the tool/MCP server index for the package.

        Returns a ToolIndex with entries for each packaged MCP server.
        """
        if self._tool_index is not None:
            return self._tool_index

        self._tool_index = self._generate_tool_index_from_directory()
        return self._tool_index

    def get_tool_config(self, config_file: str) -> Optional[Dict[str, Any]]:
        """
        Load an individual MCP server configuration file.

        Args:
            config_file: Path relative to tools directory (e.g., 'internal/admin.yaml')

        Returns:
            MCP server configuration dict, or None if not found
        """
        tools_dir = self.system_path / "tools"
        config_path = tools_dir / config_file

        if not config_path.exists():
            logger.warning(f"Tool config not found: {config_path}")
            return None

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        except Exception as e:
            logger.error(f"Failed to load tool config {config_path}: {e}")
            return None

    def validate(self) -> List[str]:
        """
        Validate the package structure and return any errors.

        Validates all ecosystems (both manifest-declared and auto-discovered).

        Returns:
            List of validation error messages (empty if valid)
        """
        errors = []

        # Check manifest
        if self._manifest is None:
            errors.append("Package manifest is not loaded")
            return errors

        # Check manifest-declared ecosystems exist (these are required)
        for slug in self.manifest.ecosystems or []:
            eco_path = self.get_ecosystem_path(slug)
            if not eco_path.exists():
                errors.append(f"Declared ecosystem '{slug}' not found at {eco_path}")
                continue

            # Check for ecosystem config
            config_path = self.get_ecosystem_config_path(slug)
            if config_path is None:
                errors.append(
                    f"Ecosystem '{slug}' has no ecosystem.yaml or ecosystem.json"
                )

        # Validate auto-discovered ecosystems (warnings, not errors)
        all_slugs = self.get_ecosystem_slugs()
        for slug in all_slugs:
            if slug in (self.manifest.ecosystems or []):
                continue  # Already validated above
            config_path = self.get_ecosystem_config_path(slug)
            if config_path is None:
                logger.warning(
                    f"Auto-discovered ecosystem '{slug}' has no ecosystem.yaml - skipping"
                )

        # Check system directory if package type requires it
        if self.manifest.package_type == "platform" and not self.system_path.exists():
            # Platform packages typically have a system/ directory but it's not required
            pass  # Just a warning, not an error

        return errors

    def is_valid(self) -> bool:
        """Check if the package is valid."""
        return len(self.validate()) == 0

    def get_stats(self) -> Dict[str, Any]:
        """
        Get statistics about the package contents.

        Useful for display and verification.
        """
        stats = {
            "package_id": self.manifest.package_id,
            "version": self.manifest.version,
            "ecosystems": 0,
            "agents": 0,
            "documents": 0,
            "jobs": 0,
            "skills": 0,
            "workflows": 0,
            "mcp_servers": 0,
        }

        for slug in self.get_ecosystem_slugs():
            stats["ecosystems"] += 1

            agent_index = self.get_agent_index(slug)
            stats["agents"] += len(agent_index.agents)

            doc_index = self.get_document_index(slug)
            stats["documents"] += len(doc_index.documents)

            job_index = self.get_job_index(slug)
            stats["jobs"] += len(job_index.jobs)

        # System-level components
        skill_index = self.get_skill_index()
        stats["skills"] = len(skill_index.skills)

        workflow_index = self.get_workflow_index()
        stats["workflows"] = len(workflow_index.workflows)

        tool_index = self.get_tool_index()
        stats["mcp_servers"] = len(tool_index.servers)

        return stats

    def __repr__(self) -> str:
        if self._manifest:
            return f"<PackageReader({self.manifest.package_id} v{self.manifest.version})>"
        return f"<PackageReader({self.package_path})>"


def find_packages(packages_dir: Union[str, Path]) -> List[PackageReader]:
    """
    Find and load all valid packages in a directory.

    Args:
        packages_dir: Directory containing package directories

    Returns:
        List of PackageReader instances for valid packages
    """
    packages_path = Path(packages_dir)
    if not packages_path.exists():
        return []

    readers = []
    for subdir in packages_path.iterdir():
        if not subdir.is_dir():
            continue
        if subdir.name.startswith("_") or subdir.name.startswith("."):
            continue

        manifest_path = subdir / PackageReader.MANIFEST_FILENAME
        if manifest_path.exists():
            try:
                reader = PackageReader(subdir)
                readers.append(reader)
            except PackageValidationError as e:
                logger.warning(f"Skipping invalid package at {subdir}: {e}")

    return readers


# =============================================================================
# AGENT PACKAGE READER
# =============================================================================


class AgentPackageReader:
    """
    Reads and validates standalone agent packages.

    Agent packages contain a single agent definition that can be installed
    into any ecosystem, enabling granular agent management and reuse.
    """

    MANIFEST_FILENAME = "manifest.json"
    AGENT_CONFIG_FILENAME = "agent.yaml"
    DOCUMENTS_DIR = "documents"
    SKILLS_DIR = "skills"
    FILES_DIR = "files"

    def __init__(self, package_path: Union[str, Path]):
        """
        Initialize the AgentPackageReader.

        Args:
            package_path: Path to the agent package root directory

        Raises:
            PackageValidationError: If the package is invalid
        """
        self.package_path = Path(package_path)
        self._manifest: Optional[AgentPackageManifest] = None
        self._agent_config: Optional[Dict[str, Any]] = None
        self._document_index: Optional[DocumentIndex] = None
        self._skill_index: Optional[SkillIndex] = None

        # Validate and load manifest on init
        self._load_manifest()

    def _load_manifest(self) -> None:
        """Load and validate the agent package manifest."""
        manifest_path = self.package_path / self.MANIFEST_FILENAME

        if not manifest_path.exists():
            raise PackageValidationError(
                f"Agent package manifest not found at {manifest_path}"
            )

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Verify it's an agent package
            if data.get("package_type") != "agent":
                raise PackageValidationError(
                    f"Not an agent package (type: {data.get('package_type')})"
                )

            self._manifest = AgentPackageManifest(**data)
            logger.info(
                f"Loaded agent package: {self._manifest.display_name} v{self._manifest.version}"
            )
        except json.JSONDecodeError as e:
            raise PackageValidationError(f"Invalid JSON in manifest: {e}")
        except Exception as e:
            raise PackageValidationError(f"Failed to parse agent manifest: {e}")

    @property
    def manifest(self) -> AgentPackageManifest:
        """Get the agent package manifest."""
        if self._manifest is None:
            raise PackageValidationError("Manifest not loaded")
        return self._manifest

    @property
    def package_id(self) -> str:
        """Get the package ID."""
        return self.manifest.package_id

    @property
    def agent_slug(self) -> str:
        """Get the agent slug."""
        return self.manifest.agent_slug

    def get_agent_config_path(self) -> Path:
        """Get the path to the agent configuration file."""
        return self.package_path / self.AGENT_CONFIG_FILENAME

    def get_agent_config(self) -> Dict[str, Any]:
        """
        Load the agent configuration from YAML.

        Returns:
            Agent configuration dict
        """
        if self._agent_config is not None:
            return self._agent_config

        config_path = self.get_agent_config_path()

        if not config_path.exists():
            raise PackageValidationError(
                f"Agent config not found at {config_path}"
            )

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                self._agent_config = yaml.safe_load(f)
            return self._agent_config
        except Exception as e:
            raise PackageValidationError(f"Failed to load agent config: {e}")

    @property
    def documents_path(self) -> Path:
        """Get the path to the documents directory."""
        return self.package_path / self.DOCUMENTS_DIR

    @property
    def skills_path(self) -> Path:
        """Get the path to the skills directory."""
        return self.package_path / self.SKILLS_DIR

    @property
    def files_path(self) -> Path:
        """Get the path to the package-local files directory."""
        return self.package_path / self.FILES_DIR

    def get_document_index(self) -> Optional[DocumentIndex]:
        """
        Get the document index for bundled agent documents.

        Returns:
            DocumentIndex if documents are included, None otherwise
        """
        if not self.manifest.includes_documents:
            return None

        if self._document_index is not None:
            return self._document_index

        index_path = self.documents_path / "index.json"

        if index_path.exists():
            with open(index_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._document_index = DocumentIndex(**data)
        else:
            self._document_index = DocumentIndex(documents=[])

        return self._document_index

    def get_skill_index(self) -> Optional[SkillIndex]:
        """
        Get the skill index for bundled agent skills.

        Returns:
            SkillIndex if skills are included, None otherwise
        """
        if not self.manifest.includes_skills:
            return None

        if self._skill_index is not None:
            return self._skill_index

        index_path = self.skills_path / "index.json"

        if index_path.exists():
            with open(index_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._skill_index = SkillIndex(**data)
        else:
            self._skill_index = SkillIndex(skills=[])

        return self._skill_index

    def validate(self) -> List[str]:
        """
        Validate the agent package structure.

        Returns:
            List of validation error messages (empty if valid)
        """
        errors = []

        # Check manifest
        if self._manifest is None:
            errors.append("Package manifest is not loaded")
            return errors

        # Check agent config exists
        config_path = self.get_agent_config_path()
        if not config_path.exists():
            errors.append(f"Agent config not found at {config_path}")

        # Validate agent config if exists
        if config_path.exists():
            try:
                config = self.get_agent_config()
                # Check required fields
                required_fields = ["name", "slug", "persona", "instructions"]
                for field in required_fields:
                    if field not in config:
                        errors.append(f"Agent config missing required field: {field}")

                voice_profile = config.get("voice_profile")
                if voice_profile is None and isinstance(config.get("settings"), dict):
                    voice_profile = config["settings"].get("voice_profile")
                if voice_profile is not None:
                    try:
                        from modules.agents.voice_profile import normalize_voice_profile
                        normalize_voice_profile(voice_profile)
                    except Exception as e:
                        errors.append(f"Agent config invalid voice_profile: {e}")
            except Exception as e:
                errors.append(f"Failed to parse agent config: {e}")

        # Check bundled documents if declared
        if self.manifest.includes_documents:
            if not self.documents_path.exists():
                errors.append(
                    f"Package declares includes_documents but {self.DOCUMENTS_DIR}/ not found"
                )

        # Check bundled skills if declared
        if self.manifest.includes_skills:
            if not self.skills_path.exists():
                errors.append(
                    f"Package declares includes_skills but {self.SKILLS_DIR}/ not found"
                )

        # Check bundled files if declared
        if getattr(self.manifest, "includes_files", False):
            if not self.files_path.exists():
                errors.append(
                    f"Package declares includes_files but {self.FILES_DIR}/ not found"
                )

        return errors

    def is_valid(self) -> bool:
        """Check if the package is valid."""
        return len(self.validate()) == 0

    def get_install_config(self, target_ecosystem: Optional[str] = None) -> Dict[str, Any]:
        """
        Get the agent configuration prepared for installation.

        Merges manifest settings with agent config for installation into
        the specified ecosystem.

        Args:
            target_ecosystem: Ecosystem to install into (uses manifest default if None)

        Returns:
            Agent configuration dict ready for database insertion
        """
        config = self.get_agent_config().copy()

        # Normalize top-level voice_profile into settings.voice_profile so
        # runtime, MCP, REST, and exports share one canonical storage location.
        if "voice_profile" in config:
            from modules.agents.voice_profile import normalize_voice_profile
            settings = config.get("settings") if isinstance(config.get("settings"), dict) else {}
            normalized_profile = normalize_voice_profile(config.pop("voice_profile"))
            if normalized_profile:
                settings = {**settings, "voice_profile": normalized_profile}
            config["settings"] = settings

        # Normalize a top-level email_inbox: block into settings.email_inbox as
        # a canonical intent, same as voice_profile. The binding itself is
        # provisioned by reconcile_agent_inboxes once a provider exists.
        if "email_inbox" in config:
            from modules.agents.email_inbox_intent import normalize_email_inbox_intent
            settings = config.get("settings") if isinstance(config.get("settings"), dict) else {}
            intent = normalize_email_inbox_intent(config.pop("email_inbox"))
            if intent:
                settings = {**settings, "email_inbox": intent}
            config["settings"] = settings

        # Override ecosystem if specified
        ecosystem = target_ecosystem or self.manifest.target_ecosystem
        if ecosystem:
            config["ecosystem_name"] = ecosystem

        # Set email based on ecosystem
        if not config.get("email"):
            config["email"] = f"{self.agent_slug}@{ecosystem}.system"

        # Set system agent flag from manifest
        if self.manifest.is_platform_agent:
            config["is_platform_agent"] = True

        # Apply provider/model from manifest if not in config
        if not config.get("provider") and self.manifest.default_provider:
            config["provider"] = self.manifest.default_provider
        if not config.get("model") and self.manifest.default_model:
            config["model"] = self.manifest.default_model

        return config

    def __repr__(self) -> str:
        if self._manifest:
            return f"<AgentPackageReader({self.manifest.package_id} v{self.manifest.version})>"
        return f"<AgentPackageReader({self.package_path})>"


def find_agent_packages(agents_dir: Union[str, Path]) -> List[AgentPackageReader]:
    """
    Find and load all valid agent packages in a directory.

    Args:
        agents_dir: Directory containing agent package directories

    Returns:
        List of AgentPackageReader instances for valid packages
    """
    agents_path = Path(agents_dir)
    if not agents_path.exists():
        return []

    readers = []
    for subdir in agents_path.iterdir():
        if not subdir.is_dir():
            continue
        if subdir.name.startswith("_") or subdir.name.startswith("."):
            continue

        manifest_path = subdir / AgentPackageReader.MANIFEST_FILENAME
        if manifest_path.exists():
            try:
                # Check if it's an agent package
                with open(manifest_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("package_type") == "agent":
                    reader = AgentPackageReader(subdir)
                    readers.append(reader)
            except (json.JSONDecodeError, PackageValidationError) as e:
                logger.warning(f"Skipping invalid agent package at {subdir}: {e}")

    return readers


# =============================================================================
# JOB PACKAGE READER
# =============================================================================


class OperatingModePackageReader:
    """
    Reads and validates standalone operating-mode packages.

    Operating-mode packages contain a single OperatingMode definition (an agent
    posture) that can be installed into any ecosystem. Mirrors JobPackageReader.
    """

    MANIFEST_FILENAME = "manifest.json"
    MODE_CONFIG_FILENAME = "operating_mode.yaml"

    def __init__(self, package_path: Union[str, Path]):
        self.package_path = Path(package_path)
        self._manifest: Optional[OperatingModePackageManifest] = None
        self._mode_config: Optional[Dict[str, Any]] = None
        self._load_manifest()

    def _load_manifest(self) -> None:
        """Load and validate the operating-mode package manifest."""
        manifest_path = self.package_path / self.MANIFEST_FILENAME
        if not manifest_path.exists():
            raise PackageValidationError(
                f"Operating-mode package manifest not found at {manifest_path}"
            )
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("package_type") != "operating_mode":
                raise PackageValidationError(
                    f"Not an operating-mode package (type: {data.get('package_type')})"
                )
            self._manifest = OperatingModePackageManifest(**data)
            logger.info(
                f"Loaded operating-mode package: {self._manifest.display_name} "
                f"v{self._manifest.version}"
            )
        except json.JSONDecodeError as e:
            raise PackageValidationError(f"Invalid JSON in manifest: {e}")
        except Exception as e:
            raise PackageValidationError(f"Failed to parse operating-mode manifest: {e}")

    @property
    def manifest(self) -> OperatingModePackageManifest:
        if self._manifest is None:
            raise PackageValidationError("Manifest not loaded")
        return self._manifest

    @property
    def package_id(self) -> str:
        return self.manifest.package_id

    @property
    def mode_slug(self) -> str:
        return self.manifest.mode_slug

    def get_mode_config_path(self) -> Path:
        return self.package_path / self.MODE_CONFIG_FILENAME

    def get_mode_config(self) -> Dict[str, Any]:
        """Load the operating-mode configuration from YAML."""
        if self._mode_config is not None:
            return self._mode_config
        config_path = self.get_mode_config_path()
        if not config_path.exists():
            raise PackageValidationError(
                f"Operating-mode config not found at {config_path}"
            )
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                self._mode_config = yaml.safe_load(f)
            return self._mode_config
        except Exception as e:
            raise PackageValidationError(f"Failed to load operating-mode config: {e}")

    def get_tool_policy(self) -> Dict[str, Any]:
        return self.get_mode_config().get("tool_policy", {})

    def get_capability_policy(self) -> Dict[str, Any]:
        return self.get_mode_config().get("capability_policy", {})

    def get_job_policy(self) -> Dict[str, Any]:
        return self.get_mode_config().get("job_policy", {})

    def get_workflow_policy(self) -> Dict[str, Any]:
        return self.get_mode_config().get("workflow_policy", {})

    def get_skill_slugs(self) -> List[str]:
        return self.get_mode_config().get("skill_slugs", [])

    def validate(self) -> List[str]:
        """Validate the operating-mode package structure."""
        errors: List[str] = []
        if self._manifest is None:
            errors.append("Package manifest is not loaded")
            return errors

        config_path = self.get_mode_config_path()
        if not config_path.exists():
            errors.append(f"Operating-mode config not found at {config_path}")

        if config_path.exists():
            try:
                config = self.get_mode_config()
                for field in ("slug", "display_name"):
                    if field not in config:
                        errors.append(
                            f"Operating-mode config missing required field: {field}"
                        )
                for policy_name in (
                    "tool_policy", "capability_policy", "job_policy", "workflow_policy",
                ):
                    policy = config.get(policy_name)
                    if policy is not None and not isinstance(policy, dict):
                        errors.append(
                            f"Operating-mode config field '{policy_name}' must be a mapping"
                        )
                enforcement = config.get("enforcement")
                if enforcement is not None and enforcement not in ("strict", "advisory"):
                    errors.append(
                        "Operating-mode config field 'enforcement' must be "
                        "'strict' or 'advisory'"
                    )
                skill_slugs = config.get("skill_slugs")
                if skill_slugs is not None and not isinstance(skill_slugs, list):
                    errors.append(
                        "Operating-mode config field 'skill_slugs' must be a list"
                    )
            except Exception as e:
                errors.append(f"Failed to parse operating-mode config: {e}")

        return errors

    def is_valid(self) -> bool:
        """Check if the package is valid."""
        return len(self.validate()) == 0

    def __repr__(self) -> str:
        if self._manifest:
            return (
                f"<OperatingModePackageReader({self.manifest.package_id} "
                f"v{self.manifest.version})>"
            )
        return f"<OperatingModePackageReader({self.package_path})>"


class PluginPackageReader:
    """
    Reads and validates standalone tenant plugin packages.

    Plugin packages bundle tenant-authored runnable code (well-scoped files)
    plus a manifest declaring entry points, requested capabilities, an egress
    allowlist, and resource limits. Phase 1 handles ingestion + audit only;
    execution (Phase 2) runs in the E2B/Firecracker sandbox. Mirrors
    OperatingModePackageReader. See docs/plans/TENANT_PLUGIN_SYSTEM.md.
    """

    MANIFEST_FILENAME = "manifest.json"

    def __init__(self, package_path: Union[str, Path]):
        self.package_path = Path(package_path)
        self._manifest: Optional[PluginPackageManifest] = None
        self._load_manifest()

    def _load_manifest(self) -> None:
        """Load and validate the plugin package manifest."""
        manifest_path = self.package_path / self.MANIFEST_FILENAME
        if not manifest_path.exists():
            raise PackageValidationError(
                f"Plugin package manifest not found at {manifest_path}"
            )
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("package_type") != "plugin":
                raise PackageValidationError(
                    f"Not a plugin package (type: {data.get('package_type')})"
                )
            self._manifest = PluginPackageManifest(**data)
            logger.info(
                f"Loaded plugin package: {self._manifest.display_name} "
                f"v{self._manifest.version}"
            )
        except json.JSONDecodeError as e:
            raise PackageValidationError(f"Invalid JSON in manifest: {e}")
        except Exception as e:
            raise PackageValidationError(f"Failed to parse plugin manifest: {e}")

    @property
    def manifest(self) -> PluginPackageManifest:
        if self._manifest is None:
            raise PackageValidationError("Manifest not loaded")
        return self._manifest

    @property
    def package_id(self) -> str:
        return self.manifest.package_id

    @property
    def plugin_slug(self) -> str:
        return self.manifest.plugin_slug

    def get_source_paths(self) -> List[Path]:
        """Absolute paths to the plugin's declared source files (existing only)."""
        return [
            self.package_path / rel
            for rel in self.manifest.source_files
            if (self.package_path / rel).exists()
        ]

    def read_source(self) -> Dict[str, str]:
        """Return ``{relative_path: source_text}`` for every declared source file.

        The code-analysis layer (analyzer) consumes this to AST-scan the plugin.
        """
        out: Dict[str, str] = {}
        for rel in self.manifest.source_files:
            p = self.package_path / rel
            if p.exists():
                try:
                    out[rel] = p.read_text(encoding="utf-8")
                except Exception as e:  # pragma: no cover - defensive
                    logger.warning(f"Could not read plugin source {p}: {e}")
        return out

    def validate(self) -> List[str]:
        """Validate the plugin package structure (structural layer 1)."""
        errors: List[str] = []
        if self._manifest is None:
            errors.append("Package manifest is not loaded")
            return errors

        m = self._manifest
        if not m.plugin_slug:
            errors.append("Plugin manifest missing required field: plugin_slug")
        if not m.entry_points:
            errors.append("Plugin manifest declares no entry_points")
        if not m.source_files:
            errors.append("Plugin manifest declares no source_files")

        # Declared source files must exist and must not escape the package root.
        for rel in m.source_files:
            if Path(rel).is_absolute() or ".." in Path(rel).parts:
                errors.append(f"source_files entry escapes the package root: {rel}")
            elif not (self.package_path / rel).exists():
                errors.append(f"Declared source file not found: {rel}")

        # Entry-point names must be present and unique.
        seen: set = set()
        for ep in m.entry_points:
            if not ep.name:
                errors.append("An entry_point is missing 'name'")
                continue
            if ep.name in seen:
                errors.append(f"Duplicate entry_point name: {ep.name}")
            seen.add(ep.name)

        return errors

    def is_valid(self) -> bool:
        """Check if the package is valid."""
        return len(self.validate()) == 0

    def __repr__(self) -> str:
        if self._manifest:
            return (
                f"<PluginPackageReader({self.manifest.package_id} "
                f"v{self.manifest.version})>"
            )
        return f"<PluginPackageReader({self.package_path})>"


def find_plugin_packages(plugins_dir: Union[str, Path]) -> List[PluginPackageReader]:
    """
    Find and load all valid plugin packages in a directory.

    Args:
        plugins_dir: Directory containing plugin package directories

    Returns:
        List of PluginPackageReader instances for valid packages
    """
    plugins_path = Path(plugins_dir)
    if not plugins_path.exists():
        return []

    readers: List[PluginPackageReader] = []
    for subdir in plugins_path.iterdir():
        if not subdir.is_dir():
            continue
        if subdir.name.startswith("_") or subdir.name.startswith("."):
            continue

        manifest_path = subdir / PluginPackageReader.MANIFEST_FILENAME
        if manifest_path.exists():
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("package_type") == "plugin":
                    readers.append(PluginPackageReader(subdir))
            except (json.JSONDecodeError, PackageValidationError) as e:
                logger.warning(f"Skipping invalid plugin package at {subdir}: {e}")

    return readers


class JobPackageReader:
    """
    Reads and validates standalone job packages.

    Job packages contain a single job definition that can be installed
    into any ecosystem, enabling granular job management and reuse.
    """

    MANIFEST_FILENAME = "manifest.json"
    JOB_CONFIG_FILENAME = "job.yaml"

    def __init__(self, package_path: Union[str, Path]):
        """
        Initialize the JobPackageReader.

        Args:
            package_path: Path to the job package root directory

        Raises:
            PackageValidationError: If the package is invalid
        """
        self.package_path = Path(package_path)
        self._manifest: Optional[JobPackageManifest] = None
        self._job_config: Optional[Dict[str, Any]] = None

        # Validate and load manifest on init
        self._load_manifest()

    def _load_manifest(self) -> None:
        """Load and validate the job package manifest."""
        manifest_path = self.package_path / self.MANIFEST_FILENAME

        if not manifest_path.exists():
            raise PackageValidationError(
                f"Job package manifest not found at {manifest_path}"
            )

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Verify it's a job package
            if data.get("package_type") != "job":
                raise PackageValidationError(
                    f"Not a job package (type: {data.get('package_type')})"
                )

            self._manifest = JobPackageManifest(**data)
            logger.info(
                f"Loaded job package: {self._manifest.display_name} v{self._manifest.version}"
            )
        except json.JSONDecodeError as e:
            raise PackageValidationError(f"Invalid JSON in manifest: {e}")
        except Exception as e:
            raise PackageValidationError(f"Failed to parse job manifest: {e}")

    @property
    def manifest(self) -> JobPackageManifest:
        """Get the job package manifest."""
        if self._manifest is None:
            raise PackageValidationError("Manifest not loaded")
        return self._manifest

    @property
    def package_id(self) -> str:
        """Get the package ID."""
        return self.manifest.package_id

    @property
    def job_slug(self) -> str:
        """Get the job slug."""
        return self.manifest.job_slug

    def get_job_config_path(self) -> Path:
        """Get the path to the job configuration file."""
        return self.package_path / self.JOB_CONFIG_FILENAME

    def get_job_config(self) -> Dict[str, Any]:
        """
        Load the job configuration from YAML.

        Returns:
            Job configuration dict
        """
        if self._job_config is not None:
            return self._job_config

        config_path = self.get_job_config_path()

        if not config_path.exists():
            raise PackageValidationError(
                f"Job config not found at {config_path}"
            )

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                self._job_config = yaml.safe_load(f)
            return self._job_config
        except Exception as e:
            raise PackageValidationError(f"Failed to load job config: {e}")

    def get_seed_installs(self) -> List[str]:
        """Get ecosystems where this job should be installed."""
        config = self.get_job_config()
        return config.get("seed_installs", [])

    def get_seed_assignments(self) -> List[Dict[str, str]]:
        """Get agent assignments for this job."""
        config = self.get_job_config()
        return config.get("seed_assignments", [])

    def get_scheduled_tasks(self) -> List[Dict[str, Any]]:
        """Get scheduled tasks for this job."""
        config = self.get_job_config()
        return config.get("scheduled_tasks", [])

    def get_mcp_requirements(self) -> Dict[str, Any]:
        """Get MCP server requirements for this job."""
        config = self.get_job_config()
        return config.get("mcp_requirements", {})

    def get_job_contract(self) -> Dict[str, Any]:
        """Get job-level contract defaults (required_tools, outcome_contract, blocker_policy, model_tier)."""
        config = self.get_job_config()
        return config.get("job_contract", {})

    def get_tool_policy(self) -> Dict[str, Any]:
        """Get tool access policy for this job."""
        config = self.get_job_config()
        return config.get("tool_policy", {})

    def get_workflow_policy(self) -> Optional[Dict[str, Any]]:
        """Get workflow access policy for this job."""
        config = self.get_job_config()
        return config.get("workflow_policy")

    def validate(self) -> List[str]:
        """
        Validate the job package structure.

        Returns:
            List of validation error messages (empty if valid)
        """
        errors = []

        # Check manifest
        if self._manifest is None:
            errors.append("Package manifest is not loaded")
            return errors

        # Check job config exists
        config_path = self.get_job_config_path()
        if not config_path.exists():
            errors.append(f"Job config not found at {config_path}")

        # Validate job config if exists
        if config_path.exists():
            try:
                config = self.get_job_config()
                # Check required fields
                required_fields = ["slug", "display_name"]
                for field in required_fields:
                    if field not in config:
                        errors.append(f"Job config missing required field: {field}")

                collect_job_reference_surface(config)

                tool_policy = config.get("tool_policy") or {}
                workflow_policy = config.get("workflow_policy") or {}
                for policy_name, policy in (
                    ("tool_policy", tool_policy),
                    ("workflow_policy", workflow_policy),
                ):
                    if policy and not isinstance(policy, dict):
                        errors.append(f"Job config field '{policy_name}' must be a mapping")
                        continue
                    for list_field in ("always_include", "always_exclude"):
                        value = (policy or {}).get(list_field)
                        if value is not None and not isinstance(value, list):
                            errors.append(f"Job config field '{policy_name}.{list_field}' must be a list")

                mcp_requirements = config.get("mcp_requirements") or {}
                requirements = mcp_requirements.get("requirements") or []
                if requirements and not isinstance(requirements, list):
                    errors.append("Job config field 'mcp_requirements.requirements' must be a list")
                elif isinstance(requirements, list):
                    for index, requirement in enumerate(requirements):
                        if not isinstance(requirement, dict):
                            errors.append(f"Job config field 'mcp_requirements.requirements[{index}]' must be a mapping")
                            continue
                        for field_name in ("allowedTools", "deniedTools"):
                            value = requirement.get(field_name)
                            if value is not None and not isinstance(value, list):
                                errors.append(
                                    f"Job config field 'mcp_requirements.requirements[{index}].{field_name}' must be a list"
                                )

                # Temporary-schedule bounds: `until` / `expires_at` must parse
                # as ISO-8601 and `max_runs` must be a positive integer. These
                # are enforced at runtime in modules/jobs/scheduling.py
                # (_schedule_retirement_reason), which auto-retires the schedule.
                scheduled_tasks = config.get("scheduled_tasks") or []
                if scheduled_tasks and not isinstance(scheduled_tasks, list):
                    errors.append("Job config field 'scheduled_tasks' must be a list")
                elif isinstance(scheduled_tasks, list):
                    for index, task in enumerate(scheduled_tasks):
                        if not isinstance(task, dict):
                            continue
                        cadence = task.get("cadence")
                        if cadence is None:
                            continue
                        if not isinstance(cadence, dict):
                            errors.append(
                                f"Job config field 'scheduled_tasks[{index}].cadence' must be a mapping"
                            )
                            continue
                        key = task.get("key", index)
                        for date_field in ("until", "expires_at"):
                            raw = cadence.get(date_field)
                            if raw is None:
                                continue
                            if not isinstance(raw, str):
                                errors.append(
                                    f"Job config scheduled_task '{key}' cadence.{date_field} must be an ISO-8601 string"
                                )
                                continue
                            try:
                                datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
                            except ValueError:
                                errors.append(
                                    f"Job config scheduled_task '{key}' cadence.{date_field} is not a valid ISO-8601 timestamp: {raw}"
                                )
                        max_runs = cadence.get("max_runs")
                        if max_runs is not None:
                            try:
                                if int(max_runs) <= 0:
                                    errors.append(
                                        f"Job config scheduled_task '{key}' cadence.max_runs must be a positive integer"
                                    )
                            except (TypeError, ValueError):
                                errors.append(
                                    f"Job config scheduled_task '{key}' cadence.max_runs must be a positive integer: {max_runs}"
                                )
            except Exception as e:
                errors.append(f"Failed to parse job config: {e}")

        return errors

    def is_valid(self) -> bool:
        """Check if the package is valid."""
        return len(self.validate()) == 0

    def get_install_config(self, target_ecosystems: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        Get the job configuration prepared for installation.

        Args:
            target_ecosystems: Ecosystems to install into (uses seed_installs if None)

        Returns:
            Job configuration dict ready for database insertion
        """
        config = self.get_job_config().copy()

        # Override seed_installs if specified
        if target_ecosystems:
            config["seed_installs"] = target_ecosystems

        return config

    def __repr__(self) -> str:
        if self._manifest:
            return f"<JobPackageReader({self.manifest.package_id} v{self.manifest.version})>"
        return f"<JobPackageReader({self.package_path})>"


def find_operating_mode_packages(
    modes_dir: Union[str, Path]
) -> List["OperatingModePackageReader"]:
    """
    Find and load all valid operating-mode packages in a directory.

    Args:
        modes_dir: Directory containing operating-mode package directories

    Returns:
        List of OperatingModePackageReader instances for valid packages
    """
    modes_path = Path(modes_dir)
    if not modes_path.exists():
        return []

    readers: List[OperatingModePackageReader] = []
    for subdir in modes_path.iterdir():
        if not subdir.is_dir():
            continue
        if subdir.name.startswith("_") or subdir.name.startswith("."):
            continue
        manifest_path = subdir / OperatingModePackageReader.MANIFEST_FILENAME
        if manifest_path.exists():
            try:
                readers.append(OperatingModePackageReader(str(subdir)))
            except PackageValidationError as e:
                logger.warning(
                    f"Skipping invalid operating-mode package {subdir.name}: {e}"
                )
    return readers


def find_job_packages(jobs_dir: Union[str, Path]) -> List[JobPackageReader]:
    """
    Find and load all valid job packages in a directory.

    Args:
        jobs_dir: Directory containing job package directories

    Returns:
        List of JobPackageReader instances for valid packages
    """
    jobs_path = Path(jobs_dir)
    if not jobs_path.exists():
        return []

    readers = []
    for subdir in jobs_path.iterdir():
        if not subdir.is_dir():
            continue
        if subdir.name.startswith("_") or subdir.name.startswith("."):
            continue

        manifest_path = subdir / JobPackageReader.MANIFEST_FILENAME
        if manifest_path.exists():
            try:
                # Check if it's a job package
                with open(manifest_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("package_type") == "job":
                    reader = JobPackageReader(subdir)
                    readers.append(reader)
            except (json.JSONDecodeError, PackageValidationError) as e:
                logger.warning(f"Skipping invalid job package at {subdir}: {e}")

    return readers


# =============================================================================
# MCP SERVER PACKAGE READER
# =============================================================================


class MCPServerPackageReader:
    """
    Reads and validates standalone MCP server packages.

    MCP server packages contain a single server definition that can be installed
    per ecosystem, enabling modular server management and third-party integrations.
    """

    MANIFEST_FILENAME = "manifest.json"
    SERVER_CONFIG_FILENAME = "server.yaml"
    TOOLS_DIR = "tools"

    def __init__(self, package_path: Union[str, Path]):
        """
        Initialize the MCPServerPackageReader.

        Args:
            package_path: Path to the MCP server package root directory

        Raises:
            PackageValidationError: If the package is invalid
        """
        self.package_path = Path(package_path)
        self._manifest: Optional[MCPServerPackageManifest] = None
        self._server_config: Optional[Dict[str, Any]] = None
        self._tool_capabilities: Optional[Dict[str, Any]] = None

        # Validate and load manifest on init
        self._load_manifest()

    def _load_manifest(self) -> None:
        """Load and validate the MCP server package manifest."""
        manifest_path = self.package_path / self.MANIFEST_FILENAME

        if not manifest_path.exists():
            raise PackageValidationError(
                f"MCP server package manifest not found at {manifest_path}"
            )

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Verify it's an MCP server package
            if data.get("package_type") != "mcp_server":
                raise PackageValidationError(
                    f"Not an MCP server package (type: {data.get('package_type')})"
                )

            self._manifest = MCPServerPackageManifest(**data)
            logger.info(
                f"Loaded MCP server package: {self._manifest.display_name} v{self._manifest.version}"
            )
        except json.JSONDecodeError as e:
            raise PackageValidationError(f"Invalid JSON in manifest: {e}")
        except Exception as e:
            raise PackageValidationError(f"Failed to parse MCP server manifest: {e}")

    @property
    def manifest(self) -> MCPServerPackageManifest:
        """Get the MCP server package manifest."""
        if self._manifest is None:
            raise PackageValidationError("Manifest not loaded")
        return self._manifest

    @property
    def package_id(self) -> str:
        """Get the package ID."""
        return self.manifest.package_id

    @property
    def server_name(self) -> str:
        """Get the server name."""
        return self.manifest.server_name

    def get_server_config_path(self) -> Path:
        """Get the path to the server configuration file."""
        return self.package_path / self.SERVER_CONFIG_FILENAME

    def get_server_config(self) -> Dict[str, Any]:
        """
        Load the server configuration from YAML.

        Returns:
            Server configuration dict
        """
        if self._server_config is not None:
            return self._server_config

        config_path = self.get_server_config_path()

        if not config_path.exists():
            raise PackageValidationError(
                f"Server config not found at {config_path}"
            )

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                self._server_config = yaml.safe_load(f)
            return self._server_config
        except Exception as e:
            raise PackageValidationError(f"Failed to load server config: {e}")

    @property
    def tools_path(self) -> Path:
        """Get the path to the tools directory."""
        return self.package_path / self.TOOLS_DIR

    def get_tool_capabilities_path(self) -> Path:
        """Get the path to the tool capabilities mapping file."""
        return self.tools_path / "tool_capabilities.yaml"

    def get_tool_schemas_path(self) -> Path:
        """Get the path to the tool schemas file."""
        return self.tools_path / "tool_schemas.json"

    def get_tool_capabilities(self) -> Optional[Dict[str, Any]]:
        """
        Load the tool capability mappings.

        Returns:
            Tool capabilities mapping or None if not present
        """
        if self._tool_capabilities is not None:
            return self._tool_capabilities

        caps_path = self.get_tool_capabilities_path()
        if not caps_path.exists():
            return None

        try:
            with open(caps_path, "r", encoding="utf-8") as f:
                self._tool_capabilities = yaml.safe_load(f)
            return self._tool_capabilities
        except Exception as e:
            logger.warning(f"Failed to load tool capabilities: {e}")
            return None

    def get_tool_schemas(self) -> Optional[Dict[str, Any]]:
        """
        Load the tool JSON schemas.

        Returns:
            Tool schemas or None if not present
        """
        schemas_path = self.get_tool_schemas_path()
        if not schemas_path.exists():
            return None

        try:
            with open(schemas_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to load tool schemas: {e}")
            return None

    def get_provided_capabilities(self) -> List[str]:
        """Get the list of capabilities provided by this server."""
        return self.manifest.provides_capabilities

    def get_required_secrets(self) -> List[str]:
        """Get secrets required for this server to function."""
        return self.manifest.required_secrets

    def validate(self) -> List[str]:
        """
        Validate the MCP server package structure.

        Returns:
            List of validation error messages (empty if valid)
        """
        errors = []

        # Check manifest
        if self._manifest is None:
            errors.append("Package manifest is not loaded")
            return errors

        # Check server config exists
        config_path = self.get_server_config_path()
        if not config_path.exists():
            errors.append(f"Server config not found at {config_path}")

        # Validate server config if exists
        if config_path.exists():
            try:
                config = self.get_server_config()
                # Check required fields
                required_fields = ["display_name", "transport_type"]
                for field in required_fields:
                    if field not in config:
                        errors.append(f"Server config missing required field: {field}")
            except Exception as e:
                errors.append(f"Failed to parse server config: {e}")

        return errors

    def is_valid(self) -> bool:
        """Check if the package is valid."""
        return len(self.validate()) == 0

    def get_install_config(self) -> Dict[str, Any]:
        """
        Get the server configuration prepared for installation.

        Returns:
            Server configuration dict ready for database insertion
        """
        config = self.get_server_config().copy()

        # Merge manifest data
        config["server_name"] = self.manifest.server_name
        config["scope"] = self.manifest.scope
        config["is_internal"] = self.manifest.is_internal
        config["is_official"] = self.manifest.is_official
        config["provides_capabilities"] = self.manifest.provides_capabilities
        config["required_secrets"] = self.manifest.required_secrets
        config["package_version"] = self.manifest.version

        # Mirror structured required_secrets into capability_metadata.secret_details
        # so downstream seeders that resolve actual secret values (notably
        # `_seed_external_docker_mcp_instances` in modules/seed_mcp_instances.py)
        # can read the manifest's full per-secret metadata (env_var,
        # acquisition_method, description) rather than just the key names.
        #
        # Without this mirror, _seed_external_docker_mcp_instances reads
        # `capability_metadata.get('secret_details', [])` — empty — and
        # never resolves the secret. The instance's `secrets` JSONB stays
        # `{}`. `is_server_configured` then rejects the instance, and any
        # job install that requires the MCP gets blocked with "tenant
        # activation is not configured". Observed live on the 2026-05-23
        # reset: liminal-game polygone install blocked despite the Liminal
        # container being healthy and the JWT auth contract working
        # end-to-end (PR #406's smoke verified this) — the install path
        # just couldn't see the secret because of this mirror gap.
        #
        # Note: the canonical layer for this mirror is
        # `seed_mcp_definitions._merge_manifest_into_config`, but that
        # function is only called on a different code path. `get_install_config`
        # is the entry point for the standard package-seed flow, so
        # populating secret_details here closes the gap at the right layer.
        if config.get("required_secrets"):
            cap_meta = config.setdefault("capability_metadata", {})
            # Only set if not already populated — don't clobber if another
            # code path (e.g. server.yaml's own capability_metadata block)
            # has already written it.
            cap_meta.setdefault("secret_details", config["required_secrets"])
            # Also populate package_id, which `_resolve_external_secrets`
            # uses to derive the ecosystem_secrets namespace. Falling back
            # to the server_name keeps namespacing stable when a manifest
            # omits the explicit field.
            cap_meta.setdefault(
                "package_id",
                self.manifest.package_id or self.manifest.server_name,
            )

        # Load tool capabilities if present
        tool_caps = self.get_tool_capabilities()
        if tool_caps:
            config["tool_capabilities"] = tool_caps

        return config

    def __repr__(self) -> str:
        if self._manifest:
            return f"<MCPServerPackageReader({self.manifest.package_id} v{self.manifest.version})>"
        return f"<MCPServerPackageReader({self.package_path})>"


def find_mcp_server_packages(servers_dir: Union[str, Path]) -> List[MCPServerPackageReader]:
    """
    Find and load all valid MCP server packages in a directory.

    Args:
        servers_dir: Directory containing MCP server package directories

    Returns:
        List of MCPServerPackageReader instances for valid packages
    """
    servers_path = Path(servers_dir)
    if not servers_path.exists():
        return []

    readers = []
    for subdir in servers_path.iterdir():
        if not subdir.is_dir():
            continue
        if subdir.name.startswith("_") or subdir.name.startswith("."):
            continue

        manifest_path = subdir / MCPServerPackageReader.MANIFEST_FILENAME
        if manifest_path.exists():
            try:
                # Check if it's an MCP server package
                with open(manifest_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("package_type") == "mcp_server":
                    reader = MCPServerPackageReader(subdir)
                    readers.append(reader)
            except (json.JSONDecodeError, PackageValidationError) as e:
                logger.warning(f"Skipping invalid MCP server package at {subdir}: {e}")

    return readers


class SkillPackageReader:
    """
    Reads and validates standalone skill packages.

    Skill packages contain reusable skills with a package-level manifest and index.
    The filesystem remains authoritative for skill membership; index.json provides
    descriptive metadata and package contract validation.
    """

    MANIFEST_FILENAME = "manifest.json"
    INDEX_FILENAME = "index.json"

    def __init__(self, package_path: Union[str, Path]):
        self.package_path = Path(package_path)
        self._manifest: Optional[SkillPackageManifest] = None
        self._skill_index: Optional[SkillIndex] = None
        self._load_manifest()

    def _load_manifest(self) -> None:
        manifest_path = self.package_path / self.MANIFEST_FILENAME
        if not manifest_path.exists():
            raise PackageValidationError(
                f"Skill package manifest not found at {manifest_path}"
            )

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            if data.get("package_type") != "skill":
                raise PackageValidationError(
                    f"Not a skill package (type: {data.get('package_type')})"
                )

            self._manifest = SkillPackageManifest(**data)
        except json.JSONDecodeError as e:
            raise PackageValidationError(f"Invalid JSON in manifest: {e}")
        except Exception as e:
            raise PackageValidationError(f"Failed to parse skill manifest: {e}")

    @property
    def manifest(self) -> SkillPackageManifest:
        if self._manifest is None:
            raise PackageValidationError("Manifest not loaded")
        return self._manifest

    @property
    def package_id(self) -> str:
        return self.manifest.package_id

    def get_index_path(self) -> Path:
        return self.package_path / self.INDEX_FILENAME

    def get_skill_index(self) -> SkillIndex:
        if self._skill_index is not None:
            return self._skill_index

        description: Optional[str] = None
        default_visibility = "system"
        index_path = self.get_index_path()
        if index_path.exists():
            try:
                with open(index_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    description = data.get("description")
                    default_visibility = data.get("default_visibility", "system")
            except Exception as e:
                raise PackageValidationError(f"Failed to parse skill index: {e}")

        skills: List[SkillEntry] = []
        for skill_file in PackageReader._iter_visible_yaml_files(self.package_path):
            skill_data = PackageReader._load_yaml_file(skill_file)
            if not skill_data:
                continue

            relative_path = skill_file.relative_to(self.package_path).as_posix()
            relative = skill_file.relative_to(self.package_path)
            category = skill_data.get("category")
            if not category:
                category = relative.parts[0] if len(relative.parts) > 1 else "general"

            skills.append(
                SkillEntry(
                    slug=skill_data.get("slug", skill_file.stem),
                    name=skill_data.get(
                        "name",
                        skill_data.get("display_name", PackageReader._title_from_filename(skill_file.stem)),
                    ),
                    description=skill_data.get("description"),
                    category=category,
                    visibility=skill_data.get("visibility", default_visibility),
                    config_file=relative_path,
                    enabled=skill_data.get("enabled", True),
                    tags=skill_data.get("tags", []),
                )
            )

        self._skill_index = SkillIndex(
            description=description,
            default_visibility=default_visibility,
            skills=skills,
        )
        return self._skill_index

    def get_skill_config(self, config_file: str) -> Optional[Dict[str, Any]]:
        config_path = self.package_path / config_file
        if not config_path.exists():
            return None

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        except Exception as e:
            logger.error("Failed to load skill config %s: %s", config_path, e)
            return None

    def get_skills_by_category(self, category: str) -> List[SkillEntry]:
        return [skill for skill in self.get_skill_index().skills if skill.category == category]

    def get_skill_categories(self) -> List[str]:
        return sorted({skill.category for skill in self.get_skill_index().skills})

    def validate(self) -> List[str]:
        errors: List[str] = []
        if self._manifest is None:
            return ["Package manifest is not loaded"]

        index_path = self.get_index_path()
        if not index_path.exists():
            errors.append(f"Skill index not found at {index_path}")
        else:
            try:
                with open(index_path, "r", encoding="utf-8") as f:
                    json.load(f)
            except Exception as e:
                errors.append(f"Failed to parse skill index: {e}")

        skill_index = self.get_skill_index()
        if not skill_index.skills:
            errors.append("Skill package does not contain any skill YAML files")

        for entry in skill_index.skills:
            if not entry.config_file:
                errors.append(f"Skill '{entry.slug}' is missing config_file")
                continue

            config = self.get_skill_config(entry.config_file)
            if not isinstance(config, dict):
                errors.append(f"Skill config could not be loaded: {entry.config_file}")
                continue

            for field in ("slug", "name"):
                if field not in config:
                    errors.append(f"Skill config '{entry.config_file}' missing required field: {field}")

        return errors

    def is_valid(self) -> bool:
        return len(self.validate()) == 0

    def get_install_config(self) -> List[Dict[str, Any]]:
        configs: List[Dict[str, Any]] = []
        for entry in self.get_skill_index().skills:
            if not entry.config_file:
                continue
            config = self.get_skill_config(entry.config_file)
            if isinstance(config, dict):
                configs.append(config)
        return configs


def find_skill_packages(skills_dir: Union[str, Path]) -> List[SkillPackageReader]:
    """Find and load all valid skill packages in a directory."""
    skills_path = Path(skills_dir)
    if not skills_path.exists():
        return []

    readers: List[SkillPackageReader] = []
    for subdir in skills_path.iterdir():
        if not subdir.is_dir() or subdir.name.startswith("_") or subdir.name.startswith("."):
            continue

        manifest_path = subdir / SkillPackageReader.MANIFEST_FILENAME
        if not manifest_path.exists():
            continue

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("package_type") == "skill":
                readers.append(SkillPackageReader(subdir))
        except (json.JSONDecodeError, PackageValidationError) as e:
            logger.warning("Skipping invalid skill package at %s: %s", subdir, e)

    return readers


class WorkflowPackageReader:
    """
    Reads and validates standalone workflow packages.

    Workflow membership is discovered from YAML files on disk while index.json
    carries package metadata and required package structure.
    """

    MANIFEST_FILENAME = "manifest.json"
    INDEX_FILENAME = "index.json"

    def __init__(self, package_path: Union[str, Path]):
        self.package_path = Path(package_path)
        self._manifest: Optional[WorkflowPackageManifest] = None
        self._workflow_index: Optional[WorkflowIndex] = None
        self._load_manifest()

    def _load_manifest(self) -> None:
        manifest_path = self.package_path / self.MANIFEST_FILENAME
        if not manifest_path.exists():
            raise PackageValidationError(
                f"Workflow package manifest not found at {manifest_path}"
            )

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            if data.get("package_type") != "workflow":
                raise PackageValidationError(
                    f"Not a workflow package (type: {data.get('package_type')})"
                )

            self._manifest = WorkflowPackageManifest(**data)
        except json.JSONDecodeError as e:
            raise PackageValidationError(f"Invalid JSON in manifest: {e}")
        except Exception as e:
            raise PackageValidationError(f"Failed to parse workflow manifest: {e}")

    @property
    def manifest(self) -> WorkflowPackageManifest:
        if self._manifest is None:
            raise PackageValidationError("Manifest not loaded")
        return self._manifest

    @property
    def package_id(self) -> str:
        return self.manifest.package_id

    def get_index_path(self) -> Path:
        return self.package_path / self.INDEX_FILENAME

    def get_workflow_index(self) -> WorkflowIndex:
        if self._workflow_index is not None:
            return self._workflow_index

        description: Optional[str] = None
        index_path = self.get_index_path()
        if index_path.exists():
            try:
                with open(index_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    description = data.get("description")
            except Exception as e:
                raise PackageValidationError(f"Failed to parse workflow index: {e}")

        workflows: List[WorkflowEntry] = []
        for workflow_file in PackageReader._iter_visible_yaml_files(self.package_path):
            workflow_data = PackageReader._load_yaml_file(workflow_file)
            if not workflow_data:
                continue

            relative_path = workflow_file.relative_to(self.package_path).as_posix()
            slug = workflow_data.get("slug", workflow_file.stem)
            schedule = workflow_data.get("schedule_cron")
            if schedule is None:
                cadence = workflow_data.get("cadence") or {}
                if isinstance(cadence, dict):
                    schedule = cadence.get("cron")

            workflows.append(
                WorkflowEntry(
                    slug=slug,
                    name=workflow_data.get(
                        "name",
                        workflow_data.get("display_name", PackageReader._title_from_filename(slug)),
                    ),
                    description=workflow_data.get("description"),
                    config_file=relative_path,
                    is_active=workflow_data.get("is_active", workflow_data.get("enabled", True)),
                    is_public=workflow_data.get("is_public", False),
                    schedule_cron=schedule,
                    tags=workflow_data.get("tags", []),
                )
            )

        self._workflow_index = WorkflowIndex(
            description=description,
            workflows=workflows,
        )
        return self._workflow_index

    def get_workflow_config(self, config_file: str) -> Optional[Dict[str, Any]]:
        config_path = self.package_path / config_file
        if not config_path.exists():
            return None

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        except Exception as e:
            logger.error("Failed to load workflow config %s: %s", config_path, e)
            return None

    def validate(self) -> List[str]:
        errors: List[str] = []
        if self._manifest is None:
            return ["Package manifest is not loaded"]

        index_path = self.get_index_path()
        if not index_path.exists():
            errors.append(f"Workflow index not found at {index_path}")
        else:
            try:
                with open(index_path, "r", encoding="utf-8") as f:
                    json.load(f)
            except Exception as e:
                errors.append(f"Failed to parse workflow index: {e}")

        workflow_index = self.get_workflow_index()
        if not workflow_index.workflows:
            errors.append("Workflow package does not contain any workflow YAML files")

        for entry in workflow_index.workflows:
            if not entry.config_file:
                errors.append(f"Workflow '{entry.slug}' is missing config_file")
                continue

            config = self.get_workflow_config(entry.config_file)
            if not isinstance(config, dict):
                errors.append(f"Workflow config could not be loaded: {entry.config_file}")
                continue

            for field in ("slug", "name"):
                if field not in config:
                    errors.append(f"Workflow config '{entry.config_file}' missing required field: {field}")

        return errors

    def is_valid(self) -> bool:
        return len(self.validate()) == 0

    def get_install_config(self) -> List[Dict[str, Any]]:
        configs: List[Dict[str, Any]] = []
        for entry in self.get_workflow_index().workflows:
            if not entry.config_file:
                continue
            config = self.get_workflow_config(entry.config_file)
            if isinstance(config, dict):
                configs.append(config)
        return configs


def find_workflow_packages(workflows_dir: Union[str, Path]) -> List[WorkflowPackageReader]:
    """Find and load all valid workflow packages in a directory."""
    workflows_path = Path(workflows_dir)
    if not workflows_path.exists():
        return []

    readers: List[WorkflowPackageReader] = []
    for subdir in workflows_path.iterdir():
        if not subdir.is_dir() or subdir.name.startswith("_") or subdir.name.startswith("."):
            continue

        manifest_path = subdir / WorkflowPackageReader.MANIFEST_FILENAME
        if not manifest_path.exists():
            continue

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("package_type") == "workflow":
                readers.append(WorkflowPackageReader(subdir))
        except (json.JSONDecodeError, PackageValidationError) as e:
            logger.warning("Skipping invalid workflow package at %s: %s", subdir, e)

    return readers


class ContentPackageReader:
    """
    Reads and validates standalone content packages.

    Content packages are document collections with an optional author agent.
    documents/index.json supplies metadata, while document files on disk remain
    the authoritative membership source.
    """

    MANIFEST_FILENAME = "manifest.json"
    DOCUMENTS_DIR = "documents"
    AGENT_DIR = "agent"
    DOCUMENT_INDEX_FILENAME = "index.json"

    def __init__(self, package_path: Union[str, Path]):
        self.package_path = Path(package_path)
        self._manifest: Optional[ContentPackageManifest] = None
        self._document_index: Optional[DocumentIndex] = None
        self._author_agent_config: Optional[Dict[str, Any]] = None
        self._load_manifest()

    def _load_manifest(self) -> None:
        manifest_path = self.package_path / self.MANIFEST_FILENAME
        if not manifest_path.exists():
            raise PackageValidationError(
                f"Content package manifest not found at {manifest_path}"
            )

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            if data.get("package_type") != "content":
                raise PackageValidationError(
                    f"Not a content package (type: {data.get('package_type')})"
                )

            self._manifest = ContentPackageManifest(**data)
        except json.JSONDecodeError as e:
            raise PackageValidationError(f"Invalid JSON in manifest: {e}")
        except Exception as e:
            raise PackageValidationError(f"Failed to parse content manifest: {e}")

    @property
    def manifest(self) -> ContentPackageManifest:
        if self._manifest is None:
            raise PackageValidationError("Manifest not loaded")
        return self._manifest

    @property
    def package_id(self) -> str:
        return self.manifest.package_id

    @property
    def documents_path(self) -> Path:
        return self.package_path / self.DOCUMENTS_DIR

    def get_document_index_path(self) -> Path:
        return self.documents_path / self.DOCUMENT_INDEX_FILENAME

    @property
    def agent_path(self) -> Path:
        return self.package_path / self.AGENT_DIR

    def _generate_document_index(self) -> DocumentIndex:
        docs_path = self.documents_path
        if not docs_path.exists():
            return DocumentIndex(documents=[])

        metadata_by_key: Dict[tuple[str, str], Dict[str, Any]] = {}
        default_category = "documentation"
        default_rag_enabled = True
        collection_name = self.manifest.collection_name
        collection_description = self.manifest.collection_description
        embedding_model = self.manifest.embedding_model

        index_path = self.get_document_index_path()
        if index_path.exists():
            with open(index_path, "r", encoding="utf-8") as f:
                index_data = json.load(f)

            if isinstance(index_data, dict):
                default_category = index_data.get("default_category", default_category)
                default_rag_enabled = index_data.get("default_rag_enabled", default_rag_enabled)
                collection_name = index_data.get("collection_name", collection_name)
                collection_description = index_data.get("collection_description", collection_description)
                embedding_model = index_data.get("embedding_model", embedding_model)
                for entry in index_data.get("documents", []):
                    if not isinstance(entry, dict):
                        continue
                    entry_filename = entry.get("filename")
                    if not entry_filename:
                        continue
                    entry_category = entry.get("category") or default_category
                    metadata_by_key[(entry_category, entry_filename)] = entry
                    metadata_by_key[(default_category, entry_filename)] = entry

        documents: List[DocumentEntry] = []
        for doc_file in sorted(docs_path.rglob("*")):
            if not doc_file.is_file():
                continue
            if doc_file.name == self.DOCUMENT_INDEX_FILENAME or doc_file.name.startswith("."):
                continue
            if doc_file.suffix not in (".md", ".txt", ".html", ".json"):
                continue

            relative = doc_file.relative_to(docs_path)
            category = relative.parts[0] if len(relative.parts) > 1 else default_category
            filename = relative.as_posix() if len(relative.parts) > 1 else doc_file.name
            metadata = metadata_by_key.get((category, filename))
            if metadata is None:
                metadata = metadata_by_key.get((category, doc_file.name)) or metadata_by_key.get((default_category, doc_file.name))

            documents.append(
                DocumentEntry(
                    filename=filename,
                    title=(metadata or {}).get("title", PackageReader._title_from_filename(doc_file.stem)),
                    subtitle=(metadata or {}).get("subtitle"),
                    category=(metadata or {}).get("category", category),
                    tags=(metadata or {}).get("tags", []),
                    agent_slug=(metadata or {}).get("agent_slug"),
                    post_date=(metadata or {}).get("post_date"),
                    author=(metadata or {}).get("author", self.manifest.author),
                    summary=(metadata or {}).get("summary"),
                    word_count=(metadata or {}).get("word_count"),
                    rag_enabled=(metadata or {}).get("rag_enabled", default_rag_enabled),
                    featured=(metadata or {}).get("featured", False),
                    sort_order=(metadata or {}).get("sort_order"),
                )
            )

        return DocumentIndex(
            default_category=default_category,
            default_rag_enabled=default_rag_enabled,
            collection_name=collection_name,
            collection_description=collection_description,
            embedding_model=embedding_model,
            documents=documents,
        )

    def get_document_index(self) -> DocumentIndex:
        if self._document_index is None:
            self._document_index = self._generate_document_index()
        return self._document_index

    def get_document_path(self, entry: DocumentEntry) -> Path:
        filename = entry.filename
        if "/" in filename:
            return self.documents_path / filename
        if entry.category and (self.documents_path / entry.category / filename).exists():
            return self.documents_path / entry.category / filename
        return self.documents_path / filename

    def get_author_agent_config(self) -> Optional[Dict[str, Any]]:
        if not self.manifest.author_agent:
            return None
        if self._author_agent_config is not None:
            return self._author_agent_config

        config_path = self.package_path / self.manifest.author_agent
        if not config_path.exists():
            return None

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                self._author_agent_config = yaml.safe_load(f)
            return self._author_agent_config
        except Exception as e:
            logger.error("Failed to load content author agent config %s: %s", config_path, e)
            return None

    def validate(self) -> List[str]:
        errors: List[str] = []
        if self._manifest is None:
            return ["Package manifest is not loaded"]

        if not self.documents_path.exists():
            errors.append(f"Documents directory not found at {self.documents_path}")
            return errors

        index_path = self.get_document_index_path()
        if not index_path.exists():
            errors.append(f"Document index not found at {index_path}")
        else:
            try:
                with open(index_path, "r", encoding="utf-8") as f:
                    json.load(f)
            except Exception as e:
                errors.append(f"Failed to parse document index: {e}")

        doc_index = self.get_document_index()
        if not doc_index.documents:
            errors.append("Content package does not contain any document files")

        for entry in doc_index.documents:
            doc_path = self.get_document_path(entry)
            if not doc_path.exists():
                errors.append(f"Document referenced by package not found: {doc_path}")

        if self.manifest.author_agent and self.get_author_agent_config() is None:
            errors.append(
                f"Author agent config not found or invalid: {self.manifest.author_agent}"
            )

        return errors

    def is_valid(self) -> bool:
        return len(self.validate()) == 0

    def get_install_config(self, target_ecosystem: Optional[str] = None) -> Dict[str, Any]:
        return {
            "manifest": self.manifest.model_dump(),
            "target_ecosystem": target_ecosystem or self.manifest.target_ecosystem,
            "document_index": self.get_document_index().model_dump(),
            "author_agent": self.get_author_agent_config(),
        }


def find_content_packages(content_dir: Union[str, Path]) -> List[ContentPackageReader]:
    """Find and load all valid content packages in a directory."""
    content_path = Path(content_dir)
    if not content_path.exists():
        return []

    readers: List[ContentPackageReader] = []
    for subdir in content_path.iterdir():
        if not subdir.is_dir() or subdir.name.startswith("_") or subdir.name.startswith("."):
            continue

        manifest_path = subdir / ContentPackageReader.MANIFEST_FILENAME
        if not manifest_path.exists():
            continue

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("package_type") == "content":
                readers.append(ContentPackageReader(subdir))
        except (json.JSONDecodeError, PackageValidationError) as e:
            logger.warning("Skipping invalid content package at %s: %s", subdir, e)

    return readers


def find_all_packages(packages_dir: Union[str, Path]) -> Dict[str, List]:
    """
    Find all packages of all types in a packages directory.

    Args:
        packages_dir: Root packages directory containing agents/, jobs/, mcp_servers/

    Returns:
        Dict keyed by package type containing lists of readers
    """
    packages_path = Path(packages_dir)

    return {
        "agents": find_agent_packages(packages_path / "agents"),
        "jobs": find_job_packages(packages_path / "jobs"),
        "mcp_servers": find_mcp_server_packages(packages_path / "mcp_servers"),
        "skills": find_skill_packages(packages_path / "skills"),
        "workflows": find_workflow_packages(packages_path / "workflows"),
        "content": find_content_packages(packages_path / "content"),
        "operating_modes": find_operating_mode_packages(packages_path / "operating_modes"),
    }


# ============================================================================
# Tenant-state snapshot packages
# ============================================================================


class TenantStatePackageReader:
    """
    Reads and validates tenant-state snapshot packages.

    A tenant-state package is the on-disk form of one ecosystem's full
    operational snapshot — see TenantStatePackageManifest for the
    rationale and the full section list.

    Expected directory layout::

        snapshots/<slug>-<timestamp>/
            manifest.json                 (required)
            ecosystem.yaml                (required — the ecosystem row itself)
            agents/<slug>.yaml            (agent rows — one file per agent)
            memberships.json              (user ↔ ecosystem memberships)
            conversations/<uuid>.json     (one file per conversation)
            messages/<conversation_uuid>.jsonl  (messages streamed)
            memories/<memory_uuid>.json   (one file per memory; embedding
                                            base64-encoded)
            eval-state/
                datasets.json             (slug -> baseline_run_id)
                runs.json                 (EvalRun rows)
                results.json              (EvalResult rows)
            degradation/
                states.json
                events.json
            timeline/
                events.json
                chains.json
            checkpoints/<conversation_uuid>.json   (LangGraph state)
            content/
                posts.json
                reactions.json
                rooms.json
            versioning/<entity_type>.json
            cost/records.json

    Sections declared as None in manifest.sections are allowed to be
    absent on disk; sections declared with an int row count MUST have
    their files present and parseable (validate() checks this).

    This reader validates structure only. Actual restore logic —
    reading rows, remapping FKs, inserting via admin session — lives
    in modules/evals/import.py and modules/export/tenant_state_import.py.
    """

    MANIFEST_FILENAME = "manifest.json"
    ECOSYSTEM_FILENAME = "ecosystem.yaml"

    # Directories, keyed by the manifest.sections[...] key they gate.
    # Used for per-entity file layouts where individual inspection
    # matters (agents, conversations, checkpoints).
    SECTION_DIRS: Dict[str, str] = {
        "agents": "agents",
        "conversations": "conversations",
        "messages": "messages",
        "checkpoints": "checkpoints",
        "versioning": "versioning",
    }
    # Files, keyed by manifest.sections[...] key. Used for entities
    # with many rows that are best stored as a single JSON array
    # (memories, eval results) or naturally belong together.
    SECTION_FILES: Dict[str, str] = {
        "memberships": "memberships.json",
        "memories": "memories.json",
        "eval_runs": "eval-state/runs.json",
        "eval_results": "eval-state/results.json",
        "eval_baselines": "eval-state/datasets.json",
        "degradation_states": "degradation/states.json",
        "degradation_events": "degradation/events.json",
        "timeline_events": "timeline/events.json",
        "content_posts": "content/posts.json",
        "cost_records": "cost/records.json",
    }

    def __init__(self, package_path: Union[str, Path]):
        """
        Initialize the TenantStatePackageReader.

        Args:
            package_path: Path to the snapshot package root directory.

        Raises:
            PackageValidationError: If the package manifest is missing
            or cannot be parsed.
        """
        from modules.import_package.models import TenantStatePackageManifest

        self.package_path = Path(package_path)
        self._manifest: Optional["TenantStatePackageManifest"] = None
        self._load_manifest()

    def _load_manifest(self) -> None:
        from modules.import_package.models import TenantStatePackageManifest

        manifest_path = self.package_path / self.MANIFEST_FILENAME
        if not manifest_path.exists():
            raise PackageValidationError(
                f"Tenant-state package manifest not found at {manifest_path}"
            )

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            if data.get("package_type") != "tenant-state":
                raise PackageValidationError(
                    f"Not a tenant-state package (type: {data.get('package_type')})"
                )

            self._manifest = TenantStatePackageManifest(**data)
            logger.info(
                "Loaded tenant-state snapshot: %s (eco=%s @ %s, schema=%s)",
                self._manifest.display_name,
                self._manifest.source_ecosystem_slug,
                self._manifest.snapshot_at,
                self._manifest.schema_version,
            )
        except json.JSONDecodeError as e:
            raise PackageValidationError(f"Invalid JSON in manifest: {e}")
        except Exception as e:
            raise PackageValidationError(
                f"Failed to parse tenant-state manifest: {e}"
            )

    @property
    def manifest(self):
        if self._manifest is None:
            raise PackageValidationError("Manifest not loaded")
        return self._manifest

    @property
    def package_id(self) -> str:
        return self.manifest.package_id

    @property
    def source_ecosystem_slug(self) -> str:
        return self.manifest.source_ecosystem_slug

    @property
    def snapshot_at(self) -> str:
        return self.manifest.snapshot_at

    @property
    def schema_version(self) -> str:
        return self.manifest.schema_version

    def get_ecosystem_yaml_path(self) -> Path:
        return self.package_path / self.ECOSYSTEM_FILENAME

    def section_path(self, section: str) -> Optional[Path]:
        """Resolve the on-disk path for a section, if it's declared.

        Returns None if the section key is unknown or not declared in
        manifest.sections. For directory sections the returned Path is
        the directory; for file sections it is the file.
        """
        sections = self.manifest.sections or {}
        if section not in sections or sections[section] is None:
            return None
        if section in self.SECTION_DIRS:
            return self.package_path / self.SECTION_DIRS[section]
        if section in self.SECTION_FILES:
            return self.package_path / self.SECTION_FILES[section]
        return None

    def validate(self) -> List[str]:
        """Validate the snapshot package structure.

        Returns a list of error strings (empty if the package is
        structurally sound). Does NOT do any database-side checks
        (that's the importer's job — version gates, ID collisions, etc.).
        """
        errors: List[str] = []

        if self._manifest is None:
            errors.append("Package manifest is not loaded")
            return errors

        # The ecosystem row is mandatory — a snapshot without its
        # ecosystem is meaningless.
        eco_path = self.get_ecosystem_yaml_path()
        if not eco_path.exists():
            errors.append(
                f"Required {self.ECOSYSTEM_FILENAME} not found at {eco_path}"
            )

        # Declared sections must have their files/directories present.
        # Undeclared sections are allowed to be absent (intentional
        # scope reduction, e.g., "export without conversations").
        sections = self.manifest.sections or {}
        known_sections = set(self.SECTION_DIRS.keys()) | set(
            self.SECTION_FILES.keys()
        )
        for section, row_count in sections.items():
            if row_count is None:
                continue  # explicitly excluded
            if section not in known_sections:
                errors.append(
                    f"Unknown section key in manifest: {section!r}. "
                    f"Supported: {sorted(known_sections)}"
                )
                continue
            target = self.section_path(section)
            if target is None:
                continue
            if not target.exists():
                errors.append(
                    f"Section '{section}' declared with {row_count} rows "
                    f"but {target.relative_to(self.package_path)} not found"
                )

        # Schema-version gate is the importer's job (it needs live DB
        # state to compare), but we surface a warning-style error here
        # if the field looks malformed (non-hex-ish, empty).
        sv = self.manifest.schema_version or ""
        if not sv or not sv.replace("_", "").replace("-", "").isalnum():
            errors.append(
                f"schema_version {sv!r} is not a plausible Alembic revision "
                "identifier"
            )

        return errors


def find_tenant_state_packages(snapshots_dir: Union[str, Path]) -> List["TenantStatePackageReader"]:
    """Discover every tenant-state snapshot under a directory.

    Unlike the other ``find_*_packages`` helpers, this one intentionally
    does NOT recurse under ``imports/packages/`` — tenant-state packages
    live in ``imports/snapshots/`` by convention and must not be picked
    up by the seed sweep.
    """
    snapshots_path = Path(snapshots_dir)
    if not snapshots_path.exists():
        return []
    readers: List[TenantStatePackageReader] = []
    for manifest_path in snapshots_path.rglob("manifest.json"):
        pkg_dir = manifest_path.parent
        try:
            readers.append(TenantStatePackageReader(pkg_dir))
        except PackageValidationError as e:
            logger.warning(
                "Skipping non-tenant-state package at %s: %s", pkg_dir, e
            )
    return readers
