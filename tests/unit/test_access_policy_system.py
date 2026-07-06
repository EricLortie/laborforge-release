from unittest.mock import Mock, patch

from modules.models import Agent, Ecosystem, User
from modules.permissions.access_policy import AccessPolicyChecker


def _ecosystem(**overrides):
    ecosystem = Ecosystem(
        id=1,
        name="Test Ecosystem",
        slug="test-ecosystem",
        listed=True,
        access_level="public",
        interaction_policy={"allow_anonymous": True},
        fork_policy="disabled",
        rate_limits={"views_per_hour": 100, "chats_per_hour": 10},
        is_active=True,
    )
    for key, value in overrides.items():
        setattr(ecosystem, key, value)
    return ecosystem


def _agent(ecosystem, **overrides):
    agent = Agent(
        id=10,
        slug="agent",
        name="Agent",
        listed=True,
        featured=False,
        access_level="inherit",
        chat_policy="rate_limited",
        chat_rate_limits={"per_hour": 10, "per_day": 100},
        fork_policy="disabled",
        embed_policy="disabled",
        access_config={},
        public_description="Hello",
        tags=[],
        enabled=True,
    )
    agent.ecosystem = ecosystem
    agent.ecosystem_id = ecosystem.id
    agent.avatars = []
    for key, value in overrides.items():
        setattr(agent, key, value)
    return agent


def _viewer(**overrides):
    user = User(
        id=50,
        email="user@example.com",
        username="viewer",
        is_superuser=False,
        is_active=True,
    )
    for key, value in overrides.items():
        setattr(user, key, value)
    return user


def _checker():
    checker = AccessPolicyChecker(Mock())
    checker._is_owner = Mock(return_value=False)
    checker._is_ecosystem_admin = Mock(return_value=False)
    checker._is_ecosystem_member = Mock(return_value=False)
    checker._check_rate_limit = Mock(return_value=(True, 9))
    checker._get_agent_avatar_url = Mock(return_value=None)
    return checker


def test_authenticated_ecosystem_denies_anonymous_view() -> None:
    checker = _checker()
    ecosystem = _ecosystem(access_level="authenticated")

    perms = checker.can_access(ecosystem, None, "127.0.0.1")

    assert perms.discover is True
    assert perms.view is False
    assert perms.interact is False


def test_authenticated_agent_denies_anonymous_view() -> None:
    checker = _checker()
    ecosystem = _ecosystem(access_level="public")
    agent = _agent(ecosystem, access_level="authenticated", chat_policy="authenticated")

    perms = checker.can_access(agent, None, "127.0.0.1")

    assert perms.discover is True
    assert perms.view is False
    assert perms.interact is False


def test_public_ecosystem_disallow_anonymous_blocks_interaction() -> None:
    checker = _checker()
    ecosystem = _ecosystem(
        access_level="public",
        interaction_policy={"allow_anonymous": False},
    )

    perms = checker.can_access(ecosystem, None, "127.0.0.1")

    assert perms.view is True
    assert perms.interact is False


def test_explicit_public_agent_can_override_ecosystem_anonymous_chat_default() -> None:
    checker = _checker()
    ecosystem = _ecosystem(
        access_level="public",
        interaction_policy={"allow_anonymous": False},
    )
    agent = _agent(
        ecosystem,
        access_level="public",
        chat_policy="rate_limited",
    )

    perms = checker.can_access(agent, None, "127.0.0.1")

    assert perms.view is True
    assert perms.interact is True
    assert perms.rate_limit_remaining == 9


def test_public_agent_payload_uses_effective_chatability() -> None:
    checker = _checker()
    ecosystem = _ecosystem(access_level="public")
    agent = _agent(ecosystem, access_level="authenticated", chat_policy="authenticated")

    payload = checker.build_public_agent_payload(agent, None, "127.0.0.1")

    assert payload["chat_enabled"] is False
    assert payload["can_chat"] is False
    assert payload["chat_unavailable_reason"] == "Please sign in to chat with this agent."


def test_public_agent_payload_allows_authenticated_viewer_when_policy_allows() -> None:
    checker = _checker()
    ecosystem = _ecosystem(access_level="public")
    agent = _agent(ecosystem, access_level="authenticated", chat_policy="authenticated")
    viewer = _viewer()

    payload = checker.build_public_agent_payload(agent, viewer, "127.0.0.1")

    assert payload["chat_enabled"] is True
    assert payload["can_chat"] is True
    assert payload["chat_unavailable_reason"] is None


def test_can_interact_blocks_when_activity_control_pauses_chat() -> None:
    checker = _checker()
    ecosystem = _ecosystem(access_level="public")
    agent = _agent(ecosystem, access_level="public", chat_policy="open")

    paused_decision = Mock(
        allowed=False,
        scope="ecosystem",
        reason="Provider credits exhausted",
    )

    with patch(
        "modules.activity_control.gates.check_activity_allowed",
        return_value=paused_decision,
    ):
        result = checker.can_interact(agent, None, "chat", "127.0.0.1")

    assert result.allowed is False
    assert result.reason == "Chat is paused (ecosystem): Provider credits exhausted"


def test_public_agent_payload_uses_activity_control_reason() -> None:
    checker = _checker()
    ecosystem = _ecosystem(access_level="public")
    agent = _agent(ecosystem, access_level="public", chat_policy="open")

    paused_decision = Mock(
        allowed=False,
        scope="ecosystem",
        reason="Provider credits exhausted",
    )

    with patch(
        "modules.activity_control.gates.check_activity_allowed",
        return_value=paused_decision,
    ):
        payload = checker.build_public_agent_payload(agent, None, "127.0.0.1")

    assert payload["chat_enabled"] is False
    assert payload["can_chat"] is False
    assert payload["chat_unavailable_reason"] == "Chat is paused (ecosystem): Provider credits exhausted"
