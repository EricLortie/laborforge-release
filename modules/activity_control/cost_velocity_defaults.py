"""
Canonical defaults for cost-velocity guardrails under activity_control.

Used by:
- yaml_seeder (merge into every ecosystem's settings on seed so DB matches code)
- CascadingConfigManager.get_activity_control_config (fallback before admin row)
- ThresholdMonitorService (evaluation guardrails)

Do not duplicate these numbers in cascading_config or threshold_monitor_service;
import from here.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Optional

DEFAULT_COST_VELOCITY_GUARDRAILS: Dict[str, Any] = {
    "enabled": True,
    "minimum_recent_spend_usd": 0.02,
    "minimum_baseline_spend_usd": 0.05,
    "minimum_recent_record_count": 25,
    "minimum_baseline_record_count": 40,
}


def coerce_cost_velocity_guardrails(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy of raw with stable types for known keys."""
    out = dict(raw)
    if "enabled" in out:
        out["enabled"] = bool(out["enabled"])
    for key in ("minimum_recent_spend_usd", "minimum_baseline_spend_usd"):
        if key in out and out[key] is not None:
            out[key] = max(0.0, float(out[key]))
    for key in ("minimum_recent_record_count", "minimum_baseline_record_count"):
        if key in out and out[key] is not None:
            out[key] = max(0, int(out[key]))
    return out


def default_cost_guardrails_dict() -> Dict[str, Any]:
    """Fragment for activity_control['cost_guardrails'] with fully-populated cost_velocity."""
    return {
        "cost_velocity": coerce_cost_velocity_guardrails(
            dict(DEFAULT_COST_VELOCITY_GUARDRAILS)
        ),
    }


def merge_cost_velocity_guardrails_into_settings(
    settings: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Deep-merge DEFAULT_COST_VELOCITY_GUARDRAILS into settings.activity_control.

    YAML may omit cost_velocity entirely, supply {}, or override individual keys.
    """
    base: Dict[str, Any] = deepcopy(settings) if isinstance(settings, dict) else {}

    ac = base.get("activity_control")
    if not isinstance(ac, dict):
        ac = {}

    cg = ac.get("cost_guardrails")
    if not isinstance(cg, dict):
        cg = {}

    existing = cg.get("cost_velocity")
    if not isinstance(existing, dict):
        existing = {}

    merged = {**DEFAULT_COST_VELOCITY_GUARDRAILS, **existing}
    cg["cost_velocity"] = coerce_cost_velocity_guardrails(merged)
    ac["cost_guardrails"] = cg
    base["activity_control"] = ac
    return base
