"""Data-residency enforcement — AEP Phase 2, the jurisdiction axis.

The enforcement layer over the long-existing-but-unconsulted residency
models (``DataResidencyPolicy`` + ``EcosystemDataResidencyConfig``) —
closing the gap pinned by ``tests/unit/test_data_residency.py``. This is
the sovereignty leg of the gating spine
(``docs/architecture/AGENTIAL_AUTONOMY_GATING_SPINE.md`` Phase 2): a
sovereign tenant (PIPEDA / ITSG-33) declares Canadian region pins as
**policy**, and the platform can now *prove or refuse* rather than
merely store the declaration.

Three surfaces:

* :meth:`DataResidencyService.get_assertion` — the tenant's effective
  jurisdiction assertion (policy ``strategy_config`` overlaid with the
  per-ecosystem ``custom_strategy_config``). The oversight spine already
  consumes ``compliance_frameworks`` from the same rows for region
  floors; this service is the *data-movement* half.
* :meth:`DataResidencyService.check_region` — may data for this tenant
  move to / live in ``target_region``? Callers gate storage placement,
  federation handoffs, and external sends on the returned decision.
* :meth:`DataResidencyService.check_instance` /
  :func:`check_instance_residency_all` — does the *instance itself*
  (``instance.region`` in ``instance_config.yaml``) satisfy the tenant's
  pins? Suitable for boot assertions, integrity checks, and diagnostics.

Decision semantics (all structured-logged as ``residency.decision``):

* **No policy → allowed.** Absence of a jurisdiction assertion means
  autonomy (AEP principle #1); most tenants have no residency config.
* **Unknown destination under a policy → violation.** A region-pin
  policy demands *provable* compliance; "we don't know where this goes"
  is a failure, not a pass.
* **``on_violation`` is honored**: ``reject`` blocks (``allowed=False``,
  ``enforced=True``); ``warn`` / ``log_only`` proceed with the violation
  surfaced (``allowed=True``, ``enforced=False``) — the tenant's chosen
  posture, mirroring the oversight enforcement dial.
* **Resolver errors fail closed** for tenants — but only inside
  ``check_*``; ``get_assertion`` raises so callers can distinguish
  "no policy" from "could not read policy".
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


ON_VIOLATION_REJECT = "reject"
ON_VIOLATION_WARN = "warn"
ON_VIOLATION_LOG_ONLY = "log_only"
_VALID_ON_VIOLATION = (ON_VIOLATION_REJECT, ON_VIOLATION_WARN, ON_VIOLATION_LOG_ONLY)


@dataclass(frozen=True)
class ResidencyAssertion:
    """A tenant's effective jurisdiction assertion."""

    has_policy: bool
    policy_name: Optional[str]
    allowed_regions: Tuple[str, ...]
    denied_regions: Union[Tuple[str, ...], str]  # tuple, or "*" for everything-else
    on_violation: str
    compliance_frameworks: Tuple[str, ...]
    source: str  # "none" | "policy:<name>" | "policy:<name>+custom"

    @classmethod
    def none(cls) -> "ResidencyAssertion":
        return cls(
            has_policy=False,
            policy_name=None,
            allowed_regions=(),
            denied_regions=(),
            on_violation=ON_VIOLATION_REJECT,
            compliance_frameworks=(),
            source="none",
        )


@dataclass(frozen=True)
class ResidencyDecision:
    """The answer a data-movement chokepoint acts on."""

    allowed: bool
    enforced: bool  # True only when a violation is binding (on_violation=reject)
    violation: bool  # True whenever the target failed the pin, even if allowed
    action: str
    target_region: Optional[str]
    on_violation: str
    reason: str


