"""
Unit tests for Security Configuration

Tests:
- Default configuration
- Sensitivity presets
- Configuration serialization
"""

import pytest
from modules.security.config import (
    SecurityConfig,
    DEFAULT_SECURITY_CONFIG,
    SENSITIVITY_PRESETS,
)


class TestSecurityConfig:
    """Test security configuration."""

    def test_default_config_values(self):
        """Test default configuration has expected values."""
        config = SecurityConfig()

        # Tier 0 defaults
        assert config.tier0_enabled is True
        assert config.tier0_max_message_length == 50000
        assert config.tier0_max_word_repetitions == 50
        assert config.tier0_custom_blocked_patterns == []

        # Tier 1 defaults — off by default; tier 1 classification is opt-in
        # because it requires a configured LLM classifier model. When the
        # operator hasn't picked a model, running tier 1 would either crash
        # or burn provider budget on every chat turn.
        assert config.tier1_enabled is False
        assert config.tier1_model is None
        assert config.tier1_timeout_seconds == 10.0
        assert config.tier1_confidence_threshold == 0.7

        # Tier 2 defaults
        assert config.tier2_enabled is True
        assert config.tier2_include_issue_details is True

        # Tier 3 defaults
        assert config.tier3_enabled is True
        assert config.tier3_check_system_prompt_leak is True
        assert config.tier3_check_manipulation is True

        # Tier 4 defaults
        assert config.tier4_enabled is True
        assert config.tier4_auto_escalate_threshold == 0.8

        # General defaults
        assert config.sensitivity == "normal"

    def test_from_dict_with_defaults(self):
        """Test creating config from empty dict uses defaults."""
        config = SecurityConfig.from_dict({})

        assert config.tier0_enabled is True
        # Tier 1 defaults to off (see test_default_config_values for rationale).
        assert config.tier1_enabled is False
        assert config.sensitivity == "normal"

    def test_from_dict_with_overrides(self):
        """Test creating config with custom values."""
        config = SecurityConfig.from_dict({
            "tier0_enabled": False,
            "tier1_confidence_threshold": 0.9,
            "sensitivity": "high",
        })

        assert config.tier0_enabled is False
        assert config.tier1_confidence_threshold == 0.6  # Overridden by high sensitivity
        assert config.sensitivity == "high"

    def test_sensitivity_presets(self):
        """Test that sensitivity presets work correctly."""
        # Low sensitivity
        low_config = SecurityConfig.from_dict({"sensitivity": "low"})
        assert low_config.tier1_enabled is False

        # High sensitivity
        high_config = SecurityConfig.from_dict({"sensitivity": "high"})
        assert high_config.tier1_confidence_threshold == 0.6
        assert high_config.tier4_escalate_after_n_flags == 2

        # Strict sensitivity
        strict_config = SecurityConfig.from_dict({"sensitivity": "strict"})
        assert strict_config.tier1_confidence_threshold == 0.5
        assert strict_config.tier4_escalate_after_n_flags == 1

    def test_to_dict_roundtrip(self):
        """Test that config can be serialized and deserialized."""
        original = SecurityConfig(
            tier0_enabled=False,
            tier1_model="custom/model",
            sensitivity="high",
        )

        config_dict = original.to_dict()
        restored = SecurityConfig.from_dict(config_dict)

        assert restored.tier0_enabled == original.tier0_enabled
        assert restored.tier1_model == original.tier1_model
        assert restored.sensitivity == original.sensitivity

    def test_sensitivity_preset_contents(self):
        """Test that sensitivity presets have expected keys."""
        assert "low" in SENSITIVITY_PRESETS
        assert "normal" in SENSITIVITY_PRESETS
        assert "high" in SENSITIVITY_PRESETS
        assert "strict" in SENSITIVITY_PRESETS

        # Low should disable Tier 1
        assert SENSITIVITY_PRESETS["low"].get("tier1_enabled") is False

        # High/Strict should have lower thresholds
        assert SENSITIVITY_PRESETS["high"]["tier1_confidence_threshold"] < DEFAULT_SECURITY_CONFIG["tier1_confidence_threshold"]
        assert SENSITIVITY_PRESETS["strict"]["tier1_confidence_threshold"] < SENSITIVITY_PRESETS["high"]["tier1_confidence_threshold"]

    def test_default_config_keys(self):
        """Test that DEFAULT_SECURITY_CONFIG has all expected keys."""
        expected_keys = [
            "tier0_enabled",
            "tier0_max_message_length",
            "tier0_max_word_repetitions",
            "tier1_enabled",
            "tier1_model",
            "tier1_timeout_seconds",
            "tier1_confidence_threshold",
            "tier2_enabled",
            "tier3_enabled",
            "tier4_enabled",
            "sensitivity",
        ]

        for key in expected_keys:
            assert key in DEFAULT_SECURITY_CONFIG, f"Missing key: {key}"
