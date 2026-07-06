"""Tests for ``hydrate_secrets_ref`` — credential resolution at the
runtime boundary between encrypted-at-rest credentials and the legacy
plaintext-config provider classes.

Contract this file proves:

  - Configs with a ``secrets_ref`` pointer have their credential
    resolved from ``UnifiedCredentialService`` and the prefix fields
    (``imap_username`` / ``imap_password``, ``smtp_username`` /
    ``smtp_password``) populated on a returned copy.
  - The pointer is stripped from the returned dict so it can't leak
    via downstream logging.
  - Configs WITHOUT a secrets_ref pass through unchanged (backward
    compatibility for legacy rows configured via the UI).
  - Missing credential raises ``MissingCredentialError`` with enough
    context for the operator to diagnose.
  - Invalid pointer shapes (non-dict, missing namespace/identifier)
    raise the same error early — before fanning out to the credential
    service.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

import pytest

from modules.services.email_provider_runtime import (
    MissingCredentialError,
    hydrate_secrets_ref,
)


# ---------------------------------------------------------------------------
# Fake credential service — captures call arguments so tests can assert
# what was looked up; returns a configurable credential blob.
# ---------------------------------------------------------------------------

class _FakeCredentialService:
    def __init__(self, return_value: Optional[Dict[str, Any]] = None, raises: Exception = None):
        self.return_value = return_value
        self.raises = raises
        self.calls = []

    def get_credential(self, *, namespace: str, identifier: str, expected_shape: Optional[str] = None):
        self.calls.append({
            "namespace": namespace,
            "identifier": identifier,
            "expected_shape": expected_shape,
        })
        if self.raises is not None:
            raise self.raises
        return self.return_value


# ---------------------------------------------------------------------------
# Hydration of inbound IMAP config
# ---------------------------------------------------------------------------

def test_imap_secrets_ref_is_hydrated_into_username_and_password():
    cfg = {
        "method": "imap",
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "use_ssl": True,
        "secrets_ref": {
            "namespace": "agent_external",
            "identifier": "uncertain-eric",
        },
    }
    fake = _FakeCredentialService(return_value={
        "username": "uncertaineric@gmail.com",
        "password": "appsecret16chars",
    })

    result = hydrate_secrets_ref(
        db=None, ecosystem_id=42, config=cfg,
        field_prefix="imap", credential_service=fake,
    )

    assert result["imap_username"] == "uncertaineric@gmail.com"
    assert result["imap_password"] == "appsecret16chars"
    # Non-credential fields preserved
    assert result["imap_host"] == "imap.gmail.com"
    assert result["imap_port"] == 993
    # Pointer stripped from runtime view
    assert "secrets_ref" not in result
    # Original config dict not mutated
    assert "secrets_ref" in cfg
    # The credential service was called with the right namespace/identifier
    assert fake.calls == [{
        "namespace": "agent_external",
        "identifier": "uncertain-eric",
        "expected_shape": None,
    }]


def test_smtp_secrets_ref_populates_smtp_fields():
    cfg = {
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "use_tls": True,
        "secrets_ref": {
            "namespace": "agent_external",
            "identifier": "uncertain-eric",
            "shape": "username_password",
        },
    }
    fake = _FakeCredentialService(return_value={
        "username": "uncertaineric@gmail.com",
        "password": "appsecret16chars",
    })

    result = hydrate_secrets_ref(
        db=None, ecosystem_id=42, config=cfg,
        field_prefix="smtp", credential_service=fake,
    )

    assert result["smtp_username"] == "uncertaineric@gmail.com"
    assert result["smtp_password"] == "appsecret16chars"
    assert "secrets_ref" not in result
    # expected_shape was passed through to the credential service
    assert fake.calls[0]["expected_shape"] == "username_password"


def test_existing_username_is_not_overwritten():
    """An operator who wrote ``imap_username`` explicitly in YAML expects
    it to win over the credential's ``username``. We preserve it."""
    cfg = {
        "imap_host": "imap.gmail.com",
        "imap_username": "explicit-user@example.com",
        "secrets_ref": {"namespace": "ns", "identifier": "id"},
    }
    fake = _FakeCredentialService(return_value={
        "username": "credential-user@example.com",
        "password": "p",
    })

    result = hydrate_secrets_ref(
        db=None, ecosystem_id=1, config=cfg,
        field_prefix="imap", credential_service=fake,
    )

    assert result["imap_username"] == "explicit-user@example.com"
    assert result["imap_password"] == "p"


def test_password_always_overrides_legacy_plaintext():
    """If both ``secrets_ref`` and a plaintext ``imap_password`` exist
    (the in-progress rotation state), the encrypted credential wins.
    Plaintext is treated as stale."""
    cfg = {
        "imap_host": "imap.gmail.com",
        "imap_password": "stale-plaintext-from-old-seed",
        "secrets_ref": {"namespace": "ns", "identifier": "id"},
    }
    fake = _FakeCredentialService(return_value={
        "username": "u",
        "password": "fresh-from-credential-service",
    })

    result = hydrate_secrets_ref(
        db=None, ecosystem_id=1, config=cfg,
        field_prefix="imap", credential_service=fake,
    )

    assert result["imap_password"] == "fresh-from-credential-service"


