"""eddsa-jcs-2022 Data Integrity proof create/verify."""

from __future__ import annotations

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from modules.federation.doc_signing import b64encode
from modules.federation.identity.multikey import encode_ed25519_multikey
from modules.federation.vc.data_integrity import add_proof, verify_proof


def _keypair():
    priv = Ed25519PrivateKey.generate()
    raw_priv = priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    raw_pub = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return b64encode(raw_priv), raw_pub


def _doc():
    return {
        "@context": ["https://www.w3.org/ns/credentials/v2"],
        "type": ["VerifiableCredential", "TestCredential"],
        "issuer": "did:web:node.test",
        "credentialSubject": {"id": "did:web:node.test", "claim": "value"},
    }


def test_create_verify_roundtrip():
    priv_b64, raw_pub = _keypair()
    secured = add_proof(_doc(), private_key_b64=priv_b64,
                        verification_method="did:web:node.test#key-1")

    proof = secured["proof"]
    assert proof["type"] == "DataIntegrityProof"
    assert proof["cryptosuite"] == "eddsa-jcs-2022"
    assert proof["proofValue"].startswith("z")
    assert proof["proofPurpose"] == "assertionMethod"

    ok, err = verify_proof(secured, public_key=raw_pub)
    assert ok, err


def test_verify_accepts_multikey_form():
    priv_b64, raw_pub = _keypair()
    secured = add_proof(_doc(), private_key_b64=priv_b64,
                        verification_method="did:web:node.test#key-1")
    ok, err = verify_proof(secured, public_key=encode_ed25519_multikey(raw_pub))
    assert ok, err


def test_tamper_breaks_proof():
    priv_b64, raw_pub = _keypair()
    secured = add_proof(_doc(), private_key_b64=priv_b64,
                        verification_method="did:web:node.test#key-1")
    secured["credentialSubject"]["claim"] = "tampered"
    ok, _ = verify_proof(secured, public_key=raw_pub)
    assert not ok


def test_wrong_key_fails():
    priv_b64, _ = _keypair()
    _, other_pub = _keypair()
    secured = add_proof(_doc(), private_key_b64=priv_b64,
                        verification_method="did:web:node.test#key-1")
    ok, _ = verify_proof(secured, public_key=other_pub)
    assert not ok


def test_add_proof_does_not_mutate_input():
    priv_b64, _ = _keypair()
    doc = _doc()
    add_proof(doc, private_key_b64=priv_b64, verification_method="did:web:x#key-1")
    assert "proof" not in doc
