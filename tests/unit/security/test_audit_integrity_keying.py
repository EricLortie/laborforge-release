"""
The audit integrity chain must be keyed (Phase C hardening).

The chain previously used an unkeyed SHA-256, so anyone who could edit a stored
log_entries row could recompute the whole chain — no tamper-evidence at all.
It is now HMAC-SHA256 under an APP_SECRET-derived key (held only by api/workers),
so forging the chain requires the key. These tests lock the keying, the chain
linkage, and the documented dev fallback.
"""

import hashlib
import hmac
import json

import pytest

from modules.security.audit_service import SecurityAudit

_SECRET = "k" * 40


@pytest.fixture(autouse=True)
def _reset_chain():
    SecurityAudit._last_hash = None
    yield
    SecurityAudit._last_hash = None


def _expected_key(secret: str) -> bytes:
    return hashlib.sha256(f"laborforge_audit_integrity_{secret}".encode()).digest()


def test_key_is_derived_from_app_secret(monkeypatch):
    monkeypatch.setenv("APP_SECRET", _SECRET)
    assert SecurityAudit._integrity_key() == _expected_key(_SECRET)


def test_key_is_none_without_app_secret(monkeypatch):
    monkeypatch.delenv("APP_SECRET", raising=False)
    assert SecurityAudit._integrity_key() is None


def test_hash_is_hmac_keyed_and_differs_from_unkeyed(monkeypatch):
    monkeypatch.setenv("APP_SECRET", _SECRET)
    event = {"event_type": "authz.access.denied", "timestamp": "t0"}
    digest = SecurityAudit._compute_integrity_hash(dict(event))

    data = json.dumps(event, sort_keys=True, default=str)
    expected = hmac.new(_expected_key(_SECRET), data.encode(), hashlib.sha256).hexdigest()[:32]
    assert digest == expected
    # Tamper-evidence: an attacker without the key produces a different value.
    assert digest != hashlib.sha256(data.encode()).hexdigest()[:32]


def test_unkeyed_fallback_when_no_secret(monkeypatch):
    monkeypatch.delenv("APP_SECRET", raising=False)
    event = {"event_type": "x", "timestamp": "t0"}
    digest = SecurityAudit._compute_integrity_hash(dict(event))
    data = json.dumps(event, sort_keys=True, default=str)
    assert digest == hashlib.sha256(data.encode()).hexdigest()[:32]


def test_chain_links_previous_hash(monkeypatch):
    monkeypatch.setenv("APP_SECRET", _SECRET)
    h1 = SecurityAudit._compute_integrity_hash({"event_type": "a"})
    h2 = SecurityAudit._compute_integrity_hash({"event_type": "b"})
    assert h1 != h2
    assert SecurityAudit._last_hash == h2

    # h2 must chain in h1.
    data2 = h1 + json.dumps({"event_type": "b"}, sort_keys=True, default=str)
    expected2 = hmac.new(_expected_key(_SECRET), data2.encode(), hashlib.sha256).hexdigest()[:32]
    assert h2 == expected2
