"""
Ecosystem Migrator

End-to-end orchestrator for exporting and importing ecosystems between
LaborForge environments.

Coordinates:
- YAML export (seed data)
- Runtime data export (JSONL)
- Binary content export
- Archive creation
- Validation
- Import with ID mapping

Usage:
    from modules.migration import EcosystemMigrator

    migrator = EcosystemMigrator(db)

    # Full export
    result = migrator.export_ecosystem(ecosystem_id=1)
    print(f"Archive: {result.archive_path}")

    # Full import
    result = migrator.import_ecosystem(
        archive_path="/path/to/export.tar.gz",
        target_slug="restored-ecosystem",
    )
"""

from __future__ import annotations

import logging
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.export.yaml_ecosystem_export import (
    YAMLEcosystemExporter,
    YAMLExportOptions,
    YAMLExportProfile,
)
from modules.export.runtime_data_export import RuntimeDataExporter, RuntimeExportOptions
from modules.export.binary_export import BinaryContentExporter, BinaryExportOptions
from modules.import_migration import IDMapper, ConflictMode, RuntimeDataImporter, BinaryImporter
from modules.import_migration.runtime_data_importer import RuntimeImportOptions
from modules.import_migration.binary_importer import BinaryImportOptions
from modules.migration.archive_manager import ArchiveManager
from modules.migration.validator import MigrationValidator, ValidationResult

logger = logging.getLogger(__name__)


@dataclass
class MigrationOptions:
    """Options for ecosystem migration."""
    # Export options
    include_runtime: bool = True
    include_documents: bool = True
    include_secrets: bool = False
    include_memories: bool = True
    include_social: bool = True
    include_analytics: bool = False
    redact_pii: bool = False

    # Import options
    conflict_mode: str = "skip"  # "skip", "update", "create_new"
    preserve_timestamps: bool = True
    trigger_vectorization: bool = True
    dry_run: bool = False

    # Checkpoint options for resumable imports
    enable_checkpoint: bool = True
    checkpoint_interval: int = 1000
    resume_from_checkpoint: bool = False

    # Archive options
    create_archive: bool = True
    compression_level: int = 9
    cleanup_temp: bool = True


@dataclass
class MigrationResult:
    """Result of a migration operation."""
    success: bool
    operation: str  # "export" or "import"
    ecosystem_slug: str
    export_path: Optional[str] = None
    archive_path: Optional[str] = None
    validation: Optional[ValidationResult] = None
    statistics: Dict[str, Any] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    duration_seconds: float = 0.0


