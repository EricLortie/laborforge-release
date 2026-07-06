"""
Tool risk classification for Osprey inline policy checks.

Classifies tool calls into:
- risk_level: low | medium | high | critical
- is_side_effecting: bool

Resolution order:
1. Ecosystem Osprey config override (settings.osprey.tool_risk_overrides).
2. Admin ecosystem Osprey defaults via cascading config manager.
3. Heuristics from ToolProfile category / tool naming.
4. Hardcoded safe defaults (low, non-side-effecting).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict

from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.models import ToolProfile


@dataclass(frozen=True)
class ToolRiskClassification:
    risk_level: str
    is_side_effecting: bool
    source: str


_VALID_RISK_LEVELS = {"low", "medium", "high", "critical"}


def classify_tool_for_osprey(db: Session, ecosystem_id: int, tool_name: str) -> ToolRiskClassification:
    normalized = (tool_name or "").strip()
    if not normalized:
        return ToolRiskClassification(risk_level="low", is_side_effecting=False, source="default")

    mgr = CascadingConfigManager(db)
    osprey_cfg, _, _ = mgr.get_osprey_config(ecosystem_id)

    overrides = (osprey_cfg.get("tool_risk_overrides") or {}) if isinstance(osprey_cfg, dict) else {}
    defaults = (osprey_cfg.get("tool_risk_defaults") or {}) if isinstance(osprey_cfg, dict) else {}

    override = overrides.get(normalized) or overrides.get(normalized.lower())
    if isinstance(override, dict):
        risk = str(override.get("risk_level", defaults.get("default_risk_level", "low"))).lower()
        if risk not in _VALID_RISK_LEVELS:
            risk = "low"
        side_effecting = bool(override.get("side_effecting", defaults.get("default_side_effecting", False)))
        return ToolRiskClassification(risk_level=risk, is_side_effecting=side_effecting, source="ecosystem_override")

    profile = (
        db.query(ToolProfile)
        .filter(ToolProfile.tool_name == normalized)
        .order_by(ToolProfile.ecosystem_id.desc().nullslast())
        .first()
    )
    if profile and profile.category:
        return _classify_from_category(profile.category)

    return _classify_from_name(normalized, defaults)


def to_action_classification(tool_risk: ToolRiskClassification) -> str:
    """
    Convert risk classification into Osprey action class.

    Example: risk=high -> "tool.call.high"
    """
    return f"tool.call.{tool_risk.risk_level}"


def _classify_from_category(category: str) -> ToolRiskClassification:
    c = category.lower()
    if c in {"admin", "security", "infrastructure"}:
        return ToolRiskClassification(risk_level="critical", is_side_effecting=True, source="tool_profile")
    if c in {"communication", "workflow", "external"}:
        return ToolRiskClassification(risk_level="high", is_side_effecting=True, source="tool_profile")
    if c in {"content", "social"}:
        return ToolRiskClassification(risk_level="medium", is_side_effecting=True, source="tool_profile")
    return ToolRiskClassification(risk_level="low", is_side_effecting=False, source="tool_profile")


def _classify_from_name(tool_name: str, defaults: Dict[str, Any]) -> ToolRiskClassification:
    name = tool_name.lower()
    if any(k in name for k in ("delete", "deactivate", "disable", "execute_code", "send_email", "provision")):
        return ToolRiskClassification(risk_level="critical", is_side_effecting=True, source="heuristic")
    if any(k in name for k in ("create", "update", "submit", "browser_fill", "browser_type", "write")):
        return ToolRiskClassification(risk_level="high", is_side_effecting=True, source="heuristic")
    if any(k in name for k in ("search", "read", "list", "get", "fetch", "query")):
        return ToolRiskClassification(risk_level="low", is_side_effecting=False, source="heuristic")

    risk = str(defaults.get("default_risk_level", "low")).lower()
    if risk not in _VALID_RISK_LEVELS:
        risk = "low"
    side_effecting = bool(defaults.get("default_side_effecting", False))
    return ToolRiskClassification(risk_level=risk, is_side_effecting=side_effecting, source="default")

