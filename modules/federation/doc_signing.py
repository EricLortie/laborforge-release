"""
Federation Document Signing

Generic Ed25519 signing/verification for self-contained federation documents
(documents that embed their own ``public_key`` so a peer can verify them
standalone, the way the Instance Card does).

This is the single source of the signing scheme so the *emitting* side
(``PlatformInstanceService.sign_posture_document``) and the *receiving* side
(``modules.federation.posture.verifier``) cannot drift apart. The scheme
matches the Instance Card exactly:

- canonical JSON = ``sort_keys=True``, compact separators, ``ensure_ascii=True``
- base64 = URL-safe, padding stripped
- the signature covers the document with the ``signature``/``signature_algorithm``
  fields removed

The node's instance keypair (from ``PlatformInstanceService``) is the signer.
"""

from __future__ import annotations

import base64
import json
from typing import Any, Dict, Optional, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

SIGNATURE_ALGORITHM = "ed25519"

# Fields stripped before the signature is computed/verified. Anything else in
# the document IS covered by the signature.
DEFAULT_DROP_KEYS = ("signature", "signature_algorithm")


def canonical_json(payload: Dict[str, Any]) -> bytes:
    """Deterministic JSON encoding for signing (matches Instance Card)."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


def b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def b64decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def b64decode_any(value: str) -> bytes:
    """Decode standard OR url-safe base64, tolerating missing padding.

    Instance Card public keys and signatures are emitted as url-safe base64
    (with ``-``/``_``); a plain ``base64.b64decode`` rejects them, so signature
    verification never actually succeeded against a real peer. Normalize the
    alphabet and re-pad so one decode path works regardless of producer.
    """
    s = (value or "").strip().replace("-", "+").replace("_", "/")
    pad = len(s) % 4
    if pad:
        s += "=" * (4 - pad)
    return base64.b64decode(s)


def sign_document(payload: Dict[str, Any], private_key_b64: str) -> Dict[str, Any]:
    """
    Sign a document with an Ed25519 private key.

    The returned dict is ``payload`` plus ``signature_algorithm`` and
    ``signature``. ``payload`` must already include the ``public_key`` the
    verifier will use (so the document is self-contained).
    """
    private_key = Ed25519PrivateKey.from_private_bytes(b64decode(private_key_b64))
    body = {k: v for k, v in payload.items() if k not in DEFAULT_DROP_KEYS}
    signature = private_key.sign(canonical_json(body))
    out = dict(body)
    out["signature_algorithm"] = SIGNATURE_ALGORITHM
    out["signature"] = b64encode(signature)
    return out


def verify_signed_document(
    document: Dict[str, Any],
    *,
    drop_keys: Tuple[str, ...] = DEFAULT_DROP_KEYS,
) -> Tuple[bool, Optional[str]]:
    """
    Verify a self-contained signed document using its embedded ``public_key``.

    NOTE: this proves the document was signed by the key it carries. Binding
    that key to a *trusted identity* (a known peer's instance_id/public_key
    learned from its Instance Card) is the caller's responsibility — see
    ``posture.verifier.verify_posture_document``'s ``expected_public_key``.

    Returns ``(is_valid, error_message)``.
    """
    try:
        public_key_b64 = document.get("public_key", "")
        signature_b64 = document.get("signature", "")
        algorithm = document.get("signature_algorithm", "")

        if not public_key_b64:
            return False, "Missing public_key field"
        if not signature_b64:
            return False, "Missing signature field"
        if algorithm != SIGNATURE_ALGORITHM:
            return False, f"Unsupported signature algorithm: {algorithm}"

        unsigned = {k: v for k, v in document.items() if k not in drop_keys}
        public_key = Ed25519PublicKey.from_public_bytes(b64decode(public_key_b64))
        public_key.verify(b64decode(signature_b64), canonical_json(unsigned))
        return True, None
    except InvalidSignature:
        return False, "Signature verification failed"
    except (ValueError, TypeError) as e:
        return False, f"Invalid key or signature format: {e}"
    except Exception as e:  # pragma: no cover - defensive on untrusted input
        return False, f"Verification error: {e}"
