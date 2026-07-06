"""
Composable peer reputation from verified credentials (Federation Identity
Phase 5).

A receiver fetches a peer's posture VC + per-agent provenance VCs (verifying
each with the Phase 2 / Phase 4 verifiers and checking the peer's Bitstring
Status List), then folds the *verified* facts into a reputation assessment it
stores on the FederatedPeer. The node never trusts a peer's self-asserted
score; it weighs facts it verified itself (Bluesky-labeler model).

This module is the pure, testable assessment + the fold helper. The cross-node
fetch orchestration reuses the same HTTP pattern as
``PostureService.fetch_and_verify_remote`` and is exercised at the next prod
deploy.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional


@dataclass
class PeerReputationAssessment:
    posture_ok: Optional[bool]
    governance_agents_total: int
    governance_provenance_verified: int
    provenance_total: int
    provenance_verified: int
    provenance_revoked: int
    root_pinned: Optional[bool]

    def trust_signal(self) -> str:
        """A coarse, receiver-side signal — NOT a self-asserted score.

        - verified_governed: authentic posture + governance provenance verified
          against the pinned release root (canonical authenticity).
        - authentic: authentic posture + governance agents present (integrity).
        - authentic_minimal: authentic posture, no governance agents.
        - unverified: posture did not verify.
        """
        if not self.posture_ok:
            return "unverified"
        if self.root_pinned and self.governance_provenance_verified > 0:
            return "verified_governed"
        if self.governance_agents_total > 0:
            return "authentic"
        return "authentic_minimal"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "posture_ok": self.posture_ok,
            "governance_agents_total": self.governance_agents_total,
            "governance_provenance_verified": self.governance_provenance_verified,
            "provenance_total": self.provenance_total,
            "provenance_verified": self.provenance_verified,
            "provenance_revoked": self.provenance_revoked,
            "root_pinned": self.root_pinned,
            "trust_signal": self.trust_signal(),
        }


def assess_peer_credentials(
    *,
    posture_summary: Optional[Dict[str, Any]] = None,
    provenance_summaries: Optional[Iterable[Dict[str, Any]]] = None,
    revoked_subjects: Optional[Iterable[str]] = None,
) -> PeerReputationAssessment:
    """Fold verified-credential summaries into a reputation assessment.

    Inputs are the ``.summary()`` dicts from ``verify_posture_credential`` and
    ``verify_provenance_credential`` (decoupled from the dataclasses for easy
    testing/serialisation). ``revoked_subjects`` are agent DIDs the peer's
    status list marks revoked.
    """
    revoked = set(revoked_subjects or [])
    provs: List[Dict[str, Any]] = list(provenance_summaries or [])
    gov = (posture_summary or {}).get("governance_agents", {}) or {}

    return PeerReputationAssessment(
        posture_ok=posture_summary.get("ok") if posture_summary else None,
        governance_agents_total=int(gov.get("total", 0) or 0),
        governance_provenance_verified=int(gov.get("provenance_verified", 0) or 0),
        provenance_total=len(provs),
        provenance_verified=sum(1 for p in provs if p.get("manifest_provenance_verified")),
        provenance_revoked=sum(1 for p in provs if p.get("subject") in revoked),
        root_pinned=gov.get("root_pinned"),
    )


def fold_into_peer(db, peer, assessment: PeerReputationAssessment) -> None:
    """Persist a reputation assessment onto a FederatedPeer (no migration —
    stored in the existing ``capabilities`` JSONB under ``federation_reputation``)."""
    caps = dict(peer.capabilities or {})
    caps["federation_reputation"] = assessment.to_dict()
    peer.capabilities = caps
    db.add(peer)
    db.commit()
