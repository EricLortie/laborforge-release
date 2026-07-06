"""
LongMemEval smoke test.

Run with:
    docker exec laborforge-dev-api-1 pytest tests/eval/memory/test_longmemeval_smoke.py -v

Skipped unless LONGMEMEVAL_PATH is set and points to a cloned benchmark repo.
See tests/eval/memory/longmemeval_adapter.py for the expected file layout.
"""
from __future__ import annotations

import os

import pytest


@pytest.mark.skipif(
    not os.getenv("LONGMEMEVAL_PATH"),
    reason="Set LONGMEMEVAL_PATH to run the LongMemEval smoke subset.",
)
def test_longmemeval_smoke():
    from tests.eval.memory.harness import run_benchmark
    from tests.eval.memory.longmemeval_adapter import LongMemEvalAdapter

    # Fixture ecosystem — expected to be seeded as 'eval-longmemeval'. Seeder
    # task is added in Phase 12 launch-smoke.
    ecosystem_id_env = os.getenv("MEMORY_EVAL_ECOSYSTEM_ID", "99")
    try:
        ecosystem_id = int(ecosystem_id_env)
    except ValueError:
        pytest.skip(f"Invalid MEMORY_EVAL_ECOSYSTEM_ID={ecosystem_id_env!r}")

    adapter = LongMemEvalAdapter()
    result = run_benchmark(
        adapter,
        ecosystem_id=ecosystem_id,
        subset="smoke",
        triggered_by="ci",
        max_questions=100,
    )

    assert result["status"] == "completed", (
        f"LongMemEval smoke failed: {result.get('error_summary')}"
    )
    # Guardrail — we don't enforce a strict minimum yet (baseline gets
    # established on first nightly run), but recall@5 should be a real number.
    if result.get("recall_at_5") is not None:
        assert 0.0 <= result["recall_at_5"] <= 1.0
