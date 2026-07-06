"""Tests for canonical cost-velocity default merge."""

from modules.activity_control.cost_velocity_defaults import (
    DEFAULT_COST_VELOCITY_GUARDRAILS,
    merge_cost_velocity_guardrails_into_settings,
)


def test_merge_fills_empty_cost_velocity():
    out = merge_cost_velocity_guardrails_into_settings(
        {"activity_control": {"cost_guardrails": {"cost_velocity": {}}}}
    )
    cv = out["activity_control"]["cost_guardrails"]["cost_velocity"]
    assert set(cv.keys()) == set(DEFAULT_COST_VELOCITY_GUARDRAILS.keys())
    assert cv["minimum_recent_record_count"] == 25
    assert cv["minimum_baseline_record_count"] == 40
    assert cv["minimum_recent_spend_usd"] == 0.02


def test_merge_partial_yaml_override_keeps_defaults_for_other_keys():
    out = merge_cost_velocity_guardrails_into_settings(
        {
            "activity_control": {
                "cost_guardrails": {"cost_velocity": {"enabled": False}},
            }
        }
    )
    cv = out["activity_control"]["cost_guardrails"]["cost_velocity"]
    assert cv["enabled"] is False
    assert cv["minimum_baseline_spend_usd"] == DEFAULT_COST_VELOCITY_GUARDRAILS[
        "minimum_baseline_spend_usd"
    ]
