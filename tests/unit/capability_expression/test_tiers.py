"""Unit tests for the capability maturity ladder (tier ordering + composition rule)."""
from modules.capability_expression.tiers import (
    FLOOR_TIER,
    CapabilityTier,
    min_tier,
)


def test_tier_values_are_stable_serialized_strings():
    # These strings land in the census JSON / public API — pin them.
    assert CapabilityTier.WIRED.value == "wired"
    assert CapabilityTier.PROVEN_ONCE.value == "proven_once"
    assert CapabilityTier.PROVEN_RELIABLE.value == "proven_reliable"


def test_rank_orders_weakest_to_strongest():
    assert CapabilityTier.WIRED.rank < CapabilityTier.PROVEN_ONCE.rank
    assert CapabilityTier.PROVEN_ONCE.rank < CapabilityTier.PROVEN_RELIABLE.rank


def test_floor_tier_is_wired():
    assert FLOOR_TIER is CapabilityTier.WIRED


def test_min_tier_returns_weakest_constituent():
    assert (
        min_tier(
            [
                CapabilityTier.PROVEN_RELIABLE,
                CapabilityTier.PROVEN_ONCE,
                CapabilityTier.PROVEN_RELIABLE,
            ]
        )
        is CapabilityTier.PROVEN_ONCE
    )


def test_min_tier_all_same():
    assert (
        min_tier([CapabilityTier.PROVEN_RELIABLE, CapabilityTier.PROVEN_RELIABLE])
        is CapabilityTier.PROVEN_RELIABLE
    )


def test_min_tier_empty_fails_closed_to_floor():
    # A composite with no measured parts cannot claim a tier — it falls to the floor.
    assert min_tier([]) is FLOOR_TIER


def test_min_tier_one_wired_drags_the_whole_chain_down():
    # The IRL/SRL point: a single weak step governs the composite, regardless of the strong ones.
    assert (
        min_tier(
            [CapabilityTier.PROVEN_RELIABLE, CapabilityTier.WIRED, CapabilityTier.PROVEN_RELIABLE]
        )
        is CapabilityTier.WIRED
    )
