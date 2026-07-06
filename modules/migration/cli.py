"""
Ecosystem Migration CLI

Command-line interface for ecosystem export, import, validation, and cleanup.

Usage:
    # Export ecosystem to archive
    python -m modules.migration.cli export --ecosystem-id 1 --output /app/logs/exports

    # Import ecosystem from archive
    python -m modules.migration.cli import --archive /path/to/export.tar.gz --target-slug new-eco

    # Validate archive without importing
    python -m modules.migration.cli validate --archive /path/to/export.tar.gz

    # Dry run import (validates without making changes)
    python -m modules.migration.cli import --archive /path/to/export.tar.gz --dry-run

    # Clean up test data (scan only)
    python -m modules.migration.cli cleanup --dry-run

    # Clean up test data (remove)
    python -m modules.migration.cli cleanup --force
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

# Setup logging before imports
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def cmd_export(args):
    """Export ecosystem to archive."""
    from modules.database import SessionLocal
    from modules.migration import EcosystemMigrator, MigrationOptions

    db = SessionLocal()
    try:
        options = MigrationOptions(
            include_runtime=args.include_runtime,
            include_documents=args.include_documents,
            include_secrets=args.include_secrets,
            include_memories=args.include_memories,
            include_social=args.include_social,
            include_analytics=args.include_analytics,
            redact_pii=args.redact_pii,
            create_archive=not args.no_archive,
        )

        migrator = EcosystemMigrator(db)
        result = migrator.export_ecosystem(
            ecosystem_id=args.ecosystem_id,
            output_dir=args.output,
            options=options,
        )

        if result.success:
            print("\n" + "=" * 60)
            print("EXPORT COMPLETE")
            print("=" * 60)
            print(f"Ecosystem: {result.ecosystem_slug}")
            print(f"Export path: {result.export_path}")
            if result.archive_path:
                print(f"Archive: {result.archive_path}")
            print(f"Duration: {result.duration_seconds:.2f}s")

            if result.statistics:
                print("\nStatistics:")
                _print_stats(result.statistics, indent=2)

            if result.warnings:
                print(f"\nWarnings ({len(result.warnings)}):")
                for warning in result.warnings[:5]:
                    print(f"  - {warning}")
                if len(result.warnings) > 5:
                    print(f"  ... and {len(result.warnings) - 5} more")

            return 0
        else:
            print("\nEXPORT FAILED")
            for error in result.errors:
                print(f"  Error: {error}")
            return 1

    finally:
        db.close()


def cmd_import(args):
    """Import ecosystem from archive."""
    from modules.database import SessionLocal
    from modules.migration import EcosystemMigrator, MigrationOptions
    from modules.import_migration.checkpoint import find_existing_checkpoint

    db = SessionLocal()
    try:
        # Check for existing checkpoint if resuming
        resume_checkpoint = None
        if args.resume:
            # Extract archive to find checkpoint
            from modules.migration import ArchiveManager
            archive_manager = ArchiveManager()
            extract_dir = archive_manager.extract_archive(args.archive)

            checkpoint_path = find_existing_checkpoint(extract_dir / "runtime")
            if checkpoint_path:
                print(f"Found checkpoint: {checkpoint_path}")
                resume_checkpoint = checkpoint_path
            else:
                print("No checkpoint found - starting fresh import")

        options = MigrationOptions(
            include_runtime=args.include_runtime,
            include_documents=args.include_documents,
            include_memories=args.include_memories,
            include_social=args.include_social,
            conflict_mode=args.conflict_mode,
            preserve_timestamps=args.preserve_timestamps,
            trigger_vectorization=args.trigger_vectorization,
            dry_run=args.dry_run,
            enable_checkpoint=args.enable_checkpoint,
            checkpoint_interval=args.checkpoint_interval,
            resume_from_checkpoint=args.resume,
        )

        migrator = EcosystemMigrator(db)
        result = migrator.import_ecosystem(
            archive_path=args.archive,
            target_slug=args.target_slug,
            options=options,
        )

        if result.success:
            print("\n" + "=" * 60)
            if args.dry_run:
                print("DRY RUN VALIDATION PASSED")
            elif args.resume:
                print("IMPORT RESUMED AND COMPLETED")
            else:
                print("IMPORT COMPLETE")
            print("=" * 60)
            print(f"Ecosystem: {result.ecosystem_slug}")
            print(f"Duration: {result.duration_seconds:.2f}s")

            if result.statistics:
                print("\nStatistics:")
                _print_stats(result.statistics, indent=2)

            if result.validation and result.validation.warnings:
                print(f"\nWarnings ({len(result.validation.warnings)}):")
                for warning in result.validation.warnings[:5]:
                    print(f"  - {warning.message}")

            return 0
        else:
            print("\nIMPORT FAILED")
            for error in result.errors:
                print(f"  Error: {error}")

            if result.validation and result.validation.errors:
                print("\nValidation errors:")
                for error in result.validation.errors:
                    print(f"  - {error.message}")

            if args.enable_checkpoint:
                print("\nCheckpoint saved - use --resume to continue from last position")

            return 1

    finally:
        db.close()


def cmd_validate(args):
    """Validate archive or export directory."""
    from modules.migration import MigrationValidator, ArchiveManager

    validator = MigrationValidator()

    if args.archive:
        # Validate archive
        result = validator.validate_archive(args.archive)

        # Also get archive info
        archive_manager = ArchiveManager()
        info = archive_manager.get_archive_info(args.archive)

        print("\n" + "=" * 60)
        print("ARCHIVE VALIDATION")
        print("=" * 60)
        print(f"Archive: {args.archive}")
        print(f"Size: {info.size_bytes / 1024 / 1024:.2f} MB")
        print(f"Files: {info.file_count}")
        print(f"Checksum: {info.checksum}")

    elif args.export_dir:
        # Validate export directory
        result = validator.validate_export(args.export_dir)

        print("\n" + "=" * 60)
        print("EXPORT VALIDATION")
        print("=" * 60)
        print(f"Directory: {args.export_dir}")

    else:
        print("Error: Either --archive or --export-dir is required")
        return 1

    # Print manifest info
    if result.manifest:
        manifest = result.manifest
        print(f"\nManifest:")
        print(f"  Version: {manifest.get('version')}")
        print(f"  Format: {manifest.get('format')}")
        print(f"  Created: {manifest.get('created_at')}")
        if manifest.get('ecosystem'):
            eco = manifest['ecosystem']
            print(f"  Ecosystem: {eco.get('name')} ({eco.get('slug')})")
        if manifest.get('statistics'):
            print(f"\n  Statistics:")
            _print_stats(manifest['statistics'], indent=4)

    # Print validation result
    print(f"\nValidation: {'PASSED' if result.is_valid else 'FAILED'}")

    if result.errors:
        print(f"\nErrors ({len(result.errors)}):")
        for error in result.errors:
            print(f"  [{error.category}] {error.message}")
            if error.file_path:
                print(f"    File: {error.file_path}")

    if result.warnings:
        print(f"\nWarnings ({len(result.warnings)}):")
        for warning in result.warnings:
            print(f"  [{warning.category}] {warning.message}")

    return 0 if result.is_valid else 1


def cmd_list(args):
    """List archive contents."""
    from modules.migration import ArchiveManager

    archive_manager = ArchiveManager()

    if not Path(args.archive).exists():
        print(f"Error: Archive not found: {args.archive}")
        return 1

    contents = archive_manager.list_archive_contents(args.archive)

    print(f"\nArchive contents ({len(contents)} files):")
    for path in sorted(contents):
        print(f"  {path}")

    return 0


def cmd_cleanup(args):
    """Clean up test data from the database."""
    from modules.database import SessionLocal
    from modules.utils.test_data_cleanup import TestDataCleaner

    db = SessionLocal()
    try:
        cleaner = TestDataCleaner(db)

        # Always scan first
        result = cleaner.scan()

        print("\n" + "=" * 60)
        print("TEST DATA SCAN RESULTS")
        print("=" * 60)

        if result.ecosystems_found:
            print(f"\nTest Ecosystems ({len(result.ecosystems_found)}):")
            for eco in result.ecosystems_found:
                print(f"  [{eco['id']}] {eco['name']} (slug: {eco['slug']})")

        if result.agents_found:
            print(f"\nTest Agents ({len(result.agents_found)}):")
            for agent in result.agents_found:
                print(f"  [{agent['id']}] {agent['name']} (model: {agent['model']}, eco: {agent['ecosystem_id']})")

        if result.users_found:
            print(f"\nTest Users ({len(result.users_found)}):")
            for user in result.users_found:
                print(f"  [{user['id']}] {user['email']}")

        total_found = len(result.ecosystems_found) + len(result.agents_found) + len(result.users_found)

        if total_found == 0:
            print("\nNo test data found.")
            return 0

        if args.dry_run:
            print(f"\n[DRY RUN] Would remove {total_found} items.")
            print("Run without --dry-run to actually remove.")
            return 0

        if not args.force:
            # Confirm before deletion
            response = input(f"\nRemove {total_found} items? [y/N]: ")
            if response.lower() != 'y':
                print("Aborted.")
                return 0

        # Actually clean
        result = cleaner.clean(dry_run=False)

        print("\n" + "=" * 60)
        print("CLEANUP COMPLETE")
        print("=" * 60)
        print(f"Ecosystems removed: {result.ecosystems_removed}")
        print(f"Agents removed: {result.agents_removed}")
        print(f"Users removed: {result.users_removed}")
        print(f"Conversations removed: {result.conversations_removed}")
        print(f"Messages removed: {result.messages_removed}")

        if result.errors:
            print(f"\nErrors ({len(result.errors)}):")
            for error in result.errors:
                print(f"  - {error}")
            return 1

        return 0

    finally:
        db.close()


def cmd_checkpoint(args):
    """Show checkpoint status for an import directory."""
    from modules.import_migration.checkpoint import (
        CheckpointManager,
        find_existing_checkpoint,
    )

    import_dir = Path(args.import_dir)

    if not import_dir.exists():
        # Check if it's an archive
        if args.import_dir.endswith(('.tar.gz', '.tgz')):
            from modules.migration import ArchiveManager
            archive_manager = ArchiveManager()
            import_dir = archive_manager.extract_archive(args.import_dir)

    # Find checkpoint
    checkpoint_path = find_existing_checkpoint(import_dir)
    if not checkpoint_path:
        # Try runtime subdirectory
        runtime_dir = import_dir / "runtime"
        if runtime_dir.exists():
            checkpoint_path = find_existing_checkpoint(runtime_dir)

    if not checkpoint_path:
        print(f"No checkpoint found in: {import_dir}")
        return 1

    # Load and display checkpoint
    checkpoint = CheckpointManager(checkpoint_path)
    summary = checkpoint.get_summary()

    print("\n" + "=" * 60)
    print("CHECKPOINT STATUS")
    print("=" * 60)
    print(f"Import ID: {summary['import_id']}")
    print(f"Status: {summary['status']}")
    print(f"Started: {summary['started_at']}")
    print(f"Last updated: {summary['last_updated_at']}")
    print(f"Target ecosystem: {summary['target_ecosystem_id']}")

    if summary.get('entities'):
        print("\nEntity Progress:")
        for entity, progress in summary['entities'].items():
            status_icon = "✓" if progress.get('completed') else "○"
            processed = progress.get('processed', 0)
            skipped = progress.get('skipped', 0)
            errors = progress.get('errors', 0)
            print(f"  {status_icon} {entity}: {processed} processed, {skipped} skipped, {errors} errors")

    print(f"\nTotal errors: {summary.get('total_errors', 0)}")

    if args.clear:
        checkpoint.delete()
        print("\nCheckpoint cleared.")

    return 0


def _print_stats(stats: dict, indent: int = 0) -> None:
    """Print statistics dictionary with indentation."""
    prefix = " " * indent
    for key, value in stats.items():
        if isinstance(value, dict):
            print(f"{prefix}{key}:")
            _print_stats(value, indent + 2)
        else:
            print(f"{prefix}{key}: {value}")


def main():
    parser = argparse.ArgumentParser(
        description="Ecosystem Migration CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Export ecosystem 1 to archive
  python -m modules.migration.cli export -e 1 -o /app/logs/exports

  # Import from archive with new slug
  python -m modules.migration.cli import -a export.tar.gz -t new-ecosystem

  # Validate archive before importing
  python -m modules.migration.cli validate -a export.tar.gz

  # Dry run import to check compatibility
  python -m modules.migration.cli import -a export.tar.gz --dry-run

Conflict Handling:
  # Skip existing entities (default) - reuse what exists, don't modify
  python -m modules.migration.cli import -a export.tar.gz --conflict-mode=skip

  # Overwrite existing entities with imported data
  python -m modules.migration.cli import -a export.tar.gz --overwrite

  # Create new copies of conflicting entities (agent-1, agent-2, etc.)
  python -m modules.migration.cli import -a export.tar.gz --create-new

Checkpointing (for large imports):
  # Resume interrupted import from checkpoint
  python -m modules.migration.cli import -a export.tar.gz --resume

  # Check checkpoint status
  python -m modules.migration.cli checkpoint -d /path/to/extracted/export

  # Clear checkpoint to start fresh
  python -m modules.migration.cli checkpoint -d /path/to/extracted/export --clear
        """
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Export command
    export_parser = subparsers.add_parser("export", help="Export ecosystem to archive")
    export_parser.add_argument(
        "-e", "--ecosystem-id", type=int, required=True,
        help="Ecosystem ID to export"
    )
    export_parser.add_argument(
        "-o", "--output", type=str, default="logs/exports",
        help="Output directory (default: logs/exports)"
    )
    export_parser.add_argument(
        "--no-archive", action="store_true",
        help="Skip archive creation, export directory only"
    )
    export_parser.add_argument(
        "--include-runtime", action="store_true", default=True,
        help="Include runtime data (conversations, memories)"
    )
    export_parser.add_argument(
        "--no-runtime", dest="include_runtime", action="store_false",
        help="Exclude runtime data"
    )
    export_parser.add_argument(
        "--include-documents", action="store_true", default=True,
        help="Include document files"
    )
    export_parser.add_argument(
        "--no-documents", dest="include_documents", action="store_false",
        help="Exclude document files"
    )
    export_parser.add_argument(
        "--include-secrets", action="store_true", default=False,
        help="Include secrets (encrypted values)"
    )
    export_parser.add_argument(
        "--include-memories", action="store_true", default=True,
        help="Include agent memories"
    )
    export_parser.add_argument(
        "--include-social", action="store_true", default=True,
        help="Include social posts/reactions"
    )
    export_parser.add_argument(
        "--include-analytics", action="store_true", default=False,
        help="Include analytics data"
    )
    export_parser.add_argument(
        "--redact-pii", action="store_true", default=False,
        help="Redact personally identifiable information"
    )
    export_parser.set_defaults(func=cmd_export)

    # Import command
    import_parser = subparsers.add_parser("import", help="Import ecosystem from archive")
    import_parser.add_argument(
        "-a", "--archive", type=str, required=True,
        help="Path to archive file"
    )
    import_parser.add_argument(
        "-t", "--target-slug", type=str,
        help="Target ecosystem slug (uses original if not specified)"
    )
    import_parser.add_argument(
        "--conflict-mode", type=str, default="skip",
        choices=["skip", "update", "create_new"],
        help=(
            "How to handle entities that already exist in target: "
            "skip = use existing, don't modify (default); "
            "update = overwrite existing with imported data; "
            "create_new = create copy with unique slug/email"
        )
    )
    import_parser.add_argument(
        "--overwrite", action="store_const", const="update", dest="conflict_mode",
        help="Shorthand for --conflict-mode=update (overwrite existing entities)"
    )
    import_parser.add_argument(
        "--create-new", action="store_const", const="create_new", dest="conflict_mode",
        help="Shorthand for --conflict-mode=create_new (create copies of conflicts)"
    )
    import_parser.add_argument(
        "--dry-run", action="store_true",
        help="Validate without making changes"
    )
    import_parser.add_argument(
        "--include-runtime", action="store_true", default=True,
        help="Include runtime data"
    )
    import_parser.add_argument(
        "--no-runtime", dest="include_runtime", action="store_false",
        help="Exclude runtime data"
    )
    import_parser.add_argument(
        "--include-documents", action="store_true", default=True,
        help="Include document files"
    )
    import_parser.add_argument(
        "--include-memories", action="store_true", default=True,
        help="Include memories"
    )
    import_parser.add_argument(
        "--include-social", action="store_true", default=True,
        help="Include social data"
    )
    import_parser.add_argument(
        "--preserve-timestamps", action="store_true", default=True,
        help="Preserve original timestamps"
    )
    import_parser.add_argument(
        "--trigger-vectorization", action="store_true", default=True,
        help="Queue documents for vectorization after import"
    )
    import_parser.add_argument(
        "--resume", action="store_true",
        help="Resume from checkpoint if previous import was interrupted"
    )
    import_parser.add_argument(
        "--enable-checkpoint", action="store_true", default=True,
        help="Enable checkpointing for resumable imports (default: True)"
    )
    import_parser.add_argument(
        "--no-checkpoint", dest="enable_checkpoint", action="store_false",
        help="Disable checkpointing"
    )
    import_parser.add_argument(
        "--checkpoint-interval", type=int, default=1000,
        help="Save checkpoint every N records (default: 1000)"
    )
    import_parser.set_defaults(func=cmd_import)

    # Validate command
    validate_parser = subparsers.add_parser("validate", help="Validate archive or export")
    validate_parser.add_argument(
        "-a", "--archive", type=str,
        help="Path to archive file"
    )
    validate_parser.add_argument(
        "-d", "--export-dir", type=str,
        help="Path to export directory"
    )
    validate_parser.set_defaults(func=cmd_validate)

    # List command
    list_parser = subparsers.add_parser("list", help="List archive contents")
    list_parser.add_argument(
        "-a", "--archive", type=str, required=True,
        help="Path to archive file"
    )
    list_parser.set_defaults(func=cmd_list)

    # Checkpoint command
    checkpoint_parser = subparsers.add_parser("checkpoint", help="Show/manage import checkpoint")
    checkpoint_parser.add_argument(
        "-d", "--import-dir", type=str, required=True,
        help="Path to import directory or archive"
    )
    checkpoint_parser.add_argument(
        "--clear", action="store_true",
        help="Clear the checkpoint (start fresh on next import)"
    )
    checkpoint_parser.set_defaults(func=cmd_checkpoint)

    # Cleanup command
    cleanup_parser = subparsers.add_parser(
        "cleanup",
        help="Remove test data (test ecosystems, agents with test-model, etc.)"
    )
    cleanup_parser.add_argument(
        "--dry-run", action="store_true",
        help="Scan and report without removing anything"
    )
    cleanup_parser.add_argument(
        "--force", "-f", action="store_true",
        help="Skip confirmation prompt"
    )
    cleanup_parser.set_defaults(func=cmd_cleanup)

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 1

    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
