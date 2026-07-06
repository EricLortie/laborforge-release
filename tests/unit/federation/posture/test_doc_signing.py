"""Unit tests for the federation document signing scheme."""

from __future__ import annotations

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from modules.federation.doc_signing import (
    b64encode,
    sign_document,
    verify_signed_document,
)


def _keypair():
    priv = Ed25519PrivateKey.generate()
    priv_raw = priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    pub_raw = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return b64encode(priv_raw), b64encode(pub_raw)


def test_sign_then_verify_roundtrip():
    priv_b64, pub_b64 = _keypair()
    payload = {"public_key": pub_b64, "instance_id": "node-1", "facets": [{"type": "x", "data": {"n": 1}}]}

    signed = sign_document(payload, priv_b64)

    assert signed["signature_algorithm"] == "ed25519"
    assert signed["signature"]
    ok, err = verify_signed_document(signed)
    assert ok, err


def test_tamper_breaks_signature():
    priv_b64, pub_b64 = _keypair()
    signed = sign_document({"public_key": pub_b64, "instance_id": "node-1", "facets": []}, priv_b64)

    signed["facets"] = [{"type": "evil", "data": {"injected": True}}]

    ok, err = verify_signed_document(signed)
    assert not ok
    assert err


def test_wrong_key_fails():
    priv_b64, pub_b64 = _keypair()
    _, other_pub = _keypair()
    signed = sign_document({"public_key": pub_b64, "instance_id": "node-1"}, priv_b64)

    # Claim a different public key than the one that signed.
    signed["public_key"] = other_pub
    ok, _ = verify_signed_document(signed)
    assert not ok


def test_missing_fields():
    ok, err = verify_signed_document({"facets": []})
    assert not ok and "public_key" in err
