"""
Memory evaluation harness.

Generic runner for memory benchmarks (LongMemEval, LoCoMo, Incremental-Multi-Session,
Hindsight Agent Memory Benchmark, and internal probes). One row per run gets
written to `memory_eval_runs`; per-question detail goes to log lines for now,
and a future migration will add a `memory_eval_results` table when we need
finer-grained dashboarding.

Design:
  - `BenchmarkAdapter` subclasses load a benchmark's questions and know how to
    ingest session history into memory.
  - `run_benchmark(adapter, ecosystem_id)` ingests, runs questions, scores,
    and writes results to the DB.
  - CI wires a pytest target that runs a ~100-question smoke subset on PRs
    touching memory-relevant code; a nightly job runs the full suite.

Intentional non-goals:
  - This is NOT a ground-truth framework for agents — it's a retrieval-quality
    probe. It exercises memory_store.search + search_about_entity +
    search_institutional end-to-end (including extractor + classifier +
    reranker). If the pipeline regresses, the harness catches it.
"""
from __future__ import annotations

import abc
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Data classes
# -----------------------------------------------------------------------------

@dataclass(slots=True)
class EvalSession:
    """One session of conversation history to ingest before questions are asked."""
    session_id: str
    turns: List[Dict[str, str]]          # [{"role": "user"/"assistant", "content": "..."}]
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class EvalQuestion:
    """One question to ask once sessions are ingested."""
    question_id: str
    question: str
    # Optional structured ground truth. Format is benchmark-specific; common
    # shapes: {"answer_substring": "..."} or {"required_memory_ids": [...]}.
    ground_truth: Dict[str, Any] = field(default_factory=dict)
    as_of: Optional[datetime] = None     # for temporal benchmarks
    category: Optional[str] = None       # for sub-scores


@dataclass(slots=True)
class EvalPrediction:
    """Harness prediction for one question."""
    question_id: str
    answer: str
    retrieved_memory_ids: List[str]
    retrieval_duration_ms: int
    answer_latency_ms: int


@dataclass(slots=True)
class EvalScores:
    """Aggregated metrics written to memory_eval_runs."""
    answer_accuracy: Optional[float] = None
    recall_at_5: Optional[float] = None
    recall_at_20: Optional[float] = None
    temporal_accuracy: Optional[float] = None
    abstention_precision: Optional[float] = None
    update_overwrite_accuracy: Optional[float] = None
    avg_retrieval_ms: Optional[int] = None
    avg_answer_latency_ms: Optional[int] = None
    total_cost_usd: Optional[float] = None
    extra_metrics: Dict[str, Any] = field(default_factory=dict)


# -----------------------------------------------------------------------------
# Adapter interface
# -----------------------------------------------------------------------------

class BenchmarkAdapter(abc.ABC):
    """Per-benchmark loader + scorer."""

    name: str = "base"
    version: Optional[str] = None
    default_subset: str = "smoke"

    @abc.abstractmethod
    def load_sessions(self, subset: str) -> Iterable[EvalSession]: ...

    @abc.abstractmethod
    def load_questions(self, subset: str) -> List[EvalQuestion]: ...

    @abc.abstractmethod
    def score(
        self,
        questions: List[EvalQuestion],
        predictions: List[EvalPrediction],
    ) -> EvalScores: ...


# -----------------------------------------------------------------------------
# Runner
# -----------------------------------------------------------------------------

