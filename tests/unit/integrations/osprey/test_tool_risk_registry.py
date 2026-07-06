"""Unit tests for Osprey tool risk registry."""

from unittest.mock import MagicMock, patch

from modules.integrations.osprey.tool_risk_registry import (
    classify_tool_for_osprey,
    to_action_classification,
)


def _make_db(profile=None):
    db = MagicMock()
    query = db.query.return_value
    query.filter.return_value.order_by.return_value.first.return_value = profile
    return db


def test_action_type_conversion():
    risk = MagicMock()
    risk.risk_level = "high"
    assert to_action_classification(risk) == "tool.call.high"


def test_classify_from_ecosystem_override():
    db = _make_db()
    cfg = {
        "tool_risk_defaults": {"default_risk_level": "low", "default_side_effecting": False},
        "tool_risk_overrides": {
            "send_email": {"risk_level": "critical", "side_effecting": True},
        },
    }
    with patch("modules.integrations.osprey.tool_risk_registry.CascadingConfigManager") as manager_cls:
        manager = manager_cls.return_value
        manager.get_osprey_config.return_value = (cfg, "ecosystem", False)
        result = classify_tool_for_osprey(db, 1, "send_email")
    assert result.risk_level == "critical"
    assert result.is_side_effecting is True
    assert result.source == "ecosystem_override"


def test_classify_from_name_heuristic_when_no_override():
    db = _make_db(profile=None)
    cfg = {
        "tool_risk_defaults": {"default_risk_level": "low", "default_side_effecting": False},
        "tool_risk_overrides": {},
    }
    with patch("modules.integrations.osprey.tool_risk_registry.CascadingConfigManager") as manager_cls:
        manager = manager_cls.return_value
        manager.get_osprey_config.return_value = (cfg, "admin", True)
        result = classify_tool_for_osprey(db, 1, "create_agent_task")
    assert result.risk_level in {"high", "critical"}
    assert result.is_side_effecting is True

