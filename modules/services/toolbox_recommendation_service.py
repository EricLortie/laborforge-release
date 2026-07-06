"""
Deterministic tool recommendations for the Toolbox platform feature.

The service is intentionally grant-scoped: it only ranks tools the target agent
is actually granted (via job/ecosystem/agent policy) AND can execute (healthy,
configured, circuit-closed) in the requested ecosystem. It never recommends a
tool the agent can merely see on an accessible server but isn't granted to use.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from modules.mcp.tool_circuit_breaker import ToolCircuitBreakerService
from modules.mcp.tool_discovery import get_tool_discovery_service
from modules.models import MCPServerInstance
from modules.services.tool_embedding_service import ToolEmbeddingService
from modules.tools.tool_cache import ToolCache

logger = logging.getLogger(__name__)


MAX_TOOLBOX_RECOMMENDATIONS = 20
DEFAULT_TOOLBOX_RECOMMENDATIONS = 8


@dataclass(frozen=True)
class _RankedTool:
    tool: Dict[str, Any]
    similarity: float
    source: str


class ToolboxRecommendationService:
    """Recommend tools for an agent's task without expanding the runtime tool surface."""

    def __init__(self, db: Session):
        self.db = db

    async def recommend_tools(
        self,
        *,
        agent_id: int,
        ecosystem_id: int,
        query: str,
        conversation_id: Optional[int] = None,
        category: Optional[str] = None,
        limit: int = DEFAULT_TOOLBOX_RECOMMENDATIONS,
    ) -> Dict[str, Any]:
        """Return ranked tool recommendations for the agent's available tool surface."""
        query = (query or "").strip()
        if not query:
            return {
                "success": False,
                "error": "query is required",
                "recommendations": [],
            }

        limit = max(1, min(int(limit or DEFAULT_TOOLBOX_RECOMMENDATIONS), MAX_TOOLBOX_RECOMMENDATIONS))
        category = (category or "").strip() or None

        available_tools = self._get_available_tools(agent_id=agent_id, ecosystem_id=ecosystem_id)
        # Scope to the agent's GRANTED allowlist, not merely what's server-accessible.
        # get_tools_for_agent returns everything the agent could discover in the
        # ecosystem; compute_effective_tool_policy is the narrower set actually
        # granted via jobs/policy. Recommending from the former is how an agent got
        # told it held send_agent_message when its ecosystem hadn't enabled social.
        available_tools, granted_but_unavailable = self._scope_to_granted(
            available_tools,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            conversation_id=conversation_id,
        )

        # Surface-fit: don't RECOMMEND frontend-bridge tools (ui_control) the
        # current surface can't run — search otherwise hands the agent a tool it
        # can't call (the runtime set already excludes them; see graph_factory).
        # Filtering before the toolset hash keeps the recommendation cache
        # surface-correct. Fail-open.
        try:
            from modules.mcp.tool_surface_policy import (
                bridge_server_instance_ids,
                conversation_context_of,
                filter_tools_for_surface,
                surface_provides_frontend_bridge,
            )

            conv_ctx = None
            if conversation_id is not None:
                from modules.models import Conversation

                conv = self.db.query(Conversation).filter(Conversation.id == conversation_id).first()
                conv_ctx = conversation_context_of(conv)
            if not surface_provides_frontend_bridge(conv_ctx):
                available_tools, _dropped_bridge = filter_tools_for_surface(
                    available_tools, conv_ctx, bridge_server_instance_ids(self.db)
                )
                if _dropped_bridge:
                    logger.info(
                        "[SURFACE_FIT] Toolbox excluded %d bridge tool(s) on a bridgeless surface: %s",
                        len(_dropped_bridge), _dropped_bridge,
                    )
        except Exception:
            logger.debug("[SURFACE_FIT] toolbox surface filter skipped", exc_info=True)

        toolset_hash = self._toolset_hash(available_tools)
        query_hash = self._query_hash(query)

        cached = ToolCache.get_toolbox_recommendations(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            query_hash=query_hash,
            category=category,
            limit=limit,
            toolset_hash=toolset_hash,
        )
        if cached is not None:
            cached["cache_hit"] = True
            return cached

        ranked = await self._rank_tools(
            available_tools=available_tools,
            ecosystem_id=ecosystem_id,
            query=query,
            category=category,
            limit=limit,
        )
        recommendations = [
            self._format_recommendation(item.tool, item.similarity, item.source)
            for item in ranked[:limit]
        ]

        result = {
            "success": True,
            "cache_hit": False,
            "agent_id": agent_id,
            "ecosystem_id": ecosystem_id,
            "conversation_id": conversation_id,
            "query": query,
            "category": category,
            "limit": limit,
            "available_tool_count": len(available_tools),
            "recommendation_count": len(recommendations),
            "toolset_hash": toolset_hash,
            "recommendations": recommendations,
            # Tools the agent IS granted but can't use right now (service down, or
            # the grant references a tool not currently present). Surfaced so the
            # agent reads "temporarily unavailable" instead of "you don't have it".
            "granted_but_unavailable": granted_but_unavailable,
        }
        ToolCache.set_toolbox_recommendations(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            query_hash=query_hash,
            category=category,
            limit=limit,
            toolset_hash=toolset_hash,
            recommendations=result,
        )
        return result

    def _get_available_tools(self, *, agent_id: int, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Load permission-scoped tools and remove tools with open circuits."""
        discovery_service = get_tool_discovery_service()
        tools = discovery_service.get_tools_for_agent(agent_id=agent_id, ecosystem_id=ecosystem_id)

        try:
            circuit_service = ToolCircuitBreakerService(self.db)
            tools, _filtered = circuit_service.filter_available_tools(tools, ecosystem_id=ecosystem_id)
        except Exception as exc:
            logger.warning("Failed to apply Toolbox circuit filter for agent %s: %s", agent_id, exc)

        # Discovery can return duplicate base names when multiple servers expose
        # the same operation. Preserve distinct server-backed tools but remove
        # exact duplicates.
        seen: set[Tuple[Any, str]] = set()
        deduped: List[Dict[str, Any]] = []
        for tool in tools:
            if not isinstance(tool, dict) or not tool.get("name"):
                continue
            key = (tool.get("server_id"), str(tool.get("name")).strip())
            if key in seen:
                continue
            seen.add(key)
            deduped.append(tool)
        return deduped

    def _scope_to_granted(
        self,
        available_tools: List[Dict[str, Any]],
        *,
        agent_id: int,
        ecosystem_id: int,
        conversation_id: Optional[int] = None,
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Scope discoverable tools to the agent's effective grant.

        ``_get_available_tools`` returns everything the agent can *discover*
        (server-accessible + healthy + configured). The toolbox must only
        recommend what the agent is actually *granted* (and can therefore load),
        or it suggests tools the agent can never call.

        Returns ``(usable_tools, granted_but_unavailable)`` — the second element
        is the set of tools the agent IS granted but can't use right now (its
        service may be down, or the grant references a tool not currently
        present), so the caller can tell the agent "temporarily unavailable"
        instead of leaving it silently absent. Fails open: on any error we keep
        the unscoped set and report nothing unavailable.
        """
        from modules.models import Agent, Conversation
        from modules.tools.tool_state_resolver import resolve_tool_state

        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if agent is None:
            return available_tools, []
        conversation = None
        if conversation_id is not None:
            conversation = (
                self.db.query(Conversation).filter(Conversation.id == conversation_id).first()
            )
        try:
            state = resolve_tool_state(
                self.db, agent=agent, conversation=conversation, available_tools=available_tools
            )
        except Exception as exc:  # noqa: BLE001 — never break recommendations on resolver error
            logger.warning(
                "Toolbox grant-scoping failed for agent %s (recommending unscoped): %s",
                agent_id, exc,
            )
            return available_tools, []
        if state.fallback_to_all:
            return available_tools, []
        scoped = state.filter_usable(available_tools)
        granted_but_unavailable = sorted(state.granted_unavailable)
        if len(scoped) != len(available_tools) or granted_but_unavailable:
            logger.info(
                "[TOOLBOX_GRANT_SCOPE] agent=%s ecosystem=%s discoverable=%d -> usable=%d granted_unavailable=%d",
                agent_id, ecosystem_id, len(available_tools), len(scoped), len(granted_but_unavailable),
            )
        return scoped, granted_but_unavailable

    async def _rank_tools(
        self,
        *,
        available_tools: List[Dict[str, Any]],
        ecosystem_id: int,
        query: str,
        category: Optional[str],
        limit: int,
    ) -> List[_RankedTool]:
        semantic_ranked = await self._semantic_rank(
            available_tools=available_tools,
            ecosystem_id=ecosystem_id,
            query=query,
            category=category,
            limit=limit,
        )

        seen_keys = {(item.tool.get("server_id"), item.tool.get("name")) for item in semantic_ranked}
        lexical_ranked = [
            item
            for item in self._lexical_rank(available_tools, query=query, category=category)
            if (item.tool.get("server_id"), item.tool.get("name")) not in seen_keys
        ]

        return semantic_ranked + lexical_ranked

    async def _semantic_rank(
        self,
        *,
        available_tools: List[Dict[str, Any]],
        ecosystem_id: int,
        query: str,
        category: Optional[str],
        limit: int,
    ) -> List[_RankedTool]:
        available_by_name: Dict[str, List[Dict[str, Any]]] = {}
        for tool in available_tools:
            available_by_name.setdefault(str(tool.get("name")), []).append(tool)

        try:
            embedding_service = ToolEmbeddingService(ecosystem_id=ecosystem_id, db=self.db)
            semantic_results = await embedding_service.similarity_search(
                query=query,
                limit=limit * 3,
                threshold=0.25,
                category=category,
                include_disabled=False,
            )
        except Exception as exc:
            logger.debug("Toolbox semantic search unavailable; falling back to lexical ranking: %s", exc)
            return []

        ranked: List[_RankedTool] = []
        seen: set[Tuple[Any, str]] = set()
        for discovered_tool, similarity in semantic_results:
            for tool in available_by_name.get(discovered_tool.tool_name, []):
                key = (tool.get("server_id"), tool.get("name"))
                if key in seen:
                    continue
                seen.add(key)
                ranked.append(_RankedTool(tool=tool, similarity=float(similarity), source="semantic"))
                if len(ranked) >= limit:
                    return ranked
        return ranked

    def _lexical_rank(
        self,
        available_tools: List[Dict[str, Any]],
        *,
        query: str,
        category: Optional[str],
    ) -> List[_RankedTool]:
        query_tokens = self._tokens(" ".join([query, category or ""]))
        if not query_tokens:
            return []

        ranked: List[_RankedTool] = []
        for tool in available_tools:
            searchable = self._searchable_text(tool)
            if category and category.lower() not in searchable.lower():
                capability_text = " ".join(str(c) for c in tool.get("capabilities") or [])
                if category.lower() not in capability_text.lower():
                    continue

            score = self._lexical_score(query_tokens, searchable)
            if score <= 0:
                continue
            ranked.append(_RankedTool(tool=tool, similarity=score, source="lexical"))

        ranked.sort(
            key=lambda item: (
                item.similarity,
                len(str(item.tool.get("description") or "")),
                str(item.tool.get("name") or ""),
            ),
            reverse=True,
        )
        return ranked

    def _format_recommendation(self, tool: Dict[str, Any], similarity: float, source: str) -> Dict[str, Any]:
        server_id = tool.get("server_id")
        server_name = self._server_name(server_id)
        name = str(tool.get("name") or "")
        description = str(tool.get("description") or "").strip()
        capabilities = tool.get("capabilities") or []
        namespaced_name = tool.get("display_name") or name

        return {
            "tool_name": name,
            "name": name,
            "namespaced_name": namespaced_name,
            "description": description,
            "server_id": server_id,
            "server": server_name,
            "capabilities": capabilities,
            "similarity": round(float(similarity), 4),
            "ranking_source": source,
            "availability": "available",
            "usage_guidance": self._usage_guidance(name, description, capabilities),
        }

    def _server_name(self, server_id: Any) -> Optional[str]:
        try:
            if server_id is None:
                return None
            instance = (
                self.db.query(MCPServerInstance)
                .filter(MCPServerInstance.id == int(server_id))
                .first()
            )
            if not instance:
                return str(server_id)
            definition_name = getattr(getattr(instance, "definition", None), "name", None)
            return definition_name or instance.instance_name or str(server_id)
        except Exception:
            return str(server_id) if server_id is not None else None

    @staticmethod
    def _usage_guidance(name: str, description: str, capabilities: Sequence[Any]) -> str:
        capability_hint = ", ".join(str(c) for c in list(capabilities)[:3] if c)
        if capability_hint:
            return f"Use `{name}` for {capability_hint}. Check the tool schema before calling it."
        if description:
            sentence = description.split(".")[0].strip()
            if sentence:
                return f"Use `{name}` when the task matches: {sentence}."
        return f"Use `{name}` when its schema matches the task requirements."

    @staticmethod
    def _searchable_text(tool: Dict[str, Any]) -> str:
        fields = [
            tool.get("name"),
            tool.get("display_name"),
            tool.get("description"),
            " ".join(str(c) for c in tool.get("capabilities") or []),
        ]
        return " ".join(str(field) for field in fields if field)

    @staticmethod
    def _lexical_score(query_tokens: Sequence[str], text: str) -> float:
        text_lower = text.lower()
        text_tokens = set(ToolboxRecommendationService._tokens(text_lower))
        if not text_tokens:
            return 0.0

        score = 0.0
        for token in query_tokens:
            if token in text_tokens:
                score += 1.0
            elif token in text_lower:
                score += 0.5
        return score / max(len(query_tokens), 1)

    @staticmethod
    def _tokens(value: str) -> List[str]:
        return [token for token in re.findall(r"[a-zA-Z0-9_]+", value.lower()) if len(token) > 2]

    @staticmethod
    def _query_hash(query: str) -> str:
        return hashlib.sha256(query.strip().lower().encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _toolset_hash(tools: Sequence[Dict[str, Any]]) -> str:
        payload = [
            {
                "server_id": tool.get("server_id"),
                "name": tool.get("name"),
                "capabilities": tool.get("capabilities") or [],
            }
            for tool in sorted(
                tools,
                key=lambda item: (str(item.get("server_id")), str(item.get("name"))),
            )
        ]
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def get_toolbox_recommendation_service(db: Session) -> ToolboxRecommendationService:
    """Factory for consistency with other service access patterns."""
    return ToolboxRecommendationService(db)
