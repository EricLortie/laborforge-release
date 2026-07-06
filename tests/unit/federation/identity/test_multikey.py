"""Multikey (publicKeyMultibase) encoding for Ed25519 keys."""

from __future__ import annotations

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from modules.federation.identity.multikey import (
    b58btc_decode,
    b58btc_encode,
    decode_ed25519_multikey,
    encode_ed25519_multikey,
)


@pytest.mark.parametrize("data", [b"", b"\x00", b"\x00\x00hello", b"hello world", bytes(range(32))])
def test_base58_roundtrip(data):
    assert b58btc_decode(b58btc_encode(data)) == data


def test_base58_leading_zeros_preserved():
    assert b58btc_encode(b"\x00\x00\x01").startswith("11")


def test_ed25519_multikey_has_z6mk_prefix_and_roundtrips():
    raw = Ed25519PrivateKey.generate().public_key().public_bytes(
        Encoding.Raw, PublicFormat.Raw
    )
    mk = encode_ed25519_multikey(raw)
    # Every ed25519-pub Multikey renders with the z6Mk… prefix.
    assert mk.startswith("z6Mk"), mk
    assert decode_ed25519_multikey(mk) == raw


def test_encode_rejects_wrong_length():
    with pytest.raises(ValueError):
        encode_ed25519_multikey(b"\x01" * 31)


def test_decode_rejects_non_multibase():
    with pytest.raises(ValueError):
        decode_ed25519_multikey("6MksomethingWithoutZprefix")


def test_decode_rejects_wrong_codec():
    # base58btc of a non-ed25519 prefix → must be rejected.
    bad = "z" + b58btc_encode(b"\x12\x00" + b"\x00" * 32)
    with pytest.raises(ValueError):
        decode_ed25519_multikey(bad)
