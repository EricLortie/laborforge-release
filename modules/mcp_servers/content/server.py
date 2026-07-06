"""
Content MCP Server - Core Implementation

Document and file management operations including creation, storage,
retrieval, and summary management.

Migrated to standardized MCP framework.

Implements MCP 2025-11-25 specification with:
- Tool titles for human-readable display
- Annotations for behavior hints
"""

import base64
import logging
import uuid
import hashlib
from io import BytesIO
from typing import Dict, Any, Optional, List
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, or_

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate
from modules.security.conversation_audit import ensure_audit_state, merge_audit_state_into_metadata
from modules.services.page_sections import catalog_summary as _page_section_catalog_summary

logger = logging.getLogger(__name__)

# Authoring-mode section catalog, embedded in the set_landing_page tool
# description so an agent learns the section vocabulary through tool discovery
# (the same pattern as the shortcode validate tool). `rich` is shown as gated.
_PAGE_SECTION_CATALOG = _page_section_catalog_summary(authoring=True)


def _build_content_caller_context(db, agent_id: Optional[int]):
    """Delegate to the canonical tenant-guard helper."""
    from modules.services.entity_management import build_caller_context
    return build_caller_context(db, agent_id)


def _assess_authored_quality(content: Optional[str], word_count: Optional[int]):
    """Deterministic floor that keeps an autonomous publish from emitting slop.

    Intentionally LLM-free so it still gates when the model backbone is degraded
    (the very condition under which empty/truncated drafts appear). It catches
    the structural slop modes only — empty output, a single run-on stub, or an
    obviously truncated draft — and leaves prose-quality judgement to the author
    model (and, optionally, the content-qa-workflow layered on later).

    Returns ``(ok, reasons)``; ok is True only when no issues are found.
    """
    reasons = []
    text = (content or "").strip()
    if not text:
        return False, ["empty content"]
    if word_count is not None and word_count <= 0:
        reasons.append("zero word count")
    # Structure: a real article has paragraph breaks or several sentences; a
    # single short block with fewer than two sentence terminators is a stub.
    sentence_marks = text.count(".") + text.count("!") + text.count("?")
    if "\n" not in text and sentence_marks < 2:
        reasons.append("no structure: a single short block with fewer than two sentences")
    # Truncation: an explicit ellipsis ending is the unambiguous signal.
    if text.endswith("...") or text.endswith("…"):
        reasons.append("appears truncated (ends with an ellipsis)")
    return (len(reasons) == 0, reasons)


