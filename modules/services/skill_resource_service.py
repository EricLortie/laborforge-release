"""
SkillResourceService

CRUD + access control for ``SkillResource`` rows. Resources are reference
materials bundled with a Skill (the DB-backed analog of the files alongside
an Anthropic SKILL.md): markdown notes, JSON examples, prompt templates,
example outputs, code snippets, attached files.

Storage policy
--------------
Two storage paths, switched by content size and type:

- Inline (``inline_content`` JSONB), capped at ``INLINE_RESOURCE_MAX_BYTES``
  (64 KiB). Cheap reads, no provider hop. Best for prose snippets, JSON
  schemas, small templates.
- File-backed (``file_record_id`` FK to ``files``). The bytes flow through
  the per-tenant configured ``FileStorageProvider`` via ``FileStorageService``.
  Best for PDFs, datasets, images, large code samples.

The DB CHECK constraint (``ck_skill_resource_storage_exclusive``) enforces
that exactly one path is set per row.

Multi-tenant scaling
--------------------
SkillResource has no independent ``ecosystem_id`` — it inherits the parent
Skill's visibility. Cross-tenant reads of a system skill's resources work
because the cascading skill resolution already grants read access; this
service just verifies the parent Skill is accessible (via ``SkillService``)
before returning resources.
"""
from __future__ import annotations

import io
import json
import logging
from typing import Any, Dict, List, Optional, Union

from sqlalchemy.orm import Session

from modules.models import Skill, SkillResource, INLINE_RESOURCE_MAX_BYTES
from modules.services.skill_service import SkillService

logger = logging.getLogger(__name__)


VALID_RESOURCE_KINDS = (
    "reference",
    "example",
    "template",
    "script",
    "schema",
    "data",
)
VALID_ACCESS_PATTERNS = ("always", "on_demand", "on_execution")


class SkillResourceError(RuntimeError):
    """Base error for skill resource operations."""


class ResourceTooLargeForInline(SkillResourceError):
    """Raised when caller asks for inline storage but content exceeds the cap."""


