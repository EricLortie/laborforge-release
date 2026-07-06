"""Unit tests for CascadingConfigManager.get_osprey_config."""

from unittest.mock import MagicMock

from modules.cascading_config import CascadingConfigManager


def _ecosystem(settings):
    eco = MagicMock()
    eco.settings = settings
    return eco


def test_get_osprey_config_ecosystem_override():
    db = MagicMock()
    manager = CascadingConfigManager(db)
    manager._get_ecosystems_batch = MagicMock(  # pylint: disable=protected-access
        return_value={
            1: _ecosystem({"osprey": {"enabled": True, "mode": "observe"}}),
            42: _ecosystem({"osprey": {"mode": "enforce_selected", "inline_action_types": ["tool.call.high"]}}),
        }
    )

    cfg, source, inherited = manager.get_osprey_config(42)
    assert source == "ecosystem"
    assert inherited is False
    assert cfg["enabled"] is True
    assert cfg["mode"] == "enforce_selected"
    assert "tool.call.high" in cfg["inline_action_types"]


def test_get_osprey_config_admin_inherited():
    db = MagicMock()
    manager = CascadingConfigManager(db)
    manager._get_ecosystems_batch = MagicMock(  # pylint: disable=protected-access
        return_value={
            1: _ecosystem({"osprey": {"enabled": True, "mode": "observe"}}),
            77: _ecosystem({}),
        }
    )

    cfg, source, inherited = manager.get_osprey_config(77)
    assert source == "admin"
    assert inherited is True
    assert cfg["enabled"] is True
    assert cfg["mode"] == "observe"

