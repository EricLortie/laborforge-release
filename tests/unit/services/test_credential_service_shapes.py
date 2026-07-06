"""Tests for the shape-validated credential surface on UnifiedCredentialService.

These exercise ``store_credential`` / ``get_credential`` / ``delete_credential``
/ ``list_shaped_credentials`` — the new generic surface that lets any
tenant store credentials in any shape (``username_password``,
``session_cookie``, etc.) under the ``cred:`` key prefix.

The existing ``set_provider_api_key`` / ``store_oauth_tokens`` paths
must remain unchanged (covered by the existing test_credential_service.py).
This file only exercises the new methods.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from modules.services.credential_service import UnifiedCredentialService
from modules.services.credential_shapes import (
    CredentialShapeError,
    CredentialShapeMismatchError,
)


# ---------------------------------------------------------------------------
# Test fixtures
# ---------------------------------------------------------------------------

class _FakeSecretsProvider:
    """Minimal in-memory SecretsProvider for unit tests.

    Mirrors the surface the real ``SecretsProviderFactory.get_provider``
    returns: ``store_secret`` / ``get_secret`` / ``delete_secret`` /
    ``list_secrets`` / ``get_secret_metadata``. No encryption — the
    real provider handles that, and these tests are about the shape
    wrapper above it.
    """

    def __init__(self):
        self.secrets: dict = {}  # key → {"value", "metadata", "expires_at"}

    def store_secret(self, key, value, metadata=None, expires_at=None, created_by_user_id=None):
        self.secrets[key] = {
            "value": value,
            "metadata": metadata or {},
            "expires_at": expires_at,
        }
        return True

    def get_secret(self, key):
        entry = self.secrets.get(key)
        return entry["value"] if entry else None

    def delete_secret(self, key):
        if key in self.secrets:
            del self.secrets[key]
            return True
        return False

    def list_secrets(self, prefix=None, include_metadata=False):
        results = []
        for key, entry in self.secrets.items():
            if prefix and not key.startswith(prefix):
                continue
            results.append(
                {
                    "key": key,
                    "metadata": entry["metadata"] if include_metadata else None,
                    "created_at": None,
                    "expires_at": entry.get("expires_at"),
                }
            )
        return results

    def get_secret_metadata(self, key):
        return None  # not exercised here


@pytest.fixture
def service():
    """An UnifiedCredentialService scoped to a non-admin tenant ecosystem.

    We patch the provider lookup so storage goes through the fake
    in-memory provider instead of touching the real DB. Admin fallback
    is disabled (tenant ecosystem, isolation default).
    """
    db = MagicMock()
    svc = UnifiedCredentialService(db, ecosystem_id=42, allow_admin_fallback=False)
    fake = _FakeSecretsProvider()
    svc._provider = fake
    return svc


# ---------------------------------------------------------------------------
# store_credential
# ---------------------------------------------------------------------------

def test_store_credential_round_trips_username_password(service):
    ok = service.store_credential(
        namespace="substack",
        identifier="default",
        shape_type="username_password",
        values={"username": "uncertain-eric", "password": "hunter2"},
    )
    assert ok is True

    retrieved = service.get_credential(
        namespace="substack",
        identifier="default",
        expected_shape="username_password",
    )
    assert retrieved is not None
    assert retrieved["username"] == "uncertain-eric"
    assert retrieved["password"] == "hunter2"
    # Storage-wrapper markers should be present for round-trip integrity.
    assert retrieved["__shape__"] == "username_password"
    assert "__stored_at__" in retrieved


def test_store_credential_round_trips_session_cookie(service):
    cookie_jar = [{"name": "session", "value": "abc123", "domain": ".substack.com"}]
    service.store_credential(
        namespace="substack",
        identifier="session_from_chrome",
        shape_type="session_cookie",
        values={"domain": "substack.com", "cookie_jar": cookie_jar},
    )
    retrieved = service.get_credential(
        namespace="substack",
        identifier="session_from_chrome",
        expected_shape="session_cookie",
    )
    assert retrieved["domain"] == "substack.com"
    assert retrieved["cookie_jar"] == cookie_jar


def test_store_credential_uses_cred_prefix(service):
    """The new credentials must land under ``cred:`` so a grep
    distinguishes them from the older ``api:`` / ``oauth:`` etc."""
    service.store_credential(
        namespace="substack",
        identifier="default",
        shape_type="username_password",
        values={"username": "u", "password": "p"},
    )
    keys = list(service._provider.secrets.keys())
    assert keys == ["cred:substack:default"]


def test_store_credential_rejects_unknown_shape(service):
    with pytest.raises(CredentialShapeError):
        service.store_credential(
            namespace="x",
            identifier="y",
            shape_type="invented_shape",
            values={"foo": "bar"},
        )


def test_store_credential_rejects_invalid_values(service):
    """Bad-shape input must NOT touch storage. Validation runs before
    encryption."""
    with pytest.raises(CredentialShapeError):
        service.store_credential(
            namespace="substack",
            identifier="default",
            shape_type="username_password",
            values={"username": "u"},  # password missing
        )
    # Nothing written
    assert service._provider.secrets == {}


def test_store_credential_records_metadata_for_inventory(service):
    """The metadata blob on the stored secret carries shape_type /
    namespace / identifier so ``list_shaped_credentials`` can present
    inventory without decrypting."""
    service.store_credential(
        namespace="bluesky",
        identifier="primary",
        shape_type="username_password",
        values={"username": "u", "password": "p"},
    )
    entry = service._provider.secrets["cred:bluesky:primary"]
    md = entry["metadata"]
    assert md["credential_type"] == "shaped"
    assert md["shape_type"] == "username_password"
    assert md["namespace"] == "bluesky"
    assert md["identifier"] == "primary"


def test_store_credential_carries_expires_at(service):
    expires = datetime(2026, 7, 1, tzinfo=timezone.utc)
    service.store_credential(
        namespace="x",
        identifier="y",
        shape_type="session_cookie",
        values={
            "domain": "example.com",
            "cookie_jar": [{"name": "s", "value": "v"}],
        },
        expires_at=expires,
    )
    assert service._provider.secrets["cred:x:y"]["expires_at"] == expires


# ---------------------------------------------------------------------------
# get_credential
# ---------------------------------------------------------------------------

def test_get_credential_returns_none_when_missing(service):
    assert service.get_credential(namespace="missing", identifier="default") is None


def test_get_credential_mismatch_raises_explicit_error(service):
    """The single most valuable thing about shape validation: turning
    a 'KeyError deep in a publish flow' into a 'wrong shape stored
    here' error at retrieval time."""
    service.store_credential(
        namespace="substack",
        identifier="default",
        shape_type="username_password",
        values={"username": "u", "password": "p"},
    )
    with pytest.raises(CredentialShapeMismatchError) as excinfo:
        service.get_credential(
            namespace="substack",
            identifier="default",
            expected_shape="session_cookie",
        )
    msg = str(excinfo.value)
    assert "username_password" in msg
    assert "session_cookie" in msg


