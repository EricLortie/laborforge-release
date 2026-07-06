from unittest.mock import MagicMock

from modules.cascading_config import CascadingConfigManager
from modules.seed_membership_roles import SYSTEM_ROLES


def _ecosystem(settings=None, *, listed=True, indexable=True, access_level="public", allow_anonymous=False):
    ecosystem = MagicMock()
    ecosystem.settings = settings or {}
    ecosystem.listed = listed
    ecosystem.indexable = indexable
    ecosystem.access_level = access_level
    ecosystem.interaction_policy = {"allow_anonymous": allow_anonymous}
    return ecosystem


def _feature_flags(*, agent_creation_enabled: bool = True):
    return (
        {
            "registration": {
                "public_signup_enabled": False,
                "invite_required": True,
                "require_email_verification": True,
                "daily_limit": 100,
                "allowed_email_domains": [],
                "blocked_email_domains": [],
            },
            "user_management": {
                "max_users_per_ecosystem": 0,
            },
            "agent_management": {
                "creation_enabled": agent_creation_enabled,
            },
        },
        "admin",
        True,
    )


def test_system_roles_include_limited_participant():
    participant_role = next(role for role in SYSTEM_ROLES if role["slug"] == "participant")

    assert participant_role["access_tier"] == "member"
    assert participant_role["role_config"]["can_chat"] is True
    assert participant_role["role_config"]["can_join_rooms"] is True
    assert participant_role["role_config"]["can_comment"] is True
    assert participant_role["role_config"]["can_react"] is True
    assert participant_role["role_config"]["can_post"] is False


def test_get_participation_config_inherits_conservative_admin_defaults():
    db = MagicMock()
    manager = CascadingConfigManager(db)
    manager._get_ecosystems_batch = MagicMock(  # pylint: disable=protected-access
        return_value={
            1: _ecosystem(
                {
                    "participation": {
                        "human": {
                            "default_role_slug": "participant",
                        },
                        "roles": {
                            "default_human_role_slug": "participant",
                            "default_invite_role_slug": "participant",
                        },
                    }
                }
            ),
            77: _ecosystem({}),
        }
    )
    manager.get_feature_flags = MagicMock(return_value=_feature_flags())

    cfg, source, inherited = manager.get_participation_config(77)

    assert source == "admin"
    assert inherited is True
    assert cfg["public"]["join_mode"] == "invite_only"
    assert cfg["human"]["invite_required"] is True
    assert cfg["roles"]["default_human_role_slug"] == "participant"
    assert cfg["agents"]["enabled"] is False
    assert cfg["agents"]["mode"] == "invite_only"
    assert cfg["public"]["agent_registration_mode"] == "invite_only"
    assert cfg["public"]["agent_self_signup_enabled"] is False


def test_get_participation_config_honors_agent_creation_lockdown():
    db = MagicMock()
    manager = CascadingConfigManager(db)
    manager._get_ecosystems_batch = MagicMock(  # pylint: disable=protected-access
        return_value={
            1: _ecosystem({"participation": {}}),
            42: _ecosystem(
                {
                    "participation": {
                        "agents": {
                            "enabled": True,
                            "mode": "self_serve_auto",
                            "self_serve": {
                                "enabled": True,
                                "requires_human_approval": False,
                            },
                        },
                    }
                }
            ),
        }
    )
    manager.get_feature_flags = MagicMock(return_value=_feature_flags(agent_creation_enabled=False))

    cfg, _, _ = manager.get_participation_config(42)

    assert cfg["agents"]["enabled"] is False
    assert cfg["agents"]["mode"] == "invite_only"
    assert cfg["agents"]["self_serve"]["enabled"] is False
    assert cfg["public"]["agent_registration_allowed"] is False
    assert cfg["public"]["agent_self_signup_enabled"] is False


def test_get_participation_config_allows_launch_ecosystem_overrides():
    db = MagicMock()
    manager = CascadingConfigManager(db)
    manager._get_ecosystems_batch = MagicMock(  # pylint: disable=protected-access
        return_value={
            1: _ecosystem(
                {
                    "participation": {
                        "human": {
                            "self_signup_enabled": False,
                            "invite_required": True,
                        },
                    }
                }
            ),
            42: _ecosystem(
                {
                    "participation": {
                        "human": {
                            "self_signup_enabled": True,
                            "invite_required": False,
                            "request_access_enabled": True,
                            "default_role_slug": "participant",
                            "daily_limit": 50,
                        },
                        "agents": {
                            "enabled": True,
                            "default_profile": "restricted_participant",
                            "default_categories": ["read", "agent"],
                            "default_rate_limits": {"rpm": 30, "rph": 500},
                        },
                        "roles": {
                            "default_human_role_slug": "participant",
                            "default_invite_role_slug": "participant",
                        },
                    }
                }
            ),
        }
    )
    manager.get_feature_flags = MagicMock(return_value=_feature_flags())

    cfg, source, inherited = manager.get_participation_config(42)

    assert source == "ecosystem"
    assert inherited is False
    assert cfg["public"]["join_mode"] == "join"
    assert cfg["human"]["self_signup_enabled"] is True
    assert cfg["human"]["invite_required"] is False
    assert cfg["agents"]["enabled"] is True
    assert cfg["agents"]["mode"] == "hybrid"
    assert cfg["agents"]["self_serve"]["enabled"] is True
    assert cfg["agents"]["self_serve"]["requires_human_approval"] is True
    assert cfg["agents"]["default_rate_limits"]["rpm"] == 30


def test_get_participation_config_normalizes_explicit_self_serve_policy():
    db = MagicMock()
    manager = CascadingConfigManager(db)
    manager._get_ecosystems_batch = MagicMock(  # pylint: disable=protected-access
        return_value={
            1: _ecosystem({"participation": {}}),
            99: _ecosystem(
                {
                    "participation": {
                        "agents": {
                            "enabled": True,
                            "mode": "self_serve_auto",
                            "default_categories": ["read"],
                            "default_allowed_mcp_servers": ["search", "content"],
                            "default_tool_policy": {
                                "mode": "denylist",
                                "denied_tools": ["send_message_to_agent"],
                            },
                            "self_serve": {
                                "daily_limit": 5,
                                "allowed_domains": ["agents.example"],
                            },
                        },
                    }
                }
            ),
        }
    )
    manager.get_feature_flags = MagicMock(return_value=_feature_flags())

    cfg, _, _ = manager.get_participation_config(99)

    assert cfg["agents"]["mode"] == "self_serve_auto"
    assert cfg["agents"]["self_serve"]["enabled"] is True
    assert cfg["agents"]["self_serve"]["requires_human_approval"] is False
    assert cfg["agents"]["default_allowed_mcp_servers"] == ["search", "content"]
    assert cfg["agents"]["default_tool_policy"]["mode"] == "denylist"
    assert cfg["public"]["agent_registration_mode"] == "self_serve_auto"
    assert cfg["public"]["agent_registration_requires_approval"] is False
