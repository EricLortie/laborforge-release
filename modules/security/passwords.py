"""
Password hashing utilities.

Why this module exists:
- Passlib + bcrypt backend compatibility can vary across environments.
- Some bcrypt backends raise on long secrets during backend self-checks.
- Bcrypt only uses the first 72 bytes of a password; longer inputs must be handled explicitly.

This implementation uses the `bcrypt` package directly and applies a safe pre-hash
for passwords whose UTF-8 byte length exceeds 72 bytes.
"""

from __future__ import annotations

import hashlib
from typing import Optional

import bcrypt


def _normalize_secret(password: str) -> bytes:
    raw = (password or "").encode("utf-8", errors="ignore")
    # Bcrypt uses a 72-byte input limit. If the backend rejects longer inputs,
    # pre-hash to a fixed 32-byte digest.
    if len(raw) > 72:
        return hashlib.sha256(raw).digest()
    return raw


def hash_password(password: str, *, rounds: int = 12) -> str:
    secret = _normalize_secret(password)
    salt = bcrypt.gensalt(rounds=rounds)
    return bcrypt.hashpw(secret, salt).decode("utf-8", errors="ignore")


def verify_password(password: str, hashed_password: Optional[str]) -> bool:
    if not hashed_password:
        return False
    try:
        secret = _normalize_secret(password)
        return bcrypt.checkpw(secret, hashed_password.encode("utf-8", errors="ignore"))
    except Exception:
        return False