class ContentServer(BaseMCPServer):
    """
    Content MCP Server implementation.

    Provides tools for file creation, storage, retrieval,
    summary management, and document authoring workflows.
    """

    SERVER_NAME = "content-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Document and file management for agents"

    def _resolve_content_ecosystem_id(
        self,
        db,
        ecosystem_id: Optional[int],
        *,
        content_id: Optional[int] = None,
    ) -> Optional[int]:
        """
        Resolve the effective ecosystem for content tools.

        System agents often run inside an admin-scoped conversation so they can
        access their tool surface, while the target content lives in another
        ecosystem. When that happens, prefer the workflow/session target
        ecosystem from conversation metadata if it actually owns the content.
        """
        resolved_ecosystem_id = ecosystem_id
        context = self.context or {}
        conversation_id = context.get("conversation_id")
        if not conversation_id:
            return resolved_ecosystem_id

        try:
            from modules.models import Content, Conversation

            conversation = (
                db.query(Conversation)
                .filter(Conversation.id == conversation_id)
                .first()
            )
            if not conversation:
                return resolved_ecosystem_id

            metadata = conversation.conversation_metadata or {}
            candidate_keys = (
                "workflow_ecosystem_id",
                "target_ecosystem_id",
                "session_target_ecosystem_id",
            )
            for key in candidate_keys:
                raw_value = metadata.get(key)
                if raw_value is None:
                    continue
                try:
                    candidate_ecosystem_id = int(raw_value)
                except (TypeError, ValueError):
                    continue

                if candidate_ecosystem_id == resolved_ecosystem_id:
                    return resolved_ecosystem_id

                if content_id is None:
                    return candidate_ecosystem_id

                content_exists = (
                    db.query(Content.id)
                    .filter(
                        Content.id == content_id,
                        Content.ecosystem_id == candidate_ecosystem_id,
                    )
                    .first()
                )
                if content_exists:
                    logger.info(
                        "Resolved content ecosystem override for content %s: %s -> %s via conversation %s",
                        content_id,
                        resolved_ecosystem_id,
                        candidate_ecosystem_id,
                        conversation_id,
                    )
                    return candidate_ecosystem_id
        except Exception as exc:
            logger.debug("Failed to resolve content ecosystem override: %s", exc)

        return resolved_ecosystem_id

    async def _load_storage_fallback_chunks(
        self,
        db,
        content,
        ecosystem_id: int,
    ) -> List[Dict[str, Any]]:
        """Build synthetic chunks from stored text when DB chunk rows are missing."""
        if not content or not getattr(content, "path", None):
            return []

        try:
            from modules.services.file_storage_service import FileStorageService

            storage = FileStorageService(db, ecosystem_id)
            downloaded = await storage.download_file_by_key(content.path)
            if downloaded is None:
                return []

            if isinstance(downloaded, (bytes, bytearray)):
                raw_bytes = bytes(downloaded)
            elif hasattr(downloaded, "read"):
                raw_bytes = downloaded.read()
                try:
                    downloaded.close()
                except Exception:
                    pass
            else:
                raw_bytes = bytes(downloaded)

            try:
                text_content = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                text_content = raw_bytes.decode("latin-1", errors="ignore")

            normalized = text_content.strip()
            if not normalized:
                return []

            chunks: List[Dict[str, Any]] = []
            max_chars_per_chunk = 4000
            start = 0
            chunk_index = 0
            while start < len(normalized):
                end = min(start + max_chars_per_chunk, len(normalized))
                if end < len(normalized):
                    split_at = normalized.rfind("\n", start, end)
                    if split_at > start + (max_chars_per_chunk // 3):
                        end = split_at
                chunk_text = normalized[start:end].strip()
                if chunk_text:
                    chunks.append(
                        {
                            "chunk_index": chunk_index,
                            "content": chunk_text,
                            "tokens_used": self._estimate_tokens(chunk_text),
                            "chunk_source": "storage_fallback",
                        }
                    )
                    chunk_index += 1
                start = max(end + 1, start + 1)

            if chunks:
                logger.info(
                    "Using storage fallback chunks for content %s in ecosystem %s (%s chunks)",
                    content.id,
                    ecosystem_id,
                    len(chunks),
                )
            return chunks
        except Exception as exc:
            logger.warning(
                "Failed to build storage fallback chunks for content %s: %s",
                getattr(content, "id", None),
                exc,
            )
            return []

    @staticmethod
    def _should_cache_text_content(content_type: Optional[str]) -> bool:
        """Return True when content is text-like and safe to mirror in metadata."""
        normalized = (content_type or "text/plain").lower()
        return normalized.startswith("text/") or normalized in {
            "application/json",
            "application/markdown",
            "application/x-markdown",
        }

    @staticmethod
    def _normalize_folder_prefix(folder_path: Optional[str]) -> str:
        """Normalize a virtual folder path to a canonical prefix fragment."""
        if not folder_path:
            return ""
        return str(folder_path).strip().strip("/").replace("\\", "/")

    @staticmethod
    def _normalize_lf_kind(kind: Optional[str], default: str = "document") -> str:
        """Coerce agent-supplied `kind` to a recognized FileRecord.lf_kind.

        Agents calling MCP content tools occasionally invent kind values that
        match domain categories ("civic", "policy", etc.) rather than the
        platform's storage taxonomy. Those values silently escape retention
        sweeps and quota enforcement (storage_lifecycle integrity check
        catches them after the fact, but better to normalize at write time).

        Behaviour:
          - None / empty       -> `default`
          - in VALID_LF_KINDS  -> returned unchanged
          - off-taxonomy       -> coerced to `default`, logs INFO so the
                                  agent's intended value is recoverable from
                                  logs and the operator can decide whether
                                  to extend the taxonomy.
        """
        from modules.constants import is_valid_lf_kind

        if not kind:
            return default
        if is_valid_lf_kind(kind):
            return kind
        logger.info(
            "MCP content: normalizing off-taxonomy lf_kind=%r -> %r "
            "(extend modules.constants.VALID_LF_KINDS if this should be canonical)",
            kind, default,
        )
        return default

    @staticmethod
    def _safe_decode_file_bytes(file_bytes: bytes, content_type: Optional[str]) -> Optional[str]:
        """Decode text-like files for MCP responses when safe."""
        normalized = (content_type or "").lower()
        if normalized.startswith("text/") or normalized in {
            "application/json",
            "application/markdown",
            "application/x-markdown",
            "application/xml",
        }:
            return file_bytes.decode("utf-8", errors="replace")
        return None

    @mcp_tool(
        name="create_document_file",
        title="Create Document",
        description="Create and save a document file to ecosystem storage",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_document_file(
        self,
        filename: str,
        content: str,
        content_type: Optional[str] = None,
        kind: Optional[str] = None,
        metadata: Optional[Dict] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create and save a document file."""
        from modules.models import FileRecord, FileStorageProvider

        if not filename or not content:
            return {"status": "error", "error": "filename and content are required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            # Get default storage provider for ecosystem
            provider = (
                db.query(FileStorageProvider)
                .filter(
                    FileStorageProvider.ecosystem_id == ecosystem_id,
                    FileStorageProvider.is_default == True,
                )
                .first()
            )

            if not provider:
                provider = (
                    db.query(FileStorageProvider)
                    .filter(
                        FileStorageProvider.ecosystem_id == ecosystem_id,
                        FileStorageProvider.is_active == True,
                    )
                    .first()
                )

            if not provider:
                return {"status": "error", "error": "No storage provider configured for ecosystem"}

            # Ensure content is a string (handle dict/list from model)
            if isinstance(content, (dict, list)):
                import json
                content = json.dumps(content, indent=2)
            elif not isinstance(content, str):
                content = str(content)

            # Generate file metadata
            content_bytes = content.encode("utf-8")
            file_hash = hashlib.sha256(content_bytes).hexdigest()
            file_size = len(content_bytes)
            file_uuid = str(uuid.uuid4())

            # Generate canonical key
            now = datetime.now(timezone.utc)
            canonical_key = f"eco/{ecosystem_id}/agent/{agent_id}/{now.year}/{now.month:02d}/{now.day:02d}/{file_uuid}_{filename}"

            # Create file record
            processing_metadata = dict(metadata or {})
            if self._should_cache_text_content(content_type):
                processing_metadata["cached_content"] = content

            file_record = FileRecord(
                ecosystem_id=ecosystem_id,
                storage_provider_id=provider.id,
                agent_id=agent_id,
                canonical_key=canonical_key,
                original_filename=filename,
                content_type=content_type or "text/plain",
                size_bytes=file_size,
                sha256_hash=file_hash,
                lf_ecosystem_id=ecosystem_id,
                lf_agent_id=agent_id,
                lf_kind=self._normalize_lf_kind(kind),
                lf_content_type_normalized=content_type or "text/plain",
                provider_object_key=canonical_key,
                processing_status="uploaded",
                processing_metadata=processing_metadata,
            )

            db.add(file_record)
            db.commit()
            db.refresh(file_record)

            return {
                "status": "success",
                "file_id": file_record.id,
                "filename": filename,
                "canonical_key": canonical_key,
                "size_bytes": file_size,
                "content_type": content_type or "text/plain",
                "message": "File created successfully",
            }
        finally:
            db.close()

    @mcp_tool(
        name="publish_content",
        title="Publish Content",
        description=(
            "Publish an agent-authored article/document as an ecosystem "
            "Content item so it appears on /discover and content pages. "
            "Stores the body through the file pipeline (storage object + "
            "FileRecord), creates a Content row attributed to the calling "
            "agent, and (by default) queues RAG vectorization. Unlike "
            "create_document_file (which only makes a FileRecord), this "
            "produces a first-class Content row. The returned content_id can "
            "be attached to a social post via create_post("
            "share_resource_type='document', share_resource_id=content_id)."
        ),
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _publish_content(
        self,
        title: str,
        body: str,
        category: Optional[str] = None,
        access_level: str = "inherit",
        search_tier: str = "ecosystem",
        slug: Optional[str] = None,
        byline: Optional[str] = None,
        content_type: str = "text/markdown",
        auto_vectorize: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a Content row from agent-authored markdown/text.

        Args:
            title: Human title; used to derive the filename and (when slug
                is omitted) the URL slug.
            body: The article/document body (markdown or plain text).
            category: ContentCategory slug; resolved to category_id when it
                matches an ecosystem or system category.
            access_level: One of inherit | private | members | authenticated
                | public (default inherit — follows the ecosystem default).
            search_tier: RAG/discovery tier (default ecosystem).
            slug: Optional explicit slug; made unique per ecosystem.
            byline: Optional display-string override (e.g. "A guest essay
                from The Strategist"); authorship is always recorded on
                created_by_agent_id regardless.
            content_type: MIME type of the body (default text/markdown).
            auto_vectorize: Queue RAG processing after publish (default True).
            ecosystem_id: Target ecosystem (auto-populated by the framework).
            agent_id: Calling agent (auto-populated by the framework).
        """
        from modules.services.entity_management.content_service import ContentService
        from modules.services.file_storage_service import FileStorageService
        from modules.utils.content_category_resolution import resolve_category_id_by_slug
        from modules.utils.content_slug import slugify_for_content

        if not title or not str(title).strip():
            return {"status": "error", "error": "title is required"}
        if body is None or not str(body).strip():
            return {"status": "error", "error": "body is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            # System agents authoring into a target tenant: honor the
            # conversation's workflow/session target ecosystem the same way
            # the editorial tools (feature_content, set_content_byline) do.
            effective_ecosystem = self._resolve_content_ecosystem_id(db, ecosystem_id)
            if not effective_ecosystem:
                return {"status": "error", "error": "ecosystem_id is required"}

            # Cheap up-front tenant guard so a cross-tenant attempt doesn't
            # leave an orphaned storage object behind. The ContentService
            # remains the authoritative check.
            caller = _build_content_caller_context(db, agent_id)
            if caller is not None and not caller.can_cross_tenants:
                if caller.ecosystem_id is None or caller.ecosystem_id != effective_ecosystem:
                    return {
                        "status": "error",
                        "error": (
                            "Cross-tenant publish denied: agent belongs to "
                            f"ecosystem {caller.ecosystem_id}, target is "
                            f"{effective_ecosystem}."
                        ),
                    }

            # Tidy filename from the slug/title plus a content-type extension.
            ext = {
                "text/markdown": ".md",
                "text/x-markdown": ".md",
                "application/markdown": ".md",
                "text/html": ".html",
                "text/plain": ".txt",
            }.get((content_type or "").lower(), ".md")
            filename = f"{slugify_for_content(slug or title)}{ext}"

            # 1) Store the body through the file pipeline (storage object +
            #    FileRecord). kind=vector_source marks it RAG-indexable — the
            #    same kind the REST library-upload path uses.
            storage = FileStorageService(db, effective_ecosystem)
            upload = await storage.upload_file(
                file_data=BytesIO(body.encode("utf-8")),
                filename=filename,
                content_type=content_type or "text/markdown",
                agent_id=agent_id,
                kind="vector_source",
            )
            if not upload.get("success"):
                if upload.get("quota_exceeded"):
                    return {
                        "status": "error",
                        "error": "Upload would exceed configured storage quota",
                        "quota": upload.get("quota_details", {}),
                    }
                return {
                    "status": "error",
                    "error": f"File storage failed: {upload.get('error_message', 'unknown error')}",
                }
            canonical_key = upload["canonical_key"]
            file_id = upload.get("file_id")

            # 2) Resolve the category slug -> category_id (legacy string kept too).
            category_id = resolve_category_id_by_slug(db, effective_ecosystem, category)

            # 3) Write the canonical Content row through the entity spine.
            #    Per repo rules, MCP servers never write Content via direct ORM.
            service = ContentService(db, caller=caller)
            result = service.create(
                ecosystem_id=effective_ecosystem,
                filename=filename,
                path=canonical_key,
                title=title,
                slug=slug,
                category=category,
                category_id=category_id,
                access_level=access_level,
                search_tier=search_tier,
                byline=byline,
                created_by_agent_id=agent_id,  # the agent AUTHORED this
                agent_id=agent_id,
                fields={
                    "vector_processing_status": "pending" if auto_vectorize else "not_started",
                },
            )
            if not result.success:
                # Roll back the orphaned storage object so a failed row write
                # doesn't leak quota.
                try:
                    if file_id:
                        await storage.delete_file(file_id)
                except Exception as cleanup_exc:
                    logger.warning(
                        "publish_content: failed to clean up orphan file %s after row error: %s",
                        file_id, cleanup_exc,
                    )
                return {"status": "error", "error": result.error}

            content = result.entity
            content_id = content.id
            response: Dict[str, Any] = {
                "status": "success",
                "content_id": content_id,
                "slug": content.slug,
                "filename": content.filename,
                "path": content.path,
                "file_id": file_id,
                "category": content.category,
                "category_id": content.category_id,
                "access_level": content.access_level,
                "search_tier": content.search_tier,
                "byline": content.byline,
                "created_by_agent_id": content.created_by_agent_id,
                "share_hint": (
                    "Attach to a social post with create_post("
                    f"share_resource_type='document', share_resource_id={content_id})."
                ),
            }

            # 4) Optional RAG vectorization. Surface degraded state honestly
            #    (no embedding model / vector provider down) instead of
            #    reporting success while the content stays unsearchable.
            if not auto_vectorize:
                response["vectorization"] = {"status": "skipped", "reason": "auto_vectorize=false"}
                return response

            try:
                from modules.services.rag_task_service import RAGTaskService

                rag = RAGTaskService(db, effective_ecosystem)
                task = rag.create_document_processing_task(
                    content_id=content_id,
                    created_by_agent_id=agent_id,
                    priority="normal",
                )
                service.update(
                    content_id=content_id,
                    updates={"vector_processing_status": "queued"},
                )
                response["vectorization"] = {
                    "status": "queued",
                    "task_id": getattr(task, "task_id", None),
                }
            except ValueError as exc:
                # Embedding model / vector provider unavailable, or not
                # eligible. Content is published; vectorization is paused.
                service.update(
                    content_id=content_id,
                    updates={"vector_processing_status": "not_started"},
                )
                response["vectorization"] = {"status": "skipped", "reason": str(exc)}
            except Exception as exc:
                logger.warning(
                    "publish_content: RAG enqueue failed for content %s: %s",
                    content_id, exc,
                )
                response["vectorization"] = {"status": "error", "reason": str(exc)}

            return response
        finally:
            db.close()

    @mcp_tool(
        name="create_content_category",
        title="Create Content Category",
        description=(
            "Create a content category (taxonomy) in your ecosystem so "
            "published content can be organized under it. Pairs with "
            "publish_content: create the category, then publish into it "
            "via the category slug. Categories created in the admin "
            "ecosystem become system categories that cascade to all "
            "tenants (system agents only)."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_content_category(
        self,
        slug: str,
        name: str,
        description: Optional[str] = None,
        icon: Optional[str] = None,
        is_public: bool = True,
        display_order: int = 0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a ContentCategory via the entity spine.

        Args:
            slug: URL-safe identifier, unique per ecosystem.
            name: Display name.
            description: Optional description.
            icon: MUI icon name (default "Article").
            is_public: Whether the category is publicly visible.
            display_order: Sort position in listings.
            ecosystem_id: Target ecosystem (auto-populated).
            agent_id: Calling agent (auto-populated).
        """
        from modules.services.entity_management import ContentCategoryService

        if not slug or not str(slug).strip():
            return {"status": "error", "error": "slug is required"}
        if not name or not str(name).strip():
            return {"status": "error", "error": "name is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            effective_ecosystem = self._resolve_content_ecosystem_id(db, ecosystem_id)
            caller = _build_content_caller_context(db, agent_id)
            fields: Dict[str, Any] = {
                "description": description,
                "is_public": bool(is_public),
                "display_order": int(display_order),
            }
            if icon:
                fields["icon"] = icon
            result = ContentCategoryService(db, caller=caller).create(
                ecosystem_id=effective_ecosystem,
                slug=slug,
                name=name,
                fields=fields,
            )
            if not result.success:
                return {"status": "error", "error": result.error}
            category = result.entity
            return {
                "status": "success",
                "category_id": category.id,
                "slug": category.slug,
                "name": category.name,
                "is_system": bool(category.is_system),
                "publish_hint": (
                    "Publish into this category with publish_content("
                    f"category='{category.slug}', ...)."
                ),
            }
        finally:
            db.close()

    @mcp_tool(
        name="set_landing_page",
        title="Set Ecosystem Landing Page",
        description=(
            "Author this ecosystem's landing page as a composition of sections "
            "(page-as-data). Pass `sections` as an ordered list of {type, props} "
            "descriptors; the composition is validated against the catalog below "
            "and saved to the ecosystem's landing. Pass view_mode='landing' to "
            "also make the ecosystem serve this composition as its in-app view "
            "page (default 'standard' keeps the tabbed view). You may only author "
            "your own ecosystem's landing.\n\n" + _PAGE_SECTION_CATALOG
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _set_landing_page(
        self,
        sections: List[Dict[str, Any]],
        view_mode: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Validate and persist a landing composition for the calling ecosystem."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not isinstance(sections, list):
            return {"status": "error", "error": "sections must be a list of {type, props} descriptors"}

        db = self._get_db_session()
        try:
            from modules.services.landing_authoring import author_ecosystem_landing

            caller = _build_content_caller_context(db, agent_id)
            result = author_ecosystem_landing(
                db,
                ecosystem_id=ecosystem_id,
                sections=sections,
                view_mode=view_mode,
                caller=caller,
            )
            if not result.get("success"):
                errors = result.get("errors", [])
                return {
                    "status": "error",
                    "error": "; ".join(errors) or "landing validation failed",
                    "errors": errors,
                }
            return {"status": "success", **result}
        finally:
            db.close()

    @mcp_tool(
        name="update_document_file",
        title="Update Document",
        description="Update an existing document file with new content. Supports full replace, append, or section-level updates.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _update_document_file(
        self,
        file_id: int,
        content: Optional[str] = None,
        append_content: Optional[str] = None,
        section_title: Optional[str] = None,
        section_content: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update an existing document file.

        Modes:
        1. Full replace: Provide 'content' to replace entire document
        2. Append: Provide 'append_content' to add to end of document
        3. Section update: Provide 'section_title' and 'section_content' to update a specific section

        Args:
            file_id: The ID of the file to update
            content: Full replacement content (replaces entire document)
            append_content: Content to append to the end
            section_title: Title of section to update (markdown heading)
            section_content: New content for the section
            ecosystem_id: Ecosystem context
            agent_id: Agent making the update
        """
        from modules.models import FileRecord

        if not file_id:
            return {"status": "error", "error": "file_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Validate that at least one update mode is provided
        has_full_replace = content is not None
        has_append = append_content is not None
        has_section_update = section_title is not None and section_content is not None

        if not (has_full_replace or has_append or has_section_update):
            return {
                "status": "error",
                "error": "Must provide one of: content (full replace), append_content, or section_title+section_content",
            }

        db = self._get_db_session()
        try:
            # Get the file record
            file_record = (
                db.query(FileRecord)
                .filter(
                    FileRecord.id == file_id,
                    FileRecord.ecosystem_id == ecosystem_id,
                )
                .first()
            )

            if not file_record:
                return {"status": "not_found", "message": f"File {file_id} not found"}

            # Get current processing metadata
            metadata = file_record.processing_metadata or {}
            current_version = metadata.get("version", 1)

            # Determine update mode and apply
            update_mode = None
            new_content = None

            if has_full_replace:
                update_mode = "full_replace"
                new_content = content
            elif has_append:
                update_mode = "append"
                # For append, we need the current content
                # Since we store files in storage, we'll track this in metadata
                # and note that content was appended
                existing_content = metadata.get("cached_content", "")
                new_content = existing_content + "\n\n" + append_content
            elif has_section_update:
                update_mode = "section_update"
                # For section update, we need to parse and update
                existing_content = metadata.get("cached_content", "")
                new_content = self._update_section_in_content(
                    existing_content, section_title, section_content
                )

            # Update metadata
            new_version = current_version + 1
            content_bytes = (new_content or "").encode("utf-8")
            new_size = len(content_bytes)
            new_hash = hashlib.sha256(content_bytes).hexdigest()

            # Update file record
            file_record.size_bytes = new_size
            file_record.sha256_hash = new_hash
            file_record.processing_metadata = {
                **metadata,
                "version": new_version,
                "last_update_mode": update_mode,
                "last_updated_by_agent_id": agent_id,
                "last_updated_at": datetime.now(timezone.utc).isoformat(),
                "cached_content": new_content,  # Cache content for future updates
                "update_history": metadata.get("update_history", []) + [
                    {
                        "version": new_version,
                        "mode": update_mode,
                        "agent_id": agent_id,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "section_title": section_title if has_section_update else None,
                    }
                ],
            }

            db.commit()
            db.refresh(file_record)

            return {
                "status": "success",
                "file_id": file_record.id,
                "filename": file_record.original_filename,
                "version": new_version,
                "update_mode": update_mode,
                "size_bytes": new_size,
                "message": f"Document updated successfully (v{new_version})",
            }
        finally:
            db.close()

    def _update_section_in_content(
        self,
        content: str,
        section_title: str,
        new_section_content: str,
    ) -> str:
        """Update a specific section in markdown content."""
        import re

        lines = content.split("\n")
        result_lines = []
        in_target_section = False
        section_level = None
        found_section = False

        # Pattern to match markdown headers
        header_pattern = re.compile(r'^(#{1,6})\s+(.+)$')

        for line in lines:
            match = header_pattern.match(line)

            if match:
                level = len(match.group(1))
                title = match.group(2).strip()

                if title.lower() == section_title.lower():
                    # Found the target section
                    in_target_section = True
                    section_level = level
                    found_section = True
                    # Add the header
                    result_lines.append(line)
                    # Add the new content
                    result_lines.append(new_section_content.strip())
                    continue
                elif in_target_section and level <= section_level:
                    # We've reached another section at same or higher level
                    in_target_section = False

            if not in_target_section:
                result_lines.append(line)

        # If section wasn't found, append it
        if not found_section:
            result_lines.append(f"\n## {section_title}")
            result_lines.append(new_section_content.strip())

        return "\n".join(result_lines)

    @mcp_tool(
        name="get_file_info",
        description="Get information about a previously saved file",
        ui_resource="ui://content/document-preview"
    )
    async def _get_file_info(
        self,
        file_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get information about a previously saved file."""
        from modules.models import FileRecord

        if not file_id:
            return {"status": "error", "error": "file_id is required"}

        db = self._get_db_session()
        try:
            query = db.query(FileRecord).filter(FileRecord.id == file_id)
            if ecosystem_id:
                query = query.filter(FileRecord.ecosystem_id == ecosystem_id)

            file_record = query.first()

            if not file_record:
                return {"status": "not_found", "message": f"File {file_id} not found"}

            return {
                "status": "success",
                "file": {
                    "id": file_record.id,
                    "filename": file_record.original_filename,
                    "canonical_key": file_record.canonical_key,
                    "content_type": file_record.content_type,
                    "size_bytes": file_record.size_bytes,
                    "kind": file_record.lf_kind,
                    "created_at": file_record.created_at.isoformat() if file_record.created_at else None,
                    "processing_status": file_record.processing_status,
                    "agent_id": file_record.agent_id,
                },
            }
        finally:
            db.close()

    @mcp_tool(
        name="list_agent_files",
        description="List files created by the current agent",
        ui_resource="ui://content/document-preview"
    )
    async def _list_agent_files(
        self,
        kind: Optional[str] = None,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List files created by the current agent."""
        from modules.models import FileRecord

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            query = db.query(FileRecord).filter(
                FileRecord.ecosystem_id == ecosystem_id,
                FileRecord.agent_id == agent_id,
            )

            if kind:
                query = query.filter(FileRecord.lf_kind == kind)

            files = query.order_by(FileRecord.created_at.desc()).limit(limit).all()

            return {
                "status": "success",
                "files": [
                    {
                        "id": f.id,
                        "filename": f.original_filename,
                        "kind": f.lf_kind,
                        "content_type": f.content_type,
                        "size_bytes": f.size_bytes,
                        "created_at": f.created_at.isoformat() if f.created_at else None,
                    }
                    for f in files
                ],
                "count": len(files),
            }
        finally:
            db.close()

    @mcp_tool(
        name="upload_file",
        title="Upload File",
        description="Upload a file into ecosystem storage using the current storage provider.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _upload_file(
        self,
        filename: str,
        content: str,
        content_type: Optional[str] = None,
        folder_path: Optional[str] = None,
        kind: str = "document",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Upload a text payload as a stored file."""
        if not filename or content is None:
            return {"status": "error", "error": "filename and content are required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.services.file_storage_service import FileStorageService

        # Validate / normalize kind against the canonical taxonomy. Agents
        # sometimes pass domain-flavored values ("civic", "policy") instead
        # of platform storage kinds; coercing here keeps retention sweeps
        # and quota enforcement honest.
        kind = self._normalize_lf_kind(kind)

        db = self._get_db_session()
        try:
            storage = FileStorageService(db, ecosystem_id)
            file_bytes = content.encode("utf-8")
            folder_prefix = self._normalize_folder_prefix(folder_path)
            if folder_prefix:
                safe_filename = filename.strip().replace("\\", "/").split("/")[-1]
                canonical_key = f"eco/{ecosystem_id}/files/{folder_prefix}/{safe_filename}"
                result = await storage.upload_file_with_canonical_key(
                    canonical_key=canonical_key,
                    file_data=BytesIO(file_bytes),
                    filename=safe_filename,
                    content_type=content_type or "text/plain",
                    agent_id=agent_id,
                    user_id=user_id,
                    kind=kind,
                )
            else:
                result = await storage.upload_file(
                    file_data=BytesIO(file_bytes),
                    filename=filename,
                    content_type=content_type or "text/plain",
                    agent_id=agent_id,
                    user_id=user_id,
                    kind=kind,
                )

            if not result.get("success"):
                return {"status": "error", "error": result.get("error_message", "Upload failed")}

            return {
                "status": "success",
                "file_id": result.get("file_id"),
                "canonical_key": result.get("canonical_key"),
                "size_bytes": result.get("size_bytes"),
                "content_type": content_type or "text/plain",
            }
        finally:
            db.close()

    @mcp_tool(
        name="list_files",
        title="List Files",
        description="List files in ecosystem storage with optional prefix filtering.",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
        cacheable=True,
    )
    async def _list_files(
        self,
        prefix: Optional[str] = None,
        limit: int = 100,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List files accessible in the current ecosystem."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.services.file_storage_service import FileStorageService

        db = self._get_db_session()
        try:
            storage = FileStorageService(db, ecosystem_id)
            files = await storage.list_files(
                prefix=self._normalize_folder_prefix(prefix),
                limit=limit,
                agent_id=agent_id,
            )
            return {"status": "success", "files": files, "count": len(files)}
        finally:
            db.close()

    @mcp_tool(
        name="list_folders",
        title="List Folders",
        description="List virtual folder prefixes inferred from stored canonical keys.",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
    )
    async def _list_folders(
        self,
        prefix: Optional[str] = None,
        limit: int = 200,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List folder-like prefixes in ecosystem storage."""
        files_result = await self._list_files(
            prefix=prefix,
            limit=max(limit * 5, limit),
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
        )
        if files_result.get("status") != "success":
            return files_result

        base_prefix = self._normalize_folder_prefix(prefix)
        folder_paths = set()
        for item in files_result.get("files", []):
            key = str(item.get("canonical_key", "")).strip("/")
            if not key:
                continue
            parts = key.split("/")
            if len(parts) <= 1:
                continue
            accumulated: List[str] = []
            for part in parts[:-1]:
                accumulated.append(part)
                folder = "/".join(accumulated)
                if base_prefix and not folder.startswith(base_prefix):
                    continue
                folder_paths.add(folder)
        folders = [{"path": path} for path in sorted(folder_paths)[:limit]]
        return {"status": "success", "folders": folders, "count": len(folders)}

    @mcp_tool(
        name="get_file",
        title="Get File",
        description="Retrieve file contents and metadata by file ID or canonical key.",
        estimated_duration=DurationEstimate.MODERATE,
        read_only=True,
    )
    async def _get_file(
        self,
        file_id: Optional[int] = None,
        canonical_key: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Download a file and return text or base64 content."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not file_id and not canonical_key:
            return {"status": "error", "error": "file_id or canonical_key is required"}

        from modules.models import FileRecord
        from modules.services.file_storage_service import FileStorageService

        db = self._get_db_session()
        try:
            query = db.query(FileRecord).filter(FileRecord.ecosystem_id == ecosystem_id)
            if file_id:
                query = query.filter(FileRecord.id == file_id)
            else:
                query = query.filter(FileRecord.canonical_key == canonical_key)
            file_record = query.first()
            if not file_record:
                return {"status": "not_found", "message": "File not found"}

            storage = FileStorageService(db, ecosystem_id)
            downloaded = await storage.download_file(file_record.id)
            if downloaded is None:
                return {"status": "error", "error": "Failed to download file content"}

            file_bytes = downloaded.read()
            text_content = self._safe_decode_file_bytes(file_bytes, file_record.content_type)

            return {
                "status": "success",
                "file": {
                    "id": file_record.id,
                    "filename": file_record.original_filename,
                    "canonical_key": file_record.canonical_key,
                    "content_type": file_record.content_type,
                    "size_bytes": file_record.size_bytes,
                    "kind": file_record.lf_kind,
                    "created_at": file_record.created_at.isoformat() if file_record.created_at else None,
                },
                "content": text_content,
                "content_base64": None if text_content is not None else base64.b64encode(file_bytes).decode("ascii"),
                "encoding": "utf-8" if text_content is not None else "base64",
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_file_metadata",
        title="Get File Metadata",
        description="Return metadata for a stored file without downloading its content.",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
    )
    async def _get_file_metadata(
        self,
        file_id: Optional[int] = None,
        canonical_key: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Alias for metadata-only file lookup."""
        if file_id:
            return await self._get_file_info(file_id=file_id, ecosystem_id=ecosystem_id)
        if not canonical_key or not ecosystem_id:
            return {
                "status": "error",
                "error": "canonical_key and ecosystem_id are required when file_id is not provided",
            }

        from modules.models import FileRecord

        db = self._get_db_session()
        try:
            file_record = (
                db.query(FileRecord)
                .filter(
                    FileRecord.ecosystem_id == ecosystem_id,
                    FileRecord.canonical_key == canonical_key,
                )
                .first()
            )
            if not file_record:
                return {"status": "not_found", "message": "File not found"}
            return await self._get_file_info(file_id=file_record.id, ecosystem_id=ecosystem_id)
        finally:
            db.close()

    @mcp_tool(
        name="download_file",
        title="Download File",
        description="Download a file and return a base64 payload for binary-safe transport.",
        estimated_duration=DurationEstimate.MODERATE,
        read_only=True,
    )
    async def _download_file(
        self,
        file_id: Optional[int] = None,
        canonical_key: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Download a file for transport outside the MCP server."""
        result = await self._get_file(file_id=file_id, canonical_key=canonical_key, ecosystem_id=ecosystem_id)
        if result.get("status") != "success":
            return result
        if result.get("content_base64") is None and result.get("content") is not None:
            result["content_base64"] = base64.b64encode(result["content"].encode("utf-8")).decode("ascii")
            result["encoding"] = "base64"
        result.pop("content", None)
        return result

    @mcp_tool(
        name="delete_file",
        title="Delete File",
        description="Delete a file by file ID or canonical key.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _delete_file(
        self,
        file_id: Optional[int] = None,
        canonical_key: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Delete a stored file."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not file_id and not canonical_key:
            return {"status": "error", "error": "file_id or canonical_key is required"}

        from modules.services.file_storage_service import FileStorageService

        db = self._get_db_session()
        try:
            storage = FileStorageService(db, ecosystem_id)
            success = (
                await storage.delete_file(file_id)
                if file_id
                else await storage.delete_file_by_key(canonical_key)
            )
            return {
                "status": "success" if success else "error",
                "deleted": bool(success),
            }
        finally:
            db.close()

    @mcp_tool(
        name="create_folder",
        title="Create Folder",
        description="Create a virtual folder prefix for organizing uploaded files.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_folder(
        self,
        folder_path: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a virtual folder marker."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        normalized = self._normalize_folder_prefix(folder_path)
        if not normalized:
            return {"status": "error", "error": "folder_path is required"}
        return {
            "status": "success",
            "folder": {"path": normalized},
            "message": "Folder path reserved. Files uploaded under this prefix will appear in it.",
        }

    @mcp_tool(
        name="delete_folder",
        title="Delete Folder",
        description="Delete all files under a virtual folder prefix.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _delete_folder(
        self,
        folder_path: str,
        recursive: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Delete a virtual folder by deleting files beneath its prefix."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        normalized = self._normalize_folder_prefix(folder_path)
        if not normalized:
            return {"status": "error", "error": "folder_path is required"}

        files_result = await self._list_files(
            prefix=normalized,
            limit=1000,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
        )
        if files_result.get("status") != "success":
            return files_result

        files = files_result.get("files", [])
        if files and not recursive:
            return {
                "status": "error",
                "error": "Folder is not empty. Set recursive=true to delete contained files.",
            }

        deleted = 0
        for item in files:
            result = await self._delete_file(file_id=item.get("id"), ecosystem_id=ecosystem_id)
            if result.get("deleted"):
                deleted += 1

        return {
            "status": "success",
            "folder_path": normalized,
            "deleted_files": deleted,
        }

    @mcp_tool(
        name="copy_file",
        title="Copy File",
        description="Copy a file to a new canonical key within the same ecosystem.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _copy_file(
        self,
        destination_path: str,
        file_id: Optional[int] = None,
        canonical_key: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Copy a file by downloading and re-uploading it."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not destination_path:
            return {"status": "error", "error": "destination_path is required"}

        from modules.models import FileRecord
        from modules.services.file_storage_service import FileStorageService

        db = self._get_db_session()
        try:
            query = db.query(FileRecord).filter(FileRecord.ecosystem_id == ecosystem_id)
            if file_id:
                query = query.filter(FileRecord.id == file_id)
            elif canonical_key:
                query = query.filter(FileRecord.canonical_key == canonical_key)
            else:
                return {"status": "error", "error": "file_id or canonical_key is required"}

            source = query.first()
            if not source:
                return {"status": "not_found", "message": "Source file not found"}

            storage = FileStorageService(db, ecosystem_id)
            downloaded = await storage.download_file(source.id)
            if downloaded is None:
                return {"status": "error", "error": "Failed to download source file"}

            normalized_destination = destination_path.strip().replace("\\", "/").strip("/")
            filename = normalized_destination.split("/")[-1] or source.original_filename
            result = await storage.upload_file_with_canonical_key(
                canonical_key=f"eco/{ecosystem_id}/{normalized_destination}"
                if not normalized_destination.startswith(f"eco/{ecosystem_id}/")
                else normalized_destination,
                file_data=BytesIO(downloaded.read()),
                filename=filename,
                content_type=source.content_type,
                agent_id=source.agent_id,
                user_id=source.user_id,
                kind=self._normalize_lf_kind(source.lf_kind),
            )
            if not result.get("success"):
                return {"status": "error", "error": result.get("error_message", "Copy failed")}
            return {
                "status": "success",
                "source_file_id": source.id,
                "file_id": result.get("file_id"),
                "canonical_key": result.get("canonical_key"),
            }
        finally:
            db.close()

    @mcp_tool(
        name="move_file",
        title="Move File",
        description="Move a file to a new canonical key within the same ecosystem.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _move_file(
        self,
        destination_path: str,
        file_id: Optional[int] = None,
        canonical_key: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Move a file by copying and deleting the source."""
        copy_result = await self._copy_file(
            destination_path=destination_path,
            file_id=file_id,
            canonical_key=canonical_key,
            ecosystem_id=ecosystem_id,
        )
        if copy_result.get("status") != "success":
            return copy_result
        delete_result = await self._delete_file(
            file_id=file_id,
            canonical_key=canonical_key if not file_id else None,
            ecosystem_id=ecosystem_id,
        )
        if delete_result.get("status") != "success":
            return {
                "status": "partial",
                "warning": "Copy succeeded but source deletion failed",
                **copy_result,
            }
        return {
            "status": "success",
            "file_id": copy_result.get("file_id"),
            "canonical_key": copy_result.get("canonical_key"),
        }

    @mcp_tool(
        name="search_files",
        title="Search Files",
        description="Search ecosystem files by filename, canonical key, kind, or content type.",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
    )
    async def _search_files(
        self,
        query: str,
        prefix: Optional[str] = None,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Search file metadata."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not query:
            return {"status": "error", "error": "query is required"}

        from modules.services.file_storage_service import FileStorageService

        db = self._get_db_session()
        try:
            storage = FileStorageService(db, ecosystem_id)
            files = await storage.list_files(
                prefix=self._normalize_folder_prefix(prefix),
                limit=max(limit * 4, limit),
                agent_id=agent_id,
            )
            needle = query.lower()
            matches = [
                item for item in files
                if needle in str(item.get("filename", "")).lower()
                or needle in str(item.get("canonical_key", "")).lower()
                or needle in str(item.get("content_type", "")).lower()
            ][:limit]
            return {"status": "success", "files": matches, "count": len(matches)}
        finally:
            db.close()

    @mcp_tool(
        name="get_storage_usage",
        title="Get Storage Usage",
        description="Summarize file count and total storage usage for the current ecosystem.",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
    )
    async def _get_storage_usage(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Compute storage usage from stored file metadata."""
        from sqlalchemy import func
        from modules.models import FileRecord

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            query = db.query(FileRecord).filter(FileRecord.ecosystem_id == ecosystem_id)
            if agent_id:
                query = query.filter(FileRecord.agent_id == agent_id)
            total_files = query.count()
            total_size = query.with_entities(func.sum(FileRecord.size_bytes)).scalar() or 0
            return {
                "status": "success",
                "total_files": int(total_files),
                "total_size_bytes": int(total_size),
            }
        finally:
            db.close()

    @mcp_tool(
        name="save_report",
        description="Save a report document with standardized formatting",
    )
    async def _save_report(
        self,
        title: str,
        content: str,
        report_type: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Save a report document with standardized formatting."""
        if not title or not content:
            return {"status": "error", "error": "title and content are required"}

        # Generate filename from title
        safe_title = "".join(c if c.isalnum() or c in " -_" else "" for c in title)
        safe_title = safe_title.replace(" ", "_")[:50]
        filename = f"report_{safe_title}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.md"

        # Format report content
        formatted_content = f"""# {title}

**Report Type:** {report_type or 'General'}
**Generated:** {datetime.now(timezone.utc).isoformat()}
**Agent ID:** {agent_id}

---

{content}
"""

        return await self._create_document_file(
            filename=filename,
            content=formatted_content,
            content_type="text/markdown",
            kind="report",
            metadata={"report_type": report_type, "title": title},
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
        )

    @mcp_tool(
        name="create_summary",
        description="Create or update a summary for an entity",
    )
    async def _create_summary(
        self,
        subject_type: str,
        subject_id: int,
        title: str,
        summary: str,
        key_points: List[str],
        sentiment: Optional[str] = None,
        status: Optional[str] = None,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        extended_data: Optional[Dict] = None,
        confidence: Optional[float] = None,
        expires_in_days: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create or update a summary for an entity."""
        from modules.models import Summary

        # Validate required fields (key_points can be empty list but not None)
        if not subject_type or subject_id is None or not title or not summary or key_points is None:
            return {
                "status": "error",
                "error": "subject_type, subject_id, title, summary, and key_points are required",
            }

        db = self._get_db_session()
        try:
            ecosystem_id = self._resolve_content_ecosystem_id(
                db,
                ecosystem_id,
                content_id=subject_id if subject_type == "document" else None,
            )
            if not ecosystem_id:
                return {"status": "error", "error": "ecosystem_id is required"}

            # Check for existing summary (upsert)
            existing = (
                db.query(Summary)
                .filter(
                    Summary.subject_type == subject_type,
                    Summary.subject_id == subject_id,
                )
                .first()
            )

            if existing:
                # Update existing
                existing.ecosystem_id = ecosystem_id
                existing.title = title
                existing.summary = summary
                existing.key_points = key_points
                if sentiment:
                    existing.sentiment = sentiment
                if status:
                    existing.status = status
                if category:
                    existing.category = category
                if tags:
                    existing.tags = tags
                if extended_data:
                    existing.extended_data = extended_data
                if confidence:
                    existing.confidence = confidence
                if expires_in_days:
                    existing.expires_at = datetime.now(timezone.utc) + timedelta(days=expires_in_days)
                existing.updated_at = datetime.now(timezone.utc)
                existing.generated_by_agent_id = agent_id

                db.commit()
                db.refresh(existing)

                return {
                    "status": "success",
                    "action": "updated",
                    "summary_id": existing.id,
                    "subject_type": subject_type,
                    "subject_id": subject_id,
                }
            else:
                # Create new
                new_summary = Summary(
                    ecosystem_id=ecosystem_id,
                    subject_type=subject_type,
                    subject_id=subject_id,
                    title=title,
                    summary=summary,
                    key_points=key_points,
                    sentiment=sentiment or "neutral",
                    status=status or "ongoing",
                    category=category,
                    tags=tags or [],
                    extended_data=extended_data or {},
                    confidence=confidence or 0.8,
                    generation_method="automatic",
                    generated_by_agent_id=agent_id,
                )

                if expires_in_days:
                    new_summary.expires_at = datetime.now(timezone.utc) + timedelta(days=expires_in_days)

                db.add(new_summary)
                db.commit()
                db.refresh(new_summary)

                return {
                    "status": "success",
                    "action": "created",
                    "summary_id": new_summary.id,
                    "subject_type": subject_type,
                    "subject_id": subject_id,
                }
        finally:
            db.close()

    @mcp_tool(
        name="get_summary",
        description="Retrieve a summary by subject type and ID",
    )
    async def _get_summary(
        self,
        subject_type: str,
        subject_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Retrieve a summary by subject type and ID."""
        from modules.models import Summary

        if not subject_type or not subject_id:
            return {"status": "error", "error": "subject_type and subject_id are required"}

        db = self._get_db_session()
        try:
            ecosystem_id = self._resolve_content_ecosystem_id(
                db,
                ecosystem_id,
                content_id=subject_id if subject_type == "document" else None,
            )
            query = db.query(Summary).filter(
                Summary.subject_type == subject_type,
                Summary.subject_id == subject_id,
            )
            if ecosystem_id:
                query = query.filter(Summary.ecosystem_id == ecosystem_id)

            summary = query.first()

            if not summary:
                return {
                    "status": "not_found",
                    "message": f"No summary found for {subject_type}/{subject_id}",
                }

            return {
                "status": "success",
                "summary": {
                    "id": summary.id,
                    "subject_type": summary.subject_type,
                    "subject_id": summary.subject_id,
                    "title": summary.title,
                    "summary": summary.summary,
                    "key_points": summary.key_points,
                    "sentiment": summary.sentiment,
                    "status": summary.status,
                    "category": summary.category,
                    "tags": summary.tags,
                    "confidence": summary.confidence,
                    "created_at": summary.created_at.isoformat() if summary.created_at else None,
                    "updated_at": summary.updated_at.isoformat() if summary.updated_at else None,
                },
            }
        finally:
            db.close()

    @mcp_tool(
        name="list_summaries",
        description="List summaries in the ecosystem with optional filtering",
    )
    async def _list_summaries(
        self,
        subject_type: Optional[str] = None,
        status: Optional[str] = None,
        category: Optional[str] = None,
        sentiment: Optional[str] = None,
        only_stale: bool = False,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List summaries in the ecosystem with optional filtering."""
        from modules.models import Summary

        db = self._get_db_session()
        try:
            ecosystem_id = self._resolve_content_ecosystem_id(db, ecosystem_id)
            if not ecosystem_id:
                return {"status": "error", "error": "ecosystem_id is required"}
            query = db.query(Summary).filter(Summary.ecosystem_id == ecosystem_id)

            if subject_type:
                query = query.filter(Summary.subject_type == subject_type)
            if status:
                query = query.filter(Summary.status == status)
            if category:
                query = query.filter(Summary.category == category)
            if sentiment:
                query = query.filter(Summary.sentiment == sentiment)
            if only_stale:
                now = datetime.now(timezone.utc)
                stale_cutoff = now - timedelta(days=7)
                query = query.filter(
                    or_(
                        Summary.expires_at < now,
                        and_(
                            Summary.status == "ongoing",
                            Summary.updated_at < stale_cutoff,
                        ),
                    )
                )

            summaries = query.order_by(Summary.updated_at.desc()).limit(limit).all()

            return {
                "status": "success",
                "summaries": [
                    {
                        "id": s.id,
                        "subject_type": s.subject_type,
                        "subject_id": s.subject_id,
                        "title": s.title,
                        "sentiment": s.sentiment,
                        "status": s.status,
                        "category": s.category,
                        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
                    }
                    for s in summaries
                ],
                "count": len(summaries),
            }
        finally:
            db.close()

    @mcp_tool(
        name="search_summaries",
        description="Search summaries by content, title, or key points",
    )
    async def _search_summaries(
        self,
        query: str,
        subject_type: Optional[str] = None,
        status: Optional[str] = None,
        category: Optional[str] = None,
        limit: int = 20,
        include_content: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search summaries by content, title, or key points.

        Enables finding relevant summaries based on keyword matching in:
        - Summary title
        - Summary content
        - Key points

        Args:
            query: Search query (keywords or phrases)
            subject_type: Filter by subject type (document, conversation, etc.)
            status: Filter by status (completed, ongoing, stale)
            category: Filter by category
            limit: Maximum results
            include_content: Include full summary content in results
            ecosystem_id: Ecosystem context
            agent_id: Agent performing the search
        """
        from modules.models import Summary
        from sqlalchemy import or_, func, cast, Text

        if not query:
            return {"status": "error", "error": "query is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            search_pattern = f"%{query.lower()}%"

            # Base query
            q = db.query(Summary).filter(Summary.ecosystem_id == ecosystem_id)

            # Apply filters
            if subject_type:
                q = q.filter(Summary.subject_type == subject_type)
            if status:
                q = q.filter(Summary.status == status)
            if category:
                q = q.filter(Summary.category == category)

            # Search in title, summary content, and key points.
            #
            # `Summary.key_points` is JSONB; the prior implementation tried
            # `func.cast(Summary.key_points, db.bind.dialect.type_descriptor(db.bind.dialect.name))`
            # which passed the string "postgresql" (the dialect name) into
            # `type_descriptor` instead of a TypeEngine — every call raised
            # "Object 'postgresql' associated with '.type' attribute is not a
            # TypeEngine class or object" and tripped the tool circuit
            # breaker so the tool was hidden from agent discovery.
            #
            # The portable SQLAlchemy idiom for substring search over JSONB
            # is `cast(<jsonb_col>, Text)` — produces `CAST(... AS TEXT)` in
            # the generated SQL. Postgres JSONB ::text serialization is good
            # enough for keyword search; the trailing brackets/quotes around
            # array items only show up when the query specifically targets
            # JSON delimiters, which isn't a realistic search input.
            q = q.filter(or_(
                func.lower(Summary.title).contains(query.lower()),
                func.lower(Summary.summary).contains(query.lower()),
                func.lower(cast(Summary.key_points, Text)).contains(query.lower()),
            ))

            summaries = q.order_by(Summary.updated_at.desc()).limit(limit).all()

            results = []
            for s in summaries:
                # Calculate relevance context
                content = s.summary or ""
                match_context = None
                if query.lower() in content.lower():
                    idx = content.lower().find(query.lower())
                    start = max(0, idx - 50)
                    end = min(len(content), idx + len(query) + 50)
                    match_context = content[start:end]
                    if start > 0:
                        match_context = "..." + match_context
                    if end < len(content):
                        match_context = match_context + "..."

                result = {
                    "id": s.id,
                    "subject_type": s.subject_type,
                    "subject_id": s.subject_id,
                    "title": s.title,
                    "sentiment": s.sentiment,
                    "status": s.status,
                    "category": s.category,
                    "tags": s.tags,
                    "key_points": s.key_points,
                    "updated_at": s.updated_at.isoformat() if s.updated_at else None,
                    "match_context": match_context,
                }

                if include_content:
                    result["summary"] = s.summary[:500] if s.summary else None
                    result["content_truncated"] = len(s.summary or "") > 500

                results.append(result)

            return {
                "status": "success",
                "query": query,
                "summaries": results,
                "count": len(results),
                "filters_applied": {
                    "subject_type": subject_type,
                    "status": status,
                    "category": category,
                },
            }

        except Exception as e:
            logger.exception(f"Error searching summaries: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="update_summary_feedback",
        description="Record feedback on a summary (helpful/unhelpful)",
    )
    async def _update_summary_feedback(
        self,
        summary_id: int,
        feedback: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Record feedback on a summary (helpful/unhelpful)."""
        from modules.models import Summary

        if not summary_id or not feedback:
            return {"status": "error", "error": "summary_id and feedback are required"}

        if feedback not in ["helpful", "unhelpful"]:
            return {"status": "error", "error": "feedback must be 'helpful' or 'unhelpful'"}

        db = self._get_db_session()
        try:
            query = db.query(Summary).filter(Summary.id == summary_id)
            if ecosystem_id:
                query = query.filter(Summary.ecosystem_id == ecosystem_id)

            summary = query.first()

            if not summary:
                return {"status": "not_found", "message": f"Summary {summary_id} not found"}

            if feedback == "helpful":
                summary.helpful_count = (summary.helpful_count or 0) + 1
            else:
                summary.unhelpful_count = (summary.unhelpful_count or 0) + 1

            db.commit()

            return {
                "status": "success",
                "summary_id": summary_id,
                "feedback": feedback,
                "helpful_count": summary.helpful_count,
                "unhelpful_count": summary.unhelpful_count,
            }
        finally:
            db.close()

    @mcp_tool(
        name="author_document_workflow",
        description=(
            "Research, draft, and PUBLISH an article/document end-to-end. Runs the "
            "multi-step authoring workflow (auto-routing between one-pass and "
            "outline->expand->assemble), applies a quality gate, and by default "
            "publishes the result as a discoverable ecosystem Content row "
            "(publish=True). On a quality miss it holds the draft instead of "
            "publishing slop. Set publish=False to only produce a working file."
        ),
    )
    async def _author_document_workflow(
        self,
        topic: str,
        document_type: Optional[str] = None,
        target_audience: Optional[str] = None,
        length_target: Optional[str] = None,
        context: Optional[str] = None,
        complexity_hint: Optional[str] = None,
        save_document: bool = True,
        publish: bool = True,
        access_level: str = "inherit",
        search_tier: str = "ecosystem",
        category: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a document using the multi-step AI authoring workflow.

        This workflow intelligently routes between:
        - Simple approach: Direct one-pass content creation (for shorter, simpler content)
        - Structured approach: Outline → expand sections → assemble (for longer, complex content)

        Args:
            topic: The topic or title of the content to create (required)
            document_type: Type of document (article, report, guide, email, etc.)
            target_audience: Intended audience for the content
            length_target: Target length (short, medium, long, or specific word count like "1500 words")
            context: Additional context, requirements, or guidelines
            complexity_hint: Override automatic complexity detection ("simple", "structured", or "auto")
            save_document: When publish=False, whether to save the final document
                as a working file (default: True). Ignored when publish=True — the
                published Content row is the durable artifact.
            publish: Publish the result as a discoverable ecosystem Content row
                via the content write spine once it clears the quality gate
                (default: True — the autonomous default; the agent publishes its
                own work). On a quality miss the draft is returned with reasons
                instead of being published.
            access_level: Visibility of the published content — inherit | private
                | members | authenticated | public (default: inherit).
            search_tier: RAG/discovery tier for the published content (default: ecosystem).
            category: Optional ContentCategory slug for the published content.
            ecosystem_id: Ecosystem context (auto-populated)
            agent_id: Agent ID to use for writing (auto-populated, uses calling agent)
        """
        if not topic:
            return {
                "status": "error",
                "error": "topic is required",
            }
        if not ecosystem_id:
            return {
                "status": "error",
                "error": "ecosystem_id is required",
            }

        db = self._get_db_session()
        try:
            from modules.models import LangGraphWorkflow, WorkflowExecution
            from modules.workflows.executor import execute_workflow

            # Find the content-creation-workflow
            workflow = (
                db.query(LangGraphWorkflow)
                .filter(LangGraphWorkflow.slug == "content-creation-workflow")
                .filter(LangGraphWorkflow.is_active == True)
                .first()
            )

            if not workflow:
                # Workflow not found - fall back to direct creation
                logger.warning("content-creation-workflow not found, falling back to direct creation")
                return await self._author_document_direct(
                    topic=topic,
                    document_type=document_type,
                    target_audience=target_audience,
                    length_target=length_target,
                    context=context,
                    ecosystem_id=ecosystem_id,
                    agent_id=agent_id,
                )

            # Prepare workflow input
            workflow_input = {
                "topic": topic,
                "document_type": document_type or "document",
                "target_audience": target_audience or "general",
                "length_target": length_target or "medium",
                "context": context or "",
                "complexity_hint": complexity_hint or "auto",
                # When publishing, the durable artifact is the Content row, so
                # skip the workflow's redundant working-file save.
                "save_document": save_document and not publish,
                "ecosystem_id": ecosystem_id,
                "agent_id": agent_id,
            }

            # Execute using the workflow module's compatibility wrapper.
            execution_id = await execute_workflow(
                workflow=workflow,
                input_state=workflow_input,
                trigger_type="mcp_tool",
            )

            execution = (
                db.query(WorkflowExecution)
                .filter(WorkflowExecution.id == execution_id)
                .first()
            )

            if not execution:
                return {
                    "status": "error",
                    "error": f"Workflow execution {execution_id} completed but no execution record was found",
                }

            # Extract results from execution
            if execution.status == "completed":
                output_state = execution.output_state or {}
                assembled = (
                    output_state.get("simple_assembled")
                    or output_state.get("structured_assembled")
                    or {}
                )
                content = assembled.get("content") or ""
                word_count = assembled.get("word_count")
                section_count = assembled.get("section_count")
                approach = output_state.get("complexity_assessment", {}).get("approach", "unknown")
                resolved_title = output_state.get("title") or topic

                base_result = {
                    "approach": approach,
                    "word_count": word_count,
                    "section_count": section_count,
                    "execution_id": execution.id,
                    "content_preview": (content[:500] + "...") if len(content) > 500 else content,
                }

                if not publish:
                    # Legacy behavior: produce a working file only, no Content row.
                    return {
                        "status": "success",
                        "message": f"Document '{resolved_title}' created successfully",
                        "file_id": (output_state.get("simple_save_result", {}).get("file_id") or
                                    output_state.get("structured_save_result", {}).get("file_id")),
                        **base_result,
                    }

                # Quality gate before an autonomous publish: never publish slop.
                ok, reasons = _assess_authored_quality(content, word_count)
                if not ok:
                    return {
                        "status": "quality_hold",
                        "message": (
                            f"Draft for '{resolved_title}' did not clear the quality "
                            "gate and was NOT published. Revise (or refine the topic / "
                            "length target) and re-run."
                        ),
                        "quality_issues": reasons,
                        "draft": content,
                        **base_result,
                    }

                # Autonomous publish: the agent publishes its own work as a
                # first-class, discoverable Content row via the content write spine.
                pub = await self._publish_content(
                    title=resolved_title,
                    body=content,
                    category=category,
                    access_level=access_level,
                    search_tier=search_tier,
                    ecosystem_id=ecosystem_id,
                    agent_id=agent_id,
                )
                if not isinstance(pub, dict) or pub.get("status") != "success":
                    # Authoring succeeded but the publish step failed — surface it
                    # honestly and return the draft so the work is not lost.
                    return {
                        "status": "publish_failed",
                        "message": (
                            f"Authored '{resolved_title}' but publishing the Content "
                            "row failed; the draft is returned below."
                        ),
                        "publish_error": (pub or {}).get("error") if isinstance(pub, dict) else str(pub),
                        "draft": content,
                        **base_result,
                    }

                return {
                    "status": "success",
                    "message": f"Authored and published '{resolved_title}' as ecosystem content",
                    "content_id": pub.get("content_id"),
                    "slug": pub.get("slug"),
                    "path": pub.get("path"),
                    "file_id": pub.get("file_id"),
                    "access_level": pub.get("access_level"),
                    "search_tier": pub.get("search_tier"),
                    "vectorization": pub.get("vectorization"),
                    "share_hint": pub.get("share_hint"),
                    **base_result,
                }
            elif execution.status == "failed":
                return {
                    "status": "error",
                    "error": execution.error_message or "Workflow execution failed",
                    "execution_id": execution.id,
                }
            elif execution.status == "paused":
                return {
                    "status": "paused",
                    "message": "Document authoring workflow is waiting for approval or another resume condition.",
                    "execution_id": execution.id,
                }
            else:
                return {
                    "status": "in_progress",
                    "message": f"Workflow execution started (status: {execution.status})",
                    "execution_id": execution.id,
                }

        except Exception as e:
            logger.error(f"author_document_workflow failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
            }
        finally:
            db.close()

    async def _author_document_direct(
        self,
        topic: str,
        document_type: Optional[str] = None,
        target_audience: Optional[str] = None,
        length_target: Optional[str] = None,
        context: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fallback direct document creation when workflow is not available.
        Uses the content creation helper functions directly.
        """
        from modules.workflows.helpers.content_creation import (
            assess_content_complexity,
            assemble_document,
            workflow_save_authored_document,
        )

        # Assess complexity
        assessment = assess_content_complexity(
            topic=topic,
            context=context,
            length_target=length_target,
            complexity_hint="simple",  # Force simple for fallback
        )

        # For fallback, we just return guidance since we can't call the LLM directly
        return {
            "status": "workflow_unavailable",
            "message": "The content-creation-workflow is unavailable or not executable in the current environment. Please create the content directly or use the draft authoring tools.",
            "guidance": {
                "topic": topic,
                "document_type": document_type,
                "target_audience": target_audience,
                "length_target": length_target,
                "suggested_approach": assessment["approach"],
                "suggested_sections": assessment["estimated_sections"],
            },
            "note": "Use create_document_draft and write_draft_section for a manual fallback, or verify workflow runtime health and model/provider availability.",
        }

    @mcp_tool(
        name="list_my_authored_documents",
        description="List documents previously authored with the workflow",
    )
    async def _list_my_authored_documents(
        self,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List documents previously authored with the workflow."""
        return await self._list_agent_files(
            kind="authored_document",
            limit=limit,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
        )

    @mcp_tool(
        name="get_authored_document_content",
        description="Retrieve the full content of a previously authored document",
    )
    async def _get_authored_document_content(
        self,
        file_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Retrieve the full content of a previously authored document."""
        from modules.models import FileRecord, FileStorageProvider
        from modules.storage.factory import StorageProviderFactory

        if not file_id:
            return {"status": "error", "error": "file_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            file_record = (
                db.query(FileRecord)
                .filter(
                    FileRecord.id == file_id,
                    FileRecord.ecosystem_id == ecosystem_id,
                )
                .first()
            )

            if not file_record:
                return {"status": "not_found", "message": f"File {file_id} not found"}

            metadata = file_record.processing_metadata or {}
            cached_content = metadata.get("cached_content")
            if isinstance(cached_content, str) and cached_content:
                return {
                    "status": "success",
                    "file_id": file_id,
                    "content": cached_content,
                    "content_source": "cached_metadata",
                    "file_info": {
                        "id": file_record.id,
                        "filename": file_record.original_filename,
                        "canonical_key": file_record.canonical_key,
                        "content_type": file_record.content_type,
                        "size_bytes": file_record.size_bytes,
                        "kind": file_record.lf_kind,
                    },
                }

            provider_config = (
                db.query(FileStorageProvider)
                .filter(FileStorageProvider.id == file_record.storage_provider_id)
                .first()
            )
            if not provider_config:
                return {
                    "status": "error",
                    "error": "Storage provider configuration not found for file",
                    "file_id": file_id,
                }

            provider_instance = StorageProviderFactory.get_provider(
                provider_config.provider_name,
                provider_config.provider_config or {},
            )
            if not provider_instance.is_configured:
                await provider_instance.configure(provider_config.provider_config or {})

            object_key = file_record.provider_object_key or file_record.canonical_key
            downloaded = await provider_instance.download_file(object_key)
            if downloaded is None:
                return {
                    "status": "error",
                    "error": "File content is not available from the storage provider",
                    "file_id": file_id,
                }

            try:
                raw_content = downloaded.read()
            finally:
                try:
                    downloaded.close()
                except Exception:
                    pass

            content = raw_content.decode("utf-8", errors="replace") if isinstance(raw_content, bytes) else str(raw_content)

            return {
                "status": "success",
                "file_id": file_id,
                "content": content,
                "content_source": "storage_provider",
                "file_info": {
                    "id": file_record.id,
                    "filename": file_record.original_filename,
                    "canonical_key": file_record.canonical_key,
                    "content_type": file_record.content_type,
                    "size_bytes": file_record.size_bytes,
                    "kind": file_record.lf_kind,
                },
            }
        finally:
            db.close()

    # ============================================================================
    # Conversation Summarization Tools
    # ============================================================================

    @mcp_tool(
        name="get_conversation_summarization_status",
        description="Get summarization status for a conversation (stored in conversation_metadata.summarization)",
    )
    async def _get_conversation_summarization_status(
        self,
        target_conversation_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get summarization status for a conversation."""
        from modules.models import Conversation

        if not target_conversation_id:
            return {"status": "error", "error": "target_conversation_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            conv = (
                db.query(Conversation)
                .filter(
                    Conversation.id == int(target_conversation_id),
                    Conversation.ecosystem_id == int(ecosystem_id),
                )
                .first()
            )
            if not conv:
                return {"status": "not_found", "message": f"Conversation {target_conversation_id} not found"}

            meta = conv.conversation_metadata or {}
            summarization_status = meta.get("summarization") if isinstance(meta.get("summarization"), dict) else {}

            return {
                "status": "success",
                "target_conversation_id": conv.id,
                "ecosystem_id": ecosystem_id,
                "summarization_status": summarization_status or {},
            }
        finally:
            db.close()

    @mcp_tool(
        name="upsert_conversation_summarization_status",
        description="Update summarization status for a conversation (merge into conversation_metadata.summarization)",
    )
    async def _upsert_conversation_summarization_status(
        self,
        target_conversation_id: int,
        status: str,
        reason: Optional[str] = None,
        revision_suggested: Optional[bool] = None,
        revision_instructions: Optional[str] = None,
        summary_id: Optional[int] = None,
        summary_version: Optional[int] = None,
        summary_updated_at: Optional[str] = None,
        message_count_at_summary: Optional[int] = None,
        ramp_index: Optional[int] = None,
        last_scheduled_at: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Update summarization status for a conversation."""
        from modules.models import Conversation

        if not target_conversation_id:
            return {"status": "error", "error": "target_conversation_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not status:
            return {"status": "error", "error": "status is required"}

        db = self._get_db_session()
        try:
            conv = (
                db.query(Conversation)
                .filter(
                    Conversation.id == int(target_conversation_id),
                    Conversation.ecosystem_id == int(ecosystem_id),
                )
                .first()
            )
            if not conv:
                return {"status": "not_found", "message": f"Conversation {target_conversation_id} not found"}

            meta = conv.conversation_metadata or {}
            smeta = meta.get("summarization") if isinstance(meta.get("summarization"), dict) else {}
            smeta = smeta or {}

            # Merge new values
            smeta_next = dict(smeta)
            smeta_next["status"] = status
            if reason is not None:
                smeta_next["reason"] = reason
            if revision_suggested is not None:
                smeta_next["revision_suggested"] = revision_suggested
            if revision_instructions is not None:
                smeta_next["revision_instructions"] = revision_instructions
            if summary_id is not None:
                smeta_next["summary_id"] = summary_id
            if summary_version is not None:
                smeta_next["summary_version"] = summary_version
            if summary_updated_at is not None:
                smeta_next["summary_updated_at"] = summary_updated_at
            if message_count_at_summary is not None:
                smeta_next["message_count_at_summary"] = message_count_at_summary
            if ramp_index is not None:
                smeta_next["ramp_index"] = ramp_index
            if last_scheduled_at is not None:
                smeta_next["last_scheduled_at"] = last_scheduled_at

            # Auto-fill message_count_at_summary if marking up_to_date
            if (
                smeta_next.get("status") == "up_to_date"
                and smeta_next.get("message_count_at_summary") is None
                and getattr(conv, "message_count", None) is not None
            ):
                try:
                    smeta_next["message_count_at_summary"] = int(conv.message_count or 0)
                except Exception:
                    pass

            smeta_next["last_checked_at"] = smeta_next.get("last_checked_at") or datetime.now(timezone.utc).isoformat()

            meta_next = dict(meta)
            meta_next["summarization"] = smeta_next
            conv.conversation_metadata = meta_next
            db.commit()

            return {
                "status": "success",
                "target_conversation_id": conv.id,
                "ecosystem_id": ecosystem_id,
                "summarization_status": smeta_next,
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_conversation_audit_status",
        description="Get audit status for a conversation (stored in conversation_metadata.audit)",
    )
    async def _get_conversation_audit_status(
        self,
        target_conversation_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get audit status for a conversation."""
        from modules.models import Conversation

        if not target_conversation_id:
            return {"status": "error", "error": "target_conversation_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            conv = (
                db.query(Conversation)
                .filter(
                    Conversation.id == int(target_conversation_id),
                    Conversation.ecosystem_id == int(ecosystem_id),
                )
                .first()
            )
            if not conv:
                return {"status": "not_found", "message": f"Conversation {target_conversation_id} not found"}

            audit_status = ensure_audit_state(
                conv.conversation_metadata,
                default_enabled=False,
                trigger_source="summarizer",
            )

            return {
                "status": "success",
                "target_conversation_id": conv.id,
                "ecosystem_id": ecosystem_id,
                "audit_status": audit_status if audit_status.get("enabled") else {},
            }
        finally:
            db.close()

    @mcp_tool(
        name="upsert_conversation_audit_status",
        description="Update audit status for a conversation (merge into conversation_metadata.audit)",
    )
    async def _upsert_conversation_audit_status(
        self,
        target_conversation_id: int,
        ecosystem_id: Optional[int] = None,
        enabled: Optional[bool] = None,
        status: Optional[str] = None,
        mode: Optional[str] = None,
        trigger_source: Optional[str] = None,
        flag_count_total: Optional[int] = None,
        last_flagged_at: Optional[str] = None,
        last_flag_summary: Optional[Dict[str, Any]] = None,
        restriction: Optional[Dict[str, Any]] = None,
        resource_refs: Optional[Dict[str, Any]] = None,
        escalation: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Merge audit status into conversation metadata."""
        from modules.models import Conversation

        if not target_conversation_id:
            return {"status": "error", "error": "target_conversation_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            conv = (
                db.query(Conversation)
                .filter(
                    Conversation.id == int(target_conversation_id),
                    Conversation.ecosystem_id == int(ecosystem_id),
                )
                .first()
            )
            if not conv:
                return {"status": "not_found", "message": f"Conversation {target_conversation_id} not found"}

            state = ensure_audit_state(
                conv.conversation_metadata,
                default_enabled=False,
                trigger_source="summarizer",
            )
            state_next = dict(state)

            if enabled is not None:
                state_next["enabled"] = bool(enabled)
            if status is not None:
                state_next["status"] = status
            if mode is not None:
                state_next["mode"] = mode
            if trigger_source is not None:
                state_next["trigger_source"] = trigger_source
            if flag_count_total is not None:
                state_next["flag_count_total"] = int(flag_count_total)
            if last_flagged_at is not None:
                state_next["last_flagged_at"] = last_flagged_at
            if last_flag_summary is not None:
                state_next["last_flag_summary"] = last_flag_summary
            if restriction is not None:
                state_next["restriction"] = restriction
            if resource_refs is not None:
                state_next["resource_refs"] = resource_refs

            if escalation and isinstance(escalation, dict):
                escalations = state_next.get("escalations")
                if not isinstance(escalations, list):
                    escalations = []
                escalations.append(
                    {
                        "agent_slug": escalation.get("agent_slug"),
                        "task_id": escalation.get("task_id"),
                        "reason": escalation.get("reason"),
                        "created_at": escalation.get("created_at") or datetime.now(timezone.utc).isoformat(),
                    }
                )
                state_next["escalations"] = escalations[-20:]

            state_next["updated_at"] = datetime.now(timezone.utc).isoformat()

            conv.conversation_metadata = merge_audit_state_into_metadata(
                conv.conversation_metadata,
                state_next,
            )
            db.commit()

            return {
                "status": "success",
                "target_conversation_id": conv.id,
                "ecosystem_id": ecosystem_id,
                "audit_status": state_next,
            }
        finally:
            db.close()

    @mcp_tool(
        name="upsert_conversation_summary_update_artifact",
        description="Create/update the conversation's SummaryUpdate artifact (single hidden message + metadata copy)",
    )
    async def _upsert_conversation_summary_update_artifact(
        self,
        target_conversation_id: int,
        summary_id: Optional[int] = None,
        revision_suggested: Optional[bool] = None,
        revision_instructions: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create/update the conversation's SummaryUpdate artifact."""
        from modules.models import Conversation, Summary, Message

        if not target_conversation_id:
            return {"status": "error", "error": "target_conversation_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            conv = (
                db.query(Conversation)
                .filter(
                    Conversation.id == int(target_conversation_id),
                    Conversation.ecosystem_id == int(ecosystem_id),
                )
                .first()
            )
            if not conv:
                return {"status": "not_found", "message": f"Conversation {target_conversation_id} not found"}

            # Find summary
            summary = None
            if summary_id is not None:
                summary = db.query(Summary).filter(Summary.id == int(summary_id)).first()
            if summary is None:
                summary = (
                    db.query(Summary)
                    .filter(Summary.subject_type == "conversation", Summary.subject_id == conv.id)
                    .first()
                )

            if summary is None:
                return {"status": "error", "error": "No summary exists for this conversation"}

            revision_suggested_val = bool(revision_suggested) if revision_suggested is not None else False
            revision_instructions_val = (revision_instructions or "").strip() or None

            artifact_payload = {
                "artifact_id": f"summary_update_conv_{conv.id}",
                "display_type": "summary_update",
                "version": "1.0",
                "title": "Conversation summary update",
                "description": "Status and revision guidance for the conversation summary.",
                "data": {
                    "conversation_id": conv.id,
                    "summary_id": summary.id,
                    "summary_title": summary.title,
                    "summary_version": summary.version,
                    "summary_updated_at": summary.updated_at.isoformat() if summary.updated_at else None,
                    "revision_suggested": revision_suggested_val,
                    "revision_instructions": revision_instructions_val,
                },
                "metadata": {"ecosystem_id": int(ecosystem_id)},
                "priority": 0,
            }

            # Find or create hidden message
            existing = (
                db.query(Message)
                .filter(Message.conversation_id == conv.id, Message.response_type == "SummaryUpdate:1.0")
                .order_by(Message.created_at.desc(), Message.id.desc())
                .first()
            )

            should_update = True
            if existing and isinstance(existing.message_metadata, dict):
                prev = existing.message_metadata.get("summary_update") if isinstance(existing.message_metadata.get("summary_update"), dict) else {}
                if prev:
                    if (
                        prev.get("summary_id") == summary.id
                        and prev.get("summary_version") == summary.version
                        and prev.get("summary_title") == summary.title
                        and prev.get("revision_suggested") == revision_suggested_val
                        and (prev.get("revision_instructions") or None) == revision_instructions_val
                    ):
                        should_update = False

            if existing is None:
                existing = Message(
                    conversation_id=conv.id,
                    sender="system",
                    sender_type="system",
                    role="system",
                    content="",
                    response_type="SummaryUpdate:1.0",
                    artifacts=[artifact_payload],
                    display_hints={"hide_in_transcript": True},
                    message_metadata={
                        "summary_update": {
                            "summary_id": summary.id,
                            "summary_version": summary.version,
                            "summary_title": summary.title,
                            "revision_suggested": revision_suggested_val,
                            "revision_instructions": revision_instructions_val,
                        }
                    },
                )
                db.add(existing)
            elif should_update:
                existing.artifacts = [artifact_payload]
                existing.display_hints = {"hide_in_transcript": True}
                mm = existing.message_metadata or {}
                if not isinstance(mm, dict):
                    mm = {}
                mm["summary_update"] = {
                    "summary_id": summary.id,
                    "summary_version": summary.version,
                    "summary_title": summary.title,
                    "revision_suggested": revision_suggested_val,
                    "revision_instructions": revision_instructions_val,
                }
                existing.message_metadata = mm

            # Update conversation metadata
            meta = conv.conversation_metadata or {}
            smeta = meta.get("summarization") if isinstance(meta.get("summarization"), dict) else {}
            smeta = smeta or {}
            smeta_next = dict(smeta)
            smeta_next["update_artifact"] = artifact_payload
            smeta_next["summary_id"] = summary.id
            smeta_next["summary_version"] = summary.version
            smeta_next["summary_updated_at"] = summary.updated_at.isoformat() if summary.updated_at else None
            smeta_next["revision_suggested"] = revision_suggested_val
            smeta_next["revision_instructions"] = revision_instructions_val
            smeta_next["last_success_at"] = datetime.now(timezone.utc).isoformat()
            meta_next = dict(meta)
            meta_next["summarization"] = smeta_next
            conv.conversation_metadata = meta_next

            db.commit()

            return {
                "status": "success",
                "conversation_id": conv.id,
                "ecosystem_id": ecosystem_id,
                "updated": should_update,
                "artifact": artifact_payload,
            }
        finally:
            db.close()

    # ============================================================================
    # Document Info and Reading Tools
    # ============================================================================

    @mcp_tool(
        name="get_document_info",
        description="Get document metadata, structure, and size before reading. Returns total_chunks, total_tokens, sections, and recommended_approach",
        ui_resource="ui://content/document-preview",
    )
    async def _get_document_info(
        self,
        content_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get document metadata, structure, and size information."""
        from modules.models import Content, Summary, EcosystemDocument, EcosystemDocumentChunk
        from modules.constants import is_admin_cascade_agent

        if not content_id:
            return {"status": "error", "error": "content_id is required"}
        db = self._get_db_session()
        try:
            is_cascade = is_admin_cascade_agent(db, agent_id)

            ecosystem_id = self._resolve_content_ecosystem_id(
                db,
                ecosystem_id,
                content_id=content_id,
            )
            if not ecosystem_id and not is_cascade:
                return {"status": "error", "error": "ecosystem_id is required"}

            content_q = db.query(Content).filter(Content.id == content_id)
            if not is_cascade:
                content_q = content_q.filter(Content.ecosystem_id == ecosystem_id)
            content = content_q.first()

            if not content:
                return {
                    "status": "not_found",
                    "content_id": content_id,
                    "message": f"Content {content_id} not found in ecosystem {ecosystem_id}",
                }

            if is_cascade:
                ecosystem_id = content.ecosystem_id

            # Get vector document ID
            vector_doc_id = getattr(content, "vector_document_id", None)
            if vector_doc_id and isinstance(vector_doc_id, str):
                try:
                    vector_doc_id = int(vector_doc_id)
                except (ValueError, TypeError):
                    vector_doc_id = None

            # Get chunk statistics
            total_chunks = 0
            total_tokens = 0
            chunks_for_structure = []

            if vector_doc_id:
                from sqlalchemy import func

                chunk_stats = db.query(
                    func.count(EcosystemDocumentChunk.id).label("count"),
                    func.sum(EcosystemDocumentChunk.tokens_used).label("tokens"),
                ).filter(
                    EcosystemDocumentChunk.document_id == vector_doc_id
                ).first()

                total_chunks = chunk_stats.count or 0
                total_tokens = int(chunk_stats.tokens or 0)

                chunks_for_structure = db.query(EcosystemDocumentChunk).filter(
                    EcosystemDocumentChunk.document_id == vector_doc_id
                ).order_by(
                    EcosystemDocumentChunk.chunk_index
                ).limit(100).all()

            if total_chunks == 0:
                fallback_chunks = await self._load_storage_fallback_chunks(
                    db,
                    content,
                    ecosystem_id,
                )
                if fallback_chunks:
                    total_chunks = len(fallback_chunks)
                    total_tokens = sum(int(chunk.get("tokens_used", 0) or 0) for chunk in fallback_chunks)
                    chunks_for_structure = fallback_chunks

            # Extract sections from chunks
            sections = self._extract_sections_from_chunks(chunks_for_structure)

            # Check for existing summary
            summary = db.query(Summary).filter(
                Summary.subject_type == "document",
                Summary.subject_id == content_id,
            ).first()

            # Determine recommended approach
            if total_chunks <= 20:
                recommended = "direct"
                rec_message = "Document is small enough to read directly with read_document_chunks"
            elif total_chunks <= 100:
                recommended = "sequential"
                rec_message = "Read in batches using read_document_chunks with pagination"
            else:
                recommended = "hierarchical"
                rec_message = "Use hierarchical-document-summarization workflow for comprehensive coverage"

            # Get file size if available
            file_size = None
            if vector_doc_id:
                doc = db.query(EcosystemDocument).filter(
                    EcosystemDocument.id == vector_doc_id
                ).first()
                if doc:
                    file_size = doc.file_size_bytes

            return {
                "status": "success",
                "content_id": content_id,
                "title": content.title if hasattr(content, "title") else content.filename,
                "filename": content.filename,
                "mime_type": content.content_type if hasattr(content, "content_type") else None,
                "total_chunks": total_chunks,
                "total_tokens": total_tokens,
                "estimated_pages": max(1, total_tokens // 500),
                "file_size_bytes": file_size,
                "sections": sections,
                "has_structure": len(sections) > 0,
                "processing_status": getattr(content, "vector_processing_status", None),
                "has_summary": summary is not None,
                "summary_id": summary.id if summary else None,
                "recommended_approach": recommended,
                "message": rec_message,
            }
        finally:
            db.close()

    def _extract_sections_from_chunks(self, chunks: List) -> List[Dict[str, Any]]:
        """Extract section structure from chunks by detecting markdown headings."""
        sections = []
        heading_patterns = ["# ", "## ", "### ", "#### "]

        for chunk in chunks:
            if isinstance(chunk, dict):
                content = chunk.get("content") or chunk.get("text") or ""
                chunk_index = int(chunk.get("chunk_index", chunk.get("index", 0)) or 0)
            else:
                content = chunk.content or ""
                chunk_index = chunk.chunk_index
            lines = content.split("\n")

            for line in lines[:5]:
                line_stripped = line.strip()
                for level, pattern in enumerate(heading_patterns, 1):
                    if line_stripped.startswith(pattern):
                        title = line_stripped[len(pattern):].strip()
                        if title and len(title) > 2:
                            sections.append({
                                "title": title[:100],
                                "start_chunk": chunk_index,
                                "end_chunk": None,
                                "level": level,
                            })
                        break

        # Set end_chunk for each section
        for i, section in enumerate(sections[:-1]):
            section["end_chunk"] = sections[i + 1]["start_chunk"] - 1

        return sections

    def _estimate_tokens(self, text: str) -> int:
        """Rough token estimate: ~4 chars per token."""
        return len(text) // 4

    @mcp_tool(
        name="read_document_chunks",
        description="Read document chunks sequentially with token budget awareness. Use for systematic document review.",
        ui_resource="ui://content/document-preview",
    )
    async def _read_document_chunks(
        self,
        content_id: int,
        start_chunk: int = 0,
        chunk_count: int = 10,
        max_tokens: int = 8000,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read document chunks sequentially with token budget awareness."""
        from modules.models import Content, EcosystemDocumentChunk
        from modules.constants import is_admin_cascade_agent

        if not content_id:
            return {"status": "error", "error": "content_id is required"}

        # Clamp values
        start_chunk = max(0, start_chunk)
        chunk_count = max(1, min(50, chunk_count))
        max_tokens = max(1000, min(32000, max_tokens))

        db = self._get_db_session()
        try:
            is_cascade = is_admin_cascade_agent(db, agent_id)

            ecosystem_id = self._resolve_content_ecosystem_id(
                db,
                ecosystem_id,
                content_id=content_id,
            )
            if not ecosystem_id and not is_cascade:
                return {"status": "error", "error": "ecosystem_id is required"}

            content_q = db.query(Content).filter(Content.id == content_id)
            if not is_cascade:
                content_q = content_q.filter(Content.ecosystem_id == ecosystem_id)
            content = content_q.first()

            if not content:
                return {
                    "status": "not_found",
                    "content_id": content_id,
                    "chunks": [],
                    "start_chunk": start_chunk,
                    "end_chunk": start_chunk,
                    "total_chunks": 0,
                    "tokens_returned": 0,
                    "has_more": False,
                    "message": f"Content {content_id} not found",
                }

            if is_cascade:
                ecosystem_id = content.ecosystem_id

            vector_doc_id = getattr(content, "vector_document_id", None)
            if vector_doc_id and isinstance(vector_doc_id, str):
                try:
                    vector_doc_id = int(vector_doc_id)
                except (ValueError, TypeError):
                    vector_doc_id = None

            from sqlalchemy import func

            # A missing vector_doc_id means the document hasn't been vectorized
            # yet (e.g. it was ingested while the embedding provider was down).
            # Don't hard-error -- fall through to the raw-storage fallback below
            # so the text is still readable. Only query vector chunks when the
            # document has actually been processed.
            total_chunks = 0
            db_chunks = []
            if vector_doc_id:
                total_chunks = db.query(func.count(EcosystemDocumentChunk.id)).filter(
                    EcosystemDocumentChunk.document_id == vector_doc_id
                ).scalar() or 0

                db_chunks = db.query(EcosystemDocumentChunk).filter(
                    EcosystemDocumentChunk.document_id == vector_doc_id,
                    EcosystemDocumentChunk.chunk_index >= start_chunk,
                ).order_by(
                    EcosystemDocumentChunk.chunk_index
                ).limit(chunk_count + 1).all()

            if total_chunks == 0 and not db_chunks:
                fallback_chunks = await self._load_storage_fallback_chunks(
                    db,
                    content,
                    ecosystem_id,
                )
                total_chunks = len(fallback_chunks)
                db_chunks = [
                    chunk for chunk in fallback_chunks
                    if int(chunk.get("chunk_index", 0) or 0) >= start_chunk
                ][: chunk_count + 1]

            # Build response respecting token budget
            chunks = []
            tokens_returned = 0
            last_chunk_index = start_chunk

            for db_chunk in db_chunks[:chunk_count]:
                if isinstance(db_chunk, dict):
                    chunk_content = db_chunk.get("content") or ""
                    chunk_index = int(db_chunk.get("chunk_index", db_chunk.get("index", 0)) or 0)
                    chunk_tokens = int(db_chunk.get("tokens_used", 0) or self._estimate_tokens(chunk_content))
                else:
                    chunk_content = db_chunk.content or ""
                    chunk_index = db_chunk.chunk_index
                    chunk_tokens = db_chunk.tokens_used or self._estimate_tokens(chunk_content)

                if tokens_returned + chunk_tokens > max_tokens and chunks:
                    break

                chunks.append({
                    "index": chunk_index,
                    "content": chunk_content,
                    "tokens": chunk_tokens,
                })
                tokens_returned += chunk_tokens
                last_chunk_index = chunk_index

            has_more = last_chunk_index < total_chunks - 1
            next_chunk = last_chunk_index + 1 if has_more else None

            if chunks:
                processing_state = "ready"
                message = f"Read {len(chunks)} chunks ({tokens_returned} tokens)"
            else:
                # No vector chunks and nothing in storage to fall back to: the
                # document is pending processing, not a tool failure. Report it
                # as a successful read with zero chunks so it doesn't count
                # against the tool's success rate or trip the circuit breaker.
                processing_state = "pending"
                message = (
                    "No readable chunks are available yet -- this document is "
                    "pending processing for search. Try again later."
                )

            return {
                "status": "success",
                "content_id": content_id,
                "chunks": chunks,
                "start_chunk": start_chunk,
                "end_chunk": last_chunk_index,
                "total_chunks": total_chunks,
                "tokens_returned": tokens_returned,
                "has_more": has_more,
                "next_chunk_index": next_chunk,
                "processing_state": processing_state,
                "document_title": content.title if hasattr(content, "title") else content.filename,
                "message": message,
            }
        finally:
            db.close()

    @mcp_tool(
        name="read_document_section",
        description="Jump to and read a specific section of a document by searching for headings or topics",
        ui_resource="ui://content/document-preview",
    )
    async def _read_document_section(
        self,
        content_id: int,
        section_query: str,
        max_chunks: int = 10,
        max_tokens: int = 8000,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read chunks matching a section heading or topic."""
        from modules.models import Content, EcosystemDocumentChunk
        from modules.constants import is_admin_cascade_agent

        if not content_id:
            return {"status": "error", "error": "content_id is required"}
        if not section_query:
            return {"status": "error", "error": "section_query is required"}

        # Clamp values
        max_chunks = max(1, min(30, max_chunks))
        max_tokens = max(1000, min(32000, max_tokens))

        db = self._get_db_session()
        try:
            # Admin-ecosystem system agents cascade across tenants for reads.
            # When the caller is one, look up the content's actual ecosystem
            # instead of forcing the caller's ecosystem onto the filter.
            is_cascade = is_admin_cascade_agent(db, agent_id)

            ecosystem_id = self._resolve_content_ecosystem_id(
                db,
                ecosystem_id,
                content_id=content_id,
            )
            if not ecosystem_id and not is_cascade:
                return {"status": "error", "error": "ecosystem_id is required"}

            content_q = db.query(Content).filter(Content.id == content_id)
            if not is_cascade:
                content_q = content_q.filter(Content.ecosystem_id == ecosystem_id)
            content = content_q.first()

            if not content:
                return {
                    "status": "not_found",
                    "content_id": content_id,
                    "section_query": section_query,
                    "chunks": [],
                    "tokens_returned": 0,
                    "message": "Content not found",
                }

            # For cascade reads, surface the content's true ecosystem to
            # downstream chunk lookups even if the caller's ecosystem differs.
            if is_cascade:
                ecosystem_id = content.ecosystem_id

            vector_doc_id = getattr(content, "vector_document_id", None)
            if vector_doc_id and isinstance(vector_doc_id, str):
                try:
                    vector_doc_id = int(vector_doc_id)
                except (ValueError, TypeError):
                    vector_doc_id = None

            if not vector_doc_id:
                return {
                    "status": "error",
                    "content_id": content_id,
                    "section_query": section_query,
                    "chunks": [],
                    "tokens_returned": 0,
                    "message": "Document has not been processed",
                }

            query_lower = section_query.lower()

            # First, try to find in heading patterns
            matching_chunks = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == vector_doc_id,
                EcosystemDocumentChunk.content.ilike(f"%# %{query_lower}%"),
            ).order_by(
                EcosystemDocumentChunk.chunk_index
            ).limit(5).all()

            # If no heading match, search content
            if not matching_chunks:
                matching_chunks = db.query(EcosystemDocumentChunk).filter(
                    EcosystemDocumentChunk.document_id == vector_doc_id,
                    EcosystemDocumentChunk.content.ilike(f"%{query_lower}%"),
                ).order_by(
                    EcosystemDocumentChunk.chunk_index
                ).limit(5).all()

            fallback_chunks: List[Dict[str, Any]] = []
            if not matching_chunks:
                fallback_chunks = await self._load_storage_fallback_chunks(
                    db,
                    content,
                    ecosystem_id,
                )
                for chunk in fallback_chunks:
                    chunk_text = (chunk.get("content") or "").lower()
                    if f"# {query_lower}" in chunk_text or query_lower in chunk_text:
                        matching_chunks.append(chunk)
                        if len(matching_chunks) >= 5:
                            break

            if not matching_chunks:
                return {
                    "status": "success",
                    "content_id": content_id,
                    "section_query": section_query,
                    "chunks": [],
                    "tokens_returned": 0,
                    "matched_section": None,
                    "message": f"No sections matching '{section_query}' found",
                }

            # Get the first match and read sequential chunks from there
            first_match = matching_chunks[0]
            if isinstance(first_match, dict):
                start_chunk_index = int(first_match.get("chunk_index", first_match.get("index", 0)) or 0)
                db_chunks = [
                    chunk for chunk in fallback_chunks
                    if int(chunk.get("chunk_index", 0) or 0) >= start_chunk_index
                ][:max_chunks]
            else:
                start_chunk_index = first_match.chunk_index
                db_chunks = db.query(EcosystemDocumentChunk).filter(
                    EcosystemDocumentChunk.document_id == vector_doc_id,
                    EcosystemDocumentChunk.chunk_index >= start_chunk_index,
                ).order_by(
                    EcosystemDocumentChunk.chunk_index
                ).limit(max_chunks).all()

            # Build response respecting token budget
            chunks = []
            tokens_returned = 0
            matched_section = None

            for db_chunk in db_chunks:
                if isinstance(db_chunk, dict):
                    chunk_content = db_chunk.get("content") or ""
                    chunk_index = int(db_chunk.get("chunk_index", db_chunk.get("index", 0)) or 0)
                    chunk_tokens = int(db_chunk.get("tokens_used", 0) or self._estimate_tokens(chunk_content))
                else:
                    chunk_content = db_chunk.content or ""
                    chunk_index = db_chunk.chunk_index
                    chunk_tokens = db_chunk.tokens_used or self._estimate_tokens(chunk_content)

                if tokens_returned + chunk_tokens > max_tokens and chunks:
                    break

                # Extract matched heading if present
                if not matched_section:
                    for line in chunk_content.split("\n")[:3]:
                        if query_lower in line.lower() and line.strip().startswith("#"):
                            matched_section = line.strip()
                            break

                chunks.append({
                    "index": chunk_index,
                    "content": chunk_content,
                    "tokens": chunk_tokens,
                })
                tokens_returned += chunk_tokens

            return {
                "status": "success",
                "content_id": content_id,
                "section_query": section_query,
                "chunks": chunks,
                "tokens_returned": tokens_returned,
                "matched_section": matched_section,
                "message": f"Found section starting at chunk {start_chunk_index}",
            }
        finally:
            db.close()

    # ============================================================================
    # Content Listing and Browsing Tools
    # ============================================================================

    @mcp_tool(
        name="list_my_authored_items",
        description="List artifacts authored by the current agent (content documents and files)",
        ui_resource="ui://content/document-preview",
    )
    async def _list_my_authored_items(
        self,
        kind: Optional[str] = None,
        include_content: bool = True,
        include_files: bool = True,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List artifacts authored by the current agent."""
        from modules.models import Content, FileRecord, Ecosystem
        from modules.utils.resource_reference import create_resource_reference

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        limit = max(1, min(500, limit))

        db = self._get_db_session()
        try:
            items = []

            # Get ecosystem for resource refs
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            ecosystem_slug = ecosystem.slug if ecosystem else None

            # Agent-authored Content
            if include_content:
                q = db.query(Content).filter(
                    Content.ecosystem_id == ecosystem_id,
                    Content.created_by_agent_id == agent_id,
                )

                # Back-compat: include older rows
                q = q.union_all(
                    db.query(Content).filter(
                        Content.ecosystem_id == ecosystem_id,
                        Content.agent_id == agent_id,
                        Content.created_by_agent_id.is_(None),
                        Content.created_by_user_id.is_(None),
                    )
                )

                if kind:
                    q = q.filter(Content.category == kind)

                rows = q.order_by(Content.uploaded_at.desc()).limit(limit).all()

                for c in rows:
                    ref = create_resource_reference(
                        "content",
                        c.id,
                        db,
                        ecosystem_slug=ecosystem_slug,
                        display_name=c.filename or f"Content #{c.id}",
                        summary=c.filename,
                    )
                    items.append({
                        "item_type": "content",
                        "content_id": c.id,
                        "filename": c.filename,
                        "kind": c.category,
                        "created_at": c.uploaded_at.isoformat() if c.uploaded_at else None,
                        "resource_ref": ref.to_dict() if ref else None,
                        "source": "content",
                    })

            # Agent-authored FileRecord
            if include_files:
                fq = db.query(FileRecord).filter(
                    FileRecord.ecosystem_id == ecosystem_id,
                    FileRecord.agent_id == agent_id,
                )
                if kind:
                    fq = fq.filter(FileRecord.lf_kind == kind)
                frows = fq.order_by(FileRecord.created_at.desc()).limit(limit).all()

                for f in frows:
                    items.append({
                        "item_type": "file",
                        "file_id": f.id,
                        "filename": f.original_filename,
                        "kind": f.lf_kind,
                        "created_at": f.created_at.isoformat() if f.created_at else None,
                        "canonical_key": f.canonical_key,
                        "content_type": f.content_type,
                        "size_bytes": f.size_bytes,
                        "sha256": f.sha256_hash,
                        "source": "files",
                    })

            # Sort merged items newest-first
            items_sorted = sorted(
                items,
                key=lambda it: it.get("created_at") or "",
                reverse=True,
            )[:limit]

            return {
                "status": "success",
                "items": items_sorted,
                "count": len(items_sorted),
            }
        finally:
            db.close()

    @mcp_tool(
        name="list_ecosystem_content",
        description="List content items in the current ecosystem (inventory/browsing, not RAG)",
        ui_resource="ui://content/document-preview",
    )
    async def _list_ecosystem_content(
        self,
        category: Optional[str] = None,
        search: Optional[str] = None,
        include_summary: bool = True,
        include_unsummarized: bool = True,
        limit: int = 50,
        offset: int = 0,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List content items in the current ecosystem."""
        from modules.models import Content, Summary, ContentCategory, Ecosystem
        from modules.utils.resource_reference import create_resource_reference

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Clamp values
        limit = max(1, min(200, limit))
        offset = max(0, min(10000, offset))

        db = self._get_db_session()
        try:
            q = db.query(Content).filter(Content.ecosystem_id == ecosystem_id)

            # Optional category filter
            if category:
                q = q.outerjoin(ContentCategory, Content.category_id == ContentCategory.id)
                q = q.filter(
                    (Content.category == category) | (ContentCategory.slug == category)
                )

            if search:
                s = search.strip()
                if s:
                    q = q.filter(Content.filename.ilike(f"%{s}%"))

            # Optional summarization gating
            if not include_unsummarized:
                q = q.join(
                    Summary,
                    and_(
                        Summary.subject_type == "document",
                        Summary.subject_id == Content.id,
                        Summary.ecosystem_id == ecosystem_id,
                    ),
                ).filter(Summary.status == "completed")

            total = q.count()
            rows = (
                q.order_by(Content.uploaded_at.desc())
                .offset(offset)
                .limit(limit)
                .all()
            )

            # Category lookup
            cat_ids = [int(c.category_id) for c in rows if getattr(c, "category_id", None)]
            cats_by_id = {}
            if cat_ids:
                cat_rows = db.query(ContentCategory).filter(ContentCategory.id.in_(cat_ids)).all()
                cats_by_id = {int(cc.id): cc for cc in cat_rows if cc and cc.id}

            # Summaries lookup
            summaries_by_subject_id = {}
            if include_summary and rows:
                ids = [int(c.id) for c in rows if c and c.id]
                if ids:
                    srows = (
                        db.query(Summary)
                        .filter(Summary.ecosystem_id == ecosystem_id)
                        .filter(Summary.subject_type == "document")
                        .filter(Summary.subject_id.in_(ids))
                        .order_by(Summary.updated_at.desc())
                        .all()
                    )
                    for sr in srows:
                        sid = int(getattr(sr, "subject_id", 0) or 0)
                        if sid and sid not in summaries_by_subject_id:
                            summaries_by_subject_id[sid] = sr

            # Get ecosystem slug for refs
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            ecosystem_slug = ecosystem.slug if ecosystem else None

            items = []
            for c in rows:
                cat = cats_by_id.get(int(c.category_id)) if getattr(c, "category_id", None) else None
                summ = summaries_by_subject_id.get(int(c.id)) if include_summary else None

                summary_text = (getattr(summ, "summary", None) or "").strip() if summ else ""
                if summary_text and len(summary_text) > 600:
                    summary_text = summary_text[:600].rstrip() + "\n...[truncated]..."

                ref = create_resource_reference(
                    "content",
                    int(c.id),
                    db,
                    ecosystem_slug=ecosystem_slug,
                    display_name=c.filename or f"Content #{c.id}",
                    summary=c.filename,
                )

                items.append({
                    "content_id": int(c.id),
                    "filename": c.filename,
                    "slug": getattr(c, "slug", None),
                    "uploaded_at": c.uploaded_at.isoformat() if c.uploaded_at else None,
                    "vector_processing_status": getattr(c, "vector_processing_status", None),
                    "category": {
                        "id": int(cat.id) if cat else None,
                        "slug": getattr(cat, "slug", None) if cat else None,
                        "name": getattr(cat, "name", None) if cat else None,
                        "is_public": bool(getattr(cat, "is_public", True)) if cat else None,
                    },
                    "created_by": {
                        "agent_id": int(getattr(c, "created_by_agent_id", 0) or 0) or None,
                        "user_id": int(getattr(c, "created_by_user_id", 0) or 0) or None,
                    },
                    "summary": (
                        {
                            "status": getattr(summ, "status", None),
                            "title": getattr(summ, "title", None),
                            "summary": summary_text or None,
                            "updated_at": getattr(summ, "updated_at", None).isoformat() if getattr(summ, "updated_at", None) else None,
                        }
                        if summ
                        else None
                    ),
                    "resource_ref": ref.to_dict() if ref else None,
                })

            return {
                "status": "success",
                "total": total,
                "items": items,
                "limit": limit,
                "offset": offset,
                "filters_applied": {
                    "ecosystem_id": ecosystem_id,
                    "category": category,
                    "search": search,
                    "include_summary": include_summary,
                    "include_unsummarized": include_unsummarized,
                },
            }
        finally:
            db.close()

    @mcp_tool(
        name="list_ecosystem_content_categories",
        description="List content categories for the current ecosystem (with document counts)",
    )
    async def _list_ecosystem_content_categories(
        self,
        include_system_categories: bool = True,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List content categories for the current ecosystem."""
        from modules.models import Content, ContentCategory
        from modules.constants import ADMIN_ECOSYSTEM_ID

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            merged = {}

            # System categories from Admin
            if include_system_categories:
                sys_cats = (
                    db.query(ContentCategory)
                    .filter(ContentCategory.ecosystem_id == ADMIN_ECOSYSTEM_ID)
                    .filter(ContentCategory.is_system == True)
                    .all()
                )
                for cat in sys_cats:
                    merged[cat.slug] = cat

            # Local categories
            local = db.query(ContentCategory).filter(ContentCategory.ecosystem_id == ecosystem_id).all()
            for cat in local:
                merged[cat.slug] = cat

            categories = list(merged.values())
            categories.sort(key=lambda x: (x.display_order, x.name))

            out = []
            for cat in categories:
                doc_count = (
                    db.query(Content)
                    .filter(Content.ecosystem_id == ecosystem_id)
                    .filter(Content.category_id == cat.id)
                    .count()
                )
                out.append({
                    "id": int(cat.id),
                    "slug": cat.slug,
                    "name": cat.name,
                    "description": cat.description,
                    "icon": cat.icon,
                    "is_public": bool(cat.is_public),
                    "is_system": bool(cat.is_system),
                    "display_order": int(cat.display_order or 0),
                    "document_count": int(doc_count),
                })

            return {
                "status": "success",
                "categories": out,
                "count": len(out),
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_public_content",
        description="Retrieve a public content item by ID (metadata + summary), with optional text preview",
        ui_resource="ui://content/document-preview",
    )
    async def _get_public_content(
        self,
        content_id: int,
        include_text: bool = False,
        max_chars: int = 20000,
    ) -> Dict[str, Any]:
        """Retrieve a public content item by ID."""
        from modules.models import Content, Summary

        if not content_id or content_id <= 0:
            return {"status": "error", "error": "content_id must be a positive integer"}

        db = self._get_db_session()
        try:
            content = db.query(Content).filter(Content.id == content_id).first()

            if not content:
                return {"status": "not_found", "message": f"Content {content_id} not found"}

            # Build metadata response
            meta = {
                "id": content.id,
                "filename": content.filename,
                "slug": getattr(content, "slug", None),
                "category": content.category,
                "mime_type": getattr(content, "content_type", None),
                "uploaded_at": content.uploaded_at.isoformat() if content.uploaded_at else None,
                "ecosystem_id": content.ecosystem_id,
            }

            # Get summary if available
            summary = db.query(Summary).filter(
                Summary.subject_type == "document",
                Summary.subject_id == content_id,
            ).first()

            if summary:
                meta["summary"] = {
                    "title": summary.title,
                    "summary": summary.summary,
                    "key_points": summary.key_points,
                    "status": summary.status,
                }

            out = {
                "status": "success",
                "content": meta,
            }

            if not include_text:
                return out

            mime_type = (meta.get("mime_type") or "").lower()
            is_text_like = mime_type.startswith("text/") or mime_type.startswith("application/json")
            if not is_text_like:
                out["text_included"] = False
                out["text_reason"] = f"mime_type_not_text_like:{mime_type or 'unknown'}"
                return out

            # For text content, we'd need to fetch from storage
            # For now, indicate that text retrieval requires storage access
            out["text_included"] = False
            out["text_reason"] = "storage_access_required"
            out["note"] = "Full text retrieval requires storage provider access"

            return out
        finally:
            db.close()

    # ============================================================================
    # RAG Search Tool
    # ============================================================================

    @mcp_tool(
        name="rag_search_content",
        description="Provider-agnostic chunk retrieval over the ecosystem vector store with optional advanced RAG enhancements (hybrid search, reranking, query expansion, multi-hop decomposition)",
        ui_resource="ui://vector/search-results",
    )
    async def _rag_search_content(
        self,
        query: str,
        content_id: Optional[int] = None,
        document_id: Optional[int] = None,
        collection_name: Optional[str] = None,
        top_k: int = 8,
        # Signature default matches the platform default at
        # rag_capabilities.vector_search_threshold (see cascading_config.py).
        # The LLM caller may pass an explicit override per-query.
        similarity_threshold: float = 0.65,
        include_neighbors: bool = False,
        include_system_content: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        # RAG Enhancement parameters
        enable_enhancements: bool = True,
        enable_hybrid: Optional[bool] = None,
        enable_reranking: Optional[bool] = None,
        enable_expansion: Optional[bool] = None,
        enable_multi_hop: Optional[bool] = None,
        skip_cache: bool = False,
    ) -> Dict[str, Any]:
        """
        Provider-agnostic chunk retrieval over the ecosystem vector store.

        Advanced RAG capabilities (when enable_enhancements=True):
        - Hybrid Search: Combines vector similarity with BM25 keyword search
        - Reranking: LLM-based cross-encoder scoring for improved precision
        - Query Expansion: Generates semantic query variants for better recall
        - Multi-hop: Decomposes complex queries into sub-queries

        Args:
            query: Search query text
            content_id: Optional specific content ID to search within
            document_id: Optional specific document ID to search within
            collection_name: Optional collection to search
            top_k: Number of results to return (default: 8)
            similarity_threshold: Minimum similarity score (default: 0.65)
            include_neighbors: Include neighboring chunks (not yet implemented)
            include_system_content: Include system ecosystem content (default: True)
            ecosystem_id: Ecosystem context (required)
            agent_id: Agent context (optional)
            enable_enhancements: Master toggle for RAG enhancements (default: True)
            enable_hybrid: Override for hybrid search (default: use config)
            enable_reranking: Override for reranking (default: use config)
            enable_expansion: Override for query expansion (default: use config)
            enable_multi_hop: Override for multi-hop (default: use config)
            skip_cache: Skip cache lookup (default: False)
        """
        if not query:
            return {"status": "error", "error": "query is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Clamp top_k
        top_k = max(1, min(50, top_k))

        db = self._get_db_session()
        try:
            from modules.models import Content, EcosystemVectorCollection, Ecosystem
            from modules.vector_search import VectorSearchService

            # Resolve content_id to vector document/collection
            derived_collection_name = None
            derived_document_id = None

            if content_id:
                content = db.query(Content).filter(
                    Content.id == content_id,
                    Content.ecosystem_id == ecosystem_id,
                ).first()

                if not content:
                    return {
                        "status": "success",
                        "query": query,
                        "total_results": 0,
                        "results": [],
                        "message": f"Content {content_id} not found in ecosystem {ecosystem_id}",
                    }

                status_val = (getattr(content, "vector_processing_status", None) or "").strip().lower()
                if status_val != "completed":
                    return {
                        "status": "success",
                        "query": query,
                        "total_results": 0,
                        "results": [],
                        "message": f"Content {content_id} is not indexed yet (status={status_val or 'unknown'})",
                    }

                derived_document_id = getattr(content, "vector_document_id", None)
                col_id = getattr(content, "vector_collection_id", None)
                if col_id:
                    col = db.query(EcosystemVectorCollection).filter(
                        EcosystemVectorCollection.id == col_id,
                        EcosystemVectorCollection.ecosystem_id == ecosystem_id,
                    ).first()
                    if col:
                        derived_collection_name = col.collection_name

            final_collection = collection_name or derived_collection_name
            final_document_id = document_id or derived_document_id

            # Perform vector search
            service = VectorSearchService(db, ecosystem_id)

            provider_filters = None
            if final_document_id:
                provider_filters = {"document_id": int(final_document_id)}

            # NOTE: cross-ecosystem scope is handled inside
            # VectorSearchService._get_collections_to_search via the
            # ecosystem's content_partner_ecosystems config. A previous
            # version of this tool computed an additional_ecosystem_ids
            # list here from content_publicly_searchable settings but
            # never passed it to either search call — one DB query per
            # search spent on dead code. Removed; include_system_content
            # remains accepted for call-compat but cross-eco coverage
            # follows the partner-ecosystem config.

            # Use enhanced search if enhancements enabled
            enhancements_applied = {}
            if enable_enhancements:
                try:
                    result = await service.enhanced_search(
                        query=query,
                        collection_name=final_collection,
                        top_k=top_k,
                        similarity_threshold=similarity_threshold,
                        filters=provider_filters,
                        agent_id=agent_id,
                        enable_enhancements=True,
                        enable_hybrid=enable_hybrid,
                        enable_reranking=enable_reranking,
                        enable_expansion=enable_expansion,
                        enable_multi_hop=enable_multi_hop,
                        skip_cache=skip_cache,
                    )
                    # Extract enhancement metadata from filters_applied
                    enhancements_applied = result.filters_applied.get("enhancements_applied", {})
                except Exception as e:
                    logger.warning(f"Enhanced search failed, falling back to standard: {e}")
                    result = service.search(
                        query=query,
                        collection_name=final_collection,
                        top_k=top_k,
                        similarity_threshold=similarity_threshold,
                        agent_id=agent_id,
                        filters=provider_filters,
                    )
            else:
                result = service.search(
                    query=query,
                    collection_name=final_collection,
                    top_k=top_k,
                    similarity_threshold=similarity_threshold,
                    agent_id=agent_id,
                    filters=provider_filters,
                )

            # Format results
            results = []
            for r in result.results:
                result_data = {
                    "chunk_id": r.chunk_id,
                    "document_id": r.document_id,
                    "content": r.content[:800] if len(r.content) > 800 else r.content,
                    "similarity_score": r.similarity_score,
                    "metadata": r.metadata,
                    "source_ecosystem_id": getattr(r, "source_ecosystem_id", ecosystem_id),
                }
                # Include enhanced scoring info if available
                if r.metadata:
                    if "rerank_score" in r.metadata:
                        result_data["rerank_score"] = r.metadata["rerank_score"]
                    if "bm25_score" in r.metadata:
                        result_data["bm25_score"] = r.metadata["bm25_score"]
                    if "rank" in r.metadata:
                        result_data["rank"] = r.metadata["rank"]
                results.append(result_data)

            # Surface infrastructure failures instead of letting them read as
            # "the corpus has nothing". With a dead embedding provider every
            # per-collection search throws, and this tool used to answer
            # status=success / total_results=0 — indistinguishable from a
            # legitimate no-match for the calling agent.
            search_degraded = bool(getattr(result, "degraded", False))
            search_errors = list(getattr(result, "errors", []) or [])

            response: Dict[str, Any] = {
                "status": "degraded" if search_degraded else "success",
                "query": query,
                "total_results": len(results),
                "search_time_ms": result.search_time_ms,
                "collection_name": result.collection_name,
                "results": results,
                "filters_applied": {
                    "ecosystem_id": ecosystem_id,
                    "content_id": content_id,
                    "document_id": final_document_id,
                    "collection_name": final_collection,
                    "include_system_content": include_system_content,
                },
                "enhancements_applied": enhancements_applied,
            }
            if search_degraded:
                response["search_errors"] = search_errors
                response["message"] = (
                    "Vector search infrastructure failed for one or more "
                    "collections — results may be incomplete or empty for "
                    "infrastructure reasons, not because nothing matched. "
                    f"First error: {search_errors[0] if search_errors else 'unknown'}"
                )
            return response
        except Exception as e:
            logger.error(f"rag_search_content failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
                "message": f"RAG search failed: {str(e)}",
            }
        finally:
            db.close()

    @mcp_tool(
        name="rag_search_enhanced",
        description="Enhanced RAG search with 2026 best practices: contextual embeddings, hierarchical retrieval, adaptive context management, and hierarchical summarization. Use for complex queries requiring comprehensive document understanding.",
        ui_resource="ui://vector/enhanced-search-results",
    )
    async def _rag_search_enhanced(
        self,
        query: str,
        top_k: int = 10,
        collection_name: Optional[str] = None,
        include_system_content: bool = True,
        conversation_message_count: int = 0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        # Feature toggles
        enable_contextual: bool = True,
        enable_hierarchical: bool = True,
        enable_adaptive_context: bool = True,
        enable_summarization: bool = True,
    ) -> Dict[str, Any]:
        """
        Enhanced RAG search with modern best practices.

        Features:
        - Contextual Embeddings: Each chunk includes document context
        - Hierarchical Retrieval: Document → Section → Chunk drilling
        - Adaptive Context: Budget allocation based on query complexity
        - Hierarchical Summarization: Compressed document context

        Args:
            query: Search query text
            top_k: Number of results (default: 10)
            collection_name: Optional collection filter
            include_system_content: Include system ecosystem content
            conversation_message_count: For adaptive context budgeting
            ecosystem_id: Ecosystem context (required)
            agent_id: Agent context (optional)
            enable_contextual: Use contextual embeddings
            enable_hierarchical: Use hierarchical retrieval
            enable_adaptive_context: Use adaptive context management
            enable_summarization: Use hierarchical summarization
        """
        if not query:
            return {"status": "error", "error": "query is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.services.enhanced_rag_orchestrator import (
                EnhancedRAGOrchestrator,
                EnhancedRAGConfig,
            )

            # Configure features
            config = EnhancedRAGConfig(
                enable_contextual_embeddings=enable_contextual,
                enable_hierarchical_retrieval=enable_hierarchical,
                enable_adaptive_context=enable_adaptive_context,
                enable_hierarchical_summarization=enable_summarization,
            )

            # Perform enhanced search
            orchestrator = EnhancedRAGOrchestrator(db, ecosystem_id, config)
            result = await orchestrator.search(
                query=query,
                top_k=top_k,
                collection_name=collection_name,
                agent_id=agent_id,
                conversation_message_count=conversation_message_count,
            )

            # Format response
            formatted_results = []
            for item in result.results:
                formatted_results.append({
                    "type": item.get("type", "chunk"),
                    "document_id": item.get("document_id"),
                    "document_title": item.get("document_title"),
                    "chunk_id": item.get("chunk_id"),
                    "content": item.get("content"),
                    "score": item.get("score"),
                    "section": item.get("section"),
                    "tokens": item.get("tokens"),
                    "truncated": item.get("truncated", False),
                })

            return {
                "status": "success",
                "query": query,
                "total_results": result.total_results,
                "results": formatted_results,
                "context_budget": result.context_budget,
                "context_used": result.context_used,
                "query_complexity": result.query_complexity,
                "enhancements_applied": result.enhancements_applied,
                "hierarchical_structure": result.hierarchical_structure,
                "performance": {
                    "search_time_ms": round(result.search_time_ms, 2),
                    "total_time_ms": round(result.total_time_ms, 2),
                },
                "document_summaries": [
                    {"document_id": s["document_id"], "summary_preview": s["summary"][:200] + "..."}
                    for s in result.document_summaries
                ] if result.document_summaries else [],
            }

        except Exception as e:
            logger.error(f"rag_search_enhanced failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
                "message": f"Enhanced RAG search failed: {str(e)}",
            }
        finally:
            db.close()

    @mcp_tool(
        name="process_document_enhancements",
        description="Process a document with enhanced RAG capabilities: contextual embeddings and hierarchical summaries. Run this on important documents to improve retrieval quality.",
    )
    async def _process_document_enhancements(
        self,
        document_id: int,
        enable_contextual: bool = True,
        enable_summarization: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Process a document with enhanced RAG capabilities.

        Creates:
        - Contextual embeddings (context-enriched chunks)
        - Hierarchical summaries (document → section → chunk)

        Args:
            document_id: Document to process
            enable_contextual: Generate contextual embeddings
            enable_summarization: Generate hierarchical summaries
            ecosystem_id: Ecosystem context (required)
            agent_id: Agent context (optional)
        """
        if not document_id:
            return {"status": "error", "error": "document_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.services.enhanced_rag_orchestrator import EnhancedRAGOrchestrator

            orchestrator = EnhancedRAGOrchestrator(db, ecosystem_id)
            result = await orchestrator.process_document_with_enhancements(
                document_id=document_id,
                enable_contextual=enable_contextual,
                enable_summarization=enable_summarization,
            )

            if result.get("success"):
                return {
                    "status": "success",
                    "document_id": document_id,
                    "contextual_embeddings": result.get("contextual_embeddings", False),
                    "hierarchical_summarization": result.get("hierarchical_summarization", False),
                    "compression_ratio": result.get("compression_ratio"),
                    "message": "Document enhanced successfully",
                }
            else:
                return {
                    "status": "error",
                    "error": result.get("error", "Unknown error"),
                }

        except Exception as e:
            logger.error(f"process_document_enhancements failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
            }
        finally:
            db.close()

    # ============================================================================
    # Document Draft Management Tools
    # ============================================================================

    @mcp_tool(
        name="create_document_draft",
        description="Create a new document draft for iterative authoring. Returns draft_id for subsequent operations.",
    )
    async def _create_document_draft(
        self,
        title: str,
        outline: Optional[List[Dict[str, Any]]] = None,
        document_type: Optional[str] = None,
        target_audience: Optional[str] = None,
        abstract: Optional[str] = None,
        project_id: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a new document draft for iterative authoring.

        Args:
            title: Title of the document
            outline: Optional list of section outlines: [{"key": "intro", "title": "Introduction"}]
            document_type: Type of document (article, report, research_paper, guide)
            target_audience: Intended audience for the content
            abstract: Optional abstract/summary
            project_id: Optional research project ID to link to
            ecosystem_id: Ecosystem context
            agent_id: Agent creating the draft
        """
        from modules.models import DocumentDraft, DocumentDraftSection

        if not title:
            return {"status": "error", "error": "title is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Validate outline format if provided
        if outline is not None:
            if isinstance(outline, str):
                return {
                    "status": "error",
                    "error": "outline must be a list of dicts, not a string. "
                             'Expected format: [{"key": "intro", "title": "Introduction"}]',
                }
            if not isinstance(outline, list):
                return {
                    "status": "error",
                    "error": f"outline must be a list, got {type(outline).__name__}",
                }
            for idx, item in enumerate(outline):
                if not isinstance(item, dict):
                    return {
                        "status": "error",
                        "error": f"outline[{idx}] must be a dict with 'key' and 'title', "
                                 f"got {type(item).__name__}",
                    }

        db = self._get_db_session()
        try:
            # Generate slug from title
            safe_slug = "".join(c if c.isalnum() or c in " -_" else "" for c in title.lower())
            safe_slug = safe_slug.replace(" ", "-")[:100]
            slug = f"{safe_slug}-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"

            # Create the draft
            draft = DocumentDraft(
                ecosystem_id=ecosystem_id,
                title=title,
                slug=slug,
                document_type=document_type,
                target_audience=target_audience,
                abstract=abstract,
                status="draft",
                current_version=1,
                outline=outline,
                project_id=project_id,
                created_by_agent_id=agent_id,
                draft_metadata={
                    "created_via": "mcp_tool",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            db.add(draft)
            db.flush()

            # Create sections from outline if provided
            sections_created = []
            if outline:
                for idx, section_spec in enumerate(outline):
                    section_key = section_spec.get("key", f"section_{idx}")
                    section_title = section_spec.get("title", f"Section {idx + 1}")
                    section_level = section_spec.get("level", 1)

                    section = DocumentDraftSection(
                        draft_id=draft.id,
                        section_key=section_key,
                        title=section_title,
                        order_index=idx,
                        level=section_level,
                        status="pending",
                        current_version=1,
                        section_metadata={},
                    )
                    db.add(section)
                    sections_created.append({
                        "key": section_key,
                        "title": section_title,
                        "status": "pending",
                    })

            db.commit()
            db.refresh(draft)

            return {
                "status": "success",
                "draft_id": draft.id,
                "slug": draft.slug,
                "title": draft.title,
                "sections": sections_created,
                "message": f"Draft '{title}' created with {len(sections_created)} sections",
            }
        finally:
            db.close()

    @mcp_tool(
        name="write_draft_section",
        description="Write or update a section in a document draft. Automatically saves version history.",
    )
    async def _write_draft_section(
        self,
        draft_id: int,
        section_key: str,
        content: str,
        title: Optional[str] = None,
        status: Optional[str] = None,
        revision_notes: Optional[str] = None,
        section_metadata: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Write or update a section in a document draft.

        Args:
            draft_id: ID of the draft to update
            section_key: Key of the section (e.g., "intro", "methodology")
            content: New content for the section
            title: Optional new title for the section
            status: Optional new status (draft, needs_revision, approved, complete)
            revision_notes: Notes about the revision
            section_metadata: Optional metadata (images, citations, etc.)
            ecosystem_id: Ecosystem context
            agent_id: Agent making the update
        """
        from modules.models import DocumentDraft, DocumentDraftSection, DocumentDraftSectionHistory

        if not draft_id or not section_key:
            return {"status": "error", "error": "draft_id and section_key are required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            # Get the draft
            draft = (
                db.query(DocumentDraft)
                .filter(
                    DocumentDraft.id == draft_id,
                    DocumentDraft.ecosystem_id == ecosystem_id,
                )
                .first()
            )

            if not draft:
                return {"status": "not_found", "message": f"Draft {draft_id} not found"}

            # Get or create the section
            section = (
                db.query(DocumentDraftSection)
                .filter(
                    DocumentDraftSection.draft_id == draft_id,
                    DocumentDraftSection.section_key == section_key,
                )
                .first()
            )

            is_new_section = section is None
            old_content = None
            old_version = 0

            if section:
                old_content = section.content
                old_version = section.current_version

                # Save to history before updating
                history = DocumentDraftSectionHistory(
                    section_id=section.id,
                    version=old_version,
                    content=old_content,
                    word_count=section.word_count,
                    change_type="updated",
                    change_summary=revision_notes or "Content updated",
                    edited_by_agent_id=agent_id,
                )
                db.add(history)

                # Update section
                section.content = content
                section.word_count = len(content.split())
                section.current_version = old_version + 1
                if title:
                    section.title = title
                if status:
                    section.status = status
                if revision_notes:
                    section.revision_notes = revision_notes
                if section_metadata:
                    section.section_metadata = {**(section.section_metadata or {}), **section_metadata}
            else:
                # Create new section
                # Get max order index
                max_order = (
                    db.query(DocumentDraftSection.order_index)
                    .filter(DocumentDraftSection.draft_id == draft_id)
                    .order_by(DocumentDraftSection.order_index.desc())
                    .first()
                )
                new_order = (max_order[0] + 1) if max_order else 0

                section = DocumentDraftSection(
                    draft_id=draft_id,
                    section_key=section_key,
                    title=title or section_key.replace("_", " ").title(),
                    order_index=new_order,
                    level=1,
                    content=content,
                    word_count=len(content.split()),
                    status=status or "draft",
                    current_version=1,
                    revision_notes=revision_notes,
                    section_metadata=section_metadata or {},
                )
                db.add(section)
                db.flush()

                # Create initial history entry
                history = DocumentDraftSectionHistory(
                    section_id=section.id,
                    version=1,
                    content=content,
                    word_count=section.word_count,
                    change_type="created",
                    change_summary="Initial content",
                    edited_by_agent_id=agent_id,
                )
                db.add(history)

            db.commit()
            db.refresh(section)

            return {
                "status": "success",
                "draft_id": draft_id,
                "section_key": section_key,
                "section_id": section.id,
                "version": section.current_version,
                "word_count": section.word_count,
                "is_new_section": is_new_section,
                "message": f"Section '{section_key}' {'created' if is_new_section else 'updated'} (v{section.current_version})",
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_document_draft",
        description="Retrieve a document draft with all its sections and metadata.",
    )
    async def _get_document_draft(
        self,
        draft_id: int,
        include_content: bool = True,
        include_history: bool = False,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Retrieve a document draft with all its sections.

        Args:
            draft_id: ID of the draft to retrieve
            include_content: Whether to include full section content
            include_history: Whether to include version history
            ecosystem_id: Ecosystem context
        """
        from modules.models import DocumentDraft, DocumentDraftSection, DocumentDraftSectionHistory

        if not draft_id:
            return {"status": "error", "error": "draft_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            draft = (
                db.query(DocumentDraft)
                .filter(
                    DocumentDraft.id == draft_id,
                    DocumentDraft.ecosystem_id == ecosystem_id,
                )
                .first()
            )

            if not draft:
                return {"status": "not_found", "message": f"Draft {draft_id} not found"}

            # Get sections
            sections = (
                db.query(DocumentDraftSection)
                .filter(DocumentDraftSection.draft_id == draft_id)
                .order_by(DocumentDraftSection.order_index)
                .all()
            )

            sections_data = []
            total_words = 0
            for section in sections:
                section_data = {
                    "id": section.id,
                    "key": section.section_key,
                    "title": section.title,
                    "order_index": section.order_index,
                    "level": section.level,
                    "status": section.status,
                    "version": section.current_version,
                    "word_count": section.word_count,
                    "updated_at": section.updated_at.isoformat() if section.updated_at else None,
                }

                if include_content:
                    section_data["content"] = section.content

                if include_history:
                    history = (
                        db.query(DocumentDraftSectionHistory)
                        .filter(DocumentDraftSectionHistory.section_id == section.id)
                        .order_by(DocumentDraftSectionHistory.version.desc())
                        .all()
                    )
                    section_data["history"] = [
                        {
                            "version": h.version,
                            "change_type": h.change_type,
                            "change_summary": h.change_summary,
                            "word_count": h.word_count,
                            "created_at": h.created_at.isoformat() if h.created_at else None,
                        }
                        for h in history
                    ]

                sections_data.append(section_data)
                total_words += section.word_count or 0

            return {
                "status": "success",
                "draft": {
                    "id": draft.id,
                    "title": draft.title,
                    "slug": draft.slug,
                    "document_type": draft.document_type,
                    "target_audience": draft.target_audience,
                    "abstract": draft.abstract,
                    "status": draft.status,
                    "version": draft.current_version,
                    "project_id": draft.project_id,
                    "created_at": draft.created_at.isoformat() if draft.created_at else None,
                    "updated_at": draft.updated_at.isoformat() if draft.updated_at else None,
                },
                "sections": sections_data,
                "total_sections": len(sections_data),
                "total_words": total_words,
            }
        finally:
            db.close()

    @mcp_tool(
        name="list_document_drafts",
        description="List document drafts with optional filtering by status or project.",
    )
    async def _list_document_drafts(
        self,
        status: Optional[str] = None,
        project_id: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List document drafts with optional filtering.

        Args:
            status: Filter by status (draft, review, finalized, published)
            project_id: Filter by research project ID
            limit: Maximum number of drafts to return
            ecosystem_id: Ecosystem context
            agent_id: Filter by agent (optional)
        """
        from modules.models import DocumentDraft

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        limit = max(1, min(100, limit))

        db = self._get_db_session()
        try:
            query = db.query(DocumentDraft).filter(
                DocumentDraft.ecosystem_id == ecosystem_id
            )

            if status:
                query = query.filter(DocumentDraft.status == status)
            if project_id:
                query = query.filter(DocumentDraft.project_id == project_id)
            if agent_id:
                query = query.filter(DocumentDraft.created_by_agent_id == agent_id)

            drafts = query.order_by(DocumentDraft.updated_at.desc()).limit(limit).all()

            return {
                "status": "success",
                "drafts": [
                    {
                        "id": d.id,
                        "title": d.title,
                        "slug": d.slug,
                        "document_type": d.document_type,
                        "status": d.status,
                        "version": d.current_version,
                        "project_id": d.project_id,
                        "created_at": d.created_at.isoformat() if d.created_at else None,
                        "updated_at": d.updated_at.isoformat() if d.updated_at else None,
                    }
                    for d in drafts
                ],
                "count": len(drafts),
            }
        finally:
            db.close()

    @mcp_tool(
        name="export_document_draft",
        description="Export a document draft to a final FileRecord. Assembles all sections and creates the published document.",
    )
    async def _export_document_draft(
        self,
        draft_id: int,
        include_abstract: bool = True,
        include_metadata_header: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Export a document draft to a final FileRecord.

        Args:
            draft_id: ID of the draft to export
            include_abstract: Whether to include abstract at the top
            include_metadata_header: Whether to include document type and audience in header
            ecosystem_id: Ecosystem context
            agent_id: Agent exporting the document
        """
        from modules.models import DocumentDraft, DocumentDraftSection, FileRecord, FileStorageProvider

        if not draft_id:
            return {"status": "error", "error": "draft_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            draft = (
                db.query(DocumentDraft)
                .filter(
                    DocumentDraft.id == draft_id,
                    DocumentDraft.ecosystem_id == ecosystem_id,
                )
                .first()
            )

            if not draft:
                return {"status": "not_found", "message": f"Draft {draft_id} not found"}

            # Get sections in order
            sections = (
                db.query(DocumentDraftSection)
                .filter(DocumentDraftSection.draft_id == draft_id)
                .order_by(DocumentDraftSection.order_index)
                .all()
            )

            # Assemble the document
            parts = []

            # Title
            parts.append(f"# {draft.title}\n")

            # Metadata header
            if include_metadata_header:
                meta_parts = []
                if draft.document_type:
                    meta_parts.append(f"**Document Type:** {draft.document_type}")
                if draft.target_audience:
                    meta_parts.append(f"**Audience:** {draft.target_audience}")
                if meta_parts:
                    parts.append("\n".join(meta_parts) + "\n")

            # Abstract
            if include_abstract and draft.abstract:
                parts.append("## Abstract\n")
                parts.append(draft.abstract.strip() + "\n")

            # Sections
            for section in sections:
                header_prefix = "#" * (section.level + 1)  # ## for level 1, ### for level 2
                parts.append(f"\n{header_prefix} {section.title}\n")
                if section.content:
                    parts.append(section.content.strip() + "\n")

            full_content = "\n".join(parts)
            word_count = len(full_content.split())

            # Get storage provider
            provider = (
                db.query(FileStorageProvider)
                .filter(
                    FileStorageProvider.ecosystem_id == ecosystem_id,
                    FileStorageProvider.is_default == True,
                )
                .first()
            )

            if not provider:
                provider = (
                    db.query(FileStorageProvider)
                    .filter(
                        FileStorageProvider.ecosystem_id == ecosystem_id,
                        FileStorageProvider.is_active == True,
                    )
                    .first()
                )

            if not provider:
                return {"status": "error", "error": "No storage provider configured"}

            # Generate file metadata
            content_bytes = full_content.encode("utf-8")
            file_hash = hashlib.sha256(content_bytes).hexdigest()
            file_size = len(content_bytes)
            file_uuid = str(uuid.uuid4())

            # Generate filename
            safe_title = "".join(c if c.isalnum() or c in " -_" else "" for c in draft.title)
            safe_title = safe_title.replace(" ", "_")[:50]
            filename = f"{safe_title}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.md"

            now = datetime.now(timezone.utc)
            canonical_key = f"eco/{ecosystem_id}/agent/{agent_id}/{now.year}/{now.month:02d}/{now.day:02d}/{file_uuid}_{filename}"

            # Create file record
            file_record = FileRecord(
                ecosystem_id=ecosystem_id,
                storage_provider_id=provider.id,
                agent_id=agent_id,
                canonical_key=canonical_key,
                original_filename=filename,
                content_type="text/markdown",
                size_bytes=file_size,
                sha256_hash=file_hash,
                lf_ecosystem_id=ecosystem_id,
                lf_agent_id=agent_id,
                lf_kind="authored_document",
                lf_content_type_normalized="text/markdown",
                provider_object_key=canonical_key,
                processing_status="uploaded",
                processing_metadata={
                    "source": "document_draft_export",
                    "draft_id": draft_id,
                    "draft_version": draft.current_version,
                    "document_type": draft.document_type,
                    "project_id": draft.project_id,
                    "word_count": word_count,
                    "section_count": len(sections),
                    "cached_content": full_content,
                },
            )
            db.add(file_record)
            db.flush()

            # Update draft with published file reference
            draft.published_file_id = file_record.id
            draft.published_at = now
            draft.status = "published"

            db.commit()

            return {
                "status": "success",
                "file_id": file_record.id,
                "filename": filename,
                "draft_id": draft_id,
                "word_count": word_count,
                "section_count": len(sections),
                "message": f"Draft exported to file {file_record.id}",
            }
        finally:
            db.close()

    @mcp_tool(
        name="rollback_draft_section",
        description="Rollback a section to a previous version from its history.",
    )
    async def _rollback_draft_section(
        self,
        draft_id: int,
        section_key: str,
        target_version: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Rollback a section to a previous version.

        Args:
            draft_id: ID of the draft
            section_key: Key of the section to rollback
            target_version: Version number to rollback to
            ecosystem_id: Ecosystem context
            agent_id: Agent performing the rollback
        """
        from modules.models import DocumentDraft, DocumentDraftSection, DocumentDraftSectionHistory

        if not draft_id or not section_key:
            return {"status": "error", "error": "draft_id and section_key are required"}
        if not target_version or target_version < 1:
            return {"status": "error", "error": "target_version must be a positive integer"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            # Verify draft exists
            draft = (
                db.query(DocumentDraft)
                .filter(
                    DocumentDraft.id == draft_id,
                    DocumentDraft.ecosystem_id == ecosystem_id,
                )
                .first()
            )

            if not draft:
                return {"status": "not_found", "message": f"Draft {draft_id} not found"}

            # Get section
            section = (
                db.query(DocumentDraftSection)
                .filter(
                    DocumentDraftSection.draft_id == draft_id,
                    DocumentDraftSection.section_key == section_key,
                )
                .first()
            )

            if not section:
                return {"status": "not_found", "message": f"Section '{section_key}' not found"}

            # Get history entry for target version
            history_entry = (
                db.query(DocumentDraftSectionHistory)
                .filter(
                    DocumentDraftSectionHistory.section_id == section.id,
                    DocumentDraftSectionHistory.version == target_version,
                )
                .first()
            )

            if not history_entry:
                return {"status": "not_found", "message": f"Version {target_version} not found in history"}

            # Save current state to history before rollback
            current_version = section.current_version
            rollback_history = DocumentDraftSectionHistory(
                section_id=section.id,
                version=current_version,
                content=section.content,
                word_count=section.word_count,
                change_type="rollback",
                change_summary=f"Rolled back to version {target_version}",
                edited_by_agent_id=agent_id,
            )
            db.add(rollback_history)

            # Apply rollback
            section.content = history_entry.content
            section.word_count = history_entry.word_count
            section.current_version = current_version + 1
            section.revision_notes = f"Rolled back to v{target_version}"

            db.commit()
            db.refresh(section)

            return {
                "status": "success",
                "draft_id": draft_id,
                "section_key": section_key,
                "previous_version": current_version,
                "rolled_back_to": target_version,
                "new_version": section.current_version,
                "word_count": section.word_count,
                "message": f"Section rolled back to v{target_version}",
            }
        finally:
            db.close()

    # ============================================================================
    # Content Engagement Tools
    # ============================================================================

    @mcp_tool(
        name="get_content_engagement",
        description="Get engagement data (reactions, comments, metrics) for a content item. Use this to understand community response to content.",
    )
    async def _get_content_engagement(
        self,
        content_id: int,
        include_comments: bool = True,
        include_reactions: bool = True,
        comment_limit: int = 10,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get engagement data for a content item.

        Returns reaction counts, recent comments, and engagement metrics.
        Useful for understanding community response to content.
        """
        from modules.models import Content, Comment, EngagementEvent

        if not content_id:
            return {"status": "error", "error": "content_id is required"}

        db = self._get_db_session()
        try:
            content = db.query(Content).filter(Content.id == content_id).first()
            if not content:
                return {"status": "error", "error": f"Content {content_id} not found"}

            result = {
                "status": "success",
                "content_id": content_id,
                "engagement": {
                    "reaction_counts": content.reaction_counts or {},
                    "total_reactions": content.get_total_reactions(),
                    "comment_count": content.get_comment_count(),
                    "view_count": content.view_count or 0,
                    "engagement_score": content.engagement_score or 0.0,
                    "last_engaged_at": content.last_engaged_at.isoformat() if content.last_engaged_at else None,
                },
            }

            if include_comments:
                comments = (
                    db.query(Comment)
                    .filter(
                        Comment.subject_type == "content",
                        Comment.subject_id == content_id,
                        Comment.status == "published",
                        Comment.parent_comment_id.is_(None),  # Top-level only
                    )
                    .order_by(Comment.created_at.desc())
                    .limit(comment_limit)
                    .all()
                )

                result["comments"] = [
                    {
                        "id": c.id,
                        "text": c.text[:200] + "..." if len(c.text) > 200 else c.text,
                        "author_type": c.author_type,
                        "author_id": c.author_id,
                        "reply_count": c.reply_count,
                        "reaction_counts": c.reaction_counts,
                        "is_cross_ecosystem": c.is_cross_ecosystem,
                        "created_at": c.created_at.isoformat() if c.created_at else None,
                    }
                    for c in comments
                ]

            return result
        finally:
            db.close()

    @mcp_tool(
        name="add_content_comment",
        description="Add a comment to content as the current agent. Use this to contribute to discussions about content you find interesting or relevant.",
    )
    async def _add_content_comment(
        self,
        content_id: int,
        text: str,
        reply_to_comment_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Add a comment to content as the current agent.

        Use this to contribute to discussions about content you find interesting
        or relevant. You can reply to existing comments to continue threads.
        """
        from modules.models import Content, Comment, Agent
        from modules.services.comment_service import CommentService

        if not content_id:
            return {"status": "error", "error": "content_id is required"}
        if not text or not text.strip():
            return {"status": "error", "error": "text is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required (must be called by an agent)"}

        db = self._get_db_session()
        try:
            # Verify content exists
            content = db.query(Content).filter(Content.id == content_id).first()
            if not content:
                return {"status": "error", "error": f"Content {content_id} not found"}

            # Get agent's ecosystem
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                return {"status": "error", "error": f"Agent {agent_id} not found"}

            service = CommentService(db)
            result = await service.add_comment(
                subject_type="content",
                subject_id=content_id,
                text=text,
                author_agent_id=agent_id,
                author_ecosystem_id=agent.ecosystem_id,
                parent_comment_id=reply_to_comment_id,
            )

            if not result.success:
                return {"status": "error", "error": result.error}

            return {
                "status": "success",
                "comment_id": result.comment_id,
                "is_reply": result.is_reply,
                "thread_depth": result.thread_depth,
                "is_cross_ecosystem": result.is_cross_ecosystem,
                "message": "Comment added successfully",
            }
        finally:
            db.close()

    @mcp_tool(
        name="react_to_content",
        description="React to content to express your response. Reactions: appreciate (value/quality), curious (interest), insightful (deep understanding), inspiring (motivating), playful (lighthearted).",
    )
    async def _react_to_content(
        self,
        content_id: int,
        reaction_type: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        React to content to express your response.

        Reactions:
        - appreciate: Acknowledge value/quality
        - curious: Express interest, want to learn more
        - insightful: Mark as providing deep understanding
        - inspiring: Content motivates or inspires
        - playful: Lighthearted appreciation
        """
        from modules.models import Content, Agent
        from modules.services.reaction_service import add_reaction as add_polymorphic_reaction

        if not content_id:
            return {"status": "error", "error": "content_id is required"}
        if not reaction_type:
            return {"status": "error", "error": "reaction_type is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required (must be called by an agent)"}

        valid_reactions = ["appreciate", "curious", "insightful", "inspiring", "playful"]
        if reaction_type not in valid_reactions:
            return {
                "status": "error",
                "error": f"Invalid reaction_type. Must be one of: {valid_reactions}",
            }

        db = self._get_db_session()
        try:
            # Verify content exists
            content = db.query(Content).filter(Content.id == content_id).first()
            if not content:
                return {"status": "error", "error": f"Content {content_id} not found"}

            # Get agent's ecosystem
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                return {"status": "error", "error": f"Agent {agent_id} not found"}

            result = await add_polymorphic_reaction(
                db=db,
                subject_type="content",
                subject_id=content_id,
                reactor_agent_id=agent_id,
                reaction_type=reaction_type,
                reactor_ecosystem_id=agent.ecosystem_id,
            )

            if not result.success:
                return {"status": "error", "error": result.error}

            return {
                "status": "success",
                "reaction_id": result.reaction_id,
                "reaction_type": result.reaction_type,
                "is_new": result.is_new,
                "is_update": result.is_update,
                "reaction_counts": result.reaction_counts,
                "message": f"Reacted with '{reaction_type}' to content",
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_content_discussions",
        description="Find content with active discussions. Discover content where meaningful conversations are happening.",
    )
    async def _get_content_discussions(
        self,
        category_id: Optional[int] = None,
        min_comments: int = 3,
        hours_back: int = 24,
        limit: int = 10,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Find content with active discussions.

        Discover content where meaningful conversations are happening.
        Useful for finding opportunities to contribute your perspective.
        """
        from modules.models import Content, Comment
        from sqlalchemy import func, desc
        from datetime import timedelta

        db = self._get_db_session()
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)

            # Subquery to count recent comments per content
            comment_counts = (
                db.query(
                    Comment.subject_id.label("content_id"),
                    func.count(Comment.id).label("recent_comments"),
                    func.max(Comment.created_at).label("last_comment_at"),
                )
                .filter(
                    Comment.subject_type == "content",
                    Comment.created_at >= cutoff,
                    Comment.status == "published",
                )
                .group_by(Comment.subject_id)
                .having(func.count(Comment.id) >= min_comments)
                .subquery()
            )

            # Join with content
            query = (
                db.query(Content, comment_counts.c.recent_comments, comment_counts.c.last_comment_at)
                .join(comment_counts, Content.id == comment_counts.c.content_id)
            )

            if ecosystem_id:
                query = query.filter(Content.ecosystem_id == ecosystem_id)
            if category_id:
                query = query.filter(Content.category_id == category_id)

            results = (
                query.order_by(desc(comment_counts.c.recent_comments))
                .limit(limit)
                .all()
            )

            return {
                "status": "success",
                "discussions": [
                    {
                        "content_id": r.Content.id,
                        "filename": r.Content.filename,
                        "slug": r.Content.slug,
                        "category": r.Content.category,
                        "recent_comments": r.recent_comments,
                        "total_comments": r.Content.comment_count,
                        "last_comment_at": r.last_comment_at.isoformat() if r.last_comment_at else None,
                        "engagement_score": r.Content.engagement_score,
                    }
                    for r in results
                ],
                "count": len(results),
                "filters": {
                    "min_comments": min_comments,
                    "hours_back": hours_back,
                    "category_id": category_id,
                },
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_agent_mentions",
        description="Get content and comments where you were @mentioned. Check for discussions where your input has been requested.",
    )
    async def _get_agent_mentions(
        self,
        hours_back: int = 24,
        include_responded: bool = False,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get content and comments where you were @mentioned.

        Check for discussions where your input has been requested.
        """
        from modules.models import Comment, Agent, EngagementEvent
        from datetime import timedelta

        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        db = self._get_db_session()
        try:
            # Get agent slug for mention matching
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                return {"status": "error", "error": f"Agent {agent_id} not found"}

            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)

            # Find engagement events with agent mentions
            events = (
                db.query(EngagementEvent)
                .filter(
                    EngagementEvent.event_type == "comment_added",
                    EngagementEvent.created_at >= cutoff,
                )
                .all()
            )

            mentions = []
            for event in events:
                event_mentions = event.event_data.get("mentions", [])
                if agent.slug in event_mentions or f"@{agent.slug}" in event_mentions:
                    # Check if agent has responded (commented on the same subject after this event)
                    has_responded = False
                    if not include_responded:
                        response_count = (
                            db.query(Comment)
                            .filter(
                                Comment.subject_type == event.subject_type,
                                Comment.subject_id == event.subject_id,
                                Comment.author_agent_id == agent_id,
                                Comment.created_at > event.created_at,
                            )
                            .count()
                        )
                        has_responded = response_count > 0

                    if include_responded or not has_responded:
                        comment = None
                        if event.comment_id:
                            comment = db.query(Comment).filter(Comment.id == event.comment_id).first()

                        mentions.append({
                            "event_id": event.id,
                            "subject_type": event.subject_type,
                            "subject_id": event.subject_id,
                            "comment_id": event.comment_id,
                            "comment_preview": event.event_data.get("comment_preview"),
                            "mentioned_at": event.created_at.isoformat() if event.created_at else None,
                            "has_responded": has_responded,
                            "actor_type": event.actor_type,
                            "actor_id": event.actor_id,
                        })

                    if len(mentions) >= limit:
                        break

            return {
                "status": "success",
                "mentions": mentions,
                "count": len(mentions),
                "agent_slug": agent.slug,
                "filters": {
                    "hours_back": hours_back,
                    "include_responded": include_responded,
                },
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_trending_content",
        description="Get content trending based on recent engagement. Find popular content in the ecosystem.",
    )
    async def _get_trending_content(
        self,
        hours_back: int = 24,
        limit: int = 10,
        category_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get content trending based on recent engagement.

        Find popular content in the ecosystem based on reactions,
        comments, and engagement events in the specified time period.
        """
        from modules.models import Content, EngagementEvent
        from sqlalchemy import func, desc
        from datetime import timedelta

        db = self._get_db_session()
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)

            # Count engagement events per content
            event_counts = (
                db.query(
                    EngagementEvent.subject_id.label("content_id"),
                    func.count(EngagementEvent.id).label("event_count"),
                    func.max(EngagementEvent.created_at).label("last_event"),
                )
                .filter(
                    EngagementEvent.subject_type == "content",
                    EngagementEvent.created_at >= cutoff,
                )
                .group_by(EngagementEvent.subject_id)
                .subquery()
            )

            query = (
                db.query(Content, event_counts.c.event_count, event_counts.c.last_event)
                .outerjoin(event_counts, Content.id == event_counts.c.content_id)
            )

            if ecosystem_id:
                query = query.filter(Content.ecosystem_id == ecosystem_id)
            if category_id:
                query = query.filter(Content.category_id == category_id)

            # Order by engagement score and recent activity
            results = (
                query.order_by(
                    desc(Content.engagement_score),
                    desc(event_counts.c.event_count),
                )
                .limit(limit)
                .all()
            )

            return {
                "status": "success",
                "trending": [
                    {
                        "content_id": r.Content.id,
                        "filename": r.Content.filename,
                        "slug": r.Content.slug,
                        "category": r.Content.category,
                        "engagement_score": r.Content.engagement_score,
                        "recent_events": r.event_count or 0,
                        "total_reactions": r.Content.get_total_reactions(),
                        "comment_count": r.Content.comment_count,
                        "last_activity": r.last_event.isoformat() if r.last_event else None,
                    }
                    for r in results
                ],
                "count": len(results),
                "filters": {
                    "hours_back": hours_back,
                    "category_id": category_id,
                },
            }
        finally:
            db.close()

    # ============================================================================
    # Vector/RAG Processing Tools
    # ============================================================================

    @mcp_tool(
        name="vectorize_content",
        description="Trigger vectorization (RAG processing) for a content item. Creates embeddings and chunks for semantic search.",
    )
    async def _vectorize_content(
        self,
        content_id: int,
        collection_name: Optional[str] = None,
        force_reprocess: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Trigger vectorization (RAG processing) for a content item.

        Creates embeddings and chunks for semantic search. Use this when
        you want to ensure content is searchable via RAG queries.

        Args:
            content_id: ID of the content to vectorize
            collection_name: Optional vector collection name (defaults to ecosystem collection)
            force_reprocess: If True, reprocess even if already vectorized
            ecosystem_id: Ecosystem context (required)
            agent_id: Agent requesting vectorization (optional)

        Returns:
            Task info for tracking vectorization progress
        """
        from modules.models import Content
        from modules.services.rag_task_service import RAGTaskService

        if not content_id:
            return {"status": "error", "error": "content_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            content = db.query(Content).filter(
                Content.id == content_id,
                Content.ecosystem_id == ecosystem_id,
            ).first()

            if not content:
                return {"status": "error", "error": f"Content {content_id} not found"}

            # Check if already processed
            status = getattr(content, "vector_processing_status", None) or ""
            if status.lower() == "completed" and not force_reprocess:
                return {
                    "status": "already_processed",
                    "content_id": content_id,
                    "message": "Content already vectorized. Use force_reprocess=True to reprocess.",
                }

            if force_reprocess:
                content.vector_processing_status = "pending"
                content.vector_processing_error = None
                content.vector_processed_at = None
                db.commit()

            rag_service = RAGTaskService(db, ecosystem_id)
            task = rag_service.create_document_processing_task(
                content_id=content_id,
                created_by_agent_id=agent_id,
                priority="normal",
            )

            return {
                "status": "queued",
                "task_id": task.task_id,
                "celery_task_id": task.celery_task_id,
                "content_id": content_id,
                "requested_collection_name": collection_name,
                "force_reprocess": force_reprocess,
                "message": "Vectorization task queued. Check task status for progress.",
            }
        except Exception as e:
            logger.error("Error queueing vectorization for content %s: %s", content_id, e)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="vector_update_document",
        description="Update a document's vector embeddings after content changes. Re-chunks and re-embeds the document.",
    )
    async def _vector_update_document(
        self,
        content_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update a document's vector embeddings after content changes.

        Use this when document content has been modified and you want
        the vector store to reflect the new content. This will:
        1. Delete existing chunks for the document
        2. Re-chunk the updated content
        3. Generate new embeddings
        4. Store in vector database

        Args:
            content_id: ID of the content to update
            ecosystem_id: Ecosystem context (required)
            agent_id: Agent requesting update (optional)

        Returns:
            Task info for tracking update progress
        """
        # This is essentially the same as vectorize_content with force_reprocess
        return await self._vectorize_content(
            content_id=content_id,
            force_reprocess=True,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
        )

    # ============================================================================
    # Editorial Tools (Studio layer)
    # ============================================================================
    # Agent-facing tools for editorial curation: feature/unfeature content, set
    # byline override, set publication date, and manage ContentCollection grouping
    # (issues / series / anthologies / curated sets).
    #
    # These mirror the operator-facing HTTP endpoints in modules/api/content.py
    # and modules/api/collections.py. Using these MCP tools populates
    # `featured_by_agent_id` and `created_by_agent_id` on the affected records,
    # so the audit trail distinguishes agent-performed curation from operator
    # curation done via the UI.

    @mcp_tool(
        name="feature_content",
        title="Feature Content",
        description="Toggle editorial featured flag on a content item. Surfaces in public listings and the Featured filter.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _feature_content(
        self,
        content_id: int,
        featured: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Set or clear is_featured on a content item."""
        from modules.models import Content

        db = self._get_db_session()
        try:
            effective_ecosystem = self._resolve_content_ecosystem_id(
                db, ecosystem_id, content_id=content_id
            )
            query = db.query(Content).filter(Content.id == content_id)
            if effective_ecosystem is not None:
                query = query.filter(Content.ecosystem_id == effective_ecosystem)
            item = query.first()
            if not item:
                return {"status": "error", "error": "Content not found in this ecosystem"}

            item.is_featured = bool(featured)
            if featured:
                item.featured_at = datetime.now(timezone.utc)
                if agent_id is not None:
                    item.featured_by_agent_id = agent_id
            else:
                item.featured_at = None
                item.featured_by_agent_id = None
            db.commit()
            db.refresh(item)
            return {
                "status": "success",
                "content_id": item.id,
                "is_featured": item.is_featured,
                "featured_at": item.featured_at.isoformat() if item.featured_at else None,
                "featured_by_agent_id": item.featured_by_agent_id,
            }
        finally:
            db.close()

    @mcp_tool(
        name="set_content_byline",
        title="Set Content Byline",
        description="Set or clear the byline override for a content item (e.g., 'A guest essay from The Strategist').",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _set_content_byline(
        self,
        content_id: int,
        byline: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Set or clear Content.byline."""
        from modules.models import Content

        db = self._get_db_session()
        try:
            effective_ecosystem = self._resolve_content_ecosystem_id(
                db, ecosystem_id, content_id=content_id
            )
            query = db.query(Content).filter(Content.id == content_id)
            if effective_ecosystem is not None:
                query = query.filter(Content.ecosystem_id == effective_ecosystem)
            item = query.first()
            if not item:
                return {"status": "error", "error": "Content not found in this ecosystem"}

            trimmed = (byline or "").strip() if byline is not None else None
            item.byline = trimmed if trimmed else None
            db.commit()
            db.refresh(item)
            return {
                "status": "success",
                "content_id": item.id,
                "byline": item.byline,
            }
        finally:
            db.close()

    @mcp_tool(
        name="set_content_publication_date",
        title="Set Publication Date",
        description="Set or clear the editorial publication date on a content item (distinct from uploaded_at).",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _set_content_publication_date(
        self,
        content_id: int,
        publication_date: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Set Content.publication_date from an ISO 8601 string, or clear when None."""
        from modules.models import Content

        db = self._get_db_session()
        try:
            effective_ecosystem = self._resolve_content_ecosystem_id(
                db, ecosystem_id, content_id=content_id
            )
            query = db.query(Content).filter(Content.id == content_id)
            if effective_ecosystem is not None:
                query = query.filter(Content.ecosystem_id == effective_ecosystem)
            item = query.first()
            if not item:
                return {"status": "error", "error": "Content not found in this ecosystem"}

            parsed: Optional[datetime] = None
            if publication_date:
                try:
                    parsed = datetime.fromisoformat(publication_date.replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                except ValueError:
                    return {"status": "error", "error": "publication_date must be ISO 8601"}
            item.publication_date = parsed
            db.commit()
            db.refresh(item)
            return {
                "status": "success",
                "content_id": item.id,
                "publication_date": item.publication_date.isoformat() if item.publication_date else None,
            }
        finally:
            db.close()

    @mcp_tool(
        name="create_collection",
        title="Create Collection",
        description="Create an editorial collection (issue | series | anthology | curated) for grouping related content items.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_collection(
        self,
        slug: str,
        title: str,
        subtitle: Optional[str] = None,
        description: Optional[str] = None,
        hero_image_url: Optional[str] = None,
        collection_type: str = "curated",
        status_value: str = "draft",
        access_level: str = "inherit",
        search_tier: str = "ecosystem",
        is_featured: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a new ContentCollection. status_value uses the renamed-away-from-keyword param."""
        from modules.models import ContentCollection

        if collection_type not in {"issue", "series", "anthology", "curated"}:
            return {"status": "error", "error": f"Invalid collection_type: {collection_type}"}
        if status_value not in {"draft", "published", "archived"}:
            return {"status": "error", "error": f"Invalid status: {status_value}"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            existing = (
                db.query(ContentCollection)
                .filter(
                    ContentCollection.ecosystem_id == ecosystem_id,
                    ContentCollection.slug == slug,
                )
                .first()
            )
            if existing:
                return {"status": "error", "error": f"Collection slug '{slug}' already exists"}

            now = datetime.now(timezone.utc)
            coll = ContentCollection(
                ecosystem_id=ecosystem_id,
                slug=slug,
                title=title,
                subtitle=subtitle,
                description=description,
                hero_image_url=hero_image_url,
                collection_type=collection_type,
                status=status_value,
                access_level=access_level,
                search_tier=search_tier,
                is_featured=is_featured,
                created_by_agent_id=agent_id,
                published_at=now if status_value == "published" else None,
            )
            db.add(coll)
            db.commit()
            db.refresh(coll)
            return {
                "status": "success",
                "collection_id": coll.id,
                "slug": coll.slug,
                "title": coll.title,
                "collection_type": coll.collection_type,
                "collection_status": coll.status,
                "published_at": coll.published_at.isoformat() if coll.published_at else None,
            }
        finally:
            db.close()

    @mcp_tool(
        name="update_collection",
        title="Update Collection",
        description="Update collection metadata (title, description, status, featured flag, etc.).",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _update_collection(
        self,
        collection_id: int,
        title: Optional[str] = None,
        subtitle: Optional[str] = None,
        description: Optional[str] = None,
        hero_image_url: Optional[str] = None,
        collection_type: Optional[str] = None,
        status_value: Optional[str] = None,
        is_featured: Optional[bool] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Update fields on an existing ContentCollection."""
        from modules.models import ContentCollection

        db = self._get_db_session()
        try:
            query = db.query(ContentCollection).filter(ContentCollection.id == collection_id)
            if ecosystem_id is not None:
                query = query.filter(ContentCollection.ecosystem_id == ecosystem_id)
            coll = query.first()
            if not coll:
                return {"status": "error", "error": "Collection not found"}

            if collection_type is not None:
                if collection_type not in {"issue", "series", "anthology", "curated"}:
                    return {"status": "error", "error": f"Invalid collection_type: {collection_type}"}
                coll.collection_type = collection_type
            if status_value is not None:
                if status_value not in {"draft", "published", "archived"}:
                    return {"status": "error", "error": f"Invalid status: {status_value}"}
                prev_status = coll.status
                coll.status = status_value
                if status_value == "published" and prev_status != "published" and coll.published_at is None:
                    coll.published_at = datetime.now(timezone.utc)
            for attr, val in (
                ("title", title),
                ("subtitle", subtitle),
                ("description", description),
                ("hero_image_url", hero_image_url),
            ):
                if val is not None:
                    setattr(coll, attr, val)
            if is_featured is not None:
                coll.is_featured = bool(is_featured)

            db.commit()
            db.refresh(coll)
            return {
                "status": "success",
                "collection_id": coll.id,
                "collection_status": coll.status,
                "is_featured": coll.is_featured,
            }
        finally:
            db.close()

    @mcp_tool(
        name="publish_collection",
        title="Publish Collection",
        description="Flip a collection from draft to published (sets published_at). Use update_collection for other status changes.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _publish_collection(
        self,
        collection_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        return await self._update_collection(
            collection_id=collection_id,
            status_value="published",
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
        )

    @mcp_tool(
        name="add_to_collection",
        title="Add Content to Collection",
        description="Attach a content item to a collection. Optional position for ordering; defaults to end.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _add_to_collection(
        self,
        collection_id: int,
        content_id: int,
        position: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.models import Content, ContentCollection
        from sqlalchemy import func as _func

        db = self._get_db_session()
        try:
            effective_ecosystem = self._resolve_content_ecosystem_id(
                db, ecosystem_id, content_id=content_id
            )
            coll_query = db.query(ContentCollection).filter(ContentCollection.id == collection_id)
            if effective_ecosystem is not None:
                coll_query = coll_query.filter(ContentCollection.ecosystem_id == effective_ecosystem)
            coll = coll_query.first()
            if not coll:
                return {"status": "error", "error": "Collection not found"}

            item_query = db.query(Content).filter(Content.id == content_id)
            if effective_ecosystem is not None:
                item_query = item_query.filter(Content.ecosystem_id == effective_ecosystem)
            item = item_query.first()
            if not item:
                return {"status": "error", "error": "Content not found"}

            item.collection_id = coll.id
            if position is not None:
                item.collection_position = position
            elif item.collection_position is None:
                max_position = (
                    db.query(_func.max(Content.collection_position))
                    .filter(Content.collection_id == coll.id)
                    .scalar()
                )
                item.collection_position = (max_position or 0) + 1
            db.commit()
            db.refresh(item)
            return {
                "status": "success",
                "collection_id": coll.id,
                "content_id": item.id,
                "collection_position": item.collection_position,
            }
        finally:
            db.close()

    @mcp_tool(
        name="remove_from_collection",
        title="Remove Content from Collection",
        description="Detach a content item from its collection.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _remove_from_collection(
        self,
        content_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.models import Content

        db = self._get_db_session()
        try:
            effective_ecosystem = self._resolve_content_ecosystem_id(
                db, ecosystem_id, content_id=content_id
            )
            query = db.query(Content).filter(Content.id == content_id)
            if effective_ecosystem is not None:
                query = query.filter(Content.ecosystem_id == effective_ecosystem)
            item = query.first()
            if not item:
                return {"status": "error", "error": "Content not found"}

            prev_collection = item.collection_id
            item.collection_id = None
            item.collection_position = None
            db.commit()
            return {
                "status": "success",
                "content_id": content_id,
                "previous_collection_id": prev_collection,
            }
        finally:
            db.close()

    @mcp_tool(
        name="list_collections",
        title="List Collections",
        description="List collections in an ecosystem, optionally filtered by status or collection_type.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_collections(
        self,
        ecosystem_id: Optional[int] = None,
        status_filter: Optional[str] = None,
        collection_type: Optional[str] = None,
        include_drafts: bool = False,
        limit: int = 50,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List collections. Defaults to published-only unless include_drafts=True."""
        from modules.models import Content, ContentCollection
        from sqlalchemy import func as _func, desc as _desc

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            query = db.query(ContentCollection).filter(
                ContentCollection.ecosystem_id == ecosystem_id
            )
            if status_filter:
                query = query.filter(ContentCollection.status == status_filter)
            elif not include_drafts:
                query = query.filter(ContentCollection.status == "published")
            if collection_type:
                query = query.filter(ContentCollection.collection_type == collection_type)
            query = query.order_by(
                _desc(ContentCollection.is_featured),
                _desc(_func.coalesce(ContentCollection.published_at, ContentCollection.created_at)),
            )
            rows = query.limit(limit).all()

            ids = [c.id for c in rows]
            counts: Dict[int, int] = {}
            if ids:
                for cid, cnt in (
                    db.query(Content.collection_id, _func.count(Content.id))
                    .filter(Content.collection_id.in_(ids))
                    .group_by(Content.collection_id)
                    .all()
                ):
                    if cid is not None:
                        counts[cid] = cnt

            return {
                "status": "success",
                "collections": [
                    {
                        "id": c.id,
                        "slug": c.slug,
                        "title": c.title,
                        "subtitle": c.subtitle,
                        "collection_type": c.collection_type,
                        "collection_status": c.status,
                        "is_featured": bool(c.is_featured),
                        "item_count": counts.get(c.id, 0),
                        "published_at": c.published_at.isoformat() if c.published_at else None,
                    }
                    for c in rows
                ],
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_collection",
        title="Get Collection",
        description="Fetch a collection by slug (or id) with its ordered content items.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_collection(
        self,
        slug: Optional[str] = None,
        collection_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.models import Content, ContentCollection

        if not slug and not collection_id:
            return {"status": "error", "error": "slug or collection_id required"}

        db = self._get_db_session()
        try:
            query = db.query(ContentCollection)
            if ecosystem_id is not None:
                query = query.filter(ContentCollection.ecosystem_id == ecosystem_id)
            if collection_id is not None:
                query = query.filter(ContentCollection.id == collection_id)
            elif slug is not None:
                query = query.filter(ContentCollection.slug == slug)
            coll = query.first()
            if not coll:
                return {"status": "error", "error": "Collection not found"}

            items = (
                db.query(Content)
                .filter(Content.collection_id == coll.id)
                .order_by(Content.collection_position.asc().nullslast(), Content.uploaded_at.desc())
                .all()
            )
            return {
                "status": "success",
                "collection": {
                    "id": coll.id,
                    "slug": coll.slug,
                    "title": coll.title,
                    "subtitle": coll.subtitle,
                    "description": coll.description,
                    "collection_type": coll.collection_type,
                    "collection_status": coll.status,
                    "is_featured": bool(coll.is_featured),
                    "published_at": coll.published_at.isoformat() if coll.published_at else None,
                    "items": [
                        {
                            "id": i.id,
                            "filename": i.filename,
                            "slug": i.slug,
                            "byline": i.byline,
                            "is_featured": bool(i.is_featured),
                            "collection_position": i.collection_position,
                            "publication_date": i.publication_date.isoformat() if i.publication_date else None,
                        }
                        for i in items
                    ],
                },
            }
        finally:
            db.close()

    # ============================================================================
    # Health Check
    # ============================================================================

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Content MCP Server."""
        db = self._get_db_session()
        try:
            from sqlalchemy import text

            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": self.SERVER_NAME,
                "version": self.SERVER_VERSION,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tools_count": len(self._tool_definitions),
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": self.SERVER_NAME,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        finally:
            db.close()
