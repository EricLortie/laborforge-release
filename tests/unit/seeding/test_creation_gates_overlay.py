"""Tests for seed-time creation gate overlay."""

from modules.seeding.creation_gates_overlay import apply_to_settings


def test_apply_to_settings_patches_both_gates():
    settings = {
        "feature_flags": {
            "agent_management": {"creation_enabled": False},
            "ecosystem_management": {"creation_enabled": False},
        }
    }
    out = apply_to_settings(
        settings,
        agent_creation=True,
        ecosystem_creation=True,
    )
    assert out["feature_flags"]["agent_management"]["creation_enabled"] is True
    assert out["feature_flags"]["ecosystem_management"]["creation_enabled"] is True


def test_apply_to_settings_partial_patch():
    settings = {
        "feature_flags": {
            "agent_management": {"creation_enabled": False, "max_agents_per_ecosystem": 0},
            "ecosystem_management": {"creation_enabled": False},
        }
    }
    out = apply_to_settings(settings, agent_creation=True)
    assert out["feature_flags"]["agent_management"]["creation_enabled"] is True
    assert out["feature_flags"]["ecosystem_management"]["creation_enabled"] is False
    assert out["feature_flags"]["agent_management"]["max_agents_per_ecosystem"] == 0


def test_apply_to_settings_noop_when_unset():
    settings = {"feature_flags": {"agent_management": {"creation_enabled": False}}}
    out = apply_to_settings(settings)
    assert out == settings
