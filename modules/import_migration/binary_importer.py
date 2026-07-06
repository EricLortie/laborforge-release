"""
Binary Content Importer

Imports binary content (documents, avatars, logos, generated files) from export archives.

Works with exports created by binary_export module.
Restores files to the configured storage provider and creates database records.

Usage:
    from modules.import_migration import BinaryImporter, IDMapper

    mapper = IDMapper(db, target_ecosystem_id)
    importer = BinaryImporter(db, target_ecosystem_id, import_path, mapper)
    stats = importer.import_all()
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.import_migration.id_mapper import IDMapper, EntityRef

logger = logging.getLogger(__name__)


@dataclass
class BinaryImportOptions:
    """Options for binary content import."""
    import_documents: bool = True        # Import RAG documents
    import_files: bool = True            # Import file records
    verify_checksums: bool = True        # Verify file integrity
    skip_existing: bool = True           # Skip if file already exists
    trigger_vectorization: bool = True   # Queue documents for RAG processing


@dataclass
class BinaryImportStats:
    """Statistics from binary import."""
    documents: int = 0
    documents_skipped: int = 0
    documents_bytes: int = 0
    files: int = 0
    files_skipped: int = 0
    files_bytes: int = 0
    checksum_mismatches: int = 0
    errors: List[str] = field(default_factory=list)


class BinaryImporter:
    """
    Imports binary content from export archives.

    Restores documents to the content system and files to storage.
    Creates corresponding database records and optionally triggers
    vectorization for RAG-enabled documents.
    """

    def __init__(
        self,
        db: Session,
        target_ecosystem_id: int,
        import_dir: Path,
        id_mapper: IDMapper,
        options: Optional[BinaryImportOptions] = None,
    ):
        self.db = db
        self.target_ecosystem_id = target_ecosystem_id
        self.import_dir = Path(import_dir)
        self.id_mapper = id_mapper
        self.options = options or BinaryImportOptions()
        self.stats = BinaryImportStats()

    def import_all(self) -> BinaryImportStats:
        """Import all binary content."""
        logger.info(f"Importing binary content for ecosystem {self.target_ecosystem_id}")

        if self.options.import_documents:
            self.import_documents()

        if self.options.import_files:
            self.import_files()

        logger.info(
            f"Binary import complete: {self.stats.documents} documents, "
            f"{self.stats.files} files"
        )

        return self.stats

    def import_documents(self) -> int:
        """Import documents from export archive."""
        docs_dir = self.import_dir / "documents"
        manifest_path = docs_dir / "_manifest.json"

        if not manifest_path.exists():
            logger.info("No documents manifest found, skipping document import")
            return 0

        # Load manifest
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        count = 0
        for doc_meta in manifest.get("documents", []):
            try:
                result = self._import_document(doc_meta, docs_dir)
                if result:
                    count += 1
                else:
                    self.stats.documents_skipped += 1
            except Exception as e:
                error_msg = f"Error importing document {doc_meta.get('filename')}: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)

        self.stats.documents = count
        logger.info(f"Imported {count} documents")
        return count

    def _import_document(self, doc_meta: Dict[str, Any], docs_dir: Path) -> Optional[int]:
        """Import a single document and return its new ID."""
        from modules.models import Content, ContentCategory

        filename = doc_meta.get("filename")
        category_slug = doc_meta.get("category", "general")
        source_path = docs_dir / doc_meta.get("path", f"{category_slug}/{filename}")

        if not source_path.exists():
            logger.warning(f"Document file not found: {source_path}")
            return None

        # Check if document already exists
        existing = self.db.query(Content).filter(
            Content.ecosystem_id == self.target_ecosystem_id,
            Content.filename == filename,
        ).first()

        if existing and self.options.skip_existing:
            logger.debug(f"Skipping existing document: {filename}")
            # Register mapping even for skipped
            if doc_meta.get("id"):
                self.id_mapper.register("content", doc_meta["id"], existing.id)
            return None

        # Verify checksum if available
        if self.options.verify_checksums and doc_meta.get("checksum"):
            actual_checksum = self._calculate_checksum(source_path)
            if actual_checksum != doc_meta["checksum"]:
                logger.warning(
                    f"Checksum mismatch for {filename}: "
                    f"expected {doc_meta['checksum']}, got {actual_checksum}"
                )
                self.stats.checksum_mismatches += 1

        # Resolve category
        category_id = None
        category = self.db.query(ContentCategory).filter(
            ContentCategory.ecosystem_id == self.target_ecosystem_id,
            ContentCategory.slug == category_slug,
        ).first()
        if category:
            category_id = category.id

        # Resolve agent_id if present
        agent_id = None
        if doc_meta.get("agent_id"):
            agent_id = self.id_mapper.resolve(EntityRef(
                entity_type="agent",
                source_id=doc_meta["agent_id"],
            ))

        # Resolve user_id if present
        user_id = None
        if doc_meta.get("created_by_user_id"):
            user_id = self.id_mapper.resolve(EntityRef(
                entity_type="user",
                source_id=doc_meta["created_by_user_id"],
            ))

        # Determine target storage path
        storage_root = Path("/app/data/storage")
        target_dir = storage_root / f"ecosystem_{self.target_ecosystem_id}" / "documents" / category_slug
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / filename

        # Copy file
        shutil.copy2(source_path, target_path)
        file_size = target_path.stat().st_size
        self.stats.documents_bytes += file_size

        # Create Content record
        content = Content(
            ecosystem_id=self.target_ecosystem_id,
            filename=filename,
            path=str(target_path.relative_to(storage_root)),
            slug=doc_meta.get("slug"),
            category=category_slug,
            category_id=category_id,
            agent_id=agent_id,
            created_by_user_id=user_id,
            created_by_agent_id=doc_meta.get("created_by_agent_id"),
            vector_processing_status="pending" if self.options.trigger_vectorization else "disabled",
        )

        if doc_meta.get("uploaded_at"):
            try:
                content.uploaded_at = datetime.fromisoformat(
                    doc_meta["uploaded_at"].replace("Z", "+00:00")
                )
            except Exception:
                pass

        self.db.add(content)
        self.db.commit()

        # Register mapping
        if doc_meta.get("id"):
            self.id_mapper.register("content", doc_meta["id"], content.id)

        # Trigger vectorization if requested
        if self.options.trigger_vectorization:
            self._queue_vectorization(content.id)

        return content.id

    def import_files(self) -> int:
        """Import file records from export archive."""
        files_dir = self.import_dir / "files"
        manifest_path = files_dir / "_manifest.json"

        if not manifest_path.exists():
            logger.info("No files manifest found, skipping file import")
            return 0

        # Load manifest
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        count = 0
        for file_meta in manifest.get("files", []):
            try:
                result = self._import_file(file_meta, files_dir)
                if result:
                    count += 1
                else:
                    self.stats.files_skipped += 1
            except Exception as e:
                error_msg = f"Error importing file {file_meta.get('canonical_key')}: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)

        self.stats.files = count
        logger.info(f"Imported {count} files")
        return count

    def _import_file(self, file_meta: Dict[str, Any], files_dir: Path) -> Optional[int]:
        """Import a single file record and return its new ID."""
        from modules.models import FileRecord, FileStorageProvider
        from modules.constants import VALID_LF_KINDS

        canonical_key = file_meta.get("canonical_key")
        safe_path = file_meta.get("path", canonical_key.replace("/", "_").replace("\\", "_"))
        source_path = files_dir / safe_path

        if not source_path.exists():
            logger.warning(f"File not found: {source_path}")
            return None

        # Check if file already exists by canonical key
        existing = self.db.query(FileRecord).filter(
            FileRecord.ecosystem_id == self.target_ecosystem_id,
            FileRecord.canonical_key == canonical_key,
        ).first()

        if existing and self.options.skip_existing:
            logger.debug(f"Skipping existing file: {canonical_key}")
            if file_meta.get("id"):
                self.id_mapper.register("file_record", file_meta["id"], existing.id)
            return None

        # Verify checksum if available
        if self.options.verify_checksums and file_meta.get("checksum"):
            actual_checksum = self._calculate_checksum(source_path)
            if actual_checksum != file_meta["checksum"]:
                logger.warning(
                    f"Checksum mismatch for {canonical_key}: "
                    f"expected {file_meta['checksum']}, got {actual_checksum}"
                )
                self.stats.checksum_mismatches += 1

        # Resolve agent_id if present
        agent_id = None
        if file_meta.get("agent_id"):
            agent_id = self.id_mapper.resolve(EntityRef(
                entity_type="agent",
                source_id=file_meta["agent_id"],
            ))

        # Resolve user_id if present
        user_id = None
        if file_meta.get("user_id"):
            user_id = self.id_mapper.resolve(EntityRef(
                entity_type="user",
                source_id=file_meta["user_id"],
            ))

        # Resolve the destination storage provider for this ecosystem.
        # We need the provider's database id to satisfy
        # FileRecord.storage_provider_id (NOT NULL). Importer copies into the
        # local-storage root regardless of provider type — that's a separate
        # cleanup; here we just record the provider link correctly.
        storage_provider_id = self._resolve_storage_provider_id()
        if storage_provider_id is None:
            logger.error(
                "Cannot import file %s: no active default storage provider "
                "for ecosystem %s. Configure one before re-running import.",
                canonical_key, self.target_ecosystem_id,
            )
            return None

        # Determine target storage path
        storage_root = Path("/app/data/storage")
        target_path = storage_root / canonical_key
        target_path.parent.mkdir(parents=True, exist_ok=True)

        # Copy file
        shutil.copy2(source_path, target_path)
        file_size = target_path.stat().st_size
        self.stats.files_bytes += file_size

        # Calculate hash
        sha256_hash = hashlib.sha256()
        with open(target_path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                sha256_hash.update(chunk)

        # Validate / fall back lf_kind. Required NOT NULL on the model and
        # gates retention sweeps + quotas — see modules.constants.VALID_LF_KINDS.
        # Fall back to 'vector_source' (the seeder default) if the export was
        # written before the canonical taxonomy existed.
        lf_kind = file_meta.get("lf_kind")
        if not lf_kind or lf_kind not in VALID_LF_KINDS:
            if lf_kind:
                logger.warning(
                    "Import: file %s has off-taxonomy lf_kind=%r, "
                    "falling back to 'vector_source'",
                    canonical_key, lf_kind,
                )
            lf_kind = "vector_source"

        # Normalize content_type: NOT NULL on the model. Default to
        # application/octet-stream when the export omits it.
        content_type = file_meta.get("content_type") or "application/octet-stream"
        original_filename = file_meta.get("original_filename") or Path(canonical_key).name

        # Create FileRecord with every NOT NULL field populated.
        file_record = FileRecord(
            ecosystem_id=self.target_ecosystem_id,
            storage_provider_id=storage_provider_id,
            original_filename=original_filename,
            canonical_key=canonical_key,
            content_type=content_type,
            size_bytes=file_size,
            sha256_hash=sha256_hash.hexdigest(),
            # LaborForge-specific NOT NULL fields
            lf_ecosystem_id=self.target_ecosystem_id,
            lf_agent_id=agent_id,
            lf_user_id=user_id,
            lf_kind=lf_kind,
            lf_content_type_normalized=content_type,
            lf_pii_tag=bool(file_meta.get("lf_pii_tag", False)),
            lf_legal_hold=bool(file_meta.get("lf_legal_hold", False)),
            # Provider key (NOT NULL); for local-FS imports the canonical_key
            # IS the object key.
            provider_object_key=canonical_key,
            agent_id=agent_id,
            user_id=user_id,
            processing_status=file_meta.get("processing_status", "completed"),
        )

        self.db.add(file_record)
        self.db.commit()

        # Register mapping
        if file_meta.get("id"):
            self.id_mapper.register("file_record", file_meta["id"], file_record.id)

        return file_record.id

    def _resolve_storage_provider_id(self) -> Optional[int]:
        """Return the active default storage provider id for this ecosystem.

        Falls through to any active provider for the ecosystem if no default
        is marked, then to the platform-admin (id=1) default. Cached after
        first hit so we don't requery per file.
        """
        cached = getattr(self, "_storage_provider_id", None)
        if cached is not None:
            return cached

        from modules.models import FileStorageProvider
        from modules.constants import ADMIN_ECOSYSTEM_ID

        # Prefer the ecosystem's own default
        provider = self.db.query(FileStorageProvider).filter(
            FileStorageProvider.ecosystem_id == self.target_ecosystem_id,
            FileStorageProvider.is_default == True,  # noqa: E712
            FileStorageProvider.is_active == True,  # noqa: E712
        ).first()

        # Then any active provider for the ecosystem
        if provider is None:
            provider = self.db.query(FileStorageProvider).filter(
                FileStorageProvider.ecosystem_id == self.target_ecosystem_id,
                FileStorageProvider.is_active == True,  # noqa: E712
            ).first()

        # Finally fall back to the admin/platform default (public providers)
        if provider is None:
            provider = self.db.query(FileStorageProvider).filter(
                FileStorageProvider.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                FileStorageProvider.is_default == True,  # noqa: E712
                FileStorageProvider.is_active == True,  # noqa: E712
            ).first()

        if provider is None:
            return None

        self._storage_provider_id = provider.id
        return provider.id

    def _calculate_checksum(self, path: Path) -> str:
        """Calculate SHA256 checksum of a file."""
        sha256_hash = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                sha256_hash.update(chunk)
        return f"sha256:{sha256_hash.hexdigest()}"

    def _queue_vectorization(self, content_id: int) -> None:
        """Queue a document for RAG vectorization."""
        try:
            from modules.tasks.rag_tasks import vectorize_document
            vectorize_document.delay(content_id)
            logger.debug(f"Queued vectorization for content {content_id}")
        except Exception as e:
            logger.warning(f"Could not queue vectorization for content {content_id}: {e}")


def import_binary_content(
    db: Session,
    target_ecosystem_id: int,
    import_dir: Path,
    id_mapper: IDMapper,
    options: Optional[BinaryImportOptions] = None,
) -> BinaryImportStats:
    """Convenience function to import binary content."""
    importer = BinaryImporter(db, target_ecosystem_id, import_dir, id_mapper, options)
    return importer.import_all()
