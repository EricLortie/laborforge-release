"""
W3C Multikey encoding for Ed25519 public keys (publicKeyMultibase).

`Multikey` = multibase(base58btc) of multicodec(ed25519-pub) || rawKey, i.e.
`"z" + base58btc(0xed01 || raw32)`. Ed25519 multikeys render with the familiar
`z6Mk…` prefix. Implemented here (not via a dependency) because the container
ships no base58/multibase library and the encoding is small, well-defined, and
test-vector-checkable.

Refs: https://www.w3.org/TR/controller-document/#Multikey ,
https://github.com/multiformats/multicodec (ed25519-pub = 0xed).
"""

from __future__ import annotations

# Bitcoin/IPFS base58 alphabet (base58btc).
_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_INDEX = {c: i for i, c in enumerate(_ALPHABET)}

# multicodec varint prefix for ed25519-pub (0xed -> varint 0xed 0x01).
_ED25519_PUB_PREFIX = b"\xed\x01"


def b58btc_encode(data: bytes) -> str:
    n = int.from_bytes(data, "big")
    out = ""
    while n > 0:
        n, rem = divmod(n, 58)
        out = _ALPHABET[rem] + out
    # Preserve leading zero bytes as leading '1's.
    pad = 0
    for b in data:
        if b == 0:
            pad += 1
        else:
            break
    return ("1" * pad) + out


def b58btc_decode(s: str) -> bytes:
    n = 0
    for ch in s:
        if ch not in _INDEX:
            raise ValueError(f"invalid base58 character: {ch!r}")
        n = n * 58 + _INDEX[ch]
    full = n.to_bytes((n.bit_length() + 7) // 8, "big") if n > 0 else b""
    pad = 0
    for ch in s:
        if ch == "1":
            pad += 1
        else:
            break
    return (b"\x00" * pad) + full


def encode_ed25519_multikey(raw_public_key: bytes) -> str:
    """Raw 32-byte Ed25519 public key -> `z6Mk…` Multikey string."""
    if len(raw_public_key) != 32:
        raise ValueError(f"Ed25519 public key must be 32 bytes, got {len(raw_public_key)}")
    return "z" + b58btc_encode(_ED25519_PUB_PREFIX + raw_public_key)


def decode_ed25519_multikey(multikey: str) -> bytes:
    """`z6Mk…` Multikey string -> raw 32-byte Ed25519 public key."""
    if not multikey or multikey[0] != "z":
        raise ValueError("Multikey must be multibase base58btc ('z' prefix)")
    data = b58btc_decode(multikey[1:])
    if data[:2] != _ED25519_PUB_PREFIX:
        raise ValueError("not an ed25519-pub multikey (missing 0xed01 prefix)")
    raw = data[2:]
    if len(raw) != 32:
        raise ValueError(f"decoded key is {len(raw)} bytes, expected 32")
    return raw
