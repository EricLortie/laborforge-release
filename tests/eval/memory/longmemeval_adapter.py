"""
LongMemEval adapter — the current reference benchmark for long-horizon memory.

Dataset: https://github.com/coxy1989/longmemeval (or the canonical repo at time
of run). We intentionally don't vendor the dataset into this repo — the adapter
expects LONGMEMEVAL_PATH to point to a clone and reads from its JSONL files.

Subsets:
  smoke  — 100 questions, for CI PR runs (~10min on the default stack)
  full   — the complete 500-question set, for nightly runs
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Iterable, List

from tests.eval.memory.harness import (
    BenchmarkAdapter,
    EvalPrediction,
    EvalQuestion,
    EvalScores,
    EvalSession,
    score_answer_accuracy,
    score_recall_at_k,
)

logger = logging.getLogger(__name__)

DEFAULT_PATH = os.getenv("LONGMEMEVAL_PATH", "/benchmarks/longmemeval")


class LongMemEvalAdapter(BenchmarkAdapter):
    name = "longmemeval"
    version = "2024-10"
    default_subset = "smoke"

    def __init__(self, path: str = DEFAULT_PATH):
        self.path = Path(path)

    def _load_jsonl(self, filename: str) -> Iterable[dict]:
        p = self.path / filename
        if not p.exists():
            logger.warning(
                "LongMemEval file not found at %s — returning empty set. Clone "
                "the benchmark and set LONGMEMEVAL_PATH to enable.",
                p,
            )
            return
        with p.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except Exception as e:  # noqa: BLE001
                    logger.debug("Malformed LongMemEval row skipped: %s", e)

    def load_sessions(self, subset: str) -> Iterable[EvalSession]:
        filename = "sessions_smoke.jsonl" if subset == "smoke" else "sessions.jsonl"
        for row in self._load_jsonl(filename):
            yield EvalSession(
                session_id=row.get("session_id") or row.get("id") or "unknown",
                turns=row.get("turns") or row.get("messages") or [],
                metadata={
                    "persona": row.get("persona"),
                    "topic": row.get("topic"),
                },
            )

    def load_questions(self, subset: str) -> List[EvalQuestion]:
        filename = "questions_smoke.jsonl" if subset == "smoke" else "questions.jsonl"
        out: List[EvalQuestion] = []
        for row in self._load_jsonl(filename):
            gt = {}
            if row.get("answer"):
                gt["answer_substring"] = row["answer"]
            if row.get("required_memory_ids"):
                gt["required_memory_ids"] = row["required_memory_ids"]
            out.append(EvalQuestion(
                question_id=row.get("question_id") or row.get("id") or "unknown",
                question=row.get("question") or "",
                ground_truth=gt,
                category=row.get("category"),  # e.g., "temporal", "multi-session"
            ))
        return out

    def score(self, questions, predictions) -> EvalScores:
        scores = EvalScores()
        scores.recall_at_5 = score_recall_at_k(questions, predictions, 5)
        scores.recall_at_20 = score_recall_at_k(questions, predictions, 20)
        scores.answer_accuracy = score_answer_accuracy(questions, predictions)

        # Per-category recall — helpful for debugging which slice regressed.
        by_cat: dict = {}
        for q in questions:
            if q.category:
                by_cat.setdefault(q.category, []).append(q)
        per_cat_recall = {}
        for cat, qs in by_cat.items():
            per_cat_recall[cat] = score_recall_at_k(qs, predictions, 5)
        scores.extra_metrics = {"per_category_recall_at_5": per_cat_recall}

        # Temporal accuracy — the subset of questions whose category mentions
        # "temporal" — use substring accuracy if ground truth is a string.
        temporal_qs = [q for q in questions if (q.category or "").lower().startswith("temporal")]
        if temporal_qs:
            scores.temporal_accuracy = score_answer_accuracy(temporal_qs, predictions)

        # Latency averages.
        if predictions:
            scores.avg_retrieval_ms = int(
                sum(p.retrieval_duration_ms for p in predictions) / len(predictions)
            )
            scores.avg_answer_latency_ms = int(
                sum(p.answer_latency_ms for p in predictions) / len(predictions)
            )
        return scores
