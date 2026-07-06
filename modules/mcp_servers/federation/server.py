"""MCP Federation Server — agent surface for cross-instance collaboration.

These tools let agents reach across the LaborForge federation: discover
agents on other trusted instances, invoke them via the A2A protocol,
and inspect the resulting invocation traces. The transport layer is
A2A (Agent2Agent, JSON-RPC over signed HTTP); this server adds the
peer discovery, trust-gating, observability, and routing on top.

When an agent should reach for these tools:

- It needs a capability the local instance doesn't expose, but a
  trusted peer does (use ``federated_search`` to find one, then
  ``invoke_remote_agent`` to call it).
- It needs context that lives on a peer's data plane (use
  ``federated_search`` filtered by ecosystem to find the right agent
  to ask).
- It's debugging a previous cross-instance call (``get_invocation_trace``
  with the trace_id returned earlier).
- It wants to see what cross-instance work it has been part of
  (``list_my_invocations``).

Trust model: only peers at ``trust_level='trusted'`` can be invoked;
``verified`` peers can be searched but not invoked; ``unknown`` and
``blocked`` are filtered out at the trust layer. ``list_federated_peers``
exposes this so the agent can decide before calling.
"""

import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class FederationServer(BaseMCPServer):
    """MCP server exposing federation tools to agents.

    Tools covered (10):
      Discovery
        - list_federated_peers: who can we talk to and at what trust level?
        - federated_search: which agents across the federation match a query?
        - search_remote_agents: which agents does one specific peer expose?
        - get_peer_info: detailed view of one peer (reputation, stats)
        - get_cache_stats: how fresh is the cached agent directory?

      Invocation
        - invoke_remote_agent: call an agent on a trusted peer

      Cache control
        - refresh_peer_cache: force-refresh cached agent data from peer(s)

      Observability
        - get_invocation_trace: full hop chain for a single trace_id
        - list_my_invocations: agent's own send/receive history
        - federation_health_check: peer + invocation stats summary
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the federation server."""
        super().__init__(config)
        self.name = self.config.get("name", "federation-server")
        self.version = "0.1.0"
        logger.info(f"FederationServer initialized: {self.name} v{self.version}")

    @mcp_tool(
        name="invoke_remote_agent",
        title="Invoke Remote Agent",
        description=(
            "Send a message to an agent running on another federated LaborForge "
            "instance via the A2A protocol. Use this when the local platform "
            "doesn't have the capability or the context-bearing agent the user "
            "needs but a known peer does. Prerequisite: the target peer must be "
            "at trust_level='trusted' and reachable — call list_federated_peers "
            "first to confirm. Returns the remote agent's response message and a "
            "trace_id you can pass to get_invocation_trace for cross-instance "
            "debugging. To find candidate peers + agents, use federated_search "
            "(broad) or search_remote_agents (one specific peer)."
        ),
        estimated_duration=DurationEstimate.MODERATE
    )
    async def invoke_remote_agent(
        self,
        peer_instance_id: str,
        ecosystem_slug: str,
        agent_slug: str,
        message: str,
        context: Optional[Dict[str, Any]] = None,
        db: Optional[Any] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Invoke an agent on a remote federated instance.

        This is the primary tool for cross-instance agent collaboration.
        Requires a trusted peer relationship with the target instance.

        Args:
            peer_instance_id: Instance ID of the remote peer
            ecosystem_slug: Ecosystem on the remote instance
            agent_slug: Agent to invoke on the remote instance
            message: Message to send to the agent
            context: Optional context dict (conversation_id, etc.)

        Returns:
            Dict containing:
            - response: Agent's response message
            - trace_id: Invocation trace ID for debugging
            - hop_number: Hop count in invocation chain
            - remote_instance_id: Confirming which instance responded
        """

        if not db:
            return {
                "success": False,
                "error": "Database session not available in tool context",
            }

        try:
            from modules.federation.remote_client import get_remote_client, FederationError
            from modules.models import Agent

            # Get invoker agent slug if available
            invoker_slug = None
            if agent_id:
                invoker = db.query(Agent).filter(Agent.id == agent_id).first()
                if invoker:
                    invoker_slug = invoker.slug

            # Get the remote client
            client = get_remote_client(db, peer_instance_id)

            # Check if we can invoke
            can_invoke, reason = client.can_invoke()
            if not can_invoke:
                return {
                    "success": False,
                    "error": f"Cannot invoke remote agent: {reason}",
                }

            # Prepare context
            invoke_context = context or {}
            if ecosystem_id:
                invoke_context["origin_ecosystem_id"] = ecosystem_id

            # Invoke the remote agent
            result = await client.invoke(
                ecosystem_slug=ecosystem_slug,
                agent_slug=agent_slug,
                message=message,
                context=invoke_context,
                invoker_agent_slug=invoker_slug,
            )

            return {
                "success": True,
                "response": result.get("message", result.get("response", "")),
                "trace_id": result.get("trace_id"),
                "hop_number": result.get("hop_number", 0),
                "remote_instance_id": result.get("remote_instance_id"),
                "metadata": result.get("metadata", {}),
            }

        except FederationError as e:
            logger.warning(f"[FederationMCP] Remote invocation failed: {e}")
            return {
                "success": False,
                "error": str(e),
            }
        except Exception as e:
            logger.exception(f"[FederationMCP] Unexpected error in remote invocation: {e}")
            return {
                "success": False,
                "error": f"Unexpected error: {e}",
            }

    @mcp_tool(
        name="list_federated_peers",
        title="List Federated Peers",
        description=(
            "List the LaborForge instances this platform is federated with, with "
            "trust level (unknown / verified / trusted / blocked) and reachability. "
            "Call this before invoke_remote_agent to confirm a peer is trusted "
            "and reachable; the returned can_invoke flag is the shortcut answer "
            "('trusted AND reachable'). Filter trust_level='trusted' to see only "
            "peers you can actually invoke. Each peer entry includes instance_id, "
            "base_url, advertised capabilities, and whether A2A is enabled."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST
    )
    async def list_federated_peers(
        self,
        trust_level: Optional[str] = None,
        include_unreachable: bool = False,
        db: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        List federated peer instances.

        Args:
            trust_level: Filter by trust level (trusted, verified, pending, blocked)
            include_unreachable: Include peers that are currently unreachable

        Returns:
            Dict containing list of peers with their status
        """

        if not db:
            return {
                "success": False,
                "error": "Database session not available in tool context",
            }

        try:
            from modules.models import FederatedPeer

            query = db.query(FederatedPeer)

            if trust_level:
                query = query.filter(FederatedPeer.trust_level == trust_level)

            if not include_unreachable:
                query = query.filter(FederatedPeer.is_reachable == True)

            peers = query.order_by(FederatedPeer.display_name).all()

            peer_list = []
            for peer in peers:
                peer_list.append({
                    "instance_id": peer.instance_id,
                    "display_name": peer.display_name,
                    "description": peer.description,
                    "base_url": peer.base_url,
                    "trust_level": peer.trust_level,
                    "is_reachable": peer.is_reachable,
                    "federation_enabled": peer.federation_enabled,
                    "a2a_enabled": peer.a2a_enabled,
                    "can_invoke": peer.trust_level == "trusted" and peer.is_reachable,
                    "last_seen": peer.last_seen.isoformat() if peer.last_seen else None,
                    "reputation_score": peer.reputation_score,
                })

            return {
                "success": True,
                "peers": peer_list,
                "count": len(peer_list),
            }

        except Exception as e:
            logger.exception(f"[FederationMCP] Error listing peers: {e}")
            return {
                "success": False,
                "error": f"Failed to list peers: {e}",
            }

    @mcp_tool(
        name="search_remote_agents",
        title="Search Remote Agents",
        description=(
            "Look up which agents one specific peer exposes via its A2A skills "
            "endpoint — equivalent to browsing one peer's agent directory. Use "
            "this when you already know the peer (you have its instance_id from "
            "list_federated_peers). For broader discovery across all peers in a "
            "single call, use federated_search instead."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE
    )
    async def search_remote_agents(
        self,
        peer_instance_id: str,
        query: Optional[str] = None,
        limit: int = 20,
        db: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Search for agents on a remote federated instance.

        Uses the A2A (Agent-to-Agent) endpoint on the remote instance.

        Args:
            peer_instance_id: Instance ID of the remote peer
            query: Optional search query
            limit: Maximum number of agents to return

        Returns:
            Dict containing list of agents from the remote instance
        """

        if not db:
            return {
                "success": False,
                "error": "Database session not available in tool context",
            }

        try:
            from modules.federation.remote_client import get_remote_client, FederationError

            client = get_remote_client(db, peer_instance_id)

            result = await client.search_agents(query=query, limit=limit)

            return {
                "success": True,
                "agents": result.get("agents", []),
                "count": len(result.get("agents", [])),
                "remote_instance_id": peer_instance_id,
            }

        except FederationError as e:
            return {
                "success": False,
                "error": str(e),
            }
        except Exception as e:
            logger.exception(f"[FederationMCP] Error searching remote agents: {e}")
            return {
                "success": False,
                "error": f"Failed to search remote agents: {e}",
            }

    @mcp_tool(
        name="federated_search",
        title="Federated Search",
        description=(
            "Search for agents matching a query across the whole federation in a "
            "single call — local instance plus every trusted peer in parallel. "
            "Use this for capability discovery: 'who across the federation can "
            "help with X?' Defaults to use_cache=True for the fast path; set "
            "live_search=True to also poll peers fresh (slower, more accurate). "
            "Each result carries source attribution (local vs which remote "
            "instance) so you can pick one and pass its instance_id to "
            "invoke_remote_agent."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE
    )
    async def federated_search(
        self,
        query: str,
        include_local: bool = True,
        include_remote: bool = True,
        use_cache: bool = True,
        live_search: bool = False,
        limit: int = 50,
        db: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Search for agents across the entire federation.

        Searches local agents and all trusted peers in parallel, returning
        a unified result set with source attribution.

        Args:
            query: Search query string
            include_local: Include local agents in results
            include_remote: Include remote (federated) agents in results
            use_cache: Use cached agent data for fast search
            live_search: Also perform live search against peers (slower but fresher)
            limit: Maximum total results to return

        Returns:
            Dict containing:
            - agents: List of matching agents with source info
            - sources: Which instances contributed results
            - cache_info: Cache freshness information
        """

        if not db:
            return {
                "success": False,
                "error": "Database session not available in tool context",
            }

        try:
            from modules.federation.discovery import get_discovery_service

            service = get_discovery_service(db)

            result = await service.search(
                query=query,
                include_local=include_local,
                include_remote=include_remote,
                use_cache=use_cache,
                live_search=live_search,
                limit=limit,
            )

            return {
                "success": True,
                "agents": result.get("agents", []),
                "count": len(result.get("agents", [])),
                "sources": result.get("sources", {}),
                "cache_info": result.get("cache_info", {}),
            }

        except Exception as e:
            logger.exception(f"[FederationMCP] Error in federated search: {e}")
            return {
                "success": False,
                "error": f"Federated search failed: {e}",
            }

    @mcp_tool(
        name="refresh_peer_cache",
        title="Refresh Peer Cache",
        description=(
            "Force-refresh the cached agent directory for one peer (pass "
            "peer_instance_id) or every peer (pass None). Call this when "
            "federated_search results look stale or empty, or when you've "
            "heard a peer added new agents. The cache normally refreshes "
            "automatically via gossip every ~10 minutes — this is the "
            "manual override."
        ),
        estimated_duration=DurationEstimate.MODERATE
    )
    async def refresh_peer_cache(
        self,
        peer_instance_id: Optional[str] = None,
        db: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Refresh the agent cache for federated peers.

        Args:
            peer_instance_id: Specific peer to refresh, or None for all peers

        Returns:
            Dict with refresh results
        """

        if not db:
            return {
                "success": False,
                "error": "Database session not available in tool context",
            }

        try:
            from modules.federation.discovery import get_discovery_service
            from modules.models import FederatedPeer

            service = get_discovery_service(db)

            if peer_instance_id:
                # Refresh specific peer
                peer = db.query(FederatedPeer).filter(
                    FederatedPeer.instance_id == peer_instance_id
                ).first()

                if not peer:
                    return {
                        "success": False,
                        "error": f"Peer not found: {peer_instance_id}",
                    }

                result = await service.refresh_peer_cache(peer)
                return {
                    "success": True,
                    "refreshed_peers": 1,
                    "peer_id": peer_instance_id,
                    "agents_cached": result.get("agents_cached", 0),
                }
            else:
                # Refresh all peers
                result = await service.refresh_all_caches()
                return {
                    "success": True,
                    "refreshed_peers": result.get("peers_refreshed", 0),
                    "total_agents_cached": result.get("total_agents_cached", 0),
                    "errors": result.get("errors", []),
                }

        except Exception as e:
            logger.exception(f"[FederationMCP] Error refreshing cache: {e}")
            return {
                "success": False,
                "error": f"Cache refresh failed: {e}",
            }

    @mcp_tool(
        name="get_cache_stats",
        title="Get Cache Stats",
        description=(
            "Diagnostic view of the federated agent cache: total cached agents, "
            "per-peer breakdown, oldest/newest cache entry. Useful when "
            "federated_search is returning stale or empty results — you can see "
            "whether the issue is missing cache entries (call refresh_peer_cache) "
            "vs missing peers entirely (call list_federated_peers)."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST
    )
    async def get_cache_stats(
        self,
        db: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Get statistics about the federated agent cache.

        Returns:
            Dict with cache statistics including:
            - total_cached_agents: Total agents in cache
            - peers_with_cache: Number of peers with cached data
            - oldest_cache: Oldest cache entry timestamp
            - newest_cache: Newest cache entry timestamp
        """

        if not db:
            return {
                "success": False,
                "error": "Database session not available in tool context",
            }

        try:
            from modules.models import PeerAgentCache, FederatedPeer
            from sqlalchemy import func

            # Get total cached agents
            total_agents = db.query(func.count(PeerAgentCache.id)).scalar() or 0

            # Get peers with cache
            peers_with_cache = db.query(
                func.count(func.distinct(PeerAgentCache.peer_id))
            ).scalar() or 0

            # Get cache age stats
            oldest = db.query(func.min(PeerAgentCache.cached_at)).scalar()
            newest = db.query(func.max(PeerAgentCache.cached_at)).scalar()

            # Get per-peer breakdown
            peer_stats = db.query(
                FederatedPeer.instance_id,
                FederatedPeer.display_name,
                func.count(PeerAgentCache.id).label("agent_count"),
                func.max(PeerAgentCache.cached_at).label("last_refresh"),
            ).outerjoin(
                PeerAgentCache, PeerAgentCache.peer_id == FederatedPeer.id
            ).group_by(
                FederatedPeer.id
            ).all()

            peers = []
            for stat in peer_stats:
                peers.append({
                    "instance_id": stat.instance_id,
                    "display_name": stat.display_name,
                    "cached_agents": stat.agent_count or 0,
                    "last_refresh": stat.last_refresh.isoformat() if stat.last_refresh else None,
                })

            return {
                "success": True,
                "total_cached_agents": total_agents,
                "peers_with_cache": peers_with_cache,
                "oldest_cache": oldest.isoformat() if oldest else None,
                "newest_cache": newest.isoformat() if newest else None,
                "peers": peers,
            }

        except Exception as e:
            logger.exception(f"[FederationMCP] Error getting cache stats: {e}")
            return {
                "success": False,
                "error": f"Failed to get cache stats: {e}",
            }

    @mcp_tool(
        name="get_peer_info",
        title="Get Peer Info",
        description=(
            "Detailed view of one peer: trust history, advertised capabilities, "
            "reputation_score (0.0–1.0; higher = more reliable), reachability, "
            "request/invocation success rates, average response time, and "
            "directional permissions (inbound vs outbound allowed). Use this "
            "before invoke_remote_agent if you want to evaluate peer reliability "
            "— a peer with low reputation_score or many invocations_failed may be "
            "risky to depend on for time-sensitive work."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST
    )
    async def get_peer_info(
        self,
        peer_instance_id: str,
        db: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Get detailed information about a federated peer.

        Args:
            peer_instance_id: Instance ID of the peer

        Returns:
            Dict with peer details including stats and capabilities
        """

        if not db:
            return {
                "success": False,
                "error": "Database session not available in tool context",
            }

        try:
            from modules.models import FederatedPeer

            peer = db.query(FederatedPeer).filter(
                FederatedPeer.instance_id == peer_instance_id
            ).first()

            if not peer:
                return {
                    "success": False,
                    "error": f"Peer not found: {peer_instance_id}",
                }

            return {
                "success": True,
                "peer": {
                    "instance_id": peer.instance_id,
                    "display_name": peer.display_name,
                    "description": peer.description,
                    "base_url": peer.base_url,
                    "trust_level": peer.trust_level,
                    "is_reachable": peer.is_reachable,
                    "federation_enabled": peer.federation_enabled,
                    "a2a_enabled": peer.a2a_enabled,
                    "protocol_version": peer.protocol_version,
                    "capabilities": peer.capabilities,
                    "last_seen": peer.last_seen.isoformat() if peer.last_seen else None,
                    "first_seen": peer.first_seen.isoformat() if peer.first_seen else None,
                    "reputation_score": peer.reputation_score,
                    "stats": {
                        "requests_sent": peer.requests_sent,
                        "requests_received": peer.requests_received,
                        "invocations_sent": peer.invocations_sent,
                        "invocations_received": peer.invocations_received,
                        "invocations_succeeded": peer.invocations_succeeded,
                        "invocations_failed": peer.invocations_failed,
                        "average_response_time_ms": peer.average_response_time_ms,
                    },
                    "permissions": {
                        "allow_inbound_invocations": peer.allow_inbound_invocations,
                        "allow_outbound_invocations": peer.allow_outbound_invocations,
                    },
                },
            }

        except Exception as e:
            logger.exception(f"[FederationMCP] Error getting peer info: {e}")
            return {
                "success": False,
                "error": f"Failed to get peer info: {e}",
            }

    @mcp_tool(
        name="get_invocation_trace",
        title="Get Invocation Trace",
        description=(
            "Look up the full hop chain of a cross-instance invocation by "
            "trace_id (returned from invoke_remote_agent). Shows every hop — "
            "from_instance → to_instance, status, response time, error if any. "
            "Use this to debug a failed remote invocation or to follow a "
            "multi-hop chain (instance A invoked B which invoked C)."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST
    )
    async def get_invocation_trace(
        self,
        trace_id: str,
        db: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Get details of an invocation trace.

        Args:
            trace_id: The trace ID to look up

        Returns:
            Dict with full trace chain details
        """

        if not db:
            return {
                "success": False,
                "error": "Database session not available in tool context",
            }

        try:
            from modules.models import FederatedInvocationTrace

            traces = db.query(FederatedInvocationTrace).filter(
                FederatedInvocationTrace.trace_id == trace_id
            ).order_by(FederatedInvocationTrace.hop_number).all()

            if not traces:
                return {
                    "success": False,
                    "error": f"Trace not found: {trace_id}",
                }

            trace_chain = []
            for trace in traces:
                trace_chain.append({
                    "hop_number": trace.hop_number,
                    "origin_instance_id": trace.origin_instance_id,
                    "from_instance_id": trace.from_instance_id,
                    "from_agent_slug": trace.from_agent_slug,
                    "to_instance_id": trace.to_instance_id,
                    "to_ecosystem_slug": trace.to_ecosystem_slug,
                    "to_agent_slug": trace.to_agent_slug,
                    "status": trace.status,
                    "received_at": trace.received_at.isoformat() if trace.received_at else None,
                    "completed_at": trace.completed_at.isoformat() if trace.completed_at else None,
                    "response_time_ms": trace.response_time_ms,
                    "error_message": trace.error_message,
                })

            return {
                "success": True,
                "trace_id": trace_id,
                "hops": len(trace_chain),
                "chain": trace_chain,
            }

        except Exception as e:
            logger.exception(f"[FederationMCP] Error getting trace: {e}")
            return {
                "success": False,
                "error": f"Failed to get trace: {e}",
            }

    @mcp_tool(
        name="list_my_invocations",
        title="List My Invocations",
        description=(
            "List recent cross-instance invocations involving the calling "
            "agent. Defaults to both directions (agent invoked others + others "
            "invoked this agent); pass direction='sent' or 'received' to "
            "narrow. Useful for self-audit ('what cross-instance work have I "
            "been part of?') or to find a recent trace_id to feed into "
            "get_invocation_trace."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST
    )
    async def list_my_invocations(
        self,
        direction: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 20,
        db: Optional[Any] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        List invocations involving this agent.

        Args:
            direction: Filter by direction ("sent", "received", or None for both)
            status: Filter by status (pending, completed, failed, etc.)
            limit: Maximum number of invocations to return

        Returns:
            Dict with list of invocation traces
        """

        if not db:
            return {
                "success": False,
                "error": "Database session not available in tool context",
            }

        try:
            from modules.models import FederatedInvocationTrace, Agent
            from sqlalchemy import or_

            # Get agent slug if we have agent_id
            agent_slug = None
            if agent_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if agent:
                    agent_slug = agent.slug

            query = db.query(FederatedInvocationTrace)

            # Filter by agent involvement
            if agent_slug:
                if direction == "sent":
                    query = query.filter(FederatedInvocationTrace.from_agent_slug == agent_slug)
                elif direction == "received":
                    query = query.filter(FederatedInvocationTrace.to_agent_slug == agent_slug)
                else:
                    query = query.filter(or_(
                        FederatedInvocationTrace.from_agent_slug == agent_slug,
                        FederatedInvocationTrace.to_agent_slug == agent_slug,
                    ))

            if status:
                query = query.filter(FederatedInvocationTrace.status == status)

            traces = query.order_by(
                FederatedInvocationTrace.received_at.desc()
            ).limit(limit).all()

            invocations = []
            for trace in traces:
                invocations.append({
                    "trace_id": trace.trace_id,
                    "hop_number": trace.hop_number,
                    "from_agent_slug": trace.from_agent_slug,
                    "to_agent_slug": trace.to_agent_slug,
                    "to_ecosystem_slug": trace.to_ecosystem_slug,
                    "to_instance_id": trace.to_instance_id,
                    "status": trace.status,
                    "received_at": trace.received_at.isoformat() if trace.received_at else None,
                    "response_time_ms": trace.response_time_ms,
                    "error_message": trace.error_message,
                })

            return {
                "success": True,
                "invocations": invocations,
                "count": len(invocations),
            }

        except Exception as e:
            logger.exception(f"[FederationMCP] Error listing invocations: {e}")
            return {
                "success": False,
                "error": f"Failed to list invocations: {e}",
            }

    @mcp_tool(
        name="federation_health_check",
        title="Federation Health Check",
        description=(
            "Quick diagnostic on the federation surface: total peers, how many "
            "are trusted vs reachable, and how many invocations have happened "
            "in the last hour. Use this when something feels off about "
            "cross-instance behavior — confirms whether the issue is no peers "
            "configured, peers unreachable, or a complete absence of recent "
            "invocations."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST
    )
    async def health_check(
        self,
        db: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Check the health status of the Federation MCP Server.

        Returns:
            Dict with health status information
        """

        health_data = {
            "server": self.name,
            "version": self.version,
            "status": "healthy",
            "tools_available": len(self.get_tool_handlers()),
        }

        if db:
            try:
                from modules.models import FederatedPeer, FederatedInvocationTrace
                from datetime import datetime, timezone, timedelta

                # Get peer stats
                total_peers = db.query(FederatedPeer).count()
                trusted_peers = db.query(FederatedPeer).filter(
                    FederatedPeer.trust_level == "trusted"
                ).count()
                reachable_peers = db.query(FederatedPeer).filter(
                    FederatedPeer.is_reachable == True
                ).count()

                # Get recent invocation stats
                one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
                recent_invocations = db.query(FederatedInvocationTrace).filter(
                    FederatedInvocationTrace.received_at >= one_hour_ago
                ).count()

                health_data["federation_stats"] = {
                    "total_peers": total_peers,
                    "trusted_peers": trusted_peers,
                    "reachable_peers": reachable_peers,
                    "invocations_last_hour": recent_invocations,
                }

            except Exception as e:
                health_data["database_status"] = f"error: {e}"

        return health_data
