"""
Legacy workflow function compatibility module.

Some system workflows reference `modules.workflows.functions.*` paths that were
never implemented as a concrete module. These lightweight helpers provide stable
function targets so existing workflow definitions can execute safely.
"""

from typing import Any, Dict, List, Optional


def deduplicate_content(items: Optional[List[Any]] = None, key: Optional[str] = None, **_: Any) -> Dict[str, Any]:
    """Deduplicate a list while preserving order."""
    items = items or []
    seen = set()
    deduped: List[Any] = []

    for item in items:
        if key and isinstance(item, dict):
            identity = item.get(key)
        else:
            identity = str(item)
        if identity in seen:
            continue
        seen.add(identity)
        deduped.append(item)

    return {"items": deduped, "count": len(deduped)}


def load_evaluation_criteria(
    criteria: Optional[List[Dict[str, Any]]] = None,
    thresholds: Optional[Dict[str, float]] = None,
    **_: Any,
) -> Dict[str, Any]:
    """Return evaluation criteria and thresholds with sane defaults."""
    return {
        "criteria": criteria or [],
        "thresholds": thresholds or {"high": 0.8, "medium": 0.5},
    }


def classify_by_threshold(
    score: Optional[float] = None,
    scores: Optional[List[float]] = None,
    thresholds: Optional[Dict[str, float]] = None,
    **_: Any,
) -> Dict[str, Any]:
    """Classify score(s) using configurable thresholds."""
    thresholds = thresholds or {"high": 0.8, "medium": 0.5}
    values = scores if scores is not None else ([score] if score is not None else [])

    def _label(value: float) -> str:
        if value >= thresholds.get("high", 0.8):
            return "high"
        if value >= thresholds.get("medium", 0.5):
            return "medium"
        return "low"

    classes = [{"score": value, "label": _label(float(value))} for value in values]
    return {"classifications": classes, "count": len(classes)}


def check_routine_constraints(
    required_checks: Optional[List[str]] = None,
    context: Optional[Dict[str, Any]] = None,
    **_: Any,
) -> Dict[str, Any]:
    """Minimal constraint evaluation for routine workflows."""
    context = context or {}
    missing = [check for check in (required_checks or []) if not context.get(check)]
    return {
        "allowed": len(missing) == 0,
        "missing_constraints": missing,
    }


def aggregate_routine_results(results: Optional[List[Dict[str, Any]]] = None, **_: Any) -> Dict[str, Any]:
    """Aggregate generic routine execution results."""
    results = results or []
    successes = sum(1 for item in results if item.get("success", True))
    failures = len(results) - successes
    return {
        "total": len(results),
        "successes": successes,
        "failures": failures,
        "all_successful": failures == 0,
    }


def aggregate_test_results(results: Optional[List[Dict[str, Any]]] = None, **_: Any) -> Dict[str, Any]:
    """Aggregate test records into pass/fail summary."""
    results = results or []
    passed = sum(1 for item in results if item.get("passed") is True or item.get("status") == "passed")
    failed = sum(1 for item in results if item.get("passed") is False or item.get("status") == "failed")
    skipped = len(results) - passed - failed
    return {
        "total": len(results),
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "pass_rate": (passed / len(results)) if results else 0.0,
    }