def test_get_credential_without_expected_shape_returns_any(service):
    """Inventory/migration tools may want the credential regardless of
    shape — only enforce the mismatch check when the caller explicitly
    asks for a shape."""
    service.store_credential(
        namespace="x",
        identifier="y",
        shape_type="username_password",
        values={"username": "u", "password": "p"},
    )
    out = service.get_credential(namespace="x", identifier="y")
    assert out["username"] == "u"


def test_get_credential_re_validates_stored_payload(service):
    """Stored-then-retrieved payload must still satisfy the shape
    validator. This guards the bug where a shape is tightened (e.g. a
    new required field) but old-format credentials remain in storage
    — the retrieval must NOT return them silently."""
    # Direct-write a malformed payload (bypassing validation)
    service._provider.store_secret(
        key="cred:substack:malformed",
        value=json.dumps({"__shape__": "username_password", "username": "u"}),  # missing password
        metadata={"credential_type": "shaped", "shape_type": "username_password"},
    )
    with pytest.raises(CredentialShapeError):
        service.get_credential(
            namespace="substack",
            identifier="malformed",
            expected_shape="username_password",
        )


def test_get_credential_corrupt_json_raises_mismatch_error(service):
    """If the stored value isn't valid JSON at all, that's almost
    certainly an encryption/decryption bug or a hand-edit. Don't return
    None — raise so the operator notices."""
    service._provider.store_secret(
        key="cred:substack:corrupt",
        value="this is not json",
        metadata={"credential_type": "shaped"},
    )
    with pytest.raises(CredentialShapeMismatchError):
        service.get_credential(namespace="substack", identifier="corrupt")


# ---------------------------------------------------------------------------
# delete_credential
# ---------------------------------------------------------------------------

def test_delete_credential_removes_stored_value(service):
    service.store_credential(
        namespace="x",
        identifier="y",
        shape_type="username_password",
        values={"username": "u", "password": "p"},
    )
    assert service.delete_credential(namespace="x", identifier="y") is True
    assert service.get_credential(namespace="x", identifier="y") is None


def test_delete_credential_is_idempotent(service):
    """Deleting a credential that doesn't exist returns True (already
    gone) rather than False. Callers shouldn't have to special-case
    'not found' vs 'delete failed'."""
    assert service.delete_credential(namespace="missing", identifier="default") is True


# ---------------------------------------------------------------------------
# list_shaped_credentials
# ---------------------------------------------------------------------------

def test_list_shaped_credentials_all_namespaces(service):
    service.store_credential("substack", "default", "username_password", {"username": "u", "password": "p"})
    service.store_credential("bluesky", "primary", "username_password", {"username": "u", "password": "p"})
    service.store_credential("openai", "default", "api_key", {"api_key": "sk-xxx"})

    listing = service.list_shaped_credentials()
    assert len(listing) == 3
    namespaces = {entry["namespace"] for entry in listing}
    assert namespaces == {"substack", "bluesky", "openai"}


def test_list_shaped_credentials_filtered_by_namespace(service):
    service.store_credential("substack", "default", "username_password", {"username": "u", "password": "p"})
    service.store_credential("substack", "backup", "username_password", {"username": "u2", "password": "p2"})
    service.store_credential("bluesky", "primary", "username_password", {"username": "u", "password": "p"})

    listing = service.list_shaped_credentials(namespace="substack")
    assert len(listing) == 2
    assert all(entry["namespace"] == "substack" for entry in listing)
    identifiers = {entry["identifier"] for entry in listing}
    assert identifiers == {"default", "backup"}


def test_list_shaped_credentials_never_returns_secret_value(service):
    """Inventory must be safe to log / display in admin UI — values
    never leak into the listing."""
    service.store_credential(
        "substack", "default", "username_password", {"username": "u", "password": "hunter2"}
    )
    listing = service.list_shaped_credentials()
    blob = json.dumps(listing)
    assert "hunter2" not in blob