# ---------------------------------------------------------------------------
# Backward compatibility — configs without secrets_ref
# ---------------------------------------------------------------------------

def test_legacy_plaintext_config_passes_through_unchanged():
    """Pre-PR-#425 rows (no secrets_ref) keep working."""
    cfg = {
        "method": "imap",
        "imap_host": "imap.gmail.com",
        "imap_username": "user@example.com",
        "imap_password": "legacy-plaintext",
    }
    fake = _FakeCredentialService()  # would raise if called

    result = hydrate_secrets_ref(
        db=None, ecosystem_id=1, config=cfg,
        field_prefix="imap", credential_service=fake,
    )

    assert result == cfg
    assert fake.calls == []


def test_none_config_returns_empty_dict():
    fake = _FakeCredentialService()
    result = hydrate_secrets_ref(
        db=None, ecosystem_id=1, config=None,
        field_prefix="imap", credential_service=fake,
    )
    assert result == {}
    assert fake.calls == []


def test_empty_config_returns_empty_dict():
    fake = _FakeCredentialService()
    result = hydrate_secrets_ref(
        db=None, ecosystem_id=1, config={},
        field_prefix="imap", credential_service=fake,
    )
    assert result == {}
    assert fake.calls == []


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------

def test_missing_credential_raises():
    cfg = {"secrets_ref": {"namespace": "ns", "identifier": "id"}}
    fake = _FakeCredentialService(return_value=None)

    with pytest.raises(MissingCredentialError) as exc_info:
        hydrate_secrets_ref(
            db=None, ecosystem_id=1, config=cfg,
            field_prefix="imap", credential_service=fake,
        )
    # Diagnostic context: namespace+identifier in the message
    assert "ns" in str(exc_info.value)
    assert "id" in str(exc_info.value)


def test_credential_service_exception_wraps_to_missing_credential():
    cfg = {"secrets_ref": {"namespace": "ns", "identifier": "id"}}
    fake = _FakeCredentialService(raises=RuntimeError("decrypt failed"))

    with pytest.raises(MissingCredentialError) as exc_info:
        hydrate_secrets_ref(
            db=None, ecosystem_id=1, config=cfg,
            field_prefix="imap", credential_service=fake,
        )
    assert "decrypt failed" in str(exc_info.value)


def test_invalid_pointer_shape_raises_early():
    """A string secrets_ref instead of a dict — programmer error in
    the seeder. We catch this before the credential service does."""
    cfg = {"secrets_ref": "cred:agent_external:uncertain-eric"}
    fake = _FakeCredentialService()  # would not be called

    with pytest.raises(MissingCredentialError):
        hydrate_secrets_ref(
            db=None, ecosystem_id=1, config=cfg,
            field_prefix="imap", credential_service=fake,
        )
    assert fake.calls == []


def test_pointer_missing_namespace_raises():
    cfg = {"secrets_ref": {"identifier": "uncertain-eric"}}
    fake = _FakeCredentialService()

    with pytest.raises(MissingCredentialError) as exc_info:
        hydrate_secrets_ref(
            db=None, ecosystem_id=1, config=cfg,
            field_prefix="imap", credential_service=fake,
        )
    assert "namespace" in str(exc_info.value)
    assert fake.calls == []


def test_pointer_missing_identifier_raises():
    cfg = {"secrets_ref": {"namespace": "agent_external"}}
    fake = _FakeCredentialService()

    with pytest.raises(MissingCredentialError):
        hydrate_secrets_ref(
            db=None, ecosystem_id=1, config=cfg,
            field_prefix="imap", credential_service=fake,
        )
    assert fake.calls == []


def test_pointer_empty_namespace_raises():
    cfg = {"secrets_ref": {"namespace": "  ", "identifier": "id"}}
    fake = _FakeCredentialService()

    with pytest.raises(MissingCredentialError):
        hydrate_secrets_ref(
            db=None, ecosystem_id=1, config=cfg,
            field_prefix="imap", credential_service=fake,
        )
    assert fake.calls == []


# ---------------------------------------------------------------------------
# Field-mapping edge cases
# ---------------------------------------------------------------------------

def test_credential_with_only_username_does_not_set_password():
    """Some credentials (api_key shape) carry a key but no password. We
    only write password if the credential provides it."""
    cfg = {"secrets_ref": {"namespace": "ns", "identifier": "id"}}
    fake = _FakeCredentialService(return_value={"username": "user"})

    result = hydrate_secrets_ref(
        db=None, ecosystem_id=1, config=cfg,
        field_prefix="imap", credential_service=fake,
    )

    assert result["imap_username"] == "user"
    assert "imap_password" not in result


def test_credential_with_only_password_does_not_set_username():
    cfg = {"secrets_ref": {"namespace": "ns", "identifier": "id"}}
    fake = _FakeCredentialService(return_value={"password": "p"})

    result = hydrate_secrets_ref(
        db=None, ecosystem_id=1, config=cfg,
        field_prefix="imap", credential_service=fake,
    )

    assert result["imap_password"] == "p"
    assert "imap_username" not in result
