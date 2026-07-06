"""The capability maturity ladder — the *proven* axis of the Capability Expression System.

Three tiers, ordered weakest -> strongest: ``WIRED`` < ``PROVEN_ONCE`` < ``PROVEN_RELIABLE``.
This is the evidence-based "does it actually work" axis, deliberately *orthogonal* to the
completeness axis (Shipped / Partial / Mature / Dormant) carried by the capability census.

It maps onto the field's prior art: MLTRL gates, ``pass@k`` / ``pass^k`` consistency, SRE SLOs,
and SAE-style oversight posture. See ``docs/plans/CAPABILITY_EXPRESSION_SYSTEM.md`` for the
full rationale, the composition rule, and the honest caveats.
"""
from __future__ import annotations

from enum import Enum
from typing import Iterable


class CapabilityTier(str, Enum):
    """Evidence-based maturity of a single capability.

    ``str`` mixin so the value serializes directly (e.g. into the census JSON / API).
    """

    #: Built and executes end-to-end at least once off-prod. No reliability claim. Never autonomous.
    WIRED = "wired"
    #: Completes its real task on real data, measured once; not yet shown consistent. Human-in-the-loop.
    PROVEN_ONCE = "proven_once"
    #: Consistent in production within an error budget, monitored, with rollback. May run
    #: autonomous-within-scope.
    PROVEN_RELIABLE = "proven_reliable"

    @property
    def rank(self) -> int:
        """Strength ordering (0 = weakest). Use this rather than ``<`` — the ``str`` mixin
        already defines lexical comparison, which is not the ordering we mean."""
        return _TIER_ORDER[self]


_TIER_ORDER = {
    CapabilityTier.WIRED: 0,
    CapabilityTier.PROVEN_ONCE: 1,
    CapabilityTier.PROVEN_RELIABLE: 2,
}

#: The weakest tier — the fail-closed floor when evidence is absent or insufficient.
FLOOR_TIER = CapabilityTier.WIRED


def min_tier(tiers: Iterable[CapabilityTier]) -> CapabilityTier:
    """Composition rule (borrowed from IRL/SRL): a composite's tier is the **minimum** of its parts.

    A workflow / orchestration is only as proven as its weakest constituent capability **and** its
    weakest integration — a chain of ``proven_reliable`` steps is *not* automatically a
    ``proven_reliable`` chain, because per-step reliability compounds. Empty input fails closed to
    the floor tier (we cannot claim a tier for nothing).
    """
    materialized = list(tiers)
    if not materialized:
        return FLOOR_TIER
    return min(materialized, key=lambda t: t.rank)
