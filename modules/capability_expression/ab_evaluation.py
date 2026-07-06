"""A/B config evaluation — the verdict rule + evidence shape (inert core).

The plan ``docs/plans/AGENT_CONFIG_AB_EVALUATION.md`` proposes an offline harness that replays one
``EvalDataset`` through two agent-config versions (baseline ``A`` vs candidate ``B``), scores both
(judge + cost ledger), and records the result as capability evidence — so a config change
(e.g. the summarizer doing the same job for fewer tokens) is **proven, not a hunch**.

This module is the *inert core* of that: the pure **promotion rule** (`compare_configs`) and the
**evidence payload shape** (`verdict_to_evidence`). It runs nothing, spends no tokens, touches no
launch path, and writes nothing to the database — so it is safe to land before launch while the
actual harness (replay execution + golden corpus + persistence) is deferred to after launch.

Deliberately NOT here (belongs to the harness build): replaying inputs through versioned configs
(`version_service` + agent execution), and **persisting** a verdict — persistence collides with the
per-capability `CapabilityMaturityRecord` unique row and needs the harness to decide update-in-place
vs. an evidence sub-list, so it isn't a safe pre-launch deposit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ConfigEvalSummary:
    """Aggregate result of running one config through an eval set (+ its cost).

    ``config_ref`` is an entity-version reference, e.g. ``"agent:summarizer@v3"``. Sourced by the
    harness from ``EvalRun``/``EvalResult`` (pass/fail) + ``UnifiedCostRecord`` (cost) — this module
    only reasons over the summary.
    """

    config_ref: str
    cases_total: int
    cases_passed: int
    cost_usd_per_run: float
    avg_latency_ms: Optional[float] = None

    @property
    def pass_rate(self) -> Optional[float]:
        return (self.cases_passed / self.cases_total) if self.cases_total > 0 else None


@dataclass(frozen=True)
class ABVerdict:
    """The comparison outcome: is the candidate a promotable win over the baseline?"""

    capability_id: str
    baseline: ConfigEvalSummary
    candidate: ConfigEvalSummary
    promote: bool
    winner: str  # "candidate" | "baseline" | "tie"
    rationale: str


def _cost_delta_pct(baseline_cost: float, candidate_cost: float) -> Optional[float]:
    """Candidate cost change vs baseline as a signed fraction (negative = cheaper)."""
    if baseline_cost <= 0:
        return None
    return (candidate_cost - baseline_cost) / baseline_cost


def compare_configs(
    capability_id: str,
    baseline: ConfigEvalSummary,
    candidate: ConfigEvalSummary,
    *,
    quality_tolerance: float,
    min_cost_improvement: float,
) -> ABVerdict:
    """Apply the plan's promotion rule. Pure — no I/O, no execution.

    Promote the candidate iff it **holds quality** within ``quality_tolerance`` AND is **materially
    cheaper** (cost down by at least ``min_cost_improvement``), OR it **strictly improves quality**
    at no worse cost (the symmetric quality-win case). Thresholds are passed in — the harness
    sources them from config; this function invents nothing.
    """
    bp, cp = baseline.pass_rate, candidate.pass_rate
    if bp is None or cp is None:
        return ABVerdict(
            capability_id, baseline, candidate, promote=False, winner="tie",
            rationale="insufficient eval cases to compare",
        )

    quality_held = cp >= bp - quality_tolerance
    quality_better = cp > bp
    cost_materially_lower = candidate.cost_usd_per_run <= baseline.cost_usd_per_run * (1.0 - min_cost_improvement)
    cost_not_worse = candidate.cost_usd_per_run <= baseline.cost_usd_per_run

    promote = (quality_held and cost_materially_lower) or (quality_better and cost_not_worse)

    if promote:
        winner = "candidate"
    elif bp > cp or baseline.cost_usd_per_run < candidate.cost_usd_per_run:
        winner = "baseline"
    else:
        winner = "tie"

    delta = _cost_delta_pct(baseline.cost_usd_per_run, candidate.cost_usd_per_run)
    delta_str = f"{delta * 100:+.0f}% cost" if delta is not None else "cost n/a"
    rationale = (
        f"candidate {candidate.cases_passed}/{candidate.cases_total} ({cp:.2f}) "
        f"${candidate.cost_usd_per_run:.4f}/run vs baseline {baseline.cases_passed}/{baseline.cases_total} "
        f"({bp:.2f}) ${baseline.cost_usd_per_run:.4f}/run — {delta_str}; "
        + ("promote" if promote else f"hold ({winner} wins)")
    )
    return ABVerdict(capability_id, baseline, candidate, promote, winner, rationale)


def verdict_to_evidence(verdict: ABVerdict) -> dict:
    """Render the verdict as a capability-evidence payload (``source='ab_eval'``).

    This is the shape the harness will attach to a ``CapabilityMaturityRecord``'s evidence once the
    persistence semantics are settled — kept here so the binding format is fixed, without doing the
    write.
    """
    def _summary(s: ConfigEvalSummary) -> dict:
        return {
            "config_ref": s.config_ref,
            "cases_total": s.cases_total,
            "cases_passed": s.cases_passed,
            "pass_rate": s.pass_rate,
            "cost_usd_per_run": s.cost_usd_per_run,
            "avg_latency_ms": s.avg_latency_ms,
        }

    return {
        "source": "ab_eval",
        "capability_id": verdict.capability_id,
        "promote": verdict.promote,
        "winner": verdict.winner,
        "baseline": _summary(verdict.baseline),
        "candidate": _summary(verdict.candidate),
        "rationale": verdict.rationale,
    }
