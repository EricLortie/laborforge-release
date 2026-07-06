"""
LLM-as-Judge for eval scoring.

Uses the platform's own LLM infrastructure to evaluate agent responses
against expected behaviour specs and weighted rubrics.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Default pass threshold — responses scoring below this are "failed"
DEFAULT_PASS_THRESHOLD = 0.6


def judge_response(
    response_text: str,
    expected_behavior: str,
    rubric: Optional[Dict[str, float]] = None,
    expected_keywords: Optional[List[str]] = None,
    expected_tool_calls: Optional[List[str]] = None,
    actual_tool_calls: Optional[List[str]] = None,
    pass_threshold: float = DEFAULT_PASS_THRESHOLD,
) -> Dict[str, Any]:
    """Score an agent response using heuristic + keyword matching.

    This is the fast, no-LLM-cost judge. It checks:
    - Keyword coverage (expected keywords appear in response)
    - Tool call coverage (expected tools were called)
    - Response non-emptiness
    - Length sanity

    For LLM-as-judge scoring, use `judge_response_llm` (costs tokens).

    Returns:
        Dict with scores, overall_score, passed, reasoning, keyword_hits, tool_call_hits.
    """
    scores: Dict[str, float] = {}
    reasoning_parts: List[str] = []

    # Keyword check
    keyword_hits: List[str] = []
    if expected_keywords:
        response_lower = (response_text or "").lower()
        for kw in expected_keywords:
            if kw.lower() in response_lower:
                keyword_hits.append(kw)
        coverage = len(keyword_hits) / len(expected_keywords) if expected_keywords else 1.0
        scores["keyword_coverage"] = coverage
        if coverage < 1.0:
            missing = [k for k in expected_keywords if k.lower() not in response_lower]
            reasoning_parts.append(f"Missing keywords: {missing}")
        else:
            reasoning_parts.append("All expected keywords present")

    # Tool call check
    tool_call_hits: List[str] = []
    if expected_tool_calls:
        actual = set(actual_tool_calls or [])
        for tool in expected_tool_calls:
            if tool in actual:
                tool_call_hits.append(tool)
        coverage = len(tool_call_hits) / len(expected_tool_calls) if expected_tool_calls else 1.0
        scores["tool_coverage"] = coverage
        if coverage < 1.0:
            missing = [t for t in expected_tool_calls if t not in actual]
            reasoning_parts.append(f"Missing tool calls: {missing}")
        else:
            reasoning_parts.append("All expected tools called")

    # Response quality heuristics
    if not response_text or not response_text.strip():
        scores["response_quality"] = 0.0
        reasoning_parts.append("Empty response")
    elif len(response_text.strip()) < 20:
        scores["response_quality"] = 0.3
        reasoning_parts.append("Very short response")
    else:
        scores["response_quality"] = 0.8
        reasoning_parts.append("Non-empty response with reasonable length")

    # If no rubric, weight all scores equally
    if rubric and scores:
        # Map rubric criteria to available scores
        weighted_sum = 0.0
        weight_sum = 0.0
        for criterion, weight in rubric.items():
            if criterion in scores:
                weighted_sum += scores[criterion] * weight
                weight_sum += weight
            else:
                # Rubric criterion not checkable by heuristics — assign neutral
                scores[criterion] = 0.5
                weighted_sum += 0.5 * weight
                weight_sum += weight
        overall = weighted_sum / weight_sum if weight_sum > 0 else 0.5
    elif scores:
        overall = sum(scores.values()) / len(scores)
    else:
        overall = 0.5  # No checks applicable

    passed = overall >= pass_threshold

    return {
        "scores": scores,
        "overall_score": round(overall, 3),
        "passed": passed,
        "reasoning": "; ".join(reasoning_parts) if reasoning_parts else "No checks applicable",
        "keyword_hits": keyword_hits,
        "tool_call_hits": tool_call_hits,
    }


# ---------------------------------------------------------------------------
# LLM-as-judge
# ---------------------------------------------------------------------------


def judge_response_llm(
    db,
    response_text: str,
    expected_behavior: str,
    rubric: Optional[Dict[str, float]] = None,
    expected_keywords: Optional[List[str]] = None,
    expected_tool_calls: Optional[List[str]] = None,
    actual_tool_calls: Optional[List[str]] = None,
    heuristic_tool_coverage: Optional[float] = None,
    pass_threshold: float = DEFAULT_PASS_THRESHOLD,
) -> Dict[str, Any]:
    """Invoke the platform 'evaluator' agent to score a response semantically.

    This complements, rather than replaces, `judge_response`. Tool-call
    coverage is deterministic and remains heuristic. Response quality,
    keyword coverage (interpreted semantically — concept presence, not
    literal strings), and behavior match are delegated to the evaluator.

    Args:
        db: SQLAlchemy session for loading the evaluator agent + calling the provider.
        response_text: The agent-under-test's response.
        expected_behavior: Dataset test case's expected_behavior field.
        rubric: Dataset rubric weights (criterion -> weight). Keys drive
            which criteria the evaluator scores.
        expected_keywords: Optional; passed to evaluator as semantic
            concept hints.
        expected_tool_calls: Optional; shown to evaluator for context.
        actual_tool_calls: Actual tool calls (for completeness).
        heuristic_tool_coverage: Precomputed tool_coverage in 0.0-1.0.
            If provided, is merged into the final scores unchanged.
        pass_threshold: Passing threshold (default 0.6).

    Returns:
        Dict with the same shape as judge_response(): scores, overall_score,
        passed, reasoning, keyword_hits (empty — evaluator uses semantic
        match), tool_call_hits.

        On any error (evaluator agent missing, LLM call fails, JSON parse
        error), returns a dict with `error` populated and `overall_score=0.0`.
        Callers should fall back to heuristic scoring.
    """
    from modules.models import Agent
    from modules.conversations.prompt_debugger import compile_prompt_for_debug
    from modules.providers.factory import get_llm_client
    from modules.cascading_config import CascadingConfigManager

    evaluator = db.query(Agent).filter(Agent.slug == "evaluator").first()
    if evaluator is None:
        return {
            "scores": {},
            "overall_score": 0.0,
            "passed": False,
            "reasoning": "Evaluator agent not found; cannot LLM-judge.",
            "keyword_hits": [],
            "tool_call_hits": [],
            "error": "evaluator_agent_missing",
        }

    # Build the judge request as a user message. The evaluator's system
    # prompt (in agent.yaml) already defines the output contract.
    rubric_display = rubric or {"response_quality": 1.0}
    user_payload = {
        "response_text": response_text,
        "expected_behavior": expected_behavior,
        "rubric": rubric_display,
        "expected_keywords": expected_keywords or [],
        "expected_tool_calls": expected_tool_calls or [],
        "actual_tool_calls": actual_tool_calls or [],
    }
    user_message = (
        "Judge the following agent response. Return JSON matching "
        "EvaluatorResponse. Do not include prose before or after.\n\n"
        + json.dumps(user_payload, indent=2, ensure_ascii=False)
    )

    try:
        prompt_result = compile_prompt_for_debug(
            db=db,
            ecosystem_id=evaluator.ecosystem_id,
            agent_id=evaluator.id,
            conversation_id=None,
            user_message=user_message,
            include_memory=False,
        )
        system_prompt = prompt_result.get("final_system_prompt", "") or ""

        config_manager = CascadingConfigManager(db)
        cfg = config_manager.get_all_settings_for_ecosystem(evaluator.ecosystem_id)
        llm = get_llm_client(
            provider=evaluator.provider,
            cfg=cfg,
            ecosystem_id=evaluator.ecosystem_id,
            agent_id=evaluator.id,
            model=evaluator.model,
        )

        raw = llm.chat([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ]) or ""
    except Exception as e:
        logger.exception("LLM judge failed to invoke evaluator: %s", e)
        return {
            "scores": {},
            "overall_score": 0.0,
            "passed": False,
            "reasoning": f"LLM judge invocation failed: {e}",
            "keyword_hits": [],
            "tool_call_hits": [],
            "error": "invocation_failed",
        }

    # Parse JSON. Evaluator is configured for native structured output
    # via response_format=json, but we also tolerate ```json fenced
    # blocks or trailing whitespace for robustness.
    parsed = _parse_evaluator_json(raw)
    if parsed is None:
        return {
            "scores": {},
            "overall_score": 0.0,
            "passed": False,
            "reasoning": "Evaluator returned unparseable JSON",
            "keyword_hits": [],
            "tool_call_hits": [],
            "error": "unparseable_json",
            "raw": (raw or "")[:500],
        }

    scores = {k: float(v) for k, v in (parsed.get("scores") or {}).items() if isinstance(v, (int, float))}

    # Merge in heuristic tool_coverage (authoritative for tool calls).
    if heuristic_tool_coverage is not None and "tool_coverage" in (rubric or {}):
        scores["tool_coverage"] = float(heuristic_tool_coverage)

    # Recompute overall from the merged scores using the rubric weights
    # (rather than trusting the evaluator's overall_score verbatim) so
    # tool_coverage overrides are reflected.
    if rubric and scores:
        weighted_sum = 0.0
        weight_sum = 0.0
        for criterion, weight in rubric.items():
            if criterion in scores:
                weighted_sum += scores[criterion] * weight
                weight_sum += weight
            else:
                scores.setdefault(criterion, 0.5)
                weighted_sum += 0.5 * weight
                weight_sum += weight
        overall = weighted_sum / weight_sum if weight_sum > 0 else float(parsed.get("overall_score") or 0.0)
    else:
        overall = float(parsed.get("overall_score") or 0.0)

    passed = overall >= pass_threshold

    return {
        "scores": scores,
        "overall_score": round(overall, 3),
        "passed": passed,
        "reasoning": str(parsed.get("reasoning") or ""),
        "keyword_hits": [],  # Evaluator uses semantic match, not literal keywords
        "tool_call_hits": [],  # Tool hits remain the heuristic scorer's purview
    }


def _parse_evaluator_json(raw: str) -> Optional[Dict[str, Any]]:
    """Tolerant JSON parse for Evaluator responses.

    Handles plain JSON, ```json ... ``` fenced blocks, and responses
    with leading/trailing whitespace or stray prose.
    """
    if not raw:
        return None
    text = raw.strip()

    # Strip common code-fence wrappers.
    if text.startswith("```"):
        # Find first newline after the opening fence
        nl = text.find("\n")
        if nl != -1:
            text = text[nl + 1:]
        if text.endswith("```"):
            text = text[: -3]
        text = text.strip()

    # Fast path: try the whole thing.
    try:
        return json.loads(text)
    except Exception:
        pass

    # Fallback: first balanced { ... } block.
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(text)):
        c = text[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start : i + 1])
                except Exception:
                    return None
    return None
