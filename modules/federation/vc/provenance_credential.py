"""
LaborForgeAgentProvenanceCredential — per-agent provenance as a W3C VC.

Phase 4 of the Federation Identity & Attestation Standard. Wraps an agent's
platform-signed package manifest in an in-toto/SLSA-style Statement inside a
Verifiable Credential:

  credentialSubject = the agent did:web
  .attestation      = in-toto Statement (subject + digest + predicate)
  .manifest         = the FULL signed manifest, embedded as re-verifiable evidence

The VC envelope is issued + signed by the instance ("this node vouches it holds
this provenance"). The *canonical authenticity* claim ("genuine platform agent")
comes from re-verifying the embedded manifest signature against the pinned
release root key (trust model B) — reported as ``root_pinned``. Until the
release root is provisioned, verification falls back to the per-env key and
reports ``root_pinned=False`` (integrity, not canonical authenticity).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.federation.identity.did_web import agent_did, instance_did
from modules.federation.posture.manifests import ManifestIndex
from modules.federation.vc.data_integrity import add_proof, verify_proof
from modules.federation.vc.jcs import canonicalize
from modules.federation.vc.posture_credential import LABORFORGE_CONTEXT, VC_V2_CONTEXT

PROVENANCE_CREDENTIAL_TYPE = "LaborForgeAgentProvenanceCredential"
INTOTO_STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PROVENANCE_PREDICATE_TYPE = "https://laborforge.io/provenance/agent/v1"
DEFAULT_VALIDITY_DAYS = 30


def _manifest_content_digest(manifest: Dict[str, Any]) -> str:
    """SHA-256 over the canonical manifest content (signature fields removed) —
    a stable in-toto subject digest identifying the package."""
    body = {k: v for k, v in manifest.items() if k not in ("signature", "signature_metadata")}
    return hashlib.sha256(canonicalize(body)).hexdigest()


def build_provenance_credential(
    db: Session,
    *,
    base_url: str,
    slug: str,
    created: Optional[datetime] = None,
    validity_days: int = DEFAULT_VALIDITY_DAYS,
    index: Optional[ManifestIndex] = None,
    status_index: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Build + sign the agent's provenance VC, or None if no canonical package."""
    from modules.services.platform_instance_service import PlatformInstanceService

    index = index or ManifestIndex()
    prov = index.provenance(slug)
    if not prov.found or not isinstance(prov.manifest, dict):
        return None

    manifest = prov.manifest
    # Prefer the manifest's own content_digest (agent.yaml hash, model-B Phase 2);
    # until that exists, use the canonical-manifest hash as the subject digest.
    if prov.content_digest:
        subject_digest = prov.content_digest
        digest_source = "content_digest"
    else:
        subject_digest = _manifest_content_digest(manifest)
        digest_source = "manifest_canonical_sha256"

    statement = {
        "_type": INTOTO_STATEMENT_TYPE,
        "subject": [{"name": f"agents/{slug}", "digest": {"sha256": subject_digest}}],
        "predicateType": PROVENANCE_PREDICATE_TYPE,
        "predicate": {
            "packageId": prov.package_id,
            "version": prov.version,
            "signer": prov.signer,
            "keyFingerprint": prov.key_fingerprint,
            "digestSource": digest_source,
            "contentDigestPresent": prov.content_digest is not None,
        },
    }

    inst_did = instance_did(base_url)
    created = created or datetime.now(timezone.utc)
    valid_from = created.isoformat()
    valid_until = (created + timedelta(days=validity_days)).isoformat()

    vc: Dict[str, Any] = {
        "@context": [VC_V2_CONTEXT, LABORFORGE_CONTEXT],
        "type": ["VerifiableCredential", PROVENANCE_CREDENTIAL_TYPE],
        "issuer": inst_did,
        "validFrom": valid_from,
        "validUntil": valid_until,
        "credentialSubject": {
            "id": agent_did(base_url, slug),
            "attestation": statement,
            "manifest": manifest,
        },
    }
    if status_index is not None:
        from modules.federation.vc.status_list import status_list_entry

        vc["credentialStatus"] = status_list_entry(base_url, "revocation", status_index)

    identity = PlatformInstanceService(db).ensure_instance_identity()
    return add_proof(
        vc,
        private_key_b64=identity.private_key_b64,
        verification_method=f"{inst_did}#key-1",
        created=valid_from,
    )


@dataclass
class ProvenanceVerification:
    proof_valid: bool
    proof_error: Optional[str]
    issuer: Optional[str]
    subject: Optional[str]
    manifest_provenance_verified: bool
    provenance_error: Optional[str]
    root_pinned: Optional[bool]
    subject_digest_ok: Optional[bool]

    @property
    def ok(self) -> bool:
        # Envelope authentic AND the embedded manifest's platform signature
        # re-verified. root_pinned distinguishes canonical authenticity (True)
        # from integrity-only (False); callers weight it.
        return self.proof_valid and self.manifest_provenance_verified

    def summary(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "proof_valid": self.proof_valid,
            "proof_error": self.proof_error,
            "issuer": self.issuer,
            "subject": self.subject,
            "manifest_provenance_verified": self.manifest_provenance_verified,
            "provenance_error": self.provenance_error,
            "root_pinned": self.root_pinned,
            "subject_digest_ok": self.subject_digest_ok,
        }


def verify_provenance_credential(
    vc: Any,
    *,
    public_key=None,
    platform_public_key_path=None,
) -> ProvenanceVerification:
    """Verify a provenance VC: envelope proof + re-verify the embedded platform
    manifest signature against the pinned root + check the in-toto subject digest."""
    from modules.federation.posture.verifier import _load_manifest_verifier

    if not isinstance(vc, dict):
        return ProvenanceVerification(False, "credential is not an object",
                                      None, None, False, None, None, None)

    proof_valid, proof_error = verify_proof(vc, public_key=public_key)
    subject = vc.get("credentialSubject") or {}
    manifest = subject.get("manifest") if isinstance(subject, dict) else None

    verifier, load_err, root_pinned = _load_manifest_verifier(platform_public_key_path)
    manifest_verified = False
    provenance_error: Optional[str] = load_err
    if verifier is None:
        provenance_error = load_err
    elif not isinstance(manifest, dict):
        provenance_error = "no embedded manifest"
    else:
        ok, err = verifier.verify_manifest_dict(manifest)
        manifest_verified = ok
        provenance_error = err

    # Re-derive and compare the in-toto subject digest where we can.
    subject_digest_ok: Optional[bool] = None
    try:
        attestation = subject.get("attestation") or {}
        claimed = attestation["subject"][0]["digest"]["sha256"]
        source = (attestation.get("predicate") or {}).get("digestSource")
        if source == "manifest_canonical_sha256" and isinstance(manifest, dict):
            subject_digest_ok = claimed == _manifest_content_digest(manifest)
        # content_digest source can't be recomputed without agent.yaml; left None.
    except Exception:
        subject_digest_ok = None

    return ProvenanceVerification(
        proof_valid=proof_valid,
        proof_error=proof_error,
        issuer=vc.get("issuer"),
        subject=subject.get("id") if isinstance(subject, dict) else None,
        manifest_provenance_verified=manifest_verified,
        provenance_error=provenance_error,
        root_pinned=root_pinned,
        subject_digest_ok=subject_digest_ok,
    )
