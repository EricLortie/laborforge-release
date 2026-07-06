"""Awareness audit: does an agent's declared capability surface match what it can
actually *use* right now?

This is the read-only diagnostic behind "why did the agent think it had tools it
didn't have," and the basis for the Phase-5 invariant (no declared capability
without a backing usable tool). It composes the ``EffectiveToolState`` resolver
with the capability tags discovery already attaches to each tool
(``MCPDiscoveredTool.capabilities`` via ``capability_inference``).

A "phantom capability" is one an agent declares (``Agent.capabilities``) that no
*usable* tool actually backs — the structural form of the gap that left Uncertain
Eric believing it could post when no social tool was granted.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Set

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def capability_backed(declared: str, provided: Set[str]) -> bool:
    """Is a declared capability backed by any provided (tool) capability?

    Matching mirrors the job-assignment rules (``category.action`` with wildcards):
      * exact:    ``content.read`` backed by provided ``content.read``
      * declared wildcard/category: ``content.*`` or bare ``content`` backed by
        any provided ``content.<x>``
      * provided wildcard/category backs a more specific declared cap:
        ``content.read`` backed by provided ``content.*`` or ``content``
    """
    d = (declared or "").strip()
    if not d:
        return False
    if d in provided:
        return True
    d_cat = d.split(".", 1)[0]
    # A declared cap is "broad" when it is a wildcard (``content.*``) or a bare
    # category (``content``); such a cap is backed by anything in that category.
    d_is_broad = d.endswith(".*") or "." not in d
    d_broad_cat = d[:-2] if d.endswith(".*") else d
    for raw in provided:
        p = (raw or "").strip()
        if not p:
            continue
        p_cat = p.split(".", 1)[0]
        if d_is_broad and p_cat == d_broad_cat:
            return True
        if (p.endswith(".*") or "." not in p) and p_cat == d_cat:
            return True
    return False


def audit_agent_awareness(
    db: Session,
    *,
    agent: Any,
    conversation: Optional[Any] = None,
) -> Dict[str, Any]:
    """Return the agent's tool-awareness drift report (read-only, no side effects)."""
    from modules.tools.tool_state_resolver import resolve_tool_state

    state = resolve_tool_state(db, agent=agent, conversation=conversation)
    usable_tools = state.filter_usable(state.available_tools)

    provided_caps: Set[str] = set()
    for tool in usable_tools:
        for cap in (tool.get("capabilities") or []):
            if isinstance(cap, str) and cap.strip():
                provided_caps.add(cap.strip())

    declared: Set[str] = {
        c.strip()
        for c in (getattr(agent, "capabilities", None) or [])
        if isinstance(c, str) and c.strip()
    }
    phantom = {c for c in declared if not capability_backed(c, provided_caps)}

    return {
        "agent_id": int(getattr(agent, "id", 0) or 0),
        "fallback_to_all": state.fallback_to_all,
        "granted_count": len(state.granted),
        "available_count": len(state.available),
        "usable_count": len(state.usable),
        "granted_unavailable": sorted(state.granted_unavailable),
        "declared_capabilities": sorted(declared),
        "provided_capabilities": sorted(provided_caps),
        # declared but no usable tool backs them — the phantom set
        "phantom_capabilities": sorted(phantom),
    }


def audit_ecosystem_awareness(db: Session, *, ecosystem_id: int) -> List[Dict[str, Any]]:
    """Audit every agent in an ecosystem; the Phase-0 gap inventory.

    Returns one report per agent. Intended to run against the live stack (it
    needs real grants + discovery), surfacing phantom capabilities and
    granted-but-unavailable tools across the tenant.
    """
    from modules.models import Agent

    reports: List[Dict[str, Any]] = []
    for agent in db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).all():
        try:
            reports.append(audit_agent_awareness(db, agent=agent))
        except Exception as exc:  # noqa: BLE001 — one agent's failure must not abort the sweep
            logger.warning("awareness audit failed for agent %s: %s", getattr(agent, "id", "?"), exc)
            reports.append({"agent_id": getattr(agent, "id", None), "error": str(exc)[:200]})
    return reports