class SkillResourceService:
    """Read/write API for skill resources."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._skill_service = SkillService(db=db, ecosystem_id=ecosystem_id)

    # ------------------------------------------------------------------
    # Read API
    # ------------------------------------------------------------------

    def _resolve_skill_or_raise(
        self,
        *,
        skill_id: Optional[int] = None,
        skill_slug: Optional[str] = None,
    ) -> Skill:
        if skill_id is not None:
            skill = self._skill_service.get_skill_by_id(skill_id)
            if skill is None:
                raise SkillResourceError(
                    f"skill id={skill_id} not accessible from ecosystem {self.ecosystem_id}"
                )
            return skill
        if skill_slug is not None:
            skill = self._skill_service.resolve_skill(skill_slug)
            if skill is None:
                raise SkillResourceError(
                    f"skill slug={skill_slug!r} not accessible from ecosystem {self.ecosystem_id}"
                )
            return skill
        raise SkillResourceError("must provide skill_id or skill_slug")

    def list_resources(
        self,
        *,
        skill_id: Optional[int] = None,
        skill_slug: Optional[str] = None,
        active_only: bool = True,
        include_inline_content: bool = False,
    ) -> List[Dict[str, Any]]:
        """List resources for a skill (verifies skill is accessible).

        ``include_inline_content=False`` (default) returns lightweight
        listings — name, kind, size, access_pattern, and storage flags —
        suitable for catalog views. Use ``get_resource`` to fetch full
        content on demand.
        """
        skill = self._resolve_skill_or_raise(skill_id=skill_id, skill_slug=skill_slug)
        q = (
            self.db.query(SkillResource)
            .filter(SkillResource.skill_id == skill.id)
            .order_by(SkillResource.ordinal)
        )
        if active_only:
            q = q.filter(SkillResource.is_active.is_(True))
        rows = q.all()

        out: List[Dict[str, Any]] = []
        for r in rows:
            d = r.to_dict()
            if not include_inline_content:
                d["inline_content"] = None
                d["has_inline_content"] = r.inline_content is not None
            out.append(d)
        return out

    async def get_resource(
        self,
        *,
        resource_slug: str,
        skill_id: Optional[int] = None,
        skill_slug: Optional[str] = None,
        return_blob_content: bool = False,
    ) -> Dict[str, Any]:
        """Fetch one resource with full content.

        For file-backed resources, set ``return_blob_content=True`` to also
        download and return the blob bytes (base64-encoded for transport).
        Default returns the FileRecord metadata only — callers can stream
        the blob directly through the FileStorageService when needed.
        """
        skill = self._resolve_skill_or_raise(skill_id=skill_id, skill_slug=skill_slug)
        row = (
            self.db.query(SkillResource)
            .filter(
                SkillResource.skill_id == skill.id,
                SkillResource.slug == resource_slug,
            )
            .first()
        )
        if row is None:
            raise SkillResourceError(
                f"resource {resource_slug!r} not found on skill {skill.slug!r}"
            )

        d = row.to_dict()
        if row.file_record_id is not None:
            d["file_record"] = self._summarize_file_record(row.file_record_id)
            if return_blob_content:
                d["blob_base64"] = await self._download_blob_b64(row.file_record_id)
        return d

    def _summarize_file_record(self, file_record_id: int) -> Optional[Dict[str, Any]]:
        from modules.models import FileRecord

        fr = self.db.query(FileRecord).filter(FileRecord.id == file_record_id).first()
        if fr is None:
            return None
        return {
            "id": fr.id,
            "ecosystem_id": fr.ecosystem_id,
            "storage_provider_id": fr.storage_provider_id,
            "canonical_key": fr.canonical_key,
            "original_filename": fr.original_filename,
            "content_type": fr.content_type,
            "size_bytes": fr.size_bytes,
            "sha256_hash": fr.sha256_hash,
        }

    async def _download_blob_b64(self, file_record_id: int) -> Optional[str]:
        """Best-effort blob download via FileStorageService. Returns None on miss.

        FileStorageService.download_file is async and returns a BinaryIO; we
        read it into memory and base64-encode for transport.
        """
        try:
            import asyncio
            import base64
            from modules.services.file_storage_service import FileStorageService

            svc = FileStorageService(db=self.db, ecosystem_id=self.ecosystem_id)
            stream = await svc.download_file(file_record_id)
            if stream is None:
                return None
            # BinaryIO may be a real file-like; read defensively.
            if hasattr(stream, "read"):
                data = stream.read()
            else:
                data = bytes(stream)
            return base64.b64encode(data).decode("ascii")
        except Exception as e:  # noqa: BLE001
            logger.warning("blob download failed for file_record_id=%s: %s", file_record_id, e)
            return None

    # ------------------------------------------------------------------
    # Write API
    # ------------------------------------------------------------------

    def create_inline_resource(
        self,
        *,
        skill_id: int,
        slug: str,
        name: str,
        kind: str,
        inline_content: Union[str, Dict[str, Any], List[Any]],
        description: Optional[str] = None,
        content_type: Optional[str] = None,
        access_pattern: str = "on_demand",
        ordinal: int = 0,
    ) -> Dict[str, Any]:
        """Create an inline-stored resource. Content size is checked against the cap."""
        if kind not in VALID_RESOURCE_KINDS:
            raise SkillResourceError(f"kind {kind!r} not in {VALID_RESOURCE_KINDS}")
        if access_pattern not in VALID_ACCESS_PATTERNS:
            raise SkillResourceError(
                f"access_pattern {access_pattern!r} not in {VALID_ACCESS_PATTERNS}"
            )

        skill = self._resolve_skill_or_raise(skill_id=skill_id)
        normalized = self._normalize_inline(inline_content)
        encoded = json.dumps(normalized, default=str).encode("utf-8")
        if len(encoded) > INLINE_RESOURCE_MAX_BYTES:
            raise ResourceTooLargeForInline(
                f"inline content is {len(encoded)} bytes; cap is "
                f"{INLINE_RESOURCE_MAX_BYTES}. Upload via "
                f"create_file_backed_resource() instead."
            )

        row = SkillResource(
            skill_id=skill.id,
            slug=slug,
            name=name,
            description=description,
            kind=kind,
            content_type=content_type,
            inline_content=normalized,
            file_record_id=None,
            access_pattern=access_pattern,
            ordinal=ordinal,
            size_bytes=len(encoded),
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row.to_dict()

    async def create_file_backed_resource(
        self,
        *,
        skill_id: int,
        slug: str,
        name: str,
        kind: str,
        file_data: io.BinaryIO,
        filename: str,
        content_type: Optional[str] = None,
        description: Optional[str] = None,
        access_pattern: str = "on_demand",
        ordinal: int = 0,
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Upload via FileStorageService (per-tenant provider) and link to a new resource row."""
        from modules.services.file_storage_service import FileStorageService

        if kind not in VALID_RESOURCE_KINDS:
            raise SkillResourceError(f"kind {kind!r} not in {VALID_RESOURCE_KINDS}")
        if access_pattern not in VALID_ACCESS_PATTERNS:
            raise SkillResourceError(
                f"access_pattern {access_pattern!r} not in {VALID_ACCESS_PATTERNS}"
            )

        skill = self._resolve_skill_or_raise(skill_id=skill_id)

        storage = FileStorageService(db=self.db, ecosystem_id=self.ecosystem_id)
        upload = await storage.upload_file(
            file_data=file_data,
            filename=filename,
            content_type=content_type,
            agent_id=agent_id,
            user_id=user_id,
            kind="skill_resource",
        )
        if not upload.get("success"):
            raise SkillResourceError(
                f"file upload failed: {upload.get('error_message') or upload.get('error')}"
            )

        file_record_id = int(upload["file_id"])
        size_bytes = upload.get("size_bytes") or upload.get("size")

        row = SkillResource(
            skill_id=skill.id,
            slug=slug,
            name=name,
            description=description,
            kind=kind,
            content_type=content_type,
            inline_content=None,
            file_record_id=file_record_id,
            access_pattern=access_pattern,
            ordinal=ordinal,
            size_bytes=size_bytes,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row.to_dict()

    def update_resource(
        self,
        *,
        resource_id: int,
        name: Optional[str] = None,
        description: Optional[str] = None,
        access_pattern: Optional[str] = None,
        ordinal: Optional[int] = None,
        is_active: Optional[bool] = None,
        version: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update mutable metadata. Storage path is immutable — replace the row to switch."""
        row = self.db.query(SkillResource).filter(SkillResource.id == resource_id).first()
        if row is None:
            raise SkillResourceError(f"resource id={resource_id} not found")
        skill = self._skill_service.get_skill_by_id(row.skill_id)
        if skill is None:
            raise SkillResourceError(
                f"parent skill of resource {resource_id} not accessible from "
                f"ecosystem {self.ecosystem_id}"
            )

        if name is not None:
            row.name = name
        if description is not None:
            row.description = description
        if access_pattern is not None:
            if access_pattern not in VALID_ACCESS_PATTERNS:
                raise SkillResourceError(
                    f"access_pattern {access_pattern!r} not in {VALID_ACCESS_PATTERNS}"
                )
            row.access_pattern = access_pattern
        if ordinal is not None:
            row.ordinal = ordinal
        if is_active is not None:
            row.is_active = is_active
        if version is not None:
            row.version = version

        self.db.commit()
        self.db.refresh(row)
        return row.to_dict()

    def delete_resource(self, *, resource_id: int) -> bool:
        row = self.db.query(SkillResource).filter(SkillResource.id == resource_id).first()
        if row is None:
            return False
        skill = self._skill_service.get_skill_by_id(row.skill_id)
        if skill is None:
            raise SkillResourceError(
                f"parent skill of resource {resource_id} not accessible from "
                f"ecosystem {self.ecosystem_id}"
            )
        self.db.delete(row)
        self.db.commit()
        return True

    @staticmethod
    def _normalize_inline(value: Any) -> Any:
        """Coerce the input shape so we always store JSON-serializable structures."""
        if isinstance(value, str):
            return {"text": value}
        if isinstance(value, (dict, list)):
            return value
        raise SkillResourceError(
            f"inline_content must be str, dict, or list; got {type(value).__name__}"
        )
