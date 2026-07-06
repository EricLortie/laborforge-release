"""
Migration Validator

Validates export archives and import readiness for ecosystem migration.

Checks:
- Archive structure and required files
- Manifest integrity and format
- File checksums
- Schema compatibility
- Target environment readiness

Usage:
    from modules.migration import MigrationValidator

    validator = MigrationValidator()

    # Validate export
    result = validator.validate_export("/path/to/export")

    # Validate archive before import
    result = validator.validate_archive("/path/to/archive.tar.gz")
"""

from __future__ import annotations

import hashlib
import json
import logging
import tarfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import yaml
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass
class ValidationIssue:
    """A single validation issue."""
    severity: str  # "error", "warning", "info"
    category: str  # "structure", "checksum", "schema", "compatibility"
    message: str
    file_path: Optional[str] = None
    details: Optional[Dict[str, Any]] = None


@dataclass
class ValidationResult:
    """Result of validation."""
    is_valid: bool
    issues: List[ValidationIssue] = field(default_factory=list)
    manifest: Optional[Dict[str, Any]] = None
    statistics: Dict[str, Any] = field(default_factory=dict)

    @property
    def errors(self) -> List[ValidationIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> List[ValidationIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    def add_error(self, category: str, message: str, file_path: str = None, details: dict = None):
        self.issues.append(ValidationIssue("error", category, message, file_path, details))

    def add_warning(self, category: str, message: str, file_path: str = None, details: dict = None):
        self.issues.append(ValidationIssue("warning", category, message, file_path, details))

    def add_info(self, category: str, message: str, file_path: str = None, details: dict = None):
        self.issues.append(ValidationIssue("info", category, message, file_path, details))


class MigrationValidator:
    """
    Validates ecosystem exports and imports.

    Performs structural validation, checksum verification, and
    compatibility checks for ecosystem migration.
    """

    # Required seed files
    REQUIRED_SEED_FILES = {"ecosystem.yaml", "agents.yaml"}
    OPTIONAL_SEED_FILES = {"users.yaml", "jobs.yaml", "social_rooms.yaml", "content_categories.yaml"}

    # Supported format versions
    SUPPORTED_VERSIONS = {"1.0", "2.0"}

    def __init__(self, db: Optional[Session] = None):
        """
        Initialize validator.

        Args:
            db: Optional database session for target environment checks
        """
        self.db = db

    def validate_export(self, export_dir: str) -> ValidationResult:
        """
        Validate an export directory.

        Args:
            export_dir: Path to the export directory

        Returns:
            ValidationResult with issues found
        """
        result = ValidationResult(is_valid=True)
        export_path = Path(export_dir)

        if not export_path.exists():
            result.add_error("structure", f"Export directory not found: {export_dir}")
            result.is_valid = False
            return result

        # Check manifest
        manifest_path = export_path / "manifest.yaml"
        if manifest_path.exists():
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    result.manifest = yaml.safe_load(f)
                self._validate_manifest(result)
            except Exception as e:
                result.add_error("structure", f"Invalid manifest: {e}", "manifest.yaml")
        else:
            result.add_error("structure", "Missing manifest.yaml")

        # Check directory structure
        self._validate_export_structure(export_path, result)

        # Verify checksums
        if result.manifest and result.manifest.get("files"):
            self._verify_checksums(export_path, result)

        # Collect statistics
        result.statistics = self._collect_export_stats(export_path)

        result.is_valid = len(result.errors) == 0
        return result

    def validate_archive(self, archive_path: str) -> ValidationResult:
        """
        Validate a tar.gz archive without extracting.

        Args:
            archive_path: Path to the archive file

        Returns:
            ValidationResult with issues found
        """
        result = ValidationResult(is_valid=True)
        archive_file = Path(archive_path)

        if not archive_file.exists():
            result.add_error("structure", f"Archive not found: {archive_path}")
            result.is_valid = False
            return result

        if not tarfile.is_tarfile(archive_path):
            result.add_error("structure", "Not a valid tar archive")
            result.is_valid = False
            return result

        try:
            with tarfile.open(archive_path, "r:gz") as tar:
                members = {m.name for m in tar.getmembers()}

                # Check for manifest
                if "manifest.yaml" in members:
                    manifest_member = tar.getmember("manifest.yaml")
                    manifest_file = tar.extractfile(manifest_member)
                    if manifest_file:
                        result.manifest = yaml.safe_load(manifest_file.read().decode("utf-8"))
                        self._validate_manifest(result)
                else:
                    result.add_error("structure", "Missing manifest.yaml in archive")

                # Check required structure
                self._validate_archive_structure(members, result)

                # Collect statistics
                result.statistics = {
                    "file_count": len(members),
                    "archive_size_bytes": archive_file.stat().st_size,
                }

        except tarfile.TarError as e:
            result.add_error("structure", f"Error reading archive: {e}")

        result.is_valid = len(result.errors) == 0
        return result

    def validate_import_readiness(
        self,
        export_dir: str,
        target_slug: str,
        conflict_mode: str = "skip",
    ) -> ValidationResult:
        """
        Validate readiness to import into target environment.

        Args:
            export_dir: Path to the extracted export
            target_slug: Target ecosystem slug
            conflict_mode: How to handle conflicts ("skip", "update", "create_new")

        Returns:
            ValidationResult with compatibility issues
        """
        result = ValidationResult(is_valid=True)

        if not self.db:
            result.add_warning(
                "compatibility",
                "No database session provided, skipping target environment checks"
            )
            return result

        # First validate the export itself
        export_result = self.validate_export(export_dir)
        result.issues.extend(export_result.issues)
        result.manifest = export_result.manifest

        if not export_result.is_valid:
            result.is_valid = False
            return result

        # Check target ecosystem
        from modules.models import Ecosystem

        existing = self.db.query(Ecosystem).filter(Ecosystem.slug == target_slug).first()

        if existing:
            if conflict_mode == "skip":
                result.add_info(
                    "compatibility",
                    f"Ecosystem '{target_slug}' already exists, will use existing"
                )
            elif conflict_mode == "update":
                result.add_warning(
                    "compatibility",
                    f"Ecosystem '{target_slug}' will be updated with imported data"
                )
            elif conflict_mode == "create_new":
                result.add_info(
                    "compatibility",
                    f"Ecosystem '{target_slug}' exists, will create with new slug"
                )
        else:
            result.add_info(
                "compatibility",
                f"Ecosystem '{target_slug}' does not exist, will be created"
            )

        # Check for version compatibility
        if result.manifest:
            version = result.manifest.get("version", "1.0")
            if version not in self.SUPPORTED_VERSIONS:
                result.add_warning(
                    "compatibility",
                    f"Export version {version} may not be fully compatible"
                )

        result.is_valid = len(result.errors) == 0
        return result

    def _validate_manifest(self, result: ValidationResult) -> None:
        """Validate manifest content."""
        manifest = result.manifest

        if not manifest:
            result.add_error("structure", "Empty manifest")
            return

        # Check required fields
        required_fields = ["version", "format", "created_at", "ecosystem"]
        for field in required_fields:
            if field not in manifest:
                result.add_error("structure", f"Missing required manifest field: {field}")

        # Check version
        version = manifest.get("version")
        if version and version not in self.SUPPORTED_VERSIONS:
            result.add_warning("compatibility", f"Unknown export version: {version}")

        # Check format
        expected_format = "laborforge-ecosystem-yaml-export"
        if manifest.get("format") != expected_format:
            result.add_warning("compatibility", f"Unexpected format: {manifest.get('format')}")

        # Check ecosystem info
        ecosystem = manifest.get("ecosystem", {})
        if not ecosystem.get("slug"):
            result.add_warning("structure", "Manifest missing ecosystem slug")

    def _validate_export_structure(self, export_path: Path, result: ValidationResult) -> None:
        """Validate export directory structure."""
        seed_dir = export_path / "seed"

        if not seed_dir.exists():
            result.add_error("structure", "Missing seed/ directory")
            return

        # Check required seed files
        for filename in self.REQUIRED_SEED_FILES:
            file_path = seed_dir / filename
            if not file_path.exists():
                result.add_error("structure", f"Missing required file: seed/{filename}")

        # Check optional files and warn if missing
        for filename in self.OPTIONAL_SEED_FILES:
            file_path = seed_dir / filename
            if not file_path.exists():
                result.add_info("structure", f"Optional file not present: seed/{filename}")

        # Validate YAML files
        for yaml_file in seed_dir.glob("*.yaml"):
            try:
                with open(yaml_file, "r", encoding="utf-8") as f:
                    yaml.safe_load(f)
            except yaml.YAMLError as e:
                result.add_error("structure", f"Invalid YAML: {e}", str(yaml_file.name))

    def _validate_archive_structure(self, members: Set[str], result: ValidationResult) -> None:
        """Validate archive structure from member list."""
        # Check for seed directory
        has_seed = any(m.startswith("seed/") for m in members)
        if not has_seed:
            result.add_error("structure", "Archive missing seed/ directory")

        # Check required seed files
        for filename in self.REQUIRED_SEED_FILES:
            path = f"seed/{filename}"
            if path not in members:
                result.add_error("structure", f"Missing required file: {path}")

    def _verify_checksums(self, export_path: Path, result: ValidationResult) -> None:
        """Verify file checksums from manifest."""
        manifest = result.manifest
        files_info = manifest.get("files", [])

        for file_info in files_info:
            if not isinstance(file_info, dict):
                continue

            file_path = file_info.get("path")
            expected_checksum = file_info.get("checksum")

            if not file_path or not expected_checksum:
                continue

            full_path = export_path / file_path
            if not full_path.exists():
                result.add_warning("checksum", f"File not found for checksum: {file_path}")
                continue

            actual_checksum = self._calculate_checksum(full_path)
            if actual_checksum != expected_checksum:
                result.add_warning(
                    "checksum",
                    f"Checksum mismatch for {file_path}",
                    file_path,
                    {"expected": expected_checksum, "actual": actual_checksum}
                )

    def _calculate_checksum(self, path: Path) -> str:
        """Calculate SHA256 checksum of a file."""
        sha256_hash = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                sha256_hash.update(chunk)
        return f"sha256:{sha256_hash.hexdigest()}"

    def _collect_export_stats(self, export_path: Path) -> Dict[str, Any]:
        """Collect statistics about an export."""
        stats = {
            "total_files": 0,
            "total_size_bytes": 0,
            "seed_files": 0,
            "runtime_files": 0,
            "document_files": 0,
            "other_files": 0,
        }

        for file_path in export_path.rglob("*"):
            if file_path.is_file():
                stats["total_files"] += 1
                stats["total_size_bytes"] += file_path.stat().st_size

                rel_path = str(file_path.relative_to(export_path))
                if rel_path.startswith("seed/"):
                    stats["seed_files"] += 1
                elif rel_path.startswith("runtime/"):
                    stats["runtime_files"] += 1
                elif rel_path.startswith("documents/"):
                    stats["document_files"] += 1
                else:
                    stats["other_files"] += 1

        return stats


def validate_export(export_dir: str) -> ValidationResult:
    """Convenience function to validate an export."""
    validator = MigrationValidator()
    return validator.validate_export(export_dir)


def validate_import(
    export_dir: str,
    db: Session,
    target_slug: str,
    conflict_mode: str = "skip",
) -> ValidationResult:
    """Convenience function to validate import readiness."""
    validator = MigrationValidator(db)
    return validator.validate_import_readiness(export_dir, target_slug, conflict_mode)
