"""
Verifiable Credentials (W3C VC Data Model 2.0) for federation attestations.

Implements the attestation-envelope layer of the Federation Identity &
Attestation Standard (docs/architecture/FEDERATION_IDENTITY_STANDARD.md):
posture and (later) provenance attestations are W3C Verifiable Credentials
secured with `eddsa-jcs-2022` Data Integrity proofs (Ed25519 over RFC 8785
JSON Canonicalization). Issuer/subject are did:web identifiers (tier 1/3).
"""

from modules.federation.vc.data_integrity import (  # noqa: F401
    CRYPTOSUITE,
    add_proof,
    create_proof,
    verify_proof,
)
from modules.federation.vc.jcs import canonicalize  # noqa: F401

__all__ = ["canonicalize", "create_proof", "add_proof", "verify_proof", "CRYPTOSUITE"]
