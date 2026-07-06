"""
Hybrid retrieval pipeline for LaborForge memory.

Design (2026 best practice):
  1. Generate query embedding.
  2. Dense candidate set via VectorIndex (ANN, ~50 hits).
  3. Lexical candidate set via tsvector + pg_trgm (~50 hits).
  4. Reciprocal Rank Fusion (RRF) to merge ranked lists into one ordering.
  5. Load full memory rows for the top N fused candidates.
  6. Optional cross-encoder rerank (Phase 2 reranker provider).
  7. Record a RetrievalMetric row.
  8. Return memories with final scores + metadata.

Temporal awareness: callers can pass `as_of` to reconstruct "what was true at
timestamp X". The vector index and the lexical SQL both respect valid_from/
valid_to when set.

Multi-tenancy: every SQL query includes `ecosystem_id =`; RLS enforces
isolation at the DB. The caller's session must have app.ecosystem_id set (which
the RLS middleware handles automatically for API requests).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Embedding-failure reasons that are NOT degradations: the operator has
# deliberately configured lexical-only retrieval (administratively disabled
# embeddings, or no embedding model configured for the ecosystem), or the
# caller passed empty text. In those cases lexical-only is the intended
# steady state — flagging the result degraded would cry wolf. Any OTHER
# failure (provider call_failed / empty_response, or an unrecognized error)
# means the embedding pipeline broke and the result is genuinely degraded.
# Reason strings come from modules.services.embedding_service.EmbeddingResult.
_INTENTIONAL_EMBEDDING_REASONS = frozenset({"disabled", "no_model", "empty_input"})


# Module-level tracer. The telemetry module guarantees this is always a valid
# tracer (no-op when telemetry isn't initialized, so calls are safe to make
# unconditionally). All new spans are children of whatever parent span is
# currently active (FastAPI auto-instrumentation wraps API requests, Celery
# task context wraps background work) — no manual propagation required.
try:
    from modules.telemetry import get_tracer
    _tracer = get_tracer(__name__)
except Exception:  # pragma: no cover — defensive fallback for tooling/tests
    import opentelemetry.trace as _ot
    _tracer = _ot.get_tracer(__name__)


# -----------------------------------------------------------------------------
# Result types
# -----------------------------------------------------------------------------

@dataclass(slots=True)
class RetrievedMemory:
    """One retrieved memory with all scores from the pipeline."""
    memory_id: str
    content: str
    score: float                    # final score (rerank score if reranked, else fused score)
    fused_score: float              # RRF score
    dense_score: Optional[float]    # cosine similarity (if vector hit)
    lexical_score: Optional[float]  # tsvector rank (if lexical hit)
    rerank_score: Optional[float]
    importance_score: float
    category: str
    memory_type: Optional[str]
    about_entity_type: Optional[str]
    about_entity_id: Optional[int]
    is_institutional: bool
    created_at: Optional[datetime]
    updated_at: Optional[datetime]
    valid_from: Optional[datetime]
    valid_to: Optional[datetime]
    structured_data: Optional[Dict[str, Any]] = None
    source_conversation_id: Optional[int] = None
    source_message_id: Optional[int] = None
    # Multi-agent authoring initiative, Phase 0: scope + creator provenance.
    conversation_id: Optional[int] = None
    creator_agent_id: Optional[int] = None
    accessed_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Compatibility shape for the existing memory_store callers."""
        return {
            "id": self.memory_id,
            "memory_id": self.memory_id,
            "text": self.content,
            "data": self.structured_data,
            "score": self.score,
            "fused_score": self.fused_score,
            "dense_score": self.dense_score,
            "lexical_score": self.lexical_score,
            "rerank_score": self.rerank_score,
            "importance": self.importance_score,
            "category": self.category,
            "memory_type": self.memory_type,
            "about_entity_type": self.about_entity_type,
            "about_entity_id": self.about_entity_id,
            "is_institutional": self.is_institutional,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "valid_from": self.valid_from.isoformat() if self.valid_from else None,
            "valid_to": self.valid_to.isoformat() if self.valid_to else None,
            "accessed_count": self.accessed_count,
            "source_conversation_id": self.source_conversation_id,
            "source_message_id": self.source_message_id,
            "conversation_id": self.conversation_id,
            "creator_agent_id": self.creator_agent_id,
        }


