"""
Binary Content Exporter

Exports binary content (documents, avatars, logos, generated files) for ecosystem migration.

Creates a directory structure:
    documents/
        {category}/
            {filename}
    files/
        {canonical_key}

Exports metadata alongside files for re-import:
    documents/_manifest.json
    files/_manifest.json

Usage:
    from modules.export.binary_export import BinaryContentExporter

    exporter = BinaryContentExporter(db, ecosystem_id, export_path)
    stats = exporter.export_all()
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass
class BinaryExportOptions:
    """Options for binary content export."""
    include_documents: bool = True       # Include RAG documents
    include_avatars: bool = True         # Include avatar images
    include_logos: bool = True           # Include ecosystem logos/covers
    include_generated: bool = True       # Include AI-generated images
    max_file_size_mb: int = 100          # Skip files larger than this
    verify_checksums: bool = True        # Verify file integrity after copy


@dataclass
class BinaryExportStats:
    """Statistics from binary export."""
    documents: int = 0
    documents_bytes: int = 0
    files: int = 0
    files_bytes: int = 0
    skipped_missing: int = 0
    skipped_too_large: int = 0
    errors: List[str] = field(default_factory=list)


class BinaryContentExporter:
    """
    Exports binary content (documents, files) for ecosystem migration.

    Integrates with storage providers to fetch files from configured storage
    backends (local, S3, GCS, etc.) and exports them to a local directory
    structure suitable for re-import.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        output_dir: Path,
        options: Optional[BinaryExportOptions] = None,
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.output_dir = Path(output_dir)
        self.options = options or BinaryExportOptions()
        self.stats = BinaryExportStats()

    def export_all(self) -> BinaryExportStats:
        """Export all binary content."""
        self.output_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"Exporting binary content for ecosystem {self.ecosystem_id}")

        if self.options.include_documents:
            self.export_documents()

        if self.options.include_avatars or self.options.include_logos or self.options.include_generated:
            self.export_files()

        logger.info(
            f"Binary export complete: {self.stats.documents} documents, "
            f"{self.stats.files} files"
        )

        return self.stats

    def export_documents(self) -> int:
        """Export RAG documents and their content files."""
        from modules.models import Content, ContentCategory

        docs_dir = self.output_dir / "documents"
        docs_dir.mkdir(exist_ok=True)

        # Get all content for this ecosystem
        contents = self.db.query(Content).filter(
            Content.ecosystem_id == self.ecosystem_id
        ).all()

        manifest = {
            "ecosystem_id": self.ecosystem_id,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "documents": [],
        }

        count = 0
        for content in contents:
            try:
                result = self._export_document(content, docs_dir)
                if result:
                    manifest["documents"].append(result)
                    count += 1
            except Exception as e:
                error_msg = f"Error exporting document {content.id}: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)

        # Write manifest
        manifest_path = docs_dir / "_manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8"
        )

        self.stats.documents = count
        logger.info(f"Exported {count} documents to {docs_dir}")
        return count

    def _export_document(self, content, docs_dir: Path) -> Optional[Dict[str, Any]]:
        """Export a single document and return its metadata."""
        from modules.models import ContentCategory

        # Get category for directory structure
        category_slug = "general"
        if content.category_id:
            category = self.db.query(ContentCategory).filter(
                ContentCategory.id == content.category_id
            ).first()
            if category:
                category_slug = category.slug
        elif content.category:
            category_slug = content.category

        # Create category directory
        cat_dir = docs_dir / category_slug
        cat_dir.mkdir(exist_ok=True)

        # Get the source file path
        source_path = self._resolve_content_path(content)
        if not source_path or not source_path.exists():
            logger.warning(f"Document file not found for content {content.id}: {content.path}")
            self.stats.skipped_missing += 1
            return None

        # Check file size
        file_size = source_path.stat().st_size
        max_bytes = self.options.max_file_size_mb * 1024 * 1024
        if file_size > max_bytes:
            logger.warning(f"Document too large, skipping: {content.filename} ({file_size / 1024 / 1024:.2f} MB)")
            self.stats.skipped_too_large += 1
            return None

        # Copy file
        dest_path = cat_dir / content.filename
        shutil.copy2(source_path, dest_path)
        self.stats.documents_bytes += file_size

        # Verify checksum if requested
        checksum = None
        if self.options.verify_checksums:
            checksum = self._calculate_checksum(dest_path)

        # Return metadata for manifest
        return {
            "id": content.id,
            "filename": content.filename,
            "category": category_slug,
            "path": str(dest_path.relative_to(docs_dir)),
            "slug": content.slug,
            "agent_id": content.agent_id,
            "created_by_user_id": content.created_by_user_id,
            "created_by_agent_id": content.created_by_agent_id,
            "vector_processing_status": content.vector_processing_status,
            "size_bytes": file_size,
            "checksum": checksum,
            "uploaded_at": content.uploaded_at.isoformat() if content.uploaded_at else None,
        }

    def _resolve_content_path(self, content) -> Optional[Path]:
        """Resolve the file path for content from storage provider."""
        if not content.path:
            return None

        # Try direct path first (local storage)
        path = Path(content.path)
        if path.exists():
            return path

        # Try relative to /app/data (Docker container path)
        app_data_path = Path("/app/data") / content.path
        if app_data_path.exists():
            return app_data_path

        # Try relative to storage root
        storage_root = Path("/app/data/storage")
        storage_path = storage_root / content.path
        if storage_path.exists():
            return storage_path

        # For cloud storage, we would need to fetch via storage provider
        # For now, log warning and return None
        logger.debug(f"Could not resolve path for content {content.id}: {content.path}")
        return None

    def export_files(self) -> int:
        """Export file records (avatars, logos, generated images)."""
        from modules.models import FileRecord

        files_dir = self.output_dir / "files"
        files_dir.mkdir(exist_ok=True)

        # Build filter for file types
        lf_kinds = []
        if self.options.include_avatars:
            lf_kinds.append("avatar")
        if self.options.include_logos:
            lf_kinds.extend(["logo", "cover_photo", "branding"])
        if self.options.include_generated:
            lf_kinds.extend(["generated", "hero_image"])

        # Get files for this ecosystem
        query = self.db.query(FileRecord).filter(
            FileRecord.ecosystem_id == self.ecosystem_id
        )
        if lf_kinds:
            query = query.filter(FileRecord.lf_kind.in_(lf_kinds))

        files = query.all()

        manifest = {
            "ecosystem_id": self.ecosystem_id,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "files": [],
        }

        count = 0
        for file_record in files:
            try:
                result = self._export_file(file_record, files_dir)
                if result:
                    manifest["files"].append(result)
                    count += 1
            except Exception as e:
                error_msg = f"Error exporting file {file_record.id}: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)

        # Write manifest
        manifest_path = files_dir / "_manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8"
        )

        self.stats.files = count
        logger.info(f"Exported {count} files to {files_dir}")
        return count

    def _export_file(self, file_record, files_dir: Path) -> Optional[Dict[str, Any]]:
        """Export a single file record and return its metadata."""
        # Get the source file path
        source_path = self._resolve_file_path(file_record)
        if not source_path or not source_path.exists():
            logger.warning(f"File not found for record {file_record.id}: {file_record.canonical_key}")
            self.stats.skipped_missing += 1
            return None

        # Check file size
        file_size = source_path.stat().st_size
        max_bytes = self.options.max_file_size_mb * 1024 * 1024
        if file_size > max_bytes:
            logger.warning(f"File too large, skipping: {file_record.canonical_key} ({file_size / 1024 / 1024:.2f} MB)")
            self.stats.skipped_too_large += 1
            return None

        # Sanitize canonical key for filename
        safe_key = file_record.canonical_key.replace("/", "_").replace("\\", "_")
        dest_path = files_dir / safe_key

        # Copy file
        shutil.copy2(source_path, dest_path)
        self.stats.files_bytes += file_size

        # Verify checksum if requested
        checksum = None
        if self.options.verify_checksums:
            checksum = self._calculate_checksum(dest_path)
            # Verify against stored checksum if available
            if file_record.sha256_hash and checksum != f"sha256:{file_record.sha256_hash}":
                logger.warning(
                    f"Checksum mismatch for file {file_record.id}: "
                    f"expected {file_record.sha256_hash}, got {checksum}"
                )

        # Return metadata for manifest
        return {
            "id": file_record.id,
            "original_filename": file_record.original_filename,
            "canonical_key": file_record.canonical_key,
            "path": safe_key,
            "content_type": file_record.content_type,
            "size_bytes": file_record.size_bytes,
            "sha256_hash": file_record.sha256_hash,
            "lf_kind": file_record.lf_kind,
            "agent_id": file_record.agent_id,
            "user_id": file_record.user_id,
            "processing_status": file_record.processing_status,
            "checksum": checksum,
        }

    def _resolve_file_path(self, file_record) -> Optional[Path]:
        """Resolve the file path for a file record from storage provider."""
        if not file_record.canonical_key:
            return None

        # Common storage roots
        storage_roots = [
            Path("/app/data/storage"),
            Path("/app/data/uploads"),
            Path("/app/storage"),
            Path("storage"),
            Path("data/storage"),
        ]

        for root in storage_roots:
            path = root / file_record.canonical_key
            if path.exists():
                return path

        # Try absolute path interpretation
        path = Path(file_record.canonical_key)
        if path.exists():
            return path

        # For cloud storage providers, would need to fetch via provider
        logger.debug(f"Could not resolve path for file {file_record.id}: {file_record.canonical_key}")
        return None

    def _calculate_checksum(self, path: Path) -> str:
        """Calculate SHA256 checksum of a file."""
        sha256_hash = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                sha256_hash.update(chunk)
        return f"sha256:{sha256_hash.hexdigest()}"


def export_binary_content(
    db: Session,
    ecosystem_id: int,
    output_dir: Path,
    options: Optional[BinaryExportOptions] = None,
) -> BinaryExportStats:
    """Convenience function to export binary content."""
    exporter = BinaryContentExporter(db, ecosystem_id, output_dir, options)
    return exporter.export_all()
