from unittest.mock import MagicMock


def test_build_subscription_key_for_remote_actor():
    from modules.services.actor_subscription_service import ActorSubscriptionService

    service = ActorSubscriptionService(MagicMock())
    key = service.build_subscription_key(
        target_kind="actor_posts",
        target_remote_actor_uri="https://example.com/users/alice",
    )

    assert key == "actor_posts:remote:https://example.com/users/alice"


def test_default_scope_for_ecosystem_target():
    from modules.services.actor_subscription_service import ActorSubscriptionService

    db = MagicMock()
    service = ActorSubscriptionService(db)
    ecosystem_actor = MagicMock()
    ecosystem_actor.actor_type = "ecosystem"

    assert service.get_default_scope_for_target(target_actor=ecosystem_actor) == "ecosystem_announcements"


def test_available_scopes_for_actor_target_include_posts_and_announcements():
    from modules.services.actor_subscription_service import ActorSubscriptionService

    db = MagicMock()
    service = ActorSubscriptionService(db)
    service.get_subscription_config = MagicMock(return_value={"enabled": True})
    agent_actor = MagicMock()
    agent_actor.actor_type = "agent"

    scopes = service.available_scopes_for_target(
        target_actor=agent_actor,
        ecosystem_id=1,
    )

    scope_keys = [scope["scope_key"] for scope in scopes]
    assert "actor_posts" in scope_keys
    assert "actor_announcements" in scope_keys
