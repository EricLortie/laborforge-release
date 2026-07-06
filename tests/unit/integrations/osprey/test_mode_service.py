"""Unit tests for Osprey mode resolution."""

from unittest.mock import MagicMock, patch

from modules.integrations.osprey.mode_service import ModeService, ResolvedMode


class TestResolvedMode:
    def test_disabled_when_not_enabled(self):
        m = ResolvedMode(mode="observe", enabled=False, fail_open=True, inline_action_types=[], source="test")
        assert m.is_disabled is True
        assert m.is_observing is True

    def test_observe_mode(self):
        m = ResolvedMode(mode="observe", enabled=True, fail_open=True, inline_action_types=[], source="test")
        assert m.is_observing is True
        assert m.is_enforcing is False

    def test_enforce_selected(self):
        m = ResolvedMode(
            mode="enforce_selected", enabled=True, fail_open=True,
            inline_action_types=["tool.call.completed"], source="test",
        )
        assert m.is_enforcing is True
        assert m.should_enforce_action("tool.call.completed") is True
        assert m.should_enforce_action("conversation.turn.started") is False

    def test_enforce_full(self):
        m = ResolvedMode(mode="enforce_full", enabled=True, fail_open=False, inline_action_types=[], source="test")
        assert m.should_enforce_action("anything") is True


class TestModeService:
    def test_resolves_from_config(self):
        config = MagicMock()
        config.mode = "enforce_selected"
        config.enabled = True
        config.fail_open = False
        config.inline_action_types = ["tool.call.completed"]

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = config

        svc = ModeService(db)
        resolved = svc.resolve(ecosystem_id=42)

        assert resolved.mode == "enforce_selected"
        assert resolved.source == "ecosystem_config"

    def test_falls_back_to_cascading_config(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        svc = ModeService(db)
        with patch("modules.cascading_config.CascadingConfigManager") as manager_cls:
            manager = manager_cls.return_value
            manager.get_osprey_config.return_value = (
                {
                    "enabled": True,
                    "mode": "observe",
                    "fail_open": True,
                    "inline_action_types": ["tool.call.high"],
                },
                "admin",
                True,
            )
            resolved = svc.resolve(ecosystem_id=42)

        assert resolved.mode == "observe"
        assert resolved.source == "cascading_admin"
