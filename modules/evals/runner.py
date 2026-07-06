"""
Eval Runner — orchestrates eval dataset execution against live agents.

Executes each test case by building the agent's prompt, invoking the LLM,
scoring the response, and storing results. Compares to baseline when available.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.evals.judge import judge_response

logger = logging.getLogger(__name__)


def run_eval_dataset(
    db: Session,
    dataset_id: int,
    *,
    agent_slug_override: Optional[str] = None,
    model_override: Optional[str] = None,
    triggered_by: str = "api",
) -> Dict[str, Any]:
    """Run all test cases in an eval dataset against the target agent.

    Args:
        db: Database session.
        dataset_id: EvalDataset ID.
        agent_slug_override: Override the dataset's agent_slug.
        model_override: Override the agent's model (for A/B testing).
        triggered_by: "cli", "mcp", "api", "scheduled".

    Returns:
        Dict with run_id, status, overall_score, results summary.
    """
    from modules.models import Agent, EvalDataset, EvalRun, EvalTestCase

    dataset = db.query(EvalDataset).filter(EvalDataset.id == dataset_id).first()
    if not dataset:
        return {"error": f"Dataset {dataset_id} not found"}

    agent_slug = agent_slug_override or dataset.agent_slug
    if not agent_slug:
        return {"error": "No agent_slug specified on dataset or as override"}

    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        return {"error": f"Agent '{agent_slug}' not found"}

    test_cases = (
        db.query(EvalTestCase)
        .filter(EvalTestCase.dataset_id == dataset_id, EvalTestCase.is_active == True)
        .order_by(EvalTestCase.order_index)
        .all()
    )
    if not test_cases:
        return {"error": "Dataset has no active test cases"}

    # Create run record
    run = EvalRun(
        dataset_id=dataset_id,
        agent_slug=agent.slug,
        agent_id=agent.id,
        ecosystem_id=agent.ecosystem_id,
        provider=agent.provider,
        model=model_override or agent.model,
        status="running",
        total_cases=len(test_cases),
        triggered_by=triggered_by,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    # Garbage-collect any eval-tagged state left behind by crashed runs
    # older than 24h. This bounds how long a dropped setup can pollute
    # platform state — a worst-case-lost run only leaks for one day.
    try:
        from modules.evals.actions import garbage_collect_stale_eval_state
        gc_stats = garbage_collect_stale_eval_state(db, older_than_hours=24)
        if (gc_stats.get("memories_purged") or 0) or (gc_stats.get("degradation_rows_purged") or 0):
            logger.info(
                "Eval GC purged stale state before run %d: %s", run.id, gc_stats
            )
    except Exception as e:
        logger.warning("Eval pre-run GC failed (non-fatal): %s", e)

    start_time = time.time()
    passed = 0
    failed = 0
    skipped = 0
    total_tokens = 0
    total_cost = 0.0

    for case in test_cases:
        try:
            result = run_single_case(db, run, case, agent, model_override=model_override)
            if result.get("passed"):
                passed += 1
            elif result.get("error"):
                skipped += 1
            else:
                failed += 1
            total_tokens += result.get("tokens_used", 0)
            total_cost += result.get("cost_usd", 0.0)
        except Exception as e:
            logger.exception(f"Eval case {case.name} failed: {e}")
            skipped += 1

    duration_ms = int((time.time() - start_time) * 1000)

    # Compute overall score from results
    from modules.models import EvalResult
    results = db.query(EvalResult).filter(EvalResult.run_id == run.id).all()
    scores = [r.overall_score for r in results if r.overall_score is not None]
    overall_score = sum(scores) / len(scores) if scores else 0.0

    # Compare to baseline
    baseline_delta = None
    regression_severity = "none"
    if dataset.baseline_run_id:
        baseline = db.query(EvalRun).filter(EvalRun.id == dataset.baseline_run_id).first()
        if baseline and baseline.overall_score is not None:
            baseline_delta = round(overall_score - baseline.overall_score, 4)
            if baseline_delta < -0.2:
                regression_severity = "critical"
            elif baseline_delta < -0.1:
                regression_severity = "high"
            elif baseline_delta < -0.05:
                regression_severity = "medium"
            elif baseline_delta < 0:
                regression_severity = "low"

    # Update run record
    run.status = "completed"
    run.passed_cases = passed
    run.failed_cases = failed
    run.skipped_cases = skipped
    run.overall_score = round(overall_score, 4)
    run.total_tokens = total_tokens
    run.total_cost_usd = round(total_cost, 6)
    run.duration_ms = duration_ms
    run.baseline_delta = baseline_delta
    run.regression_severity = regression_severity
    run.completed_at = datetime.now(timezone.utc)
    db.commit()

    return {
        "run_id": run.id,
        "dataset_slug": dataset.slug,
        "agent_slug": agent.slug,
        "status": "completed",
        "total_cases": len(test_cases),
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "overall_score": round(overall_score, 4),
        "baseline_delta": baseline_delta,
        "regression_severity": regression_severity,
        "total_tokens": total_tokens,
        "total_cost_usd": round(total_cost, 6),
        "duration_ms": duration_ms,
    }


def run_single_case(
    db: Session,
    run,  # EvalRun
    case,  # EvalTestCase
    agent,  # Agent
    *,
    model_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute a single test case against an agent and record the result.

    Uses the prompt debugger path (not a live conversation) to avoid
    creating real conversations in the DB. This keeps evals isolated
    from production data.

    If the test case has ``setup`` declared, those actions are applied
    before the LLM call and reversed after. On setup failure, the case
    is skipped with diagnostic info written to ``setup_errors`` (no
    LLM call, no score).
    """
    from modules.evals.actions import run_setup, run_teardown
    from modules.models import EvalResult

    start = time.time()
    response_text = ""
    tools_called: List[str] = []
    tokens_used = 0
    cost_usd = 0.0
    error = None
    setup_errors_list: List[Dict[str, Any]] = []

    # -------------------- Setup --------------------
    setup_outcome = run_setup(
        db,
        run_id=run.id,
        case_id=case.id,
        home_ecosystem_id=int(agent.ecosystem_id),
        setup_spec=case.setup,
    )
    if not setup_outcome.success:
        # Skip LLM invocation — the case's precondition was not met.
        latency_ms = int((time.time() - start) * 1000)
        setup_errors_list = list(setup_outcome.errors)
        result = EvalResult(
            run_id=run.id,
            test_case_id=case.id,
            response_text="",
            tools_called=[],
            scores={"setup_failed": 1.0},
            overall_score=0.0,
            reasoning="Setup failed; case skipped.",
            passed=False,
            keyword_hits=[],
            tool_call_hits=[],
            tokens_used=0,
            cost_usd=0.0,
            latency_ms=latency_ms,
            error="setup_failed",
            setup_errors=setup_errors_list,
        )
        db.add(result)
        db.commit()
        return {
            "case_name": case.name,
            "passed": False,
            "overall_score": 0.0,
            "tokens_used": 0,
            "cost_usd": 0.0,
            "latency_ms": latency_ms,
            "error": "setup_failed",
        }

    try:
        # Build prompt using the prompt debugger path (read-only, no conversation created)
        from modules.conversations.prompt_debugger import compile_prompt_for_debug
        prompt_result = compile_prompt_for_debug(
            db=db,
            ecosystem_id=agent.ecosystem_id,
            agent_id=agent.id,
            conversation_id=None,
            user_message=case.input_text,  # drives tool-relevance ranking
            include_memory=False,  # Eval is prompt-only, not memory-dependent
        )

        # Extract the assembled prompt
        system_prompt = prompt_result.get("final_system_prompt", "")
        analytics = prompt_result.get("analytics", {}) or {}
        tokens_used = int(analytics.get("prompt_tokens") or 0)

        # Invoke the LLM with the test case input via the provider factory client.
        # This uses the same credential cascade / provider wiring as the runtime.
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager

        config_manager = CascadingConfigManager(db)
        cfg = config_manager.get_all_settings_for_ecosystem(agent.ecosystem_id)

        llm = get_llm_client(
            provider=agent.provider,
            cfg=cfg,
            ecosystem_id=agent.ecosystem_id,
            agent_id=agent.id,
            model=model_override or agent.model,
        )

        # Build messages for BaseLLMClient.chat() — list of {role, content} dicts.
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": case.input_text},
        ]

        response_text = llm.chat(messages) or ""

    except Exception as e:
        error = str(e)[:1000]
        logger.warning(f"Eval case '{case.name}' LLM call failed: {e}")

    latency_ms = int((time.time() - start) * 1000)

    # Judge the response
    judge_result = judge_response(
        response_text=response_text,
        expected_behavior=case.expected_behavior,
        rubric=run.dataset.rubric if hasattr(run, "dataset") and run.dataset else None,
        expected_keywords=case.expected_keywords,
        expected_tool_calls=case.expected_tool_calls,
        actual_tool_calls=tools_called,
    )

    # -------------------- Teardown --------------------
    # Always runs, even if the LLM call raised, so setup-created state
    # does not leak into subsequent cases. Teardown errors are folded
    # into setup_errors for observability but never escalate to runner.
    teardown_errors = run_teardown(
        db,
        cleanup_handles=setup_outcome.cleanup_handles,
        explicit_teardown=case.teardown,
    )
    if teardown_errors:
        setup_errors_list.extend(teardown_errors)

    # Store result
    result = EvalResult(
        run_id=run.id,
        test_case_id=case.id,
        response_text=response_text[:10000],  # Cap at 10K chars
        tools_called=tools_called,
        scores=judge_result["scores"],
        overall_score=judge_result["overall_score"],
        reasoning=judge_result["reasoning"],
        passed=judge_result["passed"],
        keyword_hits=judge_result["keyword_hits"],
        tool_call_hits=judge_result["tool_call_hits"],
        tokens_used=tokens_used,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
        error=error,
        setup_errors=setup_errors_list or None,
    )
    db.add(result)
    db.commit()

    return {
        "case_name": case.name,
        "passed": judge_result["passed"],
        "overall_score": judge_result["overall_score"],
        "tokens_used": tokens_used,
        "cost_usd": cost_usd,
        "latency_ms": latency_ms,
        "error": error,
    }
