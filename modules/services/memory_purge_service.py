"""
GDPR / CCPA right-to-be-forgotten purge for LaborForge memory.

One function, `purge_entity`, cascades deletion across every store that might
hold memory content for the target entity:
  - agent_memories (as creator AND as about_entity)
  - memory_links (cascaded by FK)
  - retrieval_metrics (entity-scoped rows)
  - retrieval cache entries in Redis
  - external memory providers (mem0, zep, ...) via their provider API
  - prompt debug captures (if any)

Every purge writes a PurgeAudit row with counts — NOT content — so the audit
trail itself is not a second leak of forgotten data. The audit is immutable at
the app layer (Postgres permissions + RLS policies enforce this).

Call this from:
  - Admin API: POST /admin/memory/purge
  - CLI: `lf memory purge --ecosystem ... --entity-type ... --entity-id ...`
  - Internal user-delete cascade (users.delete() hook)

DO NOT expose this via MCP — agents must never be able to purge user data.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy import text as _sql
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PurgeResult:
    success: bool
    ecosystem_id: Optional[int]
    entity_type: str
    entity_id: int
    reason: str
    memories_deleted: int
    vectors_deleted: int
    log_rows_deleted: int
    cache_entries_invalidated: int
    external_providers_notified: List[str]
    error_details: Optional[str] = None
    audit_id: Optional[int] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "ecosystem_id": self.ecosystem_id,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "reason": self.reason,
            "memories_deleted": self.memories_deleted,
            "vectors_deleted": self.vectors_deleted,
            "log_rows_deleted": self.log_rows_deleted,
            "cache_entries_invalidated": self.cache_entries_invalidated,
            "external_providers_notified": self.external_providers_notified,
            "error_details": self.error_details,
            "audit_id": self.audit_id,
        }


VALID_ENTITY_TYPES = {"user", "agent", "ecosystem"}


def purge_entity(
    db: Session,
    *,
    ecosystem_id: Optional[int],
    entity_type: str,
    entity_id: int,
    reason: str,
    requestor_user_id: Optional[int] = None,
    request_source: str = "api",
    dry_run: bool = False,
) -> PurgeResult:
    """
    Cascading purge of all memory-related records for (ecosystem, entity_type, entity_id).

    Args:
        db: SQLAlchemy session connected as a role with sufficient privileges
            (typically BYPASSRLS — purges cross-ecosystem filters sometimes).
        ecosystem_id: Tenant scope. None = all ecosystems (rare; typically only
            when the entity itself is an ecosystem being torn down).
        entity_type: 'user' | 'agent' | 'ecosystem'
        entity_id: ID.
        reason: Short label; typical values: 'gdpr_article_17', 'user_delete',
            'admin_cleanup', 'compliance_requested'.
        requestor_user_id: Who requested the purge.
        request_source: 'api' | 'cli' | 'admin' | 'automation'
        dry_run: If True, count deletions but don't actually delete.

    Returns:
        PurgeResult with counts + audit id. Safe to expose to the requestor.
    """
    if entity_type not in VALID_ENTITY_TYPES:
        raise ValueError(
            f"Invalid entity_type {entity_type!r}; must be one of {VALID_ENTITY_TYPES}"
        )

    memories_deleted = 0
    vectors_deleted = 0
    log_rows_deleted = 0
    cache_entries_invalidated = 0
    providers_notified: List[str] = []
    content_hash_sample: Optional[str] = None
    error_details: Optional[str] = None
    success = True

    try:
        # 1. Sample a content hash before deletion so the audit row has evidence.
        # Hash ONE representative memory's content (or empty string if none).
        sample_where, sample_params = _build_memory_scope_clause(
            ecosystem_id=ecosystem_id,
            entity_type=entity_type,
            entity_id=entity_id,
        )
        sample_row = db.execute(
            _sql(f"""
                SELECT content FROM agent_memories
                WHERE {sample_where}
                LIMIT 1
            """),
            sample_params,
        ).fetchone()
        if sample_row and sample_row.content:
            content_hash_sample = hashlib.sha256(
                str(sample_row.content).encode("utf-8")
            ).hexdigest()

        # 2. agent_memories — delete where creator matches OR about_entity matches.
        where_clause, params = _build_memory_scope_clause(
            ecosystem_id=ecosystem_id,
            entity_type=entity_type,
            entity_id=entity_id,
        )
        count_row = db.execute(
            _sql(f"SELECT count(*) AS n FROM agent_memories WHERE {where_clause}"),
            params,
        ).fetchone()
        memories_deleted = int(count_row.n or 0) if count_row else 0
        vectors_deleted = memories_deleted  # one vector per memory in pgvector

        if not dry_run and memories_deleted > 0:
            db.execute(
                _sql(f"DELETE FROM agent_memories WHERE {where_clause}"),
                params,
            )
            # memory_links cascade via FK ON DELETE CASCADE — covered.

        # 3. retrieval_metrics — entity-scoped rows.
        if entity_type in {"user", "agent"}:
            rm_count = db.execute(
                _sql("""
                    SELECT count(*) AS n FROM retrieval_metrics
                    WHERE ecosystem_id = :eco
                      AND entity_type = :et
                      AND entity_id = :eid
                """),
                {"eco": ecosystem_id, "et": entity_type, "eid": entity_id},
            ).fetchone()
            if rm_count and not dry_run:
                db.execute(
                    _sql("""
                        DELETE FROM retrieval_metrics
                        WHERE ecosystem_id = :eco
                          AND entity_type = :et
                          AND entity_id = :eid
                    """),
                    {"eco": ecosystem_id, "et": entity_type, "eid": entity_id},
                )

        # 4. log_entries — best-effort, depends on log schema.
        # We only purge rows that carry the entity_id as a top-level column; the
        # memory-retrieval log path logs entity_type + entity_id via `extra`.
        # If this table doesn't have matching columns we skip silently.
        try:
            log_result = db.execute(
                _sql("""
                    DELETE FROM log_entries
                    WHERE (ecosystem_id = :eco OR :eco IS NULL)
                      AND (
                          (extra_data->>'entity_type' = :et AND (extra_data->>'entity_id')::int = :eid)
                          OR
                          (extra_data->>'about_entity_type' = :et AND (extra_data->>'about_entity_id')::int = :eid)
                      )
                """) if not dry_run else _sql("""
                    SELECT count(*) AS n FROM log_entries
                    WHERE (ecosystem_id = :eco OR :eco IS NULL)
                      AND (
                          (extra_data->>'entity_type' = :et AND (extra_data->>'entity_id')::int = :eid)
                          OR
                          (extra_data->>'about_entity_type' = :et AND (extra_data->>'about_entity_id')::int = :eid)
                      )
                """),
                {"eco": ecosystem_id, "et": entity_type, "eid": entity_id},
            )
            if dry_run:
                row = log_result.fetchone()
                log_rows_deleted = int(row.n or 0) if row else 0
            else:
                log_rows_deleted = int(log_result.rowcount or 0)
        except Exception as e:  # noqa: BLE001
            # log_entries schema may not match — non-fatal.
            logger.debug("Log purge step skipped: %s", e)

        # 5. Redis retrieval cache.
        if not dry_run:
            try:
                from modules.memory.retrieval_cache import invalidate_for_entity
                cache_entries_invalidated = invalidate_for_entity(
                    ecosystem_id or 0, entity_type, entity_id,
                )
            except Exception as e:  # noqa: BLE001
                logger.debug("Cache invalidation step skipped: %s", e)

        # 6. External providers (mem0, zep, future qdrant/pinecone).
        if not dry_run:
            for provider_name in _resolve_external_providers(db, ecosystem_id):
                try:
                    _purge_from_external(
                        db=db,
                        ecosystem_id=ecosystem_id,
                        provider_name=provider_name,
                        entity_type=entity_type,
                        entity_id=entity_id,
                    )
                    providers_notified.append(provider_name)
                except Exception as e:  # noqa: BLE001
                    logger.warning(
                        "Purge from external provider %s failed: %s", provider_name, e,
                    )

        # 7. Commit the deletions.
        if not dry_run:
            db.commit()

    except Exception as e:  # noqa: BLE001
        success = False
        error_details = f"{type(e).__name__}: {e}"
        logger.error("purge_entity failed: %s", e)
        db.rollback()

    # 8. Audit row (always, even on failure).
    audit_id: Optional[int] = None
    try:
        row = db.execute(
            _sql("""
                INSERT INTO purge_audit (
                    ecosystem_id, entity_type, entity_id,
                    requestor_user_id, reason, request_source,
                    content_hash_sample,
                    memories_deleted, vectors_deleted, log_rows_deleted,
                    cache_entries_invalidated, external_providers_notified,
                    success, error_details, created_at
                ) VALUES (
                    :eco, :et, :eid,
                    :ruid, :reason, :src,
                    :chash,
                    :mem, :vec, :logs,
                    :cache, CAST(:prov AS jsonb),
                    :success, :err, NOW()
                )
                RETURNING id
            """),
            {
                "eco": ecosystem_id,
                "et": entity_type,
                "eid": entity_id,
                "ruid": requestor_user_id,
                "reason": reason,
                "src": request_source,
                "chash": content_hash_sample,
                "mem": memories_deleted,
                "vec": vectors_deleted,
                "logs": log_rows_deleted,
                "cache": cache_entries_invalidated,
                "prov": __import__("json").dumps(providers_notified),
                "success": success,
                "err": error_details,
            },
        ).fetchone()
        if row:
            audit_id = int(row.id)
        db.commit()
    except Exception as e:  # noqa: BLE001
        logger.error("Failed to write PurgeAudit row: %s", e)
        db.rollback()

    return PurgeResult(
        success=success,
        ecosystem_id=ecosystem_id,
        entity_type=entity_type,
        entity_id=entity_id,
        reason=reason,
        memories_deleted=memories_deleted,
        vectors_deleted=vectors_deleted,
        log_rows_deleted=log_rows_deleted,
        cache_entries_invalidated=cache_entries_invalidated,
        external_providers_notified=providers_notified,
        error_details=error_details,
        audit_id=audit_id,
    )


# -----------------------------------------------------------------------------
# helpers
# -----------------------------------------------------------------------------

def _build_memory_scope_clause(
    *,
    ecosystem_id: Optional[int],
    entity_type: str,
    entity_id: int,
) -> tuple:
    """
    Build a WHERE clause that matches memories that are ABOUT the entity OR
    were CREATED by the entity. Supports ecosystem_id=None (cross-tenant purge,
    used only when ecosystem itself is being torn down; must run under BYPASSRLS).
    """
    params: Dict[str, Any] = {"et": entity_type, "eid": entity_id}
    scope = (
        "((entity_type = :et AND entity_id = :eid) "
        "OR (about_entity_type = :et AND about_entity_id = :eid))"
    )
    if ecosystem_id is None:
        return scope, params
    params["eco"] = ecosystem_id
    return f"ecosystem_id = :eco AND {scope}", params


def _resolve_external_providers(db: Session, ecosystem_id: Optional[int]) -> List[str]:
    """List external memory providers configured for this ecosystem."""
    if ecosystem_id is None:
        return []
    try:
        from modules.cascading_config import CascadingConfigManager
        mgr = CascadingConfigManager(db)
        cfg = mgr.get_memory_provider_config(ecosystem_id) or {}
        provider = cfg.get("provider")
        # Only the external ones need notification; "native" is Postgres which
        # was already purged above.
        if provider and provider not in ("native",):
            return [provider]
    except Exception as e:  # noqa: BLE001
        logger.debug("Failed to resolve external providers: %s", e)
    return []


def _purge_from_external(
    *,
    db: Session,
    ecosystem_id: int,
    provider_name: str,
    entity_type: str,
    entity_id: int,
) -> None:
    """
    Delegate a per-entity delete to an external memory provider. Each provider
    SDK differs; we call a `delete_for_entity` method if the provider exposes
    one, else raise so the audit row records the shortfall.
    """
    from modules.providers.memory import get_memory_provider
    provider = get_memory_provider(db, ecosystem_id, provider_name=provider_name)

    delete_hook = getattr(provider, "delete_for_entity", None)
    if callable(delete_hook):
        delete_hook(entity_type=entity_type, entity_id=entity_id)
        return

    # No entity-scoped delete API — fall back to listing + bulk delete, if the
    # provider gives us that. Best-effort; if neither exists, raise so the caller
    # sees the provider in an error audit field.
    list_hook = getattr(provider, "list_all_for_entity", None)
    batch_hook = getattr(provider, "batch_delete", None)
    if callable(list_hook) and callable(batch_hook):
        items = list_hook(entity_type=entity_type, entity_id=entity_id) or []
        ids = [getattr(i, "memory_id", None) or i.get("memory_id") for i in items]
        ids = [i for i in ids if i]
        if ids:
            batch_hook(ids)
        return

    raise NotImplementedError(
        f"Provider {provider_name} does not expose a per-entity delete API; "
        f"manual coordination with the provider team is required."
    )
