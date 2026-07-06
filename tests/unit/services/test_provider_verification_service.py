"""Tests for ProviderVerificationService.

The service runs the IMAP/SMTP test against an EmailProvider's stored
credentials and transitions verification_status accordingly. The test
surface focuses on:

  - State transitions on success / failure
  - Cross-ecosystem rejection
  - Notification sync triggered on every transition
  - Verifier-side failure swallowed cleanly (broken verifier -> failed
    state with the error string)
  - Test config assembled from both provider_config and inbound_config

Real IMAP I/O is mocked via the verifier injection point so these
tests run without network access.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from modules.services.provider_verification_service import (
    ProviderNotFound,
    ProviderVerificationError,
    ProviderVerificationService,
    ProviderWrongEcosystem,
    VerificationResult,
    _default_imap_verifier,
)


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class _FakeDB:
    def __init__(self, providers=None):
        self.providers = list(providers or [])
        self.committed = 0

    def commit(self):
        self.committed += 1

    def query(self, model):
        return _FakeQuery(self, model)


class _FakeQuery:
    def __init__(self, db, model):
        self.db = db
        self.model = model
        self._filters = []

    def filter(self, *args):
        self._filters.extend(args)
        return self

    def first(self):
        rows = list(self.db.providers)
        for clause in self._filters:
            text = str(clause).lower()
            try:
                right = clause.right.value
            except AttributeError:
                right = None
            if "email_providers.id" in text and right is not None:
                rows = [r for r in rows if getattr(r, "id", None) == right]
        return rows[0] if rows else None


def _make_provider(
    *,
    provider_id=200,
    ecosystem_id=42,
    inbound_config=None,
    provider_config=None,
    verification_status="unverified",
    verification_error=None,
):
    return SimpleNamespace(
        id=provider_id,
        ecosystem_id=ecosystem_id,
        display_name="Test Provider",
        provider_name="smtp",
        oauth_status="not_required",
        verification_status=verification_status,
        verification_error=verification_error,
        verification_last_checked_at=None,
        inbound_config=inbound_config or {},
        provider_config=provider_config or {},
    )


# ===========================================================================
# Lookup + tenant isolation
# ===========================================================================

class TestLookupAndIsolation:

    def test_missing_provider_raises_not_found(self):
        db = _FakeDB()
        svc = ProviderVerificationService(db, ecosystem_id=42)
        with pytest.raises(ProviderNotFound):
            svc.verify_email_provider(provider_id=999)

    def test_cross_ecosystem_raises_wrong_ecosystem(self):
        provider = _make_provider(ecosystem_id=99)  # different
        db = _FakeDB(providers=[provider])
        svc = ProviderVerificationService(db, ecosystem_id=42)
        with pytest.raises(ProviderWrongEcosystem):
            svc.verify_email_provider(provider_id=200)


# ===========================================================================
# State transitions
# ===========================================================================

class TestStateTransitions:

    @pytest.fixture(autouse=True)
    def patch_notification_sync(self, monkeypatch):
        """Stub the notification service so tests can run without
        wiring the full ORM machinery. Each test that cares about the
        notification call inspects the recorded calls."""
        self.sync_calls = []
        class _FakeNotifSvc:
            def __init__(_self, db, eco_id):
                _self.db = db
                _self.eco_id = eco_id
            def sync_provider_verification_notifications(_self, *, provider_type, provider):
                self.sync_calls.append({
                    "provider_type": provider_type,
                    "provider_id": getattr(provider, "id", None),
                    "verification_status": getattr(provider, "verification_status", None),
                    "verification_error": getattr(provider, "verification_error", None),
                })
        monkeypatch.setattr(
            "modules.services.agent_oauth_notification_service.AgentOAuthNotificationService",
            _FakeNotifSvc,
        )

    def test_successful_verification_marks_verified(self):
        provider = _make_provider(
            inbound_config={
                "imap_host": "imap.gmail.com",
                "imap_port": 993,
                "imap_username": "test@gmail.com",
                "imap_password": "p",
            },
        )
        db = _FakeDB(providers=[provider])

        def _ok_verifier(config):
            return True, None, {"operation": "LOGIN + SELECT INBOX"}

        svc = ProviderVerificationService(db, ecosystem_id=42, verifier=_ok_verifier)
        result = svc.verify_email_provider(provider_id=200)

        assert result.status == "verified"
        assert result.error is None
        assert provider.verification_status == "verified"
        assert provider.verification_error is None
        assert provider.verification_last_checked_at is not None
        # Notification sync was called with the new state.
        assert len(self.sync_calls) == 1
        assert self.sync_calls[0]["verification_status"] == "verified"

    def test_failed_verification_marks_failed_with_error(self):
        provider = _make_provider(
            inbound_config={
                "imap_host": "imap.gmail.com",
                "imap_port": 993,
                "imap_username": "test@gmail.com",
                "imap_password": "wrong",
            },
        )
        db = _FakeDB(providers=[provider])

        def _bad_verifier(config):
            return False, "IMAP authentication failed: AUTHENTICATIONFAILED", {
                "reason": "imap_auth_error",
            }

        svc = ProviderVerificationService(db, ecosystem_id=42, verifier=_bad_verifier)
        result = svc.verify_email_provider(provider_id=200)

        assert result.status == "failed"
        assert "AUTHENTICATIONFAILED" in result.error
        assert provider.verification_status == "failed"
        assert provider.verification_error == result.error
        # Notification sync gets the failed state for upgrade-to-error.
        assert self.sync_calls[0]["verification_status"] == "failed"
        assert "AUTHENTICATIONFAILED" in self.sync_calls[0]["verification_error"]

    def test_verifier_exception_treated_as_failure(self):
        """A verifier that raises (instead of returning False) must
        still produce a clean 'failed' transition — never a stack
        trace to the caller. Otherwise a broken verifier breaks the
        whole verification UI."""
        provider = _make_provider(inbound_config={"imap_host": "imap.gmail.com"})
        db = _FakeDB(providers=[provider])

        def _exploding_verifier(config):
            raise RuntimeError("verifier blew up unexpectedly")

        svc = ProviderVerificationService(db, ecosystem_id=42, verifier=_exploding_verifier)
        result = svc.verify_email_provider(provider_id=200)

        assert result.status == "failed"
        assert "blew up" in result.error
        assert provider.verification_status == "failed"

    def test_unverified_to_verified_after_fix(self):
        """Operator fixes the credentials; re-verify; row flips to
        verified. The notification flow archives the stale 'failed'
        notification (cleanup happens inside sync_provider_verification_notifications)."""
        provider = _make_provider(
            verification_status="failed",
            verification_error="old error",
            inbound_config={
                "imap_host": "imap.gmail.com",
                "imap_username": "test@gmail.com",
                "imap_password": "new-correct-password",
            },
        )
        db = _FakeDB(providers=[provider])

        svc = ProviderVerificationService(
            db, ecosystem_id=42,
            verifier=lambda cfg: (True, None, {}),
        )
        result = svc.verify_email_provider(provider_id=200)
        assert result.status == "verified"
        assert provider.verification_error is None


# ===========================================================================
# Config assembly: provider_config and inbound_config overlay
# ===========================================================================

class TestConfigAssembly:

    @pytest.fixture(autouse=True)
    def patch_notif(self, monkeypatch):
        monkeypatch.setattr(
            "modules.services.agent_oauth_notification_service.AgentOAuthNotificationService",
            lambda db, eco_id: SimpleNamespace(
                sync_provider_verification_notifications=lambda **_kw: None,
            ),
        )

    def test_inbound_config_overlays_provider_config(self):
        """When both blocks have a value for the same key (e.g.
        imap_username), inbound_config wins. The merged dict is what
        the verifier sees."""
        provider = _make_provider(
            provider_config={"imap_username": "from-provider-config"},
            inbound_config={"imap_username": "from-inbound-config"},
        )
        db = _FakeDB(providers=[provider])

        seen_configs = []
        def _capturing_verifier(config):
            seen_configs.append(dict(config))
            return True, None, {}

        svc = ProviderVerificationService(db, ecosystem_id=42, verifier=_capturing_verifier)
        svc.verify_email_provider(provider_id=200)

        assert len(seen_configs) == 1
        assert seen_configs[0]["imap_username"] == "from-inbound-config"

    def test_provider_config_used_when_inbound_config_empty(self):
        """For providers that only set credentials in provider_config
        (older flow), the merged dict still has them."""
        provider = _make_provider(
            provider_config={
                "smtp_username": "test@gmail.com",
                "smtp_password": "p",
            },
            inbound_config={"imap_host": "imap.gmail.com"},
        )
        db = _FakeDB(providers=[provider])

        seen_configs = []
        def _capturing(config):
            seen_configs.append(dict(config))
            return True, None, {}

        svc = ProviderVerificationService(db, ecosystem_id=42, verifier=_capturing)
        svc.verify_email_provider(provider_id=200)

        cfg = seen_configs[0]
        assert cfg["smtp_username"] == "test@gmail.com"
        assert cfg["smtp_password"] == "p"
        assert cfg["imap_host"] == "imap.gmail.com"


# ===========================================================================
# Default IMAP verifier behavior (without real network)
# ===========================================================================

class TestDefaultIMAPVerifier:
    """The real verifier touches imaplib; we mock that at the module
    level rather than running real IMAP I/O."""

    def test_missing_host_returns_clean_error(self):
        success, error, detail = _default_imap_verifier({})
        assert success is False
        assert "imap_host" in error
        assert detail["reason"] == "missing_imap_host"

    def test_missing_credentials_returns_clean_error(self):
        success, error, detail = _default_imap_verifier({
            "imap_host": "imap.gmail.com",
        })
        assert success is False
        assert "credentials" in error.lower()
        assert detail["reason"] == "missing_credentials"

    def test_imap4_auth_error_surfaces_as_failure(self, monkeypatch):
        """Wrong-password case: imaplib raises IMAP4.error on login;
        verifier translates to a clean failure."""
        import imaplib

        class _FakeIMAP:
            def __init__(self, host, port, timeout):
                self.host = host
            def login(self, user, password):
                raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
            def select(self, folder, readonly=False):
                return "OK", []
            def logout(self):
                pass

        monkeypatch.setattr(imaplib, "IMAP4_SSL", _FakeIMAP)
        success, error, detail = _default_imap_verifier({
            "imap_host": "imap.gmail.com",
            "imap_username": "test@gmail.com",
            "imap_password": "wrong",
        })
        assert success is False
        assert "AUTHENTICATIONFAILED" in error
        assert detail["reason"] == "imap_auth_error"

    def test_connection_failure_returns_clean_error(self, monkeypatch):
        import imaplib
        import socket

        def _raise(*args, **kwargs):
            raise socket.gaierror("name resolution failed")

        monkeypatch.setattr(imaplib, "IMAP4_SSL", _raise)
        success, error, detail = _default_imap_verifier({
            "imap_host": "nonexistent.example.invalid",
            "imap_username": "u",
            "imap_password": "p",
        })
        assert success is False
        assert "network" in error.lower()
        assert detail["reason"] == "network_error"

    def test_select_inbox_failure_surfaces_as_failure(self, monkeypatch):
        """LOGIN succeeds but SELECT INBOX returns non-OK — surface
        as a failure since the agent can't read the inbox."""
        import imaplib

        class _FakeIMAP:
            def __init__(self, host, port, timeout):
                pass
            def login(self, user, password):
                pass
            def select(self, folder, readonly=False):
                return "NO", []
            def logout(self):
                pass

        monkeypatch.setattr(imaplib, "IMAP4_SSL", _FakeIMAP)
        success, error, detail = _default_imap_verifier({
            "imap_host": "imap.gmail.com",
            "imap_username": "u",
            "imap_password": "p",
        })
        assert success is False
        assert "SELECT INBOX" in error
        assert detail["reason"] == "select_inbox_failed"

    def test_full_success_returns_detail(self, monkeypatch):
        import imaplib

        class _FakeIMAP:
            def __init__(self, host, port, timeout):
                self.host = host
            def login(self, user, password):
                pass
            def select(self, folder, readonly=False):
                return "OK", [b"42"]
            def logout(self):
                pass

        monkeypatch.setattr(imaplib, "IMAP4_SSL", _FakeIMAP)
        success, error, detail = _default_imap_verifier({
            "imap_host": "imap.gmail.com",
            "imap_username": "u",
            "imap_password": "p",
        })
        assert success is True
        assert error is None
        assert detail["operation"] == "LOGIN + SELECT INBOX"
