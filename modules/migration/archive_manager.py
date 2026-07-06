"""
Archive Manager for Ecosystem Migration

Handles creation and extraction of tar.gz archives for ecosystem exports.

Archives include:
- seed/          - YAML seed data
- runtime/       - JSONL runtime data
- documents/     - Document content files
- files/         - Generated files (avatars, logos)
- manifest.yaml  - Export metadata and checksums

Usage:
    from modules.migration import ArchiveManager

    # Create archive from export directory
    manager = ArchiveManager()
    archive_path = manager.create_archive("/path/to/export", "/path/to/output")

    # Extract archive
    extract_path = manager.extract_archive("/path/to/archive.tar.gz", "/tmp")
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import tarfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import yaml

logger = logging.getLogger(__name__)


@dataclass
class ArchiveInfo:
    """Information about an archive."""
    path: str
    size_bytes: int
    file_count: int
    manifest: dict
    checksum: str


class ArchiveManager:
    """
    Manages tar.gz archives for ecosystem migration.

    Creates compressed archives suitable for transfer between environments
    and extracts them for import.
    """

    ARCHIVE_EXTENSION = ".tar.gz"

    def __init__(self, compression_level: int = 9):
        """
        Initialize archive manager.

        Args:
            compression_level: gzip compression level (1-9, higher = smaller)
        """
        self.compression_level = compression_level

    def create_archive(
        self,
        source_dir: str,
        output_dir: str,
        archive_name: Optional[str] = None,
    ) -> str:
        """
        Create a tar.gz archive from an export directory.

        Args:
            source_dir: Path to the export directory
            output_dir: Where to create the archive
            archive_name: Optional custom name (without extension)

        Returns:
            Path to the created archive
        """
        source_path = Path(source_dir)
        output_path = Path(output_dir)

        if not source_path.exists():
            raise FileNotFoundError(f"Source directory not found: {source_dir}")

        output_path.mkdir(parents=True, exist_ok=True)

        # Determine archive name
        if not archive_name:
            archive_name = source_path.name

        archive_path = output_path / f"{archive_name}{self.ARCHIVE_EXTENSION}"

        logger.info(f"Creating archive: {archive_path}")

        # Create tarball
        with tarfile.open(archive_path, f"w:gz", compresslevel=self.compression_level) as tar:
            for item in source_path.rglob("*"):
                arcname = item.relative_to(source_path)
                tar.add(item, arcname=arcname)

        # Calculate checksum
        checksum = self._calculate_file_checksum(archive_path)
        logger.info(f"Archive created: {archive_path} (checksum: {checksum})")

        return str(archive_path)

    def extract_archive(
        self,
        archive_path: str,
        output_dir: str,
        extract_name: Optional[str] = None,
    ) -> str:
        """
        Extract a tar.gz archive.

        Args:
            archive_path: Path to the archive file
            output_dir: Where to extract
            extract_name: Optional custom directory name for extraction

        Returns:
            Path to the extracted directory
        """
        archive_file = Path(archive_path)
        output_path = Path(output_dir)

        if not archive_file.exists():
            raise FileNotFoundError(f"Archive not found: {archive_path}")

        if not tarfile.is_tarfile(archive_path):
            raise ValueError(f"Not a valid tar archive: {archive_path}")

        output_path.mkdir(parents=True, exist_ok=True)

        # Determine extraction directory name
        if not extract_name:
            # Remove .tar.gz extension
            extract_name = archive_file.name
            for ext in [".tar.gz", ".tgz", ".tar"]:
                if extract_name.endswith(ext):
                    extract_name = extract_name[:-len(ext)]
                    break

        extract_path = output_path / extract_name

        # Remove existing if present
        if extract_path.exists():
            shutil.rmtree(extract_path)

        extract_path.mkdir(parents=True, exist_ok=True)

        logger.info(f"Extracting archive to: {extract_path}")

        # Extract
        with tarfile.open(archive_path, "r:gz") as tar:
            # Security: check for path traversal
            for member in tar.getmembers():
                member_path = (extract_path / member.name).resolve()
                if not str(member_path).startswith(str(extract_path.resolve())):
                    raise ValueError(f"Archive contains path traversal: {member.name}")

            tar.extractall(extract_path)

        logger.info(f"Archive extracted to: {extract_path}")
        return str(extract_path)

    def get_archive_info(self, archive_path: str) -> ArchiveInfo:
        """
        Get information about an archive without extracting.

        Args:
            archive_path: Path to the archive file

        Returns:
            ArchiveInfo with details about the archive
        """
        archive_file = Path(archive_path)

        if not archive_file.exists():
            raise FileNotFoundError(f"Archive not found: {archive_path}")

        size_bytes = archive_file.stat().st_size
        checksum = self._calculate_file_checksum(archive_file)

        file_count = 0
        manifest = {}

        with tarfile.open(archive_path, "r:gz") as tar:
            file_count = len(tar.getmembers())

            # Try to read manifest
            try:
                manifest_member = tar.getmember("manifest.yaml")
                manifest_file = tar.extractfile(manifest_member)
                if manifest_file:
                    manifest = yaml.safe_load(manifest_file.read().decode("utf-8"))
            except (KeyError, Exception) as e:
                logger.debug(f"Could not read manifest: {e}")

        return ArchiveInfo(
            path=str(archive_file),
            size_bytes=size_bytes,
            file_count=file_count,
            manifest=manifest,
            checksum=checksum,
        )

    def list_archive_contents(self, archive_path: str) -> List[str]:
        """
        List all files in an archive.

        Args:
            archive_path: Path to the archive file

        Returns:
            List of file paths in the archive
        """
        with tarfile.open(archive_path, "r:gz") as tar:
            return [m.name for m in tar.getmembers()]

    def verify_archive_integrity(self, archive_path: str, expected_checksum: str) -> bool:
        """
        Verify archive integrity by comparing checksum.

        Args:
            archive_path: Path to the archive file
            expected_checksum: Expected SHA256 checksum

        Returns:
            True if checksum matches
        """
        actual_checksum = self._calculate_file_checksum(Path(archive_path))

        # Handle both with and without prefix
        expected = expected_checksum.replace("sha256:", "")
        actual = actual_checksum.replace("sha256:", "")

        return expected == actual

    def _calculate_file_checksum(self, path: Path) -> str:
        """Calculate SHA256 checksum of a file."""
        sha256_hash = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                sha256_hash.update(chunk)
        return f"sha256:{sha256_hash.hexdigest()}"


def create_archive(
    source_dir: str,
    output_dir: str,
    archive_name: Optional[str] = None,
    compression_level: int = 9,
) -> str:
    """Convenience function to create an archive."""
    manager = ArchiveManager(compression_level)
    return manager.create_archive(source_dir, output_dir, archive_name)


def extract_archive(
    archive_path: str,
    output_dir: str,
    extract_name: Optional[str] = None,
) -> str:
    """Convenience function to extract an archive."""
    manager = ArchiveManager()
    return manager.extract_archive(archive_path, output_dir, extract_name)
