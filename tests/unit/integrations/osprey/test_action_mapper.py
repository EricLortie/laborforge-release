"""Unit tests for Osprey action mapper."""

from unittest.mock import MagicMock

from modules.integrations.osprey.action_mapper import map_effect, SUPPORTED_EFFECTS


class TestMapEffect:
    def test_label_add(self):
        result = map_effect(
            db=MagicMock(),
            effect_type="label_add",
            target_type="agent",
            target_id="121",
            params={"label": "safe"},
            ecosystem_id=1,
        )
        assert result["action"] == "label_add"
        assert result["label"] == "safe"

    def test_escalate(self):
        result = map_effect(
            db=MagicMock(),
            effect_type="escalate",
            target_type="agent",
            target_id="5",
            params={"reason": "Policy violation"},
            ecosystem_id=2,
        )
        assert result["action"] == "escalate"
        assert result["reason"] == "Policy violation"

    def test_reject(self):
        result = map_effect(
            db=MagicMock(),
            effect_type="reject",
            target_type="tool",
            target_id="browser.navigate",
            params={"message": "Blocked"},
            ecosystem_id=3,
        )
        assert result["action"] == "reject"
        assert result["message"] == "Blocked"

    def test_degrade_entity(self):
        result = map_effect(
            db=MagicMock(),
            effect_type="degrade_entity",
            target_type="agent",
            target_id="10",
            params={"reason": "High error rate"},
            ecosystem_id=4,
        )
        assert result["action"] == "degrade_entity"

    def test_recover_entity(self):
        result = map_effect(
            db=MagicMock(),
            effect_type="recover_entity",
            target_type="ecosystem",
            target_id="5",
            params={},
            ecosystem_id=5,
        )
        assert result["action"] == "recover_entity"

    def test_unsupported_returns_none(self):
        result = map_effect(
            db=MagicMock(),
            effect_type="explode",
            target_type="agent",
            target_id="1",
            params={},
            ecosystem_id=1,
        )
        assert result is None

    def test_all_supported_effects_have_handlers(self):
        for effect_type in SUPPORTED_EFFECTS:
            result = map_effect(
                db=MagicMock(),
                effect_type=effect_type,
                target_type="agent",
                target_id="1",
                params={},
                ecosystem_id=1,
            )
            assert result is not None, f"No handler for {effect_type}"
