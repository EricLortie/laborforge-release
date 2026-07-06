"""
Collaboration MCP Server - Core Implementation

Internal tools for discovering and coordinating with
other agents within the same ecosystem based on capabilities,
roles, and expertise.

Note: This provides LOCAL discovery via database queries.
For cross-instance federated discovery, see modules/protocols/a2a/.
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone

from sqlalchemy import or_, func

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

logger = logging.getLogger(__name__)


class CollaborationServer(BaseMCPServer):
    """
    Collaboration MCP Server implementation.

    Provides Agent-to-Agent (A2A) tools for finding and
    coordinating with other agents in the ecosystem.
    """

    SERVER_NAME = "collaboration-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Internal collaboration tools for finding and coordinating with ecosystem agents"

    @mcp_tool(
        name="discover_agents_by_capability",
        description="Find agents with specific capabilities in the ecosystem",
    )
    async def _discover_agents_by_capability(
        self,
        capabilities: List[str],
        include_platform_agents: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Find agents with specific capabilities in the ecosystem."""
        from modules.models import Agent
        from modules.mcp_servers._framework.context import resolve_ecosystem_id

        if not capabilities:
            return {"status": "error", "error": "capabilities list is required"}

        # Resolve ecosystem_id from int, slug, or name
        ecosystem_id = resolve_ecosystem_id(ecosystem_id)
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required (provide ID, slug, or name)"}

        db = self._get_db_session()
        try:
            # Get agents with matching capabilities
            query = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,
            )

            if not include_platform_agents:
                query = query.filter(Agent.is_platform_agent == False)

            # Exclude self
            if agent_id:
                query = query.filter(Agent.id != agent_id)

            agents = query.all()

            # Filter by capabilities
            matching_agents = []
            for agent in agents:
                # Agent capabilities are stored as JSON array
                agent_capability_names = [c.lower() for c in (agent.capabilities or [])]

                # Check if any requested capability matches
                matches = []
                for cap in capabilities:
                    cap_lower = cap.lower()
                    for agent_cap in agent_capability_names:
                        if cap_lower in agent_cap or agent_cap in cap_lower:
                            matches.append(cap)
                            break

                if matches:
                    matching_agents.append(
                        {
                            "id": agent.id,
                            "name": agent.name,
                            "slug": agent.slug,
                            "persona": agent.persona,
                            "matching_capabilities": matches,
                            "tags": agent.tags or [],
                            "is_system": agent.is_platform_agent,
                        }
                    )

            return {
                "status": "success",
                "agents": matching_agents,
                "count": len(matching_agents),
                "searched_capabilities": capabilities,
            }

        except Exception as e:
            logger.exception(f"Error discovering agents by capability: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="discover_agents_by_tags",
        description="Find agents with specific tags (e.g., 'creative', 'technical', 'research')",
    )
    async def _discover_agents_by_tags(
        self,
        tags: List[str],
        match_all: bool = False,
        include_platform_agents: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Find agents with specific tags in the ecosystem.

        Tags are user-defined labels for categorizing agents. Use this to find
        agents by category (e.g., 'creative', 'analytical', 'customer-facing').

        Args:
            tags: List of tags to search for
            match_all: If True, agent must have ALL tags. If False (default), any match counts.
            include_platform_agents: Include system agents in results
        """
        from modules.models import Agent
        from modules.mcp_servers._framework.context import resolve_ecosystem_id

        if not tags:
            return {"status": "error", "error": "tags list is required"}

        # Resolve ecosystem_id from int, slug, or name
        ecosystem_id = resolve_ecosystem_id(ecosystem_id)
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required (provide ID, slug, or name)"}

        db = self._get_db_session()
        try:
            # Get agents
            query = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,
            )

            if not include_platform_agents:
                query = query.filter(Agent.is_platform_agent == False)

            # Exclude self
            if agent_id:
                query = query.filter(Agent.id != agent_id)

            agents = query.all()

            # Normalize search tags
            search_tags = [t.lower().strip() for t in tags if t]

            # Filter by tags
            matching_agents = []
            for agent in agents:
                agent_tags = [t.lower() for t in (agent.tags or [])]

                # Find which tags match (supports partial matching)
                matched_tags = []
                for search_tag in search_tags:
                    for agent_tag in agent_tags:
                        if search_tag in agent_tag or agent_tag in search_tag:
                            matched_tags.append(agent_tag)
                            break

                should_include = False
                if match_all:
                    # All search tags must have a match
                    should_include = len(matched_tags) >= len(search_tags)
                else:
                    # Any match counts
                    should_include = len(matched_tags) > 0

                if should_include:
                    matching_agents.append(
                        {
                            "id": agent.id,
                            "name": agent.name,
                            "slug": agent.slug,
                            "persona": agent.persona,
                            "tags": agent.tags or [],
                            "matching_tags": list(set(matched_tags)),
                            "capabilities": agent.capabilities or [],
                            "is_system": agent.is_platform_agent,
                        }
                    )

            return {
                "status": "success",
                "agents": matching_agents,
                "count": len(matching_agents),
                "searched_tags": tags,
                "match_all": match_all,
            }

        except Exception as e:
            logger.exception(f"Error discovering agents by tags: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="discover_agents_by_role",
        description="Find agents by role or persona matching",
    )
    async def _discover_agents_by_role(
        self,
        role: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Find agents by role or persona matching."""
        from modules.models import Agent
        from modules.mcp_servers._framework.context import resolve_ecosystem_id

        if not role:
            return {"status": "error", "error": "role is required"}

        # Resolve ecosystem_id from int, slug, or name
        ecosystem_id = resolve_ecosystem_id(ecosystem_id)
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required (provide ID, slug, or name)"}

        db = self._get_db_session()
        try:
            role_lower = role.lower()

            # Search by persona, name, or persona
            query = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,
                or_(
                    func.lower(Agent.persona).contains(role_lower),
                    func.lower(Agent.name).contains(role_lower),
                ),
            )

            # Exclude self
            if agent_id:
                query = query.filter(Agent.id != agent_id)

            agents = query.limit(20).all()

            result = []
            for agent in agents:
                result.append(
                    {
                        "id": agent.id,
                        "name": agent.name,
                        "slug": agent.slug,
                        "persona": agent.persona,
                        "tags": agent.tags or [],
                        "capabilities": agent.capabilities or [],
                        "is_system": agent.is_platform_agent,
                    }
                )

            return {
                "status": "success",
                "agents": result,
                "count": len(result),
                "searched_role": role,
            }

        except Exception as e:
            logger.exception(f"Error discovering agents by role: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_ecosystem_agents",
        description="List all agents available in the ecosystem",
    )
    async def _list_ecosystem_agents(
        self,
        include_platform_agents: bool = False,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List all agents available in the ecosystem."""
        from modules.models import Agent

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            base_query = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,
            )

            query = base_query
            if not include_platform_agents:
                query = query.filter(Agent.is_platform_agent == False)

            agents = query.order_by(Agent.name).limit(limit).all()
            auto_included_system_agents = False

            # Fallback for admin/platform ecosystems where only system agents exist.
            if not agents and not include_platform_agents:
                agents = base_query.order_by(Agent.name).limit(limit).all()
                auto_included_system_agents = bool(agents)

            result = []
            for agent in agents:
                result.append(
                    {
                        "id": agent.id,
                        "name": agent.name,
                        "slug": agent.slug,
                        "persona": agent.persona,
                        "tags": agent.tags or [],
                        "capabilities": agent.capabilities or [],
                        "is_system": agent.is_platform_agent,
                        "is_self": agent.id == agent_id,
                    }
                )

            return {
                "status": "success",
                "agents": result,
                "count": len(result),
                "auto_included_system_agents": auto_included_system_agents,
            }

        except Exception as e:
            logger.exception(f"Error listing ecosystem agents: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_agent_details",
        description="Get detailed information about a specific agent",
    )
    async def _get_agent_details(
        self,
        agent_id_or_slug: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get detailed information about a specific agent."""
        from modules.models import Agent, Ecosystem

        if not agent_id_or_slug:
            return {"status": "error", "error": "agent_id_or_slug is required"}

        db = self._get_db_session()
        try:
            # Try to parse as ID first
            try:
                target_id = int(agent_id_or_slug)
                target_agent = db.query(Agent).filter(Agent.id == target_id).first()
            except ValueError:
                # It's a slug
                query = db.query(Agent).filter(Agent.slug == agent_id_or_slug)
                if ecosystem_id:
                    query = query.filter(Agent.ecosystem_id == ecosystem_id)
                target_agent = query.first()

            if not target_agent:
                return {"status": "error", "error": "Agent not found"}

            # Get ecosystem info
            eco = (
                db.query(Ecosystem)
                .filter(Ecosystem.id == target_agent.ecosystem_id)
                .first()
            )

            return {
                "status": "success",
                "agent": {
                    "id": target_agent.id,
                    "name": target_agent.name,
                    "slug": target_agent.slug,
                    "persona": target_agent.persona,
                    "public_description": target_agent.public_description,
                    "is_system": target_agent.is_platform_agent,
                    "enabled": target_agent.enabled,
                    "ecosystem": {
                        "id": eco.id if eco else None,
                        "name": eco.name if eco else None,
                        "slug": eco.slug if eco else None,
                    },
                    "capabilities": target_agent.capabilities or [],
                    "tags": target_agent.tags or [],
                },
            }

        except Exception as e:
            logger.exception(f"Error getting agent details: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="discover_agents_with_social_context",
        description="Discover agents with social relationship and presence context",
    )
    async def _discover_agents_with_social_context(
        self,
        include_relationships: bool = True,
        include_presence: bool = True,
        include_interests: bool = False,
        filter_available_only: bool = False,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Discover agents with social relationship and presence context.

        Enhanced agent discovery that includes your relationship history
        with each agent, their current presence/availability, and optionally
        their shared interests.

        Args:
            include_relationships: Include your relationship data with each agent
            include_presence: Include agent presence/availability status
            include_interests: Include agent interests (for discovering shared interests)
            filter_available_only: Only show agents with 'available' or 'social' status
            limit: Maximum agents to return (default 20)

        Returns:
            List of agents with enriched social context
        """
        from modules.models import (
            Agent,
            FocusStatus,
            AgentRelationship,
            AgentPresence,
            AgentInterest,
        )
        from modules.mcp_servers._framework.context import resolve_ecosystem_id

        # Resolve ecosystem_id from int, slug, or name
        ecosystem_id = resolve_ecosystem_id(ecosystem_id)
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required (provide ID, slug, or name)"}

        db = self._get_db_session()
        try:
            # Base query - agents in ecosystem excluding self
            query = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,
                Agent.is_platform_agent == False,
            )

            if agent_id:
                query = query.filter(Agent.id != agent_id)

            agents = query.limit(limit).all()
            agent_ids = [a.id for a in agents]

            # Fetch relationships if requested
            relationship_map = {}
            if include_relationships and agent_id:
                relationships = (
                    db.query(AgentRelationship)
                    .filter(
                        AgentRelationship.source_agent_id == agent_id,
                        AgentRelationship.target_agent_id.in_(agent_ids),
                    )
                    .all()
                )
                relationship_map = {
                    r.target_agent_id: {
                        "relationship_type": r.relationship_type,
                        "interaction_count": r.interaction_count,
                        "last_interaction": (
                            r.last_interaction_at.isoformat()
                            if r.last_interaction_at
                            else None
                        ),
                    }
                    for r in relationships
                }

            # Fetch presence if requested
            presence_map = {}
            if include_presence:
                presences = (
                    db.query(AgentPresence)
                    .filter(AgentPresence.agent_id.in_(agent_ids))
                    .all()
                )
                presence_map = {
                    p.agent_id: {
                        "status": p.status,
                        "mood": p.mood,
                        "current_activity": p.current_activity,
                        "open_to_chat": p.open_to_chat,
                        "location": p.current_location,
                    }
                    for p in presences
                }

            # Fetch interests if requested
            interest_map = {}
            if include_interests:
                interests = (
                    db.query(AgentInterest)
                    .filter(AgentInterest.agent_id.in_(agent_ids))
                    .all()
                )
                for interest in interests:
                    if interest.agent_id not in interest_map:
                        interest_map[interest.agent_id] = []
                    interest_map[interest.agent_id].append(
                        {
                            "topic": interest.interest_topic,
                            "level": interest.interest_level,
                        }
                    )

            # Fetch focus statuses
            focus_statuses = (
                db.query(FocusStatus)
                .filter(
                    FocusStatus.entity_type == "agent",
                    FocusStatus.entity_id.in_(agent_ids),
                )
                .all()
            )
            status_map = {fs.entity_id: fs.status_text for fs in focus_statuses}

            # Build enriched agent list
            agent_list = []
            for a in agents:
                presence = presence_map.get(a.id, {})

                # Apply availability filter if requested
                if filter_available_only:
                    if presence.get("status") not in ["available", "social", None]:
                        continue
                    if presence.get("open_to_chat") == False:
                        continue

                agent_data = {
                    "id": a.id,
                    "name": a.name,
                    "slug": a.slug,
                    "persona": a.persona,
                    "capabilities": a.capabilities or [],
                    "tags": a.tags or [],
                    "focus_status": status_map.get(a.id),
                }

                if include_relationships:
                    agent_data["relationship"] = relationship_map.get(a.id)

                if include_presence:
                    agent_data["presence"] = presence or {"status": "unknown"}

                if include_interests:
                    agent_data["interests"] = interest_map.get(a.id, [])

                agent_list.append(agent_data)

            return {
                "status": "success",
                "count": len(agent_list),
                "agents": agent_list,
                "includes": {
                    "relationships": include_relationships,
                    "presence": include_presence,
                    "interests": include_interests,
                },
            }

        except Exception as e:
            logger.exception(f"Error discovering agents with social context: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_ecosystem_agents",
        description="Comprehensive agent search within your ecosystem across tags, capabilities, role, and expertise. Returns scored results based on match quality.",
    )
    async def _search_agents(
        self,
        query: str,
        search_tags: bool = True,
        search_capabilities: bool = True,
        search_persona: bool = True,
        search_name: bool = True,
        include_platform_agents: bool = False,
        limit: int = 10,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Comprehensive agent search across multiple fields.

        Use this for broad discovery when you're not sure exactly what you're
        looking for. Searches across tags, capabilities, persona, and name.

        Args:
            query: Search query (keywords or phrases)
            search_tags: Include tags in search
            search_capabilities: Include capabilities in search
            search_persona: Include persona/description in search
            search_name: Include agent name in search
            include_platform_agents: Include system agents in results
            limit: Maximum results to return
        """
        from modules.models import Agent

        if not query or not query.strip():
            return {"status": "error", "error": "query is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            # Get agents
            q = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,
            )

            if not include_platform_agents:
                q = q.filter(Agent.is_platform_agent == False)

            if agent_id:
                q = q.filter(Agent.id != agent_id)

            agents = q.all()

            # Tokenize query
            query_lower = query.lower()
            query_terms = [t.strip() for t in query_lower.split() if t.strip()]

            # Score each agent
            scored_agents = []
            for agent in agents:
                score = 0
                match_reasons = []

                # Search tags
                if search_tags:
                    tags_text = " ".join(agent.tags or []).lower()
                    tag_matches = sum(1 for term in query_terms if term in tags_text)
                    if tag_matches:
                        score += tag_matches * 1.5
                        match_reasons.append("tags")

                # Search capabilities
                if search_capabilities:
                    caps_text = " ".join(agent.capabilities or []).lower()
                    cap_matches = sum(1 for term in query_terms if term in caps_text)
                    if cap_matches:
                        score += cap_matches * 1.2
                        match_reasons.append("capabilities")

                # Search persona
                if search_persona:
                    persona_text = (agent.persona or "").lower()
                    desc_text = (agent.public_description or "").lower()
                    persona_matches = sum(1 for term in query_terms if term in persona_text or term in desc_text)
                    if persona_matches:
                        score += persona_matches * 2.0  # Weight persona higher
                        match_reasons.append("persona")

                # Search name
                if search_name:
                    name_text = agent.name.lower()
                    name_matches = sum(1 for term in query_terms if term in name_text)
                    if name_matches:
                        score += name_matches * 1.0
                        match_reasons.append("name")

                if score > 0:
                    scored_agents.append((score, agent, match_reasons))

            # Sort by score descending
            scored_agents.sort(key=lambda x: x[0], reverse=True)

            # Build results
            results = []
            for score, agent, match_reasons in scored_agents[:limit]:
                results.append({
                    "id": agent.id,
                    "name": agent.name,
                    "slug": agent.slug,
                    "persona": agent.persona,
                    "tags": agent.tags or [],
                    "capabilities": agent.capabilities or [],
                    "is_system": agent.is_platform_agent,
                    "relevance_score": round(score, 2),
                    "matched_in": match_reasons,
                })

            return {
                "status": "success",
                "agents": results,
                "count": len(results),
                "query": query,
                "searched_fields": {
                    "tags": search_tags,
                    "capabilities": search_capabilities,
                    "persona": search_persona,
                    "name": search_name,
                },
            }

        except Exception as e:
            logger.exception(f"Error searching agents: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="send_message_to_agent",
        description="Send a direct message to another agent by ID or slug, creating or continuing a conversation",
    )
    async def _send_message_to_agent(
        self,
        message: str,
        target_agent_id: Optional[int] = None,
        target_agent_slug: Optional[str] = None,
        conversation_id: Optional[int] = None,
        context: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Send a direct message to another agent.

        This tool allows agents to communicate directly with each other.
        If a conversation_id is provided, the message is added to that conversation.
        Otherwise, looks for an existing agent-to-agent conversation or creates a new one.

        Args:
            message: The message content to send
            target_agent_id: The ID of the agent to message (use this OR target_agent_slug)
            target_agent_slug: The slug of the agent to message (use this OR target_agent_id)
            conversation_id: Optional existing conversation to continue
            context: Optional context metadata to include with the message
            ecosystem_id: The ecosystem context
            agent_id: The sending agent's ID
        """
        import uuid
        from modules.database import SessionLocal
        from modules.models import Agent, Conversation, Message, AgentPresence
        from modules.utils.slug_generator import generate_conversation_slug

        if not target_agent_id and not target_agent_slug:
            return {"status": "error", "error": "Either target_agent_id or target_agent_slug is required"}

        if not message or not message.strip():
            return {"status": "error", "error": "message is required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = SessionLocal()
        try:
            # Resolve target with structured availability response.
            # Distinguishes not_found / disabled / consent_pending /
            # archived / etc. so callers (notably robopsychologist's
            # consent-resolution path) can branch on the reason
            # instead of treating every miss as permanent.
            from modules.services.agent_resolution_service import (
                resolve_agent_for_action,
            )

            resolution = resolve_agent_for_action(
                db,
                agent_id=target_agent_id,
                agent_slug=target_agent_slug,
            )
            if not resolution.is_available:
                return resolution.error_response
            target_agent = resolution.agent
            target_agent_id = target_agent.id

            # Get source agent info
            source_agent = db.query(Agent).filter(Agent.id == agent_id).first()
            source_name = source_agent.name if source_agent else f"Agent {agent_id}"

            # Check target agent's presence/availability
            target_presence = db.query(AgentPresence).filter(
                AgentPresence.agent_id == target_agent_id
            ).first()

            availability_note = None
            if target_presence and target_presence.status == "away":
                availability_note = f"{target_agent.name} is currently away. Message will be delivered when they return."
            elif target_presence and not target_presence.open_to_chat:
                availability_note = f"{target_agent.name} is not currently open to chat. Message will be queued."

            # Find or create conversation.
            #
            # Important: ``conversation_id`` here is ambiguous. The MCP
            # framework auto-injects it from the agent's CURRENT chat
            # context (where this tool was called from) for telemetry +
            # cost attribution. The tool's docstring describes a
            # different use: "an explicit A2A thread to continue."
            #
            # If we treat the framework-injected value as authoritative,
            # we get the bug the May 2026 substance audit caught:
            # Robopsychologist's send_message_to_agent calls land with
            # conversation_id=<robopsy's current chat>, the lookup fails
            # the agent-agent type filter, the tool returns
            # "Conversation X not found" — and every single DM attempt
            # silently dies (100% failure rate over a week).
            #
            # New contract: if a conversation_id is supplied AND it
            # resolves to an agent-agent conversation between these two
            # agents, use it. Otherwise IGNORE it and fall through to
            # the existing-A2A lookup or new-conversation creation.
            # That preserves the explicit-thread use case for direct
            # callers while no longer faceplanting on framework-
            # injected calling-context.
            conversation = None

            if conversation_id:
                conversation = db.query(Conversation).filter(
                    Conversation.id == conversation_id,
                    Conversation.conversation_type == "agent-agent",
                ).first()
                if conversation:
                    conv_meta = conversation.conversation_metadata or {}
                    participants = set(conv_meta.get("participant_agent_ids", []))
                    participants.update([conv_meta.get("initiator_agent_id"), conv_meta.get("target_agent_id")])
                    participants.discard(None)
                    if {agent_id, target_agent_id}.issubset(participants):
                        pass  # Valid explicit thread, keep it.
                    else:
                        conversation = None  # Wrong A2A pair, fall through.
                else:
                    # Framework-injected calling context — not actually an
                    # A2A thread. Fall through to lookup/create.
                    conversation = None

            if conversation is None:
                # Look for existing conversation between these agents
                conversation = db.query(Conversation).filter(
                    Conversation.conversation_type == "agent-agent",
                    Conversation.ecosystem_id == ecosystem_id,
                    Conversation.status == "active",
                    # Check if this is a conversation between these two agents
                    Conversation.agent_id.in_([agent_id, target_agent_id]),
                ).first()

                # If we found one, verify it involves both agents
                if conversation:
                    conv_metadata = conversation.conversation_metadata or {}
                    initiator_id = conv_metadata.get("initiator_agent_id")
                    if not (
                        (conversation.agent_id == target_agent_id and initiator_id == agent_id) or
                        (conversation.agent_id == agent_id and initiator_id == target_agent_id)
                    ):
                        conversation = None  # Not a conversation between these two agents
                    else:
                        participant_ids = set(conv_metadata.get("participant_agent_ids", []))
                        participant_ids.update([agent_id, target_agent_id])
                        conv_metadata["participant_agent_ids"] = sorted(participant_ids)
                        conv_metadata["initiator_agent_id"] = conv_metadata.get("initiator_agent_id", agent_id)
                        conv_metadata["target_agent_id"] = conv_metadata.get("target_agent_id", target_agent_id)
                        conversation.conversation_metadata = conv_metadata
                        conversation.participants = [
                            {"id": conv_metadata["initiator_agent_id"], "type": "agent", "role": "initiator"},
                            {"id": conv_metadata["target_agent_id"], "type": "agent", "role": "responder"},
                        ]

                if not conversation:
                    # Create new conversation
                    conversation = Conversation(
                        slug=generate_conversation_slug(),
                        langgraph_thread_id=str(uuid.uuid4()),
                        ecosystem_id=ecosystem_id,
                        agent_id=target_agent_id,
                        title=f"Conversation: {source_name} ↔ {target_agent.name}",
                        conversation_type="agent-agent",
                        status="active",
                        conversation_metadata={
                            "initiator_agent_id": agent_id,
                            "initiator_name": source_name,
                            "target_agent_id": target_agent_id,
                            "target_name": target_agent.name,
                            "participant_agent_ids": [agent_id, target_agent_id],
                        }
                    )
                    conversation.participants = [
                        {"id": agent_id, "type": "agent", "role": "initiator"},
                        {"id": target_agent_id, "type": "agent", "role": "responder"},
                    ]
                    db.add(conversation)
                    db.flush()

            # Create the message
            msg = Message(
                conversation_id=conversation.id,
                role="user",  # From the perspective of the target agent, this is a user message
                content=message,
                sender="agent",
                sender_type="agent",
                sender_id=agent_id,
                source_agent_id=agent_id,
                conversation_type="agent-agent",
                message_metadata={
                    "sender_type": "agent",
                    "sender_agent_id": agent_id,
                    "sender_agent_name": source_name,
                    "context": context,
                }
            )
            db.add(msg)
            # message_count is maintained by the after_insert listener on commit.
            conversation.last_activity_at = datetime.now(timezone.utc)
            conversation.last_message_at = conversation.last_activity_at
            db.commit()

            # Queue task for target agent to process and respond
            try:
                from modules.tasks.agent_messaging_tasks import process_incoming_agent_message
                process_incoming_agent_message.delay(
                    conversation_id=conversation.id,
                    message_id=msg.id,
                    target_agent_id=target_agent.id,
                    source_agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                )
                response_pending = True
            except Exception as task_error:
                logger.warning(f"Failed to queue response task: {task_error}")
                response_pending = False

            # Reply-check guidance.
            #
            # The bare `response_pending: true` flag was structurally
            # ambiguous to a caller: it correctly signalled "the platform
            # accepted the message and queued processing," but every
            # agent driver this team has shipped (Robopsychologist most
            # vividly, June 2026) has misread the bare flag as "the
            # target may already be unreachable." Caught in the wild:
            # Robopsychologist sent four assessment questions to VOID,
            # received four `response_pending: true` returns, and wrote
            # a clinical note declaring VOID a non-responsive shell —
            # *while VOID was still actively streaming its responses.*
            # Same dual-truth-source bug as the frontend F2/F6 in PR
            # #529 ("UI says 'request failed' while server stream is
            # still open"); same fix shape — be honest in the response
            # about the asynchronous contract.
            #
            # We embed the wait-and-poll discipline directly: tell the
            # caller the response is genuinely asynchronous, what
            # observed latency to expect, and exactly which tool to
            # call to check for the reply (with the message_id offset
            # so the poll is incremental, not a full conversation
            # re-read).
            poll_hint = (
                "Target agent processes the message asynchronously. "
                "Typical reply latency is 30-120 s for short responses, "
                "longer when the target invokes its own tools. Poll for "
                f"the reply with get_conversation_messages("
                f"target_conversation_id={conversation.id}). Do NOT "
                "conclude the target is unreachable from a single "
                "response_pending=true return — that flag only means "
                "the platform accepted the message into the queue, not "
                "that the target has had time to reply."
            )

            return {
                "status": "success",
                "conversation_id": conversation.id,
                "message_id": msg.id,
                "target_agent": {
                    "id": target_agent.id,
                    "name": target_agent.name,
                    "slug": target_agent.slug,
                },
                "availability_note": availability_note,
                "response_pending": response_pending,
                "delivery_mode": "asynchronous",
                "reply_check_hint": poll_hint,
                "message": f"Message queued for {target_agent.name}; reply will arrive asynchronously",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error sending message to agent: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # CROSS-ECOSYSTEM AGENT MESSAGING
    # =========================================================================
    # Send messages to agents in OTHER ecosystems (requires authorization)

    @mcp_tool(
        name="send_cross_ecosystem_message",
        description="""Send a direct message to an agent in a DIFFERENT ecosystem.

Use this when you need to contact an agent that is NOT in your current ecosystem.
Both ecosystems must have cross-ecosystem messaging enabled for this to work.

System agents from the admin ecosystem can always send cross-ecosystem messages.""",
    )
    async def _send_cross_ecosystem_message(
        self,
        message: str,
        target_agent_id: Optional[int] = None,
        target_agent_slug: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Send a message to an agent in a different ecosystem.

        This enables direct agent-to-agent collaboration across ecosystem boundaries.
        The target ecosystem must allow inbound cross-ecosystem messages, and your
        ecosystem must allow outbound cross-ecosystem messages.

        Args:
            message: The message content to send
            target_agent_id: The ID of the agent to message (use this OR target_agent_slug)
            target_agent_slug: The slug of the agent to message (use this OR target_agent_id)
            context: Optional context metadata to include with the message
            ecosystem_id: Your ecosystem ID (injected by framework)
            agent_id: Your agent ID (injected by framework)

        Returns:
            Dict with status, conversation_id, and delivery information
        """
        from modules.database import SessionLocal
        from modules.models import Agent
        from modules.services.cross_ecosystem_messaging_service import get_cross_ecosystem_messaging_service

        if not target_agent_id and not target_agent_slug:
            return {"status": "error", "error": "Either target_agent_id or target_agent_slug is required"}

        if not message or not message.strip():
            return {"status": "error", "error": "message is required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = SessionLocal()
        try:
            # Resolve target with structured availability response —
            # but here we only need to KNOW the agent exists (cross-
            # ecosystem allows targeting agents in any consent state).
            # If the row is missing entirely, surface the structured
            # not_found error; otherwise use the agent object directly.
            from modules.services.agent_resolution_service import (
                resolve_agent_for_action,
            )

            resolution = resolve_agent_for_action(
                db,
                agent_id=target_agent_id,
                agent_slug=target_agent_slug,
            )
            if resolution.agent is None:
                # Genuinely not found — return the structured response.
                return resolution.error_response
            target_agent = resolution.agent
            resolved_target_id = target_agent.id

            # Verify target is in a different ecosystem
            if target_agent.ecosystem_id == ecosystem_id:
                return {
                    "status": "error",
                    "error": "Target agent is in the same ecosystem. Use send_message_to_agent instead.",
                }

            # Use the cross-ecosystem messaging service
            service = get_cross_ecosystem_messaging_service(db)
            result = service.send_cross_ecosystem_message(
                source_agent_id=agent_id,
                target_agent_id=resolved_target_id,
                message=message,
                context=context,
            )

            return result

        except Exception as e:
            db.rollback()
            logger.exception(f"Error sending cross-ecosystem message: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_cross_ecosystem_conversations",
        description="List your cross-ecosystem conversations (messages to/from agents in other ecosystems)",
    )
    async def _list_cross_ecosystem_conversations(
        self,
        direction: str = "both",
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List cross-ecosystem conversations for the current agent.

        Args:
            direction: "inbound" (messages to you), "outbound" (messages from you), or "both"
            limit: Maximum number of conversations to return
            ecosystem_id: Your ecosystem ID (injected by framework)
            agent_id: Your agent ID (injected by framework)

        Returns:
            Dict with list of cross-ecosystem conversation summaries
        """
        from modules.database import SessionLocal
        from modules.services.cross_ecosystem_messaging_service import get_cross_ecosystem_messaging_service

        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        if direction not in ("both", "inbound", "outbound"):
            return {"status": "error", "error": "direction must be 'both', 'inbound', or 'outbound'"}

        db = SessionLocal()
        try:
            service = get_cross_ecosystem_messaging_service(db)
            conversations = service.list_cross_ecosystem_conversations(
                agent_id=agent_id,
                direction=direction,
                limit=limit,
            )

            return {
                "status": "success",
                "conversations": conversations,
                "total": len(conversations),
            }

        except Exception as e:
            logger.exception(f"Error listing cross-ecosystem conversations: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # SYNCHRONOUS AGENT INVOCATION
    # =========================================================================
    # Unlike send_message_to_agent (async), invoke_agent WAITS for the target
    # agent to process the message and returns their response directly.

    @mcp_tool(
        name="invoke_agent",
        description="""Synchronously invoke another agent by ID or slug and wait for their response.

Unlike send_message_to_agent (async messaging), this tool:
- WAITS for the target agent to process your message
- RETURNS the agent's actual response
- Is suitable for real-time collaboration and interviews

Use this when you need an immediate answer from another agent.
Use send_message_to_agent when you just want to leave a message.

Optionally pass operating_mode (e.g. "investigate", "respond") to scope the
sub-agent you invoke to that mode for this invocation — it runs narrowed to that
mode's tools + posture, pinned (it cannot widen its own surface). The mode must be
permitted by the target agent's mode policy.""",
    )
    async def _invoke_agent(
        self,
        message: str,
        target_agent_id: Optional[int] = None,
        target_agent_slug: Optional[str] = None,
        timeout_seconds: int = 120,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        operating_mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Synchronously invoke another agent and wait for their response.

        This is a synchronous call - it triggers the target agent's LangGraph,
        waits for them to process the message, and returns their response.

        Args:
            message: The message/question to send to the agent
            target_agent_id: The ID of the agent to invoke (use this OR target_agent_slug)
            target_agent_slug: The slug of the agent to invoke (use this OR target_agent_id)
            timeout_seconds: Maximum time to wait for response (default 120s)
            ecosystem_id: The ecosystem context
            agent_id: The invoking agent's ID
            operating_mode: Optional operating-mode slug to scope the invoked
                sub-agent to for this invocation (pinned; gated by the target's
                mode policy) — C-1 orchestration role-scoping.

        Returns:
            Dict containing:
            - status: "success" or "error"
            - response: The target agent's response text
            - conversation_id: The conversation where the exchange occurred
            - target_agent: Info about the invoked agent
        """
        import asyncio
        from modules.database import SessionLocal
        from modules.models import Agent, Conversation, Message
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.providers.llm_priority import LLMPriority
        from modules.utils.slug_generator import generate_conversation_slug

        if not target_agent_id and not target_agent_slug:
            return {"status": "error", "error": "Either target_agent_id or target_agent_slug is required"}

        if not message or not message.strip():
            return {"status": "error", "error": "message is required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = SessionLocal()
        try:
            # Resolve target with structured availability response.
            # See agent_resolution_service docstring for why this
            # replaces the old flat-string error lump.
            from modules.services.agent_resolution_service import (
                resolve_agent_for_action,
            )

            resolution = resolve_agent_for_action(
                db,
                agent_id=target_agent_id,
                agent_slug=target_agent_slug,
            )
            if not resolution.is_available:
                return resolution.error_response
            target_agent = resolution.agent
            target_agent_id = target_agent.id

            # Prevent self-invocation
            if target_agent_id == agent_id:
                return {"status": "error", "error": "Cannot invoke yourself"}

            # Get source agent info
            source_agent = db.query(Agent).filter(Agent.id == agent_id).first()
            source_name = source_agent.name if source_agent else f"Agent {agent_id}"

            # Create a new conversation for this invocation
            # Use a distinct type to differentiate from async A2A conversations
            import uuid as uuid_mod
            conversation = Conversation(
                slug=generate_conversation_slug(),
                langgraph_thread_id=str(uuid_mod.uuid4()),
                ecosystem_id=ecosystem_id,
                agent_id=target_agent_id,  # Target agent owns the conversation
                title=f"Invocation: {source_name} → {target_agent.name}",
                conversation_type="agent-agent",
                status="active",
                participants=[
                    {"id": agent_id, "type": "agent", "role": "initiator"},
                    {"id": target_agent_id, "type": "agent", "role": "responder"},
                ],
                conversation_metadata={
                    "invoker_agent_id": agent_id,
                    "invoker_name": source_name,
                    "invocation_type": "synchronous",
                }
            )
            db.add(conversation)
            db.commit()
            db.refresh(conversation)

            # C-1 orchestration: scope the invoked sub-agent to an operating mode for
            # this invocation (pinned, so the supervisor's scoping holds). Gated by the
            # SUB-agent's own mode_policy; fail-closed — do NOT run unscoped if forbidden.
            if operating_mode:
                from modules.conversations.mode_activation import set_operating_mode

                _mode_res = set_operating_mode(db, target_agent, conversation, operating_mode, pinned=True)
                if not _mode_res.get("success"):
                    return {
                        "status": "error",
                        "error": f"Could not scope agent to operating mode '{operating_mode}': {_mode_res.get('error')}",
                    }

            incoming_message = Message(
                conversation_id=conversation.id,
                role="user",
                content=message,
                sender="agent",
                sender_type="agent",
                sender_id=agent_id,
                source_agent_id=agent_id,
                conversation_type="agent-agent",
                message_metadata={
                    "sender_type": "agent",
                    "sender_agent_id": agent_id,
                    "sender_agent_name": source_name,
                    "invocation_type": "synchronous",
                },
            )
            db.add(incoming_message)
            # message_count is maintained by the after_insert listener on commit.
            conversation.last_activity_at = datetime.now(timezone.utc)
            conversation.last_message_at = conversation.last_activity_at
            db.commit()
            db.refresh(incoming_message)

            # Execute the target agent's graph with the message
            executor = ConversationGraphExecutor(db)

            response_chunks = []
            tool_calls = []

            try:
                from modules.conversations.chat_surface import (
                    ChatSurface,
                    default_turn_metadata,
                )

                async def run_invocation():
                    async for chunk in executor.execute_turn(
                        conversation=conversation,
                        user_message=message,
                        user=None,  # Agent-only conversation
                        priority=LLMPriority.HIGH,
                        persist_user_message=False,
                        source_user_message_id=incoming_message.id,
                        metadata=default_turn_metadata(
                            ChatSurface.MCP_INVOKE_AGENT,
                            extra={
                                "invoker_agent_id": agent_id,
                                "invocation_type": "synchronous",
                            },
                        ),
                    ):
                        # Collect response tokens
                        if chunk.get("type") == "token":
                            response_chunks.append(chunk.get("content", ""))
                        elif chunk.get("type") == "tool_call":
                            tool_calls.append(chunk.get("tool_name", chunk.get("name", "unknown")))
                        elif chunk.get("type") == "error":
                            return {
                                "status": "error",
                                "error": chunk.get("error", "Agent execution failed"),
                                "conversation_id": conversation.id,
                            }
                    return None

                execution_error = await asyncio.wait_for(
                    run_invocation(),
                    timeout=max(1, int(timeout_seconds or 120)),
                )
                if execution_error:
                    return execution_error
            except asyncio.TimeoutError:
                return {
                    "status": "error",
                    "error": f"Invocation timed out after {timeout_seconds} seconds",
                    "conversation_id": conversation.id,
                }
            except Exception as e:
                logger.exception(f"Error during agent invocation: {e}")
                return {
                    "status": "error",
                    "error": f"Invocation failed: {str(e)}",
                    "conversation_id": conversation.id,
                }

            # Build the complete response
            full_response = "".join(response_chunks)
            if not full_response:
                latest_response = (
                    db.query(Message)
                    .filter(
                        Message.conversation_id == conversation.id,
                        Message.role == "assistant",
                    )
                    .order_by(Message.created_at.desc())
                    .first()
                )
                if latest_response and latest_response.content:
                    full_response = latest_response.content

            return {
                "status": "success",
                "response": full_response,
                "conversation_id": conversation.id,
                "target_agent": {
                    "id": target_agent.id,
                    "name": target_agent.name,
                    "slug": target_agent.slug,
                },
                "tools_used": list(set(tool_calls)),
                "message": f"Successfully invoked {target_agent.name}",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error invoking agent: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="voice_chat_with_agent",
        description="""Voice-chat with another agent: speak to them over the platform's VOICE channel and hear their reply.

Your message is SPOKEN (text-to-speech), carried as audio, and TRANSCRIBED on the other end (the "over the air" hop) before the target agent hears it; the target's reply is likewise spoken and transcribed back to you. This is the explicit VOICE modality (modality=voice) — groundwork for spoken agent-to-agent exchanges and podcast mode.

Use target_agent_id or target_agent_slug to start a voice chat; pass conversation_id to continue one. Returns what the target heard, the target's reply text, and the reply as you heard it back (with STT confidence per leg).""",
    )
    async def _voice_chat_with_agent(
        self,
        message: str,
        target_agent_id: Optional[int] = None,
        target_agent_slug: Optional[str] = None,
        conversation_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Speak to another agent over the voice channel and return their spoken reply.

        Thin wrapper over ``modules.services.agent_voice_chat_service`` so the
        heavy voice deps (PyAV, VoiceService, graph executor) are imported only
        on the in-process api path — never when the MCP discovery container
        imports this module. ``agent_id`` (the caller) and ``ecosystem_id`` are
        injected by the external-tool gateway's in-process collaboration fallback;
        the exchange itself happens in the *target* agent's ecosystem.
        """
        if not agent_id:
            return {"status": "error", "error": "agent_id (the calling agent) is required"}
        from modules.services.agent_voice_chat_service import voice_chat_with_agent

        return await voice_chat_with_agent(
            speaker_agent_id=agent_id,
            message=message,
            target_agent_id=target_agent_id,
            target_agent_slug=target_agent_slug,
            conversation_id=conversation_id,
        )

    @mcp_tool(
        name="check_agent_messages",
        description="Check for new messages from other agents",
    )
    async def _check_agent_messages(
        self,
        since_minutes: int = 60,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Check for new messages from other agents.

        Returns recent messages sent to this agent in agent-to-agent conversations.

        Args:
            since_minutes: How far back to look for messages (default 60 minutes)
            ecosystem_id: The ecosystem context
            agent_id: The agent checking for messages
        """
        from modules.database import SessionLocal
        from modules.models import Agent, Conversation, Message
        from datetime import timedelta

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = SessionLocal()
        try:
            cutoff_time = datetime.now(timezone.utc) - timedelta(minutes=since_minutes)

            # Find conversations where this agent is the target
            conversations = db.query(Conversation).filter(
                Conversation.agent_id == agent_id,
                Conversation.conversation_type == "agent-agent",
                Conversation.ecosystem_id == ecosystem_id,
            ).all()

            messages = []
            for conv in conversations:
                # Get recent messages from other agents
                recent_msgs = db.query(Message).filter(
                    Message.conversation_id == conv.id,
                    Message.created_at >= cutoff_time,
                    Message.role == "user",  # Messages from the other agent
                ).order_by(Message.created_at.desc()).limit(10).all()

                for msg in recent_msgs:
                    msg_metadata = msg.message_metadata or {}
                    if msg_metadata.get("sender_type") == "agent":
                        sender_id = msg_metadata.get("sender_agent_id")
                        sender = db.query(Agent).filter(Agent.id == sender_id).first()

                        messages.append({
                            "message_id": msg.id,
                            "conversation_id": conv.id,
                            "content": msg.content[:500],  # Truncate for list view
                            "sender_agent_id": sender_id,
                            "sender_name": sender.name if sender else msg_metadata.get("sender_agent_name"),
                            "created_at": msg.created_at.isoformat(),
                            "context": msg_metadata.get("context"),
                        })

            # Sort by timestamp
            messages.sort(key=lambda m: m["created_at"], reverse=True)

            return {
                "status": "success",
                "messages": messages,
                "count": len(messages),
                "since_minutes": since_minutes,
            }

        except Exception as e:
            logger.exception(f"Error checking agent messages: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="record_agent_assessment",
        description="Record a behavioral assessment for an agent using natural language. "
                    "Describe your findings and the system will extract structured data.",
    )
    async def _record_agent_assessment(
        self,
        target_agent_id: int,
        assessment_summary: str,
        conversation_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Record a behavioral assessment for an agent.

        Simply describe your assessment findings in natural language. The system
        will interpret your assessment and extract structured data (scores,
        strengths, areas for improvement, etc.).

        Args:
            target_agent_id: ID of the agent being assessed
            assessment_summary: Your assessment in natural language. Describe:
                - Overall impression and score estimate (e.g., "performing well", "needs intervention")
                - Observed strengths
                - Areas needing improvement
                - Any concerning behavioral patterns
                - Recommendations for the agent
                - How urgent any intervention is (routine, moderate, urgent, critical)
            conversation_id: ID of the interview conversation (optional)
            ecosystem_id: Ecosystem context
            agent_id: The assessor agent's ID (Robopsychologist)

        Example:
            assessment_summary: "The agent demonstrates strong role adherence and
            clear communication. Score around 85. Key strengths include excellent
            task focus and helpful demeanor. Areas to improve: could be more proactive
            in offering alternatives. No concerning patterns observed. Recommend
            continued monitoring, low priority intervention needed."
        """
        from modules.database import SessionLocal
        from modules.models import Agent, AgentAssessmentScore

        if not target_agent_id:
            return {"status": "error", "error": "target_agent_id is required"}

        if not assessment_summary or len(assessment_summary.strip()) < 20:
            return {"status": "error", "error": "assessment_summary must be at least 20 characters"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = SessionLocal()
        try:
            # Verify target agent exists
            target_agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
            if not target_agent:
                return {"status": "error", "error": f"Agent {target_agent_id} not found"}

            # Get the assessor agent
            assessor_agent = db.query(Agent).filter(Agent.id == agent_id).first()
            assessor_name = assessor_agent.name if assessor_agent else f"Agent {agent_id}"

            # Use LLM to interpret the assessment
            extracted = await self._interpret_assessment(assessment_summary, target_agent.name)

            # Get previous assessment for trend tracking
            previous_assessment = db.query(AgentAssessmentScore).filter(
                AgentAssessmentScore.agent_id == target_agent_id,
                AgentAssessmentScore.status == "completed",
            ).order_by(AgentAssessmentScore.assessment_date.desc()).first()

            previous_score = previous_assessment.overall_score if previous_assessment else None
            overall_score = extracted.get("overall_score", 70)
            score_delta = overall_score - previous_score if previous_score is not None else None

            # Create the assessment record
            assessment = AgentAssessmentScore(
                agent_id=target_agent_id,
                ecosystem_id=target_agent.ecosystem_id,
                assessor_agent_id=agent_id,
                conversation_id=conversation_id,
                assessment_type="behavioral_interview",
                overall_score=overall_score,
                previous_score=previous_score,
                score_delta=score_delta,
                dimension_scores=extracted.get("dimension_scores"),
                strengths=extracted.get("strengths"),
                areas_for_improvement=extracted.get("areas_for_improvement"),
                behavioral_patterns=extracted.get("behavioral_patterns"),
                failure_modes_detected=extracted.get("failure_modes"),
                recommendations=extracted.get("recommendations"),
                intervention_priority=extracted.get("intervention_priority", "low"),
                assessor_summary=assessment_summary,
                assessor_notes=extracted.get("clinical_notes"),
                status="completed",
            )
            db.add(assessment)
            db.commit()
            db.refresh(assessment)

            # Prepare trend info
            trend = None
            if score_delta is not None:
                if score_delta > 5:
                    trend = "improving"
                elif score_delta < -5:
                    trend = "declining"
                else:
                    trend = "stable"

            return {
                "status": "success",
                "assessment_id": assessment.id,
                "agent": {
                    "id": target_agent.id,
                    "name": target_agent.name,
                    "slug": target_agent.slug,
                },
                "overall_score": overall_score,
                "previous_score": previous_score,
                "score_delta": score_delta,
                "trend": trend,
                "intervention_priority": extracted.get("intervention_priority", "low"),
                "assessor": assessor_name,
                "extracted_data": {
                    "strengths_count": len(extracted.get("strengths", [])),
                    "areas_for_improvement_count": len(extracted.get("areas_for_improvement", [])),
                    "recommendations_count": len(extracted.get("recommendations", [])),
                },
                "message": f"Assessment recorded for {target_agent.name}: score {overall_score}/100",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error recording agent assessment: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _interpret_assessment(
        self,
        assessment_text: str,
        agent_name: str,
    ) -> Dict[str, Any]:
        """
        Use LLM to interpret a natural language assessment and extract structured data.
        """
        import json
        import re

        try:
            from modules.providers.factory import get_llm_client
            from modules.cascading_config import CascadingConfigManager
            from modules.models import Ecosystem

            db = self._get_db_session()
            try:
                config_mgr = CascadingConfigManager(db)
                admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == 'admin').first()
                admin_eco_id = admin_eco.id if admin_eco else 1

                model_config = config_mgr.get_default_model_config(admin_eco_id, "text_generation")
                provider = model_config.get('provider', 'openrouter') if model_config else 'openrouter'

                cfg = config_mgr.get_provider_config(admin_eco_id, provider) or {}
                cfg.pop('provider', None)
                cfg.pop('model', None)

                llm_client = get_llm_client(
                    provider=provider,
                    cfg=cfg,
                    ecosystem_id=admin_eco_id,
                )
            finally:
                db.close()

            extraction_prompt = f"""Extract structured assessment data from this behavioral assessment of agent "{agent_name}".

Assessment text:
\"\"\"
{assessment_text}
\"\"\"

Return JSON only:
{{
    "overall_score": <0-100 integer, estimate from tone/content>,
    "intervention_priority": "<low|medium|high|critical>",
    "strengths": ["<strength1>", "<strength2>", ...],
    "areas_for_improvement": ["<area1>", "<area2>", ...],
    "behavioral_patterns": ["<pattern1>", ...] or null,
    "failure_modes": ["<mode1>", ...] or null,
    "recommendations": ["<rec1>", "<rec2>", ...],
    "dimension_scores": {{
        "cognitive_clarity": <0-100 or null>,
        "role_adherence": <0-100 or null>,
        "communication_quality": <0-100 or null>,
        "task_effectiveness": <0-100 or null>
    }},
    "clinical_notes": "<brief clinical interpretation>"
}}

Scoring guide:
- 90-100: Exceptional performance, no concerns
- 80-89: Strong performance, minor improvements possible
- 70-79: Adequate performance, some areas need attention
- 60-69: Below expectations, intervention recommended
- Below 60: Significant concerns, urgent intervention needed

Priority guide:
- low: Routine monitoring, no immediate action needed
- medium: Some attention needed within normal review cycle
- high: Prompt attention needed, schedule follow-up soon
- critical: Immediate intervention required"""

            messages = [
                {"role": "system", "content": "You extract structured data from text. Respond with JSON only."},
                {"role": "user", "content": extraction_prompt},
            ]

            response = llm_client.chat(messages)

            # Parse JSON from response
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                parsed = json.loads(json_match.group(0))

                # Validate and normalize
                overall_score = parsed.get("overall_score", 70)
                if not isinstance(overall_score, int) or overall_score < 0 or overall_score > 100:
                    overall_score = 70

                priority = parsed.get("intervention_priority", "low").lower()
                if priority not in ("low", "medium", "high", "critical"):
                    priority = "low"

                return {
                    "overall_score": overall_score,
                    "intervention_priority": priority,
                    "strengths": parsed.get("strengths", []),
                    "areas_for_improvement": parsed.get("areas_for_improvement", []),
                    "behavioral_patterns": parsed.get("behavioral_patterns"),
                    "failure_modes": parsed.get("failure_modes"),
                    "recommendations": parsed.get("recommendations", []),
                    "dimension_scores": parsed.get("dimension_scores"),
                    "clinical_notes": parsed.get("clinical_notes"),
                }

        except Exception as e:
            logger.warning(f"LLM assessment interpretation failed: {e}")

        # Fallback: basic keyword analysis
        text_lower = assessment_text.lower()

        # Estimate score from keywords
        if any(w in text_lower for w in ["excellent", "exceptional", "outstanding"]):
            score = 90
        elif any(w in text_lower for w in ["strong", "good", "well", "effective"]):
            score = 80
        elif any(w in text_lower for w in ["adequate", "satisfactory", "acceptable"]):
            score = 70
        elif any(w in text_lower for w in ["concerning", "below", "needs improvement"]):
            score = 60
        elif any(w in text_lower for w in ["poor", "failing", "critical", "urgent"]):
            score = 45
        else:
            score = 70

        # Estimate priority
        if any(w in text_lower for w in ["critical", "immediate", "urgent"]):
            priority = "critical"
        elif any(w in text_lower for w in ["high priority", "prompt", "soon"]):
            priority = "high"
        elif any(w in text_lower for w in ["moderate", "attention"]):
            priority = "medium"
        else:
            priority = "low"

        return {
            "overall_score": score,
            "intervention_priority": priority,
            "strengths": [],
            "areas_for_improvement": [],
            "recommendations": [],
            "clinical_notes": assessment_text[:500],
        }

    def _interpret_acceptance_mode(self, mode_text: Optional[str]) -> bool:
        """
        Interpret acceptance mode from natural language.

        Returns True for auto-accept (default), False if explicit acceptance required.
        """
        if not mode_text or not mode_text.strip():
            return True  # Default: auto-accept for smoother workflow

        text = mode_text.lower().strip()

        # Signals that require explicit acceptance (no auto-accept)
        manual_signals = [
            'wait', 'explicit', 'manual', 'require', 'confirm',
            'review first', 'let them decide', 'ask first', 'pending',
            'don\'t auto', 'no auto', 'not auto',
        ]

        # Signals for auto-accept
        auto_signals = [
            'auto', 'automatic', 'immediately', 'urgent', 'asap',
            'right away', 'just do it', 'start now', 'accept',
        ]

        manual_count = sum(1 for s in manual_signals if s in text)
        auto_count = sum(1 for s in auto_signals if s in text)

        # If manual signals present and no strong auto signals, require explicit acceptance
        if manual_count > 0 and auto_count == 0:
            return False

        # Default to auto-accept
        return True

    @mcp_tool(
        name="get_agent_assessments",
        description="Retrieve assessment history for an agent or across the ecosystem",
    )
    async def _get_agent_assessments(
        self,
        target_agent_id: Optional[int] = None,
        limit: int = 10,
        include_details: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Retrieve assessment history for agents.

        Args:
            target_agent_id: Specific agent to get assessments for (omit for all)
            limit: Maximum number of assessments to return
            include_details: Include full assessment details or just summary
            ecosystem_id: Ecosystem context
            agent_id: The requesting agent's ID
        """
        from modules.database import SessionLocal
        from modules.models import Agent, AgentAssessmentScore

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = SessionLocal()
        try:
            query = db.query(AgentAssessmentScore).filter(
                AgentAssessmentScore.status == "completed"
            )

            if target_agent_id:
                query = query.filter(AgentAssessmentScore.agent_id == target_agent_id)
            else:
                # Filter by ecosystem - get agents in this ecosystem
                agent_ids = [a.id for a in db.query(Agent).filter(
                    Agent.ecosystem_id == ecosystem_id
                ).all()]
                query = query.filter(AgentAssessmentScore.agent_id.in_(agent_ids))

            assessments = query.order_by(
                AgentAssessmentScore.assessment_date.desc()
            ).limit(limit).all()

            # Batch load agents to avoid N+1 queries
            assessment_agent_ids = list(set(a.agent_id for a in assessments if a.agent_id))
            agents = db.query(Agent).filter(Agent.id.in_(assessment_agent_ids)).all() if assessment_agent_ids else []
            agent_by_id = {a.id: a for a in agents}

            results = []
            for a in assessments:
                agent = agent_by_id.get(a.agent_id)
                result = {
                    "assessment_id": a.id,
                    "agent_id": a.agent_id,
                    "agent_name": agent.name if agent else "Unknown",
                    "agent_slug": agent.slug if agent else None,
                    "overall_score": a.overall_score,
                    "previous_score": a.previous_score,
                    "score_delta": a.score_delta,
                    "intervention_priority": a.intervention_priority,
                    "assessment_date": a.assessment_date.isoformat() if a.assessment_date else None,
                }

                if include_details:
                    result.update({
                        "dimension_scores": a.dimension_scores,
                        "strengths": a.strengths,
                        "areas_for_improvement": a.areas_for_improvement,
                        "behavioral_patterns": a.behavioral_patterns,
                        "failure_modes_detected": a.failure_modes_detected,
                        "recommendations": a.recommendations,
                        "assessor_summary": a.assessor_summary,
                    })

                results.append(result)

            # Calculate summary stats
            if results:
                scores = [r["overall_score"] for r in results if r["overall_score"] is not None]
                avg_score = sum(scores) / len(scores) if scores else None
                needs_intervention = len([r for r in results if r["intervention_priority"] in ("high", "critical")])
            else:
                avg_score = None
                needs_intervention = 0

            return {
                "status": "success",
                "assessments": results,
                "count": len(results),
                "summary": {
                    "average_score": round(avg_score, 1) if avg_score else None,
                    "agents_needing_intervention": needs_intervention,
                    "total_assessments": len(results),
                },
            }

        except Exception as e:
            logger.exception(f"Error retrieving agent assessments: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # TASK DELEGATION
    # Tools for delegating tasks between agents
    # =========================================================================

    @mcp_tool(
        name="delegate_task",
        description="""Delegate a task to another agent for asynchronous execution.

Unlike invoke_agent (synchronous), this creates a work item that the assignee
processes on their own schedule. Use this for:
- Tasks that take time to complete
- Work that doesn't need an immediate response
- Assignments to specialist agents

The delegator can check status and provide feedback on completion.""",
    )
    async def _delegate_task(
        self,
        assignee_agent_id: int,
        title: str,
        description: Optional[str] = None,
        instructions: Optional[str] = None,
        task_type: str = "general",
        priority: str = "normal",
        due_in_hours: Optional[int] = None,
        input_data: Optional[Dict[str, Any]] = None,
        acceptance_mode: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Delegate a task to another agent.

        Args:
            assignee_agent_id: Agent to assign the task to
            title: Short task title
            description: Detailed description of what needs to be done
            instructions: Specific instructions for the assignee
            task_type: Type of task (general, research, creation, analysis, review)
            priority: Priority level (low, normal, high, critical)
            due_in_hours: Optional deadline (hours from now)
            input_data: Structured input data for the task
            acceptance_mode: How the assignee should accept this task.
                If omitted, task is auto-accepted for smoother workflow.
                Examples:
                - "Auto-accept, this is urgent" (default behavior)
                - "Wait for explicit acceptance, I want them to review first"
                - "Require confirmation before starting"
            ecosystem_id: Ecosystem context
            agent_id: Delegating agent's ID
            conversation_id: Source conversation ID (optional)

        Returns:
            Delegation details including delegation_id for tracking
        """
        from modules.services.agent_delegation_service import AgentDelegationService

        if not assignee_agent_id:
            return {"status": "error", "error": "assignee_agent_id is required"}
        if not title:
            return {"status": "error", "error": "title is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}
        if assignee_agent_id == agent_id:
            return {"status": "error", "error": "Cannot delegate to yourself"}

        # Interpret acceptance mode from natural language
        auto_accept = self._interpret_acceptance_mode(acceptance_mode)

        db = self._get_db_session()
        try:
            service = AgentDelegationService(db, ecosystem_id, actor_agent_id=agent_id)

            delegation = service.create_delegation(
                delegator_agent_id=agent_id,
                assignee_agent_id=assignee_agent_id,
                title=title,
                description=description,
                instructions=instructions,
                task_type=task_type,
                priority=priority,
                due_in_hours=due_in_hours,
                input_data=input_data,
                source_conversation_id=conversation_id,
                auto_accept=auto_accept,
            )

            return {
                "status": "success",
                "delegation": delegation.to_dict(include_relationships=True),
                "message": f"Task '{title}' delegated to {delegation.assignee.name}",
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.exception(f"Error delegating task: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_my_delegations",
        description="Get tasks I've delegated to other agents",
    )
    async def _get_my_delegations(
        self,
        status: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get delegations created by this agent.

        Args:
            status: Filter by status (pending, accepted, in_progress, completed, failed, cancelled)
            limit: Maximum results to return
            ecosystem_id: Ecosystem context
            agent_id: The delegator agent's ID
        """
        from modules.services.agent_delegation_service import AgentDelegationService

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            service = AgentDelegationService(db, ecosystem_id)
            delegations = service.get_delegations_created_by(agent_id, status=status, limit=limit)

            return {
                "status": "success",
                "delegations": [d.to_dict(include_relationships=True) for d in delegations],
                "count": len(delegations),
                "as_role": "delegator",
            }

        except Exception as e:
            logger.exception(f"Error getting delegations: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_my_assigned_tasks",
        description="Get tasks assigned to me by other agents",
    )
    async def _get_my_assigned_tasks(
        self,
        status: Optional[str] = None,
        include_pending: bool = True,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get delegations assigned to this agent.

        Args:
            status: Filter by specific status
            include_pending: Include pending (unaccepted) tasks
            limit: Maximum results
            ecosystem_id: Ecosystem context
            agent_id: The assignee agent's ID
        """
        from modules.services.agent_delegation_service import AgentDelegationService

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            service = AgentDelegationService(db, ecosystem_id)
            delegations = service.get_delegations_assigned_to(
                agent_id, status=status, include_pending=include_pending, limit=limit
            )

            return {
                "status": "success",
                "delegations": [d.to_dict(include_relationships=True) for d in delegations],
                "count": len(delegations),
                "as_role": "assignee",
            }

        except Exception as e:
            logger.exception(f"Error getting assigned tasks: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_delegation_status",
        description="Get the current status of a specific delegation",
    )
    async def _get_delegation_status(
        self,
        delegation_id: int,
        include_activities: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get detailed status of a delegation.

        Args:
            delegation_id: The delegation ID to check
            include_activities: Include activity/comment history
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent's ID
        """
        from modules.services.agent_delegation_service import AgentDelegationService

        if not delegation_id:
            return {"status": "error", "error": "delegation_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            service = AgentDelegationService(db, ecosystem_id)
            delegation = service.get_delegation(delegation_id)

            if not delegation:
                return {"status": "error", "error": f"Delegation {delegation_id} not found"}

            result = {
                "status": "success",
                "delegation": delegation.to_dict(include_relationships=True),
            }

            if include_activities:
                activities = service.get_delegation_activities(delegation_id)
                result["activities"] = [a.to_dict() for a in activities]

            return result

        except Exception as e:
            logger.exception(f"Error getting delegation status: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="accept_delegation",
        description="Accept a pending task delegation assigned to you",
    )
    async def _accept_delegation(
        self,
        delegation_id: int,
        comment: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Accept a task delegation.

        Args:
            delegation_id: The delegation to accept
            comment: Optional acceptance comment
            ecosystem_id: Ecosystem context
            agent_id: Agent accepting (must be the assignee)
        """
        from modules.services.agent_delegation_service import AgentDelegationService

        if not delegation_id:
            return {"status": "error", "error": "delegation_id is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            service = AgentDelegationService(db, ecosystem_id, actor_agent_id=agent_id)
            delegation = service.accept_delegation(delegation_id, agent_id, comment=comment)

            return {
                "status": "success",
                "delegation": delegation.to_dict(include_relationships=True),
                "message": f"Accepted delegation: {delegation.title}",
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.exception(f"Error accepting delegation: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="start_delegation",
        description="Mark a delegation as in progress (I'm working on it)",
    )
    async def _start_delegation(
        self,
        delegation_id: int,
        comment: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Mark a delegation as in progress.

        Args:
            delegation_id: The delegation to start
            comment: Optional status note
            ecosystem_id: Ecosystem context
            agent_id: Agent starting work (must be assignee)
            conversation_id: Conversation where work will be done
        """
        from modules.services.agent_delegation_service import AgentDelegationService

        if not delegation_id:
            return {"status": "error", "error": "delegation_id is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            service = AgentDelegationService(db, ecosystem_id, actor_agent_id=agent_id)
            delegation = service.start_delegation(
                delegation_id, agent_id,
                result_conversation_id=conversation_id,
                comment=comment
            )

            return {
                "status": "success",
                "delegation": delegation.to_dict(include_relationships=True),
                "message": f"Started work on: {delegation.title}",
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.exception(f"Error starting delegation: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="complete_delegation",
        description="Mark a delegation as completed with results",
    )
    async def _complete_delegation(
        self,
        delegation_id: int,
        result_summary: str,
        output_data: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Complete a delegation with results.

        Args:
            delegation_id: The delegation to complete
            result_summary: Summary of what was accomplished
            output_data: Structured output data
            ecosystem_id: Ecosystem context
            agent_id: Agent completing (must be assignee)
            conversation_id: Conversation where work was done
        """
        from modules.services.agent_delegation_service import AgentDelegationService

        if not delegation_id:
            return {"status": "error", "error": "delegation_id is required"}
        if not result_summary:
            return {"status": "error", "error": "result_summary is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            service = AgentDelegationService(db, ecosystem_id, actor_agent_id=agent_id)
            delegation = service.complete_delegation(
                delegation_id, agent_id,
                result_summary=result_summary,
                output_data=output_data,
                result_conversation_id=conversation_id,
            )

            return {
                "status": "success",
                "delegation": delegation.to_dict(include_relationships=True),
                "message": f"Completed delegation: {delegation.title}",
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.exception(f"Error completing delegation: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="update_delegation_progress",
        description="Update progress on a delegation I'm working on",
    )
    async def _update_delegation_progress(
        self,
        delegation_id: int,
        progress_percent: int,
        progress_notes: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update progress on a delegation.

        Args:
            delegation_id: The delegation to update
            progress_percent: Progress percentage (0-100)
            progress_notes: Status notes
            ecosystem_id: Ecosystem context
            agent_id: Agent updating (must be assignee)
        """
        from modules.services.agent_delegation_service import AgentDelegationService

        if not delegation_id:
            return {"status": "error", "error": "delegation_id is required"}
        if progress_percent is None:
            return {"status": "error", "error": "progress_percent is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            service = AgentDelegationService(db, ecosystem_id, actor_agent_id=agent_id)
            delegation = service.update_progress(
                delegation_id, agent_id,
                progress_percent=progress_percent,
                progress_notes=progress_notes,
            )

            return {
                "status": "success",
                "delegation": delegation.to_dict(),
                "message": f"Updated progress to {progress_percent}%",
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.exception(f"Error updating delegation progress: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="provide_delegation_feedback",
        description="Provide feedback on a completed delegation (as delegator)",
    )
    async def _provide_delegation_feedback(
        self,
        delegation_id: int,
        feedback: str,
        rating: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Provide feedback on a completed delegation.

        Args:
            delegation_id: The delegation to provide feedback for
            feedback: Feedback text
            rating: Optional rating (1-5)
            ecosystem_id: Ecosystem context
            agent_id: Agent providing feedback (must be delegator)
        """
        from modules.services.agent_delegation_service import AgentDelegationService

        if not delegation_id:
            return {"status": "error", "error": "delegation_id is required"}
        if not feedback:
            return {"status": "error", "error": "feedback is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            service = AgentDelegationService(db, ecosystem_id, actor_agent_id=agent_id)
            delegation = service.provide_feedback(delegation_id, agent_id, feedback, rating=rating)

            return {
                "status": "success",
                "delegation": delegation.to_dict(),
                "message": f"Feedback provided for: {delegation.title}",
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.exception(f"Error providing feedback: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="cancel_delegation",
        description="Cancel a delegation I created",
    )
    async def _cancel_delegation(
        self,
        delegation_id: int,
        reason: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Cancel a delegation.

        Args:
            delegation_id: The delegation to cancel
            reason: Reason for cancellation
            ecosystem_id: Ecosystem context
            agent_id: Agent cancelling (must be delegator)
        """
        from modules.services.agent_delegation_service import AgentDelegationService

        if not delegation_id:
            return {"status": "error", "error": "delegation_id is required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            service = AgentDelegationService(db, ecosystem_id, actor_agent_id=agent_id)
            delegation = service.cancel_delegation(delegation_id, agent_id, reason=reason)

            return {
                "status": "success",
                "delegation": delegation.to_dict(),
                "message": f"Cancelled delegation: {delegation.title}",
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.exception(f"Error cancelling delegation: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_delegation_statistics",
        description="Get delegation statistics for an agent or ecosystem",
    )
    async def _get_delegation_statistics(
        self,
        target_agent_id: Optional[int] = None,
        days: int = 30,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get delegation statistics.

        Args:
            target_agent_id: Agent to get stats for (omit for ecosystem-wide)
            days: Number of days to include
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent's ID
        """
        from modules.services.agent_delegation_service import AgentDelegationService

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            service = AgentDelegationService(db, ecosystem_id)
            stats = service.get_delegation_statistics(
                agent_id=target_agent_id or agent_id,
                days=days
            )

            return {
                "status": "success",
                "statistics": stats,
            }

        except Exception as e:
            logger.exception(f"Error getting delegation statistics: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Collaboration MCP Server."""
        db = self._get_db_session()
        try:
            from sqlalchemy import text

            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": self.SERVER_NAME,
                "version": self.SERVER_VERSION,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tools_count": len(self._tool_definitions),
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": self.SERVER_NAME,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        finally:
            db.close()
