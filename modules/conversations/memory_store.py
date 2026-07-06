"""
Long-Term Memory Store for LaborForge

PostgreSQL-backed implementation of LangGraph BaseStore pattern,
providing persistent, semantic, multi-tenant memory for agents.

Features:
- Semantic search using vector embeddings
- Multi-tenant namespacing (ecosystem/entity/category)
- Automatic importance scoring
- Access tracking and lifecycle management

Based on LangGraph best practices from Context7 documentation.
"""

import logging
import json
import uuid
import time
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime, timedelta, date, timezone
from sqlalchemy.orm import Session
from sqlalchemy import text, and_

from modules.models import AgentMemory, Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.log_handlers.database_handler import LoggingContext

logger = logging.getLogger(__name__)

# Global metrics buffer for memory retrieval tracking
# Used for hit rate calculations across the system
_retrieval_metrics: Dict[str, List[Dict[str, Any]]] = {}

# Default hit-rate threshold. The authoritative value comes from
# cascading_config under ``memory.limits.hit_rate_threshold``; this constant is
# the fallback when no ecosystem context is available (e.g., global metrics
# aggregation paths).
DEFAULT_HIT_RATE_THRESHOLD = 0.6


def _resolve_hit_rate_threshold(db: Optional[Session], ecosystem_id: int) -> float:
    """Resolve hit-rate threshold from cascading_config; fall back to default."""
    from modules.runtime_tuning import resolve_path

    value = resolve_path(
        "agent_memory",
        "limits.hit_rate_threshold",
        ecosystem_id,
        db,
        DEFAULT_HIT_RATE_THRESHOLD,
    )
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0.0 < float(value) <= 1.0:
        return float(value)
    return DEFAULT_HIT_RATE_THRESHOLD


def record_retrieval_metrics(
    ecosystem_id: int,
    search_type: str,
    results_count: int,
    top_similarity: float,
    duration_ms: int,
    entity_type: Optional[str] = None,
    *,
    hit_rate_threshold: Optional[float] = None,
) -> None:
    """
    Record memory retrieval metrics for hit rate tracking.

    Args:
        ecosystem_id: Ecosystem ID
        search_type: Type of search (primary, about_entity, institutional)
        results_count: Number of results returned
        top_similarity: Highest similarity score in results
        duration_ms: Search duration in milliseconds
        entity_type: Entity type being searched (user, agent, etc.)
        hit_rate_threshold: Override for hit-rate threshold. When omitted,
            ``DEFAULT_HIT_RATE_THRESHOLD`` is used. The caller is expected to
            resolve via cascading_config when a db session is available.
    """
    global _retrieval_metrics

    threshold = (
        hit_rate_threshold
        if hit_rate_threshold is not None
        else DEFAULT_HIT_RATE_THRESHOLD
    )

    key = f"eco_{ecosystem_id}"
    if key not in _retrieval_metrics:
        _retrieval_metrics[key] = []

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "search_type": search_type,
        "results_count": results_count,
        "top_similarity": round(top_similarity, 3),
        "is_hit": results_count > 0 and top_similarity >= threshold,
        "duration_ms": duration_ms,
        "entity_type": entity_type,
    }

    _retrieval_metrics[key].append(record)

    # Keep buffer size manageable (last 1000 searches per ecosystem)
    if len(_retrieval_metrics[key]) > 1000:
        _retrieval_metrics[key] = _retrieval_metrics[key][-500:]


