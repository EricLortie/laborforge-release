"""
YAML Importer for LaborForge.

Package-only import pipeline for `imports/packages/...`.
"""

import yaml
import logging
import os
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
from modules.data_validator import DataValidator, ValidationResult
from modules.import_package.reader import find_job_packages, JobPackageReader
from modules.seed_reference_validation import validate_import_seed_references

logger = logging.getLogger(__name__)


def detect_import_format(config_dir: Path) -> Tuple[str, Path]:
    """
    Resolve the package import root.

    Returns:
        Tuple of (format_type, base_path) where:
        - format_type is always 'package'
        - base_path is the package root directory containing manifest.json
    """
    config_dir = Path(config_dir)

    # Direct package root
    if (config_dir / "manifest.json").exists():
        return ("package", config_dir)

    # imports/ root -> imports/packages/platform
    packages_dir = config_dir / "packages"
    platform_manifest = packages_dir / "platform" / "manifest.json"
    if platform_manifest.exists():
        return ("package", packages_dir / "platform")

    raise ValueError(
        f"Package-only imports require a package root or imports/packages/platform/manifest.json: {config_dir}"
    )


class YAMLImporter:
    """Imports configuration data from YAML files.

    Supports package roots under `imports/packages/`.
    Environment overlays allow per-environment configuration (local, production, etc.).
    """

    def __init__(
        self,
        config_dir: Path,
        package_id: Optional[str] = None,
        environment: Optional[str] = None,
    ):
        """
        Initialize the importer.

        Args:
            config_dir: Path to the imports directory
            package_id: Optional package ID to import from (e.g., 'platform')
                       If not specified, auto-detects format.
            environment: Optional environment name (e.g., 'local', 'production').
                        If specified, loads environment overlays from
                        packages/environments/{environment}/ and merges them.
        """
        self.config_dir = Path(config_dir)
        # Internal platform seeding is trusted - allow wildcards in capabilities
        self.validator = DataValidator(trust_internal=True)
        self._package_reader = None
        self._format_type = None
        self._base_path = None
        self._environment = environment
        self._environment_config = None
        self._ecosystem_overrides = {}
        self._excluded_ecosystems = set()

        # Detect or set the import format
        if package_id:
            pkg_path = self.packages_root / package_id
            if (pkg_path / "manifest.json").exists():
                self._format_type = "package"
                self._base_path = pkg_path
                self._init_package_reader()
            else:
                raise ValueError(f"Package '{package_id}' not found under {self.packages_root}")
        else:
            self._detect_format()

        # Load environment overlays if specified
        if environment:
            self._load_environment_overlays(environment)

    @property
    def packages_root(self) -> Path:
        """Get the directory that contains platform and standalone package folders."""
        if self._base_path is not None:
            return self._base_path.parent
        return self.config_dir / "packages"

    def _detect_format(self):
        """Auto-detect the import format."""
        self._format_type, self._base_path = detect_import_format(self.config_dir)
        if self._format_type == "package":
            self._init_package_reader()
        logger.info(f"Using {self._format_type} import format from {self._base_path}")

    def _init_package_reader(self):
        """Initialize the PackageReader for package format."""
        try:
            from modules.import_package import PackageReader
            self._package_reader = PackageReader(self._base_path)
            logger.info(f"Loaded package: {self._package_reader.manifest.display_name}")
        except Exception as e:
            logger.error(f"Failed to load package from {self._base_path}: {e}")
            raise

    def _load_environment_overlays(self, environment: str) -> None:
        """
        Load environment-specific configuration overlays.

        Environment overlays allow different configurations per deployment target:
        - local: Development environment (admin + eric = platform ecosystems)
        - production: GCP deployment (admin + laborforge + the-lofts = platform ecosystems)

        Overlays are stored in packages/environments/{environment}/ and contain:
        - manifest.json: Environment configuration (exclude_ecosystems, overlay_mode)
        - ecosystems/*.yaml: Ecosystem-specific overrides (merged with base configs)
        """
        import json

        env_dir = self.packages_root / "environments" / environment
        manifest_path = env_dir / "manifest.json"

        if not manifest_path.exists():
            logger.debug(f"No environment overlay found for '{environment}'")
            return

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                self._environment_config = json.load(f)

            logger.info(f"Loaded environment overlay: {environment}")

            # Load excluded ecosystems
            excluded = self._environment_config.get("exclude_ecosystems", [])
            self._excluded_ecosystems = set(excluded)
            if excluded:
                logger.info(f"Environment excludes ecosystems: {excluded}")

            # Load ecosystem overrides
            override_files = self._environment_config.get("ecosystem_overrides", [])
            for override_file in override_files:
                override_path = env_dir / override_file
                if override_path.exists():
                    with open(override_path, "r", encoding="utf-8") as f:
                        override_data = yaml.safe_load(f) or {}
                    slug = override_data.get("slug")
                    if slug:
                        self._ecosystem_overrides[slug] = override_data
                        logger.info(f"Loaded ecosystem override for: {slug}")
                else:
                    logger.warning(f"Environment override file not found: {override_path}")

        except Exception as e:
            logger.error(f"Failed to load environment overlays for '{environment}': {e}")

    def _apply_ecosystem_override(self, ecosystem_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Apply environment-specific overrides to ecosystem data.

        Performs a deep merge of override values into the base ecosystem config.
        """
        slug = ecosystem_data.get("slug")
        if not slug or slug not in self._ecosystem_overrides:
            return ecosystem_data

        override = self._ecosystem_overrides[slug]
        logger.debug(f"Applying environment override for ecosystem: {slug}")

        # Deep merge the override into the ecosystem data
        return self._deep_merge(ecosystem_data, override)

    def _deep_merge(self, base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        """Deep merge override dict into base dict."""
        result = base.copy()
        for key, value in override.items():
            if key == "slug":
                continue  # Don't override slug
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._deep_merge(result[key], value)
            else:
                result[key] = value
        return result

    @property
    def package_reader(self):
        """Get the PackageReader if using package format."""
        return self._package_reader

    @property
    def ecosystems_path(self) -> Path:
        """Get the path to the ecosystems directory."""
        return self._base_path / "ecosystems"

    @property
    def system_path(self) -> Path:
        """Get the path to the system directory."""
        return self._base_path / "system"

    def import_all(self, ecosystem_slugs: Optional[List[str]] = None) -> Dict[str, Any]:
        """Import all configuration data from YAML files.

        Args:
            ecosystem_slugs: If provided, only import these ecosystem directories (by slug).
        """
        logger.info(f"Starting YAML import from: {self._base_path} ({self._format_type} format)")

        if not self._package_reader:
            raise ValueError("YAMLImporter requires a package reader in package-only mode")

        all_slugs = self._package_reader.get_ecosystem_slugs()
        ecosystem_dirs = [
            self.ecosystems_path / slug
            for slug in all_slugs
            if (self.ecosystems_path / slug).exists()
        ]

        if ecosystem_slugs:
            allowed = set([s.strip() for s in ecosystem_slugs if isinstance(s, str) and s.strip()])
            ecosystem_dirs = [d for d in ecosystem_dirs if d.name in allowed]
            logger.info(f"Filtering import to ecosystems: {sorted(list(allowed))}")

        # Apply environment exclusions
        if self._excluded_ecosystems:
            before_count = len(ecosystem_dirs)
            ecosystem_dirs = [d for d in ecosystem_dirs if d.name not in self._excluded_ecosystems]
            if before_count != len(ecosystem_dirs):
                logger.info(f"Environment excludes {before_count - len(ecosystem_dirs)} ecosystem(s)")

        logger.info(f"Found ecosystem directories: {[d.name for d in ecosystem_dirs]}")
        
        all_data = {
            "ecosystems": [],
            "agents": [],
            "users": [],
            "tasks": [],
            "jobs": [],
            # MCP-first: tools are discovered at runtime from MCP servers.
        }
        # MCP-first: legacy YAML tool registry/config files are not imported.
        
        # Import ecosystem-specific data
        for ecosystem_dir in ecosystem_dirs:
            ecosystem_slug = ecosystem_dir.name  # Use directory name as ecosystem slug
            logger.info(f"Processing ecosystem directory: {ecosystem_slug}")
            
            # Import ecosystem configuration
            ecosystem_file = ecosystem_dir / "ecosystem.yaml"
            if ecosystem_file.exists():
                logger.info(f"Found ecosystem file: {ecosystem_file}")
                ecosystem_data = self._import_ecosystem(ecosystem_file)
                if ecosystem_data:
                    # Apply environment-specific overrides if present
                    if self._ecosystem_overrides:
                        ecosystem_data = self._apply_ecosystem_override(ecosystem_data)
                    logger.info(f"Successfully imported ecosystem: {ecosystem_data.get('name', 'Unknown')}")
                    all_data["ecosystems"].append(ecosystem_data)
                else:
                    logger.error(f"Failed to import ecosystem from {ecosystem_file}")
            else:
                logger.warning(f"No ecosystem.yaml found in {ecosystem_dir}")
            
            # Import agents from package-native sources only:
            # 1. agent_packages in ecosystem.yaml (references standalone packages)
            # 2. agents/index.json (embedded package format in ecosystem directory)
            agent_packages = ecosystem_data.get("agent_packages", []) if ecosystem_data else []
            agents_index = ecosystem_dir / "agents" / "index.json"

            if agent_packages:
                agents_data = self._import_agents_from_standalone_packages(
                    agent_packages, ecosystem_slug
                )
                all_data["agents"].extend(agents_data)
            elif agents_index.exists():
                agents_data = self._import_agents_from_package(ecosystem_dir / "agents", ecosystem_slug)
                all_data["agents"].extend(agents_data)
            
            # Import users
            users_file = ecosystem_dir / "users.yaml"
            if users_file.exists():
                users_data = self._import_users(users_file, ecosystem_slug)
                all_data["users"].extend(users_data)
            
            # Import tasks
            tasks_file = ecosystem_dir / "tasks.yaml"
            if tasks_file.exists():
                tasks_data = self._import_tasks(tasks_file, ecosystem_slug)
                all_data["tasks"].extend(tasks_data)

        # Import standalone job packages from packages/jobs/
        packages_dir = self.packages_root
        if packages_dir.exists():
            job_packages = self._import_job_packages(packages_dir)
            all_data["jobs"].extend(job_packages)

        logger.info(f"YAML import completed. Loaded:")
        logger.info(f"  - Ecosystems: {len(all_data['ecosystems'])}")
        logger.info(f"  - Agents: {len(all_data['agents'])}")
        logger.info(f"  - Users: {len(all_data['users'])}")
        logger.info(f"  - Tasks: {len(all_data['tasks'])}")
        logger.info(f"  - Jobs: {len(all_data['jobs'])}")

        reference_validation = validate_import_seed_references(self.config_dir, all_data)
        if not reference_validation.is_valid:
            error_text = "; ".join(reference_validation.errors)
            raise ValueError(f"Seed reference validation failed: {error_text}")
        if reference_validation.warnings:
            for warning in reference_validation.warnings:
                logger.warning("Seed reference validation warning: %s", warning)
        
        return all_data
    
    def _import_ecosystem(self, file_path: Path) -> Optional[Dict[str, Any]]:
        """Import ecosystem configuration from YAML file."""
        try:
            logger.info(f"Reading ecosystem file: {file_path}")
            with open(file_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            
            if not data:
                logger.warning(f"Empty ecosystem file: {file_path}")
                return None
            
            logger.info(f"Loaded ecosystem data: {data.get('name', 'Unknown')} (slug: {data.get('slug', 'Unknown')})")
            
            # Validate the data
            logger.info(f"Validating ecosystem: {data.get('name', 'Unknown')}")
            validation_result = self.validator.validate_ecosystem(data)
            if not validation_result.is_valid:
                logger.error(f"Ecosystem validation failed for {file_path}:")
                for error in validation_result.errors:
                    logger.error(f"  - {error}")
                return None
            
            if validation_result.warnings:
                logger.warning(f"Ecosystem validation warnings for {file_path}:")
                for warning in validation_result.warnings:
                    logger.warning(f"  - {warning}")
            
            logger.info(f"Successfully imported ecosystem: {data.get('name', 'Unknown')}")

            # Add source path for canonical_id computation
            # Compute relative path from imports/packages/ base
            try:
                packages_base = self.packages_root
                if file_path.is_relative_to(packages_base):
                    # Get path relative to packages/, remove ecosystem.yaml
                    rel_path = file_path.relative_to(packages_base).parent
                    data["_source_path"] = str(rel_path).replace("\\", "/")
                else:
                    data["_source_path"] = None
            except (ValueError, AttributeError):
                data["_source_path"] = None

            return data

        except Exception as e:
            logger.error(f"Error importing ecosystem from {file_path}: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
            return None
    
    def _import_agents(self, file_path: Path, ecosystem_slug: str) -> List[Dict[str, Any]]:
        """Import agents from YAML file."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            
            if not data:
                logger.warning(f"Empty agents file: {file_path}")
                return []
            
            # Handle both single agent and list of agents
            if isinstance(data, dict):
                agents_data = [data]
            elif isinstance(data, list):
                agents_data = data
            else:
                logger.error(f"Invalid agents file format: {file_path}")
                return []
            
            valid_agents = []
            for i, agent_data in enumerate(agents_data):
                # Automatically assign ecosystem_name based on directory structure
                # This eliminates the need for manual ecosystem_name fields in YAML files
                agent_data['ecosystem_name'] = ecosystem_slug
                
                # Validate the agent data
                validation_result = self.validator.validate_agent(agent_data)
                if not validation_result.is_valid:
                    logger.error(f"Agent validation failed for {file_path}[{i}]:")
                    for error in validation_result.errors:
                        logger.error(f"  - {error}")
                    continue
                
                if validation_result.warnings:
                    logger.warning(f"Agent validation warnings for {file_path}[{i}]:")
                    for warning in validation_result.warnings:
                        logger.warning(f"  - {warning}")
                
                # Add source path for canonical_id (ecosystem-embedded agents)
                # Format: platform/ecosystems/{ecosystem_slug}
                try:
                    packages_base = self.packages_root
                    ecosystem_dir = file_path.parent
                    if ecosystem_dir.is_relative_to(packages_base):
                        rel_path = ecosystem_dir.relative_to(packages_base)
                        agent_data["_source_path"] = str(rel_path).replace("\\", "/")
                        rel_file = file_path.relative_to(packages_base)
                        agent_data["_source_file"] = str(rel_file).replace("\\", "/")
                    else:
                        agent_data["_source_path"] = None
                        agent_data["_source_file"] = None
                except (ValueError, AttributeError):
                    agent_data["_source_path"] = None
                    agent_data["_source_file"] = None

                valid_agents.append(agent_data)
                logger.info(f"Successfully imported agent: {agent_data.get('name', 'Unknown')} (ecosystem: {ecosystem_slug})")
            
            return valid_agents

        except Exception as e:
            logger.error(f"Error importing agents from {file_path}: {e}")
            return []

    def _import_agents_from_package(self, agents_dir: Path, ecosystem_slug: str) -> List[Dict[str, Any]]:
        """
        Import agents from package format (agents/index.json + individual files).

        Args:
            agents_dir: Path to the agents directory containing index.json
            ecosystem_slug: The ecosystem slug to assign to agents

        Returns:
            List of validated agent configurations
        """
        try:
            import json

            index_file = agents_dir / "index.json"
            with open(index_file, 'r', encoding='utf-8') as f:
                index_data = json.load(f)

            agents_list = index_data.get("agents", [])
            if not agents_list:
                logger.warning(f"Empty agents index: {index_file}")
                return []

            valid_agents = []
            for entry in agents_list:
                config_file = entry.get("config_file")
                if not config_file:
                    logger.warning(f"Agent entry missing config_file: {entry}")
                    continue

                agent_file = agents_dir / config_file
                if not agent_file.exists():
                    logger.warning(f"Agent config file not found: {agent_file}")
                    continue

                try:
                    with open(agent_file, 'r', encoding='utf-8') as f:
                        agent_data = yaml.safe_load(f)

                    if not agent_data:
                        logger.warning(f"Empty agent file: {agent_file}")
                        continue

                    # Assign ecosystem
                    agent_data['ecosystem_name'] = ecosystem_slug

                    # Validate the agent data
                    validation_result = self.validator.validate_agent(agent_data)
                    if not validation_result.is_valid:
                        logger.error(f"Agent validation failed for {agent_file}:")
                        for error in validation_result.errors:
                            logger.error(f"  - {error}")
                        continue

                    if validation_result.warnings:
                        logger.warning(f"Agent validation warnings for {agent_file}:")
                        for warning in validation_result.warnings:
                            logger.warning(f"  - {warning}")

                    # Add source path for canonical_id (package-format agents in ecosystem)
                    try:
                        packages_base = self.packages_root
                        if agents_dir.is_relative_to(packages_base):
                            rel_path = agents_dir.parent.relative_to(packages_base)
                            agent_data["_source_path"] = str(rel_path).replace("\\", "/")
                            rel_file = agent_file.relative_to(packages_base)
                            agent_data["_source_file"] = str(rel_file).replace("\\", "/")
                        else:
                            agent_data["_source_path"] = None
                            agent_data["_source_file"] = None
                    except (ValueError, AttributeError):
                        agent_data["_source_path"] = None
                        agent_data["_source_file"] = None

                    valid_agents.append(agent_data)
                    logger.info(f"Successfully imported agent from package: {agent_data.get('name', 'Unknown')} (ecosystem: {ecosystem_slug})")

                except Exception as e:
                    logger.error(f"Error loading agent from {agent_file}: {e}")
                    continue

            logger.info(f"Imported {len(valid_agents)} agents from package format for {ecosystem_slug}")
            return valid_agents

        except Exception as e:
            logger.error(f"Error importing agents from package {agents_dir}: {e}")
            return []

    def _import_agents_from_standalone_packages(
        self, package_ids: List[str], ecosystem_slug: str
    ) -> List[Dict[str, Any]]:
        """
        Import agents from standalone packages in imports/packages/agents/.

        This is the new format where ecosystem.yaml contains:
            agent_packages:
              - admin-researcher
              - admin-summarizer

        And the agent data lives in imports/packages/agents/{package-id}/.

        Args:
            package_ids: List of package IDs to import
            ecosystem_slug: The ecosystem slug to assign to agents

        Returns:
            List of agent configuration dicts
        """
        try:
            # Determine the packages directory relative to the base path
            # Base path is typically imports/packages/platform, so we need to go up
            packages_agents_dir = self._base_path.parent / "agents"

            if not packages_agents_dir.exists():
                logger.warning(f"Standalone agents directory not found: {packages_agents_dir}")
                return []

            valid_agents = []

            for package_id in package_ids:
                package_dir = packages_agents_dir / package_id

                if not package_dir.exists():
                    logger.warning(f"Agent package not found: {package_dir}")
                    continue

                # Check for manifest.json
                manifest_path = package_dir / "manifest.json"
                if not manifest_path.exists():
                    logger.warning(f"No manifest.json in package: {package_dir}")
                    continue

                # Check for agent.yaml
                agent_file = package_dir / "agent.yaml"
                if not agent_file.exists():
                    logger.warning(f"No agent.yaml in package: {package_dir}")
                    continue

                try:
                    with open(agent_file, "r", encoding="utf-8") as f:
                        agent_data = yaml.safe_load(f)

                    if not agent_data:
                        logger.warning(f"Empty agent.yaml in package: {package_dir}")
                        continue

                    # Set ecosystem_name
                    agent_data["ecosystem_name"] = ecosystem_slug

                    # Optionally load manifest for additional metadata
                    with open(manifest_path, "r", encoding="utf-8") as f:
                        import json
                        manifest = json.load(f)

                    # Use manifest values as defaults if not in agent.yaml
                    if not agent_data.get("is_platform_agent") and manifest.get("is_platform_agent"):
                        agent_data["is_platform_agent"] = manifest["is_platform_agent"]

                    # Surface inline UI declarations from the manifest into
                    # agent_data so the seeder can write them into the agent's
                    # settings.ui_surface (consumed by the chat renderer's
                    # trigger resolver + resource gate). The package-install
                    # path through agent_package_service.AgentPackageService
                    # already does this; the YAML/seed path was dropping
                    # ui_components and ui_action_policy on the floor —
                    # APEX.settings ended up empty and the inline-render
                    # pipeline never fired for any tenant integration.
                    # agent.yaml wins if it explicitly sets the same key; the
                    # manifest only fills the gap.
                    for manifest_key in ("ui_components", "ui_action_policy"):
                        if manifest_key in agent_data:
                            continue
                        manifest_value = manifest.get(manifest_key)
                        if manifest_value is not None:
                            agent_data[manifest_key] = manifest_value

                    # Validate agent data
                    validation_result = self.validator.validate_agent(agent_data)
                    if not validation_result.is_valid:
                        logger.error(f"Agent validation failed for package {package_id}:")
                        for error in validation_result.errors:
                            logger.error(f"  - {error}")
                        continue

                    if validation_result.warnings:
                        logger.warning(f"Agent validation warnings for package {package_id}:")
                        for warning in validation_result.warnings:
                            logger.warning(f"  - {warning}")

                    # Add source path for canonical_id (standalone agent package)
                    # Format: agents/{package_id}
                    agent_data["_source_path"] = f"agents/{package_id}"
                    agent_data["_source_file"] = f"agents/{package_id}/agent.yaml"

                    valid_agents.append(agent_data)
                    logger.info(
                        f"Imported agent from package: {agent_data.get('name', 'Unknown')} "
                        f"({package_id}) -> {ecosystem_slug}"
                    )

                except Exception as e:
                    logger.error(f"Error loading agent from package {package_id}: {e}")
                    continue

            logger.info(
                f"Imported {len(valid_agents)} agents from {len(package_ids)} packages "
                f"for ecosystem {ecosystem_slug}"
            )
            return valid_agents

        except Exception as e:
            logger.error(f"Error importing agents from standalone packages: {e}")
            return []

    def _import_users(self, file_path: Path, ecosystem_slug: str) -> List[Dict[str, Any]]:
        """Import users from YAML file."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            
            if not data:
                logger.warning(f"Empty users file: {file_path}")
                return []
            
            # Handle both single user and list of users
            if isinstance(data, dict):
                users_data = [data]
            elif isinstance(data, list):
                users_data = data
            else:
                logger.error(f"Invalid users file format: {file_path}")
                return []
            
            valid_users = []
            # Compute package-relative source paths so the seeder's asset
            # resolver can find package-local files (avatars, etc.) declared
            # via `avatar_file: "users/somegingerhipster.png"` style references.
            try:
                rel_file = file_path.relative_to(self.config_dir / "packages")
                user_source_file = str(rel_file).replace("\\", "/")
                user_source_path = str(rel_file.parent).replace("\\", "/")
            except ValueError:
                user_source_file = None
                user_source_path = None

            for i, user_data in enumerate(users_data):
                # Automatically assign ecosystem_name based on directory structure
                # This eliminates the need for manual ecosystem_name fields in YAML files
                user_data['ecosystem_name'] = ecosystem_slug
                # Same package-source markers agents/ecosystems get, so the
                # seeder's _resolve_import_asset_path can locate avatar files.
                user_data['_source_path'] = user_source_path
                user_data['_source_file'] = user_source_file
                
                # Validate the user data
                validation_result = self.validator.validate_user(user_data)
                if not validation_result.is_valid:
                    logger.error(f"User validation failed for {file_path}[{i}]:")
                    for error in validation_result.errors:
                        logger.error(f"  - {error}")
                    continue
                
                if validation_result.warnings:
                    logger.warning(f"User validation warnings for {file_path}[{i}]:")
                    for warning in validation_result.warnings:
                        logger.warning(f"  - {warning}")
                
                valid_users.append(user_data)
                logger.info(f"Successfully imported user: {user_data.get('username', 'Unknown')} (ecosystem: {ecosystem_slug})")
            
            return valid_users
            
        except Exception as e:
            logger.error(f"Error importing users from {file_path}: {e}")
            return []
    
    def _import_tasks(self, file_path: Path, ecosystem_slug: str) -> List[Dict[str, Any]]:
        """Import tasks from YAML file."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            
            if not data or 'tasks' not in data:
                logger.warning(f"No tasks found in: {file_path}")
                return []
            
            tasks_list = data['tasks']
            if not isinstance(tasks_list, list):
                logger.error(f"Invalid tasks format in {file_path}: Expected list")
                return []
            
            valid_tasks = []
            for i, task_data in enumerate(tasks_list):
                # Add ecosystem_slug for reference during seeding
                task_data['ecosystem_slug'] = ecosystem_slug
                
                # Basic validation
                required_fields = ['task_id', 'description', 'target_agent_id']
                missing_fields = [f for f in required_fields if f not in task_data]
                
                if missing_fields:
                    logger.error(f"Task validation failed for {file_path}[{i}]: Missing fields: {missing_fields}")
                    continue
                
                valid_tasks.append(task_data)
                logger.info(f"Successfully imported task: {task_data.get('task_id')} (ecosystem: {ecosystem_slug})")
            
            return valid_tasks
            
        except Exception as e:
            logger.error(f"Error importing tasks from {file_path}: {e}")
            return []

    def _import_jobs(self, file_path: Path, ecosystem_slug: str) -> List[Dict[str, Any]]:
        """Import jobs from YAML file (Jobs App Store)."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)

            if not data:
                logger.warning(f"Empty jobs file: {file_path}")
                return []

            # Support either:
            # - list of jobs
            # - { jobs: [...] }
            if isinstance(data, list):
                jobs_data = data
            elif isinstance(data, dict) and isinstance(data.get("jobs"), list):
                jobs_data = data["jobs"]
            else:
                logger.error(f"Invalid jobs file format: {file_path}")
                return []

            valid_jobs: List[Dict[str, Any]] = []
            for i, job_data in enumerate(jobs_data):
                if not isinstance(job_data, dict):
                    logger.error(f"Invalid job entry at {file_path}[{i}]: expected object")
                    continue

                job_data["ecosystem_slug"] = ecosystem_slug

                validation_result = self.validator.validate_job(job_data)
                if not validation_result.is_valid:
                    logger.error(f"Job validation failed for {file_path}[{i}]:")
                    for error in validation_result.errors:
                        logger.error(f"  - {error}")
                    continue

                if validation_result.warnings:
                    logger.warning(f"Job validation warnings for {file_path}[{i}]:")
                    for warning in validation_result.warnings:
                        logger.warning(f"  - {warning}")

                valid_jobs.append(job_data)
                logger.info(
                    f"Successfully imported job: {job_data.get('display_name', job_data.get('slug', 'Unknown'))} "
                    f"(ecosystem: {ecosystem_slug})"
                )

            return valid_jobs

        except Exception as e:
            # Jobs are optional, but if a jobs.yaml exists and cannot be parsed/validated, this should
            # fail fast. Silent skipping leads to confusing "JOBS SEEDED: 0" outcomes in resets.
            logger.error(f"Error importing jobs from {file_path}: {e}")
            raise

    def _import_job_packages(self, packages_dir: Path) -> List[Dict[str, Any]]:
        """Import standalone job packages from packages/jobs/ directory.

        Job packages contain manifest.json + job.yaml and support reusability across ecosystems.
        """
        jobs_packages_dir = packages_dir / "jobs"
        if not jobs_packages_dir.exists():
            logger.debug(f"No job packages directory found: {jobs_packages_dir}")
            return []

        job_readers = find_job_packages(str(jobs_packages_dir))
        if not job_readers:
            logger.debug("No job packages found")
            return []

        valid_jobs: List[Dict[str, Any]] = []
        for reader in job_readers:
            try:
                # Validate package structure
                errors = reader.validate()
                if errors:
                    for error in errors:
                        logger.warning(f"Job package {reader.package_path} validation: {error}")
                    continue

                # Get job configuration
                job_data = reader.get_job_config()
                if not job_data:
                    logger.warning(f"Empty job config in package: {reader.package_path}")
                    continue

                # Determine ecosystem_slug for job ownership
                if "ecosystem_slug" not in job_data:
                    # For ecosystem-scoped jobs, infer owner from seed_installs[0]
                    owner_scope = (job_data.get("owner_scope") or "").strip().lower()
                    seed_installs = job_data.get("seed_installs") or []

                    if owner_scope == "ecosystem" and seed_installs:
                        # Ecosystem-scoped job: use first seed_install as the owning ecosystem
                        job_data["ecosystem_slug"] = seed_installs[0]
                        logger.debug(
                            f"Inferred ecosystem_slug '{seed_installs[0]}' from seed_installs for job '{job_data.get('slug')}'"
                        )
                    else:
                        # System-scoped or no seed_installs: mark as system-level job
                        job_data["ecosystem_slug"] = None

                # Required fields check
                if not job_data.get("slug"):
                    logger.error(f"Missing slug in job package: {reader.package_path}")
                    continue
                if not job_data.get("display_name"):
                    logger.error(f"Missing display_name in job package: {reader.package_path}")
                    continue
                if job_data.get("slug") == "openclaw-monitor":
                    from modules.openclaw_gate import is_openclaw_enabled

                    if not is_openclaw_enabled():
                        logger.info("Skipping OpenClaw monitor job package; OpenClaw is disabled")
                        continue

                # Set defaults for required fields
                job_data.setdefault("version", reader.manifest.version)
                job_data.setdefault("visibility", "system")
                job_data.setdefault("assignability", "any_agent")
                job_data.setdefault("owner_scope", reader.manifest.owner_scope)

                # Add source path for canonical_id
                # Format: jobs/{package_id}
                package_id = Path(reader.package_path).name
                job_data["_source_path"] = f"jobs/{package_id}"

                valid_jobs.append(job_data)
                logger.info(
                    f"Successfully imported job package: {job_data['display_name']} "
                    f"(slug: {job_data['slug']}, version: {job_data.get('version', '1.0.0')})"
                )

            except Exception as e:
                logger.error(f"Error importing job package {reader.package_path}: {e}")
                continue

        logger.info(f"Imported {len(valid_jobs)} standalone job packages")
        return valid_jobs

    def _import_tool_configs(self, file_path: Path, ecosystem_slug: str) -> List[Dict[str, Any]]:
        """Import tool configurations from YAML file."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            
            if not data:
                logger.warning(f"Empty tool configs file: {file_path}")
                return []
            
            # Handle both single tool config and list of tool configs
            if isinstance(data, dict):
                tool_configs_data = [data]
            elif isinstance(data, list):
                tool_configs_data = data
            else:
                logger.error(f"Invalid tool configs file format: {file_path}")
                return []
            
            valid_tool_configs = []
            for i, tool_config_data in enumerate(tool_configs_data):
                # Automatically assign ecosystem_name based on directory structure
                # This eliminates the need for manual ecosystem_name fields in YAML files
                tool_config_data['ecosystem_name'] = ecosystem_slug
                
                # Validate the tool config data
                validation_result = self.validator.validate_tool_config(tool_config_data)
                if not validation_result.is_valid:
                    logger.error(f"Tool config validation failed for {file_path}[{i}]:")
                    for error in validation_result.errors:
                        logger.error(f"  - {error}")
                    continue
                
                if validation_result.warnings:
                    logger.warning(f"Tool config validation warnings for {file_path}[{i}]:")
                    for warning in validation_result.warnings:
                        logger.warning(f"  - {warning}")
                
                valid_tool_configs.append(tool_config_data)
                logger.info(f"Successfully imported tool config: {tool_config_data.get('tool_name', 'Unknown')} (ecosystem: {ecosystem_slug})")
            
            return valid_tool_configs
            
        except Exception as e:
            logger.error(f"Error importing tool configs from {file_path}: {e}")
            return []
    
    def _import_system_tools(self, file_path: Path) -> List[Dict[str, Any]]:
        """Import system tools from YAML file."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            
            if not data:
                logger.warning(f"Empty system tools file: {file_path}")
                return []
            
            # Handle both single tool and list of tools
            if isinstance(data, dict):
                tools_data = [data]
            elif isinstance(data, list):
                tools_data = data
            else:
                logger.error(f"Invalid system tools file format: {file_path}")
                return []
            
            valid_tools = []
            for i, tool_data in enumerate(tools_data):
                # Validate the system tool data
                validation_result = self.validator.validate_system_tool(tool_data)
                if not validation_result.is_valid:
                    logger.error(f"System tool validation failed for {file_path}[{i}]:")
                    for error in validation_result.errors:
                        logger.error(f"  - {error}")
                    continue
                
                if validation_result.warnings:
                    logger.warning(f"System tool validation warnings for {file_path}[{i}]:")
                    for warning in validation_result.warnings:
                        logger.warning(f"  - {warning}")
                
                valid_tools.append(tool_data)
                logger.info(f"Successfully imported system tool: {tool_data.get('tool_name', 'Unknown')}")
            
            return valid_tools
            
        except Exception as e:
            logger.error(f"Error importing system tools from {file_path}: {e}")
            return []
    
    def validate_all_data(self, data: Dict[str, List[Dict[str, Any]]]) -> ValidationResult:
        """Validate all imported data against schemas."""
        return self.validator.validate_all(data)

    def get_document_metadata(self, ecosystem_slug: str, category: str, filename: str) -> Dict[str, Any]:
        """
        Get document metadata from the package index.

        If using package format, retrieves metadata from documents/index.json.
        Otherwise returns basic inferred metadata.

        Args:
            ecosystem_slug: The ecosystem slug
            category: The document category (folder name)
            filename: The document filename

        Returns:
            Dict with document metadata (title, subtitle, tags, etc.)
        """
        if self._package_reader:
            try:
                doc_index = self._package_reader.get_document_index(ecosystem_slug)
                for doc in doc_index.documents:
                    if doc.filename == filename and doc.category == category:
                        return {
                            "title": doc.title,
                            "subtitle": doc.subtitle,
                            "category": doc.category or category,
                            "tags": doc.tags,
                            "author": doc.author,
                            "post_date": str(doc.post_date) if doc.post_date else None,
                            "summary": doc.summary,
                            "word_count": doc.word_count,
                            "rag_enabled": doc.rag_enabled if doc.rag_enabled is not None else doc_index.default_rag_enabled,
                            "featured": doc.featured,
                            "agent_slug": doc.agent_slug,
                        }
            except Exception as e:
                logger.debug(f"Could not get document metadata from package: {e}")

        # Fallback: infer from filename
        return {
            "title": self._title_from_filename(filename),
            "category": category,
            "rag_enabled": True,
        }

    @staticmethod
    def _title_from_filename(filename: str) -> str:
        """Convert a filename to a human-readable title."""
        stem = Path(filename).stem
        title = stem.replace("_", " ").replace("-", " ")
        if title.isupper():
            title = title.title()
        else:
            title = title.title()
        return title

    def get_document_index(self, ecosystem_slug: str) -> Optional[Any]:
        """
        Get the full document index for an ecosystem.

        Returns the DocumentIndex object if using package format, None otherwise.
        """
        if self._package_reader:
            try:
                return self._package_reader.get_document_index(ecosystem_slug)
            except Exception as e:
                logger.debug(f"Could not get document index: {e}")
        return None

    def get_package_info(self) -> Optional[Dict[str, Any]]:
        """
        Get package information if using package format.

        Returns:
            Dict with package info or None if not using package format
        """
        if self._package_reader:
            manifest = self._package_reader.manifest
            return {
                "package_id": manifest.package_id,
                "display_name": manifest.display_name,
                "version": manifest.version,
                "description": manifest.description,
                "ecosystems": manifest.ecosystems,
                "components": manifest.components,
                "author": manifest.author,
            }
        return None 