@dataclass(slots=True)
class RetrievalResult:
    """Full retrieval output — the memories plus observability metadata."""
    memories: List[RetrievedMemory]
    duration_ms: int
    candidates_scanned: int
    top_similarity: Optional[float]
    rerank_uplift: Optional[float]
    mode: str                 # 'hybrid' | 'dense' | 'lexical'
    reranker_used: Optional[str]
    cache_hit: bool = False
    used_as_of: bool = False
    embedding_ms: Optional[int] = None
    rerank_ms: Optional[int] = None
    # Honesty signal (mirrors the RAG SearchResponse.degraded pattern from
    # PR #741). When the query embedding genuinely fails — provider down,
    # exhausted (the live openrouter 402), timeout — the dense leg is
    # skipped and retrieval silently degrades to lexical-only. A
    # semantically-matching-but-not-lexically-matching query then returns
    # zero memories that read as "nothing is stored" to the caller, when
    # the truth is "semantic search is broken right now". ``degraded=True``
    # says so; ``degradation_reason`` carries the human summary. NOT set
    # for administratively-disabled / unconfigured embeddings (reason
    # ``disabled`` / ``no_model``): there lexical-only is the intended
    # steady state, not an outage, so flagging every recall degraded would
    # cry wolf. ``mode`` already distinguishes the lexical fallback for
    # callers that want that nuance.
    degraded: bool = False
    degradation_reason: Optional[str] = None


# -----------------------------------------------------------------------------
# Pipeline configuration — the knobs
# -----------------------------------------------------------------------------

@dataclass(slots=True)
class RetrievalConfig:
    """Tunable per-call. Defaults match the 2026 guidance."""
    # Over-fetch from each retriever; RRF combines and trims to final_limit.
    dense_k: int = 50
    lexical_k: int = 50
    # RRF constant — higher dampens rank differences; 60 is the canonical value
    # from Cormack/Clarke/Büttcher 2009.
    rrf_k: int = 60
    # Candidates we actually load rows for (rerank input size cap).
    fusion_cap: int = 30
    # Whether to apply importance_score as a tiebreaker in RRF.
    apply_importance_weight: bool = True
    # Final result count the caller will see.
    final_limit: int = 5
    # Minimum fused score to survive (pre-rerank filter).
    min_fused_score: float = 0.0
    # Whether to update accessed_count + importance on hit.
    update_access_stats: bool = True


# -----------------------------------------------------------------------------
# Core pipeline
# -----------------------------------------------------------------------------

