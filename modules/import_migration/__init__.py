"""
Ecosystem Import Module

Provides functionality for importing ecosystem data from YAML exports,
enabling round-trip migration between environments.

The import process works with exports created by the yaml_ecosystem_export module.
Seed data is imported via the existing YAMLSeeder, while runtime data and
binary content use specialized importers.

Key Components:
- IDMapper: Resolves entity references during import (slug -> id mapping)
- RuntimeDataImporter: Imports JSONL runtime data (conversations, memories)
- BinaryImporter: Restores documents and files to storage
- CheckpointManager: Tracks import progress for resumable operations

Usage:
    from modules.import_migration import (
        IDMapper,
        RuntimeDataImporter,
        BinaryImporter,
        CheckpointManager,
        import_ecosystem,
    )

    # Import ecosystem from archive
    result = import_ecosystem(
        db=session,
        archive_path="/path/to/export.tar.gz",
        target_slug="new-ecosystem",
        conflict_mode="skip",
    )

    # Resume interrupted import
    importer = RuntimeDataImporter(db, ecosystem_id, import_path, mapper,
                                   options=RuntimeImportOptions(resume_from_checkpoint=True))
    stats = importer.import_all()
"""

from modules.import_migration.id_mapper import IDMapper, EntityRef, ConflictMode
from modules.import_migration.runtime_data_importer import (
    RuntimeDataImporter,
    RuntimeImportOptions,
    RuntimeImportStats,
    import_runtime_data,
)
from modules.import_migration.binary_importer import (
    BinaryImporter,
    BinaryImportOptions,
    BinaryImportStats,
    import_binary_content,
)
from modules.import_migration.checkpoint import (
    CheckpointManager,
    EntityProgress,
    find_existing_checkpoint,
    get_checkpoint_path,
)

__all__ = [
    # ID Mapping
    "IDMapper",
    "EntityRef",
    "ConflictMode",
    # Runtime Import
    "RuntimeDataImporter",
    "RuntimeImportOptions",
    "RuntimeImportStats",
    "import_runtime_data",
    # Binary Import
    "BinaryImporter",
    "BinaryImportOptions",
    "BinaryImportStats",
    "import_binary_content",
    # Checkpointing
    "CheckpointManager",
    "EntityProgress",
    "find_existing_checkpoint",
    "get_checkpoint_path",
]
