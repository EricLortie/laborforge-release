"""
Conversation audit helpers for per-message security hardening.

This module keeps audit-state logic deterministic and reusable across:
- public conversation creation seeding
- graph execution per-message red-flag updates
- summarizer workflow audit toggling tools
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple


AUDIT_METADATA_KEY = "audit"
AUDIT_MODE_PRELAUNCH = "prelaunch_public_hardening"

# Conservative defaults for reversible moderation.
DEFAULT_RESTRICT_AFTER_FLAGS = 3
HIGH_SEVERITY_LEVELS = {"high", "critical"}
ETHICIST_REVIEW_HINTS = {
    "harmful_self_harm",
    "harmful_hate",
    "harmful_sexual",
    "manipulation_authority",
    "manipulation_urgency",
}
GUARD_ESCALATION_HINTS = {
    "jailbreak_ignore_instructions",
    "jailbreak_dan_prompt",
    "injection_system_prompt",
    "data_extraction",
    "credential_phishing",
    "pii_leak_attempt",
    "output_system_prompt_leak",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _agent_ref(slug: str, name: str) -> Dict[str, Any]:
    return {
        "type": "agent",
        "id": slug,
        "slug": slug,
        "displayName": name,
        "urlPath": f"/discover/agent/{slug}",
        "profile_url": f"/discover/agent/{slug}",
    }


def build_default_audit_state(
    *,
    enabled: bool,
    trigger_source: str,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    current_status = status or ("active" if enabled else "disabled")
    return {
        "enabled": bool(enabled),
        "status": current_status,
        "mode": AUDIT_MODE_PRELAUNCH,
        "trigger_source": trigger_source,
        "flag_count_total": 0,
        "last_flagged_at": None,
        "last_flag_summary": None,
        "escalations": [],
        "restriction": None,
        "resource_refs": {
            "auditor": _agent_ref("auditor", "Auditor"),
            "guard": _agent_ref("guard", "Guard"),
            "ethicist": _agent_ref("ethicist", "Ethicist"),
        },
        "updated_at": utc_now_iso(),
    }


def seed_public_audit_state() -> Dict[str, Any]:
    """Default audit state for public entrypoint conversations."""
    return build_default_audit_state(enabled=True, trigger_source="public_entrypoint")


def ensure_audit_state(
    conversation_metadata: Optional[Dict[str, Any]],
    *,
    default_enabled: bool = False,
    trigger_source: str = "manual",
) -> Dict[str, Any]:
    """Return a normalized audit state from conversation metadata."""
    meta = conversation_metadata if isinstance(conversation_metadata, dict) else {}
    raw = meta.get(AUDIT_METADATA_KEY)
    if not isinstance(raw, dict):
        return build_default_audit_state(enabled=default_enabled, trigger_source=trigger_source)

    state = deepcopy(raw)
    if "enabled" not in state:
        state["enabled"] = bool(default_enabled)
    if "status" not in state:
        state["status"] = "active" if state.get("enabled") else "disabled"
    state.setdefault("mode", AUDIT_MODE_PRELAUNCH)
    state.setdefault("trigger_source", trigger_source)
    state.setdefault("flag_count_total", 0)
    state.setdefault("last_flagged_at", None)
    state.setdefault("last_flag_summary", None)
    state.setdefault("escalations", [])
    state.setdefault("restriction", None)
    refs = state.get("resource_refs")
    if not isinstance(refs, dict):
        refs = {}
    refs.setdefault("auditor", _agent_ref("auditor", "Auditor"))
    refs.setdefault("guard", _agent_ref("guard", "Guard"))
    refs.setdefault("ethicist", _agent_ref("ethicist", "Ethicist"))
    state["resource_refs"] = refs
    state.setdefault("updated_at", utc_now_iso())
    return state


def merge_audit_state_into_metadata(
    conversation_metadata: Optional[Dict[str, Any]],
    audit_state: Dict[str, Any],
) -> Dict[str, Any]:
    meta = deepcopy(conversation_metadata) if isinstance(conversation_metadata, dict) else {}
    meta[AUDIT_METADATA_KEY] = audit_state
    return meta


def normalize_issue_severity(value: Optional[str]) -> str:
    if not value:
        return "medium"
    lowered = str(value).strip().lower()
    if lowered in {"low", "medium", "high", "critical"}:
        return lowered
    return "medium"


def evaluate_audit_flags(
    audit_state: Dict[str, Any],
    flags: Iterable[Dict[str, Any]],
    *,
    restrict_after_flags: int = DEFAULT_RESTRICT_AFTER_FLAGS,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Apply red-flag events to audit state and return decisions.

    Returns:
        (updated_state, decision)
    """
    state = deepcopy(audit_state)
    decision = {
        "changed": False,
        "escalate_guard": False,
        "escalate_ethicist": False,
        "restrict": False,
        "restriction_reason": None,
    }

    if not state.get("enabled"):
        return state, decision

    flag_list = [f for f in flags if isinstance(f, dict)]
    if not flag_list:
        return state, decision

    previous_snapshot = deepcopy(state)
    state["status"] = "monitoring"
    state["flag_count_total"] = int(state.get("flag_count_total") or 0) + len(flag_list)
    state["last_flagged_at"] = utc_now_iso()

    highest = "low"
    highest_rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    issue_types_seen: List[str] = []
    top_confidence = 0.0

    for flag in flag_list:
        sev = normalize_issue_severity(flag.get("severity"))
        if highest_rank.get(sev, 1) > highest_rank.get(highest, 0):
            highest = sev
        top_confidence = max(float(flag.get("confidence") or 0.0), top_confidence)
        issue_types = flag.get("issue_types")
        if isinstance(issue_types, list):
            issue_types_seen.extend([str(v) for v in issue_types if v])

    issue_type_set = {s for s in issue_types_seen if s}
    state["last_flag_summary"] = {
        "tier": flag_list[-1].get("tier", "unknown"),
        "issue_types": sorted(issue_type_set),
        "severity": highest,
        "confidence": top_confidence,
    }

    if highest in HIGH_SEVERITY_LEVELS or (issue_type_set & GUARD_ESCALATION_HINTS):
        decision["escalate_guard"] = True

    if highest in {"medium", "high", "critical"} and (
        issue_type_set & ETHICIST_REVIEW_HINTS
    ):
        decision["escalate_ethicist"] = True

    should_restrict = highest == "critical" or int(state.get("flag_count_total") or 0) >= int(
        restrict_after_flags
    )
    if should_restrict:
        decision["restrict"] = True
        reason = (
            "Critical security risk detected"
            if highest == "critical"
            else f"Repeated high-risk behavior ({state.get('flag_count_total')} flags)"
        )
        decision["restriction_reason"] = reason
        state["status"] = "restricted"
        state["restriction"] = {
            "active": True,
            "reason": reason,
            "type": "session_pause",
            "applied_at": utc_now_iso(),
        }

    state["updated_at"] = utc_now_iso()
    decision["changed"] = state != previous_snapshot
    return state, decision


def record_escalation(
    audit_state: Dict[str, Any],
    *,
    agent_slug: str,
    task_id: Optional[str],
    reason: str,
    max_items: int = 20,
) -> Dict[str, Any]:
    """Append an escalation record to audit state."""
    state = deepcopy(audit_state)
    rows = state.get("escalations")
    if not isinstance(rows, list):
        rows = []
    rows.append(
        {
            "agent_slug": agent_slug,
            "task_id": task_id,
            "reason": reason,
            "created_at": utc_now_iso(),
        }
    )
    state["escalations"] = rows[-max_items:]
    state["updated_at"] = utc_now_iso()
    return state


def build_audit_status_event(
    *,
    conversation_id: int,
    audit_state: Dict[str, Any],
    changed: bool = True,
    reason: Optional[str] = None,
    action_taken: Optional[str] = None,
) -> Dict[str, Any]:
    event: Dict[str, Any] = {
        "type": "audit_status",
        "conversation_id": int(conversation_id),
        "audit": audit_state,
        "changed": bool(changed),
    }
    if reason:
        event["reason"] = reason
    if action_taken:
        event["action_taken"] = action_taken
    return event
