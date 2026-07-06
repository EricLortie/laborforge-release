"""Evidence-binding contract: bind a capability's static + dynamic evidence to a maturity tier.

Pure and deterministic. Thresholds are **passed in** (sourced from ``cascading_config`` at
runtime — see :meth:`MaturityThresholds.from_cascading_config`), never hardcoded, honoring the
platform's no-invented-numerical-defaults rule. **Fail-closed:** missing or insufficient evidence
resolves to the floor tier (``WIRED``), never an optimistic guess.

The two evidence dataclasses correspond to the plan's evidence layers:
  * :class:`StaticEvidence` — layer 2 ("built"): what exists in code for this capability.
  * :class:`DynamicEvidence` — layer 3 ("running"): what the live platform proves, over a window.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .tiers import FLOOR_TIER, CapabilityTier


@dataclass(frozen=True)
class StaticEvidence:
    """What *exists* in code for a capability (from the taxonomy + code-structure mapping)."""

    declared: bool = False           # present in capability_taxonomy.yaml
    implementing_tools: int = 0      # tools inferred to provide it (capability_inference)
    code_sites: int = 0              # mapped implementation sites (MCP / job / service / api)
    has_tests: bool = False

    @property
    def is_built(self) -> bool:
        """Built = declared in the taxonomy AND backed by at least one tool or code site.

        A capability that is merely declared with nothing implementing it is *not* built — it is a
        name without a referent, and must not earn even the floor tier's "built" framing.
        """
        return self.declared and (self.implementing_tools > 0 or self.code_sites > 0)


@dataclass(frozen=True)
class DynamicEvidence:
    """What the *running* platform proves, from telemetry over an evaluation window.

    ``success_rate`` is the ``pass@1``-style optimistic measure (any success). ``consistency`` is
    the ``pass^k``-style measure (success on *every* trial) when it has been measured, else ``None``
    — the distinction the reliability literature treats as load-bearing.
    """

    executions: int = 0
    successes: int = 0
    window_days: int = 0
    consistency: Optional[float] = None   # pass^k over k trials, if measured
    healthy: bool = True                  # no active DegradationState for owning agents/ecosystems

    @property
    def success_rate(self) -> Optional[float]:
        return (self.successes / self.executions) if self.executions > 0 else None


@dataclass(frozen=True)
class MaturityThresholds:
    """Tier gates — sourced from ``cascading_config`` (cascade + configurable).

    No numeric defaults: every value must be supplied (by config at runtime, or explicitly in
    tests), so a reliability number is never invented in code. If a config key is entirely unset
    the cascade returns ``None`` and construction fails loudly — a mis-config, not a silent guess.
    """

    proven_once_min_executions: int       # >= N real executions to clear `wired`
    proven_once_min_success_rate: float   # pass@1 floor for `proven_once`
    reliable_min_executions: int          # minimum sample before any reliability claim
    reliable_min_window_days: int         # evidence must span at least this window
    reliable_min_success_rate: float      # rolling SLI floor (the "SLO")
    reliable_min_consistency: float       # pass^k floor

    def __post_init__(self) -> None:
        missing = [name for name, val in self.__dict__.items() if val is None]
        if missing:
            raise ValueError(
                "MaturityThresholds is missing values for "
                + ", ".join(sorted(missing))
                + " — these must come from cascading_config, not a hardcoded default."
            )

    @classmethod
    def from_cascading_config(cls, config_manager, ecosystem_id: int) -> "MaturityThresholds":
        """Resolve thresholds through the cascade (ecosystem -> admin -> authoritative defaults).

        Delegates to ``config_manager.get_capability_maturity_thresholds`` so the canonical default
        values live in ``cascading_config`` (the sanctioned defaults layer), not here. The returned
        dict's keys match this dataclass's fields exactly; ``__post_init__`` still guards against a
        ``None`` slipping through.
        """
        return cls(**config_manager.get_capability_maturity_thresholds(ecosystem_id))


@dataclass(frozen=True)
class TierVerdict:
    """The computed maturity verdict plus a human-readable rationale (for the census / audit trail)."""

    tier: CapabilityTier
    rationale: str


def compute_tier(
    static: StaticEvidence,
    dynamic: DynamicEvidence,
    thresholds: MaturityThresholds,
) -> TierVerdict:
    """Bind evidence to a tier. Fail-closed: when in doubt, the lower tier.

    Order of checks is strongest-first; each higher tier subsumes the gates of the ones below.
    """
    # Not even built -> floor, with a rationale that distinguishes "undeclared" from "declared
    # but unimplemented" (the latter is a real gap worth surfacing).
    if not static.is_built:
        reason = (
            "declared in taxonomy but no implementing tool or code site found"
            if static.declared
            else "not declared in the capability taxonomy"
        )
        return TierVerdict(FLOOR_TIER, reason)

    sr = dynamic.success_rate

    # proven_reliable: sufficient sample over a real window, healthy, with both the rolling SLI
    # (pass@1) and the consistency (pass^k) gates cleared.
    if (
        dynamic.healthy
        and dynamic.executions >= thresholds.reliable_min_executions
        and dynamic.window_days >= thresholds.reliable_min_window_days
        and sr is not None
        and sr >= thresholds.reliable_min_success_rate
        and dynamic.consistency is not None
        and dynamic.consistency >= thresholds.reliable_min_consistency
    ):
        return TierVerdict(
            CapabilityTier.PROVEN_RELIABLE,
            f"{dynamic.successes}/{dynamic.executions} over {dynamic.window_days}d "
            f"(rate {sr:.2f}, consistency {dynamic.consistency:.2f}), healthy",
        )

    # proven_once: enough real executions at or above the pass@1 floor (measured, not demoed).
    if (
        dynamic.executions >= thresholds.proven_once_min_executions
        and sr is not None
        and sr >= thresholds.proven_once_min_success_rate
    ):
        return TierVerdict(
            CapabilityTier.PROVEN_ONCE,
            f"{dynamic.successes}/{dynamic.executions} successful (rate {sr:.2f}); "
            "not yet shown reliable over a window",
        )

    return TierVerdict(
        CapabilityTier.WIRED,
        "built; insufficient runtime evidence for a proven tier",
    )