class DataResidencyService:
    """Per-tenant residency decisions. ``check_*`` never raises."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)

    # ------------------------------------------------------------------
    # Assertion
    # ------------------------------------------------------------------
    def get_assertion(self) -> ResidencyAssertion:
        """Resolve the tenant's effective assertion. Raises on read errors
        (callers that must not raise use ``check_*``, which fail closed)."""
        from modules.models import EcosystemDataResidencyConfig

        row = (
            self.db.query(EcosystemDataResidencyConfig)
            .filter(EcosystemDataResidencyConfig.ecosystem_id == self.ecosystem_id)
            .first()
        )
        if row is None:
            return ResidencyAssertion.none()

        policy = getattr(row, "policy", None)
        if policy is None or not getattr(policy, "is_active", True):
            # Config row pointing at a missing/inactive policy: treat as no
            # assertion but say so — operators should clean this up.
            logger.warning(
                "residency: ecosystem %s has a residency config but its "
                "policy is missing or inactive; treating as unasserted",
                self.ecosystem_id,
            )
            return ResidencyAssertion.none()

        strategy: Dict[str, Any] = {}
        if isinstance(getattr(policy, "strategy_config", None), dict):
            strategy = dict(policy.strategy_config)
        source = f"policy:{getattr(policy, 'policy_name', '?')}"
        custom = getattr(row, "custom_strategy_config", None)
        if isinstance(custom, dict) and custom:
            strategy = {**strategy, **custom}
            source += "+custom"

        allowed = tuple(
            self._norm(r) for r in self._as_list(strategy.get("allowed_regions")) if r
        )
        raw_denied = strategy.get("denied_regions")
        denied: Union[Tuple[str, ...], str]
        if isinstance(raw_denied, str) and raw_denied.strip() == "*":
            denied = "*"
        else:
            denied = tuple(
                self._norm(r) for r in self._as_list(raw_denied) if r
            )

        on_violation = str(strategy.get("on_violation") or ON_VIOLATION_REJECT).strip()
        if on_violation not in _VALID_ON_VIOLATION:
            logger.warning(
                "residency: policy %s has unknown on_violation %r; "
                "treating as reject (fail closed)",
                getattr(policy, "policy_name", "?"), on_violation,
            )
            on_violation = ON_VIOLATION_REJECT

        frameworks = tuple(
            str(f) for f in self._as_list(strategy.get("compliance_frameworks")) if f
        )
        return ResidencyAssertion(
            has_policy=True,
            policy_name=getattr(policy, "policy_name", None),
            allowed_regions=allowed,
            denied_regions=denied,
            on_violation=on_violation,
            compliance_frameworks=frameworks,
            source=source,
        )

    # ------------------------------------------------------------------
    # Checks (never raise)
    # ------------------------------------------------------------------
    def check_region(
        self, target_region: Optional[str], *, action: str = "data_transfer"
    ) -> ResidencyDecision:
        """May this tenant's data move to / live in ``target_region``?"""
        try:
            assertion = self.get_assertion()
        except Exception as exc:
            logger.exception(
                "residency: failed to resolve assertion for ecosystem %s; "
                "failing closed: %s",
                self.ecosystem_id, exc,
            )
            decision = ResidencyDecision(
                allowed=False,
                enforced=True,
                violation=True,
                action=action,
                target_region=self._norm(target_region) if target_region else None,
                on_violation=ON_VIOLATION_REJECT,
                reason=(
                    "Residency policy could not be read; refusing data "
                    "movement as a safety default."
                ),
            )
            self._log(decision)
            return decision

        decision = self._evaluate(assertion, target_region, action)
        self._log(decision)
        return decision

    def check_instance(self) -> ResidencyDecision:
        """Does the instance's own deployment region satisfy this tenant's
        pins? Unasserted instance region under a policy = violation
        (compliance must be provable)."""
        return self.check_region(
            get_instance_region(), action="instance_residency",
        )

    # ------------------------------------------------------------------
    # Evaluation
    # ------------------------------------------------------------------
    def _evaluate(
        self,
        assertion: ResidencyAssertion,
        target_region: Optional[str],
        action: str,
    ) -> ResidencyDecision:
        target = self._norm(target_region) if target_region else None

        if not assertion.has_policy:
            return ResidencyDecision(
                allowed=True,
                enforced=False,
                violation=False,
                action=action,
                target_region=target,
                on_violation=assertion.on_violation,
                reason="No residency policy for this ecosystem.",
            )

        violation_reason: Optional[str] = None
        if target is None:
            violation_reason = (
                f"Destination region is unknown, but policy "
                f"'{assertion.policy_name}' pins regions — compliance "
                f"cannot be proven."
            )
        elif "*" in assertion.allowed_regions or target in assertion.allowed_regions:
            violation_reason = None
        elif assertion.allowed_regions:
            # An allow-list governs: anything off-list is a violation
            # regardless of the denied list.
            violation_reason = (
                f"Region '{target}' is not in the allowed regions "
                f"{list(assertion.allowed_regions)} of policy "
                f"'{assertion.policy_name}'."
            )
        elif assertion.denied_regions == "*" or (
            isinstance(assertion.denied_regions, tuple)
            and target in assertion.denied_regions
        ):
            violation_reason = (
                f"Region '{target}' is denied by policy "
                f"'{assertion.policy_name}'."
            )

        if violation_reason is None:
            return ResidencyDecision(
                allowed=True,
                enforced=False,
                violation=False,
                action=action,
                target_region=target,
                on_violation=assertion.on_violation,
                reason=(
                    f"Region '{target}' satisfies policy "
                    f"'{assertion.policy_name}' ({assertion.source})."
                ),
            )

        binding = assertion.on_violation == ON_VIOLATION_REJECT
        return ResidencyDecision(
            allowed=not binding,
            enforced=binding,
            violation=True,
            action=action,
            target_region=target,
            on_violation=assertion.on_violation,
            reason=violation_reason,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _log(self, decision: ResidencyDecision) -> None:
        log = logger.warning if decision.violation else logger.info
        log(
            "residency.decision ecosystem=%s action=%s target=%s allowed=%s "
            "enforced=%s violation=%s on_violation=%s reason=%s",
            self.ecosystem_id,
            decision.action,
            decision.target_region or "-",
            decision.allowed,
            decision.enforced,
            decision.violation,
            decision.on_violation,
            decision.reason,
        )

    @staticmethod
    def _norm(value: Optional[str]) -> str:
        return str(value or "").strip().lower()

    @staticmethod
    def _as_list(value: Any) -> Sequence[Any]:
        if value is None:
            return ()
        if isinstance(value, str):
            return (value,)
        if isinstance(value, (list, tuple)):
            return value
        return ()


# ---------------------------------------------------------------------------
# Storage-provider region resolution
# ---------------------------------------------------------------------------

# Storage providers whose bytes live on the instance itself — their region
# IS the instance's deployment region.
_INSTANCE_LOCAL_PROVIDERS = frozenset({"local", "database"})

# provider_config keys that carry a region, in precedence order. "region"
# is the AWS/MinIO convention; "location" is the GCS convention.
_PROVIDER_REGION_KEYS = ("region", "location", "bucket_region")


def resolve_storage_provider_region(
    provider_name: Optional[str], provider_config: Any
) -> Optional[str]:
    """Best-effort deployment region of a storage provider.

    ``None`` means *unknown* — which, under a region-pin policy,
    ``check_region`` treats as a violation (compliance must be provable).
    Notably, an unresolved env-template placeholder (``"${AWS_REGION}"``,
    as seeded provider configs carry) counts as unknown, not as a region.
    Instance-local providers (local disk, database) resolve to the
    instance's own asserted region.
    """
    cfg = provider_config if isinstance(provider_config, dict) else {}
    for key in _PROVIDER_REGION_KEYS:
        value = str(cfg.get(key) or "").strip()
        if value and not value.startswith("${"):
            return value
    if str(provider_name or "").strip().lower() in _INSTANCE_LOCAL_PROVIDERS:
        return get_instance_region()
    return None


# ---------------------------------------------------------------------------
# Instance region + fleet sweep
# ---------------------------------------------------------------------------


def get_instance_region() -> Optional[str]:
    """The deployment region this instance asserts (``instance.region`` in
    ``instance_config.yaml``); ``None`` = unasserted (typical for dev)."""
    try:
        # Reuse the cached loader rather than re-reading the YAML; the
        # config is identity data the prompt layer already loads.
        from modules.conversations.instance_context import _load_instance_config

        cfg = _load_instance_config() or {}
        region = str(((cfg.get("instance") or {}).get("region")) or "").strip()
        return region or None
    except Exception as exc:
        logger.warning("residency: could not read instance region: %s", exc)
        return None


def check_instance_residency_all(db: Session) -> List[Dict[str, Any]]:
    """Integrity sweep: every ecosystem with a residency policy, checked
    against the instance's own region. Returns violation dicts (empty =
    fleet compliant). Suitable for boot assertions / diagnostics."""
    from modules.models import EcosystemDataResidencyConfig

    violations: List[Dict[str, Any]] = []
    rows = db.query(EcosystemDataResidencyConfig.ecosystem_id).all()
    for (ecosystem_id,) in rows:
        decision = DataResidencyService(db, ecosystem_id).check_instance()
        if decision.violation:
            violations.append(
                {
                    "ecosystem_id": int(ecosystem_id),
                    "instance_region": decision.target_region,
                    "on_violation": decision.on_violation,
                    "enforced": decision.enforced,
                    "reason": decision.reason,
                }
            )
    return violations


__all__ = [
    "ON_VIOLATION_LOG_ONLY",
    "ON_VIOLATION_REJECT",
    "ON_VIOLATION_WARN",
    "DataResidencyService",
    "ResidencyAssertion",
    "ResidencyDecision",
    "check_instance_residency_all",
    "get_instance_region",
    "resolve_storage_provider_region",
]
