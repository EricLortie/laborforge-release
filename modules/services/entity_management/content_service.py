"""Content entity service.

Canonical write spine for the ``content`` table — the articles / documents
that surface on ``/discover`` and ecosystem content pages.

This is the **first door** onto the spine: the agent-facing
``publish_content`` MCP tool (``mcp_servers/content/server.py``). The other
existing Content writers — the REST upload handlers in ``api/content.py``,
``report_generation_service``, ``private_content_service``,
``vault_sync_service``, the workflow data-source node, and the
seeders/importers — still write Content via direct ORM and are candidates
for incremental convergence (see
``docs/architecture/WRITE_SPINE_CONVERGENCE.md``).

Because those doors are not yet migrated, ``Content`` is **deliberately not
yet** in ``scripts/maintenance/check_direct_orm_writes.WATCHED_ENTITIES``;
adding it now would red-flag every un-migrated writer. Watch ``Content``
only once the remaining doors route through this service.

The body bytes are **not** written here. The file pipeline
(``FileStorageService.upload_file`` → storage object + ``FileRecord``) is
the caller's responsibility, exactly as the REST upload handler does it.
The service receives the resulting storage ``path`` (the FileRecord's
``canonical_key``) and writes the canonical Content row, so a row created
through the MCP tool is bit-identical to one created through any future
door.

Follows ``docs/architecture/ENTITY_SERVICE_PATTERN.md``.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Content
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext, EntityResult
from modules.utils.content_slug import generate_unique_content_slug

logger = logging.getLogger(__name__)


# Access levels permitted by the ``ck_content_access_level`` check constraint.
VALID_ACCESS_LEVELS: frozenset = frozenset(
    {"inherit", "private", "members", "authenticated", "public"}
)

# Search tiers the tiered-RAG indexer understands (``Content.search_tier``).
VALID_SEARCH_TIERS: frozenset = frozenset(
    {"platform", "public", "ecosystem", "team", "agent", "conversation", "private"}
)


# Caller-supplied / declarative columns. A REST PATCH, an MCP tool, or a
# future importer can push values for any of these and the service will
# write them onto the row. Adding a new model column? Slot it here (or in
# CONTENT_IGNORE_FIELDS if it is service-managed).
CONTENT_ROW_FIELDS: tuple = (
    # Ownership / provenance
    "agent_id",
    "created_by_user_id",
    "created_by_agent_id",
    "conversation_id",
    # Storage + identity
    "filename",
    "path",
    "slug",
    "category",
    "category_id",
    # Access policy
    "access_level",
    "search_tier",
    "team_id",
    "is_private",
    "private_owner_user_id",
    "private_owner_agent_id",
    # Editorial
    "byline",
    "publication_date",
    "collection_id",
    "collection_position",
    "is_featured",
    # Pipeline initial state. The caller sets the *initial* vector status
    # ("pending" / "not_started"); the RAG worker owns every other
    # vector_* column (see CONTENT_IGNORE_FIELDS).
    "vector_processing_status",
    # Federation
    "federated_access",
    "federated_access_policy",
    # Engagement settings (cascades from ecosystem/category when null)
    "engagement_config",
)

# Service- / pipeline- / db-managed columns. Caller blobs may include them;
# the service silently drops them. Listed explicitly so a typo-rename does
# not silently bypass the guard.
CONTENT_IGNORE_FIELDS: tuple = (
    "id",
    # ``ecosystem_id`` is the tenant key — set from the explicit param, never
    # from the fields blob, so a stray blob value can't redirect the write.
    "ecosystem_id",
    "uploaded_at",  # server_default=func.now()
    # Vector pipeline outputs (the RAG worker owns these).
    "vector_document_id",
    "vector_collection_id",
    "vector_processed_at",
    "vector_processing_error",
    # Denormalized engagement counters (CommentService / ReactionService own
    # these).
    "reaction_counts",
    "comment_count",
    "view_count",
    "last_engaged_at",
    "engagement_score",
    # Editorial audit (set by the feature_content flow, not the author).
    "featured_at",
    "featured_by_agent_id",
    # Federation counter.
    "federated_access_log_count",
    # Lifecycle (soft-delete / hard-purge audit).
    "deleted_at",
    "deleted_by_user_id",
    "deleted_reason",
    "purged_at",
)


class ContentService(BaseEntityService):
    """CRUD coordination for the ``content`` table.

    Public surface:
      * ``create`` -- canonical net-new write (the publish flow).
      * ``update`` -- by-id field mutator (vector-status transitions today;
                      future REST / editorial edits).
    """

    def __init__(
        self,
        db: Session,
        user_id: Optional[int] = None,
        skip_versioning: bool = False,
        skip_lifecycle_hooks: bool = False,
        auto_commit: bool = True,
        caller: Optional[CallerContext] = None,
    ) -> None:
        super().__init__(
            db=db,
            user_id=user_id,
            skip_versioning=skip_versioning,
            skip_lifecycle_hooks=skip_lifecycle_hooks,
            auto_commit=auto_commit,
            caller=caller,
        )

    # ------------------------------------------------------------------
    # create -- the canonical write
    # ------------------------------------------------------------------

    def create(
        self,
        *,
        ecosystem_id: int,
        filename: str,
        path: str,
        title: Optional[str] = None,
        slug: Optional[str] = None,
        category: Optional[str] = None,
        category_id: Optional[int] = None,
        access_level: str = "inherit",
        search_tier: str = "ecosystem",
        byline: Optional[str] = None,
        created_by_agent_id: Optional[int] = None,
        created_by_user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Create a net-new Content row.

        ``filename`` and ``path`` are required (the model's NOT NULL
        columns); ``path`` is the storage ``canonical_key`` produced by the
        file pipeline. ``slug`` is made unique per ecosystem
        (WordPress-style ``-2`` / ``-3`` suffixes); when omitted it is
        derived from ``title`` then ``filename``.

        Set ``created_by_agent_id`` to attribute authorship to the calling
        agent; ``byline`` is an optional display-string override.
        """
        try:
            if not ecosystem_id:
                return EntityResult.failure("ecosystem_id is required")
            if not filename or not str(filename).strip():
                return EntityResult.failure("filename is required")
            if not path or not str(path).strip():
                return EntityResult.failure("path is required")

            # Multi-tenancy: tenant callers may only write into their own
            # ecosystem. System agents / superusers cross tenants by design.
            scope_error = self._check_tenant_scope(ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            access_level = (access_level or "inherit").strip().lower()
            if access_level not in VALID_ACCESS_LEVELS:
                return EntityResult.failure(
                    f"Invalid access_level '{access_level}'. "
                    f"Valid values: {sorted(VALID_ACCESS_LEVELS)}"
                )
            search_tier = (search_tier or "ecosystem").strip().lower()
            if search_tier not in VALID_SEARCH_TIERS:
                return EntityResult.failure(
                    f"Invalid search_tier '{search_tier}'. "
                    f"Valid values: {sorted(VALID_SEARCH_TIERS)}"
                )

            # Slug: derive from explicit slug, else title, else filename;
            # always made unique per ecosystem to satisfy
            # uq_ecosystem_content_slug.
            desired_slug = slug or title or filename
            unique_slug = generate_unique_content_slug(
                self.db, ecosystem_id=ecosystem_id, desired_slug=desired_slug,
            )

            merged: Dict[str, Any] = {
                "ecosystem_id": ecosystem_id,
                "filename": filename,
                "path": path,
                "slug": unique_slug,
                "category": category or "general",
                "category_id": category_id,
                "access_level": access_level,
                "search_tier": search_tier,
                "byline": byline or None,
                "created_by_agent_id": created_by_agent_id,
                "created_by_user_id": created_by_user_id,
                "agent_id": agent_id,
            }
            # Fields blob: only ROW_FIELDS pass through; IGNORE / unknown keys
            # are silently dropped (typo or malicious-value protection).
            for key, value in (fields or {}).items():
                if key in CONTENT_IGNORE_FIELDS:
                    continue
                if key in CONTENT_ROW_FIELDS:
                    merged[key] = value

            row = Content(**merged)
            self.db.add(row)
            self._commit_if_auto()
            self.db.refresh(row)
            logger.info(
                "Created Content '%s' (id=%s, eco=%s, slug=%s, agent=%s)",
                filename, row.id, ecosystem_id, unique_slug, created_by_agent_id,
            )
            return EntityResult.success_created(entity=row)
        except Exception as exc:
            logger.error(
                "Failed to create Content '%s' in ecosystem %s: %s",
                filename, ecosystem_id, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # update -- by-id mutator
    # ------------------------------------------------------------------

    def update(
        self,
        *,
        content_id: int,
        updates: Dict[str, Any],
    ) -> EntityResult:
        """Apply field updates to a Content row by id.

        Only CONTENT_ROW_FIELDS are writable; IGNORE / unknown keys are
        dropped. ``access_level`` / ``search_tier`` are validated against
        their permitted value sets. Idempotent: an update with no effective
        change returns ``success_no_change``.
        """
        try:
            row = (
                self.db.query(Content)
                .filter(Content.id == content_id)
                .first()
            )
            if not row:
                return EntityResult.failure(f"Content {content_id} not found")

            # Multi-tenancy: tenant callers may only mutate rows they own.
            scope_error = self._check_tenant_scope(row.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            changed: List[str] = []
            for key, value in (updates or {}).items():
                if key in CONTENT_IGNORE_FIELDS:
                    continue
                if key not in CONTENT_ROW_FIELDS:
                    continue
                if key == "access_level":
                    value = (value or "inherit").strip().lower()
                    if value not in VALID_ACCESS_LEVELS:
                        return EntityResult.failure(
                            f"Invalid access_level '{value}'. "
                            f"Valid values: {sorted(VALID_ACCESS_LEVELS)}"
                        )
                elif key == "search_tier":
                    value = (value or "ecosystem").strip().lower()
                    if value not in VALID_SEARCH_TIERS:
                        return EntityResult.failure(
                            f"Invalid search_tier '{value}'. "
                            f"Valid values: {sorted(VALID_SEARCH_TIERS)}"
                        )
                if getattr(row, key, None) != value:
                    setattr(row, key, value)
                    changed.append(key)

            if not changed:
                return EntityResult.success_no_change(row)
            self._commit_if_auto()
            self.db.refresh(row)
            return EntityResult.success_updated(entity=row, changed_fields=changed)
        except Exception as exc:
            logger.error("Failed to update Content %s: %s", content_id, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))


__all__ = [
    "ContentService",
    "CONTENT_ROW_FIELDS",
    "CONTENT_IGNORE_FIELDS",
    "VALID_ACCESS_LEVELS",
    "VALID_SEARCH_TIERS",
]
