"""Unit tests for the inert A/B verdict core (pure; no DB, no execution)."""
from modules.capability_expression.ab_evaluation import (
    ConfigEvalSummary,
    compare_configs,
    verdict_to_evidence,
)

_TOL = 0.02            # allow a 2-point quality dip
_MIN_COST_IMPROVE = 0.2  # require >=20% cheaper to call it a cost win


def _summary(ref, passed, total, cost):
    return ConfigEvalSummary(config_ref=ref, cases_total=total, cases_passed=passed, cost_usd_per_run=cost)


def test_cost_win_at_quality_hold_promotes():
    base = _summary("A", 49, 50, 0.0021)
    cand = _summary("B", 49, 50, 0.0008)  # same quality, ~62% cheaper
    v = compare_configs("content.summarize", base, cand, quality_tolerance=_TOL, min_cost_improvement=_MIN_COST_IMPROVE)
    assert v.promote is True
    assert v.winner == "candidate"


def test_quality_regression_blocks_even_when_cheaper():
    base = _summary("A", 49, 50, 0.0021)
    cand = _summary("B", 40, 50, 0.0008)  # cheaper but quality fell well past tolerance
    v = compare_configs("content.summarize", base, cand, quality_tolerance=_TOL, min_cost_improvement=_MIN_COST_IMPROVE)
    assert v.promote is False
    assert v.winner == "baseline"


def test_quality_win_at_equal_cost_promotes():
    base = _summary("A", 45, 50, 0.0010)
    cand = _summary("B", 49, 50, 0.0010)  # strictly better, same cost
    v = compare_configs("content.summarize", base, cand, quality_tolerance=_TOL, min_cost_improvement=_MIN_COST_IMPROVE)
    assert v.promote is True
    assert v.winner == "candidate"


def test_quality_win_but_more_expensive_does_not_promote():
    base = _summary("A", 45, 50, 0.0010)
    cand = _summary("B", 49, 50, 0.0020)  # better quality but pricier, not materially cheaper
    v = compare_configs("content.summarize", base, cand, quality_tolerance=_TOL, min_cost_improvement=_MIN_COST_IMPROVE)
    assert v.promote is False
    assert v.winner == "baseline"


def test_insufficient_cases_is_no_promote():
    base = _summary("A", 0, 0, 0.0)
    cand = _summary("B", 10, 10, 0.0001)
    v = compare_configs("content.summarize", base, cand, quality_tolerance=_TOL, min_cost_improvement=_MIN_COST_IMPROVE)
    assert v.promote is False
    assert "insufficient" in v.rationale


def test_verdict_to_evidence_shape():
    base = _summary("A", 49, 50, 0.0021)
    cand = _summary("B", 49, 50, 0.0008)
    v = compare_configs("content.summarize", base, cand, quality_tolerance=_TOL, min_cost_improvement=_MIN_COST_IMPROVE)
    ev = verdict_to_evidence(v)
    assert ev["source"] == "ab_eval"
    assert ev["capability_id"] == "content.summarize"
    assert ev["promote"] is True
    assert ev["candidate"]["pass_rate"] == 0.98
    assert ev["baseline"]["config_ref"] == "A"
    assert "rationale" in ev
