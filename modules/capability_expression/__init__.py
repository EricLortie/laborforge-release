"""Capability Expression System — the spine that expresses what the platform can *reliably* do.

Binds a capability's static evidence (built) and dynamic evidence (running) to an honest,
evidence-based maturity tier (the *proven* axis), kept orthogonal to the completeness axis carried
by the capability census. See ``docs/plans/CAPABILITY_EXPRESSION_SYSTEM.md``.

This package is the pure spine: the tier ladder + the evidence-binding contract. Persistence
(``CapabilityMaturityRecord``), the static-evidence computation, and the surfacing seams build on
top of it.
"""
from __future__ import annotations

from .contract import (
    DynamicEvidence,
    MaturityThresholds,
    StaticEvidence,
    TierVerdict,
    compute_tier,
)
from .tiers import FLOOR_TIER, CapabilityTier, min_tier

__all__ = [
    "CapabilityTier",
    "FLOOR_TIER",
    "min_tier",
    "StaticEvidence",
    "DynamicEvidence",
    "MaturityThresholds",
    "TierVerdict",
    "compute_tier",
]
