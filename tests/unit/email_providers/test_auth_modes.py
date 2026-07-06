"""Tests for pluggable email-provider auth modes + keyless domain-wide delegation.

Covers the generic, provider-agnostic auth-mode resolution and the KEYLESS
service-account token minter (ambient identity -> iamcredentials.signJwt ->
jwt-bearer exchange), with google-auth + the HTTP calls mocked (no network, no
downloadable key — the platform's org disables SA key creation). Also a focused
wiring test that ``build_email_provider_runtime_config`` dispatches the
service_account mode and injects the minted token so the unchanged google_mail
provider operates on the impersonated mailbox.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.email_providers.auth_modes import (
    AUTH_MODE_OAUTH_USER,
    AUTH_MODE_SECRETS_REF,
    AUTH_MODE_SERVICE_ACCOUNT,
    MintedToken,
    clear_token_cache,
    mint_service_account_token,
    provider_family,
    resolve_auth_mode,
)


def _provider(provider_name="google_mail", provider_config=None):
    return SimpleNamespace(
        id=7, provider_name=provider_name, provider_config=provider_config or {},
    )


# ---------------------------------------------------------------------------
# resolve_auth_mode + provider_family (provider-agnostic)
# ---------------------------------------------------------------------------

def test_explicit_auth_mode_wins():
    p = _provider("google_mail", {"auth_mode": "service_account"})
    assert resolve_auth_mode(p) == AUTH_MODE_SERVICE_ACCOUNT


def test_inference_oauth_for_google_when_unset():
    assert resolve_auth_mode(_provider("google_mail", {})) == AUTH_MODE_OAUTH_USER
    assert resolve_auth_mode(_provider("microsoft_mail", {})) == AUTH_MODE_OAUTH_USER


def test_inference_secrets_ref_for_smtp_when_unset():
    assert resolve_auth_mode(_provider("smtp", {})) == AUTH_MODE_SECRETS_REF


def test_provider_family_mapping():
    assert provider_family("google_mail") == "google"
    assert provider_family("gmail") == "google"
    assert provider_family("microsoft_mail") == "microsoft"
    assert provider_family("smtp") == "smtp"


# ---------------------------------------------------------------------------
# Keyless service-account token mint (signJwt + jwt-bearer, mocked)
# ---------------------------------------------------------------------------

def _patched_mint(**kwargs):
    """Run mint with google.auth.default + AuthorizedSession + requests.post mocked.

    Returns (token, fake_session, requests_post_mock) so tests can assert how
    the signJwt + token-exchange calls were made — without touching network or
    needing a downloadable key.
    """
    defaults = dict(
        provider_id=7,
        provider_name="google_mail",
        delegated_sa_email="agent-mail@proj.iam.gserviceaccount.com",
        subject="admin@laborforge.io",
        scopes=["https://www.googleapis.com/auth/gmail.send"],
    )
    defaults.update(kwargs)

    sign_resp = MagicMock()
    sign_resp.raise_for_status.return_value = None
    sign_resp.json.return_value = {"signedJwt": "SIGNED.JWT.VALUE"}
    fake_session = MagicMock()
    fake_session.post.return_value = sign_resp

    tok_resp = MagicMock()
    tok_resp.raise_for_status.return_value = None
    tok_resp.json.return_value = {"access_token": "ya29.minted", "expires_in": 3599}

    with patch("google.auth.default", return_value=(MagicMock(), "proj")), \
         patch("google.auth.transport.requests.AuthorizedSession", return_value=fake_session), \
         patch("requests.post", return_value=tok_resp) as rp:
        token = mint_service_account_token(**defaults)
    return token, fake_session, rp


def test_mint_returns_impersonated_token():
    clear_token_cache()
    token, session, rp = _patched_mint(use_cache=False)
    assert isinstance(token, MintedToken)
    assert token.access_token == "ya29.minted"
    assert token.expires_at is not None and token.expires_at.tzinfo is not None
    # signJwt called once against the delegated SA's signJwt endpoint
    assert session.post.call_count == 1
    sign_url = session.post.call_args.args[0]
    assert "agent-mail@proj.iam.gserviceaccount.com:signJwt" in sign_url
    # token exchange used the jwt-bearer grant with the signed assertion
    assert rp.call_count == 1
    sent = rp.call_args.kwargs["data"]
    assert sent["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
    assert sent["assertion"] == "SIGNED.JWT.VALUE"


def test_mint_signs_dwd_assertion_as_delegated_sa():
    clear_token_cache()
    _, session, _ = _patched_mint(use_cache=False)
    # The signJwt payload is a JSON string of the DWD claim set.
    payload = session.post.call_args.kwargs["json"]["payload"]
    claims = json.loads(payload)
    assert claims["iss"] == "agent-mail@proj.iam.gserviceaccount.com"  # impersonating SA
    assert claims["sub"] == "admin@laborforge.io"                       # as this mailbox
    assert claims["aud"] == "https://oauth2.googleapis.com/token"
    assert "gmail.send" in claims["scope"]


def test_mint_caches_by_provider_and_subject():
    clear_token_cache()
    _, _, rp1 = _patched_mint(use_cache=True)
    _, session2, rp2 = _patched_mint(use_cache=True)
    # Second call (same provider_id + subject) is served from cache: neither
    # the signJwt session nor the token exchange of the second run is touched.
    assert rp1.call_count == 1
    assert session2.post.call_count == 0
    assert rp2.call_count == 0


def test_mint_rejects_non_google_family():
    clear_token_cache()
    with pytest.raises(ValueError):
        _patched_mint(provider_name="microsoft_mail", use_cache=False)


def test_mint_requires_subject():
    clear_token_cache()
    with pytest.raises(ValueError):
        _patched_mint(subject="", use_cache=False)


def test_mint_requires_delegated_sa():
    clear_token_cache()
    with pytest.raises(ValueError):
        _patched_mint(delegated_sa_email="", use_cache=False)


# ---------------------------------------------------------------------------
# build_email_provider_runtime_config dispatch (service_account, keyless)
# ---------------------------------------------------------------------------

def test_runtime_config_service_account_injects_minted_token():
    from modules.services import email_provider_runtime as epr

    provider = SimpleNamespace(
        id=11,
        provider_name="google_mail",
        provider_config={
            "auth_mode": "service_account",
            "subject": "admin@laborforge.io",
            "delegated_service_account": "agent-mail@proj.iam.gserviceaccount.com",
        },
        connected_account=None,
        oauth_status="needs_auth",
    )

    with patch(
        "modules.email_providers.auth_modes.mint_service_account_token",
        return_value=MintedToken("ya29.tok", datetime(2030, 1, 1, tzinfo=timezone.utc)),
    ) as mint:
        config = epr.build_email_provider_runtime_config(db=None, ecosystem_id=1, provider_record=provider)

    assert config["access_token"] == "ya29.tok"
    assert config["from_address"] == "admin@laborforge.io"
    assert config["account_email"] == "admin@laborforge.io"
    # No stored credential / secrets_ref involved in the keyless path.
    assert "secrets_ref" not in config
    mint.assert_called_once()
    assert mint.call_args.kwargs["delegated_sa_email"] == "agent-mail@proj.iam.gserviceaccount.com"
    assert mint.call_args.kwargs["subject"] == "admin@laborforge.io"


def test_runtime_config_service_account_requires_delegated_sa():
    from modules.services import email_provider_runtime as epr

    provider = SimpleNamespace(
        id=12,
        provider_name="google_mail",
        provider_config={"auth_mode": "service_account", "subject": "x@laborforge.io"},
        connected_account=None,
        oauth_status="needs_auth",
    )
    with pytest.raises(ValueError):
        epr.build_email_provider_runtime_config(db=None, ecosystem_id=1, provider_record=provider)
