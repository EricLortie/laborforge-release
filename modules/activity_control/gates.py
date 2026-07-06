"""
Agential Activity Control Gates

Centralized policy for determining whether a given activity should be allowed.

Design goals:
- Prevent unwanted behavior and external spend by gating the actual execution paths.
- Reuse existing persisted flags:
  - Ecosystem.is_active
  - Agent.enabled
  - Conversation.execution_paused
- Add a minimal, future-safe cascading setting stored in ecosystems.settings:
  - ecosystems.settings.activity_control (admin ecosystem=system default)

This module intentionally does NOT add new tables. It computes an effective
decision by cascading:
  system (ecosystem_id=1 settings) -> ecosystem -> agent -> conversation
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Literal

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Agent, Conversation, Ecosystem

# Thresholds whose degradation pause uses background-only blocking (interactive chat stays on).
# Must stay aligned with degradation_action_service._build_degradation_activity_control /
# _BACKGROUND_ACTIVITY_BLOCK for these keys.
_DEGRADATION_THRESHOLDS_KEEP_INTERACTIVE_CHAT: frozenset = frozenset(
    {
        "ecosystem.task_failure_rate",
        "ecosystem.cost_velocity_anomaly",
        "ecosystem.budget_utilization",
    }
)

ActivityCategory = Literal[
    "interactive_chat",
    "autonomous_tasks",
    "agent_to_agent",
    "inbound_email",
    "mcp_tool_calls",
    "curator_artifacts",
]

ActivityScope = Literal["system", "ecosystem", "agent", "conversation", "allowed"]


@dataclass(frozen=True)
class ActivityDecision:
    allowed: bool
    category: ActivityCategory
    scope: ActivityScope
    reason: str
    effective_mode: Literal["active", "paused"]
    block: Dict[str, bool]


_DEFAULT_BLOCK: Dict[str, bool] = {
    "interactive_chat": True,
    "autonomous_tasks": True,
    "agent_to_agent": True,
    "inbound_email": True,
    "mcp_tool_calls": True,
    "curator_artifacts": True,
}


def _normalize_activity_control(raw: Any) -> Dict[str, Any]:
    """
    Normalize ecosystems.settings.activity_control into a stable dict.

    Expected shape (best-effort):
      {
        "mode": "active" | "paused",
        "reason": "...",
        "block": { "<category>": bool, ... },
        "source": "...",
        "threshold_key": "...",
      }
    """
    if not isinstance(raw, dict):
        return {"mode": "active", "reason": "", "block": {}, "source": "", "threshold_key": ""}

    mode = (raw.get("mode") or "active")
    mode = str(mode).strip().lower()
    if mode not in ("active", "paused"):
        mode = "active"

    reason = raw.get("reason")
    reason = str(reason).strip() if isinstance(reason, str) else ""

    block = raw.get("block")
    if not isinstance(block, dict):
        block = {}
    # Coerce values to bool where possible
    normalized_block: Dict[str, bool] = {}
    for k, v in block.items():
        if not isinstance(k, str):
            continue
        key = k.strip()
        if not key:
            continue
        normalized_block[key] = bool(v)

    src_raw = raw.get("source")
    source = str(src_raw).strip() if isinstance(src_raw, str) else ""

    tk_raw = raw.get("threshold_key")
    threshold_key = str(tk_raw).strip() if isinstance(tk_raw, str) else ""

    return {
        "mode": mode,
        "reason": reason,
        "block": normalized_block,
        "source": source,
        "threshold_key": threshold_key,
    }


def _paused_mode_blocks_category(cfg: Dict[str, Any], category: ActivityCategory) -> bool:
    """
    Whether a paused activity_control payload blocks this category.

    For degradation-driven "background-only" thresholds, interactive_chat must remain
    allowed even if the block map was omitted, partially written, or overly conservative,
    since scheduled-task health does not imply disabling human-facing chat when providers work.
    """
    block = cfg.get("block") or {}
    if not isinstance(block, dict):
        block = {}

    src = cfg.get("source") or ""
    source = str(src).strip() if isinstance(src, str) else ""

    tk = cfg.get("threshold_key") or ""
    threshold_key = str(tk).strip() if isinstance(tk, str) else ""

    if category == "interactive_chat" and source == "degradation":
        if threshold_key in _DEGRADATION_THRESHOLDS_KEEP_INTERACTIVE_CHAT:
            return False

    # Legacy payloads: degradation reason text without persisted threshold_key/source.
    if (
        category == "interactive_chat"
        and source in ("degradation", "")
        and not threshold_key
    ):
        rs = str(cfg.get("reason") or "").lower()
        if "scheduled tasks that fail" in rs:
            return False
        if "cost velocity" in rs and "anomal" in rs:
            return False

    if not block:
        return True

    default_per_category = True
    raw_val = block.get(category, default_per_category)
    return bool(raw_val)


def _read_ecosystem_activity_control(ecosystem: Optional[Ecosystem]) -> Dict[str, Any]:
    settings = getattr(ecosystem, "settings", None)
    if not isinstance(settings, dict):
        settings = {}
    return _normalize_activity_control(settings.get("activity_control"))


def check_activity_allowed(
    db: Session,
    *,
    ecosystem_id: int,
    category: ActivityCategory,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
) -> ActivityDecision:
    """
    Compute effective activity decision for a category in a tenant context.
    """
    eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not eco:
        return ActivityDecision(
            allowed=False,
            category=category,
            scope="ecosystem",
            reason=f"Ecosystem {ecosystem_id} not found",
            effective_mode="paused",
            block=dict(_DEFAULT_BLOCK),
        )

    # Ecosystem hard kill switch
    if getattr(eco, "is_active", True) is False:
        return ActivityDecision(
            allowed=False,
            category=category,
            scope="ecosystem",
            reason="Ecosystem is inactive",
            effective_mode="paused",
            block=dict(_DEFAULT_BLOCK),
        )

    # Activity-readiness gate: a provisioning tenant (seeded/created but not yet
    # content-vectorized + agents onboarded) blocks ambient autonomous categories
    # while leaving interactive_chat available. Distinct from is_active above
    # (which is the degradation/kill axis). See
    # docs/architecture/ACTIVITY_READINESS_GATE.md.
    if category != "interactive_chat":
        from modules.services.activity_readiness import is_ecosystem_provisioning

        if is_ecosystem_provisioning(db, ecosystem_id):
            return ActivityDecision(
                allowed=False,
                category=category,
                scope="ecosystem",
                reason="Ecosystem is provisioning (not yet activity-ready)",
                effective_mode="paused",
                block={k: (k != "interactive_chat") for k in _DEFAULT_BLOCK},
            )

    # System (admin ecosystem) policy
    sys_eco = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    sys_cfg = _read_ecosystem_activity_control(sys_eco)
    if sys_cfg.get("mode") == "paused":
        block = sys_cfg.get("block") or {}
        should_block = _paused_mode_blocks_category(sys_cfg, category)
        if should_block:
            reason = sys_cfg.get("reason") or "System activity is paused"
            return ActivityDecision(
                allowed=False,
                category=category,
                scope="system",
                reason=reason,
                effective_mode="paused",
                block={**dict(_DEFAULT_BLOCK), **block} if not block else dict(block),
            )

    # Ecosystem policy override
    eco_cfg = _read_ecosystem_activity_control(eco)
    if eco_cfg.get("mode") == "paused":
        block = eco_cfg.get("block") or {}
        should_block = _paused_mode_blocks_category(eco_cfg, category)
        if should_block:
            reason = eco_cfg.get("reason") or "Ecosystem activity is paused"
            return ActivityDecision(
                allowed=False,
                category=category,
                scope="ecosystem",
                reason=reason,
                effective_mode="paused",
                block={**dict(_DEFAULT_BLOCK), **block} if not block else dict(block),
            )

    # Agent hard kill switch
    if agent_id is not None:
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if agent and getattr(agent, "enabled", True) is False:
            return ActivityDecision(
                allowed=False,
                category=category,
                scope="agent",
                reason="Agent is disabled",
                effective_mode="paused",
                block=dict(_DEFAULT_BLOCK),
            )

    # Conversation pause (execution)
    if conversation_id is not None:
        conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if conv and getattr(conv, "execution_paused", False) is True:
            # Cost-safety: if conversation execution is paused, block ALL categories, including interactive chat.
            reason = getattr(conv, "execution_paused_reason", None) or "Conversation execution is paused"
            return ActivityDecision(
                allowed=False,
                category=category,
                scope="conversation",
                reason=str(reason),
                effective_mode="paused",
                block=dict(_DEFAULT_BLOCK),
            )

    return ActivityDecision(
        allowed=True,
        category=category,
        scope="allowed",
        reason="allowed",
        effective_mode="active",
        block={},
    )


def require_activity_allowed(
    db: Session,
    *,
    ecosystem_id: int,
    category: ActivityCategory,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    status_code_on_block: int = status.HTTP_423_LOCKED,
) -> ActivityDecision:
    """
    Raise an HTTPException when activity is blocked (for API flows).
    """
    decision = check_activity_allowed(
        db,
        ecosystem_id=ecosystem_id,
        category=category,
        agent_id=agent_id,
        conversation_id=conversation_id,
    )
    if not decision.allowed:
        raise HTTPException(
            status_code=status_code_on_block,
            detail={
                "error": "activity_blocked",
                "category": decision.category,
                "scope": decision.scope,
                "reason": decision.reason,
            },
        )
    return decision


