"""
LaborForgePostureCredential — the instance posture document as a W3C VC.

Wraps the existing posture facets (governance_agents + any future facets) in a
Verifiable Credentials 2.0 envelope: issuer = the instance did:web, subject =
the instance, secured with an eddsa-jcs-2022 Data Integrity proof signed by the
instance key. This is the v1, standards-native form of the v0 posture document
(modules/federation/posture); the v0 `/api/public/posture` endpoint remains as
a back-compat alias for one release.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.federation.identity.did_web import instance_did
from modules.federation.posture.schema import FACET_GOVERNANCE_AGENTS
from modules.federation.vc.data_integrity import add_proof, verify_proof

# Canonical vocabulary identifier (JCS treats it as an opaque string; published
# for production interop at laborforge.io). Bump only for breaking changes.
LABORFORGE_CONTEXT = "https://laborforge.io/ns/federation/v1"
VC_V2_CONTEXT = "https://www.w3.org/ns/credentials/v2"
POSTURE_CREDENTIAL_TYPE = "LaborForgePostureCredential"
DEFAULT_VALIDITY_DAYS = 7


def build_posture_credential(
    db: Session,
    *,
    base_url: str,
    created: Optional[datetime] = None,
    validity_days: int = DEFAULT_VALIDITY_DAYS,
) -> Dict[str, Any]:
    """Build and sign the instance LaborForgePostureCredential VC."""
    from modules.federation.posture.builder import build_unsigned_document
    from modules.services.platform_instance_service import PlatformInstanceService

    did = instance_did(base_url)
    posture = build_unsigned_document(db, base_url=base_url)

    subject: Dict[str, Any] = {"id": did}
    extra_facets: List[Dict[str, Any]] = []
    for facet in posture.get("facets", []):
        if facet.get("type") == FACET_GOVERNANCE_AGENTS:
            subject["governanceAgents"] = facet.get("data")
        else:
            extra_facets.append(facet)
    if extra_facets:
        # Forward-compatible: unknown/future facets ride along untouched.
        subject["facets"] = extra_facets

    created = created or datetime.now(timezone.utc)
    valid_from = created.isoformat()
    valid_until = (created + timedelta(days=validity_days)).isoformat()

    vc: Dict[str, Any] = {
        "@context": [VC_V2_CONTEXT, LABORFORGE_CONTEXT],
        "type": ["VerifiableCredential", POSTURE_CREDENTIAL_TYPE],
        "issuer": did,
        "validFrom": valid_from,
        "validUntil": valid_until,
        "credentialSubject": subject,
    }

    identity = PlatformInstanceService(db).ensure_instance_identity()
    return add_proof(
        vc,
        private_key_b64=identity.private_key_b64,
        verification_method=f"{did}#key-1",
        created=valid_from,
    )


@dataclass
class PostureCredentialVerification:
    proof_valid: bool
    proof_error: Optional[str]
    issuer: Optional[str]
    issuer_bound: Optional[bool]
    expired: Optional[bool]
    provenance_root_pinned: Optional[bool] = None
    governance_agents: List[Any] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return (
            self.proof_valid
            and self.issuer_bound is not False
            and self.expired is not True
        )

    def summary(self) -> Dict[str, Any]:
        gov = self.governance_agents
        return {
            "ok": self.ok,
            "proof_valid": self.proof_valid,
            "proof_error": self.proof_error,
            "issuer": self.issuer,
            "issuer_bound": self.issuer_bound,
            "expired": self.expired,
            "governance_agents": {
                "total": len(gov),
                "provenance_verified": sum(1 for a in gov if a.provenance_verified),
                "root_pinned": self.provenance_root_pinned,
            },
        }


def verify_posture_credential(
    vc: Any,
    *,
    public_key=None,
    expected_issuer: Optional[str] = None,
    platform_public_key_path=None,
    now: Optional[datetime] = None,
) -> PostureCredentialVerification:
    """Verify a LaborForgePostureCredential: proof + issuer + validity window +
    re-verify each embedded agent's platform manifest provenance."""
    from modules.federation.posture.verifier import _verify_governance_facet

    if not isinstance(vc, dict):
        return PostureCredentialVerification(False, "credential is not an object", None, None, None)

    proof_valid, proof_error = verify_proof(vc, public_key=public_key)
    issuer = vc.get("issuer")
    issuer_bound = None if expected_issuer is None else (issuer == expected_issuer)

    expired: Optional[bool] = None
    valid_until = vc.get("validUntil")
    if isinstance(valid_until, str):
        try:
            vu = datetime.fromisoformat(valid_until.replace("Z", "+00:00"))
            current = now or datetime.now(timezone.utc)
            expired = current > vu
        except ValueError:
            expired = None

    result = PostureCredentialVerification(
        proof_valid=proof_valid, proof_error=proof_error,
        issuer=issuer, issuer_bound=issuer_bound, expired=expired,
    )

    subject = vc.get("credentialSubject") or {}
    gov = subject.get("governanceAgents") if isinstance(subject, dict) else None
    if isinstance(gov, dict):
        claims, root_pinned = _verify_governance_facet(gov, platform_public_key_path)
        result.governance_agents = claims
        result.provenance_root_pinned = root_pinned

    return result
