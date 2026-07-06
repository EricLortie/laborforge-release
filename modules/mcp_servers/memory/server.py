"""
Memory MCP Server - Core Implementation

Agent long-term memory management with semantic search.
Uses the memory provider factory for pluggable storage backends
(native PostgreSQL, Mem0, etc.).

Migrated to standardized MCP framework.

Implements MCP 2025-11-25 specification with:
- Tool titles for human-readable display
- Output schemas for structured response validation
- Annotations for behavior hints (readOnly, destructive, etc.)
"""

import logging
import math
import uuid
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timezone

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

# Phase 6.4: pause-shape helpers live in modules.services.credit_pause so
# the chat handler (and any other surface) can reuse the same vocabulary
# without depending on an MCP server. The aliases below preserve the
# pre-refactor private-helper names that other modules / tests import
# from this module.
from modules.services.credit_pause import (
    WRITE_PAUSE_PATTERNS as _WRITE_PAUSE_PATTERNS,  # noqa: F401  re-export
    build_paused_write_response as _build_paused_write_response,
    is_credit_pause_error as _is_write_pause_error,
    summarize_pause_reason as _summarize_write_pause,
)

logger = logging.getLogger(__name__)


def _serialize_memory_results(results: List[Any]) -> List[Any]:
    from dataclasses import asdict, is_dataclass

    return [
        asdict(r) if is_dataclass(r) else r
        for r in results
    ]


# Canonical category vocabulary from MemoryCategory enum. Categories outside
# this set are still accepted (legacy seed YAMLs use freeform strings like
# "voice", "stance", "sprint_focus") but logged as informational so the
# vocabulary can be reviewed and tightened over time.
_KNOWN_CATEGORIES_CACHE: Optional[set] = None


def _known_categories() -> set:
    global _KNOWN_CATEGORIES_CACHE
    if _KNOWN_CATEGORIES_CACHE is None:
        try:
            from modules.memory_categories import MemoryCategory
            _KNOWN_CATEGORIES_CACHE = {c.value for c in MemoryCategory}
        except Exception:
            _KNOWN_CATEGORIES_CACHE = set()
    return _KNOWN_CATEGORIES_CACHE


def _normalize_importance(
    value: Optional[float],
) -> Tuple[Optional[float], Optional[str]]:
    """Clamp / scale an agent-supplied importance to the canonical 0..1 range.

    The platform enforces a single 0..1 importance scale to keep recall
    ranking comparable across ecosystems. Agents trained against older
    prompts learned a 0..10 scale and still emit values in that range;
    rather than reject and burn an LLM turn, we accept those values
    best-effort:

      * ``0.0 ≤ v ≤ 1.0`` — kept as-is (canonical scale).
      * ``1.0 < v ≤ 10.0`` — divided by 10 (legacy 0..10 scale).
      * ``v > 10.0`` — saturated to ``1.0``.
      * ``v < 0.0`` — saturated to ``0.0``.
      * Non-finite (``NaN``/``inf``) — passed through; the validator
        rejects so the agent sees a clear error rather than an
        undetectable garbage write.
      * Non-numeric — passed through; the validator rejects.

    Returns ``(normalized_value, warning_message)``. ``warning_message``
    is ``None`` when no rescaling happened and is suitable for
    ``logger.warning`` at the call site.
    """
    if value is None:
        return None, None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return value, None  # validator will reject below
    if math.isnan(v) or math.isinf(v):
        return v, None  # validator will reject below

    if 0.0 <= v <= 1.0:
        return v, None
    if 1.0 < v <= 10.0:
        normed = v / 10.0
        return normed, (
            f"importance={v} interpreted on legacy 0..10 scale, "
            f"rescaled to {normed:.2f}"
        )
    if v > 10.0:
        return 1.0, f"importance={v} above 10, saturated to 1.0"
    # v < 0.0
    return 0.0, f"importance={v} below 0, saturated to 0.0"


def _validate_memory_input(
    *, content: str, category: Optional[str], importance: Optional[float]
) -> Tuple[Optional[Dict[str, Any]], Optional[float]]:
    """
    Hard-validate inputs to memory write tools and normalize importance.

    Returns ``(error_response, normalized_importance)``:

      * ``(None, normalized_importance)`` — input accepted. The caller
        should use ``normalized_importance`` (which may differ from
        what the agent supplied; see :func:`_normalize_importance`).
      * ``(error_dict, None)`` — input rejected.

    Soft warnings (unknown category, scaled importance) are logged but
    don't reject.
    """
    if not content or not str(content).strip():
        return {"status": "error", "error": "Content is required"}, None

    normalized_importance = importance
    if importance is not None:
        try:
            imp = float(importance)
        except (TypeError, ValueError):
            return (
                {
                    "status": "error",
                    "error": "importance must be a number between 0.0 and 1.0",
                    "error_type": "memory_validation_failed",
                },
                None,
            )
        if math.isnan(imp) or math.isinf(imp):
            return (
                {
                    "status": "error",
                    "error": f"importance must be a finite number (got {imp})",
                    "error_type": "memory_validation_failed",
                },
                None,
            )
        normalized_importance, warning = _normalize_importance(imp)
        if warning:
            logger.warning("memory_write: %s", warning)

    if category and category not in _known_categories():
        logger.info(
            "memory_write: non-canonical category %r — accepted but flagged for vocab review",
            category,
        )

    return None, normalized_importance


def _get_advanced_memory_store(store: Any, method_name: str) -> Any:
    """Return an object that exposes a specific advanced query helper."""
    if hasattr(store, method_name):
        return store
    nested_store = getattr(store, "_store", None)
    if nested_store and hasattr(nested_store, method_name):
        return nested_store
    return None

# Output schemas for memory operations
MEMORY_SAVE_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "error"]},
        "paused": {"type": "boolean"},
        "retryable": {"type": "boolean"},
        "reason": {"type": "string"},
        "memory_id": {"type": "string"},
        "category": {"type": "string"},
        "source_conversation_id": {"type": ["integer", "null"]},
        "message": {"type": "string"},
        # "deferred" (fast-path, backfill queued) | "stored_without_embedding"
        # (embed failed/disabled — semantic recall won't find this memory
        # until a backfill succeeds). Absent when the embedding stored
        # normally. So agents/operators aren't misled by a bare success.
        "embedding_status": {"type": "string"},
        "embedding_note": {"type": "string"},
        "potential_conflicts": {"type": "array"},
        "conflict_warning": {"type": "string"},
        "error": {"type": "string"},
    },
    "required": ["status"]
}

MEMORY_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        # "degraded": the query embedding failed and semantic recall fell
        # back to lexical-only (or empty). An empty `memories` under
        # status="degraded" means "semantic search is broken right now",
        # NOT "nothing is stored". Mirrors the RAG degraded-honesty
        # pattern (PR #741).
        "status": {"type": "string", "enum": ["success", "degraded", "error"]},
        "query": {"type": "string"},
        "memories": {"type": "array"},
        "count": {"type": "integer"},
        "searched_category": {"type": "string"},
        "retrieval_mode": {"type": "string"},
        "degradation_reason": {"type": "string"},
        "search_errors": {"type": "array"},
        "message": {"type": "string"},
        "error": {"type": "string"},
    },
    "required": ["status"]
}

MEMORY_LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "error"]},
        "memories": {"type": "array"},
        "count": {"type": "integer"},
        # category is nullable: explicit None signals a cross-category
        # list (the user passed no category filter, so we returned
        # memories from every category). String values mean the result
        # was filtered to that one category.
        "category": {"type": ["string", "null"]},
        "error": {"type": "string"},
    },
    "required": ["status"]
}

MEMORY_DELETE_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "not_found", "error"]},
        "message": {"type": "string"},
        "error": {"type": "string"},
    },
    "required": ["status"]
}


