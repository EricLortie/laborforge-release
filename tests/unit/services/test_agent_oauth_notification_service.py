from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.services.agent_oauth_notification_service import AgentOAuthNotificationService


def test_create_oauth_required_notification_targets_all_resolved_recipients(monkeypatch):
    db = MagicMock()
    service = AgentOAuthNotificationService(db, ecosystem_id=7)

    monkeypatch.setattr(service, "_resolve_recipient_user_ids", lambda **_kwargs: [11, 12])

    created = []

    def fake_upsert(**kwargs):
        created.append(kwargs)
        return SimpleNamespace(user_id=kwargs["user_id"], dedupe_key=kwargs["dedupe_key"])

    monkeypatch.setattr(service, "_upsert_user_notification", fake_upsert)

    agent = SimpleNamespace(id=5, name="Buddy", slug="buddy", ecosystem_id=7)
    external_account = SimpleNamespace(id=9, relationship_type="identity")
    connected_account = SimpleNamespace(id=13, account_email="buddy@gmail.com", provider_type="google")

    first_notification = service.create_oauth_required_notification(
        agent=agent,
        external_account=external_account,
        connected_account=connected_account,
    )

    assert first_notification.user_id == 11
    assert len(created) == 2
    assert {entry["user_id"] for entry in created} == {11, 12}
    assert all("oauth_required:5:13:user:" in entry["dedupe_key"] for entry in created)


def test_sync_provider_oauth_notifications_creates_provider_and_agent_notices(monkeypatch):
    db = MagicMock()
    service = AgentOAuthNotificationService(db, ecosystem_id=7)

    monkeypatch.setattr(service, "_resolve_recipient_user_ids", lambda **_kwargs: [21])
    monkeypatch.setattr(service, "_provider_settings_url", lambda _provider_type: "/ecosystem/test/settings/email")
    monkeypatch.setattr(
        service,
        "_dependent_agents_for_provider",
        lambda _provider_type, _provider_id: [SimpleNamespace(id=8, name="Inbox Agent")],
    )

    created = []

    def fake_upsert(**kwargs):
        created.append(kwargs)
        return SimpleNamespace(user_id=kwargs["user_id"], type=kwargs["notification_type"])

    monkeypatch.setattr(service, "_upsert_user_notification", fake_upsert)

    provider = SimpleNamespace(
        id=3,
        oauth_status="needs_auth",
        display_name="Google Mail",
        provider_name="google_mail",
        oauth_user_id=None,
        connected_account=None,
    )

    notifications = service.sync_provider_oauth_notifications(provider_type="email", provider=provider)

    assert len(notifications) == 2
    assert {entry["notification_type"] for entry in created} == {
        service.NOTIFICATION_TYPE_PROVIDER_OAUTH_REQUIRED,
        service.NOTIFICATION_TYPE_PROVIDER_AGENT_BLOCKED,
    }
    assert created[0]["action_url"] == "/ecosystem/test/settings/email"


def test_sync_provider_oauth_notifications_cleans_up_when_authenticated(monkeypatch):
    db = MagicMock()
    service = AgentOAuthNotificationService(db, ecosystem_id=7)

    cleaned = {}

    def fake_cleanup(**kwargs):
        cleaned.update(kwargs)
        return 1

    monkeypatch.setattr(service, "cleanup_provider_oauth_notifications", fake_cleanup)

    provider = SimpleNamespace(id=4, oauth_status="authenticated")

    notifications = service.sync_provider_oauth_notifications(provider_type="calendar", provider=provider)

    assert notifications == []
    assert cleaned == {"provider_type": "calendar", "provider_id": 4}


def test_sync_provider_oauth_notifications_handles_expired_project_provider(monkeypatch):
    db = MagicMock()
    service = AgentOAuthNotificationService(db, ecosystem_id=7)

    monkeypatch.setattr(service, "_resolve_recipient_user_ids", lambda **_kwargs: [31])
    monkeypatch.setattr(service, "_provider_settings_url", lambda _provider_type: "/ecosystem/test/settings/projects")
    monkeypatch.setattr(service, "_dependent_agents_for_provider", lambda _provider_type, _provider_id: [])

    created = []

    def fake_upsert(**kwargs):
        created.append(kwargs)
        return SimpleNamespace(user_id=kwargs["user_id"], type=kwargs["notification_type"], data=kwargs["data"])

    monkeypatch.setattr(service, "_upsert_user_notification", fake_upsert)

    provider = SimpleNamespace(
        id=6,
        oauth_status="expired",
        display_name="Linear",
        provider_name="linear",
        oauth_user_id=None,
        connected_account=None,
    )

    notifications = service.sync_provider_oauth_notifications(provider_type="project", provider=provider)

    assert len(notifications) == 1
    assert created[0]["action_url"] == "/ecosystem/test/settings/projects"
    assert created[0]["data"]["provider_status"] == "expired"


def test_sync_provider_oauth_notifications_supports_mcp_instances(monkeypatch):
    db = MagicMock()
    service = AgentOAuthNotificationService(db, ecosystem_id=7)

    monkeypatch.setattr(service, "_resolve_recipient_user_ids", lambda **_kwargs: [44])
    monkeypatch.setattr(service, "_provider_settings_url", lambda _provider_type: "/ecosystem/test/settings/mcp")
    monkeypatch.setattr(
        service,
        "_dependent_agents_for_provider",
        lambda _provider_type, _provider_id: [SimpleNamespace(id=13, name="Tool Agent")],
    )

    created = []

    def fake_upsert(**kwargs):
        created.append(kwargs)
        return SimpleNamespace(user_id=kwargs["user_id"], type=kwargs["notification_type"])

    monkeypatch.setattr(service, "_upsert_user_notification", fake_upsert)

    instance = SimpleNamespace(
        id=9,
        oauth_status="needs_auth",
        instance_name="github-mcp",
        provider_name="github",
        oauth_user_id=None,
        connected_account=None,
    )

    notifications = service.sync_provider_oauth_notifications(provider_type="mcp", provider=instance)

    assert len(notifications) == 2
    assert {entry["notification_type"] for entry in created} == {
        service.NOTIFICATION_TYPE_PROVIDER_OAUTH_REQUIRED,
        service.NOTIFICATION_TYPE_PROVIDER_AGENT_BLOCKED,
    }
    assert all(entry["action_url"] == "/ecosystem/test/settings/mcp" for entry in created)
