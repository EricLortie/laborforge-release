"""
eddsa-jcs-2022 Data Integrity proofs (W3C VC Data Integrity / vc-di-eddsa).

Algorithm (per https://www.w3.org/TR/vc-di-eddsa/ §3.3):
  1. transform: JCS-canonicalize the document with `proof` removed.
  2. proof config: clone the proof options {type, cryptosuite, created,
     verificationMethod, proofPurpose}; copy the document's `@context` into it.
  3. hash: hashData = SHA-256(canonical proofConfig) ‖ SHA-256(canonical document)
     (proof-config hash FIRST).
  4. sign: Ed25519 (pure) over hashData → 64-byte signature.
  5. proofValue = multibase base58btc ("z" + base58btc(signature)).
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple, Union

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from modules.federation.doc_signing import b64decode
from modules.federation.identity.multikey import (
    b58btc_decode,
    b58btc_encode,
    decode_ed25519_multikey,
)
from modules.federation.vc.jcs import canonicalize

CRYPTOSUITE = "eddsa-jcs-2022"
PROOF_TYPE = "DataIntegrityProof"


def _proof_config(document: Dict[str, Any], *, created: str, verification_method: str,
                  proof_purpose: str) -> Dict[str, Any]:
    config: Dict[str, Any] = {
        "type": PROOF_TYPE,
        "cryptosuite": CRYPTOSUITE,
        "created": created,
        "verificationMethod": verification_method,
        "proofPurpose": proof_purpose,
    }
    if document.get("@context") is not None:
        config["@context"] = document["@context"]
    return config


def _hash_data(document: Dict[str, Any], proof_config: Dict[str, Any]) -> bytes:
    unsecured = {k: v for k, v in document.items() if k != "proof"}
    transformed_hash = hashlib.sha256(canonicalize(unsecured)).digest()
    config_hash = hashlib.sha256(canonicalize(proof_config)).digest()
    return config_hash + transformed_hash  # proof-config hash first


def create_proof(
    document: Dict[str, Any],
    *,
    private_key_b64: str,
    verification_method: str,
    created: Optional[str] = None,
    proof_purpose: str = "assertionMethod",
) -> Dict[str, Any]:
    """Create an eddsa-jcs-2022 proof object for ``document``."""
    created = created or datetime.now(timezone.utc).isoformat()
    config = _proof_config(
        document, created=created, verification_method=verification_method,
        proof_purpose=proof_purpose,
    )
    hash_data = _hash_data(document, config)
    private_key = Ed25519PrivateKey.from_private_bytes(b64decode(private_key_b64))
    signature = private_key.sign(hash_data)
    proof = dict(config)
    proof["proofValue"] = "z" + b58btc_encode(signature)
    return proof


def add_proof(document: Dict[str, Any], **kwargs) -> Dict[str, Any]:
    """Return ``document`` with a `proof` added (does not mutate the input)."""
    secured = dict(document)
    secured["proof"] = create_proof(document, **kwargs)
    return secured


def _resolve_public_key(public_key: Union[bytes, str, None]) -> bytes:
    if isinstance(public_key, bytes):
        return public_key
    if isinstance(public_key, str):
        # Accept a Multikey ("z6Mk…") or a urlsafe-b64 raw key (instance form).
        if public_key.startswith("z6Mk"):
            return decode_ed25519_multikey(public_key)
        return b64decode(public_key)
    raise ValueError("a public key (raw bytes, Multikey, or b64) is required to verify")


def verify_proof(
    secured_document: Dict[str, Any],
    *,
    public_key: Union[bytes, str, None] = None,
) -> Tuple[bool, Optional[str]]:
    """Verify the eddsa-jcs-2022 proof on a secured document.

    The caller supplies the verifying key (raw bytes / Multikey / b64). DID
    resolution of ``proof.verificationMethod`` is layered on by callers that
    fetch the issuer's did:web document.
    """
    try:
        proof = secured_document.get("proof")
        if not isinstance(proof, dict):
            return False, "no proof"
        if proof.get("type") != PROOF_TYPE:
            return False, f"unexpected proof type: {proof.get('type')}"
        if proof.get("cryptosuite") != CRYPTOSUITE:
            return False, f"unexpected cryptosuite: {proof.get('cryptosuite')}"
        proof_value = proof.get("proofValue", "")
        if not isinstance(proof_value, str) or not proof_value.startswith("z"):
            return False, "proofValue must be base58btc multibase ('z' prefix)"
        signature = b58btc_decode(proof_value[1:])

        # Reconstruct the proof config (everything but proofValue); ensure the
        # document @context is present (the create step copies it in).
        config = {k: v for k, v in proof.items() if k != "proofValue"}
        if "@context" not in config and secured_document.get("@context") is not None:
            config["@context"] = secured_document["@context"]

        hash_data = _hash_data(secured_document, config)
        raw_key = _resolve_public_key(public_key)
        Ed25519PublicKey.from_public_bytes(raw_key).verify(signature, hash_data)
        return True, None
    except InvalidSignature:
        return False, "signature verification failed"
    except (ValueError, TypeError) as e:
        return False, f"invalid proof or key: {e}"
    except Exception as e:  # pragma: no cover - defensive on untrusted input
        return False, f"verification error: {e}"