class MemoryServer(BaseMCPServer):
    """
    Memory MCP Server implementation.

    Provides tools for agents to save, recall, list, and delete
    long-term memories with semantic search capabilities.
    """

    SERVER_NAME = "memory-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Agent long-term memory management with semantic search"

    # Default category for general memories
    DEFAULT_CATEGORY = "general"

    @mcp_tool(
        name="save_agent_memory",
        title="Save Memory",
        description="Save important information to agent's long-term memory for future reference",
        ui_resource="ui://memory/browser",
        output_schema=MEMORY_SAVE_SCHEMA,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _save_agent_memory(
        self,
        content: str,
        category: Optional[str] = None,
        importance: Optional[float] = None,
        about_entity_type: Optional[str] = None,
        about_entity_id: Optional[int] = None,
        is_institutional: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Save important information to agent's long-term memory.

        Args:
            content: The memory content to save
            category: Memory category (e.g., "preferences", "facts", "observations",
                      "error_transient", "tool_failure", etc.)
            importance: Importance score 0.0-1.0 (default based on category)
            about_entity_type: Who/what this memory is ABOUT (e.g., "user", "agent", "project")
            about_entity_id: ID of the entity this memory is about
            is_institutional: If true, this memory is accessible to ALL agents in the ecosystem
            ecosystem_id: Ecosystem context
            agent_id: Agent saving the memory
            conversation_id: Source conversation (injected by framework)

        Note: Error-type memories automatically get TTL (time-to-live) and verification
        flags to prevent memory feedback loops. The system will prompt you to re-verify
        stale error memories rather than trusting them indefinitely.
        """
        from modules.providers.memory import get_memory_provider
        from modules.memory_categories import (
            detect_error_category, get_category_config, calculate_expires_at
        )

        validation_error, importance = _validate_memory_input(
            content=content, category=category, importance=importance
        )
        if validation_error is not None:
            return validation_error

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        # Write path: agent_memories has RLS enforcement and requires BYPASSRLS.
        # Use the admin session so writes from tool calls succeed under the
        # laborforge_admin role. RLS still applies to the app session used for
        # reads (defense-in-depth).
        db = self._get_admin_db_session()
        try:
            # Phase 6 memory launch: capability gate. Runs at the MCP layer so a
            # compromised agent prompt cannot escalate its write permissions.
            # Falls through (denies safely) when the agent is unknown.
            from modules.memory.capability_gate import (
                enforce_write_capability,
                infer_requested_capability,
                MemoryCapabilityError,
            )
            try:
                enforce_write_capability(
                    db,
                    ecosystem_id=ecosystem_id,
                    agent_id=agent_id,
                    requested_capability=infer_requested_capability(
                        is_institutional=is_institutional,
                    ),
                )
            except MemoryCapabilityError as cap_err:
                return {
                    "status": "error",
                    "error": str(cap_err),
                    "error_type": "memory_capability_denied",
                }

            store = get_memory_provider(db, ecosystem_id)

            # Auto-detect error category if not explicitly specified
            effective_category = category
            if not category or category in ("general", "error", "operational"):
                detected = detect_error_category(content)
                if detected:
                    effective_category = detected
                    logger.debug(f"Auto-detected memory category: {detected}")
                else:
                    effective_category = category or self.DEFAULT_CATEGORY

            # Get category configuration for TTL and verification settings
            category_config = get_category_config(effective_category)

            # Build namespace: (ecosystem_id, entity_type, entity_id, category)
            namespace = (
                ecosystem_id,
                "agent",
                agent_id,
                effective_category,
            )

            # Compute effective importance EARLY so the fast-path gate can use
            # it. Original location of this assignment was post-conflict-check;
            # moving it up so we can decide whether to skip that check.
            effective_importance = importance if importance is not None else category_config.default_importance

            # Fast-path gate: low-importance, non-institutional, no-verification
            # writes skip the synchronous conflict check AND defer embedding
            # generation to a backfill task. Saves ~9s per call without
            # losing memory data — lexical retrieval still works immediately,
            # vector search comes online ~30-60s later via the backfill task.
            #
            # Three guards keep important memories on the full sync path:
            #   1. importance >= FAST_PATH_IMPORTANCE_THRESHOLD (default 0.5)
            #      Anything an agent or category-default ranked at "matters"
            #      gets the full conflict-check + sync-embed treatment.
            #   2. is_institutional=True (ecosystem-shared knowledge)
            #      Institutional writes are platform-wide and dedup at write
            #      time matters for cross-agent consistency.
            #   3. category_config.requires_verification (error / operational
            #      memories) — these power circuit-breaker diagnostics and
            #      need immediate vector-searchability.
            FAST_PATH_IMPORTANCE_THRESHOLD = 0.5
            fast_path = (
                effective_importance < FAST_PATH_IMPORTANCE_THRESHOLD
                and not is_institutional
                and not category_config.requires_verification
            )

            # Check for potential contradictions with existing memories
            # Find very similar memories (>0.85 similarity) that might be related
            potential_conflicts = []
            # Shared embedding for the full-path branch: compute once via the
            # provider's compute_embedding helper, then hand it to BOTH
            # find_similar_memories AND store.put via precomputed_embedding=.
            # Cuts the high-importance write latency in half (eliminates the
            # second redundant embedding round-trip). When the provider
            # returns None (degraded service, provider that doesn't expose
            # embedding generation), the rest of the flow falls back to
            # per-call inline embedding — same behaviour as before.
            shared_embedding: Optional[List[float]] = None
            # Reason the full-path embedding couldn't be produced (provider
            # down/exhausted → "call_failed"/"empty_response"; disabled/
            # unconfigured → "disabled"/"no_model"). Drives the honest
            # embedding_status in the response below so a memory persisted
            # during an embedding outage isn't reported as a clean success
            # when semantic recall will never find it until a backfill runs.
            embedding_unavailable_reason: Optional[str] = None
            if fast_path:
                logger.debug(
                    "Fast-path memory write (importance=%.2f, category=%s, agent=%s); "
                    "skipping find_similar_memories conflict check",
                    effective_importance, effective_category, agent_id,
                )
            else:
                try:
                    # Prefer the structured result (native provider) so we
                    # learn WHY a vector is missing, not just that it is.
                    # Other providers own their embedding pipeline and don't
                    # expose this — fall back to the flattened helper.
                    if hasattr(store, "compute_embedding_result"):
                        _emb_result = store.compute_embedding_result(content)
                        if _emb_result.ok and _emb_result.vector:
                            shared_embedding = list(_emb_result.vector)
                        else:
                            shared_embedding = None
                            embedding_unavailable_reason = _emb_result.reason or "unknown"
                    else:
                        shared_embedding = store.compute_embedding(content)
                except Exception as embed_err:
                    # Degraded/disabled provider — both downstream calls
                    # will fall back to inline computation. Not fatal.
                    logger.debug(
                        "Pre-computed embedding unavailable; downstream calls "
                        "will generate independently: %s", embed_err,
                    )
                    shared_embedding = None
                    embedding_unavailable_reason = "call_failed"
                try:
                    # Threshold for "potentially related" — slightly looser than
                    # the deduplication threshold so near-misses can still flag.
                    # Authoritative value at memory.limits.related_threshold in
                    # cascading_config; falls back to 0.80 when unavailable.
                    related_threshold = 0.80
                    try:
                        from modules.database import SessionLocal as _SessionLocal
                        from modules.runtime_tuning import resolve_path

                        with _SessionLocal() as _cfg_db:
                            _v = resolve_path(
                                "agent_memory",
                                "limits.related_threshold",
                                namespace[0],  # ecosystem_id
                                _cfg_db,
                                None,
                            )
                            if isinstance(_v, (int, float)) and not isinstance(_v, bool) and 0.0 < float(_v) <= 1.0:
                                related_threshold = float(_v)
                    except Exception:
                        pass

                    similar_memories = store.find_similar_memories(
                        namespace,
                        content,
                        similarity_threshold=related_threshold,
                        limit_days=90,
                        max_results=3,
                        precomputed_embedding=shared_embedding,
                    )
                    # Flag memories that are similar but might have conflicting info
                    # Handle both SearchResult dataclass and dict formats
                    for sim_mem in similar_memories:
                        # Get score - handle both dataclass (attribute) and dict (key)
                        score = getattr(sim_mem, 'score', None) or (sim_mem.get("similarity", 0) if hasattr(sim_mem, 'get') else 0)
                        mem_id = getattr(sim_mem, 'memory_id', None) or (sim_mem.get("memory_id", "") if hasattr(sim_mem, 'get') else "")
                        mem_content = getattr(sim_mem, 'content', None) or (sim_mem.get("content", "") if hasattr(sim_mem, 'get') else "")
                        created = getattr(sim_mem, 'created_at', None) or (sim_mem.get("created_at") if hasattr(sim_mem, 'get') else None)

                        if score >= related_threshold:
                            potential_conflicts.append({
                                "memory_id": mem_id,
                                "content_preview": mem_content[:100] + "..." if len(mem_content) > 100 else mem_content,
                                "similarity": round(score, 3),
                                "created_at": created,
                            })
                except Exception as sim_err:
                    # Don't block memory save on similarity check errors
                    logger.debug(f"Similarity check failed: {sim_err}")

            # Generate unique memory ID
            memory_id = str(uuid.uuid4())

            # (effective_importance already computed above; do not redo here)

            # Calculate expiration time if category has TTL
            expires_at = calculate_expires_at(effective_category) if category_config.default_ttl else None

            # Prepare memory value
            value = {
                "text": content,
                "importance": effective_importance,
                "saved_at": datetime.now(timezone.utc).isoformat(),
            }

            # Prepare lifecycle fields for error-type memories
            lifecycle_fields = {}
            if category_config.requires_verification:
                lifecycle_fields["requires_verification"] = True
                lifecycle_fields["verification_prompt"] = category_config.verification_prompt_template.format(
                    content=content[:200],
                    tool_name=content.split()[0] if content else "unknown"
                ) if category_config.verification_prompt_template else None
                lifecycle_fields["first_occurred_at"] = datetime.now(timezone.utc)
                lifecycle_fields["occurrence_count"] = 1

            if expires_at:
                lifecycle_fields["expires_at"] = expires_at

            # Save to store with conversation context for provenance tracking.
            # Fast path: defer embedding to backfill task; classifier is implied
            # off (write classifier requires a vector). Full path: synchronous
            # embed + classifier as before — but reuse shared_embedding from
            # the conflict-check above to avoid paying for two embedding
            # round-trips for the same content. shared_embedding is None
            # when fast_path is true (we didn't compute one) OR when the
            # provider's compute_embedding returned None (degraded service);
            # in both cases the store falls back to its own embed call (or
            # NULL if defer_embedding is set), preserving today's behaviour.
            put_kwargs = dict(
                source_conversation_id=conversation_id,
                about_entity_type=about_entity_type,
                about_entity_id=about_entity_id,
                is_institutional=is_institutional,
                defer_embedding=fast_path,
                **lifecycle_fields,
            )
            if shared_embedding is not None:
                put_kwargs["precomputed_embedding"] = shared_embedding

            store.put(
                namespace,
                memory_id,
                value,
                **put_kwargs,
            )

            # When the embedding was deferred, queue the backfill so the
            # memory becomes vector-searchable shortly after. The task is
            # idempotent: if the row already has an embedding by the time
            # it runs (e.g. someone explicitly re-embedded), it's a no-op.
            # Periodic orphan-sweep (modules.tasks.memory_tasks.
            # sweep_orphan_memory_embeddings) is the safety net for any
            # task that fails or gets queued during a worker outage.
            if fast_path:
                try:
                    from modules.tasks.memory_tasks import (
                        backfill_memory_embedding,
                    )
                    # apply_async to memory queue (default queue when none
                    # specified — worker container picks it up).
                    backfill_memory_embedding.apply_async(
                        args=[memory_id, ecosystem_id],
                        countdown=2,  # tiny delay to avoid hot-loop contention
                    )
                except Exception as queue_err:
                    # Non-fatal: the periodic sweep task will pick the row
                    # up on its next pass. Logging at info-level (not warn)
                    # because this is expected during worker restarts.
                    logger.info(
                        "Failed to queue embedding backfill for memory %s "
                        "(periodic sweep will retry): %s",
                        memory_id, queue_err,
                    )

            result = {
                "status": "success",
                "memory_id": memory_id,
                "category": effective_category,
                "source_conversation_id": conversation_id,
                "about_entity_type": about_entity_type,
                "about_entity_id": about_entity_id,
                "is_institutional": is_institutional,
                "message": "Memory saved successfully",
            }
            if fast_path:
                result["fast_path"] = True
                result["embedding_status"] = "deferred"
            elif embedding_unavailable_reason is not None:
                # Full path, but the embedding couldn't be generated — the
                # row persisted WITHOUT a vector. Say so instead of a bare
                # success: semantic recall can't find this memory until a
                # backfill succeeds. (Lexical / list / keyword search still
                # works immediately via the tsvector index.) Queue an
                # immediate backfill so it self-heals the moment the
                # provider recovers; the every-5-min orphan sweep
                # (sweep_orphan_memory_embeddings) is the safety net if the
                # queue is unavailable. Idempotent — no-op once embedded.
                result["embedding_status"] = "stored_without_embedding"
                if embedding_unavailable_reason in ("disabled", "no_model"):
                    result["embedding_note"] = (
                        "Embeddings are disabled or unconfigured for this "
                        f"ecosystem (reason={embedding_unavailable_reason}); this "
                        "memory was stored but is retrievable by keyword/list "
                        "only — semantic recall will not surface it until an "
                        "embedding model is configured."
                    )
                else:
                    result["embedding_note"] = (
                        "The embedding provider was unavailable "
                        f"(reason={embedding_unavailable_reason}); this memory was "
                        "saved WITHOUT a vector and will not be found by semantic "
                        "recall until re-embedded. A backfill has been queued and "
                        "the periodic orphan sweep will retry until it succeeds."
                    )
                try:
                    from modules.tasks.memory_tasks import (
                        backfill_memory_embedding,
                    )
                    backfill_memory_embedding.apply_async(
                        args=[memory_id, ecosystem_id],
                        countdown=2,
                    )
                except Exception as queue_err:
                    logger.info(
                        "Failed to queue embedding backfill for memory %s "
                        "(periodic sweep will retry): %s",
                        memory_id, queue_err,
                    )

            # Include lifecycle info for error-type memories
            if category_config.requires_verification:
                result["requires_verification"] = True
                result["verification_note"] = (
                    "This memory will be flagged for verification after 4 hours. "
                    "Please re-test before assuming the issue persists."
                )
            if expires_at:
                result["expires_at"] = expires_at.isoformat()
                result["ttl_note"] = (
                    f"This memory will automatically expire at {expires_at.isoformat()}. "
                    "If the issue persists, save a new memory after re-testing."
                )

            # Include conflict warnings if found
            if potential_conflicts:
                result["potential_conflicts"] = potential_conflicts
                result["conflict_warning"] = (
                    f"Found {len(potential_conflicts)} similar existing memory(s). "
                    "Consider reviewing to ensure consistency. Use update_agent_memory "
                    "to correct any outdated information."
                )

            return result
        except Exception as e:
            logger.warning("save_agent_memory unavailable: %s", e)
            if _is_write_pause_error(str(e)):
                return _build_paused_write_response("Memory writes", str(e))
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="recall_agent_memory",
        title="Recall Memory (semantic)",
        description=(
            "Recall the calling agent's own memories by SEMANTIC similarity "
            "(vector + hybrid retrieval via HybridRetriever). Single-agent scope. "
            "Use this for 'what do I remember about X?'. For text-substring "
            "search across multiple agents (governance/audit), use "
            "`search_agent_memories` instead."
        ),
        ui_resource="ui://memory/memory-card",
        output_schema=MEMORY_SEARCH_SCHEMA,
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _recall_agent_memory(
        self,
        query: str,
        category: Optional[str] = None,
        limit: int = 5,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Recall the calling agent's own memories using semantic similarity.

        Retrieval primitive: ``LaborForgeMemoryStore.search()`` →
        ``HybridRetriever.retrieve()`` (dense vector ANN + lexical BM25,
        optional re-rank). Single-agent scope. NOT the same operation as
        ``search_agent_memories`` (which is text-substring, cross-agent).

        Args:
            query: Natural language search query
            category: Limit search to specific category (or search all if None)
            limit: Maximum results to return
            ecosystem_id: Ecosystem context
            agent_id: Agent recalling memories
        """
        from modules.providers.memory import get_memory_provider

        if not query:
            return {"status": "error", "error": "Query is required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            store = get_memory_provider(db, ecosystem_id)

            # Build namespace (category may be used for filtering or cross-category)
            namespace = (
                ecosystem_id,
                "agent",
                agent_id,
                category or self.DEFAULT_CATEGORY,
            )

            # Search with cross_category if no specific category requested.
            # Use the diagnostic variant so a query-embedding failure (the
            # semantic leg silently dropping to lexical-only) surfaces as
            # status="degraded" instead of a misleading empty success — an
            # agent must be able to tell "I have no such memory" from "my
            # semantic recall is broken right now". Mirrors PR #741's RAG
            # SearchResponse.degraded honesty pattern.
            cross_category = category is None
            diagnostics = store.search_with_diagnostics(
                namespace,
                query=query,
                limit=limit,
                cross_category=cross_category,
                # The recalling agent owns this namespace ("agent", agent_id):
                # passing it exempts the agent's own private memories from the
                # fail-closed default visibility ceiling (audit finding V4).
                viewer_agent_id=agent_id,
            )

            memories = _serialize_memory_results(diagnostics.results)

            response: Dict[str, Any] = {
                "status": "degraded" if diagnostics.degraded else "success",
                "query": query,
                "memories": memories,
                "count": len(memories),
                "searched_category": category if category else "all",
                "retrieval_mode": diagnostics.mode,
            }
            if diagnostics.degraded:
                reason = diagnostics.degradation_reason or "query embedding failed"
                response["degradation_reason"] = reason
                response["search_errors"] = [reason]
                response["message"] = (
                    "Semantic recall is degraded — the query embedding could "
                    "not be generated (embedding provider down or exhausted), "
                    "so this search ran lexical-only and may be missing "
                    "semantically-relevant memories. An empty or short result "
                    "here does NOT mean the memory is absent; retry once the "
                    f"embedding provider recovers. Detail: {reason}"
                )
            return response
        except Exception as e:
            logger.warning("recall_agent_memory unavailable: %s", e)
            if _is_write_pause_error(str(e)):
                return _build_paused_write_response("Memory recall", str(e))
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="save_institutional_knowledge",
        title="Save Institutional Knowledge",
        description="Save ecosystem-wide knowledge accessible to all agents (e.g., company policies, tech decisions)",
        ui_resource="ui://memory/browser",
        output_schema=MEMORY_SAVE_SCHEMA,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _save_institutional_knowledge(
        self,
        content: str,
        category: Optional[str] = None,
        importance: Optional[float] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Save ecosystem-wide institutional knowledge.

        Use this for facts that should be accessible to ALL agents in the ecosystem,
        such as:
        - Company technology stack decisions
        - Domain-specific best practices
        - Organizational policies
        - Shared context about projects

        Args:
            content: The institutional knowledge to save
            category: Memory category (e.g., "policies", "tech_stack", "domain")
            importance: Importance score 0.0-1.0 (default 0.8 for institutional)
            ecosystem_id: Ecosystem context
            agent_id: Agent saving the knowledge
            conversation_id: Source conversation
        """
        from modules.providers.memory import get_memory_provider

        validation_error, importance = _validate_memory_input(
            content=content, category=category, importance=importance
        )
        if validation_error is not None:
            return validation_error

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        # Write path (institutional memory) — use admin session for BYPASSRLS.
        db = self._get_admin_db_session()
        try:
            store = get_memory_provider(db, ecosystem_id)

            # Build namespace - institutional memories use "ecosystem" as entity_type
            namespace = (
                ecosystem_id,
                "ecosystem",  # Stored at ecosystem level
                ecosystem_id,  # entity_id = ecosystem_id for ecosystem-level
                category or "institutional",
            )

            # Generate unique memory ID
            memory_id = str(uuid.uuid4())

            # Prepare memory value (higher default importance for institutional)
            value = {
                "text": content,
                "importance": importance if importance is not None else 0.8,
                "saved_at": datetime.now(timezone.utc).isoformat(),
            }

            # Institutional writes always take the full (synchronous) path —
            # ecosystem-shared knowledge needs immediate vector-searchability,
            # so there's no fast-path embedding deferral here. Compute the
            # embedding up front via the native provider's structured helper
            # (hasattr-guarded — external providers own their own pipeline) so
            # we learn WHY a vector is missing, not just that it is. Mirrors the
            # full-path branch in _save_agent_memory: a memory persisted during
            # an embedding outage must NOT report a clean success when semantic
            # recall will never find it until a backfill runs.
            shared_embedding: Optional[List[float]] = None
            embedding_unavailable_reason: Optional[str] = None
            try:
                if hasattr(store, "compute_embedding_result"):
                    _emb_result = store.compute_embedding_result(content)
                    if _emb_result.ok and _emb_result.vector:
                        shared_embedding = list(_emb_result.vector)
                    else:
                        embedding_unavailable_reason = _emb_result.reason or "unknown"
                else:
                    shared_embedding = store.compute_embedding(content)
            except Exception as embed_err:
                # Degraded/disabled provider — store.put falls back to its own
                # inline embed (also failing, persisting a NULL vector). Not fatal.
                logger.debug(
                    "Pre-computed institutional embedding unavailable; store.put "
                    "will generate independently: %s", embed_err,
                )
                shared_embedding = None
                embedding_unavailable_reason = "call_failed"

            put_kwargs = dict(
                source_conversation_id=conversation_id,
                is_institutional=True,
            )
            if shared_embedding is not None:
                put_kwargs["precomputed_embedding"] = shared_embedding

            # Save with is_institutional=True
            store.put(
                namespace,
                memory_id,
                value,
                **put_kwargs,
            )

            result = {
                "status": "success",
                "memory_id": memory_id,
                "category": category or "institutional",
                "source_conversation_id": conversation_id,
                "is_institutional": True,
                "message": "Institutional knowledge saved - accessible to all ecosystem agents",
            }
            if embedding_unavailable_reason is not None:
                # The row persisted WITHOUT a vector — say so instead of a bare
                # success: semantic recall (recall_institutional) can't find it
                # until a backfill succeeds. Keyword/list/audit search still
                # works immediately via the tsvector index. Queue an immediate
                # backfill so it self-heals the moment the provider recovers;
                # the every-5-min orphan sweep (sweep_orphan_memory_embeddings)
                # is the safety net if the queue is unavailable. Idempotent —
                # no-op once embedded.
                result["embedding_status"] = "stored_without_embedding"
                if embedding_unavailable_reason in ("disabled", "no_model"):
                    result["embedding_note"] = (
                        "Embeddings are disabled or unconfigured for this "
                        f"ecosystem (reason={embedding_unavailable_reason}); this "
                        "institutional memory was stored but is retrievable by "
                        "keyword/list only — semantic recall will not surface it "
                        "until an embedding model is configured."
                    )
                else:
                    result["embedding_note"] = (
                        "The embedding provider was unavailable "
                        f"(reason={embedding_unavailable_reason}); this institutional "
                        "memory was saved WITHOUT a vector and will not be found by "
                        "semantic recall until re-embedded. A backfill has been "
                        "queued and the periodic orphan sweep will retry until it "
                        "succeeds."
                    )
                try:
                    from modules.tasks.memory_tasks import (
                        backfill_memory_embedding,
                    )
                    backfill_memory_embedding.apply_async(
                        args=[memory_id, ecosystem_id],
                        countdown=2,
                    )
                except Exception as queue_err:
                    logger.info(
                        "Failed to queue embedding backfill for institutional "
                        "memory %s (periodic sweep will retry): %s",
                        memory_id, queue_err,
                    )

            return result
        except Exception as e:
            logger.warning("save_institutional_knowledge unavailable: %s", e)
            if _is_write_pause_error(str(e)):
                return _build_paused_write_response("Institutional memory writes", str(e))
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="recall_about_entity",
        title="Recall About Entity",
        description="Search memories ABOUT a specific entity (user, agent, project) from any source",
        output_schema=MEMORY_SEARCH_SCHEMA,
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _recall_about_entity(
        self,
        query: str,
        about_entity_type: str,
        about_entity_id: int,
        limit: int = 5,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for memories ABOUT a specific entity, regardless of who saved them.

        This enables knowledge sharing - find what ANY agent has learned about
        a user, project, or other entity.

        Args:
            query: Natural language search query
            about_entity_type: Type of entity to find memories about ("user", "agent", "project")
            about_entity_id: ID of the entity to find memories about
            limit: Maximum results to return
            ecosystem_id: Ecosystem context
            agent_id: Agent searching (for access control)
        """
        from modules.providers.memory import get_memory_provider

        if not query:
            return {"status": "error", "error": "Query is required"}

        if not about_entity_type or about_entity_id is None:
            return {"status": "error", "error": "about_entity_type and about_entity_id are required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            store = get_memory_provider(db, ecosystem_id)
            advanced_store = _get_advanced_memory_store(
                store, "search_about_entity_with_diagnostics"
            )
            if advanced_store is None:
                return {
                    "status": "error",
                    "error": "Configured memory provider does not support about-entity search",
                }

            # Diagnostic variant so a query-embedding failure (the semantic
            # leg silently dropping to lexical-only) surfaces as
            # status="degraded" instead of a misleading empty success — an
            # agent must be able to tell "nothing is known about this entity"
            # from "my semantic recall is broken right now". Mirrors
            # recall_agent_memory + PR #741's RAG degraded-honesty pattern.
            diagnostics = advanced_store.search_about_entity_with_diagnostics(
                ecosystem_id=ecosystem_id,
                about_entity_type=about_entity_type,
                about_entity_id=about_entity_id,
                query=query,
                limit=limit,
                # Cross-creator recall: the default visibility ceiling withholds
                # other agents' private memories; the viewer still sees its own
                # (audit finding V4).
                viewer_agent_id=agent_id,
            )

            memories = _serialize_memory_results(
                [m.to_dict() for m in diagnostics.memories]
            )

            response: Dict[str, Any] = {
                "status": "degraded" if diagnostics.degraded else "success",
                "query": query,
                "about_entity_type": about_entity_type,
                "about_entity_id": about_entity_id,
                "memories": memories,
                "count": len(memories),
                "retrieval_mode": diagnostics.mode,
            }
            if diagnostics.degraded:
                reason = diagnostics.degradation_reason or "query embedding failed"
                response["degradation_reason"] = reason
                response["search_errors"] = [reason]
                response["message"] = (
                    "Semantic recall is degraded — the query embedding could "
                    "not be generated (embedding provider down or exhausted), "
                    "so this search ran lexical-only and may be missing "
                    "semantically-relevant memories about this entity. An empty "
                    "or short result here does NOT mean nothing is known about "
                    "the entity; retry once the embedding provider recovers. "
                    f"Detail: {reason}"
                )
            return response
        except Exception as e:
            logger.warning("recall_about_entity unavailable: %s", e)
            if _is_write_pause_error(str(e)):
                return _build_paused_write_response("Entity memory recall", str(e))
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="recall_institutional",
        title="Recall Institutional Knowledge",
        description="Search ecosystem-wide institutional knowledge accessible to all agents",
        output_schema=MEMORY_SEARCH_SCHEMA,
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _recall_institutional(
        self,
        query: str,
        limit: int = 5,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for institutional knowledge shared across the ecosystem.

        Find policies, tech stack decisions, domain knowledge, and other
        facts that have been marked as ecosystem-wide.

        Args:
            query: Natural language search query
            limit: Maximum results to return
            ecosystem_id: Ecosystem context
            agent_id: Agent searching
        """
        from modules.providers.memory import get_memory_provider

        if not query:
            return {"status": "error", "error": "Query is required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            store = get_memory_provider(db, ecosystem_id)
            advanced_store = _get_advanced_memory_store(
                store, "search_institutional_with_diagnostics"
            )
            if advanced_store is None:
                return {
                    "status": "error",
                    "error": "Configured memory provider does not support institutional search",
                }

            # Diagnostic variant so a query-embedding failure (the semantic
            # leg silently dropping to lexical-only) surfaces as
            # status="degraded" instead of a misleading empty success — an
            # agent must be able to tell "no institutional knowledge matches"
            # from "my semantic recall is broken right now". Mirrors
            # recall_agent_memory + PR #741's RAG degraded-honesty pattern.
            diagnostics = advanced_store.search_institutional_with_diagnostics(
                ecosystem_id=ecosystem_id,
                query=query,
                limit=limit,
                # Exempt the viewer's own private institutional rows from the
                # fail-closed default ceiling (audit finding V4).
                viewer_agent_id=agent_id,
            )

            memories = _serialize_memory_results(
                [m.to_dict() for m in diagnostics.memories]
            )

            response: Dict[str, Any] = {
                "status": "degraded" if diagnostics.degraded else "success",
                "query": query,
                "memories": memories,
                "count": len(memories),
                "is_institutional": True,
                "retrieval_mode": diagnostics.mode,
            }
            if diagnostics.degraded:
                reason = diagnostics.degradation_reason or "query embedding failed"
                response["degradation_reason"] = reason
                response["search_errors"] = [reason]
                response["message"] = (
                    "Semantic recall is degraded — the query embedding could "
                    "not be generated (embedding provider down or exhausted), "
                    "so this search ran lexical-only and may be missing "
                    "semantically-relevant institutional knowledge. An empty or "
                    "short result here does NOT mean nothing is stored; retry "
                    f"once the embedding provider recovers. Detail: {reason}"
                )
            return response
        except Exception as e:
            logger.warning("recall_institutional unavailable: %s", e)
            if _is_write_pause_error(str(e)):
                return _build_paused_write_response("Institutional memory recall", str(e))
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_agent_memories",
        title="List Memories",
        description="List all of agent's memories, optionally filtered by category",
        output_schema=MEMORY_LIST_SCHEMA,
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_agent_memories(
        self,
        category: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List the agent's memories, optionally filtered by category.

        Two semantics, selected by the ``category`` argument:

        - ``category=None``  → cross-category list. Returns the agent's
          memories across every category they've ever written to.
          This matches what users intuitively expect from "list my
          memories"; previously the tool silently filtered to
          ``self.DEFAULT_CATEGORY``, so a memory auto-categorized into
          (say) ``error_handling`` by ``save_agent_memory`` was
          findable via ``search_agent_memories`` but invisible to
          ``list_agent_memories``. Now both surfaces agree.

        - explicit category  → unchanged: filter to that single
          category via the namespace path.

        Args:
            category: Optional category filter. None = all categories.
            limit: Maximum results to return.
            ecosystem_id: Ecosystem context.
            agent_id: Agent listing memories.
        """
        from modules.providers.memory import get_memory_provider

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            if category is None:
                # Cross-category path: query AgentMemory directly so we
                # don't have to enumerate categories one provider call
                # at a time. The provider abstraction's ``list`` takes a
                # specific category by design (single namespace), so a
                # direct DB query is the cleanest way to honour the
                # "all categories" semantic without changing the base
                # store contract.
                from dataclasses import asdict
                from modules.models import AgentMemory
                from modules.providers.memory.base import MemoryItem

                rows = (
                    db.query(AgentMemory)
                    .filter(
                        AgentMemory.ecosystem_id == ecosystem_id,
                        AgentMemory.entity_type == "agent",
                        AgentMemory.entity_id == agent_id,
                    )
                    .order_by(AgentMemory.created_at.desc())
                    .limit(int(limit))
                    .all()
                )
                memories = [
                    asdict(MemoryItem(
                        memory_id=row.memory_id,
                        content=row.content,
                        category=row.memory_category,
                        importance=row.importance_score or 0.5,
                        created_at=row.created_at,
                        updated_at=row.updated_at,
                        structured_data=row.structured_data or {},
                        source_conversation_id=row.source_conversation_id,
                        source_message_id=row.source_message_id,
                        accessed_count=row.accessed_count or 0,
                        last_accessed_at=row.last_accessed_at,
                    ))
                    for row in rows
                ]
                return {
                    "status": "success",
                    "memories": memories,
                    "count": len(memories),
                    "category": None,  # explicit signal: cross-category
                }

            store = get_memory_provider(db, ecosystem_id)
            namespace = (ecosystem_id, "agent", agent_id, category)
            memories_raw = store.list(namespace, limit=limit)

            from dataclasses import asdict, is_dataclass
            memories = [
                asdict(m) if is_dataclass(m) else m
                for m in memories_raw
            ]
            return {
                "status": "success",
                "memories": memories,
                "count": len(memories),
                "category": category,
            }
        finally:
            db.close()

    @mcp_tool(
        name="delete_agent_memory",
        title="Delete Memory",
        description="Delete a specific memory from agent's long-term storage",
        output_schema=MEMORY_DELETE_SCHEMA,
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _delete_agent_memory(
        self,
        memory_id: str,
        category: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Delete a specific memory from agent's long-term storage.

        Args:
            memory_id: The memory ID to delete
            category: The category the memory is in (helps with lookup)
            ecosystem_id: Ecosystem context
            agent_id: Agent deleting the memory
        """
        from modules.providers.memory import get_memory_provider

        if not memory_id:
            return {"status": "error", "error": "memory_id is required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        # Write path (delete) — use admin session for BYPASSRLS.
        db = self._get_admin_db_session()
        try:
            store = get_memory_provider(db, ecosystem_id)

            # Build namespace
            namespace = (
                ecosystem_id,
                "agent",
                agent_id,
                category or self.DEFAULT_CATEGORY,
            )

            deleted = store.delete(namespace, memory_id)

            if deleted:
                return {
                    "status": "success",
                    "message": f"Memory {memory_id} deleted successfully",
                }
            else:
                return {
                    "status": "not_found",
                    "message": f"Memory {memory_id} not found",
                }
        finally:
            db.close()

    @mcp_tool(
        name="update_agent_memory",
        title="Update Memory",
        description=(
            "Update or correct an existing memory. You MUST provide new "
            "`content` (the corrected/refined text) and/or a new `importance` "
            "(0.0-1.0) -- calling with only a `memory_id` changes nothing and "
            "returns an error. Use this to refine, correct, or enhance a "
            "previously saved memory."
        ),
        ui_resource="ui://memory/browser",
        output_schema=MEMORY_SAVE_SCHEMA,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _update_agent_memory(
        self,
        memory_id: str,
        content: Optional[str] = None,
        importance: Optional[float] = None,
        category: Optional[str] = None,
        correction_reason: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update or correct an existing memory.

        Use this tool when you need to:
        - Correct factual errors in a previous memory
        - Refine or clarify existing information
        - Update outdated information
        - Adjust importance based on new context

        Args:
            memory_id: ID of the memory to update
            content: New content (if correcting/refining)
            importance: New importance score (0.0-1.0)
            category: Category to search in (if known)
            correction_reason: Reason for the update (for audit trail)
            ecosystem_id: Ecosystem context
            agent_id: Agent updating the memory
            conversation_id: Conversation triggering the update (injected by framework)
        """
        from modules.models import AgentMemory

        if not memory_id:
            return {"status": "error", "error": "memory_id is required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        if content is None and importance is None:
            return {
                "status": "error",
                "error": (
                    "No update applied: provide new `content` (the corrected or "
                    "refined text) and/or a new `importance` (0.0-1.0). Calling "
                    "with only `memory_id` has no effect."
                ),
                "error_type": "memory_validation_failed",
            }

        if importance is not None:
            try:
                imp = float(importance)
            except (TypeError, ValueError):
                return {
                    "status": "error",
                    "error": "importance must be a number between 0.0 and 1.0",
                    "error_type": "memory_validation_failed",
                }
            if not (0.0 <= imp <= 1.0):
                return {
                    "status": "error",
                    "error": (
                        f"importance must be between 0.0 and 1.0 (got {imp}). "
                        "Platform now enforces a single 0–1 scale."
                    ),
                    "error_type": "memory_validation_failed",
                }

        # Write path (update) — use admin session for BYPASSRLS.
        db = self._get_admin_db_session()
        try:
            # Find the memory
            query = db.query(AgentMemory).filter(
                AgentMemory.ecosystem_id == ecosystem_id,
                AgentMemory.entity_type == "agent",
                AgentMemory.entity_id == agent_id,
                AgentMemory.memory_id == memory_id
            )
            if category:
                query = query.filter(AgentMemory.memory_category == category)

            memory = query.first()

            if not memory:
                return {
                    "status": "not_found",
                    "error": f"Memory {memory_id} not found",
                }

            # Track what was updated
            updates = []
            old_values = {}

            if content is not None and content != memory.content:
                old_values["content"] = memory.content
                memory.content = content
                updates.append("content")

                # Re-generate embedding for new content
                from modules.providers.memory import get_memory_provider
                import json
                store = get_memory_provider(db, ecosystem_id)
                try:
                    new_embedding = store._get_embedding(content)
                    memory.embedding = json.dumps(new_embedding)
                    updates.append("embedding")
                except Exception as embed_err:
                    logger.warning(f"Failed to update embedding for memory {memory_id}: {embed_err}")

            if importance is not None and importance != memory.importance_score:
                old_values["importance"] = memory.importance_score
                memory.importance_score = importance
                updates.append("importance")

            # Update metadata to track the correction
            memory.updated_at = datetime.now(timezone.utc)
            structured_data = memory.structured_data or {}

            # Track correction history
            corrections = structured_data.get("corrections", [])
            corrections.append({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "updates": updates,
                "old_values": old_values,
                "reason": correction_reason,
                "source_conversation_id": conversation_id,
            })
            structured_data["corrections"] = corrections[-5:]  # Keep last 5 corrections
            structured_data["last_corrected_at"] = datetime.now(timezone.utc).isoformat()
            memory.structured_data = structured_data

            db.commit()

            return {
                "status": "success",
                "memory_id": memory_id,
                "updates": updates,
                "source_conversation_id": conversation_id,
                "message": f"Memory updated: {', '.join(updates)}",
            }
        except Exception as e:
            logger.error(f"Failed to update memory {memory_id}: {e}")
            if _is_write_pause_error(str(e)):
                return _build_paused_write_response("Memory updates", str(e))
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # ============================================================================
    # Cross-Agent Memory Search (for auditing/governance)
    # ============================================================================

    @mcp_tool(
        name="search_agent_memories",
        title="Audit Agent Memories (text substring)",
        description=(
            "TEXT-SUBSTRING (SQL ILIKE) search across multiple agents' "
            "memories. Cross-agent scope; ordered by importance + recency. "
            "Designed for knowledge auditing and governance. For semantic "
            "recall on the calling agent's own memories, use "
            "`recall_agent_memory` instead — that's a different retrieval "
            "primitive (vector + hybrid) and will return different results."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _search_agent_memories(
        self,
        query: str,
        agent_ids: Optional[List[int]] = None,
        category: Optional[str] = None,
        include_institutional: bool = True,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Text-substring search across multiple agents' memories.

        Retrieval primitive: ``AgentMemory.content.ilike(f"%{query}%")``
        (PostgreSQL ILIKE). NO vector similarity, NO embeddings, NO
        ranking by relevance — just substring match ordered by
        ``importance_score`` then ``created_at`` descending.

        Use for: governance audits, cross-agent knowledge discovery,
        finding all memories that literally contain a phrase.

        Do NOT use as a semantic-recall substitute — see
        ``recall_agent_memory``. The two tools intentionally return
        different results for the same query string because they're
        answering different questions.

        Args:
            query: Substring to match in memory content (case-insensitive)
            agent_ids: List of agent IDs to search (None = all agents in ecosystem)
            category: Limit search to specific category
            include_institutional: Include ecosystem-wide institutional memories
            limit: Maximum results to return
            ecosystem_id: Ecosystem context (required)
            agent_id: Requesting agent

        Returns:
            Memories from multiple agents whose content contains ``query`` as a substring.
        """
        from modules.models import AgentMemory, Agent
        from sqlalchemy import or_

        if not query:
            return {"status": "error", "error": "Query is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            # The AgentMemory model uses a polymorphic (entity_type, entity_id)
            # pair rather than a dedicated agent_id column. Memory categories
            # live on `memory_category`, importance on `importance_score`.
            # Build base query
            mem_query = db.query(AgentMemory).filter(
                AgentMemory.ecosystem_id == ecosystem_id
            )

            # Filter by agents if specified — agents are entity_type='agent'.
            if agent_ids:
                mem_query = mem_query.filter(
                    AgentMemory.entity_type == "agent",
                    AgentMemory.entity_id.in_(agent_ids),
                )

            # Filter by category if specified
            if category:
                mem_query = mem_query.filter(AgentMemory.memory_category == category)

            # Include institutional memories if requested (ecosystem-scoped, no
            # single-agent owner). When false, restrict to agent-entity memories.
            if not include_institutional:
                mem_query = mem_query.filter(
                    AgentMemory.is_institutional == False,  # noqa: E712
                    AgentMemory.entity_type == "agent",
                )

            # Text search (basic substring match — FTS via `tsv` column would be
            # the richer path; start with ilike so this works without pg tsvector config).
            query_lower = query.lower()
            mem_query = mem_query.filter(
                AgentMemory.content.ilike(f"%{query_lower}%")
            )

            # Order by importance and recency
            mem_query = mem_query.order_by(
                AgentMemory.importance_score.desc().nullslast(),
                AgentMemory.created_at.desc(),
            ).limit(limit)

            memories = mem_query.all()

            # Get agent slugs for context (only for agent-entity memories).
            agent_id_to_slug = {}
            agent_entity_ids = [m.entity_id for m in memories if m.entity_type == "agent" and m.entity_id]
            if agent_entity_ids:
                unique_agent_ids = list(set(agent_entity_ids))
                agents = db.query(Agent.id, Agent.slug).filter(
                    Agent.id.in_(unique_agent_ids)
                ).all()
                agent_id_to_slug = {a.id: a.slug for a in agents}

            results = []
            for m in memories:
                owning_agent_id = m.entity_id if m.entity_type == "agent" else None
                results.append({
                    "memory_id": m.memory_id,
                    "content": m.content[:500] + "..." if m.content and len(m.content) > 500 else m.content,
                    "category": m.memory_category,
                    "importance": float(m.importance_score) if m.importance_score is not None else None,
                    "agent_id": owning_agent_id,
                    "agent_slug": agent_id_to_slug.get(owning_agent_id),
                    "entity_type": m.entity_type,
                    "entity_id": m.entity_id,
                    "is_institutional": m.is_institutional,
                    "created_at": m.created_at.isoformat() if m.created_at else None,
                })

            return {
                "status": "success",
                "query": query,
                "memories": results,
                "count": len(results),
                "searched_agents": agent_ids if agent_ids else "all",
                "category_filter": category,
            }
        except Exception as e:
            logger.error(f"Error searching agent memories: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # ============================================================================
    # Research Project Tools
    # ============================================================================

    @mcp_tool(
        name="create_research_project",
        title="Create Research Project",
        description="Create a research project namespace for organizing related notes and drafts.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_research_project(
        self,
        project_name: str,
        project_type: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a research project namespace.

        The project is stored as a memory with project metadata in structured_data.
        This allows linking research notes and document drafts to a common project.

        Args:
            project_name: Name of the research project
            project_type: Type of project (research, investigation, analysis, etc.)
            description: Optional project description
            tags: Optional list of tags for categorization
            ecosystem_id: Ecosystem context
            agent_id: Agent creating the project
        """
        from modules.providers.memory import get_memory_provider

        if not project_name:
            return {"status": "error", "error": "project_name is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        # Write path (research project) — use admin session for BYPASSRLS.
        db = self._get_admin_db_session()
        try:
            store = get_memory_provider(db, ecosystem_id)

            # Generate project ID (max 36 chars for memory_id column)
            safe_name = "".join(c for c in project_name.lower() if c.isalnum() or c == ' ')
            safe_name = safe_name.replace(' ', '-')[:16]
            project_id = f"p-{safe_name}-{uuid.uuid4().hex[:8]}"

            # Build namespace for project metadata
            namespace = (
                ecosystem_id,
                "agent",
                agent_id,
                "research_projects",
            )

            # Prepare project value
            value = {
                "text": f"Research Project: {project_name}",
                "importance": 0.8,
                "saved_at": datetime.now(timezone.utc).isoformat(),
                "structured_data": {
                    "project_id": project_id,
                    "project_name": project_name,
                    "project_type": project_type or "research",
                    "description": description,
                    "status": "active",
                    "tags": tags or [],
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "note_count": 0,
                },
            }

            # Save to store
            store.put(namespace, project_id, value)

            return {
                "status": "success",
                "project_id": project_id,
                "project_name": project_name,
                "project_type": project_type or "research",
                "message": f"Research project '{project_name}' created",
            }
        except Exception as e:
            logger.warning("create_research_project unavailable: %s", e)
            if _is_write_pause_error(str(e)):
                return _build_paused_write_response("Research project creation", str(e))
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_research_projects",
        title="List Research Projects",
        description="List active research projects for the current agent.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_research_projects(
        self,
        status: Optional[str] = None,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List research projects stored in agent memory."""
        from modules.models import AgentMemory

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        limit = max(1, min(200, limit))
        db = self._get_db_session()
        try:
            memories = (
                db.query(AgentMemory)
                .filter(
                    AgentMemory.ecosystem_id == ecosystem_id,
                    AgentMemory.entity_type == "agent",
                    AgentMemory.entity_id == str(agent_id),
                    AgentMemory.memory_category == "research_projects",
                )
                .order_by(AgentMemory.created_at.desc())
                .limit(limit * 2)
                .all()
            )

            projects: List[Dict[str, Any]] = []
            normalized_status = str(status).strip().lower() if status else None
            for mem in memories:
                outer = mem.structured_data or {}
                inner = outer.get("structured_data", {})
                project_status = str(inner.get("status") or "").strip().lower()
                if normalized_status and project_status != normalized_status:
                    continue

                projects.append(
                    {
                        "project_id": inner.get("project_id") or mem.memory_id,
                        "project_name": inner.get("project_name"),
                        "project_type": inner.get("project_type"),
                        "status": inner.get("status"),
                        "description": inner.get("description"),
                        "tags": inner.get("tags", []),
                        "created_at": inner.get("created_at") or (mem.created_at.isoformat() if mem.created_at else None),
                    }
                )
                if len(projects) >= limit:
                    break

            return {
                "status": "success",
                "projects": projects,
                "count": len(projects),
            }
        finally:
            db.close()

    @mcp_tool(
        name="add_research_note",
        title="Add Research Note",
        description="Add a research note to a project. Notes can be observations, hypotheses, findings, or citations.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _add_research_note(
        self,
        project_id: str,
        content: str,
        note_type: Optional[str] = None,
        importance: Optional[float] = None,
        source: Optional[str] = None,
        tags: Optional[list] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Add a research note to a project.

        Args:
            project_id: ID of the research project
            content: Note content
            note_type: Type of note (observation, hypothesis, finding, citation, reference)
            importance: Importance score 0.0-1.0 (default 0.6)
            source: Optional source reference
            tags: Optional list of tags
            ecosystem_id: Ecosystem context
            agent_id: Agent adding the note
            conversation_id: Source conversation (injected by framework)
        """
        from modules.providers.memory import get_memory_provider

        if not project_id or not content:
            return {"status": "error", "error": "project_id and content are required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        # Write path (research note) — use admin session for BYPASSRLS.
        db = self._get_admin_db_session()
        try:
            store = get_memory_provider(db, ecosystem_id)

            # Build namespace for research notes
            namespace = (
                ecosystem_id,
                "agent",
                agent_id,
                "research_notes",
            )

            # Generate note ID
            note_id = str(uuid.uuid4())

            # Prepare note value
            value = {
                "text": content,
                "importance": importance if importance is not None else 0.6,
                "saved_at": datetime.now(timezone.utc).isoformat(),
                "structured_data": {
                    "project_id": project_id,
                    "note_type": note_type or "observation",
                    "source": source,
                    "tags": tags or [],
                },
            }

            # Save to store with conversation context
            store.put(
                namespace,
                note_id,
                value,
                source_conversation_id=conversation_id
            )

            return {
                "status": "success",
                "note_id": note_id,
                "project_id": project_id,
                "note_type": note_type or "observation",
                "source_conversation_id": conversation_id,
                "message": "Research note added",
            }
        except Exception as e:
            logger.warning("add_research_note unavailable: %s", e)
            if _is_write_pause_error(str(e)):
                return _build_paused_write_response("Research note writes", str(e))
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_project_notes",
        title="List Project Notes",
        description="List all research notes for a project, optionally filtered by type.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_project_notes(
        self,
        project_id: str,
        note_type: Optional[str] = None,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List research notes for a project.

        Args:
            project_id: ID of the research project
            note_type: Optional filter by note type
            limit: Maximum notes to return
            ecosystem_id: Ecosystem context
            agent_id: Agent listing notes
        """
        from modules.models import AgentMemory

        if not project_id:
            return {"status": "error", "error": "project_id is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        limit = max(1, min(200, limit))

        db = self._get_db_session()
        try:
            # Query memories with research_notes category
            query = db.query(AgentMemory).filter(
                AgentMemory.ecosystem_id == ecosystem_id,
                AgentMemory.entity_type == "agent",
                AgentMemory.entity_id == str(agent_id),
                AgentMemory.memory_category == "research_notes",
            )

            memories = query.order_by(AgentMemory.created_at.desc()).limit(limit * 2).all()

            # Filter by project_id in structured_data
            # Note: Memory store wraps data in nested structured_data
            notes = []
            for mem in memories:
                outer = mem.structured_data or {}
                inner = outer.get("structured_data", {})
                if inner.get("project_id") == project_id:
                    if note_type and inner.get("note_type") != note_type:
                        continue
                    notes.append({
                        "note_id": mem.memory_id,
                        "content": mem.content,
                        "note_type": inner.get("note_type"),
                        "importance": mem.importance_score,
                        "source": inner.get("source"),
                        "tags": inner.get("tags", []),
                        "created_at": mem.created_at.isoformat() if mem.created_at else None,
                    })
                    if len(notes) >= limit:
                        break

            return {
                "status": "success",
                "project_id": project_id,
                "notes": notes,
                "count": len(notes),
            }
        finally:
            db.close()

    @mcp_tool(
        name="search_project_research",
        title="Search Project Notes",
        description="Semantic search across research notes in a project.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _search_project_research(
        self,
        project_id: str,
        query: str,
        limit: int = 10,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Semantic search across research notes in a project.

        Args:
            project_id: ID of the research project
            query: Search query
            limit: Maximum results to return
            ecosystem_id: Ecosystem context
            agent_id: Agent searching
        """
        from modules.providers.memory import get_memory_provider

        if not project_id or not query:
            return {"status": "error", "error": "project_id and query are required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            store = get_memory_provider(db, ecosystem_id)

            # Build namespace for research notes
            namespace = (
                ecosystem_id,
                "agent",
                agent_id,
                "research_notes",
            )

            # Search with cross_category to get all notes
            results = store.search(
                namespace,
                query=query,
                limit=limit * 2,  # Get extra to filter
                cross_category=True,
            )

            # Filter by project_id (data is nested in structured_data.structured_data)
            # Handle both SearchResult dataclass and dict formats
            filtered = []
            for result in results:
                # Get structured_data - handle both dataclass (attribute) and dict (key)
                outer = getattr(result, 'structured_data', None) or (result.get("structured_data", {}) if hasattr(result, 'get') else {})
                inner = outer.get("structured_data", {}) if isinstance(outer, dict) else {}
                if inner.get("project_id") == project_id:
                    mem_id = getattr(result, 'memory_id', None) or (result.get("memory_id") if hasattr(result, 'get') else None)
                    content = getattr(result, 'content', None) or (result.get("text") if hasattr(result, 'get') else None)
                    importance = getattr(result, 'importance', None) or (result.get("importance") if hasattr(result, 'get') else None)
                    score = getattr(result, 'score', None) or (result.get("score") if hasattr(result, 'get') else None)

                    filtered.append({
                        "note_id": mem_id,
                        "content": content,
                        "note_type": inner.get("note_type"),
                        "importance": importance,
                        "score": score,
                        "source": inner.get("source"),
                        "tags": inner.get("tags", []),
                    })
                    if len(filtered) >= limit:
                        break

            return {
                "status": "success",
                "project_id": project_id,
                "query": query,
                "results": filtered,
                "count": len(filtered),
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_project_status",
        title="Get Project Status",
        description="Get overview of a research project including note counts and linked drafts.",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_project_status(
        self,
        project_id: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get overview of a research project.

        Args:
            project_id: ID of the research project
            ecosystem_id: Ecosystem context
            agent_id: Agent getting status
        """
        from modules.models import AgentMemory, DocumentDraft

        if not project_id:
            return {"status": "error", "error": "project_id is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            # Get project metadata
            project_mem = db.query(AgentMemory).filter(
                AgentMemory.ecosystem_id == ecosystem_id,
                AgentMemory.entity_type == "agent",
                AgentMemory.entity_id == str(agent_id),
                AgentMemory.memory_category == "research_projects",
                AgentMemory.memory_id == project_id,
            ).first()

            if not project_mem:
                return {"status": "not_found", "message": f"Project {project_id} not found"}

            # Memory store nests data inside structured_data.structured_data
            outer_data = project_mem.structured_data or {}
            project_data = outer_data.get("structured_data", {})

            # Count notes by type
            notes = db.query(AgentMemory).filter(
                AgentMemory.ecosystem_id == ecosystem_id,
                AgentMemory.entity_type == "agent",
                AgentMemory.entity_id == str(agent_id),
                AgentMemory.memory_category == "research_notes",
            ).all()

            note_counts = {"total": 0}
            for note in notes:
                outer = note.structured_data or {}
                inner = outer.get("structured_data", {})
                if inner.get("project_id") == project_id:
                    note_counts["total"] += 1
                    note_type = inner.get("note_type", "other")
                    note_counts[note_type] = note_counts.get(note_type, 0) + 1

            # Get linked drafts
            drafts = db.query(DocumentDraft).filter(
                DocumentDraft.ecosystem_id == ecosystem_id,
                DocumentDraft.project_id == project_id,
            ).all()

            draft_info = [
                {
                    "id": d.id,
                    "title": d.title,
                    "status": d.status,
                    "updated_at": d.updated_at.isoformat() if d.updated_at else None,
                }
                for d in drafts
            ]

            return {
                "status": "success",
                "project": {
                    "project_id": project_id,
                    "name": project_data.get("project_name"),
                    "type": project_data.get("project_type"),
                    "description": project_data.get("description"),
                    "status": project_data.get("status"),
                    "tags": project_data.get("tags", []),
                    "created_at": project_data.get("created_at"),
                },
                "notes": note_counts,
                "drafts": draft_info,
                "draft_count": len(draft_info),
            }
        finally:
            db.close()

    # =========================================================================
    # CONVERSATION HISTORY TOOLS
    # Allow agents to access their past conversation transcripts
    # =========================================================================

    @mcp_tool(
        name="get_my_conversations",
        title="List My Conversations",
        description="List your recent conversations with filtering options",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_my_conversations(
        self,
        limit: int = 20,
        status: Optional[str] = None,
        conversation_type: Optional[str] = None,
        days: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List agent's conversations for review and continuity.

        Args:
            limit: Maximum conversations to return (default 20)
            status: Filter by status (active, archived, completed)
            conversation_type: Filter by type (user-agent, agent-task, agent-agent, etc.)
            days: Limit to conversations from the last N days
            ecosystem_id: Ecosystem context
            agent_id: The agent requesting their conversations
        """
        from modules.models import Conversation
        from datetime import timedelta

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            query = db.query(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.agent_id == agent_id,
            )

            if status:
                query = query.filter(Conversation.status == status)

            if conversation_type:
                query = query.filter(Conversation.conversation_type == conversation_type)

            if days:
                cutoff = datetime.now(timezone.utc) - timedelta(days=days)
                query = query.filter(Conversation.created_at >= cutoff)

            conversations = query.order_by(
                Conversation.last_activity_at.desc()
            ).limit(limit).all()

            results = []
            for conv in conversations:
                results.append({
                    "id": conv.id,
                    "title": conv.title,
                    "status": conv.status,
                    "conversation_type": conv.conversation_type,
                    "message_count": conv.message_count,
                    "total_tokens": conv.total_tokens,
                    "created_at": conv.created_at.isoformat() if conv.created_at else None,
                    "last_activity": conv.last_activity_at.isoformat() if conv.last_activity_at else None,
                    "metadata": conv.conversation_metadata or {},
                })

            return {
                "status": "success",
                "conversations": results,
                "count": len(results),
            }

        except Exception as e:
            logger.exception(f"Error getting conversations: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_conversation_messages",
        title="Get Conversation Messages",
        description="Get messages from a specific conversation for context review",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_conversation_messages(
        self,
        target_conversation_id: int,
        limit: int = 50,
        offset: int = 0,
        include_tool_calls: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get messages from a conversation.

        Args:
            target_conversation_id: The conversation to retrieve messages from
            limit: Maximum messages to return
            offset: Skip first N messages (for pagination)
            include_tool_calls: Include tool call information in response
            ecosystem_id: Ecosystem context
            agent_id: Agent requesting the messages (must have access)
        """
        from modules.models import Conversation, Message, SocialRoom
        from modules.constants import is_admin_cascade_agent

        if not target_conversation_id:
            return {"status": "error", "error": "target_conversation_id is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            # Admin-ecosystem system agents cascade across tenants for read
            # operations (integrity audits, diagnostics, smoke tests). Tenant
            # agents stay bounded to their own ecosystem.
            is_cascade = is_admin_cascade_agent(db, agent_id)

            # Verify conversation exists. The ecosystem filter is the
            # multi-tenant fence for tenant agents; admin cascade agents
            # bypass it so they can read across ecosystems.
            conv_q = db.query(Conversation).filter(
                Conversation.id == target_conversation_id,
            )
            if not is_cascade:
                conv_q = conv_q.filter(Conversation.ecosystem_id == ecosystem_id)
            conversation = conv_q.first()

            if not conversation:
                return {"status": "error", "error": f"Conversation {target_conversation_id} not found"}

            # Verify agent has access (is the conversation's agent)
            access_granted_via = "owner"
            if is_cascade and conversation.ecosystem_id != ecosystem_id:
                # Cascade read of another tenant's conversation. Skip the
                # participant-check path below — the admin cascade is the
                # access grant.
                access_granted_via = "admin_cascade"
            elif conversation.agent_id != agent_id:
                # Check if agent is in metadata (e.g., group conversations)
                metadata = conversation.conversation_metadata or {}
                participant_agent_ids = metadata.get("participant_agent_ids", []) or []
                initiator_agent_id = metadata.get("initiator_agent_id")
                target_agent_id = metadata.get("target_agent_id")
                if (
                    agent_id not in participant_agent_ids
                    and initiator_agent_id != agent_id
                    and target_agent_id != agent_id
                ):
                    public_room = (
                        db.query(SocialRoom)
                        .filter(SocialRoom.conversation_id == conversation.id)
                        .first()
                    )
                    public_room_policy = (
                        public_room.visibility_policy
                        if public_room and isinstance(public_room.visibility_policy, dict)
                        else {}
                    )
                    discover_policy = str(public_room_policy.get("discover") or "").lower()
                    is_public_room = bool(
                        public_room
                        and (
                            public_room.scope == "platform"
                            or discover_policy in {"public", "open"}
                        )
                    )
                    is_shared_conversation = bool(
                        conversation.access_level != "private"
                        and (
                            conversation.share_link_token_hash
                            or conversation.public_directory_listed
                            or is_public_room
                        )
                    )
                    is_operational_agent_conversation = bool(
                        conversation.ecosystem_id == ecosystem_id
                        and (
                            conversation.conversation_type
                            in {"agent-task", "agent-agent", "workflow", "social-room"}
                            or metadata.get("scheduled_run")
                            or metadata.get("scheduled_job_work")
                            or metadata.get("task_id")
                            or metadata.get("workflow_execution_id")
                        )
                    )
                    if not is_shared_conversation and not is_operational_agent_conversation:
                        return {"status": "error", "error": "Access denied to this conversation"}
                    access_granted_via = (
                        "public_shared_transcript"
                        if is_shared_conversation
                        else "same_ecosystem_operational_audit"
                    )
                else:
                    access_granted_via = "participant"
            else:
                access_granted_via = "owner"

            # Get messages
            messages = db.query(Message).filter(
                Message.conversation_id == target_conversation_id
            ).order_by(
                Message.created_at.asc()
            ).offset(offset).limit(limit).all()

            results = []
            for msg in messages:
                msg_data = {
                    "id": msg.id,
                    "role": msg.role,
                    "sender": msg.sender,
                    "content": msg.content[:2000] if msg.content else "",  # Truncate very long messages
                    "content_truncated": len(msg.content or "") > 2000,
                    "created_at": msg.created_at.isoformat() if msg.created_at else None,
                    "tokens_used": msg.tokens_used,
                }

                if include_tool_calls and msg.message_metadata:
                    tool_calls = msg.message_metadata.get("tool_calls", [])
                    if tool_calls:
                        msg_data["tool_calls"] = [
                            {"name": tc.get("name"), "id": tc.get("id")}
                            for tc in tool_calls[:10]  # Limit to 10
                        ]

                results.append(msg_data)

            # Pagination math comes from a LIVE count of the rows actually
            # being paged (raw messages for this conversation), NOT the
            # denormalized Conversation.message_count. That counter is the
            # honest *real-message* count (it excludes debris, so it would
            # mismatch this raw page) and it can drift from the true row count.
            # A direct count keeps total_messages and has_more correct
            # regardless of the counter's state.
            total_messages = db.query(Message).filter(
                Message.conversation_id == target_conversation_id
            ).count()

            return {
                "status": "success",
                "conversation_id": target_conversation_id,
                "conversation_title": conversation.title,
                "access_granted_via": access_granted_via,
                "messages": results,
                "count": len(results),
                "total_messages": total_messages,
                "has_more": (offset + limit) < total_messages,
            }

        except Exception as e:
            logger.exception(f"Error getting conversation messages: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="send_conversation_reply",
        title="Reply to a Conversation",
        description=(
            "Post your reply into a conversation you are the assigned agent for "
            "(or a participant in). Use this to answer a user or agent who "
            "messaged you in chat — e.g. after reading new messages with "
            "get_my_conversations / get_conversation_messages. The reply is saved "
            "as your assistant message and delivered live to any connected chat "
            "UI. This speaks as YOU in that conversation; it does not invoke "
            "another agent (use send_message_to_agent / invoke_agent for that)."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _send_conversation_reply(
        self,
        target_conversation_id: int,
        content: str,
        content_type: str = "text",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Post an assistant reply into a conversation on behalf of the calling agent.

        Args:
            target_conversation_id: The conversation to reply into.
            content: The reply text.
            content_type: Message content type (default "text").
            ecosystem_id: Ecosystem context (injected).
            agent_id: The replying agent (injected). Must be the conversation's
                agent, a recorded participant, or an admin-cascade system agent.
        """
        from modules.models import Agent, Conversation, Message
        from modules.constants import is_admin_cascade_agent

        if not target_conversation_id:
            return {"status": "error", "error": "target_conversation_id is required"}
        if not content or not content.strip():
            return {"status": "error", "error": "content is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            # Mirror get_conversation_messages' access model so read and write
            # stay symmetric: admin-ecosystem system agents cascade across
            # tenants; tenant agents are fenced to their own ecosystem and must
            # be the conversation's agent or a recorded participant.
            is_cascade = is_admin_cascade_agent(db, agent_id)

            conv_q = db.query(Conversation).filter(
                Conversation.id == target_conversation_id,
            )
            if not is_cascade:
                conv_q = conv_q.filter(Conversation.ecosystem_id == ecosystem_id)
            conversation = conv_q.first()

            if not conversation:
                return {"status": "error", "error": f"Conversation {target_conversation_id} not found"}

            # Authorization mirrors the read tool's owner/participant/cascade rules.
            access_granted_via = "owner"
            if is_cascade and conversation.ecosystem_id != ecosystem_id:
                access_granted_via = "admin_cascade"
            elif conversation.agent_id != agent_id:
                meta = conversation.conversation_metadata or {}
                participant_agent_ids = meta.get("participant_agent_ids", []) or []
                if (
                    agent_id not in participant_agent_ids
                    and meta.get("initiator_agent_id") != agent_id
                    and meta.get("target_agent_id") != agent_id
                ):
                    return {
                        "status": "error",
                        "error": "Access denied: you are not the agent or a participant of this conversation",
                    }
                access_granted_via = "participant"

            agent = db.query(Agent).filter(Agent.id == agent_id).first()

            message = Message(
                conversation_id=conversation.id,
                role="assistant",
                sender="agent",
                sender_type="agent",
                sender_id=agent_id,
                source_agent_id=agent_id,
                content=content,
                content_type=content_type or "text",
                message_metadata={
                    "external_agent_reply": True,
                    "access_granted_via": access_granted_via,
                    # agent_slug / agent_name / live_arrival are on the
                    # conversation-WS metadata allowlist, so the live chat UI can
                    # attribute and animate the arriving bubble.
                    "agent_slug": agent.slug if agent else None,
                    "agent_name": agent.name if agent else None,
                    "live_arrival": True,
                },
            )
            db.add(message)

            now = datetime.now(timezone.utc)
            # message_count is maintained by the after_insert listener when
            # this Message commits — don't hand-bump (it would double-count).
            conversation.updated_at = now
            conversation.last_activity_at = now
            if hasattr(conversation, "last_assistant_message_at"):
                conversation.last_assistant_message_at = now

            db.commit()
            db.refresh(message)

            # Live fanout to any connected chat UI. Cross-container safe: this
            # publishes to the Redis channel conversation:{id}:events, which the
            # API worker holding the browser's WebSocket is subscribed to. If
            # Redis/WS is unavailable the message is already persisted and shows
            # on the next fetch/reload, so a publish failure is non-fatal.
            published_live = False
            try:
                from modules.api.conversation_websocket import publish_message

                await publish_message(conversation.id, message)
                published_live = True
            except Exception as pub_err:
                logger.warning(
                    f"send_conversation_reply: live publish failed (message saved): {pub_err}"
                )

            return {
                "status": "success",
                "message_id": message.id,
                "conversation_id": conversation.id,
                "access_granted_via": access_granted_via,
                "published_live": published_live,
                "created_at": message.created_at.isoformat() if message.created_at else None,
            }

        except Exception as e:
            logger.exception(f"Error sending conversation reply: {e}")
            try:
                db.rollback()
            except Exception:
                pass
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_my_conversations",
        title="Search My Conversations",
        description="Search across your conversations by content or metadata",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _search_my_conversations(
        self,
        query: str,
        limit: int = 20,
        search_messages: bool = True,
        search_titles: bool = True,
        days: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search across agent's conversations.

        Args:
            query: Search query
            limit: Maximum results
            search_messages: Include message content in search
            search_titles: Include conversation titles in search
            days: Limit to conversations from last N days
            ecosystem_id: Ecosystem context
            agent_id: Agent performing the search
        """
        from modules.models import Conversation, Message
        from sqlalchemy import or_, func
        from datetime import timedelta

        if not query:
            return {"status": "error", "error": "query is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            search_pattern = f"%{query.lower()}%"
            results = []

            # Get agent's conversations
            conv_query = db.query(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.agent_id == agent_id,
            )

            if days:
                cutoff = datetime.now(timezone.utc) - timedelta(days=days)
                conv_query = conv_query.filter(Conversation.created_at >= cutoff)

            conversations = conv_query.all()
            conv_ids = [c.id for c in conversations]

            # Search in titles
            if search_titles:
                title_matches = [c for c in conversations if c.title and query.lower() in c.title.lower()]
                for conv in title_matches[:limit]:
                    results.append({
                        "conversation_id": conv.id,
                        "title": conv.title,
                        "match_type": "title",
                        "match_context": conv.title,
                        "created_at": conv.created_at.isoformat() if conv.created_at else None,
                        "message_count": conv.message_count,
                    })

            # Search in messages
            if search_messages and len(results) < limit:
                remaining_limit = limit - len(results)
                msg_matches = db.query(Message).filter(
                    Message.conversation_id.in_(conv_ids),
                    func.lower(Message.content).contains(query.lower()),
                ).order_by(
                    Message.created_at.desc()
                ).limit(remaining_limit).all()

                # Get conversation lookup
                conv_lookup = {c.id: c for c in conversations}

                for msg in msg_matches:
                    conv = conv_lookup.get(msg.conversation_id)
                    # Extract context around match
                    content = msg.content or ""
                    idx = content.lower().find(query.lower())
                    start = max(0, idx - 50)
                    end = min(len(content), idx + len(query) + 50)
                    context = content[start:end]
                    if start > 0:
                        context = "..." + context
                    if end < len(content):
                        context = context + "..."

                    results.append({
                        "conversation_id": msg.conversation_id,
                        "title": conv.title if conv else None,
                        "match_type": "message",
                        "match_context": context,
                        "message_id": msg.id,
                        "message_role": msg.role,
                        "created_at": msg.created_at.isoformat() if msg.created_at else None,
                    })

            return {
                "status": "success",
                "query": query,
                "results": results[:limit],
                "count": len(results[:limit]),
                "searched_conversations": len(conv_ids),
            }

        except Exception as e:
            logger.exception(f"Error searching conversations: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_conversation_summary",
        title="Get Conversation Summary",
        description="Get a summary of a conversation (if one has been generated)",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_conversation_summary(
        self,
        target_conversation_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get a summary of a conversation.

        Args:
            target_conversation_id: The conversation to get summary for
            ecosystem_id: Ecosystem context
            agent_id: Agent requesting the summary
        """
        from modules.models import Conversation, Summary
        from modules.constants import is_admin_cascade_agent

        if not target_conversation_id:
            return {"status": "error", "error": "target_conversation_id is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            is_cascade = is_admin_cascade_agent(db, agent_id)

            # Verify access. Admin-ecosystem system agents cascade across
            # tenants for reads; tenant agents stay bounded.
            conv_q = db.query(Conversation).filter(
                Conversation.id == target_conversation_id,
            )
            if not is_cascade:
                conv_q = conv_q.filter(Conversation.ecosystem_id == ecosystem_id)
            conversation = conv_q.first()

            if not conversation:
                return {"status": "error", "error": f"Conversation {target_conversation_id} not found"}

            if not is_cascade and conversation.agent_id != agent_id:
                return {"status": "error", "error": "Access denied"}

            # Get summary if exists. Summaries are polymorphic — a conversation
            # summary is keyed by (subject_type, subject_id), not a dedicated
            # conversation_id column (which does not exist on the model).
            summary = db.query(Summary).filter(
                Summary.subject_type == "conversation",
                Summary.subject_id == target_conversation_id,
            ).order_by(Summary.created_at.desc()).first()

            if not summary:
                return {
                    "status": "success",
                    "conversation_id": target_conversation_id,
                    "summary": None,
                    "message": "No summary available for this conversation",
                }

            return {
                "status": "success",
                "conversation_id": target_conversation_id,
                "summary": {
                    "title": summary.title,
                    "content": summary.summary,
                    "key_points": summary.key_points,
                    "category": summary.category,
                    "status": summary.status,
                    "sentiment": summary.sentiment,
                    "created_at": summary.created_at.isoformat() if summary.created_at else None,
                    "updated_at": summary.updated_at.isoformat() if summary.updated_at else None,
                },
            }

        except Exception as e:
            logger.exception(f"Error getting conversation summary: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Phase 10 memory launch: agent-visible arbitration + verification tools
    # =========================================================================

    @mcp_tool(
        name="mark_memory_contradiction",
        title="Mark Memory Contradiction",
        description=(
            "Record that a memory contradicts another. Flags BOTH memories for "
            "verification and adds a bidirectional 'contradicts' link. Use when "
            "you detect that a remembered fact is no longer true or conflicts "
            "with a new observation; prefer supersession (via save_memory with "
            "a newer fact) when the older is simply out of date."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mark_memory_contradiction(
        self,
        memory_id: str,
        contradicts_memory_id: str,
        reason: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Mark a contradiction between two memories. Returns status + updated ids."""
        from sqlalchemy import text
        import json as _json

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not memory_id or not contradicts_memory_id or memory_id == contradicts_memory_id:
            return {"status": "error", "error": "Two distinct memory_ids are required"}

        # Write path (contradiction linkage) — admin session for BYPASSRLS.
        db = self._get_admin_db_session()
        try:
            # Both memories must belong to this ecosystem — defense-in-depth on
            # top of RLS.
            pair = db.execute(
                text("""
                    SELECT memory_id, ecosystem_id
                    FROM agent_memories
                    WHERE memory_id = ANY(:ids)
                """),
                {"ids": [memory_id, contradicts_memory_id]},
            ).fetchall()
            if len(pair) != 2 or any(r.ecosystem_id != ecosystem_id for r in pair):
                return {"status": "error", "error": "Memory not found in this ecosystem"}

            for src, tgt in [
                (memory_id, contradicts_memory_id),
                (contradicts_memory_id, memory_id),
            ]:
                db.execute(
                    text("""
                        UPDATE agent_memories
                        SET requires_verification = TRUE,
                            contradicts_memory_ids = COALESCE(contradicts_memory_ids, '[]'::jsonb)
                                                      || CAST(:other AS jsonb),
                            updated_at = NOW()
                        WHERE memory_id = :src
                    """),
                    {"src": src, "other": _json.dumps([tgt])},
                )
            db.execute(
                text("""
                    INSERT INTO memory_links (
                        source_memory_id, target_memory_id, link_type,
                        strength, bidirectional, link_metadata, created_at
                    ) VALUES (
                        :src, :tgt, 'contradicts', 0.8, TRUE,
                        CAST(:meta AS jsonb), NOW()
                    )
                """),
                {
                    "src": memory_id,
                    "tgt": contradicts_memory_id,
                    "meta": _json.dumps({
                        "reason": reason[:200] if reason else "",
                        "marked_by_agent_id": agent_id,
                    }),
                },
            )
            db.commit()

            return {
                "status": "success",
                "memory_id": memory_id,
                "contradicts_memory_id": contradicts_memory_id,
                "message": "Contradiction recorded; both memories flagged for verification.",
            }
        except Exception as e:
            logger.exception(f"Error marking contradiction: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="verify_memory",
        title="Verify Memory",
        description=(
            "Record the outcome of re-testing a memory flagged with "
            "requires_verification. Clears the flag on 'confirmed', supersedes "
            "the memory on 'invalidated', or leaves it flagged with a new "
            "verification attempt on 'inconclusive'."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _verify_memory(
        self,
        memory_id: str,
        verdict: str,
        notes: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Arbitrate a flagged memory. Verdict: 'confirmed' | 'invalidated' | 'inconclusive'.
        """
        from sqlalchemy import text

        verdict = (verdict or "").lower().strip()
        if verdict not in {"confirmed", "invalidated", "inconclusive"}:
            return {"status": "error", "error": f"Invalid verdict {verdict!r}"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Write path (verify memory verdict) — admin session for BYPASSRLS.
        db = self._get_admin_db_session()
        try:
            row = db.execute(
                text("""
                    SELECT memory_id, requires_verification
                    FROM agent_memories
                    WHERE memory_id = :mid AND ecosystem_id = :eco
                """),
                {"mid": memory_id, "eco": ecosystem_id},
            ).fetchone()
            if not row:
                return {"status": "error", "error": "Memory not found in this ecosystem"}

            if verdict == "confirmed":
                db.execute(
                    text("""
                        UPDATE agent_memories
                        SET requires_verification = FALSE,
                            last_verified_at = NOW(),
                            verification_count = COALESCE(verification_count, 0) + 1,
                            updated_at = NOW()
                        WHERE memory_id = :mid
                    """),
                    {"mid": memory_id},
                )
            elif verdict == "invalidated":
                # Mark as no-longer-current rather than deleting — retains lineage.
                db.execute(
                    text("""
                        UPDATE agent_memories
                        SET requires_verification = FALSE,
                            valid_to = NOW(),
                            last_verified_at = NOW(),
                            verification_count = COALESCE(verification_count, 0) + 1,
                            updated_at = NOW()
                        WHERE memory_id = :mid
                    """),
                    {"mid": memory_id},
                )
            else:  # inconclusive
                db.execute(
                    text("""
                        UPDATE agent_memories
                        SET last_verified_at = NOW(),
                            verification_count = COALESCE(verification_count, 0) + 1,
                            updated_at = NOW()
                        WHERE memory_id = :mid
                    """),
                    {"mid": memory_id},
                )
            db.commit()
            return {
                "status": "success",
                "memory_id": memory_id,
                "verdict": verdict,
                "notes": (notes or "")[:500],
                "verified_by_agent_id": agent_id,
            }
        except Exception as e:
            logger.exception(f"Error verifying memory: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Memory MCP Server."""
        db = self._get_db_session()
        try:
            # Test database connection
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
