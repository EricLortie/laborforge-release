"""Static-first seeding of the capability maturity spine.

Establishes the honest, coarse baseline the plan calls for: read static evidence from the
committed files (:mod:`modules.capability_expression.static_evidence`), assign each capability its
static verdict, and upsert one **platform-wide** ``CapabilityMaturityRecord`` per capability.

Why no thresholds here: static evidence can never substantiate a *proven* tier — proving requires
runtime evidence over a window. So the strongest static verdict is ``wired``; this pass never
needs the reliability thresholds (those gate the later telemetry pass). The result is a maintained
table where everything built is honestly ``wired`` and orphans are flagged in the rationale,
ready for the telemetry aggregator to upgrade specific capabilities.

This writes ``CapabilityMaturityRecord`` directly (a derived/telemetry-shaped record, not one of
the watched platform entities) via a dedicated service — the entity_management write-spine governs
core entities (Agent/Ecosystem/...), not computed maturity rows.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from .contract import StaticEvidence
from .static_evidence import build_static_evidence
from .tiers import FLOOR_TIER, CapabilityTier


@dataclass(frozen=True)
class StaticMaturity:
    """A capability's static-evidence verdict, ready to persist."""

    capability_id: str
    tier: CapabilityTier
    rationale: str
    evidence: dict


def static_verdict(evidence: StaticEvidence) -> tuple[CapabilityTier, str]:
    """Map static evidence alone to a tier + rationale (mirrors compute_tier with no runtime data).

    Built -> ``wired`` (the ceiling for static evidence). Not built (declared but nothing references
    it and no tool is bound) -> the floor, flagged as an orphan. Both land at the ``wired`` tier —
    there is nothing below it — so the orphan distinction lives in the rationale + the evidence.
    """
    if evidence.is_built:
        return CapabilityTier.WIRED, "built; runtime evidence pending"
    return FLOOR_TIER, "declared in taxonomy but no implementing tool or code site (orphan)"


def build_static_maturity(repo_root=None) -> List[StaticMaturity]:
    """Compute the static maturity verdict for every declared capability (pure; no DB)."""
    evidence_map = build_static_evidence(repo_root)
    out: List[StaticMaturity] = []
    for capability_id, ev in sorted(evidence_map.items()):
        tier, rationale = static_verdict(ev)
        out.append(
            StaticMaturity(
                capability_id=capability_id,
                tier=tier,
                rationale=rationale,
                evidence={
                    "source": "static",
                    "declared": ev.declared,
                    "implementing_tools": ev.implementing_tools,
                    "code_sites": ev.code_sites,
                    "has_tests": ev.has_tests,
                },
            )
        )
    return out


def seed_static_maturity(db, repo_root=None) -> dict:
    """Upsert one platform-wide ``CapabilityMaturityRecord`` per capability from static evidence.

    Idempotent: re-running updates existing platform-wide rows (and refreshes ``last_confirmed_at``)
    rather than duplicating. Returns a summary (`{seeded, by_tier, orphaned}`).
    """
    # Imported here so the pure functions above stay importable without the ORM/DB stack.
    from modules.models import CapabilityMaturityRecord
    from modules.models.base import utc_now

    records = build_static_maturity(repo_root)
    now = utc_now()
    by_tier: dict[str, int] = {}
    orphaned = 0

    for rec in records:
        by_tier[rec.tier.value] = by_tier.get(rec.tier.value, 0) + 1
        if "orphan" in rec.rationale:
            orphaned += 1

        existing = (
            db.query(CapabilityMaturityRecord)
            .filter(
                CapabilityMaturityRecord.capability_id == rec.capability_id,
                CapabilityMaturityRecord.ecosystem_id.is_(None),
            )
            .first()
        )
        if existing is not None:
            existing.tier = rec.tier.value
            existing.source = "static"
            existing.evidence = rec.evidence
            existing.rationale = rec.rationale
            existing.last_confirmed_at = now
        else:
            db.add(
                CapabilityMaturityRecord(
                    capability_id=rec.capability_id,
                    ecosystem_id=None,  # platform-wide baseline
                    tier=rec.tier.value,
                    source="static",
                    evidence=rec.evidence,
                    rationale=rec.rationale,
                    last_confirmed_at=now,
                )
            )

    db.commit()
    return {"seeded": len(records), "by_tier": by_tier, "orphaned": orphaned}
