"""Oversight policy resolver — the autonomy-gating decision spine (AEP v0).

Phase 0 of ``docs/architecture/AGENTIAL_AUTONOMY_GATING_SPINE.md``; the
contracts here are the protocol objects described in
``docs/architecture/AUTONOMOUS_ECOSYSTEM_PROTOCOL.md`` (Scope, Capability,
OversightLevel, Decision, Policy Document).

This module answers ONE question, capability-keyed:

    What level of oversight does this action require — here, for this
    tenant, in this jurisdiction, in this environment, right now?

It does NOT execute the answer. Executors already exist per level and are
wired at the chokepoints in Phase 1 (``ApprovalGateService`` for
human_approval/dual_control, ``TaskApprovalService`` for agent_review,
``contact_human``/``NotificationService`` for notify,
``activity_control`` for forbidden). ``decide()`` is pure: resolving a
decision never mutates state, so it is safe to call speculatively, from
simulations, or per tool-dispatch on the hot path.

Resolution layers (composed, not first-match):

1. **Base level** — the platform policy document
   (``imports/packages/platform/system/oversight_policy.yaml``) overlaid
   with admin- and tenant-ecosystem settings via the cascading config
   (``ecosystems.settings["oversight"]``). The most specific matching
   capability pattern wins (exact > wildcard > category).
2. **Agent floor (raise-only)** — ``agent.settings["oversight"]`` may RAISE
   the level for capabilities, never lower it. The agent-settings surface
   is partially self-configurable (``consent.configure_self_settings``),
   so it must only be able to add caution. Tenant operators who want to
   *lower* a specific agent's level do so in ecosystem settings, which
   agents cannot write.
3. **Environment floor** — ``environment_floors.<env>`` from the merged
   policy, keyed by ``get_current_environment()`` (no bespoke env vars).
4. **Jurisdiction floor** — the tenant's declared compliance frameworks
   (``EcosystemDataResidencyConfig`` → ``DataResidencyPolicy.strategy_config
   .compliance_frameworks``) select ``region_floors.<framework>`` maps.
   Floor lookup only; full residency enforcement (allowed_regions /
   on_violation on data movement) is Phase 2.

Floors compose by ``max()`` over the ladder — the most cautious layer wins.

Design constraints (mirrors ``approval_policy_service``):

- **Hot path.** The platform YAML is process-cached; everything else is a
  couple of indexed lookups.
- **Fail closed.** Any unexpected exception yields ``human_approval``
  (source ``resolver_error``) — never silent passage. Unknown level
  strings in config likewise coerce to ``human_approval`` with a warning.
- **Soft-launch aware.** ``enforcement`` (disabled/log_only/enforced) is
  surfaced on every decision; in ``log_only`` the chokepoints log what
  would have happened and proceed. A tenant overlay can RAISE enforcement
  but never lower it below the platform document's mode.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from threading import RLock
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import yaml
from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.import_path_resolver import get_system_file
from modules.mcp_environment_profiles import get_current_environment

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# The OversightLevel ladder (AEP §5.3)
# ---------------------------------------------------------------------------

LEVEL_AUTONOMOUS = "autonomous"          # L0 — act, no gate
LEVEL_OBSERVED = "observed"              # L1 — act, audited; async agent review
LEVEL_AGENT_REVIEW = "agent_review"      # L2 — a second agent approves first
LEVEL_NOTIFY = "notify"                  # L3 — act; human notified, can intervene
LEVEL_HUMAN_APPROVAL = "human_approval"  # L4 — blocks on a human decision
LEVEL_DUAL_CONTROL = "dual_control"      # L5 — blocks on N approvers
LEVEL_FORBIDDEN = "forbidden"            # L6 — capability disabled in context

OVERSIGHT_LEVEL_RANKS: Dict[str, int] = {
    LEVEL_AUTONOMOUS: 0,
    LEVEL_OBSERVED: 1,
    LEVEL_AGENT_REVIEW: 2,
    LEVEL_NOTIFY: 3,
    LEVEL_HUMAN_APPROVAL: 4,
    LEVEL_DUAL_CONTROL: 5,
    LEVEL_FORBIDDEN: 6,
}

# Levels at or above this rank require a gate to run before the action.
_GATED_FROM_RANK = OVERSIGHT_LEVEL_RANKS[LEVEL_AGENT_REVIEW]
# Levels at or above this rank put a human in the loop.
_HUMAN_FROM_RANK = OVERSIGHT_LEVEL_RANKS[LEVEL_NOTIFY]

ENFORCEMENT_DISABLED = "disabled"
ENFORCEMENT_LOG_ONLY = "log_only"
ENFORCEMENT_ENFORCED = "enforced"

_ENFORCEMENT_RANKS: Dict[str, int] = {
    ENFORCEMENT_DISABLED: 0,
    ENFORCEMENT_LOG_ONLY: 1,
    ENFORCEMENT_ENFORCED: 2,
}


@dataclass(frozen=True)
class OversightDecision:
    """The resolved answer for one (capability, principal, tenant) tuple.

    Attributes:
        level: One of the OversightLevel ladder strings.
        rank: Numeric rank of ``level`` (for comparisons).
        enforcement: disabled/log_only/enforced — whether chokepoints act
            on the decision or merely log it.
        capability: The capability that was resolved (echoed for audit).
        source: Which policy entry produced the base level
            ("policy:<pattern>", "policy_default", "resolver_error").
        floors_applied: Audit trail of every floor that raised the level,
            e.g. ("agent:content.*", "environment:prod:terminal.*",
            "region:PIPEDA:communication.*").
        reason: Human-readable explanation — agents read this (AEP
            agent-legibility principle), so keep it plain language.
    """

    level: str
    rank: int
    enforcement: str
    capability: str
    source: str
    floors_applied: Tuple[str, ...] = ()
    reason: Optional[str] = None

    @property
    def requires_gate(self) -> bool:
        """True when an executor must run before the action (L2+)."""
        return self.rank >= _GATED_FROM_RANK

    @property
    def human_in_loop(self) -> bool:
        """True when a human is involved at all (L3+)."""
        return self.rank >= _HUMAN_FROM_RANK

    @property
    def is_binding(self) -> bool:
        """True when chokepoints must act on (not just log) this decision."""
        return self.enforcement == ENFORCEMENT_ENFORCED


# ---------------------------------------------------------------------------
# Platform policy document cache (mirrors approval_policy_service)
# ---------------------------------------------------------------------------

_YAML_CACHE: Optional[Dict[str, Any]] = None
_YAML_LOCK = RLock()


def _load_platform_yaml() -> Dict[str, Any]:
    """Read ``oversight_policy.yaml`` once and cache for the process."""
    global _YAML_CACHE
    with _YAML_LOCK:
        if _YAML_CACHE is not None:
            return _YAML_CACHE
        try:
            path = get_system_file("oversight_policy.yaml")
            with open(path, "r", encoding="utf-8") as fp:
                _YAML_CACHE = yaml.safe_load(fp) or {}
        except FileNotFoundError:
            logger.warning(
                "oversight_policy.yaml not found at platform/system; "
                "falling back to fail-safe defaults"
            )
            _YAML_CACHE = {}
        except Exception as exc:
            logger.error(
                "Failed to load oversight_policy.yaml — falling back to "
                "fail-safe defaults: %s",
                exc,
            )
            _YAML_CACHE = {}
        return _YAML_CACHE


def reset_oversight_yaml_cache() -> None:
    """Drop the cached YAML — for tests + reload-on-config-change."""
    global _YAML_CACHE
    with _YAML_LOCK:
        _YAML_CACHE = None


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class OversightPolicyService:
    """Resolve the effective oversight level for one capability invocation.

    Stateless per request; safe to construct per call. ``decide()`` never
    raises — failures collapse to a fail-closed ``human_approval`` decision.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)
        # Per-instance memos: a dispatcher resolving one tool call may
        # decide() once per tool capability; the merged config and the
        # tenant's jurisdiction assertion are identical across those
        # calls. Instances are request-scoped, so no staleness concern.
        self._merged_memo: Optional[Tuple[Dict[str, Any], str, bool]] = None
        self._frameworks_memo: Optional[Sequence[str]] = None

    # ------------------------------------------------------------------
    # Public entry point (AEP §5.4 Decision)
    # ------------------------------------------------------------------
    def decide(
        self,
        capability: str,
        *,
        agent: Optional[Any] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> OversightDecision:
        """Resolve the oversight level for ``capability``.

        Args:
            capability: Taxonomy id (``category.action``) of the action.
            agent: The calling Agent row, when known. Supplies the
                raise-only agent floor from ``agent.settings["oversight"]``.
            context: Reserved for Phase 1 (conversation carve-outs,
                tool metadata). Unused in Phase 0.

        Returns:
            :class:`OversightDecision`. Never raises.
        """
        try:
            decision = self._decide_inner(capability, agent=agent)
        except Exception as exc:
            logger.exception(
                "OversightPolicyService.decide raised for %r; failing safe "
                "to human_approval: %s",
                capability,
                exc,
            )
            decision = OversightDecision(
                level=LEVEL_HUMAN_APPROVAL,
                rank=OVERSIGHT_LEVEL_RANKS[LEVEL_HUMAN_APPROVAL],
                enforcement=self._safe_enforcement(),
                capability=capability,
                source="resolver_error",
                reason=(
                    "The oversight resolver hit an internal error, so this "
                    "action requires human approval as a safety default."
                ),
            )
        self._log_decision(decision, agent)
        return decision

    # ------------------------------------------------------------------
    # Inner resolution
    # ------------------------------------------------------------------
    def _decide_inner(
        self, capability: str, *, agent: Optional[Any]
    ) -> OversightDecision:
        platform = _load_platform_yaml()
        if self._merged_memo is None:
            self._merged_memo = CascadingConfigManager(
                self.db
            ).get_oversight_config(self.ecosystem_id, default_config=platform)
        merged, _source, _inherited = self._merged_memo

        enforcement = self._effective_enforcement(platform, merged)

        # 1. Base level from the merged policy document.
        level, rank, source = self._base_level(capability, merged)
        floors: List[str] = []

        # 2. Agent floor — raise-only.
        agent_floor = self._agent_floor(capability, agent)
        if agent_floor is not None and agent_floor[1] > rank:
            level, rank = agent_floor[0], agent_floor[1]
            floors.append(f"agent:{agent_floor[2]}")

        # 3. Environment floor.
        env = get_current_environment()
        env_floor = self._map_floor(
            capability, (merged.get("environment_floors") or {}).get(env)
        )
        if env_floor is not None and env_floor[1] > rank:
            level, rank = env_floor[0], env_floor[1]
            floors.append(f"environment:{env}:{env_floor[2]}")
        elif env_floor is not None:
            floors.append(f"environment:{env}:{env_floor[2]}(already-met)")

        # 4. Jurisdiction floors from declared compliance frameworks.
        region_floors = merged.get("region_floors") or {}
        if region_floors:
            if self._frameworks_memo is None:
                self._frameworks_memo = self._tenant_frameworks()
            for framework in self._frameworks_memo:
                floor = self._map_floor(capability, region_floors.get(framework))
                if floor is not None and floor[1] > rank:
                    level, rank = floor[0], floor[1]
                    floors.append(f"region:{framework}:{floor[2]}")

        return OversightDecision(
            level=level,
            rank=rank,
            enforcement=enforcement,
            capability=capability,
            source=source,
            floors_applied=tuple(floors),
            reason=self._compose_reason(capability, level, source, floors),
        )

    # ------------------------------------------------------------------
    # Layer helpers
    # ------------------------------------------------------------------
    def _base_level(
        self, capability: str, merged: Dict[str, Any]
    ) -> Tuple[str, int, str]:
        """Most-specific match in the merged ``capabilities`` map.

        Specificity: exact (3) > wildcard ``x.*`` (2) > bare category (1).
        On equal specificity the more cautious (higher) level wins —
        deterministic and safe.
        """
        capabilities_map = merged.get("capabilities") or {}
        best: Optional[Tuple[int, int, str, str]] = None  # (spec, rank, level, pattern)
        for pattern, raw_level in capabilities_map.items():
            if not self._matches(str(pattern), capability):
                continue
            level, rank = self._coerce_level(raw_level, pattern)
            spec = (
                3 if pattern == capability
                else 2 if str(pattern).endswith(".*")
                else 1
            )
            candidate = (spec, rank, level, str(pattern))
            if best is None or (candidate[0], candidate[1]) > (best[0], best[1]):
                best = candidate
        if best is not None:
            return best[2], best[1], f"policy:{best[3]}"

        default_raw = (merged.get("defaults") or {}).get("level", LEVEL_OBSERVED)
        level, rank = self._coerce_level(default_raw, "defaults.level")
        return level, rank, "policy_default"

    def _agent_floor(
        self, capability: str, agent: Optional[Any]
    ) -> Optional[Tuple[str, int, str]]:
        """Raise-only floor from ``agent.settings["oversight"]["capabilities"]``."""
        if agent is None:
            return None
        settings = getattr(agent, "settings", None)
        if not isinstance(settings, dict):
            return None
        oversight_cfg = settings.get("oversight")
        if not isinstance(oversight_cfg, dict):
            return None
        return self._map_floor(capability, oversight_cfg.get("capabilities"))

    def _map_floor(
        self, capability: str, floor_map: Optional[Dict[str, Any]]
    ) -> Optional[Tuple[str, int, str]]:
        """Resolve the strongest matching floor in a {pattern: level} map."""
        if not isinstance(floor_map, dict) or not floor_map:
            return None
        best: Optional[Tuple[int, str, str]] = None  # (rank, level, pattern)
        for pattern, raw_level in floor_map.items():
            if not self._matches(str(pattern), capability):
                continue
            level, rank = self._coerce_level(raw_level, pattern)
            if best is None or rank > best[0]:
                best = (rank, level, str(pattern))
        if best is None:
            return None
        return best[1], best[0], best[2]

    def _tenant_frameworks(self) -> Sequence[str]:
        """The tenant's declared compliance frameworks (jurisdiction assertion).

        Reads ``EcosystemDataResidencyConfig`` → ``DataResidencyPolicy
        .strategy_config`` with ``custom_strategy_config`` overlaid. No row
        means no jurisdiction assertion — no floor (absence of policy means
        autonomy, per AEP principle #1). A *failing* lookup, by contrast,
        propagates and fails the whole decision closed.
        """
        from modules.models import EcosystemDataResidencyConfig

        row = (
            self.db.query(EcosystemDataResidencyConfig)
            .filter(EcosystemDataResidencyConfig.ecosystem_id == self.ecosystem_id)
            .first()
        )
        if row is None:
            return ()
        policy = getattr(row, "policy", None)
        strategy: Dict[str, Any] = {}
        if policy is not None and isinstance(
            getattr(policy, "strategy_config", None), dict
        ):
            strategy = dict(policy.strategy_config)
        custom = getattr(row, "custom_strategy_config", None)
        if isinstance(custom, dict):
            strategy = {**strategy, **custom}
        frameworks = strategy.get("compliance_frameworks") or []
        if isinstance(frameworks, str):
            return (frameworks,)
        if isinstance(frameworks, Iterable):
            return tuple(str(f) for f in frameworks if f)
        return ()

    # ------------------------------------------------------------------
    # Enforcement
    # ------------------------------------------------------------------
    def _effective_enforcement(
        self, platform: Dict[str, Any], merged: Dict[str, Any]
    ) -> str:
        """Tenant overlays may raise enforcement, never lower it.

        The platform document's mode is the floor; a tenant that sets
        ``enforcement: disabled`` while the platform says ``log_only``
        still gets ``log_only`` (no self-disable).
        """
        platform_mode = self._coerce_enforcement(platform.get("enforcement"))
        merged_mode = self._coerce_enforcement(merged.get("enforcement"))
        if _ENFORCEMENT_RANKS[merged_mode] >= _ENFORCEMENT_RANKS[platform_mode]:
            return merged_mode
        return platform_mode

    def _safe_enforcement(self) -> str:
        try:
            return self._coerce_enforcement(_load_platform_yaml().get("enforcement"))
        except Exception:
            return ENFORCEMENT_LOG_ONLY

    @staticmethod
    def _coerce_enforcement(value: Any) -> str:
        mode = str(value or ENFORCEMENT_LOG_ONLY).strip()
        if mode not in _ENFORCEMENT_RANKS:
            logger.warning(
                "oversight policy has unknown enforcement %r; using log_only",
                mode,
            )
            return ENFORCEMENT_LOG_ONLY
        return mode

    # ------------------------------------------------------------------
    # Small helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _matches(pattern: str, capability: str) -> bool:
        from modules.mcp.capability_inference import capability_matches

        return capability_matches(pattern, capability)

    @staticmethod
    def _coerce_level(raw: Any, where: Any) -> Tuple[str, int]:
        """Validate a configured level string; unknown values fail closed."""
        level = str(raw or "").strip()
        rank = OVERSIGHT_LEVEL_RANKS.get(level)
        if rank is None:
            logger.warning(
                "oversight policy entry %r has unknown level %r; "
                "treating as human_approval (fail closed)",
                where,
                raw,
            )
            return LEVEL_HUMAN_APPROVAL, OVERSIGHT_LEVEL_RANKS[LEVEL_HUMAN_APPROVAL]
        return level, rank

    @staticmethod
    def _compose_reason(
        capability: str, level: str, source: str, floors: Sequence[str]
    ) -> str:
        """Plain-language reason — agents read this verbatim."""
        if level == LEVEL_AUTONOMOUS:
            return f"'{capability}' may proceed autonomously under current policy."
        raising = [f for f in floors if not f.endswith("(already-met)")]
        if raising:
            return (
                f"'{capability}' requires oversight level '{level}' — raised by "
                f"{', '.join(raising)} on top of {source}."
            )
        return f"'{capability}' requires oversight level '{level}' per {source}."

    def _log_decision(
        self, decision: OversightDecision, agent: Optional[Any]
    ) -> None:
        """Structured audit line — the Phase-0 audit leg (AEP §5.8)."""
        logger.info(
            "oversight.decision capability=%s level=%s enforcement=%s "
            "source=%s floors=%s ecosystem=%s agent=%s",
            decision.capability,
            decision.level,
            decision.enforcement,
            decision.source,
            list(decision.floors_applied) or "-",
            self.ecosystem_id,
            getattr(agent, "id", None),
        )


__all__ = [
    "OversightDecision",
    "OversightPolicyService",
    "OVERSIGHT_LEVEL_RANKS",
    "LEVEL_AUTONOMOUS",
    "LEVEL_OBSERVED",
    "LEVEL_AGENT_REVIEW",
    "LEVEL_NOTIFY",
    "LEVEL_HUMAN_APPROVAL",
    "LEVEL_DUAL_CONTROL",
    "LEVEL_FORBIDDEN",
    "ENFORCEMENT_DISABLED",
    "ENFORCEMENT_LOG_ONLY",
    "ENFORCEMENT_ENFORCED",
    "reset_oversight_yaml_cache",
]
