"""Tests for ``messaging_provider_runtime`` — the encrypted-secrets layer
that brings messaging providers (Telegram bot tokens, Twilio auth tokens,
webhook secret tokens) to parity with the communication-provider system.

Contract proven here:

  - :func:`persist_messaging_secrets` moves secret fields out of ``config``
    into the credential store (keyed off ``secrets_ref``) and returns a
    sanitized config with those fields stripped. Non-secret keys survive.
  - :func:`hydrate_messaging_secrets` merges the stored secrets back in, and
    a stored value overrides any stale plaintext left in ``config``.
  - Back-compat: a row with plaintext-in-config and nothing in the store
    hydrates from config unchanged (pre-migration rows keep working).
  - An empty/blank secret value clears the stored credential and strips it.
  - A store failure leaves the plaintext in config rather than losing it.
  - :func:`delete_messaging_secrets` purges every field's credential.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

import pytest

from modules.services.messaging_provider_runtime import (
    delete_messaging_secrets,
    hydrate_messaging_secrets,
    persist_messaging_secrets,
    secret_fields_for,
)


# ---------------------------------------------------------------------------
# Fake credential service — an in-memory (namespace, identifier) -> values
# store standing in for UnifiedCredentialService. store_ok=False simulates a
# storage backend failure.
# ---------------------------------------------------------------------------

class _FakeCredentialService:
    def __init__(self, store_ok: bool = True):
        self.store_ok = store_ok
        self.data: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.deleted: list[Tuple[str, str]] = []

    def store_credential(self, *, namespace, identifier, shape_type, values, created_by_user_id=None):
        assert shape_type == "api_key"
        assert set(values) <= {"api_key"}
        if not self.store_ok:
            return False
        self.data[(namespace, identifier)] = dict(values)
        return True

    def get_credential(self, *, namespace, identifier, expected_shape=None):
        assert expected_shape == "api_key"
        return self.data.get((namespace, identifier))

    def delete_credential(self, namespace, identifier):
        self.deleted.append((namespace, identifier))
        self.data.pop((namespace, identifier), None)
        return True


@pytest.fixture
def fake_service(monkeypatch):
    # The runtime imports UnifiedCredentialService lazily inside each function
    # via ``from modules.services.credential_service import ...``. Patch that
    # symbol so construction returns our fake regardless of call site.
    svc = _FakeCredentialService()
    import modules.services.credential_service as cred_mod
    monkeypatch.setattr(cred_mod, "UnifiedCredentialService", lambda db, ecosystem_id: svc)
    return svc


_REF = "comms:telegram:telegram"


def test_secret_fields_for_known_and_unknown():
    assert "telegram_bot_token" in secret_fields_for("telegram")
    assert secret_fields_for("twilio_whatsapp") == ("twilio_auth_token",)
    assert secret_fields_for("nonexistent") == ()


def test_persist_strips_secret_and_keeps_nonsecret(fake_service):
    config = {"telegram_bot_token": "123:ABC", "webhook_url": "https://x", "_inbound_offset": 7}
    out = persist_messaging_secrets(
        None, 42, provider_name="telegram", secrets_ref=_REF, config=config,
    )
    # Secret stripped, non-secret survives.
    assert "telegram_bot_token" not in out
    assert out["webhook_url"] == "https://x"
    assert out["_inbound_offset"] == 7
    # Stored under namespace "comms", identifier "telegram:telegram:<field>".
    assert fake_service.data[("comms", "telegram:telegram:telegram_bot_token")] == {"api_key": "123:ABC"}


def test_hydrate_merges_stored_secret(fake_service):
    persist_messaging_secrets(
        None, 42, provider_name="telegram", secrets_ref=_REF,
        config={"telegram_bot_token": "123:ABC"},
    )
    out = hydrate_messaging_secrets(
        None, 42, provider_name="telegram", secrets_ref=_REF, config={"webhook_url": "https://x"},
    )
    assert out["telegram_bot_token"] == "123:ABC"
    assert out["webhook_url"] == "https://x"


def test_hydrate_store_overrides_stale_plaintext(fake_service):
    persist_messaging_secrets(
        None, 42, provider_name="telegram", secrets_ref=_REF,
        config={"telegram_bot_token": "new-token"},
    )
    # Stale plaintext left in config must not win over the store.
    out = hydrate_messaging_secrets(
        None, 42, provider_name="telegram", secrets_ref=_REF,
        config={"telegram_bot_token": "stale-token"},
    )
    assert out["telegram_bot_token"] == "new-token"


def test_hydrate_backcompat_plaintext_when_store_empty(fake_service):
    # Nothing persisted → legacy plaintext in config is preserved.
    out = hydrate_messaging_secrets(
        None, 42, provider_name="telegram", secrets_ref=_REF,
        config={"telegram_bot_token": "legacy-token"},
    )
    assert out["telegram_bot_token"] == "legacy-token"


def test_persist_empty_value_clears_credential(fake_service):
    persist_messaging_secrets(
        None, 42, provider_name="telegram", secrets_ref=_REF,
        config={"telegram_bot_token": "123:ABC"},
    )
    out = persist_messaging_secrets(
        None, 42, provider_name="telegram", secrets_ref=_REF,
        config={"telegram_bot_token": ""},
    )
    assert "telegram_bot_token" not in out
    assert ("comms", "telegram:telegram:telegram_bot_token") not in fake_service.data
    assert ("comms", "telegram:telegram:telegram_bot_token") in fake_service.deleted


def test_persist_store_failure_keeps_plaintext(monkeypatch):
    svc = _FakeCredentialService(store_ok=False)
    import modules.services.credential_service as cred_mod
    monkeypatch.setattr(cred_mod, "UnifiedCredentialService", lambda db, ecosystem_id: svc)
    out = persist_messaging_secrets(
        None, 42, provider_name="telegram", secrets_ref=_REF,
        config={"telegram_bot_token": "123:ABC"},
    )
    # Token must not be lost — it degrades to legacy plaintext in config.
    assert out["telegram_bot_token"] == "123:ABC"


def test_delete_purges_all_fields(fake_service):
    persist_messaging_secrets(
        None, 42, provider_name="telegram", secrets_ref=_REF,
        config={"telegram_bot_token": "123:ABC", "webhook_secret_token": "sekret"},
    )
    delete_messaging_secrets(None, 42, provider_name="telegram", secrets_ref=_REF)
    assert ("comms", "telegram:telegram:telegram_bot_token") not in fake_service.data
    assert ("comms", "telegram:telegram:webhook_secret_token") not in fake_service.data


def test_whatsapp_ref_derivation(fake_service):
    ref = "comms:whatsapp:twilio_whatsapp"
    persist_messaging_secrets(
        None, 7, provider_name="twilio_whatsapp", secrets_ref=ref,
        config={"twilio_auth_token": "authtok", "twilio_account_sid": "AC123"},
    )
    # Auth token is a secret (stored); account SID is an identifier (stays).
    assert fake_service.data[("comms", "whatsapp:twilio_whatsapp:twilio_auth_token")] == {"api_key": "authtok"}
    out = hydrate_messaging_secrets(
        None, 7, provider_name="twilio_whatsapp", secrets_ref=ref,
        config={"twilio_account_sid": "AC123"},
    )
    assert out["twilio_auth_token"] == "authtok"
    assert out["twilio_account_sid"] == "AC123"
