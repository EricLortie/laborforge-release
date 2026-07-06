"""Effective-modality resolver (chat UX Phase 3).

Answers "what can this agent actually do right now" by intersecting the agent's
declared capabilities with its actually-runnable tool surface
(``AgentToolResolver``, which already bakes in the MCP environment profile and
required-secret config gates), plus the multi-model deliberation grant and a
voice-config check, optionally narrowed to an active operating mode's capability
policy.

The decision logic itself is the pure ``evaluate_modalities`` in
``modules.agents.modality_registry``; this layer only gathers the (DB-bound)
signals and calls into it. The agent modalities endpoint consumes this, and the
radial composer + conversation-start launchpad read that endpoint so they
surface the same set.

FAIL-SOFT: any gathering error degrades to capability-only gating (a transient
MCP-discovery hiccup never blanks the launcher) and is reported per-modality via
``surface_verified``.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.agents.modality_registry import evaluate_modalities

logger = logging.getLogger(__name__)


def _voice_available(agent: Any) -> bool:
    """Per-agent voice signal: the agent has voice configuration. Voice is also
    gated at runtime by the platform voice profile + model audio caps; this is
    the per-agent half and is refined in a later phase."""
    settings = getattr(agent, "settings", None) or {}
    if not isinstance(settings, dict):
        return False
    return bool(settings.get("voice"))


def _surface_capabilities(db: Session, surface: List[str]) -> Optional[set]:
    """Union of capability tags across the discovered tools named in ``surface``.

    Returns an empty set when the surface is empty, and ``None`` when the lookup
    can't be performed (caller then falls back to declared-only gating).
    """
    names = [s for s in (surface or []) if s]
    if not names:
        return set()
    try:
        from modules.models import MCPDiscoveredTool

        rows = (
            db.query(MCPDiscoveredTool.tool_name, MCPDiscoveredTool.capabilities)
            .filter(MCPDiscoveredTool.tool_name.in_(names))
            .all()
        )
        caps: set = set()
        for _tool_name, tool_caps in rows:
            if isinstance(tool_caps, (list, tuple)):
                caps.update(str(c).strip() for c in tool_caps if str(c or "").strip())
        return caps
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("[MODALITY] surface capability lookup failed: %s", exc)
        return None


def _active_mode_allowed_capabilities(
    db: Session, agent: Any, conversation: Any
) -> Optional[List[str]]:
    """The active operating mode's capability allowlist for this conversation, or
    ``None`` when there is no active mode / no non-empty allowlist."""
    if conversation is None:
        return None
    try:
        meta = getattr(conversation, "conversation_metadata", None) or {}
        slug = meta.get("operating_mode") if isinstance(meta, dict) else None
        if not slug:
            return None

        from sqlalchemy import or_

        from modules.models import OperatingMode

        mode = (
            db.query(OperatingMode)
            .filter(
                OperatingMode.slug == slug,
                or_(
                    OperatingMode.owner_ecosystem_id == getattr(agent, "ecosystem_id", None),
                    OperatingMode.owner_ecosystem_id.is_(None),
                ),
            )
            # Prefer the ecosystem's own override over the cascading system mode.
            .order_by(OperatingMode.owner_ecosystem_id.is_(None).asc())
            .first()
        )
        if mode is None:
            return None
        policy = getattr(mode, "capability_policy", None) or {}
        allowed = policy.get("allowed_capabilities") if isinstance(policy, dict) else None
        if isinstance(allowed, list) and allowed:
            return [str(c).strip() for c in allowed if str(c or "").strip()]
        return None
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("[MODALITY] active mode lookup failed: %s", exc)
        return None


def resolve_agent_modalities(
    db: Session,
    agent: Any,
    *,
    ecosystem_id: Optional[int] = None,
    conversation: Any = None,
) -> List[Dict[str, Any]]:
    """Resolve the modality registry into per-agent availability.

    Gathers the agent's declared capabilities, the capabilities backed by its
    runnable tool surface, the fusion grant, and the voice signal, optionally
    narrowed by the conversation's active operating mode, then delegates the
    decision to the pure ``evaluate_modalities``.
    """
    declared = list(getattr(agent, "capabilities", None) or [])

    # Capabilities actually backed by live tools (the no-dead-tiles gate).
    surface_caps: Optional[set] = None
    try:
        from modules.snapshots.agent_resolvers import AgentToolResolver

        resolved = AgentToolResolver(db).resolve(agent, ecosystem_id=ecosystem_id)
        if not resolved.error:
            surface_caps = _surface_capabilities(db, resolved.surface)
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug(
            "[MODALITY] tool resolution failed for agent %s: %s",
            getattr(agent, "id", "?"),
            exc,
        )

    # Multi-model deliberation grant.
    fusion = False
    try:
        from modules.providers.fusion import agent_has_fusion_grant

        fusion = bool(agent_has_fusion_grant(agent))
    except Exception:  # pragma: no cover - defensive
        fusion = False

    mode_allowed = _active_mode_allowed_capabilities(db, agent, conversation)

    return evaluate_modalities(
        declared=declared,
        surface_caps=surface_caps,
        fusion=fusion,
        manual_flags={"voice": _voice_available(agent)},
        mode_allowed_capabilities=mode_allowed,
    )


__all__ = ["resolve_agent_modalities"]
