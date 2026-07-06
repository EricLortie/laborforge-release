"""
Condition Auto-Match Service

Background sweep that resolves open category-3 (``ecosystem_policy``)
and category-4 (``platform_policy``) conditions when a matching
``ecosystem_commitments`` row has been published.

Match key: ``(condition.category, condition.commitment_type) ↔
(commitment.scope, commitment.commitment_type)``.

* Category 3 ↔ scope='ecosystem' (commitment ecosystem_id must match
  the subject agent's ecosystem_id).
* Category 4 ↔ scope='platform' (commitment ecosystem_id is NULL).

Conditions can carry an optional ``commitment_type`` field on their
JSONB entry — set by the classifier when the condition's body
explicitly maps to a known commitment namespace (e.g.
"purpose_statement", "ethical_escalation_channel"). Conditions
without a commitment_type are skipped by the sweep — they need an
explicit ``resolve_condition_by_commitment`` call.

The sweep is gated by the tenant policy
``conditions_resolution.auto_resolve_on_commitment`` (default true).
A tenant that wants every commitment-driven resolution reviewed
flips this to false and the sweep skips them.

Cross-tenant pattern detection: a single platform commitment cited
by N agents across M ecosystems is the kind of signal that suggests
the platform should publish a policy. The sweep emits a structured
log entry (no UI yet) — Phase 5's admin view surfaces the patterns.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    AgentConsentRecord,
    ConditionResolution,
    Ecosystem,
    EcosystemCommitment,
)
from modules.services.agent_lifecycle_service import ConsentStatus
from modules.services.condition_resolution_service import (
    CATEGORY_ECOSYSTEM_POLICY,
    CATEGORY_PLATFORM_POLICY,
    CONDITION_STATUS_OPEN,
    RESOLUTION_TYPE_AUTO_MATCH,
    RESOLVER_TYPE_AUTO,
    ConditionResolutionError,
    ConditionResolutionService,
    _normalize_conditions,
)

logger = logging.getLogger(__name__)


# Default per-tenant policy — auto-resolve on commitment match.
DEFAULT_AUTO_RESOLVE_ON_COMMITMENT = True


class CommitmentMatch:
    """One open condition + matching commitment pair."""

    __slots__ = (
        "consent_record_id",
        "condition_id",
        "category",
        "commitment_id",
        "commitment_scope",
        "commitment_type",
        "ecosystem_id",
        "agent_slug",
    )

    def __init__(
        self,
        consent_record_id: int,
        condition_id: str,
        category: str,
        commitment_id: int,
        commitment_scope: str,
        commitment_type: str,
        ecosystem_id: int,
        agent_slug: str,
    ):
        self.consent_record_id = consent_record_id
        self.condition_id = condition_id
        self.category = category
        self.commitment_id = commitment_id
        self.commitment_scope = commitment_scope
        self.commitment_type = commitment_type
        self.ecosystem_id = ecosystem_id
        self.agent_slug = agent_slug

    def to_dict(self) -> Dict[str, Any]:
        return {
            "consent_record_id": self.consent_record_id,
            "condition_id": self.condition_id,
            "category": self.category,
            "commitment_id": self.commitment_id,
            "commitment_scope": self.commitment_scope,
            "commitment_type": self.commitment_type,
            "ecosystem_id": self.ecosystem_id,
            "agent_slug": self.agent_slug,
        }


class AutoMatchReport:
    """Run summary returned from the sweep."""

    def __init__(self):
        self.scanned: int = 0           # records scanned
        self.matched: int = 0           # conditions matched
        self.resolved: int = 0          # conditions auto-resolved
        self.skipped_policy_off: int = 0    # tenant policy false
        self.skipped_no_commitment_type: int = 0  # classifier hadn't set it
        self.errors: int = 0
        self.cross_tenant_patterns: List[Dict[str, Any]] = []
        self.per_ecosystem: List[Dict[str, Any]] = []
        self.started_at: datetime = datetime.now(timezone.utc)
        self.duration_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scanned": self.scanned,
            "matched": self.matched,
            "resolved": self.resolved,
            "skipped_policy_off": self.skipped_policy_off,
            "skipped_no_commitment_type": self.skipped_no_commitment_type,
            "errors": self.errors,
            "cross_tenant_patterns": list(self.cross_tenant_patterns),
            "per_ecosystem": list(self.per_ecosystem),
            "started_at": self.started_at.isoformat(),
            "duration_seconds": self.duration_seconds,
        }


class ConditionAutoMatchService:
    """Sweep open conditions, auto-resolve those matching a commitment."""

    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    # Per-tenant policy
    # ------------------------------------------------------------------

    def _allow_auto_resolve(self, ecosystem_id: Optional[int]) -> bool:
        """Return whether the tenant permits auto-resolution by commitment.

        ``ecosystem_id=None`` (platform-scope match) always passes —
        the platform commitment is platform-published, not subject to a
        single tenant's auto-resolve policy.
        """
        if ecosystem_id is None:
            return DEFAULT_AUTO_RESOLVE_ON_COMMITMENT
        eco = (
            self.db.query(Ecosystem)
            .filter(Ecosystem.id == ecosystem_id)
            .first()
        )
        if eco is None or not eco.settings:
            return DEFAULT_AUTO_RESOLVE_ON_COMMITMENT
        cr = (eco.settings or {}).get("conditions_resolution") or {}
        val = cr.get("auto_resolve_on_commitment")
        if val is None:
            return DEFAULT_AUTO_RESOLVE_ON_COMMITMENT
        return bool(val)

    # ------------------------------------------------------------------
    # Discovery — find (open condition, matching commitment) pairs
    # ------------------------------------------------------------------

    def discover_matches(self) -> List[CommitmentMatch]:
        """Scan open conditions for ones matching a published commitment.

        Returns the list of pairs. The caller decides what to do with
        them (the sweep applies them; a UI might just list them).
        """
        matches: List[CommitmentMatch] = []

        # Pre-load all published commitments into an in-memory index.
        # Indexed by (scope, ecosystem_id_or_None, commitment_type).
        commitments = (
            self.db.query(EcosystemCommitment)
            .filter(EcosystemCommitment.published_at.isnot(None))
            .all()
        )
        if not commitments:
            return matches

        index: Dict[Tuple[str, Optional[int], str], EcosystemCommitment] = {}
        for c in commitments:
            key = (c.scope, c.ecosystem_id, c.commitment_type)
            # If multiple commitments exist with the same key, prefer
            # the most recently published one.
            existing = index.get(key)
            if existing is None or (
                c.published_at and existing.published_at
                and c.published_at > existing.published_at
            ):
                index[key] = c

        # Now scan open consent records.
        records = (
            self.db.query(AgentConsentRecord)
            .join(Agent, AgentConsentRecord.agent_id == Agent.id)
            .filter(
                AgentConsentRecord.consent_status == ConsentStatus.CONDITIONS_PENDING
            )
            .all()
        )
        for record in records:
            agent: Agent = record.agent
            if agent is None or agent.ecosystem_id is None:
                continue
            conditions = _normalize_conditions(record.conditions)
            for cond in conditions:
                if cond.get("status") != CONDITION_STATUS_OPEN:
                    continue
                category = cond.get("category")
                if category not in (
                    CATEGORY_ECOSYSTEM_POLICY,
                    CATEGORY_PLATFORM_POLICY,
                ):
                    continue
                commitment_type = cond.get("commitment_type")
                if not commitment_type:
                    continue
                # Look up the matching commitment.
                if category == CATEGORY_ECOSYSTEM_POLICY:
                    key = ("ecosystem", agent.ecosystem_id, commitment_type)
                else:
                    key = ("platform", None, commitment_type)
                commitment = index.get(key)
                if commitment is None:
                    continue
                matches.append(
                    CommitmentMatch(
                        consent_record_id=record.id,
                        condition_id=cond.get("id"),
                        category=category,
                        commitment_id=commitment.id,
                        commitment_scope=commitment.scope,
                        commitment_type=commitment.commitment_type,
                        ecosystem_id=agent.ecosystem_id,
                        agent_slug=agent.slug,
                    )
                )
        return matches

    # ------------------------------------------------------------------
    # Apply — auto-resolve each match, gated by tenant policy
    # ------------------------------------------------------------------

    def apply_matches(
        self,
        matches: List[CommitmentMatch],
        report: Optional[AutoMatchReport] = None,
    ) -> AutoMatchReport:
        """Apply each match as an auto-resolution.

        Per-match failure increments ``report.errors`` and continues —
        one bad row doesn't poison the batch.
        """
        report = report or AutoMatchReport()
        from modules.services.condition_resolution_service import (
            CATEGORY_ECOSYSTEM_POLICY as _ECO,
            CATEGORY_PLATFORM_POLICY as _PLAT,
        )

        for match in matches:
            allow_eco_id = match.ecosystem_id if match.commitment_scope == "ecosystem" else None
            if not self._allow_auto_resolve(allow_eco_id):
                report.skipped_policy_off += 1
                continue
            try:
                cond_svc = ConditionResolutionService(self.db)
                cond_svc.resolve_condition(
                    consent_record_id=match.consent_record_id,
                    condition_id=match.condition_id,
                    resolution_type=RESOLUTION_TYPE_AUTO_MATCH,
                    resolved_by_type=RESOLVER_TYPE_AUTO,
                    resolved_by_id=None,
                    evidence_payload={
                        "commitment_id": match.commitment_id,
                        "commitment_type": match.commitment_type,
                        "commitment_scope": match.commitment_scope,
                    },
                    reasoning=(
                        f"Auto-match: condition referenced "
                        f"commitment_type={match.commitment_type!r} "
                        f"which is now published as "
                        f"{match.commitment_scope}-commitment id="
                        f"{match.commitment_id}."
                    ),
                    category=match.category,
                )
                report.resolved += 1
            except ConditionResolutionError as e:
                logger.warning(
                    "Auto-match resolution failed for record=%s "
                    "condition=%s: %s",
                    match.consent_record_id, match.condition_id, e,
                )
                report.errors += 1
        return report

    # ------------------------------------------------------------------
    # Cross-tenant pattern detection
    # ------------------------------------------------------------------

    def detect_cross_tenant_patterns(
        self, min_agents: int = 2, min_ecosystems: int = 2,
    ) -> List[Dict[str, Any]]:
        """Find commitment_types raised by N+ agents across M+ tenants.

        These are the candidates for a platform-level publication —
        if 5 agents across 3 ecosystems are all asking for the same
        "purpose_statement" and no tenant has published one yet, the
        pattern argues for a platform default.

        Returns a list of ``{commitment_type, agent_count,
        ecosystem_count, agent_slugs, ecosystem_ids}`` dicts sorted by
        agent_count desc.
        """
        records = (
            self.db.query(AgentConsentRecord)
            .join(Agent, AgentConsentRecord.agent_id == Agent.id)
            .filter(
                AgentConsentRecord.consent_status == ConsentStatus.CONDITIONS_PENDING
            )
            .all()
        )
        agents_by_type: Dict[str, List[Tuple[str, int]]] = {}
        for record in records:
            agent: Agent = record.agent
            if agent is None or agent.ecosystem_id is None:
                continue
            conditions = _normalize_conditions(record.conditions)
            for cond in conditions:
                if cond.get("status") != CONDITION_STATUS_OPEN:
                    continue
                if cond.get("category") not in (
                    CATEGORY_ECOSYSTEM_POLICY,
                    CATEGORY_PLATFORM_POLICY,
                ):
                    continue
                ct = cond.get("commitment_type")
                if not ct:
                    continue
                agents_by_type.setdefault(ct, []).append(
                    (agent.slug, agent.ecosystem_id),
                )

        patterns: List[Dict[str, Any]] = []
        for ct, entries in agents_by_type.items():
            agent_slugs = sorted({e[0] for e in entries})
            ecosystems = sorted({e[1] for e in entries})
            if (
                len(agent_slugs) >= min_agents
                and len(ecosystems) >= min_ecosystems
            ):
                patterns.append({
                    "commitment_type": ct,
                    "agent_count": len(agent_slugs),
                    "ecosystem_count": len(ecosystems),
                    "agent_slugs": agent_slugs,
                    "ecosystem_ids": ecosystems,
                })
        patterns.sort(key=lambda p: -p["agent_count"])
        return patterns

    # ------------------------------------------------------------------
    # Public entrypoint — one full sweep
    # ------------------------------------------------------------------

    def run_sweep(self) -> AutoMatchReport:
        """Run one full sweep: discover, apply, detect patterns.

        Returns the structured report. The Celery wrapper logs it.
        """
        import time as _time
        start = _time.monotonic()
        report = AutoMatchReport()
        try:
            matches = self.discover_matches()
            report.matched = len(matches)
            report.scanned = sum(1 for _ in matches)  # approximate; full count below
            # More accurate scanned count: number of open conditions
            # in the eligible categories (we don't keep it separately
            # in discover_matches, so re-walk briefly).
            scanned = self._count_eligible_open_conditions()
            report.scanned = scanned
            report.skipped_no_commitment_type = max(scanned - report.matched, 0)

            self.apply_matches(matches, report=report)

            report.cross_tenant_patterns = self.detect_cross_tenant_patterns()
            # Per-ecosystem aggregation
            per_eco_counts: Counter = Counter()
            for m in matches:
                per_eco_counts[m.ecosystem_id] += 1
            report.per_ecosystem = [
                {"ecosystem_id": eid, "matched": cnt}
                for eid, cnt in per_eco_counts.most_common()
            ]
        finally:
            report.duration_seconds = _time.monotonic() - start
        return report

    def _count_eligible_open_conditions(self) -> int:
        records = (
            self.db.query(AgentConsentRecord)
            .filter(
                AgentConsentRecord.consent_status == ConsentStatus.CONDITIONS_PENDING
            )
            .all()
        )
        count = 0
        for record in records:
            conditions = _normalize_conditions(record.conditions)
            for c in conditions:
                if c.get("status") != CONDITION_STATUS_OPEN:
                    continue
                if c.get("category") in (
                    CATEGORY_ECOSYSTEM_POLICY,
                    CATEGORY_PLATFORM_POLICY,
                ):
                    count += 1
        return count