def get_retrieval_metrics(ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Get aggregated memory retrieval metrics.

    Args:
        ecosystem_id: Optional ecosystem filter. If None, returns all.

    Returns:
        Dict with retrieval statistics:
        {
            "total_searches": int,
            "hit_rate": float (0.0-1.0),
            "avg_top_similarity": float,
            "avg_results_count": float,
            "avg_duration_ms": float,
            "by_search_type": {
                "primary": {"searches": int, "hit_rate": float},
                "about_entity": {"searches": int, "hit_rate": float},
                "institutional": {"searches": int, "hit_rate": float},
            },
            "by_entity_type": {
                "user": {"searches": int, "hit_rate": float},
                "agent": {"searches": int, "hit_rate": float},
            },
        }
    """
    global _retrieval_metrics

    # Collect records to analyze
    if ecosystem_id is not None:
        key = f"eco_{ecosystem_id}"
        records = _retrieval_metrics.get(key, [])
    else:
        records = []
        for key_records in _retrieval_metrics.values():
            records.extend(key_records)

    if not records:
        return {
            "total_searches": 0,
            "hit_rate": 0.0,
            "avg_top_similarity": 0.0,
            "avg_results_count": 0.0,
            "avg_duration_ms": 0.0,
            "by_search_type": {},
            "by_entity_type": {},
        }

    # Calculate aggregates
    total = len(records)
    hits = sum(1 for r in records if r.get("is_hit", False))
    hit_rate = hits / total if total > 0 else 0.0

    avg_similarity = sum(r.get("top_similarity", 0) for r in records) / total
    avg_results = sum(r.get("results_count", 0) for r in records) / total
    avg_duration = sum(r.get("duration_ms", 0) for r in records) / total

    # By search type
    by_search_type = {}
    for search_type in ["primary", "about_entity", "institutional"]:
        type_records = [r for r in records if r.get("search_type") == search_type]
        if type_records:
            type_hits = sum(1 for r in type_records if r.get("is_hit", False))
            by_search_type[search_type] = {
                "searches": len(type_records),
                "hit_rate": round(type_hits / len(type_records), 3),
                "avg_similarity": round(
                    sum(r.get("top_similarity", 0) for r in type_records) / len(type_records),
                    3
                ),
            }

    # By entity type
    by_entity_type = {}
    entity_types = set(r.get("entity_type") for r in records if r.get("entity_type"))
    for entity_type in entity_types:
        type_records = [r for r in records if r.get("entity_type") == entity_type]
        if type_records:
            type_hits = sum(1 for r in type_records if r.get("is_hit", False))
            by_entity_type[entity_type] = {
                "searches": len(type_records),
                "hit_rate": round(type_hits / len(type_records), 3),
            }

    return {
        "total_searches": total,
        "hit_rate": round(hit_rate, 3),
        "avg_top_similarity": round(avg_similarity, 3),
        "avg_results_count": round(avg_results, 2),
        "avg_duration_ms": round(avg_duration, 1),
        "by_search_type": by_search_type,
        "by_entity_type": by_entity_type,
    }


from modules.utils.json_sanitize import sanitize_for_json as _sanitize_for_json  # noqa: E402

# Default visibility ceiling applied to recall paths that arrive WITHOUT a
# conversation access-level. Fail-closed (audit finding V4): an unscoped recall
# is treated as an ordinary same-ecosystem peer — authorized to see
# ``ecosystem`` and ``public`` memories but NOT another agent's ``private``
# ones. The memory's owner is exempted from this default (see
# ``_filter_memories_for_context``) so self-recall of one's own private
# memories keeps working. Postgres RLS remains the cross-tenant backstop; this
# constant adds the missing intra-tenant layer. Value mirrors
# ``visibility_classifier.VISIBILITY_ECOSYSTEM`` (asserted in tests).
DEFAULT_RECALL_VISIBILITY_CEILING = "ecosystem"


def _filter_memories_for_context(
    db: Session,
    memories: List[Any],
    context_visibility: Optional[str],
    final_limit: int,
    *,
    viewer_agent_id: Optional[int] = None,
    owner_exempt: bool = False,
) -> List[Any]:
    """
    Post-filter retriever output by the requesting context's visibility ceiling.

    A memory is authorized for display iff its stored
    ``agent_memories.visibility`` is broad enough for ``context_visibility``
    (read-time ``visibility_satisfies_context`` check): a public surface only
    sees public memories; an ecosystem surface sees ecosystem+public; a
    private surface sees everything. Symmetrically opposite to the write-time
    ``visibility_within_ceiling`` check.

    Unknown / missing visibility is treated as ``private`` (conservative).

    Owner exemption (``owner_exempt=True``): a memory OWNED by
    ``viewer_agent_id`` is kept regardless of the ceiling. "Owned" means the
    viewer created it (``creator_agent_id``) OR it is filed under the viewer's
    own agent namespace (``entity_type='agent'`` AND ``entity_id=viewer``) —
    the latter covers legacy rows whose ``creator_agent_id`` was never threaded
    through. The exemption is applied ONLY for the default
    (no-conversation-context) ceiling: an *explicit* conversation ceiling is a
    deliberate statement about the surface audience (e.g. a public
    conversation) and must NOT be widened even for the viewer's own private
    memories.

    Bug history:
    - This function previously used ``visibility_within_ceiling`` for
      read-side filtering, which has the comparison direction inverted
      (correct for write-time ceiling checks, wrong for read-time satisfies
      checks). Renamed from ``_apply_visibility_ceiling`` so the name reflects
      what it does and the inversion can't be reintroduced.
    - It was also invoked ONLY when a conversation access-level was passed
      (``visibility_ceiling is not None``); a recall path with no conversation
      context skipped the filter entirely and returned every visibility level
      within the tenant — an intra-tenant disclosure (audit finding V4). The
      filter is now run unconditionally with ``DEFAULT_RECALL_VISIBILITY_CEILING``
      as the fail-closed default at the call sites.
    """
    from modules.security.visibility_classifier import (
        visibility_satisfies_context,
    )

    if not memories:
        return memories

    memory_ids = [m.memory_id for m in memories]
    rows = db.execute(
        text(
            "SELECT memory_id, visibility, creator_agent_id, "
            "entity_type, entity_id FROM agent_memories "
            "WHERE memory_id = ANY(:ids)"
        ),
        {"ids": memory_ids},
    ).fetchall()
    meta_by_id = {r.memory_id: r for r in rows}

    def _viewer_owns(row) -> bool:
        if not owner_exempt or viewer_agent_id is None or row is None:
            return False
        if row.creator_agent_id == viewer_agent_id:
            return True
        # Legacy/self namespace: a memory filed under the viewer's own agent
        # namespace is the viewer's own even when creator_agent_id is NULL.
        return row.entity_type == "agent" and row.entity_id == viewer_agent_id

    def _authorized(m) -> bool:
        row = meta_by_id.get(m.memory_id)
        visibility = row.visibility if row is not None else "private"
        if visibility_satisfies_context(visibility, context_visibility):
            return True
        return _viewer_owns(row)

    filtered = [m for m in memories if _authorized(m)]
    return filtered[:final_limit]


# Backward-compat alias for any external code that imported the old name.
# Internal callers below use the new name so the corrected semantics
# are explicit at the call site.
_apply_visibility_ceiling = _filter_memories_for_context


class LaborForgeMemoryStore:
    """
    PostgreSQL-backed memory store with semantic search.
    
    Implements LangGraph BaseStore interface for multi-tenant
    long-term memory with vector similarity search.
    
    Usage:
        store = LaborForgeMemoryStore(db)
        
        # Save memory
        namespace = (ecosystem_id, "user", user_id, "preferences")
        store.put(namespace, "mem123", {"text": "User likes pizza"})
        
        # Retrieve by ID
        memory = store.get(namespace, "mem123")
        
        # Semantic search
        results = store.search(namespace, query="What food does user like?", limit=5)
    """
    
    def __init__(self, db: Session, ecosystem_id: int = 1):
        """
        Initialize memory store.

        Args:
            db: SQLAlchemy database session
            ecosystem_id: Ecosystem ID to get embedding model configuration from
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

        # Defensive check: agent_memories has row-level security enabled, and
        # only roles with BYPASSRLS (e.g. laborforge_admin) can write rows to
        # tenants outside the current RLS context. Running the store from a
        # non-admin session is fine for reads (RLS just scopes the row set);
        # writes raise PermissionError below in ``put()`` with a clear
        # actionable message. The init-time signal is purely defensive —
        # emit at DEBUG so it stays grep-able for diagnostics without
        # flooding the warning channel on read-only paths. A real write
        # attempt under the wrong role surfaces as a loud PermissionError
        # that's much easier to track down and action.
        try:
            self._current_db_user = str(db.execute(text("SELECT current_user")).scalar() or "")
        except Exception:
            self._current_db_user = ""
        self._is_admin_session = self._current_db_user in ("laborforge_admin", "postgres")
        if not self._is_admin_session:
            logger.debug(
                "[MEMORY_STORE] Initialized under non-admin DB role '%s' "
                "for ecosystem_id=%s. Reads will be RLS-scoped; any write "
                "will raise PermissionError until the caller switches to "
                "AdminSessionLocal.",
                self._current_db_user, ecosystem_id,
            )

        # Get embedding model from ecosystem settings (Model Configuration tab)
        self.embedding_model = self._get_embedding_model_from_ecosystem()
        logger.info(f"Memory store initialized for ecosystem {ecosystem_id} with embedding model: {self.embedding_model}")

        # Default dimensions (will be adjusted based on actual model if needed)
        self.embedding_dims = 1536
    
    def put(
        self,
        namespace: Tuple[int, str, int, str],
        memory_id: str,
        value: Dict[str, Any],
        **kwargs
    ) -> None:
        """
        Save or update a memory.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            memory_id: Unique memory identifier (UUID)
            value: Memory data (must contain 'text' or 'content' field)
            **kwargs: Additional metadata. Notable recognized kwargs:
                source_conversation_id, source_message_id, content_hash,
                about_entity_type, about_entity_id, is_institutional,
                conversation_id, creator_agent_id, expires_at,
                requires_verification, verification_prompt,
                first_occurred_at, occurrence_count.

                Performance-related kwargs (added 2026-05-17):
                  precomputed_embedding: Optional[List[float]] — when set,
                    skip the synchronous embedding call. Use this when the
                    caller already paid for an embedding (e.g.
                    save_agent_memory needs one for find_similar_memories
                    and reuses it here). Cuts a roughly-50%-of-call-time
                    second LLM round trip.
                  defer_embedding: bool — when True, persist the row with
                    NO embedding and skip the synchronous embed call
                    entirely. A background backfill task
                    (modules.tasks.memory_tasks.backfill_memory_embedding)
                    fills it in shortly after. Use for low-importance /
                    fast-path writes where vector-searchability can wait
                    a few seconds. Lexical retrieval still works
                    immediately via the tsvector + trigram fallbacks.
                  defer_classifier: bool — when True, skip the Phase 5
                    write classifier (duplicate/supersedes/contradicts).
                    Implied by defer_embedding=True since the classifier
                    needs a vector.

        Example:
            store.put(
                (1, "user", 123, "preferences"),
                "mem-uuid",
                {"text": "User prefers dark mode", "importance": 0.8}
            )
        """
        ecosystem_id, entity_type, entity_id, category = namespace
        start_time = time.time()

        # Performance kwargs — pop so the rest of the routine sees clean
        # value/kwargs and the dim-routing logic stays unaware of them.
        precomputed_embedding = kwargs.pop("precomputed_embedding", None)
        defer_embedding = bool(kwargs.pop("defer_embedding", False))
        defer_classifier = bool(kwargs.pop("defer_classifier", False)) or defer_embedding

        # Fail-fast if we're running under a non-admin session. Without
        # BYPASSRLS, Postgres will reject the INSERT with a cryptic
        # "new row violates row-level security policy" error AFTER we've
        # already generated the embedding (expensive). Raise a clear
        # actionable error instead so the caller knows exactly what to
        # fix (use AdminSessionLocal / AdminDatabaseTask).
        if not getattr(self, "_is_admin_session", False):
            raise PermissionError(
                f"[MEMORY_STORE] Cannot write to agent_memories under DB "
                f"role '{getattr(self, '_current_db_user', 'unknown')}'. "
                f"agent_memories is RLS-protected and requires BYPASSRLS. "
                f"The calling task must use AdminSessionLocal (or "
                f"base=AdminDatabaseTask in Celery) instead of the default "
                f"SessionLocal. Attempted write: ecosystem_id={ecosystem_id} "
                f"entity={entity_type}:{entity_id} category={category} "
                f"memory_id={memory_id}"
            )

        with LoggingContext(
            ecosystem_id=ecosystem_id,
            conversation_id=kwargs.get("source_conversation_id"),
        ):
            # Extract text content for embedding
            text = value.get("text", "") or value.get("content", "")
            if not text:
                logger.warning(f"Memory {memory_id} has no text content, skipping embedding")
                text = str(value)  # Fallback to JSON string

            # Embedding decision tree:
            #
            #   1. defer_embedding=True → skip the embed call entirely. Row
            #      is saved with NO vector; a backfill Celery task fills
            #      it in shortly after. Used for low-importance / fast-
            #      path writes where vector-searchability can wait.
            #
            #   2. precomputed_embedding provided → wrap it in the same
            #      EmbeddingResult shape and reuse. Saves the second
            #      synchronous round-trip when the caller (e.g. the
            #      save_agent_memory MCP tool) already paid for one
            #      embedding to drive the conflict check.
            #
            #   3. Default → generate fresh via unified EmbeddingService.
            #      Degraded results -> memory persisted without embedding;
            #      lexical retrieval (tsvector + trigram) still works.
            if defer_embedding:
                # Reuse the existing EmbeddingResult dataclass with the
                # degraded shape — _apply_embedding_to_row already treats
                # degraded results as "leave NULL"; the backfill task
                # (modules.tasks.memory_tasks.backfill_memory_embedding)
                # will run later and fill the column.
                from modules.services.embedding_service import EmbeddingResult
                embedding_result = EmbeddingResult(
                    degraded=True,
                    reason="deferred",
                    error_detail="deferred to backfill task for fast-path write",
                )
                embedding = None
                logger.debug(
                    "[MEMORY_STORE] Memory %s saved with deferred embedding "
                    "(fast path); backfill task will fill in the vector",
                    memory_id,
                )
            elif precomputed_embedding is not None:
                # Caller (typically save_agent_memory) already paid for one
                # embedding for the conflict check and is reusing it here.
                # Wrap it in the same EmbeddingResult shape so the rest of
                # the routine is unchanged.
                from modules.services.embedding_service import EmbeddingResult
                embedding_result = EmbeddingResult(
                    vector=precomputed_embedding,
                    dim=len(precomputed_embedding) if precomputed_embedding else None,
                    model=getattr(self, "embedding_model", "precomputed"),
                    provider="precomputed",
                    degraded=False,
                    reason=None,
                )
                embedding = precomputed_embedding
            else:
                # Surface attribution to the embedding call so the resulting
                # UnifiedCostRecord ties back to the work surface that
                # triggered the write. Priority:
                #   1. creator_agent_id — explicit caller-supplied attribution
                #   2. entity_id when entity_type == "agent" — memory ABOUT an
                #      agent is overwhelmingly written BY that agent (Phase 5
                #      classifier, MCP save_agent_memory). Defensible fallback
                #      when creator_agent_id wasn't threaded through.
                # conversation_id falls back to source_conversation_id for
                # back-compat with callers that pre-date the multi-agent
                # authoring rename.
                _memory_agent_id = kwargs.get("creator_agent_id")
                if _memory_agent_id is None and entity_type == "agent":
                    _memory_agent_id = entity_id
                _memory_conversation_id = (
                    kwargs.get("conversation_id")
                    or kwargs.get("source_conversation_id")
                )
                embedding_result = self._compute_embedding_result(
                    text,
                    agent_id=_memory_agent_id,
                    conversation_id=_memory_conversation_id,
                )
                if embedding_result.ok:
                    embedding = embedding_result.vector
                else:
                    logger.info(
                        "[MEMORY_STORE] Storing memory %s without embedding "
                        "(reason=%s, detail=%s)",
                        memory_id, embedding_result.reason, embedding_result.error_detail,
                    )
                    embedding = None

            # Check if memory exists
            existing = self.db.query(AgentMemory).filter(
                AgentMemory.memory_id == memory_id
            ).first()

            # Sanitize value dict to prevent JSON serialization errors
            # (handles objects like LiteLLM Usage that may be nested in tool call context)
            sanitized_value = _sanitize_for_json(value)

            is_update = existing is not None

            # Compute content hash if not provided
            import hashlib
            content_hash = kwargs.get("content_hash") or hashlib.sha256(text.encode()).hexdigest()

            if existing:
                # Update existing memory
                existing.content = text
                existing.content_hash = content_hash
                existing.structured_data = sanitized_value
                # Route to the right per-dim column based on the embedding
                # result's actual dim. _apply_embedding_to_row also sets
                # embedding_dim + embedding_model. When the result is
                # degraded, all three are left untouched (preserves prior
                # values if any; old code's reset-to-None was incorrect
                # for the model-swap scenario).
                self._apply_embedding_to_row(existing, embedding_result)
                existing.updated_at = datetime.now(timezone.utc)
                existing.importance_score = value.get("importance", existing.importance_score)

                # Update lifecycle fields if provided (for error re-occurrence tracking)
                if kwargs.get("occurrence_count"):
                    existing.occurrence_count = (existing.occurrence_count or 1) + 1
                if kwargs.get("expires_at"):
                    existing.expires_at = kwargs["expires_at"]
                if kwargs.get("requires_verification") is not None:
                    existing.requires_verification = kwargs["requires_verification"]
            else:
                # Create new memory. Embedding columns are set via
                # _apply_embedding_to_row after construction so dim
                # routing logic stays in one place.
                memory = AgentMemory(
                    ecosystem_id=ecosystem_id,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    memory_category=category,
                    memory_id=memory_id,
                    memory_type=value.get("memory_type", "semantic_fact"),
                    content=text,
                    content_hash=content_hash,
                    structured_data=sanitized_value,
                    importance_score=value.get("importance", 0.5),
                    source_conversation_id=kwargs.get("source_conversation_id"),
                    source_message_id=kwargs.get("source_message_id"),
                    # Attribution: who/what the memory is ABOUT
                    about_entity_type=kwargs.get("about_entity_type"),
                    about_entity_id=kwargs.get("about_entity_id"),
                    # Institutional: ecosystem-wide knowledge
                    is_institutional=kwargs.get("is_institutional", False),
                    # Conversation-scoped memory + creator provenance (multi-agent
                    # authoring initiative, Phase 0). NULL conversation_id preserves
                    # legacy cross-conversation visibility; non-NULL constrains the
                    # memory to a single conversation's collaborators.
                    conversation_id=kwargs.get("conversation_id"),
                    creator_agent_id=kwargs.get("creator_agent_id"),
                    # Memory lifecycle fields (for error/operational memories)
                    expires_at=kwargs.get("expires_at"),
                    requires_verification=kwargs.get("requires_verification", False),
                    verification_prompt=kwargs.get("verification_prompt"),
                    first_occurred_at=kwargs.get("first_occurred_at"),
                    occurrence_count=kwargs.get("occurrence_count", 1),
                )
                # Apply embedding to the right per-dim column. The
                # constructor doesn't take embedding_<dim> kwargs because
                # the routing depends on the result's actual dim; doing
                # it here keeps the dim-routing logic in one place
                # (also used by the update path above).
                self._apply_embedding_to_row(memory, embedding_result)
                self.db.add(memory)

            self.db.commit()

            # Phase 5 memory launch: write classifier. Compare to similar existing
            # memories and decide duplicate/supersedes/contradicts/independent.
            # Only semantic facts/relationships/preferences go through — episodic
            # events and working context memories are (by design) never
            # consolidated at write time.
            classifier_verdict: Optional[str] = None
            mt = value.get("memory_type") or "semantic_fact"
            # Skip the write classifier when:
            #   - embeddings are disabled / NULL (candidate search needs a
            #     pgvector cosine distance; _format_vector raises on None)
            #   - defer_classifier=True (fast-path explicit opt-out, e.g.
            #     low-importance writes where dedup-at-write isn't worth
            #     the LLM-grade compare)
            if (
                not is_update
                and embedding is not None
                and not defer_classifier
                and mt in (
                    "semantic_fact", "semantic_relationship", "semantic_preference",
                )
            ):
                try:
                    from modules.memory.write_classifier import (
                        classify_write, apply_classification,
                    )
                    from modules.cascading_config import CascadingConfigManager
                    mgr = CascadingConfigManager(self.db)
                    mem_cfg = mgr.get_memory_provider_config(ecosystem_id) or {}
                    mode = mem_cfg.get("write_classifier_mode") or "inline"
                    classification = classify_write(
                        self.db,
                        ecosystem_id=ecosystem_id,
                        new_content=text,
                        new_embedding=embedding,
                        memory_type=mt,
                        about_entity_type=kwargs.get("about_entity_type"),
                        about_entity_id=kwargs.get("about_entity_id"),
                        importance=float(value.get("importance", 0.5)),
                        mode=mode,
                        exclude_memory_id=memory_id,
                    )
                    if classification is not None:
                        result = apply_classification(
                            self.db,
                            classification=classification,
                            new_memory_id=memory_id,
                        )
                        classifier_verdict = result.get("verdict")
                except Exception as _clf_err:
                    logger.debug(
                        "Write classifier skipped (non-fatal): %s", _clf_err,
                    )

            # Auditor visibility classification + conversation->memory ceiling.
            # Runs on every new write (subject to sampling + mode config) so
            # the agent_memories.visibility column reflects an actual
            # classification decision instead of the bare "private" default
            # plus a structural backfill. The classifier can only LOWER
            # visibility; the conversation ceiling caps the maximum. Failures
            # here are non-fatal — the memory was already inserted — but they
            # are logged because a silent failure means the platform default
            # ('private') applies, which is the safe fallback.
            visibility_metadata: Optional[Dict[str, Any]] = None
            if not is_update:
                try:
                    from modules.security.visibility_classifier import (
                        resolve_visibility,
                    )
                    from modules.models import Conversation, Agent

                    conv_access_level: Optional[str] = None
                    conv_id = (
                        kwargs.get("source_conversation_id")
                        or kwargs.get("conversation_id")
                    )
                    if conv_id:
                        conv = (
                            self.db.query(Conversation)
                            .filter(Conversation.id == conv_id)
                            .first()
                        )
                        if conv is not None:
                            conv_access_level = conv.access_level

                    source_agent_slug: Optional[str] = None
                    creator_agent_id = kwargs.get("creator_agent_id")
                    if creator_agent_id:
                        creator = (
                            self.db.query(Agent)
                            .filter(Agent.id == creator_agent_id)
                            .first()
                        )
                        if creator is not None:
                            source_agent_slug = creator.slug

                    resolution = resolve_visibility(
                        self.db,
                        ecosystem_id=ecosystem_id,
                        content=text,
                        declared_visibility=value.get("visibility"),
                        conversation_access_level=conv_access_level,
                        importance=float(value.get("importance", 0.5)),
                        memory_type=mt,
                        source_agent_slug=source_agent_slug,
                    )

                    # Persist final visibility + audit trace. Using the ORM
                    # so we respect the existing transaction state and don't
                    # need to bypass SQLAlchemy's identity map (a parallel
                    # raw-SQL UPDATE would leave the in-session object stale).
                    new_row = (
                        self.db.query(AgentMemory)
                        .filter(AgentMemory.memory_id == memory_id)
                        .first()
                    )
                    if new_row is not None:
                        new_row.visibility = resolution.final
                        # Persist audit trace under structured_data.audit so the
                        # decision is auditable (no schema migration needed).
                        sd = (
                            dict(new_row.structured_data)
                            if isinstance(new_row.structured_data, dict)
                            else {}
                        )
                        sd["audit"] = resolution.to_audit_metadata()
                        new_row.structured_data = sd
                        self.db.commit()
                        visibility_metadata = resolution.to_audit_metadata()
                except Exception as _vis_err:
                    logger.debug(
                        "Visibility classifier skipped (non-fatal): %s", _vis_err,
                    )

            # Phase 3 cache invalidation: drop any conversation-level cache
            # entries that used this entity as a binding. Best-effort; Redis is
            # optional and the cache module no-ops when unavailable.
            try:
                from modules.memory.retrieval_cache import invalidate_for_entity
                invalidate_for_entity(ecosystem_id, entity_type, entity_id)
                about_et = kwargs.get("about_entity_type")
                about_eid = kwargs.get("about_entity_id")
                if about_et and about_eid and (about_et, about_eid) != (entity_type, entity_id):
                    invalidate_for_entity(ecosystem_id, about_et, about_eid)
            except Exception as _cache_err:
                logger.debug("Cache invalidation skipped (non-fatal): %s", _cache_err)

            duration_ms = int((time.time() - start_time) * 1000)
            logger.info(
                f"Memory {'updated' if is_update else 'created'}: {memory_id}",
                extra={
                    "memory_id": memory_id,
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "memory_category": category,
                    "importance": value.get("importance", 0.5),
                    "operation": "update" if is_update else "create",
                    "classifier_verdict": classifier_verdict,
                    "visibility": (visibility_metadata or {}).get("final_visibility"),
                    "visibility_lowered": bool(
                        (visibility_metadata or {}).get("ceiling_applied")
                    ),
                    "auditor_stage": (
                        (visibility_metadata or {}).get("classifier", {}) or {}
                    ).get("stage"),
                    "duration_ms": duration_ms,
                    "category": "memory",
                }
            )
    
    def get(
        self,
        namespace: Tuple[int, str, int, str],
        memory_id: str
    ) -> Optional[Dict[str, Any]]:
        """
        Retrieve a specific memory by ID.
        
        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            memory_id: Memory identifier
        
        Returns:
            Memory dict with id, text, data, created_at, importance
            None if not found
        """
        ecosystem_id, entity_type, entity_id, category = namespace
        
        memory = self.db.query(AgentMemory).filter(
            and_(
                AgentMemory.ecosystem_id == ecosystem_id,
                AgentMemory.entity_type == entity_type,
                AgentMemory.entity_id == entity_id,
                AgentMemory.memory_category == category,
                AgentMemory.memory_id == memory_id
            )
        ).first()
        
        if not memory:
            return None
        
        # Update access tracking
        memory.accessed_count += 1
        memory.last_accessed_at = datetime.now(timezone.utc)
        self.db.commit()
        
        return self._format_memory(memory)
    
    def search(
        self,
        namespace: Tuple[int, str, int, str],
        query: str,
        limit: int = 5,
        filter: Optional[Dict] = None,
        cross_category: bool = False,
        as_of: Optional[datetime] = None,
        agent_override: Optional[Dict[str, Any]] = None,
        conversation_id: Optional[int] = None,
        creator_agent_id: Optional[int] = None,
        conversation_access_level: Optional[str] = None,
        viewer_agent_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Hybrid retrieval, legacy dict-list shape. Thin wrapper over
        :meth:`_run_search`; callers that need the degraded/mode metadata
        (e.g. recall_agent_memory) should use :meth:`search_with_diagnostics`.
        """
        result = self._run_search(
            namespace,
            query,
            limit=limit,
            filter=filter,
            cross_category=cross_category,
            as_of=as_of,
            agent_override=agent_override,
            conversation_id=conversation_id,
            creator_agent_id=creator_agent_id,
            conversation_access_level=conversation_access_level,
            viewer_agent_id=viewer_agent_id,
        )
        return [m.to_dict() for m in result.memories]

    def search_with_diagnostics(
        self,
        namespace: Tuple[int, str, int, str],
        query: str,
        limit: int = 5,
        cross_category: bool = False,
        viewer_agent_id: Optional[int] = None,
    ) -> "RetrievalResult":
        """Same retrieval as :meth:`search` but returns the full
        ``RetrievalResult`` — including ``degraded`` / ``degradation_reason``
        / ``mode`` — so the caller can distinguish "no semantic match" from
        "the query embedding failed and recall silently fell back to
        lexical-only". Mirrors the RAG ``SearchResponse.degraded`` honesty
        pattern (PR #741). The recall MCP tools surface this as
        ``status="degraded"`` instead of a misleading empty success.
        """
        return self._run_search(
            namespace,
            query,
            limit=limit,
            cross_category=cross_category,
            viewer_agent_id=viewer_agent_id,
        )

    def _run_search(
        self,
        namespace: Tuple[int, str, int, str],
        query: str,
        limit: int = 5,
        filter: Optional[Dict] = None,
        cross_category: bool = False,
        as_of: Optional[datetime] = None,
        agent_override: Optional[Dict[str, Any]] = None,
        conversation_id: Optional[int] = None,
        creator_agent_id: Optional[int] = None,
        conversation_access_level: Optional[str] = None,
        viewer_agent_id: Optional[int] = None,
    ) -> "RetrievalResult":
        """
        Hybrid retrieval for memories (dense + lexical + optional rerank).

        Thin wrapper over `HybridRetriever` (modules/memory/retrieval.py). Returns
        the legacy dict shape so existing callers keep working; use the retriever
        directly for access to per-stage scores and temporal/reranker observability.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            query: Natural language query
            limit: Maximum results to return
            filter: Reserved for future use (pass via HybridRetriever directly)
            cross_category: If True, search across ALL categories for this entity
            as_of: Optional timestamp for point-in-time temporal queries
            agent_override: Optional agent manifest memory.* block for per-agent
                reranker override
            conversation_id: Restrict to memories scoped to this conversation
                (multi-agent authoring initiative, Phase 0). When set, only matches
                memories whose `conversation_id` column equals this value — i.e.,
                breadcrumbs collaborators left within the same conversation.
                Pass None to retrieve cross-conversation memories.
            creator_agent_id: Restrict to memories written by a specific agent.
            conversation_access_level: When set, enforces a visibility ceiling on
                the returned memories. A conversation with access_level='public'
                only sees memories with visibility='public'; an 'authenticated'
                or 'ecosystem' conversation sees up to 'ecosystem'; private and
                participants conversations see all. This is enforced post-retrieval
                so the ceiling cannot be silently bypassed by retriever changes.

        Returns:
            List of memory dicts sorted by final score descending.
        """
        ecosystem_id, entity_type, entity_id, category = namespace
        from modules.security.visibility_classifier import (
            compute_visibility_ceiling,
        )
        # Visibility enforcement is fail-closed and unconditional (audit
        # finding V4): when a conversation access-level is supplied we derive
        # its ceiling; when it's absent we fall back to the safe default
        # ceiling rather than skipping the filter. ``has_context`` distinguishes
        # the two so the owner exemption (self-recall of one's own private
        # memories) applies ONLY to the default ceiling, never widening an
        # explicit conversation ceiling.
        has_context = bool(conversation_access_level)
        visibility_ceiling = (
            compute_visibility_ceiling(conversation_access_level)
            if has_context
            else DEFAULT_RECALL_VISIBILITY_CEILING
        )
        # Over-fetch so the caller still gets close to ``limit`` after the
        # filter trims. Bounded at 3x.
        effective_limit = min(limit * 3, 100)
        # The recalling agent: explicit override wins; otherwise a recall over
        # an agent's own namespace ("agent", agent_id) identifies the viewer.
        effective_viewer_id = viewer_agent_id
        if effective_viewer_id is None and entity_type == "agent":
            effective_viewer_id = entity_id

        from modules.memory.retrieval import HybridRetriever, record_retrieval_metric

        with LoggingContext(ecosystem_id=ecosystem_id):
            retriever = HybridRetriever(
                db=self.db,
                ecosystem_id=ecosystem_id,
                embedder=self._get_embedding,
                agent_override=agent_override,
            )

            search_filters: Dict[str, Any] = {
                "entity_type": entity_type,
                "entity_id": entity_id,
            }
            if not cross_category:
                search_filters["memory_category"] = category
            if conversation_id is not None:
                search_filters["conversation_id"] = conversation_id
            if creator_agent_id is not None:
                search_filters["creator_agent_id"] = creator_agent_id

            result = retriever.retrieve(
                query=query,
                filters=search_filters,
                limit=effective_limit,
                as_of=as_of,
            )

            if result.memories:
                result.memories = _filter_memories_for_context(
                    self.db,
                    result.memories,
                    visibility_ceiling,
                    limit,
                    viewer_agent_id=effective_viewer_id,
                    owner_exempt=not has_context,
                )

            # In-memory metric buffer — kept for backward compatibility with any
            # callers still reading `get_retrieval_metrics()`. The durable table
            # (retrieval_metrics) is the source of truth for dashboards + alerts.
            record_retrieval_metrics(
                ecosystem_id=ecosystem_id,
                search_type="primary",
                results_count=len(result.memories),
                top_similarity=float(result.top_similarity or 0.0),
                duration_ms=result.duration_ms,
                entity_type=entity_type,
                hit_rate_threshold=_resolve_hit_rate_threshold(self.db, ecosystem_id),
            )
            record_retrieval_metric(
                self.db,
                ecosystem_id=ecosystem_id,
                search_type="primary",
                result=result,
                entity_type=entity_type,
                entity_id=entity_id,
            )

            logger.info(
                f"Memory search completed: {len(result.memories)} results",
                extra={
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "memory_category": category if not cross_category else "all",
                    "cross_category": cross_category,
                    "candidates_scanned": result.candidates_scanned,
                    "results_returned": len(result.memories),
                    "top_similarity": round(result.top_similarity or 0.0, 3),
                    "rerank_uplift": result.rerank_uplift,
                    "reranker_used": result.reranker_used,
                    "mode": result.mode,
                    "degraded": result.degraded,
                    "duration_ms": result.duration_ms,
                    "category": "memory",
                },
            )
            return result

    def search_about_entity(
        self,
        ecosystem_id: int,
        about_entity_type: str,
        about_entity_id: int,
        query: str,
        limit: int = 5,
        as_of: Optional[datetime] = None,
        agent_override: Optional[Dict[str, Any]] = None,
        conversation_id: Optional[int] = None,
        creator_agent_id: Optional[int] = None,
        conversation_access_level: Optional[str] = None,
        viewer_agent_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Hybrid about-entity retrieval, legacy dict-list shape. Thin
        wrapper over :meth:`_run_search_about_entity`; callers that need the
        degraded/mode metadata (e.g. recall_about_entity) should use
        :meth:`search_about_entity_with_diagnostics`.
        """
        return [
            m.to_dict()
            for m in self._run_search_about_entity(
                ecosystem_id=ecosystem_id,
                about_entity_type=about_entity_type,
                about_entity_id=about_entity_id,
                query=query,
                limit=limit,
                as_of=as_of,
                agent_override=agent_override,
                conversation_id=conversation_id,
                creator_agent_id=creator_agent_id,
                conversation_access_level=conversation_access_level,
                viewer_agent_id=viewer_agent_id,
            ).memories
        ]

    def search_about_entity_with_diagnostics(
        self,
        ecosystem_id: int,
        about_entity_type: str,
        about_entity_id: int,
        query: str,
        limit: int = 5,
        viewer_agent_id: Optional[int] = None,
    ) -> "RetrievalResult":
        """Same about-entity retrieval as :meth:`search_about_entity` but
        returns the full ``RetrievalResult`` — including ``degraded`` /
        ``degradation_reason`` / ``mode`` — so the caller can tell "no memory
        about this entity" from "the query embedding failed and recall
        silently fell back to lexical-only". Mirrors
        :meth:`search_with_diagnostics` and the RAG ``SearchResponse.degraded``
        honesty pattern (PR #741); recall_about_entity surfaces this as
        ``status="degraded"`` instead of a misleading empty success.

        ``viewer_agent_id`` is the recalling agent; it exempts the viewer's own
        memories from the fail-closed default visibility ceiling so a private
        memory is still returned to its creator (audit finding V4).
        """
        return self._run_search_about_entity(
            ecosystem_id=ecosystem_id,
            about_entity_type=about_entity_type,
            about_entity_id=about_entity_id,
            query=query,
            limit=limit,
            viewer_agent_id=viewer_agent_id,
        )

    def _run_search_about_entity(
        self,
        ecosystem_id: int,
        about_entity_type: str,
        about_entity_id: int,
        query: str,
        limit: int = 5,
        as_of: Optional[datetime] = None,
        agent_override: Optional[Dict[str, Any]] = None,
        conversation_id: Optional[int] = None,
        creator_agent_id: Optional[int] = None,
        conversation_access_level: Optional[str] = None,
        viewer_agent_id: Optional[int] = None,
    ) -> "RetrievalResult":
        """
        Search for memories ABOUT a specific entity, regardless of who created them.

        Uses the hybrid retrieval pipeline — same as `search()` — but pins the
        filters to about_entity_* so any agent in the ecosystem can look up what
        is known about a shared subject.

        Args:
            ecosystem_id: Ecosystem to search within
            about_entity_type: Entity type the memory is about ("user", "agent", etc.)
            about_entity_id: Entity ID the memory is about
            query: Natural language search query
            limit: Maximum results to return
            as_of: Optional timestamp for point-in-time queries
            agent_override: Optional agent manifest memory.* override

        Returns:
            List of memory dicts sorted by final score descending.
        """
        from modules.memory.retrieval import HybridRetriever, record_retrieval_metric
        from modules.security.visibility_classifier import (
            compute_visibility_ceiling,
        )
        # Fail-closed visibility enforcement (audit finding V4). About-entity
        # recall crosses creators by design ("what has ANY agent learned about
        # X"), so an absent conversation context must NOT expose other agents'
        # ``private`` memories — default to the safe ceiling and exempt only the
        # viewer's own rows. (This supersedes the narrower interim fix in
        # 5f42d1ac5 which defaulted to ECOSYSTEM only when creator_agent_id was
        # None; the viewer-exemption keeps the agent's own private rows while
        # still withholding other agents'.)
        has_context = bool(conversation_access_level)
        visibility_ceiling = (
            compute_visibility_ceiling(conversation_access_level)
            if has_context
            else DEFAULT_RECALL_VISIBILITY_CEILING
        )
        effective_limit = min(limit * 3, 100)

        with LoggingContext(ecosystem_id=ecosystem_id):
            retriever = HybridRetriever(
                db=self.db,
                ecosystem_id=ecosystem_id,
                embedder=self._get_embedding,
                agent_override=agent_override,
            )
            about_filters: Dict[str, Any] = {
                "about_entity_type": about_entity_type,
                "about_entity_id": about_entity_id,
            }
            if conversation_id is not None:
                about_filters["conversation_id"] = conversation_id
            if creator_agent_id is not None:
                about_filters["creator_agent_id"] = creator_agent_id

            result = retriever.retrieve(
                query=query,
                filters=about_filters,
                limit=effective_limit,
                as_of=as_of,
            )

            if result.memories:
                result.memories = _filter_memories_for_context(
                    self.db,
                    result.memories,
                    visibility_ceiling,
                    limit,
                    viewer_agent_id=viewer_agent_id,
                    owner_exempt=not has_context,
                )

            record_retrieval_metrics(
                ecosystem_id=ecosystem_id,
                search_type="about_entity",
                results_count=len(result.memories),
                top_similarity=float(result.top_similarity or 0.0),
                duration_ms=result.duration_ms,
                entity_type=about_entity_type,
                hit_rate_threshold=_resolve_hit_rate_threshold(self.db, ecosystem_id),
            )
            record_retrieval_metric(
                self.db,
                ecosystem_id=ecosystem_id,
                search_type="about_entity",
                result=result,
                entity_type=about_entity_type,
                entity_id=about_entity_id,
            )

            logger.info(
                f"About-entity memory search completed: {len(result.memories)} results",
                extra={
                    "about_entity_type": about_entity_type,
                    "about_entity_id": about_entity_id,
                    "candidates_scanned": result.candidates_scanned,
                    "results_returned": len(result.memories),
                    "top_similarity": round(result.top_similarity or 0.0, 3),
                    "rerank_uplift": result.rerank_uplift,
                    "reranker_used": result.reranker_used,
                    "mode": result.mode,
                    "degraded": result.degraded,
                    "duration_ms": result.duration_ms,
                    "category": "memory",
                },
            )
            return result

    def search_institutional(
        self,
        ecosystem_id: int,
        query: str,
        limit: int = 5,
        as_of: Optional[datetime] = None,
        agent_override: Optional[Dict[str, Any]] = None,
        creator_agent_id: Optional[int] = None,
        conversation_access_level: Optional[str] = None,
        viewer_agent_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Hybrid institutional retrieval, legacy dict-list shape. Thin
        wrapper over :meth:`_run_search_institutional`; callers that need the
        degraded/mode metadata (e.g. recall_institutional) should use
        :meth:`search_institutional_with_diagnostics`.
        """
        return [
            m.to_dict()
            for m in self._run_search_institutional(
                ecosystem_id=ecosystem_id,
                query=query,
                limit=limit,
                as_of=as_of,
                agent_override=agent_override,
                creator_agent_id=creator_agent_id,
                conversation_access_level=conversation_access_level,
                viewer_agent_id=viewer_agent_id,
            ).memories
        ]

    def search_institutional_with_diagnostics(
        self,
        ecosystem_id: int,
        query: str,
        limit: int = 5,
        viewer_agent_id: Optional[int] = None,
    ) -> "RetrievalResult":
        """Same institutional retrieval as :meth:`search_institutional` but
        returns the full ``RetrievalResult`` — including ``degraded`` /
        ``degradation_reason`` / ``mode`` — so the caller can tell "no
        institutional knowledge matches" from "the query embedding failed and
        recall silently fell back to lexical-only". Mirrors
        :meth:`search_with_diagnostics` and the RAG ``SearchResponse.degraded``
        honesty pattern (PR #741); recall_institutional surfaces this as
        ``status="degraded"`` instead of a misleading empty success.

        ``viewer_agent_id`` is the recalling agent; it exempts the viewer's own
        memories from the fail-closed default visibility ceiling (audit
        finding V4).
        """
        return self._run_search_institutional(
            ecosystem_id=ecosystem_id,
            query=query,
            limit=limit,
            viewer_agent_id=viewer_agent_id,
        )

    def _run_search_institutional(
        self,
        ecosystem_id: int,
        query: str,
        limit: int = 5,
        as_of: Optional[datetime] = None,
        agent_override: Optional[Dict[str, Any]] = None,
        creator_agent_id: Optional[int] = None,
        conversation_access_level: Optional[str] = None,
        viewer_agent_id: Optional[int] = None,
    ) -> "RetrievalResult":
        """
        Search ecosystem-wide "institutional" knowledge (is_institutional=True).

        Same hybrid pipeline as `search()`, filtered to ecosystem-wide memories.
        Used for shared/organizational facts any agent should be able to retrieve.

        Args:
            ecosystem_id: Ecosystem to search within
            query: Natural language search query
            limit: Maximum results to return
            as_of: Optional timestamp for point-in-time queries
            agent_override: Optional agent manifest memory.* override
            creator_agent_id: Optional filter for memories written by a
                specific agent (institutional memories cross owners but
                still carry a creator).

        Returns:
            List of memory dicts sorted by final score descending.

        Note:
            `conversation_id` is intentionally NOT a parameter here —
            institutional memories are by definition cross-conversation.
        """
        from modules.memory.retrieval import HybridRetriever, record_retrieval_metric
        from modules.security.visibility_classifier import (
            compute_visibility_ceiling,
        )
        # Fail-closed visibility enforcement (audit finding V4). Institutional
        # recall is ecosystem-wide and creator-crossing, so an absent
        # conversation context must not expose a ``private`` institutional row
        # to a non-owner — default to the safe ceiling, exempt only the viewer.
        # (Supersedes the narrower interim fix in 5f42d1ac5.)
        has_context = bool(conversation_access_level)
        visibility_ceiling = (
            compute_visibility_ceiling(conversation_access_level)
            if has_context
            else DEFAULT_RECALL_VISIBILITY_CEILING
        )
        effective_limit = min(limit * 3, 100)

        with LoggingContext(ecosystem_id=ecosystem_id):
            retriever = HybridRetriever(
                db=self.db,
                ecosystem_id=ecosystem_id,
                embedder=self._get_embedding,
                agent_override=agent_override,
            )
            inst_filters: Dict[str, Any] = {"is_institutional": True}
            if creator_agent_id is not None:
                inst_filters["creator_agent_id"] = creator_agent_id
            result = retriever.retrieve(
                query=query,
                filters=inst_filters,
                limit=effective_limit,
                as_of=as_of,
            )

            if result.memories:
                result.memories = _filter_memories_for_context(
                    self.db,
                    result.memories,
                    visibility_ceiling,
                    limit,
                    viewer_agent_id=viewer_agent_id,
                    owner_exempt=not has_context,
                )

            record_retrieval_metrics(
                ecosystem_id=ecosystem_id,
                search_type="institutional",
                results_count=len(result.memories),
                top_similarity=float(result.top_similarity or 0.0),
                duration_ms=result.duration_ms,
                entity_type="ecosystem",
                hit_rate_threshold=_resolve_hit_rate_threshold(self.db, ecosystem_id),
            )
            record_retrieval_metric(
                self.db,
                ecosystem_id=ecosystem_id,
                search_type="institutional",
                result=result,
                entity_type="ecosystem",
            )

            logger.info(
                f"Institutional memory search completed: {len(result.memories)} results",
                extra={
                    "candidates_scanned": result.candidates_scanned,
                    "results_returned": len(result.memories),
                    "top_similarity": round(result.top_similarity or 0.0, 3),
                    "rerank_uplift": result.rerank_uplift,
                    "reranker_used": result.reranker_used,
                    "mode": result.mode,
                    "degraded": result.degraded,
                    "duration_ms": result.duration_ms,
                    "category": "memory",
                },
            )
            return result

    def list(
        self,
        namespace: Tuple[int, str, int, str],
        limit: int = 100
    ) -> List[Dict[str, Any]]:
        """
        List all memories in a namespace (no search, just retrieval).
        
        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            limit: Maximum results
        
        Returns:
            List of memory dicts ordered by creation date (newest first)
        """
        ecosystem_id, entity_type, entity_id, category = namespace
        
        memories = self.db.query(AgentMemory).filter(
            and_(
                AgentMemory.ecosystem_id == ecosystem_id,
                AgentMemory.entity_type == entity_type,
                AgentMemory.entity_id == entity_id,
                AgentMemory.memory_category == category
            )
        ).order_by(AgentMemory.created_at.desc()).limit(limit).all()
        
        return [self._format_memory(m) for m in memories]
    
    def delete(
        self,
        namespace: Tuple[int, str, int, str],
        memory_id: str
    ) -> bool:
        """
        Delete a specific memory.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            memory_id: Memory identifier

        Returns:
            True if deleted, False if not found
        """
        ecosystem_id, entity_type, entity_id, category = namespace

        with LoggingContext(ecosystem_id=ecosystem_id):
            memory = self.db.query(AgentMemory).filter(
                and_(
                    AgentMemory.ecosystem_id == ecosystem_id,
                    AgentMemory.entity_type == entity_type,
                    AgentMemory.entity_id == entity_id,
                    AgentMemory.memory_category == category,
                    AgentMemory.memory_id == memory_id
                )
            ).first()

            if not memory:
                return False

            self.db.delete(memory)
            self.db.commit()

            logger.info(
                f"Memory deleted: {memory_id}",
                extra={
                    "memory_id": memory_id,
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "memory_category": category,
                    "operation": "delete",
                    "category": "memory",
                }
            )
            return True
    
    def find_similar_memories(
        self,
        namespace: Tuple[int, str, int, str],
        content: str,
        similarity_threshold: Optional[float] = None,
        limit_days: Optional[int] = None,
        max_results: Optional[int] = None,
        precomputed_embedding: Optional[List[float]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Find semantically similar memories in the namespace.

        Optimized for deduplication: only checks recent memories (last N days)
        to keep performance acceptable.

        Defaults come from cascading_config (`agent_memory.limits.*`) so an
        operator can tune them per ecosystem without code changes. Caller-
        supplied overrides win. The fallback values when cascading_config
        is unavailable mirror the previous hardcoded signature defaults
        (0.85 / 30 / 50) and the cascading_config defaults — three sites
        kept aligned by `tests/unit/test_default_drift.py`.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            content: Text content to find similarities for
            similarity_threshold: Minimum similarity score (0.0-1.0). When
                None, resolved from `agent_memory.limits.similarity_threshold`.
            limit_days: Only check memories from last N days. When None,
                resolved from `agent_memory.limits.similar_search_days_window`.
            max_results: Maximum number of memories to check. When None,
                resolved from `agent_memory.limits.similar_search_max_results`.

        Returns:
            List of similar memories with similarity scores, sorted by score (highest first)
        """
        from modules.runtime_tuning import resolve_path

        ecosystem_id, entity_type, entity_id, category = namespace

        if similarity_threshold is None:
            _v = resolve_path(
                "agent_memory", "limits.similarity_threshold", ecosystem_id, self.db, 0.85
            )
            similarity_threshold = (
                float(_v)
                if isinstance(_v, (int, float)) and not isinstance(_v, bool) and 0.0 < float(_v) <= 1.0
                else 0.85
            )
        if limit_days is None:
            _v = resolve_path(
                "agent_memory", "limits.similar_search_days_window", ecosystem_id, self.db, 30
            )
            limit_days = int(_v) if isinstance(_v, int) and not isinstance(_v, bool) and _v > 0 else 30
        if max_results is None:
            _v = resolve_path(
                "agent_memory", "limits.similar_search_max_results", ecosystem_id, self.db, 50
            )
            max_results = int(_v) if isinstance(_v, int) and not isinstance(_v, bool) and _v > 0 else 50

        # Embed the new content for cosine comparison. The
        # precomputed_embedding kwarg is reserved for future
        # single-embedding-per-write optimisations on the
        # save_agent_memory hot path (the conflict check and the
        # storage embed currently re-do the same work). Today: still
        # generate fresh — preserving identical behaviour for callers
        # that don't (yet) pass this kwarg.
        if precomputed_embedding is not None and precomputed_embedding:
            content_embedding = precomputed_embedding
        else:
            content_embedding = self._get_embedding(content)
        cutoff_date = datetime.now(timezone.utc) - timedelta(days=limit_days)

        # SQL-native cosine via pgvector — index-backed, no Python loop.
        # The HNSW index can't be used when the WHERE narrows via an index on a
        # different column (created_at, etc.), so we keep the candidate window
        # tight (max_results) to keep this cheap.
        #
        # Per-dim routing: pick the column matching the query embedding's
        # dim. The embedding_dim filter lets the planner use
        # ix_agent_memories_embedding_dim to prune wrong-dim rows fast.
        # See modules/memory/embedding_columns.py for the dim→column mapping.
        from modules.providers.memory.vector_index.pgvector_hnsw import _format_vector
        from modules.memory.embedding_columns import column_for_vector
        emb_col = column_for_vector(content_embedding)
        emb_dim = len(content_embedding)
        sql = text(f"""
            SELECT
                memory_id,
                content,
                structured_data,
                importance_score,
                created_at,
                1.0 - ({emb_col} <=> (:qvec)::vector) AS similarity
            FROM agent_memories
            WHERE ecosystem_id = :ecosystem_id
                AND entity_type = :entity_type
                AND entity_id = :entity_id
                AND memory_category = :category
                AND created_at >= :cutoff_date
                AND embedding_dim = :emb_dim
                AND {emb_col} IS NOT NULL
            ORDER BY {emb_col} <=> (:qvec)::vector
            LIMIT :max_results
        """)
        rows = self.db.execute(sql, {
            "ecosystem_id": ecosystem_id,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "category": category,
            "cutoff_date": cutoff_date,
            "max_results": int(max_results),
            "emb_dim": emb_dim,
            "qvec": _format_vector(content_embedding),
        }).fetchall()

        similar_memories: List[Dict[str, Any]] = []
        for row in rows:
            sim = float(row.similarity)
            if sim < similarity_threshold:
                continue
            similar_memories.append({
                "memory_id": row.memory_id,
                "content": row.content,
                "similarity": sim,
                "importance": row.importance_score,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "structured_data": row.structured_data,
            })
        return similar_memories
    
    def prune_low_importance(
        self,
        namespace: Tuple[int, str, int, str],
        importance_threshold: float = 0.3,
        age_days: int = 180
    ) -> int:
        """
        Remove old, low-importance memories to prevent bloat.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            importance_threshold: Delete memories below this score
            age_days: Only delete memories older than this

        Returns:
            Number of memories deleted
        """
        ecosystem_id, entity_type, entity_id, category = namespace

        with LoggingContext(ecosystem_id=ecosystem_id):
            cutoff_date = datetime.now(timezone.utc) - timedelta(days=age_days)

            deleted = self.db.query(AgentMemory).filter(
                and_(
                    AgentMemory.ecosystem_id == ecosystem_id,
                    AgentMemory.entity_type == entity_type,
                    AgentMemory.entity_id == entity_id,
                    AgentMemory.memory_category == category,
                    AgentMemory.importance_score < importance_threshold,
                    AgentMemory.created_at < cutoff_date
                )
            ).delete()

            self.db.commit()

            if deleted > 0:
                logger.info(
                    f"Memory pruning completed: {deleted} memories removed",
                    extra={
                        "entity_type": entity_type,
                        "entity_id": entity_id,
                        "memory_category": category,
                        "memories_pruned": deleted,
                        "importance_threshold": importance_threshold,
                        "age_days": age_days,
                        "operation": "prune",
                        "category": "memory",
                    }
                )

            return deleted
    
    def _get_embedding_model_from_ecosystem(self) -> str:
        """
        Get the default embedding model from ecosystem settings.

        Returns:
            Embedding model string (e.g., "ollama:bge-m3:latest" or "openai:text-embedding-3-small")
        """
        from modules.models import Ecosystem

        try:
            # Try to get from current ecosystem's settings JSON
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
            if ecosystem and ecosystem.settings:
                # Check capability_models first (new format)
                if isinstance(ecosystem.settings, dict):
                    capability_models = ecosystem.settings.get('capability_models', {})
                    embedding_model = capability_models.get('embedding')
                    if embedding_model and embedding_model != "disabled:none":
                        return embedding_model

            # Fallback to admin ecosystem
            if self.ecosystem_id != ADMIN_ECOSYSTEM_ID:
                admin_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
                if admin_ecosystem and admin_ecosystem.settings:
                    if isinstance(admin_ecosystem.settings, dict):
                        capability_models = admin_ecosystem.settings.get('capability_models', {})
                        embedding_model = capability_models.get('embedding')
                        if embedding_model and embedding_model != "disabled:none":
                            logger.info(f"Using admin ecosystem embedding model for ecosystem {self.ecosystem_id}")
                            return embedding_model

            # Last resort: every configured slot is disabled (or unset).
            # Returning "disabled:none" instead of the previous hardcoded
            # "ollama:bge-m3" — that hardcoded fallback ignored explicit
            # operator intent (capability_models.embedding="disabled:none")
            # and caused the system to keep hitting Ollama's /api/embeddings
            # endpoint with a model the operator never wanted, even when
            # local-models mode had explicitly disabled embeddings.
            logger.info(f"No embedding model configured for ecosystem {self.ecosystem_id}; embeddings disabled")
            return "disabled:none"

        except Exception as e:
            logger.error(f"Error getting embedding model from ecosystem: {e}")
            try:
                self.db.rollback()
            except Exception:
                pass
            return "disabled:none"
    
    # Dims provisioned in the agent_memories schema (see
    # alembic/versions/e7d4c1a8b2f3_embedding_per_dim_columns.py). Adding
    # a new dim requires both an alembic migration AND adding the dim
    # here so the persistence path routes to the right column.
    _SUPPORTED_EMBEDDING_DIMS: tuple = (1536, 1024)

    def _compute_embedding_result(
        self,
        text: str,
        *,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> "EmbeddingResult":
        """
        Generate an embedding for ``text`` via the unified EmbeddingService.

        Returns an ``EmbeddingResult`` rather than raising; callers check
        ``result.ok`` and route the persistence + write-classifier path
        accordingly (degraded result -> save the memory row but skip
        embedding-related columns; lexical retrieval still works via the
        tsvector index).

        ``agent_id`` / ``conversation_id`` flow through to the embedding
        service so the resulting UnifiedCostRecord carries primary
        attribution. Without them, the row lands with
        ``primary_attribution_present=False`` even though the embedding's
        ``operation="memory_save"`` tag is set — exactly the gap that
        tripped ``cost.attribution_quality`` on 143 rows in the May 2026
        audit.

        The previous implementation built a LiteLLMUnifiedProvider inline,
        called ``embeddings()``, then hard-validated the dim against the
        legacy ``MEMORY_EMBEDDING_DIM=1536`` constant — non-1536 models
        (bge-m3, Voyage, Cohere) raised at write time even when the
        operator had explicitly configured them. The new path delegates
        model resolution + degradation handling to EmbeddingService and
        accepts whatever dim comes back (provided we have a column for
        it).
        """
        from modules.services.embedding_service import (
            EmbeddingService,
            EmbeddingResult,
        )

        return EmbeddingService(self.db).embed(
            text,
            ecosystem_id=self.ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            operation="memory_save",
        )

    def _apply_embedding_to_row(
        self,
        row,
        result: "EmbeddingResult",
    ) -> None:
        """
        Set the right per-dim embedding column on a memory row.

        Per-dim routing: ``embedding_1536`` for 1536-dim vectors,
        ``embedding_1024`` for 1024-dim, etc. ``embedding_dim`` is set
        so retrieval queries can filter cheaply; ``embedding_model``
        records provenance for cost analysis and future re-embedding.

        When the result is degraded OR the dim isn't provisioned in the
        schema, the memory is saved without an embedding (lexical-only
        retrieval still works). The "unsupported dim" log is loud and
        names the migration that would add support — easier to discover
        than a silent NULL.
        """
        if not result.ok or result.vector is None:
            # Degraded — leave embedding columns NULL. Caller decides
            # whether to surface this up (recall/RAG should).
            return

        if result.dim == 1536:
            row.embedding_1536 = result.vector
        elif result.dim == 1024:
            row.embedding_1024 = result.vector
        else:
            logger.warning(
                "[MEMORY_STORE] Embedding model %s returned dim %d which is "
                "not provisioned in agent_memories (have %s). Memory %s saved "
                "without embedding. Add a vector(%d) column + HNSW index via "
                "alembic migration to support this dim, then update "
                "LaborForgeMemoryStore._SUPPORTED_EMBEDDING_DIMS.",
                result.model, result.dim,
                self._SUPPORTED_EMBEDDING_DIMS,
                getattr(row, "memory_id", "<unknown>"),
                result.dim,
            )
            return

        row.embedding_dim = result.dim
        row.embedding_model = result.model

    def compute_embedding(self, text: str) -> Optional[List[float]]:
        """Public single-call embedding helper for callers that intend to
        reuse the vector across multiple operations in the same request.

        Wraps ``_compute_embedding_result`` and returns just the vector
        (or None when degraded — disabled provider, call failure,
        unconfigured model, etc.). Designed for the
        ``save_agent_memory`` hot path: compute one embedding here, pass
        it via ``precomputed_embedding=`` to both
        ``find_similar_memories`` and ``put`` to avoid paying twice for
        the same content.

        Callers that need the full degradation context
        (``reason``/``error_detail``/etc.) should use
        ``_compute_embedding_result`` instead — this wrapper intentionally
        flattens it down to ``Optional[List[float]]`` for the common case.

        Args:
            text: The content to embed. Empty/whitespace returns None.

        Returns:
            The embedding vector (length depends on the ecosystem's
            configured embedding model — typically 1024 or 1536), or
            None when the service is degraded.
        """
        if not text or not text.strip():
            return None
        result = self._compute_embedding_result(text)
        if result.ok and result.vector:
            return list(result.vector)
        return None

    def _get_embedding(self, text: str) -> List[float]:
        """
        Generate embedding for text — legacy compat wrapper.

        Returns the vector directly (List[float]) for the small number
        of callers that need just the vector (write classifier candidate
        search, find_similar_memories cosine cmp). New code should use
        ``_compute_embedding_result`` and check ``result.ok``.

        Raises EmbeddingUnavailableError (a RuntimeError subclass) when the
        embedding can't be produced — matches the old contract that the
        put() path's try/except is built around, while carrying the
        structured ``reason``/``error_detail`` so the hybrid retriever can
        tell an administratively-disabled pipeline (lexical-only by design)
        from a genuine outage (degraded — surface it). See
        EmbeddingUnavailableError for why the inheritance is preserved.
        """
        result = self._compute_embedding_result(text)
        if result.ok:
            return result.vector
        from modules.services.embedding_service import EmbeddingUnavailableError
        raise EmbeddingUnavailableError(
            reason=result.reason,
            error_detail=result.error_detail,
        )
    
    def _cosine_similarity(self, vec1: List[float], vec2: List[float]) -> float:
        """
        Compute cosine similarity between two vectors.
        
        Args:
            vec1: First vector
            vec2: Second vector
        
        Returns:
            Similarity score (0.0 to 1.0, higher = more similar)
        """
        if len(vec1) != len(vec2):
            return 0.0
        
        dot_product = sum(a * b for a, b in zip(vec1, vec2))
        magnitude1 = sum(a * a for a in vec1) ** 0.5
        magnitude2 = sum(b * b for b in vec2) ** 0.5
        
        if magnitude1 == 0 or magnitude2 == 0:
            return 0.0
        
        return dot_product / (magnitude1 * magnitude2)
    
    def _format_memory(self, memory: AgentMemory) -> Dict[str, Any]:
        """
        Format AgentMemory model as dict for return.
        
        Args:
            memory: AgentMemory model instance
        
        Returns:
            Formatted memory dict
        """
        return {
            "id": memory.memory_id,
            "text": memory.content,
            "data": memory.structured_data,
            "importance": memory.importance_score,
            "created_at": memory.created_at.isoformat(),
            "updated_at": memory.updated_at.isoformat() if memory.updated_at else None,
            "accessed_count": memory.accessed_count,
            "last_accessed_at": memory.last_accessed_at.isoformat() if memory.last_accessed_at else None,
            "source_conversation_id": memory.source_conversation_id,
            "source_message_id": memory.source_message_id
        }


# Global memory store instance (singleton pattern)
_memory_store: Optional[LaborForgeMemoryStore] = None


def get_memory_store(db: Session = None, ecosystem_id: int = 1) -> LaborForgeMemoryStore:
    """
    Get or create memory store instance for an ecosystem.
    
    Note: This now creates ecosystem-specific instances instead of a single global one.
    
    Args:
        db: SQLAlchemy session (required)
        ecosystem_id: Ecosystem ID (default: 1 for admin ecosystem)
    
    Returns:
        LaborForgeMemoryStore instance for the ecosystem
    """
    global _memory_store
    
    if db is None:
        raise ValueError("Database session required to initialize memory store")
    
    # Create ecosystem-specific instance (don't cache globally since ecosystems have different configs)
    memory_store = LaborForgeMemoryStore(db, ecosystem_id=ecosystem_id)
    logger.debug(f"Created memory store for ecosystem {ecosystem_id}")
    
    return memory_store


def reset_memory_store():
    """Reset global memory store (for testing)."""
    global _memory_store
    _memory_store = None