class HybridRetriever:
    """
    End-to-end hybrid retriever for agent_memories.

    One retriever per (session, ecosystem). Lightweight — holds no state beyond
    its dependencies. Thread-safe if the underlying `db` session is thread-safe
    (it usually isn't — use one retriever per request).
    """

    def __init__(
        self,
        *,
        db: Session,
        ecosystem_id: int,
        embedder,                      # callable: str -> List[float]
        vector_index=None,             # BaseVectorIndex (lazy-created if None)
        reranker=None,                 # BaseRerankProvider (lazy-created if None)
        agent_override: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._embedder = embedder
        self._vector_index = vector_index
        self._reranker = reranker
        self._agent_override = agent_override

    # ---- dependency lazy-init ------------------------------------------------

    def _get_vector_index(self):
        if self._vector_index is None:
            from modules.providers.memory.vector_index import get_vector_index
            self._vector_index = get_vector_index(self.db, self.ecosystem_id)
        return self._vector_index

    def _get_reranker(self):
        if self._reranker is None:
            from modules.providers.memory.reranker import get_reranker
            self._reranker = get_reranker(
                self.db, self.ecosystem_id, self._agent_override,
            )
        return self._reranker

    # ---- public API ----------------------------------------------------------

    def retrieve(
        self,
        *,
        query: str,
        filters: Dict[str, Any],
        limit: int = 5,
        as_of: Optional[datetime] = None,
        config: Optional[RetrievalConfig] = None,
    ) -> RetrievalResult:
        """
        Run the hybrid pipeline and return fully-scored memories.

        Args:
            query: Natural language query.
            filters: Push-down filters (ecosystem_id, entity_type, entity_id,
                memory_category, about_entity_*, is_institutional, require_current,
                etc.). See BaseVectorIndex.search for the recognized keys.
            limit: Final number of memories to return.
            as_of: Optional temporal point — reconstructs validity as-of.
            config: Optional RetrievalConfig override.

        Observability:
            Emits a `memory.retrieve` span with nested sub-spans for each
            pipeline stage (embedding_generation, dense_search, lexical_search,
            row_loading, rerank). Attributes use the `laborforge.*` namespace.
            Child spans inherit context so SQLAlchemy auto-instrumented queries
            nest underneath and HTTPX auto-instrumented reranker calls too.
        """
        cfg = config or RetrievalConfig(final_limit=limit)
        cfg.final_limit = limit  # caller's limit wins

        # Open the top-level retrieval span. Everything below is a child,
        # including any SQL (via SQLAlchemy auto-instrumentation) and HTTPX
        # calls (reranker APIs). Keeping this one `with` block scoped to the
        # entire retrieve() body means the span duration equals the true
        # end-to-end retrieval latency the caller experiences.
        with _tracer.start_as_current_span("memory.retrieve") as span:
            span.set_attribute("laborforge.ecosystem_id", self.ecosystem_id)
            span.set_attribute("laborforge.query_length", len(query or ""))
            span.set_attribute("laborforge.limit", int(limit))
            span.set_attribute("laborforge.filter_keys", sorted(list(filters.keys())))
            if as_of is not None:
                span.set_attribute("laborforge.as_of", as_of.isoformat())

            return self._retrieve_inner(
                span=span,
                query=query,
                filters=filters,
                limit=limit,
                as_of=as_of,
                cfg=cfg,
            )

    # Inner method lets us keep the top-level span open across an early return
    # path (no candidates found) without deeply-indented nested with blocks.
    def _retrieve_inner(
        self,
        *,
        span,
        query: str,
        filters: Dict[str, Any],
        limit: int,
        as_of: Optional[datetime],
        cfg: RetrievalConfig,
    ) -> RetrievalResult:
        t0 = time.perf_counter()

        # Always include ecosystem_id in filters — RLS enforces too, but pushing
        # it into the SQL lets the planner pick the right partial index.
        filters = {**filters, "ecosystem_id": self.ecosystem_id}

        # Stage 1: query embedding
        #
        # ``embedding_degraded`` / ``embedding_degradation_reason`` capture
        # whether the dense leg was skipped because the embedding pipeline
        # genuinely broke (vs. was intentionally disabled). They flow into
        # BOTH return sites below so the caller can tell "no semantic match"
        # from "semantic search is down" — see RetrievalResult.degraded.
        embedding_degraded = False
        embedding_degradation_reason: Optional[str] = None
        with _tracer.start_as_current_span("memory.embedding_generation") as emb_span:
            emb_span.set_attribute("laborforge.query_length", len(query or ""))
            t_emb = time.perf_counter()
            try:
                query_embedding = self._embedder(query)
                emb_span.set_attribute("laborforge.embedding_dims", len(query_embedding))
            except Exception as e:  # noqa: BLE001
                emb_span.record_exception(e)
                query_embedding = None
                # Typed embedder failures (EmbeddingUnavailableError) carry a
                # structured ``reason``; a plain exception has none → treat as
                # an unrecognized failure (degraded, the honest default).
                reason = getattr(e, "reason", None)
                detail = getattr(e, "error_detail", None) or str(e)
                if reason in _INTENTIONAL_EMBEDDING_REASONS:
                    # Lexical-only is the configured behaviour here, not an
                    # outage. Record the reason for observability but do NOT
                    # mark the result degraded.
                    emb_span.set_attribute("laborforge.embedding_disabled_reason", str(reason))
                    logger.info(
                        "Query embedding unavailable (reason=%s); retrieval is "
                        "lexical-only by configuration.", reason,
                        extra={"category": "memory_retrieval"},
                    )
                else:
                    embedding_degraded = True
                    embedding_degradation_reason = (
                        f"query embedding failed (reason={reason or 'error'}): {detail}"
                    )
                    emb_span.set_attribute("laborforge.embedding_degraded", True)
                    logger.warning(
                        "Embedding failed; retrieval degraded to lexical-only and "
                        "may miss semantic matches: %s", e,
                        extra={"category": "memory_retrieval"},
                    )
            embedding_ms = int((time.perf_counter() - t_emb) * 1000)
            emb_span.set_attribute("laborforge.duration_ms", embedding_ms)

        # Stage 2: dense candidates (vector ANN)
        dense_hits: List[Tuple[str, float]] = []  # [(memory_id, score)]
        if query_embedding is not None:
            with _tracer.start_as_current_span("memory.dense_search") as dense_span:
                dense_span.set_attribute("laborforge.dense_k", cfg.dense_k)
                try:
                    idx = self._get_vector_index()
                    dense_span.set_attribute("laborforge.vector_index", idx.name)
                    idx_hits = idx.search(
                        query_embedding=query_embedding,
                        limit=cfg.dense_k,
                        filters=filters,
                        as_of=as_of,
                    )
                    dense_hits = [(h.memory_id, h.score) for h in idx_hits]
                    dense_span.set_attribute("laborforge.dense_hits", len(dense_hits))
                    if dense_hits:
                        dense_span.set_attribute(
                            "laborforge.dense_top_score", float(dense_hits[0][1])
                        )
                except Exception as e:  # noqa: BLE001
                    dense_span.record_exception(e)
                    logger.warning(
                        "Vector index search failed; proceeding lexical-only: %s", e,
                        extra={"category": "memory_retrieval"},
                    )

        # Stage 3: lexical candidates (tsvector + rank)
        with _tracer.start_as_current_span("memory.lexical_search") as lex_span:
            lex_span.set_attribute("laborforge.lexical_k", cfg.lexical_k)
            lexical_hits = self._lexical_search(
                query=query, filters=filters, as_of=as_of, limit=cfg.lexical_k,
            )
            lex_span.set_attribute("laborforge.lexical_hits", len(lexical_hits))

        # Decide mode — pure-lexical or pure-dense fall-backs get labeled for metrics.
        if dense_hits and lexical_hits:
            mode = "hybrid"
        elif dense_hits:
            mode = "dense"
        elif lexical_hits:
            mode = "lexical"
        else:
            # Nothing found in either retriever — empty result, but still record metrics.
            mode = "hybrid"
        span.set_attribute("laborforge.retrieval_mode", mode)

        # Stage 4: RRF fusion (cheap; no sub-span to avoid span spam)
        fused = _rrf_fuse(
            dense=dense_hits,
            lexical=lexical_hits,
            k=cfg.rrf_k,
        )
        if cfg.min_fused_score > 0:
            fused = [(mid, s) for (mid, s) in fused if s >= cfg.min_fused_score]
        fused = fused[: cfg.fusion_cap]
        candidates_scanned = len(dense_hits) + len(lexical_hits)
        span.set_attribute("laborforge.candidates_scanned", candidates_scanned)
        span.set_attribute("laborforge.fused_candidates", len(fused))

        if not fused:
            span.set_attribute("laborforge.results_count", 0)
            span.set_attribute("laborforge.retrieval_degraded", embedding_degraded)
            return RetrievalResult(
                memories=[],
                duration_ms=int((time.perf_counter() - t0) * 1000),
                candidates_scanned=candidates_scanned,
                top_similarity=None,
                rerank_uplift=None,
                mode=mode,
                reranker_used=None,
                used_as_of=as_of is not None,
                embedding_ms=embedding_ms,
                rerank_ms=None,
                degraded=embedding_degraded,
                degradation_reason=embedding_degradation_reason,
            )

        # Stage 5: load full rows for fused candidates
        with _tracer.start_as_current_span("memory.row_loading") as rl_span:
            rl_span.set_attribute("laborforge.rows_to_load", len(fused))
            rows_by_id = self._load_rows([mid for mid, _ in fused])
            rl_span.set_attribute("laborforge.rows_loaded", len(rows_by_id))
        dense_score_by_id = dict(dense_hits)
        lexical_score_by_id = dict(lexical_hits)

        initial_list: List[RetrievedMemory] = []
        for mid, fused_score in fused:
            row = rows_by_id.get(mid)
            if row is None:
                # Memory deleted between candidate fetch and row load — skip.
                continue
            # Apply an importance nudge inside the fused score so popular, high-
            # quality memories edge out near-ties.
            weighted = fused_score
            if cfg.apply_importance_weight and row["importance_score"] is not None:
                weighted += 0.05 * float(row["importance_score"])

            initial_list.append(RetrievedMemory(
                memory_id=mid,
                content=row["content"] or "",
                score=weighted,
                fused_score=fused_score,
                dense_score=dense_score_by_id.get(mid),
                lexical_score=lexical_score_by_id.get(mid),
                rerank_score=None,
                importance_score=float(row["importance_score"] or 0.0),
                category=row["memory_category"] or "",
                memory_type=row["memory_type"],
                about_entity_type=row["about_entity_type"],
                about_entity_id=row["about_entity_id"],
                is_institutional=bool(row["is_institutional"]),
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                valid_from=row["valid_from"],
                valid_to=row["valid_to"],
                structured_data=row["structured_data"],
                source_conversation_id=row["source_conversation_id"],
                source_message_id=row["source_message_id"],
                conversation_id=row["conversation_id"],
                creator_agent_id=row["creator_agent_id"],
                accessed_count=int(row["accessed_count"] or 0),
            ))

        initial_list.sort(key=lambda m: m.score, reverse=True)

        # Stage 6: optional rerank
        rerank_ms: Optional[int] = None
        rerank_uplift: Optional[float] = None
        reranker_name: Optional[str] = None
        pre_rerank_top_score = initial_list[0].score if initial_list else 0.0

        reranker = self._get_reranker()
        if reranker.is_enabled() and initial_list:
            from modules.providers.memory.reranker import (
                RerankCandidate, RerankError,
            )
            with _tracer.start_as_current_span("memory.rerank") as rr_span:
                rr_span.set_attribute("laborforge.reranker", reranker.name)
                if getattr(reranker, "model", None):
                    rr_span.set_attribute(
                        "laborforge.reranker_model", str(reranker.model)
                    )
                rr_span.set_attribute("laborforge.rerank_input_count", len(initial_list))
                t_rr = time.perf_counter()
                try:
                    rerank_input = [
                        RerankCandidate(doc_id=m.memory_id, text=m.content)
                        for m in initial_list
                    ]
                    reranked = reranker.rerank(
                        query=query,
                        candidates=rerank_input,
                        top_k=min(cfg.final_limit, len(rerank_input)),
                    )
                    rerank_ms = int((time.perf_counter() - t_rr) * 1000)
                    reranker_name = reranker.name
                    rr_span.set_attribute("laborforge.rerank_output_count", len(reranked))
                    rr_span.set_attribute("laborforge.rerank_ms", rerank_ms)

                    # Rebuild the final list from reranker output; preserve the
                    # detailed score fields from initial_list.
                    by_id = {m.memory_id: m for m in initial_list}
                    final_list: List[RetrievedMemory] = []
                    for rr in reranked:
                        m = by_id.get(rr.doc_id)
                        if m is None:
                            continue
                        m.rerank_score = rr.score
                        m.score = rr.score
                        final_list.append(m)
                    initial_list = final_list
                    if initial_list:
                        rerank_uplift = initial_list[0].score - pre_rerank_top_score
                        rr_span.set_attribute(
                            "laborforge.rerank_uplift", float(rerank_uplift)
                        )
                except RerankError as e:
                    rerank_ms = int((time.perf_counter() - t_rr) * 1000)
                    rr_span.record_exception(e)
                    rr_span.set_attribute("laborforge.rerank_failed", True)
                    logger.warning(
                        "Rerank failed (%s); falling back to pre-rerank ordering: %s",
                        reranker.name, e,
                        extra={"category": "memory_retrieval"},
                    )
                    # Keep initial_list as-is.
                    reranker_name = f"{reranker.name}:failed"

        final = initial_list[: cfg.final_limit]

        # Stage 7: update access stats on the returned memories.
        if cfg.update_access_stats and final:
            try:
                self._bump_access_stats([m.memory_id for m in final])
            except Exception as e:  # noqa: BLE001
                logger.debug("Failed to bump access stats (non-fatal): %s", e)

        total_ms = int((time.perf_counter() - t0) * 1000)

        # Final summary attributes on the top-level retrieve span — gives a
        # one-line answer to "did this retrieval find something good?" without
        # drilling into child spans.
        span.set_attribute("laborforge.results_count", len(final))
        span.set_attribute("laborforge.duration_ms", total_ms)
        span.set_attribute("laborforge.retrieval_degraded", embedding_degraded)
        if final and final[0].dense_score is not None:
            span.set_attribute("laborforge.top_similarity", float(final[0].dense_score))
        if reranker_name:
            span.set_attribute("laborforge.reranker_used", reranker_name)
        if rerank_uplift is not None:
            span.set_attribute("laborforge.rerank_uplift", float(rerank_uplift))

        return RetrievalResult(
            memories=final,
            duration_ms=total_ms,
            candidates_scanned=candidates_scanned,
            top_similarity=final[0].dense_score if final else None,
            rerank_uplift=rerank_uplift,
            mode=mode,
            reranker_used=reranker_name,
            used_as_of=as_of is not None,
            embedding_ms=embedding_ms,
            rerank_ms=rerank_ms,
            degraded=embedding_degraded,
            degradation_reason=embedding_degradation_reason,
        )

    # ---- lexical retrieval ---------------------------------------------------

    def _lexical_search(
        self,
        *,
        query: str,
        filters: Mapping[str, Any],
        as_of: Optional[datetime],
        limit: int,
    ) -> List[Tuple[str, float]]:
        """
        Lexical recall via the generated tsv column + GIN index.

        Uses `plainto_tsquery('english', ...)` — robust against empty/all-stopword
        queries. Returns (memory_id, rank_score) pairs, normalized to [0,1] by
        the formula ts_rank_cd(..., 32) which we divide by (rank + 1) to keep in
        range — the normalization is coarse but good enough for RRF.
        """
        where_parts = ["tsv @@ plainto_tsquery('english', :q)"]
        params: Dict[str, Any] = {"q": query, "lim": int(limit)}

        # Mandatory tenant scope (RLS enforces but help the planner).
        if "ecosystem_id" in filters:
            where_parts.append("ecosystem_id = :ecosystem_id")
            params["ecosystem_id"] = filters["ecosystem_id"]
        for key in (
            "entity_type", "entity_id",
            "memory_category", "memory_type",
            "about_entity_type", "about_entity_id",
            # Conversation-scoped breadcrumbs + creator provenance
            # (multi-agent authoring initiative, Phase 0).
            "conversation_id", "creator_agent_id",
        ):
            if filters.get(key) is not None:
                where_parts.append(f"{key} = :{key}")
                params[key] = filters[key]
        if "is_institutional" in filters and filters["is_institutional"] is not None:
            where_parts.append("is_institutional = :is_institutional")
            params["is_institutional"] = bool(filters["is_institutional"])
        if filters.get("min_importance") is not None:
            where_parts.append("importance_score >= :min_importance")
            params["min_importance"] = float(filters["min_importance"])
        if filters.get("require_current"):
            where_parts.append("valid_to IS NULL")
        if as_of is not None:
            where_parts.append(
                "(valid_from IS NULL OR valid_from <= :as_of) "
                "AND (valid_to IS NULL OR valid_to > :as_of)"
            )
            params["as_of"] = as_of

        sql = text(f"""
            SELECT
                memory_id,
                ts_rank_cd(tsv, plainto_tsquery('english', :q), 32) AS rank
            FROM agent_memories
            WHERE {' AND '.join(where_parts)}
            ORDER BY rank DESC
            LIMIT :lim
        """)

        try:
            rows = self.db.execute(sql, params).fetchall()
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "Lexical search failed (empty query or bad regex config?): %s", e,
                extra={"category": "memory_retrieval"},
            )
            return []

        # Normalize ranks to [0,1] with a simple max-division.
        if not rows:
            return []
        ranks = [float(r.rank) for r in rows]
        top = max(ranks) or 1.0
        return [(r.memory_id, float(r.rank) / top) for r in rows]

    # ---- row loading ---------------------------------------------------------

    def _load_rows(self, memory_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not memory_ids:
            return {}
        sql = text("""
            SELECT
                memory_id,
                content,
                structured_data,
                importance_score,
                memory_category,
                memory_type,
                about_entity_type,
                about_entity_id,
                is_institutional,
                created_at,
                updated_at,
                valid_from,
                valid_to,
                accessed_count,
                source_conversation_id,
                source_message_id,
                conversation_id,
                creator_agent_id
            FROM agent_memories
            WHERE memory_id = ANY(:ids)
        """)
        out: Dict[str, Dict[str, Any]] = {}
        rows = self.db.execute(sql, {"ids": memory_ids}).mappings().fetchall()
        for r in rows:
            out[r["memory_id"]] = dict(r)
        return out

    # ---- access stats --------------------------------------------------------

    def _bump_access_stats(self, memory_ids: List[str]) -> None:
        """Update accessed_count and last_accessed_at for returned memories.

        Defense-in-depth: include ``ecosystem_id`` so this UPDATE can never
        touch rows outside the current tenant, even if RLS policy were to
        be loosened in the future.
        """
        if not memory_ids:
            return
        # Persist via a dedicated committed session. The recall path is read-only
        # and never commits its own transaction, so the previous begin_nested
        # savepoint was released but never persisted — accessed_count stayed 0
        # across every memory despite real recalls (neverAccessed=120 on the
        # dashboard). agent_memories is RLS-forced, so the admin (BYPASSRLS) role
        # also avoids the UPDATE being silently rejected when the recall runs
        # without tenant context. The explicit ecosystem_id filter keeps the
        # write tenant-scoped regardless of role.
        from modules.database import AdminSessionLocal

        adb = AdminSessionLocal()
        try:
            adb.execute(
                text("""
                    UPDATE agent_memories
                    SET accessed_count = accessed_count + 1,
                        last_accessed_at = NOW()
                    WHERE memory_id = ANY(:ids)
                      AND ecosystem_id = :ecosystem_id
                """),
                {"ids": memory_ids, "ecosystem_id": self.ecosystem_id},
            )
            adb.commit()
        except Exception as e:  # noqa: BLE001 — access tracking is best-effort
            logger.debug("Failed to bump memory access stats (non-fatal): %s", e)
            try:
                adb.rollback()
            except Exception:
                pass
        finally:
            adb.close()


# -----------------------------------------------------------------------------
# Reciprocal Rank Fusion
# -----------------------------------------------------------------------------

def _rrf_fuse(
    dense: List[Tuple[str, float]],
    lexical: List[Tuple[str, float]],
    k: int = 60,
) -> List[Tuple[str, float]]:
    """
    Reciprocal Rank Fusion of two ranked lists.

    Score(d) = sum over retrievers r: 1 / (k + rank_r(d))

    Returns list of (memory_id, fused_score) sorted descending. Memories hit by
    both retrievers naturally dominate. `k=60` is the standard value from the
    original Cormack/Clarke/Büttcher paper.
    """
    scores: Dict[str, float] = {}
    for rank, (mid, _s) in enumerate(dense):
        scores[mid] = scores.get(mid, 0.0) + 1.0 / (k + rank + 1)
    for rank, (mid, _s) in enumerate(lexical):
        scores[mid] = scores.get(mid, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)


# -----------------------------------------------------------------------------
# Metric persistence
# -----------------------------------------------------------------------------

def record_retrieval_metric(
    db: Session,
    *,
    ecosystem_id: int,
    search_type: str,
    result: RetrievalResult,
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
    query_tokens: Optional[int] = None,
    trace_id: Optional[str] = None,
    span_id: Optional[str] = None,
) -> None:
    """
    Persist a RetrievalMetric row. Best-effort — never raises.

    Replaces the in-memory dict in modules/conversations/memory_store.py with a
    durable table so metrics survive restarts and can be queried by the admin
    dashboard + alerting.

    The INSERT runs in a SAVEPOINT (``begin_nested``) so failures (RLS,
    constraint, etc.) cannot abort the caller's outer database transaction.
    The row becomes visible with the rest of the work when the caller commits
    the session.

    Trace correlation: if `trace_id` / `span_id` are not passed, we extract
    them from the currently-active OTEL context (set by the `memory.retrieve`
    span). This lets dashboards link a metric row → Jaeger trace → back to
    sub-span breakdowns. Extracted values are hex strings (32 / 16 chars).
    """
    try:
        # Hit-rate threshold: pulled from cascading_config so it stays in sync
        # with the in-memory metric path in `memory_store._resolve_hit_rate_threshold`
        # (both read `agent_memory.limits.hit_rate_threshold`). Falls back to 0.6
        # when cascading_config is unavailable.
        from modules.runtime_tuning import resolve_path
        from modules.conversations.memory_store import DEFAULT_HIT_RATE_THRESHOLD

        hit_threshold_raw = resolve_path(
            "agent_memory",
            "limits.hit_rate_threshold",
            ecosystem_id,
            db,
            DEFAULT_HIT_RATE_THRESHOLD,
        )
        hit_threshold = (
            float(hit_threshold_raw)
            if isinstance(hit_threshold_raw, (int, float))
            and not isinstance(hit_threshold_raw, bool)
            and 0.0 < float(hit_threshold_raw) <= 1.0
            else DEFAULT_HIT_RATE_THRESHOLD
        )

        hit = bool(
            result.memories
            and result.memories[0].dense_score is not None
            and result.memories[0].dense_score >= hit_threshold
        )

        # Auto-capture OTEL context unless the caller has provided IDs already.
        if trace_id is None or span_id is None:
            try:
                from modules.telemetry import get_unified_trace_context
                ctx = get_unified_trace_context() or {}
                trace_id = trace_id or ctx.get("otel_trace_id")
                span_id = span_id or ctx.get("otel_span_id")
            except Exception:  # noqa: BLE001
                # Telemetry unavailable — record the row without trace IDs.
                pass

        # Persist on a dedicated committed session. The recall path that records
        # this metric is read-only and never commits, so the previous begin_nested
        # savepoint was released but never persisted — the durable table sat empty
        # (0 rows) despite real recalls. retrieval_metrics is RLS-forced, so the
        # admin (BYPASSRLS) role also avoids the INSERT being silently rejected
        # when recall runs without tenant context. Isolated from the caller's
        # transaction by design: a metric must record regardless of caller
        # commit/rollback. The outer try/except keeps this best-effort.
        from modules.database import AdminSessionLocal

        mdb = AdminSessionLocal()
        try:
            mdb.execute(
                text("""
                    INSERT INTO retrieval_metrics (
                        ecosystem_id, entity_type, entity_id,
                        search_type, retrieval_mode, reranker_used,
                        query_tokens, candidates_scanned, results_count,
                        top_similarity, rerank_uplift, is_hit,
                        duration_ms, embedding_ms, rerank_ms,
                        cache_hit, used_as_of,
                        otel_trace_id, otel_span_id,
                        created_at
                    ) VALUES (
                        :ecosystem_id, :entity_type, :entity_id,
                        :search_type, :retrieval_mode, :reranker_used,
                        :query_tokens, :candidates_scanned, :results_count,
                        :top_similarity, :rerank_uplift, :is_hit,
                        :duration_ms, :embedding_ms, :rerank_ms,
                        :cache_hit, :used_as_of,
                        :otel_trace_id, :otel_span_id,
                        NOW()
                    )
                """),
                {
                    "ecosystem_id": ecosystem_id,
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "search_type": search_type,
                    "retrieval_mode": result.mode,
                    "reranker_used": result.reranker_used,
                    "query_tokens": query_tokens,
                    "candidates_scanned": result.candidates_scanned,
                    "results_count": len(result.memories),
                    "top_similarity": result.top_similarity,
                    "rerank_uplift": result.rerank_uplift,
                    "is_hit": hit,
                    "duration_ms": result.duration_ms,
                    "embedding_ms": result.embedding_ms,
                    "rerank_ms": result.rerank_ms,
                    "cache_hit": result.cache_hit,
                    "used_as_of": result.used_as_of,
                    "otel_trace_id": trace_id,
                    "otel_span_id": span_id,
                },
            )
            mdb.commit()
        finally:
            mdb.close()
    except Exception as e:  # noqa: BLE001
        logger.debug("Failed to record retrieval metric (non-fatal): %s", e)
