"""
Federation identity (tier 1+3) — did:web documents and key encodings.

Implements the identity layer of the Federation Identity & Attestation Standard
(docs/architecture/FEDERATION_IDENTITY_STANDARD.md): self-certifying did:web
identifiers for the instance and its agents, with Ed25519 keys expressed as
W3C Multikey (publicKeyMultibase). These DIDs are the issuer/subject anchors
for the Verifiable Credentials that carry posture and provenance.
"""

from modules.federation.identity.did_web import (  # noqa: F401
    agent_did,
    build_instance_did_document,
    instance_did,
)
from modules.federation.identity.multikey import (  # noqa: F401
    decode_ed25519_multikey,
    encode_ed25519_multikey,
)

__all__ = [
    "instance_did",
    "agent_did",
    "build_instance_did_document",
    "encode_ed25519_multikey",
    "decode_ed25519_multikey",
]
