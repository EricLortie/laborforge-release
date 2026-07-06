"""Surface-fit policy for tools.

Some tools only work when the chat *surface* can satisfy a runtime requirement
they have — most importantly the frontend UI-control bridge. Tools from the
``ui_control`` MCP server return a ``_ui_command`` / ``_requires_frontend_response``
envelope that the FRONTEND must execute and respond to. On surfaces without that
bridge (public discover chat, CLI, API) the round-trip never completes, so the
agent gets the envelope back as a bogus "result" and hallucinates success
("PAGE STATE FETCHED") — observed on the Admin agent, public chat, 2026-07-05.

This module lets the tool loader exclude such tools where they physically can't
work, so *every* model (small local or frontier) is never handed a tool that
can only mislead it on the current surface. It filters at the selection layer
(``graph_factory``), so the runtime tool set, semantic auto-narrow, and any
search/consult all inherit it. Fail-open by design — an error here never blocks
a turn, it just declines to filter.

This is a conservative *denylist*: we only drop bridge tools on surfaces we KNOW
lack a bridge (currently ``audience == "public"``), so authenticated console
surfaces keep them. Add signals here as they become available.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# MCP servers whose tools require a live frontend UI-control bridge to complete
# (they emit ``_ui_command`` / ``_requires_frontend_response``). Extend as new
# bridge servers appear.
FRONTEND_BRIDGE_SERVERS = frozenset({"ui_control"})

# Conversation audiences known to have NO frontend bridge. Conservative: we only
# exclude where we're sure, so authenticated surfaces are unaffected.
_BRIDGELESS_AUDIENCES = frozenset({"public"})


def _tool_server(tool: Any) -> Optional[str]:
    """Best-effort server slug for a loaded tool.

    MCP tool wrappers carry a namespaced ``name`` (``mcp__<server>__<tool>``);
    that's the reliable signal. Falls back to explicit attributes.
    """
    name = getattr(tool, "name", None)
    if name is None and isinstance(tool, dict):
        name = tool.get("name")
    if isinstance(name, str) and name.startswith("mcp__"):
        parts = name.split("__")
        if len(parts) >= 3:
            return parts[1]
    for attr in ("server_slug", "server_name", "server"):
        val = getattr(tool, attr, None)
        if val:
            return str(val)
    return None


def bridge_server_instance_ids(db: Any) -> frozenset:
    """MCP server *instance* ids whose definition is a frontend-bridge server.

    Used to detect bridge tools in the recommendation-pool dict shape (which
    carries ``server_id`` = instance id, but no namespaced name). Best-effort;
    returns an empty set on any error.
    """
    try:
        from modules.models import MCPServerDefinition, MCPServerInstance

        def_rows = (
            db.query(MCPServerDefinition.id)
            .filter(MCPServerDefinition.name.in_(FRONTEND_BRIDGE_SERVERS))
            .all()
        )
        def_ids = [r[0] for r in def_rows]
        if not def_ids:
            return frozenset()
        inst_rows = (
            db.query(MCPServerInstance.id)
            .filter(MCPServerInstance.definition_id.in_(def_ids))
            .all()
        )
        return frozenset(r[0] for r in inst_rows)
    except Exception:
        logger.debug("[SURFACE_FIT] bridge_server_instance_ids failed", exc_info=True)
        return frozenset()


def tool_requires_frontend_bridge(tool: Any, bridge_server_ids: Optional[frozenset] = None) -> bool:
    """True when a tool can only complete via the frontend UI-control bridge.

    Detects via the namespaced name (``mcp__ui_control__…``, the graph runtime
    wrapper shape) or, when ``bridge_server_ids`` is supplied, a dict tool's
    ``server_id`` (the recommendation-pool shape).
    """
    if bridge_server_ids and isinstance(tool, dict):
        sid = tool.get("server_id")
        if sid is not None and sid in bridge_server_ids:
            return True
    return _tool_server(tool) in FRONTEND_BRIDGE_SERVERS


def conversation_context_of(conversation: Any) -> Optional[Dict[str, Any]]:
    """Extract the ``conversation_context`` dict from a Conversation row, or None."""
    if conversation is None:
        return None
    meta = getattr(conversation, "conversation_metadata", None)
    if isinstance(meta, dict):
        cc = meta.get("conversation_context")
        if isinstance(cc, dict):
            return cc
    return None


def surface_provides_frontend_bridge(conversation_context: Optional[Dict[str, Any]]) -> bool:
    """True unless the conversation surface is known to lack the frontend bridge.

    Unknown/missing context ⇒ True (don't over-restrict).
    """
    if not isinstance(conversation_context, dict):
        return True
    audience = str(conversation_context.get("audience") or "").strip().lower()
    return audience not in _BRIDGELESS_AUDIENCES


def filter_tools_for_surface(
    tools: Any,
    conversation_context: Optional[Dict[str, Any]],
    bridge_server_ids: Optional[frozenset] = None,
) -> Tuple[List[Any], List[str]]:
    """Drop frontend-bridge tools when the surface can't provide a bridge.

    Works on both shapes: graph runtime wrappers (namespaced name) and
    recommendation-pool dicts (``server_id`` + ``bridge_server_ids``).
    Returns ``(kept_tools, dropped_names)``. Fail-open: on any error, returns the
    tools unchanged.
    """
    try:
        tool_list = list(tools)
    except Exception:
        return tools, []
    try:
        if surface_provides_frontend_bridge(conversation_context):
            return tool_list, []
        kept: List[Any] = []
        dropped: List[str] = []
        for tool in tool_list:
            if tool_requires_frontend_bridge(tool, bridge_server_ids):
                nm = getattr(tool, "name", None)
                if nm is None and isinstance(tool, dict):
                    nm = tool.get("name")
                dropped.append(str(nm))
            else:
                kept.append(tool)
        return kept, dropped
    except Exception:
        logger.debug("[SURFACE_FIT] filter_tools_for_surface failed; leaving tools unchanged", exc_info=True)
        return tool_list, []
