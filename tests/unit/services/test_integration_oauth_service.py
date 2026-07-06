import asyncio
from datetime import datetime, timezone
from unittest.mock import MagicMock

from modules.services.integration_oauth_service import IntegrationOAuthService


def _run_link_provider_test(provider_model_name: str, provider_name: str, expected_service: str):
    db = MagicMock()
    service = IntegrationOAuthService(db, ecosystem_id=7)

    provider = MagicMock()
    provider.id = 12
    provider.ecosystem_id = 7
    provider.connected_account_id = None
    provider.display_name = None
    provider.oauth_expires_at = datetime.now(timezone.utc)

    provider_query = MagicMock()
    provider_query.filter.return_value.first.return_value = provider

    connected_query = MagicMock()
    connected_query.filter.return_value.first.return_value = None

    def query_side_effect(model):
        if model.__name__ == provider_model_name:
            return provider_query
        if model.__name__ == "ConnectedAccount":
            return connected_query
        raise AssertionError(f"Unexpected model queried: {model}")

    db.query.side_effect = query_side_effect

    added = {}

    def add_side_effect(instance):
        added["instance"] = instance

    def flush_side_effect():
        added["instance"].id = 99

    db.add.side_effect = add_side_effect
    db.flush.side_effect = flush_side_effect

    # pylint: disable=protected-access
    service._link_provider_connected_account(
        provider_name=provider_name,
        provider_id=12,
        user_id=5,
        scopes=["openid", "email"],
        profile={
            "account_email": "eric@example.com",
            "account_name": "Eric Lortie",
            "account_id_external": "google-user-123",
            "account_photo_url": "https://example.com/photo.png",
            "raw_profile": {"email": "eric@example.com"},
        },
    )

    connected = added["instance"]
    assert connected.provider_type == "google"
    assert connected.account_email == "eric@example.com"
    assert connected.enabled_services == [expected_service]
    assert provider.connected_account_id == 99
    assert provider.display_name == "Eric Lortie"
    assert db.commit.called


def test_link_calendar_provider_connected_account_creates_and_links_account():
    _run_link_provider_test("CalendarProvider", "google_calendar", "calendar")


def test_link_email_provider_connected_account_creates_and_links_account():
    _run_link_provider_test("EmailProvider", "google_mail", "email")


def test_get_authorization_url_filters_scopes_through_policy(monkeypatch):
    db = MagicMock()
    service = IntegrationOAuthService(db, ecosystem_id=7)

    monkeypatch.setattr(
        service,
        "_get_client_credentials",
        lambda _provider_name: ("client-id", "client-secret"),
    )
    monkeypatch.setattr(
        "modules.services.integration_oauth_service._store_oauth_state",
        lambda *_args, **_kwargs: None,
    )

    policy_instance = MagicMock()
    policy_instance.filter_scopes.return_value = MagicMock(
        allowed_scopes=["openid", "email"],
        denied_scopes=["https://www.googleapis.com/auth/gmail.modify"],
        restricted=True,
    )
    monkeypatch.setattr(
        "modules.services.integration_oauth_service.OAuthScopePolicy",
        lambda _db: policy_instance,
    )

    auth_url, _state = asyncio.run(
        service.get_authorization_url(
            provider_name="google_mail",
            redirect_uri="https://example.com/callback",
            provider_id=12,
        )
    )

    assert "scope=openid+email" in auth_url
    policy_instance.filter_scopes.assert_called_once()


def test_exchange_code_rejects_disallowed_granted_scopes(monkeypatch):
    db = MagicMock()
    service = IntegrationOAuthService(db, ecosystem_id=7)

    monkeypatch.setattr(
        "modules.services.integration_oauth_service._validate_oauth_state",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        service,
        "_get_client_credentials",
        lambda _provider_name: ("client-id", "client-secret"),
    )

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def fetch_token(self, **_kwargs):
            return {
                "access_token": "access-token",
                "refresh_token": "refresh-token",
                "expires_in": 3600,
                "scope": "openid email https://www.googleapis.com/auth/gmail.modify",
                "token_type": "Bearer",
            }

    monkeypatch.setattr(
        "modules.services.integration_oauth_service.AsyncOAuth2Client",
        lambda **_kwargs: FakeClient(),
    )

    policy_instance = MagicMock()
    policy_instance.filter_scopes.return_value = MagicMock(
        allowed_scopes=["openid", "email"],
        denied_scopes=["https://www.googleapis.com/auth/gmail.modify"],
        restricted=True,
    )
    monkeypatch.setattr(
        "modules.services.integration_oauth_service.OAuthScopePolicy",
        lambda _db: policy_instance,
    )

    try:
        asyncio.run(
            service.exchange_code(
                provider_name="google_mail",
                code="auth-code",
                redirect_uri="https://example.com/callback",
                provider_id=12,
                user_id=5,
                state="ok",
            )
        )
        raise AssertionError("Expected ValueError for disallowed granted scopes")
    except ValueError as exc:
        assert "disallowed scopes" in str(exc)


def test_get_client_credentials_falls_back_to_calendar_credentials_for_google_mail():
    db = MagicMock()
    service = IntegrationOAuthService(db, ecosystem_id=7)

    ecosystem_provider = MagicMock()
    ecosystem_provider.get_secret.return_value = None

    admin_provider = MagicMock()
    admin_provider.get_secret.side_effect = lambda key: {
        "integration:google_calendar:client_id": "calendar-client-id",
        "integration:google_calendar:client_secret": "calendar-client-secret",
    }.get(key)

    service._credential_service = MagicMock(  # pylint: disable=protected-access
        provider=ecosystem_provider,
        admin_provider=admin_provider,
    )

    client_id, client_secret = service._get_client_credentials("google_mail")  # pylint: disable=protected-access

    assert client_id == "calendar-client-id"
    assert client_secret == "calendar-client-secret"