def run_benchmark(
    adapter: BenchmarkAdapter,
    *,
    ecosystem_id: int,
    subset: Optional[str] = None,
    commit_sha: Optional[str] = None,
    triggered_by: str = "manual",
    max_questions: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Run the benchmark end-to-end and persist a memory_eval_runs row.

    Returns a dict with the same shape as EvalScores plus run metadata. Never
    raises — partial failures are recorded in `error_summary` on the row.
    """
    from sqlalchemy import text as _sql
    from modules.database import SessionLocal
    from modules.database_rls import rls_ecosystem_context

    subset = subset or adapter.default_subset
    questions: List[EvalQuestion] = []
    predictions: List[EvalPrediction] = []
    scores = EvalScores()
    status = "running"
    error_summary: Optional[str] = None
    run_id: Optional[int] = None

    db = SessionLocal()
    try:
        # 1. Open run row.
        row = db.execute(
            _sql("""
                INSERT INTO memory_eval_runs (
                    benchmark, benchmark_version, subset,
                    commit_sha, triggered_by, ecosystem_id,
                    config_snapshot, run_started_at, status
                ) VALUES (
                    :bm, :ver, :sub,
                    :sha, :trig, :eco,
                    :cfg::jsonb, NOW(), 'running'
                )
                RETURNING id
            """),
            {
                "bm": adapter.name,
                "ver": adapter.version,
                "sub": subset,
                "sha": commit_sha or os.getenv("GITHUB_SHA"),
                "trig": triggered_by,
                "eco": ecosystem_id,
                "cfg": json.dumps(_capture_config_snapshot(db, ecosystem_id)),
            },
        ).fetchone()
        run_id = int(row.id) if row else None
        db.commit()

        # 2. Ingest sessions into memory within the eval ecosystem's RLS context.
        with rls_ecosystem_context(ecosystem_id):
            ingested = 0
            for session in adapter.load_sessions(subset):
                _ingest_session(db, ecosystem_id, session)
                ingested += 1
            logger.info("eval[%s]: ingested %s sessions", adapter.name, ingested)

            # 3. Run questions.
            questions = list(adapter.load_questions(subset))
            if max_questions is not None:
                questions = questions[:max_questions]
            for q in questions:
                try:
                    pred = _answer_question(db, ecosystem_id, q)
                    predictions.append(pred)
                except Exception as qe:  # noqa: BLE001
                    logger.warning("eval[%s] question %s failed: %s", adapter.name, q.question_id, qe)
                    predictions.append(EvalPrediction(
                        question_id=q.question_id, answer="",
                        retrieved_memory_ids=[],
                        retrieval_duration_ms=0, answer_latency_ms=0,
                    ))

        # 4. Score.
        scores = adapter.score(questions, predictions)
        status = "completed"

    except Exception as e:  # noqa: BLE001
        logger.error("eval[%s] failed: %s", adapter.name, e)
        error_summary = f"{type(e).__name__}: {e}"
        status = "failed"

    # 5. Close run row.
    try:
        db.execute(
            _sql("""
                UPDATE memory_eval_runs SET
                    run_finished_at = NOW(),
                    question_count = :qc,
                    answer_accuracy = :acc,
                    recall_at_5 = :r5,
                    recall_at_20 = :r20,
                    temporal_accuracy = :tacc,
                    abstention_precision = :ap,
                    update_overwrite_accuracy = :uoa,
                    avg_retrieval_ms = :ar,
                    avg_answer_latency_ms = :al,
                    total_cost_usd = :cost,
                    status = :status,
                    error_summary = :err,
                    extra_metrics = :extra::jsonb
                WHERE id = :id
            """),
            {
                "qc": len(questions),
                "acc": scores.answer_accuracy,
                "r5": scores.recall_at_5,
                "r20": scores.recall_at_20,
                "tacc": scores.temporal_accuracy,
                "ap": scores.abstention_precision,
                "uoa": scores.update_overwrite_accuracy,
                "ar": scores.avg_retrieval_ms,
                "al": scores.avg_answer_latency_ms,
                "cost": scores.total_cost_usd,
                "status": status,
                "err": error_summary,
                "extra": json.dumps(scores.extra_metrics or {}),
                "id": run_id,
            },
        )
        db.commit()
    except Exception as e:  # noqa: BLE001
        logger.error("Failed to finalize memory_eval_runs row: %s", e)

    return {
        "run_id": run_id,
        "benchmark": adapter.name,
        "subset": subset,
        "status": status,
        "question_count": len(questions),
        "answer_accuracy": scores.answer_accuracy,
        "recall_at_5": scores.recall_at_5,
        "recall_at_20": scores.recall_at_20,
        "temporal_accuracy": scores.temporal_accuracy,
        "error_summary": error_summary,
    }


# -----------------------------------------------------------------------------
# Ingestion + answering — uses the real pipeline end-to-end
# -----------------------------------------------------------------------------

def _ingest_session(db, ecosystem_id: int, session: EvalSession) -> None:
    """
    Replay a session's turns through the real extractor so memories are produced
    exactly as they would be in production. For benchmarks without a natural
    agent/user pairing, we use a synthetic user_id = hash(session_id) and
    agent_id = 1 (seed admin agent).
    """
    from modules.conversations.memory_extractor import ConversationMemoryExtractor
    extractor = ConversationMemoryExtractor(db=db, ecosystem_id=ecosystem_id)
    # Stable synthetic IDs so cross-session queries can still reason about the
    # same "user" when the benchmark involves multiple sessions per persona.
    user_id = abs(hash(session.session_id)) % (10**9) or 1
    for turn in session.turns:
        try:
            extractor.extract_and_save(
                conversation_id=None,
                user_id=user_id,
                agent_id=1,
                content=turn.get("content", ""),
                role=turn.get("role", "user"),
            )
        except Exception as e:  # noqa: BLE001
            logger.debug("eval ingest turn skipped: %s", e)


def _answer_question(db, ecosystem_id: int, q: EvalQuestion) -> EvalPrediction:
    """
    Run retrieval and produce a predicted answer using the ecosystem's default
    `fast` model. We keep the LLM call off the critical path when the benchmark
    only scores retrieval (recall@K); the harness always records retrieved
    memory IDs even when it skips the generative answer.
    """
    from modules.conversations.memory_store import LaborForgeMemoryStore
    t0 = time.perf_counter()
    store = LaborForgeMemoryStore(db, ecosystem_id=ecosystem_id)
    # Use the institutional path for benchmarks that model shared knowledge;
    # adapters can override by subclassing to call search_about_entity or
    # search directly.
    results = store.search_institutional(
        ecosystem_id=ecosystem_id,
        query=q.question,
        limit=20,
        as_of=q.as_of,
    )
    retrieval_ms = int((time.perf_counter() - t0) * 1000)

    retrieved_ids = [r.get("memory_id") or r.get("id") for r in results]

    # Generate an answer — optional. We gate by a simple env var so retrieval-
    # only runs are cheap.
    answer = ""
    answer_ms = 0
    if os.getenv("MEMORY_EVAL_GENERATE_ANSWERS", "").lower() in {"1", "true", "yes"}:
        try:
            from modules.providers.factory import get_llm_client
            from modules.cascading_config import CascadingConfigManager
            mgr = CascadingConfigManager(db)
            cfg = mgr.get_all_settings_for_ecosystem(ecosystem_id) or {}
            mc = mgr.get_default_model_config(
                ecosystem_id=ecosystem_id, capability="text_generation",
            ) or {}
            provider = mc.get("provider")
            model_name = mc.get("model")
            ctx = "\n".join(f"- {r.get('text') or r.get('content', '')}" for r in results[:5])
            prompt = (
                "Answer the question using ONLY the provided memories. If the "
                "memories don't contain the answer, reply with 'I don't know'.\n\n"
                f"Memories:\n{ctx}\n\nQuestion: {q.question}\nAnswer:"
            )
            if provider and model_name:
                client = get_llm_client(provider=provider, cfg=cfg, ecosystem_id=ecosystem_id)
                llm = client.to_langchain_model(model=model_name, temperature=0)
                t1 = time.perf_counter()
                resp = llm.invoke([
                    {"role": "user", "content": prompt},
                ])
                answer_ms = int((time.perf_counter() - t1) * 1000)
                answer = getattr(resp, "content", "") or ""
        except Exception as e:  # noqa: BLE001
            logger.debug("eval answer-generation skipped: %s", e)

    return EvalPrediction(
        question_id=q.question_id,
        answer=answer,
        retrieved_memory_ids=[mid for mid in retrieved_ids if mid],
        retrieval_duration_ms=retrieval_ms,
        answer_latency_ms=answer_ms,
    )


# -----------------------------------------------------------------------------
# helpers
# -----------------------------------------------------------------------------

def _capture_config_snapshot(db, ecosystem_id: int) -> Dict[str, Any]:
    """Snapshot the config that produced the run — so diff-based debugging works."""
    try:
        from modules.cascading_config import CascadingConfigManager
        mgr = CascadingConfigManager(db)
        mem_cfg = mgr.get_memory_provider_config(ecosystem_id) or {}
        return {
            "memory_provider": mem_cfg.get("provider"),
            "embedding_model": mem_cfg.get("embedding_model"),
            "vector_index": mem_cfg.get("vector_index"),
            "reranker": mem_cfg.get("reranker"),
            "write_classifier_mode": mem_cfg.get("write_classifier_mode"),
        }
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


# -----------------------------------------------------------------------------
# Scoring helpers — reusable across adapters
# -----------------------------------------------------------------------------

def score_recall_at_k(
    questions: List[EvalQuestion],
    predictions: List[EvalPrediction],
    k: int,
) -> Optional[float]:
    """
    Recall@K over questions whose ground truth includes `required_memory_ids`.
    Returns None if no question in the set has that structured ground truth.
    """
    by_qid = {p.question_id: p for p in predictions}
    scorable = [q for q in questions if q.ground_truth.get("required_memory_ids")]
    if not scorable:
        return None
    total = 0.0
    for q in scorable:
        pred = by_qid.get(q.question_id)
        if pred is None:
            continue
        topk = set(pred.retrieved_memory_ids[:k])
        required = set(q.ground_truth["required_memory_ids"])
        if required & topk:
            total += 1.0
    return total / len(scorable) if scorable else None


def score_answer_accuracy(
    questions: List[EvalQuestion],
    predictions: List[EvalPrediction],
) -> Optional[float]:
    """Simple substring match on `ground_truth.answer_substring`."""
    by_qid = {p.question_id: p for p in predictions}
    scorable = [q for q in questions if q.ground_truth.get("answer_substring")]
    if not scorable:
        return None
    correct = 0
    for q in scorable:
        pred = by_qid.get(q.question_id)
        if pred is None:
            continue
        needle = q.ground_truth["answer_substring"].lower()
        hay = (pred.answer or "").lower()
        if needle and needle in hay:
            correct += 1
    return correct / len(scorable) if scorable else None
