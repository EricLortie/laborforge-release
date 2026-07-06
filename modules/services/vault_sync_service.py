from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.models import Content, LogEntry
from modules.providers.memory.factory import get_memory_provider
from modules.providers.vault import VaultAttachment, VaultNote, get_vault_provider
from modules.services.content_rag_eligibility import ContentRAGEligibilityService
from modules.services.file_storage_service import FileStorageService
from modules.services.ontology_service import OntologyService
from modules.services.rag_task_service import RAGTaskService


def _slugify(value: str) -> str:
    from modules.utils.slug_generator import slugify
    return slugify(value) or "vault-item"


def _sanitize_vault_filename(path: str) -> str:
    """Convert vault-relative paths into a filename-safe form for downstream processing."""
    return path.replace("/", "__")


class VaultSyncService:
    def __init__(self, db: Session, ecosystem_id: int, initiated_by_user_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.initiated_by_user_id = initiated_by_user_id
        self.config_manager = CascadingConfigManager(db)
        self.config, self.config_source, self.is_inherited = self.config_manager.get_knowledge_vault_config(ecosystem_id)
        self.provider_name = self.config.get("provider", "obsidian")
        self.provider = get_vault_provider(self.provider_name, ecosystem_id, db)
        self.storage_service = FileStorageService(db, ecosystem_id)

    def is_enabled(self) -> bool:
        return bool(self.config.get("enabled"))

    def require_enabled(self, action: str) -> None:
        if self.is_enabled():
            return
        raise ValueError(
            f"Knowledge vault is disabled for ecosystem {self.ecosystem_id}; enable settings.knowledge_vault before {action}."
        )

    def describe_config(self) -> Dict[str, Any]:
        health = self.provider.get_health()
        return {
            "config": self.config,
            "source": self.config_source,
            "is_inherited": self.is_inherited,
            "health": health,
            "capabilities": self.provider.get_capabilities(),
        }

    async def test_connection(self) -> Dict[str, Any]:
        health = self.provider.get_health()
        return {
            "provider": self.provider_name,
            "connection_mode": self.config.get("connection_mode"),
            "health": health,
            "capabilities": self.provider.get_capabilities(),
        }

    async def dry_run_sync(self, limit: Optional[int] = None) -> Dict[str, Any]:
        self.require_enabled("running a vault dry-run")
        notes = self._limit_items(self.provider.list_notes(), limit)
        attachments = self._limit_items(self.provider.list_attachments(), limit)
        return {
            "provider": self.provider_name,
            "connection_mode": self.config.get("connection_mode"),
            "dry_run": True,
            "notes_total": len(notes),
            "attachments_total": len(attachments),
            "notes_preview": [
                {
                    "path": note.path,
                    "title": note.title,
                    "modified_at": note.modified_at.isoformat(),
                    "wikilink_count": len(note.wikilinks),
                    "tag_count": len(note.tags),
                }
                for note in notes[:20]
            ],
            "attachments_preview": [
                {
                    "path": attachment.path,
                    "filename": attachment.filename,
                    "content_type": attachment.content_type,
                    "modified_at": attachment.modified_at.isoformat(),
                }
                for attachment in attachments[:20]
            ],
        }

    async def sync_now(self, limit: Optional[int] = None) -> Dict[str, Any]:
        self.require_enabled("running a vault sync")
        started_at = datetime.now(timezone.utc)
        summary: Dict[str, Any] = {
            "provider": self.provider_name,
            "connection_mode": self.config.get("connection_mode"),
            "documents_created": 0,
            "documents_updated": 0,
            "documents_skipped": 0,
            "attachments_created": 0,
            "attachments_updated": 0,
            "attachments_skipped": 0,
            "vector_tasks_queued": 0,
            "ontology_entities_upserted": 0,
            "ontology_relationships_upserted": 0,
            "memory_items_upserted": 0,
            "errors": [],
        }

        try:
            notes = self._limit_items(self.provider.list_notes(), limit)
            attachments = self._limit_items(self.provider.list_attachments(), limit)

            import_cfg = self.config.get("import", {}) or {}
            if import_cfg.get("documents", True):
                for note in notes:
                    outcome = await self._sync_note_content(note)
                    summary[f"documents_{outcome['status']}"] += 1
                    if outcome["queued"]:
                        summary["vector_tasks_queued"] += 1

            if import_cfg.get("attachments", True):
                for attachment in attachments:
                    outcome = await self._sync_attachment_content(attachment)
                    summary[f"attachments_{outcome['status']}"] += 1
                    if outcome["queued"]:
                        summary["vector_tasks_queued"] += 1

            if import_cfg.get("ontology", False):
                for note in notes:
                    entity_count, relationship_count = self._sync_note_to_ontology(note)
                    summary["ontology_entities_upserted"] += entity_count
                    summary["ontology_relationships_upserted"] += relationship_count

            if import_cfg.get("memory", False):
                for note in notes:
                    summary["memory_items_upserted"] += self._sync_note_to_memory(note)

            self.db.commit()
            finished_at = datetime.now(timezone.utc)
            summary["duration_ms"] = round((finished_at - started_at).total_seconds() * 1000, 2)
            summary["status"] = "success"
            self._record_run(success=True, started_at=started_at, finished_at=finished_at, summary=summary)
            return summary
        except Exception as exc:
            self.db.rollback()
            finished_at = datetime.now(timezone.utc)
            summary["status"] = "error"
            summary["errors"].append(str(exc))
            summary["duration_ms"] = round((finished_at - started_at).total_seconds() * 1000, 2)
            self._record_run(success=False, started_at=started_at, finished_at=finished_at, summary=summary)
            raise

    def _limit_items(self, items: List[Any], explicit_limit: Optional[int]) -> List[Any]:
        max_files = explicit_limit or ((self.config.get("sync", {}) or {}).get("max_files_per_run") or 250)
        return items[:max_files]

    def _stable_slug(self, relative_path: str) -> str:
        digest = hashlib.sha1(f"{self.provider_name}:{relative_path}".encode("utf-8")).hexdigest()[:12]
        basename = _slugify(relative_path.rsplit("/", 1)[-1].rsplit(".", 1)[0])[:64]
        return f"vault-{basename}-{digest}"

    async def _sync_note_content(self, note: VaultNote) -> Dict[str, Any]:
        slug = self._stable_slug(note.path)
        existing = self.db.query(Content).filter(
            Content.ecosystem_id == self.ecosystem_id,
            Content.slug == slug,
        ).first()

        if existing and existing.uploaded_at and note.modified_at <= existing.uploaded_at:
            return {"status": "skipped", "queued": False}

        upload_result = await self.storage_service.upload_file(
            file_data=BytesIO(note.content.encode("utf-8")),
            filename=_sanitize_vault_filename(note.path),
            content_type="text/markdown",
            user_id=self.initiated_by_user_id,
        )
        if not upload_result.get("success"):
            raise ValueError(upload_result.get("error_message") or "Failed to upload vault note")

        if existing:
            existing.filename = note.path
            existing.path = upload_result["canonical_key"]
            existing.category = "knowledge_vault"
            existing.uploaded_at = note.modified_at
            existing.vector_processing_status = "pending"
            content = existing
            status = "updated"
        else:
            content = Content(
                ecosystem_id=self.ecosystem_id,
                created_by_user_id=self.initiated_by_user_id,
                filename=note.path,
                path=upload_result["canonical_key"],
                slug=slug,
                category="knowledge_vault",
                uploaded_at=note.modified_at,
                access_level="inherit",
                search_tier="ecosystem",
                vector_processing_status="pending",
            )
            self.db.add(content)
            status = "created"

        self.db.flush()
        queued = await self._queue_vectorization_if_eligible(
            _sanitize_vault_filename(note.path),
            "text/markdown",
            content,
        )
        return {"status": status, "queued": queued}

    async def _sync_attachment_content(self, attachment: VaultAttachment) -> Dict[str, Any]:
        slug = self._stable_slug(attachment.path)
        existing = self.db.query(Content).filter(
            Content.ecosystem_id == self.ecosystem_id,
            Content.slug == slug,
        ).first()

        if existing and existing.uploaded_at and attachment.modified_at <= existing.uploaded_at:
            return {"status": "skipped", "queued": False}

        upload_result = await self.storage_service.upload_file(
            file_data=BytesIO(attachment.data),
            filename=attachment.filename,
            content_type=attachment.content_type,
            user_id=self.initiated_by_user_id,
        )
        if not upload_result.get("success"):
            raise ValueError(upload_result.get("error_message") or "Failed to upload vault attachment")

        if existing:
            existing.filename = attachment.path
            existing.path = upload_result["canonical_key"]
            existing.category = "knowledge_vault_attachment"
            existing.uploaded_at = attachment.modified_at
            existing.vector_processing_status = "pending"
            content = existing
            status = "updated"
        else:
            content = Content(
                ecosystem_id=self.ecosystem_id,
                created_by_user_id=self.initiated_by_user_id,
                filename=attachment.path,
                path=upload_result["canonical_key"],
                slug=slug,
                category="knowledge_vault_attachment",
                uploaded_at=attachment.modified_at,
                access_level="inherit",
                search_tier="ecosystem",
                vector_processing_status="pending",
            )
            self.db.add(content)
            status = "created"

        self.db.flush()
        queued = await self._queue_vectorization_if_eligible(attachment.filename, attachment.content_type, content)
        return {"status": status, "queued": queued}

    async def _queue_vectorization_if_eligible(self, filename: str, content_type: str, content: Optional[Content]) -> bool:
        if not content:
            return False

        eligibility_service = ContentRAGEligibilityService(self.ecosystem_id, self.db)
        is_eligible, reason = eligibility_service.is_eligible_for_rag(
            content_id=content.id,
            filename=filename,
            mime_type=content_type,
        )
        if not is_eligible:
            content.vector_processing_status = "not_eligible"
            content.vector_processing_error = None
            return False

        embedding_model = self.config_manager.get_vector_setting(self.ecosystem_id, "default_embedding_model", None)
        if not embedding_model:
            content.vector_processing_status = "not_started"
            content.vector_processing_error = f"No embedding model configured ({reason})"
            return False

        rag_service = RAGTaskService(self.db, self.ecosystem_id)
        rag_service.create_document_processing_task(
            content_id=content.id,
            created_by_user_id=self.initiated_by_user_id,
            priority="normal",
        )
        content.vector_processing_status = "queued"
        content.vector_processing_error = None
        return True

    def _sync_note_to_ontology(self, note: VaultNote) -> tuple[int, int]:
        ontology_service = OntologyService(self.db, self.ecosystem_id)
        entity_types = {item["name"] for item in ontology_service.get_entity_types()}
        relationship_types = {item["name"] for item in ontology_service.get_relationship_types()}
        ontology_cfg = self.config.get("ontology_import", {}) or {}
        frontmatter_mapping = self.config.get("frontmatter_mapping", {}) or {}
        link_mapping = self.config.get("link_mapping", {}) or {}
        folder_mapping = link_mapping.get("folder_entity_types", {}) or {}

        default_entity_type = ontology_cfg.get("default_entity_type", "Concept")
        if default_entity_type not in entity_types:
            default_entity_type = next(iter(entity_types), default_entity_type)

        first_segment = note.path.split("/", 1)[0] if "/" in note.path else ""
        folder_entity_type = folder_mapping.get(first_segment)
        entity_type = note.frontmatter.get(frontmatter_mapping.get("entity_type_field", "type")) or folder_entity_type or default_entity_type
        if entity_type not in entity_types:
            entity_type = default_entity_type

        entity = ontology_service.add_entity(
            entity_type=entity_type,
            name=note.title,
            description=note.content[:500],
            properties={
                "source_path": note.path,
                "tags": note.tags,
                "aliases": note.aliases,
                "frontmatter": {
                    key: value
                    for key, value in (note.frontmatter or {}).items()
                    if key not in {frontmatter_mapping.get("title_field", "title")}
                },
            },
            source_type="import",
            source_id=f"vault:{self.provider_name}:{note.path}",
            source_context=note.content[:1000],
            confidence=1.0,
        )

        relationship_type = ontology_cfg.get("relationship_type") or link_mapping.get("relationship_type") or "related_to"
        if relationship_type not in relationship_types:
            relationship_type = next(iter(relationship_types), relationship_type)

        relationship_count = 0
        for wikilink in note.wikilinks:
            target = ontology_service.add_entity(
                entity_type=default_entity_type,
                name=wikilink,
                properties={"source_path": wikilink},
                source_type="import",
                source_id=f"vault:{self.provider_name}:{wikilink}",
                confidence=0.7,
            )
            if relationship_type in relationship_types and entity.get("id") and target.get("id"):
                ontology_service.add_relationship(
                    source_entity_id=entity["id"],
                    target_entity_id=target["id"],
                    relationship_type=relationship_type,
                    properties={"source_path": note.path},
                    source_type="import",
                    source_id=f"vault:{self.provider_name}:{note.path}:{wikilink}",
                    confidence=0.8,
                )
                relationship_count += 1

        return 1, relationship_count

    def _sync_note_to_memory(self, note: VaultNote) -> int:
        memory_provider = get_memory_provider(self.db, self.ecosystem_id)
        memory_cfg = self.config.get("memory_import", {}) or {}
        category = memory_cfg.get("category", "knowledge_vault")
        importance = float(memory_cfg.get("importance", 0.55))
        memory_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"vault:{self.provider_name}:{note.path}"))
        memory_provider.put(
            (self.ecosystem_id, "ecosystem", self.ecosystem_id, category),
            memory_id,
            {
                "text": note.content[:12000],
                "importance": importance,
                "title": note.title,
                "source_path": note.path,
                "tags": note.tags,
            },
        )
        return 1

    def _record_run(self, *, success: bool, started_at: datetime, finished_at: datetime, summary: Dict[str, Any]) -> None:
        entry = LogEntry(
            log_id=str(uuid.uuid4()),
            timestamp=finished_at,
            level=20 if success else 40,
            message="Knowledge vault sync completed" if success else "Knowledge vault sync failed",
            logger="modules.services.vault_sync_service",
            category="knowledge_vault",
            severity="info" if success else "error",
            ecosystem_id=self.ecosystem_id,
            log_scope="ecosystem",
            tenant_isolated=True,
            user_id=self.initiated_by_user_id,
            operation_name="knowledge_vault_sync",
            provider=self.provider_name,
            duration_ms=(finished_at - started_at).total_seconds() * 1000,
            status_code="ok" if success else "error",
            context=summary,
            success=success,
        )
        self.db.add(entry)
        self.db.commit()

    @staticmethod
    def get_recent_runs(db: Session, ecosystem_id: int, limit: int = 10) -> List[Dict[str, Any]]:
        entries = db.query(LogEntry).filter(
            LogEntry.ecosystem_id == ecosystem_id,
            LogEntry.category == "knowledge_vault",
            LogEntry.operation_name == "knowledge_vault_sync",
        ).order_by(LogEntry.timestamp.desc()).limit(limit).all()
        return [
            {
                "id": entry.log_id,
                "timestamp": entry.timestamp.isoformat() if entry.timestamp else None,
                "success": bool(entry.success),
                "provider": entry.provider,
                "duration_ms": entry.duration_ms,
                "summary": entry.context or {},
                "message": entry.message,
            }
            for entry in entries
        ]