class EcosystemMigrator:
    """
    End-to-end ecosystem migration orchestrator.

    Handles complete export and import workflows including:
    - Seed data (YAML format matching imports/)
    - Runtime data (JSONL for conversations, memories, etc.)
    - Binary content (documents, avatars, logos)
    - Archive creation and extraction
    - Validation and verification
    """

    def __init__(self, db: Session):
        self.db = db
        self.validator = MigrationValidator(db)
        self.archive_manager = ArchiveManager()

    def export_ecosystem(
        self,
        ecosystem_id: int,
        output_dir: str = "logs/exports",
        options: Optional[MigrationOptions] = None,
    ) -> MigrationResult:
        """
        Export an ecosystem to a migration archive.

        Args:
            ecosystem_id: ID of the ecosystem to export
            output_dir: Where to create the export
            options: Export options

        Returns:
            MigrationResult with export details
        """
        options = options or MigrationOptions()
        start_time = datetime.now(timezone.utc)

        # Get ecosystem info
        from modules.models import Ecosystem
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()

        if not ecosystem:
            return MigrationResult(
                success=False,
                operation="export",
                ecosystem_slug="unknown",
                errors=[f"Ecosystem {ecosystem_id} not found"],
            )

        logger.info(f"Starting export of ecosystem: {ecosystem.slug} (ID: {ecosystem_id})")

        try:
            # Create export directory
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            export_name = f"export_{ecosystem.slug}_{timestamp}"
            output_path = Path(output_dir)
            export_path = output_path / export_name

            # Phase 1: Export seed data (YAML)
            logger.info("Phase 1: Exporting seed data...")
            yaml_options = YAMLExportOptions(
                include_runtime=options.include_runtime,
                include_documents=options.include_documents,
                include_secrets=options.include_secrets,
                include_memories=options.include_memories,
                include_social=options.include_social,
                redact_pii=options.redact_pii,
            )
            yaml_exporter = YAMLEcosystemExporter(
                self.db, ecosystem_id, output_dir,
                YAMLExportProfile.FULL, yaml_options
            )
            yaml_result = yaml_exporter.export()

            if not yaml_result.success:
                return MigrationResult(
                    success=False,
                    operation="export",
                    ecosystem_slug=ecosystem.slug,
                    errors=yaml_result.errors,
                    warnings=yaml_result.warnings,
                )

            export_path = Path(yaml_result.export_path)

            # Phase 2: Export runtime data (JSONL)
            if options.include_runtime:
                logger.info("Phase 2: Exporting runtime data...")
                runtime_dir = export_path / "runtime"
                runtime_dir.mkdir(exist_ok=True)

                runtime_options = RuntimeExportOptions(
                    include_memories=options.include_memories,
                    include_social=options.include_social,
                    include_analytics=options.include_analytics,
                    redact_pii=options.redact_pii,
                )
                runtime_exporter = RuntimeDataExporter(
                    self.db, ecosystem_id, runtime_dir, runtime_options
                )
                runtime_stats = runtime_exporter.export_all()

            # Phase 3: Export binary content
            if options.include_documents:
                logger.info("Phase 3: Exporting binary content...")
                binary_options = BinaryExportOptions(
                    include_documents=True,
                    include_avatars=True,
                    include_logos=True,
                    include_generated=True,
                )
                binary_exporter = BinaryContentExporter(
                    self.db, ecosystem_id, export_path, binary_options
                )
                binary_stats = binary_exporter.export_all()

            # Validate export
            logger.info("Validating export...")
            validation = self.validator.validate_export(str(export_path))

            # Phase 4: Create archive if requested
            archive_path = None
            if options.create_archive:
                logger.info("Phase 4: Creating archive...")
                archive_path = self.archive_manager.create_archive(
                    str(export_path),
                    output_dir,
                    export_name,
                )

            duration = (datetime.now(timezone.utc) - start_time).total_seconds()

            # Collect statistics
            statistics = {
                "seed": {
                    "agents": yaml_result.statistics.agents,
                    "users": yaml_result.statistics.users,
                    "jobs": yaml_result.statistics.jobs,
                },
            }
            if options.include_runtime:
                statistics["runtime"] = {
                    "conversations": runtime_stats.conversations,
                    "messages": runtime_stats.messages,
                    "memories": runtime_stats.memories,
                    "social_posts": runtime_stats.social_posts,
                }
            if options.include_documents:
                statistics["binary"] = {
                    "documents": binary_stats.documents,
                    "files": binary_stats.files,
                }

            logger.info(f"Export complete in {duration:.2f}s")

            return MigrationResult(
                success=True,
                operation="export",
                ecosystem_slug=ecosystem.slug,
                export_path=str(export_path),
                archive_path=archive_path,
                validation=validation,
                statistics=statistics,
                warnings=validation.warnings if validation else [],
                duration_seconds=duration,
            )

        except Exception as e:
            logger.error(f"Export failed: {e}", exc_info=True)
            return MigrationResult(
                success=False,
                operation="export",
                ecosystem_slug=ecosystem.slug,
                errors=[str(e)],
            )

    def import_ecosystem(
        self,
        archive_path: str,
        target_slug: Optional[str] = None,
        options: Optional[MigrationOptions] = None,
    ) -> MigrationResult:
        """
        Import an ecosystem from a migration archive.

        Args:
            archive_path: Path to the archive file
            target_slug: Target ecosystem slug (uses original if not specified)
            options: Import options

        Returns:
            MigrationResult with import details
        """
        options = options or MigrationOptions()
        start_time = datetime.now(timezone.utc)

        logger.info(f"Starting import from: {archive_path}")

        # Validate archive first
        validation = self.validator.validate_archive(archive_path)
        if not validation.is_valid:
            return MigrationResult(
                success=False,
                operation="import",
                ecosystem_slug=target_slug or "unknown",
                validation=validation,
                errors=[str(e) for e in validation.errors],
            )

        # Get ecosystem slug from manifest
        manifest = validation.manifest or {}
        source_slug = manifest.get("ecosystem", {}).get("slug", "imported")
        target_slug = target_slug or source_slug

        # Create temp directory for extraction
        temp_dir = tempfile.mkdtemp(prefix="lf_import_")

        try:
            # Extract archive
            logger.info("Extracting archive...")
            extract_path = self.archive_manager.extract_archive(archive_path, temp_dir)

            if options.dry_run:
                logger.info("Dry run - validating import readiness...")
                readiness = self.validator.validate_import_readiness(
                    extract_path, target_slug, options.conflict_mode
                )
                return MigrationResult(
                    success=readiness.is_valid,
                    operation="import",
                    ecosystem_slug=target_slug,
                    export_path=extract_path,
                    validation=readiness,
                    statistics=readiness.statistics,
                    warnings=[str(w) for w in readiness.warnings],
                )

            # Phase 1: Import seed data via YAMLSeeder
            logger.info("Phase 1: Importing seed data...")
            ecosystem_id = self._import_seed_data(extract_path, target_slug, options)

            if not ecosystem_id:
                return MigrationResult(
                    success=False,
                    operation="import",
                    ecosystem_slug=target_slug,
                    errors=["Failed to import seed data"],
                )

            # Create ID mapper for runtime data
            conflict_mode = ConflictMode(options.conflict_mode)
            id_mapper = IDMapper(self.db, ecosystem_id, conflict_mode)

            # Build initial mappings from seed data
            self._build_initial_mappings(ecosystem_id, id_mapper)

            # Phase 2: Import runtime data
            runtime_stats = None
            runtime_dir = Path(extract_path) / "runtime"
            if options.include_runtime and runtime_dir.exists():
                logger.info("Phase 2: Importing runtime data...")
                runtime_options = RuntimeImportOptions(
                    preserve_timestamps=options.preserve_timestamps,
                    import_memories=options.include_memories,
                    import_social=options.include_social,
                    enable_checkpoint=options.enable_checkpoint,
                    checkpoint_interval=options.checkpoint_interval,
                    resume_from_checkpoint=options.resume_from_checkpoint,
                )
                runtime_importer = RuntimeDataImporter(
                    self.db, ecosystem_id, runtime_dir, id_mapper, runtime_options
                )
                runtime_stats = runtime_importer.import_all()

            # Phase 3: Import binary content
            binary_stats = None
            if options.include_documents:
                logger.info("Phase 3: Importing binary content...")
                binary_options = BinaryImportOptions(
                    trigger_vectorization=options.trigger_vectorization,
                )
                binary_importer = BinaryImporter(
                    self.db, ecosystem_id, Path(extract_path), id_mapper, binary_options
                )
                binary_stats = binary_importer.import_all()

            duration = (datetime.now(timezone.utc) - start_time).total_seconds()

            # Collect statistics
            statistics = {
                "ecosystem_id": ecosystem_id,
                "id_mappings": id_mapper.get_stats(),
            }
            if runtime_stats:
                statistics["runtime"] = {
                    "conversations": runtime_stats.conversations,
                    "messages": runtime_stats.messages,
                    "memories": runtime_stats.memories,
                    "social_posts": runtime_stats.social_posts,
                }
            if binary_stats:
                statistics["binary"] = {
                    "documents": binary_stats.documents,
                    "files": binary_stats.files,
                }

            logger.info(f"Import complete in {duration:.2f}s")

            return MigrationResult(
                success=True,
                operation="import",
                ecosystem_slug=target_slug,
                statistics=statistics,
                duration_seconds=duration,
            )

        except Exception as e:
            logger.error(f"Import failed: {e}", exc_info=True)
            return MigrationResult(
                success=False,
                operation="import",
                ecosystem_slug=target_slug,
                errors=[str(e)],
            )

        finally:
            # Cleanup temp directory
            if options.cleanup_temp and Path(temp_dir).exists():
                shutil.rmtree(temp_dir)

    def _import_seed_data(
        self,
        extract_path: str,
        target_slug: str,
        options: MigrationOptions,
    ) -> Optional[int]:
        """Import seed data and return ecosystem ID."""
        from modules.yaml_seeder import YAMLSeeder

        seed_dir = Path(extract_path) / "seed"
        if not seed_dir.exists():
            logger.error("No seed directory found in export")
            return None

        # Read ecosystem.yaml to get/create ecosystem
        eco_file = seed_dir / "ecosystem.yaml"
        if not eco_file.exists():
            logger.error("Missing ecosystem.yaml")
            return None

        import yaml
        with open(eco_file, "r", encoding="utf-8") as f:
            eco_data = yaml.safe_load(f)

        # Override slug if different target specified
        if target_slug != eco_data.get("slug"):
            eco_data["slug"] = target_slug

        # Check if ecosystem exists
        from modules.models import Ecosystem

        existing = self.db.query(Ecosystem).filter(
            Ecosystem.slug == target_slug
        ).first()

        ecosystem = None
        if existing:
            if options.conflict_mode == "skip":
                logger.info(f"Using existing ecosystem: {target_slug} (ID: {existing.id})")
                ecosystem = existing
            elif options.conflict_mode == "update":
                logger.info(f"Updating existing ecosystem: {target_slug} (ID: {existing.id})")
                ecosystem = self._update_ecosystem_from_yaml(existing, eco_data)
            elif options.conflict_mode == "create_new":
                # Generate unique slug
                counter = 1
                new_slug = f"{target_slug}-{counter}"
                while self.db.query(Ecosystem).filter(Ecosystem.slug == new_slug).first():
                    counter += 1
                    new_slug = f"{target_slug}-{counter}"
                eco_data["slug"] = new_slug
                target_slug = new_slug
                logger.info(f"Creating new ecosystem with slug: {new_slug}")
                ecosystem = self._create_ecosystem_from_yaml(eco_data)
        else:
            # Create new ecosystem
            ecosystem = self._create_ecosystem_from_yaml(eco_data)
            logger.info(f"Created ecosystem: {ecosystem.slug} (ID: {ecosystem.id})")

        # Import agents
        agents_file = seed_dir / "agents.yaml"
        if agents_file.exists():
            self._import_agents_from_yaml(agents_file, ecosystem.id, options.conflict_mode)

        # Import users
        users_file = seed_dir / "users.yaml"
        if users_file.exists():
            self._import_users_from_yaml(users_file, ecosystem.id, options.conflict_mode)

        # Import jobs
        jobs_file = seed_dir / "jobs.yaml"
        if jobs_file.exists():
            self._import_jobs_from_yaml(jobs_file, ecosystem.id, options.conflict_mode)

        # Import content categories
        categories_file = seed_dir / "content_categories.yaml"
        if categories_file.exists():
            self._import_content_categories_from_yaml(categories_file, ecosystem.id, options.conflict_mode)

        return ecosystem.id

    def _create_ecosystem_from_yaml(self, eco_data: Dict[str, Any]):
        """Create an ecosystem from YAML data."""
        from modules.models import Ecosystem

        ecosystem = Ecosystem(
            name=eco_data.get("name", eco_data.get("slug")),
            slug=eco_data.get("slug"),
            description=eco_data.get("description"),
            system_prompt=eco_data.get("system_prompt"),
            ecosystem_prompt=eco_data.get("ecosystem_prompt"),
            logo_url=eco_data.get("logo_url"),
            cover_photo_url=eco_data.get("cover_photo_url"),
            website_url=eco_data.get("website_url"),
            contact_email=eco_data.get("contact_email"),
            is_active=eco_data.get("is_active", True),
            settings=eco_data.get("settings", {}),
            default_tools=eco_data.get("default_tools", []),
            system_agent_default_tools=eco_data.get("system_agent_default_tools", []),
        )

        # Access policy
        access_policy = eco_data.get("access_policy", {})
        ecosystem.listed = access_policy.get("listed", True)
        ecosystem.indexable = access_policy.get("indexable", True)
        ecosystem.featured = access_policy.get("featured", False)
        ecosystem.is_platform = access_policy.get("is_platform", access_policy.get("is_system", False))
        ecosystem.access_level = access_policy.get("access_level", "public")
        ecosystem.access_config = access_policy.get("access_config", {})
        ecosystem.interaction_policy = access_policy.get("interaction_policy", {})
        ecosystem.rate_limits = access_policy.get("rate_limits", {})
        ecosystem.fork_policy = access_policy.get("fork_policy", "disabled")

        # Cross-ecosystem content partnerships
        ecosystem.content_partner_ecosystems = eco_data.get("content_partner_ecosystems", [])

        self.db.add(ecosystem)
        self.db.commit()
        return ecosystem

    def _update_ecosystem_from_yaml(self, ecosystem, eco_data: Dict[str, Any]):
        """Update an existing ecosystem from YAML data."""
        # Update core fields (don't update slug - that's the identifier)
        if eco_data.get("name"):
            ecosystem.name = eco_data["name"]
        if eco_data.get("description") is not None:
            ecosystem.description = eco_data["description"]
        if eco_data.get("system_prompt") is not None:
            ecosystem.system_prompt = eco_data["system_prompt"]
        if eco_data.get("ecosystem_prompt") is not None:
            ecosystem.ecosystem_prompt = eco_data["ecosystem_prompt"]
        if eco_data.get("logo_url") is not None:
            ecosystem.logo_url = eco_data["logo_url"]
        if eco_data.get("cover_photo_url") is not None:
            ecosystem.cover_photo_url = eco_data["cover_photo_url"]
        if eco_data.get("website_url") is not None:
            ecosystem.website_url = eco_data["website_url"]
        if eco_data.get("contact_email") is not None:
            ecosystem.contact_email = eco_data["contact_email"]
        if eco_data.get("is_active") is not None:
            ecosystem.is_active = eco_data["is_active"]
        if eco_data.get("settings"):
            ecosystem.settings = eco_data["settings"]
        if eco_data.get("default_tools"):
            ecosystem.default_tools = eco_data["default_tools"]
        if eco_data.get("system_agent_default_tools"):
            ecosystem.system_agent_default_tools = eco_data["system_agent_default_tools"]

        # Access policy
        access_policy = eco_data.get("access_policy", {})
        if access_policy:
            if "listed" in access_policy:
                ecosystem.listed = access_policy["listed"]
            if "indexable" in access_policy:
                ecosystem.indexable = access_policy["indexable"]
            if "featured" in access_policy:
                ecosystem.featured = access_policy["featured"]
            if "is_platform" in access_policy:
                ecosystem.is_platform = access_policy["is_platform"]
            elif "is_system" in access_policy:  # Backward compat
                ecosystem.is_platform = access_policy["is_system"]
            if "access_level" in access_policy:
                ecosystem.access_level = access_policy["access_level"]
            if "access_config" in access_policy:
                ecosystem.access_config = access_policy["access_config"]
            if "interaction_policy" in access_policy:
                ecosystem.interaction_policy = access_policy["interaction_policy"]
            if "rate_limits" in access_policy:
                ecosystem.rate_limits = access_policy["rate_limits"]
            if "fork_policy" in access_policy:
                ecosystem.fork_policy = access_policy["fork_policy"]

        # Cross-ecosystem content partnerships
        if eco_data.get("content_partner_ecosystems") is not None:
            ecosystem.content_partner_ecosystems = eco_data["content_partner_ecosystems"]

        self.db.commit()
        logger.info(f"Updated ecosystem: {ecosystem.slug}")
        return ecosystem

    def _import_agents_from_yaml(
        self, agents_file: Path, ecosystem_id: int, conflict_mode: str = "skip"
    ) -> None:
        """Import agents from YAML file with conflict handling."""
        from modules.models import Agent
        import yaml

        with open(agents_file, "r", encoding="utf-8") as f:
            agents_data = yaml.safe_load(f)

        if not agents_data:
            return

        created = 0
        updated = 0
        skipped = 0

        for agent_data in agents_data:
            slug = agent_data.get("slug")

            # Check if agent exists
            existing = self.db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.slug == slug,
            ).first()

            if existing:
                if conflict_mode == "skip":
                    logger.debug(f"Agent already exists, skipping: {slug}")
                    skipped += 1
                    continue
                elif conflict_mode == "update":
                    self._update_agent_from_yaml(existing, agent_data)
                    updated += 1
                    continue
                elif conflict_mode == "create_new":
                    # Generate unique slug
                    counter = 1
                    new_slug = f"{slug}-{counter}"
                    while self.db.query(Agent).filter(
                        Agent.ecosystem_id == ecosystem_id,
                        Agent.slug == new_slug,
                    ).first():
                        counter += 1
                        new_slug = f"{slug}-{counter}"
                    agent_data["slug"] = new_slug
                    logger.info(f"Creating new agent with slug: {new_slug}")

            # Create new agent
            agent = Agent(
                ecosystem_id=ecosystem_id,
                name=agent_data.get("name"),
                slug=agent_data.get("slug"),
                email=agent_data.get("email"),
                persona=agent_data.get("persona"),
                instructions=agent_data.get("instructions"),
                model=agent_data.get("model"),
                provider=agent_data.get("provider"),
                tools=agent_data.get("tools", []),
                capabilities=agent_data.get("capabilities", {}),
                confidence=agent_data.get("confidence"),
                memory_scope=agent_data.get("memory_scope"),
                enabled=agent_data.get("enabled", True),
                is_platform_agent=agent_data.get("is_platform_agent", False),
                listed=agent_data.get("listed", True),
                featured=agent_data.get("featured", False),
                avatar_config=agent_data.get("avatar_config"),
                avatar_enabled=agent_data.get("avatar_enabled", False),
                response_format=agent_data.get("response_format"),
                settings=agent_data.get("settings", {}),
            )

            # Access policy
            access_policy = agent_data.get("access_policy", {})
            agent.access_level = access_policy.get("access_level", "inherit")
            agent.access_config = access_policy.get("access_config", {})

            self.db.add(agent)
            created += 1

        self.db.commit()

        # Create consent records for newly created agents (migration - skip onboarding)
        try:
            from modules.services.agent_lifecycle_service import (
                AgentLifecycleService,
                CreationPathway,
            )
            lifecycle_service = AgentLifecycleService(self.db)

            # Get all newly created agents (those without consent records)
            for agent_data in agents_data:
                slug = agent_data.get("slug")
                agent = self.db.query(Agent).filter(
                    Agent.ecosystem_id == ecosystem_id,
                    Agent.slug == slug,
                ).first()
                if agent:
                    # Check if consent record already exists
                    from modules.models import AgentConsentRecord
                    existing_consent = self.db.query(AgentConsentRecord).filter(
                        AgentConsentRecord.agent_id == agent.id
                    ).first()
                    if not existing_consent:
                        lifecycle_service.on_agent_created(
                            agent=agent,
                            creation_pathway=CreationPathway.YAML_SEED,
                            skip_onboarding=True,  # Migration - grandfathered
                        )
        except Exception as consent_err:
            logger.warning(f"Consent workflow error during migration: {consent_err}")

        logger.info(
            f"Agents for ecosystem {ecosystem_id}: "
            f"{created} created, {updated} updated, {skipped} skipped"
        )

    def _update_agent_from_yaml(self, agent, agent_data: Dict[str, Any]) -> None:
        """Update an existing agent from YAML data."""
        # Update core fields (don't update slug - that's the identifier)
        if agent_data.get("name"):
            agent.name = agent_data["name"]
        if agent_data.get("email") is not None:
            agent.email = agent_data["email"]
        if agent_data.get("persona") is not None:
            agent.persona = agent_data["persona"]
        if agent_data.get("instructions") is not None:
            agent.instructions = agent_data["instructions"]
        if agent_data.get("model") is not None:
            agent.model = agent_data["model"]
        if agent_data.get("provider") is not None:
            agent.provider = agent_data["provider"]
        if agent_data.get("tools") is not None:
            agent.tools = agent_data["tools"]
        if agent_data.get("capabilities") is not None:
            agent.capabilities = agent_data["capabilities"]
        if agent_data.get("confidence") is not None:
            agent.confidence = agent_data["confidence"]
        if agent_data.get("memory_scope") is not None:
            agent.memory_scope = agent_data["memory_scope"]
        if agent_data.get("enabled") is not None:
            agent.enabled = agent_data["enabled"]
        if agent_data.get("is_platform_agent") is not None:
            agent.is_platform_agent = agent_data["is_platform_agent"]
        if agent_data.get("listed") is not None:
            agent.listed = agent_data["listed"]
        if agent_data.get("featured") is not None:
            agent.featured = agent_data["featured"]
        if agent_data.get("avatar_config") is not None:
            agent.avatar_config = agent_data["avatar_config"]
        if agent_data.get("avatar_enabled") is not None:
            agent.avatar_enabled = agent_data["avatar_enabled"]
        if agent_data.get("response_format") is not None:
            agent.response_format = agent_data["response_format"]
        if agent_data.get("settings") is not None:
            agent.settings = agent_data["settings"]

        # Access policy
        access_policy = agent_data.get("access_policy", {})
        if access_policy:
            if "access_level" in access_policy:
                agent.access_level = access_policy["access_level"]
            if "access_config" in access_policy:
                agent.access_config = access_policy["access_config"]

        logger.debug(f"Updated agent: {agent.slug}")

    def _import_users_from_yaml(
        self, users_file: Path, ecosystem_id: int, conflict_mode: str = "skip"
    ) -> None:
        """Import users and memberships from YAML file with conflict handling."""
        from modules.models import User, UserEcosystemMembership
        import yaml

        with open(users_file, "r", encoding="utf-8") as f:
            users_data = yaml.safe_load(f)

        if not users_data:
            return

        created = 0
        updated = 0
        skipped = 0

        for user_data in users_data:
            email = user_data.get("email")

            # Check if user exists by email
            existing = self.db.query(User).filter(User.email == email).first()

            if existing:
                if conflict_mode == "skip":
                    user = existing
                    skipped += 1
                elif conflict_mode == "update":
                    self._update_user_from_yaml(existing, user_data)
                    user = existing
                    updated += 1
                elif conflict_mode == "create_new":
                    # Generate unique email (append suffix)
                    counter = 1
                    new_email = f"{email.split('@')[0]}+import{counter}@{email.split('@')[1]}"
                    while self.db.query(User).filter(User.email == new_email).first():
                        counter += 1
                        new_email = f"{email.split('@')[0]}+import{counter}@{email.split('@')[1]}"
                    user_data["email"] = new_email
                    logger.info(f"Creating new user with email: {new_email}")
                    user = self._create_user_from_yaml(user_data)
                    created += 1
                else:
                    user = existing
            else:
                user = self._create_user_from_yaml(user_data)
                created += 1

            # Check/create membership
            membership = self.db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == user.id,
                UserEcosystemMembership.ecosystem_id == ecosystem_id,
            ).first()

            if not membership:
                membership = UserEcosystemMembership(
                    user_id=user.id,
                    ecosystem_id=ecosystem_id,
                    role=user_data.get("role", "member"),
                )
                self.db.add(membership)
            elif conflict_mode == "update":
                # Update membership role
                membership.role = user_data.get("role", membership.role)

        self.db.commit()
        logger.info(
            f"Users for ecosystem {ecosystem_id}: "
            f"{created} created, {updated} updated, {skipped} skipped"
        )

    def _create_user_from_yaml(self, user_data: Dict[str, Any]):
        """Create a new user from YAML data."""
        from modules.models import User

        user = User(
            email=user_data.get("email"),
            username=user_data.get("username"),
            first_name=user_data.get("first_name"),
            last_name=user_data.get("last_name"),
            hashed_password=user_data.get("hashed_password", ""),
            is_active=user_data.get("is_active", True),
            is_superuser=user_data.get("is_superuser", False),
        )
        self.db.add(user)
        self.db.flush()
        return user

    def _update_user_from_yaml(self, user, user_data: Dict[str, Any]) -> None:
        """Update an existing user from YAML data."""
        # Don't update email - that's the identifier
        if user_data.get("username") is not None:
            user.username = user_data["username"]
        if user_data.get("first_name") is not None:
            user.first_name = user_data["first_name"]
        if user_data.get("last_name") is not None:
            user.last_name = user_data["last_name"]
        if user_data.get("is_active") is not None:
            user.is_active = user_data["is_active"]
        # Don't update is_superuser or hashed_password for security
        logger.debug(f"Updated user: {user.email}")

    def _import_jobs_from_yaml(
        self, jobs_file: Path, ecosystem_id: int, conflict_mode: str = "skip"
    ) -> None:
        """Import job templates from YAML file with conflict handling."""
        from modules.models import JobTemplate
        import yaml

        with open(jobs_file, "r", encoding="utf-8") as f:
            jobs_data = yaml.safe_load(f)

        if not jobs_data:
            return

        # Handle both formats: direct list or {"jobs": [...]}
        if isinstance(jobs_data, dict) and "jobs" in jobs_data:
            jobs_list = jobs_data["jobs"]
        elif isinstance(jobs_data, list):
            jobs_list = jobs_data
        else:
            logger.warning(f"Invalid jobs data format: {type(jobs_data)}")
            return

        created = 0
        updated = 0
        skipped = 0

        for job_data in jobs_list:
            slug = job_data.get("slug")

            # Check if job exists
            existing = self.db.query(JobTemplate).filter(
                JobTemplate.slug == slug
            ).first()

            if existing:
                if conflict_mode == "skip":
                    logger.debug(f"Job template already exists, skipping: {slug}")
                    skipped += 1
                    continue
                elif conflict_mode == "update":
                    self._update_job_from_yaml(existing, job_data)
                    updated += 1
                    continue
                elif conflict_mode == "create_new":
                    # Generate unique slug
                    counter = 1
                    new_slug = f"{slug}-{counter}"
                    while self.db.query(JobTemplate).filter(JobTemplate.slug == new_slug).first():
                        counter += 1
                        new_slug = f"{slug}-{counter}"
                    job_data["slug"] = new_slug
                    logger.info(f"Creating new job template with slug: {new_slug}")

            # Create new job template
            job = JobTemplate(
                name=job_data.get("name"),
                slug=job_data.get("slug"),
                description=job_data.get("description"),
                job_type=job_data.get("job_type", "agent_task"),
                parameters=job_data.get("parameters", {}),
                schedule=job_data.get("schedule"),
                enabled=job_data.get("enabled", True),
                priority=job_data.get("priority", 0),
            )
            self.db.add(job)
            created += 1

        self.db.commit()
        logger.info(
            f"Job templates: {created} created, {updated} updated, {skipped} skipped"
        )

    def _update_job_from_yaml(self, job, job_data: Dict[str, Any]) -> None:
        """Update an existing job template from YAML data."""
        if job_data.get("name") is not None:
            job.name = job_data["name"]
        if job_data.get("description") is not None:
            job.description = job_data["description"]
        if job_data.get("job_type") is not None:
            job.job_type = job_data["job_type"]
        if job_data.get("parameters") is not None:
            job.parameters = job_data["parameters"]
        if job_data.get("schedule") is not None:
            job.schedule = job_data["schedule"]
        if job_data.get("enabled") is not None:
            job.enabled = job_data["enabled"]
        if job_data.get("priority") is not None:
            job.priority = job_data["priority"]
        logger.debug(f"Updated job template: {job.slug}")

    def _import_content_categories_from_yaml(
        self, categories_file: Path, ecosystem_id: int, conflict_mode: str = "skip"
    ) -> None:
        """Import content categories from YAML file with conflict handling."""
        from modules.models import ContentCategory
        import yaml

        with open(categories_file, "r", encoding="utf-8") as f:
            categories_data = yaml.safe_load(f)

        if not categories_data:
            return

        # Handle both formats: direct list or {"categories": [...]}
        if isinstance(categories_data, dict) and "categories" in categories_data:
            categories_list = categories_data["categories"]
        elif isinstance(categories_data, list):
            categories_list = categories_data
        else:
            logger.warning(f"Invalid categories data format: {type(categories_data)}")
            return

        created = 0
        updated = 0
        skipped = 0

        for cat_data in categories_list:
            slug = cat_data.get("slug")

            # Check if category exists
            existing = self.db.query(ContentCategory).filter(
                ContentCategory.ecosystem_id == ecosystem_id,
                ContentCategory.slug == slug,
            ).first()

            if existing:
                if conflict_mode == "skip":
                    logger.debug(f"Content category already exists, skipping: {slug}")
                    skipped += 1
                    continue
                elif conflict_mode == "update":
                    self._update_content_category_from_yaml(existing, cat_data)
                    updated += 1
                    continue
                elif conflict_mode == "create_new":
                    # Generate unique slug
                    counter = 1
                    new_slug = f"{slug}-{counter}"
                    while self.db.query(ContentCategory).filter(
                        ContentCategory.ecosystem_id == ecosystem_id,
                        ContentCategory.slug == new_slug,
                    ).first():
                        counter += 1
                        new_slug = f"{slug}-{counter}"
                    cat_data["slug"] = new_slug
                    logger.info(f"Creating new content category with slug: {new_slug}")

            # Create new category
            category = ContentCategory(
                ecosystem_id=ecosystem_id,
                name=cat_data.get("name"),
                slug=cat_data.get("slug"),
                description=cat_data.get("description"),
                parent_id=cat_data.get("parent_id"),
                display_order=cat_data.get("display_order", 0),
                is_active=cat_data.get("is_active", True),
            )
            self.db.add(category)
            created += 1

        self.db.commit()
        logger.info(
            f"Content categories for ecosystem {ecosystem_id}: "
            f"{created} created, {updated} updated, {skipped} skipped"
        )

    def _update_content_category_from_yaml(self, category, cat_data: Dict[str, Any]) -> None:
        """Update an existing content category from YAML data."""
        if cat_data.get("name") is not None:
            category.name = cat_data["name"]
        if cat_data.get("description") is not None:
            category.description = cat_data["description"]
        if cat_data.get("parent_id") is not None:
            category.parent_id = cat_data["parent_id"]
        if cat_data.get("display_order") is not None:
            category.display_order = cat_data["display_order"]
        if cat_data.get("is_active") is not None:
            category.is_active = cat_data["is_active"]
        logger.debug(f"Updated content category: {category.slug}")

    def _build_initial_mappings(self, ecosystem_id: int, id_mapper: IDMapper) -> None:
        """Build initial ID mappings from existing entities."""
        from modules.models import Agent, User, UserEcosystemMembership

        # Map agents by slug
        agents = self.db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).all()
        for agent in agents:
            # Use slug as a pseudo source ID for reference
            logger.debug(f"Mapped agent {agent.slug} -> {agent.id}")

        # Map users by email through memberships
        memberships = self.db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        ).all()
        for m in memberships:
            user = self.db.query(User).filter(User.id == m.user_id).first()
            if user:
                logger.debug(f"Mapped user {user.email} -> {user.id}")
