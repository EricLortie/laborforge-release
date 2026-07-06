"""Unit tests for the evidence-binding contract (compute_tier + thresholds + evidence)."""
import pytest

from modules.capability_expression.contract import (
    DynamicEvidence,
    MaturityThresholds,
    StaticEvidence,
    compute_tier,
)
from modules.capability_expression.tiers import CapabilityTier


# Explicit test thresholds. (Production sources these from cascading_config; using literals in a
# test is fine — the no-invented-defaults rule is about runtime code, not test fixtures.)
def thresholds(**overrides) -> MaturityThresholds:
    base = dict(
        proven_once_min_executions=5,
        proven_once_min_success_rate=0.8,
        reliable_min_executions=30,
        reliable_min_window_days=7,
        reliable_min_success_rate=0.95,
        reliable_min_consistency=0.9,
    )
    base.update(overrides)
    return MaturityThresholds(**base)


def test_undeclared_capability_is_floor():
    v = compute_tier(StaticEvidence(declared=False), DynamicEvidence(), thresholds())
    assert v.tier is CapabilityTier.WIRED
    assert "not declared" in v.rationale


def test_declared_but_unimplemented_is_floor_with_gap_rationale():
    v = compute_tier(
        StaticEvidence(declared=True, implementing_tools=0, code_sites=0),
        DynamicEvidence(),
        thresholds(),
    )
    assert v.tier is CapabilityTier.WIRED
    assert "no implementing tool" in v.rationale


def test_built_but_no_runtime_evidence_is_wired():
    v = compute_tier(
        StaticEvidence(declared=True, implementing_tools=2),
        DynamicEvidence(executions=0),
        thresholds(),
    )
    assert v.tier is CapabilityTier.WIRED
    assert "insufficient runtime evidence" in v.rationale


def test_enough_successful_executions_is_proven_once():
    v = compute_tier(
        StaticEvidence(declared=True, implementing_tools=1),
        DynamicEvidence(executions=10, successes=9),  # rate 0.9 >= 0.8, count 10 >= 5
        thresholds(),
    )
    assert v.tier is CapabilityTier.PROVEN_ONCE


def test_low_success_rate_stays_wired():
    v = compute_tier(
        StaticEvidence(declared=True, implementing_tools=1),
        DynamicEvidence(executions=10, successes=4),  # rate 0.4 < 0.8
        thresholds(),
    )
    assert v.tier is CapabilityTier.WIRED


def test_meets_all_gates_is_proven_reliable():
    v = compute_tier(
        StaticEvidence(declared=True, implementing_tools=3),
        DynamicEvidence(executions=50, successes=49, window_days=14, consistency=0.95, healthy=True),
        thresholds(),
    )
    assert v.tier is CapabilityTier.PROVEN_RELIABLE


def test_reliable_sample_but_short_window_is_only_proven_once():
    # High rate + big sample, but the evidence doesn't span the required window yet.
    v = compute_tier(
        StaticEvidence(declared=True, implementing_tools=3),
        DynamicEvidence(executions=50, successes=49, window_days=2, consistency=0.99),
        thresholds(),
    )
    assert v.tier is CapabilityTier.PROVEN_ONCE


def test_missing_consistency_cannot_be_reliable():
    # pass^k unmeasured -> we won't grant the reliable tier on pass@1 alone.
    v = compute_tier(
        StaticEvidence(declared=True, implementing_tools=3),
        DynamicEvidence(executions=50, successes=49, window_days=14, consistency=None),
        thresholds(),
    )
    assert v.tier is CapabilityTier.PROVEN_ONCE


def test_unhealthy_degrades_out_of_reliable():
    # Same evidence as the reliable case, but an active degradation drops the claim.
    v = compute_tier(
        StaticEvidence(declared=True, implementing_tools=3),
        DynamicEvidence(executions=50, successes=49, window_days=14, consistency=0.95, healthy=False),
        thresholds(),
    )
    assert v.tier is CapabilityTier.PROVEN_ONCE


def test_success_rate_none_when_no_executions():
    assert DynamicEvidence(executions=0).success_rate is None
    assert DynamicEvidence(executions=4, successes=3).success_rate == pytest.approx(0.75)


def test_thresholds_reject_unset_config_value():
    # A None (entirely-unset cascade key) must fail loudly, not coerce to a guess.
    with pytest.raises(ValueError):
        MaturityThresholds(
            proven_once_min_executions=None,
            proven_once_min_success_rate=0.8,
            reliable_min_executions=30,
            reliable_min_window_days=7,
            reliable_min_success_rate=0.95,
            reliable_min_consistency=0.9,
        )


def test_thresholds_from_cascading_config_delegates_to_the_getter():
    seen = {}

    class FakeConfig:
        def get_capability_maturity_thresholds(self, ecosystem_id):
            seen["ecosystem_id"] = ecosystem_id
            return dict(
                proven_once_min_executions=5,
                proven_once_min_success_rate=0.8,
                reliable_min_executions=30,
                reliable_min_window_days=7,
                reliable_min_success_rate=0.95,
                reliable_min_consistency=0.9,
            )

    t = MaturityThresholds.from_cascading_config(FakeConfig(), ecosystem_id=7)
    assert seen["ecosystem_id"] == 7
    assert t.reliable_min_success_rate == 0.95
    assert t.proven_once_min_executions == 5
