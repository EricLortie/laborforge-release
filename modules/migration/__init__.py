"""
Ecosystem Migration Module

End-to-end migration orchestrator for exporting and importing ecosystems
between LaborForge environments.

Key Components:
- EcosystemMigrator: Main orchestrator for complete migrations
- ArchiveManager: Create and extract tar.gz archives
- MigrationValidator: Verify export/import integrity

Usage:
    from modules.migration import EcosystemMigrator

    # Export ecosystem to archive
    migrator = EcosystemMigrator(db)
    result = migrator.export_ecosystem(
        ecosystem_id=1,
        output_path="/path/to/exports",
        include_runtime=True,
    )

    # Import ecosystem from archive
    result = migrator.import_ecosystem(
        archive_path="/path/to/export.tar.gz",
        target_slug="new-ecosystem",
        conflict_mode="skip",
    )
"""

from modules.migration.archive_manager import (
    ArchiveManager,
    create_archive,
    extract_archive,
)
from modules.migration.validator import (
    MigrationValidator,
    ValidationResult,
    validate_export,
    validate_import,
)
from modules.migration.migrator import (
    EcosystemMigrator,
    MigrationResult,
    MigrationOptions,
)

__all__ = [
    # Archive Management
    "ArchiveManager",
    "create_archive",
    "extract_archive",
    # Validation
    "MigrationValidator",
    "ValidationResult",
    "validate_export",
    "validate_import",
    # Migration
    "EcosystemMigrator",
    "MigrationResult",
    "MigrationOptions",
]
