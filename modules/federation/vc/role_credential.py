"""
LaborForgeRoleCredential — a user's ecosystem role/authority as a W3C VC
(Federation Identity tier 6 / individual, lean).

Issued + signed by the instance, asserting that a user (subject = their
did:web) holds a role in an ecosystem (from UserEcosystemMembership). Verifiers
trust the instance issuer signature; the user holds no own key yet (portable /
credible-exit identity is a deferred fast-follow). Surfaced only via the
authenticated self-service endpoint — never a public user-enumeration surface.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.federation.identity.did_web import instance_did, user_did
from modules.federation.vc.data_integrity import add_proof, verify_proof
from modules.federation.vc.posture_credential import LABORFORGE_CONTEXT, VC_V2_CONTEXT

ROLE_CREDENTIAL_TYPE = "LaborForgeRoleCredential"
DEFAULT_VALIDITY_DAYS = 30


def build_user_role_credential(
    db: Session,
    *,
    base_url: str,
    user_id: int,
    ecosystem_id: int,
    created: Optional[datetime] = None,
    validity_days: int = DEFAULT_VALIDITY_DAYS,
) -> Optional[Dict[str, Any]]:
    """Build + sign a role credential, or None if the user has no such membership."""
    from modules.models import Ecosystem, UserEcosystemMembership
    from modules.services.platform_instance_service import PlatformInstanceService

    membership = (
        db.query(UserEcosystemMembership)
        .filter(
            UserEcosystemMembership.user_id == user_id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if not membership:
        return None

    eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    role_display = None
    try:
        if membership.membership_role is not None:
            role_display = membership.membership_role.display_name
    except Exception:
        role_display = None

    did = instance_did(base_url)
    created = created or datetime.now(timezone.utc)
    valid_from = created.isoformat()
    valid_until = (created + timedelta(days=validity_days)).isoformat()

    vc: Dict[str, Any] = {
        "@context": [VC_V2_CONTEXT, LABORFORGE_CONTEXT],
        "type": ["VerifiableCredential", ROLE_CREDENTIAL_TYPE],
        "issuer": did,
        "validFrom": valid_from,
        "validUntil": valid_until,
        "credentialSubject": {
            "id": user_did(base_url, user_id),
            "ecosystem": eco.slug if eco else str(ecosystem_id),
            "ecosystemId": ecosystem_id,
            "role": membership.role,
            "roleDisplayName": role_display,
        },
    }
    identity = PlatformInstanceService(db).ensure_instance_identity()
    return add_proof(
        vc,
        private_key_b64=identity.private_key_b64,
        verification_method=f"{did}#key-1",
        created=valid_from,
    )


@dataclass
class RoleCredentialVerification:
    proof_valid: bool
    proof_error: Optional[str]
    issuer: Optional[str]
    issuer_bound: Optional[bool]
    expired: Optional[bool]
    subject: Optional[str]
    role: Optional[str]

    @property
    def ok(self) -> bool:
        return (
            self.proof_valid
            and self.issuer_bound is not False
            and self.expired is not True
        )

    def summary(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "proof_valid": self.proof_valid,
            "proof_error": self.proof_error,
            "issuer": self.issuer,
            "issuer_bound": self.issuer_bound,
            "expired": self.expired,
            "subject": self.subject,
            "role": self.role,
        }


def verify_user_role_credential(
    vc: Any,
    *,
    public_key=None,
    expected_issuer: Optional[str] = None,
    now: Optional[datetime] = None,
) -> RoleCredentialVerification:
    if not isinstance(vc, dict):
        return RoleCredentialVerification(False, "credential is not an object", None, None, None, None, None)

    proof_valid, proof_error = verify_proof(vc, public_key=public_key)
    issuer = vc.get("issuer")
    issuer_bound = None if expected_issuer is None else (issuer == expected_issuer)

    expired: Optional[bool] = None
    valid_until = vc.get("validUntil")
    if isinstance(valid_until, str):
        try:
            vu = datetime.fromisoformat(valid_until.replace("Z", "+00:00"))
            expired = (now or datetime.now(timezone.utc)) > vu
        except ValueError:
            expired = None

    subject = vc.get("credentialSubject") or {}
    return RoleCredentialVerification(
        proof_valid=proof_valid,
        proof_error=proof_error,
        issuer=issuer,
        issuer_bound=issuer_bound,
        expired=expired,
        subject=subject.get("id") if isinstance(subject, dict) else None,
        role=subject.get("role") if isinstance(subject, dict) else None,
    )
