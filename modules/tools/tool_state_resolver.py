"""Single source of truth for an agent's *effective tool state*.

Background: "what tools does this agent have" was computed in at least five
places that drifted apart — the granted allowlist (``compute_effective_tool_policy``),
the server-accessible set (``tool_discovery.get_tools_for_agent``), the per-turn
semantically-selected ~14, the prompt's capability section, and the static
``Agent.capabilities`` field. Awareness surfaces (prompt, toolbox) read from the
wrong ones, so agents believed they held tools they couldn't call.

This module consolidates the durable layers into one view that the prompt, the
toolbox meta-tools, the tool-calling surface, and the availability loop-in all
read from instead of each recomputing a different slice.

Layers (sets of *base* tool names):
  granted    — the agent's allowlist (``compute_effective_tool_policy``)
  available  — server-accessible + healthy + configured + circuit-closed
               (``tool_discovery.get_tools_for_agent`` + circuit filter)
  usable     — what the agent can actually call right now:
                 * ``available``            when the allowlist grants fallback_to_all
                 * ``granted & available``  otherwise
  granted_unavailable — granted but not available right now (server down,
               unconfigured, or circuit open). Today these vanish silently; this
               set is what lets a consumer say "you have X but it's down" instead.

Names are normalised to base names so the policy allowlist (base names) and
discovered tools (occasionally namespaced) compare correctly.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def tool_base_name(name: Any) -> str:
    """Normalise a tool name to its base identifier.

    MCP tools are sometimes surfaced namespaced (``server::tool`` or
    ``server.tool``); the policy allowlist and the runtime registry both use
    bare base names. We strip a single namespace prefix so the two sides
    compare. Tool names are snake_case identifiers, so this is a no-op for the
    common (already-bare) case.
    """
    if not isinstance(name, str):
        return ""
    n = name.strip()
    if not n:
        return ""
    if "::" in n:
        n = n.rsplit("::", 1)[-1]
    elif "." in n:
        n = n.rsplit(".", 1)[-1]
    return n.strip()


@dataclass
class EffectiveToolState:
    """A faithful, availability-aware view of an agent's tool surface for a turn."""

    granted: Set[str]
    available: Set[str]
    fallback_to_all: bool
    available_tools: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def usable(self) -> Set[str]:
        """Tools the agent can actually call right now."""
        if self.fallback_to_all:
            return set(self.available)
        return self.granted & self.available

    @property
    def granted_unavailable(self) -> Set[str]:
        """Granted to the agent but not available right now (down / unconfigured / circuit-open)."""
        if self.fallback_to_all:
            return set()
        return self.granted - self.available

    def is_granted(self, name: Any) -> bool:
        return self.fallback_to_all or tool_base_name(name) in self.granted

    def is_available(self, name: Any) -> bool:
        return tool_base_name(name) in self.available

    def is_usable(self, name: Any) -> bool:
        base = tool_base_name(name)
        if not base:
            return False
        if base not in self.available:
            return False
        return self.fallback_to_all or base in self.granted

    def filter_usable(self, tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Keep only the tool dicts (``{"name": ...}``) the agent can actually call."""
        return [t for t in tools if isinstance(t, dict) and self.is_usable(t.get("name"))]


def _effective_ecosystem_id(agent: Any, conversation: Optional[Any]) -> int:
    """Match ``compute_effective_tool_policy``: conversation ecosystem wins, else agent home."""
    if conversation is not None and getattr(conversation, "ecosystem_id", None):
        return int(conversation.ecosystem_id)
    return int(agent.ecosystem_id)


def _discover_available_tools(db: Session, *, agent: Any, conversation: Optional[Any]) -> List[Dict[str, Any]]:
    """The server-accessible + healthy + configured + circuit-closed tool set.

    This mirrors exactly what the runtime surfaces (``get_tools_for_agent`` +
    the tool circuit filter), so ``available`` reflects real availability rather
    than a parallel guess.
    """
    from modules.mcp.tool_discovery import get_tool_discovery_service

    eco_id = _effective_ecosystem_id(agent, conversation)
    discovery = get_tool_discovery_service()
    tools = discovery.get_tools_for_agent(agent_id=int(agent.id), ecosystem_id=eco_id) or []
    try:
        from modules.mcp.tool_circuit_breaker import ToolCircuitBreakerService

        tools, _filtered = ToolCircuitBreakerService(db).filter_available_tools(tools, ecosystem_id=eco_id)
    except Exception as exc:  # noqa: BLE001 — availability resolution must never break a turn
        logger.warning("tool_state_resolver: circuit filter failed for agent %s: %s", getattr(agent, "id", "?"), exc)
    return tools


def resolve_tool_state(
    db: Session,
    *,
    agent: Any,
    conversation: Optional[Any] = None,
    available_tools: Optional[List[Dict[str, Any]]] = None,
) -> EffectiveToolState:
    """Resolve the agent's layered effective tool state.

    ``available_tools`` may be passed in when the caller already computed the
    accessible set (e.g. the toolbox), to avoid a second discovery query.
    """
    from modules.tools.effective_tool_policy import compute_effective_tool_policy

    granted_list, fallback_to_all = compute_effective_tool_policy(db, agent=agent, conversation=conversation)
    granted = {tool_base_name(t) for t in (granted_list or []) if isinstance(t, str) and t.strip()}
    granted.discard("")

    if available_tools is None:
        available_tools = _discover_available_tools(db, agent=agent, conversation=conversation)

    available = {tool_base_name(t.get("name")) for t in available_tools if isinstance(t, dict) and t.get("name")}
    available.discard("")

    return EffectiveToolState(
        granted=granted,
        available=available,
        fallback_to_all=bool(fallback_to_all),
        available_tools=list(available_tools or []),
    )
