from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.services.credential_service import OAuthTokens
from modules.services.email_provider_runtime import build_email_provider_runtime_config


def test_build_runtime_config_injects_oauth_tokens(monkeypatch):
    db = MagicMock()
    provider = SimpleNamespace(
        id=42,
        provider_name="google_mail",
        provider_config={"from_name": "Eric"},
        oauth_status="authenticated",
        connected_account=SimpleNamespace(account_email="eric@example.com"),
    )

    credential_service = MagicMock()
    credential_service.get_oauth_tokens.return_value = OAuthTokens(
        provider="google_mail:provider_42",
        access_token="access-token",
        refresh_token="refresh-token",
        expires_at=datetime.now(timezone.utc),
    )

    monkeypatch.setattr(
        "modules.services.email_provider_runtime.UnifiedCredentialService",
        lambda *_args, **_kwargs: credential_service,
    )

    config = build_email_provider_runtime_config(db, 7, provider)

    assert config["access_token"] == "access-token"
    assert config["refresh_token"] == "refresh-token"
    assert config["account_email"] == "eric@example.com"
    assert config["from_address"] == "eric@example.com"
    assert config["from_name"] == "Eric"
