"""W3C Bitstring Status List encoding + signed status-list credential."""

from __future__ import annotations

import base64
import gzip

import pytest

from modules.database import SessionLocal
from modules.federation.posture._paths import PACKAGES_DIR, PLATFORM_PUBLIC_KEY_PATH
from modules.federation.vc.data_integrity import verify_proof
from modules.federation.vc.status_list import (
    check_status,
    decode_bitstring,
    encode_bitstring,
    is_set,
    status_list_entry,
)
from modules.services.platform_instance_service import PlatformInstanceService


def _raw(encoded: str) -> bytes:
    s = encoded[1:]  # strip multibase 'u'
    s += "=" * (-len(s) % 4)
    return gzip.decompress(base64.urlsafe_b64decode(s))


def test_bit_order_msb_first():
    # Index 0 is the most-significant bit of byte 0; index 7 the least.
    assert _raw(encode_bitstring({0}, 8))[0] == 0x80
    assert _raw(encode_bitstring({7}, 8))[0] == 0x01


def test_roundtrip():
    indices = {0, 5, 100, 131071}
    enc = encode_bitstring(indices)
    decoded, length = decode_bitstring(enc)
    assert decoded == indices
    assert length == 131072


def test_is_set():
    enc = encode_bitstring({42})
    assert is_set(enc, 42)
    assert not is_set(enc, 41)
    assert not is_set(enc, 999999)  # out of range → false, no crash


def test_encoding_is_deterministic():
    # Required: the status list VC is signed, so encodedList must be stable.
    assert encode_bitstring({5, 9}) == encode_bitstring({9, 5})


def test_status_list_entry_shape():
    entry = status_list_entry("https://node.test", "revocation", 7)
    assert entry["type"] == "BitstringStatusListEntry"
    assert entry["statusPurpose"] == "revocation"
    assert entry["statusListIndex"] == "7"  # base-10 string per spec
    assert entry["statusListCredential"] == "https://node.test/.well-known/laborforge/status/revocation"


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def test_build_status_list_credential(db):
    from modules.federation.vc.status_list import build_status_list_credential

    vc = build_status_list_credential(
        db, base_url="https://node.test", purpose="revocation", revoked_indices=[5, 100]
    )
    assert "BitstringStatusListCredential" in vc["type"]
    subj = vc["credentialSubject"]
    assert subj["type"] == "BitstringStatusList"
    assert subj["statusPurpose"] == "revocation"

    # The signed credential verifies, and its bitstring marks exactly 5 and 100.
    identity = PlatformInstanceService(db).ensure_instance_identity()
    ok, err = verify_proof(vc, public_key=identity.public_key_b64)
    assert ok, err
    assert check_status(vc, 5) and check_status(vc, 100)
    assert not check_status(vc, 6)


@pytest.mark.skipif(
    not (PACKAGES_DIR.exists() and PLATFORM_PUBLIC_KEY_PATH.exists()),
    reason="requires on-disk agent packages and platform public key",
)
def test_provenance_credential_carries_status(db):
    from modules.federation.vc.provenance_credential import (
        build_provenance_credential,
        verify_provenance_credential,
    )

    vc = build_provenance_credential(
        db, base_url="https://node.test", slug="ethicist", status_index=42
    )
    status = vc["credentialStatus"]
    assert status["type"] == "BitstringStatusListEntry"
    assert status["statusListIndex"] == "42"

    # credentialStatus is part of the signed payload → still verifies.
    identity = PlatformInstanceService(db).ensure_instance_identity()
    result = verify_provenance_credential(vc, public_key=identity.public_key_b64)
    assert result.proof_valid, result.proof_error
